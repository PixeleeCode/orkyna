"""T125–T126. Faits de sites injectés séparément de la recette avec grammaires."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import offline  # noqa: F401
import codemap_web_fixture as web
from orkyna.codemap import (Access, HttpFacts, HttpSite, Link, LocalBuilder, LocalReader, Scope,
                            WorkspaceReader)
from orkyna.codemap import workspace
from orkyna.codemap.web import Facts
from orkyna.codemap.web_facts import endpoint
from test_codemap_web import WEB

RULE = Link("totals", "front", "back", "http")
KEY = endpoint("GET", "/api/total")


def simulated(path, data):
    def at(token):
        return SimpleNamespace(start_byte=data.index(token), end_byte=len(data) - 1)

    facts = Facts(path, data, {}, ())
    if path == "front/http.js":
        owner = facts.declare(at(b"function"), "requete", "function", facts.root)
        facts.site(owner, at(b"fetch"), "fetch", lookup=KEY)
    elif path == "backend/DevisController.php":
        owner = facts.declare(at(b"public function"), "handle", "function", facts.root)
        facts.site(owner, at(b"Route("), "route", lookup=KEY)
    return facts.result()


class Interactions(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.readers = {}

    def add(self, name, prefix, *, real=False):
        root = self.base / name
        for path, body in web.FILES.items():
            if path.startswith(prefix):
                dest = root / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(body.encode())
        scope = Scope(name, root, self.base / (name + ".json"))
        mode = "generic" if prefix == "front/" else "web"
        self.readers[name] = LocalReader(Access(scope, frozenset({"read", "verify"})), extractors=mode)
        writer = LocalBuilder(Access(scope, frozenset({"read", "verify", "build", "update"}), "local"),
                              extractors=mode, with_web=mode == "generic")
        if real:
            result = writer.write("build", write_index=True)
        else:
            with (patch("orkyna.codemap.web.parsers", return_value={}),
                  patch("orkyna.codemap.web.WebExtractor.__call__", side_effect=simulated)):
                result = writer.write("build", write_index=True)
        self.assertEqual(result["code"], 0, result)
        return writer

    def assert_sites(self, answer, definition_line=8):
        self.assertEqual(answer["code"], 0, answer)
        link, = answer["results"]["links"]
        self.assertEqual((link["kind"], link["certainty"]), ("http", "hypothesis"))
        self.assertEqual([(link[x]["project"], link[x]["path"], link[x]["line"]) for x in ("source", "target")],
                         [("front", "front/http.js", 2), ("back", "backend/DevisController.php", 7)])
        self.assertEqual(link["target"]["definition_line"], definition_line)
        self.assertNotIn(KEY, json.dumps(answer))

    def test_t125_injected_v2_v3_without_grammars(self):
        self.add("front", "front/")
        self.add("back", "backend/")
        with patch("orkyna.codemap.web.parsers", side_effect=AssertionError):
            frozen = {k: v.freeze() for k, v in self.readers.items()}
            self.assertEqual(WorkspaceReader(frozen).query("links", verify=True)["results"]["links"], [])
            view = WorkspaceReader(frozen, [RULE])
            self.assert_sites(view.query("links", verify=True))
            answer = view.query("impact", project="back", symbol="handle", verify=True)
            self.assertEqual(answer["results"]["nodes"][0]["certainty"], "hypothesis")
            self.assertEqual(frozen["back"].query("impact", symbol="handle")["results"]["callers"], [])
            with patch.dict(workspace.CAPS, {"http_sites": 1}):
                self.assertEqual(view.query("links", verify=True)["reason"], "workspace_limit")

    def test_t126_opaque_keys_dynamic_ambiguity_and_local_competition(self):
        self.add("front", "front/")
        self.add("back", "backend/")
        view = WorkspaceReader(self.readers, [RULE])
        client, server = (self.readers[k] for k in ("front", "back"))
        a, b = (r.workspace_view(True, frozenset()) for r in (client, server))
        fetch, route = a.http.fetches[0], b.http.routes[0]

        def query(left=KEY, right=KEY, *, more=(), local=(), partial=False, enabled=True):
            front = HttpFacts((replace(fetch, key=left),), local) if enabled else None
            back = HttpFacts((), (replace(route, key=right), *more), partial)
            with (patch.object(client, "workspace_view", return_value=replace(a, http=front)),
                  patch.object(server, "workspace_view", return_value=replace(b, http=back))):
                answer = view.query("links", verify=True)
                self.assertEqual(answer["code"], 0, answer)
                return answer["results"]

        for method, path in (("POST", "/api/total"), ("GET", "/api/Total"), ("GET", "/api/total/")):
            self.assertFalse(query(right=endpoint(method, path))["links"])
        masked = endpoint("GET", "/api/private-list")
        equal = query(masked, masked)
        self.assertEqual(equal["total"], 1)
        self.assertNotIn("sha256:", str(equal))
        self.assertNotIn("/api/private", str(equal))
        self.assertFalse(query(masked, endpoint("GET", "/api/other-list"))["links"])
        self.assertEqual(query(endpoint("GET", "/api/{id}"))["unresolved"][0]["reason"], "dynamic")
        self.assertEqual(query(enabled=False)["unresolved"][0]["reason"], "capability_missing")
        self.assertEqual(query(partial=True)["unresolved"][0]["reason"], "incomplete_routes")
        self.assertEqual(query(more=(route,))["total"], 1)
        for ambiguous in (query(more=(replace(route, column=99),)),
                          query(local=(HttpSite(fetch.owner, 1, 0, KEY),))):
            self.assertFalse(ambiguous["links"])
            self.assertEqual(ambiguous["unresolved"][0]["reason"], "ambiguous")

    def test_t126_multiple_services_and_consumers(self):
        self.add("front", "front/")
        self.add("back", "backend/")
        self.add("other", "backend/")
        self.add("app", "front/")
        rules = [RULE, replace(RULE, id="app", from_project="app")]
        answer = WorkspaceReader(self.readers, rules).query("links", verify=True)
        self.assertEqual([edge["source"]["project"] for edge in answer["results"]["links"]], ["app", "front"])
        rules.append(replace(RULE, id="other", to_project="other"))
        result = WorkspaceReader(self.readers, rules).query("links", verify=True)["results"]
        self.assertEqual([edge["rule"] for edge in result["links"]], ["app"])
        self.assertEqual({issue["rule"] for issue in result["unresolved"]}, {"totals", "other"})
        other = self.readers["other"]
        limited = replace(other.workspace_view(True, frozenset()), http=None)
        with patch.object(other, "workspace_view", return_value=limited):
            result = WorkspaceReader(self.readers, rules).query("links", verify=True)["results"]
        self.assertEqual([edge["rule"] for edge in result["links"]], ["app"])
        self.assertEqual({issue["reason"] for issue in result["unresolved"]},
                         {"capability_missing", "incomplete_routes"})

    @WEB
    def test_t125_real_grammars_full_path_and_update(self):
        writer = self.add("front", "front/", real=True)
        self.add("back", "backend/", real=True)
        view = WorkspaceReader(self.readers, [RULE])
        # Le nœud PHP de la grammaire commence à l'attribut, avant « public ».
        definition = self.readers["back"].query("find", symbol=web.CONTROLLER)["results"]["matches"][0]
        self.assert_sites(view.query("links", verify=True), definition["line"])
        args = dict(verify=True, project="back", symbol=web.PRICE, depth=8, include_related=True)
        files = view.query("workset", **args)["results"]["files"]
        self.assertEqual([f["path"] for f in files], ["backend/DevisController.php", "front/http.js",
                                                       "front/devis.ts", "front/Devis.vue"])
        self.assertTrue(all(f["certainty"] == "hypothesis" for f in files[1:]))
        impact = view.query("impact", **args)["results"]["nodes"]
        self.assertIn("handler", {n["proof"][-1]["kind"] for n in impact})
        back = self.readers["back"].access.scope.index
        original = back.read_bytes()
        web.switch(writer.access.scope.root)
        self.assertEqual(view.query("links", verify=True)["reason"], "stale")
        self.assertEqual(writer.write("update", write_index=True)["code"], 0)
        self.assertFalse(view.query("links", verify=True)["results"]["links"])
        self.assertEqual(back.read_bytes(), original)
