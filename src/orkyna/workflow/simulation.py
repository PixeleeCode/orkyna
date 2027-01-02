"""Adaptateur fictif différé. Aucune résolution des alias sur le disque."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import json

from ..evaluation.contracts import _decode, _object
from ..evaluation.validation import alias, fields, identifier, items, number, require, unique
from ..history import Position
from ..portable import _read
from .declaration import Workflow, checked_path
from .group import GroupState, Receipt, Session
from .model import Capabilities, Context, Fact, Mandate, Offer, Rule, Scope
from .orchestration import Orchestrator
from .proofs import Evidence


NOW = datetime(2000, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Fixture:
    session: Session
    order: tuple[str, ...]
    replies: dict[str, tuple[dict | None, Evidence]]


def _fixture(workflow, data):
    fields(data, ("schema_version", "delegate", "parallel", "versions", "grants",
                  "offers", "replies", "return_order"))
    require(data["schema_version"] == "orkyna.workflow.fixture/1"
            and all(type(data[k]) is bool for k in ("delegate", "parallel")))
    scope = Scope("simulation", Position("local", "isolated", "test", "fixed"), "local", "simulation")
    tasks = {t.id: t for t in workflow.plan.tasks}
    versions = data["versions"]
    fields(versions, workflow.targets)
    facts = tuple(Fact(name, identifier(version)) for name, version in versions.items())
    for key in ("grants", "return_order"):
        unique(data[key], alias)
        require(set(data[key]) <= tasks.keys())
    mandates = tuple(Mandate("grant-" + name, scope, tasks[name].resources, (tasks[name].operation,),
                             ("read",), NOW + timedelta(hours=1)) for name in data["grants"])
    rules = tuple(Rule(op, tuple(t.role for t in tasks.values() if t.operation == op), ("read",))
                  for op in sorted({t.operation for t in tasks.values()}))
    context = Context(scope, rules, mandates, mode=workflow.mode, modes=(workflow.mode,))
    offers, actors = [], {}
    for row in items(data["offers"]):
        fields(row, ("role", "actor"), ("cost_bound",))
        role, actor = alias(row["role"]), identifier(row["actor"])
        require(role in workflow.profiles and actors.setdefault(actor.casefold(), actor) == actor)
        cost = row.get("cost_bound")
        if cost is not None:
            number(cost)
        for op in sorted({t.operation for t in tasks.values() if t.role == role}):
            limits = tuple(n for t in tasks.values() if (t.role, t.operation) == (role, op)
                           for n in t.resources)
            offers.append(Offer(actor, role, op, ("read",), "simulation", limits=limits, cost_bound=cost))
    caps = Capabilities(scope.client, scope.session, tuple(offers), modes=context.modes,
                        delegate=data["delegate"])
    replies = {}
    fields(data["replies"], (), tasks)
    for name, row in data["replies"].items():
        fields(row, ("facts", "call_coverage", "writes", "cost"), ("calls", "usage", "payload_bytes"))
        calls = row.get("calls")
        evidence = Evidence(calls, row["call_coverage"], row["writes"], row["cost"], "simulation",
                            row.get("usage"), row.get("payload_bytes"))
        evidence.validate()
        require(all(c["target"] is None or c["target"] in versions for c in calls or []))
        replies[name] = (row["facts"], evidence)
    return Fixture(Session(context, caps, facts, 2 if data["parallel"] else 1, origin="simulation",
                           granted_tasks=frozenset(data["grants"])),
                   tuple(data["return_order"]), replies)


def load_fixture(workflow: Workflow, path) -> Fixture:
    try:
        data = _decode(_read(checked_path(path)), lambda s: json.loads(s, object_pairs_hook=_object),
                       signed=True)
        return _fixture(workflow, data)
    except (ValueError, TypeError, OSError, RuntimeError, OverflowError):
        raise ValueError("invalid_fixture") from None


class _Deferred:
    def __init__(self):
        self.open = {}

    def submit(self, route, mission):
        self.open[route.task] = route

    def request_stop(self, route):
        pass


def simulate(workflow: Workflow, fixture: Fixture) -> dict:
    session = fixture.session
    state = GroupState(workflow, session.context.scope, {n: n for n in workflow.targets})
    port = _Deferred()
    driver = Orchestrator(state, port, lambda: session, lambda: NOW)
    while True:
        driver.advance()
        name = next((n for n in (*fixture.order, *port.open)
                     if n in port.open and n in fixture.replies), None)
        if name is None:
            return driver.report()
        driver.receive(Receipt(port.open.pop(name), *fixture.replies[name]))
