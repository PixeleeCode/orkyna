"""Déclarations autonomes v2 et v3. Aucune découverte implicite de projet."""

from dataclasses import dataclass
import os
from pathlib import Path, PureWindowsPath
import stat
import unicodedata

from .output import OutputError, _entry, _hold
from .profiles import TARGETS, Instructions, Target, _at, assemble, validate_targets
from .project import InvalidProject, parse_toml, valid_name


MAX_BYTES = 256 * 1024
MAX_ROLES = 64
MAX_ID = 64
MAX_BODY = 30_000
MAX_SKILLS = 64
EFFECTS = {"workspace.read": "read", "workspace.search": "read", "workspace.edit": "write"}
REQUIRED = {"description", "mission", "result", "rules", "tools", "permissions"}


@dataclass(frozen=True)
class PortableRole:
    id: str
    mode: str
    tools: tuple[str, ...]
    permissions: tuple[str, ...]
    instructions: Instructions
    targets: dict[str, Target]
    schema_version: int = 2
    required_skills: tuple[str, ...] = ()
    optional_skills: tuple[str, ...] = ()


def skill_name(value: str) -> str:
    """Identité logique NFKC, jamais un chemin fourni au système de fichiers."""
    name = unicodedata.normalize("NFKC", value)
    if (not 1 <= len(name) <= 64 or name != name.lower()
            or name.startswith("-") or name.endswith("-") or "--" in name
            or not all(c.isalnum() or c == "-" for c in name)
            or PureWindowsPath(name).is_reserved()):
        raise InvalidProject("invalid_skill_name")
    return name


def select_roles(roles: dict[str, PortableRole], selected: str | None) -> dict[str, PortableRole]:
    if selected is None:
        return roles
    if selected not in roles:
        raise InvalidProject("--role — unknown_role")
    return {selected: roles[selected]}


def _read(source: str) -> bytes:
    raw = Path(source)
    if (not raw.name or PureWindowsPath(source).drive.startswith("\\\\")
            or (raw.anchor and not raw.is_absolute())
            or any(part != ".." and (part.endswith((" ", ".")) or ":" in part
                                     or PureWindowsPath(part).is_reserved())
                   for part in raw.parts if part != raw.anchor)):
        raise InvalidProject("invalid_path")
    # Examiner aussi les composants précédant un éventuel « .. » avant normalisation.
    path = Path.cwd() / raw
    for parent in reversed(path.parents):
        directory = _entry(parent, "--profiles")
        if not stat.S_ISDIR(directory.st_mode):
            raise InvalidProject("not_directory")
    path = Path(os.path.abspath(path))
    if path.parent.resolve(strict=True) != path.parent:
        raise InvalidProject("invalid_path")
    with _hold(path.parent, directory) as folder:
        before = _entry(path, "--profiles")
        if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
            raise InvalidProject("not_unique_regular_file")
        if before.st_size > MAX_BYTES:
            raise InvalidProject("size_limit")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(folder.child(path.name), flags | getattr(os, "O_NONBLOCK", 0), dir_fd=folder.fd)
        with os.fdopen(fd, "rb") as stream:
            if not os.path.samestat(before, os.fstat(fd)):
                raise InvalidProject("file_changed")
            data = stream.read(before.st_size + 1)
        after = _entry(path, "--profiles")
        folder.verify()
        if (not os.path.samestat(before, after) or after.st_nlink != 1
                or len(data) != before.st_size or after.st_size != before.st_size
                or after.st_mtime_ns != before.st_mtime_ns):
            raise InvalidProject("file_changed")
        return data


def load_portable(source: str) -> dict[str, PortableRole]:
    with _at("--profiles"):
        try:
            text = _read(source).decode("utf-8")
        except (OSError, OutputError, RuntimeError, UnicodeError) as error:
            raise InvalidProject("unreadable_source") from error
        return parse_portable(text)


def _identifiers(table: dict) -> None:
    seen = set()
    for name in table:
        if not valid_name(name) or not name[0].isalnum() or len(name) > MAX_ID:
            raise InvalidProject("invalid_identifier")
        if name.casefold() in seen:
            raise InvalidProject("duplicate_identifier")
        seen.add(name.casefold())


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise InvalidProject(f"{field} — invalid_text")
    return value


def _items(fields: dict, key: str) -> tuple[str, ...]:
    values = fields[key]
    if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
        raise InvalidProject(f"{key} — invalid_list")
    if len(set(values)) != len(values):
        raise InvalidProject(f"{key} — duplicate_reference")
    return tuple(values)


def _settings(name: str, fields: dict) -> dict:
    default = f"orkyna-{name}"
    settings = {
        "codex": {"name": default},
        "copilot": {"name": default, "filename": f"{default}.agent.md"},
    }
    for client in TARGETS:
        if client in fields:
            table = fields[client]
            if not isinstance(table, dict) or not table or table.keys() - settings[client].keys():
                raise InvalidProject(f"{client} — invalid_fields")
            settings[client].update(table)
    return settings


def _role(name: str, fields, rules: dict, names: set, paths: set, version: int) -> PortableRole:
    allowed = REQUIRED | {"mode", *TARGETS}
    if version == 3:
        allowed.update(("required_skills", "optional_skills"))
    if not isinstance(fields, dict) or fields.keys() - allowed:
        raise InvalidProject("invalid_fields")
    missing = REQUIRED - fields.keys()
    if missing:
        raise InvalidProject(f"{min(missing)} — missing_field")
    description = _text(fields["description"], "description")
    mission = _text(fields["mission"], "mission")
    result = _text(fields["result"], "result")
    references = _items(fields, "rules")
    if any(key not in rules for key in references):
        raise InvalidProject("rules — unknown_reference")
    mode = fields.get("mode", "collaborative")
    if mode not in ("mentor", "collaborative", "autonomous"):
        raise InvalidProject("mode — invalid_mode")
    tools = _items(fields, "tools")
    permissions = _items(fields, "permissions")
    if any(tool not in EFFECTS for tool in tools):
        raise InvalidProject("tools — unknown_tool")
    if set(permissions) != {EFFECTS[tool] for tool in tools}:
        raise InvalidProject("permissions — permission_mismatch")
    if mode == "mentor" and "write" in permissions:
        raise InvalidProject("mode — mentor_write")
    required, optional = (), ()
    if version == 3:
        required, optional = (
            tuple(skill_name(item) for item in _items(fields, key)) if key in fields else ()
            for key in ("required_skills", "optional_skills")
        )
        skills = required + optional
        if len(skills) > MAX_SKILLS:
            raise InvalidProject("skill_limit")
        if len({s.casefold() for s in skills}) != len(skills):
            raise InvalidProject("duplicate_reference")
        if skills and ("workspace.read" not in tools or "read" not in permissions):
            raise InvalidProject("skill_read_required")
    targets = validate_targets(_settings(name, fields), names, paths)
    if len(targets["copilot"].name) > 255:
        raise InvalidProject("copilot — invalid_name")
    limits = (
        f"Limite les outils à {', '.join(tools)} et les permissions à {', '.join(permissions)}."
        if tools else "Ce rôle ne demande aucun outil ni aucune permission. Travaille sans outil."
    )
    instructions = assemble(description, [
        mission,
        *(rules[key] for key in references),
        f"Mode {mode}. {limits} Respecte le mandat et les restrictions de la session. "
        "Ces demandes ne confèrent aucun droit.",
        "Si un outil demandé est indisponible, signale-le et arrête l’action concernée. "
        "Distingue les propositions des opérations réellement effectuées. "
        "Ne prétends jamais avoir fait un appel non réalisé.",
        result,
    ])
    if len(instructions.body) > MAX_BODY:
        raise InvalidProject("body_limit")
    return PortableRole(name, mode, tools, permissions, instructions, targets, version, required, optional)


def parse_portable(text: str) -> dict[str, PortableRole]:
    data = parse_toml(text)
    version = data.get("schema_version")
    if type(version) is not int or version not in (2, 3):
        raise InvalidProject("invalid_version")
    if data.keys() - {"schema_version", "rules", "roles"}:
        raise InvalidProject("invalid_fields")
    rules = data.get("rules", {})
    with _at("rules"):
        if not isinstance(rules, dict):
            raise InvalidProject("invalid_fields")
        _identifiers(rules)
        for key, value in rules.items():
            _text(value, key)
    roles = data.get("roles")
    with _at("roles"):
        if not isinstance(roles, dict) or not roles:
            raise InvalidProject("invalid_role")
        if len(roles) > MAX_ROLES:
            raise InvalidProject("role_limit")
        _identifiers(roles)
    profiles = {}
    names, paths = set(), set()
    for name in sorted(roles):
        with _at(f"roles.{name}"):
            profiles[name] = _role(name, roles[name], rules, names, paths, version)
    return profiles
