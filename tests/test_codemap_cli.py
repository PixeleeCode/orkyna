"""Accès au disque et aux processus contrôlés par sitecustomize comme pour F08."""

import json
from pathlib import Path

from codemap_fixture import CALLERS, PORT, PRICE, boutique, switch
from test_triage import OfflineCliCase


class MapCliTests(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.tree = boutique(self.root / "Boutique démo")
        self.output = self.root / "build"
        self.output.mkdir()
        self.index = self.output / "carte.json"

    def invoke(self, op, *args, code=0, allow=False, human=False):
        result = self.python("-m", "orkyna", "map", op, "--project", "boutique", "--root",
                             str(self.tree), "--index", str(self.index), *args,
                             *([] if human else ["--json"]),
                             write_root=self.output if allow else None)
        self.assertEqual(result.returncode, code, result.stderr or result.stdout)
        self.assertFalse(result.stderr)
        self.assertNotIn(str(self.root), result.stdout)
        self.assertNotIn("SENTINELLE", result.stdout)
        if human:
            return result.stdout
        answer = json.loads(result.stdout)
        self.assertEqual(answer["code"], code)
        self.assertEqual(answer["schema_version"], "orkyna.map.response/1")
        self.assertEqual(answer["operation"], op)
        return answer

    def test_six_commands_separate_processes_and_exit_codes(self):
        self.invoke("build", "--write-index", allow=True)
        self.assertEqual(self.invoke("status", "--verify")["freshness"], "fresh")
        self.assertEqual(self.invoke("find", "--symbol", "valider")["results"]["total"], 2)
        self.invoke("find", "--symbol", "absent")
        self.invoke("impact", "--symbol", "valider", code=1)
        self.invoke("impact", "--symbol", PRICE, "--depth", "0", code=2)
        self.invoke("impact", "--symbol", PRICE, "--depth", "invalide", code=2)
        self.invoke("find", code=2)
        result = self.invoke("impact", "--symbol", PRICE, "--depth", "3", "--limit", "10",
                             "--verify", "--mode", "mentor")
        self.assertEqual([x["symbol"]["name"] for x in result["results"]["callers"]], CALLERS)
        self.assertTrue(self.invoke("workset", "--symbol", PRICE, "--depth", "3",
                                    "--limit", "2", "--verify")["truncated"])
        self.assertIn("test candidat", self.invoke("impact", "--symbol", PRICE, human=True))
        before = self.index.stat().st_mtime_ns
        self.assertFalse(self.invoke("update", "--write-index")["results"]["published"])
        self.assertEqual(self.index.stat().st_mtime_ns, before)
        switch(self.tree)
        self.assertEqual(self.invoke("status", "--verify", code=1)["reason"], "stale")
        self.invoke("update", "--write-index", allow=True)
        self.assertEqual(self.invoke("impact", "--symbol", PORT)["results"]["total"], 3)
        self.assertEqual(list(self.output.iterdir()), [self.index])

    def test_denials_even_with_output_and_strict_mentor_first_open(self):
        self.invoke("status", "--mode", "mentor", code=1)
        for op in ("build", "update"):
            self.assertEqual(self.invoke(op, code=2, allow=True)["reason"], "confirmation_required")
            self.assertEqual(self.invoke(op, "--mode", "mentor", "--write-index", code=2,
                                         allow=True)["reason"], "mode_denied")
            self.invoke(op, "--mode", "mentor", "--write-index", code=2)
        self.assertEqual(list(self.output.iterdir()), [])
        self.index.write_bytes(b"corrompu")
        self.invoke("status", "--mode", "mentor", "--verify", code=1)
        self.invoke("build", "--write-index", code=2)
        self.invoke("update", "--write-index", code=1)
        self.assertEqual(self.index.read_bytes(), b"corrompu")

    def test_audit_exception_requires_exact_index_and_explicit_command(self):
        for op, name in (("build", "ailleurs"), ("status", "carte.json")):
            result = self.python("-c", "open('build/" + name + "', 'w')",
                                 "map", op, "--write-index", "--index", str(self.index),
                                 write_root=self.output)
            self.assertIn("Ouverture en écriture interdite", result.stderr)
        self.assertEqual(list(Path(self.output).iterdir()), [])
