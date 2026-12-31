"""Adaptateurs de recette. L'arbre de travail naît dans un dossier jetable."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
from secrets import token_hex
import stat
from tempfile import TemporaryDirectory

from .format import decode, encode
from .model import (
    Change, Checkpoint, File, HistoryError, Position, Request, Snapshot, selection,
)
from .service import Guard


_FLAGS = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
_NEW = _FLAGS | os.O_WRONLY | os.O_CREAT | os.O_EXCL


def _entry(path: Path) -> os.stat_result:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise HistoryError("link")
    return info


def _directory(path: Path) -> tuple[int, ...]:
    ids = []
    for part in (*reversed(path.parents), path):
        info = _entry(part)
        if not stat.S_ISDIR(info.st_mode):
            raise HistoryError("not_directory")
        ids.extend((info.st_dev, info.st_ino))
    return tuple(ids)


def _regular(info: os.stat_result) -> None:
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or stat.S_IMODE(info.st_mode) & ~0o777):
        raise HistoryError("unsupported_file")


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    return (info.st_dev, info.st_ino, info.st_size, info.st_mode, info.st_mtime_ns, info.st_ctime_ns)


def _read(path: Path, limit: int | None = None) -> File:
    parent = _directory(path.parent)
    try:
        info = _entry(path)
    except FileNotFoundError:
        if parent != _directory(path.parent):
            raise HistoryError("directory_changed")
        return File(None, None, parent)
    _regular(info)
    if os.name == "nt" and path.resolve(strict=True) != path:
        raise HistoryError("ambiguous_path")
    if limit is not None and info.st_size > limit:
        raise HistoryError("file_limit")
    flags = _FLAGS | os.O_RDONLY | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    with os.fdopen(fd, "rb") as stream:
        if not os.path.samestat(info, os.fstat(fd)):
            raise HistoryError("file_changed")
        data = stream.read(info.st_size + 1)
    actual = _entry(path)
    _regular(actual)
    if len(data) != info.st_size or _stamp(actual) != _stamp(info) or parent != _directory(path.parent):
        raise HistoryError("file_changed")
    return File(data, stat.S_IMODE(info.st_mode), _stamp(info) + parent)


def _absent(path: Path) -> None:
    try:
        _entry(path)
    except FileNotFoundError:
        return
    raise HistoryError("occupied")


@contextmanager
def _stage(folder: Path, data: bytes, mode: int, guard: Guard):
    """Ne retirer qu'un temporaire créé par cette tentative et encore identifiable."""
    parent = _directory(folder)
    path = folder / (".pending-" + token_hex(24))
    guard()
    if parent != _directory(folder):
        raise HistoryError("directory_changed")
    fd = os.open(path, _NEW, 0o600)
    owned = os.fstat(fd)
    try:
        try:
            pending = memoryview(data)
            while pending:
                count = os.write(fd, pending)
                if count <= 0:
                    raise OSError("short_write")
                pending = pending[count:]
            if os.name != "nt":
                os.fchmod(fd, mode)
            os.fsync(fd)
        finally:
            os.close(fd)

        def verify():
            if parent != _directory(folder) or not os.path.samestat(owned, _entry(path)):
                raise HistoryError("stage_changed")
            if _read(path, len(data)).data != data:
                raise HistoryError("stage_changed")

        yield path, verify
    finally:
        try:
            if _directory(folder) == parent and os.path.samestat(owned, _entry(path)):
                _regular(_entry(path))
                path.unlink()
        except FileNotFoundError:
            pass


@dataclass(frozen=True)
class _LocalTree:
    root: Path
    anchor: tuple[int, ...]
    identity: str

    def validate(self):
        if _directory(self.root) != self.anchor:
            raise HistoryError("tree_replaced")

    def read(self, path: str, limit: int) -> File:
        selection((path,))
        self.validate()
        dest = self.root / path
        file = _read(dest, limit)
        if os.name == "nt" and dest.parent.resolve(strict=True) != dest.parent:
            raise HistoryError("ambiguous_path")
        if os.name == "nt" and file.mode is not None and not file.mode & stat.S_IWRITE:
            raise HistoryError("read_only_attribute")
        self.validate()
        return file

    def apply(self, change: Change, target: File, guard: Guard):
        dest = self.root / change.path

        def check_target():
            guard()
            current = self.read(change.path, change.current.size if change.current else 0)
            if current.state != change.current or current.stamp != change.stamp:
                raise HistoryError("target_changed")

        check_target()
        if change.effect == "delete" and target.data is None:
            dest.unlink()
            return
        if change.effect not in ("replace", "create") or target.data is None:
            raise HistoryError("unsupported_effect")
        with _stage(dest.parent, target.data, target.mode, check_target) as (temp, verify):
            if _read(temp).state != target.state:
                raise HistoryError("stage_changed")
            verify()
            check_target()
            if change.effect == "replace":
                os.replace(temp, dest)
            elif os.name == "nt":
                os.rename(temp, dest)  # Windows refuse une destination existante.
            else:
                # Création exclusive sans fenêtre de remplacement de la destination.
                os.link(temp, dest, follow_symlinks=False)
                if not os.path.samestat(_entry(temp), _entry(dest)):
                    raise HistoryError("target_changed")
                temp.unlink()


@contextmanager
def sandbox():
    """Seule fabrique publique d'arbre local. Aucun chemin d'entrée réel."""
    with TemporaryDirectory(prefix="Orkyna History ") as base:
        root = Path(base).absolute() / "work tree"
        root.mkdir(mode=0o700)
        yield _LocalTree(root, _directory(root), token_hex(24))


def _scope(at: Position) -> str:
    fields = (at.repository, at.worktree)
    # Nom court même sous un répertoire temporaire Windows profond.
    # Le manifeste et son empreinte intégrale font foi à la relecture.
    return sha256(repr(fields).encode()).hexdigest()[:32]


def _key(request: Request) -> str:
    return _scope(request.at) + "-" + sha256(request.identity.encode()).hexdigest()[:32] + ".point"


@contextmanager
def _locked(path: Path, create: bool, guard: Guard):
    parent = _directory(path.parent)
    try:
        info = _entry(path)
    except FileNotFoundError:
        if not create:
            raise HistoryError("missing_lock")
        guard()
        if _directory(path.parent) != parent:
            raise HistoryError("directory_changed")
        try:
            os.close(os.open(path, _NEW, 0o600))
        except FileExistsError:
            pass  # Une autre capture vient de créer le verrou.
        info = _entry(path)
    _regular(info)
    fd = os.open(path, _FLAGS | os.O_RDONLY)
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        actual = _entry(path)
        _regular(actual)
        if (_directory(path.parent) != parent or not os.path.samestat(info, actual)
                or not os.path.samestat(actual, os.fstat(fd))):
            raise HistoryError("lock_changed")

        def verify():
            guard()
            if _directory(path.parent) != parent:
                raise HistoryError("directory_changed")
            current = _entry(path)
            _regular(current)
            if not os.path.samestat(current, actual):
                raise HistoryError("lock_changed")

        yield verify
    finally:
        os.close(fd)  # Libère aussi le verrou en cas d'interruption.


class LocalStore:
    """Répertoire nommé explicitement à côté de l'arbre de recette."""

    def __init__(self, tree: _LocalTree, root: Path):
        selection((root.name,))
        if root.parent != tree.root.parent or root.name.casefold() == tree.root.name.casefold():
            raise HistoryError("overlapping_roots")
        self.tree_id = tree.identity
        self._tree = tree
        self.root = root
        self._anchor = None
        self._exists()

    def _exists(self) -> bool:
        self._tree.validate()
        try:
            anchor = _directory(self.root)
        except FileNotFoundError:
            if self._anchor is not None:
                raise HistoryError("store_removed")
            return False
        if anchor == self._tree.anchor or self._anchor not in (None, anchor):
            raise HistoryError("store_replaced")
        self._anchor = anchor
        return True

    def _load(self, path: Path) -> tuple[Checkpoint, Snapshot] | None:
        self._exists()
        raw = _read(path).data
        if raw is None:
            return None
        point, snapshot = decode(raw)
        if snapshot.tree != self.tree_id or path.name != _key(point.request):
            raise HistoryError("wrong_scope")
        return point, snapshot

    def get(self, request: Request) -> tuple[Checkpoint, Snapshot] | None:
        if not self._exists():
            return None
        found = self._load(self.root / _key(request))
        if found is not None and found[0].request != request:
            raise HistoryError("request_conflict")
        return found

    def points(self, at: Position) -> tuple[Checkpoint, ...]:
        if not self._exists():
            return ()
        result = []
        for path in sorted(self.root.iterdir()):
            if path.name.startswith(_scope(at) + "-") and path.name.endswith(".point"):
                found = self._load(path)
                if found is not None and found[0].request.at == at:
                    result.append(found[0])
        return tuple(result)

    @contextmanager
    def exclusive(self, guard: Guard, *, create: bool):
        if not self._exists():
            if not create:
                raise HistoryError("missing_store")
            guard()
            self.root.mkdir(mode=0o700, exist_ok=True)
            self._exists()
        with _locked(self.root / ".lock", create, guard) as verify:
            self._exists()
            yield verify

    def publish(self, snapshot: Snapshot, guard: Guard, ready: Guard):
        if self.get(snapshot.request) is not None:
            raise HistoryError("request_conflict")
        used = 0
        for path in self.root.iterdir():
            if path.name.endswith(".point"):
                found = self._load(path)
                if found is None:
                    raise HistoryError("storage_changed")
                used += found[1].size
        if used + snapshot.size > snapshot.request.limits.total:
            raise HistoryError("total_limit")
        point, raw = encode(snapshot)
        dest = self.root / _key(snapshot.request)
        self._exists()
        with _stage(self.root, raw, 0o600, guard) as (temp, verify):
            if decode(_read(temp).data) != (point, snapshot):
                raise HistoryError("stage_changed")
            ready()
            self._exists()
            verify()
            _absent(dest)
            os.rename(temp, dest)

    def consume(self, identity: str, guard: Guard):
        self._exists()
        dest = self.root / ("used-" + sha256(identity.encode()).hexdigest())
        try:
            _entry(dest)
        except FileNotFoundError:
            pass
        else:
            raise HistoryError("already_used")
        guard()
        self._exists()
        try:
            os.close(os.open(dest, _NEW, 0o600))
        except FileExistsError as error:
            raise HistoryError("already_used") from error
