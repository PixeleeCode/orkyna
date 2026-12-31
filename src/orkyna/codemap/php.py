"""Noms PHP observés, objets locaux et attributs de routage statiques."""

from .web import children, field, literal, text, walk
from .web_facts import QUALIFIED, endpoint

NAMES = {"name", "qualified_name"}
CLASSES = {"class_declaration": "class", "interface_declaration": "interface",
           "trait_declaration": "trait"}
FUNCTIONS = {"method_declaration", "function_definition"}
SCOPES = set(CLASSES) | FUNCTIONS | {"anonymous_function", "arrow_function", "anonymous_class"}
ROUTES = {r"Symfony\Component\Routing\Attribute\Route", r"Symfony\Component\Routing\Annotation\Route"}


def extract(facts, tree):
    scope = Namespace(facts, "")
    for node in children(tree):
        if node.type == "namespace_definition":
            nested = Namespace(facts, text(field(node, "name")))
            body = field(node, "body")
            if body:
                for child in children(body):
                    nested.top(child)
            else:
                scope = nested
        else:
            scope.top(node)


def concrete(node):
    if node and node.type == "named_type":
        return text(node)
    return None


def created(node):
    if node and node.type == "parenthesized_expression":
        node = node.named_child(0)
    if node and node.type == "object_creation_expression":
        cls = node.named_child(0)
        if cls and cls.type in NAMES:
            return text(cls)
    return None


class Namespace:
    def __init__(self, facts, name):
        self.facts, self.name = facts, name
        self.imports, self.functions = {}, {}
        self.variables = {}

    def qualify(self, name):
        return self.name + "\\" + name if self.name else name

    def lookup(self, raw, function=False):
        if not raw or not QUALIFIED.fullmatch(raw):
            return None, None
        if raw.startswith("\\"):
            return raw[1:], None
        head, sep, rest = raw.partition("\\")
        aliases = self.functions if function and not sep else self.imports
        if head in aliases:
            target, origin = aliases[head]
            return target + sep + rest, origin
        return self.qualify(raw), None

    def reference(self, owner, node, kind, raw):
        target, origin = self.lookup(raw, kind in ("call", "reference"))
        method = "import" if origin else "namespace" if target else "dynamic"
        if not target:
            self.facts.diagnostic("dynamic", node)
        self.facts.site(owner, node, kind, raw if target else None, target, method, origin=origin)

    def top(self, node):
        root = self.facts.root
        if node.type == "namespace_use_declaration":
            if field(node, "body"):
                self.facts.diagnostic("unsupported", node)
                return
            for clause in children(node):
                if clause.type != "namespace_use_clause" or clause.children[0].type == "const":
                    self.facts.diagnostic("unsupported", clause)
                    continue
                target = text(clause.named_child(0)).lstrip("\\")
                alias = text(field(clause, "alias")) or target.rsplit("\\", 1)[-1]
                if not QUALIFIED.fullmatch(target):
                    self.facts.diagnostic("unsupported", clause)
                    continue
                func = clause.children[0].type == "function"
                aliases = self.functions if func else self.imports
                aliases[alias] = (target, self.facts.position(clause))
                self.facts.site(root, clause, "function_import" if func else "import", alias, target)
        elif node.type in CLASSES:
            self.class_body(node)
        elif node.type == "function_definition":
            self.function(node, root, {}, "")
        else:
            self.body(node, root, None, {}, self.variables)

    def class_body(self, node):
        f = self.facts
        name = self.qualify(text(field(node, "name")))
        owner = f.declare(node, name, CLASSES[node.type], f.root)
        for clause in children(node):
            if clause.type in ("base_clause", "class_interface_clause"):
                for ref in children(clause):
                    self.reference(owner, ref, "extends" if clause.type == "base_clause"
                                   else "implements", text(ref))
        members = children(field(node, "body"))
        props = {}
        for member in members:
            if member.type == "use_declaration":
                for trait in children(member):
                    if trait.type in NAMES:
                        self.reference(owner, trait, "trait", text(trait))
            elif member.type == "property_declaration":
                for prop in children(member):
                    if prop.type == "property_element":
                        self.property(owner, prop, field(member, "type"), props)
            elif member.type == "method_declaration" and text(field(member, "name")) == "__construct":
                params = children(field(member, "parameters"))
                for param in params:
                    if param.type == "property_promotion_parameter":
                        self.property(owner, param, field(param, "type"), props)
                types = {text(field(p, "name")): concrete(field(p, "type")) for p in params}
                for assign in walk(field(member, "body"), SCOPES):
                    left = field(assign, "left")
                    if (assign.type == "assignment_expression" and left.type == "member_access_expression"
                            and text(field(left, "object")) == "$this"):
                        key = text(field(left, "name"))
                        right = field(assign, "right")
                        props[key] = types.get(text(right)) or created(right)
        prefix = self.route(node, owner, None)
        for method in members:
            if method.type == "method_declaration":
                self.function(method, owner, props, prefix)

    def property(self, owner, prop, type_node, props):
        key = text(field(prop, "name")).lstrip("$")
        symbol = self.facts.declare(prop, owner["name"] + "::$" + key, "property", owner)
        props[key] = concrete(type_node)
        for ref in walk(type_node):
            if ref.type == "named_type":
                self.reference(symbol, ref, "type", text(ref))

    def function(self, node, parent, props, prefix):
        f = self.facts
        method = node.type == "method_declaration"
        short = text(field(node, "name"))
        cls = parent["name"] if method else None
        name = cls + "::" + short if method else self.qualify(short)
        owner = f.declare(node, name, "method" if method else "function", parent)
        if method:
            self.route(node, owner, prefix)
            if short.startswith("__") and short != "__construct":
                f.diagnostic("magic", node)
        variables = {text(field(p, "name")): concrete(field(p, "type"))
                     for p in children(field(node, "parameters"))}
        for part in ("parameters", "return_type"):
            for ref in walk(field(node, part)):
                if ref.type == "named_type":
                    self.reference(owner, ref, "type", text(ref))
        self.body(field(node, "body"), owner, cls, props, variables)

    def body(self, body, owner, cls, props, variables):
        f = self.facts
        for node in walk(body, SCOPES):
            if node.type in SCOPES:
                f.diagnostic("unsupported", node)
            elif node.type == "assignment_expression":
                left = field(node, "left")
                if left.type == "variable_name":
                    key = text(left)
                    variables[key] = created(field(node, "right")) if key not in variables else None
            elif node.type == "function_call_expression":
                func = field(node, "function")
                self.reference(owner, node, invocation(node), text(func) if func.type in NAMES else None)
            elif node.type == "object_creation_expression":
                self.reference(owner, node, "new", created(node))
            elif node.type in ("member_call_expression", "scoped_call_expression",
                               "nullsafe_member_call_expression"):
                self.call(node, owner, cls, props, variables)
            elif node.type in ("include_expression", "require_expression", "include_once_expression",
                               "require_once_expression"):
                value = node.named_child(0)
                path = literal(value)
                if value.type == "binary_expression" and text(field(value, "left")) == "__DIR__":
                    tail = literal(field(value, "right"))
                    if tail and tail.startswith("/") and text(field(value, "operator")) == ".":
                        path = "." + tail
                if path and not path.startswith(("/", "./", "../")):
                    path = "./" + path
                module = f.spec(path)
                f.site(owner, node, "include", method="relative" if module else "dynamic", module=module)
                if not module:
                    f.diagnostic("dynamic", node)

    def call(self, node, owner, cls, props, variables):
        method = field(node, "name")
        obj = field(node, "object") or field(node, "scope")
        short = text(method) if method.type == "name" else None
        source, origin, mode = None, None, "typed"
        if text(obj) in ("$this", "self"):
            source, mode = cls, "this"
        else:
            raw = None
            if obj.type in NAMES:
                raw, mode = text(obj), "static"
            elif obj.type == "variable_name":
                raw = variables.get(text(obj))
            elif obj.type == "member_access_expression" and text(field(obj, "object")) == "$this":
                raw = props.get(text(field(obj, "name")))
            else:
                raw = created(obj)
            source, origin = self.lookup(raw)
        lookup = source + "::" + short if source and short else None
        if not lookup or short.startswith("__"):
            mode = "magic" if lookup else "dynamic"
            self.facts.diagnostic(mode, node)
            lookup = None
        self.facts.site(owner, node, invocation(node), short, lookup, mode, origin=origin)

    def route(self, node, owner, prefix):
        """Un préfixe de classe indéterminé interdit le raccourci vers le chemin de méthode."""
        routes = []
        for attr in walk(field(node, "attributes")):
            if attr.type == "attribute" and self.lookup(text(attr.named_child(0)))[0] in ROUTES:
                routes.append(attr)
        if not routes:
            return ""
        for attr in routes:
            args = children(field(attr, "parameters"))
            path, verbs = None, []
            for i, arg in enumerate(args):
                name = text(field(arg, "name"))
                value = arg.named_children[-1]
                if name == "path" or i == 0 and not name:
                    path = literal(value)
                elif name == "methods" and value.type == "array_creation_expression":
                    verbs = [literal(element.named_child(0)) for element in children(value)
                             if element.named_child_count == 1]
                elif name not in ("name", "requirements"):
                    path = None
                    break
            if prefix is None:
                if len(routes) == 1 and path is not None and not verbs:
                    return path
            elif path and path.startswith("/") and prefix is not False and verbs:
                endpoints = [endpoint(v, prefix.rstrip("/") + path) for v in verbs]
                if all(endpoints):
                    for key in dict.fromkeys(endpoints):
                        self.facts.site(owner, attr, "route", "Route", key, "symfony")
                    continue
            self.facts.diagnostic("dynamic_route", attr)
        return False


def invocation(node):
    args = children(field(node, "arguments"))
    if len(args) == 1 and args[0].type == "variadic_placeholder":
        return "reference"
    return "call"
