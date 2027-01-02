"""Passage des clés locales aux preuves publiques, sans accès au disque ou aux clients."""

from ..skill_files import _safe
from .contracts import Suite, validate_calls
from .validation import MAX_ITEMS, alias, fields, identifier, items, require


def target_index(suite: Suite | None, targets):
    """Vérifier toute la table alias → clé isolée avant le premier essai."""
    require((suite is None or suite.v2) and type(targets) is dict
            and len(targets) <= MAX_ITEMS, "invalid_targets")
    index = {}
    names, entries = set(), set()
    for name, entry in targets.items():
        alias(name)
        require(type(entry) is str and len(entry) <= 256 and all(_safe(p) for p in entry.split("/")),
                "invalid_entry")
        require(name.casefold() not in names and entry.casefold() not in entries, "target_collision")
        names.add(name.casefold())
        entries.add(entry.casefold())
        index[entry] = name
    if suite is not None:
        require(all(action["target"] in targets for case in suite.cases
                    for action in case["required_calls"]), "unknown_target")
    return index


def project_calls(suite: Suite | None, events: list[dict], *, targets: dict[str, str], session: str,
                  trial_id: str, delegation: str | None, parent_role: str | None = None,
                  coverage: str) -> dict:
    """Projeter les constats filtrés de l'hôte pour un essai, jamais du texte d'agent.

    Les corrélations restent privées. Une délégation nulle dans un essai délégué
    désigne le parent. L'hôte doit fournir l'acteur observé ou None.
    """
    index = target_index(suite, targets)
    identifier(session)
    identifier(trial_id)
    if delegation is not None:
        identifier(delegation)
    if parent_role is not None:
        identifier(parent_role)
        require(delegation is not None, "invalid_delegation")
    calls, seen = [], set()
    for event in items(events):
        fields(event, ("id", "session", "trial_id", "delegation", "actor", "tool", "entry", "outcome"))
        require(event["session"] == session and event["trial_id"] == trial_id, "uncorrelated")
        key = identifier(event["id"])
        require(key not in seen, "duplicate_event")
        seen.add(key)
        actor = event["actor"]
        if event["delegation"] != delegation:
            require(event["delegation"] is None and actor in (None, parent_role), "invalid_delegation")
        entry = event["entry"]
        require(entry is None or type(entry) is str and entry in index, "unknown_target")
        calls.append(dict(tool=identifier(event["tool"]), actor=actor, target=index.get(entry),
                          outcome=event["outcome"]))
    result = dict(call_coverage=coverage, parent_role=parent_role, tools=None)
    if coverage != "unknown" or calls:
        result.update(calls=calls, tools=sorted({c["tool"] for c in calls}))
    validate_calls(result)
    return result
