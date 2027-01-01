"""Adaptateurs déterministes des deux formats de candidats."""

import json
import re

from .portable import PortableRole
from .profiles import TARGETS, Instructions, Profile
from .project import InvalidProject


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


def render_portable(
    roles: dict[str, PortableRole], target: str, selected: str | None = None,
) -> tuple[dict[str, bytes], list[dict]]:
    """Calculer le lot et sa description à partir des mêmes traductions."""
    if selected is not None and selected not in roles:
        raise InvalidProject("--role — unknown_role")
    adapters = {"codex": _codex_candidate, "copilot": _copilot_candidate}
    files, rows = {}, []
    for key in sorted(roles) if selected is None else (selected,):
        role = roles[key]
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
            files[path] = content
            rows.append(dict(
                role=key, target=client, file=path, mode=role.mode,
                requested_tools=list(role.tools), requested_permissions=list(role.permissions),
                emitted_tools=emitted, requires_host=checks, runtime_verified=False,
            ))
    return files, rows
