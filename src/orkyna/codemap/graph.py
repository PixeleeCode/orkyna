"""Résolution globale des faits et projections bornées, sans accès aux sources."""

from collections import defaultdict, Counter


def _location(item):
    return item["path"], item["line"], item["id"]


class Graph:
    def __init__(self, files):
        self.symbols = {}
        self.names = defaultdict(list)
        self.incoming = defaultdict(list)
        self.outgoing = defaultdict(list)
        self.calls = defaultdict(list)
        self.unknown = []
        self.edges = 0
        for file in files:
            for symbol in file["symbols"]:
                self.symbols[symbol["id"]] = symbol
                self.names[symbol["name"]].append(symbol["id"])
        for file in files:
            for symbol in file["symbols"]:
                if symbol["parent"]:
                    self.add(dict(kind="definition", source=symbol["parent"], target=symbol["id"],
                                  path=symbol["path"], line=symbol["line"], method="declaration",
                                  certainty="observed"))
            for site in file["sites"]:
                candidates = self.names.get(site["lookup"], ())
                target = candidates[0] if len(candidates) == 1 else None
                edge = {k: v for k, v in site.items() if k != "lookup"}
                edge.update(target=target, path=file["path"],
                            certainty="inferred" if target else "unknown")
                if not target and site["lookup"]:
                    edge["method"] = "ambiguous" if candidates else "unresolved"
                self.add(edge)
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
                       if symbol in (s["name"], s["name"].rsplit(".", 1)[-1])), key=_location)

    def traverse(self, origin, depth, budget, limits):
        """Remonter uniquement les appels. La preuve reste orientée appelant → appelé."""
        visited = {origin}
        frontier = [(origin, [])]
        steps = 0
        for distance in range(1, depth + 1):
            following = []
            for target, proof in frontier:
                for edge in self.calls[target]:
                    if steps == budget:
                        limits.append("budget")
                        return
                    steps += 1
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


def _take(items, limit, limits, reason="limit"):
    if len(items) > limit and reason not in limits:
        limits.append(reason)
    return items[:limit]


def _impact(graph, answer, origin, depth, budget, limit):
    result, limits = answer["results"], answer["limits"]
    result["definition"] = origin
    workset = answer["operation"] == "workset"
    if not workset:
        for key, edges in (("incoming", graph.incoming), ("outgoing", graph.outgoing)):
            result[key] = _take(edges[origin["id"]], limit, limits, "relations")
    items, paths, total = [], {origin["path"]}, 0
    for hit in graph.traverse(origin["id"], depth, budget, limits):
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


def project(snapshot, answer, freshness, metrics, symbol=None, depth=3, budget=1000, limit=10):
    files = snapshot["files"]
    counts = Counter(f["state"] for f in files)
    coverage = dict(inspected=len(files), analyzed=counts["analyzed"], ignored=counts["ignored"],
                    unsupported=counts["unsupported"], excluded=snapshot["excluded"],
                    errors=counts["error"], partial=counts["analyzed"] != len(files))
    answer.update(scope=snapshot["scope"], index_version=snapshot["version"],
                  extractors=snapshot["extractors"], built_at=snapshot["built_at"],
                  coverage=coverage, freshness=freshness, metrics=metrics)
    if freshness == "stale":
        answer.update(code=1, reason="stale")
        return answer
    graph = Graph(files)
    metrics.update(symbols=len(graph.symbols), relations=graph.edges, unresolved=len(graph.unknown))
    limits, result, op = answer["limits"], answer["results"], answer["operation"]
    answer["uncertain"] = _take(graph.unknown, 5, limits, "uncertain")
    if op == "status":
        result["files"] = [{k: f[k] for k in ("path", "state", "size", "module")}
                           for f in _take(files, limit, limits)]
        result["exclusions"] = snapshot["exclusions"]
    elif op in ("find", "impact", "workset"):
        matches = graph.matches(symbol)
        if op == "find" or len(matches) != 1:
            result.update(matches=_take(matches, limit, limits), total=len(matches))
            if op != "find":
                answer.update(code=1, reason="ambiguous" if matches else "not_found")
        else:
            _impact(graph, answer, matches[0], depth, budget, limit)
    answer["truncated"] = bool(limits)
    return answer
