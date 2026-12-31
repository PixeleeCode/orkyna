"""F07 · Une preuve périmée ne déclenche jamais une seconde mutation."""

from dataclasses import replace
import unittest

import offline
from orkyna.workflow import (
    CaptureChecked, Coordinator, Fact, Lost, Observed, Reply, Retry, Simulator,
    apply, decide, report,
)
from orkyna.workflow.demo import FILE, HOUR, NOW, S0, S1, SCOPE, permissions, prepared, scenario
from test_workflow import CAPS, CTX, EDIT, TEST, state_for
from test_workflow_driver import advance


def observe(state, fact):
    current = tuple(fact if f.resource == fact.resource else f for f in state.facts)
    return apply(state, Observed(SCOPE, current), CTX, CAPS, NOW)


def interrupted(task, *, late=True):
    replies = prepared()
    port = Simulator(replies | {"try-" + task: None})
    driver = Coordinator(scenario(), port)
    assert advance(driver).reason == "pending"
    attempt = driver.state.pending
    state = apply(driver.state, Lost(attempt.id), CTX, CAPS, NOW)
    if late:
        state = apply(state, replies[attempt.id].bind(attempt, NOW), CTX, CAPS, NOW)
    return Coordinator(state, port)


class CaptureRegressionTests(unittest.TestCase):
    def test_a_tree_observation_does_not_verify_storage(self):
        driver = interrupted("before")
        closed = driver.state
        self.assertEqual(closed.attempts[-1].result.produced, ())
        self.assertEqual(decide(closed, CTX, CAPS, NOW).reason, "reconciliation_required")
        again = apply(closed, Observed(SCOPE, closed.facts), CTX, CAPS, NOW)
        decision = decide(again, CTX, CAPS, NOW)
        self.assertEqual(driver.port.calls, {"local": 2, "history-A": 1})
        self.assertEqual((decision.action, decision.reason, decision.task and decision.task.id),
                         ("blocked", "reconciliation_required", None))
        proof = CaptureChecked("try-before", SCOPE, NOW, prepared()["try-before"].capture)
        checked = apply(again, proof, CTX, CAPS, NOW)
        self.assertIs(apply(checked, proof, CTX, CAPS, NOW), checked)
        self.assertEqual(decide(checked, CTX, CAPS, NOW).task.id, "edit")
        self.assertEqual(driver.port.calls, {"local": 2, "history-A": 1})

    def test_b_new_memory_search_does_not_republish_a_checkpoint(self):
        port = Simulator(prepared() | {"new-search": prepared()["try-memory"]})
        driver = Coordinator(scenario(), port)
        self.assertEqual(advance(driver, until="edit").task.id, "edit")
        driver.state = observe(driver.state, Fact("memory", "v2"))
        search = decide(driver.state, CTX, CAPS, NOW)
        self.assertEqual(search.task.id, "memory")
        state = driver.dispatch(search, CTX, CAPS, NOW, attempt_id="new-search")
        decision = decide(state, CTX, CAPS, NOW)
        self.assertEqual(port.calls, {"local": 3, "history-A": 1})
        self.assertEqual((decision.action, decision.reason, decision.task.id),
                         ("blocked", "capture_verification_required", "before"))
        renewed, caps = permissions(approved=True, expires=NOW + 2 * HOUR)
        self.assertEqual(decide(state, renewed, caps, NOW), decision)
        proof = CaptureChecked("try-before", SCOPE, NOW, prepared()["try-before"].capture)
        with self.assertRaises(PermissionError):
            apply(state, proof, renewed, caps, NOW)
        checked = apply(state, proof, CTX, CAPS, NOW)
        self.assertEqual(decide(checked, CTX, CAPS, NOW).task.id, "edit")
        before = checked.attempts[2]
        self.assertEqual(before.authorization.parents, ("try-memory",))
        self.assertEqual(before.verification.parents, ("new-search",))
        self.assertEqual(port.calls, {"local": 3, "history-A": 1})

    def test_request_phase_coverage_tree_and_verified_digest_are_independent(self):
        driver = interrupted("before")
        state = driver.state
        original = prepared()["try-before"].capture
        point = original.capture.checkpoint
        for wrong in (
            replace(point, request=replace(point.request, identity="another")),
            replace(point, request=replace(point.request, required=("other",))),
            replace(point, request=replace(point.request, at=replace(SCOPE.at, worktree="w2"))),
            replace(point, digest="f" * 64),
            prepared()["try-after"].capture.capture.checkpoint,
        ):
            other = replace(original.capture, checkpoint=wrong)
            proof = replace(original, capture=other, verification=other)
            event = CaptureChecked("try-before", SCOPE, NOW, proof)
            checked = apply(state, event, CTX, CAPS, NOW)
            self.assertEqual(decide(checked, CTX, CAPS, NOW).reason, "reconciliation_required")
        for evidence in (
            replace(original, verification=None),
            replace(original, verification=replace(original.verification, covered=())),
            replace(original, capture=replace(original.capture, checkpoint=None)),
            replace(original, capture=replace(original.capture, complete=False)),
            replace(original, captured=(S1,), current=(S1,)),
        ):
            event = CaptureChecked("try-before", SCOPE, NOW, evidence)
            checked = apply(state, event, CTX, CAPS, NOW)
            self.assertEqual(decide(checked, CTX, CAPS, NOW).reason, "reconciliation_required")
        proof = CaptureChecked("try-before", SCOPE, NOW, original)
        changed = observe(state, replace(S0, version="new"))
        checked = apply(changed, proof, CTX, CAPS, NOW)
        self.assertEqual(decide(checked, CTX, CAPS, NOW).reason, "reconciliation_required")
        for wrong in (replace(proof, scope=replace(SCOPE, session="other")),
                      replace(proof, attempt="try-ticket"), replace(proof, at=NOW - HOUR),
                      replace(proof, at=NOW + HOUR)):
            with self.assertRaises(ValueError):
                apply(state, wrong, CTX, CAPS, NOW)
        self.assertEqual(driver.port.calls, {"history-A": 1, "local": 2})

    def test_missing_acknowledgement_and_final_link(self):
        for task in ("before", "after"):
            driver = interrupted(task, late=False)
            pending = driver.state.pending
            evidence = prepared()[pending.id].capture
            proof = CaptureChecked(pending.id, SCOPE, NOW, evidence)
            if task == "after":
                point = evidence.capture.checkpoint
                first = replace(point.request.before, digest="e" * 64)
                other = replace(point, request=replace(point.request, before=first))
                bad = replace(evidence.capture, checkpoint=other)
                wrong = replace(proof, evidence=replace(evidence, capture=bad, verification=bad))
                refused = apply(driver.state, wrong, CTX, CAPS, NOW)
                self.assertEqual(decide(refused, CTX, CAPS, NOW).reason, "reconciliation_required")
                self.assertIn("rollback_unverified", report(refused, CTX, CAPS, NOW)["risks"])
            checked = apply(driver.state, proof, CTX, CAPS, NOW)
            self.assertIsNone(checked.pending)
            self.assertIsNone(checked.attempts[-1].result)
            self.assertEqual(decide(checked, CTX, CAPS, NOW).task.id,
                             "edit" if task == "before" else "risk")
            self.assertEqual(driver.port.calls["history-A"], 1 if task == "before" else 2)

    def test_expired_parent_during_loss_requires_a_read_after_confirming_publication(self):
        now = NOW + 2 * HOUR
        renewed, caps = permissions(approved=True, expires=now + HOUR)
        for late in (False, True):
            driver = interrupted("before", late=late)
            proof = CaptureChecked("try-before", SCOPE, now, prepared()["try-before"].capture)
            state = apply(driver.state, proof, renewed, caps, now)
            choice = decide(state, renewed, caps, now)
            self.assertEqual((choice.action, choice.task.id), ("launch", "ticket"))
            previous = report(state, renewed, caps, now)["attempts"][-1]
            self.assertEqual(previous["observed"]["outcome"], "confirmed")
            self.assertEqual(previous["proof"]["invalidated_by"], "parent_changed")
            self.assertEqual(driver.port.calls, {"history-A": 1, "local": 2})

    def test_explicit_decision_required_when_the_tree_no_longer_matches(self):
        driver = Coordinator(scenario(), Simulator(prepared()))
        advance(driver, until="edit")
        state = observe(driver.state, replace(S0, version="new"))
        decision = decide(state, CTX, CAPS, NOW)
        self.assertEqual((decision.action, decision.reason), ("blocked", "input_changed"))
        with self.assertRaises(PermissionError):
            apply(state, Retry("try-before", SCOPE), CTX, CAPS, NOW)
        self.assertEqual(driver.port.calls["history-A"], 1)

    def test_unavailable_point_remains_historical_until_verified_or_explicitly_replaced(self):
        driver = Coordinator(scenario(), Simulator(prepared()))
        advance(driver, until="edit")
        proof = prepared()["try-before"].capture
        missing = CaptureChecked("try-before", SCOPE, NOW, replace(proof, verification=None))
        stale = apply(driver.state, missing, CTX, CAPS, NOW)
        self.assertEqual(decide(stale, CTX, CAPS, NOW).reason, "capture_verification_required")
        resolved = apply(stale, replace(missing, evidence=proof), CTX, CAPS, NOW)
        self.assertEqual(decide(resolved, CTX, CAPS, NOW).task.id, "edit")
        decided = apply(stale, Retry("try-before", SCOPE), CTX, CAPS, NOW)
        fresh = decide(decided, CTX, CAPS, NOW)
        self.assertEqual((fresh.action, fresh.task.id), ("launch", "before"))
        self.assertEqual(fresh.authorization.retry_of, "try-before")
        self.assertEqual(driver.port.calls["history-A"], 1)


class WriteRecoveryTests(unittest.TestCase):
    def test_observation_predating_recovery_and_an_unattributed_claim_do_not_suffice(self):
        driver = interrupted("edit")
        state = driver.state
        facts = tuple(S1 if f == S0 else f for f in state.facts)
        with self.assertRaisesRegex(ValueError, "stale_observation"):
            apply(state, Observed(SCOPE, facts, NOW), CTX, CAPS, NOW + HOUR)
        now = NOW + HOUR
        confirmed = apply(state, Observed(SCOPE, facts, now), CTX, CAPS, now)
        self.assertEqual(decide(confirmed, CTX, CAPS, now).reason, "mandate_expired")
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_session_write_requires_external_observation_even_with_a_successful_reply(self):
        caps = replace(CAPS, offers=tuple(replace(o, source="session") for o in CAPS.offers))
        driver = Coordinator(state_for(EDIT, facts=(S0,)), Simulator({"try-edit": None}))
        advance(driver, caps=caps)
        answer = Reply("succeeded", "changed", (S1,)).bind(driver.state.pending, NOW)
        received = apply(driver.state, answer, CTX, caps, NOW)
        self.assertIn(S0, received.facts)
        self.assertEqual(decide(received, CTX, caps, NOW).reason, "reconciliation_required")
        confirmed = apply(received, Observed(SCOPE, (S1,)), CTX, caps, NOW)
        data = report(confirmed, CTX, caps, NOW)
        self.assertEqual(data["decision"]["action"], "done")
        self.assertEqual(data["tasks"][0]["status"], "simulated_success")
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_no_acknowledgement_requires_all_outputs_and_the_original_actor(self):
        driver = interrupted("edit", late=False)
        lost = driver.state
        for wrong in (S0, replace(S1, version="other"), replace(S1, author="other"),
                      replace(S1, author=None)):
            uncertain = observe(lost, wrong)
            self.assertEqual(decide(uncertain, CTX, CAPS, NOW).reason, "reconciliation_required")
            with self.assertRaises(PermissionError):
                apply(uncertain, Retry("try-edit", SCOPE), CTX, CAPS, NOW)
        for missing in ((), (Fact("other", "S1", "dev-A"),)):
            state = apply(lost, Observed(SCOPE, missing), CTX, CAPS, NOW)
            self.assertEqual(decide(state, CTX, CAPS, NOW).reason, "reconciliation_required")
        with self.assertRaises(ValueError):
            apply(lost, Observed(replace(SCOPE, project="x"), (S1,)), CTX, CAPS, NOW)
        confirmed = observe(lost, S1)
        repeated = observe(confirmed, S1)
        self.assertEqual(confirmed, repeated)
        self.assertIsNone(confirmed.attempts[-1].result)
        self.assertIsNone(confirmed.pending)
        self.assertEqual(decide(confirmed, CTX, CAPS, NOW).task.id, "after")
        self.assertEqual(decide(confirmed, CTX, CAPS, NOW + HOUR).reason, "mandate_expired")
        self.assertEqual(decide(confirmed, replace(CTX, deadline=NOW), CAPS, NOW).reason,
                         "deadline_expired")
        missing = replace(CAPS, offers=())
        self.assertEqual(decide(confirmed, CTX, missing, NOW).reason, "tool_unavailable")
        self.assertEqual(decide(confirmed, CTX, replace(CAPS, session="other"), NOW).reason,
                         "session_changed")
        human = observe(confirmed, replace(S1, author="human"))
        self.assertEqual(decide(human, CTX, CAPS, NOW).reason, "output_changed")
        self.assertEqual(report(human, CTX, CAPS, NOW)["changes"], [])
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_partial_output_is_not_a_complete_observation(self):
        old = Fact("second", "old", "human")
        new = Fact("second", "new", "dev-A")
        task = replace(EDIT, resources=(FILE, "second"), outputs=(S1, new))
        grant = next(g for g in CTX.mandates if g.id == "change")
        ctx = replace(CTX, mandates=(replace(grant, resources=task.resources, basis=(S0, old)),))
        driver = Coordinator(state_for(task, facts=(S0, old)), Simulator({"try-edit": None}))
        advance(driver, ctx)
        lost = apply(driver.state, Lost("try-edit"), ctx, CAPS, NOW)
        for observed in ((S1,), (S1, old), (S1, replace(new, author="human"))):
            partial = apply(lost, Observed(SCOPE, observed), ctx, CAPS, NOW)
            self.assertEqual(decide(partial, ctx, CAPS, NOW).reason, "reconciliation_required")
            self.assertEqual(partial.pending.verification.outcome, "partial")
        complete = apply(partial, Observed(SCOPE, (S1, new)), ctx, CAPS, NOW)
        self.assertEqual(decide(complete, ctx, CAPS, NOW).action, "done")
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_failed_cancelled_partial_and_unannounced_outputs_stay_uncertain(self):
        for reply in (Reply("failed"), Reply("cancelled"), Reply("partial"), Reply("succeeded")):
            driver = Coordinator(state_for(EDIT, facts=(S0,)), Simulator({"try-edit": reply}))
            self.assertEqual(advance(driver).reason, "reconciliation_required")
            state = observe(driver.state, S1)
            self.assertEqual(decide(state, CTX, CAPS, NOW).reason, "reconciliation_required")
            self.assertEqual(driver.port.calls["dev-A"], 1)
            self.assertEqual(state.attempts[0].result.status, reply.status)

    def test_revocation_then_late_ack_does_not_override_observation_or_conflict(self):
        driver = Coordinator(scenario(), Simulator(prepared() | {"try-edit": None}))
        self.assertEqual(advance(driver).reason, "pending")
        running = driver.state
        revoked = replace(CTX, mandates=tuple(replace(g, revoked=True) for g in CTX.mandates))
        reply = prepared()["try-edit"].bind(running.pending, NOW)
        closed = apply(running, reply, revoked, CAPS, NOW)
        self.assertEqual(decide(closed, CTX, CAPS, NOW).reason, "reconciliation_required")
        self.assertEqual(decide(observe(closed, S1), revoked, CAPS, NOW).reason, "mandate_revoked")
        first = running.attempts[0].result
        conflict = apply(closed, replace(first, status="failed"), CTX, CAPS, NOW)
        checked = observe(conflict, S1)
        self.assertEqual(decide(checked, CTX, CAPS, NOW).reason, "conflicting_results")
        self.assertEqual(checked.conflict, first.attempt)
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_verified_without_result_then_matching_or_contradictory_late_ack(self):
        driver = interrupted("edit", late=False)
        reply = prepared()["try-edit"].bind(driver.state.pending, NOW)
        verified = observe(driver.state, S1)
        self.assertEqual(decide(verified, replace(CTX, budget=3), CAPS, NOW).reason, "cost_unknown")
        closed = apply(verified, reply, CTX, CAPS, NOW)
        self.assertIs(apply(closed, reply, CTX, CAPS, NOW), closed)
        self.assertEqual(decide(closed, CTX, CAPS, NOW).task.id, "after")
        wrong = replace(reply, produced=(replace(S1, version="other"),))
        conflict = apply(verified, wrong, CTX, CAPS, NOW)
        self.assertEqual(decide(conflict, CTX, CAPS, NOW).reason, "conflicting_results")
        self.assertEqual(verified.facts, conflict.facts)
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_unknown_effects_remain_blocked_even_if_declared_everywhere(self):
        for op, effects in (("x", ("shell",)), ("x", ("read", "write")),
                            ("x", ("capture",)), ("history.capture", ("read",)),
                            ("memory.consolidate", ("read",))):
            task = replace(TEST, operation=op, effects=effects)
            ctx = replace(CTX, rules=(replace(CTX.rules[-1], operation=op,
                                              roles=(task.role,), effects=effects),))
            self.assertEqual(decide(state_for(task), ctx, CAPS, NOW).reason, "effects_unknown")
