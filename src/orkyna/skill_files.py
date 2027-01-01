"""Lecture locale à la demande, sans suivre les renvois d'une compétence."""

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path, PureWindowsPath
import stat
import unicodedata

from .output import OutputError, _entry, _hold
from .portable import skill_name
from .project import InvalidProject


MAX_HEADER = 16 * 1024
MAX_BODY = 256 * 1024
MAX_RESOURCE = 128 * 1024


def _safe(part: str) -> bool:
    return (bool(part) and not part.endswith((" ", "."))
            and not PureWindowsPath(part).is_reserved()
            and all(c.isprintable() and c not in '/\\:<>"|?*' for c in part))


def resource_parts(path: str) -> list[str]:
    parts = path.split("/")
    if (len(parts) < 2 or parts[0] not in ("references", "assets")
            or any(not _safe(s) or s.casefold() == "scripts" for s in parts)):
        raise InvalidProject("resource_denied")
    return parts


def _root(value) -> Path:
    raw = Path(value)
    if (not str(value).strip() or (raw.anchor and not raw.is_absolute())
            or PureWindowsPath(value).drive.startswith("\\\\")
            or any(not _safe(s) for s in raw.parts if s != raw.anchor)):
        raise InvalidProject("invalid_skills_root")
    path = Path.cwd() / raw
    for parent in reversed(path.parents):
        if not stat.S_ISDIR(_entry(parent, "skills").st_mode):
            raise InvalidProject("invalid_skills_root")
    return path


@contextmanager
def _directory(path):
    info = _entry(path, "skills")
    if not stat.S_ISDIR(info.st_mode):
        raise InvalidProject("unsafe_skill_path")
    with _hold(path, info) as folder:
        yield folder
        folder.verify()


def _match(folder, requested: str, *, skill=False):
    # Ne comparer que les noms d'entrées, sans stat ni ouverture des voisins.
    key = requested.casefold()
    found = None
    for entry in folder.entries():
        normalized = unicodedata.normalize("NFKC", entry)
        if normalized.casefold() == key:
            if found is not None or (normalized if skill else entry) != requested:
                raise InvalidProject("ambiguous_skill_path")
            found = entry
    return found


def _same(before, actual):
    if (not os.path.samestat(before, actual) or actual.st_nlink != 1
            or before.st_size != actual.st_size or before.st_mtime_ns != actual.st_mtime_ns
            or (os.name != "nt" and before.st_ctime_ns != actual.st_ctime_ns)):
        raise InvalidProject("skill_changed")


@contextmanager
def _file(folder, name):
    folder.verify()
    path = folder.path / name
    before = _entry(path, "skills")
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1:
        raise InvalidProject("unsafe_skill_path")
    flags = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
             | getattr(os, "O_NONBLOCK", 0))
    fd = os.open(folder.child(name), flags, dir_fd=folder.fd)
    with os.fdopen(fd, "rb") as stream:
        _same(before, os.fstat(fd))
        yield stream
        _same(before, os.fstat(fd))
        _same(before, _entry(path, "skills"))
        folder.verify()


def _header(stream) -> bytes:
    if stream.readline(9).removeprefix(b"\xef\xbb\xbf") not in (b"---\n", b"---\r\n"):
        raise InvalidProject("invalid_skill_header")
    header = bytearray()
    while True:
        line = stream.readline(MAX_HEADER - len(header) + 5)
        if line in (b"---", b"---\n", b"---\r\n"):
            return bytes(header)
        if not line:
            raise InvalidProject("invalid_skill_header")
        if len(header) + len(line) > MAX_HEADER:
            raise InvalidProject("skill_header_limit")
        header.extend(line)


def _text(stream, limit, kind):
    data = stream.read(limit + 1)
    if len(data) > limit:
        raise InvalidProject(f"{kind}_limit")
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise InvalidProject(f"{kind}_not_text") from None
    if any(ord(c) < 32 and c not in "\t\r\n" for c in text):
        raise InvalidProject(f"{kind}_not_text")
    return text


class _Source:
    def __init__(self, root, folder, stream):
        self._folder = folder
        self._stream = stream
        self.scope = tuple((d.identity.st_dev, d.identity.st_ino) for d in (root, folder))
        self.header = _header(stream)

    def body(self):
        text = _text(self._stream, MAX_BODY, "skill_body")
        if not text.strip():
            raise InvalidProject("empty_skill_body")
        return text

    def resource(self, path):
        parts = resource_parts(path)
        folder = self._folder
        with ExitStack() as stack:
            for part in parts[:-1]:
                if _match(folder, part) is None:
                    raise InvalidProject("resource_missing")
                folder = stack.enter_context(_directory(folder.path / part))
            if _match(folder, parts[-1]) is None:
                raise InvalidProject("resource_missing")
            with _file(folder, parts[-1]) as stream:
                return _text(stream, MAX_RESOURCE, "resource")


class LocalSkills:
    def __init__(self, root):
        self.root = root

    @contextmanager
    def open(self, name):
        if self.root is None:
            raise InvalidProject("skills_root_required")
        try:
            with _directory(_root(self.root)) as root:
                entry = _match(root, skill_name(name), skill=True)
                if entry is None:
                    yield None
                    return
                with _directory(root.path / entry) as folder:
                    if _match(folder, "SKILL.md") is None:
                        raise InvalidProject("skill_file_missing")
                    with _file(folder, "SKILL.md") as stream:
                        yield _Source(root, folder, stream)
                if _match(root, name, skill=True) != entry:
                    raise InvalidProject("skill_changed")
        except (OutputError, OSError, UnicodeError, RuntimeError):
            raise InvalidProject("unsafe_skill_path") from None
