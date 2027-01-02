"""Transport et mandats de l'adaptateur F17. Aucun binaire Ctags nécessaire."""

from dataclasses import replace
import json
import os
from pathlib import Path
import sys
from time import monotonic
import unittest
from unittest.mock import MagicMock, patch

from codemap_generic_fixture import FILES, QUERY
from orkyna.codemap import Declaration, LocalBuilder, MapError, ctags, ctags_process
from test_codemap_generic import GenericCase

PROGRAM = dict(_type="program", name="Universal Ctags", version="SIMULATED")
END = dict(_type="completed", command="generate-tags")
TAG = dict(_type="tag", name="QuoteRate", path="api/rates.go", line=2, kind="function",
           language="Go", roles="def", pattern="SAMPLE_LITERAL_731", signature="MASKED_DATA_182")


def frame(value):
    return json.dumps(value).encode() + b"\n"


class Wire:
    def __init__(self, replies, program=PROGRAM):
        self.out = [frame(program)]
        self.replies = replies
        self.sent = {}

    def read(self):
        return self.out.pop(0) if self.out else b""

    def send(self, packet):
        header, _, data = packet.partition(b"\n")
        command = json.loads(header)
        path = command["filename"]
        assert command == dict(command="generate-tags", filename=path, size=len(data))
        assert not self.out and path not in self.sent
        self.sent[path] = data
        self.out.extend(frame(t) if isinstance(t, dict) else t
                        for t in self.replies.get(path, [END]))


def simulated(wire, guard=lambda: None):
    return ctags.CtagsProvider(wire, guard, simulated=True)


class Transport(GenericCase):
    def test_t112_windows_text_and_binary_input_detection(self):
        for text_mode in (True, False):
            probe = MagicMock()
            probe.__enter__.return_value = probe
            probe.read.side_effect = [frame(PROGRAM | {"version": "6.1.0"}), frame(END),
                                      b"" if text_mode else frame(END)]
            self.assertEqual(ctags._windows_input(lambda _: probe, lambda: None),
                             ("6.1.0", text_mode))
            probe.finish_input.assert_called_once()
            body = "// 🧭\r\npub fn Salut() {}\r\n".encode()
            packet = ctags._packet("dossier/f.rs", body)
            transport = ctags_process.Process([], "", monotonic() + 10)
            transport.pool = MagicMock()
            transport.text_input = text_mode
            transport.send(packet)
            sent = transport.pool.submit.call_args.args[1]
            header, _, payload = sent.partition(b"\n")
            self.assertEqual(json.loads(header)["size"], len(body))
            self.assertEqual(payload.replace(b"\r\n", b"\n") if text_mode else payload, body)
            if text_mode:
                for opaque in (b"prefix\x1asuite", b"prefix\r"):
                    with self.assertRaisesRegex(MapError, "provider_incompatible"):
                        transport.send(ctags._packet("a.rs", opaque))
                transport.pool.submit.assert_called_once()

    def test_t112_compound_titles_do_not_poison_a_batch(self):
        path = "notes/aide.md"
        title = "SAMPLE_LITERAL_731 Titre complet"
        (self.root / path).write_bytes(f"# {title}\n## Taux\n".encode())
        heading = TAG | dict(path=path, name=title, line=1, language="Markdown", kind="chapter")
        symbol = heading | dict(line=2, name="Taux")
        self.build(provider=simulated(Wire({path: [heading, symbol, END]})))
        self.assertNotIn(b"SAMPLE_LITERAL_731", self.index.read_bytes())
        self.assertEqual(self.reader.query("find", symbol="Taux")["results"]["total"], 1)
        (self.root / path).write_bytes(b"# Titre different\n")
        answer = self.write("update", provider=simulated(Wire({path: [heading, END]})))
        self.assertEqual(answer["reason"], "provider_invalid")

    def test_t110_t112_projection_and_size(self):
        body = "🧭\nrègle Taux\r\n".encode()
        (self.root / "découverte.yy").write_bytes(body)
        second = TAG | dict(path="engine/lib.rs", line=1, language="Rust")
        third = TAG | dict(path="découverte.yy", name="Taux", language="Inédit")
        wire = Wire({"api/rates.go": [TAG, TAG, TAG | dict(roles="ref"),
                                      TAG | dict(extras="reference"), END],
                     "engine/lib.rs": [second, END],
                     "découverte.yy": [third, third | dict(signature="(autre)"), END]})
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.build(provider=simulated(wire))
            self.assertEqual(wire.sent.pop("découverte.yy"), body)
            self.assertEqual(wire.sent, {k: v.encode() for k, v in FILES.items()
                                         if isinstance(v, str) and not k.endswith(".py")})
            result = self.reader.freeze().query("find", **QUERY)["results"]
            self.assertEqual(result["total"], 2)
            self.assertTrue(all(d["provider"] == "ctags" for d in result["matches"]))
            self.assertEqual(self.reader.query("find", symbol="Taux")["results"]["total"], 2)
            empty = Wire({})
            self.build(op="update", provider=simulated(empty))
            self.assertFalse(empty.sent)
        raw = self.index.read_bytes()
        for marker in (b"SAMPLE_LITERAL_731", b"MASKED_DATA_182", b"signature", b"pattern", b"autre"):
            self.assertNotIn(marker, raw)

    def test_t112_bad_tags_incomplete_and_excessive_streams_never_publish(self):
        bad = [[TAG | {k: v}, END] for k, v in (
            ("path", "api/order.go"), ("name", "Quote"), ("line", True), ("line", 1),
            ("line", 999), ("line", None), ("roles", None), ("kind", "reference"),
            ("language", "X/../../"), ("kind", ""), ("extras", []))]
        bad.extend([[TAG], [TAG, dict(_type="error", msg="SENTINELLE"), END],
                    [END | dict(command="other")], [b"{}", END], [b"\xff\n"],
                    [b'{"x":0,"x":1}\n'], [b"[" * 9 + b"]" * 9 + b"\n"],
                    [b"x" * (ctags_process.MAX_LINE + 1)], [TAG] * 4097 + [END]])
        for rows in bad:
            with self.subTest(case=repr(rows[0])[:64]):
                answer = self.write(provider=simulated(Wire({"api/rates.go": rows})))
                self.assertIn(answer["reason"], ("provider_invalid", "provider_limit"))
                self.assertNotIn("SENTINELLE", str(answer))
                self.assertFalse(self.index.exists())
        for program in (PROGRAM, PROGRAM | dict(name="Other"), PROGRAM | dict(version=True)):
            with self.assertRaisesRegex(MapError, "provider_incompatible"):
                ctags.CtagsProvider(Wire({}, program), lambda: None)

    def test_t112_t113_denied_untrusted_and_missing_program(self):
        binary = self.base / "ctags.exe"
        host = replace(self.access, ctags_bin=binary)
        local = self.root / "ctags.exe"
        local.write_bytes(b"not an executable")
        with patch("subprocess.Popen", side_effect=AssertionError):
            self.assertEqual(self.write(access=host, ctags_bin=binary)["reason"], "provider_unavailable")
            for path in (local, Path("ctags"), self.root / ".." / "ctags.exe"):
                answer = self.write(access=replace(host, ctags_bin=path), ctags_bin=path)
                self.assertEqual(answer["reason"], "unsafe_path")
            for access in (self.access, replace(host, mode="mentor"),
                           replace(host, denied=frozenset({"provider"})),
                           replace(host, denied=frozenset({"build"}))):
                self.assertEqual(self.write(access=access, ctags_bin=binary)["code"], 2)
            builder = LocalBuilder(host, extractors="generic", ctags_bin=binary)
            self.assertEqual(builder.write("build")["reason"], "confirmation_required")
            builder.effects = ("read", "write_index")
            self.assertEqual(builder.write("build", write_index=True)["reason"], "effects_unknown")
            self.assertEqual(LocalBuilder(host, ctags_bin=binary).write("build", write_index=True)
                             ["reason"], "invalid_request")
            self.assertFalse(self.index.exists())

    def test_t113_cancel_before_send_or_during_reply_and_no_partial_update(self):
        wire = Wire({})
        def denied():
            raise MapError("permission_denied", 2)
        self.assertEqual(self.write(provider=simulated(wire, denied))["code"], 2)
        self.assertFalse(wire.sent)
        self.build(provider=simulated(Wire({"api/rates.go": [TAG, END]})))
        previous = self.index.read_bytes()
        (self.root / "api/rates.go").write_bytes(b"package api\nfunc QuoteRate() {}\n")
        wire = Wire({"api/rates.go": [TAG, END]})
        access = replace(self.access, permit=lambda _, op: op != "provider" or not wire.sent)
        answer = self.write("update", access=access, provider=simulated(wire))
        self.assertEqual(answer["reason"], "permission_denied")
        self.assertEqual(self.index.read_bytes(), previous)
        bad = self.write("update", provider=simulated(Wire({"api/rates.go": [TAG]})))
        self.assertEqual(bad["reason"], "provider_invalid")
        self.assertEqual(self.index.read_bytes(), previous)

    def test_t112_probes_precede_single_interactive_session(self):
        launches = []
        fields = [f"- {key} yes NONE {'-i-' if key == 'line' else 's--'} no\n".encode()
                  for key in ctags._FIELDS]
        class FakeProcess(Wire):
            def __init__(self, argv, cwd, deadline):
                super().__init__({"api/rates.go": [TAG, END]}, PROGRAM | dict(version="6.1.0"))
                launches.append((argv, cwd))
                if argv[-1] == "--list-fields=NONE":
                    self.out = fields.copy()
                elif argv[-1] == "--list-extras=NONE":
                    self.out = [b"r reference no NONE\n"]

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                pass

        binary = self.base / "ctags.exe"
        binary.write_bytes(b"simulated")
        binary.chmod(0o700)
        access = replace(self.access, ctags_bin=binary)
        with (patch.object(ctags, "Process", FakeProcess),
              patch.object(ctags, "_windows_input", return_value=("6.1.0", False))):
            self.build(access=access, ctags_bin=binary)
            self.assertEqual(len(launches), 3)
            for argv, cwd in launches:
                self.assertEqual(argv[:2], [str(binary), "--options=NONE"])
                self.assertFalse(Path(cwd).is_relative_to(self.root))
                self.assertNotIn("--language-force", " ".join(argv))
                self.assertIn("--extras=-rpq", argv)
            self.assertEqual(launches[-1][0][-1], "--_interactive")
            fields.clear()
            answer = self.write("update", access=access, ctags_bin=binary)
            self.assertEqual(answer["reason"], "provider_incompatible")
        self.assertNotIn(str(binary).encode(), self.index.read_bytes())

    def process(self, code, timeout=5):
        # Programme synthétique de transport, extérieur à l'atelier. Aucun
        # contenu de fichier du projet n'est interprété.
        # Le relais de certains venv Windows lancerait un deuxième processus,
        # interdit par le Job Ctags. Garder la limite de production intacte.
        exe = getattr(sys, "_base_executable", sys.executable) if os.name == "nt" else sys.executable
        return ctags_process.Process([exe, "-I", "-B", "-c", code],
                                     str(self.base), monotonic() + timeout)

    def test_t112_real_pipes_partial_frames_and_backpressure(self):
        code = """
import sys, json
i, o = sys.stdin.buffer, sys.stdout.buffer
o.write(b'{"_type":"pro')
o.flush()
o.write(b'gram","name":"Universal Ctags","version":"SIMULATED"}\\n')
o.flush()
header = json.loads(i.readline())
assert len(i.read(header["size"])) == header["size"]
sys.stderr.buffer.write(b'SENTINELLE' * 20000)
print('{"_type":"tag","path":"a.zz","line":1,"name":"X","language":"Y","kind":"f","roles":"def"}')
print('{"_type":"completed","command":"generate-tags"}', flush=True)
assert not i.read()
"""
        with self.process(code) as transport:
            facts = simulated(transport)("a.zz", b"X " * 200000)
            self.assertEqual(facts, [Declaration(1, "X", "f", "Y")])
        self.assertEqual(transport.child.returncode, 0)

    def test_t112_timeout_extra_output_and_reaping(self):
        for code, reason in (("import time; time.sleep(20)", "provider_timeout"),
                             ("print('x' * 70000)", "provider_limit"),
                             ("print('extra')", "provider_invalid"),
                             ("raise SystemExit(1)", "provider_failed")):
            with self.assertRaisesRegex(MapError, reason):
                with self.process(code, .5 if "sleep" in code else 5) as transport:
                    if "sleep" in code:
                        transport.send(b"x" * 500000)
                        transport.read()
            self.assertIsNotNone(transport.child.poll())


@unittest.skipUnless(os.environ.get("ORKYNA_F17_CTAGS"), "Binaire de confiance F17 non fourni")
class UniversalCtags(GenericCase):
    def test_t120_real_provider_with_crlf_and_incremental_update(self):
        binary = Path(os.environ["ORKYNA_F17_CTAGS"])
        access = replace(self.access, ctags_bin=binary)
        options = dict(access=access, ctags_bin=binary)
        source = self.root / "engine" / "démo.rs"
        source.write_bytes("// 🧭\r\npub fn Extra() {}\r\n".encode())
        self.build(**options)
        initial = self.index.read_bytes()
        same = self.build(op="update", **options)
        self.assertEqual(same["metrics"]["provider_calls"], 0)
        self.assertFalse(same["results"]["published"])
        self.assertEqual(self.index.read_bytes(), initial)
        with patch("subprocess.Popen", side_effect=AssertionError):
            frozen = self.reader.freeze()
            hits = frozen.query("find", **QUERY)["results"]
            self.assertEqual(hits["candidate_total"], 8)
            self.assertEqual([(d["provider"], d["language"], d["path"], d["line"])
                              for d in hits["matches"]],
                             [("ctags", "Go", "api/rates.go", 2), ("ctags", "Rust", "engine/lib.rs", 1)])
            self.assertEqual(frozen.query("impact", symbol="QuoteRate")["reason"], "ambiguous")
            for hit in hits["matches"]:
                impact = frozen.query("impact", symbol=hit["id"])["results"]
                self.assertIs(impact["relations_known"], False)
                self.assertIsNone(impact["total"])
                self.assertEqual(impact["callers"], [])
            result = frozen.query("find", symbol="Extra")["results"]
            self.assertEqual(result["matches"][0]["line"], 2)
        source.write_bytes(source.read_bytes().replace(b"Extra", b"Other"))
        changed = self.build(op="update", **options)
        self.assertEqual(changed["metrics"]["provider_calls"], 1)
        self.assertEqual(self.reader.query("find", symbol="Extra")["results"]["total"], 0)
        self.assertEqual(self.reader.query("find", symbol="Other")["results"]["total"], 1)
