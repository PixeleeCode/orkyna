"""Résolution v2 uniquement sur les faits validés de l'inventaire courant."""

from collections import defaultdict
import posixpath

EXTENSIONS = (".js", ".mjs", ".cjs", ".ts", ".d.ts", ".vue")
TYPE_KINDS = {"interface", "type", "class", "enum", "signature"}


class Resolver:
    def __init__(self, files, symbols):
        self.symbols = symbols
        self.roots, self.config, self.origins = {}, {}, {}
        self.php, self.members = defaultdict(list), defaultdict(list)
        self.exports, self.routes = defaultdict(list), defaultdict(list)
        for file in files:
            if "config" not in file:
                continue
            path = file["path"]
            if file["config"]:
                self.config[path] = file["config"]
            if file["symbols"]:
                self.roots[path] = file["symbols"][0]["id"]
            for symbol in file["symbols"]:
                if symbol["language"] == "php":
                    self.php[symbol["name"]].append(symbol)
                elif symbol["kind"] == "method":
                    self.members[symbol["parent"], symbol["name"].rsplit("::", 1)[-1]].append(symbol)
            for site in file["sites"]:
                if site["kind"] == "route" and site["lookup"]:
                    self.routes[site["lookup"]].append((path, site))
                if site["kind"] in ("export", "export_type"):
                    self.exports[path, site["expression"]].append(site)
                if site["kind"] in ("import", "function_import", "import_type"):
                    self.origins[path, site["line"], site["column"]] = site["expression"]

    def resolve(self, path, site):
        edge = {k: v for k, v in site.items() if k not in ("lookup", "module")}
        edge.update(target=None, path=path, certainty="unknown")
        if site["import_line"]:
            edge["alias"] = self.origins.get((path, site["import_line"], site["import_column"]))
        if site["kind"] == "fetch":
            return self.http(edge, site["lookup"])
        if site["kind"] == "include":
            if site["module"]:
                target = self.relative(path, site["module"])
                if target.endswith(".php"):
                    edge["target"] = self.roots.get(target)
        elif site["lookup"]:
            if path.endswith(".php"):
                self.php_target(edge, site["lookup"])
            else:
                self.script_target(edge, site)
        if edge["target"]:
            edge["certainty"] = "inferred"
        elif edge["method"] not in ("ambiguous", "cycle", "dynamic", "external", "magic", "container",
                                    "type_only", "shadowed", "resolution_limit"):
            edge["method"] = "unresolved"
        return edge

    def http(self, edge, key):
        edge["kind"] = "http"
        if not key:
            return edge
        candidates = self.routes[key]
        verb, path_key = key.split(" ", 1)
        edge["endpoint"] = verb + " [chemin masqué]" if path_key.startswith("sha256:") else key
        if len(candidates) == 1:
            path, site = candidates[0]
            edge.update(target=site["source"], method="same_scope_method_path", certainty="hypothesis",
                        route=dict(path=path, line=site["line"], column=site["column"]))
        else:
            edge["method"] = "ambiguous" if candidates else "unresolved"
        return edge

    def php_target(self, edge, lookup):
        kind = edge["kind"]
        container, sep, member = lookup.partition("::")
        if kind in ("call", "function_import", "reference") and not sep:
            allowed = {"function"}
        elif kind in ("import", "type", "extends"):
            allowed = {"class", "interface", "trait"}
        elif kind == "implements":
            allowed = {"interface"}
        elif kind == "trait":
            allowed = {"trait"}
        else:
            allowed = {"class"}
        candidates = self.php.get(container, [])
        if sep and any(s["kind"] == "interface" for s in candidates):
            edge["method"] = "container"
            return
        candidates = [s for s in candidates if s["kind"] in allowed]
        if len(candidates) > 1 and "class" in allowed:
            hints = {posixpath.normpath(posixpath.join(folder, container[len(prefix):].replace("\\", "/")
                                                       + ".php"))
                     for prefix, folder in self.config.get("composer.json", []) if container.startswith(prefix)}
            if hints:
                candidates = [s for s in candidates if s["path"] in hints]
                edge["configuration"] = "composer.json"
        if sep and len(candidates) == 1:
            parent = candidates[0]["id"]
            candidates = [s for s in self.php.get(lookup, []) if s["parent"] == parent and s["kind"] == "method"]
        if len(candidates) == 1:
            edge["target"] = candidates[0]["id"]
        elif candidates:
            edge["method"] = "ambiguous"

    @staticmethod
    def relative(path, module):
        return posixpath.normpath(posixpath.join(posixpath.dirname(path), module))

    def destination(self, edge, path, module):
        if module.startswith("@/"):
            rules = self.config.get("tsconfig.json")
            if not rules or len(rules) != 1:
                return None
            base = posixpath.normpath(posixpath.join(rules[0][1], module[2:]))
            edge["configuration"] = "tsconfig.json"
        else:
            base = self.relative(path, module)
        if base.endswith(EXTENSIONS):
            candidates = [base] if base in self.roots else []
        else:
            candidates = [p for suffix in EXTENSIONS for p in (base + suffix, base + "/index" + suffix)
                          if p in self.roots]
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            edge["method"] = "ambiguous"
        return None

    def script_target(self, edge, site):
        kind = edge["kind"]
        typed = kind in ("import_type", "export_type", "type", "implements")
        path, seen = edge["path"], set()
        member = None
        for _ in range(16):
            name, module = site["lookup"], site["module"]
            if not name:
                return
            if "::" in name:
                name, member = name.split("::", 1)
            if not module:
                identifier = name
                break
            path = self.destination(edge, path, module)
            if not path:
                return
            if name == "*" or path.endswith(".vue") and name == "default":
                identifier = self.roots[path]
                break
            if (path, name) in seen:
                edge["method"] = "cycle"
                return
            seen.add((path, name))
            exports = self.exports.get((path, name), [])
            candidates = [item for item in exports if item["kind"] == ("export_type" if typed else "export")]
            if typed and not candidates:
                candidates = [item for item in exports if item["kind"] == "export"]
            if len(candidates) != 1:
                if candidates:
                    edge["method"] = "ambiguous"
                elif exports:
                    edge["method"] = "type_only"
                return
            site = candidates[0]
            edge.setdefault("via", []).append(dict(path=path, line=site["line"], column=site["column"],
                                                     name=name, kind=site["kind"], import_line=site["import_line"]))
        else:
            edge["method"] = "resolution_limit"
            return
        symbol = self.symbols.get(identifier)
        if not symbol or symbol["path"] != path:
            return
        if member:
            methods = self.members[identifier, member]
            if len(methods) != 1:
                return
            symbol = methods[0]
        if typed and symbol["kind"] not in TYPE_KINDS:
            return
        if kind in ("call", "handler", "template_call", "new"):
            if symbol["path"].endswith(".d.ts") or symbol["kind"] in ("signature", "type", "interface"):
                edge["method"] = "type_only"
                return
            if symbol["kind"] not in ({"class"} if kind == "new" else {"function", "method"}):
                return
        if kind == "component" and symbol["kind"] != "component":
            return
        edge["target"] = symbol["id"]
