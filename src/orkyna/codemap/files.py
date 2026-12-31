"""Portée locale et inventaire sans exécution de Git ou du projet."""

from collections import Counter
from hashlib import sha256
import os
from pathlib import Path, PureWindowsPath
import re
import stat

from ..output import OutputError, _entry, _hold
from .api import MapError, Scope

MAX_FILE = 512 * 1024
MAX_BYTES = 32 * 1024 * 1024
MAX_INDEX = 16 * 1024 * 1024
MAX_ENTRIES = 10000
MAX_DEPTH = 32
PROTECTED = {".git", ".hg", ".svn", ".codex", ".copilot", ".agents", ".claude", ".vscode",
             ".github", ".idea", ".cursor", ".ssh", ".aws", ".gnupg", ".kube", ".config"}
SKIP = PROTECTED | {"__pycache__", "node_modules", ".venv", "venv", "env", ".tox", "vendor",
                    ".nox", ".cache", ".mypy_cache", ".ruff_cache", ".pytest_cache", "build",
                    "dist", "target", "out", "coverage", "htmlcov", "site-packages", ".next",
                    "profiles.toml", "profiles", ".envrc", ".netrc", ".npmrc", ".pypirc",
                    "id_rsa", "id_dsa", "id_ed25519", "id_ecdsa", ".gitconfig"}
BINARY = (".bin", ".exe", ".dll", ".so", ".a", ".o", ".pyc", ".pyo", ".class", ".jar", ".png",
          ".jpg", ".gif", ".webp", ".jpeg", ".ico", ".pdf", ".zip", ".gz", ".tar", ".7z",
          ".mp3", ".mp4", ".woff", ".woff2", ".ttf", ".sqlite", ".db", ".pyd", ".wasm")
RULES = "local/1"


def safe_name(name):
    return (bool(name) and not name.endswith((" ", "."))
            and not any(c in '/\\:<>"|?*' or not c.isprintable() for c in name)
            and not PureWindowsPath(name).is_reserved())


def exclusion(name, extra=()):
    lower = name.casefold()
    if lower in extra:
        return "custom"
    if lower in SKIP or lower.endswith((".egg-info", ".dist-info", ".min.js", ".map", ".lock")):
        return "default"
    if (lower.startswith(".env") or lower.endswith((".pem", ".key", ".pfx", ".p12", ".env"))
            or re.search(r"(^|[._-])(secrets?|credentials?|tokens?|passwords?)([._-]|$)", lower)):
        return "private"
    if lower.endswith(BINARY):
        return "binary"
    return None


def _directory(path):
    for part in (*reversed(path.parents), path):
        info = _entry(part, "map")
        if not stat.S_ISDIR(info.st_mode):
            raise MapError("unsafe_path", 2)
    if path.resolve(strict=True) != path:
        raise MapError("unsafe_path", 2)
    return info


def _identity(path, info):
    raw = f"{os.path.normcase(path)}\0{info.st_dev}\0{info.st_ino}"
    return sha256(raw.encode()).hexdigest()


def locations(scope: Scope):
    root, index = scope.root, scope.index
    if (not re.fullmatch(r"[\w.-]{1,100}", scope.project) or scope.project in (".", "..")
            or any(not safe_name(n) for n in scope.exclude)
            or not root.is_absolute() or not index.is_absolute() or not root.name
            or index.suffix.lower() != ".json" or exclusion(index.name)
            or index.is_relative_to(root)):
        raise MapError("invalid_scope", 2)
    for path in (root, index):
        if (path.drive.startswith("\\\\") or any(not safe_name(n) or n.casefold() in PROTECTED
                                                for n in path.parts[1:])):
            raise MapError("unsafe_path", 2)
    try:
        info = _directory(root)
        parent = _directory(index.parent)
    except (OutputError, FileNotFoundError):
        raise MapError("unsafe_path", 2) from None
    extra = sorted({name.casefold() for name in scope.exclude})
    return dict(project=scope.project, root_id=_identity(root, info), rules=RULES,
                exclude=extra), parent


def regular(path):
    info = _entry(path, "map")
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise MapError("unsafe_path", 2)
    return info


def read_file(path, limit, folder=None):
    if folder is None:
        with _hold(path.parent, _directory(path.parent)) as parent:
            return read_file(path, limit, parent)
    folder.verify()
    before = regular(path)
    if before.st_size > limit:
        raise MapError("size_limit", 2)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(folder.child(path.name), flags | getattr(os, "O_NONBLOCK", 0), dir_fd=folder.fd)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(before, os.fstat(fd)):
            raise MapError("file_changed")
        data = stream.read(before.st_size + 1)
    after = regular(path)
    folder.verify()
    if (not os.path.samestat(before, after) or len(data) != before.st_size
            or before.st_size != after.st_size or before.st_mtime_ns != after.st_mtime_ns):
        raise MapError("file_changed")
    return data


def _ref(path, limit=1024):
    try:
        return read_file(path, limit).decode("ascii").strip()
    except (FileNotFoundError, UnicodeError):
        return ""


def observe(root):
    """Ne pas suivre un fichier gitdir vers les métadonnées d'un autre arbre."""
    git = root / ".git"
    observed = dict(repository=None, branch=None, revision=None)
    try:
        info = _entry(git, "map")
    except FileNotFoundError:
        return observed
    if not stat.S_ISDIR(info.st_mode):
        return observed
    observed["repository"] = _identity(git, info)
    ref = _ref(git / "HEAD")
    if ref.startswith("ref: refs/heads/"):
        branch = ref.removeprefix("ref: refs/heads/")
        if not all(safe_name(n) for n in branch.split("/")):
            return observed
        observed["branch"] = branch
        ref = _ref(git / "refs/heads" / branch)
        if not ref:
            packed = _ref(git / "packed-refs", MAX_FILE)
            ref = next((s.split(" ")[0] for s in packed.splitlines()
                        if s.endswith(" refs/heads/" + branch)), "")
    if re.fullmatch(r"[a-f0-9]{40}|[a-f0-9]{64}", ref):
        observed["revision"] = ref
    return observed


def inventory(scope, extra, metrics):
    """Un seul passage borné. Seuls les octets de cette passe restent en mémoire."""
    files, excluded = {}, Counter()
    entries = volume = 0

    def visit(path, depth):
        nonlocal entries, volume
        if depth > MAX_DEPTH:
            raise MapError("depth_limit", 2)
        with _hold(path, _entry(path, "map")) as folder:
            with os.scandir(folder.fd if folder.fd is not None else path) as children:
                for child in children:
                    entries += 1
                    if entries > MAX_ENTRIES:
                        raise MapError("entry_limit", 2)
                    name = child.name
                    reason = exclusion(name, extra)
                    if reason:
                        excluded[reason] += 1
                        continue
                    if not safe_name(name):
                        raise MapError("unsafe_path", 2)
                    item = path / name
                    info = _entry(item, "map")
                    if stat.S_ISDIR(info.st_mode):
                        visit(item, depth + 1)
                        continue
                    size = regular(item).st_size
                    data = digest = None
                    if size <= MAX_FILE:
                        volume += size
                        if volume > MAX_BYTES:
                            raise MapError("volume_limit", 2)
                        data = read_file(item, size, folder)
                        if len(data) != size:
                            raise MapError("file_changed")
                        digest = sha256(data).hexdigest()
                        metrics["read"] += 1
                        metrics["hashed"] += 1
                        metrics["bytes"] += size
                    relative = item.relative_to(scope.root).as_posix()
                    files[relative] = (size, digest, data)
            folder.verify()

    visit(scope.root, 0)
    return dict(sorted(files.items())), dict(sorted(excluded.items()))
