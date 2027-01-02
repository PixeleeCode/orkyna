"""Catalogue et projection fermés de l'espace choisi par l'hôte."""

from ..codemap import MapError
from ..codemap.workspace import OPERATIONS, REASONS, RESPONSE, response
from .projection import _fields, _select
from .tools import _OPTIONS

_DESCRIPTIONS = {
    "status": "Consulter la couverture des projets de l'espace.",
    "links": "Vérifier les liaisons et leurs incertitudes entre cartes.",
    "impact": "Parcourir les consommateurs ou les dépendances, avec preuves orientées.",
    "workset": "Sélectionner les fichiers et les tests candidats des projets autorisés.",
}
_POINT = _fields("project symbol_id path line column definition_line relations_known")
_EDGE = _fields("rule kind certainty contract_status", source=_POINT, target=_POINT)
_HIT = _POINT | _fields("distance test certainty reason", proof=[_EDGE])
_PROJECT = _fields("project index_version freshness revision",
                   coverage=_fields("inspected excluded analyzed partial errors ignored unsupported relation_files"),
                   capabilities=_fields("http generic"))
_PUBLIC = _fields(
    "schema_version operation code reason allowed freshness truncated", limits=[None],
    metrics=_fields("read bytes index_bytes verified files symbols references http_sites contracts edges "
                    "visited traversed resolution_steps links"),
    results=_fields("total direction relations_known", definition=_POINT, projects=[_PROJECT],
                    nodes=[_HIT], files=[_HIT], links=[_EDGE], warnings=[None],
                    unresolved=[_fields("rule reason")]))


def project(answer):
    if answer["schema_version"] != RESPONSE or answer["reason"] not in REASONS:
        raise ValueError
    return dict(projection_version="orkyna.mcp.workspace/1", **_select(answer, _PUBLIC))


class WorkspaceTools:
    operations = {"orkyna_workspace_" + op: op for op in OPERATIONS}
    web = False

    def __init__(self, reader):
        self.reader = reader

    def _schema(self, op):
        fields = {"verify": _OPTIONS["verify"].copy()}
        required = []
        if op != "status":
            fields.update(verify=dict(type="boolean", const=True), limit=_OPTIONS["limit"].copy())
            required.append("verify")
        if op in ("impact", "workset"):
            fields.update(project=dict(type="string", enum=list(self.reader.readers)),
                          direction=dict(type="string", enum=["incoming", "outgoing"], default="incoming"))
            fields.update({key: _OPTIONS[key].copy() for key in ("symbol", "depth", "budget", "include_related")})
            required.extend(("project", "symbol"))
        return dict(type="object", properties=fields, required=required, additionalProperties=False)

    def catalog(self):
        return [dict(name=name, description=_DESCRIPTIONS[op], annotations={"readOnlyHint": True},
                     inputSchema=self._schema(op)) for name, op in self.operations.items()]

    def authorize(self, verify, candidates=False, *, operation=None):
        if candidates or any(r.access.mode != "mentor" for r in self.reader.readers.values()):
            raise MapError("mode_denied", 2)
        self.reader.authorize(verify, cross=operation != "status")

    def failure(self, operation, reason, code=2):
        return project(response(operation, reason, code))

    def call(self, operation, arguments):
        if (operation not in OPERATIONS or type(arguments) is not dict
                or arguments.keys() - self._schema(operation)["properties"].keys()):
            return self.failure(operation, "invalid_request")
        verify = arguments.get("verify", False)
        if type(verify) is not bool:
            return self.failure(operation, "invalid_request")
        try:
            self.authorize(verify, operation=operation)
            answer = project(self.reader.query(operation, **arguments))
            self.authorize(verify, operation=operation)
            return answer
        except MapError as exc:
            return self.failure(operation, exc.reason, exc.code)
        except Exception:
            return self.failure(operation, "reader_error", 1)
