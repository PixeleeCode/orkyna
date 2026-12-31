"""Instantané canonique de faits. Les cibles sont recalculées après validation."""

from datetime import datetime, timedelta
from hashlib import sha256
import json
import re

from .api import INDEX, MapError
from .files import MAX_BYTES, MAX_DEPTH, MAX_ENTRIES, MAX_FILE, MAX_INDEX, exclusion, safe_name
from .registry import WEB_INDEX, WEB_VERSIONS, LANGUAGES, key as extractor_key
from .web_facts import validate as validate_web


def _check(condition):
    if not condition:
        raise MapError("invalid_index")


def _number(value, minimum=0):
    return type(value) is int and value >= minimum


def _dotted(name):
    return isinstance(name, str) and 0 < len(name) <= 1024 and all(
        part.isidentifier() for part in name.split("."))


def _validate_facts(file):
    path = file["path"]
    symbols, sites = file["symbols"], file["sites"]
    _check(isinstance(symbols, list) and isinstance(sites, list))
    if file["state"] != "analyzed":
        _check(not symbols and not sites)
        return
    ids, imports = set(), set()
    for symbol in symbols:
        _check(symbol.keys() == {"id", "kind", "line", "end", "name", "path", "parent", "test"})
        _check(symbol["path"] == path and type(symbol["test"]) is bool
               and _number(symbol["line"], 1) and _number(symbol["end"], symbol["line"]))
        identifier = symbol["id"]
        if not ids:
            _check(symbol["kind"] == "module" and identifier == path + "#module"
                   and symbol["parent"] is None and symbol["name"] == file["module"])
        else:
            prefix = f"{path}#{symbol['line']}:"
            _check(symbol["parent"] in ids and symbol["kind"] in ("class", "method", "function")
                   and identifier.startswith(prefix) and identifier[len(prefix):].isdigit()
                   and symbol["name"].startswith(file["module"] + ".")
                   and _dotted(symbol["name"][len(file["module"]) + 1:]))
        _check(identifier not in ids)
        ids.add(identifier)
    _check(ids)
    for site in sites:
        _check(site.keys() == {"source", "kind", "line", "column", "expression", "lookup",
                               "method", "import_line"})
        _check(site["source"] in ids and site["kind"] in ("import", "call", "reference")
               and _number(site["line"], 1) and _number(site["column"])
               and site["method"] in ("explicit", "import", "lexical", "shadowed", "reassigned",
                                      "wildcard", "dynamic", "unresolved"))
        _check(all(site[key] is None or _dotted(site[key]) for key in ("expression", "lookup")))
        if site["kind"] == "import":
            imports.add(site["line"])
    for site in sites:
        line = site["import_line"]
        _check((line is None and site["method"] != "import") or
               (site["method"] == "import" and _number(line, 1) and line in imports))


def _validate(data, identity):
    _check(data.keys() == {"version", "scope", "extractors", "built_at", "files",
                           "excluded", "exclusions"})
    scope = data["scope"]
    if scope["declared"] != identity or scope["worktree"] != identity["root_id"]:
        raise MapError("scope_mismatch", 2)
    _check(scope.keys() == {"declared", "worktree", "repository", "branch", "revision"})
    for key in ("repository", "branch", "revision"):
        value = scope[key]
        _check(value is None or isinstance(value, str) and len(value) <= 1024
               and all(safe_name(n) for n in value.split("/")))
    _check(datetime.fromisoformat(data["built_at"]).utcoffset() == timedelta(0))
    counts = data["exclusions"]
    _check(counts.keys() <= {"default", "private", "custom", "binary"}
           and all(_number(v, 1) for v in counts.values())
           and _number(data["excluded"]) and data["excluded"] == sum(counts.values()))
    _check(isinstance(data["files"], list) and len(data["files"]) + data["excluded"] <= MAX_ENTRIES)
    previous, volume = "", 0
    for file in data["files"]:
        path = file["path"]
        web = data["version"] == WEB_INDEX and extractor_key(path) in LANGUAGES
        fields = {"path", "size", "digest", "module", "state", "symbols", "sites"}
        extracted = file["state"] in ("analyzed", "partial", "error")
        if web and extracted:
            fields.update(("diagnostics", "config"))
        _check(file.keys() == fields)
        parts = path.split("/")
        _check(previous < path and len(parts) <= MAX_DEPTH + 1
               and all(safe_name(p) and not exclusion(p, identity["exclude"]) for p in parts))
        previous = path
        _check(_number(file["size"]) and (extracted or file["state"] in ("ignored", "unsupported")))
        _check(web or file["state"] != "partial")
        if file["size"] > MAX_FILE:
            _check(file["digest"] is None and file["state"] == "ignored")
        else:
            volume += file["size"]
            _check(volume <= MAX_BYTES and re.fullmatch("[0-9a-f]{64}", file["digest"]))
        if web and extracted:
            validate_web(file, _check, identity["exclude"])
            continue
        if extracted:
            _check(isinstance(file["module"], str) and safe_name(file["module"]))
        else:
            _check(file["module"] is None)
        _validate_facts(file)
        if data["version"] == WEB_INDEX:
            for symbol in file["symbols"][1:]:
                column = symbol["id"].rsplit(":", 1)[-1]
                _check(column.isascii() and len(column) <= 6 and int(column) <= file["size"])


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode()


def encode(snapshot):
    payload = canonical(snapshot)
    raw = canonical(snapshot | {"checksum": sha256(payload).hexdigest()})
    if len(raw) > MAX_INDEX:
        raise MapError("index_limit", 2)
    return raw


def decode(raw, identity, versions, version=INDEX):
    if len(raw) > MAX_INDEX:
        raise MapError("index_limit", 2)
    try:
        data = json.loads(raw)
        if (data["version"] != version or data["extractors"] != versions
                or version == WEB_INDEX and versions != WEB_VERSIONS):
            raise MapError("rebuild_required")
        data.pop("checksum")
        _check(encode(data) == raw)
        _validate(data, identity)
        return data
    except (AttributeError, TypeError, KeyError, ValueError, RecursionError, OverflowError):
        raise MapError("invalid_index") from None
