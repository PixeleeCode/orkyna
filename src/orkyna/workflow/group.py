"""Autorité partagée des lectures F16. La décision sur une observation est pure."""

from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime
from secrets import token_hex
from threading import RLock
from types import MappingProxyType
from typing import Mapping, Protocol

from ..core import utc
from ..evaluation.actions import target_index
from ..evaluation.validation import number, require
from .declaration import MAX_LAUNCHES, OPERATIONS, Workflow
from .engine import _same_inputs
from .events import Attempt, Decision, History
from .model import Capabilities, Context, Fact, Scope, facts
from .permissions import authorize, offers, session_error
from .proofs import Assessment, Evidence


@dataclass(frozen=True)
class Session:
    context: Context
    capabilities: Capabilities
    facts: tuple[Fact, ...]
    parallel: int = 1
    max_launches: int | None = None
    verified: bool = False
    origin: str = "observed"
    granted_tasks: frozenset[str] | None = None

    def __post_init__(self):
        object.__setattr__(self, "facts", facts(self.facts))
        number(self.parallel, 1)
        if self.max_launches is not None:
            number(self.max_launches)
        require(type(self.verified) is bool and self.origin in ("observed", "simulation"))
        if self.granted_tasks is not None:
            require(isinstance(self.granted_tasks, frozenset))


@dataclass(frozen=True)
class PortLimits:
    """Restrictions supplémentaires d'un transport qui dispose de son propre inventaire."""
    targets: Mapping[str, str]
    operations: tuple[str, ...]
    parallel: int = 1
    can_stop: bool = False
    origin: str = "observed"

    def __post_init__(self):
        targets = dict(self.targets)
        target_index(None, targets)
        object.__setattr__(self, "targets", MappingProxyType(targets))
        require(type(self.operations) is tuple and set(self.operations) <= set(OPERATIONS))
        number(self.parallel, 1)
        require(type(self.can_stop) is bool and self.origin in ("observed", "simulation"))

    def restrict(self, session: Session) -> Session:
        caps = session.capabilities
        denied = tuple(op for op in OPERATIONS if op not in self.operations)
        caps = replace(caps, denied=caps.denied + denied, can_stop=caps.can_stop and self.can_stop)
        return replace(session, capabilities=caps, parallel=min(self.parallel, session.parallel),
                       origin="simulation" if self.origin == "simulation" else session.origin)


@dataclass(frozen=True)
class Route:
    """Table de corrélation privée, à conserver du côté de l'hôte."""
    scope: Scope
    run: str
    attempt: str
    thread: str
    actor: str
    task: str
    role: str
    operation: str
    targets: tuple[str, ...]
    inputs: tuple[Fact, ...]
    parents: tuple[str, ...]


@dataclass(frozen=True)
class Mission:
    role: str
    instructions: str
    operation: str
    targets: tuple[str, ...]
    criterion: str
    dependencies: dict[str, dict]
    skills: tuple[str, ...]
    deliverable: str | None = None


@dataclass(frozen=True)
class Receipt:
    route: Route
    answer: dict | None
    evidence: Evidence
    cancelled: bool = False


class GroupPort(Protocol):
    def submit(self, route: Route, mission: Mission) -> Receipt | None: ...

    def request_stop(self, route: Route) -> None: ...


@dataclass
class Entry:
    attempt: Attempt
    route: Route
    verified: bool
    invalid: str | None = None
    assessment: Assessment | None = None
    evidence: Evidence | None = None
    digest: bytes | None = None
    conflict: bool = False
    violation: bool = False
    stop_confirmed: bool = False


class GroupState:
    """Conserver cet objet, y compris ses verrous, lors d'une reprise en mémoire."""

    def __init__(self, workflow: Workflow, scope: Scope, targets: dict[str, str]):
        number(workflow.max_parallel, 1, 2)
        number(workflow.max_launches, 1, MAX_LAUNCHES)
        require(all(t.operation in OPERATIONS and not t.mutates and not t.local
                    and t.role in workflow.profiles and t.operation in workflow.profiles[t.role].tools
                    and workflow.profiles[t.role].mode == workflow.mode
                    and workflow.profiles[t.role].permissions == ("read",)
                    for t in workflow.plan.tasks), "invalid_delegation")
        target_index(None, targets)
        require(set(targets) == set(workflow.targets) and isinstance(scope, Scope), "invalid_binding")
        self.workflow = workflow
        self.scope = scope
        self.targets = MappingProxyType(dict(targets))
        self.local_tasks = MappingProxyType({
            t.id: replace(t, resources=tuple(self.targets[n] for n in t.resources))
            for t in workflow.plan.tasks
        })
        self.run = token_hex(16)
        self.entries: dict[str, Entry] = {}
        self.returned: list[str] = []
        self.retries: set[str] = set()
        self.peak = 0
        self.simulation = False
        self.budget = workflow.budget
        self.max_launches = workflow.max_launches
        self.lock = RLock()
        self.sending = False

    @property
    def pending(self):
        with self.lock:
            return tuple(e for e in self.entries.values() if not e.attempt.closed)


@dataclass(frozen=True)
class _Ledger(History):
    scope: Scope
    facts: tuple[Fact, ...]
    attempts: tuple[Attempt, ...]

    def costs(self):
        return [a.result.cost if a.result else a.authorization.offer.cost_bound for a in self.attempts]


@dataclass
class GroupDecision:
    latest: dict[str, Entry]
    budget: int | None
    max_launches: int
    valid: dict[str, Entry] = field(default_factory=dict)
    invalid: dict[str, str] = field(default_factory=dict)
    blocked: dict[str, str] = field(default_factory=dict)
    ready: list[Decision] = field(default_factory=list)
    policy: list[str] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)


def _account(view, entries):
    spent = 0
    for entry in entries:
        if entry.conflict:
            view.failures.append("conflicting_results")
        if entry.violation:
            view.policy.append("write_forbidden")
        result = entry.attempt.result
        if result is None:
            continue
        if result.cost is None:
            if view.budget is not None:
                view.unknowns.append("cost_unknown")
        else:
            spent += result.cost
            bound = entry.attempt.authorization.offer.cost_bound
            if bound is not None and result.cost > bound:
                view.failures.append("cost_bound_exceeded")
    if view.budget is not None and spent > view.budget:
        view.policy.append("budget_exceeded")


def _current(entry, ledger, context, caps, now, parents):
    attempt = entry.attempt
    auth = attempt.authorization
    if entry.conflict:
        return "conflicting_results"
    if entry.invalid:
        return entry.invalid
    if attempt.lost:
        return "lost"
    if now < (attempt.result.at if attempt.result else attempt.started):
        return "clock_inconsistent"
    if auth.parents != parents:
        return "parent_changed"
    if not _same_inputs(ledger, attempt):
        return "input_changed"
    if auth.mandate.basis and not set(auth.mandate.basis) <= set(ledger.facts):
        return "basis_changed"
    # Une autorisation de lancement qui expire ensuite ne retire pas une
    # lecture terminée à temps. Ses entrées et prérequis restent surveillés.
    if attempt.closed:
        return None
    # Ni une nouvelle offre ni un autre mandat ne peut couvrir un envoi antérieur.
    grants = tuple(g for g in context.mandates if g.id == auth.mandate.id)
    decision = authorize(attempt.task, ledger, replace(context, mandates=grants),
                         caps, now, parents, auth.offer)
    if decision.action != "launch":
        return decision.reason
    if auth.mandate != decision.authorization.mandate:
        return "mandate_changed"
    return None


def _candidate(task, ledger, context, caps, now, parents, distinct):
    excluded = {a.authorization.offer.actor for a in ledger.attempts
                if a.task.id != task.id and (distinct or not a.closed)}
    available = tuple(o for o in caps.offers if o.actor not in excluded)
    decision = authorize(task, ledger, context, replace(caps, offers=available), now, parents)
    if decision.reason == "tool_unavailable" and excluded and any(
            o.role == task.role and o.actor in excluded for o in caps.offers):
        return replace(decision, reason="distinct_actor_required" if distinct else "actor_busy")
    return decision


def _prefer_available_actor(state, view, ledger, session, context, now):
    """Éviter de prendre l'unique acteur admissible d'une autre lecture obligatoire."""
    first = view.ready[0]
    workflow = state.workflow
    caps = session.capabilities
    available = offers(first.task, ledger, context, caps)
    if len(available) < 2:
        return
    must_keep = set()
    required = workflow.required
    simultaneous = {d.task.id for d in view.ready} if min(workflow.max_parallel, session.parallel) > 1 else set()
    used = {a.authorization.offer.actor for a in ledger.attempts if workflow.distinct_actors}
    for task in state.local_tasks.values():
        if task.id == first.task.id or task.id not in required:
            continue
        previous = view.latest.get(task.id)
        if previous and previous.attempt.id not in state.retries:
            continue
        if not (workflow.distinct_actors or first.task.id in task.distinct_from or task.id in simultaneous):
            continue
        actors = {o.actor for o in offers(task, ledger, context, caps)} - used
        if len(actors) == 1:
            must_keep.update(actors)
    # L'offre d'origine est déjà autorisée. Tester seulement une préférence
    # plus économe ou laissant libre un acteur rare, toujours via F06.
    def rank(offer):
        bound = 0 if context.budget is None else offer.cost_bound
        return (offer.actor in must_keep, bound is None, bound, offer.actor)

    for offer in sorted(available, key=rank):
        if offer == first.authorization.offer:
            break
        other = _candidate(first.task, ledger, context, replace(caps, offers=(offer,)), now,
                           first.authorization.parents, workflow.distinct_actors)
        if other.action == "launch":
            auth = replace(other.authorization, retry_of=first.authorization.retry_of)
            view.ready[0] = replace(other, authorization=auth)
            break


def decide_group(state: GroupState, session: Session, now: datetime) -> GroupDecision:
    """Propositions individuelles dans l'ordre F06. Seule la première est à réserver."""
    with state.lock:
        # L'inspection peut survivre à une réception et ne confère aucun
        # accès en écriture à l'historique privé du pilote.
        return deepcopy(_decide_group(state, session, now))


def _decide_group(state: GroupState, session: Session, now: datetime) -> GroupDecision:
    now = utc(now)
    workflow = state.workflow
    entries = tuple(state.entries.values())
    ledger = _Ledger(state.scope, session.facts, tuple(e.attempt for e in entries))
    caps, context = session.capabilities, session.context
    budget = min((n for n in (context.budget, state.budget) if n is not None), default=None)
    context = replace(context, budget=budget)
    launches = min(n for n in (state.max_launches, session.max_launches) if n is not None)
    view = GroupDecision({e.route.task: e for e in entries}, budget, launches)
    _account(view, entries)
    error = session_error(ledger, context, caps)
    if context.mode != workflow.mode:
        error = "mode_mismatch"
    pending = state.pending
    for task in workflow.plan.tasks:
        entry = view.latest.get(task.id)
        parents = tuple(view.valid[n].attempt.id for n in task.depends if n in view.valid)
        denied = error
        if (not denied and session.granted_tasks is not None and task.id not in session.granted_tasks
                and (not entry or not entry.attempt.closed or entry.attempt.id in state.retries)):
            denied = "mandate_required"
        if entry:
            reason = denied or _current(entry, ledger, context, caps, now, parents)
            if reason:
                view.invalid[task.id] = reason
            elif entry.attempt.status == "succeeded":
                view.valid[task.id] = entry
                continue
            if entry.attempt.id not in state.retries:
                continue
        if denied:
            view.blocked[task.id] = denied
        elif len(parents) != len(task.depends):
            view.blocked[task.id] = "dependency_missing"
        elif len(entries) >= launches:
            view.blocked[task.id] = "launch_limit"
        elif len(pending) >= min(workflow.max_parallel, session.parallel):
            view.blocked[task.id] = "capacity"
        else:
            choice = _candidate(state.local_tasks[task.id], ledger, context, caps, now, parents,
                                workflow.distinct_actors)
            if choice.action == "launch":
                if entry:
                    auth = replace(choice.authorization, retry_of=entry.attempt.id)
                    choice = replace(choice, authorization=auth)
                view.ready.append(choice)
            else:
                view.blocked[task.id] = choice.reason
    if view.policy or view.failures or view.unknowns or any(e.route.task in view.invalid for e in pending):
        view.ready.clear()
    # Une tâche facultative ne prend pas la dernière place d'un prérequis obligatoire.
    required = workflow.required
    view.ready.sort(key=lambda decision: decision.task.id not in required)
    if view.ready:
        _prefer_available_actor(state, view, ledger, session, context, now)
    return view
