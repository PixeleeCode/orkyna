"""Sous-ensemble SFC Vue 3. Structure HTML puis arbres JS/TS aux offsets originaux."""

import re

from .javascript import Script
from .web import children, field, text, walk
from .web_facts import IDENT

VOID = set("area base br col embed hr img input link meta param source track wbr".split())


def attrs(tag):
    result = {}
    for attr in children(tag):
        if attr.type == "attribute":
            name = text(attr.named_child(0))
            value = next((node for node in walk(attr) if node.type == "attribute_value"), None)
            result[name] = value
    return result


def tag_name(node):
    return text(node.named_child(0))


def extract(f, tree):
    template, setup, normal = None, None, None
    language = None
    for block in children(tree):
        f.offset = 0
        if block.type not in ("element", "script_element"):
            continue
        tag = block.named_child(0)
        name = tag_name(tag)
        if name not in ("template", "script"):
            continue
        attributes = attrs(tag)
        if "src" in attributes:
            f.diagnostic("external_block", tag)
            continue
        lang = text(attributes.get("lang"))
        if name == "template":
            if template:
                f.fail("template", tag)
            if lang not in ("", "html"):
                f.diagnostic("preprocessor", tag)
            else:
                template = block
            continue
        if lang not in ("", "js", "ts"):
            f.diagnostic("preprocessor", tag)
            continue
        current = "typescript" if lang == "ts" else "javascript"
        is_setup = "setup" in attributes
        if language and language != current or (setup if is_setup else normal):
            f.fail("syntax", tag)
        language = current
        script = Script(f, is_setup)
        if is_setup:
            setup = script
        else:
            normal = script
        raw = next((c for c in children(block) if c.type == "raw_text"), None)
        if raw:
            script.extract(f.parse(language, raw.text, raw.start_byte))
    f.offset = 0
    if template:
        Template(f, setup, normal, language or "javascript").visit(template, set())
    elif not setup and not normal and not f.diagnostics:
        f.fail("template")


class Template:
    def __init__(self, facts, setup, normal, language):
        self.f, self.setup, self.normal, self.language = facts, setup, normal, language

    def binding(self, node, name, kind, hidden):
        if not re.fullmatch(IDENT, name):
            return
        f = self.f
        if name in hidden:
            f.site(f.root, node, kind, name, method="shadowed")
            return
        binding = None
        if self.setup:
            binding = self.setup.top.values.get(name)
        if self.normal and binding is None:
            if kind == "component":
                local = self.normal.components.get(name)
                binding = self.normal.top.values.get(local)
            else:
                binding = self.normal.methods.get(name)
        if binding:
            f.site(f.root, node, kind, name, binding.lookup, binding.method,
                   binding.module, binding.origin)
        elif kind != "component":
            f.site(f.root, node, kind, name, method="unresolved")

    def expression(self, data, offset, event, hidden):
        if not data.strip():
            return
        if len(data) > 2048:
            self.f.fail("expression_limit")
        root = self.f.parse(self.language, data, offset)
        items = children(root)
        expr = items[0].named_child(0) if len(items) == 1 and items[0].type == "expression_statement" else None
        if event and expr and expr.type == "identifier":
            self.binding(expr, text(expr), "handler", hidden)
        else:
            for node in walk(root, {"arrow_function", "function_expression"}):
                if node.type == "call_expression":
                    func = field(node, "function")
                    if func.type == "identifier":
                        self.binding(func, text(func), "template_call", hidden)
                    else:
                        self.f.diagnostic("dynamic", node)
                elif node.type in ("arrow_function", "function_expression"):
                    self.f.diagnostic("unsupported", node)
        self.f.offset = 0

    def visit(self, element, hidden):
        tag = element.named_child(0)
        name = tag_name(tag)
        if (tag.type != "self_closing_tag" and name.lower() not in VOID
                and (element.named_children[-1].type != "end_tag"
                     or tag_name(element.named_children[-1]) != name)):
            self.f.fail("template", tag)
        attributes = attrs(tag)
        if "v-for" in attributes:
            if attributes["v-for"] and len(attributes["v-for"].text) > 2048:
                self.f.fail("expression_limit", attributes["v-for"])
            names = re.split(r"\s+(?:in|of)\s+", text(attributes["v-for"]), maxsplit=1)[0]
            hidden = hidden | set(re.findall(IDENT, names))
        if ":is" in attributes or "v-bind:is" in attributes or name == "component":
            self.f.diagnostic("dynamic", tag)
        elif name and (name[0].isupper() or "-" in name):
            camel = "".join(s[:1].upper() + s[1:] for s in name.split("-"))
            self.binding(tag.named_child(0), camel, "component", hidden)
        for key, value in attributes.items():
            event = key.startswith(("@", "v-on:"))
            if value and (event or key.startswith((":", "v-bind:")) and key not in (":is", "v-bind:is")):
                self.expression(value.text, value.start_byte, event, hidden)
        for child in children(element):
            if child.type == "element":
                self.visit(child, hidden)
            elif child.type == "text":
                data, pos = child.text, 0
                while (start := data.find(b"{{", pos)) >= 0:
                    end = data.find(b"}}", start + 2)
                    if end < 0:
                        self.f.fail("template", child)
                    self.expression(data[start + 2:end], child.start_byte + start + 2, False, hidden)
                    pos = end + 2
