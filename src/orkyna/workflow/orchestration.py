"""Pilote événementiel F16. Une seule réservation à la fois, aucun sondage."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime
from hashlib import sha256
import json
from secrets import token_hex

from ..core import utc
from ..evaluation.validation import bounded, require
from ..portable import MAX_BYTES
from .events import Attempt, Result
from .group import Entry, GroupPort, GroupState, Mission, PortLimits, Receipt, Route, Session, _decide_group
from .proofs import Evidence, assess
from .run_report import run_report


def _digest(answer, evidence, cancelled):
    """Ne pas conserver de texte libre. Une réponse hors limites reste un échec de format."""
    digest = sha256(json.dumps([asdict(evidence), cancelled], sort_keys=True).encode())
    try:
        bounded(answer, signed=True)
        size = 0
        for chunk in json.JSONEncoder(sort_keys=True, allow_nan=False).iterencode(answer):
            size += len(chunk)
            if size > MAX_BYTES:
                digest.update(b"!oversize")
                break
            digest.update(chunk.encode())
    except (ValueError, TypeError, RecursionError, OverflowError):
        digest.update(b"!invalid")
    return digest.digest()


class Orchestrator:
    def __init__(self, state: GroupState, port: GroupPort, observe: Callable[[], Session],
                 clock: Callable[[], datetime]):
        self.state, self.port = state, port
        self.observe, self.clock = observe, clock

    def _refresh(self):
        state = self.state
        limits = getattr(self.port, "limits", None)
        if limits is not None:
            require(isinstance(limits, PortLimits) and limits.targets == state.targets, "target_mismatch")
        try:
            session, now = self.observe(), utc(self.clock())
            if limits is not None:
                session = limits.restrict(session)
            view = _decide_group(state, session, now)
        except Exception:
            raise ValueError("observation_unavailable") from None
        state.simulation |= session.origin == "simulation"
        state.budget, state.max_launches = view.budget, view.max_launches
        for entry in state.pending:
            entry.verified &= session.verified
        for entry in view.valid.values():
            state.retries.discard(entry.attempt.id)
        for name, reason in view.invalid.items():
            entry = view.latest[name]
            if not entry.attempt.closed or reason in ("input_changed", "parent_changed", "basis_changed"):
                entry.invalid = entry.invalid or reason
        return session, now, view

    def _reserve(self, session, now, view):
        state = self.state
        choice = view.ready[0]
        task, auth = choice.task, choice.authorization
        workflow = state.workflow
        public = next(t for t in workflow.plan.tasks if t.id == task.id)
        key = f"a{len(state.entries) + 1:04d}"
        route = Route(state.scope, state.run, key, token_hex(16), auth.offer.actor, task.id,
                      task.role, task.operation, public.resources, auth.inputs, auth.parents)
        mission = Mission(task.role, workflow.profiles[task.role].instructions.body, task.operation,
                          public.resources, task.criterion,
                          {n: deepcopy(view.valid[n].assessment.facts) for n in workflow.shared_results[task.id]},
                          tuple(c.name for c in workflow.catalogues[task.role].skills), task.request_id)
        attempt = Attempt(key, task, auth, now)
        state.entries[key] = Entry(attempt, route, session.verified)
        state.retries.discard(auth.retry_of)
        state.peak = max(state.peak, len(state.pending))
        state.simulation |= auth.offer.source == "simulation"
        return route, mission

    def advance(self):
        """Remplir les places libres ou demander les arrêts nécessaires, puis rendre la main."""
        state = self.state
        with state.lock:
            if state.sending:
                return
            state.sending = True
        try:
            while True:
                with state.lock:
                    session, now, view = self._refresh()
                    stop = next((e for e in state.pending if e.invalid and not e.attempt.stop_requested
                                 and session.capabilities.can_stop
                                 and session.capabilities.session == state.scope.session
                                 and session.capabilities.client == state.scope.client), None)
                    if stop:
                        stop.attempt = replace(stop.attempt, stop_requested=True)
                    elif view.ready:
                        route, mission = self._reserve(session, now, view)
                    else:
                        # Une réception concurrente peut dès maintenant réveiller le pilote.
                        state.sending = False
                        return
                # Le transport peut rappeler receive immédiatement, même depuis un autre fil.
                if stop:
                    try:
                        self.port.request_stop(stop.route)
                    except Exception:
                        pass  # Une demande, même transmise, ne confirme jamais l'arrêt.
                    continue
                try:
                    reply = self.port.submit(route, mission)
                except Exception:
                    self.lost(route)
                    continue
                if reply is not None:
                    require(isinstance(reply, Receipt) and reply.route == route, "uncorrelated")
                    self.receive(reply)
        except BaseException:
            with state.lock:
                state.sending = False
            raise

    def _entry(self, route):
        if not isinstance(route, Route) or type(route.attempt) is not str:
            raise ValueError("uncorrelated")
        entry = self.state.entries.get(route.attempt)
        require(entry is not None and entry.route == route, "uncorrelated")
        return entry

    def lost(self, route: Route):
        with self.state.lock:
            entry = self._entry(route)
            if not entry.attempt.closed:
                entry.attempt = replace(entry.attempt, lost=True)
                entry.invalid = "lost"

    def receive(self, receipt: Receipt):
        """Réception par l'hôte de confiance. La route et les preuves viennent de l'observateur."""
        with self.state.lock:
            require(isinstance(receipt, Receipt), "invalid_receipt")
            entry = self._entry(receipt.route)
            try:
                require(type(receipt.cancelled) is bool and isinstance(receipt.evidence, Evidence))
                evidence = deepcopy(receipt.evidence)
                evidence.validate()
                digest = _digest(receipt.answer, evidence, receipt.cancelled)
                task = next(t for t in self.state.workflow.plan.tasks if t.id == entry.route.task)
                check = assess(task, receipt.answer, evidence)
            except Exception:
                raise ValueError("invalid_receipt") from None
            if entry.digest == digest:
                return
            self.state.simulation |= evidence.origin == "simulation"
            entry.violation |= check.policy == "violation"
            if entry.digest is not None:
                entry.conflict = True
                return
            session, now, view = self._refresh()
            attempt, route = entry.attempt, entry.route
            if now < attempt.started:
                raise ValueError("clock_inconsistent")
            if receipt.cancelled:
                entry.invalid = entry.invalid or "cancelled"
                entry.stop_confirmed = True
            status = "succeeded"
            if receipt.cancelled:
                status = "cancelled"
            elif check.failures or entry.violation:
                status = "failed"
            elif entry.invalid or check.unknowns or (view.budget is not None and evidence.cost is None):
                status = "partial"
            result = Result(attempt.id, task.id, task.operation, route.actor, route.scope,
                            attempt.task.resources, route.inputs, status, now,
                            "simulated" if self.state.simulation else "real",
                            evidence=task.criterion, cost=evidence.cost)
            entry.attempt = replace(attempt, result=result)
            entry.assessment, entry.evidence, entry.digest = check, evidence, digest
            entry.verified &= session.verified
            self.state.returned.append(attempt.id)

    def retry(self, attempt: str):
        """Armer uniquement la dernière tentative résolue dont la preuve manque."""
        with self.state.lock:
            _, _, view = self._refresh()
            entry = self.state.entries.get(attempt)
            require(entry and entry.attempt.closed and not entry.conflict
                    and view.latest[entry.route.task] is entry and entry.route.task not in view.valid
                    and not view.policy, "retry_denied")
            self.state.retries.add(attempt)

    def report(self):
        with self.state.lock:
            session, _, view = self._refresh()
            return run_report(self.state, session, view)
