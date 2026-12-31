"""Adaptateurs déterministes des deux formats de candidats."""

import json
import re

from .profiles import TARGETS, Instructions, Profile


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


def copilot(name: str, instructions: Instructions) -> bytes:
    return (
        "---\n"
        f"name: {_quoted(name)}\n"
        f"description: {_quoted(instructions.description)}\n"
        "tools: []\n"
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
