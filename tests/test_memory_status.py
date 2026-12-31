"""Statuts fictifs déjà obtenus. Aucun lecteur de tickets n'est construit."""

from dataclasses import replace
from datetime import timedelta
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from orkyna.core import Observation
from orkyna.evidence import current_status
from orkyna.memory import Conflict, Entry, Status, StatusSource, StoreUnavailable, Version
from orkyna.memory.adapters import F03StatusSource
from test_memory import (
    A, AGE, B, C, KEY, MemoryCase, OTHER, READER, SHARED, START, TICK, W1, W2,
)


PROOF = Observation(
    project="sample", key=KEY, reader=READER, source_kind="upstream",
    read_at=START, kind=None, resolution="missing", title=None, observed_at=START,
    operation="issue.status.current", status="CLOSED",
)
CLOSED = Status(W1, KEY, READER, "CLOSED", START, START)


class F03AdapterTests(unittest.TestCase):
    def qualify(self, observation, *, age=0, reader=READER, scope=W1):
        return F03StatusSource(W1, (observation,)).current(
            scope, KEY, authorized_reader=reader, now=START + age * TICK, max_age=AGE,
        )

    def test_explicit_arguments_and_exact_boundary(self):
        with patch("orkyna.memory.adapters.current_status", wraps=current_status) as qualify:
            self.assertEqual(self.qualify(PROOF, age=3599), (CLOSED,))
            qualify.assert_called_once_with(
                PROOF, project="sample", key=KEY, authorized_reader=READER,
                now=START + 3599 * TICK, max_age=AGE,
            )
        self.assertEqual(self.qualify(PROOF, age=3600), ())
        self.assertEqual(self.qualify(PROOF, age=-1), ())

    def test_missing_inconsistent_or_unapproved_evidence(self):
        for changes in (
            {"observed_at": None}, {"source_kind": "local_file"}, {"reader": "unapproved"},
            {"observed_at": START + TICK}, {"read_at": START + TICK}, {"key": "DEMO-43"},
            {"project": "other"}, {"operation": "issue.read"}, {"status": None},
        ):
            with self.subTest(**changes):
                self.assertEqual(self.qualify(replace(PROOF, **changes)), ())
        self.assertEqual(self.qualify(PROOF, reader=None), ())
        self.assertEqual(self.qualify(None), ())

    def test_same_project_and_key_cannot_authorize_another_repository_or_tree(self):
        with patch("orkyna.memory.adapters.current_status") as qualify:
            for scope in (OTHER, W2, SHARED):
                self.assertEqual(self.qualify(PROOF, scope=scope), ())
            qualify.assert_not_called()

    def test_observation_metadata_and_paths_do_not_enter_the_plan(self):
        proof = replace(PROOF, source_path=Path("/home/demo/atlas"), title="Texte confidentiel")
        self.assertEqual(self.qualify(proof), (CLOSED,))


class ArchiveTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.seed_atlas()
        self.grant(W1, "memory.archive", "memory.status", "memory.archives")
        self.source = F03StatusSource(W1, (PROOF,))
        self.memory = replace(self.memory, source=self.source)
        self.now += timedelta(minutes=30)

    def assert_intact(self):
        for item in (A, B, C):
            self.assertEqual(self.store.get(item.scope, item.identity), Entry(item, 1, "active"))

    def test_separate_plan_recheck_and_dedicated_archive_read(self):
        self.now -= TICK
        self.assertEqual(self.memory.plan_archive(W1, "A").reason, "too_early")
        self.now += TICK
        plan = self.memory.plan_archive(W1, "A")
        self.assertEqual(plan.reason, "eligible")
        self.assert_intact()
        self.assertEqual(self.memory.apply_archive(plan), Version("A", 2))
        self.assertEqual(self.memory.search(W1), ())
        self.assertEqual(self.memory.archives(W1), (Entry(A, 2, "archived"),))
        for item in (B, C):
            self.assertEqual(self.memory.search(item.scope), (Entry(item, 1, "active"),))
        with self.assertRaisesRegex(Conflict, "revision_conflict"):
            self.memory.apply_archive(plan)
        self.now = START + AGE
        self.assertEqual(self.memory.archives(W1), (Entry(A, 2, "archived"),))
        del self.permissions["memory.archives", W1]
        with self.assertRaises(PermissionError):
            self.memory.archives(W1)

    def test_missing_open_unknown_contradictory_and_stale_status(self):
        opened = replace(PROOF, status="OPEN")
        for observations, reason in (
            ((), "status_unknown"), ((opened,), "open"),
            ((replace(PROOF, status="UNMAPPED"),), "status_unknown"),
            ((PROOF, opened), "status_conflict"),
            ((replace(PROOF, observed_at=START - AGE),), "status_unknown"),
            ((replace(PROOF, observed_at=self.now + TICK),), "status_unknown"),
            ((PROOF, replace(PROOF, key="DEMO-43")), "status_unknown"),
        ):
            with self.subTest(reason=reason):
                self.source.observations = observations
                plan = self.memory.plan_archive(W1, "A")
                self.assertEqual(plan.reason, reason)
                with self.assertRaisesRegex(Conflict, reason):
                    self.memory.apply_archive(plan)
                self.assert_intact()

    def test_unavailable_source_at_decision_or_after_decision(self):
        plan = self.memory.plan_archive(W1, "A")
        source = Mock(spec=StatusSource)
        source.current.side_effect = OSError("interruption fictive")
        memory = replace(self.memory, source=source)
        self.assertEqual(memory.plan_archive(W1, "A").reason, "status_unavailable")
        with self.assertRaisesRegex(Conflict, "status_unavailable"):
            memory.apply_archive(plan)
        self.assert_intact()
        with patch.object(self.store, "get", side_effect=StoreUnavailable("store_unavailable")):
            with self.assertRaisesRegex(StoreUnavailable, "store_unavailable"):
                memory.plan_archive(W1, "A")

    def test_changed_even_if_still_terminal_or_expired_before_application(self):
        plan = self.memory.plan_archive(W1, "A")
        for observations, reason in (
            ((replace(PROOF, read_at=START + TICK),), "proof_changed"),
            ((replace(PROOF, status="OPEN"),), "open"), ((), "status_unknown"),
        ):
            self.source.observations = observations
            with self.assertRaisesRegex(Conflict, reason):
                self.memory.apply_archive(plan)
        self.source.observations = (PROOF,)
        self.now = START + AGE
        with self.assertRaisesRegex(Conflict, "status_unknown"):
            self.memory.apply_archive(plan)
        self.assert_intact()

    def test_new_entry_revision_invalidates_the_plan(self):
        plan = self.memory.plan_archive(W1, "A")
        updated = replace(A, content="Le filtre a changé.")
        self.save(updated, "new", 1)
        with self.assertRaisesRegex(Conflict, "revision_conflict"):
            self.memory.apply_archive(plan)
        self.assertEqual(self.store.get(W1, "A"), Entry(updated, 2, "active"))

    def test_no_reader_or_wrong_reader_cannot_be_derived_from_the_proof(self):
        key = ("memory.status", W1)
        permission = self.permissions[key]
        for reader in (None, "another"):
            self.permissions[key] = replace(permission, reader=reader)
            self.assertEqual(self.memory.plan_archive(W1, "A").reason, "status_unknown")
        self.assert_intact()

    def test_archive_and_status_grants_are_distinct_and_rechecked(self):
        plan = self.memory.plan_archive(W1, "A")
        for op in ("memory.archive", "memory.status"):
            permission = self.permissions[op, W1]
            for decision, reason in (
                (None, "permission_unknown"),
                (replace(permission, allowed=False), "permission_denied"),
                (replace(permission, expires_at=self.now), "permission_expired"),
                (replace(permission, expires_at=self.now + AGE), "permission_changed"),
            ):
                self.permissions[op, W1] = decision
                with self.assertRaisesRegex(PermissionError, reason):
                    self.memory.apply_archive(plan)
                self.assert_intact()
            self.permissions[op, W1] = permission

    def test_substitute_source_is_scoped_and_can_lose_its_grant_during_recheck(self):
        source = Mock(spec=StatusSource)
        memory = replace(self.memory, source=source)
        for proof in (replace(CLOSED, scope=OTHER), replace(CLOSED, subject="DEMO-43"),
                      replace(CLOSED, reader="unapproved")):
            source.current.return_value = (proof,)
            plan = memory.plan_archive(W1, "A")
            self.assertEqual(plan.reason, "status_unknown")
            self.assertEqual(plan.proofs, ())
        source.current.return_value = (CLOSED,)
        plan = memory.plan_archive(W1, "A")
        source.current.assert_called_with(
            W1, KEY, authorized_reader=READER, now=self.now, max_age=AGE,
        )

        def revoke(*args, **kwargs):
            del self.permissions["memory.archive", W1]
            return (CLOSED,)

        source.current.side_effect = revoke
        with self.assertRaisesRegex(PermissionError, "permission_unknown"):
            memory.apply_archive(plan)
        self.assert_intact()
