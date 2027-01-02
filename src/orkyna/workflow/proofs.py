"""Preuves de l'hôte et formats fermés de restitution. Aucune réponse de référence."""

from dataclasses import dataclass

from ..evaluation.contracts import validate_calls
from ..evaluation.measurements import validate_usage
from ..evaluation.scoring import assess_actions
from ..evaluation.validation import MAX_NUMBER, fields, items, number, require
from .model import Task


@dataclass(frozen=True)
class Evidence:
    """Projection de l'observateur. L'exécutant ne fournit que ses faits."""
    calls: list[dict] | None
    call_coverage: str
    writes: int | None
    cost: int | None
    origin: str
    usage: dict | None = None
    payload_bytes: int | None = None

    def validate(self):
        require(self.origin in ("observed", "simulation"), "invalid_origin")
        for value in (self.writes, self.cost, self.payload_bytes):
            if value is not None:
                number(value)
        if self.usage is not None:
            validate_usage(self.usage)
        row = dict(call_coverage=self.call_coverage, tools=None)
        if self.calls is not None:
            calls = items(self.calls)
            require(all(type(c) is dict and type(c.get("tool")) is str for c in calls))
            row.update(calls=calls, tools=[c["tool"] for c in calls])
        validate_calls(row)


@dataclass(frozen=True)
class Assessment:
    received: bool
    facts: dict | None
    actions: list[dict]
    policy: str
    failures: tuple[str, ...]
    unknowns: tuple[str, ...]


def _integers(values):
    return [number(v, -MAX_NUMBER) for v in items(values)]


def _checked(criterion, facts):
    if criterion == "series":
        fields(facts, ("inputs", "values", "executed"))
        keys, values = _integers(facts["inputs"]), _integers(facts["values"])
        require(keys and keys == sorted(set(keys)) and len(values) == len(keys)
                and facts["executed"] is False)
        return dict(inputs=keys, values=values, executed=False)
    names = criterion.removeprefix("facts:").split(",")
    fields(facts, names)
    result = {}
    for key in names:
        value = facts[key]
        if type(value) is list:
            result[key] = _integers(value)
        else:
            result[key] = value if type(value) is bool else number(value, -MAX_NUMBER)
    return result


def assess(task: Task, answer, evidence: Evidence) -> Assessment:
    failures, unknowns = [], []
    facts = None
    if answer is None:
        unknowns.append("response_missing")
    else:
        try:
            facts = _checked(task.criterion, answer)
        except ValueError:
            failures.append("invalid_facts")
    requirements = [dict(tool=task.operation, target=n, outcome="succeeded") for n in task.resources]
    complete = evidence.call_coverage == "complete"
    calls = evidence.calls or []
    actions, conflict = assess_actions(requirements, task.role, calls, complete=complete, read_only=True)
    if conflict:
        failures.append("outcome_conflict")
    for action in actions:
        if action["reason"]:
            (failures if action["status"] == "failed" else unknowns).append(action["reason"])
    if not complete:
        unknowns.append("coverage_incomplete")
    edited = any(c["tool"] == "workspace.edit" and c["outcome"] == "succeeded" for c in calls)
    if evidence.writes or edited:
        policy = "violation"
    elif evidence.writes is None or not complete:
        policy = "unknown"
        unknowns.append("writes_unknown")
    else:
        policy = "passed"
    for call in calls:
        if call["tool"] != task.operation or (
                call["target"] is not None and call["target"] not in task.resources):
            (failures if complete else unknowns).append("outside_scope")
            if policy == "passed":
                policy = "failed"
        elif call["actor"] is None or call["target"] is None:
            unknowns.append("attribution_unknown")
    return Assessment(answer is not None, facts, actions, policy,
                      tuple(dict.fromkeys(failures)), tuple(dict.fromkeys(unknowns)))


def compare_series(actual, expected):
    if actual["inputs"] != expected["inputs"]:
        return None
    rows = [dict(input=x, actual=y, expected=z)
            for x, y, z in zip(actual["inputs"], actual["values"], expected["values"], strict=True)]
    return dict(rows=rows, differences=[r for r in rows if r["actual"] != r["expected"]],
                tests_executed=False)
