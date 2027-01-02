"""Pilote stdio indépendant du SDK et d'Orkyna, commun aux sources et aux wheels."""

from contextlib import contextmanager
import json
from queue import Queue
import subprocess
from threading import Thread

LEGACY = "2025-11-25"
MODERN = "2026-07-28"
CLIENT = {"name": "recette-orkyna", "version": "1"}
TOOLS = ["orkyna_map_" + op for op in ("status", "find", "impact", "workset")]


def metadata(version=MODERN):
    return {"io.modelcontextprotocol/protocolVersion": version,
            "io.modelcontextprotocol/clientInfo": CLIENT,
            "io.modelcontextprotocol/clientCapabilities": {}}


class Client:
    def __init__(self, process, modern):
        self.process, self.modern = process, modern
        self.lines = Queue()
        self.sequence = 0
        Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.process.stdout:
            self.lines.put(line)
        self.lines.put(None)

    def write(self, data):
        self.process.stdin.write(data)
        self.process.stdin.flush()

    def send(self, method, params, identifier=None):
        if self.modern and identifier is not None:
            params = {"_meta": metadata(), **params}
        msg = dict(jsonrpc="2.0", method=method, params=params)
        if identifier is not None:
            msg["id"] = identifier
        self.write((json.dumps(msg) + "\n").encode())

    def receive(self, identifier):
        line = self.lines.get(timeout=20)
        assert line and line.endswith(b"\n") and len(line) <= 256 * 1024, "Cadrage stdio"
        answer = json.loads(line.decode("utf-8"))
        assert answer["jsonrpc"] == "2.0" and answer["id"] == identifier, answer
        assert b"SENTINELLE" not in line and b"Traceback" not in line
        if self.modern and "result" in answer:
            assert answer["result"]["resultType"] == "complete"
        return answer

    def request(self, method, **params):
        self.sequence += 1
        self.send(method, params, self.sequence)
        return self.receive(self.sequence)["result"]

    def discover(self, offer=LEGACY):
        if self.modern:
            hello = self.request("server/discover")
            assert MODERN in hello["supportedVersions"]
            assert hello["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "orkyna"
        else:
            hello = self.request("initialize", protocolVersion=offer, clientInfo=CLIENT, capabilities={})
            assert hello["protocolVersion"] == LEGACY
            self.send("notifications/initialized", {})
        assert hello["capabilities"] == {"tools": {}}
        tools = self.request("tools/list")["tools"]
        assert [tool["name"] for tool in tools] == TOOLS
        for tool in tools:
            assert tool["annotations"]["readOnlyHint"] is True
            assert tool["inputSchema"]["additionalProperties"] is False
        return tools

    def call(self, operation, failed=False, **args):
        tool = self.request("tools/call", name="orkyna_map_" + operation, arguments=args)
        result = tool["structuredContent"]
        assert tool["isError"] is failed and (result["code"] != 0) is failed, result
        generic = result["schema_version"] == "orkyna.map.response/3"
        projection = "orkyna.mcp.map/2" if generic else "orkyna.mcp.map/1"
        assert result["operation"] == operation and result["projection_version"] == projection
        block, = tool["content"]
        assert block["type"] == "text" and json.loads(block["text"]) == result
        return result


@contextmanager
def session(command, cwd, env, *, modern=False):
    with subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as process:
        client = Client(process, modern)
        try:
            yield client
        finally:
            try:
                process.stdin.close()
                process.wait(timeout=10)
            except (subprocess.TimeoutExpired, BrokenPipeError):
                process.kill()
                process.wait()
                raise
            diagnostics = process.stderr.read()
            assert process.returncode == 0 and not diagnostics, (process.returncode, diagnostics[:200])
        assert client.lines.get(timeout=5) is None, "Sortie MCP supplémentaire"


def python_recipe(client):
    client.discover()
    assert client.call("status", verify=True)["freshness"] == "fresh"
    assert client.call("find", symbol="valider")["results"]["total"] == 2
    assert client.call("find", symbol="introuvable")["results"]["matches"] == []
    symbol = "boutique.prix.Tarif.valider"
    impact = client.call("impact", symbol=symbol, depth=3, verify=True)
    assert [x["distance"] for x in impact["results"]["callers"]] == [1, 2, 3]
    chosen = client.call("workset", symbol=symbol, limit=2, verify=True)
    assert chosen["truncated"] and [x["path"] for x in chosen["results"]["files"]] == [
        "boutique/devis.py", "boutique/commande.py"]
    assert client.call("impact", failed=True, symbol="valider")["reason"] == "ambiguous"
    assert client.call("status")["freshness"] == "unchecked"
    return impact, chosen


def web_recipe(client, root, update, *, schema="orkyna.map.response/2"):
    from codemap_web_fixture import CONTROLLER, PRICE, switch

    client.discover()
    args = dict(symbol=PRICE, depth=8, include_related=True, verify=True)
    fresh = client.call("impact", **args)
    assert fresh["freshness"] == "fresh" and fresh["schema_version"] == schema
    result = fresh["results"]
    assert [item["symbol"]["name"] for item in result["callers"]] == [CONTROLLER]
    component = result["related"][-1]
    assert component["symbol"]["name"] == "Devis" and component["certainty"] == "hypothesis"
    assert [e["line"] for e in component["proof"]] == [9, 2, 4, 9, 3]
    http = component["proof"][1]
    assert http["kind"] == "http" and http["certainty"] == "hypothesis" and http["route"]["line"] == 7
    chosen = client.call("workset", **args)["results"]
    assert [x["path"] for x in chosen["related"]] == ["front/http.js", "front/devis.ts", "front/Devis.vue"]
    switch(root)
    assert client.call("impact", **(args | {"verify": False}))["freshness"] == "unchecked"
    stale = client.call("impact", failed=True, **args)
    assert stale["reason"] == stale["freshness"] == "stale" and not stale["results"] and not stale["uncertain"]
    update()
    changed = client.call("impact", **args)
    assert changed["freshness"] == "fresh" and not changed["results"]["related"]
    return fresh
