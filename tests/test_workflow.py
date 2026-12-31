"""Décisions pures, sans pilote, client, horloge système ou observation implicite."""

from dataclasses import replace
from datetime import timedelta
import unittest

import offline
from orkyna import policy
from orkyna.workflow import (
    Context, Fact, Mandate, Observed, Offer, Plan, Reply, Rule, Start,
    State, Task, apply, decide, statuses,
)
from orkyna.workflow.demo import (
    FILE, HOUR, KEY, NOW, READ, S0, S1, SCOPE, WRITE, permissions, scenario,
)


TEST = Task("tests", "suite.run", "tester", (FILE,), READ, "passed",
            watches=("suite",), cycle="validation", problem=KEY)
REVIEW = Task("review", "diff.review", "reviewer", (FILE,), READ, "accepted",
              independent=True, cycle="review", problem=KEY)
EDIT = Task("edit", "item.edit", "developer", (FILE,), WRITE, "changed")
SUITE = Fact("suite", "v1")
CTX, CAPS = permissions(approved=True)


def state_for(*tasks, facts=(S1, SUITE)):
    return State(Plan(tasks), SCOPE, facts)


def changed(state, *facts):
    return apply(state, Observed(SCOPE, facts), CTX, CAPS, NOW)


def complete(state, identity, reply, *, ctx=CTX, caps=CAPS, now=NOW):
    choice = decide(state, ctx, caps, now)
    running = apply(state, Start(identity, choice), ctx, caps, now)
    return apply(running, reply.bind(running.pending, now), ctx, caps, now)


class GraphTests(unittest.TestCase):
    def test_missing_self_and_disconnected_cycle(self):
        for tasks, cause in (
            ((TEST, replace(TEST, role="other")), "conflicting_id: tests"),
            ((replace(TEST, depends=("absent",)),), "unknown_dependency: tests, absent"),
            ((replace(TEST, depends=("tests",)),), "cycle: tests"),
            ((TEST, replace(EDIT, depends=("review",)), replace(REVIEW, depends=("edit",))),
             "cycle: .*edit.*review"),
        ):
            with self.subTest(tasks=tasks), self.assertRaisesRegex(ValueError, cause):
                Plan(tasks)

    def test_cycle_created_by_aliases_is_rejected(self):
        other = replace(TEST, id="other", depends=("review",))
        with self.assertRaisesRegex(ValueError, "cycle: .*other.*review"):
            Plan((TEST, replace(REVIEW, depends=("tests",)), other))

    def test_normalize_merge_preserve_all_dependencies_and_required(self):
        alias = replace(TEST, id="alias", resources=("./src//item.txt", FILE),
                        depends=("review",), required=False)
        task = replace(TEST, depends=("edit",))
        plan = Plan((EDIT, alias, task, task, REVIEW))
        self.assertEqual(plan, Plan((REVIEW, task, EDIT, alias)))
        self.assertEqual(plan.aliases, (("tests", "alias"),))
        self.assertEqual(plan.tasks[-1].depends, ("edit", "review"))
        self.assertTrue(plan.tasks[-1].required)
        self.assertEqual(len(plan.tasks), 3)
        for invalid in ("", ".", "../src", "/etc", "src\\item", "a/../b", "src/*"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                replace(TEST, resources=(invalid,))

    def test_same_work_has_one_proof_distinct_requirements_have_two(self):
        state = state_for(TEST, replace(TEST, id="other"))
        done = complete(state, "t1", Reply("succeeded", "passed"))
        self.assertEqual(decide(done, CTX, CAPS, NOW).action, "done")
        self.assertEqual(len(done.attempts), 1)
        for different in (dict(criterion="strong"), dict(role="other"), dict(local=True),
                          dict(effects=WRITE), dict(watches=("other",)),
                          dict(distinct_from=("tests",))):
            with self.subTest(different=different):
                self.assertEqual(len(Plan((TEST, replace(TEST, id="two", **different))).tasks), 2)

    def test_deterministic_order_and_termination(self):
        self.assertEqual(decide(state_for(), CTX, CAPS, NOW).action, "done")
        optional = replace(TEST, id="a", required=False)
        missing = replace(CAPS, offers=tuple(o for o in CAPS.offers if o.actor != "test-A"))
        state = state_for(optional, REVIEW)
        first = decide(state, CTX, missing, NOW)
        self.assertEqual(first.task, REVIEW)
        self.assertEqual(first, decide(state_for(REVIEW, optional), CTX,
                                       replace(missing, offers=missing.offers[::-1]), NOW))
        finished = complete(state, "one", Reply("succeeded", "accepted"), caps=missing)
        self.assertEqual(decide(finished, CTX, missing, NOW).action, "done")
        # Un prérequis facultatif devient nécessaire pour un descendant obligatoire.
        required = replace(REVIEW, depends=("a",))
        self.assertEqual(decide(state_for(required, optional), CTX, missing, NOW).reason,
                         "tool_unavailable")

    def test_separate_controls_cannot_share_one_actor(self):
        second = replace(TEST, id="again", distinct_from=("tests",))
        after = complete(state_for(TEST, second), "1", Reply("succeeded", "passed"))
        self.assertEqual(decide(after, CTX, CAPS, NOW).reason, "independent_unavailable")
        other = Offer("tester-B", "tester", "suite.run", READ, "session")
        self.assertEqual(decide(after, CTX, replace(CAPS, offers=CAPS.offers + (other,)),
                                NOW).actor, "tester-B")


class RightsTests(unittest.TestCase):
    def test_t05_no_implicit_mandate_or_extension(self):
        state = state_for(EDIT, facts=(S0,))
        initial, _ = permissions()
        self.assertEqual(initial.mode, "collaborative")
        for _ in ("traite", "reprends"):
            self.assertEqual(decide(state, initial, CAPS, NOW).action, "authorize")
        grant = next(m for m in CTX.mandates if m.id == "change")
        for change in (dict(request=False), dict(execute=False), dict(revoked=True),
                       dict(id="triage"), dict(excluded=("item.edit",)),
                       dict(resources=(FILE, "else")), dict(basis=()), dict(basis=(S1,)),
                       dict(scope=replace(SCOPE, session="other")), dict(effects=READ)):
            with self.subTest(change=change):
                denied = replace(CTX, mandates=(replace(grant, **change),))
                choice = decide(state, denied, CAPS, NOW)
                self.assertEqual(choice.action, "authorize")
                self.assertTrue(choice.resume)
        self.assertEqual(decide(state, CTX, CAPS, NOW + HOUR).reason, "mandate_expired")
        self.assertEqual(decide(state, CTX, CAPS, NOW + HOUR - timedelta(microseconds=1)).action,
                         "launch")
        self.assertEqual(decide(state, replace(CTX, deadline=NOW), CAPS, NOW).reason,
                         "deadline_expired")
        with self.assertRaises(ValueError):
            decide(state, CTX, CAPS, NOW.replace(tzinfo=None))

    def test_t06_mentor_only_allows_local_observed_analysis(self):
        mentor = replace(CTX, mode="mentor")
        self.assertEqual(decide(scenario(), mentor, CAPS, NOW).actor, "local")
        self.assertEqual(decide(state_for(EDIT, facts=(S0,)), mentor, CAPS, NOW).reason,
                         "mode_denied")
        self.assertEqual(decide(state_for(TEST), mentor, CAPS, NOW).reason, "tool_unavailable")
        for operation, effects in (
            ("cache.create", ("cache",)), ("log", ("journal",)), ("maintenance", WRITE),
            ("memory.reconcile", READ), ("history.capture", ("capture",)),
            ("unclear", ()), ("unclear", ("unknown",)),
        ):
            with self.subTest(op=operation):
                task = Task("x", operation, "user", (FILE,), effects, "ok", local=True)
                ctx = Context(SCOPE, (Rule(operation, ("user",), effects),),
                              (Mandate("m", SCOPE, (FILE,), (operation,), effects, NOW + HOUR),),
                              mode="mentor")
                local = Offer("me", "user", operation, effects, "session", local=True)
                self.assertEqual(decide(state_for(task), ctx, replace(CAPS, offers=(local,)),
                                        NOW).action, "blocked")

    def test_t07_one_refusal_prevails_even_with_a_local_rule(self):
        central = dict(policy.CENTRAL)
        task = replace(EDIT, operation=policy.WRITE)
        grant = Mandate("ticket", SCOPE, (FILE,), (policy.WRITE,), WRITE, NOW + HOUR,
                        basis=(S0,))
        local = Context(SCOPE, (Rule(policy.WRITE, ("developer",), WRITE),), (grant,))
        caps = replace(CAPS, offers=(Offer("dev-A", "developer", policy.WRITE, WRITE,
                                           "simulation"),))
        self.assertEqual(decide(state_for(task, facts=(S0,)), local, caps, NOW).reason,
                         "central_denied")
        self.assertEqual(policy.CENTRAL, central)
        for ctx, caps, expected in (
            (replace(CTX, denied=(TEST.operation,)), CAPS, "project_denied"),
            (CTX, replace(CAPS, denied=(TEST.operation,)), "client_denied"),
            (replace(CTX, rules=()), CAPS, "central_denied"),
            (replace(CTX, rules=(Rule(TEST.operation, ("other",), READ),)), CAPS, "role_denied"),
        ):
            self.assertEqual(decide(state_for(TEST), ctx, caps, NOW).reason, expected)

    def test_t14_profile_same_actor_unknown_author_and_no_delegation(self):
        for source, actor, delegate, fact in (
            ("profile", "review-B", True, S1), ("session", "dev-A", True, S1),
            ("session", "review-B", False, S1), ("session", "review-B", True, Fact(FILE, "S1")),
        ):
            with self.subTest(source=source, actor=actor, fact=fact):
                offer = Offer(actor, REVIEW.role, REVIEW.operation, READ, source)
                caps = replace(CAPS, offers=(offer,), delegate=delegate)
                self.assertEqual(decide(state_for(REVIEW, facts=(fact,)), CTX, caps, NOW).reason,
                                 "independent_unavailable")
        local = Offer("local", "tester", "suite.run", READ, "session", local=True)
        caps = replace(CAPS, offers=(local,))
        self.assertEqual(decide(state_for(TEST), CTX, caps, NOW).reason, "tool_unavailable")
        self.assertEqual(decide(state_for(replace(TEST, local=True)), CTX, caps, NOW).actor,
                         "local")

    def test_t21_autonomous_requires_both_client_and_session(self):
        state = state_for(TEST)
        auto = replace(CTX, mode="autonomous")
        caps = replace(CAPS, modes=CAPS.modes + ("autonomous",))
        self.assertEqual(decide(state, auto, CAPS, NOW).reason, "mode_unsupported")
        self.assertEqual(decide(state, auto, caps, NOW).reason, "mode_unauthorized")
        allowed = replace(auto, modes=caps.modes)
        self.assertEqual(decide(state, allowed, caps, NOW).action, "launch")
        self.assertEqual(decide(state, replace(allowed, mandates=()), caps, NOW).action,
                         "authorize")
        for change in (dict(session="new"), dict(client="new")):
            self.assertEqual(decide(state, allowed, replace(caps, **change), NOW).reason,
                             "session_changed")

    def test_worktree_repository_branch_revision_and_local_diff_are_distinct(self):
        done = complete(state_for(TEST), "1", Reply("succeeded", "passed"))
        for field in ("repository", "worktree", "branch", "revision"):
            other = replace(SCOPE, at=replace(SCOPE.at, **{field: "other"}))
            self.assertEqual(decide(done, replace(CTX, scope=other), CAPS, NOW).reason,
                             "scope_changed")
            with self.assertRaisesRegex(ValueError, "scope_changed"):
                apply(done, Observed(other, done.facts), CTX, CAPS, NOW)
            with self.assertRaisesRegex(ValueError, "invalid_history"):
                replace(done, scope=other)
        self.assertEqual(decide(done, replace(CTX, scope=replace(SCOPE, project="x")),
                                CAPS, NOW).reason, "scope_changed")
        self.assertEqual(decide(changed(done, SUITE), CTX, CAPS, NOW).reason, "input_changed")
        self.assertEqual(decide(changed(done, replace(S1, version="S2"), SUITE),
                                CTX, CAPS, NOW).action, "launch")


class ProofTests(unittest.TestCase):
    def test_cycle_states_and_partial_do_not_unlock_a_dependent(self):
        state = state_for(TEST, replace(REVIEW, depends=("tests",)))
        self.assertEqual(statuses(state, CTX, CAPS, NOW), {"tests": "authorized",
                                                          "review": "planned"})
        choice = decide(state, CTX, CAPS, NOW)
        self.assertEqual(state.attempts, ())
        running = apply(state, Start("1", choice), CTX, CAPS, NOW)
        self.assertEqual(statuses(running, CTX, CAPS, NOW)["tests"], "running")
        self.assertEqual(decide(running, CTX, CAPS, NOW).action, "wait")
        for reply, status in (
            (Reply("partial", "passed"), "partial"), (Reply("succeeded"), "partial"),
            (Reply("succeeded", "wrong"), "partial"), (Reply("failed"), "failed"),
            (Reply("cancelled"), "cancelled"), (Reply("blocked"), "blocked"),
        ):
            with self.subTest(reply=reply):
                result = reply.bind(running.pending, NOW)
                after = apply(running, result, CTX, CAPS, NOW)
                self.assertEqual(statuses(after, CTX, CAPS, NOW)["tests"], status)
                self.assertEqual(decide(after, CTX, CAPS, NOW).action, "blocked")
                self.assertEqual(decide(after, CTX, CAPS, NOW).task, TEST)
                self.assertEqual(after.cycles(KEY, "review"), 0)

    def test_t18_selective_invalidation_and_two_separate_limits(self):
        state = state_for(TEST, REVIEW)
        state = complete(state, "r1", Reply("succeeded", "accepted"))
        state = complete(state, "v1", Reply("succeeded", "passed"))
        self.assertEqual(decide(state, CTX, CAPS, NOW).action, "done")
        suite = replace(SUITE, version="v2")
        modified = changed(state, S1, suite)
        self.assertEqual(statuses(modified, CTX, CAPS, NOW)["review"], "succeeded")
        self.assertEqual(decide(modified, CTX, CAPS, NOW).task, TEST)
        modified = complete(modified, "v2", Reply("succeeded", "passed"))
        self.assertEqual(decide(modified, CTX, CAPS, NOW).action, "done")
        corrected = changed(modified, replace(S1, version="S2"), suite)
        corrected = complete(corrected, "r2", Reply("succeeded", "accepted"))
        self.assertEqual(decide(corrected, CTX, CAPS, NOW).reason, "validation_limit")
        again = changed(corrected, replace(S1, version="S3"), SUITE)
        self.assertEqual(decide(again, CTX, CAPS, NOW).reason, "review_limit")
        self.assertEqual([again.cycles(KEY, c) for c in ("review", "validation")], [2, 2])

    def test_only_fresh_evidence_and_current_parent_proofs_unlock_review(self):
        state = state_for(replace(TEST, max_age=HOUR), replace(REVIEW, depends=("tests",)))
        state = complete(state, "v1", Reply("succeeded", "passed"))
        state = complete(state, "r1", Reply("succeeded", "accepted"))
        renewed, caps = permissions(approved=True, expires=NOW + 2 * HOUR)
        self.assertEqual(decide(state, renewed, caps, NOW).action, "done")
        self.assertEqual(decide(state, renewed, caps, NOW + HOUR).task.id, "tests")
        replayed = complete(state, "v2", Reply("succeeded", "passed"), ctx=renewed,
                            now=NOW + HOUR)
        self.assertEqual(decide(replayed, renewed, caps, NOW + HOUR).task.id, "review")

    def test_cost_absence_is_not_zero_and_budget_must_be_verifiable(self):
        state = state_for(TEST)
        budget = replace(CTX, budget=3)
        self.assertEqual(decide(state, budget, CAPS, NOW).reason, "cost_unknown")
        caps = replace(CAPS, offers=tuple(replace(o, cost_bound=3) for o in CAPS.offers))
        self.assertEqual(decide(state, replace(budget, budget=2), caps, NOW).reason,
                         "budget_exceeded")
        done = complete(state, "v1", Reply("succeeded", "passed"), ctx=budget, caps=caps)
        self.assertIsNone(done.attempts[0].result.cost)
        self.assertEqual(decide(done, budget, caps, NOW).reason, "cost_unknown")
        measured = complete(state, "v1", Reply("succeeded", "passed", cost=3),
                            ctx=budget, caps=caps)
        self.assertEqual(decide(measured, budget, caps, NOW).action, "done")
