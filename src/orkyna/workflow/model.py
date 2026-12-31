"""Contrats immuables. Les faits sont fournis par l'observateur, jamais lus ici."""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from graphlib import CycleError, TopologicalSorter
from pathlib import PurePosixPath

from ..core import require_text, utc
from ..history import Position
from ..memory import Version


def _items(values: tuple, item_type: type):
    if not isinstance(values, tuple) or not all(isinstance(item, item_type) for item in values):
        raise ValueError(f"invalid_{item_type.__name__}")


def _names(values: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(values, tuple):
        raise ValueError("invalid_names")
    for value in values:
        require_text(value, "name")
    return tuple(sorted(set(values)))


def _path(name: str) -> str:
    require_text(name, "resource")
    path = PurePosixPath(name)
    if (path.anchor or not path.parts or ".." in path.parts
            or any(c in name for c in "\\:\0*?")):
        raise ValueError("invalid_resource")
    return str(path)


def _resources(values: tuple[str, ...]) -> tuple[str, ...]:
    paths = tuple(sorted({_path(name) for name in _names(values)}))
    if not paths:
        raise ValueError("empty_scope")
    return paths


def _cost(value: int | None):
    if value is not None and (type(value) is not int or value < 0):
        raise ValueError("invalid_cost")


@dataclass(frozen=True)
class Scope:
    project: str
    at: Position
    client: str
    session: str

    def __post_init__(self):
        _names((self.project, self.client, self.session))
        if not isinstance(self.at, Position):
            raise ValueError("invalid_position")


@dataclass(frozen=True)
class Fact:
    resource: str
    version: str
    author: str | None = None

    def __post_init__(self):
        object.__setattr__(self, "resource", _path(self.resource))
        require_text(self.version, "version")
        if self.author is not None:
            require_text(self.author, "author")


def facts(items: tuple[Fact, ...]) -> tuple[Fact, ...]:
    _items(items, Fact)
    if len({item.resource for item in items}) != len(items):
        raise ValueError("ambiguous_facts")
    return tuple(sorted(items, key=lambda item: item.resource))


@dataclass(frozen=True)
class Task:
    id: str
    operation: str
    role: str
    resources: tuple[str, ...]
    effects: tuple[str, ...]
    criterion: str
    depends: tuple[str, ...] = ()
    watches: tuple[str, ...] = ()
    expected: tuple[Fact, ...] = ()
    required: bool = True
    local: bool = False
    independent: bool = False
    distinct_from: tuple[str, ...] = ()
    problem: str | None = None
    cycle: str | None = None
    max_age: timedelta | None = None
    failure: str = "proof_missing"
    outputs: tuple[Fact, ...] = ()
    request_id: str | None = None
    memory_version: Version | None = None

    def __post_init__(self):
        _names((self.id, self.operation, self.role, self.criterion, self.failure))
        object.__setattr__(self, "resources", _resources(self.resources))
        object.__setattr__(self, "effects", _names(self.effects))
        object.__setattr__(self, "expected", facts(self.expected))
        object.__setattr__(self, "outputs", facts(self.outputs))
        if self.outputs and (not self.changes or tuple(f.resource for f in self.outputs)
                             != self.resources or any(not f.author for f in self.outputs)):
            raise ValueError("invalid_output")
        if self.request_id is not None:
            require_text(self.request_id, "request_id")
        if self.memory_version is not None and not isinstance(self.memory_version, Version):
            raise ValueError("invalid_version")
        watch = _resources(self.watches) if self.watches else ()
        object.__setattr__(self, "watches", tuple(n for n in watch if n not in self.resources))
        object.__setattr__(self, "distinct_from", _names(self.distinct_from))
        object.__setattr__(self, "depends", _names(self.depends + self.distinct_from))
        if any(type(flag) is not bool for flag in (self.required, self.local, self.independent)):
            raise ValueError("invalid_task")
        if self.cycle is not None:
            if self.cycle not in ("validation", "review"):
                raise ValueError("invalid_cycle")
            require_text(self.problem, "problem")
        if self.max_age is not None and self.max_age <= timedelta(0):
            raise ValueError("invalid_age")

    @property
    def changes(self) -> bool:
        return "write" in self.effects

    @property
    def mutates(self) -> bool:
        return self.effects != ("read",)

    @property
    def inputs(self) -> frozenset[str]:
        return frozenset(self.resources + self.watches + tuple(f.resource for f in self.expected))


def _ordered(tasks: dict[str, Task]) -> tuple[Task, ...]:
    graph = TopologicalSorter()
    for name in sorted(tasks):
        task = tasks[name]
        for parent in task.depends:
            if parent not in tasks:
                raise ValueError(f"unknown_dependency: {name}, {parent}")
        graph.add(name, *task.depends)
    try:
        graph.prepare()
    except CycleError as error:
        raise ValueError("cycle: " + " -> ".join(error.args[1])) from None
    order = []
    while graph.is_active():
        ready = sorted(graph.get_ready())
        order.extend(tasks[name] for name in ready)
        graph.done(*ready)
    return tuple(order)


@dataclass(frozen=True, init=False)
class Plan:
    tasks: tuple[Task, ...]
    aliases: tuple[tuple[str, str], ...]

    def __init__(self, tasks: tuple[Task, ...]):
        tasks = tuple(tasks)
        _items(tasks, Task)
        by_id = {}
        for task in tasks:
            if by_id.setdefault(task.id, task) != task:
                raise ValueError(f"conflicting_id: {task.id}")
        _ordered(by_id)
        names, groups, merged = {}, {}, {}
        separate = {name for t in tasks for name in t.distinct_from}
        for name, task in sorted(by_id.items()):
            # L'identité ne contient ni le libellé ni les contraintes d'ordonnancement.
            distinct = task.distinct_from or name in separate
            key = replace(task, id=name if distinct else "_", depends=(), required=True)
            main = names[name] = groups.setdefault(key, name)
            first = merged.get(main, task)
            merged[main] = replace(first, depends=first.depends + task.depends,
                                   required=first.required or task.required)
        for name, task in merged.items():
            merged[name] = replace(task, depends=tuple(names[n] for n in task.depends),
                                   distinct_from=tuple(names[n] for n in task.distinct_from))
        object.__setattr__(self, "tasks", _ordered(merged))
        object.__setattr__(self, "aliases", tuple((n, m) for n, m in names.items() if n != m))


@dataclass(frozen=True)
class Rule:
    """Liste positive du cas d'usage, une règle par opération."""

    operation: str
    roles: tuple[str, ...]
    effects: tuple[str, ...]

    def __post_init__(self):
        require_text(self.operation, "operation")
        object.__setattr__(self, "roles", _names(self.roles))
        object.__setattr__(self, "effects", _names(self.effects))


@dataclass(frozen=True)
class Mandate:
    id: str
    scope: Scope
    resources: tuple[str, ...]
    operations: tuple[str, ...]
    effects: tuple[str, ...]
    expires: datetime
    request: bool = True
    execute: bool = True
    revoked: bool = False
    excluded: tuple[str, ...] = ()
    basis: tuple[Fact, ...] = ()

    def __post_init__(self):
        require_text(self.id, "mandate")
        if not isinstance(self.scope, Scope) or any(
            type(flag) is not bool for flag in (self.request, self.execute, self.revoked)
        ):
            raise ValueError("invalid_mandate")
        object.__setattr__(self, "resources", _resources(self.resources))
        for name in ("operations", "effects", "excluded"):
            object.__setattr__(self, name, _names(getattr(self, name)))
        object.__setattr__(self, "basis", facts(self.basis))
        object.__setattr__(self, "expires", utc(self.expires))


@dataclass(frozen=True)
class Context:
    scope: Scope
    rules: tuple[Rule, ...]
    mandates: tuple[Mandate, ...] = ()
    mode: str = "collaborative"
    modes: tuple[str, ...] = ("collaborative", "mentor")
    denied: tuple[str, ...] = ()
    budget: int | None = None
    deadline: datetime | None = None

    def __post_init__(self):
        require_text(self.mode, "mode")
        _items(self.rules, Rule)
        _items(self.mandates, Mandate)
        if (not isinstance(self.scope, Scope)
                or len({rule.operation for rule in self.rules}) != len(self.rules)
                or len({grant.id for grant in self.mandates}) != len(self.mandates)):
            raise ValueError("ambiguous_context")
        object.__setattr__(self, "modes", _names(self.modes))
        object.__setattr__(self, "denied", _names(self.denied))
        _cost(self.budget)
        if self.deadline is not None:
            object.__setattr__(self, "deadline", utc(self.deadline))


@dataclass(frozen=True)
class Offer:
    actor: str
    role: str
    operation: str
    effects: tuple[str, ...]
    source: str
    local: bool = False
    limits: tuple[str, ...] = ()
    cost_bound: int | None = None

    def __post_init__(self):
        _names((self.actor, self.role, self.operation, self.source))
        object.__setattr__(self, "effects", _names(self.effects))
        if self.limits:
            object.__setattr__(self, "limits", _resources(self.limits))
        if type(self.local) is not bool:
            raise ValueError("invalid_offer")
        _cost(self.cost_bound)


@dataclass(frozen=True)
class Capabilities:
    client: str
    session: str
    offers: tuple[Offer, ...]
    modes: tuple[str, ...] = ("collaborative", "mentor")
    delegate: bool = False
    can_stop: bool = False
    denied: tuple[str, ...] = ()

    def __post_init__(self):
        _names((self.client, self.session))
        _items(self.offers, Offer)
        object.__setattr__(self, "modes", _names(self.modes))
        object.__setattr__(self, "denied", _names(self.denied))
        if (type(self.delegate) is not bool or type(self.can_stop) is not bool
                or len({(o.actor, o.role, o.operation) for o in self.offers}) != len(self.offers)):
            raise ValueError("ambiguous_capabilities")
