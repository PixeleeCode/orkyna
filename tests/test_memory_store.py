"""Contrat réutilisable du stockage et reprise du cas d'usage."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
import unittest
from unittest.mock import Mock

from orkyna.memory import (
    Change, Conflict, Entry, MemoryStore, Receipt, Reconciliation, StoreUnavailable, Version,
)
from orkyna.memory.adapters import InMemoryStore
from test_memory import A, AGE, KEY, MemoryCase, OTHER, TICK, W1, W2


FIRST = Change("request", A, 0)
V1 = Version("A", 1)


class MemoryStoreContract:
    """Combiner avec unittest.TestCase et fournir un make_store vide et jetable."""

    def setUp(self):
        super().setUp()
        self.store = self.make_store()

    def commit(self, change):
        return self.store.commit(change, guard=lambda: None)

    def test_exact_replay_returns_the_original_result_even_after_an_update(self):
        self.assertIsNone(self.store.lookup(W1, "request"))
        self.assertEqual(self.commit(FIRST), V1)
        self.assertEqual(self.commit(FIRST), V1)
        self.assertEqual(self.store.entries(W1, "active"), (Entry(A, 1, "active"),))
        update = replace(A, content="Texte modifié")
        self.assertEqual(self.commit(Change("next", update, 1)), Version("A", 2))
        self.assertEqual(self.commit(FIRST), V1)
        self.assertEqual(self.store.lookup(W1, "request"), Receipt(FIRST, V1))
        self.assertEqual(self.store.entries(W1, "active"), (Entry(update, 2, "active"),))

    def test_id_and_request_namespaces_are_both_scoped(self):
        self.commit(FIRST)
        for scope in (W2, OTHER, replace(W1, project="another")):
            self.assertIsNone(self.store.get(scope, "A"))
            self.assertEqual(self.store.entries(scope, "active"), ())
            self.assertIsNone(self.store.lookup(scope, "request"))
            item = replace(A, scope=scope, content="Texte distinct")
            self.assertEqual(self.commit(Change("request", item, 0)), V1)
            self.assertEqual(self.store.get(scope, "A"), Entry(item, 1, "active"))
        self.assertEqual(self.store.get(W1, "A"), Entry(A, 1, "active"))

    def test_request_includes_payload_identity_and_expected_revision(self):
        self.commit(FIRST)
        for change in (
            Change("request", replace(A, content="Contradiction"), 0),
            Change("request", replace(A, identity="another"), 0),
            Change("request", A, 1),
        ):
            with self.assertRaisesRegex(Conflict, "request_conflict"):
                self.commit(change)
        self.assertEqual(self.store.entries(W1, "active"), (Entry(A, 1, "active"),))
        self.assertEqual(self.store.lookup(W1, "request"), Receipt(FIRST, V1))

    def test_wrong_version_subject_or_older_observation_leaves_no_receipt(self):
        self.commit(FIRST)
        for item, revision, reason in (
            (A, 0, "revision_conflict"), (A, 2, "revision_conflict"),
            (replace(A, subject=KEY + "0"), 1, "entry_conflict"),
            (replace(A, observed_at=A.observed_at - TICK), 1, "older_observation"),
        ):
            with self.assertRaisesRegex(Conflict, reason):
                self.commit(Change("update", item, revision))
            self.assertIsNone(self.store.lookup(W1, "update"))
        self.assertEqual(self.store.get(W1, "A"), Entry(A, 1, "active"))

    def test_guard_is_inside_the_conditional_write_and_cancels_both_effects(self):
        def denied(*args):
            raise PermissionError("revoked")

        with self.assertRaises(PermissionError):
            self.store.commit(FIRST, guard=denied)
        self.assertIsNone(self.store.lookup(W1, "request"))
        self.assertIsNone(self.store.get(W1, "A"))
        self.commit(FIRST)
        with self.assertRaises(PermissionError):
            self.store.archive(W1, V1, guard=denied)
        self.assertEqual(self.store.get(W1, "A"), Entry(A, 1, "active"))

    def test_archive_is_conditional_preserved_and_cannot_be_overwritten(self):
        self.commit(FIRST)
        guard = Mock()
        self.assertEqual(self.store.archive(W1, V1, guard=guard), Version("A", 2))
        guard.assert_called_once_with(Entry(A, 1, "active"))
        with self.assertRaisesRegex(Conflict, "revision_conflict"):
            self.store.archive(W1, V1, guard=guard)
        with self.assertRaisesRegex(Conflict, "entry_conflict"):
            self.commit(Change("new", A, 2))
        self.assertEqual(self.store.entries(W1, "active"), ())
        self.assertEqual(self.store.entries(W1, "archived"), (Entry(A, 2, "archived"),))
        self.assertEqual(self.commit(FIRST), V1)

    def test_two_writers_on_one_revision_have_exactly_one_winner(self):
        self.commit(FIRST)
        ready = Barrier(2, timeout=5)

        def write(request):
            base = self.store.get(W1, "A")
            change = Change(request, replace(A, content=request), base.revision)
            ready.wait()
            try:
                return self.commit(change)
            except Conflict as error:
                return str(error)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, ("alice", "bob")))
        self.assertCountEqual(results, [Version("A", 2), "revision_conflict"])
        winner = ("alice", "bob")[results.index(Version("A", 2))]
        self.assertEqual(self.store.get(W1, "A"), Entry(replace(A, content=winner), 2, "active"))
        for request in ("alice", "bob"):
            self.assertEqual(self.store.lookup(W1, request) is not None, request == winner)

    def test_simultaneous_identical_requests_apply_once(self):
        ready = Barrier(2, timeout=5)

        def write():
            ready.wait()
            return self.commit(FIRST)

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(write) for _ in range(2)]
            self.assertEqual([f.result() for f in futures], [V1, V1])
        self.assertEqual(self.store.entries(W1, "active"), (Entry(A, 1, "active"),))


class InMemoryContractTests(MemoryStoreContract, unittest.TestCase):
    make_store = InMemoryStore


class RecoveryTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.grant(W1, "memory.reconcile")
        self.proxy = Mock(spec=MemoryStore, wraps=self.store)
        self.memory = replace(self.memory, store=self.proxy)
        self.proposal = self.memory.propose(W1, A)
        self.writes = 0

    def attempt(self):
        return self.memory.consolidate(
            W1, self.proposal, request_id="request", expected_revision=0,
        )

    def interrupt(self, *, after):
        def interrupted(change, *, guard):
            if after:
                self.store.commit(change, guard=guard)
                self.writes += 1
            raise InterruptedError("accusé non reçu")

        self.proxy.commit.side_effect = interrupted
        with self.assertRaises(InterruptedError):
            self.attempt()
        self.proxy.commit.side_effect = None
        # Nouvelle instance du service, même autorité pour les entrées et les reçus.
        self.memory = replace(self.memory)

    def test_lost_acknowledgement_reconciles_then_replays_without_second_commit(self):
        self.interrupt(after=True)
        self.assertEqual(self.memory.reconcile(W1, "request"), Reconciliation("applied", V1))
        self.assertEqual(self.attempt(), V1)
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.proxy.commit.call_count, 1)
        self.assertEqual(self.memory.search(W1), (Entry(A, 1, "active"),))

    def test_before_commit_inspection_does_not_authorize_repair(self):
        self.interrupt(after=False)
        del self.permissions["memory.consolidate", W1]
        self.assertEqual(self.memory.reconcile(W1, "request"), Reconciliation("absent"))
        with self.assertRaises(PermissionError):
            self.attempt()
        self.assertEqual(self.proxy.commit.call_count, 1)
        self.assertEqual(self.writes, 0)
        self.assertEqual(self.memory.search(W1), ())
        self.grant(W1, "memory.consolidate")
        self.assertEqual(self.attempt(), V1)
        self.assertEqual(self.proxy.commit.call_count, 2)

    def test_unavailable_or_misbound_receipt_blocks_even_an_identical_retry(self):
        self.interrupt(after=True)
        for outcome in (
            StoreUnavailable("storage_unavailable"),
            OSError("interruption fictive"),
            False,
            Receipt(Change("request", replace(A, scope=OTHER), 0), V1),
            Receipt(Change("another", A, 0), V1),
            Receipt(FIRST, Version("A", 2)),
            Receipt(FIRST, Version("B", 1)),
        ):
            self.proxy.lookup.side_effect = [outcome, outcome]
            self.assertEqual(self.memory.reconcile(W1, "request"), Reconciliation("unknown"))
            with self.assertRaises(StoreUnavailable):
                self.attempt()
            self.assertEqual(self.proxy.commit.call_count, 1)
        self.proxy.lookup.side_effect = None
        self.assertEqual(self.attempt(), V1)
        self.assertEqual(self.writes, 1)

    def test_replay_does_not_refresh_and_divergence_conflicts(self):
        self.assertEqual(self.attempt(), V1)
        self.assertEqual(self.attempt(), V1)
        with self.assertRaisesRegex(Conflict, "request_conflict"):
            self.save(replace(A, content="Autre texte"), request="request")
        self.now += AGE
        self.assertEqual(self.attempt(), V1)
        self.assertEqual(self.memory.search(W1), ())
        self.assertEqual(self.proxy.commit.call_count, 1)
        del self.permissions["memory.consolidate", W1]
        with self.assertRaises(PermissionError):
            self.attempt()

    def test_no_implicit_version_or_request_identity(self):
        for revision in (-1, True, None, 1.0):
            with self.assertRaisesRegex(ValueError, "invalid_revision"):
                Change("request", A, revision)
        for request in ("", " ", None):
            with self.assertRaisesRegex(ValueError, "invalid_identifier"):
                Change(request, A, 0)
