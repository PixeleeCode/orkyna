"""Cas d'usage Memory. Chaque appel est borné par sa propre décision."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol

from ..core import utc
from .model import Entry, Knowledge, Proposal, Retention, Scope, Status, identifier
from .store import (
    Change, Conflict, MemoryStore, Receipt, Reconciliation, StoreUnavailable, Version,
)


class StatusSource(Protocol):
    def current(
        self, scope: Scope, subject: str, *, authorized_reader: str | None,
        now: datetime, max_age: timedelta,
    ) -> tuple[Status, ...]:
        """Qualifier les preuves disponibles. Une absence de preuve ne vaut pas clôture."""
        ...


@dataclass(frozen=True)
class Permission:
    operation: str
    scope: Scope
    allowed: bool
    expires_at: datetime
    reader: str | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "expires_at", utc(self.expires_at))
        if self.reader is not None:
            identifier(self.reader)


@dataclass(frozen=True)
class ArchivePlan:
    scope: Scope
    version: Version
    reason: str
    proofs: tuple[Status, ...]
    archive_permission: Permission
    status_permission: Permission


@dataclass(frozen=True)
class Memory:
    store: MemoryStore
    source: StatusSource
    retention: Retention
    clock: Callable[[], datetime]
    authorize: Callable[[str, Scope], Permission | None]
    mode: Literal["mentor", "maintenance"] = "mentor"

    def _permit(self, operation: str, scope: Scope) -> Permission:
        if not isinstance(scope, Scope):
            raise ValueError("invalid_scope")
        local = ("memory.search", "memory.archives", "memory.propose")
        if self.mode != "maintenance" and not (self.mode == "mentor" and operation in local):
            raise PermissionError("mode_denied")
        decision = self.authorize(operation, scope)
        if not isinstance(decision, Permission):
            raise PermissionError("permission_unknown")
        if (decision.operation != operation or decision.scope != scope
                or decision.allowed is not True):
            raise PermissionError("permission_denied")
        if utc(self.clock()) >= decision.expires_at:
            raise PermissionError("permission_expired")
        return decision

    def search(
        self, scope: Scope, *, subject: str | None = None, query: str = "",
    ) -> tuple[Entry, ...]:
        self._permit("memory.search", scope)
        if subject is not None:
            identifier(subject)
        now = utc(self.clock())
        term = query.casefold()
        found = []
        for entry in self.store.entries(scope, "active"):
            item = entry.knowledge
            if item.scope != scope or (subject is not None and item.subject != subject):
                continue
            if self.retention.recall(entry, now) != "recalled":
                continue
            if term in item.title.casefold() or term in item.content.casefold():
                found.append(entry)
        # Le tri est stable, y compris si le magasin change son ordre d'énumération.
        found.sort(key=lambda e: e.knowledge.identity)
        found.sort(key=lambda e: e.knowledge.observed_at, reverse=True)
        return tuple(found)

    def archives(self, scope: Scope) -> tuple[Entry, ...]:
        self._permit("memory.archives", scope)
        return tuple(
            e for e in self.store.entries(scope, "archived")
            if e.knowledge.scope == scope and e.state == "archived"
        )

    def propose(self, scope: Scope, candidate: Knowledge | None) -> Proposal:
        self._permit("memory.propose", scope)
        if candidate is None:
            return Proposal(None, "no_candidate")
        if candidate.scope != scope:
            return Proposal(None, "scope_mismatch")
        reason = self.retention.admission(candidate, self.clock())
        return Proposal(candidate if reason == "accepted" else None, reason)

    def _lookup(self, scope: Scope, request_id: str) -> Receipt | None:
        identifier(request_id)
        try:
            receipt = self.store.lookup(scope, request_id)
        except OSError:
            raise StoreUnavailable("request_unknown") from None
        if receipt is None:
            return None
        if not isinstance(receipt, Receipt) or not isinstance(receipt.change, Change):
            raise StoreUnavailable("request_unknown")
        change = receipt.change
        if change.request_id != request_id or change.knowledge.scope != scope:
            raise StoreUnavailable("request_unknown")
        if receipt.result != Version(change.knowledge.identity, change.expected_revision + 1):
            raise StoreUnavailable("request_unknown")
        return receipt

    def reconcile(self, scope: Scope, request_id: str) -> Reconciliation:
        self._permit("memory.reconcile", scope)
        try:
            receipt = self._lookup(scope, request_id)
        except StoreUnavailable:
            return Reconciliation("unknown")
        if receipt is None:
            return Reconciliation("absent")
        return Reconciliation("applied", receipt.result)

    def consolidate(
        self, scope: Scope, proposal: Proposal, *, request_id: str, expected_revision: int,
    ) -> Version:
        permission = self._permit("memory.consolidate", scope)
        item = proposal.candidate
        if not proposal.accepted or item is None or item.scope != scope:
            raise ValueError("proposal_rejected")
        change = Change(request_id, item, expected_revision)
        # Même après une interruption, une absence doit être certaine avant tout nouvel essai.
        receipt = self._lookup(scope, request_id)
        if receipt is not None:
            return receipt.replay(change)

        def guard() -> None:
            if self._permit("memory.consolidate", scope) != permission:
                raise PermissionError("permission_changed")
            reason = self.retention.admission(item, self.clock())
            if reason != "accepted":
                raise ValueError(reason)

        return self.store.commit(change, guard=guard)

    def _assess(
        self, entry: Entry, status_permission: Permission,
    ) -> tuple[str, tuple[Status, ...]]:
        item = entry.knowledge
        if entry.state != "active" or item.subject is None:
            return "ineligible", ()
        reader = status_permission.reader
        if reader is None:
            return "status_unknown", ()
        now = utc(self.clock())
        try:
            proofs = self.source.current(
                item.scope, item.subject, authorized_reader=reader, now=now,
                max_age=self.retention.status_max_age,
            )
        except OSError:
            return "status_unavailable", ()
        if not proofs or any(
            not isinstance(p, Status) or p.scope != item.scope
            or p.subject != item.subject or p.reader != reader for p in proofs
        ):
            return "status_unknown", ()
        return self.retention.archive(entry, proofs, now), proofs

    def plan_archive(self, scope: Scope, identity: str) -> ArchivePlan:
        archive = self._permit("memory.archive", scope)
        status = self._permit("memory.status", scope)
        identifier(identity)
        entry = self.store.get(scope, identity)
        if entry is None or entry.knowledge.scope != scope or entry.knowledge.identity != identity:
            raise Conflict("entry_unavailable")
        reason, proofs = self._assess(entry, status)
        version = Version(identity, entry.revision)
        return ArchivePlan(scope, version, reason, proofs, archive, status)

    def apply_archive(self, plan: ArchivePlan) -> Version:
        def check_permissions() -> None:
            if (self._permit("memory.archive", plan.scope) != plan.archive_permission
                    or self._permit("memory.status", plan.scope) != plan.status_permission):
                raise PermissionError("permission_changed")

        check_permissions()
        if plan.reason != "eligible":
            raise Conflict(plan.reason)

        def guard(entry: Entry) -> None:
            check_permissions()
            if (entry.knowledge.scope != plan.scope
                    or Version(entry.knowledge.identity, entry.revision) != plan.version):
                raise Conflict("entry_conflict")
            reason, proofs = self._assess(entry, plan.status_permission)
            if reason != "eligible":
                raise Conflict(reason)
            if proofs != plan.proofs:
                raise Conflict("proof_changed")
            check_permissions()

        return self.store.archive(plan.scope, plan.version, guard=guard)
