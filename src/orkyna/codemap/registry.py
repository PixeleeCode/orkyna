"""Sélection explicite. Ce module et les lecteurs n'importent aucune grammaire."""

from pathlib import PurePosixPath

from .api import GENERIC_INDEX, INDEX, MapError
from .python import PythonExtractor

WEB_INDEX = "orkyna.map.index/2"
WEB_RESPONSE = "orkyna.map.response/2"
PACKAGES = {
    "tree-sitter": "0.25.2",
    "tree-sitter-php": "0.24.1",
    "tree-sitter-javascript": "0.25.0",
    "tree-sitter-typescript": "0.23.2",
    "tree-sitter-html": "0.23.2",
}
LANGUAGES = {".php": "php", ".js": "javascript", ".cjs": "javascript", ".mjs": "javascript",
             ".ts": "typescript", ".vue": "vue", "tsconfig.json": "config", "composer.json": "config"}
WEB_VERSIONS = {".py": PythonExtractor.version,
                **{k: lang + "/1" for k, lang in LANGUAGES.items()},
                **PACKAGES, "resolver": "web/1",
                "options": "root-config/1,relative-index/1,same-scope-http/1"}


def key(path):
    return path if path in ("tsconfig.json", "composer.json") else PurePosixPath(path).suffix


def language(path):
    return "python" if path.endswith(".py") else LANGUAGES.get(key(path), "other")


class Registry:
    def __init__(self, selection=None, versions=None, *, with_web=False):
        self.generic = selection == "generic"
        self.web = selection == "web"
        self.with_web = with_web
        if self.generic:
            self.index = GENERIC_INDEX
            self.versions = None  # Les lecteurs valident le manifeste incorporé.
            self.custom = {".py": PythonExtractor()}
        elif self.web:
            self.versions = WEB_VERSIONS.copy()
            self.index = WEB_INDEX
        else:
            if selection is None or selection == "python":
                selection = {".py": PythonExtractor()}
            if not isinstance(selection, dict):
                raise MapError("invalid_request", 2)
            self.custom = selection
            self.versions = {ext: adapter.version for ext, adapter in selection.items()}
            self.index = INDEX
        if versions is not None:
            self.versions = versions

    def prepare(self, root, extra):
        if not (self.web or self.with_web):
            return self.custom
        from .web import WebExtractor, parsers
        loaded = parsers(root)
        adapters = {ext: WebExtractor(loaded, extra, WEB_VERSIONS[ext]) for ext in LANGUAGES}
        return {".py": PythonExtractor(), **adapters}
