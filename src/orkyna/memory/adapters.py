"""Adaptateurs de démonstration. Ni accès distant, ni persistance."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from threading import Lock

from ..core import Observation
from ..evidence import current_status
from .model import Entry, Scope, Status
from .store import Change, Conflict, Receipt, Version


@dataclass
class F03StatusSource:
    """Un lot de preuves déjà obtenu pour un sujet dans une portée connue."""

    scope: Scope
    observations: tuple[Observation, ...]

    def current(
        self, scope: Scope, subject: str, *, authorized_reader: str | None,
        now: datetime, max_age: timedelta,
    ) -> tuple[Status, ...]:
        if scope != self.scope or authorized_reader is None:
            return ()
        results = []
        for proof in self.observations:
            if not isinstance(proof, Observation):
                return ()
            value = current_status(
                proof, project=scope.project, key=subject, authorized_reader=authorized_reader,
                now=now, max_age=max_age,
            )
            if value is None or proof.observed_at is None:
                return ()
            results.append(Status(
                scope, subject, authorized_reader, value, proof.observed_at, proof.read_at,
            ))
        return tuple(results)


class InMemoryStore:
    """Le verrou protège aussi la relecture des reçus et les contrôles avant écriture."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._entries: dict[Scope, dict[str, Entry]] = {}
        self._receipts: dict[tuple[Scope, str], Receipt] = {}

    def entries(self, scope: Scope, state: str) -> tuple[Entry, ...]:
        with self._lock:
            items = self._entries.get(scope, {})
            return tuple(entry for entry in items.values() if entry.state == state)

    def get(self, scope: Scope, identity: str) -> Entry | None:
        with self._lock:
            return self._entries.get(scope, {}).get(identity)

    def lookup(self, scope: Scope, request_id: str) -> Receipt | None:
        with self._lock:
            return self._receipts.get((scope, request_id))

    def commit(self, change: Change, *, guard: Callable[[], None]) -> Version:
        item = change.knowledge
        key = (item.scope, change.request_id)
        with self._lock:
            receipt = self._receipts.get(key)
            if receipt is not None:
                return receipt.replay(change)
            current = self._entries.get(item.scope, {}).get(item.identity)
            actual = current.revision if current is not None else 0
            if actual != change.expected_revision:
                raise Conflict("revision_conflict")
            if current is not None:
                if current.state != "active" or current.knowledge.subject != item.subject:
                    raise Conflict("entry_conflict")
                if current.knowledge.observed_at > item.observed_at:
                    raise Conflict("older_observation")
            entry = Entry(item, actual + 1, "active")
            result = Version(item.identity, entry.revision)
            guard()
            self._entries.setdefault(item.scope, {})[item.identity] = entry
            self._receipts[key] = Receipt(change, result)
            return result

    def archive(
        self, scope: Scope, version: Version, *, guard: Callable[[Entry], None],
    ) -> Version:
        with self._lock:
            entry = self._entries.get(scope, {}).get(version.identity)
            if entry is None or entry.revision != version.revision:
                raise Conflict("revision_conflict")
            if entry.state != "active":
                raise Conflict("entry_conflict")
            guard(entry)
            archived = replace(entry, state="archived", revision=entry.revision + 1)
            self._entries[scope][version.identity] = archived
            return Version(version.identity, archived.revision)
