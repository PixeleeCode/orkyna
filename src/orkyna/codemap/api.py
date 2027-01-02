"""Ports et contrôle du mandat Map. Aucun accès implicite au projet."""

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

INDEX = "orkyna.map.index/1"
RESPONSE = "orkyna.map.response/1"
GENERIC_INDEX = "orkyna.map.index/3"
GENERIC_RESPONSE = "orkyna.map.response/3"
READS = ("status", "find", "impact", "workset")
WRITES = ("build", "update")


class MapError(Exception):
    def __init__(self, reason: str, code: int = 1):
        super().__init__(reason)
        self.reason, self.code = reason, code


@dataclass(frozen=True)
class Scope:
    project: str
    root: Path
    index: Path
    exclude: tuple[str, ...] = ()


@dataclass(frozen=True)
class Access:
    scope: Scope
    grants: frozenset[str] = frozenset({"read"})
    mode: str = "mentor"
    denied: frozenset[str] = frozenset()
    permit: Callable[[Scope, str], bool] | None = None
    ctags_bin: Path | None = None

    def require(self, *operations: str) -> None:
        for op in operations:
            if (self.mode not in ("mentor", "local")
                    or op not in ("read", "verify", "search", "contract", "provider", *WRITES)
                    or (self.mode == "mentor" and op in (*WRITES, "provider"))):
                raise MapError("mode_denied", 2)
            if (op not in self.grants or op in self.denied
                    or self.permit is not None and self.permit(self.scope, op) is not True):
                raise MapError("permission_denied", 2)


class Observer(Protocol):
    def __call__(self, root: Path) -> dict: ...


class Extractor(Protocol):
    version: str

    def __call__(self, path: str, data: bytes) -> dict: ...


@dataclass(frozen=True, order=True)
class Declaration:
    line: int
    name: str
    kind: str
    language: str
    ordinal: int = 0


class SymbolProvider(Protocol):
    """Adaptateur de confiance fourni par l'hôte. Aucun droit d'ouvrir le projet."""

    name: str
    version: str

    def __call__(self, path: str, data: bytes) -> Iterable[Declaration]: ...


def response(operation: str, reason="ok", code=0) -> dict:
    return dict(schema_version=RESPONSE, operation=operation, code=code, reason=reason,
                allowed=code != 2, scope=None, freshness="unknown", coverage=None,
                truncated=False, limits=[], uncertain=[], metrics={}, results={})


def _execute(operation, action):
    try:
        return action()
    except MapError as exc:
        return response(operation, exc.reason, exc.code)
    except (OSError, UnicodeError):
        return response(operation, "io_error", 1)


class CodeMapReader(ABC):
    effects: tuple[str, ...] = ()
    web = False
    generic = False

    def __init__(self, access: Access):
        self.access = access

    def authorize(self, verify=False, search=False):
        self.access.require("read", *(("verify",) if verify else ()))
        if search:
            if not self.generic or not verify:
                raise MapError("invalid_request", 2)
            self.access.require("search")
        if self.effects != ("read",):
            raise MapError("effects_unknown", 2)

    @abstractmethod
    def _load(self, verify: bool, search=None) -> tuple[dict, str, dict]:
        """Instantané validé, fraîcheur et compteurs de la requête."""
        ...

    def workspace_view(self, verify: bool, contracts: frozenset[str]):
        """Capacité facultative. Fournir une MapView indépendante, sans corps de source."""
        raise MapError("workspace_unsupported", 2)

    def query(self, operation: str, *, symbol: str | None = None, verify=False,
              depth=3, budget=1000, limit=10, include_related=False,
              directory: str | None = None, candidates=False) -> dict:
        def run():
            if not self.generic:
                self.authorize(verify)
            if (operation not in READS or type(verify) is not bool
                    or type(candidates) is not bool
                    or candidates and (not self.generic or operation != "find" or not verify)
                    or directory is not None and (not self.generic or operation != "status")
                    or type(include_related) is not bool
                    or include_related and (not (self.web or self.generic)
                                            or operation not in ("impact", "workset"))
                    or (operation != "status" and
                        (not isinstance(symbol, str) or not 1 <= len(symbol.strip()) <= 1024))
                    or not all(type(v) is int and 1 <= v <= cap
                               for v, cap in ((depth, 20), (limit, 100), (budget, 50000)))):
                raise MapError("invalid_request", 2)
            from .generic import Search, check_directory
            if directory is not None:
                check_directory(directory, self.access.scope.exclude)
            search = Search(symbol, limit) if candidates else None
            if self.generic:
                self.authorize(verify, candidates)
            if search is None:
                snapshot, freshness, metrics = self._load(verify)
            else:
                snapshot, freshness, metrics = self._load(verify, search)
            if candidates:
                self.authorize(verify, True)
            else:
                self.authorize(verify)
            from .graph import project
            result = project(snapshot, response(operation), freshness, metrics,
                             symbol, depth, budget, limit, include_related, directory, search)
            if self.generic:
                self.authorize(verify, candidates)
            return result

        return _answer(self, operation, run)


def _answer(port, operation, run):
    answer = _execute(operation, run)
    if port.generic:
        answer["schema_version"] = GENERIC_RESPONSE
    elif port.web:
        from .registry import WEB_RESPONSE
        answer["schema_version"] = WEB_RESPONSE
    return answer


class CodeMapBuilder(ABC):
    effects: tuple[str, ...] = ()
    web = False
    generic = False
    uses_provider = False

    def __init__(self, access: Access):
        self.access = access

    def authorize(self, operation: str):
        if operation not in WRITES:
            raise MapError("invalid_request", 2)
        self.access.require("verify", operation)
        if operation == "update":
            self.access.require("read")
        expected = ("read", "write_index")
        if self.generic and self.uses_provider:
            self.access.require("provider")
            expected += ("provider",)
        if self.effects != expected:
            raise MapError("effects_unknown", 2)

    @abstractmethod
    def _write(self, operation: str) -> dict: ...

    def write(self, operation: str, *, write_index=False) -> dict:
        def run():
            self.authorize(operation)
            if write_index is not True:
                raise MapError("confirmation_required", 2)
            return self._write(operation)

        return _answer(self, operation, run)


def suggest(reader: CodeMapReader, symbol: str) -> dict:
    """Proposer un ensemble de lecture sans accès direct implicite aux sources."""
    def run():
        reader.authorize()
        return reader.query("workset", symbol=symbol)
    return _answer(reader, "workset", run) if reader.generic else _execute("workset", run)


def hypothesis(left: CodeMapReader, origin: str, right: CodeMapReader, destination: str) -> dict:
    """Deux autorisations avant la première lecture. Aucun ajout au graphe."""
    def run():
        left.authorize()
        right.authorize()
        ends = []
        for reader, name in ((left, origin), (right, destination)):
            answer = reader.query("find", symbol=name, limit=2)
            if answer["code"]:
                raise MapError(answer["reason"], answer["code"])
            matches = answer["results"]["matches"]
            if len(matches) != 1:
                raise MapError("ambiguous" if matches else "not_found")
            ends.append(dict(scope=answer["scope"], symbol=matches[0]))
        left.authorize()
        right.authorize()
        return response("hypothesis") | {"results": dict(origin=ends[0], destination=ends[1],
                                                       certainty="declared")}
    return (_answer(left if left.generic else right, "hypothesis", run)
            if left.generic or right.generic else _execute("hypothesis", run))
