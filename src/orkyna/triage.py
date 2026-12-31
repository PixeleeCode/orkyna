"""Décision de triage commune à toutes les sources."""

from .core import IncompleteIssue, Issue, IssueReader, require_text


class KeyMismatch(ValueError):
    """La réponse reçue concerne une autre clé."""


def check_key(requested: str, received: str) -> None:
    if received != requested:
        raise KeyMismatch("La réponse ne correspond pas à la clé demandée.")


def triage(key: str, reader: IssueReader) -> dict[str, str | bool]:
    require_text(key, "clé demandée")
    try:
        issue = reader.read(key)
    except IncompleteIssue as error:
        check_key(key, error.key)
        raise
    if not isinstance(issue, Issue):
        raise ValueError("Un seul ticket complet est requis.")
    check_key(key, issue.key)
    return {
        "key": issue.key,
        "kind": issue.kind,
        "title": issue.title,
        "source": issue.source,
        "write_allowed": False,
    }
