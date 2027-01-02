"""F17 — vérifier séparément chemins, mentions, déclarations et relations."""

from copy import deepcopy
from dataclasses import replace
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

import offline  # noqa: F401
from codemap_generic_fixture import EXPECTED, FILES, FixtureProvider, QUERY, atelier
import codemap_web_fixture as web
from orkyna.codemap import (Access, Declaration, LocalBuilder, LocalReader, MapError, MemoryReader,
                            Scope, hypothesis, suggest)
from orkyna.codemap import files, local, storage
from orkyna.codemap.format import encode
from orkyna.mcp_server.cli import local_reader
from orkyna.mcp_server.projection import project
from orkyna.mcp_server.tools import MapTools, catalog
from test_codemap_web import WEB


class GenericCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = atelier(self.base / "Projet démo")
        self.index = self.base / "v3.json"
        self.scope = Scope("atelier", self.root, self.index, ("private",))
        grants = frozenset({"read", "verify", "search", "build", "update", "provider"})
        self.access = Access(self.scope, grants, "local")
        self.mentor = replace(self.access, mode="mentor")
        self.reader = LocalReader(self.mentor, extractors="generic")
        self.provider = FixtureProvider()

    def write(self, op="build", access=None, **options):
        builder = LocalBuilder(access or self.access, extractors="generic", **options)
        return builder.write(op, write_index=True)

    def build(self, **options):
        answer = self.write(**options)
        self.assertEqual(answer["reason"], "ok", answer)
        return answer


class Generic(GenericCase):
    def test_t106_t107_inventory_and_logical_directories(self):
        legacy = replace(self.access, scope=replace(self.scope, index=self.base / "v1.json"))
        v1 = LocalBuilder(legacy).write("build", write_index=True)
        self.assertEqual([v1["coverage"][k] for k in ("inspected", "analyzed", "unsupported",
                                                      "ignored", "excluded")], [13, 2, 9, 2, 4])
        before = legacy.scope.index.read_bytes()
        self.assertEqual(self.write("update", access=legacy)["reason"], "rebuild_required")
        self.assertEqual(before, legacy.scope.index.read_bytes())
        self.build()
        self.assertEqual(LocalReader(self.mentor).query("status")["reason"], "rebuild_required")
        for reader in self.reader, self.reader.freeze():
            status = reader.query("status", limit=100)
            self.assertEqual(status["schema_version"], "orkyna.map.response/3")
            c = status["coverage"]
            self.assertEqual((c["text_files"], c["symbol_files"], c["relation_files"]), (10, 2, 2))
            self.assertTrue(c["partial"])
            rows = {r["path"]: r for r in status["results"]["files"]}
            self.assertEqual(set(rows), set(FILES))
            for name, reason in (("opaque.xyz", "binary"), ("corrupt.raw", "encoding"),
                                 ("large.raw", "size_limit")):
                row = rows["data/" + name]
                self.assertEqual(row["capabilities"], ["inventory"])
                self.assertEqual(row["reason"], reason)
            self.assertIsNone(rows["ui/card.ts"]["language"])
            self.assertEqual(rows["rules/NOTICE"]["capabilities"], ["inventory", "text"])
            with patch.object(os, "scandir", side_effect=AssertionError):
                tree = reader.query("status", directory=".")["results"]
                self.assertEqual([d["path"] for d in tree["directories"]],
                                 ["api", "core", "data", "engine", "notes", "rules", "ui"])
                self.assertFalse(tree["files"])
                self.assertEqual(reader.query("status", directory="rule")["reason"], "not_found")
                self.assertEqual(reader.query("status", directory="rules/x")["reason"], "not_found")
                direct = reader.query("status", directory="rules", limit=1)
                self.assertTrue(direct["truncated"])
                self.assertEqual(direct["results"]["files"][0]["path"], "rules/NOTICE")
            with patch.object(reader, "_load", side_effect=AssertionError):
                for bad in ("", "a//b", "a/.", "a/..", "../p", "private", ".env", "C:/", "\\", "/",
                            "a/", "x.", "a\u0000b", False):
                    self.assertEqual(reader.query("status", directory=bad)["code"], 2, bad)

    def test_t108_one_pass_no_source_in_fast_mode_and_exact_total(self):
        self.build()
        for reader in self.reader, self.reader.freeze():
            with patch.object(local, "inventory", wraps=local.inventory) as inventory:
                found = reader.query("find", symbol="QuoteRate")
                inventory.assert_not_called()
                self.assertNotIn("candidates", found["results"])
                result = reader.query("find", **QUERY)
                inventory.assert_called_once()
            self.assertEqual((result["metrics"]["read"], result["metrics"]["bytes"]), (12, 473))
            data = result["results"]
            self.assertEqual((data["total"], data["candidate_total"]), (0, 8))
            self.assertEqual(data["candidates"], [
                dict(path=p, line=n, column=c, evidence="text") for p, n, c in EXPECTED])
            limited = reader.query("find", **QUERY, limit=2)
            self.assertTrue(limited["truncated"])
            self.assertEqual(limited["results"]["candidate_total"], 8)
            self.assertEqual(limited["results"]["candidates"], data["candidates"][:2])
            for op in ("workset", "impact"):
                self.assertEqual(reader.query(op, symbol="QuoteRate")["reason"], "not_found")
                self.assertEqual(reader.query(op, symbol="core.rates.apply_rate")["results"]["total"], 1)
        self.assertNotIn(b"QuoteRate", self.index.read_bytes())

    def test_t108_unicode_and_t117_streaming_long_line(self):
        (self.root / "d").write_bytes("é🧭 Mot Mot\r\nMoté mot _Mot 0Mot Mot\nMöt Mo\u0308t".encode())
        (self.root / "long").write_bytes(b"X " * (files.MAX_FILE // 2))
        self.build()
        def find(name):
            return self.reader.query("find", symbol=name, verify=True, candidates=True, limit=5)

        for bad in ("a.b", "a*", "m\u0308", "a\n", "a b", "a" * 129):
            self.assertEqual(find(bad)["code"], 2)
        self.assertEqual(find("Möt")["results"]["candidate_total"], 1)
        hits = find("Mot")["results"]["candidates"]
        self.assertEqual([(h["line"], h["column"]) for h in hits], [(1, 7), (1, 11), (2, 20)])
        many = find("X")
        self.assertEqual(many["results"]["candidate_total"], files.MAX_FILE // 2)
        self.assertEqual(len(many["results"]["candidates"]), 5)

    def test_t109_invented_path_language_and_name_without_registry(self):
        name, language, suffix = ["X" + uuid4().hex for _ in range(3)]
        path = f"backend/{uuid4().hex}.{suffix}"
        (self.root / "backend").mkdir()
        (self.root / path).write_bytes(f"🧭\nrègle {name}\n".encode())
        self.build()
        opts = dict(symbol=name, candidates=True, verify=True)
        result = self.reader.query("find", **opts)["results"]
        self.assertEqual((result["total"], result["candidate_total"]), (0, 1))
        other = replace(self.access, scope=replace(self.scope, index=self.base / "other.json"))
        self.provider.facts[path] = [Declaration(2, name, "rule", language)]
        self.build(access=other, provider=self.provider)
        reader = LocalReader(other, extractors="generic").freeze()
        result = reader.query("find", **opts)["results"]
        d, = result["matches"]
        self.assertEqual((d["path"], d["line"], d["language"]), (path, 2, language))
        self.assertNotIn("column", d)
        self.assertFalse(suggest(reader, name)["results"]["relations_known"])
        self.assertEqual(hypothesis(reader, name, self.reader, "apply_rate")
                         ["results"]["certainty"], "declared")
        self.assertEqual(suggest(self.reader, name)["reason"], "not_found")
        self.assertEqual(reader.query("status")["coverage"]["symbol_files"], 5)

    def test_t110_t111_ambiguity_overloads_and_no_relation_by_name(self):
        self.provider.facts["engine/lib.rs"] *= 2
        self.provider.facts["else.test"] = [Declaration(1, "apply_rate", "rule", "python", n)
                                            for n in (0, 1)]
        (self.root / "else.test").write_bytes(b"apply_rate apply_rate\n")
        (self.root / "broken.py").write_bytes(b"def QuoteRate(\n")
        self.build(provider=self.provider)
        self.assertNotIn("broken.py", self.provider.calls)
        bad = next(f for f in self.reader.query("status", limit=100)["results"]["files"]
                   if f["path"] == "broken.py")
        self.assertEqual((bad["state"], bad["capabilities"]), ("error", ["inventory", "text"]))
        for reader in self.reader, self.reader.freeze():
            result = reader.query("find", **QUERY)["results"]
            self.assertEqual((result["total"], result["candidate_total"]), (2, 9))
            self.assertEqual(len({m["id"] for m in result["matches"]}), 2)
            self.assertEqual(reader.query("find", symbol="apply_rate")["results"]["total"], 3)
            for op, key in (("impact", "callers"), ("workset", "files")):
                self.assertEqual(reader.query(op, symbol="QuoteRate")["reason"], "ambiguous")
                for d in result["matches"]:
                    answer = reader.query(op, symbol=d["id"], include_related=True)
                    self.assertIn("relations_unknown", answer["limits"])
                    unknown = answer["results"]
                    self.assertEqual(unknown["definition"], d)
                    self.assertFalse(unknown["relations_known"])
                    self.assertIsNone(unknown["total"])
                    self.assertEqual((unknown[key], unknown["related"]), ([], []))
                known = reader.query(op, symbol="core.rates.apply_rate")["results"]
                self.assertEqual(known["total"], 1)
                self.assertTrue(known["relations_known"])

    def test_t111_web_facts_replayed_without_grammars(self):
        from orkyna.codemap.web import Facts

        (self.root / "api/controller.php").write_bytes(b"<?php function handle() {}\n")

        def fixture(path, data):
            facts = Facts(path, data, {}, ())
            if facts.lang == "php":
                handler = facts.declare(None, "handle", "function", facts.root)
                facts.site(handler, None, "route", lookup="GET /api/total")
            elif facts.lang == "typescript":
                facts.site(facts.root, None, "fetch", lookup="GET /api/total")
            else:
                facts.diagnostic("syntax")
                return facts.result(failed=True)
            return facts.result()

        options = dict(with_web=True, provider=self.provider)
        with patch("orkyna.codemap.web.util.find_spec", return_value=None):
            self.assertEqual(self.write(**options)["reason"], "web_unavailable")
        with (patch("orkyna.codemap.web.parsers", return_value={}),
              patch("orkyna.codemap.web.WebExtractor.__call__", side_effect=fixture)):
            self.build(**options)
        self.assertNotIn("ui/Card.vue", self.provider.calls)
        self.assertNotIn("api/controller.php", self.provider.calls)
        with patch("orkyna.codemap.web.parsers", side_effect=AssertionError):
            reader = self.reader.freeze()
            status = reader.query("status", directory="ui", verify=True)
            vue = status["results"]["files"][0]
            self.assertEqual((vue["state"], vue["reason"]), ("error", "analysis_error"))
            self.assertEqual(vue["diagnostics"][0]["reason"], "syntax")
            answer = reader.query("impact", symbol="handle", include_related=True)
            hit, = answer["results"]["related"]
            self.assertEqual((hit["certainty"], hit["proof"][0]["kind"]), ("hypothesis", "http"))
            self.assertEqual(reader.query("find", **QUERY)["results"]["candidate_total"], 8)

    @WEB
    def test_t111_web_and_foreign_declaration_never_cross_resolve(self):
        scope = replace(self.scope, root=web.boutique(self.base / "Boutique"))
        access = replace(self.access, scope=scope)
        (scope.root / "other.zz").write_bytes(b"total\n")
        self.provider.facts["other.zz"] = [Declaration(1, "total", "function", "php")]
        self.build(access=access, with_web=True, provider=self.provider)
        self.assertFalse(any(f.endswith((".php", ".ts", ".js", ".vue")) for f in self.provider.calls))
        with patch("orkyna.codemap.web.parsers", side_effect=AssertionError):
            reader = LocalReader(access, extractors="generic").freeze()
            answer = reader.query("impact", symbol=web.PRICE, include_related=True, depth=8, verify=True)
            self.assertEqual(answer["results"]["callers"][0]["symbol"]["name"], web.CONTROLLER)
            self.assertTrue(any(hit["certainty"] == "hypothesis" and
                                any(edge["kind"] == "http" for edge in hit["proof"])
                                for hit in answer["results"]["related"]))

    def test_t113_rights_revocation_and_memory(self):
        self.build()
        memory = MemoryReader(self.mentor, self.index.read_bytes(), extractors="generic")
        with patch.object(os, "open", side_effect=AssertionError):
            self.assertEqual(memory.query("status")["reason"], "ok")
            self.assertEqual(self.reader.query("find", symbol="x", candidates=True)["code"], 2)
            for reader in self.reader, memory:
                for denied in ("read", "verify", "search"):
                    reader.access = replace(self.mentor, denied=frozenset({denied}))
                    refusal = reader.query("find", **QUERY)
                    self.assertEqual(refusal["reason"], "permission_denied")
                    self.assertFalse(refusal["results"])
        permitted = True
        memory.access = replace(self.mentor, permit=lambda _, op: op != "search" or permitted)
        def revoke(*args):
            nonlocal permitted
            data = files.inventory(*args)
            permitted = False
            return data
        with patch.object(local, "inventory", revoke):
            denied = memory.query("find", **QUERY)
        self.assertEqual(denied["reason"], "permission_denied")
        self.assertFalse(denied["results"] or denied["coverage"])
        self.assertEqual(hypothesis(memory, "apply_rate", self.reader, "amount")["reason"], "ok")
        memory.access = replace(self.mentor, denied=frozenset({"read"}))
        self.assertEqual(hypothesis(memory, "apply_rate", self.reader, "amount")["results"], {})

    def test_t114_stale_reuse_removal_and_configuration(self):
        self.build(provider=self.provider)
        initial = self.index.read_bytes()
        self.provider.calls.clear()
        same = self.build(op="update", provider=self.provider)
        self.assertFalse(same["results"]["published"] or self.provider.calls)
        self.assertEqual(same["metrics"]["reused"], 13)
        self.provider.version = "2"
        for options in ({}, {"provider": self.provider}, {"with_web": True}):
            self.assertEqual(self.write("update", **options)["reason"], "rebuild_required")
        self.assertEqual(self.index.read_bytes(), initial)
        self.provider.version = "1.0"
        path = self.root / "api/rates.go"
        old = path.stat()
        path.write_bytes(path.read_bytes().replace(b"QuoteRate", b"OtherRate"))
        os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
        for reader in self.reader, self.reader.freeze():
            answer = reader.query("find", **QUERY)
            self.assertEqual((answer["reason"], answer["results"]), ("stale", {}))
        self.provider.facts["api/rates.go"] = []
        self.build(op="update", provider=self.provider)
        self.assertEqual(self.provider.calls, ["api/rates.go"])
        result = self.reader.query("find", **QUERY)["results"]
        self.assertEqual((result["total"], result["candidate_total"]), (1, 7))
        renamed = path.rename(self.root / "else.new")
        changes = self.build(op="update", provider=self.provider)["results"]["changes"]
        self.assertEqual(changes, {"added": 1, "modified": 0, "removed": 1})
        renamed.unlink()
        self.build(op="update", provider=self.provider)
        self.assertNotIn(b"else.new", self.index.read_bytes())

    def test_t115_recomputed_checksums_scope_and_race(self):
        self.build(provider=self.provider)
        original = self.index.read_bytes()
        data = json.loads(original)
        del data["checksum"]
        for field, value in (("provider", "python"), ("capabilities", ["inventory"]),
                             ("sites", [{}]), ("lines", True), ("language", "Rust"),
                             ("reason", "secret"), ("symbols", [])):
            altered = deepcopy(data)
            row = next(f for f in altered["files"] if f["path"] == "api/rates.go")
            row[field] = value
            with self.assertRaisesRegex(MapError, "invalid_index"):
                MemoryReader(self.mentor, encode(altered), extractors="generic")
        for key, value in (("line", True), ("name", "Other"), ("ordinal", False),
                           ("path", "else"), ("signature", "SENTINELLE")):
            altered = deepcopy(data)
            row = next(f for f in altered["files"] if f["path"] == "api/rates.go")
            row["symbols"][0][key] = value
            with self.assertRaisesRegex(MapError, "invalid_index"):
                MemoryReader(self.mentor, encode(altered), extractors="generic")
        other = replace(self.mentor, scope=replace(self.scope, project="other"))
        self.assertEqual(LocalReader(other, extractors="generic").query("status")["reason"],
                         "scope_mismatch")
        self.assertEqual(self.write()["reason"], "index_exists")
        (self.root / "added").write_bytes(b"new")
        with patch.object(storage, "current", return_value=b"other"):
            self.assertEqual(self.write("update", provider=self.provider)["reason"], "index_changed")
        self.assertEqual(self.index.read_bytes(), original)

    def test_t116_t117_limits_and_confidentiality(self):
        for key, reason in (("MAX_ENTRIES", "entry_limit"), ("MAX_BYTES", "volume_limit"),
                            ("MAX_DEPTH", "depth_limit")):
            with patch.object(files, key, 0):
                self.assertEqual(self.write()["reason"], reason)
        self.build(provider=self.provider)
        self.assertEqual(set(self.provider.calls), {p for p, text in FILES.items()
                                                   if isinstance(text, str) and not p.endswith(".py")})
        for data in self.index.read_bytes(), json.dumps(self.reader.query("find", **QUERY)).encode():
            for marker in (b"SAMPLE_LITERAL_731", b"MASKED_DATA_182", b".env.local",
                           b"hidden.zz", b"tiers.go", b"skip.png", str(self.root).encode()):
                self.assertNotIn(marker, data)

    def test_t118_mcp_closed_catalog_parity_and_permissions(self):
        self.build(provider=self.provider)
        old, new = catalog(), catalog(generic=True)
        self.assertEqual(len(new), 4)
        for index, field in enumerate(("directory", "candidates")):
            self.assertNotIn(field, old[index]["inputSchema"]["properties"])
            self.assertIn(field, new[index]["inputSchema"]["properties"])
        with self.assertRaisesRegex(MapError, "invalid_request"):
            local_reader(self.scope, "generic", False, True)
        denied = MapTools(local_reader(self.scope, "generic", True))
        self.assertEqual(denied.call("find", QUERY)["reason"], "permission_denied")
        for reader in local_reader(self.scope, "generic", True, True), self.reader.freeze():
            tools = MapTools(reader)
            for op, args in (("status", {"directory": "."}), ("find", QUERY),
                             ("impact", {"symbol": "QuoteRate"}), ("workset", {"symbol": "apply_rate"})):
                response = tools.call(op, args)
                self.assertEqual(response, project(self.reader.query(op, **args)))
                self.assertEqual(response["projection_version"], "orkyna.mcp.map/2")
            for key in ("ctags_bin", "with_web", "provider", "root", "write_index"):
                self.assertEqual(tools.call("find", QUERY | {key: "x"})["reason"], "invalid_request")
            self.assertEqual(tools.call("find", QUERY | {"verify": False})["code"], 2)
        result = self.reader.query("find", **QUERY)
        result["coverage"]["by_language"][0]["private"] = "SENTINELLE"
        result["results"]["candidates"][0]["excerpt"] = "SENTINELLE"
        result["results"]["matches"][0]["signature"] = "SENTINELLE"
        self.assertNotIn("SENTINELLE", json.dumps(project(result)))

    def test_t117_language_groups_and_response_are_bounded(self):
        for i in range(70):
            path = f"item.f{i}"
            (self.root / path).write_bytes(b"X\n")
            self.provider.facts[path] = [Declaration(1, "X", "rule", f"Language{i}")]
        self.build(provider=self.provider)
        result = self.reader.query("find", symbol="X", limit=100)
        self.assertEqual(result["results"]["total"], 70)
        self.assertEqual(len(result["coverage"]["by_language"]), 64)
        self.assertIn("languages", result["limits"])
        self.assertTrue(result["truncated"])
        self.assertLess(len(json.dumps(result).encode()), 1024 * 1024)
