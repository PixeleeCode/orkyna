"""V3 — textes éphémères, exploration de l'index et déclarations sans graphe."""

from collections import defaultdict
from dataclasses import asdict
from hashlib import sha256
import re

from .api import Declaration, MapError
from .files import MAX_DEPTH, MAX_FILE, exclusion, safe_name
from .python import PythonExtractor, _module
from .registry import LANGUAGES, WEB_VERSIONS, key, language

MAX_DECLARATIONS = 4096
CAPABILITIES = ("inventory", "text", "symbols", "relations")
_LABEL = re.compile(r"[\w][\w.+#-]{0,63}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,95}")


def check_directory(directory, extra):
    if directory == ".":
        return
    excluded = {part.casefold() for part in extra}
    if (not isinstance(directory, str) or len(directory) > 4096
            or directory.count("/") >= MAX_DEPTH
            or not all(safe_name(p) and not exclusion(p, excluded) for p in directory.split("/"))):
        raise MapError("invalid_request", 2)


def children(files, directory):
    prefix = "" if directory == "." else directory + "/"
    folders, direct = set(), []
    for file in files:
        path = file["path"]
        if path.startswith(prefix):
            name, sep, _ = path[len(prefix):].partition("/")
            if sep:
                folders.add(prefix + name)
            else:
                direct.append(file)
    if prefix and not (folders or direct):
        raise MapError("not_found")
    return [dict(path=p) for p in sorted(folders)], direct


class Search:
    """Un collecteur par requête. Seules les premières positions sont conservées."""

    def __init__(self, symbol, limit):
        if not re.fullmatch(r"\w{1,128}", symbol):
            raise MapError("invalid_request", 2)
        self.pattern = re.compile(r"\b" + re.escape(symbol) + r"\b")
        self.limit, self.total, self.items = limit, 0, []

    def collect(self, snapshot, files):
        for file in snapshot["files"]:
            if "text" not in file["capabilities"]:
                continue
            path = file["path"]
            data = files[path][2]
            if b"\0" in data:
                raise MapError("invalid_index")
            try:
                text = data.decode("utf-8")
            except UnicodeError:
                raise MapError("invalid_index") from None
            line, column, previous = 1, 0, 0
            for match in self.pattern.finditer(text):
                self.total += 1
                if self.total > self.limit:
                    continue
                # Intervalles disjoints, même pour une très longue ligne UTF-8.
                segment = text[previous:match.start()]
                if "\n" in segment:
                    line += segment.count("\n")
                    segment = segment.rsplit("\n", 1)[1]
                    column = 0
                column += len(segment.encode())
                previous = match.start()
                self.items.append(dict(path=path, line=line, column=column, evidence="text"))


def manifest(with_web, provider=None):
    return dict(text="utf8-lf/1", python=PythonExtractor.version,
                web=WEB_VERSIONS if with_web else None,
                declarations="sites/1", provider=provider)


def _identity(name, version):
    if (not isinstance(name, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name)
            or name in ("web", "python") or not isinstance(version, str)
            or not _VERSION.fullmatch(version)):
        raise MapError("provider_incompatible")
    return dict(name=name, version=version)


def provider_identity(provider):
    try:
        return _identity(provider.name, provider.version)
    except Exception:
        raise MapError("provider_incompatible") from None


def validate_manifest(value):
    provider = value["provider"]
    if provider is not None:
        try:
            provider = _identity(provider["name"], provider["version"])
        except MapError:
            raise MapError("invalid_index") from None
    if value != manifest(value["web"] is not None, provider):
        raise MapError("rebuild_required")


def simple_name(name):
    return (isinstance(name, str) and 1 <= len(name) <= 128 and name.isidentifier()
            and re.fullmatch(r"\w+", name) is not None)


def valid_declaration(d, lines):
    return (type(d) is Declaration and type(d.line) is int and 1 <= d.line <= lines
            and type(d.ordinal) is int and 0 <= d.ordinal < MAX_DECLARATIONS
            and simple_name(d.name)
            and isinstance(d.kind, str) and re.fullmatch(r"[A-Za-z][\w-]{0,63}", d.kind)
            and d.kind.casefold() not in ("reference", "ref", "call")
            and isinstance(d.language, str) and _LABEL.fullmatch(d.language))


def _symbol(path, provider, d):
    fields = dict(path=path, provider=provider, **asdict(d))
    identity = "\0".join(str(v) for v in fields.values()).encode()
    return dict(id="decl:" + sha256(identity).hexdigest(), **fields)


def _declarations(path, data, text, lines, provider, tool, guard):
    guard()
    facts, missing = set(), defaultdict(set)
    try:
        for i, d in enumerate(provider(path, data)):
            if i >= MAX_DECLARATIONS:
                raise MapError("provider_limit")
            if not valid_declaration(d, lines):
                raise MapError("provider_invalid")
            missing[d.line].add(d.name)
            facts.add(d)
    except MapError as exc:
        if exc.reason in ("provider_timeout", "provider_limit", "provider_invalid", "provider_incompatible",
                          "provider_failed", "permission_denied", "mode_denied", "scope_mismatch"):
            raise
        raise MapError("provider_failed") from None
    except Exception:
        raise MapError("provider_failed") from None
    guard()
    if facts:
        for number, row in enumerate(text.split("\n"), 1):
            if number in missing:
                for word in re.finditer(r"\w+", row):
                    missing[number].discard(word.group())
                if missing[number]:
                    raise MapError("provider_invalid")
    return [_symbol(path, tool, d) for d in sorted(facts)]


def _description(facts, path, tool):
    state = facts["state"]
    if tool in ("python", "web"):
        level = 2 if state == "error" else 4
        lang = language(path)
        reason = {"error": "analysis_error", "partial": "analysis_partial"}.get(state)
    else:
        languages = {s["language"] for s in facts["symbols"]}
        lang = next(iter(languages)) if len(languages) == 1 else None
        level = 3 if languages else 2
        reason = "relations_unknown" if languages else "no_symbols" if tool else "no_provider"
    return dict(capabilities=list(CAPABILITIES[:level]), language=lang, provider=tool, reason=reason)


def analyze(path, data, extractor, provider, guard, metrics):
    blank = dict(module=None, sites=[], symbols=[])
    reason = "size_limit" if data is None else "binary" if b"\0" in data else None
    if not reason:
        try:
            text = data.decode("utf-8")
        except UnicodeError:
            reason = "encoding"
    if reason:
        return dict(**blank, state="ignored", capabilities=["inventory"], lines=None,
                    provider=None, language=None, reason=reason)
    lines = text.count("\n") + 1
    if extractor is not None:
        tool = "python" if key(path) == ".py" else "web"
        metrics["analyzed"] += 1
        facts = extractor(path, data)
    else:
        tool = None
        if provider is not None:
            tool = provider_identity(provider)["name"]
            metrics["provider_calls"] += 1
            blank["symbols"] = _declarations(path, data, text, lines, provider, tool, guard)
        facts = dict(**blank, state="partial" if blank["symbols"] else "unsupported")
    return facts | dict(lines=lines) | _description(facts, path, tool)


def validate_file(file, versions, check):
    """Contrôles v3 en plus des invariants Python et web existants."""
    state, path, lines = file["state"], file["path"], file["lines"]
    if state == "ignored":
        reasons = ("size_limit",) if file["size"] > MAX_FILE else ("encoding", "binary")
        check(file["reason"] in reasons and file["capabilities"] == ["inventory"]
              and file["language"] is None and file["provider"] is None
              and lines is None and file["size"] > 0)
        return
    check(type(lines) is int and 1 <= lines <= file["size"] + 1)
    if key(path) == ".py":
        tool = "python"
        check(state in ("analyzed", "error") and file["module"] == _module(path))
        check(all(s["end"] <= file["size"] + 1 and len(s["name"]) <= 1024
                  for s in file["symbols"]))
        check(all(s["line"] <= file["size"] + 1 and s["column"] <= file["size"]
                  for s in file["sites"]))
    elif versions["web"] and key(path) in LANGUAGES:
        tool = "web"
        check(state in ("analyzed", "error", "partial"))
    else:
        tool = versions["provider"] and versions["provider"]["name"]
        symbols = file["symbols"]
        check(file["module"] is None and file["sites"] == [] and isinstance(symbols, list)
              and len(symbols) <= MAX_DECLARATIONS and (tool or not symbols)
              and state == ("partial" if symbols else "unsupported"))
        previous = None
        for s in symbols:
            d = Declaration(s["line"], s["name"], s["kind"], s["language"], s["ordinal"])
            check(valid_declaration(d, lines) and len(d.name.encode()) + d.line - 1 <= file["size"]
                  and (previous is None or previous < d) and s == _symbol(path, tool, d))
            previous = d
    check(all(file[k] == v for k, v in _description(file, path, tool).items()))
