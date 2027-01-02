"""Lecteurs interchangeables et constructeur incrémental local."""

from contextlib import contextmanager
from copy import deepcopy
from datetime import UTC, datetime
import os
from pathlib import Path

from ..core import utc
from ..output import OutputError
from .api import (Access, CodeMapBuilder, CodeMapReader, Extractor, MapError, Observer,
                  SymbolProvider, response)
from .files import MAX_INDEX, inventory, locations, observe
from .format import canonical, decode, encode
from .generic import analyze, manifest, provider_identity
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


def _verify(scope, observer, snapshot, metrics, collector=None, guard=None):
    identity, _ = locations(scope)
    if identity != snapshot["scope"]["declared"]:
        raise MapError("scope_mismatch", 2)
    files, excluded = inventory(scope, identity["exclude"], metrics)
    if not _matches(snapshot, _position(scope, identity, observer), files, excluded):
        return False
    if collector is not None:
        guard()
        collector.collect(snapshot, files)
    return True


def _workspace_view(reader, verify, contracts, *, memory=False):
    from .workspace_config import file_stamp
    from .workspace_facts import Contracts, HttpFacts, MapView

    scope = reader.access.scope

    def authorize():
        reader.authorize(verify)
        if reader.access.scope != scope:
            raise MapError("scope_mismatch", 2)
        if contracts:
            if not verify:
                raise MapError("invalid_request", 2)
            reader.access.require("contract")

    authorize()
    with _local_errors():
        identity, parent = locations(scope)
        if not memory:
            try:
                stamp = file_stamp(scope.index)
            except FileNotFoundError:
                raise MapError("index_missing") from None
        snapshot, _, metrics = reader._load(False)
        metrics["index_bytes"] = 0 if memory else stamp[2]
        documents = Contracts(contracts)
        if verify:
            authorize()
            if not _verify(scope, reader.observer, snapshot, metrics,
                           documents if contracts else None, authorize):
                raise MapError("stale")

    def check():
        authorize()
        with _local_errors():
            actual, folder = locations(scope)
            if (actual != identity or not os.path.samestat(folder, parent)
                    or actual != snapshot["scope"]["declared"]):
                raise MapError("scope_mismatch", 2)
            if memory:
                if reader._snapshot != snapshot:
                    raise MapError("index_changed")
            elif file_stamp(scope.index) != stamp:
                raise MapError("index_changed")
            if verify and _position(scope, identity, reader.observer) != snapshot["scope"]:
                raise MapError("stale")

    return MapView(snapshot, "fresh" if verify else "unchecked", metrics, check,
                   HttpFacts.from_snapshot(snapshot), documents.operations)


class LocalReader(CodeMapReader):
    effects = ("read",)

    def __init__(self, access: Access, *, observer: Observer = observe, versions=None, extractors=None):
        super().__init__(access)
        self.observer = observer
        self.registry = Registry(extractors, versions)
        self.versions = self.registry.versions
        self.web = self.registry.web
        self.generic = self.registry.generic

    def _load(self, verify, search=None):
        with _local_errors():
            scope = self.access.scope
            identity, _ = locations(scope)
            snapshot = decode(current(scope.index), identity, self.versions, self.registry.index)
            metrics = _metrics()
            freshness = "unchecked"
            if verify:
                def guard():
                    if search is None:
                        self.authorize(True)
                    else:
                        self.authorize(True, True)

                guard()
                fresh = _verify(scope, self.observer, snapshot, metrics, search, guard)
                freshness = "fresh" if fresh else "stale"
            return snapshot, freshness, metrics

    def workspace_view(self, verify, contracts):
        return _workspace_view(self, verify, contracts)

    def freeze(self):
        self.authorize()
        snapshot, _, _ = self._load(False)
        self.authorize()
        return MemoryReader(self.access, encode(snapshot), self.observer, versions=self.versions,
                            extractors="generic" if self.generic else "web" if self.web else None)


class MemoryReader(CodeMapReader):
    effects = ("read",)

    def workspace_view(self, verify, contracts):
        return _workspace_view(self, verify, contracts, memory=True)

    def __init__(self, access: Access, raw: bytes, observer: Observer = observe, *, versions=None,
                 extractors=None):
        super().__init__(access)
        self.authorize()
        self._scope = access.scope
        with _local_errors():
            identity, _ = locations(access.scope)
        registry = Registry(extractors, versions)
        self.web = registry.web
        self.generic = registry.generic
        self._snapshot = decode(raw, identity, registry.versions, registry.index)
        self.observer = observer

    def _load(self, verify, search=None):
        if self.access.scope != self._scope:
            raise MapError("scope_mismatch", 2)
        metrics = _metrics()
        freshness = "unchecked"
        if verify:
            with _local_errors():
                valid = _verify(self._scope, self.observer, self._snapshot, metrics, search,
                                lambda: self.authorize(True, True))
            freshness = "fresh" if valid else "stale"
        return deepcopy(self._snapshot), freshness, metrics


def _facts(files, previous, extractors, metrics, *, generic=False, provider=None, guard=None):
    result, total = [], 0
    changes = dict(added=0, modified=0, removed=len(previous.keys() - files.keys()))
    for path, (size, digest, data) in files.items():
        old = previous.get(path)
        if old and (old["size"], old["digest"]) == (size, digest):
            if generic or old["state"] in ("analyzed", "partial", "error"):
                metrics["reused"] += 1
            file = old
        else:
            changes["added" if old is None else "modified"] += 1
            extractor = extractors.get(key(path)) or extractors.get(os.path.splitext(path)[1])
            if generic:
                facts = analyze(path, data, extractor, provider, guard, metrics)
            elif data is None or b"\0" in data:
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
                 extractors: dict[str, Extractor] | str | None = None, clock=lambda: datetime.now(UTC),
                 with_web=False, provider: SymbolProvider | None = None, ctags_bin: Path | None = None):
        super().__init__(access)
        self.observer, self.clock = observer, clock
        self.registry = Registry(extractors, with_web=with_web)
        self.web = self.registry.web
        self.generic = self.registry.generic
        self.provider, self.ctags_bin = provider, ctags_bin
        if self.uses_provider:
            self.effects += ("provider",)

    @property
    def uses_provider(self):
        return self.provider is not None or self.ctags_bin is not None

    def authorize(self, operation):
        if (type(self.registry.with_web) is not bool
                or not self.generic and (self.registry.with_web or self.uses_provider)
                or self.provider is not None and self.ctags_bin is not None):
            raise MapError("invalid_request", 2)
        super().authorize(operation)
        if self.ctags_bin is not None and (not isinstance(self.ctags_bin, Path)
                                           or self.access.ctags_bin != self.ctags_bin):
            raise MapError("permission_denied", 2)

    @contextmanager
    def _provider(self, guard):
        if self.ctags_bin is not None:
            from .ctags import session
            with session(self.ctags_bin, self.access.scope, guard) as provider:
                yield provider
        else:
            yield self.provider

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

        def guard():
            self.authorize(operation)
            actual, folder = locations(scope)
            if actual != identity or not os.path.samestat(parent, folder):
                raise MapError("scope_mismatch", 2)

        self.authorize(operation)
        if self.generic and old:
            config = old["extractors"]
            if (bool(config["web"]) != self.registry.with_web
                    or bool(config["provider"]) != self.uses_provider
                    or self.ctags_bin is not None and config["provider"]["name"] != "ctags"):
                raise MapError("rebuild_required")
        extractors = self.registry.prepare(scope.root, identity["exclude"])
        position = _position(scope, identity, self.observer)
        metrics = _metrics()
        with self._provider(guard) as provider:
            if self.generic:
                metrics["provider_calls"] = 0
                info = None
                if provider is not None:
                    info = provider_identity(provider)
                versions = manifest(self.registry.with_web, info)
                if old and old["extractors"] != versions:
                    raise MapError("rebuild_required")
            files, exclusions = inventory(scope, identity["exclude"], metrics)
            by_path = {f["path"]: f for f in old.get("files", [])}
            facts, changes = _facts(files, by_path, extractors, metrics, generic=self.generic,
                                    provider=provider, guard=lambda: self.authorize(operation))
            if provider is not None and provider_identity(provider) != versions["provider"]:
                raise MapError("provider_incompatible")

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
        if self.generic:
            self.authorize(operation)
        return answer
