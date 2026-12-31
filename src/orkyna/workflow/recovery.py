"""Rapprocher des observations déjà autorisées. Aucun appel au stockage."""

from datetime import datetime

from .. import history, memory
from .events import Attempt, CaptureEvidence, MemoryChecked, State, Verification
from .model import Fact, facts


def initial_point(state: State, attempt: Attempt) -> history.Checkpoint | None:
    """Suivre les tentatives effectivement consommées par l'intervention."""
    ancestors = set(attempt.authorization.parents)
    points = set()
    for parent in reversed(state.attempts):
        if parent.id not in ancestors:
            continue
        check = parent.verification
        if (check and check.point and check.point.request.phase == "before"
                and parent.task.resources == attempt.task.resources):
            points.add(check.point)
        else:
            ancestors.update(parent.authorization.parents)
    return points.pop() if len(points) == 1 else None


def check_capture(state: State, attempt: Attempt, evidence: CaptureEvidence,
                  at: datetime, parents: tuple[str, ...], *, immediate=False) -> Verification:
    task = attempt.task
    phase = "before" if task.criterion == "before_verified" else "after"
    before = initial_point(state, attempt) if phase == "after" else None
    point = evidence.capture.checkpoint
    previous = attempt.verification
    known = previous.point if previous else None
    if not known and attempt.result and attempt.result.capture:
        known = attempt.result.capture.capture.checkpoint
    # F06 acceptait un témoin synchrone déjà vérifié sans nommer sa demande
    # dans le plan. Sans ce témoin, l'identité par défaut est celle de l'envoi.
    request = attempt.request_id
    if not task.request_id and known and (immediate or previous and previous.point):
        request = known.request.identity
    if (point and point.request.identity == request and (not known or point == known)
            and (phase == "before" or before is not None)
            and evidence.matches(state.scope, phase, task.resources, before)
            and state.inputs(task) == attempt.authorization.inputs
            and set(evidence.current) <= set(state.facts)):
        return Verification("confirmed", "history.verify", at, parents, point=point)
    outcome = "partial" if point and not evidence.capture.complete else "unknown"
    return Verification(outcome, "history.verify", at, parents)


def check_memory(state: State, attempt: Attempt, event: MemoryChecked,
                 at: datetime) -> Verification:
    scope = state.scope
    if (event.searched != memory.Scope(scope.project, scope.at.repository, scope.at.worktree)
            or event.request_id != attempt.request_id
            or not isinstance(event.receipt, memory.Reconciliation)):
        raise ValueError("receipt_mismatch")
    receipt = event.receipt
    outcome = "unknown"
    if receipt.state == "applied" and receipt.result == attempt.task.memory_version:
        outcome = "confirmed"
    elif receipt.state == "absent" and receipt.result is None:
        outcome = "absent"
    return Verification(outcome, "memory.reconcile", at, attempt.authorization.parents,
                        version=receipt.result)


def check_write(attempt: Attempt, current: tuple[Fact, ...], at: datetime) -> Verification:
    task, result = attempt.task, attempt.result
    outputs = task.outputs or (result.produced if result and attempt.status == "succeeded" else ())
    observed = facts(tuple(f for f in current if f.resource in task.resources))
    original = {f.resource: f.version for f in attempt.authorization.inputs}
    outcome = "unknown"
    if (outputs and observed == outputs
            and all(f.author == attempt.authorization.offer.actor
                    and f.version != original[f.resource] for f in outputs)
            and not (result and result.produced and result.produced != outputs)):
        outcome = "confirmed"
    elif set(observed) & set(outputs):
        outcome = "partial"
    return Verification(outcome, "files", at, attempt.authorization.parents, outputs=observed)


def contradicts(attempt: Attempt) -> bool:
    """Un accusé peut arriver après le constat, y compris après un nouvel envoi."""
    result, check = attempt.result, attempt.verification
    if not result or not check:
        return False
    if check.outcome == "absent":
        return result.status == "succeeded" or bool(result.produced)
    return check.outcome == "confirmed" and (
        bool(result.produced and result.produced != check.outputs)
        or bool(result.capture and result.capture.capture.checkpoint != check.point)
    )
