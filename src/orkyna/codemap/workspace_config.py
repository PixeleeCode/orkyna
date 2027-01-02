"""Manifeste externe F18. Aucune découverte de dépôt ni expansion de chemin."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
import tomllib

from ..output import OutputError
from .api import MapError, Scope
from .files import MAX_DEPTH, PROTECTED, exclusion, read_file, regular, safe_name

SCHEMA = "orkyna.map.workspace/1"
MAX_MANIFEST = 128 * 1024
METHODS = frozenset(("get", "put", "post", "delete", "options", "head", "patch", "trace"))
_ALIAS = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}")
_COMMON = {"id", "from_project", "to_project", "kind"}
_BIND = {"source", "target"}
_CONTRACT = {"contract", "operation_id", "method", "path"}


@dataclass(frozen=True)
class Link:
    id: str
    from_project: str
    to_project: str
    kind: str
    source: str | None = None
    target: str | None = None
    contract: str | None = None
    operation_id: str | None = None
    method: str | None = None
    path: str | None = None


def _check(condition):
    if not condition:
        raise MapError("invalid_workspace", 2)


def _alias(value):
    _check(isinstance(value, str) and _ALIAS.fullmatch(value) and safe_name(value))


def valid_symbol(name):
    return isinstance(name, str) and 1 <= len(name) <= 1024 and name.strip() and name.isprintable()


def _relative(value):
    _check(isinstance(value, str) and 1 <= len(value) <= 4096)
    parts = value.split("/")
    _check(len(parts) <= MAX_DEPTH + 1 and all(safe_name(p) and p.casefold() not in PROTECTED
                                               and "$" not in p and "%" not in p for p in parts))
    return Path(*parts)


def validate(scopes, links, manifest=None):
    """Les mêmes invariants s'appliquent aux mandats construits en mémoire."""
    _check(2 <= len(scopes) <= 8 and len(links) <= 256)
    aliases, roots, indexes = set(), [], set()
    for name, scope in scopes.items():
        _alias(name)
        _check(scope.project == name and name.casefold() not in aliases)
        aliases.add(name.casefold())
        _check(scope.root.is_absolute() and scope.index.is_absolute()
               and scope.index not in indexes and scope.index != manifest)
        _check(not any(scope.root.is_relative_to(r) or r.is_relative_to(scope.root) for r in roots))
        roots.append(scope.root)
        indexes.add(scope.index)
    for root in roots:
        _check(not any(index.is_relative_to(root) for index in indexes))
        _check(manifest is None or not manifest.is_relative_to(root))

    ids, bindings = set(), set()
    for link in links:
        _check(isinstance(link, Link))
        _alias(link.id)
        _check(link.id.casefold() not in ids)
        ids.add(link.id.casefold())
        a, b = link.from_project, link.to_project
        _check(a in scopes and b in scopes and a != b and link.kind in ("declared", "http", "openapi"))
        if link.kind == "http":
            _check(link.source is None and link.target is None)
        else:
            _check(valid_symbol(link.source) and valid_symbol(link.target))
        key = (a, b, link.source, link.target)
        _check(key not in bindings)
        bindings.add(key)
        if link.kind != "openapi":
            _check(all(getattr(link, k) is None for k in _CONTRACT))
            continue
        path = _relative(link.contract)
        extra = {n.casefold() for n in scopes[b].exclude}
        _check(path.suffix.lower() == ".json" and not any(exclusion(p, extra) for p in path.parts))
        _check(valid_symbol(link.operation_id) and len(link.operation_id) <= 256
               and isinstance(link.method, str) and link.method.isascii()
               and link.method.lower() in METHODS and valid_symbol(link.path)
               and link.path.startswith("/") and not link.path.startswith("//")
               and not any(c in link.path for c in "?#\\") and ".." not in link.path.split("/"))


def _parse(raw, path):
    doc = tomllib.loads(raw.decode("utf-8"))
    _check(doc.keys() <= {"schema_version", "projects", "links"} and doc["schema_version"] == SCHEMA)
    projects, rows = doc["projects"], doc.get("links", [])
    _check(type(projects) is list and 2 <= len(projects) <= 8 and type(rows) is list and len(rows) <= 256)
    scopes, modes, links = {}, {}, []
    for item in projects:
        _check(type(item) is dict and item.keys() <= {"id", "root", "index", "extractors", "exclude"})
        name, mode, extra = item["id"], item["extractors"], item.get("exclude", [])
        _alias(name)
        _check(name not in scopes and mode in ("python", "web", "generic") and type(extra) is list
               and all(isinstance(n, str) and safe_name(n) for n in extra))
        scopes[name] = Scope(name, path.parent / _relative(item["root"]),
                             path.parent / _relative(item["index"]), tuple(extra))
        modes[name] = mode
    for row in rows:
        _check(type(row) is dict)
        fields = {"declared": _BIND, "http": set(), "openapi": _BIND | _CONTRACT}
        _check(row.keys() == _COMMON | fields[row["kind"]])
        links.append(Link(**row))
    validate(scopes, links, path)
    return scopes, modes, tuple(links)


def file_stamp(path):
    info = regular(path)
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _document(path):
    raw = read_file(path, MAX_MANIFEST)
    return raw, (file_stamp(path), sha256(raw).digest())


def load(path):
    """Épingler le document choisi, y compris si son horodatage est restauré."""
    try:
        path = Path(path).absolute()
        _check(not path.drive.startswith("\\\\") and path.suffix.lower() == ".toml"
               and not exclusion(path.name)
               and all(safe_name(p) and p.casefold() not in PROTECTED for p in path.parts[1:]))
        raw, stamp = _document(path)
        scopes, modes, links = _parse(raw, path)
    except (OSError, OutputError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        raise MapError("invalid_workspace", 2) from None

    invalid = False

    def check_document():
        nonlocal invalid
        try:
            invalid = invalid or _document(path)[1] != stamp
        except (OSError, OutputError, MapError):
            invalid = True
        if invalid:
            raise MapError("workspace_changed", 2)

    return scopes, modes, links, check_document
