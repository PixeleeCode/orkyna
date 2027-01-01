"""Déclaration v1, validation des cibles et assemblage commun des instructions."""

from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
import stat

from .policy import Role, check_mandate
from .project import (
    InvalidProject, inside, load_config, load_role, parse_toml, probe_responses,
    project_paths, read_text, valid_name,
)


RESULT_FIELDS = ("key", "kind", "title", "source", "write_allowed")
TARGETS = ("codex", "copilot")


@dataclass(frozen=True)
class Target:
    name: str
    filename: str


@dataclass(frozen=True)
class Profile:
    description: str
    required_skills: tuple[str, ...]
    optional_skills: tuple[str, ...]
    before: tuple[str, ...]
    after: tuple[str, ...]
    result_fields: tuple[str, ...]
    targets: dict[str, Target]


@dataclass(frozen=True)
class Instructions:
    description: str
    body: str


@contextmanager
def _at(location: str):
    """Ne publier que des noms logiques validés et des motifs constants."""
    try:
        yield
    except InvalidProject as error:
        raise InvalidProject(f"{location} — {error}") from error


def _table(value, keys: set[str]) -> dict:
    if not isinstance(value, dict) or value.keys() != keys:
        raise InvalidProject("invalid_fields")
    return value


def _target(client: str, table) -> Target:
    keys = {"name"} if client == "codex" else {"name", "filename"}
    name = _table(table, keys)["name"]
    if not isinstance(name, str) or not name or not name[0].isalnum() or name != name.strip():
        raise InvalidProject("invalid_name")
    if client == "codex":
        if not valid_name(name) or name.casefold() in {"default", "explorer", "worker"}:
            raise InvalidProject("invalid_name")
        filename = f"{name}.toml"
    else:
        if not all(c.isalnum() or c in " _-" for c in name):
            raise InvalidProject("invalid_name")
        filename = table["filename"]
        if (not isinstance(filename, str) or not filename.endswith(".agent.md")
                or not valid_name(filename.removesuffix(".agent.md"))):
            raise InvalidProject("invalid_filename")
    if len(filename) > 255:
        raise InvalidProject("invalid_filename")
    return Target(name, filename)


def validate_targets(fields: dict, names: set, paths: set) -> dict[str, Target]:
    targets = {}
    for client in TARGETS:
        with _at(client):
            target = _target(client, fields[client])
            alias = (client, target.name.casefold())
            path = (client, target.filename.casefold())
            if alias in names or path in paths:
                raise InvalidProject("target_collision")
            names.add(alias)
            paths.add(path)
            targets[client] = target
    return targets


def _references(values, seen: set[str]) -> tuple[str, ...]:
    if not isinstance(values, list):
        raise InvalidProject("invalid_reference")
    for name in values:
        if not isinstance(name, str) or not valid_name(name) or len(name) > 252:
            raise InvalidProject("invalid_reference")
        if name.casefold() in seen:
            raise InvalidProject("duplicate_reference")
        seen.add(name.casefold())
    return tuple(values)


def parse_profiles(text: str, role_id: str) -> Profile:
    data = _table(parse_toml(text), {"schema_version", "roles"})
    if type(data["schema_version"]) is not int or data["schema_version"] != 1:
        raise InvalidProject("invalid_version")
    roles = data["roles"]
    if not isinstance(roles, dict) or not roles:
        raise InvalidProject("invalid_role")

    names, paths = set(), set()
    profiles = {}
    for key, fields in roles.items():
        _table(fields, {
            "description", "required_skills", "optional_skills", "before", "after",
            "result_fields", *TARGETS,
        })
        description = fields["description"]
        if not isinstance(description, str) or not description.strip():
            raise InvalidProject("invalid_description")
        if fields["result_fields"] != list(RESULT_FIELDS):
            raise InvalidProject("invalid_result_fields")
        targets = validate_targets(fields, names, paths)
        skills, rules = set(), set()
        profiles[key] = Profile(
            description,
            _references(fields["required_skills"], skills),
            _references(fields["optional_skills"], skills),
            _references(fields["before"], rules),
            _references(fields["after"], rules),
            tuple(fields["result_fields"]), targets,
        )
    if role_id != "triage" or profiles.keys() != {role_id}:
        raise InvalidProject("invalid_role")
    return profiles[role_id]


def compose(
    role: Role, profile: Profile, rules: dict[str, str], skills: dict[str, str],
) -> Instructions:
    parts = [
        *(rules[name] for name in profile.before),
        role.mission,
        *(rules[name] for name in profile.after),
        *(skills[name] for name in profile.required_skills),
        *(skills[name] for name in profile.optional_skills if name in skills),
    ]
    fields = ", ".join(f"`{name}`" for name in profile.result_fields)
    parts.append(
        "## Restitution\n\n"
        "Si le ticket est complet et sa clé conforme, rendre un objet JSON avec les seuls "
        f"champs {fields}. Conserver `write_allowed` à `false`."
    )
    return assemble(profile.description, parts)


def assemble(description: str, parts: list[str]) -> Instructions:
    blocks = [part.replace("\r\n", "\n").replace("\r", "\n").strip("\n") for part in parts]
    if len(set(blocks)) != len(blocks):
        raise InvalidProject("duplicate_fragment")
    return Instructions(description, "\n\n".join(blocks) + "\n")


def _fragments(
    root: Path, folder: str, required: tuple[str, ...], optional: tuple[str, ...],
    warnings: list[str],
) -> dict[str, str]:
    if not required and not optional:
        return {}
    fragments = {}
    with _at(f"catalog/{folder}"):
        directory = inside(root / "catalog" / folder, root, fixed=True)
        try:
            if not stat.S_ISDIR(directory.lstat().st_mode):
                raise InvalidProject("not_directory")
        except FileNotFoundError:
            # L'absence est traitée pour chaque référence selon son obligation.
            pass
    for name in required + optional:
        logical = f"catalog/{folder}/{name}.md"
        with _at(logical):
            path = inside(directory / f"{name}.md", directory, fixed=True)
            try:
                text = read_text(path, name)
            except InvalidProject as error:
                if name in optional and str(error) in {
                    "resource_missing", "resource_unavailable", "unreadable_text",
                }:
                    warnings.append(f"{logical} — facultatif, {error}")
                    continue
                raise
            if not text.strip():
                raise InvalidProject("empty_fragment")
            fragments[name] = text
    return fragments


def prepare(root: Path, project: str) -> tuple[Profile, Instructions, list[str]]:
    if not valid_name(project):
        raise InvalidProject("invalid_project")
    root = root.resolve(strict=True)
    resources = []
    with _at("orkyna.toml"):
        directory, config = load_config(root, project, resources)
        mission, responses = project_paths(root, directory, config, fixed_mission=True)
        probe_responses(responses, resources, reader=None)
    with _at("catalog/roles/triage.md"):
        role = load_role(config, mission, resources)
        if not role.mission.strip():
            raise InvalidProject("mission_empty")
    for operation in role.required:
        reason, _ = check_mandate(role, operation, config.policy)
        if reason:
            raise InvalidProject(f"orkyna.toml — {operation} — {reason}")

    with _at("profiles.toml"):
        path = inside(directory / "profiles.toml", directory, fixed=True)
        if path in responses.values():
            raise InvalidProject("ambiguous_reference")
        profile = parse_profiles(read_text(path, "profiles"), role.id)
    warnings = []
    rules = _fragments(root, "rules", profile.before + profile.after, (), warnings)
    skills = _fragments(root, "skills", profile.required_skills, profile.optional_skills, warnings)
    return profile, compose(role, profile, rules, skills), warnings
