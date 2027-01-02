"""Vocabulaire public de la réponse. Aucune copie libre de sous-arbre Map."""

from ..codemap.api import GENERIC_RESPONSE, response
from ..codemap.files import exclusion, safe_name
from ..codemap.registry import WEB_RESPONSE


def _fields(names, **children):
    return dict.fromkeys(names.split()) | children


_LOCATION = _fields("path line column")
_SYMBOL = _LOCATION | _fields("id parent name language kind end test")
_EDGE = _LOCATION | _fields(
    "source target expression kind method certainty import_line import_column alias endpoint",
    route=_LOCATION, via=[_LOCATION | _fields("name kind import_line")])
_HIT = _fields("distance test path reason direction certainty", symbol=_SYMBOL, proof=[_EDGE])
_FILE = _fields("path state size module language reason", diagnostics=[_fields("line column reason")])
_COUNTS = _fields("analyzed partial ignored unsupported errors")
_COVERAGE = _COUNTS | _fields(
    "inspected excluded partials",
    by_language={lang: _COUNTS for lang in
                 ("python", "php", "javascript", "typescript", "vue", "config", "other")})
_PUBLIC = _fields(
    "schema_version index_version operation code reason allowed freshness truncated",
    coverage=_COVERAGE, limits=[None], uncertain=[_EDGE],
    metrics=_fields("read bytes hashed analyzed reused symbols relations unresolved"),
    results=_fields("total", definition=_SYMBOL, matches=[_SYMBOL], callers=[_HIT],
                    related=[_HIT], incoming=[_EDGE], outgoing=[_EDGE], files=[_FILE | _HIT],
                    exclusions=_fields("default private binary custom")))
_DECLARATION = _SYMBOL | _fields("provider ordinal")
_GENERIC_HIT = _HIT | dict(symbol=_DECLARATION)
_GENERIC_FILE = _FILE | _GENERIC_HIT | _fields("provider", capabilities=[None])
_GENERIC = _PUBLIC | dict(
    coverage=_COVERAGE | _fields("text_files symbol_files relation_files",
                                 by_language=[_COUNTS | _fields("language")]),
    results=_PUBLIC["results"] | _fields(
        "candidate_total relations_known", candidates=[_LOCATION | _fields("evidence")],
        directories=[_fields("path")], definition=_DECLARATION, matches=[_DECLARATION],
        files=[_GENERIC_FILE], callers=[_GENERIC_HIT], related=[_GENERIC_HIT]))
_REASONS = {
    "ok", "stale", "ambiguous", "not_found", "index_missing", "invalid_index",
    "rebuild_required", "scope_mismatch", "permission_denied", "effects_unknown",
    "mode_denied", "invalid_request", "unsafe_path", "invalid_scope", "io_error",
    "file_changed", "size_limit", "depth_limit", "entry_limit", "volume_limit",
    "index_limit", "response_too_large", "reader_error",
}


def _select(value, shape):
    if value is None:
        return None
    if isinstance(shape, list):
        return [_select(item, shape[0]) for item in value]
    if isinstance(shape, dict):
        if "path" in shape and "path" in value:
            if not all(safe_name(part) and not exclusion(part) for part in value["path"].split("/")):
                raise ValueError("unsafe_path")
        return {key: _select(value[key], child) for key, child in shape.items() if key in value}
    if type(value) not in (str, int, bool):
        raise ValueError("invalid_field")
    return value


def project(answer):
    if answer["reason"] not in _REASONS:
        raise ValueError("unknown_reason")
    if answer["schema_version"] == GENERIC_RESPONSE:
        return {"projection_version": "orkyna.mcp.map/2", **_select(answer, _GENERIC)}
    return {"projection_version": "orkyna.mcp.map/1", **_select(answer, _PUBLIC)}


def failure(operation, reason, web, code=2, *, generic=False):
    if reason not in _REASONS:
        reason = "reader_error"
    answer = response(operation, reason, code)
    if generic:
        answer["schema_version"] = GENERIC_RESPONSE
    elif web:
        answer["schema_version"] = WEB_RESPONSE
    return project(answer)
