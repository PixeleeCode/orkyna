"""F07 · Adaptateurs locaux réels, isolés par les doubles et audits de F04 et F05."""

from dataclasses import replace
from unittest.mock import Mock, patch

import offline
from orkyna import memory
from orkyna.history import HistoryError, Limits, Request
from orkyna.workflow import (
    CaptureChecked, CaptureEvidence, Context, Coordinator, Delegation, Fact,
    Mandate, MemoryChecked, Observed, Offer, Plan, Retry, Rule, State, Task,
    apply, decide, report, report_json,
)
from orkyna.workflow.demo import CAPTURE, FILE, HOUR, KEY, NOW, SCOPE, prepared, scenario
from orkyna.workflow.evidence import history_report
from test_history import HistoryCase
from test_memory import A, OTHER, W1, MemoryCase
from test_workflow import CAPS, CTX, EDIT


class LocalHistoryRecovery(HistoryCase):
    def setUp(self):
        super().setUp()
        self.authority.at = SCOPE.at
        self.authority.allowed = {"history.capture", "history.verify"}
        self.request = Request("initial", SCOPE.at, (FILE,), Limits(128, 128, 512))
        self.original = self.observe()
        self.ctx = replace(CTX, mandates=tuple(
            replace(g, basis=self.original) if g.id == "change" else g for g in CTX.mandates
        ))
        self.before = Task("before", "history.capture", "recorder", (FILE,), CAPTURE,
                           "before_verified", expected=self.original, request_id="initial",
                           failure="block_intervention")
        self.edit = replace(EDIT, depends=("before",))
        self.port = Mock(spec=Delegation)
        self.publications = self.enterContext(patch.object(self.store, "publish",
                                                           wraps=self.store.publish))
        self.service = Mock(wraps=self.history)

    def observe(self):
        state = self.tree.read(FILE, 128).state
        return (Fact(FILE, f"{state.sha256}-{state.mode}", "human"),)

    def interrupted(self):
        def submit(attempt):
            self.assertEqual(attempt.request_id, self.request.identity)
            self.capture_result = self.service.capture(self.request)
            self.assertTrue(self.capture_result.success)
            raise TimeoutError

        self.port.submit.side_effect = submit
        state = State(Plan((self.before, self.edit)), SCOPE, self.original)
        driver = Coordinator(state, self.port)
        lost = driver.dispatch(decide(state, self.ctx, CAPS, NOW), self.ctx, CAPS, NOW,
                               attempt_id="send")
        self.assertTrue(lost.pending.lost)
        return lost

    def check(self, state):
        with self.readonly():
            try:
                verified = self.service.verify(self.capture_result.checkpoint)
            except HistoryError:
                verified = None
            observed = self.observe()
            current = apply(state, Observed(SCOPE, observed), self.ctx, CAPS, NOW)
            self.assertEqual(decide(current, self.ctx, CAPS, NOW).reason, "reconciliation_required")
            proof = CaptureEvidence(self.capture_result, verified, self.original, observed)
            event = CaptureChecked("send", SCOPE, NOW, proof)
            checked = apply(current, event, self.ctx, CAPS, NOW)
            again = apply(checked, event, self.ctx, CAPS, NOW)
            self.assertEqual(report_json(report(checked, self.ctx, CAPS, NOW)),
                             report_json(report(again, self.ctx, CAPS, NOW)))
            self.assertEqual(self.port.submit.call_count, 1)
            self.assertEqual(self.service.capture.call_count, 1)
            self.assertEqual(self.publications.call_count, 1)
            self.assertEqual(self.service.verify.call_count, 1)
            return decide(Coordinator(again, self.port).state, self.ctx, CAPS, NOW)

    def test_published_checkpoint_without_acknowledgement(self):
        lost = self.interrupted()
        point = next(self.location.glob("*.point"))
        original = point.read_bytes()
        decision = self.check(lost)
        self.assertEqual((decision.action, decision.task.id), ("launch", "edit"))
        self.assertEqual(point.read_bytes(), original)
        self.assertEqual((self.root / FILE).read_bytes(), b"human edit\n")

    def test_missing_checkpoint(self):
        lost = self.interrupted()
        point = next(self.location.glob("*.point"))
        point.unlink()
        self.assertEqual(self.check(lost).reason, "reconciliation_required")
        self.assertFalse(point.exists())
        self.assertEqual((self.root / FILE).read_bytes(), b"human edit\n")

    def test_corrupt_checkpoint(self):
        lost = self.interrupted()
        point = next(self.location.glob("*.point"))
        point.write_bytes(b"damaged")
        self.assertEqual(self.check(lost).reason, "reconciliation_required")
        self.assertEqual(point.read_bytes(), b"damaged")
        self.assertEqual((self.root / FILE).read_bytes(), b"human edit\n")

    def test_intact_checkpoint_but_human_change(self):
        lost = self.interrupted()
        path = self.root / FILE
        path.write_bytes(b"other edit\n")
        self.assertEqual(self.check(lost).reason, "reconciliation_required")
        self.assertEqual(path.read_bytes(), b"other edit\n")

    def test_memory_refresh_reuses_the_original_publication_after_verify(self):
        search = next(t for t in scenario().plan.tasks if t.id == "memory")
        plan = Plan((replace(search, depends=()), replace(self.before, depends=("memory",)),
                     self.edit))
        initial = self.original + (Fact(KEY, "ticket-v1"), Fact("memory", "v1"))
        driver = Coordinator(State(plan, SCOPE, initial), self.port)

        def submit(attempt):
            if attempt.task.id == "memory":
                return prepared()["try-memory"].bind(attempt, NOW)
            self.capture_result = self.service.capture(self.request)
            verification = self.service.verify(self.capture_result.checkpoint)
            reply = history_report(SCOPE, "before", (FILE,), self.capture_result,
                                   verification, self.original, self.observe())
            return reply.bind(attempt, NOW)

        self.port.submit.side_effect = submit
        for name in ("search", "point"):
            driver.dispatch(decide(driver.state, self.ctx, CAPS, NOW), self.ctx, CAPS, NOW,
                            attempt_id=name)
        with self.readonly():
            refreshed = initial[:-1] + (Fact("memory", "v2"),)
            driver.state = apply(driver.state, Observed(SCOPE, refreshed), self.ctx, CAPS, NOW)
            state = driver.dispatch(decide(driver.state, self.ctx, CAPS, NOW), self.ctx, CAPS,
                                    NOW, attempt_id="refresh")
            self.assertEqual(decide(state, self.ctx, CAPS, NOW).reason,
                             "capture_verification_required")
            verification = self.service.verify(self.capture_result.checkpoint)
            event = CaptureChecked("point", SCOPE, NOW, CaptureEvidence(
                self.capture_result, verification, self.original, self.observe(),
            ))
            checked = apply(state, event, self.ctx, CAPS, NOW)
            self.assertEqual(decide(checked, self.ctx, CAPS, NOW).task.id, "edit")
            self.assertEqual(len(self.store.points(SCOPE.at)), 1)
            self.assertEqual(self.port.submit.call_count, 3)
            self.assertEqual(self.service.capture.call_count, 1)
            self.assertEqual(self.service.verify.call_count, 2)
            self.assertEqual(self.publications.call_count, 1)
            self.assertEqual((self.root / FILE).read_bytes(), b"human edit\n")


class LocalMemoryRecovery(MemoryCase):
    def setUp(self):
        super().setUp()
        self.grant(W1, "memory.reconcile")
        op, effects = "memory.consolidate", ("consolidate",)
        version = memory.Version(A.identity, 1)
        task = Task("save", op, "curator", ("memory",), effects, "stored",
                    memory_version=version)
        self.ctx = Context(SCOPE, (Rule(op, (task.role,), effects),), (
            Mandate("save", SCOPE, task.resources, (op,), effects, NOW + HOUR),
        ))
        offer = Offer("curator-A", task.role, op, effects, "session")
        self.caps = replace(CAPS, offers=(offer,))
        self.port = Mock(spec=Delegation)
        self.commits = self.enterContext(patch.object(self.store, "commit", wraps=self.store.commit))
        self.lookups = self.enterContext(patch.object(self.store, "lookup", wraps=self.store.lookup))
        state = State(Plan((task,)), SCOPE, (Fact("memory", "v0"),))
        self.driver = Coordinator(state, self.port)

    def send(self, identity="request", *, publish=True):
        def submit(attempt):
            if publish:
                self.save(A, request=attempt.request_id)
            raise TimeoutError

        self.port.submit.side_effect = submit
        choice = self.choice(self.driver.state)
        self.assertEqual(choice.action, "launch")
        state = self.driver.dispatch(choice, self.ctx, self.caps, NOW, attempt_id=identity)
        self.driver = Coordinator(state, self.port)
        self.memory = replace(self.memory)  # même InMemoryStore, nouvelle instance du service
        self.assertIs(self.store, self.memory.store)
        return state

    def choice(self, state):
        return decide(state, self.ctx, self.caps, NOW)

    def receipt(self, identity="request"):
        return MemoryChecked(identity, SCOPE, NOW, W1, identity,
                             self.memory.reconcile(W1, identity))

    def test_commit_lost_ack_and_same_store_after_reconstruction(self):
        state = self.send()
        self.assertEqual(self.choice(state).reason, "reconciliation_required")
        proof = self.receipt()
        checked = apply(state, proof, self.ctx, self.caps, NOW)
        self.assertIs(checked, apply(checked, proof, self.ctx, self.caps, NOW))
        self.assertEqual(self.choice(checked).action, "done")
        self.assertIsNone(checked.attempts[0].result)
        count = self.lookups.call_count
        first, second = (report(checked, self.ctx, self.caps, NOW) for _ in range(2))
        self.assertEqual(report_json(first), report_json(second))
        self.assertNotIn(A.content.encode(), report_json(first))
        self.assertEqual(first["attempts"][0]["observed"]["version"],
                         {"identity": A.identity, "revision": 1})
        self.assertEqual(self.lookups.call_count, count)
        self.assertEqual(self.commits.call_count, 1)
        self.assertEqual(self.port.submit.call_count, 1)
        self.assertEqual(self.memory.search(W1), (memory.Entry(A, 1, "active"),))

    def test_receipt_identity_revision_scope_and_mentor(self):
        state = self.send()
        proof = self.receipt()
        for bad in (replace(proof, request_id="other"), replace(proof, searched=OTHER),
                    replace(proof, scope=replace(SCOPE, client="other"))):
            with self.assertRaises(ValueError):
                apply(state, bad, self.ctx, self.caps, NOW)
        for receipt in (memory.Reconciliation("unknown"), memory.Reconciliation("applied"),
                        memory.Reconciliation("applied", memory.Version("B", 1)),
                        memory.Reconciliation("applied", memory.Version("A", 2))):
            checked = apply(state, replace(proof, receipt=receipt), self.ctx, self.caps, NOW)
            self.assertEqual(self.choice(checked).reason, "reconciliation_required")
        count = self.lookups.call_count
        with self.assertRaises(PermissionError):
            replace(self.memory, mode="mentor").reconcile(W1, "request")
        with self.assertRaises(PermissionError):
            apply(state, proof, replace(self.ctx, mode="mentor"), self.caps, NOW)
        self.assertEqual(self.lookups.call_count, count)
        self.assertEqual(self.commits.call_count, 1)
        self.assertEqual(self.port.submit.call_count, 1)

    def test_absence_requires_fresh_decision_and_distinct_attempt(self):
        state = self.send(publish=False)
        proof = self.receipt()
        absent = apply(state, proof, self.ctx, self.caps, NOW)
        self.assertEqual(self.choice(absent).reason, "effect_absent")
        self.assertIsNone(absent.pending)
        self.assertEqual(self.commits.call_count, 0)
        self.assertEqual(report(absent, self.ctx, self.caps, NOW)["tasks"][0]["status"], "absent")
        wrong = replace(proof, receipt=memory.Reconciliation("applied", memory.Version("A", 1)))
        self.assertEqual(self.choice(apply(absent, wrong, self.ctx, self.caps, NOW)).reason,
                         "conflicting_results")
        event = Retry("request", SCOPE)
        with self.assertRaises(PermissionError):
            apply(absent, event, self.ctx, self.caps, NOW + HOUR)
        decided = apply(absent, event, self.ctx, self.caps, NOW)
        self.driver = Coordinator(decided, self.port)
        choice = self.choice(decided)
        with self.assertRaises(ValueError):
            self.driver.dispatch(choice, self.ctx, self.caps, NOW, attempt_id="request")
        with self.assertRaises(PermissionError):
            self.driver.dispatch(choice, self.ctx, self.caps, NOW + HOUR, attempt_id="second")
        self.assertEqual(self.port.submit.call_count, 1)
        lost = self.send("second")
        checked = apply(lost, self.receipt("second"), self.ctx, self.caps, NOW)
        self.assertIs(apply(checked, proof, self.ctx, self.caps, NOW), checked)
        self.assertEqual(self.choice(checked).action, "done")
        self.assertEqual(self.port.submit.call_count, 2)
        self.assertEqual(self.commits.call_count, 1)
        self.assertEqual(self.memory.search(W1), (memory.Entry(A, 1, "active"),))
