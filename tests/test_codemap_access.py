"""T25 et T26 — refus avant l'adaptateur, identités locales et budgets."""

from dataclasses import replace
import json
import os
from pathlib import Path
from unittest.mock import patch

from codemap_fixture import PRICE, boutique
from orkyna.codemap import Access, LocalBuilder, LocalReader, MapError, MemoryReader, hypothesis, suggest
from orkyna.codemap import files, storage
from orkyna.codemap.format import encode
from test_codemap import MapCase


class Mandates(MapCase):
    def test_strict_reader_effects_and_mentor_before_adapters(self):
        reader = self.reader
        builder = LocalBuilder(replace(self.access, mode="mentor"))
        with (patch.object(builder, "_write", side_effect=AssertionError),
              patch.object(reader, "_load", side_effect=AssertionError),
              patch.object(os, "open", side_effect=AssertionError)):
            for operation in ("build", "update", "export"):
                self.assertEqual(builder.write(operation, write_index=True)["code"], 2)
            for effects in ((), ("read", "cache"), ("read", "write_index")):
                reader.effects = effects
                self.assertEqual(suggest(reader, PRICE)["reason"], "effects_unknown")
            self.assertEqual(reader.query("export")["code"], 2)
        self.assertEqual(list(self.base.iterdir()), [self.root])

    def test_verify_requires_own_grant_and_denial_wins_over_confirmation(self):
        with patch.object(os, "open", side_effect=AssertionError):
            r = LocalReader(Access(self.scope))
            self.assertEqual(r.query("status", verify=True)["reason"], "permission_denied")
            for op in ("build", "update"):
                builder = LocalBuilder(replace(self.access, denied=frozenset({op})))
                self.assertEqual(builder.write(op, write_index=True)["reason"], "permission_denied")
            r = LocalReader(replace(self.access, permit=lambda *_: None))
            self.assertEqual(r.query("status")["reason"], "permission_denied")

    def test_revoke_after_read_or_before_publish(self):
        self.build()
        permitted = True
        access = replace(self.access, permit=lambda *_: permitted)
        local = LocalReader(access)
        memory = local.freeze()
        permitted = False
        with patch.object(os, "open", side_effect=AssertionError):
            for reader in local, memory:
                self.assertEqual(reader.query("find", symbol=PRICE)["reason"], "permission_denied")
        self.source("new.py", "pass")
        permitted = True
        before = self.index.read_bytes()
        read = storage.current

        def revoke(index):
            nonlocal permitted
            data = read(index)
            permitted = False
            return data

        with patch.object(storage, "current", revoke):
            answer = LocalBuilder(access).write("update", write_index=True)
        self.assertEqual(answer["reason"], "permission_denied")
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(set(self.base.iterdir()), {self.root, self.index})

    def test_first_open_corrupt_unknown_and_invalid_references_never_repair(self):
        self.assertEqual(self.reader.query("status")["reason"], "index_missing")
        self.build()
        data = json.loads(self.index.read_bytes())
        del data["checksum"]
        broken = next(f for f in data["files"] if f["sites"])
        broken["sites"][0]["source"] = "elsewhere#3:0"
        cases = [(encode(data), "invalid_index"), (b"{", "invalid_index"),
                 (b'{"version":"future"}', "rebuild_required"),
                 (encode(data | {"extractors": {".py": "old"}}), "rebuild_required")]
        for raw, reason in cases:
            self.index.write_bytes(raw)
            with patch.object(storage, "publish", side_effect=AssertionError):
                answer = self.reader.query("impact", symbol=PRICE)
                self.assertEqual(answer["reason"], reason)
                self.assertEqual(answer["results"], {})
                self.assertEqual(self.builder.write("update", write_index=True)["reason"], reason)
            self.assertEqual(self.index.read_bytes(), raw)

    def test_two_roots_worktrees_and_declared_link(self):
        self.build()
        folder = self.base / "other"
        folder.mkdir()
        other_root = boutique(folder / self.root.name)
        other = replace(self.scope, root=other_root)
        with self.assertRaisesRegex(MapError, "scope_mismatch"):
            MemoryReader(Access(other), self.index.read_bytes())
        mismatch = LocalReader(Access(other)).query("status")
        self.assertEqual(mismatch["reason"], "scope_mismatch")
        self.assertIsNone(mismatch["scope"])
        other = replace(other, index=folder / self.index.name)
        second = replace(self.access, scope=other)
        self.assertEqual(LocalBuilder(second).write("build", write_index=True)["code"], 0)
        right = LocalReader(second)
        for repo in ("another", "same"):
            def observer(root):
                return dict(repository="same" if root == self.root else repo,
                            branch="dev", revision="123")

            for access in self.access, second:
                self.assertEqual(LocalBuilder(access, observer=observer)
                                 .write("update", write_index=True)["code"], 0)
            result = hypothesis(self.reader, PRICE, right, PRICE)["results"]
            self.assertEqual(result["certainty"], "declared")
            left_scope, right_scope = (result[k]["scope"] for k in ("origin", "destination"))
            self.assertNotEqual(left_scope["worktree"], right_scope["worktree"])
            self.assertEqual(right_scope["repository"], repo)
        right.access = replace(second, denied=frozenset({"read"}))
        with patch.object(os, "open", side_effect=AssertionError):
            refused = hypothesis(self.reader, PRICE, right, PRICE)
        self.assertEqual(refused["results"], {})
        self.assertIsNone(refused["scope"])

    def test_more_restrictive_scope_and_dedicated_existing_parent(self):
        self.build()
        for scope in (replace(self.scope, project="other"),
                      replace(self.scope, exclude=("prix.py",))):
            self.assertEqual(LocalReader(Access(scope)).query("status")["reason"], "scope_mismatch")
            builder = LocalBuilder(replace(self.access, scope=scope))
            self.assertEqual(builder.write("update", write_index=True)["code"], 2)
        for index in (self.root / "map.json", self.base / "absent/index.json", self.base / "x.py",
                      self.base / "credentials.json"):
            builder = LocalBuilder(replace(self.access, scope=replace(self.scope, index=index)))
            self.assertEqual(builder.write("build", write_index=True)["code"], 2)
            self.assertFalse(index.exists())
        self.assertFalse((self.base / "absent").exists())


class ReadingLimits(MapCase):
    def test_omissions_not_opened_and_no_literals(self):
        for name in ("credentials.json", "id_rsa", "test.bin", ".env.local", "profiles.toml"):
            self.source(name, "SENTINELLE")
        for d in (".codex", ".venv", "node_modules"):
            (self.root / d).mkdir()
            self.source(d + "/private.py", "SENTINELLE")
        self.source("large.py", "x" * (files.MAX_FILE + 1))
        self.source("binary.py", "\0SENTINELLE")
        self.source("more.py", 'NAME = "SENTINELLE"')
        real = os.open
        opened = []

        def track(path, flags, *args, **kwargs):
            opened.append(Path(path).name)
            return real(path, flags, *args, **kwargs)

        with patch.object(os, "open", track):
            answer = self.build()
            self.reader.query("status", verify=True)
        self.assertFalse(set(opened) & {".env", "large.py", "private.py", "credentials.json",
                                        "test.bin", "id_rsa", ".env.local", "profiles.toml"})
        self.assertEqual(answer["coverage"]["ignored"], 2)
        for marker in (b"SENTINELLE", b"RuntimeError(\"", b"Ce fichier", str(self.root).encode()):
            self.assertNotIn(marker, self.index.read_bytes())

    def test_external_directory_and_hard_link_refused(self):
        other = self.base / "external"
        other.mkdir()
        self.source("ordinary.py", "pass")
        link = self.root / "redirect"
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(other), str(link))
        else:
            link.symlink_to(other, target_is_directory=True)
        self.assertEqual(self.builder.write("build", write_index=True)["reason"], "unsafe_path")
        if os.name == "nt":
            link.rmdir()
        else:
            link.unlink()
        (other / "alias").hardlink_to(self.root / "ordinary.py")
        self.assertEqual(self.builder.write("build", write_index=True)["reason"], "unsafe_path")
        self.assertFalse(self.index.exists())

    def test_git_references_observed_without_process(self):
        git = self.root / ".git"
        (git / "refs/heads").mkdir(parents=True)
        self.source(".git/HEAD", "ref: refs/heads/dev\n")
        self.source(".git/refs/heads/dev", "a" * 40)
        answer = self.build()
        self.assertEqual(answer["scope"]["branch"], "dev")
        self.assertEqual(answer["scope"]["revision"], "a" * 40)
        self.source(".git/HEAD", "b" * 40)
        self.assertEqual(self.reader.query("status", verify=True)["reason"], "stale")

    def test_explicit_git_exclusion_disables_the_reference_observer(self):
        def unexpected(root):
            raise AssertionError("Métadonnées interdites")

        scope = replace(self.scope, exclude=(".GIT", "prix.py"))
        access = replace(self.access, scope=scope)
        built = LocalBuilder(access, observer=unexpected).write("build", write_index=True)
        self.assertIsNone(built["scope"]["repository"])
        answer = LocalReader(access, observer=unexpected).query("find", symbol=PRICE, verify=True)
        self.assertEqual(answer["results"]["matches"], [])
        self.assertEqual(answer["freshness"], "fresh")

    def test_independent_budgets_and_depth(self):
        self.build()
        for field in ("limit", "budget", "depth"):
            result = self.reader.query("workset", symbol=PRICE, **{field: 1})
            self.assertEqual(result["limits"], [field])
            self.assertEqual(result["results"]["total"], 3 if field == "limit" else None)
            self.assertEqual(len(result["results"]["files"]), 1)
        self.assertEqual(self.reader.query("impact", symbol=PRICE, limit=-1)["code"], 2)

    def test_volume_entry_and_depth_limits_do_not_publish(self):
        for name, reason in (("MAX_BYTES", "volume_limit"), ("MAX_ENTRIES", "entry_limit"),
                             ("MAX_DEPTH", "depth_limit")):
            with patch.object(files, name, 0):
                self.assertEqual(self.builder.write("build", write_index=True)["reason"], reason)
                self.assertFalse(self.index.exists())

    def test_reject_oversized_index_before_reading_and_fifo_before_opening(self):
        self.index.write_bytes(b"0123456789")
        with patch.object(storage, "MAX_INDEX", 5):
            self.assertEqual(self.reader.query("status")["reason"], "size_limit")
        self.index.unlink()
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe.py")
            self.assertEqual(self.builder.write("build", write_index=True)["reason"], "unsafe_path")
            self.assertFalse(self.index.exists())
