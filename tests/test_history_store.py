"""Contrat inter-adaptateurs et essais de panne sur des copies jetables."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from hashlib import sha256
import json
import os
from threading import Barrier
from unittest.mock import patch

from orkyna.history import HistoryError, Limits, Omission
from orkyna.history.local import LocalStore
from test_history import AT, BINARY, CACHE, FINAL, HistoryCase, INITIAL, PATHS, REQUEST, TEXT


class HistoryStoreContract:
    """Combiner avec HistoryCase et fournir make_store(tree, location)."""

    def test_reference_writes_candidate_reads_and_reverse(self):
        old = self.capture()
        self.history = replace(self.history, store=self.make_store(self.tree, self.location))
        self.assertEqual(self.history.verify(old).covered, PATHS)
        self.assertEqual(self.capture(), old)
        for path, data in FINAL.items():
            (self.root / path).write_bytes(data)
        new = self.finish(old)
        self.history = replace(self.history, store=LocalStore(self.tree, self.location))
        self.assertEqual(self.history.verify(new).covered, PATHS)
        self.assertEqual(self.history.list(new.request.at), (new,))
        self.assertEqual(self.history.preview(new, PATHS).paths, PATHS)
        self.assertEqual(self.history.store.get(old.request)[0], old)

    def test_candidate_reopens_without_initializing_or_repairing(self):
        self.history = replace(self.history, store=self.make_store(self.tree, self.location))
        with self.readonly():
            self.assertEqual(self.history.list(AT), ())
            self.assertFalse(self.location.exists())
        old = self.capture()
        reopened = replace(self.history, store=self.make_store(self.tree, self.location))
        with self.readonly():
            self.assertEqual(reopened.list(AT), (old,))
            self.assertEqual(reopened.verify(old).checkpoint, old)
            with self.assertRaises(HistoryError):
                reopened.verify(old, (CACHE,))

    def test_same_id_requires_same_request_and_source(self):
        self.history = replace(self.history, store=self.make_store(self.tree, self.location))
        original = self.capture()
        with self.readonly():
            self.assertEqual(self.capture(), original)
            different = self.history.capture(replace(REQUEST, required=(TEXT,)))
            self.assertEqual(different.reason, "request_conflict")
        (self.root / TEXT).write_bytes(FINAL[TEXT])
        with self.readonly():
            self.assertEqual(self.history.capture(REQUEST).reason, "request_conflict")
            self.assertEqual(self.history.list(AT), (original,))
            self.assertEqual(self.history.verify(original).checkpoint, original)

    def test_concurrent_requests_cannot_both_spend_remaining_quota(self):
        req = replace(REQUEST, limits=Limits(11, 15, 30))
        first = self.capture(req)
        gate = Barrier(2)

        def compete(name):
            store = self.make_store(self.tree, self.location)
            history = replace(self.history, store=store)
            gate.wait(timeout=10)
            return history.capture(replace(req, identity=name))

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(compete, ("one", "two")))
        self.assertCountEqual([r.reason for r in results], [None, "total_limit"])
        self.assertEqual(len(self.history.list(AT)), 2)
        self.assertEqual(self.history.verify(first).checkpoint, first)


class LocalContract(HistoryStoreContract, HistoryCase):
    make_store = staticmethod(LocalStore)


class StorageTests(HistoryCase):
    def test_exact_limits_then_one_extra_byte_each_and_no_eviction(self):
        req = replace(REQUEST, limits=Limits(11, 15, 15))
        first = self.capture(req)
        for reason, limits in (
            ("file_limit", Limits(10, 15, 30)),
            ("capture_limit", Limits(11, 14, 30)),
            ("total_limit", Limits(11, 15, 29)),
        ):
            with self.subTest(reason=reason):
                result = self.history.capture(replace(req, identity="next", limits=limits))
                self.assertEqual(result.reason, reason)
                self.assertFalse(result.complete)
                self.assertEqual(self.history.list(AT), (first,))
                self.assertTrue(self.history.verify(first).success)
        self.assert_files(INITIAL)

    def test_real_absence_and_empty_file_fit_zero_bytes(self):
        (self.root / TEXT).write_bytes(b"")
        (self.root / BINARY).unlink()
        request = replace(REQUEST, limits=Limits(0, 0, 0), absent=(BINARY,))
        self.capture(request)
        files = dict(self.store.get(request)[1].files)
        self.assertEqual(files[TEXT].data, b"")
        self.assertIsNone(files[BINARY].data)

    def test_no_read_of_notes_or_excluded_cache_even_when_rechecking(self):
        original = type(self.tree).read
        reads = []

        def observed(tree, path, limit):
            reads.append(path)
            return original(tree, path, limit)

        with patch.object(type(self.tree), "read", observed):
            result = self.history.capture(REQUEST)
        self.assertEqual(reads, [*PATHS, *PATHS])
        self.assertEqual(result.omissions, (Omission(CACHE, "excluded"),))
        self.assertTrue(result.complete)
        self.assertTrue(all(not path.startswith(str(self.root))
                            for _, *paths in self.writes for path in paths))

    def test_source_changed_during_staging(self):
        publish = self.store.publish

        def race(snapshot, guard, ready):
            def intervene():
                (self.root / BINARY).write_bytes(b"later")
                ready()
            publish(snapshot, guard, intervene)

        with patch.object(self.store, "publish", race):
            result = self.history.capture(REQUEST)
        self.assertEqual(result.reason, "source_changed")
        self.assertEqual(self.history.list(AT), ())
        self.assert_files(INITIAL | {BINARY: b"later"})

    def test_revocation_before_publish_discards_only_private_stage(self):
        publish = self.store.publish

        def revoke(snapshot, guard, ready):
            def intervene():
                self.authority.allowed.clear()
                ready()
            publish(snapshot, guard, intervene)

        with patch.object(self.store, "publish", revoke), self.assertRaises(PermissionError):
            self.history.capture(REQUEST)
        self.assertEqual([p.name for p in self.location.iterdir()], [".lock"])
        self.assert_files(INITIAL)

    def test_interruption_before_publication_then_authorized_retry(self):
        with patch("os.rename", side_effect=InterruptedError()) as attempted:
            result = self.history.capture(REQUEST)
        self.assertEqual(attempted.call_count, 1)
        self.assertEqual(result.reason, "not_published")
        self.assertEqual(self.history.list(AT), ())
        unrelated = self.location / ".pending-other"
        unrelated.write_bytes(b"other")
        point = self.capture()
        self.assertEqual(self.history.list(AT), (point,))
        self.assertEqual(unrelated.read_bytes(), b"other")

    def test_interruption_after_publication_reconciles_without_second_publish(self):
        rename = os.rename

        def lost_ack(src, dst):
            rename(src, dst)
            raise InterruptedError()

        with patch("os.rename", side_effect=lost_ack) as attempted:
            original = self.capture()
            self.assertEqual(self.capture(), original)
        self.assertEqual(attempted.call_count, 1)
        self.assertEqual(self.history.list(AT), (original,))

    def test_replaced_stage_is_never_removed_or_published(self):
        publish = self.store.publish

        def race(snapshot, guard, ready):
            def intervene():
                stage, = self.location.glob(".pending-*")
                stage.rename(self.location / "moved")
                stage.write_bytes(b"foreign")
                ready()
            publish(snapshot, guard, intervene)

        with patch.object(self.store, "publish", race):
            self.assertFalse(self.history.capture(REQUEST).success)
        self.assertEqual(self.history.list(AT), ())
        stage, = self.location.glob(".pending-*")
        self.assertEqual(stage.read_bytes(), b"foreign")

    def corrupt(self, edit):
        point = self.capture()
        path, = self.location.glob("*.point")
        _, header, data = path.read_bytes().split(b"\n", 2)
        manifest = json.loads(header)
        data = edit(manifest, data)
        body = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode() + b"\n" + data
        # Même un indicateur recalculé dans le fichier ne remplace pas la preuve attendue.
        path.write_bytes(sha256(body).hexdigest().encode() + b"\n" + body)
        with self.readonly(), self.assertRaises(HistoryError):
            self.history.verify(point)

    def test_corrupted_binary(self):
        self.corrupt(lambda doc, data: data[:-1] + bytes([data[-1] ^ 1]))

    def test_missing_binary(self):
        self.corrupt(lambda doc, data: data[:-4])

    def test_altered_manifest_path(self):
        def redirect(doc, data):
            doc["files"][0]["path"] = "notes.txt"
            return data
        self.corrupt(redirect)

    def test_false_coverage_even_with_complete_marker(self):
        def lie(doc, data):
            doc["covered"] = [TEXT]
            return data
        self.corrupt(lie)

    def test_changed_complete_marker(self):
        self.corrupt(lambda doc, data: doc.update(complete=False) or data)

    def test_unknown_version(self):
        self.corrupt(lambda doc, data: doc.update(version=999) or data)

    def test_both_checkpoints_reverified_before_consuming_confirmation(self):
        plan = self.plan()
        for path in self.location.glob("*.point"):
            if path.read_bytes().startswith(plan.after.request.before.digest.encode()):
                path.write_bytes(b"damaged")
                break
        else:
            self.fail("Capture initiale absente")
        with self.readonly(), self.assertRaises(HistoryError):
            self.confirm(plan)
        self.assert_files(INITIAL | FINAL)
