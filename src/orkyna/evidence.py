"""Utilisation d'une observation en mémoire, sans stockage ni nouvel octroi."""

from datetime import datetime, timedelta

from .core import IssueObserver, LocalSource, Observation, ReadError, require_text, utc
from .policy import READ, Decision
from .triage import check_key


def _fresh(proof: Observation, now: datetime, max_age: timedelta) -> bool:
    try:
        now = utc(now)
    except ReadError:
        return False
    # Une lecture récente ne rajeunit jamais une observation amont plus ancienne.
    origin = proof.observed_at or proof.read_at
    return origin <= proof.read_at <= now and now - origin < max_age


def _authorized_source(decision: Decision) -> LocalSource | None:
    """Reconstituer la source validée par le projet sans consulter le disque."""
    if not decision.allowed or decision.operation != READ:
        return None
    root = decision.context.root
    response = decision.relative_response
    if not root.is_absolute() or response is None:
        return None
    if not response.parts or response.anchor or ".." in response.parts:
        return None
    return LocalSource(decision.context.project, decision.context.reader, root / response)


def check_reader(decision: Decision, reader: IssueObserver) -> None:
    """Vérifier la cible du lecteur avant toute consultation ou réutilisation."""
    expected = _authorized_source(decision)
    if expected is None:
        raise ReadError("read_denied")
    describe = getattr(reader, "local_source", None)
    actual = describe() if callable(describe) else None
    if not isinstance(actual, LocalSource) or actual != expected:
        raise ReadError("invalid_provenance")


def _local_read(proof: Observation, decision: Decision) -> bool:
    source = _authorized_source(decision)
    return (
        source is not None and isinstance(proof, Observation) and proof.source_path == source.path
        and proof.operation == READ and proof.source_kind == "local_file"
        and proof.project == source.project and proof.reader == source.reader
    )


def reusable(
    decision: Decision, key: str, proof: Observation, *, now: datetime,
    max_age: timedelta, require_complete: bool = True,
) -> bool:
    """Une permission de lecture locale ne s'étend ni à une autre source ni au statut."""
    return (
        _local_read(proof, decision) and proof.key == key
        and (not require_complete or not proof.missing_fields)
        and _fresh(proof, now, max_age)
    )


def inspect_issue(
    decision: Decision, key: str, reader: IssueObserver, *,
    previous: Observation | None = None, now: datetime | None = None,
    max_age: timedelta = timedelta(0), require_complete: bool = False,
) -> Observation:
    """Consulter au plus une fois le lecteur autorisé, sans repli sur un autre."""
    check_reader(decision, reader)
    require_text(key, "clé demandée")
    if previous is not None and now is not None and reusable(
        decision, key, previous, now=now, max_age=max_age, require_complete=require_complete,
    ):
        return previous
    proof = reader.observe(key)
    if not _local_read(proof, decision):
        raise ReadError("invalid_provenance")
    check_key(key, proof.key)
    if require_complete and proof.missing_fields:
        raise ReadError("incomplete_issue")
    return proof


def current_status(
    proof: Observation, *, project: str, key: str, authorized_reader: str | None,
    now: datetime, max_age: timedelta,
) -> str | None:
    """Qualifier une preuve amont hypothétique. Ne demande aucun statut."""
    if (
        authorized_reader and proof.reader == authorized_reader
        and proof.source_kind == "upstream" and proof.operation == "issue.status.current"
        and proof.project == project and proof.key == key
        and proof.observed_at is not None and _fresh(proof, now, max_age)
    ):
        return proof.status
    return None


def missing_for_write(proof: Observation) -> tuple[str, ...]:
    """Inventaire seulement. Même vide, il n'autorise aucune intervention."""
    missing = list(proof.missing_fields)
    if proof.kind is not None and not proof.kind_confirmed:
        missing.append("confirmed_kind")
    if proof.source_kind not in ("local_file", "upstream"):
        missing.append("provenance")
    return tuple(missing)
