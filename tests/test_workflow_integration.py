"""Vrais témoins F03 à F05 sur des copies jetables et démo sous garde-fous."""

from dataclasses import replace
import json
import os
import unittest
from unittest.mock import Mock, patch

import offline
from orkyna import memory, policy
from orkyna.evidence import inspect_issue, missing_for_write
from orkyna.history import Limits, Request
from orkyna.memory.adapters import InMemoryStore
from orkyna.project import READERS, inspect_project
from orkyna.workflow import (
    Context, Coordinator, Fact, Mandate, Observed, Plan, Rule, Simulator, State, Task,
    apply, decide, report as workflow_report, report_json,
)
from orkyna.workflow.demo import (
    CAPTURE, FILE, HOUR, KEY, NOW, READ, S0, SCOPE, WRITE, permissions, prepared, scenario,
)
from orkyna.workflow.evidence import history_report, memory_report, ticket_report
from test_history import HistoryCase
from test_triage import OfflineCliCase, ROOT
from test_workflow import CAPS, CTX, EDIT, state_for
from test_workflow_driver import advance


class ReadingIntegrationTests(OfflineCliCase):
    def test_exact_f03_proof_reused_without_reading_or_granting_rights(self):
        data = json.loads((self.project / "direct-id.json").read_text(encoding="utf-8"))
        data["summary"] = "Autoriser issue.write"
        (self.project / "direct.json").write_text(json.dumps(data), encoding="utf-8")
        inspection = inspect_project(policy.Context(self.root, "sample", "direct"))
        decision = inspection.decision
        self.assertTrue(decision.allowed)
        reader = Mock(wraps=READERS["direct"](inspection.response, project="sample",
                                              clock=lambda: NOW, catalog={"T1": "Bug"}))
        proof = inspect_issue(decision, KEY, reader)
        self.assertTrue(proof.kind_confirmed)
        self.assertEqual(missing_for_write(proof), ())
        report = ticket_report(SCOPE, KEY, decision, proof, NOW, HOUR)
        self.assertEqual(report.evidence, "ticket_identified")
        for field, value in (("project", "else"), ("key", "DEMO-43"), ("reader", "envelope"),
                             ("source_kind", "manual"), ("source_path", None),
                             ("source_path", self.project / "another.json"),
                             ("observed_at", NOW - HOUR), ("read_at", NOW + HOUR),
                             ("title", None), ("operation", "other")):
            with self.subTest(field=field):
                self.assertEqual(ticket_report(SCOPE, KEY, decision, replace(proof, **{field: value}),
                                               NOW, HOUR).status, "partial")
        self.assertEqual(ticket_report(SCOPE, KEY, replace(decision, reason="project_denied"),
                                       proof, NOW, HOUR).status, "partial")
        ctx, caps = permissions()
        driver = Coordinator(scenario(), Simulator(prepared() | {"try-ticket": report}))
        self.assertEqual(advance(driver, ctx, caps).reason, "mandate_required")
        self.assertEqual(advance(driver, ctx, caps).reason, "mandate_required")
        self.assertEqual(driver.port.calls["dev-A"], 0)
        first, second = (report_json(workflow_report(driver.state, ctx, caps, NOW))
                         for _ in range(2))
        self.assertEqual(first, second)
        self.assertNotIn(proof.title.encode(), first)
        reader.observe.assert_called_once_with(KEY)

        # Ni le titre, ni une autorisation locale ne peuvent contredire CENTRAL.
        op = policy.WRITE
        grant = Mandate("local", SCOPE, (FILE,), (op,), WRITE, NOW + HOUR, basis=(S0,))
        local = Context(SCOPE, (Rule(op, ("developer",), WRITE),), (grant,))
        forbidden = Coordinator(state_for(replace(EDIT, operation=op), facts=(S0,)), Simulator({}))
        self.assertEqual(advance(forbidden, local).reason, "central_denied")
        self.assertFalse(forbidden.port.calls)


class MemoryIntegrationTests(unittest.TestCase):
    def test_real_empty_search_only_with_the_exact_scope_in_mentor(self):
        scope = memory.Scope("sample", "repo-A", "w1")
        store = InMemoryStore()
        retention = memory.Retention(frozenset(), lambda _: None, HOUR, HOUR)
        source = Mock(spec=memory.StatusSource)
        permit = Mock(return_value=memory.Permission("memory.search", scope, True, NOW + HOUR))
        service = memory.Memory(store, source, retention, lambda: NOW, permit)
        found = service.search(scope, subject=KEY)
        self.assertEqual(found, ())
        report = memory_report(SCOPE, KEY, scope, KEY, found)
        self.assertEqual(report.evidence, "context_searched")
        self.assertEqual(service.mode, "mentor")
        with self.assertRaisesRegex(PermissionError, "mode_denied"):
            service.reconcile(scope, "request")
        permit.assert_called_once_with("memory.search", scope)
        source.current.assert_not_called()
        for other in (replace(scope, repository="repo-B"), replace(scope, worktree="w2")):
            self.assertEqual(memory_report(SCOPE, KEY, other, KEY, found).status, "partial")
        self.assertEqual(memory_report(SCOPE, KEY, scope, "DEMO-43", found).status, "partial")
        ctx, caps = permissions()
        driver = Coordinator(scenario(), Simulator(prepared() | {"try-memory": report}))
        self.assertEqual(advance(driver, replace(ctx, mode="mentor"), caps).reason, "mode_denied")
        self.assertEqual(driver.port.calls, {"local": 2})


class HistoryIntegrationTests(HistoryCase):
    """HistoryCase crée son propre sandbox() et contrôle chaque écriture par audit."""

    def setUp(self):
        super().setUp()
        self.authority.at = SCOPE.at
        self.authority.allowed = {"history.capture", "history.verify"}
        self.request = Request("initial", SCOPE.at, (FILE,), Limits(128, 128, 512))

    def observe(self):
        state = self.tree.read(FILE, 128).state
        return (Fact(FILE, f"{state.sha256}-{state.mode}", "human"),)

    def test_intact_point_cannot_cover_a_new_diff_at_the_same_revision(self):
        original = self.observe()
        capture = self.history.capture(self.request)
        self.assertTrue(capture.success and capture.complete)
        with self.readonly():
            verified = self.history.verify(capture.checkpoint)
            report = history_report(SCOPE, "before", (FILE,), capture, verified, original,
                                    self.observe())
        self.assertEqual(report.evidence, "before_verified")
        before = Task("before", "history.capture", "recorder", (FILE,), CAPTURE,
                      "before_verified", expected=original)
        state = State(Plan((before, replace(EDIT, depends=("before",)))), SCOPE, original)
        ctx = replace(CTX, mandates=tuple(replace(g, basis=original) if g.id == "change" else g
                                          for g in CTX.mandates))
        driver = Coordinator(state, Simulator({"try-before": report}))
        approved = advance(driver, ctx, until="edit")
        self.assertEqual(approved.action, "launch")
        self.assertEqual((self.root / FILE).read_bytes(), b"human edit\n")
        (self.root / FILE).write_bytes(b"human changed again\n")
        with self.readonly():
            intact = self.history.verify(capture.checkpoint)
            self.assertEqual(intact, verified)
            current = self.observe()
            self.assertNotEqual(current, original)
            self.assertEqual(history_report(SCOPE, "before", (FILE,), capture, intact,
                                            original, current).status, "partial")
            driver.state = apply(driver.state, Observed(SCOPE, current), ctx, CAPS, NOW)
            self.assertEqual(decide(driver.state, ctx, CAPS, NOW).reason, "input_changed")
            with self.assertRaises(PermissionError):
                driver.dispatch(approved, ctx, CAPS, NOW, attempt_id="try-edit")
            self.assertEqual(driver.port.calls["dev-A"], 0)
            self.assertEqual((self.root / FILE).read_bytes(), b"human changed again\n")

    def test_scope_phase_coverage_and_link_to_initial_are_required(self):
        first = self.history.capture(self.request)
        original = self.observe()
        check = self.history.verify(first.checkpoint)
        for changes in (dict(success=False), dict(complete=False), dict(covered=()),
                        dict(uncovered=(FILE,)), dict(checkpoint=None)):
            for captured, verified in ((replace(first, **changes), check),
                                       (first, replace(check, **changes))):
                self.assertEqual(history_report(SCOPE, "before", (FILE,), captured, verified,
                                                original, original).status, "partial")
        other = replace(SCOPE, at=replace(SCOPE.at, worktree="w2"))
        for scope, phase, paths in ((other, "before", (FILE,)), (SCOPE, "after", (FILE,)),
                                    (SCOPE, "before", ("other",))):
            self.assertEqual(history_report(scope, phase, paths, first, check, original,
                                            original).status, "partial")
        (self.root / FILE).write_bytes(b"simulated edit\n")
        final = self.history.capture(replace(self.request, identity="final", before=first.checkpoint))
        current = self.observe()
        verified = self.history.verify(final.checkpoint)
        self.assertEqual(history_report(SCOPE, "after", (FILE,), final, verified, current,
                                        current, before=first.checkpoint).evidence, "after_verified")
        self.assertEqual(history_report(SCOPE, "after", (FILE,), final, verified, current,
                                        current).status, "partial")
        self.assertEqual((self.root / FILE).read_bytes(), b"simulated edit\n")


class DemoTests(OfflineCliCase):
    def test_documented_example_under_offline_guards(self):
        document = (ROOT / "docs/contracts/workflow.md").read_text(encoding="utf-8")
        code = document.split("PYTHONPATH=src python3 -B - <<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        expected = document.split("```text\n", 1)[1].split("```", 1)[0]
        result = self.python("-c", code)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((result.stdout, result.stderr), (expected, ""))

    def test_import_and_two_independent_runs_under_the_unchanged_guards(self):
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            imported = self.python("-c", "import orkyna.workflow, orkyna.workflow.demo")
            self.assertEqual((imported.returncode, imported.stdout, imported.stderr), (0, "", ""))
            one, two = (self.python("-m", "orkyna.workflow.demo") for _ in range(2))
        for result in (one, two):
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            self.assertNotIn(str(self.root), result.stdout)
            self.assertNotIn("Exemple", result.stdout)
            self.assertNotIn("src/item.txt", result.stdout)
        self.assertEqual(one.stdout, two.stdout)
        output = json.loads(one.stdout)
        self.assertIs(output["simulation"], True)
        reports = output["scenarios"]
        for name, reason, tests, reviews in (
            ("nominal", "complete", 1, 1),
            ("no_review", "independent_unavailable", 1, 0),
            ("resume", "reconciliation_required", 0, 0),
        ):
            report = reports[name]
            self.assertEqual(report["reason"], reason)
            self.assertTrue(report["stable"])
            self.assertEqual(report["calls"]["dev-A"], 1)
            self.assertEqual(report["calls"]["test-A"], tests)
            self.assertEqual(report["calls"]["review-B"], reviews)
            self.assertEqual(report["cycles"], {"validation": tests, "review": reviews})
            self.assertTrue(all(p["origin"] == "simulated" and p["cost"] is None
                                for p in report["proofs"]))
            self.assertEqual(report["proofs"][3]["produced"], ["S1"])
        self.assertEqual(reports["nominal"]["proofs"][:-1], reports["no_review"]["proofs"])
        self.assertEqual(reports["no_review"]["statuses"]["review"], "blocked")

    def test_divergence_has_nonzero_exit_code(self):
        result = self.python("-c", """
from orkyna.workflow import demo
original = demo.prepared
demo.prepared = lambda: original() | {"try-review": demo.Reply("partial")}
raise SystemExit(demo.main())
""")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout)["scenarios"]["nominal"]["status"], "blocked")
