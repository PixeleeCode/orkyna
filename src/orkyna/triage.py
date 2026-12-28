"""Décision de triage commune à toutes les sources."""

from .core import Issue, IssueReader, require_text


class KeyMismatch(ValueError):
    """La réponse reçue concerne une autre clé."""


def triage(key: str, reader: IssueReader) -> dict[str, str | bool]:
    require_text(key, "clé demandée")
    issue = reader.read(key)
    if not isinstance(issue, Issue):
        raise ValueError("Un seul ticket complet est requis.")
    if issue.key != key:
        raise KeyMismatch("La réponse ne correspond pas à la clé demandée.")
    return {
        "key": issue.key,
        "kind": issue.kind,
        "title": issue.title,
        "source": issue.source,
        "write_allowed": False,
    }
