"""Informations et capacité attendues d'une source de tickets."""

from dataclasses import dataclass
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
