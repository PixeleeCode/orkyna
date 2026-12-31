"""Identités et décisions de conservation, sans accès au stockage."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import re
from typing import Literal

from ..core import require_text, utc


def identifier(value: str) -> None:
    """Les identités logiques ne contiennent aucun chemin local."""
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", value):
        raise ValueError("invalid_identifier")


@dataclass(frozen=True)
class Scope:
    project: str
    repository: str
    worktree: str | None
    level: Literal["worktree", "repository"] = "worktree"

    def __post_init__(self) -> None:
        identifier(self.project)
        identifier(self.repository)
        if self.level == "worktree" and self.worktree is not None:
            identifier(self.worktree)
        elif self.level != "repository" or self.worktree is not None:
            raise ValueError("invalid_scope")


@dataclass(frozen=True)
class Knowledge:
    scope: Scope
    identity: str
    subject: str | None
    title: str
    content: str
    provenance: str
    observed_at: datetime
    max_age: timedelta

    def __post_init__(self) -> None:
        if not isinstance(self.scope, Scope):
            raise ValueError("invalid_scope")
        identifier(self.identity)
        identifier(self.provenance)
        if self.subject is not None:
            identifier(self.subject)
        require_text(self.title, "title")
        require_text(self.content, "content")
        object.__setattr__(self, "observed_at", utc(self.observed_at))
        if not isinstance(self.max_age, timedelta) or self.max_age <= timedelta(0):
            raise ValueError("invalid_duration")


@dataclass(frozen=True)
class Entry:
    knowledge: Knowledge
    revision: int
    state: Literal["active", "archived"]

    def __post_init__(self) -> None:
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("invalid_revision")


@dataclass(frozen=True)
class Proposal:
    candidate: Knowledge | None
    reason: str

    @property
    def accepted(self) -> bool:
        return self.candidate is not None and self.reason == "accepted"


@dataclass(frozen=True)
class Status:
    """Preuve déjà qualifiée par la source pour le périmètre et le lecteur demandés."""

    scope: Scope
    subject: str
    reader: str
    value: str
    observed_at: datetime
    read_at: datetime

    def __post_init__(self) -> None:
        require_text(self.value, "status")
        object.__setattr__(self, "observed_at", utc(self.observed_at))
        object.__setattr__(self, "read_at", utc(self.read_at))


@dataclass(frozen=True)
class Retention:
    """Les origines recevables et le sens des statuts appartiennent à l'appelant."""

    sources: frozenset[tuple[Scope, str]]
    terminal: Callable[[str], bool | None]
    status_max_age: timedelta
    archive_after: timedelta

    def __post_init__(self) -> None:
        if self.status_max_age <= timedelta(0) or self.archive_after < timedelta(0):
            raise ValueError("invalid_duration")

    def admission(self, item: Knowledge, now: datetime) -> str:
        if (item.scope, item.provenance) not in self.sources:
            return "unverified_source"
        age = utc(now) - item.observed_at
        if age < timedelta(0):
            return "future"
        if age >= item.max_age:
            return "expired"
        return "accepted"

    def recall(self, entry: Entry, now: datetime) -> str:
        if entry.state != "active":
            return "inactive"
        reason = self.admission(entry.knowledge, now)
        return "recalled" if reason == "accepted" else reason

    def archive(self, entry: Entry, proofs: tuple[Status, ...], now: datetime) -> str:
        item = entry.knowledge
        if entry.state != "active" or item.subject is None:
            return "ineligible"
        if (item.scope, item.provenance) not in self.sources or item.observed_at > utc(now):
            return "unverified_source"
        if not proofs or any(p.scope != item.scope or p.subject != item.subject for p in proofs):
            return "status_unknown"
        if len({p.value for p in proofs}) != 1:
            return "status_conflict"
        terminal = self.terminal(proofs[0].value)
        if terminal is not True:
            return "open" if terminal is False else "status_unknown"
        if utc(now) - max(p.observed_at for p in proofs) < self.archive_after:
            return "too_early"
        return "eligible"
