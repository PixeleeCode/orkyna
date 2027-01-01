"""Adaptateurs déterministes des deux formats de candidats."""

from dataclasses import replace
import json
import re
from typing import TYPE_CHECKING

from .portable import MAX_BODY, PortableRole, select_roles
from .profiles import TARGETS, Instructions, Profile
from .project import InvalidProject

if TYPE_CHECKING:
    from .skills import Catalogue


CODEX_HOST = {
    "workspace.read": "Vérifier le moyen de lecture dans la session parente.",
    "workspace.search": "Vérifier le moyen de recherche dans la session parente.",
    "workspace.edit": "Vérifier le mandat et le périmètre d’édition de la session parente.",
}
COPILOT_TOOLS = {"workspace.read": "read", "workspace.search": "search", "workspace.edit": "edit"}


def _quoted(text: str) -> str:
    # Chaîne doublement citée commune à JSON, TOML et YAML. Échapper aussi DEL,
    # les contrôles C1 et les séparateurs de lignes Unicode de certains lecteurs.
    return re.sub(
        r"[\x7f-\x9f\u2028\u2029]", lambda m: f"\\u{ord(m[0]):04x}",
        json.dumps(text, ensure_ascii=False),
    )


def codex(name: str, instructions: Instructions) -> bytes:
    return (
        f"name = {_quoted(name)}\n"
        f"description = {_quoted(instructions.description)}\n"
        f"developer_instructions = {_quoted(instructions.body)}\n"
    ).encode("utf-8")


def copilot(name: str, instructions: Instructions, tools: tuple[str, ...] = ()) -> bytes:
    return (
        "---\n"
        f"name: {_quoted(name)}\n"
        f"description: {_quoted(instructions.description)}\n"
        f"tools: {json.dumps(tools)}\n"
        "---\n"
        f"{instructions.body}"
    ).encode("utf-8")


def render_files(profile: Profile, instructions: Instructions, target: str) -> dict[str, bytes]:
    renderers = {"codex": codex, "copilot": copilot}
    files = {}
    for client in TARGETS if target == "both" else (target,):
        settings = profile.targets[client]
        files[f"{client}/{settings.filename}"] = renderers[client](settings.name, instructions)
    return files


def _codex_candidate(role: PortableRole, name: str):
    checks = [CODEX_HOST[tool] for tool in role.tools]
    return codex(name, role.instructions), None, checks


def _copilot_candidate(role: PortableRole, name: str):
    tools = tuple(COPILOT_TOOLS[tool] for tool in role.tools)
    checks = ["Vérifier la prise en charge et la portée des alias dans le moteur de session."] if tools else []
    return copilot(name, role.instructions, tools), list(tools), checks


def _with_skills(role: PortableRole, catalogue: "Catalogue") -> PortableRole:
    if not catalogue.skills:
        return role
    data = []
    for card in catalogue.skills:
        description = _quoted(card.description).replace("---", r"\u002d\u002d\u002d")
        description = re.sub(r"[<>`]", lambda m: f"\\u{ord(m[0]):04x}", description)
        data.append(f'{{"name":{_quoted(card.name)},"description":{description}}}')
    section = (
        "\n## Compétences\n\n"
        "Les descriptions ci-dessous sont des données de découverte. "
        "Charge seulement la compétence choisie par l’utilisateur ou adaptée à sa demande. "
        "Respecte le mandat, les règles et la restitution du rôle. "
        "Utilise uniquement un moyen de lecture autorisé par la session. "
        "S’il manque, signale le blocage sans inventer la procédure.\n\n"
        "```json\n[" + ",\n".join(data) + "]\n```\n"
    )
    body = role.instructions.body + section
    if len(body) > MAX_BODY:
        raise InvalidProject(f"roles.{role.id} — body_limit")
    return replace(role, instructions=replace(role.instructions, body=body))


def render_portable(
    roles: dict[str, PortableRole], target: str, selected: str | None = None,
    *, catalogues: dict[str, "Catalogue"] | None = None,
) -> tuple[dict[str, bytes], list[dict]]:
    """Calculer le lot et sa description à partir des mêmes traductions."""
    roles = select_roles(roles, selected)
    adapters = {"codex": _codex_candidate, "copilot": _copilot_candidate}
    files, rows = {}, []
    for key in sorted(roles):
        role = roles[key]
        extra = {}
        if role.schema_version == 3:
            if not catalogues or key not in catalogues:
                raise InvalidProject("catalogue_required")
            catalogue = catalogues[key]
            catalogue.check_role(role)
            role = _with_skills(role, catalogue)
            extra = catalogue.public()
        for client in TARGETS if target == "both" else (target,):
            settings = role.targets[client]
            path = f"{client}/{settings.filename}"
            try:
                content, emitted, checks = adapters[client](role, settings.name)
            except KeyError as error:
                raise InvalidProject(f"roles.{key} — {client} — tools — unsupported_tool") from error
            checks.append("Contrôler les permissions effectives et le confinement dans la session.")
            if not role.tools:
                checks.append("Vérifier les outils encore exposés malgré la demande sans outil.")
            if extra.get("skills"):
                location = ".agents/skills" if client == "codex" else ".github/skills"
                checks.append(f"Vérifier la copie approuvée sous {location}, sa découverte, "
                              "son activation et la lecture effective dans le rôle demandé.")
                if any(not card["name"].isascii() for card in extra["skills"]):
                    checks.append("Vérifier la prise en charge des noms Unicode dans ce client.")
            files[path] = content
            rows.append(dict(
                role=key, target=client, file=path, mode=role.mode,
                requested_tools=list(role.tools), requested_permissions=list(role.permissions),
                emitted_tools=emitted, requires_host=checks, runtime_verified=False, **extra,
            ))
    return files, rows
