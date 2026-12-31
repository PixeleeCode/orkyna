"""Publication exclusive d'un seul index dans un répertoire existant."""

from contextlib import contextmanager
import os
from secrets import token_hex

from ..output import _entry, _hold
from .api import MapError
from .files import MAX_INDEX, read_file, regular


def current(index):
    try:
        regular(index)
    except FileNotFoundError:
        raise MapError("index_missing") from None
    return read_file(index, MAX_INDEX)


def vacant(index):
    try:
        _entry(index, "map")
    except FileNotFoundError:
        return
    raise MapError("index_exists", 2)


@contextmanager
def _owned(folder, name, data):
    path = folder.path / name
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    folder.verify()
    try:
        fd = os.open(folder.child(name), flags, 0o600, dir_fd=folder.fd)
    except FileExistsError:
        raise MapError("index_busy") from None
    owned = os.fstat(fd)
    try:
        try:
            pending = memoryview(data)
            while pending:
                written = os.write(fd, pending)
                if written <= 0:
                    raise OSError("short_write")
                pending = pending[written:]
            os.fsync(fd)
        finally:
            os.close(fd)

        def verify():
            folder.verify()
            if not os.path.samestat(regular(path), owned):
                raise MapError("index_changed")
        yield verify
    finally:
        try:
            folder.verify()
            if os.path.samestat(_entry(path, "map"), owned):
                os.unlink(folder.child(name), dir_fd=folder.fd)
        except FileNotFoundError:
            pass


def publish(index, parent, previous, raw, guard, verify_sources):
    """Le verrou ne concerne que les constructeurs. Un lecteur ne le touche jamais."""
    guard()
    with _hold(index.parent, parent) as folder:
        with _owned(folder, index.name + ".lock", b"") as lock:
            stage = index.name + "." + token_hex(12) + ".tmp"
            guard()
            with _owned(folder, stage, raw) as staged:
                verify_sources()
                lock()
                staged()
                if read_file(index.parent / stage, MAX_INDEX, folder) != raw:
                    raise MapError("index_changed")
                if previous is None:
                    vacant(index)
                elif current(index) != previous:
                    raise MapError("index_changed")
                guard()
                lock()
                staged()
                source, target = folder.child(stage), folder.child(index.name)
                if previous is not None:
                    os.replace(source, target, src_dir_fd=folder.fd, dst_dir_fd=folder.fd)
                elif os.name == "nt":
                    os.rename(source, target)  # Windows refuse toute collision.
                else:
                    os.link(source, target, src_dir_fd=folder.fd, dst_dir_fd=folder.fd,
                            follow_symlinks=False)
