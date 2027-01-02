"""Résolution globale des faits et projections bornées, sans accès aux sources."""

from collections import defaultdict, Counter
import json

from .api import GENERIC_INDEX, MapError
from .generic import children
from .registry import WEB_INDEX, language

RELATED = frozenset({"call", "new", "extends", "implements", "trait", "include", "type",
                     "component", "handler", "template_call", "http"})


def _location(item):
    return item["path"], item["line"], item["id"]


class Graph:
    def __init__(self, files, *, web=False, generic=False):
        self.symbols = {}
        self.names = defaultdict(list)
        self.incoming = defaultdict(list)
        self.outgoing = defaultdict(list)
        self.calls = defaultdict(list)
        self.unknown = []
        self.edges = 0
        for file in files:
            for symbol in file["symbols"]:
                if generic:
                    symbol = symbol | dict(provider=file["provider"])
                if "language" not in symbol:
                    self.names[symbol["name"]].append(symbol["id"])
                    if web or generic:
                        column = int(symbol["id"].rsplit(":", 1)[-1]) if symbol["parent"] else 0
                        symbol = symbol | dict(language="python", column=column)
                self.symbols[symbol["id"]] = symbol
        resolver = None
        if any("diagnostics" in f for f in files):
            from .web_resolve import Resolver
            resolver = Resolver(files, self.symbols)
        for file in files:
            if generic and "relations" not in file["capabilities"]:
                continue
            for symbol in file["symbols"]:
                if symbol["parent"]:
                    symbol = self.symbols[symbol["id"]]
                    self.add(dict(kind="definition", source=symbol["parent"], target=symbol["id"],
                                  path=symbol["path"], line=symbol["line"], method="declaration",
                                  certainty="observed") | ({"column": symbol["column"]}
                                                           if "column" in symbol else {}))
            for site in file["sites"]:
                if "diagnostics" in file:
                    if site["kind"] == "route":
                        continue
                    edge = resolver.resolve(file["path"], site)
                else:
                    candidates = self.names.get(site["lookup"], ())
                    target = candidates[0] if len(candidates) == 1 else None
                    edge = {k: v for k, v in site.items() if k != "lookup"}
                    edge.update(target=target, path=file["path"],
                                certainty="inferred" if target else "unknown")
                    if not target and site["lookup"]:
                        edge["method"] = "ambiguous" if candidates else "unresolved"
                self.add(edge)
                target = edge["target"]
                if edge["kind"] == "call" and target:
                    self.calls[target].append(edge)
                    if self.symbols[edge["source"]]["test"]:
                        self.add(edge | {"kind": "test", "method": "test_call"})

    def add(self, edge):
        self.edges += 1
        self.outgoing[edge["source"]].append(edge)
        if edge["target"]:
            self.incoming[edge["target"]].append(edge)
        else:
            self.unknown.append(edge)

    def matches(self, symbol):
        if symbol in self.symbols:
            return [self.symbols[symbol]]
        return sorted((s for s in self.symbols.values()
                       if symbol in (s["name"], _short(s))), key=_location)

    def lookup_table(self):
        """Même priorité que matches, pour plusieurs recherches sans parcours répétés."""
        names = {}
        for key, symbol in self.symbols.items():
            for name in {symbol["name"], _short(symbol)}:
                names[name] = None if name in names else key
        names.update((key, key) for key in self.symbols)
        return names

    def traverse(self, origin, depth, budget, limits):
        """Remonter uniquement les appels. La preuve reste orientée appelant → appelé."""
        visited = {origin}
        frontier = [(origin, [])]
        for distance in range(1, depth + 1):
            following = []
            for target, proof in frontier:
                for edge in self.calls[target]:
                    if not budget[0]:
                        limits.append("budget")
                        return
                    budget[0] -= 1
                    source = edge["source"]
                    if source not in visited:
                        visited.add(source)
                        following.append((source, [*proof, edge]))
            frontier = sorted(following, key=lambda x: _location(self.symbols[x[0]]))
            if not frontier:
                return
            for source, proof in frontier:
                symbol = self.symbols[source]
                yield dict(symbol=symbol, distance=distance, proof=proof, test=symbol["test"])
        if any(self.calls[source] for source, _ in frontier):
            limits.append("depth")

    def related(self, origin, depth, budget, limits):
        """Deux parcours orientés. Ne jamais repartir dans l'autre sens depuis un voisin."""
        kinds = RELATED
        visited = {"incoming": {origin}, "outgoing": {origin}}
        frontier = [(origin, direction, [], False) for direction in visited]
        for distance in range(1, depth + 2):
            following = []
            for current, direction, proof, hypothetical in frontier:
                reverse = direction == "incoming"
                edges = self.incoming if reverse else self.outgoing
                for edge in edges[current]:
                    if not budget[0]:
                        if "budget" not in limits:
                            limits.append("budget")
                        return
                    budget[0] -= 1
                    other = edge["source" if reverse else "target"]
                    if not other or other in visited[direction] or edge["kind"] not in kinds:
                        continue
                    if distance > depth:
                        if "depth" not in limits:
                            limits.append("depth")
                        return
                    visited[direction].add(other)
                    following.append((other, direction, [*proof, edge],
                                      hypothetical or edge["certainty"] == "hypothesis"))
            frontier = sorted(following, key=lambda x: _location(self.symbols[x[0]]))
            if not frontier:
                return
            for other, direction, proof, hypothetical in frontier:
                symbol = self.symbols[other]
                yield dict(symbol=symbol, distance=distance, proof=proof, direction=direction,
                           test=symbol["test"], certainty="hypothesis" if hypothetical else "inferred")


def _short(symbol):
    name = symbol["name"]
    if symbol.get("language", "python") != "python":
        return name.rsplit("::", 1)[-1].rsplit("\\", 1)[-1]
    return name.rsplit(".", 1)[-1]


def _take(items, limit, limits, reason="limit"):
    if len(items) > limit and reason not in limits:
        limits.append(reason)
    return items[:limit]


def _bound_output(result, limits, answer=None):
    """Les chemins de preuve peuvent répéter une longue chaîne de réexports."""
    remaining = 1024 * 1024
    if answer is not None:
        # Réserver aussi les champs fixes, compteurs, incertitudes et diagnostics v3.
        fixed = {k: v for k, v in result.items() if not isinstance(v, list)}
        remaining -= len(json.dumps(answer | {"results": fixed}, separators=(",", ":"))) + 512
        if remaining < 0:
            raise MapError("response_too_large")
    for items in result.values():
        if not isinstance(items, list):
            continue
        for i, item in enumerate(items):
            remaining -= len(json.dumps(item, separators=(",", ":"))) + int(answer is not None)
            if remaining < 0:
                del items[i:]
                if "output" not in limits:
                    limits.append("output")
                break


def _impact(graph, answer, origin, depth, budget, limit, include_related):
    result, limits = answer["results"], answer["limits"]
    result["definition"] = origin
    workset = answer["operation"] == "workset"
    if "provider" in origin:
        result["relations_known"] = origin["provider"] in ("python", "web")
        if not result["relations_known"]:
            limits.append("relations_unknown")
            result.update(total=None)
            if workset:
                result["files"] = []
            else:
                result.update(callers=[], incoming=[], outgoing=[])
            if include_related:
                result["related"] = []
            return
    if not workset:
        for key, edges in (("incoming", graph.incoming), ("outgoing", graph.outgoing)):
            result[key] = _take(edges[origin["id"]], limit, limits, "relations")
    items, paths, total = [], {origin["path"]}, 0
    budget, seen = [budget], {origin["id"]}
    for hit in graph.traverse(origin["id"], depth, budget, limits):
        seen.add(hit["symbol"]["id"])
        if workset:
            path = hit["symbol"]["path"]
            if path in paths:
                continue
            paths.add(path)
            hit.update(path=path, reason="test_candidate" if hit["test"] else "caller")
        total += 1
        if total <= limit:
            items.append(hit)
    result["files" if workset else "callers"] = items
    result["total"] = None if {"depth", "budget"}.intersection(limits) else total
    if total > limit:
        limits.append("limit")
    if include_related:
        related = result["related"] = []
        room = limit - len(items) if workset else limit
        for hit in graph.related(origin["id"], depth, budget, limits):
            symbol = hit["symbol"]
            if symbol["id"] in seen or workset and symbol["path"] in paths:
                continue
            if len(related) >= room:
                if "limit" not in limits:
                    limits.append("limit")
                break
            seen.add(symbol["id"])
            paths.add(symbol["path"])
            if workset:
                hit.update(path=symbol["path"], reason="test_candidate" if hit["test"] else "related")
            related.append(hit)


def _coverage(files, coverage, counts, limits):
    groups = defaultdict(Counter)
    for file in files:
        groups[file["language"]][file["state"]] += 1
    coverage["partials"] = counts["partial"]
    for capability, field in (("text", "text_files"), ("symbols", "symbol_files"),
                              ("relations", "relation_files")):
        coverage[field] = sum(capability in f["capabilities"] for f in files)
    names = _take(sorted(groups, key=lambda n: n or ""), 64, limits, "languages")
    coverage["by_language"] = []
    for name in names:
        c = groups[name]
        coverage["by_language"].append(
            dict(language=name, analyzed=c["analyzed"], partial=c["partial"], ignored=c["ignored"],
                 unsupported=c["unsupported"], errors=c["error"]))


def project(snapshot, answer, freshness, metrics, symbol=None, depth=3, budget=1000, limit=10,
            include_related=False, directory=None, search=None):
    files = snapshot["files"]
    counts = Counter(f["state"] for f in files)
    coverage = dict(inspected=len(files), analyzed=counts["analyzed"], ignored=counts["ignored"],
                    unsupported=counts["unsupported"], excluded=snapshot["excluded"],
                    errors=counts["error"], partial=counts["analyzed"] != len(files))
    web = snapshot["version"] == WEB_INDEX
    generic = snapshot["version"] == GENERIC_INDEX
    limits, result, op = answer["limits"], answer["results"], answer["operation"]
    if generic:
        _coverage(files, coverage, counts, limits)
    if web:
        groups = defaultdict(Counter)
        for file in files:
            groups[language(file["path"])][file["state"]] += 1
        coverage.update(partials=counts["partial"], by_language={
            name: dict(analyzed=c["analyzed"], partial=c["partial"], ignored=c["ignored"],
                       unsupported=c["unsupported"], errors=c["error"]) for name, c in groups.items()})
    answer.update(scope=snapshot["scope"], index_version=snapshot["version"],
                  extractors=snapshot["extractors"], built_at=snapshot["built_at"],
                  coverage=coverage, freshness=freshness, metrics=metrics)
    if freshness == "stale":
        answer.update(code=1, reason="stale", truncated=bool(limits))
        if generic:
            _bound_output(result, limits, answer)
        return answer
    graph = Graph(files, web=web, generic=generic) if web or generic else Graph(files)
    metrics.update(symbols=len(graph.symbols), relations=graph.edges, unresolved=len(graph.unknown))
    answer["uncertain"] = _take(graph.unknown, 5, limits, "uncertain")
    if (web or generic) and any(edge["method"] == "resolution_limit" for edge in graph.unknown):
        limits.append("resolution")
    if op == "status":
        if directory is not None:
            folders, files = children(files, directory)
            result["directories"] = _take(folders, limit, limits)
        result["files"] = [{k: f[k] for k in ("path", "state", "size", "module")}
                           for f in _take(files, limit, limits)]
        if generic:
            for item, file in zip(result["files"], files):
                item.update({k: file[k] for k in ("capabilities", "language", "provider", "reason")})
                item["diagnostics"] = file.get("diagnostics", [])
        if web:
            for item, file in zip(result["files"], files):
                item.update(language=language(file["path"]), diagnostics=file.get("diagnostics", []))
                if file["state"] == "ignored":
                    item["reason"] = "size_limit" if file["digest"] is None else "binary"
        result["exclusions"] = snapshot["exclusions"]
    elif op in ("find", "impact", "workset"):
        matches = graph.matches(symbol)
        if op == "find" or len(matches) != 1:
            result.update(matches=_take(matches, limit, limits), total=len(matches))
            if search is not None:
                result.update(candidates=search.items, candidate_total=search.total)
                if search.total > limit:
                    limits.append("candidates")
            if op != "find":
                answer.update(code=1, reason="ambiguous" if matches else "not_found")
        else:
            _impact(graph, answer, matches[0], depth, budget, limit, include_related)
    if web or generic:
        _bound_output(result, limits, answer if generic else None)
    answer["truncated"] = bool(limits)
    return answer
