"""Informations et capacité attendues d'une source de tickets."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol


def require_text(value: object, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Champ absent, vide ou non textuel ({field}).")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ValueError(f"Texte Unicode invalide ({field}).") from error


@dataclass(frozen=True)
class Issue:
    key: str
    kind: str
    title: str
    source: str

    def __post_init__(self) -> None:
        require_text(self.key, "clé")
        require_text(self.kind, "type")
        require_text(self.title, "titre")
        require_text(self.source, "source")


class IssueReader(Protocol):
    def read(self, key: str) -> Issue:
        """Lire un seul ticket en conservant la clé réellement reçue."""
        ...


class ReadError(ValueError):
    """Un motif de refus de lecture, sans donnée de la réponse."""


class IncompleteIssue(ReadError):
    """Conserver la clé reçue pour le contrôle du cas d'usage, hors du diagnostic."""

    def __init__(self, key: str) -> None:
        super().__init__("incomplete_issue")
        self.key = key


def utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ReadError("invalid_date")
    try:
        return value.astimezone(UTC)
    except OverflowError as error:
        raise ReadError("invalid_date") from error


@dataclass(frozen=True)
class Observation:
    """Un ticket identifié. Seule cette représentation accepte des lacunes."""

    project: str
    key: str
    reader: str
    source_kind: str
    read_at: datetime
    kind: str | None
    resolution: str
    title: str | None
    observed_at: datetime | None = None
    operation: str = "issue.read"
    status: str | None = None
    source_path: Path | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        for field in ("project", "key", "reader", "source_kind", "operation"):
            require_text(getattr(self, field), field)
        for field in ("kind", "title", "status"):
            value = getattr(self, field)
            if value is not None:
                require_text(value, field)
        allowed = ("missing", "unknown_id") if self.kind is None else (
            "label", "catalog", "catalog_and_label",
        )
        if self.resolution not in allowed:
            raise ReadError("invalid_type")
        object.__setattr__(self, "read_at", utc(self.read_at))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", utc(self.observed_at))

    @property
    def missing_fields(self) -> tuple[str, ...]:
        return tuple(name for name in ("kind", "title") if getattr(self, name) is None)

    @property
    def kind_confirmed(self) -> bool:
        return self.resolution in ("catalog", "catalog_and_label")

    def as_issue(self) -> Issue:
        if self.operation != "issue.read" or self.source_kind != "local_file":
            raise ReadError("invalid_provenance")
        if self.kind is None or self.title is None:
            raise IncompleteIssue(self.key)
        return Issue(self.key, self.kind, self.title, self.reader)


@dataclass(frozen=True)
class LocalSource:
    """Cible d'un lecteur local, connue avant l'accès au ticket."""

    project: str
    reader: str
    path: Path = field(repr=False)


class IssueObserver(Protocol):
    def local_source(self) -> LocalSource:
        """Décrire la cible configurée sans accéder au système de fichiers."""
        ...

    def observe(self, key: str) -> Observation:
        """Conserver aussi les informations absentes et la provenance."""
        ...
