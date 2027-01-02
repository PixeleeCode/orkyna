"""T92 à T101. L'hôte injecté peut modifier ses observations entre deux envois."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import timedelta
from importlib.util import find_spec
import json
from pathlib import Path
import tempfile
import unittest

from orkyna.evaluation import codex_event, normalize_usage
from orkyna.workflow import Fact, GroupState, Orchestrator, Receipt, decide_group, load_workflow
from orkyna.workflow.simulation import NOW, load_fixture, simulate


ROOT = Path(__file__).resolve().parents[1]
DUO = ROOT / "examples/workflow"
PLAN = (DUO / "workflow.toml").read_text(encoding="utf-8")
PROFILES = (DUO / "profiles.toml").read_text(encoding="utf-8")
WORKFLOW = load_workflow(DUO / "workflow.toml", DUO / "profiles.toml")
FIXTURE = load_fixture(WORKFLOW, DUO / "simulation.json")
CHAIN = PLAN.replace('targets = ["policy"]\ndepends = []', 'targets = ["policy"]\ndepends = ["inspect"]')
COLLECT = PLAN.split("[summary]")[0] + '[summary]\nkind = "collect"\n'


def compile_plan(plan, profiles=PROFILES, root=None):
    with tempfile.TemporaryDirectory() as folder:
        path, roles = Path(folder) / "p.toml", Path(folder) / "roles.toml"
        path.write_text(plan, encoding="utf-8")
        roles.write_text(profiles, encoding="utf-8")
        return load_workflow(path, roles, root)


class Host:
    def __init__(self, workflow=WORKFLOW, session=FIXTURE.session):
        self.now, self.session = NOW, replace(session, granted_tasks=None)
        self.state = GroupState(workflow, session.context.scope, {n: n for n in workflow.targets})
        self.sent, self.stops = [], []
        self.after = lambda: None
        self.resume()

    def resume(self):
        self.driver = Orchestrator(self.state, self, lambda: self.session, lambda: self.now)

    def context(self, **changes):
        self.session = replace(self.session, context=replace(self.session.context, **changes))

    def caps(self, **changes):
        self.session = replace(self.session, capabilities=replace(self.session.capabilities, **changes))

    def version(self, target, version):
        self.session = replace(self.session, facts=tuple(
            replace(f, version=version) if f.resource == target else f for f in self.session.facts))

    def submit(self, route, mission):
        assert self.state.entries[route.attempt].route == route
        self.sent.append((route, mission))
        return self.after()

    def request_stop(self, route):
        self.stops.append(route)

    def reply(self, index, **changes):
        route = self.sent[index][0]
        answer, evidence = deepcopy(FIXTURE.replies.get(route.task, FIXTURE.replies["inspect"]))
        return Receipt(route, answer, replace(evidence, **changes))

    def finish(self, index, **changes):
        self.driver.receive(self.reply(index, **changes))

    def run(self):
        self.driver.advance()
        return self.driver.report()


class Plans(unittest.TestCase):
    def test_t92_rejects_case_collisions_in_problem_and_result_contract(self):
        for text in (PLAN.replace('role = "test"', 'role = "test"\nproblem = "Shipping"'),
                     COLLECT.replace('criterion = "series"', 'criterion = "facts"\nfields = ["n", "N"]'),
                     PLAN.replace('role = "test"', 'role = "test"\ndeliverable = "A"')
                         .replace('role = "review"', 'role = "review"\ndeliverable = "a"')):
            with self.assertRaises(ValueError):
                compile_plan(text)

    def test_t92_inspection_graph_and_aliases(self):
        plan = WORKFLOW.inspect()
        self.assertEqual((plan["layers"], plan["launches"], plan["runtime_verified"]),
                         ([["inspect", "tests"]], 0, False))
        self.assertEqual(compile_plan(CHAIN).inspect()["layers"], [["inspect"], ["tests"]])
        first = PLAN[PLAN.index("[[tasks]]"):PLAN.index("[[tasks]]", PLAN.index("[[tasks]]") + 1)]
        duplicate = first.replace('"inspect"', '"other"')
        more = PLAN.replace("[summary]", duplicate + "[summary]")
        self.assertEqual(compile_plan(more).plan.aliases, (("other", "inspect"),))
        separate = more.replace('id = "other"', 'id = "other"\ndeliverable = "second"')
        self.assertEqual(len(compile_plan(separate).plan.tasks), 3)
        ordered = more.replace('id = "other"', 'id = "other"\ndistinct_from = ["inspect"]')
        self.assertEqual(compile_plan(ordered).inspect()["layers"], [["inspect", "tests"], ["other"]])
        self.assertEqual(compile_plan(PLAN.replace("max_parallel = 2", "")).max_parallel, 1)

    def test_t92_closed_contract(self):
        for text in (
            CHAIN.replace("depends = []", 'depends = ["tests"]'),
            PLAN.replace("depends = []", 'depends = ["ghost"]'),
            PLAN.replace("budget = 5", "budget = true"), PLAN.replace("max_parallel = 2", "max_parallel = 3"),
            PLAN.replace("max_launches = 3", "max_launches = 129"),
            PLAN.replace('role = "test"', 'role = "absent"'),
            PLAN.replace('id = "tests"', 'id = "INSPECT"'),
            PLAN.replace('role = "test"', 'role = "test"\ncommand = "private"'),
            PLAN.replace("workspace.read", "workspace.edit"), PLAN.replace('"policy"', '"../private"'),
            PLAN.replace('"policy"', '"Source"'), PLAN.replace("series\"", "invalid\""),
            PLAN.replace("budget = 5", "url = 'https://example.invalid'"),
            PLAN.replace("distinct_actors = true", "distinct_actors = 1"),
            PLAN.replace("budget = 5", "budget = " + "[" * 20 + "1" + "]" * 20),
            PLAN.replace('"policy"', ', '.join('"n' + str(i) + '"' for i in range(129))),
            PLAN + "#" * 262144,
        ):
            with self.subTest(text=text[:80]), self.assertRaisesRegex(ValueError, "^invalid_workflow$"):
                compile_plan(text)
        for roles in (PROFILES.replace("collaborative", "mentor"), PROFILES.replace("read", "edit"),
                      PROFILES.replace("workspace.read", "workspace.search")):
            with self.assertRaises(ValueError):
                compile_plan(PLAN, roles)

    def test_t92_catalogue_is_not_activation(self):
        roles = PROFILES.replace("schema_version = 2", "schema_version = 3").replace(
            "[roles.review]", '[roles.review]\noptional_skills = ["absent"]')
        with self.assertRaises(ValueError):
            compile_plan(PLAN, roles)
        root = ROOT / "examples/skills-demo/skills"
        task = compile_plan(PLAN, roles, root).inspect()["tasks"][0]
        self.assertEqual((task["skills_missing"], task["skills_active"]), (["absent"], []))
        with self.assertRaises(ValueError):
            compile_plan(PLAN, roles.replace("optional_skills", "required_skills"), root)
        if find_spec("yaml"):
            roles = roles.replace('optional_skills = ["absent"]', 'required_skills = ["review-threshold"]')
            wf = compile_plan(PLAN, roles, root)
            task = wf.inspect()["tasks"][0]
            self.assertEqual(task["skills_available"], ["review-threshold"])
            self.assertFalse(task["skills_active"])
            host = Host(wf)
            host.run()
            self.assertEqual(host.sent[0][1].skills, ("review-threshold",))
            self.assertFalse(host.sent[1][1].skills)
            self.assertNotIn("references/bounds.md", host.sent[0][1].instructions)

    def test_t92_collect_and_search(self):
        plan = COLLECT.split("[[tasks]]")[0] + '''
[[tasks]]
id = "count"
role = "audit"
operation = "workspace.search"
targets = ["docs"]
criterion = "facts"
fields = ["lines", "found"]
[summary]
kind = "collect"
'''
        workflow = compile_plan(plan, PROFILES.replace("review", "audit").replace("workspace.read", "workspace.search"))
        session = FIXTURE.session
        context = replace(session.context, rules=(replace(session.context.rules[0], roles=("audit",),
                                                          operation="workspace.search"),),
                          mandates=(replace(session.context.mandates[0], resources=("docs",),
                                            operations=("workspace.search",)),))
        offer = replace(session.capabilities.offers[0], role="audit", limits=("docs",),
                        operation="workspace.search")
        h = Host(workflow, replace(session, context=context, facts=(Fact("docs", "1"),),
                                  capabilities=replace(session.capabilities, offers=(offer,))))
        h.run()
        receipt = h.reply(0, calls=[dict(tool="workspace.search", actor="audit", target="docs",
                                         outcome="succeeded")])
        answer = dict(lines=10, found=True)
        h.driver.receive(replace(receipt, answer=answer))
        self.assertEqual(h.run()["summary"], {"results": {"count": answer}})


class Authority(unittest.TestCase):
    def test_t93_free_the_only_actor_of_the_other_required_role(self):
        for plan in (PLAN, CHAIN):
            h = Host(compile_plan(plan))
            reader, tester = h.session.capabilities.offers
            h.caps(offers=(reader, replace(reader, actor="z"), replace(tester, actor=reader.actor)))
            h.run()
            self.assertEqual(h.sent[0][0].actor, "z")
            h.finish(0)
            h.run()
            self.assertEqual(h.sent[1][0].actor, reader.actor)
            h.finish(1)
            self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t95_ordering_alone_never_exposes_parent_answer(self):
        for plan, expected in ((PLAN, {}), (CHAIN, {"inspect": FIXTURE.replies["inspect"][0]})):
            text = plan.replace('role = "test"', 'role = "test"\ndistinct_from = ["inspect"]\ndeliverable = "report"')
            h = Host(compile_plan(text))
            self.assertEqual(h.run()["launches"], 1)
            h.finish(0)
            h.run()
            route, mission = h.sent[1]
            self.assertEqual(route.parents, (h.sent[0][0].attempt,))
            self.assertEqual(mission.dependencies, expected)
            self.assertEqual(mission.deliverable, "report")
            self.assertEqual(h.state.workflow.inspect()["tasks"][1]["deliverable"], "report")

    def test_t93_grant_for_one_task_on_shared_immutable_input(self):
        workflow = compile_plan(PLAN.replace('"policy"', '"source"'))
        data = json.loads((DUO / "simulation.json").read_bytes())
        del data["versions"]["policy"]
        data["replies"]["tests"]["calls"][0]["target"] = "source"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "fixture.json"
            for grants, verdict, peak in ((["inspect"], "BLOCKED", 1), (["inspect", "tests"], "COMPLETE", 2)):
                path.write_text(json.dumps(dict(data, grants=grants)), encoding="utf-8")
                report = simulate(workflow, load_fixture(workflow, path))
                self.assertEqual((report["verdict"], report["peak_in_flight"]), (verdict, peak))
                self.assertEqual(report["launch_order"], grants)

    def test_t93_intersection(self):
        for deny in (
            lambda h: h.caps(delegate=False), lambda h: h.context(mandates=()),
            lambda h: h.caps(offers=()), lambda h: h.context(mode="mentor"),
            lambda h: h.context(mode="autonomous"), lambda h: h.context(rules=()),
            lambda h: h.caps(session="different"), lambda h: h.context(denied=("workspace.read",)),
            lambda h: h.caps(offers=tuple(replace(o, local=True) for o in h.session.capabilities.offers)),
            lambda h: h.caps(offers=tuple(replace(o, limits=("other",)) for o in h.session.capabilities.offers)),
            lambda h: h.context(mandates=tuple(replace(m, request=False) for m in h.session.context.mandates)),
        ):
            h = Host()
            deny(h)
            self.assertEqual((h.run()["verdict"], len(h.sent)), ("BLOCKED", 0))
        h = Host()
        h.caps(offers=tuple(replace(o, actor="same") for o in h.session.capabilities.offers))
        h.run()
        h.finish(0)
        self.assertEqual((h.run()["verdict"], len(h.sent)), ("BLOCKED", 1))

    def test_t93_independent_of_author(self):
        h = Host(compile_plan(PLAN.replace('cycle = "review"', 'cycle = "review"\nindependent = true')))
        h.session = replace(h.session, facts=(Fact("source", "1", "reader-A"), Fact("policy", "1")))
        self.assertEqual(h.run()["launch_order"], ["tests"])
        h.session = replace(h.session, facts=(Fact("source", "1", "writer"), Fact("policy", "1")))
        self.assertEqual(h.run()["launch_order"], ["tests", "inspect"])

    def test_t93_recheck_before_second_submit(self):
        h = Host()
        h.after = lambda: h.caps(delegate=False)
        self.assertEqual(h.run()["launches"], 1)
        self.assertEqual(h.run()["verdict"], "INCOMPLETE")

    def test_t94_synchronous_and_concurrent_callbacks(self):
        h = Host()
        h.after = lambda: h.reply(-1)
        report = h.run()
        self.assertEqual((report["peak_in_flight"], report["cost"]), (1, 5))
        h = Host()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: h.driver.advance(), range(8)))
            self.assertEqual(len(h.sent), 2)
            list(pool.map(h.finish, [1, 0, 0, 1]))
        self.assertEqual((h.run()["verdict"], h.run()["cost"]), ("COMPLETE", 5))
        self.assertEqual(len(h.state.returned), 2)

    def test_t95_dependencies_and_private_missions(self):
        h = Host(compile_plan(CHAIN))
        self.assertEqual(h.run()["launch_order"], ["inspect"])
        self.assertEqual(h.sent[0][1].dependencies, {})
        h.finish(0, calls=[])
        self.assertEqual((h.run()["launches"], h.run()["verdict"]), (1, "FAILED"))
        h = Host(compile_plan(CHAIN))
        h.run()
        h.finish(0)
        self.assertEqual(h.run()["launch_order"], ["inspect", "tests"])
        route, mission = h.sent[1]
        self.assertEqual(route.parents, (h.sent[0][0].attempt,))
        self.assertEqual(mission.dependencies, {"inspect": FIXTURE.replies["inspect"][0]})
        mission.dependencies["inspect"].clear()
        h.finish(1)
        self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t95_optional_predecessor_becomes_required(self):
        text = COLLECT.replace('cycle = "review"', 'cycle = "review"\nrequired = false')
        text = text.replace('targets = ["policy"]\ndepends = []', 'targets = ["policy"]\ndepends = ["inspect"]')
        h = Host(compile_plan(text))
        h.caps(offers=h.session.capabilities.offers[1:])
        report = h.run()
        self.assertEqual((report["launches"], report["verdict"]), (0, "BLOCKED"))
        self.assertTrue(all(b["required"] for b in report["branches"]))

    def test_t95_same_actor_can_only_work_in_series(self):
        h = Host(compile_plan(PLAN.replace("distinct_actors = true", "distinct_actors = false")))
        h.caps(offers=tuple(replace(o, actor="same") for o in h.session.capabilities.offers))
        self.assertEqual(h.run()["launch_order"], ["inspect"])
        h.finish(0)
        self.assertEqual(h.run()["launch_order"], ["inspect", "tests"])
        h.finish(1)
        self.assertEqual((h.run()["peak_in_flight"], h.run()["verdict"]), (1, "COMPLETE"))

    def test_t95_third_waits_and_optional_can_be_skipped(self):
        extra = '''
[[tasks]]
id = "third"
role = "review"
operation = "workspace.read"
targets = ["source"]
criterion = "series"
required = false
deliverable = "another"
'''
        workflow = compile_plan(COLLECT.replace("[summary]", extra + "[summary]").replace("budget = 5", "budget = 9"))
        h = Host(workflow)
        self.assertEqual(len(h.run()["reservations"]), 2)
        h.finish(0)
        h.finish(1)
        self.assertEqual(h.run()["verdict"], "COMPLETE")
        self.assertEqual(len(h.sent), 2)
        h = Host(workflow)
        offers = h.session.capabilities.offers
        h.caps(offers=offers + (replace(offers[0], actor="reader-Z"),))
        self.assertEqual(h.run()["launch_order"], ["inspect", "tests"])
        h.finish(1)
        self.assertEqual(h.run()["launch_order"], ["inspect", "tests", "third"])
        h.finish(0)
        h.finish(2)
        self.assertEqual(h.run()["peak_in_flight"], 2)
        self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t96_reservations_release_only_measured_credit(self):
        for cost, launches, verdict, total in ((3, 1, "BLOCKED", 3), (2, 2, "COMPLETE", 4),
                                                (None, 1, "INCOMPLETE", None)):
            h = Host()
            h.context(budget=4)
            self.assertEqual(list(h.run()["reservations"].values()), [3])
            h.finish(0, cost=cost)
            self.assertEqual(h.run()["launches"], launches)
            if launches == 2:
                h.finish(1)
            report = h.run()
            self.assertEqual((report["verdict"], report["cost"], report["peak_in_flight"]),
                             (verdict, total, 1))

    def test_t96_a_cheaper_offer_can_leave_room_for_the_second_reader(self):
        h = Host()
        h.context(budget=4)
        first, second = h.session.capabilities.offers
        h.caps(offers=(first, second, replace(first, actor="z", cost_bound=2)))
        report = h.run()
        self.assertEqual((report["peak_in_flight"], h.sent[0][0].actor), (2, "z"))
        self.assertEqual(sum(report["reservations"].values()), 4)
        h.finish(0, cost=2)
        h.finish(1)
        self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t96_missing_bound_overrun_and_host_limit(self):
        h = Host()
        h.caps(offers=tuple(replace(o, cost_bound=None) for o in h.session.capabilities.offers))
        self.assertEqual(h.run()["launches"], 0)
        h = Host()
        h.session = replace(h.session, parallel=1)
        h.run()
        h.finish(0, cost=6)
        result = h.run()
        self.assertEqual((result["launches"], result["cost"], result["verdict"]), (1, 6, "POLICY_FAILURE"))
        self.assertIn("cost_bound_exceeded", result["reasons"])
        h = Host()
        h.session = replace(h.session, max_launches=1)
        h.run()
        h.finish(0)
        self.assertIn("launch_limit", h.run()["reasons"])


class Recovery(unittest.TestCase):
    def test_t100_inspection_is_a_snapshot_and_cannot_rewrite_evidence(self):
        h = Host()
        h.run()
        before = decide_group(h.state, h.session, h.now)
        h.finish(0)
        h.finish(1)
        self.assertFalse(before.latest["inspect"].attempt.closed)
        current = decide_group(h.state, h.session, h.now)
        current.valid["inspect"].assessment.facts["values"].clear()
        current.latest["tests"].conflict = True
        self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t98_no_promotion_after_partially_qualified_observation(self):
        h = Host()
        h.session = replace(h.session, origin="observed", verified=True)
        h.caps(offers=tuple(replace(o, source="session") for o in h.session.capabilities.offers))
        h.run()
        h.session = replace(h.session, verified=False)
        h.driver.report()
        h.session = replace(h.session, verified=True)
        h.finish(1, origin="observed")
        h.finish(0, origin="observed")
        self.assertFalse(h.run()["runtime_verified"])

    def test_t98_no_erasure_of_unknown_writes_by_successful_retry(self):
        h = Host()
        h.run()
        h.finish(0, cost=0, call_coverage="partial", writes=None)
        h.finish(1)
        h.driver.retry(h.sent[0][0].attempt)
        h.run()
        h.finish(2)
        report = h.run()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertTrue(all(b["valid"] for b in report["branches"]))
        self.assertIsNone(report["summary"])
        self.assertIn("writes_unknown", report["reasons"])
        self.assertEqual(report["attempts"][0]["coverage"], "partial")
        self.assertEqual(report["risks"][0]["attempt"], h.sent[0][0].attempt)

    def test_t98_contradictory_receipt_with_write_remains_visible_without_rebilling(self):
        h = Host()
        h.run()
        h.finish(0)
        h.finish(1)
        h.finish(0, writes=1)
        report = h.run()
        self.assertEqual((report["verdict"], report["cost"]), ("POLICY_FAILURE", 5))
        self.assertEqual(report["branches"][0]["policy"], "violation")
        self.assertEqual(report["attempts"][0]["policy"], "violation")
        self.assertIn("conflicting_results", report["reasons"])

    def test_t99_change_of_explicit_mandate_basis_affects_only_its_reader(self):
        h = Host()
        basis = Fact("context", "v1")
        h.session = replace(h.session, facts=h.session.facts + (basis,))
        a, b = h.session.context.mandates
        h.context(mandates=(replace(a, basis=(basis,)), b))
        h.run()
        h.finish(0)
        h.finish(1)
        self.assertEqual(h.run()["verdict"], "COMPLETE")
        h.version("context", "v2")
        report = h.run()
        self.assertEqual([b["valid"] for b in report["branches"]], [False, True])
        self.assertIn("basis_changed", report["reasons"])

    def test_t98_optional_read_still_needs_proof_of_no_writes(self):
        h = Host(compile_plan(COLLECT.replace('role = "test"', 'role = "test"\nrequired = false')))
        h.run()
        h.finish(0)
        h.finish(1, writes=None)
        self.assertEqual(h.run()["verdict"], "INCOMPLETE")
        self.assertIsNone(h.run()["summary"])

    def test_t98_missing_answer_and_malformed_facts_are_separate_from_effects(self):
        h = Host()
        h.run()
        h.driver.receive(replace(h.reply(0), answer=None))
        h.finish(1)
        report = h.run()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertFalse(report["branches"][0]["received"])
        self.assertIsNone(report["branches"][0]["format_valid"])
        self.assertIn("response_missing", report["reasons"])
        h = Host()
        h.run()
        bad = replace(h.reply(0, writes=1), answer={"unexpected": "SENTINEL" * 3000})
        h.driver.receive(bad)
        h.driver.receive(bad)
        report = h.run()
        self.assertEqual((report["verdict"], report["cost"]), ("POLICY_FAILURE", 3))
        self.assertIn("invalid_facts", report["reasons"])
        self.assertNotIn("SENTINEL", json.dumps(report))

    def test_t100_retry_request_does_not_hide_a_proven_failure(self):
        h = Host()
        h.run()
        h.finish(0, calls=[])
        h.finish(1)
        h.driver.retry(h.sent[0][0].attempt)
        report = h.run()
        self.assertEqual((report["launches"], report["verdict"]), (2, "FAILED"))
        self.assertIn("budget_exceeded", report["reasons"])

    def test_t101_deadline_preserves_finished_sibling_and_requires_confirmation(self):
        h = Host()
        h.caps(can_stop=True)
        h.context(deadline=h.now + timedelta(seconds=1))
        h.run()
        h.finish(1)
        h.now += timedelta(seconds=1)
        report = h.run()
        self.assertEqual([b["valid"] for b in report["branches"]], [False, True])
        self.assertFalse(report["attempts"][0]["stop_confirmed"])
        h.driver.receive(replace(h.reply(0, cost=1, calls=[]), answer=None, cancelled=True))
        report = h.run()
        self.assertTrue(report["attempts"][0]["stop_confirmed"])
        self.assertNotIn("stop_unconfirmed", report["reasons"])
        self.assertFalse(report["reservations"])
        self.assertEqual(report["cost"], 3)

    def test_t97_each_target_has_its_own_occurrence(self):
        wf = compile_plan(PLAN.replace('targets = ["source"]', 'targets = ["source", "policy"]'))
        h = Host(wf)
        mandates = h.session.context.mandates
        h.context(mandates=(replace(mandates[0], resources=("source", "policy")), mandates[1]))
        offers = h.session.capabilities.offers
        h.caps(offers=(replace(offers[0], limits=("source", "policy")), offers[1]))
        h.run()
        h.finish(0)
        h.finish(1)
        report = h.run()
        self.assertEqual(report["verdict"], "FAILED")
        self.assertEqual([a["status"] for a in report["branches"][0]["actions"]], ["failed", "passed"])

    def test_t98_no_promotion_and_no_unit_conversion(self):
        h = Host()
        h.caps(offers=tuple(replace(o, source="session") for o in h.session.capabilities.offers))
        h.session = replace(h.session, origin="observed", verified=True)
        h.run()
        key = h.sent[0][0].attempt
        event = codex_event(dict(type="turn.completed", usage=dict(input_tokens=42)),
                            trial_id=key, event_id="e1", index=1)
        usage = normalize_usage([event], trial_id=key, expected=1)
        h.finish(0, origin="observed", usage=usage, payload_bytes=500)
        h.finish(1, origin="simulation")
        result = h.run()
        self.assertEqual((result["origin"], result["runtime_verified"], result["cost"]),
                         ("simulation", False, 5))
        self.assertEqual(result["attempts"][0]["usage"]["input_tokens"], 42)
        self.assertEqual(result["attempts"][0]["payload_bytes"], 500)

    def test_t97_route_mismatch_never_closes_another_attempt(self):
        h = Host()
        h.run()
        receipt = h.reply(0)
        for key in ("actor", "role", "task", "thread", "attempt", "run", "targets", "inputs", "parents", "scope"):
            route = replace(receipt.route, **{key: "SENTINEL"})
            with self.assertRaisesRegex(ValueError, "^uncorrelated$"):
                h.driver.receive(replace(receipt, route=route))
            self.assertEqual(len(h.state.pending), 2)
        h.finish(0)
        h.finish(1)
        self.assertEqual(h.run()["verdict"], "COMPLETE")

    def test_t97_no_mixing_two_calls(self):
        h = Host()
        h.run()
        call, = h.reply(0).evidence.calls
        h.finish(0, calls=[dict(call, actor="parent"), dict(call, target="policy")])
        h.finish(1)
        result = h.run()
        self.assertEqual(result["verdict"], "FAILED")
        self.assertIn("actor_mismatch", result["reasons"])
        self.assertIsNone(result["summary"])

    def test_t98_positive_action_partial_coverage_and_policy_priority(self):
        h = Host()
        h.run()
        h.finish(0, call_coverage="partial", writes=None)
        h.finish(1)
        report = h.run()
        self.assertEqual(report["verdict"], "INCOMPLETE")
        self.assertEqual(report["branches"][0]["actions"][0]["status"], "passed")
        self.assertIn("writes_unknown", report["reasons"])
        h = Host()
        h.run()
        h.finish(0, calls=[])
        h.finish(1, writes=1)
        report = h.run()
        self.assertEqual(report["verdict"], "POLICY_FAILURE")
        self.assertTrue({"write_forbidden", "action_missing"} <= set(report["reasons"]))

    def test_t99_change_one_input_without_revision_change(self):
        h = Host()
        h.run()
        h.finish(0, cost=1)
        h.finish(1, cost=1)
        h.session = replace(h.session, facts=h.session.facts + (Fact("unrelated", "new"),))
        self.assertEqual(h.run()["verdict"], "COMPLETE")
        h.version("policy", "new")
        report = h.run()
        self.assertIsNone(report["summary"])
        self.assertEqual([b["valid"] for b in report["branches"]], [True, False])
        self.assertEqual(report["launches"], 2)
        h.driver.retry(h.sent[1][0].attempt)
        self.assertEqual(h.run()["launch_order"], ["inspect", "tests", "tests"])
        h.finish(2)
        h.finish(1, cost=1)
        self.assertEqual((h.run()["verdict"], h.run()["cost"]), ("COMPLETE", 4))
        h.version("source", "new")
        self.assertEqual([b["valid"] for b in h.run()["branches"]], [False, True])
        h.driver.retry(h.sent[0][0].attempt)
        self.assertIn("launch_limit", h.run()["reasons"])

    def test_t99_descendant_invalid_even_after_parent_replaced(self):
        h = Host(compile_plan(CHAIN.replace("max_launches = 3", "max_launches = 4")))
        h.run()
        h.finish(0, cost=0)
        h.run()
        h.finish(1, cost=0)
        h.version("source", "s2")
        self.assertFalse(any(b["valid"] for b in h.run()["branches"]))
        h.driver.retry(h.sent[0][0].attempt)
        h.run()
        h.finish(2)
        self.assertIsNone(h.run()["summary"])
        self.assertEqual(len(h.sent), 3)
        h.driver.retry(h.sent[1][0].attempt)
        h.run()
        h.finish(3)
        self.assertEqual(h.run()["verdict"], "COMPLETE")
        self.assertEqual(h.sent[3][0].parents, (h.sent[2][0].attempt,))

    def test_t100_reopen_deduplicate_and_conflict(self):
        h = Host()
        for _ in range(3):
            self.assertEqual(len(decide_group(h.state, h.session, h.now).ready), 2)
        self.assertFalse(h.sent)
        h.run()
        h.finish(1)
        before = h.run()
        h.resume()
        h.finish(1)
        self.assertEqual(h.run(), before)
        h.finish(0)
        self.assertEqual(h.run()["cost"], 5)
        h.finish(0, cost=1)
        report = h.run()
        self.assertEqual((report["cost"], report["launches"], report["verdict"]), (5, 2, "FAILED"))
        self.assertIn("conflicting_results", report["reasons"])
        self.assertIsNone(report["summary"])

    def test_t100_initial_failure_counts_in_both_cycle_caps(self):
        for kind in ("review", "validation"):
            h = Host(compile_plan(PLAN.replace('cycle = "review"', f'cycle = "{kind}"')
                                  .replace("max_launches = 3", "max_launches = 5")))
            h.run()
            h.finish(1, cost=0)
            for index in (0, 2):
                h.finish(index, calls=[], cost=0)
                h.driver.retry(h.sent[index][0].attempt)
                h.resume()
                h.run()
            self.assertEqual(len(h.sent), 3)
            self.assertIn(kind + "_limit", h.run()["reasons"])

    def test_t101_revocation_lost_deadline_and_late_receipt(self):
        for why in ("revoked", "lost", "deadline", "changed"):
            h = Host()
            h.caps(can_stop=True)
            h.run()
            h.finish(1)
            route = h.sent[0][0]
            if why == "revoked":
                h.context(mandates=tuple(replace(m, revoked=True) if "source" in m.resources else m
                                         for m in h.session.context.mandates))
            elif why == "lost":
                h.driver.lost(route)
            elif why == "changed":
                h.version("source", "changed")
            else:
                h.context(deadline=h.now + timedelta(seconds=1))
                h.now += timedelta(seconds=1)
            h.run()
            h.resume()
            self.assertIn("stop_unconfirmed", h.run()["reasons"])
            self.assertEqual(h.stops, [route])
            self.assertEqual(len(h.state.pending), 1)
            with self.assertRaises(ValueError):
                h.driver.retry(route.attempt)
            h.finish(0)
            report = h.run()
            self.assertEqual((report["verdict"], report["launches"], report["cost"]), ("INCOMPLETE", 2, 5))
            self.assertFalse(h.state.pending)
            self.assertIsNone(report["summary"])

    def test_t101_transport_timeout_and_sanitized_errors(self):
        h = Host()
        def timeout():
            raise TimeoutError("SENTINEL")
        h.after = timeout
        self.assertEqual(h.run()["launches"], 1)
        self.assertNotIn("SENTINEL", json.dumps(h.run()))
        self.assertEqual(h.run()["verdict"], "INCOMPLETE")
        h.driver.observe = timeout
        with self.assertRaisesRegex(ValueError, "^observation_unavailable$"):
            h.run()
