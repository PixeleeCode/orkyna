"""F11 sans dépendance optionnelle. Le service ne reçoit que le port de lecture."""

from dataclasses import replace
import json
import os
from unittest.mock import patch

from codemap_fixture import PRICE
from orkyna.codemap import Access, LocalReader
from orkyna.codemap import files, storage
from orkyna.mcp_server.cli import local_reader
from orkyna.mcp_server.projection import project
from orkyna.mcp_server.tools import MapTools, catalog
from test_codemap import MapCase


class Service(MapCase):
    def test_t36_catalog_without_reader(self):
        names = {"verify", "limit"}
        graph = names | {"symbol", "depth", "budget", "include_related"}
        for tool, fields in zip(catalog(), [names, names | {"symbol"}, graph, graph], strict=True):
            schema = tool["inputSchema"]
            self.assertEqual(schema["properties"].keys(), fields)
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(schema["required"], ["symbol"] if "symbol" in fields else [])
            self.assertEqual(schema["properties"]["limit"]["default"], 10)

    def test_t37_same_projection_and_single_query_for_memory_and_local(self):
        self.build()
        for reader in self.reader, self.reader.freeze():
            service = MapTools(reader)
            for operation, args in [("status", {}), ("find", {"symbol": "valider"}),
                                    ("impact", {"symbol": PRICE, "verify": True}),
                                    ("workset", {"symbol": PRICE, "limit": 2}),
                                    ("workset", {"symbol": PRICE, "depth": 20, "budget": 50000,
                                                 "limit": 100, "include_related": False})]:
                expected = reader.query(operation, **args)
                with patch.object(reader, "query", wraps=reader.query) as query:
                    actual = service.call(operation, args)
                    query.assert_called_once_with(operation, **args)
                for key in ("code", "reason", "results", "freshness", "limits", "coverage", "uncertain"):
                    self.assertEqual(actual[key], expected[key])
            self.assertEqual(actual["results"]["files"][-1]["reason"], "test_candidate")
            self.assertEqual(service.call("impact", dict(symbol=PRICE, budget=1))["limits"], ["budget"])

    def test_t39_refuse_before_reader_and_without_coercion(self):
        self.build()
        service = MapTools(self.reader)
        invalid = [("status", {name: "SENTINELLE"}) for name in (
            "root", "index", "project", "path", "mode", "exclude", "extractors", "write_index",
            "command", "symbol", "extra", "budget", "include_related")]
        invalid += [("status", {"verify": v}) for v in ("false", 1, None)]
        invalid += [("find", {"symbol": v}) for v in ("", "  ", "x" * 1025, None, False, [], {})]
        invalid += [("find", {}), ("status", None), ("status", []),
                    ("find", dict(symbol=PRICE, depth=2)),
                    ("impact", dict(symbol=PRICE, include_related=True)),
                    ("workset", dict(symbol=PRICE, include_related=0))]
        for field, cap in [("limit", 100), ("depth", 20), ("budget", 50000)]:
            invalid += [("impact", {"symbol": PRICE, field: v})
                        for v in (0, cap + 1, False, True, 1.0, "10", None)]
        with patch.object(self.reader, "query") as query, patch.object(self.reader, "authorize") as check:
            for op, args in invalid:
                with self.subTest(op=op, args=args):
                    refusal = service.call(op, args)
                    self.assertEqual(refusal["reason"], "invalid_request")
                    self.assertNotIn("SENTINELLE", json.dumps(refusal))
            check.assert_not_called()
            query.assert_not_called()
        self.assertEqual(service.call("find", {"symbol": "x" * 1024})["code"], 0)

    def test_t39_denied_effects_no_retry_and_no_source_content_in_fast_mode(self):
        self.build()
        restricted = LocalReader(Access(self.scope))
        with patch.object(restricted, "query") as query:
            self.assertEqual(MapTools(restricted).call("status", {"verify": True})["reason"],
                             "permission_denied")
            restricted.effects = ("read", "unknown")
            self.assertEqual(MapTools(restricted).call("status", {})["reason"], "effects_unknown")
            query.assert_not_called()
        reader = local_reader(self.scope, "python", True)
        with (patch.object(files, "read_file", wraps=files.read_file) as sources,
              patch.object(storage, "read_file", wraps=storage.read_file) as index):
            result = MapTools(reader).call("find", {"symbol": str(self.root / ".env")})
            self.assertEqual(result["results"]["matches"], [])
            self.assertEqual(result["freshness"], "unchecked")
            self.assertEqual(index.call_count, 1)
            self.assertEqual(index.call_args.args[0], self.index)
            # read_file se rappelle une fois après ouverture du répertoire parent.
            self.assertEqual([a.args[0] for a in sources.call_args_list], [self.index])
            self.assertEqual(MapTools(reader).call("status", {"verify": True})["freshness"], "fresh")
            self.assertEqual({a.args[0] for a in sources.call_args_list} - {self.index},
                             {p for p in self.root.rglob("*") if p.is_file() and p.name != ".env"})

    def test_t39_nested_allowlist_and_private_errors(self):
        self.build()
        result = self.reader.query("impact", symbol=PRICE)
        edge = result["results"]["callers"][0]["proof"][0]
        edge.update(route={"path": "a.py", "line": 7, "private": "SENTINELLE"},
                    via=[{"line": 4, "secret": "SENTINELLE"}], config="SENTINELLE")
        for item in (result, result["coverage"], result["results"], result["results"]["definition"]):
            item["secret"] = "SENTINELLE"
        public = json.dumps(project(result))
        for hidden in ("scope", "root_id", "worktree", "SENTINELLE", "config", "extractors"):
            self.assertNotIn(hidden, public)
        with patch.object(self.reader, "query", side_effect=ValueError("SENTINELLE")):
            answer = MapTools(self.reader).call("status", {})
            self.assertEqual(answer["reason"], "reader_error")
            self.assertNotIn("SENTINELLE", json.dumps(answer))
        edge["path"] = "../prive"
        with self.assertRaises(ValueError):
            project(result)

    def test_t41_revoked_during_and_after_query(self):
        self.build()
        for when in ("_load", "query"):
            granted = {"read", "verify"}
            reader = self.reader.freeze()
            reader.access = replace(reader.access, permit=lambda scope, op: op in granted)
            action = getattr(reader, when)

            def revoke(*args, **kwargs):
                result = action(*args, **kwargs)
                granted.clear()
                return result

            with patch.object(reader, when, side_effect=revoke) as called:
                answer = MapTools(reader).call("impact", dict(symbol=PRICE, verify=True))
            self.assertEqual(called.call_count, 1)
            self.assertEqual(answer["reason"], "permission_denied")
            self.assertFalse(answer["results"] or answer["uncertain"] or answer["coverage"])
            self.assertNotIn("boutique", json.dumps(answer))

    def test_t41_pinned_directories_but_replaceable_index(self):
        self.build()
        reader = local_reader(self.scope, "python", True)
        self.root.rename(self.base / "old")
        self.root.mkdir()
        with patch.object(storage, "read_file") as read:
            self.assertEqual(MapTools(reader).call("status", {})["reason"], "scope_mismatch")
            read.assert_not_called()
        directory = self.base / "maps"
        directory.mkdir()
        scope = replace(self.scope, index=directory / "map.json")
        reader = local_reader(scope, "python", False)
        os.rename(directory, self.base / "other")
        directory.mkdir()
        self.assertEqual(MapTools(reader).call("status", {})["reason"], "scope_mismatch")
