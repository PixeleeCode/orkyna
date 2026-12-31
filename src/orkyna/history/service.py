"""Cas d'usage, sans connaissance du format local ni appel à Git."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from secrets import token_hex
from typing import Protocol

from ..core import utc
from .model import (
    Access, Change, Checkpoint, Confirmation, Difference, File, Grant, HistoryError,
    Omission, Outcome, Plan, Position, Request, Result, Snapshot, check, compare_files,
    propose, selection,
)

Guard = Callable[[], None]


class WorkTree(Protocol):
    identity: str

    def read(self, path: str, limit: int) -> File: ...

    def apply(self, change: Change, target: File, guard: Guard) -> None:
        """Préparer puis recontrôler le mandat et la cible juste avant l'effet."""
        ...


class HistoryStore(Protocol):
    """Les lectures ne créent rien. Les mutations s'effectuent sous exclusive."""

    tree_id: str

    def points(self, at: Position) -> tuple[Checkpoint, ...]: ...

    def get(self, request: Request) -> tuple[Checkpoint, Snapshot] | None:
        """Vérifier l'intégrité. None uniquement pour une absence certaine."""
        ...

    def exclusive(self, guard: Guard, *, create: bool) -> AbstractContextManager[Guard]:
        """Fournir un contrôle conjoint du mandat et de la possession du verrou."""
        ...

    def publish(self, snapshot: Snapshot, guard: Guard, ready: Guard) -> None:
        """Contrôler unicité et quota, préparer, relire, appeler ready puis publier."""
        ...

    def consume(self, identity: str, guard: Guard) -> None:
        """Réserver durablement une seule tentative de restauration par plan."""
        ...


@dataclass(frozen=True)
class History:
    tree: WorkTree
    store: HistoryStore
    authority: Callable[[Access], Grant | None]
    clock: Callable[[], datetime]

    def _authorize(self, access: Access) -> tuple[Grant, Guard]:
        if self.tree.identity != self.store.tree_id:
            raise HistoryError("wrong_tree")
        grant = check(access, self.authority(access), self.clock())

        def guard():
            current = check(access, self.authority(access), self.clock())
            if current != grant:
                raise PermissionError("mandate_changed")

        return grant, guard

    def list(self, at: Position) -> tuple[Checkpoint, ...]:
        self._authorize(Access("history.list", at))
        points = self.store.points(at)
        if any(point.request.at != at for point in points):
            raise HistoryError("wrong_scope")
        return points

    def _load(self, point: Checkpoint) -> Snapshot:
        found = self.store.get(point.request)
        if found is None:
            raise HistoryError("missing_checkpoint")
        actual, snapshot = found
        if actual != point or snapshot.request != point.request or snapshot.tree != self.tree.identity:
            raise HistoryError("wrong_checkpoint")
        snapshot.validate()
        return snapshot

    def _pair(self, after: Checkpoint) -> tuple[Snapshot, Snapshot]:
        if after.request.before is None:
            raise HistoryError("missing_after")
        return self._load(after.request.before), self._load(after)

    def verify(self, point: Checkpoint, paths: tuple[str, ...] | None = None) -> Result:
        req = point.request
        wanted = req.required if paths is None else paths
        self._authorize(Access("history.verify", req.at, wanted, point))
        if paths is not None:
            selection(paths)
        snapshot = self._load(point)
        if req.before is not None:
            compare_files(self._load(req.before), snapshot)
        if not set(wanted) <= dict(snapshot.files).keys():
            raise HistoryError("not_covered")
        return Result(True, True, snapshot.covered, snapshot.omissions, point)

    def compare(self, after: Checkpoint) -> tuple[Difference, ...]:
        req = after.request
        self._authorize(Access("history.compare", req.at, req.paths, after))
        return compare_files(*self._pair(after))

    def _observe(self, req: Request) -> tuple[tuple[tuple[str, File], ...], tuple[Omission, ...]]:
        files, omissions = [], []
        size = 0
        for path in req.paths:
            if path in req.excluded:
                omissions.append(Omission(path, "excluded"))
                continue
            try:
                file = self.tree.read(path, req.limits.file)
            except OSError:
                omissions.append(Omission(path, "unreadable"))
                continue
            if (file.data is None) != (path in req.absent):
                reason = "undeclared_absence" if file.data is None else "unexpected_presence"
                omissions.append(Omission(path, reason))
                continue
            size += len(file.data or b"")
            if size > req.limits.capture:
                raise HistoryError("capture_limit")
            files.append((path, file))
        return tuple(files), tuple(omissions)

    def capture(self, req: Request) -> Result:
        _, guard = self._authorize(Access("history.capture", req.at, req.paths, req))
        omissions = tuple(Omission(p, "excluded") for p in req.excluded)

        def failed(reason: str) -> Result:
            risk = "rollback_unverified" if req.before else "block_intervention"
            return Result(False, False, (), omissions, reason=reason, uncovered=req.required, risk=risk)

        try:
            start = self._load(req.before) if req.before else None
            files, omissions = self._observe(req)
            if any(item.path in req.required for item in omissions):
                raise HistoryError("required_unavailable")
            snapshot = Snapshot(req, self.tree.identity, utc(self.clock()), files, omissions)
            snapshot.validate()
            if start is not None:
                compare_files(start, snapshot)
            if snapshot.size > req.limits.total:
                raise HistoryError("total_limit")

            with self.store.exclusive(guard, create=True) as locked:
                def ready():
                    if req.before is not None and self._load(req.before) != start:
                        raise HistoryError("wrong_origin")
                    if self._observe(req) != (files, omissions):
                        raise HistoryError("source_changed")
                    locked()

                locked()
                found = self.store.get(req)
                if found is None:
                    try:
                        self.store.publish(snapshot, locked, ready)
                    except PermissionError:
                        raise
                    except OSError:
                        # Accusé perdu ou interruption avant publication ? Aucun rejeu.
                        found = self.store.get(req)
                        if found is None:
                            raise HistoryError("not_published")
                    else:
                        found = self.store.get(req)
                else:
                    ready()
                if found is None:
                    raise HistoryError("publication_unknown")
                point, stored = found
                if (stored.request != req or stored.files != files or stored.omissions != omissions
                        or stored.tree != self.tree.identity or point.request != req):
                    raise HistoryError("request_conflict")
                stored.validate()
                return Result(True, True, stored.covered, stored.omissions, point)
        except HistoryError as error:
            return failed(str(error))
        except PermissionError:
            raise
        except OSError:
            return failed("storage_unavailable")

    def _changes(self, start: Snapshot, end: Snapshot, paths: tuple[str, ...]) -> tuple[Change, ...]:
        selection(paths)
        compare_files(start, end)
        old, new = dict(start.files), dict(end.files)
        if not set(paths) <= old.keys() & new.keys():
            raise HistoryError("not_covered")
        for src, dst in end.request.renames:
            if (src in paths) != (dst in paths):
                raise HistoryError("partial_rename")
        changes = []
        for path in paths:
            observed = self.tree.read(path, end.request.limits.file)
            changes.append(propose(path, observed, old[path], new[path]))
        return tuple(changes)

    def preview(self, after: Checkpoint, paths: tuple[str, ...]) -> Plan:
        access = Access("history.preview", after.request.at, paths, after)
        grant, _ = self._authorize(access)
        changes = self._changes(*self._pair(after), paths)
        return Plan(token_hex(24), after, grant.mandate, changes)

    def _outcome(self, plan: Plan, reason: str | None = None) -> Outcome:
        applied, intact, uncertain = [], [], []
        for item in plan.changes:
            try:
                observed = self.tree.read(item.path, max(
                    plan.after.request.limits.file, item.target.size if item.target else 0,
                ))
            except (OSError, HistoryError):
                uncertain.append(item.path)
                continue
            if observed.state == item.target and item.effect not in ("keep", "conflict"):
                applied.append(item.path)
            elif observed.state == item.current and observed.stamp == item.stamp:
                intact.append(item.path)
            else:
                uncertain.append(item.path)
        if not reason and (uncertain or any(c.path in intact and c.effect != "keep" for c in plan.changes)):
            reason = "incomplete"
        return Outcome(tuple(applied), tuple(intact), tuple(uncertain), reason)

    def reconcile(self, plan: Plan) -> Outcome:
        self._authorize(Access("history.reconcile", plan.after.request.at, plan.paths,
                               plan.after, plan.identity))
        selection(plan.paths)
        start, end = self._pair(plan.after)
        old, new = dict(start.files), dict(end.files)
        for item in plan.changes:
            if (item.path not in old or item.path not in new
                    or item != propose(item.path, new[item.path], old[item.path], new[item.path])):
                raise HistoryError("invalid_plan")
        return self._outcome(plan)

    def restore(self, plan: Plan, confirmation: Confirmation | None) -> Outcome:
        access = Access("history.restore", plan.after.request.at, plan.paths, plan.after, plan.identity)
        grant, guard = self._authorize(access)
        if (not isinstance(confirmation, Confirmation) or confirmation.plan != plan
                or confirmation.paths != plan.paths or plan.mandate != grant.mandate):
            raise HistoryError("confirmation_required")
        if any(item.effect == "conflict" for item in plan.changes):
            raise HistoryError("conflict")
        with self.store.exclusive(guard, create=False) as locked:
            locked()
            start, end = self._pair(plan.after)
            if self._changes(start, end, plan.paths) != plan.changes:
                raise HistoryError("stale_plan")
            targets = dict(start.files)
            self.store.consume(plan.identity, locked)
            try:
                # Restaurer la source d'un renommage avant de retirer sa destination.
                for item in sorted(plan.changes, key=lambda change: change.effect == "delete"):
                    if item.effect != "keep":
                        self.tree.apply(item, targets[item.path], locked)
            except (OSError, HistoryError):
                return self._outcome(plan, "interrupted")
            return self._outcome(plan)
