"""Seule frontière d'appel. Le simulateur ne sait exécuter aucune commande."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from .engine import apply, decide
from .events import Attempt, CaptureEvidence, Decision, Lost, Result, Start, State, StopRequested
from .model import Capabilities, Context, Fact, Scope


class Delegation(Protocol):
    def submit(self, attempt: Attempt) -> Result | None: ...

    def request_stop(self, attempt: Attempt) -> None: ...


@dataclass
class Coordinator:
    state: State
    port: Delegation

    def dispatch(self, decision: Decision, context: Context, caps: Capabilities,
                 now: datetime, *, attempt_id: str | None = None) -> State:
        """Recontrôler au dernier moment. Aucune relance, même après interruption."""
        if decision.action == "stop":
            if decision != decide(self.state, context, caps, now):
                raise PermissionError("stale_decision")
            self.state = apply(self.state, StopRequested(decision.attempt), context, caps, now)
            self.port.request_stop(self.state.pending)
            return self.state
        if decision.action != "launch" or attempt_id is None:
            raise ValueError("launch_required")
        updated = apply(self.state, Start(attempt_id, decision), context, caps, now)
        if updated is self.state:
            return self.state
        self.state = updated
        try:
            result = self.port.submit(self.state.pending)
        except TimeoutError:
            self.state = apply(self.state, Lost(attempt_id), context, caps, now)
            return self.state
        if result is not None:
            if not isinstance(result, Result):
                raise ValueError("invalid_return")
            self.state = apply(self.state, result, context, caps, now)
        return self.state


@dataclass(frozen=True)
class Witness:
    """Portée d'une preuve déjà obtenue, indépendante de la tentative qui la consulte."""

    scope: Scope
    operation: str
    resources: tuple[str, ...]
    checked: tuple[Fact, ...] = ()

    def matches(self, attempt: Attempt) -> bool:
        return (self.scope == attempt.authorization.mandate.scope
                and self.operation == attempt.task.operation
                and tuple(sorted(self.resources)) == attempt.task.resources
                and set(self.checked) <= set(attempt.authorization.inputs))


@dataclass(frozen=True)
class Reply:
    status: str
    evidence: str | None = None
    produced: tuple[Fact, ...] = ()
    observed_at: datetime | None = None
    cost: int | None = None
    limits: tuple[str, ...] = ("offline",)
    witness: Witness | None = None
    capture: CaptureEvidence | None = None

    def bind(self, attempt: Attempt, at: datetime) -> Result:
        auth, task = attempt.authorization, attempt.task
        if self.witness and not self.witness.matches(attempt):
            raise ValueError("witness_mismatch")
        return Result(attempt.id, task.id, task.operation, auth.offer.actor,
                      auth.mandate.scope, task.resources, auth.inputs, self.status, at,
                      "simulated", self.evidence, self.produced, self.observed_at,
                      self.limits, self.cost, self.capture)


class Simulator:
    """Réponses par identifiant de tentative. None représente un accusé en attente."""

    def __init__(self, replies: Mapping[str, Reply | None]):
        self.replies = dict(replies)
        self.calls = Counter()
        self.sent = {}
        self.stops = Counter()

    def submit(self, attempt: Attempt) -> Result | None:
        if attempt.id in self.sent:
            raise ValueError("already_sent")
        if attempt.id not in self.replies:
            raise ValueError("unprepared_attempt")
        self.sent[attempt.id] = attempt
        self.calls[attempt.authorization.offer.actor] += 1
        reply = self.replies[attempt.id]
        return reply.bind(attempt, attempt.started) if reply is not None else None

    def request_stop(self, attempt: Attempt) -> None:
        self.stops[attempt.id] += 1
