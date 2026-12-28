"""Vérification commune à doctor et triage depuis la racine courante."""

from dataclasses import dataclass, replace
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import tomllib

from .adapters import DirectReader, EnvelopeReader
from .policy import (
    READ, SCHEMA_VERSION, WRITE, Capability, Context, Decision, Resource, Role, decide,
)


READERS = {"direct": DirectReader, "envelope": EnvelopeReader}


class InvalidProject(ValueError):
    """Seul un code constant peut sortir de la phase de chargement."""


@dataclass(frozen=True)
class Config:
    role: str
    readers: dict[str, str]
    policy: dict[str, bool]


@dataclass(frozen=True)
class Inspection:
    decision: Decision
    discovered: bool | None
    resources: tuple[Resource, ...]
    response: Path | None = None


def valid_name(value: str) -> bool:
    return bool(re.fullmatch(r"[a-zA-Z0-9_-]+", value)) and not PureWindowsPath(value).is_reserved()


def parse_config(text: str) -> Config:
    try:
        data = tomllib.loads(text)
    except (ValueError, RecursionError) as error:
        raise InvalidProject("invalid_toml") from error

    fields = {"role", "readers"}
    if "schema_version" in data:
        version = data["schema_version"]
        # Le type exact exclut les booléens, notamment True == 1.
        if type(version) is not int or version != SCHEMA_VERSION:
            raise InvalidProject("invalid_version")
        fields.update(("schema_version", "policy"))
    if data.keys() - fields:
        raise InvalidProject("unknown_field")
    if data.get("role") != "triage":
        raise InvalidProject("invalid_role")

    readers = data.get("readers")
    if not isinstance(readers, dict) or not readers:
        raise InvalidProject("invalid_readers")
    names = set()
    for adapter, filename in readers.items():
        if adapter not in READERS:
            raise InvalidProject("unknown_adapter")
        if not isinstance(filename, str) or not filename.endswith(".json"):
            raise InvalidProject("invalid_filename")
        if not valid_name(filename.removesuffix(".json")):
            raise InvalidProject("invalid_filename")
        if filename.casefold() in names:
            raise InvalidProject("ambiguous_response")
        names.add(filename.casefold())

    policy = data.get("policy", {})
    if not isinstance(policy, dict) or policy.keys() - {READ, WRITE}:
        raise InvalidProject("invalid_policy")
    if any(type(allow) is not bool for allow in policy.values()):
        raise InvalidProject("invalid_policy")
    return Config(data["role"], readers, policy)


def _inside(path: Path, parent: Path, *, fixed: bool = False) -> Path:
    try:
        resolved = path.resolve()
    except (OSError, RuntimeError) as error:
        raise InvalidProject("unverified_path") from error
    if not resolved.is_relative_to(parent) or resolved == parent or (fixed and resolved != path):
        raise InvalidProject("outside_scope")
    return resolved


def _probe(path: Path, name: str, required: bool) -> Resource:
    try:
        info = path.stat()
    except FileNotFoundError:
        return Resource(name, required, False, "resource_missing")
    except OSError:
        return Resource(name, required, None, "resource_unavailable")
    if not stat.S_ISREG(info.st_mode):
        return Resource(name, required, True, "not_regular")
    if not os.access(path, os.R_OK):
        return Resource(name, required, True, "resource_unavailable")
    # Un fichier lu avant autorisation ne doit pas être un lien physique vers un ticket.
    if name in {"config", "mission"} and info.st_nlink > 1:
        return Resource(name, required, True, "ambiguous_reference")
    return Resource(name, required, True)


def _text(path: Path, name: str, resources: list[Resource]) -> str:
    resource = _probe(path, name, True)
    resources.append(resource)
    if resource.problem:
        raise InvalidProject(resource.problem)
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise InvalidProject("unreadable_text") from error


def inspect_project(context: Context) -> Inspection:
    resources = []
    discovered = None
    checks = ["identifiers"]
    try:
        if not valid_name(context.project):
            raise InvalidProject("invalid_project")
        if context.reader not in READERS:
            discovered = False
            raise InvalidProject("unknown_adapter")

        checks.append("configuration")
        root = context.root.resolve(strict=True)
        examples = _inside(root / "examples", root, fixed=True)
        directory = _inside(examples / context.project, examples)
        config_path = _inside(directory / "orkyna.toml", directory, fixed=True)
        config = parse_config(_text(config_path, "config", resources))
        discovered = context.reader in config.readers
        if not discovered:
            raise InvalidProject("reader_undeclared")

        checks.append("paths")
        roles = _inside(root / "catalog" / "roles", root, fixed=True)
        mission = _inside(roles / f"{config.role}.md", roles)
        paths = {
            name: _inside(directory / filename, directory)
            for name, filename in config.readers.items()
        }
        if len(set(paths.values())) != len(paths) or config_path in paths.values():
            raise InvalidProject("ambiguous_reference")
        checks.append("mission")
        role = Role(config.role, _text(mission, "mission", resources))

        # Seules les métadonnées des réponses sont consultées avant autorisation.
        checks.append("responses")
        seen = []
        for name, path in paths.items():
            resource = _probe(path, name, name == context.reader)
            resources.append(resource)
            if not resource.problem:
                if any(path.samefile(other) for other in seen):
                    raise InvalidProject("ambiguous_response")
                seen.append(path)
    except InvalidProject as error:
        decision = Decision(context, READ, str(error), tuple(checks))
        return Inspection(decision, discovered, tuple(resources))
    except (OSError, RuntimeError):
        decision = Decision(context, READ, "resource_unavailable", tuple(checks))
        return Inspection(decision, discovered, tuple(resources))

    capability = Capability(READ, context.reader, tuple(resources))
    decision = decide(context, role, capability, config.policy)
    decision = replace(decision, checks=tuple(checks) + decision.checks)
    response = paths[context.reader] if decision.allowed else None
    return Inspection(decision, discovered, capability.resources, response)
