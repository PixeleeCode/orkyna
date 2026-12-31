"""Projection F07 v1. Aucune horloge, observation, résolution de chemin ou délégation."""

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
import json
import re

from ..core import utc
from .engine import Progress, assessment, candidate, proof_time
from .events import Attempt, Decision, State
from .model import Capabilities, Context, Fact, Scope, Task
from .permissions import offers, session_error


REPORT_VERSION = 1
CONTROL_STATES = frozenset({
    "succeeded", "simulated_success", "effect_verified", "ready", "waiting_prerequisites",
    "authorization_required", "tool_unavailable", "independent_unavailable", "refused",
    "running", "stop_requested", "stop_unconfirmed", "cancelled", "failed", "blocked",
    "partial", "stale", "conflict", "reconciliation_required", "reconciling", "absent",
    "omitted", "historical", "uncertain",
})


@dataclass(frozen=True)
class RoleAdapter:
    """Vocabulaire explicite. Seul succeeded peut désigner une réussite réelle."""

    vocabulary: Mapping[str, Mapping[str, str]]

    def translate(self, role: str, status: str) -> str:
        table = self.vocabulary.get(role, {})
        label = table.get(status)
        if (status not in CONTROL_STATES or not isinstance(label, str) or not label.strip()
                or "succeeded" not in table
                or status != "succeeded" and label == table["succeeded"]):
            raise ValueError("incompatible_status")
        return label


def _id(value: str | None) -> str | None:
    # Seuls les identifiants techniques publics sont exportables, jamais le texte libre.
    if value is None:
        return None
    if (not re.fullmatch(r"[\w.-]+(?:/[\w.-]+)*", value)
            or re.search(r"secret|password|token|^sk-|^gh[pousr]_", value, re.I)):
        return "[masqué]"
    return value


def _scope(scope: Scope) -> dict:
    at = scope.at
    return dict(project=_id(scope.project), repository=_id(at.repository),
                worktree=_id(at.worktree), branch=_id(at.branch), revision=_id(at.revision),
                client=_id(scope.client), session=_id(scope.session))


def _fact(fact: Fact) -> dict:
    return dict(resource=_id(fact.resource), version=_id(fact.version), author=_id(fact.author))


def _origin(attempt: Attempt) -> str:
    if attempt.result:
        return attempt.result.origin
    return "simulated" if attempt.authorization.offer.source == "simulation" else "real"


def _attempt(attempt: Attempt, view: Progress, scope: dict, error: str | None) -> dict:
    task, auth = attempt.task, attempt.authorization
    result, check = attempt.result, attempt.verification
    latest = view.latest[task.id] == attempt
    invalid = error or (view.invalid.get(task.id) if latest else "superseded")
    when = proof_time(attempt)
    proof = dict(criterion=_id(task.criterion), scope=scope,
                 checked=[_fact(f) for f in auth.inputs],
                 parents=[_id(p) for p in (check.parents if check else auth.parents)],
                 observed_at=when.isoformat() if when else None,
                 source=check.source if check else ("result" if result else None),
                 satisfied=(check.outcome == "confirmed" if check else
                            not task.mutates and attempt.status == "succeeded"),
                 valid=invalid is None, invalidated_by=invalid)
    expected = dict(effects=list(task.effects), targets=[_id(r) for r in task.resources],
                    outputs=[_fact(f) for f in task.outputs])
    if task.operation in ("history.capture", "memory.consolidate"):
        expected["request"] = _id(attempt.request_id)
    if task.memory_version:
        expected["version"] = dict(identity=_id(task.memory_version.identity),
                                   revision=task.memory_version.revision)
    effect = dict(outcome=check.outcome if check else ("unknown" if task.mutates else "none"),
                  outputs=[_fact(f) for f in check.outputs] if check else [])
    if check and check.point:
        point = check.point
        effect.update(checkpoint=point.digest, request=_id(point.request.identity),
                      phase=point.request.phase,
                      before=point.request.before.digest if point.request.before else None)
    if check and check.version:
        effect["version"] = dict(identity=_id(check.version.identity), revision=check.version.revision)
    announced = None
    if result:
        announced = dict(status=result.status, at=result.at.isoformat(),
                         criterion_matches=result.evidence == task.criterion,
                         produced=[_fact(f) for f in result.produced])
    mismatch = None
    if result and result.status != attempt.status:
        mismatch = "criterion_missing"
    if result and check and check.outcome == "confirmed" and result.status != "succeeded":
        mismatch = "effect_despite_return"
    if check and check.outcome in ("partial", "unknown"):
        mismatch = "observation_mismatch"
    if invalid in ("conflicting_results", "output_changed"):
        mismatch = invalid
    return dict(id=_id(attempt.id), task=_id(task.id), actor=_id(auth.offer.actor),
                started=attempt.started.isoformat(), origin=_origin(attempt),
                mandate=_id(auth.mandate.id), parents=[_id(p) for p in auth.parents],
                status=attempt.status, lost=attempt.lost, stop_requested=attempt.stop_requested,
                result=announced, expected=expected, observed=effect, divergence=mismatch,
                proof=proof, cost=result.cost if result else None,
                limits=[s if s in ("offline", "in_memory", "simulation") else "undisclosed"
                        for s in result.limits] if result else [])


def _control(task: Task, view: Progress, choice: Decision, local: Decision | None,
             simulation: bool, error: str | None) -> str:
    attempt = view.latest.get(task.id)
    reason = view.invalid.get(task.id)
    if reason == "conflicting_results":
        return "conflict"
    if reason == "reconciliation_required":
        return "reconciling" if attempt.verification else "reconciliation_required"
    if attempt and not attempt.closed:
        if attempt.stop_requested:
            return "stop_unconfirmed"
        return {"wait": "running", "stop": "stop_requested"}.get(choice.action, "uncertain")
    if error:
        return "refused"
    if task.id in view.valid:
        if task.mutates and (not attempt.result or attempt.status != "succeeded"):
            return "effect_verified"
        return "simulated_success" if simulation else "succeeded"
    if attempt:
        if reason == "effect_absent":
            return "absent"
        if reason in ("expired", "input_changed", "parent_changed", "output_changed",
                      "capture_verification_required"):
            return "stale" if task.id in view.needed else "historical"
        return attempt.status if attempt.status != "succeeded" else "blocked"
    if task.id not in view.required and choice.action == "done":
        return "omitted"
    if not local:
        return "waiting_prerequisites"
    if local.action == "launch":
        return "ready"
    if local.action == "authorize":
        return "authorization_required"
    if local.reason in ("tool_unavailable", "independent_unavailable"):
        return local.reason
    return "refused"


def _resume(choice: Decision) -> str | None:
    if not choice.resume:
        return None
    if choice.reason in ("reconciliation_required", "capture_verification_required",
                         "block_intervention", "rollback_unverified", "uncertain"):
        return "Vérifier l’effet et les ressources de la tentative d’origine."
    if choice.action == "authorize":
        return "Obtenir un mandat actif pour cette portée et ces effets."
    if choice.action in ("stop", "wait"):
        return "Attendre la confirmation de la tentative en cours."
    if choice.reason in ("validation_limit", "review_limit"):
        return "Demander un arbitrage sur le problème."
    if choice.reason in ("tool_unavailable", "independent_unavailable"):
        return "Fournir la capacité requise avec un acteur admissible."
    if choice.reason == "conflicting_results":
        return "Clarifier les preuves contradictoires."
    if choice.reason in ("effect_absent", "output_changed", "input_changed"):
        return "Réexaminer les entrées et décider explicitement de toute nouvelle mutation."
    return "Lever le blocage indiqué avant de réévaluer le plan."


def report(state: State, context: Context, caps: Capabilities, now: datetime,
           *, adapter: RoleAdapter | None = None) -> dict:
    now = utc(now)
    view, choice, legacy = assessment(state, context, caps, now)
    error = session_error(state, context, caps)
    if choice.reason == "clock_inconsistent":
        error = choice.reason
    scope = _scope(state.scope)
    attempts = [_attempt(a, view, scope, error) for a in state.attempts]
    origins = {a["origin"] for a in attempts}
    simulation = "simulated" in origins or (not origins and any(
        o.source == "simulation" for o in caps.offers
    ))
    simulated = set()
    for attempt in state.attempts:
        parents = attempt.authorization.parents
        if attempt.verification:
            parents += attempt.verification.parents
        if _origin(attempt) == "simulated" or simulated.intersection(parents):
            simulated.add(attempt.id)
    risks, blockers = set(), set()
    if choice.action in ("blocked", "authorize", "stop"):
        blockers.add(_id(choice.reason))
    if state.conflict:
        risks.add("conflicting_results")
    tasks = []
    for task in state.plan.tasks:
        current = view.latest.get(task.id)
        selected = choice.task == task or bool(current and current.id == choice.attempt)
        local = choice if selected else None
        if not local and not error and not state.pending and not state.reconcile and not state.conflict:
            local = candidate(task, state, context, caps, now, view)
        status = _control(task, view, choice, local, bool(current and current.id in simulated), error)
        valid = not error and task.id in view.valid
        reason = local.reason if local else view.invalid.get(task.id)
        if status in ("uncertain", "reconciliation_required", "reconciling", "stop_unconfirmed"):
            risks.add("effect_uncertain" if task.mutates else "result_missing")
        if status == "stale":
            risks.add("stale_proof")
        if status == "independent_unavailable" and task.id in view.required:
            risks.add("independent_unavailable")
        if task.operation == "risk.check" and not valid:
            risks.add("risk_unverified")
        if task.operation == "history.capture" and current and not valid and status != "historical":
            risks.add(_id(task.failure))
        if local and local.action in ("blocked", "authorize") and task.id in view.required:
            blockers.add(_id(local.reason))
        row = dict(id=_id(task.id), aliases=[_id(n) for n, main in state.plan.aliases if main == task.id],
                   role=_id(task.role), operation=_id(task.operation), required=task.required,
                   dependencies=[_id(n) for n in task.depends], criterion=_id(task.criterion),
                   available=not error and bool(offers(task, state, context, caps)),
                   launch=choice.action == "launch" and selected, reason=_id(reason),
                   status=status, workflow_status=legacy[task.id], valid=valid,
                   attempt=_id(current.id) if current else None)
        if adapter:
            row["role_status"] = _id(adapter.translate(task.role, status))
        tasks.append(row)
    problems = sorted({t.problem for t in state.plan.tasks if t.cycle})
    cycles = {_id(p): {k: state.cycles(p, k) for k in ("validation", "review")} for p in problems}
    costs = [a["cost"] for a in attempts]
    changes = {f.resource: f for a in state.attempts if a.verification
               and a.verification.outcome == "confirmed" for f in a.verification.outputs
               if f in state.facts}
    return dict(version=REPORT_VERSION, scope=scope, mode=_id(context.mode),
                simulation=simulation, origins=sorted(origins), at=now.isoformat(),
                observed_at=state.observed_at.isoformat() if state.observed_at else None,
                facts=[_fact(f) for f in state.facts],
                changes=[_fact(changes[r]) for r in sorted(changes)],
                decision=dict(action=choice.action, reason=_id(choice.reason),
                              task=_id(choice.task.id) if choice.task else None,
                              attempt=_id(choice.attempt), resume=_resume(choice)),
                risks=sorted(risks), blockers=sorted(blockers), tasks=tasks, attempts=attempts,
                consumption=dict(launches=len(attempts), cycles=cycles,
                                 calls=dict(Counter(a["actor"] for a in attempts)),
                                 cost=sum(costs) if costs and None not in costs else None))


def report_json(data: dict) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def summary(data: dict) -> str:
    scope, decision = data["scope"], data["decision"]
    origin = "simulation" if data["simulation"] else "observations locales"
    changes = ", ".join(f"{f['resource']} ({f['version']})" for f in data["changes"])
    valid = ", ".join(t["id"] for t in data["tasks"] if t["valid"])
    missing = ", ".join(t["id"] for t in data["tasks"] if t["required"] and not t["valid"]
                        and t["status"] != "historical")
    lines = [f"{scope['project']} · {scope['branch']} · {data['mode']} · {origin}",
             f"Décision {decision['action']} ({decision['reason']}).",
             f"Changements observés · {changes or 'aucun'}",
             f"Contrôles valides · {valid or 'aucun'}"]
    if missing:
        lines.append(f"À établir · {missing}")
    if data["risks"]:
        lines.append("Risques · " + ", ".join(data["risks"]))
    if decision["resume"]:
        lines.append(decision["resume"])
    return "\n".join(lines)
