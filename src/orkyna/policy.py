"""Contrats v1 et décision de lecture, sans accès au système de fichiers."""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


SCHEMA_VERSION = 1
READ = "issue.read"
WRITE = "issue.write"


@dataclass(frozen=True)
class Role:
    id: str
    mission: str
    required: tuple[str, ...] = (READ,)
    optional: tuple[str, ...] = ()


@dataclass(frozen=True)
class Context:
    root: Path
    project: str
    reader: str
    client: str = "local-cli"
    mode: str = "mentor"
    mandate: str = "triage"


@dataclass(frozen=True)
class Resource:
    name: str
    required: bool
    present: bool | None
    problem: str | None = None


@dataclass(frozen=True)
class Capability:
    operation: str
    adapter: str
    resources: tuple[Resource, ...]
    effects: tuple[str, ...] = ("read",)

    @property
    def available(self) -> bool:
        return any(r.name == self.adapter and r.required for r in self.resources) and all(
            r.present is True and not r.problem for r in self.resources if r.required
        )


@dataclass(frozen=True)
class Decision:
    context: Context
    operation: str
    reason: str
    checks: tuple[str, ...]
    limits: tuple[str, ...] = ("local_only", "read_only")

    @property
    def allowed(self) -> bool:
        return self.reason == "allowed"


@dataclass(frozen=True)
class Rule:
    allow: bool
    enforced: bool = False


CENTRAL = {READ: Rule(True), WRITE: Rule(False, enforced=True)}


def decide(
    context: Context,
    role: Role,
    capability: Capability,
    local: Mapping[str, bool],
    central: Mapping[str, Rule] = CENTRAL,
) -> Decision:
    """Une permission centrale est nécessaire. Chaque autre origine peut refuser."""
    operation = capability.operation
    checks = ["policy"]
    for name, allow in local.items():
        inherited = central.get(name)
        if allow and (inherited is None or not inherited.allow):
            reason = "enforced_override" if inherited and inherited.enforced else "local_grant"
            return Decision(context, operation, reason, tuple(checks))

    rule = central.get(operation)
    permissions = (
        ("client", context.client == "local-cli"),
        ("central", rule.allow if rule else None),
        ("project", local.get(operation, True)),
        ("role", role.id == "triage" and operation in role.required + role.optional),
        ("mode", context.mode == "mentor" and capability.effects == ("read",)),
        ("mandate", context.mandate == "triage" and operation == READ),
        ("adapter", capability.adapter == context.reader),
    )
    for origin, permission in permissions:
        checks.append(origin)
        if permission is not True:
            reason = "permission_unknown" if permission is None else f"{origin}_denied"
            return Decision(context, operation, reason, tuple(checks))

    checks.append("resources")
    if not capability.available:
        reason = next(
            (r.problem for r in capability.resources if r.required and r.problem),
            "resource_unavailable",
        )
    elif not role.mission.strip():
        reason = "mission_empty"
    else:
        reason = "allowed"
    return Decision(context, operation, reason, tuple(checks))
