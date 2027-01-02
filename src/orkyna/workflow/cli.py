"""CLI sans connexion. La simulation ne peut pas activer un transport externe."""

import argparse
import json
import sys

from ..cli import _arguments
from .declaration import load_workflow
from .run_report import EXIT_CODES
from .simulation import load_fixture, simulate


REASONS = {
    "action_missing": "appel attendu absent",
    "action_unverified": "lecture non établie",
    "actor_busy": "exécutant occupé",
    "actor_mismatch": "lecture attribuée à un autre rôle",
    "attribution_unknown": "acteur ou cible à identifier",
    "budget_exceeded": "budget insuffisant ou dépassé",
    "capacity": "places occupées",
    "conflicting_results": "retours contradictoires",
    "cost_bound_exceeded": "borne de coût dépassée",
    "cost_unknown": "coût ou borne à établir",
    "coverage_incomplete": "couverture des appels incomplète",
    "dependency_missing": "preuve d’un prérequis manquante",
    "distinct_actor_required": "exécutant distinct requis",
    "incompatible_series": "clés des séries incompatibles",
    "independent_unavailable": "indépendance du lecteur à établir",
    "invalid_facts": "format de réponse invalide",
    "launch_limit": "plafond d’envois atteint",
    "mandate_required": "mandat de lecture manquant",
    "not_started": "envoi suspendu",
    "outcome_conflict": "observations contradictoires",
    "outcome_mismatch": "lecture non aboutie",
    "outside_scope": "outil ou cible hors mandat",
    "pending": "retour en attente",
    "response_missing": "réponse absente",
    "review_limit": "plafond de revues atteint",
    "target_mismatch": "lecture d’une autre cible",
    "tool_unavailable": "délégation ou outil indisponible",
    "validation_limit": "plafond de validations atteint",
    "write_forbidden": "écriture interdite constatée",
    "writes_unknown": "absence d’écriture à établir",
}


def _reasons(codes):
    return ", ".join(REASONS.get(code, code) for code in codes)


def _text(data):
    if "layers" in data:
        groups = " → ".join(", ".join(layer) for layer in data["layers"])
        lines = [f"{data['id']} · {groups}", f"Aucun lancement. Lecture seule en mode {data['mode']}.",
                 f"Au plus {data['max_launches']} envois, dont {data['max_parallel']} simultanés."]
        if data["budget"] is not None:
            lines.append(f"Budget maximal de {data['budget']} unités. Borne requise avant chaque envoi.")
        if data["distinct_actors"]:
            lines.append("Un exécutant distinct par tâche.")
        for task in data["tasks"]:
            flags = ["obligatoire" if task["required"] else "facultative"]
            if task["independent"]:
                flags.append("indépendante de l’auteur")
            lines.append(f"{task['id']} · {task['role']} · {task['operation']} sur "
                         + ", ".join(task["targets"]) + " · " + ", ".join(flags))
        lines.append("L’hôte doit établir les versions, les mandats, les capacités de délégation "
                     "et la couverture des observations.")
        return "\n".join(lines)
    cost = data["cost"] if data["cost"] is not None else "inconnu"
    lines = [f"Simulation · {data['verdict']} · {data['launches']} envois · "
             f"pic de {data['peak_in_flight']} · coût {cost}"]
    for row in data["branches"]:
        if not row["valid"]:
            lines.append(f"{row['id']} · " + _reasons(row["reasons"]))
    if data["summary"] is None:
        remaining = [code for code in data["reasons"] if not any(code in b["reasons"] for b in data["branches"])]
        lines.append("Conclusion suspendue" + (" · " + _reasons(remaining) if remaining else "."))
    elif "rows" in data["summary"]:
        for row in data["summary"]["rows"]:
            delta = abs(row["actual"] - row["expected"])
            result = f"écart de {delta}" if delta else "conforme"
            lines.append(f"{row['input']} · déduit {row['actual']} · attendu {row['expected']} · {result}")
        lines.append("Tests proposés uniquement. Aucun test applicatif exécuté, aucun fichier modifié.")
    else:
        lines.append("Résultats validés · " + json.dumps(data["summary"]["results"], ensure_ascii=False))
    return "\n".join(lines)


def main(argv):
    parser = argparse.ArgumentParser(prog="orkyna workflow", allow_abbrev=False, exit_on_error=False)
    parser.add_argument("action", choices=("plan", "simulate"))
    parser.add_argument("--workflow", required=True)
    parser.add_argument("--profiles", required=True)
    parser.add_argument("--skills-root")
    parser.add_argument("--fixture")
    parser.add_argument("--json", action="store_true")
    args = _arguments(parser, argv)
    if (args.action == "simulate") != (args.fixture is not None):
        parser.error("--fixture est réservé à simulate et obligatoire pour cette commande.")
    try:
        workflow = load_workflow(args.workflow, args.profiles, args.skills_root)
        if args.action == "plan":
            data = workflow.inspect()
        else:
            data = simulate(workflow, load_fixture(workflow, args.fixture))
    except (ValueError, OSError, RuntimeError, OverflowError):
        print("Erreur de parcours · invalid_input", file=sys.stderr)
        return 2
    output = json.dumps(data, ensure_ascii=False, allow_nan=False) if args.json else _text(data)
    if hasattr(sys.stdout, "buffer"):
        sys.stdout.buffer.write((output + "\n").encode())
    else:
        print(output)
    return EXIT_CODES.get(data.get("verdict"), 0)
