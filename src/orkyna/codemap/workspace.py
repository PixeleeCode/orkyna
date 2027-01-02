"""Consultation temporaire de cartes autorisées, sans publication ni cache global."""

from collections import Counter
import re
from types import MappingProxyType

from ..output import OutputError
from .api import Access, CodeMapReader, GENERIC_INDEX, INDEX, MapError
from .files import locations, regular
from .graph import _bound_output
from .local import LocalReader
from .registry import WEB_INDEX
from .workspace_config import load, valid_symbol, validate
from .workspace_facts import MAX_HTTP, MapView
from .workspace_links import Relations
from .workspace_walk import walk

RESPONSE = "orkyna.map.workspace.response/1"
OPERATIONS = ("status", "links", "impact", "workset")
VERSIONS = {"generic": GENERIC_INDEX, "web": WEB_INDEX, "python": INDEX}
CAPS = {"index_bytes": 64 * 1024 * 1024, "bytes": 96 * 1024 * 1024, "files": 30000,
        "symbols": 100000, "references": 120000, "http_sites": MAX_HTTP, "contracts": 64}
REASONS = {
    "ok", "stale", "ambiguous", "not_found", "index_missing", "invalid_index", "rebuild_required",
    "scope_mismatch", "permission_denied", "effects_unknown", "mode_denied", "invalid_request",
    "invalid_arguments", "unsafe_path", "invalid_scope", "io_error", "file_changed", "size_limit",
    "depth_limit", "entry_limit", "volume_limit", "index_limit", "response_too_large", "reader_error",
    "workspace_limit", "invalid_workspace", "workspace_changed", "index_changed",
    "workspace_unsupported", "contract_denied", "verify_required",
}


def response(operation, reason="ok", code=0):
    if reason not in REASONS:
        reason = "reader_error"
    return dict(schema_version=RESPONSE, operation=operation if operation in OPERATIONS else "workspace",
                allowed=code != 2, code=code, reason=reason,
                freshness="stale" if reason == "stale" else "unknown",
                truncated=False, limits=[], metrics={}, results={})


def _selection(reader):
    return "generic" if reader.generic else "web" if reader.web else "python"


def _identity(scope):
    identity, parent = locations(scope)
    return identity, parent.st_dev, parent.st_ino


def _describe(name, view, metrics):
    snapshot = view.snapshot
    files = snapshot["files"]
    counts = Counter(f["state"] for f in files)
    metrics["files"] += len(files)
    metrics["symbols"] += sum(len(f["symbols"]) for f in files)
    metrics["references"] += sum(len(f["sites"]) for f in files)
    metrics["contracts"] += len(view.contracts)
    metrics["verified"] += int(view.freshness == "fresh")
    for key in ("read", "bytes", "index_bytes"):
        metrics[key] += view.metrics.get(key, 0)
    if view.http:
        metrics["http_sites"] += len(view.http.fetches) + len(view.http.routes)
    if any(metrics[k] > cap for k, cap in CAPS.items()):
        raise MapError("workspace_limit", 2)
    revision = snapshot["scope"]["revision"]
    coverage = dict(inspected=len(files), excluded=snapshot["excluded"], analyzed=counts["analyzed"],
                    partial=counts["partial"], errors=counts["error"], ignored=counts["ignored"],
                    unsupported=counts["unsupported"])
    if snapshot["version"] == GENERIC_INDEX:
        coverage["relation_files"] = sum("relations" in f["capabilities"] for f in files)
    return dict(project=name, index_version=snapshot["version"], freshness=view.freshness,
                revision=revision if re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", revision or "") else None,
                coverage=coverage, capabilities=dict(http=view.http is not None,
                                                     generic=snapshot["version"] == GENERIC_INDEX))


class WorkspaceReader:
    """L'hôte accorde les portées et la liste fermée de règles, révocables via permit."""

    def __init__(self, readers, links=(), *, permit=None):
        self.readers = MappingProxyType(dict(sorted(readers.items())))
        self.links = tuple(links)
        self.permit = permit
        self._scopes = {name: r.access.scope for name, r in self.readers.items()}
        self._modes = {name: _selection(r) for name, r in self.readers.items()}
        validate(self._scopes, self.links)
        self._manifest = None
        self._pinned = None

    @classmethod
    def from_file(cls, path, *, readers=None, permit=None, allow_verify=False,
                  allow_contracts=False, mode="mentor"):
        """Sans lecteurs fournis, le choix explicite du manifeste fixe le mandat local."""
        scopes, modes, links, check = load(path)
        if readers is None:
            grants = {"read"}
            if allow_verify is True:
                grants.add("verify")
            if allow_contracts is True:
                grants.add("contract")
            readers = {name: LocalReader(Access(scope, frozenset(grants), mode), extractors=modes[name])
                       for name, scope in scopes.items()}
        workspace = cls(readers, links, permit=permit)
        if workspace._scopes != scopes or workspace._modes != modes:
            raise MapError("scope_mismatch", 2)
        workspace._manifest = check
        return workspace

    def pin(self):
        """Fixer les racines physiques et parents des index au lancement du service."""
        self.authorize(False)
        self._pinned = {k: _identity(scope) for k, scope in self._scopes.items()}
        for scope in self._scopes.values():
            try:
                regular(scope.index)
            except FileNotFoundError:
                pass  # Une carte peut être publiée ultérieurement hors du service.

    def authorize(self, verify, *, cross=False):
        if self._manifest:
            self._manifest()
        if cross and not verify:
            raise MapError("verify_required", 2)
        for name, reader in self.readers.items():
            if reader.access.scope != self._scopes[name] or _selection(reader) != self._modes[name]:
                raise MapError("scope_mismatch", 2)
            if reader.effects != ("read",):
                raise MapError("effects_unknown", 2)
            reader.authorize(verify)
            if getattr(type(reader), "workspace_view", None) in (None, CodeMapReader.workspace_view):
                raise MapError("workspace_unsupported", 2)
        if cross:
            for rule in self.links:
                if self.permit is not None and self.permit(rule) is not True:
                    raise MapError("permission_denied", 2)
                if rule.kind == "openapi":
                    self.readers[rule.to_project].access.require("contract")
        if self._pinned:
            for name, scope in self._scopes.items():
                if _identity(scope) != self._pinned[name]:
                    raise MapError("scope_mismatch", 2)

    def query(self, operation, *, verify=False, project=None, symbol=None, direction="incoming",
              depth=3, budget=1000, limit=10, include_related=False):
        try:
            traversal = operation in ("impact", "workset")
            if (operation not in OPERATIONS or type(verify) is not bool or type(include_related) is not bool
                    or direction not in ("incoming", "outgoing")
                    or traversal and (not isinstance(project, str) or project not in self.readers
                                      or not valid_symbol(symbol))
                    or not traversal and (project is not None or symbol is not None or include_related
                                          or direction != "incoming" or depth != 3 or budget != 1000)
                    or not all(type(v) is int and 1 <= v <= cap
                               for v, cap in ((depth, 20), (limit, 100), (budget, 50000)))):
                raise MapError("invalid_request", 2)
            cross = operation != "status"
            self.authorize(verify, cross=cross)
            answer = response(operation)
            views = self._views(answer, verify, cross)
            if cross:
                self._compose(answer, views, project, symbol, direction, depth, budget, limit, include_related)
            _bound_output(answer["results"], answer["limits"], answer)
            answer.update(truncated=bool(answer["limits"]), freshness="fresh" if verify else "unchecked")
            self.authorize(verify, cross=cross)
            for view in views.values():
                view.check()
            if self._manifest:
                self._manifest()
            return answer
        except MapError as exc:
            return response(operation, exc.reason, exc.code)
        except OutputError:
            return response(operation, "unsafe_path", 2)
        except OSError:
            return response(operation, "io_error", 1)
        except Exception:
            # Un adaptateur de l'hôte peut lever une exception contenant des données privées.
            return response(operation, "reader_error", 1)

    def _views(self, answer, verify, cross):
        contracts = {name: set() for name in self.readers}
        if cross:
            for rule in self.links:
                if rule.kind == "openapi":
                    contracts[rule.to_project].add(rule.contract)
        if sum(map(len, contracts.values())) > CAPS["contracts"]:
            raise MapError("workspace_limit", 2)
        metrics = answer["metrics"]
        metrics.update(dict.fromkeys((*CAPS, "read", "verified", "edges", "visited", "traversed",
                                      "resolution_steps", "links"), 0))
        views = {}
        projects = answer["results"]["projects"] = []
        # Valider toutes les destinations physiques avant d'ouvrir le premier index.
        identities = {name: _identity(scope)[0] for name, scope in self._scopes.items()}
        for name, reader in self.readers.items():
            view = reader.workspace_view(verify, frozenset(contracts[name]))
            if (not isinstance(view, MapView) or view.snapshot["scope"]["declared"] != identities[name]
                    or view.snapshot["version"] != VERSIONS[self._modes[name]]):
                raise MapError("scope_mismatch", 2)
            if view.freshness != ("fresh" if verify else "unchecked"):
                raise MapError("stale")
            projects.append(_describe(name, view, metrics))
            views[name] = view
        return views

    def _compose(self, answer, views, project, symbol, direction, depth, budget, limit, related):
        result, limits = answer["results"], answer["limits"]
        relations = Relations(views, self.links, answer["metrics"], related)
        result["unresolved"] = relations.unresolved[:limit]
        if len(relations.unresolved) > limit:
            limits.append("unresolved")
        if answer["operation"] == "links":
            result.update(links=relations.links[:limit], total=len(relations.links))
            if len(relations.links) > limit:
                limits.append("limit")
            return
        walk(relations, answer, project, symbol, direction, depth, budget, limit, related)
        warnings = result["warnings"] = []
        if relations.unresolved:
            warnings.append("unresolved_links")
        if any(p["coverage"]["analyzed"] != p["coverage"]["inspected"] for p in result["projects"]):
            warnings.append("partial_coverage")
        if any(item["certainty"] == "hypothesis" for item in result.get("nodes", result.get("files", []))):
            warnings.append("http_hypothesis")
