"""Comparaison en lecture seule et livraison d'un ensemble de candidats."""

from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from functools import cache
import os
from pathlib import Path, PureWindowsPath
from secrets import token_hex
import stat


class OutputError(ValueError):
    """Diagnostic de sortie sans chemin absolu ni contenu de fichier."""


def _entry(path: Path, logical: str) -> os.stat_result:
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OutputError(f"{logical} — lien de sortie interdit")
    return info


def _destination(
    root: Path, out: str, files: dict[str, bytes], *, new_tree: bool = False, portable: bool = False,
) -> tuple[Path, Path, os.stat_result]:
    """Valider les emplacements finaux avant de consulter la destination."""
    if not out.strip() or PureWindowsPath(out).drive.startswith("\\\\"):
        raise OutputError("--out — chemin local explicite requis")
    path = Path(os.path.abspath(root / out))
    parts = {part.casefold() for part in path.parts}
    protected = {
        ".git", ".github", ".codex", ".copilot", ".agents", ".claude",
        ".vscode", ".vscode-insiders", "github-copilot",
    }
    sources = ("src", "catalog", "examples", "tests", "docs")
    if (parts & protected or {"user", "prompts"} <= parts or root.is_relative_to(path)
            or any(path.is_relative_to(root / name) for name in sources)):
        raise OutputError("--out — emplacement protégé")
    homes = [
        Path(os.path.abspath(os.environ[key]))
        for key in ("CODEX_HOME", "COPILOT_HOME") if os.environ.get(key)
    ]
    if new_tree or portable:
        # Refuser les traversées avant toute création, y compris derrière un lien.
        raw = Path(out)
        if (any(part.endswith((" ", ".")) for part in raw.parts)
                or (raw.anchor and not raw.is_absolute())
                or (os.name != "nt" and "\\" in out)
                or any(ord(char) < 32 or char in '<>"|?*' for char in out)):
            raise OutputError("--out — chemin ambigu")
        if parts & {*sources, "site-packages", "dist-packages", "__pycache__", ".venv", "_sample"}:
            raise OutputError("--out — emplacement protégé")
        if any(path.is_relative_to(home) or home.is_relative_to(path) for home in homes):
            raise OutputError("--out — emplacement client protégé")
    if portable and parts & {
        ".config", ".env", "config.toml", "orkyna.toml", "profiles.toml", "settings.json",
        "pyproject.toml", "mcp.json", "agents.md", "copilot-instructions.md",
    }:
        raise OutputError("--out — configuration protégée")
    for name in files:
        relative = Path(name)
        if relative.anchor or len(relative.parts) != 2 or ".." in relative.parts:
            raise OutputError("--out — chemin de profil invalide")
        dest = path / relative
        if any(dest.is_relative_to(home) or home.is_relative_to(dest.parent) for home in homes):
            raise OutputError(f"--out — {name} — emplacement client protégé")

    for part in path.parts[1:]:
        if part.endswith((" ", ".")) or ":" in part or PureWindowsPath(part).is_reserved():
            raise OutputError("--out — composant de chemin ambigu")

    parent = Path(path.anchor)
    info = _entry(parent, "--out")
    for part in path.parts[1:]:
        candidate = parent / part
        try:
            info = _entry(candidate, "--out")
        except FileNotFoundError:
            break
        if not stat.S_ISDIR(info.st_mode):
            raise OutputError("--out — répertoire requis")
        parent = candidate
    if parent.resolve(strict=True) != parent:
        raise OutputError("--out — chemin ambigu")
    if new_tree:
        if path == parent:
            raise OutputError("--out — destination déjà existante")
        if parent != path.parent:
            raise OutputError("--out — le répertoire parent doit exister")
    return path, parent, info


@cache
def _windows_api():
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    return kernel


@contextmanager
def _windows_directory(path: Path):
    # CreateFileW ouvre le répertoire lui-même, sans suivre un point de réanalyse.
    # Autoriser les créations dans le dossier, sans FILE_SHARE_DELETE qui
    # permettrait son retrait ou son renommage pendant l'opération.
    import ctypes

    kernel = _windows_api()
    flags = 0x02000000 | 0x00200000  # BACKUP_SEMANTICS | OPEN_REPARSE_POINT
    # Un accès nul permettrait encore le retrait du dossier malgré le partage.
    traverse, share_read_write, open_existing = 0x20, 1 | 2, 3
    handle = kernel.CreateFileW(str(path), traverse, share_read_write, None, open_existing, flags, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        _entry(path, "--out")
        yield
    finally:
        kernel.CloseHandle(handle)


@dataclass(frozen=True)
class _Directory:
    path: Path
    fd: int | None
    identity: os.stat_result

    def entries(self) -> list[str]:
        return os.listdir(self.fd if self.fd is not None else self.path)

    def child(self, name: str) -> Path:
        # POSIX résout un seul composant par rapport au descripteur déjà ouvert.
        return self.path / name if self.fd is None else Path(name)

    def verify(self) -> None:
        if not os.path.samestat(_entry(self.path, "--out"), self.identity):
            raise OutputError("--out — répertoire remplacé")
        if self.fd is not None and not os.path.samestat(os.fstat(self.fd), self.identity):
            raise OutputError("--out — répertoire remplacé")


@contextmanager
def _hold(path: Path, expected: os.stat_result):
    """Garder la même identité de répertoire jusqu'à la fin de l'opération."""
    with ExitStack() as stack:
        fd = None
        if os.name == "nt":
            for folder in (*reversed(path.parents), path):
                stack.enter_context(_windows_directory(folder))
        else:
            for part in path.parts:
                fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
                stack.callback(os.close, fd)
        directory = _Directory(path, fd, expected)
        directory.verify()
        yield directory


def _same_contents(folder: _Directory, name: str, info: os.stat_result, content: bytes) -> bool:
    if info.st_size != len(content):
        return False
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(folder.child(name), flags, dir_fd=folder.fd)
    with os.fdopen(fd, "rb") as stream:
        return os.path.samestat(os.fstat(fd), info) and stream.read(len(content) + 1) == content


def _differences(
    root: _Directory, files: dict[str, bytes], scope: str, *, portable: bool = False,
) -> list[str]:
    missing = set(files)
    differences = []
    directories = {name.split("/")[0] for name in files}
    for client in root.entries():
        if scope != "both" and client.casefold() != scope:
            continue
        path = root.path / client
        logical = "--out" if portable and client not in directories else client
        info = _entry(path, logical)
        if client not in directories or not stat.S_ISDIR(info.st_mode):
            differences.append(f"inattendu — {logical}")
            continue
        with _hold(path, info) as folder:
            for item in folder.entries():
                name = f"{client}/{item}"
                logical = client if portable and name not in files else name
                info = _entry(path / item, logical)
                if name not in files:
                    differences.append(f"inattendu — {logical}")
                    continue
                missing.remove(name)
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise OutputError(f"{name} — fichier ordinaire unique requis")
                if not _same_contents(folder, item, info, files[name]):
                    differences.append(f"modifié — {name}")
    return sorted(differences + [f"manquant — {name}" for name in missing])


def _move(stage: _Directory, destination: _Directory, name: str) -> None:
    stage.verify()
    destination.verify()
    try:
        _entry(destination.path / name, "--out")
    except FileNotFoundError:
        pass
    else:
        raise OutputError("--out — entrée apparue pendant la livraison")
    if os.name == "nt":
        stage.child(name).rename(destination.child(name))
    else:
        os.rename(name, name, src_dir_fd=stage.fd, dst_dir_fd=destination.fd)


def _cleanup(
    owned: dict[Path, os.stat_result], roots: dict[Path, os.stat_result],
    delivered: dict[Path, bytes],
) -> None:
    """Ne retirer que les entrées identifiées, jamais un arbre entier."""
    failed = False
    for path, saved in reversed(owned.items()):
        try:
            parent = roots.get(path.parent) or owned[path.parent]
            with _hold(path.parent, parent) as folder:
                actual = _entry(path, "--out")
                if not os.path.samestat(actual, saved):
                    raise OutputError("entrée remplacée")
                if stat.S_ISDIR(saved.st_mode):
                    os.rmdir(folder.child(path.name), dir_fd=folder.fd)
                else:
                    if actual.st_nlink != 1:
                        raise OutputError("lien physique")
                    if path in delivered and not _same_contents(folder, path.name, actual, delivered[path]):
                        raise OutputError("fichier modifié")
                    os.unlink(folder.child(path.name), dir_fd=folder.fd)
        except FileNotFoundError:
            continue
        except (OSError, OutputError):
            failed = True
    if failed:
        raise OutputError("--out — nettoyage incomplet, vérifier la destination avant de réessayer")


def _stage_file(
    base: Path, dest: Path, content: bytes, base_info: os.stat_result,
    owned: dict[Path, os.stat_result], delivered: dict[Path, bytes] | None = None,
) -> None:
    current = base
    for part in dest.parent.relative_to(base).parts:
        child = current / part
        if child not in owned:
            with _hold(current, base_info if current == base else owned[current]) as folder:
                os.mkdir(folder.child(part), 0o700, dir_fd=folder.fd)
                owned[child] = _entry(child, "--out")
        current = child
    with _hold(dest.parent, owned[dest.parent]) as folder:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
        fd = os.open(folder.child(dest.name), flags, 0o600, dir_fd=folder.fd)
        try:
            owned[dest] = os.fstat(fd)
            pending = memoryview(content)
            while pending:
                written = os.write(fd, pending)
                if not written:
                    raise OSError("écriture interrompue")
                pending = pending[written:]
        except (OSError, KeyboardInterrupt):
            if delivered is not None and dest in owned:
                # Une écriture interrompue peut avoir livré seulement un préfixe.
                delivered[dest] = content[:os.fstat(fd).st_size]
            raise
        else:
            if delivered is not None:
                delivered[dest] = content
        finally:
            os.close(fd)


def create_tree(root: Path, out: str, files: dict[str, bytes], package: Path | None) -> None:
    """Réserver exclusivement une destination neuve et y déposer un arbre fixe."""
    path, parent, info = _destination(root, out, {}, new_tree=True)
    if package is not None and path.is_relative_to(package):
        raise OutputError("--out — emplacement du paquet protégé")
    if not files or any(Path(name).anchor or ".." in Path(name).parts for name in files):
        raise OutputError("Chemin de ressource invalide.")
    owned = {}
    delivered = {}
    with _hold(parent, info) as directory:
        try:
            # mkdir exclusif même si un tiers crée un répertoire vide entre-temps.
            # Un renommage POSIX ordinaire remplacerait ce répertoire.
            for name, content in files.items():
                _stage_file(parent, path / name, content, info, owned, delivered)
            for entry, saved in owned.items():
                actual = _entry(entry, "--out")
                if not os.path.samestat(actual, saved):
                    raise OutputError("--out — entrée remplacée")
                if stat.S_ISDIR(saved.st_mode):
                    with _hold(entry, saved) as folder:
                        if set(folder.entries()) != {p.name for p in owned if p.parent == entry}:
                            raise OutputError("--out — contenu inattendu")
                else:
                    with _hold(entry.parent, owned[entry.parent]) as folder:
                        if actual.st_nlink != 1 or not _same_contents(
                            folder, entry.name, actual, delivered[entry],
                        ):
                            raise OutputError("--out — fichier modifié")
            directory.verify()
        except (OSError, OutputError, KeyboardInterrupt):
            _cleanup(owned, {parent: info}, delivered)
            raise


def _publish(path: Path, parent: _Directory, files: dict[str, bytes]) -> None:
    # Le dossier temporaire reste privé et sur le même volume que la destination.
    new = path != parent.path
    base = parent.path if new else path.parent
    stage = base / f".orkyna-{token_hex(12)}"
    bundle = stage / path.relative_to(base) if new else stage
    roots = {base: _entry(base, "--out"), parent.path: parent.identity}
    owned = {}
    delivered = {}
    try:
        for name, content in files.items():
            dest = bundle / name
            _stage_file(base, dest, content, roots[base], owned)

        # Un seul renommage pour une destination neuve. Conserver un répertoire
        # vide préexistant et y livrer ses sous-dossiers un à un.
        names = [path.relative_to(base).parts[0]] if new else sorted({Path(n).parts[0] for n in files})
        with _hold(stage, owned[stage]) as source:
            for name in names:
                child = stage / name
                if not os.path.samestat(_entry(child, "--out"), owned[child]):
                    raise OutputError("--out — dossier préparé remplacé")
                _move(source, parent, name)
                for entry in list(owned):
                    if entry.is_relative_to(child):
                        moved = parent.path / entry.relative_to(stage)
                        owned[moved] = owned.pop(entry)
                        if stat.S_ISREG(owned[moved].st_mode):
                            delivered[moved] = files[moved.relative_to(path).as_posix()]
                parent.verify()
        # Publication réussie. Seule l'enveloppe temporaire reste à retirer.
        owned = {stage: owned[stage]}
    finally:
        _cleanup(owned, roots, delivered)


def deliver(
    root: Path, out: str, files: dict[str, bytes], target: str, check: bool, *, portable: bool = False,
) -> list[str]:
    path, parent, info = _destination(root, out, files, portable=portable)
    with _hold(parent, info) as directory:
        if path == parent:
            if check:
                return _differences(directory, files, target, portable=portable)
            if directory.entries():
                changes = _differences(directory, files, "both", portable=portable)
                if changes:
                    raise OutputError(
                        "\n".join(changes) + "\nConflit — choisir une nouvelle destination --out."
                    )
                return []
        elif check:
            return [f"manquant — {name}" for name in sorted(files)]

        _publish(path, directory, files)
        return []
