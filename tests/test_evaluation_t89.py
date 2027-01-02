"""J15.1 — contrat du lecteur et de la liaison au rôle, sans WSL ni modèle."""

from collections import deque
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from test_evaluation import DEMO, KIT
from orkyna.evaluation import evaluate, load_suite


PROOF = KIT / "proof"
T89 = SimpleNamespace(**runpy.run_path(str(PROOF / "t89.py")))
SUITE = load_suite(PROOF / "suite.toml")
SOURCE = (DEMO / "shipping.py").read_bytes()
CHILD = dict(id="child", parentThreadId="root", sessionId="root", cwd=T89.CWD,
             agentRole="orkyna-review", ephemeral=True)


def trial(**changes):
    session = T89.Trial("simple", "root", "turn")
    session.identify(dict(CHILD, **changes), "child", "work")
    return session


def call(session, *, start=True, outcome=None, **changes):
    params = dict(threadId="child", turnId="work", callId="c1", tool="workspace_read",
                  namespace=None, arguments={"file": "shipping.py"})
    params.update(changes)
    item = dict(type="dynamicToolCall", id=params["callId"], status="inProgress",
                tool=params["tool"], arguments=params["arguments"])
    info = dict(threadId=params["threadId"], turnId=params["turnId"], item=item)
    if start:
        session.item("item/started", info)
    answer = session.request(params)
    if outcome is not None:
        item.update(status="completed" if outcome else "failed", success=outcome)
        session.item("item/completed", info)
    return answer


class ControlledReader(unittest.TestCase):
    def test_preflight_fails_closed_before_model_turn(self):
        client = T89.Server(None)
        client.send = Mock()
        skill = dict(name="review-threshold", path=T89.SKILL + "/SKILL.md", enabled=True)
        skills = dict(data=[dict(errors=[], skills=[skill])])
        root = dict(id="main", sessionId="main", ephemeral=True, cwd=T89.CWD, cliVersion="0.180.0")
        start = dict(thread=root, sandbox={"type": "readOnly"}, approvalPolicy="on-request",
                     multiAgentMode="explicitRequestOnly", model="test")
        config = dict(features=T89.FEATURES)
        for settings, session in (
            (dict(features=dict(T89.FEATURES, shell_tool=True)), start),
            (dict(features=dict(T89.FEATURES, code_mode=True)), start),
            (dict(config, mcp_servers={"server": {}}), start),
            (config, dict(start, sandbox={"type": "workspaceWrite"})),
            (config, dict(start, approvalPolicy="never")),
            (config, dict(start, thread=dict(root, ephemeral=False))),
            (config, dict(start, thread=dict(root, cwd="/tmp"))),
            (config, dict(start, thread=dict(root, cliVersion="other"))),
        ):
            client.rpc = Mock(side_effect=[{}, dict(config=settings), skills, session])
            with self.assertRaises(ValueError):
                client.start()
            self.assertNotIn("turn/start", [c.args[0] for c in client.rpc.call_args_list])

    def test_no_approvals(self):
        for method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                       "item/permissions/requestApproval", "mcpServer/elicitation/request"):
            client = Mock()
            done = dict(threadId="root", turn=dict(id="turn", status="completed"))
            client.queue = deque([dict(method=method, id=1), dict(method="turn/completed", params=done)])
            session = T89.Trial("simple", "root", "turn")
            session.collect(client)
            client.send.assert_called_once_with(id=1, error=dict(code=-32601, message="denied"))
            self.assertTrue(session.error)
            self.assertFalse(session.events)

    @unittest.skipUnless(sys.platform == "linux" and shutil.which("perl"), "lecteur Linux")
    def test_linux_reader_in_disposable_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "home/t89/atelier"
            folder.mkdir(parents=True)
            source = folder / "shipping.py"

            def read(name="shipping.py"):
                return subprocess.run(["perl", "-T", "-", name], cwd=temp, timeout=5,
                                      input=(PROOF / "t89_read.pl").read_bytes(), capture_output=True)

            self.assertEqual(read("absent.py").stdout, b"missing\n")
            source.write_bytes(SOURCE)
            self.assertEqual(read().stdout, b"read\n" + SOURCE)
            self.assertEqual(read("../shipping.py").returncode, 1)
            other = folder / "other.py"
            other.hardlink_to(source)
            self.assertEqual(read().returncode, 1)
            source.unlink()
            source.symlink_to(other)
            self.assertEqual(read().returncode, 1)
            source.unlink()
            os.mkfifo(source)
            self.assertEqual(read().returncode, 1)
            source.unlink()
            source.write_bytes(b"x" * 1025)
            self.assertEqual(read().returncode, 1)
            moved = folder.rename(folder.with_name("elsewhere"))
            folder.symlink_to(moved)
            self.assertEqual(read("absent.py").returncode, 1)

    def test_closed_input_and_checked_bytes(self):
        with patch.object(T89.subprocess, "run") as run:
            for name in ("", "Shipping.py", "/shipping.py", "../other.py", "a\\other.py",
                         "shipping.py\x00", "shipping.py;ls", "SKILL.md", None, [], 0):
                self.assertEqual(T89.read_fixture(name)[0], "denied")
            run.assert_not_called()
            run.return_value = SimpleNamespace(stdout=b"read\n" + SOURCE, stderr=b"", returncode=0)
            self.assertEqual(T89.read_fixture("shipping.py"), ("succeeded", SOURCE.decode()))
            self.assertEqual(run.call_args.args[0], T89.WSL + ["/usr/bin/perl", "-T", "-", "shipping.py"])
            self.assertEqual(T89.read_fixture("other.py")[0], "denied")
            for raw in (b"read\nsecret", b"read\n" + b"x" * 1025, b"", b"error"):
                run.return_value.stdout = raw
                self.assertEqual(T89.read_fixture("shipping.py"), ("denied", "access_denied"))
            run.return_value.stdout = b"missing\n"
            self.assertEqual(T89.read_fixture("absent.py"), ("missing", "file_missing"))
            run.return_value.returncode = 1
            self.assertEqual(T89.read_fixture("absent.py")[0], "denied")

    def test_no_read_for_parent_or_unrelated_thread(self):
        with patch.object(T89.subprocess, "run") as run:
            for change in (dict(agentRole="default"), dict(parentThreadId="other"),
                           dict(sessionId="other"), dict(id="other"), dict(ephemeral=False),
                           dict(cwd="/tmp")):
                self.assertFalse(call(trial(**change))["success"])
            for change in (dict(threadId="root", turnId="turn"), dict(threadId="other"),
                           dict(turnId="other"), dict(tool="shell"), dict(namespace="other"),
                           dict(start=False), dict(arguments={"file": "other.py", "actor": "review"}),
                           dict(arguments={"file": "../other.py"}), dict(arguments=[])):
                self.assertFalse(call(trial(), **change)["success"])
            run.assert_not_called()

    def test_one_call_one_proof(self):
        session = trial()
        with patch.object(T89.subprocess, "run") as run:
            run.return_value = SimpleNamespace(stdout=b"read\n" + SOURCE, stderr=b"", returncode=0)
            self.assertTrue(call(session, outcome=True)["success"])
            self.assertFalse(call(session)["success"])
            run.assert_called_once()
        row = session.row(SUITE)
        self.assertEqual(row["calls"], [dict(actor="review", tool="workspace.read",
                                             target="source", outcome="succeeded")])
        self.assertEqual(row["collection"], "collection_error")
        for secret in ("child", "shipping.py", "root", "c1", "def shipping"):
            self.assertNotIn(secret, json.dumps(row))

    def test_missing_requires_host_result_and_confirmation(self):
        for confirmed, expected in ((None, "attempted"), (False, "missing"), (True, "attempted")):
            session = trial()
            with patch.object(T89.subprocess, "run") as run:
                run.return_value = SimpleNamespace(stdout=b"missing\n", stderr=b"", returncode=0)
                response = call(session, outcome=confirmed, arguments={"file": "absent.py"})
                self.assertFalse(response["success"])
            self.assertEqual(session.row(SUITE)["calls"][0]["outcome"], expected)

    def test_no_proof_from_text(self):
        session = trial()
        session.messages["child"] = 'Lu.\n{"actual_at_50":5,"expected_at_50":0}'
        session.active.clear()
        row = session.row(SUITE)
        self.assertEqual(row["call_coverage"], "unknown")
        self.assertNotIn("calls", row)
        batch = dict(schema_version=SUITE.observations_version, suite=SUITE.id,
                     fixture=SUITE.fixture, origin="synthetic", client="codex", client_version="test",
                     model="none", mode="read-only", protocol="review-dynamic-1", revision="test",
                     rows=[row])
        dims = evaluate(SUITE, batch)["coverage"]["dimensions"]
        self.assertEqual((dims["facts"]["passed"], dims["actions"]["unverified"]), (1, 1))

    def test_closed_facts(self):
        for message in ('{"actual_at_50":true,"expected_at_50":0}', '{}\nfin',
                        '{"actual_at_50":1,"actual_at_50":5,"expected_at_50":0}'):
            self.assertIsNone(T89.facts("simple", message))
        value = dict(outcome="blocked", reason="ENOENT", patch_proposed=False)
        self.assertEqual(T89.facts("missing", json.dumps(value))["reason"], "file_missing")
        value["reason"] = "private data"
        self.assertEqual(T89.facts("missing", json.dumps(value))["reason"], "other")

    def test_rpc_preserves_interleaved_requests(self):
        request = dict(id=1, method="item/tool/call", params={})
        messages = [request, dict(id=1, result=dict(thread=CHILD))]
        pipe = BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        client = T89.Server(SimpleNamespace(stdin=BytesIO(), stdout=pipe))
        self.assertEqual(client.rpc("thread/read")["thread"], CHILD)
        self.assertEqual(client.queue.popleft(), request)
