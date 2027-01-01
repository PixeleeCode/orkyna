"""Projections minimales déjà filtrées. Aucun accès aux clients ni aux journaux."""

from dataclasses import dataclass

from .validation import MAX_ITEMS, fields, identifier, items, number, require, unique


PARTS = ("instructions", "bodies", "resources")
TOKENS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
SCOPES = {"codex": "turn", "vscode": "chat"}
KINDS = ("increment", "cumulative")
ANOMALIES = ("uncorrelated", "conflict", "incomplete_series", "reset", "partial_field",
             "mixed_sources", "invalid_interval")


def payload(deliveries):
    """Le même événement peut être retransmis. Deux envois ont deux identifiants."""
    seen, counts = {}, dict.fromkeys(PARTS, 0)
    sizes = dict.fromkeys(PARTS, 0)
    repeats = 0
    delivered = set()
    for event in items(deliveries):
        fields(event, ("id", "part", "item", "bytes"))
        key = identifier(event["id"])
        part, item = event["part"], identifier(event["item"])
        require(part in PARTS, "invalid_component")
        size = number(event["bytes"])
        if key in seen:
            require(event == seen[key], "delivery_conflict")
            continue
        seen[key] = event
        sizes[part] = number(sizes[part] + size)
        counts[part] += 1
        repeats += (part, item) in delivered
        delivered.add((part, item))
    return dict(payload_bytes=sizes, deliveries=counts, reinjections=repeats)


@dataclass(frozen=True)
class Measurement:
    source: str
    scope: str
    trial_id: str | None
    event_id: str
    index: int
    kind: str
    counters: dict
    unit: str = "tokens"

    def __post_init__(self):
        require(type(self.source) is str and self.source in SCOPES
                and self.scope in (SCOPES[self.source], "parent")
                and self.kind in KINDS and self.unit == "tokens", "invalid_measurement")
        if self.trial_id is not None:
            identifier(self.trial_id)
        identifier(self.event_id)
        number(self.index, 0 if self.kind == "cumulative" else 1, MAX_ITEMS)
        _counters(self.counters)


def _counters(values):
    fields(values, (), TOKENS)
    for count in values.values():
        if count is not None:
            number(count)
    for total, included in (TOKENS[:2], TOKENS[2:]):
        if values.get(total) is not None and values.get(included) is not None:
            require(values[included] <= values[total], "invalid_subset")


def codex_event(event, *, trial_id, event_id, index, kind="increment", parent=False):
    """Projection d'une ligne turn.completed de codex exec --json."""
    fields(event, ("type",), ("usage",))
    require(event["type"] == "turn.completed" and type(parent) is bool, "invalid_event")
    usage = event.get("usage")
    return Measurement("codex", "parent" if parent else "turn", trial_id, event_id,
                       index, kind, {} if usage is None else usage)


def vscode_event(event, *, trial_id, event_id, index, kind="increment"):
    """Projection d'un span terminé de GitHub Copilot dans VS Code."""
    fields(event, ("ended", "attributes"))
    attrs = event["attributes"]
    mapping = dict(zip(TOKENS, ("input_tokens", "cache_read.input_tokens",
                                "output_tokens", "reasoning.output_tokens")))
    keys = {k: "gen_ai.usage." + v for k, v in mapping.items()}
    fields(attrs, ("gen_ai.operation.name",), keys.values())
    op = attrs["gen_ai.operation.name"]
    require(event["ended"] is True and op in ("chat", "invoke_agent"), "invalid_event")
    counts = {name: attrs[key] for name, key in keys.items() if key in attrs}
    return Measurement("vscode", "parent" if op == "invoke_agent" else "chat", trial_id,
                       event_id, index, kind, counts)


def normalize_usage(events, *, trial_id, expected, kind="increment"):
    """Une série disjointe, indexée par l'observateur. Les parents sont exclus."""
    identifier(trial_id)
    number(expected, 1, MAX_ITEMS - 1)
    require(kind in KINDS, "invalid_kind")
    seen, points, issues = {}, {}, set()
    sources = set()
    for event in items(events):
        require(isinstance(event, Measurement), "invalid_measurement")
        if event.scope == "parent":
            continue
        if event.trial_id is None:
            issues.add("uncorrelated")
            continue
        if event.trial_id != trial_id:
            continue
        if event.event_id in seen:
            if event != seen[event.event_id]:
                issues.add("conflict")
            continue
        seen[event.event_id] = event
        if event.kind != kind:
            continue
        sources.add(event.source)
        if event.index in points:
            issues.add("conflict")
        points[event.index] = event.counters

    if len(sources) > 1:
        issues.add("mixed_sources")
    start = 0 if kind == "cumulative" else 1
    indices = range(start, expected + 1)
    if set(points) != set(indices):
        issues.add("incomplete_series")
    source = next(iter(sources)) if len(sources) == 1 else None
    result = dict(unit="tokens", source=source, scope=SCOPES.get(source), kind=kind,
                  expected=expected, coverage={}, **dict.fromkeys(TOKENS))
    invalid = bool(issues)
    for name in TOKENS:
        values = [points.get(i, {}).get(name) for i in indices]
        known = sum(v is not None for v in values)
        result["coverage"][name] = known
        if 0 < known < len(values):
            issues.add("partial_field")
        if invalid or known < len(values):
            continue
        if kind == "cumulative":
            if any(a > b for a, b in zip(values, values[1:])):
                issues.add("reset")
                continue
            result[name] = values[-1] - values[0]
        else:
            result[name] = number(sum(values))
    for total, included in (TOKENS[:2], TOKENS[2:]):
        if result[total] is not None and result[included] is not None and result[included] > result[total]:
            issues.add("invalid_interval")
            result[included] = None
    return dict(result, anomalies=sorted(issues))


def validate_usage(usage):
    fields(usage, ("unit", "source", "scope", "kind", "expected", "coverage", "anomalies", *TOKENS))
    source = usage["source"]
    require(usage["unit"] == "tokens" and usage["kind"] in KINDS
            and (source is None or type(source) is str and source in SCOPES)
            and usage["scope"] == SCOPES.get(source),
            "invalid_usage")
    size = number(usage["expected"], 1, MAX_ITEMS - 1) + (usage["kind"] == "cumulative")
    fields(usage["coverage"], TOKENS)
    unique(usage["anomalies"])
    require(set(usage["anomalies"]) <= set(ANOMALIES), "invalid_anomaly")
    _counters({k: usage[k] for k in TOKENS})
    issues = set(usage["anomalies"])
    incomplete = False
    for key in TOKENS:
        count = number(usage["coverage"][key], 0, size)
        incomplete |= 0 < count < size
        if usage[key] is not None:
            require(source is not None and count == size and
                    issues <= {"partial_field", "reset", "invalid_interval"},
                    "inconsistent_usage")
        elif count == size:
            require(issues - {"partial_field"}, "inconsistent_usage")
    require(incomplete == ("partial_field" in issues) and (source is not None or issues),
            "inconsistent_usage")
