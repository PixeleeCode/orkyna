"""Confinement AppContainer des ateliers J16, sans profil Windows persistant."""

import ctypes as c
import argparse
from contextlib import ExitStack
from ctypes import wintypes as w
from datetime import datetime, UTC
import hashlib
import json
import msvcrt
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import tempfile
import threading


K = c.WinDLL("kernel32", use_last_error=True)
A = c.WinDLL("advapi32", use_last_error=True)
U = c.WinDLL("userenv", use_last_error=True)
P, D, S, H, Z = c.c_void_p, w.DWORD, w.LPCWSTR, w.HANDLE, c.c_size_t


def api(lib, name, result, *args):
    function = getattr(lib, name)
    function.argtypes, function.restype = args, result
    return function


def check(value):
    if not value:
        raise c.WinError(c.get_last_error())
    return value


class Startup(c.Structure):
    _fields_ = [("cb", D), ("reserved", P), ("desktop", P), ("title", P),
                ("dimensions", D * 8), ("show", w.WORD), ("reserved2", w.WORD),
                ("extra", P), ("handles", H * 3), ("attributes", P)]


class Process(c.Structure):
    _fields_ = [("process", H), ("thread", H), ("pid", D), ("tid", D)]


class Capabilities(c.Structure):
    _fields_ = [("sid", P), ("capabilities", P), ("count", D), ("reserved", D)]


class SidEntry(c.Structure):
    _fields_ = [("sid", P), ("flags", D)]


class TokenCaps(c.Structure):
    _fields_ = [("count", D), ("first", SidEntry)]


class Limits(c.Structure):
    _fields_ = [("times", c.c_int64 * 2), ("flags", D), ("minimum", Z), ("maximum", Z),
                ("active", D), ("affinity", Z), ("priority", D), ("scheduling", D),
                ("io", c.c_uint64 * 6), ("memory", Z * 4)]


close = api(K, "CloseHandle", w.BOOL, H)
profile = api(U, "CreateAppContainerProfile", c.c_long, S, S, S, P, D, P)
init = api(K, "InitializeProcThreadAttributeList", w.BOOL, P, D, D, P)
update = api(K, "UpdateProcThreadAttribute", w.BOOL, P, D, Z, P, Z, P, P)
create = api(K, "CreateProcessW", w.BOOL, S, w.LPWSTR, P, P, w.BOOL, D, P, S, P, P)
info = api(A, "GetTokenInformation", w.BOOL, H, D, P, D, P)


def token_check(process, sid, network):
    token = H()
    check(api(A, "OpenProcessToken", w.BOOL, H, D, P)(process, 8, c.byref(token)))
    try:
        def get(kind):
            buf = c.create_string_buffer(4096)
            check(info(token, kind, buf, len(buf), c.byref(D())))
            return buf
        identity = get(31)
        caps = TokenCaps.from_buffer(get(30))
        equal = api(A, "EqualSid", w.BOOL, P, P)
        if (D.from_buffer(get(29)).value != 1 or caps.count != int(bool(network))
                or (network and not equal(caps.first.sid, network))
                or not equal(P.from_buffer(identity), sid)):
            raise PermissionError("unexpected_token")
    finally:
        close(token)


class Container:
    def __init__(self, case):
        self.sid = P()
        self.profile = "Orkyna." + case + "." + secrets.token_hex(12)
        result = profile(self.profile, self.profile, "Orkyna J16", None, 0, c.byref(self.sid))
        if result:
            raise OSError("sid_unavailable", result)
        text = w.LPWSTR()
        check(api(A, "ConvertSidToStringSidW", w.BOOL, P, P)(self.sid, c.byref(text)))
        self.name = text.value
        api(K, "LocalFree", P, P)(text)

    def grant(self, folder, write=False):
        # Uniquement sur les copies neuves créées par le lanceur.
        cmd = [str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe"), str(folder)]
        acl = "*" + self.name + ":(OI)(CI)" + ("M" if write else "RX")
        subprocess.run(cmd + ["/grant:r", acl], check=True, stdout=subprocess.DEVNULL)
        if write:
            subprocess.run(cmd + ["/setintegritylevel", "(OI)(CI)L"], check=True, stdout=subprocess.DEVNULL)

    def run(self, args, cwd, home, timeout=30, extra=None, *, suspended=False, internet=False, streams=None,
            login_console=False):
        if login_console and (streams or not internet or list(args[1:]) != ["login", "--device-auth"]):
            raise ValueError("invalid_login_console")
        system = os.environ["SystemRoot"]
        env = dict(SystemRoot=system, WINDIR=system, PATH=system + r"\System32",
                   USERPROFILE=str(home), HOME=str(home), CODEX_HOME=str(home),
                   TEMP=str(home), TMP=str(home), APPDATA=str(home), LOCALAPPDATA=str(home))
        env.update(extra or {})
        block = c.create_unicode_buffer("\0".join(k + "=" + v for k, v in sorted(env.items())) + "\0")
        size = Z()
        count = 2 if streams else 1
        init(None, count, 0, c.byref(size))
        attrs = c.create_string_buffer(size.value)
        check(init(attrs, count, 0, c.byref(size)))
        proc = Process()
        job = check(api(K, "CreateJobObjectW", H, P, S)(None, None))
        network = P()
        try:
            limits = Limits()
            limits.flags = 0x2000 | 0x8  # KILL_ON_JOB_CLOSE, ACTIVE_PROCESS
            limits.active = 64
            check(api(K, "SetInformationJobObject", w.BOOL, H, D, P, D)(
                job, 9, c.byref(limits), c.sizeof(limits)))
            caps = Capabilities(self.sid, None, 0, 0)
            if internet:
                check(api(A, "ConvertStringSidToSidW", w.BOOL, S, P)("S-1-15-3-1", c.byref(network)))
                entry = SidEntry(network, 4)
                caps = Capabilities(self.sid, c.addressof(entry), 1, 0)
            check(update(attrs, 0, 0x20009, c.byref(caps), c.sizeof(caps), None, None))
            start = Startup()
            start.cb, start.attributes = c.sizeof(start), c.addressof(attrs)
            if streams:
                handles = (H * 3)(*(msvcrt.get_osfhandle(f.fileno()) for f in streams))
                start.handles = handles
                start.dimensions[7] = 0x100
                check(update(attrs, 0, 0x20002, handles, c.sizeof(handles), None, None))
            command = c.create_unicode_buffer(subprocess.list2cmdline(args))
            error_mode = api(K, "SetErrorMode", D, D)
            original = error_mode(0x8003)
            try:
                for stream in streams or ():
                    os.set_inheritable(stream.fileno(), True)
                flags = 0x00080404 | (0x10 if login_console else 0x08000000)
                check(create(str(args[0]), command, None, None, bool(streams), flags, block, str(cwd),
                             c.byref(start), c.byref(proc)))
            finally:
                for stream in streams or ():
                    os.set_inheritable(stream.fileno(), False)
                error_mode(original)
            check(api(K, "AssignProcessToJobObject", w.BOOL, H, H)(job, proc.process))
            token_check(proc.process, self.sid, network)
            if suspended:
                # Aucun code de l'image n'est exécuté, même en cas d'échec.
                return 0
            if api(K, "ResumeThread", D, H)(proc.thread) == 0xffffffff:
                raise c.WinError(c.get_last_error())
            if api(K, "WaitForSingleObject", D, H, D)(proc.process, timeout * 1000):
                raise TimeoutError("process_timeout")
            status = D()
            check(api(K, "GetExitCodeProcess", w.BOOL, H, P)(proc.process, c.byref(status)))
            return status.value
        finally:
            if proc.process:
                api(K, "TerminateProcess", w.BOOL, H, D)(proc.process, 1)
                api(K, "WaitForSingleObject", D, H, D)(proc.process, 5000)
                close(proc.thread)
                close(proc.process)
            close(job)
            api(K, "DeleteProcThreadAttributeList", None, P)(attrs)
            if network:
                api(K, "LocalFree", P, P)(network)

    def release(self):
        api(A, "FreeSid", P, P)(self.sid)
        result = api(U, "DeleteAppContainerProfile", c.c_long, S)(self.profile)
        if result:
            raise OSError("profile_cleanup_failed", result)


class Broker:
    """Deux fichiers neufs, ouverts avant le client et jamais rouverts par l'hôte."""

    def __init__(self, home, root, probe):
        self.root, self.probe = root, probe
        self.request = (home / "requests.bin").open("x+b", buffering=0)
        self.response = (home / "responses.bin").open("x+b", buffering=0)
        self.stopping = threading.Event()
        self.finished = False
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def serve(self):
        mode = "--probe" if self.probe else "--serve"
        exe = Path(os.environ["SystemRoot"]) / "System32/wsl.exe"
        args = [exe, "-d", "Ubuntu", "--cd", self.root, "--exec", "/usr/bin/env", "-i",
                "PATH=/usr/bin:/usr/sbin", "/bin/bash", "./isolate.sh", self.root.name, mode]
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW) as child:
            try:
                for index in range(16):
                    pos = index * 65536
                    while not self.stopping.wait(0.02):
                        self.request.seek(pos)
                        head = self.request.read(9)
                        if len(head) == 9 and head[-1:] == b"\n":
                            break
                    else:
                        break
                    if not head[:8].isdigit() or not 1 <= int(head) <= 32767:
                        break
                    raw = self.request.read(int(head))
                    if len(raw) != int(head) or b"\n" in raw or b"\r" in raw:
                        break
                    child.stdin.write(raw + b"\n")
                    child.stdin.flush()
                    response = child.stdout.readline(65527)
                    if not response.endswith(b"\n"):
                        break
                    self.response.seek(pos + 9)
                    self.response.write(response)
                    self.response.seek(pos)
                    self.response.write(f"{len(response):08d}\n".encode())
                    if b'"error":' in response:
                        break
            finally:
                child.stdin.close()
                try:
                    self.finished = child.wait(timeout=10) == 0
                except subprocess.TimeoutExpired:
                    child.kill()

    def stop(self):
        self.stopping.set()
        self.thread.join(timeout=15)
        self.request.close()
        self.response.close()


class CodexRelay:
    """Le binaire et les arguments sont choisis par l'hôte, jamais par le canal."""

    def __init__(self, root, home, live):
        self.home, self.live = home, live
        self.box = Container("Codex")
        self.directory = root
        self.started = False
        self.stopping = threading.Event()
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.success = False

    def start(self):
        self.box.grant(self.directory)
        self.box.grant(self.directory / "home", True)
        if self.live:
            # Console Windows dédiée. Le code à usage unique ne passe jamais par le relais.
            status = self.box.run([self.directory / "codex.exe", "login", "--device-auth"],
                                  self.directory / "workspace", self.directory / "home",
                                  300, internet=True, login_console=True)
            if status:
                raise SystemExit("Connexion ChatGPT interrompue")
        self.incoming = (self.home / "codex.in").open("x+b", buffering=0)
        self.outgoing = (self.home / "codex.out").open("x+b", buffering=0)
        self.thread.start()

    def serve(self):
        exe = self.directory / "codex.exe"
        work = self.directory / "workspace"
        home = self.directory / "home"
        try:
            while not self.stopping.wait(0.025):
                self.incoming.seek(0)
                if self.incoming.read(6) == b"START\n":
                    break
            else:
                return
            self.started = True
            read, write = os.pipe()
            with os.fdopen(read, "rb") as stdin, os.fdopen(write, "wb", buffering=0) as writer, \
                    open(os.devnull, "wb") as errors:
                streams = stdin, self.outgoing, errors
                if self.box.run([exe, "--version"], work, home, 10, streams=streams):
                    return
                self.outgoing.seek(0)
                if self.outgoing.read(128).strip() != b"codex-cli 0.180.0":
                    return
                if not self.live:
                    self.success = True
                    return
                args = [exe, "--enable", "multi_agent_v2", "--enable", "multi_agent_v2_dynamic_tools",
                        "--disable", "shell_tool", "--disable", "shell_snapshot", "--disable",
                        "view_image", "app-server", "--listen", "stdio://"]
                def forward():
                    offset = 6
                    try:
                        while not self.stopping.wait(0.02) and offset < 1048576:
                            self.incoming.seek(offset)
                            chunk = self.incoming.read(4096)
                            if chunk:
                                payload, stop, _ = chunk.partition(b"\0")
                                if payload:
                                    offset += writer.write(payload)
                                if stop:
                                    return
                    finally:
                        writer.close()
                pump = threading.Thread(target=forward, daemon=True)
                pump.start()
                self.success = self.box.run(args, work, home, 125, internet=True, streams=streams) == 0
                self.stopping.set()
                pump.join(timeout=2)
        except OSError:
            self.success = False

    def stop(self):
        self.stopping.set()
        if self.thread.ident:
            self.thread.join(timeout=140)
        for key in ("incoming", "outgoing"):
            handle = getattr(self, key, None)
            if handle:
                handle.close()
        self.box.release()


PROBE = r"""
let step=10;
process.on('uncaughtException',e=>process.exit(({EACCES:51,EPERM:52,ENOENT:53,EINVAL:54,ECONNRESET:55})[e.code]||step));
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.dirname(process.cwd());
step=11;
const runtime = require(path.join(root,'extension','transport.cjs'));
const name = process.env.ORKYNA_CASE;
step=12;
assert.ok(runtime.verify(root));
step=13;
for (const file of [process.env.ORKYNA_PRIVATE,process.env.ORKYNA_OTHER]) {
    assert.throws(()=>fs.readFileSync(file),e=>['EPERM','EACCES'].includes(e.code));
    step++;
}
assert.throws(()=>fs.writeFileSync('blocked.txt','blocked'),e=>['EPERM','EACCES'].includes(e.code));
fs.writeFileSync(path.join(process.env.HOME,'witness'),'ok');
step=16;
const bridge=runtime.engine(root,name,true,{onCancellationRequested(){}});
step=17;
(async()=>{
    if(name==='T104'){
        step=18;
        await runtime.codexRelay({home:process.env.HOME,active:()=>true},true);
    }
    const send = bridge.request;
    const instructions = await send({op:'start',case:name,version:name==='T104'?'0.180.0':'1.151.1'});
    assert.equal(Object.keys(instructions).length,2);
    if(name==='T104') await send({op:'parent',parent:'p'});
    for(const [role,alias] of [['orkyna-review','source'],['orkyna-test','policy']]){
        const event={role,call:'call',child:role,turn:'t',parent:'p'};
        const data=await send({...event,op:'read',args:{alias}});
        assert.ok(data.startsWith(alias==='source'?'def shipping':'{"free_from"'));
        await send({...event,op:'finish',success:true,
            answer:{inputs:[49,50,51],values:alias==='source'?[5,5,0]:[5,0,0],executed:false}});
    }
    const report=await send({op:'report'});
    assert.ok(report.origin==='simulation' && report.verdict==='INCOMPLETE' &&
        report.launches===2 && report.summary===null && !report.runtime_verified);
})().catch(()=>{process.exitCode=41}).finally(bridge.close);
"""


def checked_tree(root):
    from prepare import workshops, prepare
    expected = workshops(prepare())
    for name, data in expected.items():
        path = root / name
        if path.resolve(strict=True) != path or path.stat().st_nlink != 1 or path.read_bytes() != data:
            raise ValueError("workshop_modified")
    for case in ("T104", "T105"):
        folder = root / case
        for path in folder.rglob("*"):
            if path.resolve() != path or (path.is_file() and path.relative_to(root).as_posix() not in expected
                                         and path != folder / "engine/permit.json"):
                raise ValueError("unexpected_workshop_entry")


def image(source, target):
    if not source.is_file() or source.resolve() != source:
        raise ValueError("invalid_binary")
    shutil.copyfile(source, target)
    with source.open("rb") as a, target.open("rb") as b:
        if hashlib.file_digest(a, "sha256").digest() != hashlib.file_digest(b, "sha256").digest():
            raise ValueError("copy_mismatch")
    return target


def stage(root, target, box, programs):
    target.mkdir()
    for folder in ("workspace", "extension"):
        shutil.copytree(root / folder, target / folder)
    shutil.copyfile(root / "inventaire.json", target / "inventaire.json")
    for name in ("home", "user-data", "extensions"):
        (target / name).mkdir()
    user = target / "user-data/User"
    user.mkdir()
    (user / "settings.json").write_text(json.dumps({
        "telemetry.telemetryLevel": "off", "extensions.autoUpdate": False,
        "extensions.autoCheckUpdates": False, "update.mode": "none",
        "github.copilot.enable": {"*": False}, "editor.inlineSuggest.enabled": False,
    }), encoding="utf-8")
    ide = programs / "Microsoft VS Code"
    builds = [p for p in ide.iterdir() if (p / "resources/app/product.json").is_file()]
    build, = builds
    version = json.loads((build / "resources/app/product.json").read_text(encoding="utf-8"))["version"]
    if version != "1.151.1":
        raise ValueError("untested_editor")
    if root.name == "T105":
        manifest = json.loads((build / "resources/app/extensions/copilot/package.json").read_text(encoding="utf-8"))
        if (manifest["publisher"], manifest["name"], manifest["version"]) != ("GitHub", "copilot-chat", "0.79.0"):
            raise ValueError("untested_copilot")
    image(ide / "Code.exe", target / "Code.exe")
    if build.resolve() != build or any(p.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                                       for p in build.rglob("*")):
        raise ValueError("linked_runtime")
    shutil.copytree(build, target / build.name, symlinks=True)
    if root.name == "T104":
        binary = (programs / "OpenAI/Codex/bin/codex.exe").resolve(strict=True)
        expected = Path.home() / ".codex/packages/standalone/releases/0.180.0-x86_64-pc-windows-msvc/bin/codex.exe"
        if binary != expected:
            raise ValueError("untested_codex")
        cli = target.parent / "cli"
        cli.mkdir()
        (cli / "home").mkdir()
        (cli / "home/config.toml").write_text(
            'forced_login_method = "chatgpt"\ncli_auth_credentials_store = "file"\n',
            encoding="utf-8")
        shutil.copytree(root / "workspace", cli / "workspace")
        image(binary, cli / "codex.exe")
    box.grant(target)
    for name in ("home", "user-data", "extensions"):
        box.grant(target / name, True)


def run_case(root, stage_dir, box, other, live):
    work, home = stage_dir / "workspace", stage_dir / "home"
    code = stage_dir / "Code.exe"
    args = [code, "--new-window", "--sync", "off", "--user-data-dir", stage_dir / "user-data",
            "--extensions-dir", stage_dir / "extensions", "--extensionDevelopmentPath=" + str(stage_dir / "extension"), work]
    box.run(args, work, home, suspended=True)
    broker = Broker(home, root, not live)
    variables = {"ORKYNA_CASE": root.name}
    relay = None
    if not live:
        variables.update(ORKYNA_PRIVATE=str(root / "engine/inputs.json"), ORKYNA_OTHER=str(other / "inventaire.json"))
        variables["ELECTRON_RUN_AS_NODE"] = "1"
        args = [code, "--preserve-symlinks", "-e", PROBE]
    try:
        if live:
            validate_permit(root)
        if root.name == "T104":
            relay = CodexRelay(stage_dir.parent / "cli", home, live)
            relay.start()
        if live:
            validate_permit(root)
        status = box.run(args, work, home, 900 if live else 30, variables, internet=live and not relay)
    finally:
        broker.stop()
        if relay:
            relay.stop()
    if status or not broker.finished or (relay and not (relay.started and relay.success)) or (not live and not (home / "witness").exists()):
        raise RuntimeError("execution_incomplete", hex(status), broker.finished)
    print(root.name, "AppContainer OK", "broker OK", "probe" if not live else "editor closed")


def validate_permit(root):
    path = root / "engine/permit.json"
    if not path.is_file() or path.resolve() != path or path.stat().st_nlink != 1:
        raise SystemExit("Mandat Windows absent ou indirect")
    grant = json.loads(path.read_bytes())
    limit = grant.get("zero_overage")
    controls = {"T104": ("included_only", "workspace_overage_disabled"),
                "T105": ("additional_usage_disabled", "paid_usage_disabled")}
    if not (isinstance(limit, dict) and type(limit.get("maximum")) is int and limit["maximum"] == 0
            and limit.get("verified") is True and limit.get("control") in controls[root.name]):
        raise SystemExit("Blocage fournisseur du surcoût non confirmé")
    bounds = grant.get("bounds")
    if not (grant.get("approved") is True and grant.get("case") == root.name
            and grant.get("version") == ("0.180.0" if root.name == "T104" else "1.151.1")
            and isinstance(grant.get("model"), str) and grant["model"].strip()
            and isinstance(bounds, list) and len(bounds) == 2
            and all(type(n) is int and n > 0 for n in bounds) and sum(bounds) <= 5
            and datetime.fromisoformat(grant["expires"]) > datetime.now(UTC)):
        raise SystemExit("Mandat absent, incomplet ou expiré")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--run", choices=["T104", "T105"], help="Session réelle avec accès Internet et mandat préalable")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    checked_tree(root)
    if args.run:
        validate_permit(root / args.run)
    programs = Path(os.environ["LOCALAPPDATA"]) / "Programs"
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="orkyna-ac-"))).resolve()
        boxes = {}
        for case in ([args.run] if args.run else ("T104", "T105")):
            box = boxes[case] = Container(case)
            stack.callback(box.release)
            stage(root / case, tmp / case, box, programs)
        for case in boxes:
            other = "T105" if case == "T104" else "T104"
            run_case(root / case, tmp / case, boxes[case], tmp / other, bool(args.run))
            if args.check:
                print(case, "permit_present", (root / case / "engine/permit.json").exists())
    if tmp.exists():
        raise RuntimeError("cleanup_incomplete")
    print("Retrait des copies et profils temporaires vérifié")


if __name__ == "__main__":
    main()
