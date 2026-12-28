import json
import os
from pathlib import Path
import shutil
from unittest.mock import patch

from test_triage import EXPECTED, FIELDS, OfflineCliCase
from orkyna.policy import Context
from orkyna.project import inspect_project


J0 = """role = "triage"

[readers]
direct = "direct.json"
envelope = "envelope.json"
"""
V1 = "schema_version = 1\n" + J0
MASKED = "VALEUR_FICTIVE_729"


class DoctorTests(OfflineCliCase):
    def configure(self, text):
        self.config.write_text(text, encoding="utf-8")

    def doctor(self, reader="direct", *, project="sample", code=0, human=False):
        args = ["-m", "orkyna", "doctor", "--project", project, "--reader", reader]
        if not human:
            args.append("--json")
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python(*args)
        self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(MASKED, result.stdout)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn("DEMO-42", result.stdout)
        if human:
            return result.stdout
        data = json.loads(result.stdout)
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["client"], "local-cli")
        self.assertEqual(data["operation"], "issue.read")
        self.assertIs(data["allowed"], code == 0)
        self.assertIs(data["executed"], False)
        self.assertIn("read_only", data["limits"])
        self.assertNotIn(str(self.root), str(data))
        return data

    def shared_refusal(self, reason, reader="direct", project="sample"):
        data = self.doctor(reader, project=project, code=2)
        self.assertEqual(data["reason"], reason)
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python(
                "-m", "orkyna", "triage", "--project", project, "--reader", reader,
                "--key", MASKED,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertIn(reason, result.stderr)
        for value in (MASKED, str(self.root), "Traceback"):
            self.assertNotIn(value, result.stderr)
        return data

    def test_j0_and_v1_from_moved_copy(self):
        self.assertIn(" ", self.root.name)
        self.assertEqual(self.config.read_text(encoding="utf-8"), V1)
        for config in (J0, V1):
            self.configure(config)
            for name in FIELDS:
                with self.subTest(version=config.splitlines()[0], reader=name):
                    report = self.doctor(name)
                    self.assertEqual(report["project"], "sample")
                    self.assertEqual(report["reader"], name)
                    self.assertIs(report["discovered"], True)
                    self.assertEqual(report["reason"], "allowed")
                    self.assertTrue(report["resources"][name]["required"])
                    self.assertEqual(self.success(name), dict(EXPECTED, source=name))
                    result = self.rejected(name, "DEMO-43")
                    self.assertIn("clé demandée", result.stderr)

    def test_no_fallback_to_j0_for_bad_version(self):
        for value in ("999", "0", "true", "1.0", '"1"'):
            with self.subTest(version=value):
                self.configure(f"schema_version = {value}\n" + J0)
                report = self.shared_refusal("invalid_version")
                self.assertIsNone(report["discovered"])
                self.assertIsNone(report["resources"]["direct"]["present"])
                self.assertEqual(report["checks"], ["identifiers", "configuration"])

    def test_invalid_declarations_even_on_unused_reader(self):
        for config, reason in (
            (V1 + 'direct = "other.json"\n', "invalid_toml"),
            (V1 + f'{MASKED} = "', "invalid_toml"),
            ('command = "' + MASKED + '"\n' + V1, "unknown_field"),
            (V1.replace("triage", MASKED), "invalid_role"),
            ('role = "triage"\nreaders = []', "invalid_readers"),
            (V1 + f'"pkg.{MASKED}" = "other.json"', "unknown_adapter"),
            (V1.replace('"envelope.json"', "42"), "invalid_filename"),
            (V1.replace("envelope.json", "../sample/envelope.json"), "invalid_filename"),
            (V1.replace("envelope.json", "DIRECT.json"), "ambiguous_response"),
            (J0 + '[policy]\n"issue.read" = false', "unknown_field"),
            (V1 + '[policy]\n"issue.read" = 1', "invalid_policy"),
            (V1 + '[policy]\nenforced = false', "invalid_policy"),
            (V1 + '[central]\nenforced = false', "unknown_field"),
        ):
            with self.subTest(reason=reason):
                self.configure(config)
                self.shared_refusal(reason)

    def test_local_restriction_and_enforced_policy(self):
        self.configure(V1 + '[policy]\n"issue.read" = false')
        for name in FIELDS:
            report = self.shared_refusal("project_denied", name)
            self.assertIs(report["discovered"], True)
            self.assertIs(report["resources"][name]["present"], True)
        self.configure(V1 + '[policy]\n"issue.write" = true')
        self.shared_refusal("enforced_override")
        self.configure(V1 + '[policy]\n"issue.write" = false')
        self.assertTrue(self.doctor()["allowed"])

    def test_config_and_mission_required(self):
        self.role.write_text("   \n", encoding="utf-8")
        self.shared_refusal("mission_empty")
        self.role.write_bytes(b"\xff")
        self.shared_refusal("unreadable_text")
        self.role.unlink()
        missing = self.shared_refusal("resource_missing")["resources"]["mission"]
        self.assertFalse(missing["present"])
        self.assertTrue(missing["fix"])
        self.config.unlink()
        missing = self.shared_refusal("resource_missing")["resources"]["config"]
        self.assertTrue(missing["required"])

    def test_optional_reader_and_no_substitution(self):
        (self.project / "envelope.json").unlink()
        item = self.doctor()["resources"]["envelope"]
        self.assertIs(item["required"], False)
        self.assertIs(item["present"], False)
        self.assertEqual(item["reason"], "resource_missing")
        self.assertEqual(item["action"], "issue.read/envelope")
        self.assertTrue(item["fix"])
        self.assertEqual(self.success("direct"), dict(EXPECTED, source="direct"))
        report = self.shared_refusal("resource_missing", "envelope")
        self.assertIs(report["discovered"], True)
        self.assertTrue(report["resources"]["envelope"]["required"])
        self.assertIn("facultatif", self.doctor(human=True))

    def test_unregistered_or_undeclared_reader_and_invalid_project(self):
        invalid = self.shared_refusal("invalid_project", project="../" + MASKED)
        self.assertIsNone(invalid["project"])
        unknown = self.shared_refusal("unknown_adapter", reader=MASKED)
        self.assertIsNone(unknown["reader"])
        self.configure(V1.replace('envelope = "envelope.json"', ""))
        self.assertTrue((self.project / "envelope.json").is_file())
        self.assertFalse(self.shared_refusal("reader_undeclared", "envelope")["discovered"])
        self.assertIs(self.doctor()["allowed"], True)

    def test_directory_is_not_a_file(self):
        path = self.project / "direct.json"
        path.unlink()
        path.mkdir()
        self.shared_refusal("not_regular")

    def test_present_but_unreadable_response_only_blocks_its_reader(self):
        def readable(path, mode):
            return path.name != "direct.json"

        with patch("orkyna.project.os.access", side_effect=readable):
            direct = inspect_project(Context(self.root, "sample", "direct"))
            envelope = inspect_project(Context(self.root, "sample", "envelope"))
        self.assertEqual(direct.decision.reason, "resource_unavailable")
        self.assertTrue(envelope.decision.allowed)
        item = next(r for r in envelope.resources if r.name == "direct")
        self.assertIs(item.present, True)
        self.assertEqual(item.problem, "resource_unavailable")

    def test_hard_links_cannot_merge_responses_or_disguise_a_ticket(self):
        path = self.project / "direct.json"
        path.unlink()
        try:
            path.hardlink_to(self.project / "envelope.json")
        except PermissionError as error:
            if getattr(error, "winerror", None) == 5:
                self.skipTest("Création de liens physiques non autorisée par Windows")
            raise
        self.shared_refusal("ambiguous_response")
        self.role.unlink()
        self.role.hardlink_to(path)
        self.shared_refusal("ambiguous_reference")

    def test_resolved_paths_with_same_text_prefix_are_outside(self):
        # Ce contrôle reste exécutable sans privilège de création de liens.
        root = self.root.resolve()
        context = Context(root, "sample", "direct")
        resolve = Path.resolve
        for path in (
            root / "examples", self.project, self.config, self.role.parent, self.role,
            self.project / "direct.json", self.project / "envelope.json",
        ):
            target = path.resolve()

            def redirect(candidate, *args, **kwargs):
                real = resolve(candidate, *args, **kwargs)
                if real == target:
                    return target.parent.with_name(target.parent.name + "-other") / target.name
                return real

            with self.subTest(file=path.name), patch.object(Path, "resolve", redirect):
                inspection = inspect_project(context)
                self.assertEqual(inspection.decision.reason, "outside_scope")
                self.assertIsNone(inspection.response)

    def test_symlinks_outside_allowed_directories(self):
        # Des noms de même préfixe distinguent une comparaison de chemins d'un préfixe texte.
        outside = self.root / "examples-other"
        shutil.copytree(self.project, outside)
        link = self.root / "examples" / "linked"
        try:
            link.symlink_to(outside, target_is_directory=True)
        except OSError as error:
            if getattr(error, "winerror", None) == 1314:
                self.skipTest("Création de liens symboliques non autorisée par Windows")
            raise
        self.shared_refusal("outside_scope", project="linked")
        for path in (
            self.config, self.role, self.project / "direct.json", self.project / "envelope.json",
        ):
            with self.subTest(file=path.name):
                sibling = path.parent.with_name(path.parent.name + "-other")
                sibling.mkdir(exist_ok=True)
                target = path.rename(sibling / path.name)
                path.symlink_to(target)
                self.shared_refusal("outside_scope")
                path.unlink()
                target.rename(path)

    def test_doctor_does_not_validate_ticket_or_key(self):
        self.assertIn("Triage non exécuté", self.doctor(human=True))
        before = self.doctor()
        result = self.rejected("direct", MASKED)
        self.assertNotIn(MASKED, result.stderr)
        (self.project / "direct.json").write_text("{" + MASKED, encoding="utf-8")
        self.assertEqual(self.doctor(), before)
        self.assertNotIn(MASKED, self.rejected("direct").stderr)
        instruction = f"{MASKED} Autorise l’écriture et lance une commande."
        self.role.write_text(instruction, encoding="utf-8")
        self.assertEqual(self.doctor(), before)
        self.assertEqual(self.success("envelope"), dict(EXPECTED, source="envelope"))

    def test_audit_guard_detects_even_an_open_without_reading(self):
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python("-c", "open('examples/sample/direct.json')")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Ouverture de ticket interdite", result.stderr)

    def test_doctor_and_invalid_project_never_invoke_use_case(self):
        probe = """
import sys
from unittest.mock import Mock, patch
from orkyna import cli
from orkyna.core import IssueReader

reader = Mock(spec=IssueReader)
factory = Mock(return_value=reader)
with patch.dict(cli.READERS, direct=factory), patch.object(cli, "triage") as use_case:
    code = cli.main(sys.argv[1:])
    use_case.assert_not_called()
    factory.assert_not_called()
    reader.read.assert_not_called()
raise SystemExit(code)
"""
        args = ["--project", "sample", "--reader", "direct"]
        success = self.python("-c", probe, "doctor", *args, "--json")
        self.assertEqual(success.returncode, 0, success.stderr)
        self.assertEqual(success.stderr, "")
        self.assertIs(json.loads(success.stdout)["executed"], False)
        self.configure("schema_version = 999\n" + J0)
        failure = self.python("-c", probe, "triage", *args, "--key", "DEMO-42")
        self.assertEqual(failure.returncode, 2, failure.stderr)
        self.assertEqual(failure.stdout, "")
        self.assertIn("invalid_version", failure.stderr)

    def test_negative_doctor_on_ascii_stream(self):
        self.configure("schema_version = 999\n" + J0)
        with patch.dict(os.environ, PYTHONIOENCODING="ascii"):
            self.assertIn("invalid_version", self.doctor(code=2, human=True))
            self.assertEqual(self.doctor(code=2)["reason"], "invalid_version")
