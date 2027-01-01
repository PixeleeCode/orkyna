"""Garde-fou chargé aussi comme sitecustomize dans les processus de test."""

from contextvars import ContextVar
import os
from pathlib import Path
import re
import sys


def _output_root():
    root = os.environ.get("ORKYNA_TEST_OUTPUT")
    if (root and sys.argv[1:3] in (["map", "build"], ["map", "update"])
            and "--write-index" in sys.argv and "--index" in sys.argv):
        target = sys.argv[sys.argv.index("--index") + 1:][:1]
        folder = Path(root).resolve(strict=True)
        if target and Path(target[0]).absolute() == folder / "carte.json":
            return folder
    if root and sys.argv[1:2] == ["render"] and not {"--check", "--explain"}.intersection(sys.argv):
        return Path(root).resolve(strict=True)
    if root and sys.argv[1:3] == ["sample", "--out"] and len(sys.argv) == 4:
        target = Path(sys.argv[3]).absolute()
        if target.parent == Path(root).resolve(strict=True) and not os.path.lexists(target):
            return target
    return None


OUTPUT = _output_root() if __name__ == "sitecustomize" else None
_open_parent = ContextVar("open_parent", default=None)
_os_open = os.open


def _tracked_open(path, flags, mode=0o777, *, dir_fd=None):
    # L'événement d'audit open ne transmet pas le dir_fd utilisé par os.open.
    token = _open_parent.set(dir_fd)
    try:
        return _os_open(path, flags, mode, dir_fd=dir_fd)
    finally:
        _open_parent.reset(token)


def _inside_output(path, parent=None):
    if OUTPUT is None or not isinstance(path, str):
        return False
    candidate = Path(path)
    if sys.argv[1:2] == ["map"]:
        if parent not in (None, -1) and not candidate.is_absolute():
            if not os.path.samestat(OUTPUT.lstat(), os.fstat(parent)):
                return False
            candidate = OUTPUT / candidate
        return (candidate.absolute().parent == OUTPUT and candidate.resolve() == candidate.absolute()
                and re.fullmatch(r"carte\.json(?:\.lock|\.[a-f0-9]{24}\.tmp)?", candidate.name))
    if parent not in (None, -1) and not candidate.is_absolute():
        # Retrouver le répertoire par identité dans le seul arbre autorisé.
        info = os.fstat(parent)
        if (sys.argv[1:2] == ["sample"] and candidate == Path(OUTPUT.name)
                and os.path.samestat(OUTPUT.parent.lstat(), info)):
            return OUTPUT.resolve() == OUTPUT
        for folder in (OUTPUT, *OUTPUT.rglob("*")):
            if os.path.samestat(folder.lstat(), info):
                candidate = folder / candidate
                break
        else:
            return False
    return candidate.resolve().is_relative_to(OUTPUT)


def deny_network(event, args):
    if event.startswith("socket."):
        raise AssertionError(f"Réseau interdit ({event})")


def check_read_only(event, args):
    if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
        if not _inside_output(args[0], _open_parent.get()):
            raise AssertionError("Ouverture en écriture interdite")
    if event == "open" and os.environ.get("ORKYNA_TEST_NO_TICKET") == "1":
        if isinstance(args[0], str) and args[0].lower().endswith(".json"):
            raise AssertionError("Ouverture de ticket interdite")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink",
                 "os.utime", "os.chmod", "os.truncate"}:
        if event in {"os.rename", "os.link"}:
            allowed = _inside_output(args[0], args[2]) and _inside_output(args[1], args[3])
        elif event in {"os.mkdir", "os.remove", "os.rmdir"}:
            allowed = _inside_output(args[0], args[-1])
        elif event == "os.symlink":
            allowed = _inside_output(args[0]) and _inside_output(args[1], args[2])
        else:
            allowed = _inside_output(args[0])
        if not allowed:
            raise AssertionError(f"Opération interdite ({event})")
    if event in {"os.system", "subprocess.Popen"}:
        raise AssertionError(f"Opération interdite ({event})")


sys.addaudithook(deny_network)
if __name__ == "sitecustomize":
    # Seules les commandes de création ont un espace d'écriture dédié.
    if OUTPUT is not None and os.open in os.supports_dir_fd:
        os.open = _tracked_open
    sys.addaudithook(check_read_only)
