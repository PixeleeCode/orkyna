"""F07 · Cinq reprises synthétiques à horloge fixe, sans I/O hors stdout."""

from dataclasses import replace

from .demo import KEY, NOW, S1, SCOPE, permissions, prepared, scenario
from .driver import Coordinator, Simulator
from .engine import apply, decide
from .events import CaptureChecked, Lost, Observed
from .model import Fact
from .report import REPORT_VERSION, report, report_json


def _snapshot(driver, ctx, caps):
    data = report(driver.state, ctx, caps, NOW)
    proofs = {a["task"]: dict(attempt=a["id"], announced=a["result"] and a["result"]["status"],
                             outcome=a["observed"]["outcome"], valid=a["proof"]["valid"],
                             reason=a["proof"]["invalidated_by"], origin=a["origin"])
              for a in data["attempts"]}
    return dict(decision=data["decision"], risks=data["risks"], proofs=proofs,
                changes=data["changes"], consumption=data["consumption"],
                calls=dict(driver.port.calls), statuses={t["id"]: t["status"] for t in data["tasks"]})


def run(name: str) -> dict:
    ctx, caps = permissions(approved=True)
    replies = prepared()
    scripted = dict(replies)
    if name == "selective_validation":
        scripted.update({"second-" + step: replies["try-" + step] for step in ("tests", "review")})
    else:
        lost = "try-before" if name.startswith("capture_") else "try-edit"
        scripted[lost] = None
    driver = Coordinator(scenario(), Simulator(scripted))

    def event(value):
        driver.state = apply(driver.state, value, ctx, caps, NOW)

    def observe(fact):
        event(Observed(SCOPE, tuple(fact if f.resource == fact.resource else f
                                    for f in driver.state.facts)))

    def advance(prefix):
        for _ in range(len(driver.state.plan.tasks) + 1):
            choice = decide(driver.state, ctx, caps, NOW)
            if choice.action != "launch" or driver.state.pending:
                return
            driver.dispatch(choice, ctx, caps, NOW, attempt_id=prefix + choice.task.id)
        raise RuntimeError("no_progress")

    advance("try-")
    driver = Coordinator(driver.state, driver.port)
    if name == "selective_validation":
        first = _snapshot(driver, ctx, caps)
        observe(Fact("suite", "tests-v2"))
        changed = _snapshot(driver, ctx, caps)
        advance("second-")
        second = _snapshot(driver, ctx, caps)
        observe(Fact("suite", "tests-v3"))
        return dict(_snapshot(driver, ctx, caps), first=first["decision"],
                    on_change=changed, second=second["decision"])
    if driver.state.pending:
        event(Lost(lost))
        if name.startswith("capture_"):
            reply = replies[lost]
            event(reply.bind(driver.state.pending, NOW))
            event(Observed(SCOPE, driver.state.facts))
            if name == "capture_verified" and reply.capture:
                event(CaptureChecked(lost, SCOPE, NOW, reply.capture))
        else:
            observe(S1 if name == "write_confirmed" else replace(S1, author="human"))
    return _snapshot(driver, ctx, caps)


def matches(name: str, data: dict) -> bool:
    expected = {
        "capture_unconfirmed": ("blocked", "reconciliation_required", None, 1, 0, 0),
        "capture_verified": ("launch", "authorized", "edit", 1, 0, 0),
        "selective_validation": ("blocked", "validation_limit", "tests", 2, 1, 2),
        "write_uncertain": ("blocked", "reconciliation_required", "edit", 1, 1, 0),
        "write_confirmed": ("launch", "authorized", "after", 1, 1, 0),
    }
    action, reason, task, captures, edits, cycles = expected[name]
    decision = data["decision"]
    calls = {"local": 2, "history-A": captures}
    if edits:
        calls["dev-A"] = edits
    if cycles:
        calls.update({"risk-C": 1, "test-A": cycles, "review-B": cycles})
    usage = data["consumption"]
    if not ((decision["action"], decision["reason"], decision["task"]) == (action, reason, task)
            and data["calls"] == usage["calls"] == calls and usage["cost"] is None
            and usage["launches"] == sum(calls.values())
            and usage["cycles"][KEY] == {"validation": cycles, "review": cycles}
            and all(p["origin"] == "simulated" for p in data["proofs"].values())):
        return False
    if name == "selective_validation":
        changed = data["on_change"]
        return (data["first"]["action"] == data["second"]["action"] == "done"
                and changed["decision"]["task"] == "tests"
                and changed["decision"]["action"] == "launch"
                and changed["proofs"]["tests"]["reason"] == "input_changed"
                and changed["proofs"]["review"]["reason"] == "parent_changed"
                and all(changed["proofs"][t]["valid"] for t in ("edit", "after", "risk"))
                and changed["calls"]["dev-A"] == 1)
    capture = name.startswith("capture_")
    proof = data["proofs"]["before" if capture else "edit"]
    confirmed = action == "launch"
    return (proof["announced"] == ("succeeded" if capture else None)
            and proof["valid"] == confirmed
            and proof["outcome"] == ("confirmed" if confirmed else "unknown")
            and bool(data["changes"]) == (confirmed and not capture))


def main() -> int:
    names = ("capture_unconfirmed", "capture_verified", "selective_validation",
             "write_uncertain", "write_confirmed")
    scenarios = {name: run(name) for name in names}
    print(report_json(dict(version=REPORT_VERSION, simulation=True, scenarios=scenarios)).decode())
    return 0 if all(matches(name, data) for name, data in scenarios.items()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
