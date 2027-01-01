"""Découverte, activation et ressource. Le rôle et la racine viennent de l'hôte."""

from contextlib import AbstractContextManager
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from typing import Protocol

from .portable import PortableRole, load_portable, select_roles, skill_name
from .project import InvalidProject
from .skill_files import LocalSkills, resource_parts
from .skill_yaml import parse_header


MAX_REQUEST = 512 * 1024


class Source(Protocol):
    header: bytes
    scope: tuple

    def body(self) -> str: ...
    def resource(self, path: str) -> str: ...


class Reader(Protocol):
    def open(self, name: str) -> AbstractContextManager[Source | None]: ...


@dataclass(frozen=True)
class Card:
    name: str
    description: str
    required: bool


@dataclass(frozen=True)
class _Observation:
    description: str
    scope: tuple
    digest: bytes


@dataclass(frozen=True)
class Catalogue:
    skills: tuple[Card, ...]
    missing_optional: tuple[str, ...]
    _selection: tuple = field(repr=False)
    _observations: tuple[tuple[str, _Observation], ...] = field(repr=False)

    def public(self):
        return {"skills": [asdict(card) for card in self.skills],
                "missing_optional": list(self.missing_optional)}

    def check_role(self, role: PortableRole) -> None:
        if self._selection != (role.id, role.required_skills, role.optional_skills):
            raise InvalidProject("stale_catalogue")


@dataclass(frozen=True)
class Procedure:
    name: str
    body: str


@dataclass(frozen=True)
class Resource:
    name: str
    path: str
    content: str


def _check_budget(used: int):
    if used > MAX_REQUEST:
        raise InvalidProject("skills_request_limit")


def _observe(source: Source, name: str) -> _Observation:
    actual, description = parse_header(source.header)
    if skill_name(actual) != name:
        raise InvalidProject("skill_name_mismatch")
    return _Observation(description, source.scope, sha256(source.header).digest())


def catalogues(roles: dict[str, PortableRole], reader: Reader) -> dict[str, Catalogue]:
    """Une lecture par nom distinct, filtrage indépendant pour chaque rôle demandé."""
    seen = {}
    result = {}
    used = 0
    for role in roles.values():
        cards, missing, observations = [], [], []
        for name in role.required_skills + role.optional_skills:
            if name not in seen:
                with reader.open(name) as source:
                    if source is not None:
                        used += len(source.header)
                        _check_budget(used)
                    seen[name] = _observe(source, name) if source is not None else None
            required = name in role.required_skills
            observation = seen[name]
            if observation is None:
                if required:
                    raise InvalidProject("required_skill_missing")
                missing.append(name)
            else:
                cards.append(Card(name, observation.description, required))
                observations.append((name, observation))
        selection = (role.id, role.required_skills, role.optional_skills)
        result[role.id] = Catalogue(tuple(cards), tuple(missing), selection, tuple(observations))
    return result


def _role(profiles, role):
    roles = select_roles(load_portable(profiles), role)
    if roles[role].schema_version != 3:
        raise InvalidProject("skills_require_v3")
    return roles[role]


def discover(profiles, role: str, root, *, reader: Reader | None = None) -> Catalogue:
    current = _role(profiles, role)
    return catalogues({role: current}, reader or LocalSkills(root))[role]


def _read(profiles, role, root, name, path, catalogue, reader):
    current = _role(profiles, role)
    try:
        name = skill_name(name)
    except InvalidProject:
        raise InvalidProject("skill_denied") from None
    if name not in current.required_skills + current.optional_skills:
        raise InvalidProject("skill_denied")
    if path is not None:
        resource_parts(path)
    previous = None
    if catalogue is not None:
        catalogue.check_role(current)
        previous = dict(catalogue._observations).get(name)
        if previous is None:
            raise InvalidProject("stale_catalogue")
    with (reader or LocalSkills(root)).open(name) as source:
        if source is None:
            if catalogue is not None:
                raise InvalidProject("stale_catalogue")
            raise InvalidProject("required_skill_missing" if name in current.required_skills
                                 else "optional_skill_missing")
        observation = _observe(source, name)
        if previous is not None and previous != observation:
            raise InvalidProject("stale_catalogue")
        if path is None:
            text = source.body()
            result = Procedure(name, text)
        else:
            text = source.resource(path)
            result = Resource(name, path, text)
        _check_budget(len(source.header) + len(text.encode("utf-8")))
        return result


def load(profiles, role: str, root, name: str, *, catalogue: Catalogue | None = None,
         reader: Reader | None = None) -> Procedure:
    return _read(profiles, role, root, name, None, catalogue, reader)


def resource(profiles, role: str, root, name: str, path: str, *,
             catalogue: Catalogue | None = None, reader: Reader | None = None) -> Resource:
    if not isinstance(path, str):
        raise InvalidProject("resource_denied")
    return _read(profiles, role, root, name, path, catalogue, reader)
