"""Canal JSON privé entre l'extension et F16, dans la racine isolée Linux."""

import ctypes as c
from datetime import UTC, datetime, timedelta
import errno
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys


def require(condition):
    if not condition:
        raise ValueError("blocked")


def confine():
    os.closerange(3, 65536)
    require(not any(Path(p).exists() for p in ("/proc", "/mnt", "/home", "/T104", "/T105", "/driver")))
    require(set(os.listdir("/")) == {"engine", "lib", "lib64", "usr"})
    require(os.statvfs("/engine").f_flag & os.ST_RDONLY and os.statvfs("/").f_flag & os.ST_RDONLY)
    lib = c.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = c.c_void_p
    ctx = c.c_void_p(lib.seccomp_init(0x7fff0000))
    require(ctx.value)
    for name in ("socket socketpair connect bind listen accept accept4 execve execveat fork vfork "
                 "clone clone3 unshare setns mount umount2 pivot_root chroot ptrace bpf io_uring_setup "
                 "open_by_handle_at keyctl add_key request_key").split():
        number = lib.seccomp_syscall_resolve_name(name.encode())
        require(number >= 0 and lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, number, 0) == 0)
    require(lib.seccomp_load(ctx) == 0)
    lib.seccomp_release(ctx)
    try:
        socket.socket()
    except PermissionError:
        pass
    else:
        raise ValueError("network")
    try:
        Path("/engine/.probe").touch(exist_ok=False)
    except OSError as error:
        require(error.errno == errno.EROFS)
    else:
        raise ValueError("write")


def now():
    return datetime.now(UTC)


def emit(data):
    print(json.dumps(data, ensure_ascii=True), flush=True)


class Channel:
    def __init__(self, case, probe):
        self.case, self.probe = case, probe
        self.client = {"T104": "codex", "T105": "copilot"}[case]
        self.origin = "simulation" if probe else "observed"
        self.data = json.loads(Path("/engine/inputs.json").read_bytes())
        require(self.data["case"] == case)
        self.parent = None
        self.sent, self.bound, self.ended = {}, {}, set()

    def inventory(self):
        # Deux réservations côté hôte. Aucun constat de simultanéité native.
        return Inventory(self.client, self.version, True, True, True, False, self.origin)

    def send(self, parent, route, mission):
        name = "orkyna-" + route.role
        require(name not in self.sent and parent == self.scope.session)
        self.sent[name] = (route, mission.instructions)

    def stop(self, thread):
        raise ValueError("stop_unconfirmed")

    def current(self):
        if not self.probe:
            require(Path("/engine/permit.json").read_bytes() == self.original)
        require(now() < self.expires)
        require(json.loads(Path("/engine/inputs.json").read_bytes()) == self.data)
        return self.session

    def allowed(self, route):
        self.current()
        return any(e.route == route and not e.invalid for e in self.state.pending)

    def start(self, msg):
        require(not self.sent and msg["case"] == self.case)
        self.version = msg["version"]
        require(self.version and (self.case != "T104" or self.version == "0.180.0"))
        if self.probe:
            bounds = [1, 1]
            self.expires = now() + timedelta(minutes=2)
        else:
            self.original = Path("/engine/permit.json").read_bytes()
            permit = json.loads(self.original)
            require(permit["case"] == self.case and permit["model"] == msg["model"]
                    and permit["version"] == self.version and permit["approved"] is True)
            self.expires = datetime.fromisoformat(permit["expires"])
            bounds = permit["bounds"]
            require(len(bounds) == 2 and all(type(v) is int and v > 0 for v in bounds) and sum(bounds) <= 5)
        self.scope = Scope("shipping", Position("atelier", "memory", self.case, "fixed"),
                           self.client, "s" + os.urandom(12).hex())
        op = "workspace.read"
        targets = {"source": "shipping.py", "policy": "policy.json"}
        copies = {entry: self.data["copies"][alias] for alias, entry in targets.items()}
        facts = tuple(Fact(k, sha256(v.encode()).hexdigest()) for k, v in copies.items())
        mandates, offers = [], []
        for role, entry, bound in zip(("review", "test"), copies, bounds, strict=True):
            mandates.append(Mandate(role, self.scope, (entry,), (op,), ("read",), self.expires))
            offers.append(Offer("orkyna-" + role, role, op, ("read",),
                                "simulation" if self.probe else "session", limits=(entry,), cost_bound=bound))
        ctx = Context(self.scope, (Rule(op, ("review", "test"), ("read",)),), tuple(mandates), budget=5)
        caps = Capabilities(self.client, self.scope.session, tuple(offers), delegate=True)
        self.session = Session(ctx, caps, facts, parallel=2, max_launches=2, origin=self.origin)
        plan = load_workflow(Path("/engine/workflow.toml"), Path("/engine/profiles.toml"))
        self.state = GroupState(plan, self.scope, targets)
        self.port = ClientPort(self, self.scope.session, targets, engine=self.client, tested_version=self.version)
        self.reader = WorkshopReader(self.port, copies, self.allowed)
        self.driver = Orchestrator(self.state, self.port, self.current, now)
        self.driver.advance()
        require(set(self.sent) == {"orkyna-review", "orkyna-test"})
        return {name: text for name, (_, text) in self.sent.items()}

    def handle(self, msg):
        op = msg["op"]
        if op == "start":
            return self.start(msg)
        self.current()
        if op == "parent":
            require(self.client == "codex" and not self.parent and msg["parent"])
            self.parent = msg["parent"]
            return True
        if op == "report":
            require(len(self.ended) == 2)
            return self.driver.report()
        name = msg["role"]
        route, _ = self.sent[name]
        require(name not in self.ended and self.allowed(route))
        if op == "read":
            require(name not in self.bound)
            link = Link(self.scope.session, route.run, route.attempt, route.thread,
                        self.scope.session if self.client == "codex" else None, route.actor, route.role)
            if self.client == "codex":
                require(self.parent and msg["parent"] == self.parent and msg["child"] != self.parent)
                self.reader.bind(link, msg["child"], msg["turn"])
                text = self.reader.read(msg["child"], msg["turn"], msg["call"], msg["args"])
            else:
                # Lecteur de l'extension, sans filiation Copilot attestée.
                alias, = route.targets
                require(msg["args"] == {"alias": alias} and msg["call"])
                text = self.reader.copies[self.port.targets[alias]]
            self.bound[name] = (link, msg.get("child"), msg.get("turn"), msg["call"])
            return text
        require(op == "finish")
        link, child, turn, call = self.bound[name]
        evidence = dict(coverage="partial", writes=None, cost=None)
        if self.client == "codex":
            require((child, turn, call) == (msg["child"], msg["turn"], msg["call"]) and msg["success"] is True)
            self.reader.completed(child, turn, call, True)
            receipt = self.reader.finish(child, turn, msg["answer"], **evidence)
        else:
            require(msg["call"] == call)
            receipt = self.port.finish(link, msg["answer"], **evidence)
        self.driver.receive(receipt)
        self.ended.add(name)
        return True


if __name__ == "__main__":
    try:
        confine()
        sys.path[:0] = ["/engine", "/engine/orkyna.zip"]
        from clients import ClientPort, Inventory, Link, WorkshopReader
        from orkyna.history import Position
        from orkyna.workflow import (Capabilities, Context, Fact, GroupState, Mandate, Offer,
                                     Orchestrator, Rule, Scope, Session, load_workflow)
        channel = Channel(sys.argv[1], sys.argv[2] == "--probe")
        while line := sys.stdin.buffer.readline(32769):
            require(len(line) <= 32768 and line.endswith(b"\n"))
            emit({"ok": channel.handle(json.loads(line))})
    except Exception:
        emit({"error": "blocked"})
        sys.exit(2)
