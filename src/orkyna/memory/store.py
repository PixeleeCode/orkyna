"""Contrat d'écriture conditionnelle et de relecture d'une consolidation."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

from .model import Entry, Knowledge, Scope, identifier


class Conflict(ValueError):
    """La demande ne correspond plus à la demande ou à la révision enregistrée."""


class StoreUnavailable(RuntimeError):
    """Le stockage ne peut pas garantir le résultat de l'opération."""


@dataclass(frozen=True)
class Change:
    request_id: str
    knowledge: Knowledge
    expected_revision: int

    def __post_init__(self) -> None:
        identifier(self.request_id)
        if type(self.expected_revision) is not int or self.expected_revision < 0:
            raise ValueError("invalid_revision")


@dataclass(frozen=True)
class Version:
    identity: str
    revision: int

    def __post_init__(self) -> None:
        identifier(self.identity)
        if type(self.revision) is not int or self.revision < 1:
            raise ValueError("invalid_revision")


@dataclass(frozen=True)
class Receipt:
    change: Change
    result: Version

    def replay(self, change: Change) -> Version:
        if self.change != change:
            raise Conflict("request_conflict")
        return self.result


@dataclass(frozen=True)
class Reconciliation:
    state: Literal["applied", "absent", "unknown"]
    result: Version | None = None


class MemoryStore(Protocol):
    """Une seule autorité pour les entrées et les reçus, même après reprise."""

    def entries(self, scope: Scope, state: str) -> tuple[Entry, ...]:
        """Instantané restreint à la portée exacte et à l'état demandé."""
        ...

    def get(self, scope: Scope, identity: str) -> Entry | None:
        ...

    def lookup(self, scope: Scope, request_id: str) -> Receipt | None:
        """None garantit l'absence. Lever StoreUnavailable en cas de doute."""
        ...

    def commit(self, change: Change, *, guard: Callable[[], None]) -> Version:
        """Comparer demande et version, vérifier guard puis publier entrée et reçu atomiquement."""
        ...

    def archive(
        self, scope: Scope, version: Version, *, guard: Callable[[Entry], None],
    ) -> Version:
        """Vérifier la révision et guard sur la même entrée avant de changer son état."""
        ...
