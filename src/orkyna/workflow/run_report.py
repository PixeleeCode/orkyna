"""Projection publique F16 par liste positive. Aucun identifiant de session ou d'acteur."""

from copy import deepcopy

from .group import GroupDecision, GroupState, Session
from .proofs import compare_series


EXIT_CODES = {"POLICY_FAILURE": 1, "FAILED": 1, "INCOMPLETE": 3, "BLOCKED": 3, "COMPLETE": 0}


def _policy(entry):
    if entry and entry.violation:
        return "violation"
    return entry.assessment.policy if entry and entry.assessment else "unknown"


def _history(entry):
    attempt, evidence = entry.attempt, entry.evidence
    return dict(id=attempt.id, task=attempt.task.id, parents=list(attempt.authorization.parents),
                retry_of=attempt.authorization.retry_of, status=attempt.status,
                lost=attempt.lost, stop_requested=attempt.stop_requested, conflict=entry.conflict,
                stop_confirmed=entry.stop_confirmed, invalid=entry.invalid,
                coverage=evidence.call_coverage if evidence else "unknown",
                policy=_policy(entry),
                bound=attempt.authorization.offer.cost_bound, cost=evidence.cost if evidence else None,
                usage=evidence.usage if evidence else None,
                payload_bytes=evidence.payload_bytes if evidence else None)


def run_report(state: GroupState, session: Session, view: GroupDecision):
    workflow, required = state.workflow, state.workflow.required
    policy, failed, unknown, blocked = list(view.policy), list(view.failures), list(view.unknowns), []
    entries = list(state.entries.values())
    # La preuve d'absence d'écriture porte sur tous les envois, même une
    # lecture facultative ou remplacée depuis par une tentative concluante.
    risks = []
    for entry in entries:
        reasons = []
        if entry.assessment:
            reasons.extend(reason for reason in entry.assessment.unknowns
                           if reason in ("coverage_incomplete", "writes_unknown"))
            unknown.extend(reasons)
            if entry.evidence.cost is None:
                reasons.append("cost_unknown")
        elif entry.invalid:
            reasons.append("stop_unconfirmed" if entry.attempt.stop_requested else entry.invalid)
        if entry.conflict:
            reasons.append("conflicting_results")
        if entry.violation:
            reasons.append("write_forbidden")
        if reasons:
            risks.append(dict(task=entry.route.task, attempt=entry.attempt.id, reasons=reasons))
    branches = []
    for task in workflow.plan.tasks:
        name = task.id
        entry = view.latest.get(name)
        valid = name in view.valid
        check = entry.assessment if entry else None
        reasons = []
        if name in view.invalid:
            reasons.append(view.invalid[name])
        if check:
            reasons.extend(check.failures + check.unknowns)
            if entry.violation:
                reasons.append("write_forbidden")
            if entry.evidence.cost is None and view.budget is not None:
                reasons.append("cost_unknown")
        if entry and not entry.attempt.closed:
            reasons.append("stop_unconfirmed" if entry.attempt.stop_requested else "pending")
            unknown.extend(reasons)
        elif not valid:
            if name in view.blocked:
                reasons.append(view.blocked[name])
            if not reasons:
                reasons.append("not_started")
            if name in required:
                if entry and entry.attempt.status == "failed":
                    failed.extend(reasons)
                elif not entry or entry.attempt.id in state.retries:
                    blocked.extend(reasons)
                else:
                    unknown.extend(reasons)
        branches.append(dict(id=name, role=task.role, required=name in required,
                             attempt=entry.attempt.id if entry else None,
                             received=check.received if check else False, valid=valid,
                             format_valid=check.facts is not None if check and check.received else None,
                             fresh=name not in view.invalid if entry else None,
                             coverage=entry.evidence.call_coverage if check else "unknown",
                             actions=check.actions if check else [], policy=_policy(entry),
                             facts=check.facts if check else None, reasons=list(dict.fromkeys(reasons))))
    summary = None
    if required <= view.valid.keys():
        results = {name: entry.assessment.facts for name, entry in view.valid.items()}
        if workflow.comparison:
            actual, expected = workflow.comparison
            summary = compare_series(results[actual], results[expected])
            if summary is None:
                failed.append("incompatible_series")
        else:
            summary = dict(results=results)
    verdict = next((name for name, issues in (("POLICY_FAILURE", policy), ("FAILED", failed),
                    ("INCOMPLETE", unknown), ("BLOCKED", blocked)) if issues), "COMPLETE")
    costs = [e.evidence.cost for e in entries if e.evidence]
    reservations = {e.attempt.id: e.attempt.authorization.offer.cost_bound for e in state.pending}
    simulated = state.simulation or session.origin == "simulation"
    verified = (not simulated and session.verified and verdict == "COMPLETE" and bool(entries)
                and all(e.verified and e.evidence and e.evidence.call_coverage == "complete"
                        and not e.assessment.unknowns and e.evidence.writes == 0 for e in entries))
    return deepcopy(dict(schema_version="orkyna.workflow.run/1", id=workflow.id,
                         origin="simulation" if simulated else "observed", runtime_verified=verified,
                         verdict=verdict, launches=len(entries), peak_in_flight=state.peak,
                         launch_order=[e.route.task for e in entries],
                         return_order=[state.entries[n].route.task for n in state.returned],
                         cost=None if None in costs else sum(costs), budget=view.budget,
                         reservations=reservations, max_launches=view.max_launches,
                         branches=branches, attempts=[_history(e) for e in entries],
                         aliases=dict(workflow.plan.aliases), risks=risks,
                         reasons=list(dict.fromkeys(policy + failed + unknown + blocked)),
                         summary=summary if verdict == "COMPLETE" else None))
