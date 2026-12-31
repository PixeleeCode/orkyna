"""Lecteurs interchangeables et constructeur incrémental local."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime
import os

from ..core import utc
from ..output import OutputError
from .api import Access, CodeMapBuilder, CodeMapReader, Extractor, MapError, Observer, response
from .files import MAX_INDEX, inventory, locations, observe
from .format import canonical, decode, encode
from .graph import project
from .registry import Registry, key
from .storage import current, publish, vacant


def _metrics():
    return dict(read=0, bytes=0, hashed=0, analyzed=0, reused=0)


@contextmanager
def _local_errors():
    try:
        yield
    except OutputError:
        raise MapError("unsafe_path", 2) from None


def _position(scope, identity, observer):
    refs = dict(repository=None, branch=None, revision=None)
    if ".git" not in identity["exclude"]:
        refs = observer(scope.root)
    return dict(declared=identity, worktree=identity["root_id"], **refs)


def _matches(snapshot, position, files, exclusions):
    return (position == snapshot["scope"] and exclusions == snapshot["exclusions"]
            and {f["path"]: (f["size"], f["digest"]) for f in snapshot["files"]}
            == {p: (size, digest) for p, (size, digest, _) in files.items()})


def _verify(scope, observer, snapshot, metrics):
    identity, _ = locations(scope)
    if identity != snapshot["scope"]["declared"]:
        raise MapError("scope_mismatch", 2)
    files, excluded = inventory(scope, identity["exclude"], metrics)
    return _matches(snapshot, _position(scope, identity, observer), files, excluded)


class LocalReader(CodeMapReader):
    effects = ("read",)

    def __init__(self, access: Access, *, observer: Observer = observe, versions=None, extractors=None):
        super().__init__(access)
        self.observer = observer
        self.registry = Registry(extractors, versions)
        self.versions = self.registry.versions
        self.web = self.registry.web

    def _load(self, verify):
        with _local_errors():
            scope = self.access.scope
            identity, _ = locations(scope)
            snapshot = decode(current(scope.index), identity, self.versions, self.registry.index)
            metrics = _metrics()
            freshness = "unchecked"
            if verify:
                self.authorize(True)
                freshness = "fresh" if _verify(scope, self.observer, snapshot, metrics) else "stale"
            return snapshot, freshness, metrics

    def freeze(self):
        self.authorize()
        snapshot, _, _ = self._load(False)
        self.authorize()
        return MemoryReader(self.access, encode(snapshot), self.observer, versions=self.versions,
                            extractors="web" if self.web else None)


class MemoryReader(CodeMapReader):
    effects = ("read",)

    def __init__(self, access: Access, raw: bytes, observer: Observer = observe, *, versions=None,
                 extractors=None):
        super().__init__(access)
        self.authorize()
        self._scope = access.scope
        with _local_errors():
            identity, _ = locations(access.scope)
        registry = Registry(extractors, versions)
        self.web = registry.web
        self._snapshot = decode(raw, identity, registry.versions, registry.index)
        self.observer = observer

    def _load(self, verify):
        if self.access.scope != self._scope:
            raise MapError("scope_mismatch", 2)
        metrics = _metrics()
        freshness = "unchecked"
        if verify:
            with _local_errors():
                valid = _verify(self._scope, self.observer, self._snapshot, metrics)
            freshness = "fresh" if valid else "stale"
        return deepcopy(self._snapshot), freshness, metrics


def _facts(files, previous, extractors, metrics):
    result, total = [], 0
    changes = dict(added=0, modified=0, removed=len(previous.keys() - files.keys()))
    for path, (size, digest, data) in files.items():
        old = previous.get(path)
        if old and (old["size"], old["digest"]) == (size, digest):
            if old["state"] in ("analyzed", "partial", "error"):
                metrics["reused"] += 1
            file = old
        else:
            changes["added" if old is None else "modified"] += 1
            extractor = extractors.get(key(path)) or extractors.get(os.path.splitext(path)[1])
            if data is None or b"\0" in data:
                facts = dict(state="ignored", module=None, symbols=[], sites=[])
            elif extractor is None:
                facts = dict(state="unsupported", module=None, symbols=[], sites=[])
            else:
                metrics["analyzed"] += 1
                facts = extractor(path, data)
            file = facts | dict(path=path, size=size, digest=digest)
        total += len(canonical(file))
        if total > MAX_INDEX:
            raise MapError("index_limit", 2)
        result.append(file)
    return result, changes


class LocalBuilder(CodeMapBuilder):
    effects = ("read", "write_index")

    def __init__(self, access: Access, *, observer: Observer = observe,
                 extractors: dict[str, Extractor] | str | None = None, clock=lambda: datetime.now(UTC)):
        super().__init__(access)
        self.observer, self.clock = observer, clock
        self.registry = Registry(extractors)
        self.web = self.registry.web

    def _write(self, operation):
        with _local_errors():
            return self._build(operation)

    def _build(self, operation):
        scope = self.access.scope
        identity, parent = locations(scope)
        versions, version = self.registry.versions, self.registry.index
        previous, old = None, {}
        if operation == "build":
            vacant(scope.index)
        else:
            previous = current(scope.index)
            old = decode(previous, identity, versions, version)
        self.authorize(operation)
        extractors = self.registry.prepare(scope.root, identity["exclude"])
        position = _position(scope, identity, self.observer)
        metrics = _metrics()
        files, exclusions = inventory(scope, identity["exclude"], metrics)
        by_path = {f["path"]: f for f in old.get("files", [])}
        facts, changes = _facts(files, by_path, extractors, metrics)

        def guard():
            self.authorize(operation)
            actual, folder = locations(scope)
            if actual != identity or not os.path.samestat(parent, folder):
                raise MapError("scope_mismatch", 2)

        changed = not old or not _matches(old, position, files, exclusions)
        if changed:
            snapshot = dict(version=version, scope=position, extractors=versions,
                            built_at=utc(self.clock()).isoformat(), files=facts,
                            excluded=sum(exclusions.values()), exclusions=exclusions)
            raw = encode(snapshot)
            decode(raw, identity, versions, version)

            def verify_sources():
                guard()
                if not _verify(scope, self.observer, snapshot, metrics):
                    raise MapError("sources_changed")

            publish(scope.index, parent, previous, raw, guard, verify_sources)
        else:
            guard()
            if current(scope.index) != previous:
                raise MapError("index_changed")
            snapshot = old
        answer = project(snapshot, response(operation), "fresh", metrics)
        answer["results"] = dict(changes=changes, published=changed)
        return answer
