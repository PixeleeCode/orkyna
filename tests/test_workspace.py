"""T121–T135, cartes autonomes et vue en lecture seule sur le socle."""

from contextlib import redirect_stdout
from dataclasses import replace
from importlib.util import find_spec
from io import StringIO
import json
import os
from pathlib import Path
from runpy import run_path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import offline  # noqa: F401
from codemap_generic_fixture import FixtureProvider
from mcp_client import session
from orkyna.codemap import (Access, CodeMapReader, Link, LocalBuilder, LocalReader, MapError, Scope,
                            WorkspaceReader, hypothesis)
from orkyna.codemap import cli, local, workspace, workspace_links
from orkyna.codemap.workspace_config import MAX_MANIFEST
from orkyna.codemap.workspace_facts import MAX_CONTRACT
from orkyna.mcp_server.tools import catalog
from orkyna.mcp_server.workspace import WorkspaceTools, project

ROOT = Path(__file__).resolve().parents[1]
PREPARE = run_path(str(ROOT / "examples/workspace/demo.py"))["prepare"]
EDGE = "edge.get_total"
LINK = Link("totals", "front", "back", "declared", EDGE, EDGE)
CONTRACT = replace(LINK, kind="openapi", contract="openapi.json", operation_id="readTotal",
                   method="GET", path="/api/total")
ORIGIN = dict(project="back", symbol="pricing.compute_total", verify=True)
EXPECTED = [("back", "edge.py", 1), ("front", "edge.py", 2), ("front", "view.py", 3)]
GRANTS = frozenset({"read", "verify", "contract"})


def route(items):
    return [(x["project"], x["path"], x["distance"]) for x in items]


class WorkspaceCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.config = PREPARE(self.base)
        self.text = self.config.read_text(encoding="utf-8")
        self.readers = {}
        self.front = self.add("front", "generic")
        self.back = self.add("back")
        self.contract = self.back.root / CONTRACT.contract
        self.reader = WorkspaceReader(self.readers, [LINK])

    def add(self, name, mode="python", root=None):
        scope = Scope(name, root or self.base / "apps" / name, self.base / f"maps/{name}.json")
        self.readers[name] = LocalReader(Access(scope, GRANTS), extractors=mode)
        self.build(scope, "build")
        return scope

    def build(self, scope, op="update", **options):
        mode = "generic" if self.readers[scope.project].generic else "python"
        access = Access(scope, GRANTS | {op, "provider"}, "local")
        result = LocalBuilder(access, extractors=mode, **options).write(op, write_index=True)
        self.assertEqual(result["code"], 0, result)

    def cli(self, op, *options, code=0):
        with redirect_stdout(StringIO()) as out:
            actual = cli.main(["workspace", op, "--workspace", str(self.config), "--json", *options])
        self.assertEqual(actual, code, out.getvalue())
        answer = json.loads(out.getvalue())
        self.assertEqual(answer["code"], code)
        self.assertEqual(answer["allowed"], code != 2)
        return answer

    def denied(self, answer, reason=None, code=2):
        self.assertEqual((answer["code"], answer["allowed"], answer["results"]), (code, code != 2, {}))
        if reason:
            self.assertEqual(answer["reason"], reason)


class Workspace(WorkspaceCase):
    def test_t121_two_scopes_frozen_and_legacy(self):
        for scope, revision in ((self.front, "a"), (self.back, "b")):
            git = scope.root / ".git"
            git.mkdir()
            (git / "HEAD").write_bytes((revision * 40).encode())
            self.build(scope)
        frozen = {k: v.freeze() for k, v in self.readers.items()}
        old = hypothesis(frozen["front"], EDGE, frozen["back"], EDGE)
        self.assertEqual(old["results"]["certainty"], "declared")
        self.assertEqual(old["results"]["origin"]["symbol"]["id"], "edge.py#2:0")
        for name, sym in (("front", EDGE), ("back", ORIGIN["symbol"])):
            self.assertEqual(frozen[name].query("impact", symbol=sym)["results"]["total"], 1)
        self.front.index.unlink()
        view = WorkspaceReader(frozen, [LINK])
        self.assertEqual(route(view.query("impact", **ORIGIN)["results"]["nodes"]), EXPECTED)
        status = view.query("status")["results"]["projects"]
        self.assertEqual([x["revision"] for x in status], ["b" * 40, "a" * 40])
        self.assertEqual([x["index_version"][-1] for x in status], ["1", "3"])
        self.denied(self.reader.query("status"), "index_missing", 1)
        (self.front.root / "view.py").write_bytes(b"")
        self.denied(view.query("links", verify=True), "stale", 1)

    def test_t122_strict_configuration_and_scopes(self):
        for old, bad in [
            ("workspace/1", "workspace/2"), ("id = \"back\"", 'id = "FRONT"'),
            ("apps/back", "apps/front/sub"), ("apps/back", "apps/front"),
            ("maps/back.json", "maps/front.json"), ("maps/back.json", "apps/front/back.json"),
            ("apps/back", "../back"), ("apps/back", "/outside"), ("apps/back", "C:/bad"),
            ("apps/back", "apps/$HOME"), ("apps/back", "apps//back"),
            ('to_project = "back"', 'to_project = "front"'), ("totals", "bad alias"),
            ('to_project = "back"', 'to_project = "absent"'), ("generic", "ctags"),
            ('kind = "declared"', 'kind = "http"'), ("[[links]]", 'exclude = ["../"]\n[[links]]'),
        ]:
            with self.subTest(bad=bad), patch.object(local, "current", side_effect=AssertionError):
                self.config.write_bytes(self.text.replace(old, bad).encode())
                self.denied(self.cli("status", code=2))
        for raw in (b"\xff", b"x" * (MAX_MANIFEST + 1), self.text.encode() + b'\nrun = "bad"',
                    self.text.encode() + b"\n[[links]]\nid='x'", b"schema_version='orkyna.map.workspace/1'"):
            self.config.write_bytes(raw)
            self.denied(self.cli("status", code=2))
        self.config.write_bytes(self.text.encode())
        self.assertEqual(self.cli("status")["freshness"], "unchecked")
        self.assertEqual(WorkspaceReader.from_file(self.config, readers=self.readers).query("status")["code"], 0)
        for wrong in (replace(self.back, index=self.front.index), replace(self.back, exclude=("x",)),
                      replace(self.back, root=self.front.root), replace(self.back, project="x")):
            with self.assertRaises(MapError):
                WorkspaceReader.from_file(self.config, readers=self.readers | {"back": LocalReader(Access(wrong))})
        with self.assertRaises(MapError):
            WorkspaceReader.from_file(self.config, readers=self.readers | {
                "front": LocalReader(Access(self.front), extractors="web")})
        self.config.write_bytes(self.text.replace("apps/back", "apps/front").encode())
        self.denied(self.cli("status", code=2))

    def test_t122_bounds_and_external_api(self):
        with self.assertRaises(MapError):
            WorkspaceReader({"front": self.readers["front"]})
        for i in range(6):
            temp = TemporaryDirectory()
            self.addCleanup(temp.cleanup)
            self.add(f"p{i}", root=Path(temp.name).resolve())
        rules = [replace(LINK, id=f"rule{i}", source=f"missing{i}") for i in range(257)]
        view = WorkspaceReader(self.readers, rules[:256])
        self.assertEqual(len(view.query("status")["results"]["projects"]), 8)
        self.assertIn("unresolved", view.query("links", verify=True)["limits"])
        for invalid in (rules, [LINK, LINK], [LINK, CONTRACT], [LINK, replace(LINK, id="other")]):
            with self.assertRaises(MapError):
                WorkspaceReader(self.readers, invalid)
        with self.assertRaises(MapError):
            WorkspaceReader(self.readers | {"ninth": self.readers["front"]})

    def test_t123_collision_ambiguity_and_absence(self):
        link = self.reader.query("links", verify=True)["results"]["links"][0]
        self.assertEqual([link[k]["symbol_id"] for k in ("source", "target")], ["edge.py#2:0"] * 2)
        self.assertEqual([link[k]["project"] for k in ("source", "target")], ["front", "back"])
        duplicate = replace(CONTRACT, id="same", source="get_total", target="edge.py#2:0")
        self.denied(WorkspaceReader(self.readers, [LINK, duplicate]).query("links", verify=True),
                    "invalid_workspace")
        (self.back.root / "edge.py").write_bytes(b"def get_total(): pass\ndef get_total(): pass\n")
        self.build(self.back)
        result = self.reader.query("links", verify=True, limit=1)["results"]
        self.assertEqual(result["links"], [])
        self.assertEqual(result["unresolved"], [dict(rule="totals", reason="ambiguous")])
        self.denied(self.reader.query("impact", project="back", symbol=EDGE, verify=True), "ambiguous", 1)
        self.denied(self.reader.query("impact", project="back", symbol="missing", verify=True), "not_found", 1)
        exact = WorkspaceReader(self.readers, [replace(LINK, target="edge.py#2:0")])
        self.assertEqual(exact.query("links", verify=True)["results"]["total"], 1)

    def test_t124_no_rule_no_crossing_and_declaration_only(self):
        self.assertEqual(WorkspaceReader(self.readers).query("impact", **ORIGIN)["results"]["total"], 1)
        provider = FixtureProvider()
        dest = self.base / "apps/other"
        (dest / "api").mkdir(parents=True)
        (dest / "api/rates.go").write_bytes(b"package api\nfunc QuoteRate() {}\n")
        scope = Scope("other", dest, self.base / "maps/other.json")
        self.readers["other"] = LocalReader(Access(scope, GRANTS), extractors="generic")
        self.build(scope, "build", provider=provider)
        link = replace(LINK, from_project="other", source="QuoteRate")
        reader = WorkspaceReader(self.readers, [link])
        answer = reader.query("impact", **ORIGIN)
        self.assertFalse(answer["results"]["nodes"][-1]["relations_known"])
        self.assertIn("relations_unknown", answer["limits"])
        self.assertIsNone(answer["results"]["total"])
        result = reader.query("impact", project="other", symbol="QuoteRate", direction="outgoing", verify=True)
        self.assertFalse(result["results"]["relations_known"])
        self.assertEqual([n["project"] for n in result["results"]["nodes"]], ["back", "back"])

    def test_t127_permissions_and_openapi_subset(self):
        reader = WorkspaceReader(self.readers, [CONTRACT])
        self.config.write_bytes(self.text.replace('"declared"', '"openapi"').encode() +
                                b'\ncontract="openapi.json"\noperation_id="readTotal"\nmethod="GET"\npath="/api/total"')
        self.denied(self.cli("links", "--verify", code=2), "permission_denied")
        allowed = self.cli("links", "--verify", "--allow-contracts")
        self.assertEqual(allowed, reader.query("links", verify=True))
        server = WorkspaceTools(WorkspaceReader.from_file(self.config, allow_verify=True))
        self.denied(server.call("links", {"verify": True}), "permission_denied")
        denied = LocalReader(Access(self.back, GRANTS - {"contract"}))
        with patch.object(local, "current", side_effect=AssertionError):
            self.denied(WorkspaceReader(self.readers | {"back": denied}, [CONTRACT]).query(
                "links", verify=True), "permission_denied")
        active = reader.query("links", verify=True)["results"]["links"][0]
        self.assertEqual((active["certainty"], active["contract_status"]), ("declared", "matched"))
        for changes in (dict(method="POST"), dict(path="/api/Total"), dict(operation_id="readtotal")):
            altered = WorkspaceReader(self.readers, [replace(CONTRACT, **changes)])
            result = altered.query("links", verify=True)["results"]
            self.assertEqual(result["unresolved"][0]["reason"], "contract_mismatch")
        raw = self.contract.read_bytes()
        for data, reason in [
            (raw.replace(b'"get":', b'"post":{"operationId":"readTotal"},"get":'),
             "contract_mismatch"),
            (raw.replace(b'"get":', b'"get":{},"get":'), "contract_unsupported"),
            (raw.replace(b'"operationId"', b'"$ref":"https://SENTINELLE.invalid","operationId"'),
             "contract_unsupported"),
            (raw.replace(b"3.1.1", b"3.0.3"), "contract_unsupported"),
            (b"[" * 34 + b"]" * 34, "contract_unsupported"), (b"\xff", "contract_unsupported"),
        ]:
            with self.subTest(reason=reason):
                self.contract.write_bytes(data)
                self.build(self.back)
                answer = reader.query("links", verify=True)
                self.assertNotIn("SENTINELLE", str(answer))
                self.assertEqual(answer["results"]["unresolved"][0]["reason"], reason)
                self.assertFalse(answer["results"]["links"])
        self.contract.write_bytes(b" " * (MAX_CONTRACT + 1))
        self.build(self.back)
        self.denied(reader.query("links", verify=True), "contract_denied")
        for bad in ("../openapi.json", ".env/contract.json", "https://bad", "spec.yaml"):
            with self.assertRaises(MapError):
                WorkspaceReader(self.readers, [replace(CONTRACT, contract=bad)])

    def test_t128_both_directions_and_tests(self):
        result = self.reader.query("impact", **ORIGIN)["results"]
        self.assertEqual(route(result["nodes"]), EXPECTED)
        steps = result["nodes"][-1]["proof"]
        self.assertEqual([step["kind"] for step in steps], ["call", "declared", "call"])
        self.assertEqual((steps[1]["source"]["project"], steps[1]["target"]["project"]), ("front", "back"))
        down = self.reader.query("impact", project="front", symbol="view.render_total",
                                 direction="outgoing", verify=True)["results"]["nodes"]
        self.assertEqual(route(down), [("front", "edge.py", 1), ("back", "edge.py", 2), ("back", "pricing.py", 3)])
        self.assertEqual(steps, down[-1]["proof"][::-1])
        (self.front.root / "test_view.py").write_bytes(
            b"from view import render_total\ndef test_render():\n    render_total()\n")
        self.build(self.front)
        last = self.reader.query("workset", **ORIGIN, depth=4)["results"]["files"][-1]
        self.assertEqual((last["path"], last["reason"], last["distance"]), ("test_view.py", "test_candidate", 4))

    def test_t129_limits_and_stable_order(self):
        result = self.reader.query("workset", **ORIGIN)
        self.assertEqual(route(result["results"]["files"]), EXPECTED)
        self.assertFalse(result["truncated"])
        small = self.reader.query("workset", **ORIGIN, limit=2)
        self.assertEqual((small["limits"], small["results"]["total"]), (["limit"], 3))
        self.assertEqual(route(small["results"]["files"]), EXPECTED[:2])
        for arg in ("depth", "budget"):
            short = self.reader.query("impact", **ORIGIN, **{arg: 1})
            self.assertEqual(short["limits"], [arg])
            self.assertIsNone(short["results"]["total"])
            self.assertEqual(route(short["results"]["nodes"]), EXPECTED[:1])
        for arg, value in (("budget", 50001), ("depth", True), ("depth", 21), ("limit", 0), ("limit", 101),
                           ("direction", "both")):
            self.denied(self.reader.query("impact", **ORIGIN, **{arg: value}), "invalid_request")

    def test_t130_diamond_cycle_and_two_consumers(self):
        other = self.base / "apps/another"
        other.mkdir()
        (other / "edge.py").write_bytes(b"def read(): pass\n")
        self.add("another")
        rules = [LINK, Link("parallel", "another", "back", "declared", "read", EDGE),
                 Link("join", "front", "another", "declared", "view.render_total", "read"),
                 Link("cycle", "back", "front", "declared", "pricing.compute_total", "view.render_total")]
        one = WorkspaceReader(self.readers, rules).query("impact", **ORIGIN, depth=20)
        two = WorkspaceReader(dict(reversed(self.readers.items())), rules[::-1]).query("impact", **ORIGIN, depth=20)
        self.assertEqual(one, two)
        self.assertFalse(one["truncated"])
        self.assertEqual(route(one["results"]["nodes"]), EXPECTED[:1] + [("another", "edge.py", 2)] + EXPECTED[1:])
        self.assertEqual(one["results"]["nodes"][-1]["proof"][-1]["rule"], "join")
        self.assertEqual(one["metrics"]["visited"], 5)

    def test_t131_contract_drift_and_single_pass(self):
        reader = WorkspaceReader(self.readers, [CONTRACT, replace(CONTRACT, id="view", source="view.render_total")])
        raw, before = self.contract.read_bytes(), self.contract.stat()
        front = self.front.index.read_bytes()
        with patch.object(local, "inventory", wraps=local.inventory) as inventory:
            answer = reader.query("links", verify=True)
            self.assertEqual(inventory.call_count, 2)
            self.assertEqual((answer["metrics"]["contracts"], answer["metrics"]["verified"]), (1, 2))
        self.contract.write_bytes(raw.replace(b"readTotal", b"readOther"))
        os.utime(self.contract, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.denied(reader.query("impact", **ORIGIN), "stale", 1)
        self.build(self.back)
        result = reader.query("impact", **ORIGIN)["results"]
        self.assertEqual(route(result["nodes"]), EXPECTED[:1])
        self.assertEqual({issue["reason"] for issue in result["unresolved"]}, {"contract_mismatch"})
        self.assertEqual(self.front.index.read_bytes(), front)

    def test_t131_replacement_during_composition(self):
        for file in (self.config, self.back.index):
            view = WorkspaceReader.from_file(self.config, allow_verify=True)
            original = self.readers["front"].workspace_view

            def swap(*args):
                temp = self.base / "replacement"
                temp.write_bytes(file.read_bytes())
                temp.replace(file)
                return original(*args)

            with patch.object(view.readers["front"], "workspace_view", side_effect=swap):
                result = view.query("links", verify=True)
            if file == self.config:
                self.denied(result, "workspace_changed")
                self.denied(view.query("status"), "workspace_changed")
            else:
                self.denied(result, "index_changed", 1)
        self.config.write_bytes(self.text.replace('target = "edge.get_total"', 'target = "absent"').encode())
        self.assertEqual(self.cli("links", "--verify")["results"]["unresolved"][0]["reason"], "not_found")

    def test_t132_rights_effects_legacy_and_revocation(self):
        class Legacy(CodeMapReader):
            effects = ("read",)

            def _load(self, verify, search=None):
                raise AssertionError

        with patch.object(local, "current", side_effect=AssertionError):
            for reader, reason in [(LocalReader(Access(self.back)), "permission_denied"),
                                   (Legacy(Access(self.back, GRANTS)), "workspace_unsupported")]:
                view = WorkspaceReader(self.readers | {"back": reader}, [LINK])
                self.denied(view.query("links", verify=True), reason)
            with patch.object(self.readers["front"], "effects", ("read", "run")):
                self.denied(self.reader.query("links", verify=True), "effects_unknown")
            view = WorkspaceReader(self.readers, [LINK], permit=lambda rule: False)
            self.denied(view.query("links", verify=True), "permission_denied")
        with patch.object(local, "inventory", side_effect=AssertionError):
            self.assertEqual(self.reader.query("status")["freshness"], "unchecked")
        allowed = True
        view = WorkspaceReader(self.readers, [LINK], permit=lambda rule: allowed)
        original = workspace.walk

        def revoke(*args):
            nonlocal allowed
            original(*args)
            allowed = False

        with patch.object(workspace, "walk", side_effect=revoke):
            self.denied(view.query("workset", **ORIGIN), "permission_denied")
        allowed = True
        mandate = Access(self.front, GRANTS, permit=lambda scope, operation: allowed)
        with (patch.object(self.readers["front"], "access", mandate),
              patch.object(workspace, "walk", side_effect=revoke)):
            self.denied(WorkspaceTools(self.reader).call("impact", ORIGIN), "permission_denied")
        with patch.object(self.readers["front"], "access", Access(replace(self.front, root=self.back.root))):
            self.denied(self.reader.query("links", verify=True), "scope_mismatch")

    def test_t132_linked_files_and_wrong_tree(self):
        other = self.base / "other"
        other.mkdir()
        wrong = LocalReader(Access(replace(self.back, root=other), GRANTS))
        view = WorkspaceReader(self.readers | {"back": wrong}, [LINK])
        self.denied(view.query("links", verify=True), "scope_mismatch")
        for file in (self.config, self.front.index, self.contract):
            link = self.base / "alias"
            try:
                os.link(file, link)
            except OSError:
                self.skipTest("Liens physiques indisponibles")
            try:
                self.denied(self.cli("links", "--verify", code=2))
            finally:
                link.unlink()

    def test_t133_privacy_and_work_limits(self):
        (self.front.root / ".env").write_bytes(b"SENTINELLE")
        (self.front.root / "guide.txt").write_bytes(b"https://SENTINELLE.invalid")
        self.build(self.front)
        result = self.reader.query("impact", **ORIGIN)
        self.assertNotIn("SENTINELLE", str(result))
        self.assertNotIn("guide.txt", str(result))
        self.assertNotIn(str(self.base), str(result))
        with patch.object(self.readers["front"], "workspace_view", side_effect=MapError("SENTINELLE")):
            self.denied(self.reader.query("status"), "reader_error", 1)
        for cap in ("references", "files", "bytes", "symbols", "index_bytes"):
            with patch.dict(workspace.CAPS, {cap: 1}):
                self.denied(self.reader.query("impact", **ORIGIN), "workspace_limit")
        for cap in ("MAX_LINKS", "MAX_RESOLUTION"):
            with patch.object(workspace_links, cap, 0):
                self.denied(self.reader.query("links", verify=True), "workspace_limit")

        # Isoler la limite de restitution de celle du nombre de nœuds.
        original = workspace.walk

        def wide(*args):
            original(*args)
            results = args[1]["results"]
            hit = results["nodes"][-1]
            hit["proof"][0]["source"]["symbol_id"] = "é" * 4096
            results.update(nodes=[hit] * 100, total=100)

        with patch.object(workspace, "walk", side_effect=wide):
            answer = self.reader.query("impact", **ORIGIN, limit=100)
        self.assertLessEqual(len(json.dumps(answer, separators=(",", ":"))), 1024 * 1024)
        self.assertEqual(answer["limits"], ["output"])
        self.assertEqual(answer["results"]["total"], 100)
        self.assertEqual(len(answer["results"]["nodes"][-1]["proof"]), 3)

    def test_t134_cli_api_and_closed_tools(self):
        service = WorkspaceTools(self.reader)
        self.assertEqual(len(catalog()), 4)
        self.assertTrue(all(not t["inputSchema"]["additionalProperties"] for t in service.catalog()))
        answer = self.cli("impact", "--mode", "mentor", "--verify", "--project", "back",
                          "--symbol", ORIGIN["symbol"])
        self.assertEqual(answer, self.reader.query("impact", **ORIGIN))
        self.assertEqual(service.call("impact", ORIGIN), project(answer))
        with redirect_stdout(StringIO()) as output:
            code = cli.main(["workspace", "workset", "--workspace", str(self.config), "--verify",
                             "--project", "front", "--symbol", "view.render_total", "--direction", "outgoing"])
        self.assertEqual(code, 0)
        for label in ("dépendances (outgoing)", "front/edge.py:2 → back/edge.py:2", "liaison déclarée",
                      "Couverture partielle"):
            self.assertIn(label, output.getvalue())
        self.denied(self.cli("links", code=2), "verify_required")
        for key in ("workspace", "root", "index", "allow_contracts", "contract", "ctags_bin", "candidates"):
            self.denied(service.call("links", {"verify": True, key: "SENTINELLE"}), "invalid_request")
        for flag in ("--write-index", "--with-web", "--ctags-bin", "--allow-verify"):
            self.denied(self.cli("status", flag, code=2), "invalid_arguments")
        self.denied(service.call("impact", ORIGIN | {"project": "absent"}), "invalid_request")
        self.denied(service.call("impact", ORIGIN | {"limit": False}), "invalid_request")
        self.denied(WorkspaceTools(WorkspaceReader.from_file(self.config)).call("links", {"verify": True}),
                    "permission_denied")
        with patch.object(self.readers["back"], "access", Access(self.back, GRANTS, "local")):
            self.denied(service.call("status", {}), "mode_denied")
        fake = answer["results"]["nodes"][0]
        fake["proof"][0]["private"] = "SENTINELLE"
        self.assertNotIn("SENTINELLE", str(project(answer)))

    @unittest.skipUnless(find_spec("mcp"), "Nécessite orkyna[mcp]")
    def test_t134_stdio_and_session_invalidation(self):
        command = [sys.executable, "-B", "-m", "orkyna", "mcp", "serve", "--workspace",
                   str(self.config), "--allow-verify"]
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
        with session(command, self.base, env, modern=True) as client:
            tools = client.request("tools/list")["tools"]
            self.assertEqual([t["name"] for t in tools], list(WorkspaceTools.operations))

            def call(op, **args):
                return client.request("tools/call", name="orkyna_workspace_" + op,
                                      arguments=args)["structuredContent"]

            self.assertEqual(call("workset", **ORIGIN), project(self.reader.query("workset", **ORIGIN)))
            self.denied(call("status", index="SENTINELLE"), "invalid_request")
            self.config.write_bytes(self.text.replace("totals", "changed").encode())
            self.denied(call("links", verify=True), "workspace_changed")
            self.config.write_bytes(self.text.encode())
            self.denied(call("status"), "workspace_changed")

    @unittest.skipUnless(find_spec("mcp"), "Nécessite orkyna[mcp]")
    def test_t134_stdio_size_and_whole_proofs(self):
        from orkyna.mcp_server.stdio import MAX_OUTPUT, MODERN, _bounded

        tools = WorkspaceTools(self.reader)
        answer = tools.call("impact", ORIGIN)
        item = answer["results"]["nodes"][-1]
        item["proof"][0]["source"]["symbol_id"] = "é" * 2048
        answer["results"]["nodes"] = [item] * 100
        line = _bounded(1, MODERN, answer, False, tools.failure)
        self.assertLessEqual(len(line), MAX_OUTPUT)
        smaller = json.loads(line)["result"]["structuredContent"]
        self.assertIn("output", smaller["limits"])
        self.assertEqual(smaller["results"]["nodes"][0], item)
        item["proof"][0]["source"]["symbol_id"] = "é" * MAX_OUTPUT
        line = _bounded(2, MODERN, answer, False, tools.failure)
        refused = json.loads(line)["result"]["structuredContent"]
        self.denied(refused, "response_too_large", 1)
        self.assertEqual(refused["schema_version"], workspace.RESPONSE)
