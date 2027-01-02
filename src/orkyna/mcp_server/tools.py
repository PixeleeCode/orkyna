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
    "directory": dict(type="string", minLength=1, maxLength=4096,
                      description="Dossier logique de la carte, ou . pour sa racine."),
    "candidates": dict(type="boolean", default=False,
                       description="Mentions textuelles sans preuve d'appel, avec verify=true."),
}


def _properties(op, generic=False):
    keys = ["verify", "limit"]
    if op != "status":
        keys.append("symbol")
    if op in ("impact", "workset"):
        keys.extend(("depth", "budget", "include_related"))
    if generic and op in ("status", "find"):
        keys.append("directory" if op == "status" else "candidates")
    return {key: _OPTIONS[key].copy() for key in keys}


def catalog(generic=False):
    return [dict(name=name, description=_DESCRIPTIONS[op], annotations={"readOnlyHint": True},
                 inputSchema=dict(type="object", properties=_properties(op, generic),
                                  required=[] if op == "status" else ["symbol"],
                                  additionalProperties=False))
            for name, op in OPERATIONS.items()]


def _valid(op, args, web, generic):
    if (op not in _DESCRIPTIONS or not isinstance(args, dict)
            or args.keys() - _properties(op, generic).keys()):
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
    return ((web or generic or not args.get("include_related"))
            and (not args.get("candidates") or args.get("verify") is True))


class MapTools:
    operations = OPERATIONS

    def catalog(self):
        return catalog(self.generic)

    def __init__(self, reader: CodeMapReader):
        self.reader = reader
        self.web = reader.web
        self.generic = reader.generic

    def authorize(self, verify, candidates=False, *, operation=None):
        if self.reader.access.mode != "mentor":
            raise MapError("mode_denied", 2)
        if candidates:
            self.reader.authorize(verify, True)
        else:
            self.reader.authorize(verify)

    def failure(self, operation, reason, code=2):
        return failure(operation, reason, self.web, code, generic=self.generic)

    def call(self, operation, arguments):
        if not _valid(operation, arguments, self.web, self.generic):
            return self.failure(operation, "invalid_request")
        verify = arguments.get("verify", False)
        candidates = arguments.get("candidates", False)
        try:
            self.authorize(verify, candidates)
            result = project(self.reader.query(operation, **arguments))
            self.authorize(verify, candidates)
            return result
        except MapError as error:
            return self.failure(operation, error.reason, error.code)
        except Exception:
            # Même une exception du port contenant un chemin ne doit pas sortir.
            return self.failure(operation, "reader_error", 1)
