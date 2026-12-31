"""F07 · Restitution fidèle, bornes du workflow et recette sous les gardes hors ligne."""

from dataclasses import replace
import json
import os
import unittest
from unittest.mock import Mock, patch

import offline
from orkyna.workflow import (
    Coordinator, Delegation, Fact, Offer, Reply, RoleAdapter, Simulator, apply, decide,
    report, report_json, summary,
)
from orkyna.workflow.demo import FILE, HOUR, KEY, NOW, READ, S0, S1, SCOPE, permissions, prepared, scenario
from test_triage import OfflineCliCase, ROOT
from test_workflow import CAPS, CTX, EDIT, REVIEW, SUITE, TEST, complete, state_for
from test_workflow_driver import advance
from test_workflow_recovery import interrupted, observe


def rows(data):
    return {t["id"]: t for t in data["tasks"]}


class WorkflowReportTests(unittest.TestCase):
    def test_before_send_versus_after_send(self):
        for ctx, caps, reply, status, reason, calls in (
            (CTX, replace(CAPS, offers=()), None, "tool_unavailable", "tool_unavailable", 0),
            (replace(CTX, denied=(TEST.operation,)), CAPS, None, "refused", "project_denied", 0),
            (replace(CTX, mandates=()), CAPS, None, "authorization_required", "mandate_required", 0),
            (CTX, CAPS, Reply("failed"), "failed", "failed", 1),
            (CTX, CAPS, Reply("succeeded"), "partial", "proof_missing", 1),
            (CTX, CAPS, Reply("cancelled"), "cancelled", "cancelled", 1),
            (CTX, CAPS, None, "running", "pending", 1),
        ):
            with self.subTest(status=status):
                port = Simulator({"try-tests": reply})
                driver = Coordinator(state_for(TEST), port)
                advance(driver, ctx, caps)
                data = report(driver.state, ctx, caps, NOW)
                self.assertEqual(data["decision"]["reason"], reason)
                self.assertEqual(data["tasks"][0]["status"], status)
                self.assertEqual(data["tasks"][0]["available"], reason != "tool_unavailable")
                self.assertEqual(data["consumption"]["launches"], calls)
                self.assertEqual(data["consumption"]["cycles"][KEY]["validation"], calls)
                self.assertEqual(port.calls["test-A"], calls)
                self.assertEqual(len(data["attempts"]), calls)
                if calls:
                    self.assertEqual(data["attempts"][0]["status"], status)
                    self.assertFalse(data["attempts"][0]["proof"]["valid"])
                self.assertIsNone(data["consumption"]["cost"])
        driver = interrupted("edit")
        data = report(driver.state, CTX, CAPS, NOW)
        edit = data["attempts"][-1]
        self.assertEqual(edit["result"]["status"], "succeeded")
        self.assertFalse(edit["proof"]["valid"])
        self.assertEqual(edit["observed"]["outcome"], "unknown")
        self.assertEqual(rows(data)["edit"]["status"], "reconciliation_required")
        self.assertEqual(rows(data)["after"]["status"], "waiting_prerequisites")
        self.assertIn("effect_uncertain", data["risks"])
        self.assertEqual(data["changes"], [])
        self.assertTrue(data["decision"]["resume"])
        self.assertEqual(driver.port.calls["dev-A"], 1)

    def test_stop_request_does_not_confirm_cancellation(self):
        driver = Coordinator(state_for(TEST), Simulator({"try-tests": None}))
        advance(driver)
        revoked = replace(CTX, mandates=())
        caps = replace(CAPS, can_stop=True)
        self.assertEqual(report(driver.state, revoked, caps, NOW)["tasks"][0]["status"],
                         "stop_requested")
        driver.dispatch(decide(driver.state, revoked, caps, NOW), revoked, caps, NOW)
        pending = driver.state.pending
        data = report(driver.state, revoked, caps, NOW)
        self.assertEqual(data["tasks"][0]["status"], "stop_unconfirmed")
        self.assertIsNone(data["attempts"][0]["result"])
        self.assertEqual(driver.port.stops, {pending.id: 1})
        state = apply(driver.state, Reply("cancelled").bind(pending, NOW), revoked, caps, NOW)
        self.assertEqual(report(state, revoked, caps, NOW)["tasks"][0]["status"], "cancelled")

    def test_selective_validation_keeps_the_historical_checkpoint_and_current_controls(self):
        replies = prepared()
        port = Simulator(replies | {"v2": replies["try-tests"], "r2": replies["try-review"]})
        driver = Coordinator(scenario(), port)
        self.assertEqual(advance(driver).action, "done")
        same = observe(driver.state, Fact("suite", "tests-v1"))
        self.assertEqual(decide(same, CTX, CAPS, NOW).action, "done")
        driver.state = observe(same, Fact("suite", "tests-v2"))
        data = report(driver.state, CTX, CAPS, NOW)
        tasks = rows(data)
        self.assertEqual(tasks["before"]["status"], "historical")
        self.assertEqual(data["attempts"][2]["observed"]["outcome"], "confirmed")
        self.assertEqual(data["attempts"][4]["observed"]["before"],
                         data["attempts"][2]["observed"]["checkpoint"])
        self.assertTrue(all(tasks[t]["valid"] for t in ("edit", "after", "risk")))
        self.assertTrue(tasks["tests"]["launch"])
        self.assertEqual([tasks[t]["status"] for t in ("tests", "review")], ["stale", "stale"])
        self.assertEqual([a["proof"]["invalidated_by"] for a in data["attempts"][-2:]],
                         ["input_changed", "parent_changed"])
        for identity in ("v2", "r2"):
            driver.dispatch(decide(driver.state, CTX, CAPS, NOW), CTX, CAPS, NOW,
                            attempt_id=identity)
        self.assertEqual(decide(driver.state, CTX, CAPS, NOW).action, "done")
        third = observe(driver.state, Fact("suite", "tests-v3"))
        final = report(Coordinator(third, port).state, CTX, CAPS, NOW)
        self.assertEqual(final["decision"]["reason"], "validation_limit")
        self.assertEqual(final["consumption"]["cycles"][KEY], {"validation": 2, "review": 2})
        self.assertEqual((port.calls["dev-A"], port.calls["test-A"], port.calls["review-B"]),
                         (1, 2, 2))
        self.assertEqual(port.calls["history-A"], 2)

    def test_parent_expiry_does_not_invalidate_an_independent_control(self):
        task = replace(TEST, max_age=HOUR)
        dependent = replace(REVIEW, depends=("tests",))
        separate = replace(REVIEW, id="independent", criterion="checked")
        driver = Coordinator(state_for(task, dependent, separate), Simulator({
            "try-tests": Reply("succeeded", "passed"),
            "try-review": Reply("succeeded", "accepted"),
            "try-independent": Reply("succeeded", "checked"),
        }))
        self.assertEqual(advance(driver).action, "done")
        ctx, caps = permissions(approved=True, expires=NOW + 2 * HOUR)
        data = report(driver.state, ctx, caps, NOW + HOUR)
        self.assertEqual(data["decision"]["task"], "tests")
        self.assertTrue(rows(data)["independent"]["valid"])
        self.assertFalse(rows(data)["review"]["valid"])
        self.assertEqual(data["attempts"][-1]["proof"]["invalidated_by"], "parent_changed")
        changed = observe(driver.state, replace(S1, version="new"))
        data = report(changed, ctx, caps, NOW)
        self.assertFalse(any(t["valid"] for t in data["tasks"]))
        self.assertEqual(data["scope"]["revision"], SCOPE.at.revision)

    def test_missing_independent_reviewer_optional_and_risks(self):
        ctx, caps = permissions(approved=True, reviewer=False)
        same = Offer("dev-A", "reviewer", "diff.review", READ, "session")
        caps = replace(caps, offers=caps.offers + (same,))
        driver = Coordinator(scenario(), Simulator(prepared()))
        advance(driver, ctx, caps)
        data = report(driver.state, ctx, caps, NOW)
        self.assertEqual(data["decision"]["action"], "blocked")
        self.assertIn("independent_unavailable", data["blockers"])
        self.assertEqual(rows(data)["review"]["status"], "independent_unavailable")
        self.assertFalse(rows(data)["review"]["available"])
        optional = state_for(replace(REVIEW, required=False))
        data = report(optional, ctx, caps, NOW)
        self.assertEqual((data["decision"]["action"], data["tasks"][0]["status"]),
                         ("done", "omitted"))
        for step, risk in (("after", "rollback_unverified"), ("before", "block_intervention")):
            driver = Coordinator(scenario(), Simulator(prepared() | {"try-" + step: Reply("partial")}))
            advance(driver)
            data = report(driver.state, CTX, CAPS, NOW)
            self.assertIn(risk, data["risks"])
            self.assertIn("risk_unverified", data["risks"])
            self.assertIn(risk, summary(data))

    def test_attribution_change_only_reopens_the_independent_review_for_identical_bytes(self):
        state = complete(state_for(TEST, REVIEW), "r", Reply("succeeded", "accepted"))
        state = complete(state, "t", Reply("succeeded", "passed"))
        state = observe(state, replace(S1, author="review-B"))
        data = report(state, CTX, CAPS, NOW)
        self.assertTrue(rows(data)["tests"]["valid"])
        self.assertFalse(rows(data)["review"]["valid"])
        self.assertEqual(data["decision"]["reason"], "independent_unavailable")
        self.assertEqual(data["consumption"]["cycles"][KEY], {"validation": 1, "review": 1})

    def test_two_role_vocabularies_unknown_status_and_no_promotion(self):
        adapter = RoleAdapter({
            "tester": {"simulated_success": "SIM", "succeeded": "PASS", "stale": "OLD"},
            "reviewer": {"simulated_success": "fictif", "succeeded": "accepté", "stale": "caduc"},
        })
        state = complete(state_for(TEST, REVIEW), "r", Reply("succeeded", "accepted"))
        state = complete(state, "t", Reply("succeeded", "passed"))
        data = report(state, CTX, CAPS, NOW, adapter=adapter)
        self.assertEqual([t["role_status"] for t in data["tasks"]], ["fictif", "SIM"])
        changed = observe(state, replace(SUITE, version="new"))
        data = report(changed, CTX, CAPS, NOW, adapter=adapter)
        self.assertEqual(rows(data)["tests"]["role_status"], "OLD")
        for role, status in (("tester", "unknown"), ("absent", "succeeded"), ("tester", "partial")):
            with self.assertRaisesRegex(ValueError, "incompatible_status"):
                adapter.translate(role, status)
        for status in ("partial", "stale", "reconciliation_required", "simulated_success"):
            bad = RoleAdapter({"tester": {"succeeded": "PASS", status: "PASS"}})
            with self.assertRaisesRegex(ValueError, "incompatible_status"):
                bad.translate("tester", status)
        real_caps = replace(CAPS, offers=tuple(replace(o, source="session") for o in CAPS.offers))
        port = Mock(spec=Delegation)
        port.submit.return_value = None
        driver = Coordinator(state_for(TEST), port)
        advance(driver, caps=real_caps)
        reply = Reply("succeeded", "passed", cost=0, limits=()).bind(driver.state.pending, NOW)
        done = apply(driver.state, replace(reply, origin="real"), CTX, real_caps, NOW)
        data = report(done, CTX, real_caps, NOW, adapter=adapter)
        self.assertFalse(data["simulation"])
        self.assertEqual(data["tasks"][0]["role_status"], "PASS")
        self.assertEqual(data["consumption"]["cost"], 0)

    def test_aliases_purity_limits_scope_and_conflict(self):
        state = state_for(TEST, replace(TEST, id="alias"))
        reply = Reply("succeeded", "passed", limits=("offline", "/home/private", "TOKEN=bad"))
        done = complete(state, "a1", reply)
        data = report(done, CTX, CAPS, NOW)
        self.assertEqual(report_json(data), report_json(report(done, CTX, CAPS, NOW)))
        self.assertEqual(json.loads(report_json(data)), data)
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["simulation"])
        self.assertEqual(data["attempts"][0]["origin"], "simulated")
        self.assertEqual(data["attempts"][0]["proof"]["scope"], data["scope"])
        self.assertEqual(data["tasks"][0]["aliases"], ["tests"])
        self.assertEqual(data["consumption"]["launches"], 1)
        self.assertEqual(done.cycles(KEY, "validation"), 1)
        self.assertIsNone(data["consumption"]["cost"])
        self.assertEqual(len(done.attempts), 1)
        for raw in (b"/home/private", b"TOKEN", b"secret"):
            self.assertNotIn(raw, report_json(data))
        foreign = report(done, CTX, replace(CAPS, session="other"), NOW)
        self.assertEqual(foreign["decision"]["reason"], "session_changed")
        self.assertFalse(foreign["attempts"][0]["proof"]["valid"])
        result = done.attempts[0].result
        conflict = apply(done, replace(result, status="failed"), CTX, CAPS, NOW)
        data = report(conflict, CTX, CAPS, NOW)
        self.assertEqual(data["tasks"][0]["status"], "conflict")
        self.assertEqual(data["attempts"][0]["divergence"], "conflicting_results")
        self.assertFalse(data["attempts"][0]["proof"]["valid"])

    def test_two_planned_corrections_consolidate_by_resource(self):
        second = replace(S1, version="S2")
        edit = replace(EDIT, outputs=(S1,))
        fix = replace(EDIT, id="fix", depends=("edit",), outputs=(second,))
        grant = next(g for g in CTX.mandates if g.id == "change")
        renewed = replace(CTX, mandates=(replace(grant, basis=(S1,)),))
        first = complete(state_for(edit, fix, facts=(S0,)), "a", Reply("succeeded", "changed", (S1,)))
        before = summary(report(first, CTX, CAPS, NOW))
        last = complete(first, "b", Reply("succeeded", "changed", (second,)), ctx=renewed)
        data = report(last, renewed, CAPS, NOW)
        self.assertEqual(data["decision"]["action"], "done")
        self.assertEqual(len(data["attempts"]), 2)
        self.assertEqual(len(data["changes"]), 1)
        self.assertIn("S1", before)
        self.assertNotIn("S1", summary(data))
        self.assertIn("S2", summary(data))
        self.assertEqual(summary(data).count(FILE), 1)


class RecoveryDemoTests(OfflineCliCase):
    def test_documented_recovery_example(self):
        document = (ROOT / "docs/contracts/recovery.md").read_text(encoding="utf-8")
        code = document.split("PYTHONPATH=src python3 -B - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        expected = document.split("```text\n", 1)[1].split("```", 1)[0]
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python("-c", code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((result.stdout, result.stderr), (expected, ""))

    def test_two_runs_without_ticket_writes_network_or_commands(self):
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            one, two = (self.python("-m", "orkyna.workflow.recovery_demo") for _ in range(2))
        for result in (one, two):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertNotIn(str(self.root), result.stdout)
            self.assertNotIn("Exemple", result.stdout)
        self.assertEqual(one.stdout, two.stdout)
        data = json.loads(one.stdout)
        self.assertEqual(data["version"], 1)
        self.assertTrue(data["simulation"])
        scenarios = data["scenarios"]
        self.assertEqual(len(scenarios), 5)
        for name, reason in (("capture_unconfirmed", "reconciliation_required"),
                             ("capture_verified", "authorized"),
                             ("selective_validation", "validation_limit"),
                             ("write_uncertain", "reconciliation_required"),
                             ("write_confirmed", "authorized")):
            case = scenarios[name]
            self.assertEqual(case["decision"]["reason"], reason)
            self.assertEqual(case["calls"], case["consumption"]["calls"])
            self.assertIsNone(case["consumption"]["cost"])
        self.assertFalse(list(self.home.iterdir()))

    def test_unexpected_verdict_is_nonzero(self):
        result = self.python("-c", """
from orkyna.workflow import Reply, recovery_demo as demo
original = demo.prepared
demo.prepared = lambda: original() | {"try-review": Reply("partial")}
raise SystemExit(demo.main())
""")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout)["scenarios"]["selective_validation"]
                         ["first"]["action"], "blocked")
