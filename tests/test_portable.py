"""F12 — contrats, indépendance du triage et publication des profils portables."""

from contextlib import chdir, redirect_stderr, redirect_stdout
from io import StringIO
from itertools import combinations
import json
import os
from pathlib import Path
import tomllib
import unittest
from unittest.mock import patch

from test_triage import ROOT, OfflineCliCase
from orkyna import cli, output, policy, portable, render
from orkyna.project import InvalidProject, parse_config


EXAMPLE = (ROOT / "examples/portable/profiles.toml").read_text(encoding="utf-8")
ROLE = """
[roles.x7]
description = "Exemple."
mission = "Résume."
rules = []
tools = []
permissions = []
result = "Une phrase."
"""
MINIMAL = "schema_version = 2\n" + ROLE
SECRET = "DONNEE_PRIVEE_784"


def candidates(text, target="both", role=None):
    return render.render_portable(portable.parse_portable(text), target, role)


def subsets(items):
    return [group for count in range(len(items) + 1) for group in combinations(items, count)]


class PortableContract(unittest.TestCase):
    def decode(self, files, name):
        codex = tomllib.loads(files[f"codex/orkyna-{name}.toml"].decode())
        self.assertEqual(codex.keys(), {"name", "description", "developer_instructions"})
        first, *header, last, body = files[f"copilot/orkyna-{name}.agent.md"].decode().split("\n", 5)
        self.assertEqual((first, last), ("---", "---"))
        meta = {key: json.loads(value) for key, value in (line.split(": ", 1) for line in header)}
        self.assertEqual(meta.keys(), {"name", "description", "tools"})
        self.assertEqual(meta["name"], codex["name"])
        self.assertEqual(meta["description"], codex["description"])
        self.assertEqual(body, codex["developer_instructions"])
        return meta, body

    def test_examples_are_exact_and_explain_uses_the_same_translations(self):
        doc = tomllib.loads(EXAMPLE)
        files, rows = candidates(EXAMPLE)
        self.assertEqual(set(doc["roles"]), {"review", "test", "implement"})
        self.assertEqual(len(files), 6)
        self.assertEqual([r["file"] for r in rows], list(files))
        self.assertEqual([(r["role"], r["target"]) for r in rows],
                         [(k, t) for k in sorted(doc["roles"]) for t in ("codex", "copilot")])
        for raw in files.values():
            self.assertTrue(raw.endswith(b"\n"))
            self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\r", raw)
        for row in rows:
            name = row["role"]
            cfg = doc["roles"][name]
            meta, body = self.decode(files, name)
            self.assertEqual(meta["name"], "orkyna-" + name)
            self.assertEqual(meta["description"], cfg["description"])
            self.assertEqual(meta["tools"], [tool.split(".")[1] for tool in cfg["tools"]])
            self.assertEqual(row["emitted_tools"], None if row["target"] == "codex" else meta["tools"])
            self.assertEqual(row["requested_tools"], cfg["tools"])
            self.assertEqual(row["requested_permissions"], cfg["permissions"])
            self.assertEqual(row["mode"], cfg.get("mode", "collaborative"))
            self.assertIs(row["runtime_verified"], False)
            self.assertTrue(row["requires_host"])
            parts = [cfg["mission"], *(doc["rules"][k] for k in cfg["rules"]),
                     "Mode " + row["mode"], "indisponible", cfg["result"]]
            self.assertEqual([body.count(part) for part in parts], [1] * len(parts))
            self.assertEqual([body.index(part) for part in parts], sorted(body.index(p) for p in parts))
            self.assertNotIn("write_allowed", body)

    def test_unicode_header_paragraphs_and_rule_order(self):
        desc = 'Été 漢字 🐍 "C:\\test" #\n---\ntools: ["execute"]\x7f\x85\u2028\u2029'
        mission = '  Étude\r\n\r\n---\nname: "faux"\r  Suite  '
        doc = MINIMAL.replace('"Exemple."', json.dumps(desc, ensure_ascii=False).replace("\x7f", "\\u007f"))
        doc = doc.replace('"Résume."', json.dumps(mission, ensure_ascii=False))
        files, _ = candidates(doc.replace("\n", "\r\n"))
        meta, body = self.decode(files, "x7")
        self.assertEqual(meta["description"], desc)
        self.assertEqual(meta["tools"], [])
        self.assertTrue(body.startswith(mission.replace("\r\n", "\n").replace("\r", "\n") + "\n\n"))
        for raw in files.values():
            self.assertNotIn(b"\r", raw)

    def test_only_consumers_change_and_table_order_is_irrelevant(self):
        original, _ = candidates(EXAMPLE)
        header, *roles = EXAMPLE.split("[roles.")
        self.assertEqual(candidates(header + "".join("[roles." + r for r in reversed(roles))),
                         candidates(EXAMPLE))
        for old, new, affected in (
            ("Cite les faits", "Indique les faits", {"implement", "review"}),
            ("Vérifie les bornes", "Examine les bornes", {"review"}),
        ):
            changed, _ = candidates(EXAMPLE.replace(old, new))
            self.assertEqual({key for key in original if original[key] != changed[key]},
                             {f"{t}/orkyna-{r}.{ext}" for r in affected
                              for t, ext in (("codex", "toml"), ("copilot", "agent.md"))})
        for table, field, added, removed in (
            ("codex", 'name="Essai"', "codex/Essai.toml", "codex/orkyna-test.toml"),
            ("copilot", 'name="Étude locale"', "copilot/orkyna-test.agent.md", "copilot/orkyna-test.agent.md"),
            ("copilot", 'filename="Essai.agent.md"', "copilot/Essai.agent.md", "copilot/orkyna-test.agent.md"),
        ):
            changed, _ = candidates(EXAMPLE + f"\n[roles.test.{table}]\n{field}\n")
            self.assertEqual(changed.keys(), (original.keys() - {removed}) | {added})
            self.assertEqual({k for k in changed if original.get(k) != changed[k]}, {added})

    def test_strict_schema_including_unselected_roles_and_both_aliases(self):
        for old, new in (
            ("= 2", "= true"), ("= 2", "= 1"), ("= 2", "= 2.0"), ("= 2", '= "2"'),
            ("= 2", "= 2\nextra = 1"), ("= 2", "= 2\nrules = []"), ("= 2", "= 2\nschema_version = 2"),
            ("= 2", "= 2\n[rules]\nAA='x'\naa='y'"), ("= 2", "= 2\n[rules]\nprn='x'"),
            ("= 2", "= 2\n[rules]\nr=''"), ("= 2", "= 2\n[rules]\nr=123"),
            (ROLE, ""), (ROLE, "roles = {}"), (ROLE, "roles = []"),
            ("x7", "_id"), ("x7", "a" * 65), ("x7", '"é"'), ("x7", "NuL"),
            ("x7", '"../x"'), ("x7", "com1"), ("x7", "nested.id"),
            ("Exemple.", " "), ('"Résume."', "false"), ('"Une phrase."', "[]"),
            ("rules = []", 'rules = ["absente"]'), ("rules = []", "rules = [1]"),
            ("rules = []", 'rules = ["../r"]'), ("tools = []", 'tools = "read"'),
            ("tools = []", "tools = [{}]"), ("permissions = []", "permissions = false"),
            ("tools = []", 'tools = ["workspace.read","workspace.read"]'),
            ("permissions = []", 'permissions = ["read","read"]'),
            ("Une phrase.", "Résume."), ("rules = []", "rules = []\nmode = []"),
            ("rules = []", 'rules = []\nmode = "Mentor"'),
            *[(f"{key} = ", "unexpected = ") for key in portable.REQUIRED],
        ):
            with self.subTest(value=new), self.assertRaises(InvalidProject):
                candidates(MINIMAL.replace(old, new, 1))
        for tail in (
            ROLE.replace("x7", "X7"), "result='bis'", "model='absent'", "command='absent'",
            "[roles.x7.codex]", "[roles.x7.copilot]", "codex={filename='x.toml'}",
            "codex={name=1}", "codex={name='WORKER'}", "codex={name='Default'}",
            "codex={name='Explorer'}", "codex={name='orkyna-TEST'}", "codex={name='A/B'}",
            "copilot={name='Orkyna-Review'}", "copilot={filename='ORKYNA-test.agent.md'}",
            "copilot={name=' a'}", "copilot={filename='COM1.agent.md'}", "copilot={tools=[]}",
            "copilot={filename='a.md'}", "copilot={filename='../x.agent.md'}",
            "rules2=[]", "mcp_servers={}", "permissions2=['write']",
        ):
            with self.subTest(tail=tail), self.assertRaises(InvalidProject):
                candidates(EXAMPLE + ROLE + tail, "codex", "review")
        for refs in ('"A"', '"a","a"', '"a","b"'):
            doc = "schema_version=2\n[rules]\na='R'\nb='R'\n" + ROLE.replace("rules = []", f"rules=[{refs}]")
            with self.assertRaises(InvalidProject):
                candidates(doc)

    def test_limits_and_missing_translation(self):
        doc = "schema_version=2\n" + "".join(ROLE.replace("x7", f"x{i}") for i in range(64))
        self.assertEqual(len(candidates(doc)[0]), 128)
        with self.assertRaisesRegex(InvalidProject, "role_limit"):
            candidates(doc + ROLE.replace("x7", "extra"))
        with self.assertRaisesRegex(InvalidProject, "body_limit"):
            candidates(MINIMAL.replace("Résume.", "a" * 30_000))
        for mapping in (render.COPILOT_TOOLS, render.CODEX_HOST):
            with patch.dict(mapping, {}, clear=True), self.assertRaisesRegex(InvalidProject, "unsupported_tool"):
                candidates(EXAMPLE)

    def test_all_capability_permission_and_mode_combinations(self):
        effects = {"workspace.edit": "write", "workspace.search": "read", "workspace.read": "read"}
        for mode in ("mentor", "collaborative", "autonomous"):
            for tools in subsets(effects):
                for permissions in subsets(("write", "read")):
                    text = MINIMAL.replace("tools = []", "tools = " + json.dumps(tools))
                    text = text.replace("permissions = []", "permissions = " + json.dumps(permissions))
                    with self.subTest(mode=mode, tools=tools, permissions=permissions):
                        doc = text + f'mode = "{mode}"\n'
                        if ({effects[t] for t in tools} != set(permissions)
                                or mode == "mentor" and "write" in permissions):
                            with self.assertRaises(InvalidProject):
                                candidates(doc)
                        else:
                            files, _ = candidates(doc)
                            meta, body = self.decode(files, "x7")
                            self.assertEqual(meta["tools"], [t.split(".")[1] for t in tools])
                            self.assertIn("arrête l’action", body)
        for value in ("*", "read", "search", "edit", "execute", "workspace.run", "mcp.unknown"):
            with self.assertRaisesRegex(InvalidProject, "unknown_tool"):
                candidates(MINIMAL.replace("tools = []", f'tools = ["{value}"]'))

    def test_profiles_cannot_grant_a_mandate_or_relax_a_denial(self):
        with patch.dict(policy.CENTRAL, {policy.READ: policy.Rule(False, enforced=True)}):
            with patch("orkyna.profiles.check_mandate", side_effect=AssertionError):
                _, rows = candidates(EXAMPLE.replace("roles.implement", "roles.triage"), role="triage")
            self.assertIn("write", rows[0]["requested_permissions"])
            self.assertFalse(rows[0]["runtime_verified"])
            for operation in (policy.READ, policy.WRITE):
                reason, _ = policy.check_mandate(policy.Role("triage", "x"), operation, {operation: True})
                self.assertEqual(reason, "enforced_override")
        with self.assertRaisesRegex(InvalidProject, "invalid_role"):
            parse_config('role="review"\n[readers]\ndirect="direct.json"')
        self.assertEqual(policy.check_mandate(policy.Role("review", "x"), policy.READ, {})[0], "role_denied")


class PortableCli(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.source = self.root / "mes profils"
        self.source.write_bytes(EXAMPLE.encode())
        self.build = self.root / "build"
        self.build.mkdir()
        self.out = self.build / "candidats"

    def invoke(self, *args, target="both", code=0, create=False):
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            result = self.python("-m", "orkyna", "render", "--profiles", str(self.source),
                                 "--target", target, *map(str, args),
                                 write_root=self.build if create else None)
        self.assertEqual(result.returncode, code, result.stderr)
        if code:
            self.assertEqual(result.stdout, "")
        for value in (str(self.root), SECRET, "Traceback"):
            self.assertNotIn(value, result.stdout + result.stderr)
        return result

    def refuse(self, *args):
        errors, stdout = StringIO(), StringIO()
        with chdir(self.root), redirect_stdout(stdout), redirect_stderr(errors):
            try:
                code = cli.main(["render", *map(str, args)])
            except SystemExit as error:
                code = error.code
        self.assertEqual(code, 2, args)
        self.assertEqual(stdout.getvalue(), "")
        self.assertTrue(errors.getvalue())
        for value in (str(self.root), SECRET):
            self.assertNotIn(value, errors.getvalue())
        return errors.getvalue()

    def test_explain_and_selection_are_read_only_and_deterministic(self):
        self.source.write_bytes((EXAMPLE + "\n# " + SECRET).encode())
        plan = self.invoke("--explain")
        self.assertEqual(plan.stderr, "")
        self.assertEqual(json.loads(plan.stdout), {
            "schema_version": "orkyna.profiles.explain/1", "profiles": candidates(EXAMPLE)[1],
        })
        other = self.root / "ailleurs"
        other.mkdir()
        self.source = other / "copie.toml"
        self.source.write_bytes(EXAMPLE.encode())
        self.assertEqual(plan.stdout, self.invoke("--explain").stdout)
        self.invoke("--out", self.out, "--check", code=1)
        self.assertFalse(list(self.build.iterdir()))
        self.assertIn("non vérifiée", self.invoke("--out", self.out, create=True).stderr)
        self.invoke("--out", self.out)
        self.invoke("--out", self.out, "--check")
        self.invoke("--out", self.out, "--check", "--role", "review", code=1)
        self.invoke("--out", self.out, "--role", "review", code=2)
        one = self.build / "un seul"
        self.invoke("--out", one, "--role", "review", target="codex", create=True)
        name = "codex/orkyna-review.toml"
        self.assertEqual((self.out / name).read_bytes(), (one / name).read_bytes())
        self.assertFalse((one / "copilot").exists())
        self.invoke("--out", one, "--role", "review", "--check", target="codex")
        (self.out / name).write_bytes(b"modification")
        self.invoke("--out", self.out, "--check", target="copilot")
        self.invoke("--out", self.out, "--check", target="codex", code=1)
        self.invoke("--out", self.out, code=2)

    def test_fourth_arbitrary_role_only_adds_two_candidates(self):
        self.invoke("--out", self.out, create=True)
        self.source.write_bytes((EXAMPLE + ROLE.replace("x7", "R_8-demo")).encode())
        self.invoke("--out", self.out, "--check", code=1)
        fresh = self.build / "autre"
        self.invoke("--out", fresh, create=True)
        self.invoke("--out", fresh, "--check")
        old = {p.relative_to(self.out) for p in self.out.rglob("*") if p.is_file()}
        new = {p.relative_to(fresh) for p in fresh.rglob("*") if p.is_file()}
        self.assertEqual(len(old), 6)
        self.assertEqual(new - old, {Path("codex/orkyna-R_8-demo.toml"), Path("copilot/orkyna-R_8-demo.agent.md")})
        for item in old:
            self.assertEqual((self.out / item).read_bytes(), (fresh / item).read_bytes())

    def test_cli_mismatch_and_contract_errors_before_delivery(self):
        src = ("--profiles", self.source)
        project = ("--project", "sample")
        args = ("--target", "both", "--out", self.out)
        for invalid in (
            args, src, (*src, "--out", self.out), (*src, "--target", "both"),
            (*src, *project, *args), (*src, *src, *args), (*src, *args, "--explain"),
            (*src, "--target", "codex", "--explain", "--check"), (*project, *args, "--role", "x7"),
            (*project, "--target", "both", "--explain"), (*src, *args, "--role", "Review"),
            (*src, "--target", SECRET, "--explain"), (*src, *args, "--unknown", SECRET),
            ("--profiles", self.project / "profiles.toml", *args),
        ):
            with self.subTest(args=invalid):
                self.refuse(*invalid)
        for path, old, new, reason in (
            (self.config, "triage", "review", "invalid_role"),
            (self.project / "profiles.toml", "roles.triage", "roles.review", "invalid_role"),
            (self.project / "profiles.toml", "schema_version = 1", "schema_version = 2", "invalid_version"),
        ):
            text = path.read_text(encoding="utf-8")
            path.write_bytes(text.replace(old, new).encode())
            self.assertIn(reason, self.refuse(*project, *args))
            path.write_bytes(text.encode())
        self.source.write_bytes((EXAMPLE + ROLE + 'copilot={name="orkyna-review"}').encode())
        self.assertIn("target_collision", self.refuse(*src, *args, "--role", "test"))
        self.source.write_bytes(EXAMPLE.encode())
        with patch.dict(render.COPILOT_TOOLS, {"workspace.read": "read"}, clear=True):
            self.assertIn("unsupported_tool", self.refuse(*src, *args))
        self.assertFalse(list(self.build.iterdir()))

    def test_unsafe_input_output_and_disclosure(self):
        src = ("--profiles", self.source, "--target", "both")
        for content in (b"\xff", SECRET.encode(), b"#" * (portable.MAX_BYTES + 1)):
            self.source.write_bytes(content)
            self.refuse(*src, "--explain")
        self.source.write_bytes(EXAMPLE.encode())
        hard = self.root / "double"
        hard.hardlink_to(self.source)
        self.refuse(*src, "--out", self.out)
        hard.unlink()
        self.refuse("--profiles", self.root, "--target", "both", "--explain")
        link = self.build / "lien"
        external = self.root / "ailleurs"
        external.mkdir()
        (external / "source").write_bytes(EXAMPLE.encode())
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(external), str(link))
            self.addCleanup(link.rmdir)
        else:
            link.symlink_to(external, target_is_directory=True)
            self.addCleanup(link.unlink)
        self.refuse("--profiles", link / "source", "--target", "both", "--explain")
        self.refuse("--profiles", link / ".." / self.source.name, "--target", "both", "--explain")
        for dest in (link / "lot", self.root / "src/profils", ".github/agents", ".codex/agents",
                     "config.toml", "Code/User/prompts", "build/CON", "build/dossier.", "build/.env"):
            self.refuse(*src, "--out", dest)
        for client in ("CODEX_HOME", "COPILOT_HOME"):
            with patch.dict(os.environ, {client: str(self.out / "copilot")}):
                self.refuse(*src, "--out", self.out)
        self.assertFalse(self.out.exists())
        self.out.mkdir()
        (self.out / SECRET).write_bytes(SECRET.encode())
        self.invoke("--out", self.out, "--check", code=1)
        self.invoke("--out", self.out, code=2)

    def test_interruption_preserves_edited_and_third_party_files(self):
        self.out.mkdir()
        move = output._move
        changed = self.out / "codex/orkyna-review.toml"
        marker = self.out / "codex/tiers.txt"

        def interrupt(stage, destination, name):
            if name == "copilot":
                self.assertEqual(len(list(changed.parent.iterdir())), 3)
                changed.write_bytes(b"modification")
                marker.write_bytes(b"tiers")
                raise PermissionError(SECRET)
            move(stage, destination, name)

        with patch.object(output, "_move", interrupt):
            error = self.refuse("--profiles", self.source, "--target", "both", "--out", self.out)
        self.assertIn("nettoyage incomplet", error)
        self.assertEqual(set(self.build.rglob("*")), {self.out, changed.parent, changed, marker})
        self.assertEqual(changed.read_bytes(), b"modification")
        self.assertEqual(marker.read_bytes(), b"tiers")
