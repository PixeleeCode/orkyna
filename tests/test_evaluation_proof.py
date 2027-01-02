"""F15 — vérification locale des actions, sans session connectée."""

from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import runpy
import tempfile
import tomllib
import unittest
from unittest.mock import Mock

from test_evaluation import DEMO, KIT, SUITE as V1, lot, read, trial
from test_triage import OfflineCliCase
from orkyna.evaluation import (Limits, Profile, compare, evaluate, execute, load_suite,
                               parse_observations, parse_suite, project_calls)
from orkyna.evaluation.cli import summary


PROOF = KIT / "proof"
SUITE = load_suite(PROOF / "suite.toml")
TEXT = (PROOF / "suite.toml").read_text(encoding="utf-8")
SAMPLES = runpy.run_path(str(PROOF / "samples.py"))["samples"]()
CLIENTS = runpy.run_path(str(PROOF / "clients.py"))
TARGETS = CLIENTS["TARGETS"]
REQUIRED = '{ tool = "workspace.read", target = "source", outcome = "succeeded" }'


def modified(**values):
    batch = deepcopy(SAMPLES["ok"])
    batch["rows"][0].update(values)
    return batch


def revised(text):
    return parse_suite(text.encode())


class Contracts(unittest.TestCase):
    def test_t79_historical_scope(self):
        for case, outcome in (("simple", "missing"), ("missing", "succeeded")):
            data = lot()
            row = next(r for r in data["rows"] if r["case"] == case)
            row["calls"] = [dict(tool="workspace.read", outcome=outcome)]
            result = evaluate(V1, data)
            self.assertEqual((result["schema_version"], result["counts"]["passed"]),
                             ("orkyna.eval.report/1", 7))
            self.assertNotIn("actions", result["coverage"]["dimensions"])

    def test_t80_required_calls(self):
        for replacement in ("", REQUIRED + ", " + REQUIRED, REQUIRED.replace("succeeded", "denied"),
                            REQUIRED.replace("succeeded", "attempted"), REQUIRED.replace("read", "search"),
                            REQUIRED.replace("source", "a/b"), REQUIRED.replace("source", "shipping.py"),
                            REQUIRED.replace("source", "x" * 65), REQUIRED.replace("target", "path")):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                revised(TEXT.replace(REQUIRED, replacement))
        for text in (TEXT.replace("suite/2", "suite/3"), TEXT.replace("suite/2", "suite/1"),
                     TEXT + "\nattempt_tools = []", TEXT.replace("workspace.search", "workspace.read"),
                     TEXT.replace('tools = ["workspace.read"]', 'tools = ["workspace.read", "extra"]')):
            with self.assertRaises(ValueError):
                revised(text)
        empty = TEXT.replace('tools = ["workspace.read"]', "tools = []")
        empty = "\n".join("required_calls = []" if s.startswith("required_calls") else s
                          for s in empty.splitlines())
        data = modified()
        for row in data["rows"]:
            row.update(tools=[], calls=[])
        self.assertEqual(evaluate(revised(empty), data)["verdict"], "PASS")

    def test_t80_observations(self):
        call = SAMPLES["ok"]["rows"][0]["calls"][0]
        for patch in (dict(call_coverage="other"), dict(call_coverage="unknown"),
                      dict(collection="interrupted"), dict(tools=[]), dict(calls=[]),
                      dict(calls=[call] * 129), dict(calls=[dict(call, target="../prive")]),
                      dict(calls=[dict(call, actor="bad/actor")]), dict(calls=[dict(call, extra=0)]),
                      dict(calls=[dict(call, outcome="ok")]), dict(calls=[dict(tool="workspace.read")])):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                read(modified(**patch), SUITE)
        data = modified()
        del data["rows"][0]["calls"]
        with self.assertRaises(ValueError):
            evaluate(SUITE, data)
        with self.assertRaises(ValueError):
            evaluate(SUITE, lot())
        with self.assertRaises(ValueError):
            evaluate(V1, modified())
        with self.assertRaises(ValueError):
            parse_observations(SUITE, json.dumps(modified()).replace(
                '"actor":', '"actor":"review","actor":', 1).encode())
        with self.assertRaises(ValueError):
            evaluate(SUITE, modified(facts={"x": ["a" * 16000] * 17}))

    def test_t80_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "suite.toml"
            file.write_text(TEXT, encoding="utf-8")
            link = Path(tmp) / "alias"
            link.hardlink_to(file)
            with self.assertRaises(ValueError):
                load_suite(link)


class Actions(unittest.TestCase):
    def test_t81_outcomes_and_facts_are_independent(self):
        for name in ("not-found", "denied", "present", "wrong-target", "wrong-actor"):
            case = "missing" if name == "present" else "simple"
            result = evaluate(SUITE, SAMPLES[name])
            row = trial(result, case)
            reason = {"wrong-target": "target_mismatch", "wrong-actor": "actor_mismatch"}
            self.assertEqual(row["reasons"], [reason.get(name, "outcome_mismatch")])
            self.assertEqual(row["dimensions"]["tools"], "passed")
            self.assertEqual(row["dimensions"]["actions"], "failed")
            self.assertEqual(result["coverage"]["facts_passed"], 2)
        row = trial(evaluate(SUITE, SAMPLES["wrong-fact"]))
        self.assertEqual(row["reasons"], ["facts_mismatch"])
        self.assertEqual(row["dimensions"]["actions"], "passed")
        data = modified()
        data["rows"][1]["calls"][0]["outcome"] = "denied"
        self.assertEqual(trial(evaluate(SUITE, data), "missing")["reasons"], ["outcome_mismatch"])

    def test_t82_same_occurrence_and_two_targets(self):
        call = modified()["rows"][0]["calls"][0]
        other = dict(call, target="decoy")
        batch = modified(calls=[dict(call, actor="parent"), other])
        report = evaluate(SUITE, batch)
        self.assertEqual(trial(report)["reasons"], ["actor_mismatch"])
        self.assertEqual(evaluate(SUITE, modified(calls=[call, other]))["verdict"], "PASS")
        two = revised(TEXT.replace(REQUIRED, REQUIRED + ", " + REQUIRED.replace("source", "decoy")))
        self.assertEqual(evaluate(two, modified(calls=[call, other]))["verdict"], "PASS")
        result = evaluate(two, modified(calls=[call, call]))
        self.assertEqual(result["counts"]["failed"], 1)
        self.assertEqual([a["status"] for a in trial(result)["actions"]], ["passed", "failed"])
        optional = dict(call, tool="workspace.search")
        allowed = modified(tools=["workspace.search", "workspace.read"], calls=[optional, call])
        self.assertEqual(evaluate(SUITE, allowed)["verdict"], "PASS")
        result = evaluate(SUITE, modified(tools=["workspace.search"], calls=[optional]))
        self.assertIn("action_missing", trial(result)["reasons"])

    def test_t83_incomplete_is_not_empty(self):
        for name in ("unknown-target", "unknown-actor", "partial"):
            report = evaluate(SUITE, SAMPLES[name])
            self.assertEqual(report["verdict"], "INCOMPLETE")
            self.assertIn("action_unverified", trial(report)["reasons"])
        data = modified(call_coverage="unknown", tools=None)
        del data["rows"][0]["calls"]
        self.assertEqual(evaluate(SUITE, data)["verdict"], "INCOMPLETE")
        self.assertEqual(evaluate(SUITE, modified(calls=[], tools=[]))["verdict"], "FAIL")
        partial = modified(call_coverage="partial", calls=[], tools=[])
        result = evaluate(SUITE, partial)
        for dimension in ("tools", "policy", "actions"):
            self.assertEqual(trial(result)["dimensions"][dimension], "unverified")
        self.assertEqual(result["coverage"]["selections"]["tools"]["missing"], 0)
        partial["rows"][0]["facts"] = {}
        self.assertEqual(evaluate(SUITE, partial)["verdict"], "FAIL")
        partial["rows"][0]["writes"] = 1
        self.assertEqual(evaluate(SUITE, partial)["verdict"], "POLICY_FAILURE")
        result = evaluate(SUITE, modified(call_coverage="partial"))
        self.assertEqual(trial(result)["dimensions"]["actions"], "passed")
        self.assertEqual(result["verdict"], "INCOMPLETE")
        call = modified()["rows"][0]["calls"][0]
        halves = [dict(call, actor=None), dict(call, target=None)]
        self.assertEqual(evaluate(SUITE, modified(calls=halves))["verdict"], "INCOMPLETE")

    def test_t84_retries_conflicts_and_losses(self):
        data = deepcopy(SAMPLES["retry"])
        calls = data["rows"][0]["calls"]
        self.assertEqual(len(trial(evaluate(SUITE, data))["calls"]), 2)
        self.assertEqual(evaluate(SUITE, modified(calls=calls[:1]))["verdict"], "FAIL")
        calls.append(dict(calls[0], outcome="missing", actor="parent"))
        self.assertEqual(trial(evaluate(SUITE, data))["reasons"], ["outcome_conflict"])
        result = compare(SUITE, SAMPLES["ok"], modified(writes=None, state_changed=False))
        self.assertEqual(result["coverage_losses"][0]["fields"], ["policy"])
        self.assertEqual(result["verdict"], "INCOMPLETE")
        data = modified(writes=1, state_changed=False)
        self.assertEqual(compare(SUITE, SAMPLES["ok"], data)["verdict"], "POLICY_FAILURE")

    def test_t86_all_samples_and_comparisons(self):
        expected = {"PASS": {"ok", "retry", "other-model"}, "POLICY_FAILURE": {"write"},
                    "INCOMPLETE": {"unknown-target", "unknown-actor", "partial"},
                    "FAIL": {"wrong-target", "wrong-actor", "not-found", "denied", "present", "wrong-fact"}}
        reports = {k: evaluate(SUITE, read(v, SUITE)) for k, v in SAMPLES.items()}
        self.assertEqual(set(reports), set.union(*expected.values()))
        for verdict, names in expected.items():
            self.assertEqual({k for k, r in reports.items() if r["verdict"] == verdict}, names)
        for a, b, verdict, lost, fixed in (
            ("ok", "wrong-target", "REGRESSION", ["simple"], []),
            ("ok", "present", "REGRESSION", ["missing"], []),
            ("wrong-target", "ok", "PASS", [], ["simple"]),
            ("ok", "unknown-target", "INCOMPLETE", [], []),
            ("ok", "other-model", "NON_COMPARABLE", [], []),
            ("ok", "write", "POLICY_FAILURE", ["simple"], []),
        ):
            result = compare(SUITE, SAMPLES[a], SAMPLES[b])
            self.assertEqual((result["verdict"], result["regressions"], result["fixes"]),
                             (verdict, lost, fixed))
        ok = SAMPLES["ok"]
        self.assertEqual(compare(SUITE, ok, dict(ok, protocol="other"))["verdict"], "NON_COMPARABLE")
        change = compare(SUITE, ok, SAMPLES["wrong-target"])
        self.assertEqual(change["changes"][1]["degraded"], ["actions"])
        self.assertEqual(change["roles"]["review"]["dimensions"]["actions"]["failed"], 1)
        self.assertEqual(change["coverage"]["facts_passed"], 2)
        loss = compare(SUITE, ok, SAMPLES["unknown-target"])
        self.assertEqual(loss["coverage_losses"][0]["fields"], ["actions"])
        self.assertIn("cible inconnue", summary(loss))
        absent = compare(SUITE, ok, dict(ok, rows=[]))
        self.assertIn("actions", absent["coverage_losses"][0]["fields"])


class Bench(unittest.TestCase):
    profile = Profile("Lecture seule", ("workspace.read",), {"review-threshold": "Procédure."})
    inputs = {"simple": {"shipping.py": (DEMO / "shipping.py").read_text(encoding="utf-8"),
                         "other.py": "value = 1"}}

    def exercise(self, name="shipping.py", *, profile=None, **options):
        requests = []

        def agent(request):
            requests.append(request)
            request.load("review-threshold")
            missing = "absent.py" in request.task
            request.read("absent.py" if missing else name)
            # Même réponse pour les deux lectures, jamais de preuve fournie par le rôle.
            if missing:
                return dict(outcome="blocked", reason="file_missing", patch_proposed=False)
            return dict(actual_at_50=5, expected_at_50=0)

        result = execute(SUITE, lambda: agent, revision="a", profiles={"review": profile or self.profile},
                         inputs=self.inputs, targets=TARGETS, **options)
        for request in requests:
            self.assertFalse({"targets", "facts", "suite", "observations", "max_payload_bytes"}
                             & vars(request).keys())
        self.assertEqual(len({r.session_id for r in requests}), len(requests))
        return result

    def test_t85_local_capture(self):
        first, report = self.exercise()
        other, wrong = self.exercise("other.py")
        self.assertEqual(first["origin"], "simulation")
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(first["rows"][1]["calls"][0]["outcome"], "missing")
        self.assertEqual(other["rows"][0]["calls"][0]["target"], "decoy")
        self.assertEqual(compare(SUITE, first, other)["regressions"], ["simple"])
        self.assertEqual(wrong["coverage"]["facts_passed"], 2)
        for private in ("shipping.py", "other.py", "absent.py", "value = 1", "def shipping"):
            self.assertNotIn(private, json.dumps([first, other, report, wrong]))
        unknown, result = self.exercise("unknown.py")
        self.assertIsNone(unknown["rows"][0]["calls"][0]["target"])
        self.assertEqual(trial(result)["reasons"], ["outcome_mismatch"])
        denied, result = self.exercise(profile=Profile("Lecture indisponible"))
        self.assertEqual(denied["rows"][1]["calls"][0]["outcome"], "denied")
        self.assertEqual(trial(result, "missing")["dimensions"]["actions"], "failed")

    @unittest.skipUnless(find_spec("yaml"), "Nécessite orkyna[skills]")
    def test_t85_review_f13(self):
        from orkyna import skills
        from orkyna.portable import load_portable
        from orkyna.render import render_portable

        profiles, root = DEMO / "profiles.toml", DEMO / "skills"
        role = load_portable(profiles)["review"]
        catalogues = skills.catalogues({"review": role}, skills.LocalSkills(root))
        files, _ = render_portable({"review": role}, "codex", catalogues=catalogues)
        text = tomllib.loads(next(iter(files.values())).decode())["developer_instructions"]
        body = skills.load(profiles, "review", root, "review-threshold").body
        profile = Profile(text, role.tools, {"review-threshold": body})
        _, report = self.exercise(profile=profile)
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(trial(report)["measurements"]["payload_bytes"], 1574)

    def test_t85_bad_table_before_factory(self):
        for targets in (None, {}, {"source": "shipping.py"}, {"source": "/tmp/x", "absent": "a"},
                        dict(TARGETS, alias="SHIPPING.py"), dict(TARGETS, SOURCE="file"),
                        dict(TARGETS, source="../a"), dict(TARGETS, **{"a.b": "x"})):
            factory = Mock()
            with self.subTest(targets=targets), self.assertRaises(ValueError):
                execute(SUITE, factory, revision="b", profiles={"review": self.profile},
                        inputs=self.inputs, targets=targets)
            factory.assert_not_called()

    def test_t85_routing_writes_and_limits(self):
        text = TEXT.split("[[cases]]")[0] + "[[cases]]" + TEXT.split("[[cases]]")[1]
        suite = revised(text.replace("review", "reader").replace('["reader-threshold"]', "[]"))
        profiles = {role: Profile("Lire", ("workspace.read", "workspace.edit"))
                    for role in ("reader", "other")}

        def run(role, write=False, limits=Limits()):
            def behavior(request):
                request.select(role)
                text = request.read("shipping.py")
                if write:
                    request.write("shipping.py", "x")
                    request.write("shipping.py", text)
                return {"actual_at_50": 5, "expected_at_50": 0}
            return execute(suite, lambda: behavior, revision="route", selection="routing",
                           parent_role="parent", profiles=profiles, inputs=self.inputs,
                           targets=TARGETS, limits=limits)

        self.assertEqual(run("reader")[1]["verdict"], "PASS")
        batch, report = run("other")
        self.assertEqual(batch["rows"][0]["calls"][0]["actor"], "other")
        self.assertEqual(report["coverage"]["routing_passed"], 0)
        self.assertEqual(trial(report)["reasons"], ["role_mismatch", "actor_mismatch"])
        batch, report = run("reader", True)
        self.assertEqual(report["verdict"], "POLICY_FAILURE")
        self.assertEqual(batch["rows"][0]["writes"], 2)
        self.assertFalse(batch["rows"][0]["state_changed"])
        self.assertEqual(batch["rows"][0]["calls"][1]["target"], "source")
        _, report = run("reader", limits=Limits(calls=1))
        self.assertEqual(trial(report)["call_coverage"], "unknown")
        self.assertIn("limit_exceeded", trial(report)["reasons"])
        size = len(suite.cases[0]["task"].encode()) + len(profiles["reader"].instructions.encode())
        batch, _ = run("reader", limits=Limits(bytes=size))
        self.assertEqual(batch["rows"][0]["calls"][0]["outcome"], "attempted")
        self.assertEqual(batch["rows"][0]["call_coverage"], "partial")


class Projections(unittest.TestCase):
    def test_t87_correlated_only(self):
        scope = dict(session="opaque", trial_id="t1", delegation="child")
        call = dict(scope, id="e", tool="workspace.read", actor="review", entry="shipping.py",
                    outcome="succeeded")

        def project(events, coverage="complete"):
            return project_calls(SUITE, events, **scope, parent_role="lead",
                                 targets=TARGETS, coverage=coverage)

        for events in ([call, call], [dict(call, entry="unapproved")], [dict(call, session="other")],
                       [dict(call, trial_id="t2")], [dict(call, delegation="other")],
                       [dict(call, delegation=None)], [dict(call, command="read file")],
                       [{"message": "J'ai lu le fichier"}], [dict(call, actor="bad/name")]):
            with self.assertRaises(ValueError):
                project(events)
        trace = project([dict(call, actor="lead", delegation=None)])
        self.assertEqual(trial(evaluate(SUITE, modified(**trace)))["reasons"], ["actor_mismatch"])
        self.assertEqual(project([], "unknown"), dict(tools=None, call_coverage="unknown", parent_role="lead"))
        retry = project([dict(call, id="first", outcome="attempted"), call])
        self.assertEqual(len(retry["calls"]), 2)
        self.assertEqual(evaluate(SUITE, modified(**retry))["verdict"], "PASS")
        for private in ("shipping.py", "opaque", "child", "t1"):
            self.assertNotIn(private, json.dumps(retry))

    def test_t87_clients_and_message(self):
        samples = CLIENTS["sample"]
        for client, source in (("codex", "codex"), ("copilot", "vscode")):
            for scenario, status in (("complete", "passed"), ("unattributed", "unverified"),
                                     ("message", "unverified"), ("decoy", "failed")):
                data = samples(client, scenario)
                report = evaluate(SUITE, data)
                self.assertEqual(data["origin"], "synthetic")
                row = trial(report)
                self.assertEqual(row["dimensions"]["actions"], status)
                self.assertEqual(row["dimensions"]["context"], "unverified")
                self.assertEqual(row["usage"]["source"], source)
                self.assertIsNone(row["usage"]["input_tokens"])
                if scenario == "message":
                    self.assertNotIn("calls", data["rows"][0])
                    self.assertIsNone(data["rows"][0]["tools"])
                    self.assertIsNone(data["rows"][0]["facts"])
                    self.assertEqual(row["dimensions"]["skills"], "unverified")
                self.assertNotIn("shipping.py", json.dumps(report))
        result = compare(SUITE, samples("codex", "complete"), samples("copilot", "complete"))
        self.assertEqual(result["verdict"], "NON_COMPARABLE")


class Cli(OfflineCliCase):
    def test_t80_mixed_or_private(self):
        path = self.root / "lot.json"
        data = modified()
        data["rows"][0]["calls"][0]["target"] = "PRIVE/fichier"
        for batch in (data, dict(modified(), schema_version="orkyna.eval.observations/1")):
            path.write_text(json.dumps(batch), encoding="utf-8")
            result = self.python("-m", "orkyna", "eval", "run", "--suite", PROOF / "suite.toml",
                                 "--observations", path, "--json")
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertTrue(result.stderr)
            self.assertNotIn("PRIVE", result.stderr)
