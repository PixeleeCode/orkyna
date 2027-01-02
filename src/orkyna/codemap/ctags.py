"""Adaptateur Universal Ctags. Le transport ne reçoit que des requêtes en mémoire."""

from contextlib import contextmanager
from dataclasses import replace
import json
import os
import re
from tempfile import TemporaryDirectory
from time import monotonic

from ..output import OutputError
from .api import Declaration, MapError
from .ctags_process import MAX_LINE, Process
from .files import MAX_DEPTH, MAX_FILE, _directory, exclusion, regular, safe_name
from .generic import MAX_DECLARATIONS, simple_name

_OPTIONS = ("--options=NONE", "--output-format=json", "--fields=+nKzlErS", "--fields=-P",
            "--extras=-rpq", "--extras=-{anonymous}")
_FIELDS = {"name", "input", "line", "kind", "language", "roles", "extras"}
_END = {"_type": "completed", "command": "generate-tags"}


def _unique(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _invalid(_):
    raise ValueError


def _frame(raw):
    if len(raw) > MAX_LINE:
        raise MapError("provider_limit")
    if not raw.endswith(b"\n"):
        raise MapError("provider_invalid")
    # Vérifier la profondeur avant de confier la trame au décodeur récursif.
    quoted = escaped = False
    depth = 0
    for byte in raw:
        if escaped:
            escaped = False
        elif quoted and byte == 92:
            escaped = True
        elif byte == 34:
            quoted = not quoted
        elif not quoted:
            depth += (byte in b"[{") - (byte in b"]}")
            if depth > 8:
                raise MapError("provider_limit")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                           parse_constant=_invalid, parse_float=_invalid)
    except (ValueError, RecursionError):
        raise MapError("provider_invalid") from None
    if not isinstance(value, dict):
        raise MapError("provider_invalid")
    return value


def _packet(path, data):
    command = dict(command="generate-tags", filename=path, size=len(data))
    header = json.dumps(command, ensure_ascii=False, separators=(",", ":")).encode() + b"\n"
    if len(header) > MAX_LINE:
        raise MapError("provider_limit")
    return header + data


class CtagsProvider:
    name = "ctags"

    def __init__(self, transport, guard, *, simulated=False):
        self.transport, self.guard = transport, guard
        program = _frame(transport.read())
        version = program.get("version")
        if (program.get("_type") != "program" or program.get("name") != "Universal Ctags"
                or not isinstance(version, str)
                or not (re.fullmatch(r"\d+\.\d+\.\d+[A-Za-z0-9._+-]{0,64}", version)
                        or simulated and version == "SIMULATED")):
            raise MapError("provider_incompatible")
        self.version = version

    def __call__(self, path, data):
        if (path.count("/") > MAX_DEPTH or not all(safe_name(p) and not exclusion(p)
                                                   for p in path.split("/"))
                or len(data) > MAX_FILE or b"\0" in data):
            raise MapError("provider_invalid")
        packet = _packet(path, data)
        self.guard()
        self.transport.send(packet)
        variants, result, volume = {}, [], 0
        rows = None
        for i in range(MAX_DECLARATIONS + 1):
            raw = self.transport.read()
            volume += len(raw)
            if volume > 4 * 1024 * 1024:
                raise MapError("provider_limit")
            tag = _frame(raw)
            if tag == _END:
                self.guard()
                return result
            if i == MAX_DECLARATIONS:
                raise MapError("provider_limit")
            if (tag.get("_type") != "tag" or tag.get("path") != path
                    or type(tag.get("line")) is not int or tag["line"] < 1
                    or not all(isinstance(tag.get(k), str) and tag[k]
                               for k in ("name", "language", "kind", "roles"))
                    or not all(isinstance(tag.get(k, ""), str)
                               for k in ("extras", "scope", "signature"))):
                raise MapError("provider_invalid")
            if tag["roles"] != "def" or "reference" in tag.get("extras", "").casefold():
                continue
            if not simple_name(tag["name"]):
                # Certains tags légitimes sont des titres ou des noms composés.
                # Ne pas les publier comme identifiants, ni masquer un site inventé.
                if rows is None:
                    rows = data.decode("utf-8").split("\n")
                if tag["line"] > len(rows) or tag["name"] not in rows[tag["line"] - 1]:
                    raise MapError("provider_invalid")
                continue
            d = Declaration(tag["line"], tag["name"], tag["kind"], tag["language"])
            # Ne conserver ni la signature ni la portée libre. Le rang suffit
            # pour distinguer deux surcharges signalées au même endroit.
            overloads = variants.setdefault(d, set())
            form = (tag.get("scope"), tag.get("signature"))
            if form not in overloads:
                result.append(replace(d, ordinal=len(overloads)))
                overloads.add(form)
        raise MapError("provider_invalid")


def _executable(binary, root):
    if (not binary.is_absolute() or binary.drive.startswith("\\\\")
            or binary.is_relative_to(root) or not all(safe_name(n) for n in binary.parts[1:])
            or os.name == "nt" and binary.suffix.casefold() != ".exe"):
        raise MapError("unsafe_path", 2)
    try:
        _directory(binary.parent)
        info = regular(binary)
        if binary.resolve(strict=True) != binary or not os.access(binary, os.X_OK):
            raise MapError("unsafe_path", 2)
    except OutputError:
        raise MapError("unsafe_path", 2) from None
    except OSError:
        raise MapError("provider_unavailable") from None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _probe(launch):
    # Le format JSON doit être accepté et tous les champs nécessaires activés.
    with launch("--list-fields=NONE") as probe:
        enabled = set()
        while raw := probe.read():
            parts = raw.split()
            if len(parts) >= 5 and parts[2:4] == [b"yes", b"NONE"]:
                field = parts[1].decode("ascii")
                if (b"i" if field == "line" else b"s") in parts[4]:
                    enabled.add(field)
        if not _FIELDS <= enabled:
            raise MapError("provider_incompatible")
    with launch("--list-extras=NONE") as probe:
        disabled = set()
        while raw := probe.read():
            parts = raw.split()
            if len(parts) >= 3 and parts[2] == b"no":
                disabled.add(parts[1])
        if b"reference" not in disabled:
            raise MapError("provider_incompatible")


def _windows_input(launch, guard):
    """Détecter le mode de l'entrée indépendamment de celui de la sortie.

    Dans une sonde jetable sans données du projet, Ctrl-Z met fin à l'entrée
    en mode texte. Seule une entrée binaire livre aussi la seconde commande.
    """
    with launch("--_interactive") as probe:
        version = CtagsProvider(probe, guard).version
        guard()
        probe.send(_packet("probe.orkyna", b"\x1a") + _packet("probe.orkyna", b"x"))
        probe.finish_input()
        if _frame(probe.read()) != _END:
            raise MapError("provider_incompatible")
        second = probe.read()
        if second and _frame(second) != _END:
            raise MapError("provider_incompatible")
        return version, not second


@contextmanager
def session(binary, scope, guard):
    """Sondes fixes puis un unique processus interactif pour tout le projet."""
    guard()
    identity = _executable(binary, scope.root)
    deadline = monotonic() + 60
    with TemporaryDirectory(prefix="orkyna-ctags-", dir=scope.index.parent) as cwd:
        def launch(option):
            guard()
            if _executable(binary, scope.root) != identity:
                raise MapError("provider_unavailable")
            return Process([str(binary), *_OPTIONS, option], cwd, deadline)

        _probe(launch)
        version, text_input = _windows_input(launch, guard) if os.name == "nt" else (None, False)
        with launch("--_interactive") as transport:
            provider = CtagsProvider(transport, guard)
            if version is not None and provider.version != version:
                raise MapError("provider_incompatible")
            transport.text_input = text_input
            yield provider
            guard()
