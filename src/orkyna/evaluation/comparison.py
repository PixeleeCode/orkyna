"""Comparaison par cas sous une grille commune, sans promotion de la référence."""

from .contracts import Suite
from .measurements import TOKENS
from .scoring import MEASURES, evaluate


def _incompatible(before, after):
    left, right = before["provenance"], after["provenance"]
    differences = []
    for key in left:
        if key in ("revision", "config_sha256", "components"):
            continue
        a, b = left[key], right[key]
        if key == "capabilities":
            a, b = (sorted(v) if v is not None else None for v in (a, b))
        if a != b:
            differences.append(key)
    if left["config_sha256"] != right["config_sha256"] and not right["components"]:
        differences.append("config_sha256")
    if before["missing_capture"] or after["missing_capture"]:
        differences.append("missing_capture")
    return sorted(differences)


def _delta(a, b):
    return dict(absolute=b - a, relative=(b - a) / a if a else None)


def _compatible_usage(a, b):
    return all(a.get("usage") and b.get("usage") and a["usage"][k] == b["usage"][k]
               for k in ("source", "scope", "unit", "kind"))


def _changes(suite, key, before, after):
    previous, current = before["trials"], after["trials"]
    losses, dimensions, measures = [], {}, []
    for a, b in zip(previous, current):
        lost = [k for k in a["dimensions"] if a["dimensions"][k] in ("passed", "failed")
                and b["dimensions"][k] in ("unverified", "not_run")]
        delta = {}
        for name in MEASURES:
            x, y = a["measurements"].get(name), b["measurements"].get(name)
            if x is None:
                continue
            if y is None or (name in TOKENS and not _compatible_usage(a, b)):
                lost.append(name)
            else:
                delta[name] = _delta(x, y)
        if lost:
            losses.append(dict(case=key, trial=a["trial"], fields=lost))
        measures.append(dict(trial=a["trial"], deltas=delta))

    def trend(dimension=None):
        def count(rows, status):
            return sum((r["dimensions"][dimension] if dimension else r["status"]) == status for r in rows)

        first, last = count(previous, "passed"), count(current, "passed")
        failures = count(current, "failed")
        qualified = (suite.trials >= suite.min_trials
                     and first + count(previous, "failed") == last + failures == suite.trials)
        change = (last - first) * 100
        return dict(passed_delta=last - first, delta_pp=change / suite.trials,
                    failed_delta=failures - count(previous, "failed"), qualified=qualified,
                    regression=qualified and (change < 0 if suite.trials == 1 or dimension == "policy"
                                              else change < -suite.tolerance_pp * suite.trials))

    for name in previous[0]["dimensions"]:
        dimensions[name] = trend(name)
    overall = trend()
    newly_failed = [k for k, v in dimensions.items() if v["regression"]]
    regression = overall["regression"] or bool(newly_failed)
    fix = overall["qualified"] and overall["passed_delta"] > 0 and not regression
    return dict(case=key, outcome=overall, dimensions=dimensions, degraded=newly_failed,
                measurements=measures), losses, regression, fix


def compare(suite: Suite, baseline: dict, candidate: dict) -> dict:
    """Les deux entrées sont toujours des lots bruts validés, jamais des rapports."""
    before, after = evaluate(suite, baseline), evaluate(suite, candidate)
    differences = _incompatible(before, after)
    regressions, fixes, changes, losses = [], [], [], []
    if not differences:
        for key in sorted(before["cases"]):
            delta, lost, regression, fix = _changes(suite, key, before["cases"][key], after["cases"][key])
            changes.append(delta)
            losses.extend(lost)
            if regression:
                regressions.append(key)
            if fix:
                fixes.append(key)
    reasons = set(after["reasons"])
    if differences:
        reasons.add("NON_COMPARABLE")
    if regressions:
        reasons.add("REGRESSION")
    if "INCOMPLETE" in before["reasons"]:
        reasons.add("INCOMPLETE")
    ordered = [v for v in ("POLICY_FAILURE", "NON_COMPARABLE", "REGRESSION", "FAIL", "INCOMPLETE")
               if v in reasons]
    return dict(after, verdict=ordered[0] if ordered else "PASS", reasons=ordered,
                candidate_verdict=after["verdict"], baseline=before, baseline_counts=before["counts"],
                incompatible=differences, regressions=regressions, fixes=fixes,
                changes=changes, coverage_losses=losses)
