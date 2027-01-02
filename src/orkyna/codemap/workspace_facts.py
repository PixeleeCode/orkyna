"""Port de faits F18 et projection du sous-ensemble OpenAPI 3.1 local."""

from collections.abc import Callable
from dataclasses import dataclass
import json
import math
import re

from .api import GENERIC_INDEX, MapError
from .registry import WEB_INDEX
from .workspace_config import METHODS

MAX_CONTRACT = 256 * 1024
MAX_OPERATIONS = 2048
MAX_HTTP = 16000


def _unique(items):
    result = dict(items)
    if len(result) != len(items):
        raise ValueError
    return result


def _inspect(value, depth=0):
    if depth > 32:
        raise ValueError
    if isinstance(value, dict):
        if value.keys() & {"$ref", "$dynamicRef", "operationRef", "callbacks", "webhooks"}:
            raise ValueError
        for child in value.values():
            _inspect(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _inspect(child, depth + 1)
    elif isinstance(value, float) and not math.isfinite(value):
        raise ValueError


def _operations(data):
    """Ne retenir que les identifiants et positions. None marque une ambiguïté."""
    doc = json.loads(data.decode("utf-8"), object_pairs_hook=_unique)
    _inspect(doc)
    if (not isinstance(doc, dict) or not re.fullmatch(r"3\.1\.[0-9]+", doc["openapi"])
            or not isinstance(doc["paths"], dict)):
        raise ValueError
    operations, count = {}, 0
    for path, group in doc["paths"].items():
        if not path.startswith("/") or len(path) > 1024 or not isinstance(group, dict):
            raise ValueError
        for key, op in group.items():
            if key in ("summary", "description", "servers", "parameters") or key.startswith("x-"):
                continue
            count += 1
            if count > MAX_OPERATIONS or key not in METHODS or not isinstance(op, dict):
                raise ValueError
            if "operationId" in op:
                name = op["operationId"]
                if not isinstance(name, str) or not 1 <= len(name) <= 256:
                    raise ValueError
                operations[name] = (key, path) if name not in operations else None
    return operations


class Contracts:
    """Collecteur appelé uniquement après vérification de tout l'inventaire."""

    def __init__(self, names):
        self.names = names
        self.operations = {}

    def collect(self, snapshot, files):
        for name in sorted(self.names):
            if name not in files:
                raise MapError("contract_denied", 2)
            size, _, data = files[name]
            if size > MAX_CONTRACT or data is None:
                raise MapError("contract_denied", 2)
            try:
                self.operations[name] = _operations(data)
            except (KeyError, ValueError, TypeError, RecursionError, OverflowError):
                self.operations[name] = None


@dataclass(frozen=True)
class HttpSite:
    owner: str
    line: int
    column: int
    key: str | None  # clé opaque déjà validée par le producteur


@dataclass(frozen=True)
class HttpFacts:
    fetches: tuple[HttpSite, ...] = ()
    routes: tuple[HttpSite, ...] = ()
    incomplete_routes: bool = False

    @classmethod
    def from_snapshot(cls, snapshot):
        if not (snapshot["version"] == WEB_INDEX or snapshot["version"] == GENERIC_INDEX
                and snapshot["extractors"]["web"] is not None):
            return None
        fetches, routes, partial = set(), set(), False
        for file in snapshot["files"]:
            if file["path"].endswith(".php") and file["state"] != "analyzed":
                partial = True
            for site in file["sites"]:
                if site["kind"] not in ("fetch", "route"):
                    continue
                group = routes if site["kind"] == "route" else fetches
                group.add(HttpSite(site["source"], site["line"], site["column"], site["lookup"]))
                if len(routes) + len(fetches) > MAX_HTTP:
                    raise MapError("workspace_limit", 2)
        return cls(tuple(sorted(fetches, key=_order)), tuple(sorted(routes, key=_order)), partial)


def _order(site):
    return site.owner, site.line, site.column, site.key or ""


@dataclass(frozen=True)
class MapView:
    """Instantané validé propre à la requête. Le port reste responsable de son identité."""

    snapshot: dict
    freshness: str
    metrics: dict
    check: Callable[[], None]
    http: HttpFacts | None
    contracts: dict
