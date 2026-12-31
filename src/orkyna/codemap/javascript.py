"""Portées et liaisons JS/TS, également utilisées par les blocs script de Vue."""

from dataclasses import dataclass
import re

from .web import children, field, literal, text, walk
from .web_facts import IDENT, endpoint

DECLARATIONS = {"function_declaration": "function", "generator_function_declaration": "function",
                "class_declaration": "class", "abstract_class_declaration": "class",
                "interface_declaration": "interface", "type_alias_declaration": "type",
                "enum_declaration": "enum", "method_definition": "method"}
FUNCTIONS = {"arrow_function", "function_expression", "generator_function"}
TYPES = {"interface", "type", "signature"}
MACROS = {"defineProps": "prop", "defineEmits": "event"}


@dataclass(frozen=True)
class Binding:
    lookup: str | None = None
    module: str | None = None
    method: str = "lexical"
    origin: tuple | None = None


SHADOW = Binding(method="shadowed")


class Frame:
    def __init__(self, parent=None, *, function=False):
        self.parent = parent
        self.function = self if function or parent is None else parent.function
        self.values, self.types = {}, {}

    def bind(self, name, binding, *, value=True, typed=False):
        for table, active in ((self.values, value), (self.types, typed)):
            if active:
                table[name] = SHADOW if name in table else binding

    def get(self, name, typed=False):
        table = self.types if typed else self.values
        if name in table:
            return table[name]
        if self.parent:
            return self.parent.get(name, typed)
        if not typed and name in self.types:
            return Binding(method="type_only")
        return Binding(method="unresolved")


def has(node, keyword):
    return any(c.type == keyword for c in node.children)


def pattern(node):
    if not node:
        return
    if node.type in ("identifier", "shorthand_property_identifier_pattern"):
        yield text(node)
    elif node.type in ("required_parameter", "optional_parameter"):
        yield from pattern(field(node, "pattern"))
    elif node.type in ("assignment_pattern", "object_assignment_pattern", "pair_pattern"):
        yield from pattern(field(node, "left") or field(node, "value"))
    elif node.type in ("array_pattern", "object_pattern", "rest_pattern", "formal_parameters"):
        for child in children(node):
            yield from pattern(child)


class Script:
    def __init__(self, facts, setup=False):
        self.f, self.setup = facts, setup
        self.top = Frame()
        self.methods, self.components = {}, {}
        self.pending = []
        self.declarative = facts.path.endswith(".d.ts")

    def extract(self, node):
        self.scan(node, self.f.root, self.top)
        # Résoudre après le recensement de toutes les portées, y compris les masquages tardifs.
        for args in self.pending:
            self.link(*args)

    def bind_import(self, node, owner, frame, name, remote, module, typed=False, mode="import"):
        binding = Binding(remote if module else None, module, mode if module else "external",
                          self.f.position(node))
        frame.bind(name, binding, value=not typed, typed=True)
        self.f.site(owner, node, "import_type" if typed else "import", name, binding.lookup,
                    binding.method, module)

    def imports(self, node, owner, frame):
        module = self.f.spec(literal(field(node, "source")))
        clause = next((c for c in children(node) if c.type == "import_clause"), None)
        typed = has(node, "type")
        if not clause:
            self.f.site(owner, node, "import", lookup="*" if module else None,
                        method="import" if module else "external", module=module)
        for part in children(clause):
            if part.type in ("identifier", "namespace_import"):
                default = part.type == "identifier"
                name = text(part if default else part.named_children[-1])
                self.bind_import(part, owner, frame, name, "default" if default else "*", module, typed)
            for spec in children(part):
                if spec.type != "import_specifier":
                    continue
                remote = text(field(spec, "name"))
                if not re.fullmatch(IDENT, remote):
                    self.f.diagnostic("unsupported", spec)
                    continue
                local = text(field(spec, "alias")) or remote
                self.bind_import(spec, owner, frame, local, remote, module, typed or has(spec, "type"))

    def exports(self, node, owner, frame):
        source = field(node, "source")
        module = self.f.spec(literal(source))
        typed = has(node, "type")
        default = has(node, "default")
        decl = field(node, "declaration") or field(node, "value")
        if decl:
            if decl.type == "identifier":
                self.pending.append((frame, owner, node, "export", text(decl), "default"))
            elif decl.type == "object" and self.f.lang == "vue":
                self.options(decl, owner, frame)
            else:
                self.scan(decl, owner, frame, exported="default" if default else True)
            return
        if has(node, "*"):
            self.f.diagnostic("unsupported", node)
        for clause in children(node):
            if clause.type != "export_clause":
                continue
            for spec in children(clause):
                name = text(field(spec, "name"))
                alias = text(field(spec, "alias")) or name
                if not all(re.fullmatch(IDENT, s) for s in (name, alias)):
                    self.f.diagnostic("unsupported", spec)
                    continue
                kind = "export_type" if typed or has(spec, "type") else "export"
                if source:
                    self.f.site(owner, spec, kind, alias, name if module else None,
                                "reexport" if module else "external", module)
                else:
                    self.pending.append((frame, owner, spec, kind, name, alias))

    def common_import(self, node, value, owner, frame):
        if (not value or value.type != "call_expression" or text(field(value, "function")) != "require"
                or frame.get("require").method != "unresolved"):
            return False
        args = children(field(value, "arguments"))
        module = self.f.spec(literal(args[0])) if len(args) == 1 else None
        if not module:
            self.f.diagnostic("dynamic", node)
        name = field(node, "name")
        if name.type == "identifier":
            self.bind_import(node, owner, frame, text(name), "default", module, mode="require")
        else:
            for part in children(name):
                key = field(part, "key") or part
                local = field(part, "value") or part
                if re.fullmatch(IDENT, text(key)) and re.fullmatch(IDENT, text(local)):
                    self.bind_import(part, owner, frame, text(local), text(key), module, mode="require")
        return True

    def common_export(self, node, owner, frame):
        left, right = field(node, "left"), field(node, "right")
        match = re.fullmatch(r"(?:module\.exports|exports)(?:\.([$\w]+))?", text(left))
        if not match:
            return False
        alias = match[1] or "default"
        if right.type == "identifier":
            self.pending.append((frame, owner, node, "export", text(right), alias))
        elif right.type == "object":
            for pair in children(right):
                key, value = field(pair, "key") or pair, field(pair, "value") or pair
                if value.type in ("identifier", "shorthand_property_identifier") and re.fullmatch(IDENT, text(key)):
                    self.pending.append((frame, owner, pair, "export", text(value), text(key)))
                else:
                    self.f.diagnostic("unsupported", pair)
        elif right.type in FUNCTIONS:
            self.scan(right, owner, frame, exported=alias)
        else:
            self.f.diagnostic("unsupported", node)
        return True

    def options(self, node, owner, frame):
        for pair in children(node):
            key, value = text(field(pair, "key")), field(pair, "value")
            if key == "components":
                for item in children(value):
                    alias, local = field(item, "key") or item, field(item, "value") or item
                    if local.type in ("identifier", "shorthand_property_identifier"):
                        self.components[text(alias)] = text(local)
            elif key == "methods":
                for method in children(value):
                    if method.type == "method_definition":
                        self.scan(method, owner, frame, methods=self.methods)
                    else:
                        self.f.diagnostic("unsupported", method)
            elif key in ("props", "emits"):
                self.properties(value, "prop" if key == "props" else "event")
            else:
                self.scan(pair, owner, frame)

    def properties(self, node, kind):
        for item in children(node):
            name = text(field(item, "key") or field(item, "name")) or literal(item)
            if kind == "event" and item.type == "call_signature":
                params = children(field(item, "parameters"))
                first_type = field(params[0], "type") if params else None
                literals = [literal(n) for n in walk(first_type) if n.type == "string"]
                name = literals[0] if len(literals) == 1 else None
            if name and re.fullmatch(IDENT, name):
                self.f.declare(item, name, kind, self.f.root)
            else:
                self.f.diagnostic("unsupported", item)

    def declare(self, node, owner, frame, kind, name, exported, methods):
        f = self.f
        if not name or not re.fullmatch(IDENT, name):
            f.diagnostic("unsupported", node)
            return owner
        symbol = f.declare(node, name, kind, owner)
        binding = Binding(symbol["id"])
        if kind == "method":
            if methods is not None:
                methods[name] = binding if name not in methods else SHADOW
        else:
            frame.bind(name, binding, value=kind not in TYPES, typed=kind in TYPES | {"class", "enum"})
        if exported:
            f.site(owner, node, "export_type" if kind in TYPES else "export",
                   name if exported is True else exported, binding.lookup, "lexical")
        return symbol

    def scan(self, node, owner, frame, exported=False, methods=None):
        t = node.type
        if t == "import_statement":
            return self.imports(node, owner, frame)
        if t == "export_statement":
            return self.exports(node, owner, frame)
        if t in ("lexical_declaration", "variable_declaration", "ambient_declaration"):
            for child in children(node):
                self.scan(child, owner, frame, exported, methods)
            return
        if t == "variable_declarator":
            name, value = field(node, "name"), field(node, "value")
            if node.parent.type == "variable_declaration":  # var traverse les blocs.
                frame = frame.function
            if self.common_import(node, value, owner, frame):
                return
            if name.type == "identifier" and value and value.type in FUNCTIONS:
                fn = self.declare(node, owner, frame, "function", text(name), exported, methods)
                self.function(value, fn, frame, methods)
                return
            if name.type == "identifier" and exported:
                self.declare(node, owner, frame, "value", text(name), exported, methods)
            else:
                for local in pattern(name):
                    frame.bind(local, SHADOW)
        if t == "assignment_expression":
            if frame is self.top and self.common_export(node, owner, frame):
                return
            for name in pattern(field(node, "left")):
                frame.values[name] = SHADOW
        if (t in DECLARATIONS or t == "function_signature" and self.declarative
                or exported and t in FUNCTIONS | {"class"}):
            kind = DECLARATIONS.get(t, "class" if t == "class" else
                                    "signature" if self.declarative else "function")
            name = text(field(node, "name")) or (exported if isinstance(exported, str) else "")
            if kind == "method" and (methods is None or not re.fullmatch(IDENT, name)):
                self.f.diagnostic("unsupported", node)
                return
            owner = self.declare(node, owner, frame, kind, name, exported, methods)
            if kind in ("function", "method", "signature"):
                self.function(node, owner, frame, methods)
                return
            if kind == "class":
                methods = {}
            frame = Frame(frame)
        elif t in FUNCTIONS:
            self.function(node, owner, frame, methods)
            return
        elif t in ("statement_block", "catch_clause", "for_statement", "for_in_statement"):
            frame = Frame(frame)
            for name in pattern(field(node, "parameter") or field(node, "left")):
                frame.bind(name, SHADOW)
        elif t in ("call_expression", "new_expression"):
            self.call(node, owner, frame, methods)
        elif t == "type_identifier" and node != field(node.parent, "name"):
            if node.parent.type != "nested_type_identifier":
                kind = "implements" if node.parent.type == "implements_clause" else "type"
                self.pending.append((frame, owner, node, kind, text(node)))
        elif t == "identifier" and node.parent.type in ("extends_clause", "class_heritage"):
            self.pending.append((frame, owner, node, "extends", text(node)))
        for child in children(node):
            self.scan(child, owner, frame, methods=methods)

    def function(self, node, owner, frame, methods):
        local = Frame(frame, function=True)
        for name in pattern(field(node, "parameters") or field(node, "parameter")):
            local.bind(name, SHADOW)
        for child in children(node):
            if child != field(node, "name"):
                self.scan(child, owner, local, methods=methods)

    def call(self, node, owner, frame, methods):
        func = field(node, "function") or field(node, "constructor")
        kind = "call" if node.type == "call_expression" else "new"
        name = text(func)
        if self.setup and name in MACROS:
            args = children(field(node, "arguments")) or children(field(node, "type_arguments"))
            if args:
                self.properties(args[0], MACROS[name])
            return
        if func.type == "identifier":
            self.pending.append((frame, owner, func, kind, name, None, None, node))
        elif func.type == "member_expression" and field(func, "object").type in ("identifier", "this"):
            obj, member = text(field(func, "object")), text(field(func, "property"))
            if not re.fullmatch(IDENT, member):
                self.f.site(owner, node, kind, method="dynamic")
                self.f.diagnostic("unsupported", node)
                return
            self.pending.append((frame, owner, func, kind, obj, None, member, node, methods))
        else:
            self.f.site(owner, node, "import" if func.type == "import" else kind, method="dynamic")
            self.f.diagnostic("dynamic", node)

    def link(self, frame, owner, node, kind, name, alias=None, member=None, call=None, methods=None):
        typed = kind in ("type", "implements", "export_type")
        binding = frame.get(name, typed)
        if kind == "export" and not binding.lookup and frame.get(name, True).lookup:
            binding, kind = frame.get(name, True), "export_type"
        if name == "fetch" and not member and kind == "call" and binding.method == "unresolved":
            return self.fetch(call, owner)
        if name == "this" and member:
            binding = (methods or {}).get(member, SHADOW)
        lookup = binding.lookup
        if member and name != "this" and lookup:
            if binding.module and (lookup == "*" or binding.method == "require"):
                lookup = member
            else:
                lookup += "::" + member
        expression = alias or (name + "." + member if member else name)
        self.f.site(owner, node, kind, expression, lookup, binding.method, binding.module, binding.origin)

    def fetch(self, node, owner):
        args = children(field(node, "arguments"))
        path = literal(args[0]) if args else None
        verb = "GET"
        if len(args) > 1:
            methods = []
            if len(args) != 2 or args[1].type != "object":
                verb = None
            else:
                for prop in children(args[1]):
                    key = field(prop, "key")
                    if prop.type != "pair" or key.type == "computed_property_name":
                        verb = None
                        break
                    if (literal(key) or text(key)) == "method":
                        methods.append(literal(field(prop, "value")))
                if verb and methods:
                    verb = methods[0] if len(methods) == 1 else None
        key = endpoint(verb, path)
        self.f.site(owner, node, "fetch", "fetch", key, "fetch" if key else "dynamic")
        if not key:
            self.f.diagnostic("dynamic_fetch", node)
