"""Vocabulaire fermé des faits web v2, partagé entre écriture et lecture."""

from hashlib import sha256
import posixpath
import re

from .files import exclusion, safe_name
from .registry import language

MAX_FACTS = 4096
MAX_DIAGNOSTICS = 16
SYMBOLS = {
    "php": {"class", "interface", "trait", "property", "method", "function"},
    "javascript": {"function", "class", "method", "value"},
    "typescript": {"function", "class", "method", "value", "type", "interface", "enum", "signature"},
    "config": set(),
}
SYMBOLS["vue"] = SYMBOLS["typescript"] | {"prop", "event"}
SITES = {
    "php": {"import", "function_import", "call", "new", "extends", "implements", "trait",
            "type", "include", "route", "reference"},
    "javascript": {"import", "export", "call", "new", "extends", "fetch"},
    "config": set(),
}
SITES["typescript"] = SITES["javascript"] | {"import_type", "export_type", "type", "implements"}
SITES["vue"] = SITES["typescript"] | {"component", "handler", "template_call"}
METHODS = {"explicit", "import", "lexical", "this", "shadowed", "dynamic", "unresolved",
           "namespace", "typed", "static", "require", "reexport", "relative", "symfony",
           "fetch", "magic", "external", "type_only"}
DIAGNOSTICS = {"encoding", "syntax", "node_limit", "depth_limit", "fact_limit", "name_limit",
               "dynamic", "external_block", "preprocessor", "template", "expression_limit",
               "unsupported", "configuration", "magic", "dynamic_route", "dynamic_fetch"}
IDENT = r"[$\w]+"
QUALIFIED = re.compile(rf"\\?{IDENT}(?:(?:\\|::|\.){IDENT})*")
VERBS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
PUBLIC_PATHS = {"/api/total", "/api/solde"}


def endpoint(verb, path):
    if not isinstance(verb, str) or not isinstance(path, str) or len(path) > 160:
        return None
    if verb.upper() not in VERBS or not re.fullmatch(r"/[A-Za-z_-]+(?:/[A-Za-z_-]+)*/?", path):
        return None
    if any(len(part) > 32 or exclusion(part) for part in path.split("/") if part):
        return None
    # Seuls les deux chemins publics de recette sont affichés en clair.
    safe = path if path in PUBLIC_PATHS else "sha256:" + sha256(path.encode()).hexdigest()
    return verb.upper() + " " + safe


def specifier(value, path, extra=()):
    if not isinstance(value, str) or not 1 <= len(value) <= 512:
        return None
    if not value.startswith(("./", "../", "@/")) or not re.fullmatch(r"[@\w./-]+", value):
        return None
    if value.startswith("@/") and ".." in value.split("/"):
        return None
    dest = posixpath.normpath(posixpath.join(posixpath.dirname(path), value))
    if dest == ".." or dest.startswith("../"):
        return None
    if all(p in (".", "..") or safe_name(p) and not exclusion(p, extra) for p in value.split("/")):
        return value
    return None


def directory(value, extra=()):
    return (isinstance(value, str) and len(value) <= 512 and
            (value == "." or all(re.fullmatch(r"[\w.-]+", p) and safe_name(p)
                                 and not exclusion(p, extra) for p in value.split("/"))))


def symbol_id(symbol):
    keys = ("language", "path", "name", "kind", "parent", "line", "column")
    raw = "\0".join(str(symbol[k]) for k in keys)
    return symbol["language"] + ":" + sha256(raw.encode()).hexdigest()


def validate(file, check, extra):
    path, state = file["path"], file["state"]
    lang = language(path)
    symbols, sites, diagnostics, config = (file[k] for k in ("symbols", "sites", "diagnostics", "config"))
    check(lang in SYMBOLS and file["module"] == path)
    check(all(isinstance(x, list) for x in (symbols, sites, diagnostics, config)))
    check(len(symbols) + len(sites) <= MAX_FACTS and len(diagnostics) <= MAX_DIAGNOSTICS)
    check(bool(diagnostics) == (state in ("partial", "error")))
    check(len(config) <= 64 and (not config or lang == "config" and state == "analyzed"))
    for prefix, folder in config:
        check(isinstance(prefix, str) and len(prefix) <= 256 and directory(folder, extra))
        check(prefix == "@" if path == "tsconfig.json" else re.fullmatch(r"(?:\w+\\)+", prefix))

    def position(line, column):
        return (type(line) is int and 1 <= line <= file["size"] + 1 and
                type(column) is int and 0 <= column <= file["size"])

    for diagnostic in diagnostics:
        check(diagnostic.keys() == {"line", "column", "reason"} and
              diagnostic["reason"] in DIAGNOSTICS and position(diagnostic["line"], diagnostic["column"]))
    if state == "error":
        check(not symbols and not sites)
        return
    ids = set()
    for symbol in symbols:
        check(symbol.keys() == {"id", "language", "kind", "name", "line", "column", "end",
                                "parent", "test", "path"})
        check(symbol["language"] == lang and symbol["path"] == path and type(symbol["test"]) is bool)
        check(position(symbol["line"], symbol["column"]) and position(symbol["end"], 0)
              and symbol["line"] <= symbol["end"])
        check(symbol["id"] == symbol_id(symbol) and symbol["id"] not in ids)
        name = symbol["name"]
        if not ids:
            check(symbol["parent"] is None and symbol["kind"] == ("component" if lang == "vue" else "module"))
            check(name == (posixpath.basename(path)[:-4] if lang == "vue" else path))
        else:
            check(symbol["parent"] in ids and symbol["kind"] in SYMBOLS[lang] and len(name) <= 1024)
            if lang != "php":
                check(name.startswith(symbols[0]["name"] + "::"))
                name = name[len(symbols[0]["name"]) + 2:]
            check(QUALIFIED.fullmatch(name))
        ids.add(symbol["id"])
    check(ids)
    origins = set()
    for site in sites:
        check(site.keys() == {"source", "kind", "method", "line", "column", "expression",
                              "lookup", "module", "import_line", "import_column"})
        check(site["source"] in ids and site["kind"] in SITES[lang] and site["method"] in METHODS)
        check(position(site["line"], site["column"]))
        if site["kind"] in ("import", "function_import", "import_type"):
            origins.add((site["line"], site["column"]))
        check(site["import_line"] is None and site["import_column"] is None or
              position(site["import_line"], site["import_column"]))
        module = site["module"]
        check(module is None or specifier(module, path, extra))
        expr, lookup = site["expression"], site["lookup"]
        check(expr is None or len(expr) <= 512 and QUALIFIED.fullmatch(expr))
        if site["kind"] in ("route", "fetch"):
            check(module is None and (lookup is not None or site["kind"] == "fetch"))
            if lookup is not None:
                verb, path_key = lookup.split(" ", 1)
                check(verb in VERBS and (path_key in PUBLIC_PATHS or
                                         re.fullmatch("sha256:[0-9a-f]{64}", path_key)))
        elif lookup is not None:
            base, sep, member = lookup.partition("::")
            check(base in ids and (not sep or re.fullmatch(IDENT, member)) or lookup == "*"
                  or len(lookup) <= 512 and QUALIFIED.fullmatch(lookup))
    for site in sites:
        if site["import_line"] is not None:
            check((site["import_line"], site["import_column"]) in origins)
