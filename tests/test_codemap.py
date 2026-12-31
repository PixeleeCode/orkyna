"""T23 et T27 — mêmes questions avec ou sans stockage local."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import offline  # noqa: F401 — interdit également le réseau dans les tests d'API
from codemap_fixture import CALLERS, PORT, PRICE, boutique
from orkyna.codemap import Access, LocalBuilder, LocalReader, Scope, suggest


class MapCase(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = boutique(self.base / "Boutique démo")
        self.index = self.base / "carte.json"
        self.scope = Scope("boutique", self.root, self.index)
        self.access = Access(self.scope, frozenset({"read", "verify", "build", "update"}), "local")
        self.builder = LocalBuilder(self.access)
        self.reader = LocalReader(Access(self.scope, frozenset({"read", "verify"})))

    def build(self):
        result = self.builder.write("build", write_index=True)
        self.assertEqual(result["code"], 0, result)
        return result

    def source(self, name, data):
        (self.root / name).write_bytes(data.encode())


class ReaderContract(MapCase):
    def test_same_queries_on_both_readers(self):
        self.build()
        memory = self.reader.freeze()
        for op, options in [
            ("status", {}), ("status", {"verify": True}), ("find", {"symbol": "valider"}),
            ("find", {"symbol": "introuvable"}), ("impact", {"symbol": "valider"}),
            ("impact", {"symbol": PRICE}), ("impact", {"symbol": CALLERS[0]}),
            ("workset", {"symbol": PRICE, "limit": 2}),
        ]:
            with self.subTest(op=op, options=options):
                self.assertEqual(self.reader.query(op, **options), memory.query(op, **options))
        self.index.unlink()
        self.assertEqual(suggest(memory, PRICE)["results"]["files"][0]["path"], "boutique/devis.py")
        self.assertEqual(suggest(self.reader, PRICE)["reason"], "index_missing")
        self.assertFalse(self.index.exists())

    def test_chain_alias_homonym_and_unknown_targets(self):
        self.build()
        for reader in self.reader, self.reader.freeze():
            status = reader.query("status", verify=True)
            self.assertEqual(status["freshness"], "fresh")
            self.assertEqual(status["coverage"], dict(inspected=9, analyzed=8, unsupported=1,
                                                       ignored=0, excluded=1, errors=0, partial=True))
            self.assertTrue(any(f["path"] == "interface.vue" and f["state"] == "unsupported"
                                for f in status["results"]["files"]))
            self.assertEqual(reader.query("find", symbol="inconnu")["results"]["matches"], [])
            found = reader.query("find", symbol="valider")
            self.assertEqual(found["freshness"], "unchecked")
            matches = found["results"]["matches"]
            self.assertEqual([(m["name"], m["line"]) for m in matches], [(PORT, 3), (PRICE, 3)])
            self.assertEqual(reader.query("impact", symbol="valider")["reason"], "ambiguous")
            self.assertEqual(reader.query("impact", symbol=PORT)["results"]["callers"], [])
            impact = reader.query("impact", symbol=PRICE, depth=3)
            result = impact["results"]
            self.assertEqual(result["definition"]["path"], "boutique/prix.py")
            self.assertEqual([x["symbol"]["name"] for x in result["callers"]], CALLERS)
            self.assertEqual([x["distance"] for x in result["callers"]], [1, 2, 3])
            test = result["callers"][-1]
            self.assertTrue(test["test"])
            self.assertEqual([e["line"] for e in test["proof"]], [4, 4, 4])
            edge = test["proof"][0]
            self.assertEqual((edge["kind"], edge["path"], edge["import_line"], edge["expression"]),
                             ("call", "boutique/devis.py", 1, "Prix.valider"))
            self.assertEqual(edge["target"], result["definition"]["id"])
            self.assertIn(edge, reader.query("impact", symbol=CALLERS[0])["results"]["outgoing"])
            self.assertTrue(any(e["path"] == "boutique/dynamique.py" and e["target"] is None
                                for e in impact["uncertain"]))
            work = reader.query("workset", symbol=PRICE, limit=2)
            self.assertTrue(work["truncated"])
            self.assertEqual([f["path"] for f in work["results"]["files"]],
                             ["boutique/devis.py", "boutique/commande.py"])
            self.assertEqual(reader.query("workset", symbol=PRICE, limit=3)["results"]["files"][-1]
                             ["path"], "tests/test_commande.py")

    def test_shadowing_rebinding_duplicate_definitions_and_invalid_source(self):
        self.source("a.py", """from boutique.prix import Tarif as Prix
def f(Prix):
    Prix.valider(0)
def g():
    Prix = type
    Prix.valider(1)
def replace_method(other):
    Prix.valider = other
    Prix.valider(2)
def h(): pass
def h(): pass
""")
        self.source("bad.py", "def CONFIDENTIEL(:\n")
        self.build()
        result = self.reader.query("impact", symbol=PRICE)
        self.assertEqual(result["coverage"]["errors"], 1)
        self.assertEqual([x["symbol"]["name"] for x in result["results"]["callers"]], CALLERS)
        self.assertTrue(any(e["method"] == "shadowed" for e in result["uncertain"]))
        self.assertNotIn(b"CONFIDENTIEL", self.index.read_bytes())
        ambiguous = self.reader.query("impact", symbol="a.h")
        self.assertEqual(ambiguous["code"], 1)
        ids = {x["id"] for x in ambiguous["results"]["matches"]}
        self.assertEqual(len(ids), 2)
        self.assertEqual(self.reader.query("impact", symbol=ids.pop())["code"], 0)

    def test_cycles_and_convergence_do_not_duplicate_or_reverse_calls(self):
        self.source("cycle.py", """def a(): d()
def b(): a()
def c(): a()
def d(): c(); b()
""")
        self.build()
        result = self.reader.query("impact", symbol="cycle.a", depth=5)
        self.assertEqual([(x["symbol"]["name"], x["distance"]) for x in result["results"]["callers"]],
                         [("cycle.b", 1), ("cycle.c", 1), ("cycle.d", 2)])
        self.assertFalse(result["truncated"])
        self.assertEqual(self.reader.query("workset", symbol="cycle.a")["results"]["files"], [])

    def test_import_reference_and_call_are_distinct_with_relative_package_alias(self):
        self.source("boutique/usage.py", """from . import prix as p
import boutique.port
from boutique.prix import Tarif
reference = Tarif.valider
def use():
    p.Tarif.valider(1)
    boutique.port.Tarif.valider(2)
""")
        self.source("copie locale.py", "def autre(): pass\nautre()\n")
        self.build()
        price = self.reader.query("impact", symbol=PRICE)["results"]
        kinds = [e["kind"] for e in price["incoming"] if e["path"] == "boutique/usage.py"]
        self.assertEqual(kinds, ["reference", "call"])
        self.assertEqual(self.reader.query("impact", symbol=PORT)["results"]["total"], 1)
        cls = self.reader.query("impact", symbol="boutique.prix.Tarif")["results"]
        self.assertIn("import", [e["kind"] for e in cls["incoming"]])
        self.assertEqual(cls["callers"], [])
        self.assertEqual(self.reader.query("impact", symbol="autre")["results"]["total"], 1)

    def test_full_file_coverage_and_shortened_answer_are_independent(self):
        (self.root / "interface.vue").unlink()
        self.build()
        answer = self.reader.query("find", symbol="valider", limit=1, verify=True)
        self.assertFalse(answer["coverage"]["partial"])
        self.assertTrue(answer["truncated"])
        self.assertTrue(answer["allowed"])
        self.assertEqual(answer["freshness"], "fresh")
