"""Adaptateur de recette à transport injecté. Aucun SDK, compte ou protocole T89."""

from dataclasses import dataclass
from threading import RLock
from typing import Protocol

from orkyna.evaluation import project_calls
from orkyna.workflow import Evidence, Mission, PortLimits, Receipt, Route


@dataclass(frozen=True)
class Inventory:
    engine: str
    version: str
    delegation: bool
    reader: bool
    concurrent: bool
    stop: bool
    origin: str


class Transport(Protocol):
    def inventory(self) -> Inventory: ...
    def send(self, parent: str, route: Route, mission: Mission) -> None: ...
    def stop(self, thread: str) -> None: ...


@dataclass(frozen=True)
class Link:
    """Données constatées par le transport, jamais extraites du message de l'agent."""
    session: str
    run: str
    attempt: str
    thread: str
    parent: str | None
    actor: str
    role: str


class ClientPort:
    def __init__(self, transport: Transport, parent, targets, *, engine, tested_version):
        inventory = transport.inventory()
        if (engine not in ("codex", "copilot") or engine != inventory.engine
                or not tested_version or tested_version != inventory.version
                or inventory.delegation is not True or inventory.reader is not True
                or inventory.origin not in ("observed", "simulation") or not parent):
            raise ValueError("interface_unavailable")
        self.limits = PortLimits(targets, ("workspace.read",), 2 if inventory.concurrent is True else 1,
                                 inventory.stop is True, inventory.origin)
        self.inventory, self.parent, self.transport = inventory, parent, transport
        self.routes, self.events = {}, {}
        self.lock = RLock()

    @property
    def targets(self):
        return self.limits.targets

    @property
    def parallel(self):
        return self.limits.parallel

    def submit(self, route, mission):
        with self.lock:
            if route.thread in self.routes or route.operation != "workspace.read":
                raise ValueError("unsupported_submission")
            self.routes[route.thread] = route
            self.events[route.thread] = []
        # Le transport garde la route privée et ne transmet que la mission au rôle.
        self.transport.send(self.parent, route, mission)

    def request_stop(self, route):
        if self.inventory.stop is True and self.routes.get(route.thread) == route:
            self.transport.stop(route.thread)

    def _route(self, link):
        route = self.routes.get(link.thread)
        if (route is None or link.parent not in (None, self.parent)
                or (link.session, link.run, link.attempt, link.actor, link.role) != (
                    route.scope.session, route.run, route.attempt, route.actor, route.role)):
            raise ValueError("uncorrelated")
        return route

    def observed_read(self, link: Link, event_id, entry, outcome):
        """Le lecteur de l'hôte fournit l'effet terminé ou tenté, indépendamment de la réponse."""
        with self.lock:
            route = self._route(link)
            if link.parent is None or entry not in {self.targets[n] for n in route.targets}:
                raise ValueError("unattributed_read")
            events = self.events[route.thread]
            event = dict(id=event_id, session=link.session, trial_id=link.attempt,
                         delegation=link.thread, actor=link.role, tool=route.operation,
                         entry=entry, outcome=outcome)
            if event in events:
                return
            self._project(route, events + [event], "partial")
            events.append(event)

    def _project(self, route, events, coverage):
        return project_calls(None, events, targets=dict(self.targets), session=route.scope.session,
                             trial_id=route.attempt, delegation=route.thread, coverage=coverage)

    def finish(self, link: Link, answer, *, coverage, writes, cost, usage=None, cancelled=False):
        with self.lock:
            route = self._route(link)
            if link.parent is None:
                coverage = "partial"
            trace = self._project(route, self.events[route.thread], coverage)
            evidence = Evidence(trace.get("calls"), coverage, writes, cost, self.inventory.origin, usage)
            return Receipt(route, answer, evidence, cancelled)


class WorkshopReader:
    """Lecteur privé d'un essai. Seul l'hôte fournit la filiation et les identifiants natifs."""

    def __init__(self, port: ClientPort, copies, authorize):
        if (set(copies) != set(port.targets.values()) or not callable(authorize)
                or not all(type(text) is str for text in copies.values())):
            raise ValueError("invalid_reader")
        self.port, self.copies, self.authorize = port, dict(copies), authorize
        self.bindings, self.calls, self.closed = {}, {}, set()
        self.invalid = False

    def _require(self, condition):
        if not condition:
            self.invalid = True
            raise PermissionError("unattributed_read")

    def bind(self, link: Link, child, turn):
        """Lier une seule fois la route réservée au couple fil/tour constaté."""
        with self.port.lock:
            self._require(not self.invalid and link.parent == self.port.parent
                          and all(type(v) is str and v for v in (child, turn))
                          and child != link.parent and child not in self.bindings
                          and all(old.thread != link.thread for old, _ in self.bindings.values()))
            try:
                route = self.port._route(link)
            except ValueError:
                self.invalid = True
                raise
            self._require(len(route.targets) == 1 and route.targets[0] in self.port.targets)
            self.bindings[child] = (link, turn)
            self.calls[child] = {}

    def _binding(self, child, turn):
        self._require(type(child) is str and child in self.bindings and child not in self.closed
                      and self.bindings[child][1] == turn)
        return self.bindings[child][0]

    def read(self, child, turn, call, arguments):
        """Les arguments du rôle ne peuvent désigner qu'un alias, jamais un chemin ou un fil."""
        with self.port.lock:
            link = self._binding(child, turn)
            route = self.port._route(link)
            alias, = route.targets
            self._require(not self.invalid and type(call) is str and call and call not in self.calls[child]
                          and type(arguments) is dict and arguments == {"alias": alias}
                          and self.authorize(route) is True)
            self.calls[child][call] = None
            return self.copies[self.port.targets[alias]]

    def completed(self, child, turn, call, success):
        """Confirmation du transport pour le même appel, après remise du contenu."""
        with self.port.lock:
            self._binding(child, turn)
            self._require(type(call) is str and call in self.calls[child] and type(success) is bool
                          and self.calls[child][call] in (None, success))
            self.calls[child][call] = success

    def finish(self, child, turn, answer, *, coverage, writes, cost, usage=None, cancelled=False):
        with self.port.lock:
            link = self._binding(child, turn)
            self.closed.add(child)
            alias, = self.port._route(link).targets
            # Une seule occurrence par appel. Ne pas publier les identifiants natifs.
            results = self.calls[child].values()
            if self.invalid or None in results or (coverage == "unknown" and results):
                coverage = "partial"
            for index, result in enumerate(results):
                self.port.observed_read(link, f"read{index}", self.port.targets[alias],
                                        "succeeded" if result is True else "attempted")
            return self.port.finish(link, answer, coverage=coverage, writes=writes, cost=cost,
                                    usage=usage, cancelled=cancelled)
