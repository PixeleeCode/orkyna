"""Liaisons dirigées entre graphes indépendants. Aucun accès aux fichiers."""

from collections import defaultdict

from .api import GENERIC_INDEX, MapError
from .graph import Graph
from .registry import WEB_INDEX

MAX_LINKS = 4096
MAX_RESOLUTION = 200000


def end(project, symbol, site=None):
    """Séparer la position d'un site de celle de son propriétaire."""
    point = dict(project=project, symbol_id=symbol["id"], path=symbol["path"], line=symbol["line"],
                 relations_known=symbol.get("provider", "python") in ("python", "web"))
    if site is not None:
        point.update(definition_line=point["line"], line=site["line"], column=site["column"])
    elif "column" in symbol:
        point["column"] = symbol["column"]
    return point


def identity(point):
    return point["project"], point["symbol_id"]


def _position(point):
    return (point["project"], point["path"], point["line"], point.get("column", 0), point["symbol_id"])


def order(edge):
    return (_position(edge["source"]), _position(edge["target"]), edge["kind"], edge.get("rule", ""))


class Relations:
    def __init__(self, views, rules, metrics, related):
        self.graphs, self.names = {}, {}
        self.links, self.local_http = [], []
        self._bindings = set()
        self.metrics = metrics
        self._issues = set()
        self._steps(metrics["references"])
        for name, view in views.items():
            snapshot = view.snapshot
            graph = Graph(snapshot["files"], web=snapshot["version"] == WEB_INDEX,
                          generic=snapshot["version"] == GENERIC_INDEX)
            self.graphs[name] = graph
            self.names[name] = graph.lookup_table()
            metrics["edges"] += graph.edges
        self.incomplete = any(e["method"] == "resolution_limit" for g in self.graphs.values()
                              for e in g.unknown)
        pairs = defaultdict(dict)
        for rule in rules:
            if rule.kind == "http":
                pairs[rule.from_project][rule.to_project] = rule
            else:
                self._bind(rule, views[rule.to_project].contracts)
        if pairs or related:
            self._http(views, pairs, related)
        self.links.sort(key=order)
        metrics["links"] = len(self.links)
        self.unresolved = [dict(rule=rid, reason=reason) for rid, reason in sorted(self._issues)]

    def _steps(self, count=1):
        self.metrics["resolution_steps"] += count
        if self.metrics["resolution_steps"] > MAX_RESOLUTION:
            raise MapError("workspace_limit", 2)

    def symbol(self, project, query):
        table = self.names[project]
        if query not in table:
            raise MapError("not_found")
        if table[query] is None:
            raise MapError("ambiguous")
        return self.graphs[project].symbols[table[query]]

    def _add(self, rule, source, target):
        if len(self.links) >= MAX_LINKS:
            raise MapError("workspace_limit", 2)
        edge = dict(rule=rule.id, kind=rule.kind, source=source, target=target,
                    certainty="hypothesis" if rule.kind == "http" else "declared")
        if rule.kind == "openapi":
            edge["contract_status"] = "matched"
        self.links.append(edge)

    def _bind(self, rule, contracts):
        self._steps(2)
        a, b = rule.from_project, rule.to_project
        try:
            source = self.symbol(a, rule.source)
            target = self.symbol(b, rule.target)
        except MapError as exc:
            self._issues.add((rule.id, exc.reason))
            return
        # Un alias court et un identifiant opaque peuvent désigner le même couple.
        pair = (a, source["id"], b, target["id"])
        if pair in self._bindings:
            raise MapError("invalid_workspace", 2)
        self._bindings.add(pair)
        if rule.kind == "openapi":
            ops = contracts[rule.contract]
            if ops is None:
                self._issues.add((rule.id, "contract_unsupported"))
                return
            if ops.get(rule.operation_id) != (rule.method.lower(), rule.path):
                self._issues.add((rule.id, "contract_mismatch"))
                return
        self._add(rule, end(a, source), end(b, target))

    def _site(self, project, site):
        return end(project, self.graphs[project].symbols[site.owner],
                   dict(line=site.line, column=site.column))

    def _http(self, views, pairs, related):
        # Une seule entrée par clé et destinataire. None signifie plusieurs sites distincts.
        routes = {}
        for project, view in views.items():
            if view.http:
                for site in view.http.routes:
                    key = (project, site.key)
                    if key not in routes:
                        routes[key] = site
                    elif routes[key] != site:
                        routes[key] = None

        for project, view in views.items():
            targets = pairs.get(project, {})
            if not targets and not related:
                continue
            available = {}
            for dest, rule in targets.items():
                if not view.http or not views[dest].http:
                    self._issues.add((rule.id, "capability_missing"))
                else:
                    available[dest] = rule
            if not view.http:
                continue
            candidates = [project, *sorted(available)]
            partial = len(available) != len(targets) or any(
                views[name].http.incomplete_routes for name in candidates)
            if not view.http.fetches or partial:
                reason = "incomplete_routes" if partial else "no_fetch"
                self._issues.update((rule.id, reason) for rule in available.values())
                continue
            for site in dict.fromkeys(view.http.fetches):
                self._steps(len(candidates))
                found = [name for name in candidates if (name, site.key) in routes] if site.key else []
                if len(found) != 1 or routes[found[0], site.key] is None:
                    reason = "dynamic" if not site.key else "ambiguous" if found else "unresolved"
                    self._issues.update((rule.id, reason) for rule in available.values())
                    continue
                dest = found[0]
                source = self._site(project, site)
                target = self._site(dest, routes[dest, site.key])
                if dest == project:
                    if related:
                        self.local_http.append(dict(kind="http", certainty="hypothesis",
                                                    source=source, target=target))
                    self._issues.update((rule.id, "local_route") for rule in available.values())
                else:
                    self._add(available[dest], source, target)
