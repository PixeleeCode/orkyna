"""Parcours en largeur et sélection de fichiers par identité qualifiée."""

from collections import defaultdict

from .graph import RELATED
from .workspace_links import end, identity, order


def _certainty(proof):
    levels = {edge["certainty"] for edge in proof}
    return "hypothesis" if "hypothesis" in levels else "declared" if "declared" in levels else "inferred"


def walk(relations, answer, project, symbol, direction, depth, budget, limit, related):
    origin = relations.symbol(project, symbol)
    definition = end(project, origin)
    result, limits, metrics = answer["results"], answer["limits"], answer["metrics"]
    workset = answer["operation"] == "workset"
    items = []
    result.update(definition=definition, direction=direction, relations_known=definition["relations_known"])
    result["files" if workset else "nodes"] = items

    reverse = direction == "incoming"
    here, there = ("target", "source") if reverse else ("source", "target")
    extra = defaultdict(list)
    for edge in (*relations.links, *relations.local_http):
        extra[identity(edge[here])].append(edge)

    def location(node):
        alias, key = node
        s = relations.graphs[alias].symbols[key]
        return alias, s["path"], s["line"], key

    def neighbors(node):
        alias, key = node
        graph = relations.graphs[alias]
        yield from extra.get(node, ())
        for e in (graph.incoming if reverse else graph.outgoing).get(key, ()):
            # Les sites HTTP sont déjà résolus avec toutes les destinations autorisées.
            if (not e["target"] or e["kind"] == "http" or e["kind"] not in RELATED
                    or not related and e["kind"] != "call"):
                continue
            yield dict(kind=e["kind"], certainty=e["certainty"],
                       source=end(alias, graph.symbols[e["source"]], e),
                       target=end(alias, graph.symbols[e["target"]]))

    start = identity(definition)
    paths = {(project, origin["path"])}
    parents = {start: None}
    frontier = [start]
    total = 0
    unknown = not definition["relations_known"]
    for distance in range(1, depth + 2):
        following = []
        for current in frontier:
            for edge in sorted(neighbors(current), key=order):
                if metrics["traversed"] >= budget:
                    limits.append("budget")
                    break
                metrics["traversed"] += 1
                other = identity(edge[there])
                if other in parents:
                    continue
                if distance > depth:
                    limits.append("depth")
                    break
                parents[other] = current, edge
                following.append(other)
            if "budget" in limits or "depth" in limits:
                break
        frontier = sorted(following, key=location)
        for node in frontier:
            name, key = node
            s = relations.graphs[name].symbols[key]
            point = end(name, s)
            unknown |= not point["relations_known"]
            file = (name, s["path"])
            if workset and file in paths:
                continue
            paths.add(file)
            total += 1
            if total > limit:
                continue
            proof, cursor = [], node
            while cursor != start:
                cursor, step = parents[cursor]
                proof.append(step)
            proof.reverse()
            reason = "caller" if reverse else "dependency"
            if proof[-1]["kind"] != "call":
                reason = proof[-1]["kind"]
            test = s.get("test", False)
            items.append(point | dict(distance=distance, test=test, certainty=_certainty(proof),
                                      reason="test_candidate" if test else reason, proof=proof))
        if not frontier or "budget" in limits or "depth" in limits:
            break

    if unknown:
        limits.append("relations_unknown")
    if relations.incomplete:
        limits.append("resolution")
    metrics["visited"] = len(parents)
    result["total"] = None if {"depth", "budget", "relations_unknown", "resolution"}.intersection(limits) else total
    if total > limit:
        limits.append("limit")
