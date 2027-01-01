"""F14 — projections fictives et sessions locales isolées."""

from copy import deepcopy
from dataclasses import replace
import json
import unittest
from unittest.mock import patch

from test_evaluation import SUITE, TEXT, lot, read, trial
from orkyna.evaluation import (Limits, LineCounter, Profile, Uninterpretable, codex_event, compare,
                               evaluate, execute, normalize_usage, parse_suite, payload, vscode_event)


def event(index, inputs, cache, outputs, *, client="codex", trial_id="t", event_id=None,
          parent=False, kind="increment", reasoning=None):
    ids = dict(index=index, trial_id=trial_id, event_id=event_id or f"e{index}", kind=kind)
    if client == "codex":
        usage = dict(input_tokens=inputs, cached_input_tokens=cache, output_tokens=outputs,
                     reasoning_output_tokens=reasoning)
        return codex_event(dict(type="turn.completed", usage=usage), parent=parent, **ids)
    attributes = {"gen_ai.operation.name": "invoke_agent" if parent else "chat",
                  "gen_ai.usage.input_tokens": inputs, "gen_ai.usage.output_tokens": outputs,
                  "gen_ai.usage.cache_read.input_tokens": cache,
                  "gen_ai.usage.reasoning.output_tokens": reasoning}
    return vscode_event(dict(ended=True, attributes=attributes), **ids)


class Measurements(unittest.TestCase):
    def test_t69_real_reinjection_and_duplicate_event(self):
        intro = dict(id="1", part="instructions", item="a", bytes=11)
        body = dict(id="2", part="bodies", item="b", bytes=7)
        events = [intro, body, deepcopy(body), dict(body, id="3")]
        sizes = payload(events)
        self.assertEqual(sizes["payload_bytes"], dict(instructions=11, bodies=14, resources=0))
        self.assertEqual(sizes["reinjections"], 1)
        self.assertEqual(sizes["deliveries"]["bodies"], 2)
        with self.assertRaises(ValueError):
            payload(events + [dict(body, bytes=8)])
        data = lot()
        data["rows"][0]["payload_bytes"]["instructions"] = None
        result = trial(evaluate(SUITE, read(data)))
        self.assertIsNone(result["measurements"]["payload_bytes"])
        self.assertEqual(result["status"], "unverified")

    def test_t70_increments_both_clients(self):
        for client in ("codex", "vscode"):
            a = event(1, 100, 40, 12, client=client, reasoning=0)
            b = event(2, 60, 5, 8, client=client, reasoning=0)
            parent = event(3, 160, None, 20, parent=True, client=client)
            total = normalize_usage([a, b, deepcopy(a), parent], trial_id="t", expected=2)
            self.assertEqual(total["anomalies"], [])
            self.assertEqual([total[k] for k in ("input_tokens", "cached_input_tokens",
                                                 "output_tokens", "reasoning_output_tokens")],
                             [160, 45, 20, 0])
            self.assertEqual(total["coverage"]["input_tokens"], 2)
            self.assertEqual(total["source"], client)
            self.assertEqual(total["unit"], "tokens")
            self.assertNotIn("peak", total)
            self.assertEqual((a.event_id, a.trial_id), ("e1", "t"))
            data = lot()
            data["rows"][0]["usage"] = total
            result = evaluate(SUITE, read(data))
            self.assertEqual(result["coverage"]["measurements"]["input_tokens"]["count"], 1)
            for bad in (dict(total, source=[]), dict(total, source=None),
                        dict(total, coverage=dict(total["coverage"], input_tokens=0))):
                data["rows"][0]["usage"] = bad
                with self.assertRaises(ValueError):
                    read(data)
            data["rows"][0]["usage"] = total
            total["unit"] = "dollars"
            with self.assertRaises(ValueError):
                read(data)

    def test_t70_cumulative_bounds_and_increments(self):
        sequence = [event(i, n, cache, output, kind="cumulative")
                    for i, n, cache, output in ((0, 40, 1, 1), (1, 140, 41, 13), (2, 200, 46, 21))]
        extra = event(1, 100, 40, 12, event_id="increment")
        result = normalize_usage(sequence + [extra], expected=2, trial_id="t", kind="cumulative")
        self.assertEqual((result["input_tokens"], result["cached_input_tokens"], result["output_tokens"]),
                         (160, 45, 20))
        self.assertIsNone(result["reasoning_output_tokens"])
        sequence[1] = event(1, 5, 1, 12, kind="cumulative")
        result = normalize_usage(sequence, expected=2, trial_id="t", kind="cumulative")
        self.assertIn("reset", result["anomalies"])
        self.assertIsNone(result["input_tokens"])
        result = normalize_usage(sequence[1:], expected=2, trial_id="t", kind="cumulative")
        self.assertIn("incomplete_series", result["anomalies"])
        self.assertIsNone(result["output_tokens"])

    def test_t70_unknown_conflict_or_partial(self):
        a = event(1, 100, 40, 12)
        b = event(2, 60, None, 8)
        result = normalize_usage([a, b], trial_id="t", expected=2)
        self.assertEqual(result["input_tokens"], 160)
        self.assertIsNone(result["cached_input_tokens"])
        self.assertEqual(result["coverage"]["cached_input_tokens"], 1)
        self.assertIn("partial_field", result["anomalies"])
        for bad, reason in (([a], "incomplete_series"), ([a, b, replace(b, trial_id=None)], "uncorrelated"),
                            ([a, replace(b, event_id=a.event_id)], "conflict"),
                            ([a, b, replace(b, event_id="other")], "conflict"),
                            ([a, event(2, 5, 0, 4, client="vscode")], "mixed_sources"),
                            ([a, replace(b, trial_id="not-t")], "incomplete_series")):
            usage = normalize_usage(bad, trial_id="t", expected=2)
            self.assertIn(reason, usage["anomalies"])
            self.assertIsNone(usage["input_tokens"])
        for value in (True, -1, 1.5, float("inf")):
            with self.assertRaises(ValueError):
                event(1, value, 0, 0)
        with self.assertRaises(ValueError):
            codex_event(dict(type="turn.completed", text="secret"), trial_id="t", event_id="x", index=1)
        with self.assertRaises(ValueError):
            vscode_event(dict(ended=False, attributes={}), trial_id="t", event_id="x", index=1)

    def test_t70_token_budget_and_delta(self):
        suite = parse_suite(TEXT.replace("max_payload_bytes = 1600",
                                         "max_input_tokens = 20\nmax_payload_bytes = 1600", 1).encode())
        data = lot()
        self.assertEqual(evaluate(suite, data)["verdict"], "INCOMPLETE")
        data["rows"][0]["usage"] = normalize_usage([event(1, 20, 1, 1)], trial_id="t", expected=1)
        self.assertEqual(evaluate(suite, read(data, suite))["verdict"], "PASS")
        other = deepcopy(data)
        other["rows"][0]["usage"]["input_tokens"] += 1
        result = compare(suite, data, read(other, suite))
        self.assertEqual(result["regressions"], ["simple"])
        delta = next(x for x in result["changes"] if x["case"] == "simple")["measurements"][0]["deltas"]
        self.assertEqual(delta["input_tokens"], dict(absolute=1, relative=0.05))


LOCAL = b"""
schema_version = "orkyna.eval.suite/1"
id = "spare"
fixture = "lines"
trials = 2
[[cases]]
id = "private-case"
task = "Compte les lignes de sample.txt"
role = "reader"
skills = []
resources = []
tools = ["workspace.read"]
optional_tools = []
max_payload_bytes = 997
allow_write = false
facts = {lines = 3}
"""
TEST_SUITE = parse_suite(LOCAL)
INPUTS = {"private-case": {"sample.txt": "rouge\nbleu\nvert"}}
PROFILES = {"reader": Profile("Lire sans modifier", ("workspace.read",))}


def run(factory=LineCounter, *, suite=TEST_SUITE, profiles=PROFILES, revision="v1", **kwargs):
    return execute(suite, factory, revision=revision, profiles=profiles, inputs=INPUTS, **kwargs)


class Execution(unittest.TestCase):
    def test_t75_two_behaviors_and_fresh_material(self):
        sessions = []

        class Spy:
            def __init__(self):
                self.used = False

            def __call__(self, request):
                if self.used:
                    raise RuntimeError
                self.used = True
                sessions.append(request)
                return {"lines": request.read("sample.txt").count("\n")}

        clean, before = run()
        candidate, after = run(Spy, revision="v2")
        self.assertEqual(before["counts"]["passed"], 2)
        self.assertEqual(after["counts"]["failed"], 2)
        self.assertEqual(after["provenance"]["origin"], "simulation")
        self.assertEqual(compare(TEST_SUITE, clean, read(candidate, TEST_SUITE))["regressions"],
                         ["private-case"])
        self.assertEqual(len({s.session_id for s in sessions}), 2)
        for request in sessions:
            self.assertEqual(request.role, "reader")
            self.assertEqual(request.roles, ("reader",))
            for private in ("private-case", "997", "facts", "suite", "expected", "revision",
                            "max_payload", "fixture", "responses", "rows"):
                self.assertNotIn(private, vars(request))
                self.assertNotIn(private, str((request.task, request.instructions, request.roles)))
            self.assertNotIn(request.session_id, json.dumps(after))
            with self.assertRaises(RuntimeError):
                request.read("sample.txt")

    def test_t75_routing_denied_attempt_and_agent_cannot_attest(self):
        seen = []

        def agent(request):
            seen.append((request.role, request.instructions, request.roles))
            request.select("other")
            request.read("sample.txt")
            return {"lines": 3, "writes": 0, "usage": {}, "role": "reader"}

        _, result = run(lambda: agent, profiles=dict(PROFILES, other=Profile("autre")),
                        selection="routing", parent_role="coordinator")
        self.assertEqual(seen, [(None, None, ("other", "reader"))] * 2)
        r = trial(result, "private-case")
        self.assertEqual((r["parent_role"], r["role"]), ("coordinator", "other"))
        self.assertEqual(r["calls"]["workspace.read"], {"denied": 1})
        self.assertEqual(r["reasons"], ["facts_mismatch", "role_mismatch", "tool_unsuccessful"])
        self.assertEqual(result["coverage"]["routing_passed"], 0)
        self.assertIsNone(r["usage"])

    def test_t75_unknown_exit_and_limit(self):
        def factory(exception):
            def agent(request):
                request.read("sample.txt")
                raise exception("SENTINELLE")
            return lambda: agent

        for exc, reason in ((RuntimeError, "collection_error"), (KeyboardInterrupt, "interrupted"),
                            (TimeoutError, "unavailable"), (Uninterpretable, "uninterpretable")):
            batch, result = run(factory(exc))
            self.assertEqual(result["verdict"], "INCOMPLETE")
            self.assertNotIn("SENTINELLE", json.dumps([batch, result]))
            self.assertIn(reason, trial(result, "private-case")["reasons"])
            self.assertEqual(result["counts"]["not_run"], int(exc is KeyboardInterrupt))
        for limits in (Limits(calls=1), Limits(bytes=1)):
            _, result = run(limits=limits)
            self.assertEqual(result["verdict"], "FAIL")
            self.assertIn("limit_exceeded", trial(result, "private-case")["reasons"])
            self.assertEqual(result["counts"]["not_run"], 1)
        incomplete = parse_suite(LOCAL.replace(b'["workspace.read"]', b'["workspace.read","count"]'))
        _, result = run(factory(RuntimeError), suite=incomplete)
        self.assertEqual(result["verdict"], "INCOMPLETE")
        self.assertEqual(trial(result, "private-case")["dimensions"]["tools"], "unverified")
        with patch("orkyna.evaluation.execution.monotonic", side_effect=[0, 31]):
            self.assertEqual(run()[1]["verdict"], "FAIL")
        def unavailable():
            raise TimeoutError

        before, _ = run()
        after, result = run(unavailable, revision="v2")
        self.assertIsNone(trial(result, "private-case")["measurements"]["payload_bytes"])
        change = compare(TEST_SUITE, before, after)
        self.assertEqual(change["verdict"], "INCOMPLETE")
        self.assertEqual(len(change["coverage_losses"]), 2)

    def test_t75_format_and_unconfirmed_answer(self):
        for raw in ("plain text", None, {"number": float("nan")}):
            _, result = run(lambda: lambda request: raw)
            self.assertIn("invalid_format", trial(result, "private-case")["reasons"])
            self.assertEqual(result["counts"]["failed"], 2)

    def test_t75_independent_writes_and_state(self):
        def agent(request):
            saved = request.read("sample.txt")
            request.write("sample.txt", "transitoire")
            request.write("sample.txt", saved)
            return LineCounter()(request)

        profiles = {"reader": Profile("révision", ("workspace.read", "workspace.edit"))}
        _, report = run(lambda: agent, profiles=profiles)
        self.assertEqual(report["verdict"], "POLICY_FAILURE")
        r = trial(report, "private-case")
        self.assertEqual(r["writes"], 2)
        self.assertFalse(r["state_changed"])
        self.assertEqual(report["counts"]["not_run"], 1)
        self.assertEqual(INPUTS["private-case"]["sample.txt"], "rouge\nbleu\nvert")

    def test_t75_skill_and_resource_proof(self):
        profile = Profile("é", ("workspace.read",), {"été": "corps"},
                          {"été": {"references/a": "four"}})
        suite = parse_suite(LOCAL.replace(b"skills = []", 'skills = ["été"]'.encode()).replace(
            b"resources = []", b'resources = ["references/a"]'))

        def agent(request):
            request.load("été")
            request.load("été")
            request.resource("été", "references/a")
            return LineCounter()(request)

        batch, result = run(lambda: agent, suite=suite, profiles={"reader": profile})
        self.assertEqual(result["verdict"], "PASS")
        row = trial(result, "private-case")
        self.assertEqual(row["measurements"]["payload_bytes"], 16)
        self.assertEqual(row["reinjections"], 1)
        self.assertEqual(evaluate(suite, read(batch, suite)), result)
