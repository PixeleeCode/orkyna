"""Adaptateur syntaxique facultatif. Toute entrée d'un extracteur est en mémoire."""

from bisect import bisect_right
from importlib import import_module, metadata, util
import json
from pathlib import Path
import posixpath
import re

from .api import MapError
from .registry import PACKAGES, language
from .web_facts import (MAX_DIAGNOSTICS, MAX_FACTS, QUALIFIED, directory, specifier,
                        symbol_id)


def parsers(root):
    """Refuser notamment une grammaire qui serait importée depuis la racine analysée."""
    libs = {}
    try:
        for package, version in PACKAGES.items():
            name = package.replace("-", "_")
            spec = util.find_spec(name)
            if not spec or not spec.origin:
                raise MapError("web_unavailable")
            origin = Path(spec.origin).resolve()
            if origin.is_relative_to(root):
                raise MapError("web_incompatible")
            dist = metadata.distribution(package)
            if dist.version != version or origin != dist.locate_file(name + "/__init__.py").resolve():
                raise MapError("web_incompatible")
            libs[name] = import_module(name)
        ts = libs["tree_sitter"]
        return {key: ts.Parser(ts.Language(getattr(libs["tree_sitter_" + key], attr)()))
                for key, attr in (("php", "language_php"), ("javascript", "language"),
                                  ("typescript", "language_typescript"), ("html", "language"))}
    except (ImportError, OSError):
        raise MapError("web_unavailable") from None
    except (ValueError, AttributeError, TypeError, RuntimeError):
        raise MapError("web_incompatible") from None


def field(node, name):
    return node.child_by_field_name(name) if node else None


def text(node):
    return node.text.decode() if node else ""


def children(node):
    return [c for c in node.named_children if c.type != "comment"] if node else []


def literal(node):
    if node and node.type in ("string", "encapsed_string", "template_string"):
        if all(c.type in ("string_content", "string_fragment") for c in node.named_children):
            return text(node)[1:-1]
    return None


def walk(node, stop=()):
    todo = [node] if node else []
    while todo:
        current = todo.pop()
        yield current
        if current.type not in stop:
            todo.extend(reversed(children(current)))


class Incomplete(Exception):
    pass


class Facts:
    def __init__(self, path, data, parsers, extra):
        self.path, self.data, self.parsers, self.extra = path, data, parsers, extra
        self.lang = language(path)
        self.starts = [0] + [m.end() for m in re.finditer(b"\n", data)]
        self.offset = self.nodes = 0
        self.symbols, self.sites, self.diagnostics, self.config = [], [], [], []
        vue = self.lang == "vue"
        name = posixpath.basename(path)[:-4] if vue else path
        self.root = self.declare(None, name, "component" if vue else "module", None)

    def position(self, node=None):
        pos = self.offset + (node.start_byte if node else 0)
        line = bisect_right(self.starts, pos)
        return line, pos - self.starts[line - 1]

    def diagnostic(self, reason, node=None):
        if len(self.diagnostics) < MAX_DIAGNOSTICS:
            line, column = self.position(node)
            self.diagnostics.append(dict(reason=reason, line=line, column=column))

    def fail(self, reason, node=None):
        self.diagnostic(reason, node)
        raise Incomplete

    def parse(self, lang, data, offset=0):
        self.offset = offset
        root = self.parsers[lang].parse(data).root_node
        self.nodes += root.descendant_count
        if self.nodes > 25000:
            self.fail("node_limit")
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > 128:
                self.fail("depth_limit", node)
            if node.is_error or node.is_missing:
                self.fail("syntax", node)
            stack.extend((child, depth + 1) for child in reversed(node.children))
        if root.has_error:
            self.fail("syntax", root)
        return root

    def check_limit(self, node):
        if len(self.symbols) + len(self.sites) >= MAX_FACTS:
            self.fail("fact_limit", node)

    def declare(self, node, name, kind, owner):
        self.check_limit(node)
        line, column = self.position(node)
        end = bisect_right(self.starts, self.offset + node.end_byte) if node else len(self.starts)
        if owner:
            if not QUALIFIED.fullmatch(name) or len(name) > 512:
                self.fail("name_limit", node)
            if self.lang != "php":
                name = owner["name"] + "::" + name
            if len(name) > 1024:
                self.fail("name_limit", node)
        test = (kind in ("method", "function") and name.rsplit("::", 1)[-1].startswith("test")
                and self.path.endswith(("Test.php", ".test.js", ".test.ts", ".spec.js", ".spec.ts")))
        symbol = dict(kind=kind, name=name, language=self.lang, path=self.path, line=line,
                      column=column, end=end, parent=owner and owner["id"], test=test)
        symbol["id"] = symbol_id(symbol)
        self.symbols.append(symbol)
        return symbol

    def site(self, owner, node, kind, expression=None, lookup=None, method="explicit",
             module=None, origin=None):
        self.check_limit(node)
        if any(len(s or "") > 512 for s in (expression, lookup)):
            self.fail("name_limit", node)
        if expression is not None and not QUALIFIED.fullmatch(expression):
            self.fail("unsupported", node)
        line, column = self.position(node)
        import_line, import_column = origin or (None, None)
        self.sites.append(dict(source=owner["id"], line=line, column=column, kind=kind,
                               expression=expression, lookup=lookup, method=method, module=module,
                               import_line=import_line, import_column=import_column))

    def spec(self, value):
        return specifier(value, self.path, self.extra)

    def result(self, failed=False):
        if failed:
            self.symbols.clear()
            self.sites.clear()
            self.config.clear()
        state = "error" if failed else "partial" if self.diagnostics else "analyzed"
        return dict(state=state, module=self.path, symbols=self.symbols, sites=self.sites,
                    diagnostics=self.diagnostics, config=self.config)


def configuration(facts):
    """Deux projections de données à la racine. Aucune découverte de configuration."""
    def unique(items):
        if len(items) != len(dict(items)):
            raise ValueError
        return dict(items)

    try:
        config = json.loads(facts.data, object_pairs_hook=unique)
        if facts.path == "composer.json":
            mapping = config.get("autoload", {}).get("psr-4", {})
            rules = [(prefix, folder) for prefix, folder in mapping.items()
                     if len(prefix) <= 256 and re.fullmatch(r"(?:\w+\\)+", prefix)]
            if len(mapping) != len(rules):
                raise ValueError
        else:
            options = config.get("compilerOptions", {})
            if "extends" in config:
                raise ValueError
            base = options.get("baseUrl", ".").rstrip("/") or "."
            paths = options.get("paths", {}).get("@/*", [])
            if not isinstance(paths, list) or not directory(base.removeprefix("./"), facts.extra):
                raise ValueError
            rules = [("@", posixpath.normpath(posixpath.join(base, folder[:-2])))
                     for folder in paths if folder.endswith("/*")
                     and directory(folder[:-2].removeprefix("./"), facts.extra)]
            if len(paths) != len(rules) or len(paths) > 1:
                raise ValueError
        if len(rules) > 64:
            raise ValueError
        for prefix, folder in rules:
            folder = folder.removeprefix("./").rstrip("/")
            if not directory(folder, facts.extra):
                raise ValueError
            facts.config.append([prefix, folder])
    except (ValueError, AttributeError, TypeError, RecursionError):
        facts.fail("configuration")


class WebExtractor:
    def __init__(self, loaded, extra, version):
        self.parsers, self.extra, self.version = loaded, extra, version

    def __call__(self, path, data):
        facts = Facts(path, data, self.parsers, self.extra)
        try:
            data.decode()
            if facts.lang == "config":
                configuration(facts)
            elif facts.lang == "php":
                from .php import extract
                extract(facts, facts.parse("php", data))
            elif facts.lang == "vue":
                from .vue import extract
                extract(facts, facts.parse("html", data))
            else:
                from .javascript import Script
                Script(facts).extract(facts.parse(facts.lang, data))
        except UnicodeError:
            facts.diagnostic("encoding")
            return facts.result(True)
        except Incomplete:
            return facts.result(True)
        except RecursionError:
            facts.diagnostic("depth_limit")
            return facts.result(True)
        return facts.result()
