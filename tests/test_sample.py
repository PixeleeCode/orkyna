"""Création du projet sur une copie de la disposition installée, sans construction."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import os
from unittest.mock import patch

from orkyna import cli, output, sample
from test_triage import OfflineCliCase, ROOT


class SampleTests(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.build = self.root / "build"
        self.build.mkdir()
        self.out = self.build / "Projet témoin"
        self.package = self.root / "src/orkyna"
        self.data = self.package / "_sample"
        self.expected = {name: (ROOT / name).read_bytes() for name in sample.FILES}
        for name, content in self.expected.items():
            path = self.data / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

    def export(self, out=None, *, code=2, create=False):
        before = self.snapshot()
        result = self.python("-m", "orkyna", "sample", "--out", str(self.out if out is None else out),
                             write_root=self.build if create else None)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            self.assertNotIn("CONFIDENTIEL", result.stderr)
            self.assertNotIn(str(self.root), result.stderr)
            self.assertEqual(self.snapshot(), before)
        else:
            self.assertEqual(result.stderr, "")
        return result.stderr

    def test_exact_export_independent_of_current_project_and_no_overwrite(self):
        self.config.write_bytes(b"[invalide")
        self.role.write_bytes(b"CONFIDENTIEL")
        (self.project / "direct.json").unlink()
        (self.data / "local.md").write_bytes(b"CONFIDENTIEL")
        self.export(self.out.relative_to(self.root), code=0, create=True)
        self.assertEqual({p.relative_to(self.out).as_posix(): p.read_bytes()
                          for p in self.out.rglob("*") if p.is_file()}, self.expected)
        self.assertEqual(len(self.expected), 7)
        self.export(create=True)
        (self.out / "examples/sample/orkyna.toml").write_bytes(b"CONFIDENTIEL")
        self.export(create=True)

    def test_existing_file_directory_missing_parent_and_ambiguous_names(self):
        self.out.mkdir()
        self.export()
        self.out.rmdir()
        self.out.write_bytes(b"CONFIDENTIEL")
        self.export()
        for dest in ("", ".", "build/inexistant/projet", "build/../ailleurs", "build/CON",
                     "build/essai.", "build/dossier ", "build/test:flux", "build/*"):
            with self.subTest(dest=dest):
                self.export(dest)
        self.assertEqual(self.python("-m", "orkyna", "sample").returncode, 2)

    def test_protected_sources_package_and_client_directories(self):
        for dest in ("src/neuf", "src/orkyna/neuf", "catalog/neuf", "examples/neuf",
                     "tests/neuf", "docs/neuf", ".GiThUb", ".codex", ".copilot",
                     ".agents", ".vscode", "Code/User/prompts", "site-packages"):
            with self.subTest(dest=dest):
                self.assertIn("protégé", self.export(dest))
        for env in ("CODEX_HOME", "COPILOT_HOME"):
            for home in (self.build, self.out, self.out / "examples/sample"):
                with patch.dict(os.environ, {env: str(home)}):
                    self.assertIn("client protégé", self.export())
        with self.assertRaisesRegex(output.OutputError, "paquet"):
            output.create_tree(self.root, str(self.out), self.expected, self.build)

    def test_links_and_redirected_parents(self):
        external = self.root / "ailleurs"
        external.mkdir()
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(external), str(self.out))
            self.addCleanup(self.out.rmdir)
        else:
            self.out.symlink_to(external, target_is_directory=True)
            self.addCleanup(self.out.unlink)
        self.assertIn("lien", self.export())
        self.assertIn("lien", self.export(self.out / "nouveau"))
        self.assertFalse(list(external.iterdir()))

    def test_missing_or_damaged_resources_fail_before_first_write(self):
        for name in ("examples/sample/envelope-v2.json", "examples/sample/profiles.toml",
                     "catalog/roles/triage.md"):
            path = self.data / name
            path.unlink()
            self.assertIn("Ressource", self.export())
            path.write_bytes(b"CONFIDENTIEL\xff")
            self.assertIn("Ressource", self.export())
            if not name.endswith(".md"):
                path.write_bytes(b"[CONFIDENTIEL")
                self.assertIn("Ressource", self.export())
            path.write_bytes(self.expected[name])

    def refusal(self):
        with chdir(self.root), patch("orkyna.sample.resources.files", return_value=self.package), \
                redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as err:
            code = cli.main(["sample", "--out", str(self.out)])
        self.assertEqual(code, 2)
        self.assertEqual(out.getvalue(), "")
        self.assertNotIn("CONFIDENTIEL", err.getvalue())
        return err.getvalue()

    def test_collision_at_reservation_keeps_even_an_empty_directory(self):
        mkdir = os.mkdir

        def collide(path, *args, **kwargs):
            mkdir(path, *args, **kwargs)
            mkdir(path, *args, **kwargs)

        with patch.object(os, "mkdir", collide):
            self.assertIn("collision", self.refusal())
        self.assertEqual(list(self.out.iterdir()), [])

    def test_partial_write_and_interrupt_clean_up_owned_entries(self):
        write = os.write
        for error in (OSError("CONFIDENTIEL"), KeyboardInterrupt()):
            def interrupt(fd, content):
                if bytes(content).startswith(b'{"key"'):
                    write(fd, content[:5])
                    raise error
                return write(fd, content)

            with patch.object(os, "write", interrupt):
                self.refusal()
            self.assertEqual(list(self.build.iterdir()), [])

    def test_rollback_keeps_addition_edit_and_identical_replacement(self):
        write = os.write
        for replace in (False, True):
            self.out = self.build / f"sortie-{replace}"
            first = self.out / "catalog/roles/triage.md"
            marker = self.out / "note"

            def interrupt(fd, content):
                if bytes(content).startswith(b'{"key"'):
                    marker.write_bytes(b"tiers")
                    if replace:
                        previous = self.build / "original"
                        first.rename(previous)
                        first.write_bytes(previous.read_bytes())
                    else:
                        first.write_bytes(b"humain")
                    raise OSError("CONFIDENTIEL")
                return write(fd, content)

            with patch.object(os, "write", interrupt):
                self.assertIn("nettoyage incomplet", self.refusal())
            self.assertEqual(marker.read_bytes(), b"tiers")
            self.assertEqual(first.read_bytes(),
                             self.expected["catalog/roles/triage.md"] if replace else b"humain")
            self.assertFalse((self.out / "examples").exists())

    def test_audit_writes_only_under_explicit_new_destination(self):
        for command in ("doctor", "inspect-issue", "triage", "render", "sample"):
            args = [command, "--out", str(self.out)]
            if command == "render":
                args.append("--check")
            path = "build/autre" if command == "sample" else "build/Projet témoin"
            result = self.python("-c", f"open({path!r}, 'w')", *args, write_root=self.build)
            self.assertIn("écriture interdite", result.stderr)
            self.assertEqual(list(self.build.iterdir()), [])

    def test_import_help_and_read_only_commands_never_export(self):
        for args in (("-c", "import orkyna, orkyna.cli"), ("-m", "orkyna", "--help"),
                     ("-m", "orkyna", "sample", "--help")):
            self.assertEqual(self.python(*args).returncode, 0)
        for command in ("doctor", "inspect-issue", "triage", "render"):
            args = ["-m", "orkyna", command, "--project", "sample"]
            if command == "render":
                args += ["--target", "both", "--out", str(self.out), "--check"]
            else:
                args += ["--reader", "direct"]
                if command != "doctor":
                    args += ["--key", "DEMO-42"]
            result = self.python(*args)
            self.assertEqual(result.returncode, int(command == "render"), result.stderr)
