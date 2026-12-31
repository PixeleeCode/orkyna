"""Traduire des observations préparées F03 à F05. Aucun accès aux adaptateurs."""

from datetime import datetime, timedelta

from .. import history, memory, policy
from ..core import Observation
from ..evidence import reusable
from .driver import Reply, Witness
from .events import CaptureEvidence
from .model import Fact, Scope


def ticket_report(scope: Scope, key: str, permission: policy.Decision,
                  observation: Observation, now: datetime, max_age: timedelta) -> Reply:
    if permission.context.project != scope.project or not reusable(
        permission, key, observation, now=now, max_age=max_age, require_complete=True,
    ):
        return Reply("partial")
    return Reply("succeeded", "ticket_identified",
                 observed_at=observation.observed_at or observation.read_at,
                 witness=Witness(scope, policy.READ, (key,)))


def memory_report(scope: Scope, key: str, searched: memory.Scope, subject: str,
                  entries: tuple[memory.Entry, ...]) -> Reply:
    expected = memory.Scope(scope.project, scope.at.repository, scope.at.worktree)
    if (searched != expected or subject != key or not isinstance(entries, tuple)
            or any(not isinstance(e, memory.Entry) or e.state != "active"
                   or e.knowledge.scope != expected
                   or e.knowledge.subject != key for e in entries)):
        return Reply("partial")
    return Reply("succeeded", "context_searched", witness=Witness(scope, "memory.search", (key,)))


def history_report(scope: Scope, phase: str, paths: tuple[str, ...],
                   capture: history.Result, verification: history.Result,
                   captured: tuple[Fact, ...], current: tuple[Fact, ...],
                   *, before: history.Checkpoint | None = None) -> Reply:
    """L'intégrité du point et l'observation courante sont deux témoins distincts."""
    evidence = CaptureEvidence(capture, verification, captured, current)
    if not evidence.matches(scope, phase, paths, before):
        return Reply("partial")
    return Reply("succeeded", phase + "_verified",
                 witness=Witness(scope, "history.capture", paths, captured),
                 capture=evidence)
