"""Appels simulés, interruption et reprise avec l'état fourni par l'appelant."""

from dataclasses import replace
import unittest
from unittest.mock import Mock

import offline
from orkyna.workflow import (
    Coordinator, Delegation, Fact, Lost, Observed, Offer, Reply, Simulator, Start,
    Task, apply, decide, statuses,
)
from orkyna.workflow.demo import (
    FILE, HOUR, KEY, NOW, READ, S0, S1, SCOPE, permissions, prepared, scenario,
)
from test_workflow import CAPS, CTX, EDIT, REVIEW, SUITE, TEST, changed, state_for


def advance(driver, ctx=CTX, caps=CAPS, until=None):
    for _ in range(len(driver.state.plan.tasks) + 1):
        choice = decide(driver.state, ctx, caps, NOW)
        if choice.action != "launch" or choice.task.id == until:
            return choice
        driver.dispatch(choice, ctx, caps, NOW, attempt_id="try-" + choice.task.id)
    raise AssertionError("progression non bornée")


class DriverTests(unittest.TestCase):
    def test_t05_explicit_event_required_after_qualification(self):
        driver = Coordinator(scenario(), Simulator(prepared()))
        ctx, caps = permissions()
        choice = advance(driver, ctx, caps)
        self.assertEqual(choice.action, "authorize")
        self.assertEqual(choice.task.id, "before")
        self.assertEqual(advance(Coordinator(driver.state, driver.port), ctx, caps), choice)
        self.assertEqual(driver.port.calls, {"local": 2})
        self.assertIn(S0, driver.state.facts)
        self.assertEqual(advance(driver).action, "done")
        self.assertEqual(driver.port.calls["dev-A"], 1)
        self.assertIn(S1, driver.state.facts)

    def test_t06_last_moment_checks_before_the_only_invocation(self):
        ctx = replace(CTX, mandates=(replace(CTX.mandates[-1], operations=(TEST.operation,)),))
        state = state_for(TEST)
        driver = Coordinator(state, Simulator({"1": None}))
        choice = decide(state, ctx, CAPS, NOW)
        for actual, caps, now in (
            (replace(ctx, mode="mentor"), CAPS, NOW),
            (ctx, replace(CAPS, delegate=False), NOW),
            (ctx, CAPS, NOW + HOUR),
            (replace(ctx, mandates=()), CAPS, NOW),
        ):
            with self.assertRaises(PermissionError):
                driver.dispatch(choice, actual, caps, now, attempt_id="1")
        driver.state = changed(state, S1, replace(SUITE, version="v2"))
        with self.assertRaises(PermissionError):
            driver.dispatch(choice, ctx, CAPS, NOW, attempt_id="1")
        self.assertFalse(driver.port.calls)
        self.assertFalse(driver.state.attempts)

    def test_t06_request_is_not_confirmation_and_unstoppable_is_uncertain(self):
        ctx = replace(CTX, mandates=(replace(CTX.mandates[-1], operations=(TEST.operation,)),))
        driver = Coordinator(state_for(TEST), Simulator({"try-tests": None}))
        self.assertEqual(advance(driver, ctx).action, "wait")
        mentor = replace(ctx, mode="mentor")
        self.assertEqual(decide(driver.state, mentor, CAPS, NOW).reason, "uncertain")
        self.assertEqual(driver.state.pending.status, "running")
        caps = replace(CAPS, can_stop=True)
        stop = decide(driver.state, mentor, caps, NOW)
        self.assertEqual(stop.action, "stop")
        driver.dispatch(stop, mentor, caps, NOW)
        self.assertEqual(driver.port.stops, {"try-tests": 1})
        self.assertEqual(decide(driver.state, mentor, caps, NOW).reason, "stop_unconfirmed")
        self.assertEqual(statuses(driver.state, mentor, caps, NOW)["tests"], "running")
        confirmed = Reply("cancelled").bind(driver.state.pending, NOW)
        state = apply(driver.state, confirmed, mentor, caps, NOW)
        self.assertEqual(statuses(state, mentor, caps, NOW)["tests"], "cancelled")
        self.assertEqual(decide(state, ctx, caps, NOW).reason, "cancelled")
        self.assertEqual(driver.port.calls, {"test-A": 1})

    def test_t13_direct_indirect_unknown_and_stale_risk(self):
        for impact in ("direct", "indirect", "unknown", "none"):
            with self.subTest(impact=impact):
                driver = Coordinator(scenario(impact=impact), Simulator(prepared()))
                self.assertEqual(advance(driver).action, "done")
                expected = ["ticket", "memory", "before", "edit", "after"]
                if impact != "none":
                    expected.append("risk")
                expected.extend(("tests", "review"))
                self.assertEqual([a.task.id for a in driver.state.attempts], expected)
                self.assertEqual(advance(driver).action, "done")
                self.assertEqual(driver.port.calls["risk-C"], int(impact != "none"))
        stale = Reply("succeeded", "risk_checked", observed_at=NOW - HOUR)
        sim = Simulator(prepared() | {"try-risk": stale})
        driver = Coordinator(scenario(), sim)
        self.assertEqual(advance(driver).reason, "stale_report")
        self.assertNotEqual(statuses(driver.state, CTX, CAPS, NOW)["risk"], "succeeded")
        self.assertEqual(advance(driver).reason, "stale_report")
        self.assertEqual((sim.calls["test-A"], sim.calls["risk-C"]), (0, 1))

    def test_no_impact_must_still_be_true_before_launching_tests(self):
        driver = Coordinator(scenario(impact="none"), Simulator(prepared()))
        choice = advance(driver, until="tests")
        current = tuple(Fact("impact", "unknown") if f.resource == "impact" else f
                        for f in driver.state.facts)
        driver.state = changed(driver.state, *current)
        self.assertEqual(decide(driver.state, CTX, CAPS, NOW).reason, "input_changed")
        with self.assertRaises(PermissionError):
            driver.dispatch(choice, CTX, CAPS, NOW, attempt_id="try-tests")
        self.assertEqual(driver.port.calls["test-A"], 0)

    def test_t14_independence_or_missing_report_blocks_even_after_tests(self):
        _, missing = permissions(approved=True, reviewer=False)
        for caps, replies, expected in (
            (missing, prepared(), "independent_unavailable"),
            (replace(missing, offers=missing.offers + (
                Offer("dev-A", REVIEW.role, REVIEW.operation, READ, "session"),
            )), prepared(), "independent_unavailable"),
            (CAPS, prepared() | {"try-review": Reply("succeeded")}, "proof_missing"),
        ):
            with self.subTest(expected=expected):
                driver = Coordinator(scenario(), Simulator(replies))
                stop = advance(driver, caps=caps)
                self.assertEqual(stop.reason, expected)
                self.assertEqual(stop.task.id, "review")
                self.assertEqual(advance(driver, caps=caps), stop)
                self.assertEqual(driver.port.calls["dev-A"], 1)
                self.assertEqual(driver.port.calls["test-A"], 1)
                self.assertEqual(driver.port.calls["review-B"], int(expected == "proof_missing"))

    def test_t18_absent_failed_or_lost_and_no_implicit_retry(self):
        sim = Simulator({"try-tests": Reply("failed")})
        driver = Coordinator(state_for(TEST), sim)
        missing = replace(CAPS, offers=())
        self.assertEqual(advance(driver, caps=missing).reason, "tool_unavailable")
        self.assertEqual(driver.state.cycles(KEY, "validation"), 0)
        self.assertEqual(advance(driver).reason, "failed")
        self.assertEqual(advance(driver).reason, "failed")
        self.assertEqual(sim.calls, {"test-A": 1})
        self.assertEqual(driver.state.cycles(KEY, "validation"), 1)
        self.assertEqual(decide(changed(driver.state, S1, Fact("suite", "v2")),
                                CTX, CAPS, NOW).action, "launch")
        port = Mock(spec=Delegation)
        driver = Coordinator(state_for(EDIT, facts=(S0,)), port)

        def lost(attempt):
            self.assertIs(driver.state.pending, attempt)
            raise TimeoutError

        port.submit.side_effect = lost
        stop = advance(driver)
        self.assertEqual(stop.reason, "reconciliation_required")
        self.assertEqual(advance(Coordinator(driver.state, port)), stop)
        self.assertEqual(port.submit.call_count, 1)
        self.assertIn(S0, driver.state.facts)
        self.assertEqual(apply(driver.state, Lost("try-edit"), CTX, CAPS, NOW), driver.state)

    def test_history_required_before_and_after_without_rollback(self):
        for task, reason, calls in (("before", "block_intervention", 0),
                                    ("after", "rollback_unverified", 1)):
            with self.subTest(phase=task):
                sim = Simulator(prepared() | {"try-" + task: Reply("partial")})
                driver = Coordinator(scenario(), sim)
                self.assertEqual(advance(driver).reason, reason)
                self.assertEqual(sim.calls["dev-A"], calls)
                self.assertEqual(sim.calls["test-A"], 0)
                self.assertIn(S1 if calls else S0, driver.state.facts)
                self.assertEqual(advance(driver).reason, reason)
                self.assertEqual(sim.calls["dev-A"], calls)

    def test_another_client_or_session_cannot_change_or_reconcile_a_pending_write(self):
        sim = Simulator(prepared() | {"try-edit": None})
        driver = Coordinator(scenario(), sim)
        self.assertEqual(advance(driver).reason, "pending")
        running = driver.state
        lost = Lost(running.pending.id)
        uncertain = apply(running, lost, CTX, CAPS, NOW)
        reply = prepared()["try-edit"].bind(uncertain.pending, NOW)
        closed = apply(uncertain, reply, CTX, CAPS, NOW)
        observed = Observed(SCOPE, tuple(S1 if f == S0 else f for f in closed.facts))
        for change in (dict(session="other"), dict(client="other")):
            foreign = replace(CAPS, **change)
            for state, event in ((running, lost), (uncertain, reply), (closed, observed)):
                with self.subTest(change=change, event=type(event).__name__):
                    with self.assertRaisesRegex(ValueError, "scope_changed"):
                        apply(state, event, CTX, foreign, NOW)
        self.assertEqual(decide(closed, CTX, CAPS, NOW).reason, "reconciliation_required")
        reconciled = apply(closed, observed, CTX, CAPS, NOW)
        self.assertEqual(decide(reconciled, CTX, CAPS, NOW).task.id, "after")
        self.assertEqual(sim.calls["dev-A"], 1)

    def test_resume_expire_renew_and_close_one_late_write(self):
        sim = Simulator(prepared() | {"try-edit": None})
        driver = Coordinator(scenario(), sim)
        self.assertEqual(advance(driver).reason, "pending")
        resumed = Coordinator(driver.state, sim)
        now = NOW + HOUR
        expired = decide(resumed.state, CTX, CAPS, now)
        self.assertEqual(expired.reason, "uncertain")
        self.assertIn("mandate_expired", expired.detail)
        renewed, caps = permissions(approved=True, expires=now + HOUR)
        self.assertEqual(decide(resumed.state, renewed, caps, now).action, "wait")
        no_dev = replace(caps, offers=tuple(o for o in caps.offers if o.actor != "dev-A"))
        self.assertEqual(decide(resumed.state, renewed, no_dev, now).reason, "uncertain")
        late = prepared()["try-edit"].bind(resumed.state.pending, now)
        closed = apply(resumed.state, late, renewed, caps, now)
        self.assertIsNone(closed.pending)
        self.assertIs(apply(closed, late, renewed, caps, now), closed)
        self.assertEqual(decide(closed, renewed, caps, now).reason, "reconciliation_required")
        self.assertEqual(sim.calls["dev-A"], 1)
        self.assertEqual(sim.calls["history-A"], 1)
        wrong = apply(closed, Observed(SCOPE, (S0,)), renewed, caps, now)
        self.assertEqual(decide(wrong, renewed, caps, now).reason, "reconciliation_required")
        facts = tuple(S1 if f == S0 else f for f in closed.facts)
        observed = apply(closed, Observed(SCOPE, facts), renewed, caps, now)
        self.assertEqual(decide(observed, renewed, caps, now).task.id, "after")
        self.assertEqual(sim.calls["dev-A"], 1)

    def test_prepared_report_cannot_be_relabelled_for_another_attempt(self):
        driver = Coordinator(state_for(TEST), Simulator({"try-tests": None}))
        advance(driver)
        for reply in ("try-before", "try-ticket", "try-memory"):
            with self.assertRaisesRegex(ValueError, "witness_mismatch"):
                prepared()[reply].bind(driver.state.pending, NOW)

    def test_only_the_caller_can_replace_the_observed_facts(self):
        port = Mock(spec=Delegation)
        port.submit.return_value = Observed(SCOPE, (S0,))
        state = state_for(TEST)
        driver = Coordinator(state, port)
        with self.assertRaisesRegex(ValueError, "invalid_return"):
            advance(driver)
        self.assertEqual(driver.state.facts, state.facts)
        self.assertEqual(advance(driver).reason, "pending")
        self.assertEqual(port.submit.call_count, 1)

    def test_replay_duplicate_conflicting_or_unrelated_return(self):
        initial = state_for(TEST)
        sim = Simulator({"one": None})
        driver = Coordinator(initial, sim)
        choice = decide(initial, CTX, CAPS, NOW)
        running = driver.dispatch(choice, CTX, CAPS, NOW, attempt_id="one")
        self.assertIs(apply(running, Start("one", choice), CTX, CAPS, NOW), running)
        self.assertIs(driver.dispatch(choice, CTX, CAPS, NOW, attempt_id="one"), running)
        with self.assertRaisesRegex(ValueError, "already_sent"):
            sim.submit(running.pending)
        self.assertEqual(sim.calls, {"test-A": 1})
        self.assertEqual(running.cycles(KEY, "validation"), 1)
        result = Reply("succeeded", "passed").bind(running.pending, NOW)
        with self.assertRaisesRegex(ValueError, "unexpected_attempt"):
            apply(initial, result, CTX, CAPS, NOW)
        for change in (dict(task="wrong"), dict(operation="other"), dict(actor="other"),
                       dict(inputs=(S0, SUITE)), dict(resources=("wrong",)),
                       dict(scope=replace(SCOPE, session="other")), dict(origin="real"),
                       dict(at=NOW - HOUR), dict(at=NOW + HOUR), dict(produced=(S1,))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                apply(running, replace(result, **change), CTX, CAPS, NOW)
        done = apply(running, result, CTX, CAPS, NOW)
        self.assertIs(apply(done, result, CTX, CAPS, NOW), done)
        self.assertEqual(done.cycles(KEY, "validation"), 1)
        conflict = apply(done, replace(result, status="failed"), CTX, CAPS, NOW)
        self.assertEqual(decide(conflict, CTX, CAPS, NOW).reason, "conflicting_results")
        self.assertEqual(statuses(conflict, CTX, CAPS, NOW)["tests"], "blocked")

    def test_proportional_document_diagnosis_and_existing_diff(self):
        doc = Task("docs", "issue.read", "triage", (KEY,), READ, "ticket_identified", local=True)
        driver = Coordinator(state_for(doc, facts=(Fact(KEY, "ticket-v1"),)),
                             Simulator({"try-docs": prepared()["try-ticket"]}))
        self.assertEqual(advance(driver).action, "done")
        self.assertEqual(driver.port.calls, {"local": 1})
        unknown = Coordinator(scenario(cause="unknown"), Simulator(prepared()))
        self.assertEqual(advance(unknown).reason, "input_changed")
        self.assertEqual(unknown.port.calls, {"local": 2})
        sim = Simulator({"try-review": Reply("succeeded", "accepted")})
        review = Coordinator(state_for(REVIEW), sim)
        self.assertEqual(advance(review).action, "done")
        self.assertEqual(review.port.calls, {"review-B": 1})
