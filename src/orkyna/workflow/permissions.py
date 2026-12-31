"""Intersection des droits et des capacités réellement observées pour une tâche."""

from datetime import datetime

from .. import policy
from .events import Authorization, Decision, State
from .model import Capabilities, Context, Mandate, Offer, Task


def session_error(state: State, context: Context, caps: Capabilities) -> str | None:
    scope = state.scope
    if scope != context.scope:
        return "scope_changed"
    if (caps.client, caps.session) != (scope.client, scope.session):
        return "session_changed"
    if context.mode not in caps.modes:
        return "mode_unsupported"
    if context.mode not in context.modes:
        return "mode_unauthorized"
    if context.mode not in ("collaborative", "mentor", "autonomous"):
        return "mode_unsupported"
    return None


def _policy(task: Task, context: Context, caps: Capabilities) -> str | None:
    op = task.operation
    if op in caps.denied:
        return "client_denied"
    inherited = policy.CENTRAL.get(op)
    rule = next((r for r in context.rules if r.operation == op), None)
    if (inherited and not inherited.allow) or rule is None:
        return "central_denied"
    if op in context.denied:
        return "project_denied"
    if task.role not in rule.roles:
        return "role_denied"
    if task.effects != rule.effects:
        return "effects_unknown"
    if op == policy.READ and task.effects != ("read",):
        return "central_denied"
    if op == "history.capture":
        if task.effects != ("capture",) or task.criterion not in ("before_verified", "after_verified"):
            return "effects_unknown"
    elif op == "memory.consolidate":
        if task.effects != ("consolidate",) or task.memory_version is None:
            return "effects_unknown"
    elif task.effects not in (("read",), ("write",)):
        return "effects_unknown"
    if context.mode == "mentor" and (
        task.effects != ("read",) or op in ("memory.reconcile", "history.capture")
    ):
        return "mode_denied"
    return None


def _mandate(task: Task, state: State, context: Context, now: datetime) -> Mandate | str:
    reason = "mandate_required"
    for grant in sorted(context.mandates, key=lambda g: g.id):
        if (grant.scope != state.scope or grant.resources != task.resources
                or task.operation not in grant.operations
                or not set(task.effects) <= set(grant.effects)):
            continue
        if grant.id == "triage" and task.operation != policy.READ:
            reason = "mandate_denied"
        elif grant.revoked:
            reason = "mandate_revoked"
        elif now >= grant.expires:
            reason = "mandate_expired"
        elif task.operation in grant.excluded or not grant.request or not grant.execute:
            reason = "mandate_denied"
        elif grant.basis and not set(grant.basis) <= set(state.facts):
            reason = "basis_changed"
        elif task.changes and not set(task.resources) <= {f.resource for f in grant.basis}:
            reason = "basis_required"
        else:
            return grant
    return reason


def offers(task: Task, state: State, context: Context, caps: Capabilities,
           current: Offer | None = None) -> list[Offer]:
    excluded = {a.authorization.offer.actor for a in state.attempts
                if a.task.id in task.distinct_from}
    if task.independent:
        excluded.update(f.author for f in state.facts if f.resource in task.resources)
        if None in excluded:
            return []
    choices = []
    for offer in caps.offers:
        if (offer.actor in excluded or offer.operation != task.operation
                or offer.role != task.role or offer.effects != task.effects
                or offer.source not in ("simulation", "session", "local")
                or (offer.limits and not set(task.resources) <= set(offer.limits))):
            continue
        if current and (current.actor, current.local, current.source) != (
            offer.actor, offer.local, offer.source
        ):
            continue
        if offer.local:
            if not task.local or task.independent or task.effects != ("read",):
                continue
        elif not caps.delegate or context.mode == "mentor":
            continue
        if any(f.author != offer.actor for f in task.outputs):
            continue
        choices.append(offer)
    return sorted(choices, key=lambda offer: (not offer.local, offer.actor))


def authorize(task: Task, state: State, context: Context, caps: Capabilities,
              now: datetime, parents: tuple[str, ...], current: Offer | None = None) -> Decision:
    """Pour une tentative en vol, examiner exclusivement l'exécutant d'origine."""

    def refuse(reason: str, resume: str, action: str = "blocked") -> Decision:
        return Decision(action, reason, f"{task.operation} ({task.role}) sur "
                        + ", ".join(task.resources), task, resume)

    if context.deadline and now >= context.deadline:
        return refuse("deadline_expired", "Obtenir une nouvelle échéance explicite.")
    denied = _policy(task, context, caps)
    if denied:
        return refuse(denied, f"Faire vérifier la règle {denied} pour {task.operation}.")
    inputs = state.inputs(task)
    if len(inputs) != len(task.inputs) or not set(task.expected) <= set(inputs):
        return refuse("input_changed", "Observer et confirmer les entrées de " + task.id)
    grant = _mandate(task, state, context, now)
    if isinstance(grant, str):
        return refuse(grant, "Obtenir un mandat actif de demande et d’exécution sur ce lot.",
                      "authorize")
    choices = offers(task, state, context, caps, current)
    if not choices:
        if task.independent or task.distinct_from:
            return refuse("independent_unavailable", "Identifier un exécutant distinct habilité.")
        return refuse("tool_unavailable", "Observer la capacité " + task.operation)
    if not current:
        if task.cycle and state.cycles(task.problem, task.cycle) >= 2:
            return refuse(task.cycle + "_limit", f"Arbitrage humain requis pour {task.problem}.")
        if context.budget is not None:
            spent = [a.result.cost if a.result else None for a in state.attempts]
            if None in spent or all(o.cost_bound is None for o in choices):
                return refuse("cost_unknown", "Fournir les coûts mesurés et une borne de coût.")
            choices = [o for o in choices if o.cost_bound is not None
                       and sum(spent) + o.cost_bound <= context.budget]
            if not choices:
                return refuse("budget_exceeded", "Obtenir un budget suffisant.")
    offer = choices[0]
    auth = Authorization(grant, offer, context.mode, inputs, parents)
    return Decision("launch", "authorized", f"{offer.actor} peut effectuer {task.operation} "
                    f"selon {grant.id} ({offer.source}).", task, authorization=auth)
