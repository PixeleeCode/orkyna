"""T28 à T35 — preuves, exclusions et compatibilité des deux parcours Map."""

from dataclasses import replace
from importlib.util import find_spec
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import offline  # noqa: F401 — refuse le réseau
from codemap_web_fixture import CONTROLLER, FILES, PRICE, boutique, switch
from orkyna.codemap import (Access, LocalBuilder, LocalReader, MemoryReader, Scope,
                            hypothesis, suggest)
from orkyna.codemap.format import encode
from orkyna.codemap.graph import Graph
from orkyna.codemap.registry import PACKAGES
from test_triage import OfflineCliCase

AVAILABLE = all(find_spec(name.replace("-", "_")) for name in PACKAGES)
WEB = unittest.skipUnless(AVAILABLE, "Nécessite orkyna[web]")
if os.environ.get("ORKYNA_REQUIRE_WEB") == "1" and not AVAILABLE:
    raise RuntimeError("Les cinq bibliothèques de l'extra web sont requises")


class WebCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = boutique(self.base / "Boutique web")
        self.index = self.base / "carte.json"
        self.scope = Scope("boutique", self.root, self.index)
        self.access = Access(self.scope, frozenset({"read", "verify", "build", "update"}), "local")
        self.builder = LocalBuilder(self.access, extractors="web")
        self.reader = LocalReader(self.access, extractors="web")

    def source(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data.encode())

    def build(self, op="build"):
        answer = self.builder.write(op, write_index=True)
        self.assertEqual(answer["reason"], "ok", answer)
        self.files = json.loads(self.index.read_bytes())["files"]
        self.graph = Graph(self.files)
        return answer

    def impact(self, name=PRICE, related=False):
        result = self.reader.query("impact", symbol=name, include_related=related, depth=8, limit=50)
        self.assertEqual(result["code"], 0, result)
        return result["results"]

    def edges(self, name, kind):
        return [e for e in self.impact(name)["outgoing"] if e["kind"] == kind]

    def targets(self, name, kind="call"):
        return [self.graph.symbols[e["target"]]["name"] if e["target"] else None
                for e in self.edges(name, kind)]


class Compatibility(WebCase):
    def test_t34_denials_and_missing_parser_precede_publication(self):
        with patch("orkyna.codemap.web.util.find_spec", return_value=None) as load:
            for access, reason in [(replace(self.access, mode="mentor"), "mode_denied"),
                                   (replace(self.access, denied=frozenset({"build"})), "permission_denied")]:
                builder = LocalBuilder(access, extractors="web")
                self.assertEqual(builder.write("build", write_index=True)["reason"], reason)
            self.assertEqual(self.builder.write("build")["reason"], "confirmation_required")
            load.assert_not_called()
            self.assertEqual(self.builder.write("build", write_index=True)["reason"], "web_unavailable")
        self.assertFalse(self.index.exists())
        self.assertEqual(list(self.base.iterdir()), [self.root])

    def test_t35_v1_default_and_wrong_registry(self):
        result = LocalBuilder(self.access).write("build", write_index=True)
        self.assertEqual(result["schema_version"], "orkyna.map.response/1")
        self.assertEqual(result["coverage"]["unsupported"], 8)
        before = self.index.read_bytes()
        reader = LocalReader(self.access)
        self.assertEqual(reader.query("find", symbol="total"), reader.freeze().query("find", symbol="total"))
        self.assertEqual(self.reader.query("status")["reason"], "rebuild_required")
        self.assertEqual(self.builder.write("update", write_index=True)["reason"], "rebuild_required")
        self.assertEqual(reader.query("impact", symbol="total", include_related=True)["code"], 2)
        self.assertEqual(before, self.index.read_bytes())


@WEB
class Languages(WebCase):
    def test_t28_injection_interface_trait_magic_procedure_and_phpunit(self):
        self.source("backend/ControllerTest.php", r"""<p>Prix::total(3)</p><?php
namespace App;
use App\Facturation\Tarif as Prix;
use function App\util as dep;
interface I { public function get(); }
trait Tr {}
class Base {}
class ControllerTest extends Base implements I {
    use Tr;
    private Prix $another;
    public function __construct(private Prix $service, private I $contract) {}
    public function testTarif() {
        $this->service->total(5); $this->get(); $this->contract->get(); $this->$name();
        $s = new Prix(); $s->total(3); dep(); $ref = Prix::total(...);
    }
    function get() { return \App\Facturation\Tarif::total(1); }
    function __call($name, $args) {}
}
require_once __DIR__ . '/functions.php';
?>""")
        self.source("backend/functions.php", r"""<h1>util()</h1><?php namespace App;
function util() { return 1; } ?>""")
        self.build()
        test = r"App\ControllerTest::testTarif"
        self.assertEqual(self.targets(test), [PRICE, r"App\ControllerTest::get", None, None, PRICE, r"App\util"])
        self.assertEqual(self.targets(test, "new"), [r"App\Facturation\Tarif"])
        self.assertEqual(self.targets(test, "reference"), [PRICE])
        self.assertEqual(self.edges(test, "call")[2]["method"], "container")
        self.assertEqual(self.targets(r"App\ControllerTest::get"), [PRICE])
        for kind, name in (("trait", "Tr"), ("implements", "I"), ("extends", "Base")):
            self.assertEqual(self.targets(r"App\ControllerTest", kind), ["App\\" + name])
        self.assertEqual(self.targets("backend/ControllerTest.php", "include"), ["backend/functions.php"])
        self.assertTrue(any(hit["test"] for hit in self.impact()["callers"]))
        self.assertEqual(self.impact(r"App\Port\Tarif::total")["callers"], [])
        self.assertEqual(self.impact(r"App\ControllerTest::$another")["definition"]["kind"], "property")

    def test_t28_psr4_filters_observed_declarations(self):
        self.source("copies/Tarif.php", FILES["backend/Facturation/Tarif.php"])
        self.build()
        self.assertEqual(self.edges(CONTROLLER, "call")[0]["method"], "ambiguous")
        self.source("composer.json", json.dumps({"autoload": {"psr-4": {"App\\": "backend/"}}}))
        self.build("update")
        edge, = self.edges(CONTROLLER, "call")
        self.assertEqual(self.graph.symbols[edge["target"]]["path"], "backend/Facturation/Tarif.php")
        self.assertEqual(edge["configuration"], "composer.json")

    def test_t29_reexports_commonjs_scopes_and_cycles(self):
        self.source("lib.mjs", "export default function fn(){} export const run = () => fn();")
        self.source("bar.js", "export {run as act} from './lib.mjs';")
        self.source("c.cjs", "function common(){}; module.exports={common};")
        self.source("main.js", """import x from './lib.mjs';
import {act as go} from './bar';
const c = require('./c.cjs');
export function start(){ x(); go(); c.common(); /* go(); */ "go()"; }
function masked(go){ go(); }
function late(){ go(); const go = 1; }
function hoisted(){ if (ready) {var go=other} go(); }
function fake(require){ const f=require('./lib.mjs'); f(); }
class Hidden { #run(){} wrapper(){ this.#run() } }
function calc(){ import('./' + name); }
class Service { first(){ this.second() } second(){} }
""")
        self.source("a.js", "export {a} from './b';")
        self.source("b.js", "export {a} from './a';")
        self.source("cycle.js", "import {a} from './a'; function cycle(){a()}")
        self.build()
        self.assertEqual(self.targets("start"), ["lib.mjs::fn", "lib.mjs::run", "c.cjs::common"])
        edge = self.edges("start", "call")[1]
        self.assertEqual([x["path"] for x in edge["via"]], ["bar.js", "lib.mjs"])
        self.assertEqual(edge["import_line"], 2)
        self.assertEqual(self.targets("first"), ["main.js::Service::second"])
        for name in ("masked", "late", "hoisted", "wrapper"):
            self.assertEqual(self.targets(name), [None])
        self.assertEqual(self.targets("fake"), [None, None])
        self.assertEqual(self.edges("cycle", "call")[0]["method"], "cycle")
        self.assertIsNone(self.edges("calc", "import")[0]["target"])
        self.source("bar/index.ts", "export const act = () => 0")
        self.build("update")
        self.assertEqual(self.edges("start", "call")[1]["method"], "ambiguous")

    def test_t30_sharing_types_overload_and_declarations(self):
        self.source("types.d.ts", "export declare function noop():void; export interface Declared {}")
        self.source("src/k.ts", """export interface K {v:number}
export type R=K; export enum E { a, b }
export function g(x:string):number;
export function g(x:any) { return 1; }""")
        self.source("barrel.ts", "export type {K as T} from '@/k'; export { g as fun } from '@/k';")
        self.source("exec.ts", """import type {T} from './barrel';
import {fun} from './barrel'; import {noop} from './types.d.ts';
class C implements T { v=1; }
function use(a:T):T {fun('x'); T(); noop(); return a;}""")
        self.source("tsconfig.json", '{"compilerOptions":{"paths":{"@/*":["src/*"]}}}')
        self.build()
        self.assertEqual(self.targets("use"), ["src/k.ts::g", None, None])
        self.assertEqual(self.targets("C", "implements"), ["src/k.ts::K"])
        self.assertEqual(self.targets("use", "type"), ["src/k.ts::K"] * 2)
        self.assertEqual(self.impact("K", True)["callers"], [])
        self.assertEqual(self.impact("R")["definition"]["kind"], "type")
        self.assertEqual(self.impact("E")["definition"]["kind"], "enum")
        self.assertEqual(self.impact("noop")["definition"]["kind"], "signature")
        for paths in (["../other/*"], ["src/*", "other/*"]):
            self.source("tsconfig.json", json.dumps({"compilerOptions": {"paths": {"@/*": paths}}}))
            self.build("update")
            self.assertEqual(self.targets("C", "implements"), [None])

    def test_t31_options_setup_masking_positions_and_dynamic(self):
        self.source("front/Options.vue", """<template><ligne-prix/><button @click="run"/></template>
<script>import LignePrix from './LignePrix.vue'
export default {components:{LignePrix},methods:{run(){this.next()},next(){}}}
</script><style>.x { content: "next()" }</style>""")
        self.source("front/Compo.vue", """<template>
  <div v-for="go in items"><button @click="go"/></div>
  <button
     title="é" @click="go()"/>
  <component :is="go"/>
</template>
<script>export const version=1;</script>
<script setup>import Inutile from './LignePrix.vue'
const go=()=>{}; defineProps({prix:Number}); defineEmits(['ok']);</script>
<docs>go()</docs>""".replace("\n", "\r\n"))
        self.source("front/Bad.vue", "<template><p>x</template>")
        self.source("front/Unknown.vue", '<template lang="pug">test</template>')
        self.source("front/Ext.vue", '<script src="../.env"></script>')
        self.build()
        self.assertEqual(self.targets("Options", "component"), ["LignePrix"])
        self.assertEqual(self.targets("Options", "handler"), ["Options::run"])
        self.assertEqual(self.targets("Options::run"), ["Options::next"])
        self.assertEqual(self.targets("Compo", "component"), [])
        self.assertEqual(self.targets("Compo", "handler"), [None])
        self.assertEqual(self.targets("Compo"), [])
        self.assertEqual(self.targets("Compo", "template_call"), ["Compo::go"])
        site, = self.edges("Compo", "template_call")
        self.assertEqual((site["line"], site["column"]), (4, len('     title="é" @click="'.encode())))
        self.assertEqual(self.impact("prix")["definition"]["kind"], "prop")
        self.assertEqual(self.impact("ok")["definition"]["kind"], "event")
        states = {Path(f["path"]).name: f["state"] for f in self.files}
        self.assertEqual(states["Bad.vue"], "error")
        for name in ("Compo.vue", "Unknown.vue", "Ext.vue"):
            self.assertEqual(states[name], "partial")
        self.assertNotIn(b".env", self.index.read_bytes())


@WEB
class Proofs(WebCase):
    def test_t32_chain_and_both_readers(self):
        built = self.build()
        self.assertEqual((built["coverage"]["analyzed"], built["coverage"]["excluded"]), (9, 1))
        self.assertFalse(built["coverage"]["partial"])
        self.assertEqual(self.reader.query("find", symbol="total")["results"]["total"], 3)
        ordinary = self.impact()
        self.assertNotIn("related", ordinary)
        self.assertEqual(ordinary["definition"]["line"], 4)
        caller, = ordinary["callers"]
        self.assertEqual(caller["symbol"]["name"], CONTROLLER)
        self.assertEqual(caller["proof"][0]["alias"], "Prix")
        result = self.impact(related=True)
        self.assertEqual(result["callers"], ordinary["callers"])
        self.assertEqual([x["distance"] for x in result["related"]], [2, 3, 4, 5])
        self.assertTrue(all(x["certainty"] == "hypothesis" for x in result["related"]))
        component = result["related"][-1]
        self.assertEqual(component["symbol"]["name"], "Devis")
        proof = component["proof"]
        self.assertEqual([e["kind"] for e in proof], ["call", "http", "call", "call", "handler"])
        self.assertEqual([e["line"] for e in proof], [9, 2, 4, 9, 3])
        self.assertEqual([e["import_line"] for e in proof], [3, None, 2, 7, None])
        self.assertEqual(proof[1]["endpoint"], "GET /api/total")
        self.assertEqual(proof[1]["route"]["line"], 7)
        self.assertEqual(proof[1]["route"]["path"], "backend/DevisController.php")
        self.assertEqual(proof[1]["certainty"], "hypothesis")
        self.assertEqual(proof[2]["alias"], "lire")
        self.assertEqual(self.impact("charger")["callers"], [])
        reverse = self.impact(component["symbol"]["id"], True)
        target = next(x for x in reverse["related"] if x["symbol"]["name"] == PRICE)
        self.assertEqual(target["proof"], proof[::-1])
        self.assertEqual(self.targets("Devis", "component"), ["LignePrix"])
        self.assertEqual(self.edges("Devis", "component")[0]["import_line"], 6)
        self.assertEqual(self.impact("Montant")["callers"], [])
        self.assertEqual(self.edges("chargerTotal", "type")[0]["import_line"], 1)
        for option in (dict(limit=2), dict(budget=1), dict(depth=2)):
            answer = self.reader.query("workset", symbol=PRICE, include_related=True, **option)
            self.assertTrue(answer["truncated"])
            self.assertIn(next(iter(option)), answer["limits"])
        with patch("orkyna.codemap.web.parsers", side_effect=AssertionError):
            for reader in (self.reader.freeze(), MemoryReader(self.access, self.index.read_bytes(),
                                                             extractors="web")):
                for op in ("status", "impact", "workset", "find"):
                    opts = dict(verify=True, symbol=PRICE, include_related=op in ("impact", "workset"))
                    self.assertEqual(self.reader.query(op, **opts), reader.query(op, **opts))
                self.assertEqual(suggest(reader, PRICE), suggest(self.reader, PRICE))

    def test_t32_http_ambiguity_dynamic_prefix_and_origin(self):
        controller = FILES["backend/DevisController.php"].replace("DevisController", "Other")
        self.source("backend/Other.php", controller.replace("'GET'", "'POST'"))
        self.build()
        self.assertEqual(self.targets("requete", "http"), [CONTROLLER])
        self.source("backend/Other.php", controller)
        self.build("update")
        self.assertEqual(self.edges("requete", "http")[0]["method"], "ambiguous")
        self.assertFalse(self.impact(related=True)["related"])
        self.source("backend/Other.php", controller.replace("final class", "#[Route(PREFIX)] final class"))
        self.build("update")
        self.assertEqual(self.targets("requete", "http"), [CONTROLLER])
        self.source("front/http.js", """export function requete() {
          fetch('/api/' + id); fetch('https://prive.test/api/total');
          fetch('/api/total?token=SENTINELLE'); fetch('/api/1234'); fetch('/api/SENTINELLE');
          fetch('/api/total', {method: verb, headers: {secret: 'SENTINELLE'}});
        }""")
        self.build("update")
        self.assertEqual(self.targets("requete", "http"), [None] * 6)
        for forbidden in (b"prive.test", b"SENTINELLE", b"1234", b"headers"):
            self.assertNotIn(forbidden, self.index.read_bytes())

    def test_t33_each_update_equals_full_rebuild(self):
        self.build()
        before = self.index.read_bytes()
        same = self.build("update")
        self.assertFalse(same["results"]["published"])
        self.assertEqual(same["metrics"]["analyzed"], 0)
        self.assertEqual(before, self.index.read_bytes())
        js = self.root / "front/http.js"
        stat = js.stat()
        switch(self.root)
        os.utime(js, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        self.assertEqual(js.stat().st_size, stat.st_size)
        self.assertEqual(self.reader.query("status", verify=True)["reason"], "stale")
        changes = [
            (lambda: None, 1, False),
            (lambda: switch(self.root, "backend/DevisController.php"), 1, True),
            (lambda: self.source("front/devis.ts", "export function broken("), 1, False),
            (lambda: self.source("front/devis.ts", FILES["front/devis.ts"]), 1, True),
            (lambda: js.rename(js.with_name("new.js")), 1, False),
            (lambda: self.source("front/http.js", "export {requete} from './new.js'"), 1, True),
            (lambda: self.source("front/http.js", "export {requete} from '@/new.js'"), 1, False),
            (lambda: self.source("tsconfig.json", '{"compilerOptions":{"paths":{"@/*":["front/*"]}}}'), 1, True),
            (lambda: js.unlink(), 0, False),
        ]
        for i, (change, analyzed, linked) in enumerate(changes):
            with self.subTest(step=i):
                change()
                updated = self.build("update")
                self.assertEqual(updated["metrics"]["analyzed"], analyzed)
                reached = {hit["symbol"]["name"] for hit in self.impact(related=True)["related"]}
                self.assertEqual("Devis" in reached, linked)
                index = self.base / f"full-{i}.json"
                other = replace(self.access, scope=replace(self.scope, index=index))
                self.assertEqual(LocalBuilder(other, extractors="web").write("build", write_index=True)["code"], 0)
                full = LocalReader(other, extractors="web")
                self.assertEqual(self.files, json.loads(index.read_bytes())["files"])
                for op in ("status", "impact", "workset"):
                    def project(reader):
                        answer = reader.query(op, symbol=PRICE, include_related=op != "status", depth=8)
                        answer.pop("built_at")
                        return answer
                    self.assertEqual(project(full), project(self.reader))

    def test_t34_revocation_version_validation_and_atomic_failure(self):
        self.build()
        raw = self.index.read_bytes()
        checks = iter((True, False))
        revocable = replace(self.access, permit=lambda scope, op: next(checks) if op == "read" else True)
        revoked = LocalReader(revocable, extractors="web").query("find", symbol=PRICE)
        self.assertEqual((revoked["reason"], revoked["results"]), ("permission_denied", {}))
        wrong = LocalReader(self.access)
        self.assertEqual(wrong.query("status")["reason"], "rebuild_required")
        denied = LocalReader(replace(self.access, denied=frozenset({"read"})), extractors="web")
        with patch.object(self.reader, "_load", side_effect=AssertionError):
            self.assertEqual(hypothesis(self.reader, PRICE, denied, "Devis")["code"], 2)
        with patch("orkyna.codemap.web.metadata.distribution") as dist:
            dist.return_value.version = "0.0"
            self.assertEqual(self.builder.write("update", write_index=True)["reason"], "web_incompatible")
        switch(self.root)
        with patch("orkyna.codemap.storage.os.replace", side_effect=OSError):
            self.assertEqual(self.builder.write("update", write_index=True)["reason"], "io_error")
        self.assertEqual(raw, self.index.read_bytes())
        data = json.loads(raw)
        data.pop("checksum")
        data["extractors"]["resolver"] = "old"
        self.index.write_bytes(encode(data))
        self.assertEqual(self.reader.query("status")["reason"], "rebuild_required")
        data = json.loads(raw)
        data.pop("checksum")
        data["files"][0]["sites"][0]["extra"] = "SENTINELLE"
        self.index.write_bytes(encode(data))
        self.assertEqual(self.reader.query("status")["reason"], "invalid_index")

    def test_t34_exclusions_and_mixed_corpus_limits(self):
        self.source("vendor/other.php", "<?php class PrivateClass {}")
        self.source("node_modules/x.js", "export function secret(){}")
        self.source("front/trap.js", "import {x} from '../node_modules/x.js'; x()")
        self.source("large.ts", "x" * (512 * 1024 + 1))
        self.source("deep.js", "const value=" + "(" * 150 + "0" + ")" * 150)
        for i in range(10):
            for name in ("front/devis.ts", "front/http.js", "front/Devis.vue",
                         "backend/Port/Tarif.php", "temoin.py"):
                self.source(f"copy-{i}/{name}", FILES[name])
        opened = []
        real = os.open

        def track(path, flags, *args, **kwargs):
            opened.append(Path(path).name)
            return real(path, flags, *args, **kwargs)

        with patch("os.open", track):
            answer = self.build()
            self.assertEqual(self.reader.query("status", verify=True)["freshness"], "fresh")
        self.assertFalse({".env", "other.php", "x.js", "large.ts"} & set(opened))
        self.assertEqual(answer["coverage"]["inspected"], 62)
        self.assertEqual(answer["coverage"]["by_language"]["typescript"]["ignored"], 1)
        self.assertEqual(next(f for f in self.files if f["path"] == "deep.js")
                         ["diagnostics"][0]["reason"], "depth_limit")
        self.assertNotIn(b"node_modules", self.index.read_bytes())
        before = self.index.read_bytes()
        self.source("overflow.js", "f();")
        with patch("orkyna.codemap.files.MAX_ENTRIES", 10):
            self.assertEqual(self.builder.write("update", write_index=True)["reason"], "entry_limit")
        self.assertEqual(before, self.index.read_bytes())


@WEB
class WebCli(OfflineCliCase):
    def test_t35_six_commands_with_audit(self):
        root = boutique(self.root / "web")
        output = self.root / "build"
        output.mkdir()
        index = output / "carte.json"

        def run(action, *args, code=0, allow=False):
            result = self.python("-m", "orkyna", "map", action, "--project", "boutique", "--root",
                                 str(root), "--index", str(index), "--json", "--extractors", "web",
                                 *args, write_root=output if allow else None)
            self.assertEqual(result.returncode, code, result.stderr or result.stdout)
            self.assertFalse(result.stderr)
            return json.loads(result.stdout)

        run("build", "--write-index", allow=True)
        run("status", "--verify", "--mode", "mentor")
        run("find", "--symbol", "total")
        for op in ("impact", "workset"):
            run(op, "--symbol", PRICE, "--depth", "8", "--include-related", "--verify")
        self.assertEqual(run("update", "--mode", "mentor", "--write-index", code=2)["reason"], "mode_denied")
        self.assertFalse(run("update", "--write-index")["results"]["published"])
