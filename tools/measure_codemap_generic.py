"""F17 — mesures locales sur les deux tailles d'atelier, sans réseau ni Ctags."""

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from orkyna.codemap import Access, LocalBuilder, LocalReader, Scope

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from codemap_generic_fixture import FixtureProvider, QUERY, atelier
sys.path.pop(0)


@contextmanager
def count_reads():
    """Compter aussi les lectures de l'index et du fichier avant publication."""
    volumes = []
    original = os.fdopen

    @contextmanager
    def counted(fd, mode):
        with original(fd, mode) as stream:
            class Counter:
                def read(self, size):
                    data = stream.read(size)
                    volumes.append(len(data))
                    return data
            yield Counter()

    with patch.object(os, "fdopen", counted):
        yield volumes


def measure(parent, extra):
    root = atelier(parent / "atelier", extra)
    scope = Scope("atelier", root, parent / "atelier.json", ("private",))
    access = Access(scope, frozenset({"read", "verify", "build", "update", "search", "provider"}),
                    mode="local")
    provider = FixtureProvider()
    builder = LocalBuilder(access, extractors="generic", provider=provider)
    reader = LocalReader(access, extractors="generic")
    for step, action in (
        ("build", lambda: builder.write("build", write_index=True)),
        ("fast", lambda: reader.query("find", symbol="QuoteRate")),
        ("verified", lambda: reader.query("find", **QUERY)),
        ("unchanged", lambda: builder.write("update", write_index=True)),
        ("modified", lambda: builder.write("update", write_index=True)),
    ):
        if step == "modified":
            (root / "rules/NOTICE").write_bytes(b"OtherRate\n")
        before = len(provider.calls)
        with count_reads() as reads:
            start = perf_counter()
            answer = action()
            elapsed = perf_counter() - start
        if answer["code"]:
            raise RuntimeError(answer["reason"])
        counts = answer["coverage"]
        metrics = answer["metrics"]
        files = counts["inspected"]
        row = dict(step=step, files=files, reads=len(reads), bytes_read=sum(reads),
                   source_reads=metrics["read"], source_bytes=metrics["bytes"],
                   reused=metrics["reused"], provider_calls=len(provider.calls) - before,
                   symbols=metrics["symbols"], mentions=answer["results"].get("candidate_total"),
                   coverage={k: round(counts[k] / files, 4)
                             for k in ("text_files", "symbol_files", "relation_files")},
                   index_bytes=scope.index.stat().st_size, milliseconds=round(elapsed * 1000, 2),
                   response_bytes=len(json.dumps(answer, ensure_ascii=False,
                                                 separators=(",", ":")).encode()))
        print(json.dumps(row, ensure_ascii=False))


if __name__ == "__main__":
    for size in (0, 250):
        with TemporaryDirectory() as work:
            measure(Path(work).resolve(), size)
