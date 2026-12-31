"""Catalogue et service de lecture, indépendants du transport et du SDK."""

from ..codemap import CodeMapReader, MapError
from .projection import failure, project

_DESCRIPTIONS = {
    "status": "Consulter la couverture et la fraîcheur de la carte locale.",
    "find": "Chercher les définitions correspondant à un nom ou identifiant de symbole.",
    "impact": "Remonter les appelants et leurs preuves. Les hypothèses web restent séparées.",
    "workset": "Sélectionner les fichiers distincts à examiner et les tests candidats.",
}
OPERATIONS = {"orkyna_map_" + op: op for op in _DESCRIPTIONS}
_OPTIONS = {
    "symbol": dict(type="string", minLength=1, maxLength=1024, pattern=r"\S"),
    "verify": dict(type="boolean", default=False,
                   description="Réinventorier et hacher les sources si le mandat le permet."),
    "limit": dict(type="integer", minimum=1, maximum=100, default=10),
    "depth": dict(type="integer", minimum=1, maximum=20, default=3),
    "budget": dict(type="integer", minimum=1, maximum=50000, default=1000),
    "include_related": dict(type="boolean", default=False,
                            description="Inclure les relations supplémentaires des cartes web."),
}


def _properties(op):
    keys = ["verify", "limit"]
    if op != "status":
        keys.append("symbol")
    if op in ("impact", "workset"):
        keys.extend(("depth", "budget", "include_related"))
    return {key: _OPTIONS[key].copy() for key in keys}


def catalog():
    return [dict(name=name, description=_DESCRIPTIONS[op], annotations={"readOnlyHint": True},
                 inputSchema=dict(type="object", properties=_properties(op),
                                  required=[] if op == "status" else ["symbol"],
                                  additionalProperties=False))
            for name, op in OPERATIONS.items()]


def _valid(op, args, web):
    if op not in _DESCRIPTIONS or not isinstance(args, dict) or args.keys() - _properties(op).keys():
        return False
    if op != "status" and "symbol" not in args:
        return False
    for key, value in args.items():
        spec = _OPTIONS[key]
        if spec["type"] == "integer":
            if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
                return False
        elif spec["type"] == "boolean":
            if type(value) is not bool:
                return False
        elif not isinstance(value, str) or not value.strip() or len(value) > spec["maxLength"]:
            return False
    return web or not args.get("include_related")


class MapTools:
    def __init__(self, reader: CodeMapReader):
        self.reader = reader
        self.web = reader.web

    def authorize(self, verify):
        if self.reader.access.mode != "mentor":
            raise MapError("mode_denied", 2)
        self.reader.authorize(verify)

    def call(self, operation, arguments):
        if not _valid(operation, arguments, self.web):
            return failure(operation, "invalid_request", self.web)
        verify = arguments.get("verify", False)
        try:
            self.authorize(verify)
            result = project(self.reader.query(operation, **arguments))
            self.authorize(verify)
            return result
        except MapError as error:
            return failure(operation, error.reason, self.web, error.code)
        except Exception:
            # Même une exception du port contenant un chemin ne doit pas sortir.
            return failure(operation, "reader_error", self.web, 1)
