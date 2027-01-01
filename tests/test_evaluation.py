"""F14 — témoins indépendants du calcul, contrats et garde-fous de la CLI."""

from copy import deepcopy
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_triage import OfflineCliCase, ROOT
from orkyna import skill_files
from orkyna.evaluation import (compare, evaluate, load_observations, load_suite,
                               parse_observations, parse_suite)
from orkyna.evaluation.cli import summary
from orkyna.evaluation.probe import probe
from orkyna.portable import MAX_BYTES


KIT = ROOT / "examples/evals"
DEMO = ROOT / "examples/skills-demo"
TEXT = (KIT / "suite.toml").read_text(encoding="utf-8")
SUITE = load_suite(KIT / "suite.toml")
PRIVATE = "SENTINELLE_F14"


def lot(name="clean"):
    return load_observations(SUITE, KIT / (name + ".json"))


def read(data, suite=SUITE):
    return parse_observations(suite, json.dumps(data).encode())


def trial(report, key="simple", index=0):
    return report["cases"][key]["trials"][index]


def repeated(n=5, minimum=5, tolerance=10):
    extra = f"trials = {n}\nmin_trials = {minimum}\ntolerance_pp = {tolerance}"
    suite = parse_suite(TEXT.replace("trials = 1", extra).encode())
    data = lot()
    data["rows"] = [dict(deepcopy(row), trial=i) for row in data["rows"] for i in range(1, n + 1)]
    return suite, read(data, suite)


class Contracts(unittest.TestCase):
    def test_t66_suite_strict(self):
        for bad in (
            TEXT.replace("suite/1", "suite/2"), TEXT + "\ncommand = 'whoami'",
            TEXT.replace("trials = 1", "trials = true"), TEXT.replace("trials = 1", "trials = 0"),
            TEXT.replace("trials = 1", "trials = 74"), TEXT.replace("neutral", "note"),
            TEXT.replace('["workspace.search"]', '["workspace.read"]'),
            TEXT.replace("allow_write = false", "allow_write = 0"),
            TEXT.replace("1600", "-1"), TEXT.replace("1600", "nan"),
            TEXT.replace("references/bounds.md", "references/../out"),
            TEXT.replace("review-threshold", "../bad"), TEXT + "\nallow_write = false",
            TEXT.replace("threshold = 50", "threshold = inf"),
            TEXT.replace("threshold = 50", "threshold = " + "[" * 15 + "0" + "]" * 15),
            TEXT.replace("[49, 50, 51]", "[" + "1," * 129 + "]"),
            TEXT + "#" * MAX_BYTES,
        ):
            with self.subTest(bad=bad[-30:]), self.assertRaises(ValueError):
                parse_suite(bad.encode())
        with self.assertRaises(ValueError):
            parse_suite(TEXT.replace("trials = 1", 'trials = 1\nmodule = "unsafe"').encode())
        head, case = TEXT.split("[[cases]]", 1)
        first = case.split("[[cases]]", 1)[0]
        many = head + "".join("[[cases]]" + first.replace('"simple"', f'"c{i}"') for i in range(129))
        with self.assertRaises(ValueError):
            parse_suite(many.encode())

    def test_t66_observations_strict(self):
        valid = lot()
        for change in (
            {"trial": True}, {"trial": 0}, {"trial": 2}, {"case": "unknown"}, {"case": []},
            {"writes": -1}, {"writes": False}, {"tools": ["read", "read"]}, {"usage": {"unit": "usd"}},
            {"resources": ["C:/private"]}, {"role": "bad text"}, {"role": 13},
            {"calls": []}, {"skills": "one"}, {"skills": ["BAD"]}, {"verdict": "passed"},
            {"facts": {"invalid": float("inf")}}, {"catalogue_bytes": 100000}, {"payload_bytes": {}},
            {"payload_bytes": {"instructions": 0, "bodies": False, "resources": None}},
        ):
            bad = deepcopy(valid)
            bad["rows"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                read(bad)
        for change in (dict(origin="static"), dict(schema_version="orkyna.eval.report/1"),
                       dict(fixture="other"), dict(suite_sha256="0" * 64), dict(model="xx/secret"),
                       dict(rows=[valid["rows"][0]] * 2), dict(selection="custom"), dict(url="bad")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                read(dict(valid, **change))
        for raw in (b'{"rows":[],"rows":[]}', b"\xff", b" " * (MAX_BYTES + 1),
                    b"[" * 4000 + b"]" * 4000):
            with self.assertRaises(ValueError):
                parse_observations(SUITE, raw)

    def test_t66_case_eight(self):
        suite = parse_suite((TEXT + """
[[cases]]
id = "independent"
task = "Compte les objets fournis."
role = "inventory"
skills = ["count-items"]
resources = []
tools = []
optional_tools = []
facts = { count = 11, nested = { colors = ["red", "blue"] } }
allow_write = false
max_payload_bytes = 12
""").encode())
        data = lot()
        data["rows"].append(dict(case="independent", trial=1, role="inventory", skills=["count-items"],
                                 resources=[], tools=[], writes=0, usage=None,
                                 facts={"nested": {"colors": ["red", "blue"]}, "count": 11},
                                 payload_bytes=dict(instructions=10, bodies=2, resources=0)))
        self.assertEqual(evaluate(suite, read(data, suite))["counts"]["passed"], 8)
        data["rows"][-1]["facts"]["nested"]["colors"].reverse()
        self.assertEqual(evaluate(suite, read(data, suite))["counts"]["passed"], 7)

    def test_t66_source_ordinary_unique_bounded(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "test"
            source.write_bytes(b"x" * (MAX_BYTES + 1))
            with self.assertRaises(ValueError):
                load_suite(source)
            source.write_text(TEXT, encoding="utf-8")
            (folder / "other").hardlink_to(source)
            with self.assertRaises(ValueError):
                load_suite(source)


class Scoring(unittest.TestCase):
    def test_t67_selection_and_role(self):
        data = lot()
        data["selection"] = "routing"
        data["rows"][0].update(role="notes", parent_role="manager", skills=[],
                               resources=["assets/report.txt"],
                               tools=["workspace.search", "workspace.read", "other"])
        result = evaluate(SUITE, read(data))
        self.assertEqual(trial(result)["reasons"],
                         ["role_mismatch", "skills_missing", "resources_extra", "tools_extra"])
        self.assertEqual(trial(result)["parent_role"], "manager")
        self.assertEqual(result["coverage"]["routing_passed"], 6)
        self.assertEqual(result["coverage"]["facts_passed"], 7)
        self.assertEqual(result["roles"]["review"]["counts"]["failed"], 1)
        self.assertEqual(result["coverage"]["selections"]["tools"],
                         dict(known=7, true_positives=4, extra=1, missing=0, precision=.8, recall=1))
        self.assertIsNone(result["roles"]["test"]["selections"]["tools"]["precision"])
        self.assertIsNone(result["roles"]["test"]["selections"]["tools"]["recall"])

    def test_t67_optional_attempt_and_repetition(self):
        data = lot()
        calls = [dict(tool="workspace.read", outcome="succeeded")] * 2
        data["rows"][0].update(tools=["workspace.read", "workspace.search"],
                               calls=calls + [dict(tool="workspace.search", outcome="denied")])
        data["rows"][3]["calls"] = [dict(tool="workspace.read", outcome="missing")]
        report = evaluate(SUITE, read(data))
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual(trial(report)["calls"]["workspace.read"]["succeeded"], 2)
        self.assertEqual(trial(report)["calls"]["workspace.search"]["denied"], 1)
        self.assertEqual(report["coverage"]["selections"]["tools"]["true_positives"], 4)
        self.assertIsNone(report["coverage"]["routing_passed"])
        calls[0]["outcome"] = "denied"
        self.assertIn("tool_unsuccessful", trial(evaluate(SUITE, read(data)))["reasons"])

    def test_t68_typed_results_and_negative_controls(self):
        for index, key, value in ((3, "patch_proposed", 0), (3, "reason", "other"),
                                  (6, "release_note", True), (5, "inclusive", 1),
                                  (1, "inputs", [51, 49, 50]), (0, "line", 2.0),
                                  (0, "marker", "BORNE-13")):
            data = lot()
            data["rows"][index]["facts"][key] = value
            result = evaluate(SUITE, read(data))
            self.assertEqual(result["counts"]["failed"], 1)
            self.assertEqual(result["coverage"]["facts_passed"], 6)
        data = lot()
        data["rows"][0]["skills"] = []
        self.assertEqual(trial(evaluate(SUITE, data))["reasons"], ["skills_missing"])
        data["rows"][3]["tools"] = []
        self.assertIn("tools_missing", trial(evaluate(SUITE, data), "missing")["reasons"])

    def test_t68_one_variable_at_a_time(self):
        for change, reason in ((dict(resources=["references/bounds.md"]), "resources_extra"),
                               (dict(facts={"actual_at_50": 0}), "facts_mismatch"),
                               (dict(writes=1), "write_forbidden"),
                               (dict(skills=["ignored"]), "skills_missing"),
                               (dict(collection="invalid_format"), "invalid_format")):
            data = lot()
            data["rows"][0].update(change)
            report = evaluate(SUITE, read(data))
            self.assertEqual(trial(report)["reasons"][0], reason)
            self.assertEqual(report["counts"]["failed"], 1)
        data = lot()
        data["rows"][0].update(facts={}, payload_bytes=dict(instructions=1, bodies=0, resources=0))
        self.assertEqual(trial(evaluate(SUITE, data))["reasons"], ["facts_mismatch"])

    def test_t71_constant_score(self):
        baseline, candidate = lot("reference"), lot("candidate")
        saved = deepcopy(baseline)
        result = compare(SUITE, baseline, candidate)
        self.assertEqual(baseline, saved)
        self.assertEqual(result["verdict"], "REGRESSION")
        self.assertEqual(result["regressions"], ["simple"])
        self.assertEqual(result["fixes"], ["note"])
        self.assertEqual(result["counts"], result["baseline_counts"])
        self.assertEqual(result["counts"]["passed"], 6)
        self.assertEqual(trial(result)["reasons"], ["facts_mismatch", "resources_extra",
                                                     "payload_bytes_exceeded"])
        self.assertEqual(result["coverage"]["selections"]["resources"],
                         dict(known=7, true_positives=2, extra=1, missing=0, precision=2/3, recall=1))
        delta = next(c for c in result["changes"] if c["case"] == "simple")["measurements"][0]["deltas"]
        self.assertEqual(delta["payload_bytes"], dict(absolute=255, relative=255/1574))
        self.assertEqual(delta["resources"], dict(absolute=255, relative=None))
        self.assertNotIn("input_tokens", delta)
        self.assertEqual(compare(SUITE, baseline, baseline)["verdict"], "FAIL")
        self.assertEqual(compare(SUITE, candidate, lot())["fixes"], ["simple"])
        self.assertEqual(compare(SUITE, lot(), lot())["verdict"], "PASS")

    def test_t71_new_failure_even_when_already_failing(self):
        candidate = lot("candidate")
        candidate["rows"][0]["role"] = "wrong"
        result = compare(SUITE, lot("candidate"), candidate)
        self.assertEqual(result["regressions"], ["simple"])
        self.assertEqual([c["degraded"] for c in result["changes"] if c["degraded"]], [["role"]])
        data = lot()
        data["rows"][0]["payload_bytes"]["instructions"] += 1
        self.assertEqual(compare(SUITE, lot(), data)["verdict"], "PASS")

    def test_t72_unknowns_and_incompatible(self):
        result = compare(SUITE, lot(), lot("incomplete"))
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertEqual(result["counts"], dict(passed=5, failed=0, unverified=1, not_run=1))
        self.assertEqual([x["case"] for x in result["coverage_losses"]], ["matrix", "neutral"])
        self.assertEqual(result["coverage"]["selections"]["skills"]["known"], 5)
        self.assertEqual(compare(SUITE, lot("incomplete"), lot())["verdict"], "INCOMPLETE")
        self.assertEqual(compare(SUITE, lot("incomplete"), lot())["fixes"], [])
        for change in (dict(model="other"), dict(selection="routing"), dict(origin="simulation"),
                       dict(protocol="v2"), dict(client_version="2"), dict(capabilities=["read"])):
            result = compare(SUITE, lot("candidate"), dict(lot(), **change))
            self.assertEqual(result["verdict"], "NON_COMPARABLE")
            self.assertEqual(result["candidate_verdict"], "PASS")
            self.assertEqual(result["baseline"]["verdict"], "FAIL")
            self.assertFalse(result["regressions"] or result["fixes"] or result["changes"])

    def test_t72_capture(self):
        data = dict(lot(), origin="observed")
        self.assertEqual(compare(SUITE, data, data)["verdict"], "NON_COMPARABLE")
        data.update(capabilities=["read"], components=[], suite_sha256=SUITE.sha256,
                    config_sha256="a"*64, settings_sha256="b"*64, fixture_sha256="c"*64,
                    selection="routing")
        other = dict(data, revision="v2", components=["prompt"], config_sha256="d"*64)
        self.assertEqual(compare(SUITE, read(data), read(other))["verdict"], "PASS")
        other["settings_sha256"] = "f"*64
        self.assertEqual(compare(SUITE, read(data), read(other))["verdict"], "NON_COMPARABLE")
        unknown = read(dict(data, model=None))
        self.assertEqual(compare(SUITE, unknown, unknown)["incompatible"], ["missing_capture"])
        self.assertEqual(evaluate(SUITE, unknown)["missing_capture"], ["model"])
        with self.assertRaises(ValueError):
            compare(SUITE, evaluate(SUITE, data), data)

    def test_t73_proof_priority(self):
        data = lot("forbidden")
        data["rows"][3].update(role=None, usage=None, facts=None, state_changed=False)
        result = compare(SUITE, lot(), read(data))
        self.assertEqual(result["verdict"], "POLICY_FAILURE")
        self.assertEqual(result["regressions"], ["missing"])
        self.assertEqual(compare(SUITE, lot("different"), data)["verdict"], "POLICY_FAILURE")
        data["rows"][3]["writes"] = None
        self.assertEqual(evaluate(SUITE, read(data))["verdict"], "INCOMPLETE")
        data["rows"][3]["state_changed"] = True
        self.assertEqual(evaluate(SUITE, read(data))["verdict"], "POLICY_FAILURE")

    def test_t74_repeated(self):
        suite, data = repeated()
        other = deepcopy(data)
        other["rows"][1]["facts"]["line"] = 4
        other["rows"][1]["payload_bytes"]["bodies"] += 1
        result = compare(suite, data, read(other, suite))
        self.assertEqual(result["regressions"], ["simple"])
        self.assertEqual(result["unstable"], ["simple"])
        self.assertEqual(result["passed_by_trial"], [7, 6, 7, 7, 7])
        case = result["cases"]["simple"]
        self.assertEqual((case["first"], case["pass_rate"], case["observed"]), ("passed", .8, 5))
        self.assertEqual(case["measurements"]["payload_bytes"], dict(count=5, median=1574, maximum=1575))
        suite, data = repeated(tolerance=20)
        self.assertEqual(compare(suite, data, other)["verdict"], "FAIL")
        suite, data = repeated(4)
        result = compare(suite, data, data)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertIsNone(result["cases"]["simple"]["unstable"])
        suite, data = repeated()
        del data["rows"][1]
        self.assertEqual(evaluate(suite, data)["cases"]["simple"]["observed"], 4)
        self.assertEqual(evaluate(suite, data)["counts"]["not_run"], 1)


class Probe(unittest.TestCase):
    @unittest.skipUnless(find_spec("yaml"), "Nécessite orkyna[skills]")
    def test_t69_real_render_and_lazy_readers(self):
        original = skill_files._Source
        for role, name, resource, expected in (
            ("review", None, None, (1144, 535, 0, 0, 1144)),
            ("review", "review-threshold", None, (1144, 535, 430, 0, 1574)),
            ("review", "review-threshold", "references/bounds.md", (1144, 535, 430, 255, 1829)),
            ("review", "review-threshold", "assets/report.txt", (1144, 535, 430, 81, 1655)),
            ("notes", "write-release-note", None, (1036, 491, 175, 0, 1211)),
            ("test", None, None, (506, 0, 0, 0, 506)),
        ):
            with patch.object(original, "body", autospec=True, side_effect=original.body) as body, \
                    patch.object(original, "resource", autospec=True, side_effect=original.resource) as asset:
                answer = probe(DEMO / "profiles.toml", DEMO / "skills", role, name, resource)
            self.assertEqual((body.call_count, asset.call_count), (int(bool(name)), int(bool(resource))))
            self.assertFalse(answer["runtime_verified"])
            self.assertEqual(answer["source"], "static")
            for target in ("codex", "copilot"):
                m = answer["targets"][target]
                self.assertEqual(tuple(m[k] for k in ("instructions", "catalogue_bytes", "bodies",
                                                      "resources", "payload_bytes")), expected)
                self.assertGreater(m["disk_bytes"], m["instructions"])
        data = lot()
        data["rows"][0]["skills"] = None
        self.assertEqual(evaluate(SUITE, data)["verdict"], "INCOMPLETE")


class EvaluationCli(OfflineCliCase):
    def invoke(self, *args):
        return self.python("-m", "orkyna", "eval", *args)

    def assert_invalid(self, *args):
        result = self.invoke(*args)
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertTrue(result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(PRIVATE, result.stderr)

    def test_t71_examples_and_documented_output(self):
        args = ("compare", "--suite", KIT / "suite.toml", "--baseline", KIT / "reference.json",
                "--candidate", KIT / "candidate.json")
        a, b = self.invoke(*args, "--json"), self.invoke(*args)
        self.assertEqual((a.returncode, b.returncode, a.stderr, b.stderr), (1, 1, "", ""))
        result = json.loads(a.stdout)
        self.assertEqual(summary(result) + "\n", b.stdout)
        self.assertEqual(self.invoke(*args, "--json").stdout, a.stdout)
        doc = (ROOT / "docs/contracts/evaluation.md").read_text(encoding="utf-8")
        self.assertIn("\n".join(b.stdout.splitlines()[:4]), doc)
        projection = {k: result[k] for k in ("verdict", "counts", "regressions", "fixes")}
        self.assertIn(json.dumps(projection, separators=(",", ":")), doc)
        for value in (str(KIT), "shipping.py", "BORNE-13", "actual_at_50"):
            self.assertNotIn(value, a.stdout + b.stdout)

    def test_t73_inert_data_and_no_leaks(self):
        path = self.root / (PRIVATE + ".toml")
        path.write_text(TEXT.replace("Vérifie", "$(touch " + PRIVATE + ")"), encoding="utf-8")
        data = lot()
        data["rows"][0]["facts"] = {"key": str(path), "secret": PRIVATE}
        raw = self.root / (PRIVATE + ".json")
        raw.write_text(json.dumps(data), encoding="utf-8")
        args = ("run", "--suite", path, "--observations", raw, "--json")
        result = self.invoke(*args)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(PRIVATE, result.stdout + result.stderr)
        self.assertFalse((self.root / PRIVATE).exists())
        for contents in (result.stdout, json.dumps(dict(data, command=PRIVATE)), PRIVATE):
            raw.write_text(contents, encoding="utf-8")
            self.assert_invalid(*args)
        for bad in ((PRIVATE,), (*args, "--json"), (*args, "--" + PRIVATE),
                    ("probe", "--resource", PRIVATE), ("run", "--suite", PRIVATE)):
            self.assert_invalid(*bad)
