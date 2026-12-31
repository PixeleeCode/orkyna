"""Décision et réduction d'événements pures. Une seule tentative peut être en vol."""

from dataclasses import dataclass, replace
from datetime import datetime

from ..core import utc
from .events import (
    Attempt, CaptureChecked, Decision, Lost, MemoryChecked, Observed, Result, Retry,
    Start, State, StopRequested, Verification,
)
from .model import Capabilities, Context, Task
from .permissions import authorize, session_error
from .recovery import check_capture, check_memory, check_write, contradicts


@dataclass(frozen=True)
class Progress:
    latest: dict[str, Attempt]
    valid: dict[str, Attempt]
    stopped: dict[str, Attempt]
    invalid: dict[str, str]
    needed: set[str]
    required: set[str]

    def parents(self, task: Task) -> tuple[str, ...]:
        return tuple(self.valid[n].id for n in task.depends if n in self.valid)


def proof_time(attempt: Attempt) -> datetime | None:
    if attempt.verification:
        return attempt.verification.at
    if attempt.result:
        return attempt.result.observed_at or attempt.result.at
    return None


def _expired(attempt: Attempt, now: datetime) -> bool:
    age, at = attempt.task.max_age, proof_time(attempt)
    return age is not None and at is not None and now - at >= age


def _same_inputs(state: State, attempt: Attempt) -> bool:
    task = attempt.task
    before, current = attempt.authorization.inputs, state.inputs(task)
    if task.mutates:
        return before == current
    if not set(task.expected) <= set(current) or len(before) != len(current):
        return False
    # Les faits sont triés par ressource. L'attribution conditionne la revue
    # indépendante, sans périmer un contrôle des mêmes octets.
    return all((a.resource, a.version) == (b.resource, b.version)
               and (not task.independent or a.resource not in task.resources or a.author == b.author)
               for a, b in zip(before, current))


def _invalid(state: State, attempt: Attempt, now: datetime,
             valid: dict[str, Attempt]) -> str | None:
    task, auth, check = attempt.task, attempt.authorization, attempt.verification
    if attempt.id == state.conflict:
        return "conflicting_results"
    if attempt.id == state.reconcile or (attempt.lost and not attempt.closed):
        return "reconciliation_required"
    if not attempt.closed:
        return "stop_unconfirmed" if attempt.stop_requested else "pending"
    observed = proof_time(attempt)
    if observed and observed > now:
        return "clock_inconsistent"
    if task.mutates:
        if not check or check.outcome != "confirmed":
            if check and check.point:
                return "capture_verification_required"
            return "effect_absent" if check and check.outcome == "absent" else "unverified"
        if task.changes:
            # S1 consomme les prérequis de S0. Les autres entrées restent surveillées.
            other = tuple(f for f in auth.inputs if f.resource not in task.resources)
            if not check.outputs or not set(check.outputs + other) <= set(state.facts):
                return "output_changed"
            return "expired" if _expired(attempt, now) else None
    if not _same_inputs(state, attempt):
        return "input_changed"
    if (not all(n in valid for n in task.depends)
            or tuple(valid[n].id for n in task.depends) != (check.parents if check else auth.parents)):
        return "parent_changed"
    if not task.mutates and attempt.status != "succeeded":
        return attempt.status
    if _expired(attempt, now):
        return "expired"
    return None


def progress(state: State, now: datetime) -> Progress:
    """Réexaminer les entrées et les preuves parentes, dans l'ordre du graphe."""
    latest = {a.task.id: a for a in state.attempts}
    valid, stopped, invalid = {}, {}, {}
    for task in state.plan.tasks:
        attempt = latest.get(task.id)
        if not attempt:
            continue
        reason = _invalid(state, attempt, now, valid)
        if reason is None:
            valid[task.id] = attempt
        else:
            invalid[task.id] = reason
            if attempt.closed and (task.mutates or reason not in (
                "input_changed", "parent_changed", "expired",
            )):
                stopped[task.id] = attempt

    # Les prérequis consommés d'une intervention restent dans l'historique.
    # Un autre chemin du graphe peut encore exiger leur vérification courante.
    parents = {n for t in state.plan.tasks for n in t.depends}
    required_parents = {n for t in state.plan.tasks if t.required for n in t.depends}
    needed = {t.id for t in state.plan.tasks if t.id not in parents}
    required = {t.id for t in state.plan.tasks if t.required and t.id not in required_parents}
    needed.update(required)
    for task in reversed(state.plan.tasks):
        consumed = task.changes and task.id in stopped and stopped[task.id].verification
        if task.id in needed and task.id not in valid and not (
            consumed and consumed.outcome == "confirmed" and state.retry is None
        ):
            needed.update(task.depends)
            if task.id in required:
                required.update(task.depends)
    return Progress(latest, valid, stopped, invalid, needed, required)


def _waiting(state: State, context: Context, caps: Capabilities, now: datetime,
             attempt: Attempt, valid: dict[str, Attempt]) -> Decision:
    task, auth = attempt.task, attempt.authorization
    if attempt.lost:
        return Decision("blocked", "reconciliation_required", "Retour perdu, effet incertain.",
                        task, "Réconcilier la tentative " + attempt.id, auth, attempt.id)
    if attempt.stop_requested:
        return Decision("wait", "stop_unconfirmed", "Arrêt demandé, non confirmé.",
                        task, "Attendre la confirmation de " + attempt.id, auth, attempt.id)
    check = authorize(task, state, context, caps, now, auth.parents, auth.offer)
    parents = tuple(valid[n].id for n in task.depends if n in valid)
    if (check.action != "launch" or not _same_inputs(state, attempt)
            or auth.parents != parents):
        cause = check.reason if check.action != "launch" else "input_changed"
        action, reason = ("stop", "stop_required") if caps.can_stop else ("blocked", "uncertain")
        return Decision(action, reason, f"Tentative en cours, effet incertain ({cause}).", task,
                        "Confirmer l’arrêt ou réconcilier " + attempt.id, auth, attempt.id)
    return Decision("wait", "pending", "En attente du retour de " + auth.offer.actor,
                    task, "Fournir le résultat de " + attempt.id, auth, attempt.id)


def _unsatisfied(task: Task, attempt: Attempt) -> Decision:
    reason = attempt.status
    if attempt.result and attempt.result.status == "succeeded" and _expired(attempt, attempt.result.at):
        reason = "stale_report"
    elif task.failure != "proof_missing" or reason == "partial":
        reason = task.failure
    return Decision("blocked", reason, f"Critère non établi pour {task.id}.", task,
                    f"Vérifier {task.criterion} et fournir un fait nouveau.",
                    attempt=attempt.id)


def candidate(task: Task, state: State, context: Context, caps: Capabilities,
              now: datetime, view: Progress) -> Decision | None:
    """Décision locale, sous réserve des blocages globaux de decide."""
    if task.id not in view.needed or task.id in view.valid:
        return None
    stopped = view.stopped.get(task.id)
    parents = view.parents(task)
    if len(parents) != len(task.depends) and not (stopped and task.changes):
        return None
    if not stopped:
        return authorize(task, state, context, caps, now, parents)
    if not task.mutates:
        return _unsatisfied(task, stopped)
    if state.retry and state.retry.retry_of == stopped.id and len(parents) == len(task.depends):
        choice = authorize(task, state, context, caps, now, parents)
        if choice.action != "launch":
            return choice
        auth = replace(choice.authorization, retry_of=stopped.id)
        if state.retry == auth:
            return replace(choice, authorization=auth)
    reason = view.invalid[task.id]
    if reason in ("parent_changed", "expired") and task.operation == "history.capture":
        reason = "capture_verification_required"
    return Decision("blocked", reason, "L’effet antérieur ne couvre plus cette demande.",
                    task, "Vérifier la tentative ou décider explicitement d’une nouvelle opération.",
                    attempt=stopped.id)


def decide(state: State, context: Context, caps: Capabilities, now: datetime) -> Decision:
    """Le plan validé fait partie de l'état, y compris à la reprise."""
    now = utc(now)
    return _decide(state, context, caps, now, progress(state, now))


def _decide(state: State, context: Context, caps: Capabilities, now: datetime,
            view: Progress) -> Decision:
    error = session_error(state, context, caps)
    if error:
        if state.pending:
            pending = state.pending
            can_stop = (caps.can_stop and not pending.stop_requested
                        and error in ("mode_unsupported", "mode_unauthorized"))
            return Decision("stop" if can_stop else "blocked", error,
                            "Session ou mode incompatible, effet en cours incertain.",
                            pending.task, "Réconcilier " + pending.id,
                            pending.authorization, pending.id)
        return Decision("blocked", error, "Périmètre, client, session ou mode incompatible.",
                        resume="Rétablir la session et un mode explicitement pris en charge.")
    if state.conflict:
        return Decision("blocked", "conflicting_results", "Retours contradictoires.",
                        resume="Clarifier la tentative " + state.conflict, attempt=state.conflict)
    if state.reconcile:
        attempt = next(a for a in state.attempts if a.id == state.reconcile)
        if (attempt.task.operation == "history.capture" and attempt.result
                and attempt.status != "succeeded"):
            return _unsatisfied(attempt.task, attempt)
        return Decision("blocked", "reconciliation_required", "L’état courant reste incertain.",
                        resume="Observer la sortie de " + state.reconcile, attempt=state.reconcile)
    if ((state.observed_at and state.observed_at > now)
            or any((a.result.at if a.result else a.started) > now
                   or (a.verification and a.verification.at > now) for a in state.attempts)):
        return Decision("blocked", "clock_inconsistent", "Une tentative est datée dans le futur.",
                        resume="Vérifier l’horloge UTC et les dates des retours.")
    if state.pending:
        return _waiting(state, context, caps, now, state.pending, view.valid)
    if context.budget is not None:
        costs = [a.result.cost if a.result else None for a in state.attempts]
        if None in costs or sum(costs) > context.budget:
            reason = "cost_unknown" if None in costs else "budget_exceeded"
            return Decision("blocked", reason, "Budget obligatoire non établi.",
                            resume="Vérifier les coûts réels et le plafond autorisé.")

    first = None
    for task in state.plan.tasks:
        choice = candidate(task, state, context, caps, now, view)
        if choice is None:
            continue
        if choice.action == "launch":
            return choice
        if first is None and task.id in view.required:
            first = choice
    if first:
        return first
    return Decision("done", "complete", "Tous les critères obligatoires sont établis.")


def statuses(state: State, context: Context, caps: Capabilities, now: datetime) -> dict[str, str]:
    """Vue calculée, sans consommer d'autorisation ni de cycle."""
    return assessment(state, context, caps, now)[2]


def assessment(state: State, context: Context, caps: Capabilities,
               now: datetime) -> tuple[Progress, Decision, dict[str, str]]:
    """Un même calcul pour les statuts historiques F06 et les preuves courantes F07."""
    now = utc(now)
    view = progress(state, now)
    choice = _decide(state, context, caps, now, view)
    latest = {a.task.id: a.status for a in state.attempts}
    result = {}
    for task in state.plan.tasks:
        if (task.id not in view.needed or task.id in view.valid or task.id in view.stopped
                and not (choice.task == task and choice.action == "launch")):
            status = latest.get(task.id, "planned")
        elif state.pending and state.pending.task == task:
            status = "running"
        elif choice.task == task:
            status = "authorized" if choice.action == "launch" else "blocked"
        else:
            status = "planned"
        result[task.id] = status
    if state.conflict:
        for attempt in state.attempts:
            if attempt.id == state.conflict:
                result[attempt.task.id] = "blocked"
    return view, choice, result


def _replace_attempt(state: State, updated: Attempt, **changes) -> State:
    attempts = tuple(updated if a.id == updated.id else a for a in state.attempts)
    return replace(state, attempts=attempts, **changes)


def _receive(state: State, result: Result, context: Context,
             caps: Capabilities, now: datetime) -> State:
    attempt = next((a for a in state.attempts if a.id == result.attempt), None)
    if not attempt:
        raise ValueError("unexpected_attempt")
    if attempt.result is not None:
        if attempt.result == result:
            return state
        return replace(state, conflict=state.conflict or attempt.id)
    if result.at > now:
        raise ValueError("mismatched_result")
    task, auth = attempt.task, attempt.authorization
    closed = replace(attempt, result=result)
    if attempt.closed:
        # Le constat a précédé l'accusé. Ne jamais republier ses sorties.
        conflict = state.conflict or (attempt.id if contradicts(closed) else None)
        return _replace_attempt(state, closed, conflict=conflict)
    late = (decide(state, context, caps, now).reason != "pending"
            or auth.mandate.expires <= now or auth.mandate not in context.mandates)
    if not task.mutates:
        return _replace_attempt(state, closed, reconcile=(
            attempt.id if late and closed.status == "succeeded" else None
        ))
    observed = result.observed_at or result.at
    if not late and closed.status == "succeeded" and observed >= attempt.started:
        # Les doubles F06 livrent directement les faits observés. Pour un port
        # réel, attendre l'observation de l'appelant, indépendante du retour.
        if task.changes and auth.offer.source == "simulation":
            check = check_write(closed, result.produced, observed)
            if check.outcome == "confirmed":
                unchanged = tuple(f for f in state.facts if f.resource not in task.resources)
                return _replace_attempt(state, replace(closed, verification=check),
                                        facts=unchanged + result.produced, observed_at=now)
        if result.capture and auth.offer.source == "simulation":
            check = check_capture(state, closed, result.capture, observed,
                                  auth.parents, immediate=True)
            if check.outcome == "confirmed":
                return _replace_attempt(state, replace(closed, verification=check))
    # Un échec ou une annulation n'atteste pas l'absence d'une mutation.
    return _replace_attempt(state, closed, reconcile=attempt.id)


def _record(state: State, attempt: Attempt, check: Verification) -> State:
    previous = attempt.verification
    if previous == check:
        return state
    if previous and previous.at > check.at:
        raise ValueError("stale_observation")
    if previous and previous.outcome in ("confirmed", "absent"):
        if (previous.outcome != check.outcome or previous.point != check.point
                or previous.version != check.version or previous.outputs != check.outputs):
            return replace(state, conflict=state.conflict or attempt.id)
    updated = replace(attempt, verification=check)
    if contradicts(updated):
        return replace(state, conflict=state.conflict or attempt.id)
    reconcile = state.reconcile
    if check.outcome in ("confirmed", "absent") and reconcile == attempt.id:
        reconcile = None
    return _replace_attempt(state, updated, reconcile=reconcile)


def _fresh(attempt: Attempt, at: datetime, now: datetime) -> bool:
    """Sans fenêtre explicite, le rapprochement exige un constat de cet instant."""
    age = attempt.task.max_age
    earliest = attempt.result.at if attempt.result else attempt.started
    return earliest <= at <= now and (at == now if age is None else now - at < age)


def _observe(state: State, event: Observed, now: datetime) -> State:
    at = utc(event.at) if event.at else now
    if at > now or (state.observed_at and at < state.observed_at):
        raise ValueError("stale_observation")
    updated = replace(state, facts=event.facts, observed_at=at)
    if not state.attempts:
        return updated
    attempt = state.attempts[-1]
    task, result = attempt.task, attempt.result
    if not (attempt.id == state.reconcile or (attempt.lost and not attempt.closed)):
        return updated
    if not _fresh(attempt, at, now):
        raise ValueError("stale_observation")
    if task.changes:
        return _record(updated, attempt, check_write(attempt, updated.facts, at))
    if not task.mutates and result:
        # Un accusé de lecture reste soumis aux entrées, parents et dates d'origine.
        return replace(updated, reconcile=None)
    return updated


def _check(state: State, event: CaptureChecked | MemoryChecked,
           context: Context, caps: Capabilities, now: datetime) -> State:
    view = progress(state, now)
    attempt = next((a for a in state.attempts if a.id == event.attempt), None)
    if attempt and attempt.verification and attempt.verification.event == event:
        return state
    if (not attempt or attempt != view.latest[attempt.task.id]
            or not (attempt.closed or attempt.lost or attempt.stop_requested)):
        raise ValueError("unexpected_attempt")
    task, at = attempt.task, utc(event.at)
    if isinstance(event, MemoryChecked):
        if task.operation != "memory.consolidate":
            raise ValueError("wrong_operation")
        if context.mode == "mentor":
            raise PermissionError("mode_denied")
        check = check_memory(state, attempt, event, at)
    else:
        if task.operation != "history.capture":
            raise ValueError("wrong_operation")
        # Clore l'envoi sur ses parents historiques libère les lectures à
        # renouveler. Seule une nouvelle vérification peut changer ces parents.
        recovering = not attempt.closed or state.reconcile == attempt.id
        parents = attempt.authorization.parents if recovering else view.parents(task)
        check = check_capture(state, attempt, event.evidence, at, parents)
        if state.observed_at and at < state.observed_at:
            raise ValueError("stale_observation")
        if not recovering:
            if len(parents) != len(task.depends):
                raise ValueError("parent_changed")
            if any(proof_time(view.valid[n]) > at for n in task.depends):
                raise ValueError("stale_observation")
        if parents != attempt.authorization.parents or view.invalid.get(task.id) == "expired":
            choice = authorize(task, state, context, caps, now, parents)
            if (choice.action != "launch"
                    or choice.authorization.mandate != attempt.authorization.mandate):
                raise PermissionError("mandate_changed")
        # Une vérification devenue impossible ne contredit pas la publication
        # antérieure. Conserver son identité sans autoriser son utilisation.
        previous = attempt.verification
        if (previous and previous.point and check.outcome != "confirmed"
                and event.evidence.capture.checkpoint in (None, previous.point)
                and (not event.evidence.verification
                     or event.evidence.verification.checkpoint in (None, previous.point))):
            if not _fresh(attempt, at, now) or at < previous.at:
                raise ValueError("stale_observation")
            stale = replace(check, point=previous.point, event=event)
            return _replace_attempt(state, replace(attempt, verification=stale))
    if not _fresh(attempt, at, now):
        raise ValueError("stale_observation")
    return _record(state, attempt, replace(check, event=event))


def _retry(state: State, event: Retry, context: Context,
           caps: Capabilities, now: datetime) -> State:
    choice = decide(state, context, caps, now)
    if (choice.attempt != event.attempt or choice.reason not in (
        "effect_absent", "input_changed", "output_changed", "expired",
        "capture_verification_required", "parent_changed",
    ) or not choice.task or not choice.task.mutates):
        raise PermissionError("retry_denied")
    parents = progress(state, now).parents(choice.task)
    fresh = authorize(choice.task, state, context, caps, now, parents)
    if fresh.action != "launch" or len(parents) != len(choice.task.depends):
        raise PermissionError("retry_denied")
    return replace(state, retry=replace(fresh.authorization, retry_of=event.attempt))


def apply(state: State, event: Start | Result | Observed | Lost | StopRequested
          | CaptureChecked | MemoryChecked | Retry,
          context: Context, caps: Capabilities, now: datetime) -> State:
    """Valider avant de réduire. Un événement refusé ne modifie aucun objet."""
    now = utc(now)
    if context.scope != state.scope or (caps.client, caps.session) != (
        state.scope.client, state.scope.session
    ) or getattr(event, "scope", state.scope) != state.scope:
        raise ValueError("scope_changed")
    if isinstance(event, Result):
        return _receive(state, event, context, caps, now)
    if isinstance(event, Observed):
        return _observe(state, event, now)
    if isinstance(event, (CaptureChecked, MemoryChecked)):
        return _check(state, event, context, caps, now)
    if isinstance(event, Retry):
        return _retry(state, event, context, caps, now)
    if isinstance(event, Start):
        for previous in state.attempts:
            if previous.id == event.id:
                if (previous.task, previous.authorization) == (
                    event.decision.task, event.decision.authorization
                ):
                    return state
                raise ValueError("attempt_reused")
        choice = decide(state, context, caps, now)
        if choice.action != "launch" or choice != event.decision:
            raise PermissionError("stale_decision")
        attempt = Attempt(event.id, choice.task, choice.authorization, now)
        if attempt.task.operation in ("history.capture", "memory.consolidate") and any(
            a.task.operation == attempt.task.operation and a.request_id == attempt.request_id
            for a in state.attempts
        ):
            raise ValueError("request_reused")
        return replace(state, attempts=state.attempts + (attempt,), retry=None)
    if not isinstance(event, (Lost, StopRequested)):
        raise ValueError("unknown_event")
    pending = state.pending
    if not pending or pending.id != event.attempt:
        raise ValueError("unexpected_attempt")
    if isinstance(event, Lost):
        pending = replace(pending, lost=True)
    else:
        if not pending.stop_requested and decide(state, context, caps, now).action != "stop":
            raise PermissionError("stop_denied")
        pending = replace(pending, stop_requested=True)
    return replace(state, attempts=state.attempts[:-1] + (pending,))
