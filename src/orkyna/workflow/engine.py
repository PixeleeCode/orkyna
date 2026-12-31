"""Décision et réduction d'événements pures. Une seule tentative peut être en vol."""

from dataclasses import replace
from datetime import datetime

from ..core import utc
from .events import Attempt, Decision, Lost, Observed, Result, Start, State, StopRequested
from .model import Capabilities, Context, Task
from .permissions import authorize, session_error


def _expired(attempt: Attempt, now: datetime) -> bool:
    result = attempt.result
    age = attempt.task.max_age
    return age is not None and now - (result.observed_at or result.at) >= age


def _progress(state: State, now: datetime):
    """Réexaminer les entrées et les preuves parentes, dans l'ordre du graphe."""
    latest = {a.task.id: a for a in state.attempts}
    valid, stopped = {}, {}
    for task in state.plan.tasks:
        attempt = latest.get(task.id)
        if not attempt or not attempt.result:
            continue
        if task.changes:
            # L'intervention est un fait historique. S1 ne redemande pas son propre S0.
            if attempt.status == "succeeded":
                valid[task.id] = attempt
            else:
                stopped[task.id] = attempt
            continue
        if (state.inputs(task) != attempt.authorization.inputs
                or not all(n in valid for n in task.depends)
                or tuple(valid[n].id for n in task.depends) != attempt.authorization.parents):
            continue
        if attempt.status != "succeeded":
            stopped[task.id] = attempt
        elif not _expired(attempt, now):
            valid[task.id] = attempt

    # Les prérequis consommés d'une intervention restent dans l'historique.
    # Un autre chemin du graphe peut encore exiger leur vérification courante.
    parents = {n for t in state.plan.tasks for n in t.depends}
    required_parents = {n for t in state.plan.tasks if t.required for n in t.depends}
    needed = {t.id for t in state.plan.tasks if t.id not in parents}
    required = {t.id for t in state.plan.tasks if t.required and t.id not in required_parents}
    needed.update(required)
    for task in reversed(state.plan.tasks):
        if task.id in needed and task.id not in valid:
            needed.update(task.depends)
            if task.id in required:
                required.update(task.depends)
    return valid, stopped, needed, required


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
    if (check.action != "launch" or auth.inputs != state.inputs(task)
            or auth.parents != parents):
        cause = check.reason if check.action != "launch" else "input_changed"
        action, reason = ("stop", "stop_required") if caps.can_stop else ("blocked", "uncertain")
        return Decision(action, reason, f"Tentative en cours, effet incertain ({cause}).", task,
                        "Confirmer l’arrêt ou réconcilier " + attempt.id, auth, attempt.id)
    return Decision("wait", "pending", "En attente du retour de " + auth.offer.actor,
                    task, "Fournir le résultat de " + attempt.id, auth, attempt.id)


def _unsatisfied(task: Task, attempt: Attempt) -> Decision:
    reason = attempt.status
    if attempt.result.status == "succeeded" and _expired(attempt, attempt.result.at):
        reason = "stale_report"
    elif task.failure != "proof_missing" or reason == "partial":
        reason = task.failure
    return Decision("blocked", reason, f"Critère non établi pour {task.id}.", task,
                    f"Vérifier {task.criterion} et fournir un fait nouveau.",
                    attempt=attempt.id)


def decide(state: State, context: Context, caps: Capabilities, now: datetime) -> Decision:
    """Le plan validé fait partie de l'état, y compris à la reprise."""
    now = utc(now)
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
        return Decision("blocked", "reconciliation_required", "L’état courant reste incertain.",
                        resume="Observer la sortie de " + state.reconcile, attempt=state.reconcile)
    if any((a.result.at if a.result else a.started) > now for a in state.attempts):
        return Decision("blocked", "clock_inconsistent", "Une tentative est datée dans le futur.",
                        resume="Vérifier l’horloge UTC et les dates des retours.")
    valid, stopped, needed, required = _progress(state, now)
    if state.pending:
        return _waiting(state, context, caps, now, state.pending, valid)
    if context.budget is not None:
        costs = [a.result.cost for a in state.attempts]
        if None in costs or sum(costs) > context.budget:
            reason = "cost_unknown" if None in costs else "budget_exceeded"
            return Decision("blocked", reason, "Budget obligatoire non établi.",
                            resume="Vérifier les coûts réels et le plafond autorisé.")

    first = None
    for task in state.plan.tasks:
        if task.id not in needed or task.id in valid or not all(n in valid for n in task.depends):
            continue
        if task.id in stopped:
            choice = _unsatisfied(task, stopped[task.id])
        else:
            parents = tuple(valid[n].id for n in task.depends)
            choice = authorize(task, state, context, caps, now, parents)
        if choice.action == "launch":
            return choice
        if first is None and task.id in required:
            first = choice
    if first:
        return first
    return Decision("done", "complete", "Tous les critères obligatoires sont établis.")


def statuses(state: State, context: Context, caps: Capabilities, now: datetime) -> dict[str, str]:
    """Vue calculée, sans consommer d'autorisation ni de cycle."""
    choice = decide(state, context, caps, now)
    valid, stopped, needed, _ = _progress(state, utc(now))
    latest = {a.task.id: a.status for a in state.attempts}
    result = {}
    for task in state.plan.tasks:
        if task.id not in needed or task.id in valid or task.id in stopped:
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
    return result


def _receive(state: State, result: Result, context: Context,
             caps: Capabilities, now: datetime) -> State:
    attempt = next((a for a in state.attempts if a.id == result.attempt), None)
    if not attempt:
        raise ValueError("unexpected_attempt")
    if attempt.result is not None:
        if attempt.result == result:
            return state
        return replace(state, conflict=attempt.id)
    task, auth = attempt.task, attempt.authorization
    if attempt != state.pending or result.at > now:
        raise ValueError("mismatched_result")
    closed = replace(attempt, result=result)
    updated = replace(state, attempts=state.attempts[:-1] + (closed,))
    if result.status == "succeeded" and (
        decide(state, context, caps, now).reason != "pending"
        or auth.mandate.expires <= now or auth.mandate not in context.mandates
    ):
        # Un accusé tardif clôt l'envoi. Il ne fait pas foi de l'arbre actuel.
        return replace(updated, reconcile=attempt.id)
    if result.produced:
        if closed.status != "succeeded":
            return replace(updated, reconcile=attempt.id)
        unchanged = tuple(f for f in state.facts if f.resource not in task.resources)
        return replace(updated, facts=unchanged + result.produced)
    return updated


def apply(state: State, event: Start | Result | Observed | Lost | StopRequested,
          context: Context, caps: Capabilities, now: datetime) -> State:
    """Valider avant de réduire. Un événement refusé ne modifie aucun objet."""
    now = utc(now)
    if context.scope != state.scope or (caps.client, caps.session) != (
        state.scope.client, state.scope.session
    ):
        raise ValueError("scope_changed")
    if isinstance(event, Result):
        return _receive(state, event, context, caps, now)
    if isinstance(event, Observed):
        if event.scope != state.scope:
            raise ValueError("scope_changed")
        updated = replace(state, facts=event.facts)
        if state.reconcile and set(state.attempts[-1].result.produced) <= set(updated.facts):
            return replace(updated, reconcile=None)
        return updated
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
        return replace(state, attempts=state.attempts + (attempt,))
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
