"""Entrée locale explicite pour l'atelier multi-projets."""

import json
import sys

from .api import MapError
from .workspace import OPERATIONS, WorkspaceReader, response

_LABELS = {
    "caller": "appelant", "call": "appel", "dependency": "dépendance",
    "declared": "liaison déclarée", "openapi": "liaison déclarée, contrat vérifié",
    "http": "hypothèse HTTP", "test_candidate": "test candidat", "handler": "événement",
    "inferred": "déduction statique", "hypothesis": "hypothèse HTTP",
    "ambiguous": "plusieurs cibles possibles", "not_found": "symbole introuvable",
    "contract_mismatch": "opération en désaccord avec le contrat",
    "contract_unsupported": "contrat non pris en charge", "dynamic": "site dynamique",
    "capability_missing": "faits HTTP indisponibles", "incomplete_routes": "routes incomplètes",
    "unresolved": "aucune route compatible", "no_fetch": "aucun site émetteur",
    "local_route": "route locale", "relations_unknown": "relations internes inconnues",
    "limit": "limite d’affichage", "depth": "profondeur", "budget": "budget de parcours",
}


def _label(key):
    return _LABELS.get(key, key)


def register(commands):
    group = commands.add_parser("workspace", allow_abbrev=False, help="Lire plusieurs cartes autorisées.")
    actions = group.add_subparsers(dest="operation", required=True)
    for op in OPERATIONS:
        parser = actions.add_parser(op, allow_abbrev=False)
        parser.add_argument("--workspace", required=True, help="Manifeste TOML de confiance hors des sources.")
        parser.add_argument("--mode", choices=("mentor", "local"), default="local")
        parser.add_argument("--json", action="store_true")
        parser.add_argument("--verify", action="store_true")
        parser.add_argument("--allow-contracts", action="store_true")
        if op != "status":
            parser.add_argument("--limit", type=int, default=10)
        if op in ("workset", "impact"):
            parser.add_argument("--project", required=True)
            parser.add_argument("--symbol", required=True)
            parser.add_argument("--direction", choices=("incoming", "outgoing"), default="incoming")
            parser.add_argument("--depth", type=int, default=3)
            parser.add_argument("--budget", type=int, default=1000)
            parser.add_argument("--include-related", action="store_true")


def invalid(op):
    print(json.dumps(response(op, "invalid_arguments", 2)))
    return 2


def _place(point):
    return f"{point['project']}/{point['path']}:{point['line']}"


def _edge(step):
    kind = _label(step["kind"])
    via = " · " + step["rule"] if "rule" in step else ""
    return f"{_place(step['source'])} → {_place(step['target'])} · {kind}{via}"


def _human(answer):
    result = answer["results"]
    lines = [f"Map workspace {answer['operation']} — {answer['reason']} ({answer['freshness']})"]
    for project in result.get("projects", []):
        counts = project["coverage"]
        lines.append(f"{project['project']} · {project['index_version']} · {project['freshness']} · "
                     f"{counts['analyzed']}/{counts['inspected']} fichiers analysés · "
                     f"révision {project['revision'] or 'inconnue'}")
    if "definition" in result:
        sense = "consommateurs" if result["direction"] == "incoming" else "dépendances"
        lines.append(f"Départ {_place(result['definition'])} · {sense} ({result['direction']})")
    for step in result.get("links", []):
        lines.append(_edge(step))
    for hit in result.get("nodes", result.get("files", [])):
        details = dict.fromkeys((_label(hit["reason"]), _label(hit["certainty"])))
        lines.append(f"  {hit['distance']} · {_place(hit)} · " + " · ".join(details))
        lines.extend("    " + _edge(step) for step in hit["proof"])
    for issue in result.get("unresolved", []):
        lines.append(f"Règle non résolue {issue['rule']} · {_label(issue['reason'])}")
    if "partial_coverage" in result.get("warnings", []):
        lines.append("Couverture partielle. Des dépendances peuvent manquer.")
    if answer["truncated"]:
        lines.append("Réponse limitée (" + ", ".join(map(_label, answer["limits"])) + ").")
    if result:
        lines.append("Analyse statique. Aucun échange réseau observé. Les tests candidats ne sont pas exécutés.")
    return "\n".join(lines)


def run(args):
    try:
        reader = WorkspaceReader.from_file(args.workspace, mode=args.mode, allow_verify=args.verify,
                                           allow_contracts=args.allow_contracts)
        options = {k: v for k, v in vars(args).items()
                   if k not in ("workspace", "action", "mode", "json", "allow_contracts")}
        answer = reader.query(**options)
    except MapError as exc:
        answer = response(args.operation, exc.reason, exc.code)
    if args.json:
        print(json.dumps(answer, separators=(",", ":")))
    else:
        encoding = sys.stdout.encoding or "utf-8"
        print(_human(answer).encode(encoding, "backslashreplace").decode(encoding))
    return answer["code"]
