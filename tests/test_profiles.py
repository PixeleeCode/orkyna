from dataclasses import replace
import json
from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

from test_triage import ROOT, SAMPLE
from orkyna.policy import Role
from orkyna.profiles import Instructions, compose, parse_profiles, prepare
from orkyna.project import InvalidProject
from orkyna.render import codex, copilot, render_files


CONFIG = (SAMPLE / "profiles.toml").read_text(encoding="utf-8")
CODEX = "codex/orkyna-triage.toml"
COPILOT = "copilot/orkyna-triage.agent.md"


class ProfileTests(unittest.TestCase):
    def decode(self, files):
        agent = tomllib.loads(files[CODEX].decode("utf-8"))
        self.assertEqual(agent.keys(), {"name", "description", "developer_instructions"})
        self.assertEqual(agent["name"], "orkyna-triage")

        # Sous-ensemble émis seulement. Trois lignes fixes à valeurs JSON.
        opening, name, description, tools, closing, body = files[COPILOT].decode().split("\n", 5)
        self.assertEqual((opening, tools, closing), ("---", "tools: []", "---"))
        self.assertTrue(name.startswith("name: "))
        self.assertTrue(description.startswith("description: "))
        self.assertEqual(json.loads(name[6:]), "Orkyna Triage")
        self.assertEqual(json.loads(description[13:]), agent["description"])
        self.assertEqual(body, agent["developer_instructions"])
        return Instructions(agent["description"], body)

    def test_exact_fixtures_and_decoded_instructions(self):
        profile, instructions, warnings = prepare(ROOT, "sample")
        self.assertEqual(warnings, [])
        files = render_files(profile, instructions, "both")
        self.assertEqual(files.keys(), {CODEX, COPILOT})
        for name, content in files.items():
            reference = ROOT / "tests/fixtures" / Path(name).name
            self.assertEqual(content, reference.read_bytes())
            self.assertNotIn(b"\r", content)
            self.assertFalse(content.startswith(b"\xef\xbb\xbf"))
            self.assertTrue(content.endswith(b"\n"))
            self.assertFalse(content.endswith(b"\n\n"))
        self.assertEqual(self.decode(files), instructions)

    def test_round_trip_special_text_and_fixed_header(self):
        description = 'Été 漢字 🐍 "C:\\test" # : """\n---\ntools: ["write"]\x7f\x85\u2028\u2029'
        mission = '  ~~~txt\r\n"\\" : # é 🦋 """\r\n---\r\nname: "faux"  \r\n~~~\r\n'
        profile = replace(parse_profiles(CONFIG, "triage"), description=description)
        instructions = compose(Role("triage", mission), profile, {}, {})
        self.assertTrue(instructions.body.startswith(mission.replace("\r\n", "\n") + "\n"))
        with patch("builtins.open", side_effect=AssertionError), patch.object(
            Path, "open", side_effect=AssertionError,
        ):
            files = {CODEX: codex("orkyna-triage", instructions),
                     COPILOT: copilot("Orkyna Triage", instructions)}
        self.assertEqual(self.decode(files), instructions)

    def test_alias_is_local_to_one_target(self):
        profile, instructions, _ = prepare(ROOT, "sample")
        original = render_files(profile, instructions, "both")
        for old, new, unchanged in (
            ("orkyna-triage", "triage-bis", COPILOT),
            ("Orkyna Triage", "Analyse locale", CODEX),
        ):
            changed = parse_profiles(CONFIG.replace(old, new, 1), "triage")
            files = render_files(changed, instructions, "both")
            self.assertEqual(files[unchanged], original[unchanged])
            self.assertNotEqual(files, original)
            self.assertIn(new.encode(), b"".join(files.values()))
            if unchanged == COPILOT:
                self.assertIn("codex/triage-bis.toml", files)

    def test_strict_schema_names_and_references(self):
        for old, new in (
            ("schema_version = 1", "schema_version = true"),
            ("schema_version = 1", "schema_version = 1.0"),
            ("schema_version = 1", 'schema_version = "1"'),
            ("schema_version = 1", ""),
            ("schema_version = 1", "schema_version = 2"),
            ("roles.triage", "roles.inconnu"),
            ("required_skills = []", "required_skills = false"),
            ("optional_skills = []", 'optional_skills = ["../ticket"]'),
            ("before = []", 'before = ["a", "A"]'),
            ("before = []", "before = [42]"),
            ("after = []", 'after = ["répertoire/fichier"]'),
            ("after = []", 'after = ["NUL"]'),
            ("after = []", ""),
            ("description =", "extra = true\ndescription ="),
            ('"source", ', ""),
            ('"orkyna-triage"', "42"),
            ('"orkyna-triage"', '"../triage"'),
            ('"orkyna-triage"', '"ExPLORER"'),
            ('"orkyna-triage"', '"worker"'),
            ('"orkyna-triage"', '"DEFAULT"'),
            ('"Orkyna Triage"', '" Triage"'),
            ('"Orkyna Triage"', '"A\\ntools: []"'),
            ("orkyna-triage.agent.md", "../triage.agent.md"),
            ("orkyna-triage.agent.md", "con.agent.md"),
            ("orkyna-triage.agent.md", "triage.md"),
            ("filename =", 'model = "test"\nfilename ='),
            ("filename =", 'tools = []\nfilename ='),
        ):
            with self.subTest(field=old, replacement=new), self.assertRaises(InvalidProject):
                parse_profiles(CONFIG.replace(old, new), "triage")

    def test_collisions_are_per_target_and_case_insensitive(self):
        other = CONFIG[CONFIG.index("[roles."):].replace("roles.triage", "roles.autre")
        other = other.replace("orkyna-triage", "second").replace("Orkyna Triage", "Second")
        for field, value in (
            ('"second"', '"ORKYNA-TRIAGE"'),
            ('"Second"', '"ORKYNA TRIAGE"'),
            ("second.agent.md", "ORKYNA-TRIAGE.agent.md"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(InvalidProject, "target_collision"):
                parse_profiles(CONFIG + "\n" + other.replace(field, value), "triage")
        with self.assertRaisesRegex(InvalidProject, "invalid_role"):
            parse_profiles(CONFIG + "\n" + other, "triage")
        parse_profiles(CONFIG.replace("Orkyna Triage", "orkyna-triage"), "triage")
