"""T94, T97, T104 et T105. Lecteurs instrumentés et transports exclusivement fictifs."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from hashlib import sha256
from io import BytesIO, StringIO
import json
import runpy
import sys
from threading import Barrier, Event
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from test_orchestration import DUO, FIXTURE, Host, WORKFLOW
from test_triage import OfflineCliCase
from orkyna.evaluation import Profile, execute, load_suite
from orkyna.workflow import Orchestrator


LOCAL = SimpleNamespace(**runpy.run_path(str(DUO / "local.py")))
CLIENTS = SimpleNamespace(**runpy.run_path(str(DUO / "clients.py")))
DIFF = [dict(input=50, actual=5, expected=0)]


class Local(unittest.TestCase):
    def test_t94_both_readers_finish_before_either_response_is_released(self):
        reached, release = Barrier(3, timeout=10), Event()
        seen = set()
        def agent(read):
            seen.add(read("own"))
            return {}
        with ThreadPoolExecutor(max_workers=2) as pool:
            tasks = [pool.submit(LOCAL.execute_one, agent, "own", value, reached, release)
                     for value in ("one", "two")]
            try:
                reached.wait()
                self.assertEqual(seen, {"one", "two"})
                self.assertFalse(any(f.done() for f in tasks))
            finally:
                release.set()
            for f in tasks:
                self.assertEqual(f.result()[1], ["own"])

    def test_t94_barrier_behind_product_port(self):
        for order, parallel in ((["inspect", "tests"], 2), (["tests", "inspect"], 2),
                                (["inspect", "tests"], 1)):
            data = LOCAL.run(order, parallel)
            self.assertEqual((data["launch_order"], data["return_order"], data["peak_in_flight"]),
                             (["inspect", "tests"], order, parallel))
            self.assertEqual(data["summary"]["differences"], DIFF)
            self.assertFalse(data["summary"]["tests_executed"])
            self.assertEqual((data["origin"], data["runtime_verified"]), ("simulation", False))

    def test_t94_values_come_from_the_two_inputs(self):
        self.assertEqual(LOCAL.run(source=LOCAL.SOURCE.replace(">", ">="))["summary"]["differences"], [])
        self.assertEqual(LOCAL.run(policy=LOCAL.POLICY.replace("true", "false"))["summary"]["differences"], [])
        calls = []
        def reader(name):
            calls.append(name)
            return LOCAL.SOURCE
        self.assertEqual(LOCAL.review(reader)["values"], [5, 5, 0])
        self.assertEqual(calls, ["source"])

    def test_t97_worker_can_read_only_own_resource(self):
        def denied(read):
            return read("policy")
        with self.assertRaises(PermissionError):
            LOCAL.execute_one(denied, "source", LOCAL.SOURCE, Barrier(1), Event())


class Integration(OfflineCliCase):
    def test_t97_independent_eval_run_on_both_readers(self):
        suite = load_suite(DUO / "suite.toml")
        profiles = {name: Profile(role.instructions.body, role.tools) for name, role in WORKFLOW.profiles.items()}
        inputs = {"inspect": {"shipping.py": LOCAL.SOURCE}, "tests": {"policy.json": LOCAL.POLICY}}
        def agent(request):
            self.assertFalse({"facts", "suite", "targets", "max_payload_bytes"} & vars(request).keys())
            reader = LOCAL.review if request.role == "review" else LOCAL.propose
            key, = inputs["inspect" if request.role == "review" else "tests"]
            return reader(lambda alias: request.read(key))

        batch, report = execute(suite, lambda: agent, revision="v1", profiles=profiles, inputs=inputs,
                                targets=LOCAL.TARGETS, parent_role="coordinator")
        self.assertEqual(report["verdict"], "PASS")
        self.assertEqual([row["facts"] for row in batch["rows"]], [b["facts"] for b in LOCAL.run()["branches"]])
        path = self.root / "observations.json"
        for actor, code, verdict in (("review", 0, "PASS"), ("coordinator", 1, "FAIL")):
            batch["rows"][0]["calls"][0]["actor"] = actor
            path.write_text(json.dumps(batch), encoding="utf-8")
            result = self.python("-m", "orkyna", "eval", "run", "--suite", DUO / "suite.toml",
                                 "--observations", path, "--json")
            self.assertEqual(result.returncode, code)
            data = json.loads(result.stdout)
            self.assertEqual((data["verdict"], data["coverage"]["facts_passed"]), (verdict, 2))


class Transport:
    def __init__(self, engine):
        self.sent, self.stopped = [], []
        self.description = CLIENTS.Inventory(engine, "test-1", True, True, True, True, "simulation")

    def inventory(self):
        return self.description

    def send(self, parent, route, mission):
        self.sent.append((parent, route, mission))

    def stop(self, thread):
        self.stopped.append(thread)


def connected(engine):
    transport = Transport(engine)
    port = CLIENTS.ClientPort(transport, "root", {"source": "source", "policy": "policy"},
                              engine=engine, tested_version="test-1")
    h = Host()
    h.caps(can_stop=True)
    h.driver.port = port
    h.run()
    links = [CLIENTS.Link(r.scope.session, r.run, r.attempt, r.thread, p, r.actor, r.role)
             for p, r, _ in transport.sent]
    return h, port, transport, links


def finish(h, port, link, name):
    answer, evidence = FIXTURE.replies[name]
    h.driver.receive(port.finish(link, answer, coverage="complete", writes=0, cost=evidence.cost))


class Clients(unittest.TestCase):
    def test_t104_reader_binds_native_turn_and_projects_one_effect_per_call(self):
        h, port, _, (a, b) = connected("codex")
        copies = {"source": LOCAL.SOURCE, "policy": LOCAL.POLICY}
        reader = CLIENTS.WorkshopReader(port, copies, lambda route: route.scope == h.state.scope)
        reader.bind(a, "child-A", "turn-A")
        reader.bind(b, "child-B", "turn-B")
        for key, alias in [("A", "source"), ("B", "policy")]:
            value = reader.read("child-" + key, "turn-" + key, "same-id", {"alias": alias})
            self.assertEqual(value, copies[alias])
        self.assertFalse(any(port.events.values()))
        for key, task in [("B", "tests"), ("A", "inspect")]:
            child, turn = "child-" + key, "turn-" + key
            reader.completed(child, turn, "same-id", True)
            reader.completed(child, turn, "same-id", True)
            answer, evidence = FIXTURE.replies[task]
            receipt = reader.finish(child, turn, answer, coverage="complete", writes=0, cost=evidence.cost)
            self.assertEqual(len(receipt.evidence.calls), 1)
            h.driver.receive(receipt)
        report = h.run()
        self.assertEqual(report["verdict"], "COMPLETE")
        self.assertEqual(report["origin"], "simulation")
        self.assertNotIn("child-A", json.dumps(report))
        with self.assertRaises(PermissionError):
            reader.read("child-A", "turn-A", "again", {"alias": "source"})

    def test_t104_reader_rejects_unbound_reassigned_swapped_or_revoked_calls(self):
        for case in ("parent", "rebind", "reuse", "wrong_turn", "wrong_child", "forged",
                     "wrong_alias", "revoked", "replayed", "unserved", "conflict"):
            with self.subTest(case=case):
                _, port, _, (a, b) = connected("codex")
                reader = CLIENTS.WorkshopReader(port, {"source": "a", "policy": "b"},
                                                lambda route: case != "revoked")
                reader.bind(a, "a", "turn")
                if case in ("replayed", "conflict"):
                    reader.read("a", "turn", "id", {"alias": "source"})
                if case == "conflict":
                    reader.completed("a", "turn", "id", False)
                with self.assertRaises(PermissionError):
                    if case == "parent":
                        reader.bind(b, b.parent, "turn")
                    elif case == "rebind":
                        reader.bind(a, "other", "turn")
                    elif case == "reuse":
                        reader.bind(b, "a", "turn")
                    elif case in ("unserved", "conflict"):
                        reader.completed("a", "turn", "id", True)
                    else:
                        args = {"alias": "policy" if case == "wrong_alias" else "source"}
                        if case == "forged":
                            args["thread"] = a.thread
                        reader.read("x" if case == "wrong_child" else "a",
                                    "x" if case == "wrong_turn" else "turn", "id", args)
                self.assertFalse(any(port.events.values()))

    def test_t105_reader_requires_parent_and_completed_effect(self):
        for missing in ("parent", "completion"):
            _, port, _, (a, _) = connected("copilot")
            reader = CLIENTS.WorkshopReader(port, {"source": "a", "policy": "b"}, lambda route: True)
            if missing == "parent":
                with self.assertRaises(PermissionError):
                    reader.bind(replace(a, parent=None), "a", "turn")
            else:
                reader.bind(a, "a", "turn")
                reader.read("a", "turn", "id", {"alias": "source"})
                receipt = reader.finish("a", "turn", None, coverage="complete", writes=None, cost=None)
                self.assertEqual(receipt.evidence.call_coverage, "partial")
                self.assertEqual(receipt.evidence.calls[0]["outcome"], "attempted")

    def test_t104_reject_swapped_local_binding_before_transport(self):
        transport = Transport("codex")
        h = Host()
        port = CLIENTS.ClientPort(transport, "root", {"source": "policy", "policy": "source"},
                                  engine="codex", tested_version="test-1")
        with self.assertRaisesRegex(ValueError, "target_mismatch"):
            Orchestrator(h.state, port, lambda: h.session, lambda: h.now).advance()
        self.assertFalse(transport.sent)
        self.assertFalse(h.state.entries)

    def test_t105_inventory_can_only_reduce_effective_capacity(self):
        transport = Transport("copilot")
        transport.description = replace(transport.description, concurrent=False, stop=False)
        port = CLIENTS.ClientPort(transport, "root", {"source": "source", "policy": "policy"},
                                  engine="copilot", tested_version="test-1")
        h = Host()
        h.session = replace(h.session, origin="observed", verified=True)
        h.caps(can_stop=True, offers=tuple(replace(o, source="session") for o in h.session.capabilities.offers))
        h.driver = Orchestrator(h.state, port, lambda: h.session, lambda: h.now)
        report = h.run()
        self.assertEqual((len(transport.sent), report["origin"]), (1, "simulation"))
        h.driver.lost(transport.sent[0][1])
        report = h.run()
        self.assertFalse(report["attempts"][0]["stop_requested"])
        self.assertFalse(transport.stopped)

    def test_t104_two_threads_interleaved_and_correlated(self):
        h, port, transport, (a, b) = connected("codex")
        self.assertEqual([m.targets for _, _, m in transport.sent], [("source",), ("policy",)])
        for wrong in (replace(a, thread=b.thread), replace(a, parent="elsewhere"),
                      replace(a, attempt=b.attempt), replace(a, actor=b.actor), replace(a, role=b.role)):
            with self.assertRaises(ValueError):
                port.observed_read(wrong, "e0", "source", "succeeded")
        with self.assertRaises(ValueError):
            port.observed_read(a, "e0", "policy", "succeeded")
        self.assertEqual(len(h.state.pending), 2)
        port.observed_read(a, "e1", "source", "attempted")
        port.observed_read(b, "e1", "policy", "succeeded")
        finish(h, port, b, "tests")
        port.observed_read(a, "e2", "source", "succeeded")
        finish(h, port, a, "inspect")
        report = h.run()
        self.assertEqual((report["return_order"], report["summary"]["differences"]), (["tests", "inspect"], DIFF))
        self.assertFalse(report["runtime_verified"])

    def test_t104_proposed_tool_is_not_a_completed_read(self):
        h, port, _, (a, b) = connected("codex")
        port.observed_read(a, "e1", "source", "attempted")
        finish(h, port, a, "inspect")
        h.driver.lost(h.state.entries[b.attempt].route)
        self.assertEqual(h.run()["verdict"], "FAILED")
        self.assertEqual(port.transport.stopped, [b.thread])

    def test_t105_copilot_filtered_link_or_missing_parent(self):
        for parent, verdict in (("root", "COMPLETE"), (None, "INCOMPLETE")):
            h, port, _, (a, b) = connected("copilot")
            a = replace(a, parent=parent)
            if parent:
                port.observed_read(a, "e1", "source", "succeeded")
            else:
                with self.assertRaises(ValueError):
                    port.observed_read(a, "e1", "source", "succeeded")
            port.observed_read(b, "e2", "policy", "succeeded")
            finish(h, port, a, "inspect")
            finish(h, port, b, "tests")
            self.assertEqual(h.run()["verdict"], verdict)

    def test_t105_local_manual_or_unqualified_interface(self):
        transport = Transport("copilot")
        original = transport.description
        for changes in (dict(engine="local"), dict(version="unknown"), dict(reader=False), dict(delegation=False)):
            transport.description = replace(original, **changes)
            with self.assertRaises(ValueError):
                CLIENTS.ClientPort(transport, "root", {}, engine="copilot", tested_version="test-1")
        self.assertEqual(transport.sent, [])


class Recipes(OfflineCliCase):
    @unittest.skipUnless(sys.platform == "win32", "Contrôle du lanceur Windows")
    def test_t104_t105_zero_overage_requires_case_specific_attestation(self):
        validate = runpy.run_path(str(DUO / "windows.py"))["validate_permit"]
        for case, version, control in (("T104", "0.180.0", "included_only"),
                                       ("T105", "1.151.1", "additional_usage_disabled")):
            root = self.root.resolve() / case
            (root / "engine").mkdir(parents=True)
            path = root / "engine/permit.json"
            sample = dict(case=case, version=version, bounds=[1, 1], approved=True,
                          model="test-only", expires="2099-01-01T00:00:00+00:00")
            valid = dict(maximum=0, verified=True, control=control)
            for value in (None, {}, dict(valid, maximum=1), dict(valid, maximum=False),
                          dict(valid, verified=False), dict(valid, control="unknown")):
                path.write_text(json.dumps(dict(sample, zero_overage=value)), encoding="utf-8")
                with self.assertRaises(SystemExit):
                    validate(root)
            path.write_text(json.dumps(dict(sample, zero_overage=valid)), encoding="utf-8")
            validate(root)

    @unittest.skipUnless(sys.platform == "win32", "Contrôle du lanceur Windows")
    def test_t104_device_login_only_in_live_relay_without_capturing_code(self):
        module = runpy.run_path(str(DUO / "windows.py"))
        with patch.object(module["Container"], "__init__", return_value=None), \
                patch.object(module["Container"], "grant"), patch.object(module["Container"], "release"), \
                patch.object(module["Container"], "run", return_value=1) as launch:
            for live in (False, True):
                relay = module["CodexRelay"](self.root, self.home, live)
                try:
                    if live:
                        with self.assertRaises(SystemExit):
                            relay.start()
                        launch.assert_called_once_with([self.root / "codex.exe", "login", "--device-auth"],
                                                       self.root / "workspace", self.root / "home", 300,
                                                       internet=True, login_console=True)
                    else:
                        relay.start()
                        launch.assert_not_called()
                finally:
                    relay.stop()

    def test_t104_t105_workshops_keep_host_and_editor_separate(self):
        with patch.dict("sys.modules", local=LOCAL):
            recipes = runpy.run_path(str(DUO / "prepare.py"))
        files = recipes["workshops"](recipes["prepare"]())
        for case, folder, ext in (("T104", ".codex", "toml"), ("T105", ".github", "agent.md")):
            tree = {k.split("/", 1)[1]: v for k, v in files.items() if k.startswith(case + "/")}
            inventory = json.loads(tree.pop("inventaire.json"))
            self.assertEqual(inventory, {k: sha256(v).hexdigest() for k, v in tree.items()})
            self.assertEqual({k for k in tree if k.startswith("workspace/")},
                             {f"workspace/{folder}/agents/orkyna-{r}.{ext}" for r in ("review", "test")})
            self.assertEqual(json.loads(tree["releve.json"])["status"], "not_run")
            host = json.loads(tree["extension/host.json"])
            self.assertEqual(host["case"], case)
            self.assertNotIn("copies", host)
            self.assertEqual(json.loads(tree["engine/inputs.json"])["copies"],
                             {"source": LOCAL.SOURCE, "policy": LOCAL.POLICY})
            self.assertNotIn("engine/permit.json", tree)
            self.assertEqual("tool" in host, case == "T104")
            manifest = json.loads(tree["extension/package.json"])
            self.assertNotIn("activationEvents", manifest)
            self.assertFalse(manifest["capabilities"]["untrustedWorkspaces"]["supported"])

    def test_t104_t105_export_never_activates_or_overwrites(self):
        with patch.dict("sys.modules", local=LOCAL):
            main = runpy.run_path(str(DUO / "prepare.py"))["main"]
        output = self.root.resolve() / "kits"
        with patch("sys.argv", ["prepare.py", "--out", str(output)]), redirect_stdout(StringIO()) as log:
            main()
        self.assertEqual(json.loads(log.getvalue())["sha256"],
                         {f.name: sha256(f.read_bytes()).hexdigest() for f in output.iterdir()})
        (output / "T104-codex.zip").write_bytes(b"modified")
        before = self.snapshot()
        for dest in (output, self.root / ".codex", self.root / ".github"):
            with patch("sys.argv", ["prepare.py", "--out", str(dest)]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as error:
                    main()
                self.assertEqual(error.exception.code, 2)
            self.assertEqual(self.snapshot(), before)

    def test_t104_t105_check_is_offline_inert_and_reproducible(self):
        result = self.python(str(DUO / "prepare.py"), "--check")
        self.assertEqual(result.returncode, 0, result.stderr)
        status = json.loads(result.stdout)
        self.assertEqual((status["status"], status["launches"], status["runtime_verified"]),
                         ("not_run", 0, False))
        with patch.dict("sys.modules", local=LOCAL):
            prepare = runpy.run_path(str(DUO / "prepare.py"))["prepare"]
        kits = prepare()
        self.assertEqual(set(kits), {"T104-codex.zip", "T105-copilot.zip"})
        self.assertEqual(status["sha256"], {k: sha256(v).hexdigest() for k, v in kits.items()})
        for name, data in kits.items():
            case, engine = name[:-4].split("-")
            with ZipFile(BytesIO(data)) as archive:
                files = {f: archive.read(f) for f in archive.namelist()}
            sums = files.pop("SHA256SUMS").decode()
            self.assertEqual(sums, "".join(f"{sha256(v).hexdigest()}  {k}\n" for k, v in sorted(files.items())))
            self.assertEqual(files.pop("hote/source/shipping.py"), LOCAL.SOURCE.encode())
            self.assertEqual(files.pop("hote/policy/policy.json"), LOCAL.POLICY.encode())
            form = json.loads(files.pop("hote/releve.json"))
            self.assertEqual((form["case"], form["expected_engine"], form["status"]), (case, engine, "not_run"))
            self.assertTrue(all(v is None for v in form["prerequisites"].values()))
            self.assertEqual([row["target"] for row in form["tasks"]], ["source", "policy"])
            self.assertIsNone(form["overlapping_execution"])
            if case == "T104":
                schema = json.loads(files.pop("hote/outil.json"))["inputSchema"]
                self.assertFalse(schema["additionalProperties"])
                self.assertEqual(schema["required"], ["alias"])
            ext = "toml" if case == "T104" else "agent.md"
            self.assertEqual(set(files), {"LISEZMOI.md", "parent.txt", f"candidats/orkyna-review.{ext}",
                                          f"candidats/orkyna-test.{ext}"})
            for content in files.values():
                self.assertNotIn(LOCAL.SOURCE.encode(), content)
                self.assertNotIn(LOCAL.POLICY.encode(), content)
