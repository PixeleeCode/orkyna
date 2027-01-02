"""T36 à T43. Vrais processus surveillés par le même sitecustomize que Map."""

from importlib.util import find_spec
import json
import os
import sys
import unittest

import codemap_fixture as python
import codemap_web_fixture as web
from mcp_client import metadata, python_recipe, session, web_recipe
from orkyna.codemap import Access, LocalReader, Scope
from orkyna.mcp_server.projection import project
from test_codemap_web import WEB
from test_triage import OfflineCliCase

AVAILABLE = find_spec("mcp") is not None
if os.environ.get("ORKYNA_REQUIRE_MCP") == "1" and not AVAILABLE:
    raise RuntimeError("La recette MCP exige orkyna[mcp]")


class Launch(OfflineCliCase):
    def test_t43_help_import_and_missing_extra(self):
        self.assertIn("mcp", self.python("-m", "orkyna", "--help").stdout)
        self.assertIn("--allow-verify", self.python("-m", "orkyna", "mcp", "serve", "--help").stdout)
        result = self.python("-c", "import sys, orkyna.cli, orkyna.codemap, orkyna.mcp_server; "
                             "assert 'mcp' not in sys.modules")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Simuler aussi l'absence du SDK avec extras, en conservant sitecustomize.
        result = self.python("-c", "import sys; sys.modules['mcp'] = None; "
                             "from orkyna.cli import main; sys.exit(main())",
                             "mcp", "serve", "--project", "boutique", "--root", "src", "--index", "index.json")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("orkyna[mcp]", result.stderr)
        (self.root / "src/mcp.py").write_text("raise AssertionError('SENTINELLE')", encoding="utf-8")
        result = self.python("-m", "orkyna", "mcp", "serve", "--project", "boutique",
                             "--root", "src", "--index", "index.json")
        self.assertEqual((result.returncode, result.stdout), (2, ""))
        self.assertIn("mcp_unavailable", result.stderr)
        self.assertNotIn("SENTINELLE", result.stderr)


@unittest.skipUnless(AVAILABLE, "Nécessite orkyna[mcp]")
class Transport(OfflineCliCase):
    def setUp(self):
        super().setUp()
        self.tree = python.boutique(self.root / "Boutique démo")
        self.output = self.root / "build"
        self.output.mkdir()
        self.index = self.output / "carte.json"
        self.options = ["--project", "boutique", "--root", str(self.tree), "--index", str(self.index)]
        self.env = dict(os.environ, PYTHONPATH="src", PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1")
        self.env.pop("ORKYNA_TEST_OUTPUT", None)

    def invoke(self, action, *options):
        result = self.python("-m", "orkyna", "map", action, *self.options, "--json", *options,
                             write_root=self.output if action in ("build", "update") else None)
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def server(self, *, modern=False, verify=True, options=None):
        command = [sys.executable, "-B", "-m", "orkyna", "mcp", "serve", *(options or self.options)]
        if verify:
            command.append("--allow-verify")
        return session(command, self.root, self.env, modern=modern)

    def test_t36_discover_without_opening_index_then_recover(self):
        self.env["ORKYNA_TEST_NO_TICKET"] = "1"  # Toute ouverture JSON échouerait.
        before = self.snapshot()
        with self.server(modern=True) as client:
            tools = client.discover()
            self.assertEqual(client.request("tools/list")["tools"], tools)
            self.assertEqual(client.call("status", failed=True)["reason"], "index_missing")
        self.assertEqual(self.snapshot(), before)

    def test_t37_python_recipe_and_parity(self):
        self.invoke("build", "--write-index")
        scope = Scope("boutique", self.tree, self.index)
        reader = LocalReader(Access(scope, frozenset({"read", "verify"})))
        before = self.snapshot()
        with self.server() as client:
            impact, chosen = python_recipe(client)
            for name, result, options in [("impact", impact, {"depth": 3}), ("workset", chosen, {"limit": 2})]:
                key, value = next(iter(options.items()))
                cli = self.invoke(name, "--symbol", python.PRICE, "--verify", "--" + key, str(value))
                self.assertEqual(result, project(cli))
                self.assertEqual(result, project(reader.query(name, symbol=python.PRICE, verify=True, **options)))
                self.assertNotIn(str(self.root), str(result))
        self.assertEqual(self.snapshot(), before)

    def test_t118_generic_directory_and_opt_in_candidates(self):
        (self.tree / "NOTICE").write_bytes(b"QuoteRate\n")
        self.options.extend(("--extractors", "generic"))
        self.invoke("build", "--write-index")
        expected = self.invoke("find", "--symbol", "QuoteRate", "--verify", "--candidates")
        query = dict(symbol="QuoteRate", candidates=True, verify=True)
        with self.server() as client:
            client.discover()
            self.assertEqual(client.call("find", failed=True, **query)["reason"], "permission_denied")
        for modern in (False, True):
            with self.server(modern=modern, options=self.options + ["--allow-candidates"]) as client:
                tools = client.discover()
                self.assertIn("candidates", tools[1]["inputSchema"]["properties"])
                self.assertEqual(client.call("find", **query), project(expected))
                self.assertEqual(client.call("status", directory="."),
                                 project(self.invoke("status", "--directory", ".")))
                for op in ("impact", "workset"):
                    self.assertEqual(client.call(op, symbol=python.PRICE),
                                     project(self.invoke(op, "--symbol", python.PRICE)))

    @WEB
    def test_t38_t40_web_publication_in_live_server(self):
        self.tree = web.boutique(self.root / "Boutique web")
        self.options[3] = str(self.tree)
        self.options.extend(("--extractors", "web"))
        self.invoke("build", "--write-index")
        expected = self.invoke("impact", "--symbol", web.PRICE, "--depth", "8", "--include-related", "--verify")
        original = self.index.read_bytes()

        def update():
            self.assertEqual(self.index.read_bytes(), original)
            self.invoke("update", "--write-index")

        with self.server(modern=True) as client:
            self.assertEqual(web_recipe(client, self.tree, update), project(expected))
        self.assertEqual(list(self.output.iterdir()), [self.index])

    def test_t39_launch_scope_and_closed_inputs(self):
        self.invoke("build", "--write-index")
        for args in (["--write-index"], ["--mode", "local"], ["--exclude", ".."],
                     ["--index", str(self.tree / "carte.json")], ["--project", "bad/name"]):
            result = self.python("-m", "orkyna", "mcp", "serve", *self.options, *args)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            self.assertNotIn(str(self.root), result.stderr)
        before = self.snapshot()
        with self.server(modern=True, verify=False) as client:
            for args in ({"root": "SENTINELLE"}, {"verify": "false"}, {"limit": True},
                         {"write_index": True}, {"other": 1}, {"limit": None}):
                self.assertEqual(client.call("status", failed=True, **args)["reason"], "invalid_request")
            failure = client.call("status", failed=True, verify=True)
            self.assertEqual((failure["reason"], failure["allowed"]), ("permission_denied", False))
            self.assertEqual(client.call("status")["freshness"], "unchecked")
        self.assertEqual(self.snapshot(), before)

    def test_t40_bad_missing_and_incompatible_replacements(self):
        with self.server(modern=True) as client:
            self.assertEqual(client.call("status", failed=True)["reason"], "index_missing")
            self.invoke("build", "--write-index")
            original = self.index.read_bytes()
            self.assertEqual(client.call("status")["freshness"], "unchecked")
            self.index.write_bytes(b"SENTINELLE")
            self.assertEqual(client.call("status", failed=True)["reason"], "invalid_index")
            self.index.write_bytes(original)
            self.assertEqual(client.call("status", verify=True)["freshness"], "fresh")
        with self.server(modern=True, options=self.options + ["--extractors", "web"]) as client:
            self.assertEqual(client.call("status", failed=True)["reason"], "rebuild_required")
        with self.server(modern=True, options=self.options + ["--exclude", "vendor", "--exclude", "a"]) as client:
            self.assertEqual(client.call("status", failed=True)["reason"], "scope_mismatch")

    def test_t41_independent_processes_and_no_fallback_to_old_index(self):
        self.invoke("build", "--write-index")
        other = python.boutique(self.root / "autre")
        python.switch(other)
        with self.server(modern=True) as left:
            self.assertEqual(left.call("impact", symbol=python.PRICE)["results"]["total"], 3)
            self.options[3] = str(other)
            self.index.rename(self.output / "original.json")
            self.invoke("build", "--write-index")
            self.assertEqual(left.call("status", failed=True)["reason"], "scope_mismatch")
            self.index.rename(self.output / "other.json")
            (self.output / "original.json").rename(self.index)
            self.options[5] = str(self.output / "other.json")
            with self.server(modern=True, verify=False) as right:
                self.assertEqual(right.call("impact", symbol=python.PRICE)["results"]["total"], 0)
                self.assertEqual(right.call("status", failed=True, verify=True)["reason"], "permission_denied")
                self.assertEqual(left.call("impact", symbol=python.PRICE, verify=True)["results"]["total"], 3)

    def test_t42_negotiation_unknown_tool_parse_errors_and_repeated_calls(self):
        self.invoke("build", "--write-index")
        with self.server() as legacy:
            legacy.send("tools/list", {}, 0)
            self.assertIn("error", legacy.receive(0))
            legacy.discover("1900-01-01")
            self.assertEqual(legacy.request("ping"), {})
        with self.server(modern=True) as client:
            client.send("server/discover", {"_meta": metadata("1900-01-01")}, "version")
            error = client.receive("version")["error"]
            self.assertEqual(error["code"], -32022)
            self.assertIn("2026-07-28", error["data"]["supported"])
            for key in ("protocolVersion", "clientCapabilities", "clientInfo"):
                partial = metadata()
                del partial["io.modelcontextprotocol/" + key]
                client.send("tools/list", {"_meta": partial}, key)
                response = client.receive(key)
                if key == "clientInfo":
                    self.assertEqual(len(response["result"]["tools"]), 4)
                else:
                    self.assertEqual(response["error"]["code"], -32602)
            client.discover()
            client.send("tools/call", {"name": "orkyna_map_build"}, "unknown")
            self.assertEqual(client.receive("unknown")["error"]["code"], -32602)
            client.send("command", {}, 0)
            self.assertEqual(client.receive(0)["error"]["code"], -32601)
            for line, code in [(b"{SENTINELLE", -32700), (b"\xff", -32700),
                               (b'{"id":1,"id":2}', -32700), (b"[]", -32600), (b"x" * 70000, -32600)]:
                client.write(line + b"\n")
                self.assertEqual(client.receive(None)["error"]["code"], code)
            client.send("notifications/unknown", {})
            params = dict(name="orkyna_map_find", arguments={"symbol": "a\nb"})
            for identifier in ("a\nb", 42, "42"):
                client.send("tools/call", params, identifier)
            for identifier in ("a\nb", 42, "42"):
                self.assertEqual(client.receive(identifier)["result"]["structuredContent"]["results"]["total"], 0)
            self.assertEqual(client.call("find", symbol="valider")["results"]["total"], 2)

    def test_t42_cancel_pending_call_and_continue(self):
        self.invoke("build", "--write-index")
        with self.server(modern=True) as client:
            client.discover()
            params = dict(name="orkyna_map_status", arguments={"verify": True})
            client.send("tools/call", params, "first")
            client.send("tools/call", params, "drop")
            client.send("notifications/cancelled", {"requestId": "drop"})
            self.assertEqual(client.receive("first")["result"]["structuredContent"]["freshness"], "fresh")
            self.assertEqual(client.call("status")["freshness"], "unchecked")

    def test_t42_wire_limit_preserves_whole_proofs(self):
        from orkyna.mcp_server.stdio import MAX_OUTPUT, MODERN, _bounded

        self.invoke("build", "--write-index")
        raw = project(self.invoke("impact", "--symbol", python.PRICE))
        proof = raw["results"]["callers"][-1]
        proof["proof"][0]["expression"] = "é\n" * 1024
        raw["results"]["callers"] = [proof] * 100
        line = _bounded("é" * 100, MODERN, raw, False)
        self.assertLessEqual(len(line), MAX_OUTPUT)
        actual = json.loads(line)["result"]["structuredContent"]
        self.assertTrue(actual["truncated"])
        self.assertIn("output", actual["limits"])
        self.assertEqual(actual["results"]["callers"][0], proof)
        self.assertEqual(len(line.splitlines()), 1)
        proof["proof"][0]["expression"] = "é" * MAX_OUTPUT
        error = json.loads(_bounded(1, MODERN, raw, False))["result"]
        self.assertTrue(error["isError"])
        self.assertEqual(error["structuredContent"]["reason"], "response_too_large")
        self.assertFalse(error["structuredContent"]["results"])
