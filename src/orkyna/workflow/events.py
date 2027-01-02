"""Tentatives, observations et résultats. Aucun état global du coordinateur."""

from dataclasses import dataclass
from datetime import datetime

from .. import history, memory
from ..core import require_text, utc
from .model import Fact, Mandate, Offer, Plan, Scope, Task, _cost, _items, _names, _resources, facts


@dataclass(frozen=True)
class Authorization:
    mandate: Mandate
    offer: Offer
    mode: str
    inputs: tuple[Fact, ...]
    parents: tuple[str, ...]
    retry_of: str | None = None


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
    at: datetime | None = None


@dataclass(frozen=True)
class CaptureEvidence:
    capture: history.Result
    verification: history.Result | None
    captured: tuple[Fact, ...]
    current: tuple[Fact, ...]

    def __post_init__(self):
        if not isinstance(self.capture, history.Result) or (
            self.verification is not None and not isinstance(self.verification, history.Result)
        ):
            raise ValueError("invalid_capture")
        object.__setattr__(self, "captured", facts(self.captured))
        object.__setattr__(self, "current", facts(self.current))

    def matches(self, scope: Scope, phase: str, paths: tuple[str, ...],
                before: history.Checkpoint | None) -> bool:
        point = self.capture.checkpoint
        return (
            point is not None and self.verification is not None
            and self.verification.checkpoint == point
            and all(r.success is True and r.complete is True and r.covered == paths
                    and not (r.uncovered or r.omissions or r.risk or r.reason)
                    for r in (self.capture, self.verification))
            and point.request.at == scope.at and point.request.phase == phase
            and point.request.before == before and point.request.required == paths
            and not point.request.optional
            and {f.resource for f in self.captured} == set(paths)
            and self.captured == self.current
        )


@dataclass(frozen=True)
class CaptureChecked:
    attempt: str
    scope: Scope
    at: datetime
    evidence: CaptureEvidence

    def __post_init__(self):
        if not isinstance(self.evidence, CaptureEvidence):
            raise ValueError("invalid_capture")


@dataclass(frozen=True)
class MemoryChecked:
    attempt: str
    scope: Scope
    at: datetime
    searched: memory.Scope
    request_id: str
    receipt: memory.Reconciliation


@dataclass(frozen=True)
class Retry:
    """Décision explicite de l'appelant, après absence certaine ou preuve périmée."""

    attempt: str
    scope: Scope


@dataclass(frozen=True)
class Verification:
    """Constat de l'observateur. Il peut exister sans retour de l'exécutant."""

    outcome: str
    source: str
    at: datetime
    parents: tuple[str, ...]
    outputs: tuple[Fact, ...] = ()
    point: history.Checkpoint | None = None
    version: memory.Version | None = None
    event: CaptureChecked | MemoryChecked | None = None

    def __post_init__(self):
        object.__setattr__(self, "at", utc(self.at))
        object.__setattr__(self, "outputs", facts(self.outputs))
        if self.outcome not in ("confirmed", "absent", "partial", "unknown"):
            raise ValueError("invalid_verification")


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
    capture: CaptureEvidence | None = None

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
        if self.capture is not None and (not isinstance(self.capture, CaptureEvidence)
                                         or self.operation != "history.capture"):
            raise ValueError("invalid_capture")


@dataclass(frozen=True)
class Attempt:
    id: str
    task: Task
    authorization: Authorization
    started: datetime
    result: Result | None = None
    lost: bool = False
    stop_requested: bool = False
    verification: Verification | None = None

    def __post_init__(self):
        require_text(self.id, "attempt")
        object.__setattr__(self, "started", utc(self.started))
        task, auth, result = self.task, self.authorization, self.result
        if self.verification and (not task.mutates or self.verification.at < self.started):
            raise ValueError("invalid_verification")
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
    def request_id(self) -> str:
        return self.id if self.authorization.retry_of else self.task.request_id or self.id

    @property
    def closed(self) -> bool:
        check = self.verification
        return self.result is not None or bool(
            check and (check.outcome in ("confirmed", "absent") or check.point)
        )

    @property
    def status(self) -> str:
        if self.result is None:
            if self.closed:
                return "succeeded" if self.verification.outcome == "confirmed" else "blocked"
            return "running"
        if self.result.status == "succeeded":
            if self.result.evidence != self.task.criterion:
                return "partial"
            if self.task.changes and (not self.result.produced or (
                self.task.outputs and self.task.outputs != self.result.produced
            )):
                return "partial"
            if self.task.operation == "history.capture" and not self.result.capture:
                return "partial"
            if (self.task.max_age is not None and self.result.observed_at is not None
                    and self.result.at - self.result.observed_at >= self.task.max_age):
                return "partial"
        return self.result.status


class History:
    """Vue minimale commune aux contrôles F06 et aux groupes de lectures."""

    scope: Scope
    facts: tuple[Fact, ...]
    attempts: tuple[Attempt, ...]

    def cycles(self, problem: str, kind: str) -> int:
        return sum(a.task.problem == problem and a.task.cycle == kind for a in self.attempts)

    def inputs(self, task: Task) -> tuple[Fact, ...]:
        return tuple(f for f in self.facts if f.resource in task.inputs)

    def costs(self) -> list[int | None]:
        return [a.result.cost if a.result else None for a in self.attempts]


@dataclass(frozen=True)
class State(History):
    plan: Plan
    scope: Scope
    facts: tuple[Fact, ...]
    attempts: tuple[Attempt, ...] = ()
    conflict: str | None = None
    reconcile: str | None = None
    retry: Authorization | None = None
    observed_at: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.plan, Plan) or not isinstance(self.scope, Scope):
            raise ValueError("invalid_state")
        object.__setattr__(self, "facts", facts(self.facts))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", utc(self.observed_at))
        _items(self.attempts, Attempt)
        tasks = {task.id: task for task in self.plan.tasks}
        seen = set()
        for index, attempt in enumerate(self.attempts):
            if (attempt.id in seen or tasks.get(attempt.task.id) != attempt.task
                    or attempt.authorization.mandate.scope != self.scope
                    or (not attempt.closed and index != len(self.attempts) - 1)):
                raise ValueError("invalid_history")
            seen.add(attempt.id)

    @property
    def pending(self) -> Attempt | None:
        if self.attempts and not self.attempts[-1].closed:
            return self.attempts[-1]
        return None
