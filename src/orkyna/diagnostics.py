"""Vues publiques de la vérification, sans chemin, contenu ni exception brute."""

from .policy import SCHEMA_VERSION
from .project import READERS, Inspection, valid_name


MESSAGES = {
    "allowed": "Prérequis satisfaits.",
    "invalid_project": "Utiliser un nom de projet local valide.",
    "unknown_adapter": "Choisir uniquement un lecteur approuvé.",
    "invalid_toml": "Corriger le TOML et supprimer tout doublon.",
    "invalid_version": "Utiliser la version entière 1 du schéma.",
    "unknown_field": "Retirer les champs non prévus par le schéma.",
    "invalid_role": "Déclarer le rôle triage.",
    "invalid_readers": "Déclarer au moins un lecteur dans [readers].",
    "invalid_filename": "Déclarer un nom de fichier JSON local valide.",
    "ambiguous_response": "Utiliser un fichier distinct par lecteur.",
    "ambiguous_reference": "Séparer les fichiers de configuration, de mission et de réponse.",
    "invalid_policy": "Limiter [policy] aux opérations connues et aux booléens.",
    "reader_undeclared": "Déclarer le lecteur demandé dans [readers].",
    "unverified_path": "Vérifier le chemin et supprimer les boucles de liens.",
    "outside_scope": "Rétablir les chemins dans les répertoires autorisés.",
    "resource_missing": "Restaurer le fichier manquant.",
    "not_regular": "Fournir un fichier ordinaire.",
    "resource_unavailable": "Vérifier la présence et les droits d’accès du fichier.",
    "unreadable_text": "Fournir un fichier texte lisible en UTF-8.",
    "mission_empty": "Renseigner la mission du rôle triage.",
    "enforced_override": "Retirer la dérogation à une interdiction imposée.",
    "local_grant": "Retirer la permission locale sans autorisation centrale.",
    "permission_unknown": "Vérifier le droit central requis.",
    "client_denied": "Le client ne permet pas cette lecture.",
    "central_denied": "La politique centrale interdit cette opération.",
    "project_denied": "Le projet interdit cette lecture.",
    "role_denied": "Le rôle ne permet pas cette opération.",
    "mode_denied": "Le mode Mentor se limite à la lecture.",
    "mandate_denied": "Le mandat ne couvre pas cette opération.",
    "adapter_denied": "Le lecteur ne correspond pas à la demande.",
}


def report(inspection: Inspection) -> dict:
    decision = inspection.decision
    context = decision.context
    required = ["config", "mission"]
    if context.reader in READERS:
        required.append(context.reader)
    resources = {name: {"present": None, "required": True} for name in required}
    for item in inspection.resources:
        entry = {"present": item.present, "required": item.required}
        if item.problem:
            reader = item.name if item.name in READERS else context.reader
            entry.update(
                reason=item.problem,
                action=f"{decision.operation}/{reader}",
                fix=MESSAGES[item.problem],
            )
        resources[item.name] = entry
    return {
        "schema_version": SCHEMA_VERSION,
        "project": context.project if valid_name(context.project) else None,
        "reader": context.reader if context.reader in READERS else None,
        "client": context.client,
        "operation": decision.operation,
        "discovered": inspection.discovered,
        "allowed": decision.allowed,
        "reason": decision.reason,
        "message": MESSAGES[decision.reason],
        "checks": decision.checks,
        "limits": decision.limits,
        "resources": resources,
        "executed": False,
    }


def human(data: dict) -> str:
    verdict = "autorisé" if data["allowed"] else "refusé"
    states = {True: "oui", False: "non", None: "inconnu"}
    present = data["resources"].get(data["reader"], {}).get("present")
    lines = [
        f"{data['project'] or '?'} / {data['reader'] or '?'} — {data['operation']} "
        f"{verdict} ({data['reason']}). {data['message']}",
        f"{data['client']} — lecteur découvert ({states[data['discovered']]}), "
        f"réponse présente ({states[present]}). Triage non exécuté.",
    ]
    for name, item in data["resources"].items():
        if "reason" in item:
            need = "requis" if item["required"] else "facultatif"
            lines.append(f"{item['action']} — {name} ({need}, {item['reason']}). {item['fix']}")
    return "\n".join(lines)
