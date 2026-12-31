"""Tentatives, observations et résultats. Aucun état global du coordinateur."""

from dataclasses import dataclass
from datetime import datetime

from ..core import require_text, utc
from .model import Fact, Mandate, Offer, Plan, Scope, Task, _cost, _items, _names, _resources, facts


@dataclass(frozen=True)
class Authorization:
    mandate: Mandate
    offer: Offer
    mode: str
    inputs: tuple[Fact, ...]
    parents: tuple[str, ...]


@dataclass(frozen=True)
class Decision:
    action: str
    reason: str
    detail: str
    task: Task | None = None
    resume: str | None = None
    authorization: Authorization | None = None
    attempt: str | None = None

    @property
    def actor(self) -> str | None:
        return self.authorization.offer.actor if self.authorization else None


@dataclass(frozen=True)
class Start:
    id: str
    decision: Decision

    def __post_init__(self):
        require_text(self.id, "attempt")


@dataclass(frozen=True)
class Observed:
    scope: Scope
    facts: tuple[Fact, ...]


@dataclass(frozen=True)
class Lost:
    attempt: str


@dataclass(frozen=True)
class StopRequested:
    attempt: str


@dataclass(frozen=True)
class Result:
    attempt: str
    task: str
    operation: str
    actor: str
    scope: Scope
    resources: tuple[str, ...]
    inputs: tuple[Fact, ...]
    status: str
    at: datetime
    origin: str
    evidence: str | None = None
    produced: tuple[Fact, ...] = ()
    observed_at: datetime | None = None
    limits: tuple[str, ...] = ()
    cost: int | None = None

    def __post_init__(self):
        _names((self.attempt, self.task, self.operation, self.actor))
        if (self.status not in ("succeeded", "partial", "failed", "blocked", "cancelled")
                or self.origin not in ("simulated", "real") or not isinstance(self.scope, Scope)):
            raise ValueError("invalid_result")
        if self.evidence is not None:
            require_text(self.evidence, "evidence")
        object.__setattr__(self, "resources", _resources(self.resources))
        object.__setattr__(self, "inputs", facts(self.inputs))
        object.__setattr__(self, "produced", facts(self.produced))
        object.__setattr__(self, "limits", _names(self.limits))
        object.__setattr__(self, "at", utc(self.at))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", utc(self.observed_at))
            if self.observed_at > self.at:
                raise ValueError("invalid_observation_time")
        _cost(self.cost)


@dataclass(frozen=True)
class Attempt:
    id: str
    task: Task
    authorization: Authorization
    started: datetime
    result: Result | None = None
    lost: bool = False
    stop_requested: bool = False

    def __post_init__(self):
        require_text(self.id, "attempt")
        object.__setattr__(self, "started", utc(self.started))
        task, auth, result = self.task, self.authorization, self.result
        if result is None:
            return
        if (result.attempt != self.id or result.task != task.id
                or result.operation != task.operation or result.scope != auth.mandate.scope
                or result.resources != task.resources or result.inputs != auth.inputs
                or result.actor != auth.offer.actor or result.at < self.started
                or (auth.offer.source == "simulation" and result.origin != "simulated")):
            raise ValueError("mismatched_result")
        if result.produced and (not task.changes
                                or tuple(f.resource for f in result.produced) != task.resources
                                or any(f.author != result.actor for f in result.produced)):
            raise ValueError("invalid_output")

    @property
    def status(self) -> str:
        if self.result is None:
            return "running"
        if self.result.status == "succeeded":
            if self.result.evidence != self.task.criterion:
                return "partial"
            if self.task.changes and not self.result.produced:
                return "partial"
            if (self.task.max_age is not None and self.result.observed_at is not None
                    and self.result.at - self.result.observed_at >= self.task.max_age):
                return "partial"
        return self.result.status


@dataclass(frozen=True)
class State:
    plan: Plan
    scope: Scope
    facts: tuple[Fact, ...]
    attempts: tuple[Attempt, ...] = ()
    conflict: str | None = None
    reconcile: str | None = None

    def __post_init__(self):
        if not isinstance(self.plan, Plan) or not isinstance(self.scope, Scope):
            raise ValueError("invalid_state")
        object.__setattr__(self, "facts", facts(self.facts))
        _items(self.attempts, Attempt)
        tasks = {task.id: task for task in self.plan.tasks}
        seen = set()
        for index, attempt in enumerate(self.attempts):
            if (attempt.id in seen or tasks.get(attempt.task.id) != attempt.task
                    or attempt.authorization.mandate.scope != self.scope
                    or (attempt.result is None and index != len(self.attempts) - 1)):
                raise ValueError("invalid_history")
            seen.add(attempt.id)

    def cycles(self, problem: str, kind: str) -> int:
        return sum(a.task.problem == problem and a.task.cycle == kind for a in self.attempts)

    def inputs(self, task: Task) -> tuple[Fact, ...]:
        names = task.inputs
        return tuple(f for f in self.facts if f.resource in names)

    @property
    def pending(self) -> Attempt | None:
        if self.attempts and self.attempts[-1].result is None:
            return self.attempts[-1]
        return None
