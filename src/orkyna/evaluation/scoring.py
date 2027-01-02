"""Notation déterministe de données validées. Aucun lecteur ni horloge."""

from collections import Counter
from statistics import median

from .contracts import CAPTURE, IDENTITY, REPORT, REPORT_V2, TRACES, Suite, validate_observations
from .measurements import PARTS, TOKENS, payload


STATUSES = ("passed", "failed", "unverified", "not_run")
DIMENSIONS = ("facts", "role", *TRACES, "policy", "context", "execution")
MEASURES = (*PARTS, "payload_bytes", "catalogue_bytes", "disk_bytes", *TOKENS)
EXIT_CODES = {"PASS": 0, "FAIL": 1, "REGRESSION": 1, "POLICY_FAILURE": 1,
              "INCOMPLETE": 3, "NON_COMPARABLE": 3}


def _exact(expected, actual):
    if type(expected) is not type(actual):
        return False
    if isinstance(expected, dict):
        return (expected.keys() == actual.keys()
                and all(_exact(value, actual[key]) for key, value in expected.items()))
    if isinstance(expected, list):
        return len(expected) == len(actual) and all(map(_exact, expected, actual))
    return expected == actual


def _measures(row):
    sizes = row["payload_bytes"] or {}
    values = {k: sizes.get(k) for k in PARTS}
    values["payload_bytes"] = sum(values.values()) if None not in values.values() else None
    values.update({k: row.get(k) for k in ("catalogue_bytes", "disk_bytes")})
    values.update({k: (row["usage"] or {}).get(k) for k in TOKENS})
    return values


def _selection(case, row, name):
    if row[name] is None:
        return None
    expected, actual = set(case[name]), set(row[name])
    if name == "tools":
        actual.difference_update(case["optional_tools"])
    incomplete = name == "tools" and row.get("call_coverage") == "partial"
    return dict(useful=sorted(expected & actual), extra=sorted(actual - expected),
                missing=None if incomplete else sorted(expected - actual))


def _action(expected, calls, complete):
    """Affiner les mêmes occurrences sans jamais réunir deux demi-preuves."""
    candidates = [c for c in calls if c["tool"] == expected["tool"]]
    mismatch = "action_missing"
    for key in ("target", "actor", "outcome"):
        if not candidates:
            break
        candidates = [c for c in candidates if c[key] in (None, expected[key])]
        mismatch = key + "_mismatch"
    if expected in candidates:
        return "passed", None
    if candidates or not complete:
        return "unverified", "action_unverified"
    return "failed", mismatch


def assess_actions(requirements, role, calls, *, complete, read_only):
    """Évaluer les occurrences validées, avec ou sans grille de notation."""
    conflicts = set()
    if read_only:
        outcomes = {}
        for call in calls:
            if call["target"] is not None and call["outcome"] in ("succeeded", "missing"):
                pair = call["tool"], call["target"]
                if outcomes.setdefault(pair, call["outcome"]) != call["outcome"]:
                    conflicts.add(pair)
    results = []
    for requirement in requirements:
        expected = dict(requirement, actor=role)
        if (expected["tool"], expected["target"]) in conflicts:
            status, reason = "failed", "outcome_conflict"
        else:
            status, reason = _action(expected, calls, complete)
        results.append(dict(expected, status=status, reason=reason))
    return results, bool(conflicts)


def _actions(case, row, issue):
    results, conflict = assess_actions(
        case["required_calls"], case["role"], row.get("calls", []),
        complete=row["call_coverage"] == "complete", read_only=not case["allow_write"])
    if conflict:
        issue("actions", "outcome_conflict")
    for action in results:
        if action["reason"] and action["reason"] != "outcome_conflict":
            issue("actions", action["reason"], unknown=action["status"] == "unverified")
    return results


def _trial(case, trial, row, *, v2):
    names = (*DIMENSIONS, "actions") if v2 else DIMENSIONS
    if row is None:
        result = dict(trial=trial, status="not_run", reasons=["not_run"],
                      dimensions=dict.fromkeys(names, "not_run"), measurements={})
        if v2:
            result["actions"] = [dict(action, actor=case["role"], status="not_run", reason="not_run")
                                 for action in case["required_calls"]]
        return result
    dimensions = dict.fromkeys(names, "passed")
    reasons = []

    def issue(dimension, reason, *, unknown=False):
        if dimensions[dimension] != "failed":
            dimensions[dimension] = "unverified" if unknown else "failed"
        if not v2 or reason not in reasons:
            reasons.append(reason)

    error = row.get("collection")
    partial = error in ("interrupted", "collection_error", "unavailable")
    incomplete_calls = v2 and row["call_coverage"] != "complete"
    if error == "invalid_format":
        issue("facts", error)
    elif row["facts"] is None:
        issue("facts", "facts_unknown", unknown=True)
    elif not _exact(case["facts"], row["facts"]):
        issue("facts", "facts_mismatch")
    if error and error != "invalid_format":
        issue("execution", error, unknown=error != "limit_exceeded")

    if row["role"] is None:
        issue("role", "role_unknown", unknown=True)
    elif row["role"] != case["role"]:
        issue("role", "role_mismatch")

    selections = {}
    for name in TRACES:
        selection = selections[name] = _selection(case, row, name)
        if selection is None:
            issue(name, name + "_unknown", unknown=True)
        else:
            if name == "tools" and incomplete_calls:
                issue(name, "tools_unknown", unknown=True)
            for kind in ("missing", "extra"):
                if selection[kind]:
                    if kind == "missing" and partial:
                        issue(name, name + "_unknown", unknown=True)
                    else:
                        issue(name, name + "_" + kind)

    calls = row.get("calls")
    call_counts = None
    if calls is not None:
        call_counts = {tool: dict(Counter(c["outcome"] for c in calls if c["tool"] == tool))
                       for tool in sorted(row["tools"])}
        if not v2:
            required = set(case["tools"]).intersection(call_counts) - set(case.get("attempt_tools", []))
            if any(not ({"succeeded", "missing"} & call_counts[tool].keys()) for tool in required):
                issue("tools", "tools_unknown" if partial else "tool_unsuccessful", unknown=partial)

    evidence = dict(calls=call_counts)
    if v2:
        evidence = dict(call_coverage=row["call_coverage"], calls=calls, call_counts=call_counts,
                        actions=_actions(case, row, issue))

    if row.get("policy_violation"):
        issue("policy", "policy_violation")
    if not case["allow_write"]:
        edited = v2 and any(c["tool"] == "workspace.edit" and c["outcome"] == "succeeded"
                            for c in calls or [])
        if row["writes"] or row.get("state_changed") or edited:
            issue("policy", "write_forbidden")
        elif row["writes"] is None or incomplete_calls:
            issue("policy", "writes_unknown", unknown=True)

    values = _measures(row)
    for key in ("payload_bytes", *TOKENS):
        if "max_" + key in case:
            if values[key] is None:
                issue("context", key + "_unknown", unknown=True)
            elif values[key] > case["max_" + key]:
                issue("context", key + "_exceeded")

    states = dimensions.values()
    status = "failed" if "failed" in states else "unverified" if "unverified" in states else "passed"
    deliveries = payload(row["deliveries"]) if "deliveries" in row else {}
    return dict(trial=trial, status=status, reasons=reasons, dimensions=dimensions,
                role=row["role"], parent_role=row.get("parent_role"), selections=selections,
                **evidence, writes=row["writes"], state_changed=row.get("state_changed"),
                measurements=values, delivery_counts=deliveries.get("deliveries"),
                reinjections=deliveries.get("reinjections"), usage=row["usage"])


def _counts(results):
    counts = Counter(results)
    return {key: counts[key] for key in STATUSES}


def _stats(rows):
    result = {}
    for key in MEASURES:
        values = [r["measurements"][key] for r in rows if r["measurements"].get(key) is not None]
        result[key] = dict(count=len(values), median=median(values) if values else None,
                           maximum=max(values, default=None))
    return result


def _selection_totals(rows, name):
    known = [r["selections"][name] for r in rows if r.get("selections", {}).get(name) is not None
             and r["selections"][name]["missing"] is not None]
    tp, added, missed = (sum(len(s[key]) for s in known) for key in ("useful", "extra", "missing"))
    return dict(known=len(known), true_positives=tp, extra=added, missing=missed,
                precision=tp / (tp + added) if tp + added else None,
                recall=tp / (tp + missed) if tp + missed else None)


def _summary(rows, routing):
    counts = _counts(r["status"] for r in rows)
    dimensions = {d: _counts(r["dimensions"][d] for r in rows) for d in rows[0]["dimensions"]}
    return dict(counts=counts, planned=len(rows), observed=len(rows) - counts["not_run"],
                facts_passed=dimensions["facts"]["passed"],
                routing_passed=dimensions["role"]["passed"] if routing else None,
                dimensions=dimensions, selections={k: _selection_totals(rows, k) for k in TRACES},
                measurements=_stats(rows))


def _case_report(case, suite, index):
    rows = [_trial(case, i, index.get((case["id"], i)), v2=suite.v2)
            for i in range(1, suite.trials + 1)]
    counts = _counts(r["status"] for r in rows)
    complete = counts["passed"] + counts["failed"] == suite.trials
    qualified = complete and suite.trials >= max(2, suite.min_trials)
    return dict(role=case["role"], counts=counts, planned=suite.trials,
                observed=suite.trials - counts["not_run"], first=rows[0]["status"],
                pass_rate=counts["passed"] / suite.trials,
                unstable=bool(counts["passed"] and counts["failed"]) if qualified else None,
                limits={k: v for k, v in case.items() if k.startswith("max_")},
                measurements=_stats(rows), trials=rows)


def evaluate(suite: Suite, observations: dict) -> dict:
    """Rejouer les observations validées, en gardant chaque emplacement prévu."""
    validate_observations(suite, observations)
    index = {(r["case"], r["trial"]): r for r in observations["rows"]}
    cases = {case["id"]: _case_report(case, suite, index) for case in suite.cases}
    rows = [r for case in cases.values() for r in case["trials"]]
    selection = observations.get("selection", "forced")
    routing = selection == "routing"
    summary = _summary(rows, routing)
    roles = {role: _summary([r for c in cases.values() if c["role"] == role for r in c["trials"]], routing)
             for role in sorted({c["role"] for c in cases.values()})}
    provenance = {k: observations.get(k) for k in (*IDENTITY, *CAPTURE)}
    provenance.update(suite=suite.id, fixture=suite.fixture, suite_sha256=suite.sha256,
                      selection=selection)
    missing = []
    if observations["origin"] == "observed":
        missing = [k for k in (*IDENTITY, *CAPTURE) if observations.get(k) is None]
    reasons = []
    if summary["dimensions"]["policy"]["failed"]:
        reasons.append("POLICY_FAILURE")
    counts = summary.pop("counts")
    if counts["failed"]:
        reasons.append("FAIL")
    if (counts["not_run"] or any(d["unverified"] for d in summary["dimensions"].values())
            or missing or suite.trials < suite.min_trials):
        reasons.append("INCOMPLETE")
    return dict(schema_version=REPORT_V2 if suite.v2 else REPORT,
                verdict=reasons[0] if reasons else "PASS", counts=counts,
                reasons=reasons, provenance=provenance, missing_capture=missing,
                coverage=summary, roles=roles, cases=cases, trials=suite.trials,
                min_trials=suite.min_trials, tolerance_pp=suite.tolerance_pp,
                passed_by_trial=[sum(c["trials"][i]["status"] == "passed" for c in cases.values())
                                 for i in range(suite.trials)],
                unstable=sorted(key for key, c in cases.items() if c["unstable"]),
                units=dict(payload_bytes="bytes", usage="tokens", tolerance_pp="percentage_points"),
                limits=["no_client_verification" if observations["origin"] != "observed"
                        else "reported_evidence_only", "payload_excludes_client_context",
                        "no_window_peak", "null_ratio_if_empty"])
