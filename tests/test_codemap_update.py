"""T24 — oracle indépendant après chaque mutation et contrôle des publications."""

from dataclasses import replace
import json
import os
from unittest.mock import patch

from codemap_fixture import CALLERS, PORT, PRICE, switch
from orkyna.codemap import LocalBuilder, LocalReader
from orkyna.codemap import files, local, storage
from orkyna.codemap.python import PythonExtractor
from test_codemap import MapCase


class Counted(PythonExtractor):
    def __init__(self):
        self.calls = []

    def __call__(self, path, data):
        self.calls.append(path)
        return super().__call__(path, data)


class Updates(MapCase):
    def setUp(self):
        super().setUp()
        self.branch = "dev"
        self.extractor = Counted()
        self.builder = LocalBuilder(self.access, observer=self.observe, extractors={".py": self.extractor})
        self.reader = LocalReader(self.reader.access, observer=self.observe)
        self.build()
        self.assertEqual(len(self.extractor.calls), 8)
        self.extractor.calls.clear()

    def observe(self, root):
        return dict(repository="repo", branch=self.branch, revision="a" * 40)

    def update(self):
        return self.builder.write("update", write_index=True)

    def compare(self, *expected):
        self.assertEqual(self.reader.query("impact", symbol=PRICE, verify=True)["reason"], "stale")
        updated = self.update()
        self.assertEqual(updated["code"], 0, updated)
        self.assertEqual(self.extractor.calls, list(expected))
        self.extractor.calls.clear()
        self.assertEqual(updated["metrics"]["analyzed"], len(expected))
        self.assertEqual(updated["metrics"]["read"], updated["metrics"]["hashed"])
        other = self.base / "neuve.json"
        access = replace(self.access, scope=replace(self.scope, index=other))
        full = LocalBuilder(access, observer=self.observe).write("build", write_index=True)
        self.assertEqual(full["code"], 0)
        fresh = LocalReader(access, observer=self.observe)

        def content(path):
            data = json.loads(path.read_bytes())
            del data["checksum"], data["built_at"]
            return data

        self.assertEqual(content(self.index), content(other))
        for op, name in (("impact", PRICE), ("impact", PORT), ("impact", CALLERS[0]),
                         ("workset", PORT), ("status", None)):
            answers = [r.query(op, symbol=name, limit=2, verify=True) for r in (self.reader, fresh)]
            for answer in answers:
                self.assertEqual(answer["freshness"], "fresh")
                answer.pop("built_at")
            self.assertEqual(*answers)
        other.unlink()
        return updated

    def test_constant_head_same_length_mtime_and_chain_moves(self):
        path = self.root / "boutique/devis.py"
        initial = path.stat()
        switch(self.root)
        os.utime(path, ns=(initial.st_atime_ns, initial.st_mtime_ns))
        self.assertEqual(path.stat().st_mtime_ns, initial.st_mtime_ns)
        self.assertEqual(path.stat().st_size, initial.st_size)
        self.assertEqual(self.reader.query("status")["freshness"], "unchecked")
        self.assertEqual(self.compare("boutique/devis.py")["metrics"]["reused"], 7)
        self.assertEqual(self.reader.query("impact", symbol=PRICE)["results"]["callers"], [])
        hits = self.reader.query("impact", symbol=PORT)["results"]["callers"]
        self.assertEqual([x["symbol"]["name"] for x in hits], CALLERS)

    def test_added_renamed_removed_invalid_and_new_branch(self):
        self.source("new.py", "from boutique.prix import Tarif\nTarif.valider(3)\n")
        self.assertEqual(self.compare("new.py")["results"]["changes"]["added"], 1)
        (self.root / "new.py").rename(self.root / "other.py")
        self.compare("other.py")
        (self.root / "other.py").unlink()
        self.assertEqual(self.compare()["results"]["changes"]["removed"], 1)
        self.branch = "next"
        self.assertEqual(self.compare()["scope"]["branch"], "next")
        self.source("boutique/devis.py", "def invalide(:\n")
        self.compare("boutique/devis.py")
        self.assertEqual(self.reader.query("impact", symbol=PRICE)["results"]["callers"], [])

    def test_same_state_no_write_and_no_extraction(self):
        before = self.index.stat()
        with patch.object(local, "publish", side_effect=AssertionError):
            result = self.update()
        self.assertFalse(result["results"]["published"])
        self.assertEqual(self.extractor.calls, [])
        self.assertEqual(result["metrics"]["reused"], 8)
        self.assertEqual(result["metrics"]["read"], 9)
        self.assertEqual(self.index.stat().st_mtime_ns, before.st_mtime_ns)

    def test_read_failure_and_interruption_keep_last_snapshot(self):
        before = self.index.read_bytes()
        switch(self.root)
        with patch.object(files, "read_file", side_effect=PermissionError):
            self.assertEqual(self.update()["reason"], "io_error")
        with patch.object(storage.os, "replace", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.update()
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(set(self.base.iterdir()), {self.root, self.index})
        self.assertEqual(self.reader.query("status")["code"], 0)

    def test_source_change_after_extraction_and_rival_lock(self):
        before = self.index.read_bytes()
        switch(self.root)
        verify = local._verify

        def race(*args):
            self.assertEqual(self.update()["reason"], "index_busy")
            self.source("added.py", "pass")
            return verify(*args)

        with patch.object(local, "_verify", race):
            self.assertEqual(self.update()["reason"], "sources_changed")
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(set(self.base.iterdir()), {self.root, self.index})
        self.assertEqual(self.update()["code"], 0)

    def test_another_writer_finishes_between_read_and_publication(self):
        switch(self.root)
        publish = local.publish
        winner = []

        def finish_first(*args):
            with patch.object(local, "publish", publish):
                self.assertEqual(self.update()["code"], 0)
                winner.append(self.index.read_bytes())
            return publish(*args)

        with patch.object(local, "publish", finish_first):
            self.assertEqual(self.update()["reason"], "index_changed")
        self.assertEqual(self.index.read_bytes(), winner[0])

    def test_no_replacement_or_cleanup_of_foreign_entries(self):
        self.assertEqual(self.builder.write("build", write_index=True)["reason"], "index_exists")
        lock = self.index.with_suffix(".json.lock")
        lock.write_bytes(b"other")
        switch(self.root)
        self.assertEqual(self.update()["reason"], "index_busy")
        self.assertEqual(lock.read_bytes(), b"other")
