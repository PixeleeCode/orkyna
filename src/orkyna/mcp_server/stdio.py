"""MCP stdio borné. Les modèles et les deux schémas de fil viennent du SDK."""

import json
from queue import Full, Queue
from threading import Lock, Thread

from mcp import types

from ..codemap import MapError
from ..codemap.api import GENERIC_RESPONSE
from .projection import failure

LEGACY = "2025-11-25"
MODERN = "2026-07-28"
INFO = {"name": "orkyna", "version": "0.0.0"}
CAPABILITIES = {"tools": {}}
MAX_INPUT = 64 * 1024
MAX_OUTPUT = 256 * 1024


def _wire(message):
    return message.model_dump_json(by_alias=True, exclude_unset=True).encode("utf-8") + b"\n"


def _error(identifier, code, message, **data):
    details = types.ErrorData(code=code, message=message, **({"data": data} if data else {}))
    return _wire(types.JSONRPCError(jsonrpc="2.0", id=identifier, error=details))


def _result(identifier, version, method, result):
    if version == MODERN:
        result.update(resultType="complete", _meta={types.SERVER_INFO_META_KEY: INFO})
        if method in ("server/discover", "tools/list"):
            result.update(cacheScope="private", ttlMs=0)
    body = types.methods.serialize_server_result(method, version, result)
    return _wire(types.JSONRPCResponse(jsonrpc="2.0", id=identifier, result=body))


def _tool_result(identifier, version, answer):
    text = json.dumps(answer, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return _result(identifier, version, "tools/call",
                   dict(content=[dict(type="text", text=text)], structuredContent=answer,
                        isError=answer["code"] != 0))


def _bounded(identifier, version, answer, web, refuse=None):
    # Mesurer le message final, y compris les échappements, l'identifiant et le LF.
    while True:
        line = _tool_result(identifier, version, answer)
        if len(line) <= MAX_OUTPUT:
            return line
        answer["truncated"] = True
        if "output" not in answer["limits"]:
            answer["limits"].append("output")
        # Conserver au moins la première preuve de chaque parcours et ne jamais
        # raccourcir une chaîne. Les relations directes sont complémentaires.
        for key in ("uncertain", "outgoing", "incoming", "related", "callers", "files", "matches",
                    "candidates", "directories", "unresolved", "links", "nodes"):
            items = answer.get("uncertain", []) if key == "uncertain" else answer["results"].get(key, [])
            minimum = 0 if key in ("uncertain", "incoming", "outgoing") else 1
            if len(items) > minimum:
                del items[len(items) // 2:]
                break
        else:
            if refuse:
                refused = refuse(answer["operation"], "response_too_large", 1)
            else:
                refused = failure(answer["operation"], "response_too_large", web, 1,
                                  generic=answer["schema_version"] == GENERIC_RESPONSE)
            refused.update(truncated=True, limits=["output"])
            return _tool_result(identifier, version, refused)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate")
    return result


def _invalid_constant(value):
    raise ValueError("invalid_number")


class _Session:
    def __init__(self, tools, output):
        self.tools = tools
        self.output = output
        self.initialized = self.ready = False
        self.queue = Queue(maxsize=16)
        self.pending = {}
        self.lock = Lock()

    def _write(self, line):
        if len(line) > MAX_OUTPUT:
            line = _error(None, types.INTERNAL_ERROR, "Response too large")
        self.output.write(line)
        self.output.flush()

    def send(self, line):
        with self.lock:
            self._write(line)

    def _enqueue(self, identifier, version, op, args):
        with self.lock:
            if identifier in self.pending:
                return _error(identifier, types.INVALID_REQUEST, "Duplicate request id")
            token = object()
            try:
                self.queue.put_nowait((identifier, token, version, op, args))
            except Full:
                return _error(identifier, -32000, "Server busy")
            self.pending[identifier] = token

    def work(self):
        # Un seul lecteur. Le fil principal reste disponible pour les annulations.
        while (item := self.queue.get()) is not None:
            identifier, token, version, op, args = item
            with self.lock:
                if self.pending.get(identifier) is not token:
                    continue
            try:
                answer = self.tools.call(op, args)
                line = _bounded(identifier, version, answer, self.tools.web, self.tools.failure)
                if answer["allowed"]:
                    self.tools.authorize(args.get("verify", False), args.get("candidates", False),
                                         operation=op)
            except MapError as error:
                line = _tool_result(identifier, version,
                                    self.tools.failure(op, error.reason, error.code))
            except Exception:
                line = _error(identifier, types.INTERNAL_ERROR, "Read failed")
            with self.lock:
                if self.pending.get(identifier) is token:
                    del self.pending[identifier]
                    try:
                        self._write(line)
                    except (OSError, ValueError):
                        self.pending.clear()

    def _notify(self, msg):
        try:
            request = types.methods.parse_client_notification(
                msg.method, LEGACY if self.initialized else MODERN, msg.params)
        except (KeyError, ValueError):
            return
        if isinstance(request, types.InitializedNotification) and self.initialized:
            self.ready = True
        elif isinstance(request, types.CancelledNotification):
            with self.lock:
                self.pending.pop(request.params.request_id, None)

    def _request(self, msg):
        identifier, method, params = msg.id, msg.method, msg.params or {}
        meta = params.get("_meta", {})
        if not isinstance(meta, dict):
            return _error(identifier, types.INVALID_PARAMS, "Invalid metadata")
        version = LEGACY
        if types.PROTOCOL_VERSION_META_KEY in meta:
            version = meta[types.PROTOCOL_VERSION_META_KEY]
            if not isinstance(version, str):
                return _error(identifier, types.INVALID_PARAMS, "Invalid version")
            if version != MODERN:
                return _error(identifier, types.UNSUPPORTED_PROTOCOL_VERSION,
                              "Unsupported protocol version", requested=version,
                              supported=[MODERN, LEGACY])
            if self.initialized or not isinstance(meta.get(types.CLIENT_CAPABILITIES_META_KEY), dict):
                return _error(identifier, types.INVALID_PARAMS, "Invalid client metadata")
            try:
                if types.CLIENT_INFO_META_KEY in meta:
                    types.Implementation.model_validate(meta[types.CLIENT_INFO_META_KEY], strict=True)
                types.ClientCapabilities.model_validate(meta[types.CLIENT_CAPABILITIES_META_KEY], strict=True)
            except ValueError:
                return _error(identifier, types.INVALID_PARAMS, "Invalid client metadata")
        elif method not in ("initialize", "ping") and not self.ready:
            return _error(identifier, types.INVALID_PARAMS, "Missing initialization or metadata")
        try:
            request = types.methods.parse_client_request(method, version, params)
        except KeyError:
            return _error(identifier, types.METHOD_NOT_FOUND, "Method not found")
        except ValueError:
            return _error(identifier, types.INVALID_PARAMS, "Invalid parameters")
        if method == "initialize":
            if self.initialized:
                return _error(identifier, types.INVALID_REQUEST, "Already initialized")
            self.initialized = True
            result = dict(protocolVersion=LEGACY, capabilities=CAPABILITIES, serverInfo=INFO)
        elif method == "server/discover":
            result = dict(supportedVersions=[MODERN, LEGACY], capabilities=CAPABILITIES)
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = dict(tools=self.tools.catalog())
        elif method == "tools/call":
            op = self.tools.operations.get(request.params.name)
            if not op:
                return _error(identifier, types.INVALID_PARAMS, "Unknown tool")
            if params.keys() - {"name", "arguments", "_meta"}:
                return _error(identifier, types.INVALID_PARAMS, "Invalid parameters")
            # Ne jamais substituer les valeurs par défaut du SDK aux arguments bruts.
            return self._enqueue(identifier, version, op, params.get("arguments", {}))
        else:
            return _error(identifier, types.METHOD_NOT_FOUND, "Method not found")
        return _result(identifier, version, method, result)

    def receive(self, line):
        try:
            raw = json.loads(line.decode("utf-8"), object_pairs_hook=_unique,
                             parse_constant=_invalid_constant)
        except (ValueError, RecursionError):
            return _error(None, types.PARSE_ERROR, "Invalid JSON")
        try:
            if not isinstance(raw, dict):
                raise ValueError
            if "id" not in raw:
                self._notify(types.JSONRPCNotification.model_validate(raw, strict=True))
                return
            msg = types.JSONRPCRequest.model_validate(raw, strict=True)
        except ValueError:
            return _error(None, types.INVALID_REQUEST, "Invalid request")
        try:
            return self._request(msg)
        except Exception:
            return _error(msg.id, types.INTERNAL_ERROR, "Request failed")


def serve(tools, source, output):
    session = _Session(tools, output)
    worker = Thread(target=session.work)
    worker.start()
    try:
        while line := source.readline(MAX_INPUT + 1):
            if len(line) > MAX_INPUT:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_INPUT + 1)
                reply = _error(None, types.INVALID_REQUEST, "Request too large")
            else:
                reply = session.receive(line)
            if reply:
                session.send(reply)
    finally:
        session.queue.put(None)
        worker.join()
