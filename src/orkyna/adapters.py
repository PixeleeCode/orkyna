"""Lecteurs de réponses locales figées, indépendantes de la clé demandée."""

import json
from dataclasses import dataclass
from pathlib import Path

from .core import Issue


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("Champ JSON en double.")
    return record


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Un objet JSON est attendu.")
    return value


def _invalid_constant(value: str) -> None:
    # Le décodeur standard accepte par défaut NaN et les infinis.
    raise ValueError(f"Constante JSON invalide ({value}).")


def _load(path: Path) -> dict:
    try:
        payload = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_fields,
            parse_constant=_invalid_constant,
        )
    except RecursionError as error:
        raise ValueError("Réponse JSON trop imbriquée.") from error
    return _object(payload)


@dataclass(frozen=True)
class DirectReader:
    path: Path

    def read(self, key: str) -> Issue:
        ticket = _load(self.path)
        return Issue(
            key=ticket.get("key"),
            kind=ticket.get("type"),
            title=ticket.get("summary"),
            source="direct",
        )


@dataclass(frozen=True)
class EnvelopeReader:
    path: Path

    def read(self, key: str) -> Issue:
        data = _load(self.path).get("data")
        if not isinstance(data, list) or len(data) != 1:
            raise ValueError("L’enveloppe doit contenir exactement un ticket.")
        ticket = _object(data[0])
        return Issue(
            key=ticket.get("ref"),
            kind=ticket.get("category"),
            title=ticket.get("title"),
            source="envelope",
        )
