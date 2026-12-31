from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import stat
import tomllib
import unittest
from unittest.mock import Mock, patch

from test_doctor import J0, MASKED, V1
from test_profiles import CODEX, CONFIG, COPILOT
from test_triage import OfflineCliCase
from orkyna import cli, output
from orkyna.policy import CENTRAL, READ, Rule


class RenderTests(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.profiles = self.project / "profiles.toml"
        self.build = self.root / "build"
        self.build.mkdir()
        self.out = self.build / "profils communs"

    def render(self, out=None, *, target="both", check=False, code=0, create=False):
        args = ["-m", "orkyna", "render", "--project", "sample", "--target", target,
                "--out", str(self.out if out is None else out)]
        if check:
            args.append("--check")
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python(*args, write_root=self.build if create and not check else None)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        self.assertNotIn(MASKED, result.stderr)
        self.assertNotIn(str(self.root), result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr)
        self.assertIn(target, result.stdout + result.stderr)
        return result.stderr

    def state(self):
        return {p: (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
                for p in self.build.rglob("*")}

    def test_recipe_including_idempotence_and_individual_targets(self):
        self.assertEqual(self.render(create=True), "")
        self.render(check=True)
        for target, name in (("codex", CODEX), ("copilot", COPILOT)):
            out = self.build / "plus loin" / f"{target} seul"
            self.render(out, target=target, create=True)
            self.assertEqual((out / name).read_bytes(), (self.out / name).read_bytes())
            self.assertEqual(list(out.iterdir()), [out / target])
            self.render(out, target=target, check=True)
        before = self.state()
        self.render()
        self.render(check=True)
        self.assertEqual(self.state(), before)

    def test_one_change_both_stale_fresh_copy_exactly_once(self):
        self.out.mkdir()
        self.render(create=True)
        before = self.state()
        sentence = "Vérifier la clé exacte une seconde fois."
        mission = self.role.read_text(encoding="utf-8").replace("Rester en lecture seule.", sentence)
        self.role.write_bytes(mission.replace("\n", "\r\n").encode())
        errors = self.render(check=True, code=1)
        for name in (CODEX, COPILOT):
            self.assertIn(f"modifié — {name}", errors)
        self.assertIn("nouvelle destination", self.render(code=2))
        self.assertEqual(self.state(), before)
        new = self.build / "nouveaux"
        self.render(new, create=True)
        decoded = tomllib.loads((new / CODEX).read_bytes().decode())["developer_instructions"]
        body = (new / COPILOT).read_bytes().decode().split("\n", 5)[5]
        for text in (decoded, body):
            self.assertEqual(text.count(sentence), 1)
            self.assertIn(mission, text)

    def test_check_missing_changed_unexpected_and_scope(self):
        missing = self.render(check=True, code=1)
        self.assertIn(CODEX, missing)
        self.assertIn(COPILOT, missing)
        self.assertFalse(self.out.exists())
        self.render(create=True)
        file = self.out / COPILOT
        original = file.read_bytes()
        file.unlink()
        self.assertIn(f"manquant — {COPILOT}", self.render(check=True, code=1))
        file.write_bytes(original.replace(b"\n", b"\r\n"))
        self.assertIn(f"modifié — {COPILOT}", self.render(check=True, code=1))
        self.render(check=True, target="codex")
        file.write_bytes(original)
        extra = self.out / "note.json"
        extra.write_text(MASKED, encoding="utf-8")
        self.assertIn("inattendu — note.json", self.render(check=True, code=1))
        self.render(target="copilot", check=True)
        self.assertIn("Conflit", self.render(code=2))
        extra.rename(self.out / "codex/note.json")
        self.assertIn("codex/note.json", self.render(target="codex", check=True, code=1))
        self.render(target="copilot", check=True)

    def test_equal_size_edit_is_detected_without_touching_the_file(self):
        self.render(create=True)
        path = self.out / CODEX
        original = path.read_bytes()
        modified = original.replace(b"orkyna-triage", b"orkyna-Triage", 1)
        self.assertNotEqual(original, modified)
        self.assertEqual(len(original), len(modified))
        path.write_bytes(modified)
        before = self.state()
        self.assertIn(f"modifié — {CODEX}", self.render(check=True, code=1))
        self.assertIn("Conflit", self.render(code=2))
        self.assertEqual(self.state(), before)

    def test_hard_link_to_existing_candidate_is_not_accepted(self):
        self.render(create=True)
        (self.build / "autre").hardlink_to(self.out / CODEX)
        before = self.state()
        for check in (True, False):
            self.assertIn("fichier ordinaire unique", self.render(check=check, code=2))
        self.assertEqual(self.state(), before)

    def test_no_response_required_or_opened_even_for_j0(self):
        self.render(create=True)
        for name in ("direct", "envelope"):
            (self.project / f"{name}.json").write_text(MASKED, encoding="utf-8")
        self.render(check=True)
        self.config.write_text(J0, encoding="utf-8")
        for name in ("direct", "envelope"):
            (self.project / f"{name}.json").unlink()
        self.render(check=True)
        self.render(self.build / "sans réponses", create=True)
        with chdir(self.root), redirect_stdout(StringIO()), patch.object(cli, "triage") as triage:
            factory = Mock()
            with patch.dict(cli.READERS, direct=factory, envelope=factory):
                self.assertEqual(cli.main(["render", "--project", "sample", "--target", "both",
                                           "--out", str(self.out), "--check"]), 0)
            factory.assert_not_called()
            triage.assert_not_called()

    def test_profiles_are_exclusive_to_render(self):
        self.profiles.unlink()
        for data in (None, "invalide"):
            if data:
                self.profiles.write_text(data, encoding="utf-8")
            self.assertIn("profiles.toml", self.render(code=2))
            self.assertIs(self.success("direct")["write_allowed"], False)
            result = self.python("-m", "orkyna", "doctor", "--project", "sample",
                                 "--reader", "envelope", "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIs(json.loads(result.stdout)["executed"], False)

    def test_fragments_in_order_optional_warning_and_required_file(self):
        config = (CONFIG.replace("before = []", 'before = ["b", "a"]')
                  .replace("after = []", 'after = ["fin"]')
                  .replace("required_skills = []", 'required_skills = ["t"]')
                  .replace("optional_skills = []", 'optional_skills = ["absente", "s"]'))
        self.profiles.write_text(config, encoding="utf-8")
        self.role.write_bytes(b"Mission\r\n")
        for folder, names in (("rules", ("a", "b", "fin")), ("skills", ("s",))):
            directory = self.root / "catalog" / folder
            directory.mkdir()
            for name in names:
                (directory / f"{name}.md").write_bytes(f"  {name}  \r\n\r\n".encode())
        self.assertIn("catalog/skills/t.md", self.render(code=2))
        (self.root / "catalog/skills/t.md").write_bytes(b"Obligatoire\n")
        warnings = self.render(create=True)
        self.assertIn("catalog/skills/absente.md", warnings)
        self.assertIn("facultatif", warnings)
        self.assertEqual(self.render(check=True), warnings)
        agent = tomllib.loads((self.out / CODEX).read_bytes().decode())
        self.assertTrue(agent["developer_instructions"].startswith(
            "  b  \n\n  a  \n\nMission\n\n  fin  \n\nObligatoire\n\n  s  \n\n## Restitution\n"
        ))

    def test_invalid_profiles_never_publish_the_first_target(self):
        for old, new, reason in (
            ("schema_version = 1", "schema_version = false", "invalid_version"),
            ("roles.triage", "roles.inconnu", "invalid_role"),
            ("orkyna-triage.agent.md", f"../{MASKED}.agent.md", "invalid_filename"),
            ("optional_skills = []", f'optional_skills = ["../{MASKED}"]', "invalid_reference"),
            ("required_skills = []\noptional_skills = []",
             'required_skills = ["a"]\noptional_skills = ["A"]', "duplicate_reference"),
            ("before = []\nafter = []", 'before = ["a"]\nafter = ["a"]', "duplicate_reference"),
        ):
            with self.subTest(field=old):
                self.profiles.write_text(CONFIG.replace(old, new), encoding="utf-8")
                self.assertIn(reason, self.render(code=2))
                self.assertFalse(self.out.exists())

    def test_invalid_and_ambiguous_fragments_even_if_optional(self):
        self.profiles.write_text(CONFIG.replace("optional_skills = []", 'optional_skills = ["s"]'),
                                 encoding="utf-8")
        path = self.root / "catalog/skills/s.md"
        path.mkdir(parents=True)
        self.assertIn("not_regular", self.render(code=2))
        path.rmdir()
        path.write_bytes(self.role.read_bytes())
        self.assertIn("duplicate_fragment", self.render(code=2))
        path.unlink()
        try:
            path.hardlink_to(self.project / "direct.json")
        except PermissionError as error:
            if getattr(error, "winerror", None) == 5:
                self.skipTest("Création de liens physiques non autorisée par Windows")
            raise
        self.assertIn("ambiguous_reference", self.render(code=2))

    def test_invalid_optional_skill_root_is_not_a_missing_skill(self):
        self.profiles.write_text(CONFIG.replace("optional_skills = []", 'optional_skills = ["s"]'),
                                 encoding="utf-8")
        directory = self.root / "catalog/skills"
        self.assertIn("facultatif", self.render(create=True))
        directory.write_text(MASKED, encoding="utf-8")
        before = self.state()
        for check in (True, False):
            self.assertIn("catalog/skills — not_directory", self.render(check=check, code=2))
        self.assertEqual(self.state(), before)

    def test_j1_unreadable_text_takes_priority_over_hard_link(self):
        for path in (self.config, self.role):
            alias = self.build / path.name
            alias.hardlink_to(path)
            with self.subTest(path=path.name), patch(
                "orkyna.project.os.access", side_effect=lambda p, mode: p != path,
            ):
                inspection = cli.inspect_project(cli.Context(self.root, "sample", "direct"))
                self.assertEqual(inspection.decision.reason, "resource_unavailable")
                self.assertFalse(inspection.decision.allowed)
                self.assertIn("resource_unavailable", self.refusal(self.out))
            alias.unlink()

    def test_project_declarations_and_restrictions_block_a_new_or_existing_output(self):
        self.render(create=True)
        for config, reason in (
            (V1 + '[policy]\n"issue.read" = false', "project_denied"),
            (V1 + '[policy]\n"issue.write" = true', "enforced_override"),
            (V1.replace("envelope.json", "DIRECT.json"), "ambiguous_response"),
            (V1.replace("envelope.json", "../secret.json"), "invalid_filename"),
            (V1.replace("triage", "other"), "invalid_role"),
            (V1.replace("= 1", "= 2"), "invalid_version"),
            ("profiles = true\n" + V1, "unknown_field"),
        ):
            with self.subTest(reason=reason):
                self.config.write_text(config, encoding="utf-8")
                self.assertIn(reason, self.render(code=2))
                self.assertIn(reason, self.render(self.build / "neuf", check=True, code=2))
        self.config.write_text(V1, encoding="utf-8")
        with patch.dict(CENTRAL, {READ: Rule(False)}):
            self.assertIn("central_denied", self.refusal(self.out))

    def refusal(self, out):
        with chdir(self.root), redirect_stderr(StringIO()) as errors:
            code = cli.main(["render", "--project", "sample", "--target", "both", "--out", str(out)])
        self.assertEqual(code, 2)
        self.assertNotIn(str(self.root), errors.getvalue())
        self.assertNotIn(MASKED, errors.getvalue())
        return errors.getvalue()

    def test_protected_paths_and_explicit_destination(self):
        result = self.python("-m", "orkyna", "render", "--project", "sample", "--target", "both")
        self.assertEqual(result.returncode, 2)
        self.assertIn("--out", result.stderr)
        with patch.dict(os.environ, CODEX_HOME=str(self.build / "personnalise")):
            for dest in ("", ".", "src/ailleurs", "examples/sample/profils", "catalog/profils",
                         ".GitHub/agents", ".codex/agents", ".copilot/agents", ".vscode",
                         "build/personnalise/agents", "Code/User/prompts", "build/ailleurs/CON"):
                with self.subTest(out=dest):
                    self.assertIn("--out", self.render(dest, code=2))

    def test_client_home_cannot_be_reached_via_parent_or_final_name(self):
        for client, name in (("codex", CODEX), ("copilot", COPILOT)):
            for protected in (self.out / client, self.out / name):
                with self.subTest(protected=protected), patch.dict(
                    os.environ, {client.upper() + "_HOME": str(protected)},
                ):
                    for target in ("both", client):
                        for check in (False, True):
                            error = self.render(check=check, target=target, code=2)
                            self.assertIn("emplacement client protégé", error)
                    self.assertFalse(self.out.exists())
        self.render(create=True)
        with patch.dict(os.environ, CODEX_HOME=str(self.out / "codex")):
            self.assertIn("emplacement client protégé", self.render(check=True, code=2))

    def test_simulated_link_on_any_output_component(self):
        original = Path.lstat
        self.render(create=True)
        for link in (self.build, self.out, self.out / "codex", self.out / CODEX):
            def lstat(path, *args, **kwargs):
                if path == link:
                    return Mock(st_mode=stat.S_IFLNK)
                return original(path, *args, **kwargs)

            with self.subTest(link=link), patch.object(Path, "lstat", lstat):
                self.assertIn("lien de sortie", self.refusal(self.out))

    def redirect_directory(self, path, target):
        if os.name == "nt":
            # Une jonction ne requiert pas le privilège de création de symlinks.
            import _winapi
            _winapi.CreateJunction(str(target), str(path))
            self.addCleanup(path.rmdir)
        else:
            path.symlink_to(target, target_is_directory=True)
            self.addCleanup(path.unlink)

    def test_output_links_and_escaping_skill(self):
        external = self.root / "externe"
        external.mkdir()
        link = self.build / "lien"
        self.redirect_directory(link, external)
        self.assertIn("lien de sortie", self.render(link / "sous-dossier", code=2))
        self.assertIn("lien de sortie", self.render(link, check=True, code=2))
        self.assertEqual(list(external.iterdir()), [])
        self.out.mkdir()
        self.redirect_directory(self.out / "codex", external)
        self.assertIn("lien de sortie", self.render(code=2))
        self.profiles.write_text(CONFIG.replace("optional_skills = []", 'optional_skills = ["s"]'),
                                 encoding="utf-8")
        self.redirect_directory(self.root / "catalog/skills", self.project)
        self.assertIn("outside_scope", self.render(code=2))

    def test_substitution_during_delivery_cannot_redirect_a_write(self):
        self.out.mkdir()
        other = self.build / "ailleurs"
        other.mkdir()
        move = output._move

        def substitute(stage, destination, name):
            # Windows doit empêcher le retrait. Sur POSIX le descripteur doit
            # rester attaché au dossier initial même si son chemin change.
            self.out.rmdir()
            self.redirect_directory(self.out, other)
            move(stage, destination, name)

        with patch.object(output, "_move", side_effect=substitute) as attempt:
            self.refusal(self.out)
            attempt.assert_called_once()
        self.assertEqual(list(other.iterdir()), [])
        self.assertEqual(list(self.build.glob(".orkyna-*")), [])

    def test_failed_publication_cleans_only_staged_files(self):
        marker = self.build / "conserver"
        marker.write_bytes(b"local")
        move = output._move

        def interrupt(stage, destination, name):
            if name in {self.out.name, "copilot"}:
                raise PermissionError(MASKED)
            move(stage, destination, name)

        with patch.object(output, "_move", interrupt):
            for existing in (False, True):
                if existing:
                    self.out.mkdir()
                before = self.snapshot()
                self.assertIn("--out", self.refusal(self.out))
                self.assertEqual(self.snapshot(), before)

    def test_interrupted_second_file_cleans_only_owned_staging_entries(self):
        write = os.write

        def interrupt(fd, content):
            if bytes(content).startswith(b"---"):
                write(fd, content[:3])
                raise OSError(MASKED)
            return write(fd, content)

        (self.build / "conserver").write_bytes(b"tiers")
        before = self.snapshot()
        with patch.object(os, "write", interrupt):
            self.refusal(self.out)
        self.assertEqual(self.snapshot(), before)

    def test_rollback_preserves_an_identical_replacement(self):
        self.out.mkdir()
        candidate = self.out / CODEX
        original = self.build / "original"
        move = output._move

        def interrupt(stage, destination, name):
            if name == "copilot":
                candidate.rename(original)
                candidate.write_bytes(original.read_bytes())
                raise PermissionError(MASKED)
            move(stage, destination, name)

        with patch.object(output, "_move", interrupt):
            self.assertIn("nettoyage incomplet", self.refusal(self.out))
        self.assertEqual(candidate.read_bytes(), original.read_bytes())
        self.assertFalse(candidate.samefile(original))
        self.assertEqual(list(self.build.glob(".orkyna-*")), [])

    def test_rollback_keeps_third_party_files_and_edited_candidates(self):
        move = output._move
        for edit in (False, True):
            self.out = self.build / f"sortie-{edit}"
            self.out.mkdir()
            candidate = self.out / CODEX
            marker = candidate.parent / "note.txt"

            def interrupt(stage, destination, name):
                if name == "copilot":
                    marker.write_bytes(b"tiers")
                    if edit:
                        candidate.write_bytes(b"nouveau contenu")
                    raise PermissionError(MASKED)
                move(stage, destination, name)

            with self.subTest(edit=edit), patch.object(output, "_move", interrupt):
                self.assertIn("nettoyage incomplet", self.refusal(self.out))
                self.assertEqual(marker.read_bytes(), b"tiers")
                if edit:
                    self.assertEqual(candidate.read_bytes(), b"nouveau contenu")
                else:
                    self.assertFalse(candidate.exists())
                self.assertFalse((self.out / "copilot").exists())
                self.assertEqual(list(self.build.glob(".orkyna-*")), [])

    def test_failed_rollback_reports_partial_result_and_still_cleans_stage(self):
        self.out.mkdir()
        move, unlink = output._move, os.unlink

        def interrupt(stage, destination, name):
            if name == "copilot":
                raise PermissionError(MASKED)
            move(stage, destination, name)

        def deny_candidate(path, **kwargs):
            if Path(path).name == Path(CODEX).name:
                raise PermissionError(MASKED)
            unlink(path, **kwargs)

        with patch.object(output, "_move", interrupt), patch.object(os, "unlink", deny_candidate):
            self.assertIn("nettoyage incomplet", self.refusal(self.out))
        self.assertTrue((self.out / CODEX).is_file())
        self.assertFalse((self.out / COPILOT).exists())
        self.assertEqual(list(self.build.glob(".orkyna-*")), [])

    @unittest.skipUnless(os.open in os.supports_dir_fd, "Descripteurs relatifs POSIX")
    def test_audit_denies_relative_writes_with_an_unrelated_directory_fd(self):
        for operation in ("os.open('essai', os.O_WRONLY | os.O_CREAT, dir_fd=fd)",
                          "os.mkdir('essai', dir_fd=fd)"):
            code = f"import os; fd=os.open('examples', os.O_RDONLY); {operation}"
            result = self.python("-c", code, "render", write_root=self.build)
            self.assertIn("AssertionError", result.stderr)

    def test_audit_exception_is_limited_to_generation_in_build(self):
        for code, args, reason in (
            ("open('examples/sample/direct.json')", ["render"], "ticket interdite"),
            ("open('examples/leak', 'w')", ["render"], "écriture interdite"),
            ("open('build/leak', 'w')", ["render", "--check"], "écriture interdite"),
            ("open('build/leak', 'w')", ["doctor"], "écriture interdite"),
            ("open('build/leak', 'w')", ["triage"], "écriture interdite"),
            ("import sys; sys.audit('socket.connect')", ["render"], "Réseau interdit"),
            ("import sys; sys.audit('subprocess.Popen')", ["render"], "Opération interdite"),
        ):
            with self.subTest(probe=code, args=args), patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
                result = self.python("-c", code, *args, write_root=self.build)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(reason, result.stderr)
