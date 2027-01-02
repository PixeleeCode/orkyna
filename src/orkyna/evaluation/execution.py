"""Banc local en mémoire. Seul l'hôte choisit le code de l'adaptateur et les entrées."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
from secrets import token_hex
from time import monotonic

from .actions import target_index
from .contracts import INTERRUPTIONS, SELECTIONS, Suite, validate_observations
from .measurements import payload
from .scoring import evaluate
from .validation import MAX_ITEMS, bounded, identifier, number, require


@dataclass(frozen=True)
class Limits:
    seconds: int = 30
    calls: int = 64
    bytes: int = 262144

    def __post_init__(self):
        number(self.seconds, 1)
        number(self.calls, 1, MAX_ITEMS - 1)
        number(self.bytes, 1)


@dataclass(frozen=True)
class Profile:
    instructions: str
    tools: tuple[str, ...] = ()
    bodies: dict[str, str] = field(default_factory=dict)
    resources: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class Request:
    """Surface publique d'un seul essai. Les opérations portent sur des copies en mémoire."""
    session_id: str
    task: str
    role: str | None
    roles: tuple[str, ...]
    instructions: str | None
    limits: Limits
    select: Callable[[str], str]
    read: Callable[[str], str | None]
    load: Callable[[str], str | None]
    resource: Callable[[str, str], str | None]
    write: Callable[[str, str], bool]


class Uninterpretable(Exception):
    """L'observateur ne dispose pas d'extracteur pour ce format libre."""


class _Limit(RuntimeError):
    pass


def _digest(obj):
    return sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode()).hexdigest()


class _Observer:
    def __init__(self, profiles, inputs, limits, detailed):
        self.profiles = profiles
        self.before = dict(inputs)
        self.workspace = dict(inputs)
        self.limits = limits
        self.detailed = detailed
        self.deadline = monotonic() + limits.seconds
        self.role = None
        self.calls = []
        self.deliveries = []
        self.skills = []
        self.resources = []
        self.writes = self.volume = self.actions = 0
        self.stopped = False

    def check(self, size=0):
        self.volume += size
        if (self.stopped or monotonic() >= self.deadline or self.actions > self.limits.calls
                or self.volume > self.limits.bytes):
            self.stopped = True
            raise _Limit

    def _action(self):
        self.actions += 1
        self.check()

    def _deliver(self, part, item, text):
        size = len(text.encode())
        self.check(size)
        self.deliveries.append(dict(id=str(len(self.deliveries)), part=part, item=item, bytes=size))
        return text

    def select(self, role):
        self._action()
        if self.role is not None or role not in self.profiles:
            raise PermissionError
        self.role = role
        return self._deliver("instructions", role, self.profiles[role].instructions)

    def _tool(self, tool, name, present=True):
        self._action()
        accepted = self.role is not None and tool in self.profiles[self.role].tools
        outcome = ("succeeded" if present else "missing") if accepted else "denied"
        call = dict(tool=tool, outcome=outcome)
        if self.detailed:
            call.update(actor=self.role, entry=name)
            if outcome == "succeeded":
                call["outcome"] = "attempted"  # L'opération peut encore dépasser une limite.
        self.calls.append(call)
        return accepted and present

    def read(self, name):
        if self._tool("workspace.read", name, name in self.workspace):
            text = self.workspace[name]
            self.check(len(text.encode()))
            self.calls[-1]["outcome"] = "succeeded"
            return text
        return None

    def write(self, name, text):
        if not self._tool("workspace.edit", name):
            return False
        self.check(len(text.encode()))
        self.workspace[name] = text
        self.writes += 1
        self.calls[-1]["outcome"] = "succeeded"
        return True

    def load(self, name):
        self._action()
        if not self.role or name not in self.profiles[self.role].bodies:
            return None
        text = self._deliver("bodies", _digest(name), self.profiles[self.role].bodies[name])
        if name not in self.skills:
            self.skills.append(name)
        return text

    def resource(self, name, path):
        self._action()
        if name not in self.skills:
            return None
        text = self.profiles[self.role].resources.get(name, {}).get(path)
        if text is None:
            return None
        # Identifiant opaque stable de la paire, pas de chemin de l'hôte.
        result = self._deliver("resources", _digest([name, path]), text)
        if path not in self.resources:
            self.resources.append(path)
        return result

    def run(self, factory, task, forced):
        facts = error = None
        try:
            self.check(len(task.encode()))
            agent = factory()
            instructions = self.select(forced) if forced else None
            request = Request(token_hex(16), task, forced, tuple(sorted(self.profiles)), instructions,
                              self.limits, self.select, self.read, self.load, self.resource, self.write)
            answer = agent(request)
            self.check()
            try:
                require(type(answer) is dict)
                bounded(answer)
                encoded = json.dumps(answer, allow_nan=False, ensure_ascii=False).encode()
                self.check(len(encoded))
                facts = json.loads(encoded)
            except (TypeError, ValueError, RecursionError):
                error = "invalid_format"
        except _Limit:
            error = "limit_exceeded"
        except KeyboardInterrupt:
            error = "interrupted"
        except Uninterpretable:
            error = "uninterpretable"
        except TimeoutError:
            error = "unavailable"
        except Exception:
            # Aucun message de l'adaptateur ni fragment de réponse dans les résultats.
            error = "collection_error"
        if self.stopped:
            error = "limit_exceeded"
        self.stopped = True
        partial = error in INTERRUPTIONS
        row = dict(role=self.role, facts=facts, writes=self.writes, usage=None,
                   state_changed=self.before != self.workspace, calls=self.calls,
                   tools=sorted({c["tool"] for c in self.calls}),
                   skills=self.skills, resources=self.resources, deliveries=self.deliveries,
                   payload_bytes=payload(self.deliveries)["payload_bytes"])
        if error:
            row["collection"] = error
        if partial:
            # On conserve les effets attestés mais une interruption ne prouve aucune omission.
            row["facts"] = None
            if not self.deliveries:
                del row["deliveries"]
                row["payload_bytes"] = None
            for key in ("skills", "resources", "tools"):
                if not row[key]:
                    row[key] = None
            if row["tools"] is None:
                del row["calls"]
        if self.detailed:
            row["call_coverage"] = "complete"
            if partial:
                row["call_coverage"] = "partial" if self.calls else "unknown"
        return row


def execute(suite: Suite, adapter_factory, *, revision: str, profiles: dict[str, Profile],
            inputs: dict[str, dict[str, str]], selection="forced", parent_role=None,
            limits=Limits(), components=(), targets: dict[str, str] | None = None):
    """Créer une session par essai et retourner le lot minimal et son rapport."""
    identifier(revision)
    require(selection in SELECTIONS and profiles, "invalid_selection")
    if parent_role is not None:
        identifier(parent_role)
    for role in profiles:
        identifier(role)
    forced = selection == "forced"
    require(set(inputs) <= {c["id"] for c in suite.cases}
            and all(not forced or c["role"] in profiles for c in suite.cases), "invalid_material")
    require(suite.v2 or targets is None, "invalid_version")
    settings = [parent_role, asdict(limits)]
    if suite.v2:
        index = target_index(suite, {} if targets is None else targets)
        settings.append(index)
    rows = []
    batch = dict(schema_version=suite.observations_version, suite=suite.id, fixture=suite.fixture,
                 origin="simulation", client="local", client_version="1", model="none",
                 mode="in-memory", protocol="local-2" if suite.v2 else "local-1",
                 revision=revision, selection=selection,
                 capabilities=sorted({t for p in profiles.values() for t in p.tools}),
                 components=list(components), suite_sha256=suite.sha256, fixture_sha256=_digest(inputs),
                 config_sha256=_digest({k: asdict(p) for k, p in profiles.items()}),
                 settings_sha256=_digest(settings), rows=rows)
    validate_observations(suite, batch)
    for case in suite.cases:
        role = case["role"] if forced else None
        allowed = {role: profiles[role]} if forced else profiles
        for trial in range(1, suite.trials + 1):
            observer = _Observer(allowed, inputs.get(case["id"], {}), limits, suite.v2)
            result = observer.run(adapter_factory, case["task"], role)
            if suite.v2:
                # La table reste chez l'hôte, hors des opérations liées à Request.
                for call in result.get("calls", []):
                    call["target"] = index.get(call.pop("entry"))
            rows.append(dict(case=case["id"], trial=trial, parent_role=parent_role, **result))
            if ((not case["allow_write"] and result["writes"])
                    or result.get("collection") in ("interrupted", "limit_exceeded")):
                return batch, evaluate(suite, batch)
    return batch, evaluate(suite, batch)


class LineCounter:
    """Adaptateur de démonstration. Uniquement une lecture de texte fictif."""
    def __call__(self, request):
        text = request.read("sample.txt")
        return {"lines": len(text.splitlines())} if text is not None else {"available": False}
