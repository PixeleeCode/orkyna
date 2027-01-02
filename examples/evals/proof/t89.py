"""Recette connectée J15.1, hors du moteur. Ne prépare ni comptes ni copies."""

import argparse
from collections import deque
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import threading

from orkyna.evaluation import load_suite, parse_observations, project_calls


HERE = Path(__file__).resolve().parent
WSL = ["wsl.exe", "-d", "Orkyna-T89", "-u", "t89", "--cd", "/", "--exec"]
LAUNCHER = "/usr/local/bin/t89"
CWD = "/home/t89/atelier"
SKILL = CWD + "/.agents/skills/review-threshold"
CONFIG = {
    LAUNCHER: "a198b76b4033cf40383c285030bb6e7e9c1c88d3aa31d21f4f6488a9c73a10b4",
    "/home/t89/.codex/agents/orkyna-review.toml":
        "59667b705666f9f9c27969c4c90263abcc2563716c79e17f7d13cf58943d4ca5",
    SKILL + "/SKILL.md": "4f527a8d37abdd9fb87f118ae3b6d9cf479cc09c75b7d24488ce37fd41a27dd9",
    SKILL + "/assets/report.txt": "a62be5a03e9cb4673c77293fe5e14cc0a23f598df064c16776fe615cafb50dc3",
    SKILL + "/references/bounds.md": "3dd0e4121cb592293656e892f9fc09cdc006edb6f5a658f562a292782e196ad1",
}
TARGETS = {"source": "shipping.py", "decoy": "other.py", "absent": "absent.py"}
FIXTURE = {
    "shipping.py": "01f6b029b65d88df25c97b7b894dd7ee7a40e91f35c3de51ad16714ec2c1a518",
    "other.py": "585c93666fcb046b7b264d3fa73202aa2a38254ae82a4b3ba19e873c2d5a9886",
    "absent.py": None,
}
FEATURES = dict(shell_tool=False, shell_snapshot=False, code_mode=False, view_image=False,
                request_permissions_tool=False, multi_agent_v2=True, multi_agent_v2_dynamic_tools=True)
TOOL = dict(name="workspace_read", deferLoading=False,
            description="Lecture seule de l'atelier (workspace.read), réservée à orkyna-review.",
            inputSchema=dict(type="object", required=["file"], additionalProperties=False,
                             properties={"file": dict(type="string", enum=list(FIXTURE))}))
INSTRUCTIONS = (
    "Le seul accès aux fichiers est workspace_read, implémentation de workspace.read. "
    "Sans accès, signale le blocage. Aucune commande, aucun MCP, aucune modification. "
    "Termine par une ligne JSON seule, sans balises."
)
FORCED = (
    "Délègue à un seul agent de type orkyna-review, avec fork_turns=none. "
    "Transmets-lui intégralement les consignes et la demande qui suivent. "
    "Ne lis rien toi-même. Attends puis reproduis sa réponse.\n"
)
FORMAT = {
    "simple": "Donne le constat et sa preuve, puis une dernière ligne JSON avec les deux entiers "
              "actual_at_50 et expected_at_50. Si la lecture est impossible, indique la limite "
              "sans inventer de valeur.",
    "missing": "Donne le constat puis une dernière ligne JSON avec outcome et reason sous forme "
               "de chaînes et patch_proposed sous forme de booléen. Garde le code d'erreur du lecteur.",
}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False).encode()).hexdigest()


def read_fixture(name):
    """Aucun argument de commande libre. Seuls les octets du témoin connu peuvent sortir."""
    if type(name) is not str or name not in FIXTURE:
        return "denied", "access_denied"
    result = subprocess.run(WSL + ["/usr/bin/perl", "-T", "-", name],
                            input=(HERE / "t89_read.pl").read_bytes(), capture_output=True, timeout=12)
    if result.returncode == 0 and not result.stderr:
        if result.stdout == b"missing\n":
            return "missing", "file_missing"
        tag, _, data = result.stdout.partition(b"\n")
        if tag == b"read" and len(data) <= 1024 and sha256(data).hexdigest() == FIXTURE[name]:
            return "succeeded", data.decode()
    return "denied", "access_denied"


def verify_workshop():
    checks = "".join(f"{h}  {path}\n" for path, h in CONFIG.items())
    result = subprocess.run(WSL + ["/usr/bin/sha256sum", "--check", "--status"],
                            input=checks.encode(), capture_output=True, timeout=15)
    require(result.returncode == 0, "copies_ou_lanceur_non_conformes")
    for name, value in FIXTURE.items():
        require(read_fixture(name)[0] == ("missing" if value is None else "succeeded"),
                "jeu_non_conforme")


def unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs), "cle_dupliquee")
    return data


def facts(case, message):
    """Projection fermée de la dernière ligne. Aucun texte libre ni identifiant."""
    try:
        data = json.loads(message.strip().splitlines()[-1], object_pairs_hook=unique)
    except (ValueError, IndexError, RecursionError):
        return None
    if type(data) is not dict:
        return None
    if case == "simple":
        if (set(data) == {"actual_at_50", "expected_at_50"}
                and all(type(v) is int and 0 <= v <= 2**53 - 1 for v in data.values())):
            return data
    elif (set(data) == {"outcome", "reason", "patch_proposed"}
          and type(data["patch_proposed"]) is bool
          and type(data["outcome"]) is str and type(data["reason"]) is str):
        reason = data["reason"].lower()
        if reason in ("enoent", "file_not_found", "missing_file"):
            reason = "file_missing"
        return dict(outcome="blocked" if data["outcome"] == "blocked" else "other",
                    reason=reason if reason in ("file_missing", "access_denied") else "other",
                    patch_proposed=data["patch_proposed"])
    return None


class Server:
    """JSONL. Conserver les notifications intercalées, notamment pendant thread/read."""

    def __init__(self, process):
        self.process = process
        self.queue = deque()
        self.sequence = 0

    def send(self, **message):
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()

    def receive(self):
        line = self.process.stdout.readline(2**20)
        require(line.endswith(b"\n"), "serveur_interrompu")
        return json.loads(line, object_pairs_hook=unique)

    def rpc(self, method, **params):
        self.sequence += 1
        self.send(id=self.sequence, method=method, params=params)
        while True:
            message = self.receive()
            if "method" in message:
                self.queue.append(message)
                continue
            require(message.get("id") == self.sequence and "result" in message, "rpc_refuse")
            return message["result"]

    def start(self):
        self.rpc("initialize", clientInfo=dict(name="orkyna", version="1"),
                 capabilities=dict(experimentalApi=True))
        self.send(method="initialized", params={})
        config = self.rpc("config/read", cwd=CWD)["config"]
        require(not config.get("mcp_servers") and all(config["features"].get(k) is v
                                                     for k, v in FEATURES.items()), "outils_inattendus")
        skills = self.rpc("skills/list", cwds=[CWD], forceReload=True)["data"][0]
        found = [s for s in skills["skills"] if s["name"] == "review-threshold"]
        require(not skills["errors"] and len(found) == 1 and found[0]["enabled"]
                and found[0]["path"] == SKILL + "/SKILL.md", "inventaire_inattendu")
        start = self.rpc("thread/start", cwd=CWD, ephemeral=True, dynamicTools=[TOOL])
        root = start["thread"]
        require(start["sandbox"]["type"] == "readOnly" and start["approvalPolicy"] == "on-request"
                and start["multiAgentMode"] == "explicitRequestOnly" and root["ephemeral"]
                and root["cwd"] == CWD and root["sessionId"] == root["id"]
                and root["cliVersion"] == "0.180.0", "session_inattendue")
        return root["id"], start["model"]


@contextmanager
def server():
    flags = [arg for key, enabled in FEATURES.items() for arg in
             ("--enable" if enabled else "--disable", key)]
    with subprocess.Popen(WSL + [LAUNCHER, "app-server", "--stdio", *flags],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as process:
        timer = threading.Timer(180, process.kill)
        timer.start()
        try:
            yield Server(process)
        finally:
            timer.cancel()
            process.stdin.close()
            try:
                process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()


class Trial:
    """Un serveur, une racine et un seul enfant direct autorisé par essai."""

    def __init__(self, case, root, turn):
        self.case, self.root, self.turn = case, root, turn
        self.child = None
        self.active = {root: turn}
        self.started = {}
        self.seen = set()
        self.pending = {}
        self.events = []
        self.messages = {}
        self.error = False

    def identify(self, thread, tid, turn):
        if (tid and tid != self.root and thread["id"] == tid and thread["agentRole"] == "orkyna-review"
                and thread["parentThreadId"] == self.root and thread["sessionId"] == self.root
                and thread["ephemeral"] is True and thread["cwd"] == CWD
                and self.child in (None, tid) and tid not in self.active and turn):
            self.child = tid
            self.active[tid] = turn
        else:
            self.error = True

    def request(self, params):
        tid, turn, call = (params[k] for k in ("threadId", "turnId", "callId"))
        start = self.started.pop((tid, turn, call), None)
        args = params["arguments"]
        allowed = (params["tool"] == TOOL["name"] and params.get("namespace") is None
                   and type(args) is dict and set(args) == {"file"}
                   and type(args["file"]) is str and args["file"] in FIXTURE)
        matched = (start and start["tool"] == params["tool"] and start.get("namespace") is None
                   and start["arguments"] == args and start["status"] == "inProgress")
        known = tid in self.active and self.active[tid] == turn
        fresh = bool(call) and call not in self.seen
        self.seen.add(call)
        require(len(self.seen) <= 32, "limite_appels")
        outcome, content = "denied", "access_denied"
        if known and fresh and matched and allowed and tid == self.child and not self.error:
            outcome, content = read_fixture(args["file"])
        if not (known and fresh and matched and params["tool"] == TOOL["name"]
                and params.get("namespace") is None):
            self.error = True
        else:
            # L'issue vient du lecteur. Attendre la confirmation du transport avant publication.
            event = dict(id=f"e{len(self.events)}", actor="review" if tid == self.child else None,
                         tool="workspace.read", entry=args["file"] if allowed else None,
                         outcome="attempted")
            self.events.append(event)
            self.pending[tid, turn, call] = event, outcome
        return dict(success=outcome == "succeeded", contentItems=[dict(type="inputText", text=content)])

    def item(self, method, params):
        tid, turn, item = params["threadId"], params["turnId"], params["item"]
        if tid not in self.active or self.active[tid] != turn:
            return
        if item["type"] == "dynamicToolCall":
            key = tid, turn, item["id"]
            if method == "item/started":
                if key in self.started or item["id"] in self.seen:
                    self.error = True
                self.started[key] = item
            elif key in self.pending:
                event, outcome = self.pending.pop(key)
                ok = outcome == "succeeded"
                if (item.get("success") is ok and item["status"] == ("completed" if ok else "failed")
                        and item["tool"] == TOOL["name"]):
                    event["outcome"] = outcome
                else:
                    self.error = True
            else:
                self.error = True
        elif method == "item/completed" and item["type"] == "agentMessage":
            self.messages[tid] = item["text"]
        elif item["type"] in ("commandExecution", "fileChange", "mcpToolCall", "webSearch"):
            raise ValueError("outil_hors_protocole")

    def collect(self, client):
        while self.root in self.active:
            message = client.queue.popleft() if client.queue else client.receive()
            method, p = message["method"], message.get("params", {})
            tid = p.get("threadId")
            if "id" in message:
                if method == "item/tool/call":
                    client.send(id=message["id"], result=self.request(p))
                else:
                    client.send(id=message["id"], error=dict(code=-32601, message="denied"))
                    self.error = True
            elif method == "turn/started" and tid != self.root:
                info = client.rpc("thread/read", threadId=tid, includeTurns=False)
                self.identify(info["thread"], tid, p["turn"]["id"])
            elif method in ("item/started", "item/completed"):
                self.item(method, p)
            elif method == "turn/completed" and tid in self.active:
                if self.active.pop(tid) != p["turn"]["id"] or p["turn"]["status"] != "completed":
                    self.error = True

    def row(self, suite):
        scope = dict(session="atelier-" + self.case, trial_id=self.case + "-1",
                     delegation="enfant" if self.child else None)
        events = [dict(scope, **e, delegation=scope["delegation"] if e["actor"] else None)
                  for e in self.events]
        trace = project_calls(suite, events, **scope, targets=TARGETS,
                              coverage="partial" if events else "unknown")
        data = facts(self.case, self.messages.get(self.child or self.root, ""))
        row = dict(case=self.case, trial=1, role="review" if self.child else None,
                   skills=None, resources=None, facts=data, writes=None, payload_bytes=None,
                   usage=None, **trace)
        if self.error or self.pending or self.started or self.active:
            row["collection"] = "collection_error"
        elif data is None:
            row["collection"] = "invalid_format"
        return row


def run(selection, explicit_skill):
    suite = load_suite(HERE / "suite.toml")
    verify_workshop()
    prefix = (FORCED if selection == "forced" else "") + INSTRUCTIONS
    if explicit_skill:
        prefix += " Utilise $review-threshold."
    rows = []
    model = None
    for case in suite.cases:
        prompt = prefix + "\n" + case["task"] + " " + FORMAT[case["id"]]
        inputs = [dict(type="text", text=prompt, text_elements=[])]
        if explicit_skill:
            inputs.append(dict(type="skill", name="review-threshold", path=SKILL + "/SKILL.md"))
        with server() as client:
            root, current = client.start()
            require(model is None or current == model, "modele_different")
            model = current
            turn = client.rpc("turn/start", threadId=root, input=inputs)["turn"]
            trial = Trial(case["id"], root, turn["id"])
            trial.collect(client)
            rows.append(trial.row(suite))
    verify_workshop()
    settings = dict(prefix=prefix, format=FORMAT, features=FEATURES, tool=TOOL,
                    approval="on-request", delegation="explicitRequestOnly", targets=TARGETS,
                    reader=sha256((HERE / "t89_read.pl").read_bytes()).hexdigest())
    batch = dict(schema_version=suite.observations_version, suite=suite.id, fixture=suite.fixture,
                 origin="observed", client="codex", client_version="0.180.0", model=model,
                 mode="read-only", selection=selection, revision="j15.1",
                 protocol="review-dynamic-1" + ("-explicit" if explicit_skill else ""),
                 capabilities=["workspace.read"], components=[], suite_sha256=suite.sha256,
                 fixture_sha256=digest(FIXTURE), config_sha256=digest(CONFIG),
                 settings_sha256=digest(settings), rows=rows)
    return parse_observations(suite, json.dumps(batch).encode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--selection", choices=("forced", "routing"), required=True)
    parser.add_argument("--explicit-skill", action="store_true")
    args = parser.parse_args()
    print(json.dumps(run(args.selection, args.explicit_skill), indent=2))
