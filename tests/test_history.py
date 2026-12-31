"""Recette synthétique F05. Aucune racine du développeur n'est acceptée."""

from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import os
from pathlib import Path
import stat
import sys
import unittest
from unittest.mock import Mock, patch

import offline
from orkyna.adapters import DirectReader
from orkyna.evidence import inspect_issue, missing_for_write
from orkyna.history import (
    Access, Confirmation, Difference, Grant, History, HistoryError, Limits, Omission,
    Outcome, Position, Request,
)
from orkyna.history.local import LocalStore, sandbox
from orkyna.policy import Context, Decision


NOW = datetime(2026, 12, 31, 10, tzinfo=UTC)
AT = Position("repo-1", "tree-1", "demo", "start")
TEXT, BINARY = "src/item.txt", "assets/item.bin"
CACHE = "cache/context.json"
PATHS = (TEXT, BINARY)
INITIAL = {
    TEXT: b"human edit\n", BINARY: bytes([0, 255, 13, 10]),
    "notes.txt": b"untouched\n", CACHE: b"{}",
}
FINAL = {TEXT: b"agent edit\n", BINARY: bytes([0, 254, 13, 10])}
REQUEST = Request("initial", AT, PATHS, Limits(128, 256, 1024), (CACHE,), (CACHE,))
OPERATIONS = {
    "history.list", "history.capture", "history.verify", "history.compare",
    "history.preview", "history.restore", "history.reconcile",
}


class Authority:
    at = AT
    mode = "sandbox"
    expires = NOW + timedelta(hours=1)
    mandate = "recipe-1"

    def __init__(self):
        self.allowed = OPERATIONS.copy()
        self.protected = set()
        self.calls = []

    def __call__(self, access):
        self.calls.append(access)
        allowed = (access.operation in self.allowed and access.at == self.at
                   and self.at.branch not in self.protected)
        return Grant(access, allowed, self.mandate, self.expires, self.mode)


# Contrairement à ContextVar, cette borne couvre aussi les deux fils concurrents.
_active = None


def audit(event, args):
    if _active is None:
        return
    if _active.read_only or event in ("os.system", "subprocess.Popen"):
        offline.check_read_only(event, args)
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        paths = args[:1]
    elif event in ("os.mkdir", "os.remove", "os.rmdir", "os.chmod", "os.truncate", "os.utime"):
        if event == "os.chmod" and isinstance(args[0], int):
            return  # fchmod du fichier temporaire ouvert sous contrôle.
        paths = args[:1]
    elif event in ("os.rename", "os.link", "os.symlink"):
        paths = args[:2]
    else:
        return
    for path in paths:
        if not isinstance(path, str) or not Path(path).resolve().is_relative_to(_active.base):
            raise AssertionError("Écriture hors de la copie jetable")
    _active.writes.append((event, *paths))


sys.addaudithook(audit)


class HistoryCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        global _active
        self.tree = self.enterContext(sandbox())
        self.root = self.tree.root
        self.base = self.root.parent.resolve()
        self.assertIn(" ", self.base.name)
        self.writes = []
        self.read_only = False
        _active = self
        self.addCleanup(self.stop_audit)
        for path, data in INITIAL.items():
            dest = self.root / path
            dest.parent.mkdir(exist_ok=True)
            dest.write_bytes(data)
        self.location = self.base / "local store"
        self.store = LocalStore(self.tree, self.location)
        self.authority = Authority()
        self.history = History(self.tree, self.store, self.authority, lambda: NOW)
        self.writes.clear()

    @staticmethod
    def stop_audit():
        global _active
        _active = None

    @contextmanager
    def readonly(self):
        self.read_only = True
        try:
            yield
        finally:
            self.read_only = False

    def capture(self, req=REQUEST):
        result = self.history.capture(req)
        self.assertTrue(result.success, result)
        self.assertTrue(result.complete)
        self.assertEqual(result.covered, req.required)
        return result.checkpoint

    def finish(self, before, **changes):
        self.authority.at = replace(AT, revision="end")
        return self.capture(replace(before.request, identity="final", at=self.authority.at,
                                    before=before, **changes))

    def pair(self):
        first = self.capture()
        for path, data in FINAL.items():
            (self.root / path).write_bytes(data)
        return self.finish(first)

    def plan(self, paths=PATHS):
        return self.history.preview(self.pair(), paths)

    def confirm(self, plan):
        return self.history.restore(plan, Confirmation(plan, plan.paths))

    def assert_files(self, expected):
        for path, data in expected.items():
            self.assertEqual((self.root / path).read_bytes(), data, path)


class CaptureTests(HistoryCase):
    def test_exact_bytes_exclusions_references_and_read_only_comparison(self):
        after = self.pair()
        before = after.request.before
        self.assertEqual(before.request.at, AT)
        self.assertEqual(after.request.at.revision, "end")
        self.assert_files(INITIAL | FINAL)
        _, snapshot = self.store.get(before.request)
        self.assertEqual({p: f.data for p, f in snapshot.files}, {p: INITIAL[p] for p in PATHS})
        self.assertEqual(snapshot.created, NOW)
        self.assertEqual(snapshot.omissions, (Omission(CACHE, "excluded"),))
        self.assertNotIn("notes.txt", repr(snapshot))
        self.authority.mode = "mentor"
        with self.readonly():
            self.assertEqual(self.history.list(after.request.at), (after,))
            self.assertEqual(self.history.verify(after).covered, PATHS)
            self.assertEqual(self.history.compare(after), (
                Difference(TEXT, "modified"), Difference(BINARY, "modified"), Difference(CACHE, "omitted"),
            ))
            with self.assertRaisesRegex(HistoryError, "not_covered"):
                self.history.verify(after, (TEXT, CACHE))
            with self.assertRaisesRegex(HistoryError, "not_covered"):
                self.history.preview(after, ("notes.txt",))
            self.authority.at = AT
            with self.assertRaisesRegex(HistoryError, "missing_after"):
                self.history.preview(before, PATHS)

    def test_mentor_absent_store_and_explicit_authority_per_effect(self):
        self.authority.mode = "mentor"
        with self.readonly():
            self.assertEqual(self.history.list(AT), ())
            with self.assertRaises(PermissionError):
                self.history.capture(REQUEST)
            self.authority.mode = "sandbox"
            self.authority.allowed = {"history.compare"}
            with self.assertRaises(PermissionError):
                self.history.capture(REQUEST)
            self.assertFalse(self.location.exists())

    def test_complete_read_with_confirmed_kind_and_no_gaps_grants_nothing(self):
        ticket = self.root / "ticket.json"
        ticket.write_bytes(b'{"key":"DEMO-42","type_id":"T1","summary":"Demo"}')
        decision = Decision(Context(self.root, "sample", "direct"), "issue.read", "allowed",
                            (), relative_response=Path(ticket.name))
        proof = inspect_issue(decision, "DEMO-42",
                              DirectReader(ticket, "sample", {"T1": "Bug"}, lambda: NOW),
                              require_complete=True)
        self.assertTrue(proof.kind_confirmed)
        self.assertEqual(missing_for_write(proof), ())
        with self.readonly():
            for answer in (None, decision, proof, True,
                           Grant(Access("issue.read", AT, PATHS), True, "triage",
                                 self.authority.expires, "sandbox")):
                history = replace(self.history, authority=lambda access: answer)
                with self.assertRaises(PermissionError):
                    history.capture(REQUEST)
        self.assertFalse(self.location.exists())

    def test_denied_wrong_scope_protected_branch_wrong_revision_and_expiry(self):
        with self.readonly():
            for field in ("repository", "worktree", "branch", "revision"):
                self.authority.at = replace(AT, **{field: "protected"})
                with self.assertRaises(PermissionError):
                    self.history.capture(REQUEST)
            self.authority.at = AT
            self.authority.protected.add(AT.branch)
            with self.assertRaises(PermissionError):
                self.history.capture(REQUEST)
            self.authority.protected.clear()
            self.authority.expires = NOW
            with self.assertRaises(PermissionError):
                self.history.capture(REQUEST)
        self.assertFalse(self.location.exists())

    def test_revocation_at_first_mutation_creates_nothing(self):
        def revoke(access):
            if self.authority.calls:
                self.authority.allowed.clear()
            return self.authority(access)

        with self.readonly(), self.assertRaises(PermissionError):
            replace(self.history, authority=revoke).capture(REQUEST)
        self.assertFalse(self.location.exists())

    def test_scope_and_physical_identity_are_independent(self):
        global _active
        point = self.capture()
        with self.readonly():
            for field in ("repository", "worktree"):
                other = replace(AT, **{field: "other"})
                self.authority.at = other
                self.assertEqual(self.history.list(other), ())
                with self.assertRaises(PermissionError):
                    self.history.verify(point)
                with self.assertRaises(HistoryError):
                    self.history.verify(replace(point, request=replace(REQUEST, at=other)))
                with self.assertRaises(HistoryError):
                    replace(REQUEST, identity="next", at=other, before=point)
        self.authority.at = AT
        self.stop_audit()
        other = self.enterContext(sandbox())
        _active = self
        self.addCleanup(self.stop_audit)
        with self.readonly():
            self.assertEqual(other.root.name, self.root.name)
            with self.assertRaisesRegex(HistoryError, "wrong_tree"):
                replace(self.history, tree=other).verify(point)

    def test_required_exclusion_and_missing_are_not_successful_absences(self):
        with self.readonly():
            denied = self.history.capture(replace(REQUEST, excluded=(TEXT, CACHE)))
            self.assertFalse(denied.complete)
            self.assertEqual((denied.risk, denied.uncovered), ("block_intervention", PATHS))
            self.assertEqual(denied.omissions, (Omission(TEXT, "excluded"), Omission(CACHE, "excluded")))
            self.assertFalse(self.location.exists())
        (self.root / TEXT).unlink()
        denied = self.history.capture(REQUEST)
        self.assertFalse(denied.success)
        self.assertIn(Omission(TEXT, "undeclared_absence"), denied.omissions)
        with patch.object(type(self.tree), "read", side_effect=PermissionError()):
            denied = self.history.capture(replace(REQUEST, absent=(TEXT,)))
        self.assertFalse(denied.success)
        self.assertIn(Omission(TEXT, "unreadable"), denied.omissions)
        self.assertFalse(self.location.exists())

    def test_failed_end_preserves_work_and_last_good_point(self):
        before = self.capture()
        (self.root / TEXT).write_bytes(FINAL[TEXT])
        (self.root / BINARY).unlink()
        result = self.history.capture(replace(REQUEST, identity="end", before=before))
        self.assertFalse(result.complete)
        self.assertEqual((result.risk, result.uncovered), ("rollback_unverified", PATHS))
        self.assertIn(Omission(BINARY, "undeclared_absence"), result.omissions)
        self.assertEqual(self.history.list(AT), (before,))
        self.assert_files({TEXT: FINAL[TEXT]})
        self.assertFalse((self.root / BINARY).exists())

    def test_inaccessible_optional_file_is_omitted_and_never_covered(self):
        req = replace(REQUEST, optional=("not-there/log.txt",), excluded=())
        point = self.capture(req)
        self.assertEqual(self.history.verify(point).omissions,
                         (Omission("not-there/log.txt", "unreadable"),))
        with self.assertRaisesRegex(HistoryError, "not_covered"):
            self.history.verify(point, req.optional)

    def test_reject_ambiguous_names_links_overlaps_and_non_files(self):
        for bad in ("..", "../outside", "/tmp/file", "a//b", "./a", "C:/file", "a\\b", "a ",
                    "dir/.", "dir/x.", ".git/index", "a:stream", "CON.txt", "nul/file"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                replace(REQUEST, required=(bad,))
        for paths in ((TEXT, TEXT.upper()), ("src", TEXT)):
            with self.assertRaises(HistoryError):
                replace(REQUEST, required=paths)
        for root in (self.root, self.root / "sub", self.base):
            with self.assertRaises(HistoryError):
                LocalStore(self.tree, root)
        try:
            os.link(self.root / TEXT, self.root / "alias")
        except PermissionError:
            # Certains bacs à sable Windows interdisent même les liens internes.
            original = Path.lstat

            def multiple(path):
                entry = original(path)
                if path == self.root / TEXT:
                    return Mock(st_mode=entry.st_mode, st_nlink=2, st_file_attributes=0)
                return entry

            self.enterContext(patch.object(Path, "lstat", multiple))
        for paths in (("src",), (TEXT, "alias"), (TEXT,)):
            self.assertEqual(self.history.capture(replace(REQUEST, required=paths)).reason,
                             "unsupported_file")
        self.assertFalse(self.location.exists())

    def test_two_names_for_the_same_physical_object_are_rejected(self):
        file = self.tree.read(TEXT, 128)
        with patch.object(type(self.tree), "read", return_value=file), self.readonly():
            self.assertEqual(self.history.capture(REQUEST).reason, "duplicate_file")
        self.assertFalse(self.location.exists())

    def test_symbolic_link_or_reparse_point_blocked(self):
        dest = self.root / "alias"
        try:
            dest.symlink_to(self.root / TEXT)
        except OSError:
            # Sur Windows sans privilège de création, simuler le bit de réanalyse.
            original = Path.lstat

            def reparse(path):
                entry = original(path)
                if path == self.root / "src":
                    return Mock(st_mode=entry.st_mode, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                return entry

            with patch.object(Path, "lstat", reparse):
                self.assertEqual(self.history.capture(REQUEST).reason, "link")
        else:
            self.assertEqual(self.history.capture(replace(REQUEST, required=("alias",))).reason, "link")
        self.assertFalse(self.location.exists())


class RestoreTests(HistoryCase):
    def test_stale_second_path_aborts_before_any_write(self):
        plan = self.plan()
        later = b"human again\x00\r\n"
        (self.root / BINARY).write_bytes(later)
        with self.readonly(), self.assertRaisesRegex(HistoryError, "stale_plan"):
            self.confirm(plan)
        self.assert_files(INITIAL | {TEXT: b"agent edit\n", BINARY: later})
        conflict = self.history.preview(plan.after, PATHS)
        self.assertEqual(conflict.changes[1].effect, "conflict")
        with self.readonly(), self.assertRaisesRegex(HistoryError, "conflict"):
            self.confirm(conflict)

    def test_targeted_human_edit_confirmed_once_only(self):
        point = self.pair()
        with self.readonly():
            plan = self.history.preview(point, (TEXT,))
            self.assertNotIn("human edit", repr(plan))
            self.assertEqual(plan.changes[0].target.sha256, sha256(b"human edit\n").hexdigest())
            other = self.history.preview(point, PATHS)
            for wrong in (None, True, Confirmation(other, PATHS), Confirmation(plan, PATHS)):
                with self.assertRaisesRegex(HistoryError, "confirmation_required"):
                    self.history.restore(plan, wrong)
        self.writes.clear()
        self.assertEqual(self.confirm(plan), Outcome((TEXT,), (), ()))
        self.assert_files(INITIAL | {BINARY: FINAL[BINARY]})
        self.assertEqual([item[-1] for item in self.writes if item[0] == "os.rename"],
                         [str(self.root / TEXT)])
        with self.readonly(), self.assertRaises(HistoryError):
            self.confirm(plan)
        self.assert_files(INITIAL | {BINARY: FINAL[BINARY]})

    def test_restore_cannot_rely_on_capture_or_old_position(self):
        plan = self.plan()
        with self.readonly():
            self.authority.mode = "mentor"
            with self.assertRaises(PermissionError):
                self.confirm(plan)
            self.authority.mode = "sandbox"
            self.authority.at = AT
            with self.assertRaises(PermissionError):
                self.confirm(plan)
            self.authority.at = replace(AT, branch="other", revision="end")
            with self.assertRaises(PermissionError):
                self.confirm(plan)
            self.authority.at = plan.after.request.at
            self.authority.allowed.remove("history.restore")
            with self.assertRaises(PermissionError):
                self.confirm(plan)
            self.authority.allowed.add("history.restore")
            self.authority.mandate = "new"
            with self.assertRaisesRegex(HistoryError, "confirmation_required"):
                self.confirm(plan)
        self.assert_files(INITIAL | FINAL)

    def test_no_replay_even_when_there_was_nothing_to_change(self):
        before = self.capture()
        after = self.finish(before)
        self.assertEqual(self.history.compare(after)[0].kind, "unchanged")
        plan = self.history.preview(after, (TEXT,))
        self.assertEqual(self.confirm(plan), Outcome((), (TEXT,), ()))
        self.history = replace(self.history, store=LocalStore(self.tree, self.location))
        with self.readonly(), self.assertRaisesRegex(HistoryError, "already_used"):
            self.confirm(plan)

    def test_revocation_under_lock_before_any_effect(self):
        plan = self.plan()
        self.authority.calls.clear()

        def revoke(access):
            if self.authority.calls:
                self.authority.allowed.clear()
            return self.authority(access)

        self.history = replace(self.history, authority=revoke)
        with self.readonly(), self.assertRaises(PermissionError):
            self.confirm(plan)
        self.assert_files(INITIAL | FINAL)

    def test_binary_bytes_and_supported_mode(self):
        binary = self.root / BINARY
        if os.name == "posix":
            binary.chmod(0o750)
        mode = stat.S_IMODE(binary.stat().st_mode)
        before = self.capture()
        binary.write_bytes(FINAL[BINARY])
        if os.name == "posix":
            binary.chmod(0o600)
        after = self.finish(before)
        plan = self.history.preview(after, (BINARY,))
        self.assertEqual(self.confirm(plan), Outcome((BINARY,), (), ()))
        self.assertEqual(stat.S_IMODE(binary.stat().st_mode), mode)
        self.assert_files(INITIAL)

    def test_interruption_after_first_replace_then_reconcile(self):
        plan = self.plan()
        original = os.replace

        def lost_ack(src, dst):
            original(src, dst)
            raise InterruptedError()

        with patch("os.replace", side_effect=lost_ack) as calls:
            outcome = self.confirm(plan)
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(outcome, Outcome((TEXT,), (BINARY,), (), "interrupted"))
        self.assert_files(INITIAL | {BINARY: FINAL[BINARY]})
        (self.root / BINARY).write_bytes(b"human intervened")
        with self.readonly():
            check = self.history.reconcile(plan)
            self.assertEqual(check, Outcome((TEXT,), (), (BINARY,), "incomplete"))
            with self.assertRaises(HistoryError):
                self.confirm(plan)
        self.assert_files(INITIAL | {BINARY: b"human intervened"})

    def test_recheck_each_target_after_first_effect(self):
        plan = self.plan()
        original = os.replace

        def intervene(src, dst):
            original(src, dst)
            (self.root / BINARY).write_bytes(b"late")

        with patch("os.replace", side_effect=intervene) as calls:
            outcome = self.confirm(plan)
        self.assertEqual(calls.call_count, 1)
        self.assertEqual(outcome, Outcome((TEXT,), (), (BINARY,), "interrupted"))
        self.assert_files(INITIAL | {BINARY: b"late"})

    def test_declared_rename_and_occupied_destination(self):
        dest = "src/moved.txt"
        before = self.capture(replace(REQUEST, required=(TEXT, dest), absent=(dest,)))
        (self.root / TEXT).rename(self.root / dest)
        after = self.finish(before, absent=(TEXT,), renames=((TEXT, dest),))
        self.assertEqual(self.history.compare(after),
                         (Difference(TEXT, "renamed", dest), Difference(CACHE, "omitted")))
        with self.assertRaisesRegex(HistoryError, "partial_rename"):
            self.history.preview(after, (TEXT,))
        plan = self.history.preview(after, (TEXT, dest))
        self.assertEqual([item.effect for item in plan.changes], ["create", "delete"])
        (self.root / TEXT).write_bytes(b"someone else")
        with self.readonly(), self.assertRaises(HistoryError):
            self.confirm(plan)
        self.assert_files({TEXT: b"someone else", dest: INITIAL[TEXT]})

    def test_rename_restores_source_before_removing_destination(self):
        dest = "src/moved.txt"
        before = self.capture(replace(REQUEST, required=(TEXT, dest), absent=(dest,)))
        (self.root / TEXT).rename(self.root / dest)
        after = self.finish(before, absent=(TEXT,), renames=((TEXT, dest),))
        plan = self.history.preview(after, (dest, TEXT))
        self.assertEqual(plan.paths, (dest, TEXT))
        self.assertEqual(self.confirm(plan), Outcome((dest, TEXT), (), ()))
        self.assert_files(INITIAL)
        self.assertFalse((self.root / dest).exists())

    def test_create_delete_and_ambiguous_rename_not_guessed(self):
        names = ("new.txt", "other.txt")
        before = self.capture(replace(REQUEST, required=(TEXT, *names), absent=names))
        for name in names:
            (self.root / name).write_bytes(INITIAL[TEXT])
        (self.root / TEXT).unlink()
        after = self.finish(before, absent=(TEXT,))
        self.assertEqual([d.kind for d in self.history.compare(after)],
                         ["missing", "added", "added", "omitted"])
        plan = self.history.preview(after, (TEXT, *names))
        self.assertEqual(self.confirm(plan), Outcome((TEXT, *names), (), ()))
        self.assert_files(INITIAL)
        self.assertFalse(any((self.root / name).exists() for name in names))

    def test_replaced_directory_or_unsupported_effect_invalidates_whole_plan(self):
        plan = self.plan()
        invalid = replace(plan, changes=(plan.changes[0], replace(plan.changes[1], effect="move")))
        with self.readonly(), self.assertRaises(HistoryError):
            self.confirm(invalid)
        (self.root / "assets").rename(self.root / "backup")
        (self.root / "assets").mkdir()
        (self.root / BINARY).write_bytes(FINAL[BINARY])
        with self.readonly(), self.assertRaises(HistoryError):
            self.confirm(plan)
        self.assert_files(INITIAL | FINAL)
