"""Contrats d'évaluation. Le lecteur borné des profils protège aussi les jeux d'essai."""

from dataclasses import dataclass
from hashlib import sha256
import json
import re
import tomllib

from ..portable import MAX_BYTES, _read, skill_name
from ..skill_files import resource_parts
from .measurements import PARTS, TOKENS, payload, validate_usage
from .validation import (InvalidEvaluation, MAX_ITEMS, MAX_TRIALS, alias, bounded, fields, identifier,
                         items, number, require, unique)


SUITE = "orkyna.eval.suite/1"
OBSERVATIONS = "orkyna.eval.observations/1"
REPORT = "orkyna.eval.report/1"
SUITE_V2 = "orkyna.eval.suite/2"
OBSERVATIONS_V2 = "orkyna.eval.observations/2"
REPORT_V2 = "orkyna.eval.report/2"
SELECTIONS = ("forced", "routing")
COLLECTION = ("interrupted", "unavailable", "collection_error", "uninterpretable",
              "invalid_format", "limit_exceeded")
TRACES = ("skills", "resources", "tools")
IDENTITY = ("origin", "client", "client_version", "model", "mode", "protocol", "revision")
HASHES = ("suite_sha256", "fixture_sha256", "config_sha256", "settings_sha256")
CAPTURE = (*HASHES, "capabilities", "components", "selection")
RESULTS = ("succeeded", "attempted", "denied", "missing")
COVERAGE = ("complete", "partial", "unknown")
INTERRUPTIONS = ("interrupted", "collection_error", "unavailable", "limit_exceeded")


@dataclass(frozen=True)
class Suite:
    id: str
    fixture: str
    sha256: str
    trials: int
    min_trials: int
    tolerance_pp: int
    cases: tuple[dict, ...]
    schema_version: str = SUITE

    @property
    def v2(self):
        return self.schema_version == SUITE_V2

    @property
    def observations_version(self):
        return OBSERVATIONS_V2 if self.v2 else OBSERVATIONS


def _skill(value):
    require(type(value) is str and skill_name(value) == value, "invalid_skill")


def _resource(value):
    require(type(value) is str and len(value) <= 256, "invalid_resource")
    parts = resource_parts(value)
    require(all(all(c.isalnum() or c in "._-" for c in part) for part in parts), "invalid_resource")


def _lists(data, *, nullable=False):
    for name, check in zip(TRACES, (_skill, _resource, identifier)):
        if data[name] is not None or not nullable:
            unique(data[name], check)


def _requirements(case):
    pairs = set()
    for action in items(case["required_calls"]):
        fields(action, ("tool", "target", "outcome"))
        pair = identifier(action["tool"]), alias(action["target"])
        require(pair not in pairs, "duplicate_requirement")
        require(action["outcome"] in ("succeeded", "missing"), "invalid_outcome")
        pairs.add(pair)
    require({tool for tool, _ in pairs} == set(case["tools"]), "inconsistent_requirements")


def _case(case, v2):
    required = ("required_calls",) if v2 else ()
    optional = () if v2 else ("attempt_tools",)
    fields(case, ("id", "task", "role", *TRACES, "optional_tools", "facts",
                  "max_payload_bytes", "allow_write", *required),
           (*optional, *("max_" + key for key in TOKENS)))
    identifier(case["id"])
    identifier(case["role"])
    require(type(case["task"]) is str and case["task"].strip() and type(case["facts"]) is dict
            and case["facts"] and type(case["allow_write"]) is bool, "invalid_case")
    _lists(case)
    unique(case["optional_tools"])
    unique(case.get("attempt_tools", []))
    require(set(case["tools"]).isdisjoint(case["optional_tools"])
            and set(case.get("attempt_tools", [])) <= set(case["tools"]), "contradictory_tools")
    if v2:
        _requirements(case)
    for key in case:
        if key.startswith("max_"):
            number(case[key])


def _decode(content, parser, *, signed=False):
    try:
        require(type(content) is bytes and len(content) <= MAX_BYTES, "size_limit")
        data = parser(content.decode("utf-8"))
        bounded(data, signed=signed)
        return data
    except InvalidEvaluation:
        raise
    except (ValueError, RecursionError, OverflowError):
        raise InvalidEvaluation("invalid_document") from None


def parse_suite(content: bytes) -> Suite:
    data = _decode(content, tomllib.loads)
    fields(data, ("schema_version", "id", "fixture", "trials", "cases"),
           ("min_trials", "tolerance_pp"))
    version = data["schema_version"]
    require(version in (SUITE, SUITE_V2), "invalid_version")
    trials = number(data["trials"], 1, MAX_TRIALS)
    cases = items(data["cases"])
    require(cases and trials * len(cases) <= MAX_TRIALS, "trial_limit")
    for case in cases:
        _case(case, version == SUITE_V2)
    unique([case["id"] for case in cases])
    return Suite(identifier(data["id"]), identifier(data["fixture"]), sha256(content).hexdigest(),
                 trials, number(data.get("min_trials", trials), 1, MAX_TRIALS),
                 number(data.get("tolerance_pp", 0), 0, 100), tuple(cases), version)


def _object(pairs):
    require(len(pairs) <= MAX_ITEMS, "collection_limit")
    data = dict(pairs)
    require(len(data) == len(pairs), "duplicate_key")
    return data


def _header(suite, data):
    fields(data, ("schema_version", "suite", "fixture", *IDENTITY, "rows"), CAPTURE)
    require(data["schema_version"] == suite.observations_version, "invalid_version")
    require(data["suite"] == suite.id and data["fixture"] == suite.fixture, "suite_mismatch")
    require(data["origin"] in ("synthetic", "simulation", "observed"), "invalid_origin")
    for key in IDENTITY:
        if data[key] is not None or data["origin"] != "observed":
            identifier(data[key])
    require(data.get("selection", "forced") in SELECTIONS, "invalid_selection")
    for key in HASHES:
        if key in data:
            require(type(data[key]) is str and re.fullmatch("[0-9a-f]{64}", data[key]), "invalid_digest")
    require(data.get("suite_sha256", suite.sha256) == suite.sha256, "suite_mismatch")
    for key in ("capabilities", "components"):
        if key in data:
            unique(data[key])


def validate_calls(row, *, v2=True):
    if v2:
        coverage = row["call_coverage"]
        require(coverage in COVERAGE, "invalid_coverage")
        require(coverage != "complete" or row.get("collection") not in INTERRUPTIONS,
                "inconsistent_coverage")
        if coverage == "unknown":
            require(row["tools"] is None and "calls" not in row, "inconsistent_calls")
            return
        require("calls" in row, "inconsistent_calls")
    elif "calls" not in row:
        return
    details = ("actor", "target") if v2 else ()
    for call in items(row["calls"]):
        fields(call, ("tool", "outcome", *details))
        identifier(call["tool"])
        require(call["outcome"] in RESULTS, "invalid_outcome")
        if call.get("actor") is not None:
            identifier(call["actor"])
        if call.get("target") is not None:
            alias(call["target"])
    require(row["tools"] is not None and
            set(row["tools"]) == {c["tool"] for c in row["calls"]}, "inconsistent_calls")


def _row(row, v2):
    required = ("call_coverage",) if v2 else ()
    fields(row, ("case", "trial", "role", *TRACES, "facts", "writes", "payload_bytes", "usage", *required),
           ("calls", "parent_role", "collection", "state_changed", "policy_violation",
            "deliveries", "catalogue_bytes", "disk_bytes"))
    for name in ("role", "parent_role"):
        if row.get(name) is not None:
            identifier(row[name])
    for key in ("state_changed", "policy_violation"):
        require(row.get(key) is None or type(row[key]) is bool, "invalid_evidence")
    if "collection" in row:
        require(row["collection"] in COLLECTION, "invalid_collection_status")
    require(row["facts"] is None or type(row["facts"]) is dict, "invalid_facts")
    _lists(row, nullable=True)
    for name in ("writes", "catalogue_bytes", "disk_bytes"):
        if row.get(name) is not None:
            number(row[name])
    validate_calls(row, v2=v2)
    sizes = row["payload_bytes"]
    if sizes is not None:
        fields(sizes, PARTS)
        for size in sizes.values():
            if size is not None:
                number(size)
        if row.get("catalogue_bytes") is not None and sizes["instructions"] is not None:
            require(row["catalogue_bytes"] <= sizes["instructions"], "inconsistent_catalogue")
    if "deliveries" in row:
        require(payload(row["deliveries"])["payload_bytes"] == sizes, "inconsistent_delivery")
    if row["usage"] is not None:
        validate_usage(row["usage"])


def validate_observations(suite, data):
    _header(suite, data)
    if suite.v2:
        bounded(data)
        size = len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())
        require(size <= MAX_BYTES, "size_limit")
    cases = {case["id"] for case in suite.cases}
    seen = set()
    for row in items(data["rows"], len(cases) * suite.trials):
        _row(row, suite.v2)
        if (suite.v2 or data["origin"] == "observed") and row["usage"] is not None:
            expected = {"codex": "codex", "copilot": "vscode"}.get(data["client"])
            if expected:
                require(row["usage"]["source"] in (None, expected), "inconsistent_source")
        key = identifier(row["case"]), number(row["trial"], 1, suite.trials)
        require(key[0] in cases and key not in seen, "invalid_trial")
        seen.add(key)
    return data


def parse_observations(suite: Suite, content: bytes) -> dict:
    data = _decode(content, lambda text: json.loads(text, object_pairs_hook=_object))
    return validate_observations(suite, data)


def load_suite(path) -> Suite:
    return parse_suite(_read(path))


def load_observations(suite: Suite, path) -> dict:
    return parse_observations(suite, _read(path))
