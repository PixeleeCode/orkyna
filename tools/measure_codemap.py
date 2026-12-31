"""Comparaison F09 reproductible sur des sources fabriquées, sans seuil de durée."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from orkyna.codemap import Access, LocalBuilder, LocalReader, Scope
from orkyna.codemap import graph
from orkyna.codemap.api import INDEX, response
from orkyna.codemap.files import inventory, locations, observe
from orkyna.codemap.format import canonical
from orkyna.codemap.graph import project
from orkyna.codemap.local import _facts, _metrics, _position
from orkyna.codemap.python import PythonExtractor

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from codemap_fixture import CALLERS, PORT, PRICE, boutique, switch
sys.path.pop(0)


def direct(scope, symbol):
    """Résoudre la question à neuf, sans construire ni consulter un index sur disque."""
    identity, _ = locations(scope)
    metrics = _metrics()
    sources, excluded = inventory(scope, identity["exclude"], metrics)
    extractor = PythonExtractor()
    facts, _ = _facts(sources, {}, {".py": extractor}, metrics)
    snapshot = dict(files=facts, excluded=sum(excluded.values()), exclusions=excluded,
                    scope=_position(scope, identity, observe), built_at=None, version=INDEX,
                    extractors={".py": extractor.version})
    return project(snapshot, response("impact"), "fresh", metrics, symbol)


def score(result, target):
    expected = set(zip(CALLERS, [target, *CALLERS[:-1]]))
    names = {r["symbol"]["id"]: r["symbol"]["name"] for r in result["callers"]}
    names[result["definition"]["id"]] = result["definition"]["name"]
    actual = {(names[e["source"]], names[e["target"]])
              for r in result["callers"] for e in r["proof"]}
    return dict(found=len(expected & actual), missed=len(expected - actual),
                incorrect=len(actual - expected))


def measure(scope, label, action, target=None):
    reads = []
    original = os.fdopen
    resolve = graph.Graph
    resolution = 0.0

    def timed_resolution(files):
        nonlocal resolution
        start = perf_counter()
        result = resolve(files)
        resolution += perf_counter() - start
        return result

    @contextmanager
    def counted(fd, mode):
        with original(fd, mode) as stream:
            class Counter:
                def read(self, size):
                    data = stream.read(size)
                    reads.append(len(data))
                    return data
            yield Counter()

    with patch.object(os, "fdopen", counted), patch.object(graph, "Graph", timed_resolution):
        start = perf_counter()
        answer = action()
        duration = perf_counter() - start
    if answer["code"]:
        raise RuntimeError(answer["reason"])
    metrics = answer["metrics"]
    return dict(operation=label, reads=len(reads), bytes_read=sum(reads),
                source_reads=metrics["read"], analyzed=metrics["analyzed"],
                reused=metrics["reused"], relations=metrics["relations"],
                index_bytes=scope.index.stat().st_size if scope.index.exists() else 0,
                ms=round(duration * 1000, 2), resolution_ms=round(resolution * 1000, 3),
                response_bytes=len(canonical(answer)),
                score=score(answer["results"], target) if target else None)


def scenario(extra):
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        scope = Scope("boutique", boutique(base / "Boutique démo", extra), base / "carte.json")
        access = Access(scope, frozenset({"read", "verify", "build", "update"}), "local")
        builder, reader = LocalBuilder(access), LocalReader(access)
        rows = [
            measure(scope, "direct", lambda: direct(scope, PRICE), PRICE),
            measure(scope, "build", lambda: builder.write("build", write_index=True)),
            measure(scope, "impact", lambda: reader.query("impact", symbol=PRICE), PRICE),
            measure(scope, "impact_verify",
                    lambda: reader.query("impact", symbol=PRICE, verify=True), PRICE),
        ]
        switch(scope.root)
        rows.extend([
            measure(scope, "update", lambda: builder.write("update", write_index=True)),
            measure(scope, "direct_after", lambda: direct(scope, PORT), PORT),
            measure(scope, "impact_after", lambda: reader.query("impact", symbol=PORT), PORT),
        ])
        return rows


if __name__ == "__main__":
    print(json.dumps({extra: scenario(extra) for extra in (0, 250)}, indent=2))
