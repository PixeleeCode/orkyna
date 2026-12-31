"""Portée, preuves et décisions de History, sans accès disque."""

from dataclasses import dataclass, field
from datetime import datetime
from hashlib import sha256
from pathlib import PureWindowsPath
import re
from unicodedata import normalize

from ..core import require_text, utc


class HistoryError(ValueError):
    """Refus explicable sans divulguer le contenu ou la racine."""


def selection(paths: tuple[str, ...]) -> None:
    if type(paths) is not tuple or not paths:
        raise HistoryError("empty_selection")
    seen = set()
    for path in paths:
        require_text(path, "path")
        parts = path.split("/")
        if (path != normalize("NFC", path) or path.casefold() in seen
                or re.search(r'[\\:*?"<>|\x00-\x1f]', path)
                or any(not part or part.endswith((" ", "."))
                       or part.casefold() == ".git" or PureWindowsPath(part).is_reserved()
                       for part in parts)):
            raise HistoryError("invalid_path")
        seen.add(path.casefold())
    for name in seen:
        if any(parent.as_posix() in seen for parent in PureWindowsPath(name).parents):
            raise HistoryError("overlapping_paths")


@dataclass(frozen=True)
class Position:
    repository: str
    worktree: str
    branch: str
    revision: str

    def __post_init__(self):
        for name in ("repository", "worktree", "branch", "revision"):
            require_text(getattr(self, name), name)


@dataclass(frozen=True)
class Limits:
    file: int
    capture: int
    total: int

    def __post_init__(self):
        if any(type(n) is not int or n < 0 for n in (self.file, self.capture, self.total)):
            raise HistoryError("invalid_limits")


@dataclass(frozen=True)
class Request:
    identity: str
    at: Position
    required: tuple[str, ...]
    limits: Limits
    optional: tuple[str, ...] = ()
    excluded: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    before: "Checkpoint | None" = None
    renames: tuple[tuple[str, str], ...] = ()

    @property
    def paths(self) -> tuple[str, ...]:
        return self.required + self.optional

    @property
    def phase(self) -> str:
        return "before" if self.before is None else "after"

    def __post_init__(self):
        require_text(self.identity, "identity")
        if not isinstance(self.at, Position) or not isinstance(self.limits, Limits):
            raise HistoryError("invalid_request")
        if type(self.required) is not tuple or type(self.optional) is not tuple:
            raise HistoryError("invalid_selection")
        selection(self.paths)
        for group in (self.excluded, self.absent):
            if (type(group) is not tuple or len(set(group)) != len(group)
                    or not set(group) <= set(self.paths)):
                raise HistoryError("invalid_selection")
        if set(self.absent) & set(self.excluded):
            raise HistoryError("invalid_absence")
        if self.before is not None:
            if not isinstance(self.before, Checkpoint):
                raise HistoryError("wrong_origin")
            start = self.before.request
            if (start.before is not None or self.identity == start.identity
                    or self.at.repository != start.at.repository
                    or self.at.worktree != start.at.worktree or self.at.branch != start.at.branch
                    or self.required != start.required or self.optional != start.optional
                    or self.excluded != start.excluded):
                raise HistoryError("wrong_origin")
        if type(self.renames) is not tuple:
            raise HistoryError("invalid_rename")
        named = set()
        for pair in self.renames:
            if (self.before is None or type(pair) is not tuple or len(pair) != 2
                    or len(set(pair)) != 2 or not set(pair) <= set(self.paths) - named):
                raise HistoryError("invalid_rename")
            named.update(pair)


@dataclass(frozen=True)
class Checkpoint:
    request: Request
    digest: str

    def __post_init__(self):
        if (not isinstance(self.request, Request) or not isinstance(self.digest, str)
                or not re.fullmatch("[0-9a-f]{64}", self.digest)):
            raise HistoryError("invalid_checkpoint")


@dataclass(frozen=True)
class Access:
    operation: str
    at: Position
    paths: tuple[str, ...] = ()
    subject: Request | Checkpoint | None = None
    plan_id: str | None = None


@dataclass(frozen=True)
class Grant:
    access: Access
    allowed: bool
    mandate: str
    expires: datetime
    mode: str = "mentor"


def check(access: Access, grant: Grant | None, now: datetime) -> Grant:
    """L'autorité doit avoir contrôlé la position et l'effet précis demandés."""
    if (not isinstance(grant, Grant) or grant.access != access or grant.allowed is not True
            or not isinstance(grant.mandate, str) or not grant.mandate.strip()
            or grant.mode not in ("mentor", "sandbox")
            or (access.operation in ("history.capture", "history.restore") and grant.mode != "sandbox")
            or not isinstance(grant.expires, datetime) or grant.expires.utcoffset() is None
            or utc(now) >= utc(grant.expires)):
        raise PermissionError("history_denied")
    return grant


@dataclass(frozen=True)
class State:
    size: int
    sha256: str
    mode: int


@dataclass(frozen=True)
class File:
    # None désigne une absence constatée, distincte du fichier vide.
    data: bytes | None = field(repr=False)
    mode: int | None
    # Pour un fichier présent, le premier couple identifie l'objet physique.
    stamp: tuple[int, ...]

    @property
    def state(self) -> State | None:
        if self.data is None:
            return None
        return State(len(self.data), sha256(self.data).hexdigest(), self.mode)


@dataclass(frozen=True)
class Omission:
    path: str
    reason: str


@dataclass(frozen=True)
class Snapshot:
    request: Request
    tree: str
    created: datetime
    files: tuple[tuple[str, File], ...]
    omissions: tuple[Omission, ...]

    @property
    def size(self) -> int:
        return sum(len(file.data or b"") for _, file in self.files)

    @property
    def covered(self) -> tuple[str, ...]:
        return tuple(path for path, _ in self.files if path in self.request.required)

    def validate(self) -> None:
        req = self.request
        files = dict(self.files)
        skipped = {item.path: item.reason for item in self.omissions}
        if (self.covered != req.required or len(files) != len(self.files)
                or len(skipped) != len(self.omissions) or set(files) & set(skipped)
                or set(files) | set(skipped) != set(req.paths)
                or {p for p, reason in skipped.items() if reason == "excluded"} != set(req.excluded)
                or any(reason not in ("excluded", "unreadable", "unexpected_presence",
                                      "undeclared_absence") for reason in skipped.values())):
            raise HistoryError("invalid_coverage")
        identities = set()
        for path, file in self.files:
            if (len(file.stamp) < 2 or any(type(n) is not int for n in file.stamp)
                    or (file.data is None) != (path in req.absent)
                    or (file.data is None and file.mode is not None)
                    or (file.data is not None and (type(file.mode) is not int
                                                   or not 0 <= file.mode <= 0o777))):
                raise HistoryError("invalid_state")
            if file.data is not None:
                identity = file.stamp[:2]
                if identity in identities:
                    raise HistoryError("duplicate_file")
                identities.add(identity)
            if len(file.data or b"") > req.limits.file:
                raise HistoryError("file_limit")
        if self.size > req.limits.capture:
            raise HistoryError("capture_limit")


@dataclass(frozen=True)
class Result:
    success: bool
    complete: bool
    covered: tuple[str, ...]
    omissions: tuple[Omission, ...]
    checkpoint: Checkpoint | None = None
    reason: str | None = None
    uncovered: tuple[str, ...] = ()
    risk: str | None = None


@dataclass(frozen=True)
class Difference:
    path: str
    kind: str
    destination: str | None = None


def compare_files(start: Snapshot, end: Snapshot) -> tuple[Difference, ...]:
    old, new = dict(start.files), dict(end.files)
    changes = {}
    for path in end.request.paths:
        if path not in old or path not in new:
            kind = "omitted"
        elif old[path].state == new[path].state:
            kind = "unchanged"
        elif old[path].data is None:
            kind = "added"
        elif new[path].data is None:
            kind = "missing"
        else:
            kind = "modified"
        changes[path] = Difference(path, kind)
    for src, dst in end.request.renames:
        if (changes[src].kind != "missing" or changes[dst].kind != "added"
                or old[src].state != new[dst].state):
            raise HistoryError("unproven_rename")
        changes[src] = Difference(src, "renamed", dst)
        del changes[dst]
    return tuple(changes.values())


@dataclass(frozen=True)
class Change:
    path: str
    current: State | None
    target: State | None
    effect: str
    stamp: tuple[int, ...] = field(repr=False)


def propose(path: str, current: File, before: File, after: File) -> Change:
    if current != after:
        effect = "conflict"
    elif current.state == before.state:
        effect = "keep"
    elif current.data is None:
        effect = "create"
    elif before.data is None:
        effect = "delete"
    else:
        effect = "replace"
    return Change(path, current.state, before.state, effect, current.stamp)


@dataclass(frozen=True)
class Plan:
    identity: str
    after: Checkpoint
    mandate: str
    changes: tuple[Change, ...]

    def __post_init__(self):
        require_text(self.identity, "plan")
        if type(self.changes) is not tuple:
            raise HistoryError("invalid_plan")
        selection(self.paths)

    @property
    def paths(self) -> tuple[str, ...]:
        return tuple(item.path for item in self.changes)


@dataclass(frozen=True)
class Confirmation:
    plan: Plan
    paths: tuple[str, ...]


@dataclass(frozen=True)
class Outcome:
    applied: tuple[str, ...]
    intact: tuple[str, ...]
    uncertain: tuple[str, ...]
    reason: str | None = None
