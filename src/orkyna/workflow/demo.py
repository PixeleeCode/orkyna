"""Recette synthétique J06. Exécution par python -B -m orkyna.workflow.demo."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from pathlib import PurePosixPath

from .. import history, memory, policy
from ..core import Observation
from .driver import Coordinator, Reply, Simulator
from .engine import apply, decide, statuses
from .evidence import history_report, memory_report, ticket_report
from .events import State
from .model import Capabilities, Context, Fact, Mandate, Offer, Plan, Rule, Scope, Task


NOW = datetime(2026, 12, 31, 10, tzinfo=UTC)
HOUR = timedelta(hours=1)
KEY = "DEMO-42"
FILE = "src/item.txt"
S0 = Fact(FILE, "S0", "human")
S1 = Fact(FILE, "S1", "dev-A")
SCOPE = Scope("sample", history.Position("repo-A", "w1", "demo", "r1"), "local-cli", "session-1")
READ = ("read",)
CAPTURE = ("capture",)
WRITE = ("write",)


def scenario(impact="direct", cause="known") -> State:
    impact = impact or "unknown"
    tasks = [
        Task("ticket", "issue.read", "triage", (KEY,), READ, "ticket_identified",
             local=True, max_age=2 * HOUR),
        Task("memory", "memory.search", "analyst", (KEY,), READ, "context_searched",
             depends=("ticket",), watches=("memory",), local=True),
        Task("before", "history.capture", "recorder", (FILE,), CAPTURE, "before_verified",
             depends=("memory",), expected=(S0, Fact("cause", "known")),
             failure="block_intervention", request_id="a"),
        Task("edit", "item.edit", "developer", (FILE,), WRITE, "change_observed",
             depends=("before",), expected=(S0,), outputs=(S1,)),
        Task("after", "history.capture", "recorder", (FILE,), CAPTURE, "after_verified",
             depends=("edit",), expected=(S1,), failure="rollback_unverified", request_id="b"),
    ]
    if impact != "none":
        tasks.append(Task("risk", "risk.check", "specialist", (FILE,), READ, "risk_checked",
                          depends=("after",), watches=("impact",), max_age=HOUR))
    tasks += [
        Task("tests", "suite.run", "tester", (FILE,), READ, "suite_passed",
             depends=(tasks[-1].id,), watches=("suite",), problem=KEY, cycle="validation",
             expected=(Fact("impact", "none"),) if impact == "none" else ()),
        Task("review", "diff.review", "reviewer", (FILE,), READ, "review_accepted",
             depends=("tests",), independent=True, problem=KEY, cycle="review"),
    ]
    return State(Plan(tuple(tasks)), SCOPE, (
        S0, Fact(KEY, "ticket-v1"), Fact("cause", cause), Fact("impact", impact),
        Fact("suite", "tests-v1"), Fact("memory", "empty-v1"),
    ))


def permissions(*, approved=False, reviewer=True, expires=NOW + HOUR):
    rules = (
        Rule("issue.read", ("triage",), READ),
        Rule("memory.search", ("analyst",), READ),
        Rule("history.capture", ("recorder",), CAPTURE),
        Rule("item.edit", ("developer",), WRITE),
        Rule("risk.check", ("specialist",), READ),
        Rule("suite.run", ("tester",), READ),
        Rule("diff.review", ("reviewer",), READ),
    )
    grants = (
        Mandate("triage", SCOPE, (KEY,), ("issue.read",), READ, expires),
        Mandate("search", SCOPE, (KEY,), ("memory.search",), READ, expires),
    )
    offers = (
        Offer("local", "triage", "issue.read", READ, "simulation", local=True),
        Offer("local", "analyst", "memory.search", READ, "simulation", local=True),
    )
    if approved:
        grants += (
            Mandate("checkpoints", SCOPE, (FILE,), ("history.capture",), CAPTURE, expires),
            Mandate("change", SCOPE, (FILE,), ("item.edit",), WRITE, expires, basis=(S0,)),
            Mandate("checks", SCOPE, (FILE,), ("risk.check", "suite.run", "diff.review"),
                    READ, expires),
        )
        offers += (
            Offer("history-A", "recorder", "history.capture", CAPTURE, "simulation"),
            Offer("dev-A", "developer", "item.edit", WRITE, "simulation"),
            Offer("risk-C", "specialist", "risk.check", READ, "simulation"),
            Offer("test-A", "tester", "suite.run", READ, "simulation"),
        )
        if reviewer:
            offers += (Offer("review-B", "reviewer", "diff.review", READ, "simulation"),)
    return (Context(SCOPE, rules, grants),
            Capabilities(SCOPE.client, SCOPE.session, offers, delegate=approved))


def prepared() -> dict[str, Reply]:
    # Identités fictives, aucune lecture de fichier. La recette F03 réelle est dans les tests.
    root, path = PurePosixPath("/sample"), PurePosixPath("ticket")
    permission = policy.Decision(policy.Context(root, "sample", "direct"),
                                 policy.READ, "allowed", (), relative_response=path)
    ticket = Observation("sample", KEY, "direct", "local_file", NOW, "Bug", "catalog",
                         "Exemple", source_path=root / path)
    searched = memory.Scope("sample", "repo-A", "w1")

    def point(identity, before=None):
        request = history.Request(identity, SCOPE.at, (FILE,), history.Limits(64, 64, 128),
                                  before=before)
        checkpoint = history.Checkpoint(request, identity * 64)
        return history.Result(True, True, (FILE,), (), checkpoint)

    initial = point("a")
    final = point("b", initial.checkpoint)
    return {
        "try-ticket": ticket_report(SCOPE, KEY, permission, ticket, NOW, HOUR * 2),
        "try-memory": memory_report(SCOPE, KEY, searched, KEY, ()),
        "try-before": history_report(SCOPE, "before", (FILE,), initial, initial, (S0,), (S0,)),
        "try-edit": Reply("succeeded", "change_observed", (S1,)),
        "try-after": history_report(SCOPE, "after", (FILE,), final, final, (S1,), (S1,),
                                    before=initial.checkpoint),
        "try-risk": Reply("succeeded", "risk_checked", observed_at=NOW),
        "try-tests": Reply("succeeded", "suite_passed"),
        "try-review": Reply("succeeded", "review_accepted"),
    }


def run(name: str) -> dict:
    delayed = name == "resume"
    replies = prepared()
    late = replies["try-edit"]
    if delayed:
        replies["try-edit"] = None
    sim = Simulator(replies)
    driver = Coordinator(scenario(), sim)
    now = NOW
    context, caps = permissions()
    timeline = []

    def next_step():
        choice = decide(driver.state, context, caps, now)
        timeline.append(dict(at=now.isoformat(), action=choice.action, reason=choice.reason,
                             task=choice.task.id if choice.task else None, actor=choice.actor,
                             resume=choice.resume))
        return choice

    def advance():
        for _ in range(len(driver.state.plan.tasks) + 1):
            choice = next_step()
            if choice.action != "launch":
                return choice
            driver.dispatch(choice, context, caps, now, attempt_id="try-" + choice.task.id)
            if driver.state.pending:
                return next_step()
        raise RuntimeError("no_progress")

    initial = advance()
    if initial.action == "authorize":
        timeline.append({"event": "mandate_granted"})
        context, caps = permissions(approved=True, reviewer=name != "no_review")
        final = advance()
    else:
        final = initial
    if delayed and driver.state.pending:
        driver = Coordinator(driver.state, sim)
        now += HOUR
        timeline.append({"event": "expired"})
        next_step()
        context, caps = permissions(approved=True, expires=now + HOUR)
        timeline.append({"event": "renewed"})
        next_step()
        answer = late.bind(driver.state.pending, now)
        driver.state = apply(driver.state, answer, context, caps, now)
        driver.state = apply(driver.state, answer, context, caps, now)
        timeline.append({"event": "late_result_replayed"})
        final = next_step()

    state = driver.state
    repeated = decide(state, context, caps, now)
    actors = ("local", "history-A", "dev-A", "risk-C", "test-A", "review-B")
    return dict(
        status=final.action, reason=final.reason, stable=repeated == final,
        chronology=timeline, statuses=statuses(state, context, caps, now),
        calls={actor: sim.calls[actor] for actor in actors},
        cycles={kind: state.cycles(KEY, kind) for kind in ("validation", "review")},
        proofs=[dict(attempt=a.id, task=a.task.id, operation=a.task.operation,
                     actor=a.result.actor, origin=a.result.origin, evidence=a.result.evidence,
                     at=a.result.at.isoformat(),
                     checked=[f.version for f in a.result.inputs],
                     produced=[f.version for f in a.result.produced], cost=a.result.cost)
                for a in state.attempts if a.result],
        limits=["simulation", "in_memory", "cost_unknown"],
    )


def matches(name: str, report: dict) -> bool:
    expected = {
        "nominal": ("done", "complete", 8),
        "no_review": ("blocked", "independent_unavailable", 7),
        "resume": ("blocked", "reconciliation_required", 4),
    }
    status, reason, count = expected[name]
    steps = ["ticket", "memory", "before", "edit", "after", "risk", "tests", "review"][:count]
    stops = [d["reason"] for d in report["chronology"] if d.get("action") in ("wait", "blocked")]
    return (
        report["stable"] and (report["status"], report["reason"]) == (status, reason)
        and [p["task"] for p in report["proofs"]] == steps
        and all(report["statuses"][step] == "succeeded" for step in steps)
        and report["chronology"][2]["reason"] == "mandate_required"
        and report["calls"] == {"local": 2, "dev-A": 1, "history-A": 1 if count == 4 else 2,
                                "risk-C": int(count > 4), "test-A": int(count > 4),
                                "review-B": int(count == 8)}
        and report["cycles"] == {"validation": int(count > 4), "review": int(count == 8)}
        and (name != "resume" or stops == ["pending", "uncertain", "pending", reason])
    )


def main() -> int:
    reports = {name: run(name) for name in ("nominal", "no_review", "resume")}
    scope = dict(project=SCOPE.project, repository=SCOPE.at.repository,
                 worktree=SCOPE.at.worktree, ticket=KEY)
    print(json.dumps({"simulation": True, "scope": scope, "scenarios": reports}, sort_keys=True))
    return 0 if all(matches(name, data) for name, data in reports.items()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
