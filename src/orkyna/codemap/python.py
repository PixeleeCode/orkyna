"""Extraction syntaxique Python. Aucun import du projet, aucune évaluation."""

import ast
from hashlib import sha256
from pathlib import PurePosixPath
import warnings


def _module(path):
    parts = PurePosixPath(path).with_suffix("").parts
    if parts[-1] == "__init__" and len(parts) > 1:
        parts = parts[:-1]
    # Un script tel que « mon script.py » n'est pas un import Python explicite.
    if not all(name.isidentifier() for name in parts):
        return "_file_" + sha256(path.encode()).hexdigest()
    return ".".join(parts)


def _imports(node, package):
    prefix = ""
    if isinstance(node, ast.ImportFrom):
        if node.level:
            parts = package.split(".") if package else []
            if node.level > len(parts):
                prefix = None
            else:
                prefix = ".".join(parts[:len(parts) + 1 - node.level]) + "."
        if prefix is not None and node.module:
            prefix += node.module + "."
    for alias in node.names:
        name = alias.asname or alias.name.split(".")[0]
        dest = prefix + alias.name if prefix is not None and alias.name != "*" else None
        bound = name if isinstance(node, ast.Import) and not alias.asname else dest
        yield name, dest, bound


class Bindings(ast.NodeVisitor):
    """Recenser toute la portée avant usage, y compris les masquages plus bas."""

    def __init__(self, owner, package, nodes, args=None):
        self.owner, self.package = owner, package
        self.names = {}
        self.direct = set(nodes)
        if args:
            for arg in ast.walk(args):
                if isinstance(arg, ast.arg):
                    self.bind(arg.arg)
        for node in nodes:
            self.visit(node)

    def bind(self, name, target=None, method="shadowed", line=None):
        if name in self.names:
            target, method, line = None, "reassigned", None
        self.names[name] = target, method, line

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.bind(node.id)

    def visit_Attribute(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            expr = _expression(node)
            if expr:
                self.bind(expr.partition(".")[0])
        self.generic_visit(node)

    def visit_Import(self, node):
        for name, _, bound in _imports(node, self.package):
            if bound and node in self.direct:
                self.bind(name, bound, "import", node.lineno)
            else:
                self.bind(name)

    visit_ImportFrom = visit_Import

    def visit_FunctionDef(self, node):
        if node in self.direct:
            self.bind(node.name, self.owner + "." + node.name, "lexical")
        else:
            self.bind(node.name)

    visit_AsyncFunctionDef = visit_ClassDef = visit_FunctionDef

    def visit_Lambda(self, node):
        pass

    def visit_Global(self, node):
        for name in node.names:
            self.bind(name)

    visit_Nonlocal = visit_Global

    def visit_ExceptHandler(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    def visit_MatchAs(self, node):
        if node.name:
            self.bind(node.name)
        self.generic_visit(node)

    visit_MatchStar = visit_MatchAs

    def visit_MatchMapping(self, node):
        if node.rest:
            self.bind(node.rest)
        self.generic_visit(node)


def _expression(node):
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        return ".".join([node.id, *reversed(parts)])
    return None


class Visitor(ast.NodeVisitor):
    def __init__(self, path, tree):
        self.path = path
        self.module = _module(path)
        self.package = (self.module if path.endswith("/__init__.py")
                        else self.module.rpartition(".")[0])
        self.frames, self.symbols, self.sites = [], [], []
        self.dynamic = 0
        self.declare(tree, self.module, "module")

    def declare(self, node, name, kind):
        parent = self.frames[-1][0] if self.frames else None
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", None) or (node.body[-1].end_lineno if node.body else 1)
        identifier = (self.path + "#module" if not parent
                      else f"{self.path}#{start}:{node.col_offset}")
        stem = PurePosixPath(self.path).stem
        test = (kind in ("function", "method") and node.name.startswith("test")
                and (stem.startswith("test_") or stem.endswith("_test")))
        symbol = dict(id=identifier, name=name, kind=kind, path=self.path,
                      line=start, end=end, parent=parent and parent["id"], test=test)
        self.symbols.append(symbol)
        bindings = Bindings(name, self.package, node.body, getattr(node, "args", None))
        self.frames.append((symbol, bindings.names))
        for child in node.body:
            self.visit(child)
        self.frames.pop()

    def visit_FunctionDef(self, node):
        parent = self.frames[-1][0]
        kind = "method" if parent["kind"] == "class" else "function"
        for expr in node.decorator_list:
            self.visit(expr)
        if isinstance(node, ast.ClassDef):
            kind = "class"
            for expr in [*node.bases, *node.keywords]:
                self.visit(expr)
        else:
            self.visit(node.args)
            if node.returns:
                self.visit(node.returns)
        self.declare(node, parent["name"] + "." + node.name, kind)

    visit_ClassDef = visit_AsyncFunctionDef = visit_FunctionDef

    def site(self, node, kind, expr, lookup, method, line=None):
        self.sites.append(dict(source=self.frames[-1][0]["id"], kind=kind, line=node.lineno,
                               column=node.col_offset, expression=expr, lookup=lookup,
                               method=method, import_line=line))

    def visit_Import(self, node):
        for _, dest, _ in _imports(node, self.package):
            self.site(node, "import", dest, dest, "explicit" if dest else "unresolved")

    visit_ImportFrom = visit_Import

    def use(self, node, kind):
        expr = _expression(node)
        if expr and not self.dynamic:
            name, dot, suffix = expr.partition(".")
            for owner, names in reversed(self.frames):
                if owner["kind"] == "class" and owner is not self.frames[-1][0]:
                    continue
                if "*" in names:
                    self.site(node, kind, expr, None, "wildcard")
                    return
                if name in names:
                    bound, method, line = names[name]
                    if bound or kind == "call" or dot:
                        lookup = bound + dot + suffix if bound else None
                        self.site(node, kind, expr, lookup, method, line)
                    return
        if kind == "call" or expr and "." in expr:
            self.site(node, kind, expr, None, "dynamic" if not expr or self.dynamic else "unresolved")

    def visit_Call(self, node):
        self.use(node.func, "call")
        if not _expression(node.func):
            self.visit(node.func)
        for arg in [*node.args, *node.keywords]:
            self.visit(arg)

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.use(node, "reference")

    def visit_Attribute(self, node):
        if isinstance(node.ctx, ast.Load):
            self.use(node, "reference")
        if not _expression(node):
            self.visit(node.value)

    def visit_Lambda(self, node):
        # Ces portées ne disposent pas de déclaration nommée dans le pilote.
        self.dynamic += 1
        self.generic_visit(node)
        self.dynamic -= 1

    visit_ListComp = visit_SetComp = visit_DictComp = visit_GeneratorExp = visit_Lambda


class PythonExtractor:
    version = "python-ast/1"

    def __call__(self, path, data):
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(data.decode("utf-8-sig"), filename="<map>")
            if sum(1 for _ in ast.walk(tree)) > 25000:
                raise ValueError
            visitor = Visitor(path, tree)
            if (any(len(s["name"]) > 1024 for s in visitor.symbols)
                    or any(len(site[k] or "") > 1024 for site in visitor.sites
                           for k in ("lookup", "expression"))):
                raise ValueError
            return dict(module=visitor.module, state="analyzed",
                        symbols=visitor.symbols, sites=visitor.sites)
        except (ValueError, SyntaxError, RecursionError, OverflowError):
            return dict(module=_module(path), state="error", symbols=[], sites=[])
