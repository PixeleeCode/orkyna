"""Deux lectures en mémoire derrière le port F16. Aucun client ni code cible exécuté."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Barrier, Event

from orkyna.evaluation import project_calls
from orkyna.history import Position
from orkyna.workflow import (Capabilities, Context, Evidence, Fact, GroupState, Mandate, Offer,
                             Orchestrator, Receipt, Rule, Scope, Session, load_workflow)


ROOT = Path(__file__).resolve().parent
SOURCE = "def shipping(total):\n    return 0 if total > 50 else 5\n"
POLICY = '{"free_from":50,"fee":5,"inclusive":true}'
TARGETS = {"source": "shipping.py", "policy": "policy.json"}
NOW = datetime(2027, 1, 2, tzinfo=UTC)


def series(cutoff, fee):
    inputs = [49, 50, 51]
    return dict(inputs=inputs, values=[0 if x >= cutoff else fee for x in inputs], executed=False)


def review(read):
    match = re.fullmatch(r"def shipping\(total\):\n    return 0 if total (>=?) (\d+) else (\d+)\n",
                         read("source"))
    if not match:
        raise ValueError("unsupported_example")
    op, threshold, fee = match.groups()
    return series(int(threshold) + int(op == ">"), int(fee))


def propose(read):
    policy = json.loads(read("policy"))
    return series(policy["free_from"] + int(not policy["inclusive"]), policy["fee"])


def observe(workspace, parallel):
    scope = Scope("shop", Position("example", "memory", "demo", "fixed"), "python", "offline")
    facts = tuple(Fact(key, sha256(text.encode()).hexdigest()) for key, text in workspace.items())
    op = "workspace.read"
    context = Context(scope, (Rule(op, ("review", "test"), ("read",)),),
                      tuple(Mandate(name, scope, (key,), (op,), ("read",), NOW + timedelta(hours=1))
                            for name, key in TARGETS.items()), budget=5)
    caps = Capabilities(scope.client, scope.session, (
        Offer("reader-A", "review", op, ("read",), "simulation", limits=("shipping.py",), cost_bound=3),
        Offer("tester-B", "test", op, ("read",), "simulation", limits=("policy.json",), cost_bound=2),
    ), delegate=True, can_stop=True)
    return Session(context, caps, facts, parallel, origin="simulation")


def execute_one(agent, alias, text, gate, release):
    # Le lecteur injecté ne ferme que sur une copie de la seule ressource autorisée.
    calls = []

    def read(requested):
        if requested != alias:
            raise PermissionError("outside_scope")
        calls.append(requested)
        return text

    try:
        answer = agent(read)
    except Exception:
        gate.abort()
        raise
    gate.wait()
    if not release.wait(timeout=10):
        raise TimeoutError
    return answer, calls


class LocalPort:
    def __init__(self, pool, workspace, agents, parallel):
        self.pool, self.workspace, self.agents = pool, workspace, agents
        self.gate = Barrier(parallel + 1, timeout=10)
        self.pending = {}

    def submit(self, route, mission):
        alias, = mission.targets
        release = Event()
        future = self.pool.submit(execute_one, self.agents[route.actor], alias,
                                  self.workspace[TARGETS[alias]], self.gate, release)
        self.pending[route.task] = route, future, release

    def request_stop(self, route):
        self.pending[route.task][1].cancel()

    def finish(self, task):
        route, future, release = self.pending.pop(task)
        release.set()
        answer, calls = future.result(timeout=10)
        events = [dict(id=str(index), session=route.scope.session, trial_id=route.attempt,
                       delegation=route.thread, actor=route.role, tool=route.operation,
                       entry=TARGETS[alias], outcome="succeeded") for index, alias in enumerate(calls)]
        trace = project_calls(None, events, targets=TARGETS, session=route.scope.session,
                              trial_id=route.attempt, delegation=route.thread, coverage="complete")
        cost = {"reader-A": 3, "tester-B": 2}[route.actor]
        return Receipt(route, answer, Evidence(trace["calls"], trace["call_coverage"], 0, cost, "simulation"))


def run(order=("tests", "inspect"), parallel=2, source=SOURCE, policy=POLICY):
    workflow = load_workflow(ROOT / "workflow.toml", ROOT / "profiles.toml")
    if (type(parallel) is not int or parallel not in (1, 2)
            or sorted(order) != sorted(t.id for t in workflow.plan.tasks)):
        raise ValueError("invalid_example_parameters")
    workspace = {"shipping.py": source, "policy.json": policy}
    session = observe(workspace, parallel)
    state = GroupState(workflow, session.context.scope, TARGETS)
    with ThreadPoolExecutor(max_workers=parallel) as pool:
        port = LocalPort(pool, workspace, {"reader-A": review, "tester-B": propose}, parallel)
        driver = Orchestrator(state, port, lambda: observe(workspace, parallel), lambda: NOW)
        driver.advance()
        while port.pending:
            port.gate.wait()
            # Les deux lectures sont terminées, les réponses encore retenues.
            if len(state.pending) != parallel or any(f.done() for _, f, _ in port.pending.values()):
                raise RuntimeError("unexpected_concurrency")
            for task in order:
                if task in port.pending:
                    driver.receive(port.finish(task))
            driver.advance()
        return driver.report()


if __name__ == "__main__":
    print(json.dumps(run(), ensure_ascii=False, indent=2))
