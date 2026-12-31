"""Mesure locale reproductible sur le trajet témoin de J10."""

import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from orkyna.codemap import Access, LocalBuilder, LocalReader, Scope

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from codemap_web_fixture import CONTROLLER, PRICE, boutique, switch
sys.path.pop(0)


def score(result):
    js, ts, vue = "front/http.js::requete", "front/devis.ts::chargerTotal", "Devis::charger"
    expected = {(CONTROLLER, PRICE, 9, "call"), (js, CONTROLLER, 2, "http"),
                (ts, js, 4, "call"), (vue, ts, 9, "call"), ("Devis", vue, 3, "handler")}
    hits = result["callers"] + result["related"]
    names = {hit["symbol"]["id"]: hit["symbol"]["name"] for hit in hits}
    names[result["definition"]["id"]] = result["definition"]["name"]
    actual = {(names.get(e["source"]), names.get(e["target"]), e["line"], e["kind"])
              for hit in hits for e in hit["proof"]}
    return dict(correct=len(expected & actual), missing=len(expected - actual),
                incorrect=len(actual - expected))


def main():
    with TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        scope = Scope("boutique", boutique(base / "web"), base / "map.json")
        access = Access(scope, frozenset({"read", "verify", "build", "update"}), "local")
        builder = LocalBuilder(access, extractors="web")
        reader = LocalReader(access, extractors="web")
        for op in ("build", "impact", "verify", "update"):
            if op == "update":
                switch(scope.root)
            start = perf_counter()
            if op in ("build", "update"):
                result = builder.write(op, write_index=True)
            else:
                result = reader.query("impact", symbol=PRICE, include_related=True, depth=8,
                                      verify=op == "verify")
            ms = (perf_counter() - start) * 1000
            if result["code"]:
                raise RuntimeError(result["reason"])
            info = dict(operation=op, ms=round(ms, 2), index_bytes=scope.index.stat().st_size,
                        **result["metrics"])
            if op in ("impact", "verify"):
                info.update(score(result["results"]))
            print(json.dumps(info))


if __name__ == "__main__":
    main()
