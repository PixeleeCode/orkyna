"""Lecteurs de réponses locales figées, indépendantes de la clé demandée."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
import json
import math
from pathlib import Path
import re
from typing import ClassVar

from .core import Issue, LocalSource, Observation, ReadError, require_text


_DIRECT = ("key", "type", "type_id", "summary")
_ENVELOPE = ("ref", "category", "category_id", "title")
_TIMESTAMP = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?"
    r"(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
    re.ASCII,
)


def _unique_fields(pairs: list[tuple[str, object]]) -> dict:
    record = dict(pairs)
    if len(record) != len(pairs):
        raise ValueError("Champ JSON en double.")
    return record


def _object(value: object) -> dict:
    if not isinstance(value, dict):
        raise ValueError("Un objet JSON est attendu.")
    return value


def _finite(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Nombre JSON non fini.")
    return number


def _decode(text: str) -> dict:
    try:
        payload = json.loads(
            text,
            object_pairs_hook=_unique_fields,
            parse_constant=_finite,
            parse_float=_finite,
        )
    except RecursionError as error:
        raise ValueError("Réponse JSON trop imbriquée.") from error
    return _object(payload)


def _success(record: dict) -> None:
    if "error" in record or record.get("ok") is False:
        raise ReadError("application_error")
    if record.get("ok", True) is not True:
        raise ReadError("invalid_success")


def _exclude(record: dict, *fields: str) -> None:
    if not record.keys().isdisjoint(fields):
        raise ReadError("ambiguous_ticket")


def _text(record: dict, name: str) -> str | None:
    if name not in record:
        return None
    require_text(record[name], name)
    return record[name]


def _resolve(
    label: str | None, identifier: str | None, catalog: Mapping[str, str],
) -> tuple[str | None, str]:
    if identifier is None:
        return (label, "label") if label is not None else (None, "missing")
    if identifier not in catalog:
        return None, "unknown_id"
    kind = catalog[identifier]
    require_text(kind, "type du catalogue")
    if label is not None and label != kind:
        raise ReadError("type_conflict")
    return kind, "catalog_and_label" if label is not None else "catalog"


def _observed_at(ticket: dict) -> datetime | None:
    if "observed_at" not in ticket:
        return None
    value = ticket["observed_at"]
    # fromisoformat seul tolère un séparateur arbitraire et normalise +00:60.
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        raise ReadError("invalid_date")
    try:
        return datetime.fromisoformat(value)
    except ValueError as error:
        raise ReadError("invalid_date") from error


@dataclass(frozen=True)
class _LocalReader:
    path: Path
    project: str | None = None
    catalog: Mapping[str, str] = field(default_factory=dict)
    clock: Callable[[], datetime] = lambda: datetime.now(UTC)

    name: ClassVar[str]
    fields: ClassVar[tuple[str, str, str, str]]

    @property
    def _project_name(self) -> str:
        return self.project if self.project is not None else self.path.parent.name or "."

    def local_source(self) -> LocalSource:
        return LocalSource(self._project_name, self.name, self.path)

    def read(self, key: str) -> Issue:
        return self.observe(key).as_issue()

    def observe(self, key: str) -> Observation:
        text = self.path.read_text(encoding="utf-8")
        # Seul l'accès au fichier établit l'origine, jamais le texte fourni.
        return replace(self.normalize(text, self.clock()), source_path=self.path)

    def normalize(self, text: str, read_at: datetime) -> Observation:
        payload = _decode(text)
        _success(payload)
        ticket = self._ticket(payload)
        identity, label, identifier, title = self.fields
        key = _text(ticket, identity)
        if key is None:
            raise ReadError("missing_key")
        kind, resolution = _resolve(_text(ticket, label), _text(ticket, identifier), self.catalog)
        return Observation(
            project=self._project_name, key=key, reader=self.name, source_kind="local_file",
            read_at=read_at, observed_at=_observed_at(ticket),
            kind=kind, resolution=resolution, title=_text(ticket, title),
        )

    def _ticket(self, payload: dict) -> dict:
        raise NotImplementedError


class DirectReader(_LocalReader):
    name = "direct"
    fields = _DIRECT

    def _ticket(self, payload: dict) -> dict:
        if "version" in payload:
            raise ReadError("invalid_response_version")
        _exclude(payload, "data", *_ENVELOPE)
        return payload


class EnvelopeReader(_LocalReader):
    name = "envelope"
    fields = _ENVELOPE

    def _ticket(self, payload: dict) -> dict:
        versioned = "version" in payload
        if versioned:
            if type(payload["version"]) is not int or payload["version"] != 2:
                raise ReadError("invalid_response_version")
            if "ok" not in payload:
                raise ReadError("invalid_success")
        _exclude(payload, *_DIRECT, *_ENVELOPE)
        data = payload.get("data")
        if not isinstance(data, list) or len(data) != 1:
            raise ReadError("ambiguous_ticket")
        ticket = _object(data[0])
        _success(ticket)
        _exclude(ticket, "data", "version", *_DIRECT)
        if versioned and "category" in ticket and "category_id" not in ticket:
            raise ReadError("invalid_type")
        if not versioned and "category_id" in ticket:
            raise ReadError("invalid_response_version")
        return ticket
