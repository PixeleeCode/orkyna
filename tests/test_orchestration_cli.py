"""T92, T102. CLI hors ligne en lecture seule et projection sans contenu privé."""

from copy import deepcopy
import json
import os
import runpy
import unittest

from test_orchestration import DUO, CHAIN, PLAN, PROFILES, FIXTURE, WORKFLOW, Host
from test_triage import OfflineCliCase
from orkyna.workflow import load_workflow
from orkyna.workflow.simulation import load_fixture


BASE = json.loads((DUO / "simulation.json").read_bytes())
SCENARIOS = runpy.run_path(str(DUO / "scenarios.py"))["scenarios"]
DIFF = [dict(input=50, actual=5, expected=0)]


class Cli(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.plan, self.fixture = self.root / "plan.toml", self.root / "fixture.json"
        self.plan.write_text(PLAN, encoding="utf-8")
        self.profiles = self.root / "profiles.toml"
        self.profiles.write_text(PROFILES.replace("Lis le calcul", "SENTINEL Lis le calcul"), encoding="utf-8")

    def invoke(self, code, data=None, *extra, as_json=True):
        args = ["plan" if data is None else "simulate", "--workflow", self.plan, "--profiles", self.profiles]
        if data is not None:
            self.fixture.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            args += ["--fixture", self.fixture]
        if as_json:
            args.append("--json")
        result = self.python("-m", "orkyna", "workflow", *args, *extra)
        self.assertNotIn("SENTINEL", result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        self.assertEqual(result.returncode, code, result.stderr)
        if code == 2:
            self.assertTrue(result.stderr)
            self.assertFalse(result.stdout)
        else:
            self.assertFalse(result.stderr)
            return json.loads(result.stdout) if as_json else result.stdout

    def test_t102_matrix(self):
        plan = self.invoke(0)
        self.assertEqual((plan["schema_version"], plan["layers"], plan["launches"]),
                         ("orkyna.workflow.plan/1", [["inspect", "tests"]], 0))
        for name, data, verdict, launches, peak in SCENARIOS(BASE):
            with self.subTest(name=name):
                report = self.invoke({"COMPLETE": 0, "FAILED": 1, "POLICY_FAILURE": 1}.get(verdict, 3), data)
                self.assertEqual((report["schema_version"], report["origin"], report["runtime_verified"]),
                                 ("orkyna.workflow.run/1", "simulation", False))
                self.assertEqual((report["verdict"], report["launches"], report["peak_in_flight"]),
                                 (verdict, launches, peak))
                if verdict == "COMPLETE":
                    order = ["tests", "inspect"] if name == "nominal" else ["inspect", "tests"]
                    self.assertEqual((report["return_order"], report["cost"]), (order, 5))
                    self.assertEqual(report["summary"]["differences"], DIFF)
                    self.assertIs(report["summary"]["tests_executed"], False)
                else:
                    self.assertIsNone(report["summary"])
        self.assertIn("écart de 5", self.invoke(0, BASE, as_json=False))
        self.assertIn("Budget maximal de 5", self.invoke(0, as_json=False))
        self.assertIn("inspect · mandat de lecture manquant", self.invoke(3, dict(BASE, grants=[]), as_json=False))
        partial = deepcopy(BASE)
        partial["replies"]["tests"]["writes"] = None
        self.assertIn("tests · absence d’écriture à établir", self.invoke(3, partial, as_json=False))

    def test_t102_budgets_chain_and_missing_reply(self):
        self.plan.write_text(PLAN.replace("budget = 5", "budget = 4"), encoding="utf-8")
        report = self.invoke(3, BASE)
        self.assertEqual((report["launches"], report["verdict"], report["cost"]), (1, "BLOCKED", 3))
        cheaper = deepcopy(BASE)
        cheaper["replies"]["inspect"]["cost"] = 2
        report = self.invoke(0, cheaper)
        self.assertEqual((report["peak_in_flight"], report["cost"]), (1, 4))
        self.plan.write_text(CHAIN, encoding="utf-8")
        self.assertEqual(self.invoke(0)["layers"], [["inspect"], ["tests"]])
        self.assertEqual(self.invoke(0, BASE)["return_order"], ["inspect", "tests"])
        missing = dict(BASE, replies={"tests": BASE["replies"]["tests"]})
        report = self.invoke(3, missing)
        self.assertEqual((report["return_order"], report["launches"]), ([], 1))
        self.assertEqual(list(report["reservations"].values()), [3])

    def test_t102_no_leaks_before_or_after_launch(self):
        for data in (dict(BASE, session="SENTINEL"), dict(BASE, delegate=1),
                     dict(BASE, offers=[dict(BASE["offers"][0], command="SENTINEL")]),
                     dict(BASE, grants=["SENTINEL"]), '{"SENTINEL":1,"SENTINEL":2}',
                     '{"value":' + '[' * 1200 + '1' + ']' * 1200 + '}'):
            self.invoke(2, data)
        self.invoke(2, None, "--fixture", "SENTINEL")
        self.invoke(2, BASE, "--profiles", "SENTINEL")
        self.invoke(2, None, "--SENTINEL")
        data = deepcopy(BASE)
        data["offers"][0]["actor"] = "SENTINEL"
        data["versions"]["source"] = "SENTINEL"
        data["replies"]["inspect"]["facts"]["unexpected"] = "SENTINEL"
        self.assertEqual(self.invoke(1, data)["verdict"], "FAILED")
        for text in (CHAIN.replace("depends = []", 'depends = ["tests"]'),
                     PLAN.replace("max_parallel = 2", "max_parallel = 0"),
                     PLAN.replace('role = "test"', 'role = "SENTINEL"'),
                     PLAN.replace("workspace.read", "workspace.edit")):
            self.plan.write_text(text, encoding="utf-8")
            self.invoke(2)

    def test_t92_reject_links_ambiguous_names_and_special_files(self):
        self.fixture.write_text(json.dumps(BASE), encoding="utf-8")
        for file in (self.plan, self.fixture, self.profiles):
            link = self.root / (file.name + ".link")
            os.link(file, link)
            try:
                with self.assertRaises(ValueError):
                    if file == self.fixture:
                        load_fixture(WORKFLOW, link)
                    else:
                        load_workflow(self.plan, self.profiles)
            finally:
                link.unlink()
        with self.assertRaises(ValueError):
            load_workflow(self.home / ".." / self.plan.name, self.profiles)
        if os.name == "posix":
            link = self.root / "sym"
            link.symlink_to(self.plan)
            with self.assertRaises(ValueError):
                load_workflow(link, self.profiles)
            fifo = self.root / "fifo"
            os.mkfifo(fifo)
            with self.assertRaises(ValueError):
                load_fixture(WORKFLOW, fifo)


class Formats(unittest.TestCase):
    def test_t102_strict_series(self):
        facts = FIXTURE.replies["inspect"][0]
        for changes in (dict(inputs=[49, 49, 51]), dict(inputs=[50, 49, 51]), dict(executed=0),
                        dict(values=[True, 5, 0]), dict(values=[5]), dict(inputs=[], values=[]),
                        dict(inputs=[49.0, 50, 51]), dict(secret="SENTINEL")):
            h = Host()
            h.run()
            reply = h.reply(0)
            reply.answer.update(changes)
            h.driver.receive(reply)
            h.finish(1)
            report = h.run()
            self.assertEqual(report["verdict"], "FAILED")
            self.assertNotIn("SENTINEL", json.dumps(report))
            self.assertEqual(FIXTURE.replies["inspect"][0], facts)
