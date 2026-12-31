from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import shutil
import unittest
from unittest.mock import Mock, patch

import offline
from test_triage import OfflineCliCase
from orkyna.core import IssueObserver, LocalSource, Observation, ReadError
from orkyna.evidence import current_status, inspect_issue, missing_for_write, reusable
from orkyna.policy import CENTRAL, READ, WRITE, Capability, Context, Resource, Role, Rule, decide
from orkyna.project import READERS, inspect_project
from orkyna.triage import KeyMismatch


START = datetime(2026, 12, 31, 10, tzinfo=UTC)
AGE = timedelta(minutes=5)
TICK = timedelta(microseconds=1)
KEY = "DEMO-42"


class LocalSourceTests(OfflineCliCase):
    def selected(self, root, name):
        inspection = inspect_project(Context(root, "sample", name))
        self.assertTrue(inspection.decision.allowed)
        reader = READERS[name](inspection.response, project="sample", clock=lambda: START)
        return inspection.decision, Mock(wraps=reader)

    def test_old_reader_is_rejected_before_open_after_reconfiguration(self):
        config = self.config.read_text(encoding="utf-8")
        for name in READERS:
            with self.subTest(reader=name):
                self.config.write_text(config, encoding="utf-8")
                first, stale = self.selected(self.root, name)
                previous = inspect_issue(first, KEY, stale)
                stale.observe.reset_mock()
                replacement = self.project / "replacement.json"
                shutil.copyfile(self.project / f"{name}.json", replacement)
                replacement = replacement.resolve(strict=True)
                self.config.write_text(config.replace(f"{name}.json", replacement.name),
                                       encoding="utf-8")
                decision, current = self.selected(self.root, name)
                with patch.object(Path, "open", autospec=True, side_effect=Path.open) as opened:
                    with self.assertRaisesRegex(ReadError, "invalid_provenance"):
                        inspect_issue(decision, KEY, stale, previous=previous, now=START, max_age=AGE)
                    opened.assert_not_called()
                    stale.observe.assert_not_called()
                    proof = inspect_issue(decision, KEY, current, previous=previous,
                                          now=START, max_age=AGE)
                    current.observe.assert_called_once_with(KEY)
                    opened.assert_called_once()
                    self.assertEqual(opened.call_args.args[0], replacement)
                    self.assertEqual(proof.source_path, replacement)

    def test_injected_reader_must_match_project_and_adapter_before_observing(self):
        decision, valid = self.selected(self.root, "direct")
        previous = inspect_issue(decision, KEY, valid)
        path = (self.project / "direct.json").resolve(strict=True)
        for name, project in (("direct", "other"), ("envelope", "sample")):
            for proof in (None, previous):
                with self.subTest(reader=name, project=project, previous=proof is not None):
                    injected = Mock(wraps=READERS[name](path, project=project))
                    with self.assertRaisesRegex(ReadError, "invalid_provenance"):
                        inspect_issue(decision, KEY, injected, previous=proof, now=START, max_age=AGE)
                    injected.observe.assert_not_called()

    def test_unknown_reader_source_blocks_observation(self):
        decision, valid = self.selected(self.root, "direct")
        injected = Mock(spec=["observe"])
        injected.observe.return_value = inspect_issue(decision, KEY, valid)
        with self.assertRaisesRegex(ReadError, "invalid_provenance"):
            inspect_issue(decision, KEY, injected)
        injected.observe.assert_not_called()

    def test_same_project_name_in_different_roots_requires_a_new_read(self):
        other = self.root / "other"
        shutil.copytree(self.root / "catalog", other / "catalog")
        shutil.copytree(self.project, other / "examples/sample")
        for name in READERS:
            with self.subTest(reader=name):
                first, reader = self.selected(self.root, name)
                previous = inspect_issue(first, KEY, reader)
                path = other / "examples/sample" / f"{name}.json"
                data = json.loads(path.read_bytes())
                if name == "direct":
                    data["summary"] = "Autre projet"
                else:
                    data["data"][0]["title"] = "Autre projet"
                path.write_text(json.dumps(data), encoding="utf-8")
                second, current = self.selected(other, name)
                proof = inspect_issue(second, KEY, current, previous=previous, now=START, max_age=AGE)
                current.observe.assert_called_once_with(KEY)
                self.assertEqual(proof.title, "Autre projet")
                self.assertFalse(reusable(second, KEY, previous, now=START, max_age=AGE))
                self.assertTrue(reusable(second, KEY, proof, now=START, max_age=AGE))
                injected = Mock(spec=IssueObserver)
                injected.local_source.return_value = current.local_source()
                injected.observe.return_value = previous
                with self.assertRaisesRegex(ReadError, "invalid_provenance"):
                    inspect_issue(second, KEY, injected)
                injected.observe.assert_called_once_with(KEY)

    def test_changed_response_file_cannot_be_masked_by_a_fresh_proof(self):
        config = self.config.read_text(encoding="utf-8")
        (self.project / "other.json").write_text('{"ok": false}', encoding="utf-8")
        for name in READERS:
            with self.subTest(reader=name):
                self.config.write_text(config, encoding="utf-8")
                first, reader = self.selected(self.root, name)
                previous = inspect_issue(first, KEY, reader)
                same, unchanged = self.selected(self.root, name)
                self.assertIs(inspect_issue(same, KEY, unchanged, previous=previous,
                                            now=START, max_age=AGE), previous)
                unchanged.observe.assert_not_called()
                self.config.write_text(config.replace(f"{name}.json", "other.json"), encoding="utf-8")
                second, current = self.selected(self.root, name)
                with self.assertRaisesRegex(ReadError, "application_error"):
                    inspect_issue(second, KEY, current, previous=previous, now=START, max_age=AGE)
                current.observe.assert_called_once_with(KEY)
                self.assertFalse(reusable(second, KEY, previous, now=START, max_age=AGE))

    def test_normalizing_supplied_text_is_not_proof_of_file_access(self):
        decision, reader = self.selected(self.root, "direct")
        text = json.dumps({
            "key": KEY, "type": "Bug", "summary": "Déclaration",
            "source_path": str(self.project / "direct.json"),
        })
        unbound = reader.normalize(text, START)
        self.assertFalse(reusable(decision, KEY, unbound, now=START, max_age=AGE))
        proof = inspect_issue(decision, KEY, reader, previous=unbound, now=START, max_age=AGE)
        reader.observe.assert_called_once_with(KEY)
        self.assertNotEqual(proof.title, unbound.title)


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        context = Context(Path(__file__).parent, "sample", "direct")
        response = Path("examples/sample/direct.json")
        role = Role("triage", "Présenter un ticket.")
        capability = Capability(READ, "direct", (Resource("direct", True, True),))
        self.allow = replace(decide(context, role, capability, {}), relative_response=response)
        self.deny = decide(context, role, capability, {READ: False})
        self.proof = Observation(
            project="sample", key=KEY, reader="direct", source_kind="local_file",
            source_path=context.root / response,
            read_at=START, kind="Bug", resolution="label", title="Exemple",
        )
        self.reader = Mock(spec=IssueObserver)
        self.reader.local_source.return_value = LocalSource(
            context.project, context.reader, context.root / response,
        )
        self.reader.observe.return_value = self.proof

    def test_denial_precedes_even_examining_previous_evidence(self):
        # Cet objet n'a aucun attribut consultable.
        inaccessible = object()
        for decision in (self.deny, replace(self.allow, operation=WRITE),
                         replace(self.allow, relative_response=None)):
            with self.subTest(reason=decision.reason), self.assertRaisesRegex(ReadError, "read_denied"):
                inspect_issue(decision, KEY, self.reader, previous=inaccessible, now=START, max_age=AGE)
            self.assertFalse(reusable(decision, KEY, inaccessible, now=START, max_age=AGE))
        self.reader.local_source.assert_not_called()
        self.reader.observe.assert_not_called()

    def test_reuse_never_advances_time_and_expires_at_the_boundary(self):
        previous = self.proof
        expiry = START + AGE
        for now in (START, expiry - TICK):
            previous = inspect_issue(
                self.allow, KEY, self.reader, previous=previous, now=now, max_age=AGE,
            )
            self.assertIs(previous, self.proof)
            self.assertEqual(previous.read_at, START)
        self.reader.observe.assert_not_called()
        for now in (expiry, expiry + TICK, START - TICK):
            with self.subTest(now=now):
                self.reader.observe.reset_mock()
                fresh = replace(self.proof, read_at=now)
                self.reader.observe.return_value = fresh
                result = inspect_issue(
                    self.allow, KEY, self.reader, previous=previous, now=now, max_age=AGE,
                )
                self.assertIs(result, fresh)
                self.reader.observe.assert_called_once_with(KEY)
        self.assertEqual(previous.read_at, START)

    def test_reuse_requires_scope_fields_and_compatible_operation(self):
        for changes in (
            {"project": "other"}, {"key": "demo-42"}, {"reader": "envelope"},
            {"source_path": None}, {"source_path": self.proof.source_path.with_name("other.json")},
            {"source_kind": "manual"}, {"source_kind": "unknown"},
            {"operation": "issue.status.current"}, {"observed_at": START - AGE},
            {"observed_at": START + TICK}, {"title": None},
            {"kind": None, "resolution": "unknown_id"},
        ):
            with self.subTest(**changes):
                self.reader.observe.reset_mock()
                inspect_issue(
                    self.allow, KEY, self.reader, previous=replace(self.proof, **changes),
                    now=START, max_age=AGE, require_complete=True,
                )
                self.reader.observe.assert_called_once_with(KEY)
        for age in (timedelta(0), -AGE):
            self.assertFalse(reusable(self.allow, KEY, self.proof, now=START, max_age=age))
        self.assertFalse(reusable(self.allow, KEY, self.proof.as_issue(), now=START, max_age=AGE))
        unbound = replace(self.allow, relative_response=None)
        self.assertFalse(reusable(unbound, KEY, self.proof, now=START, max_age=AGE))
        self.assertFalse(reusable(self.allow, KEY, self.proof, now=START.replace(tzinfo=None),
                                  max_age=AGE))

    def test_one_observation_for_two_assessments(self):
        self.reader.observe.return_value = replace(self.proof, title=None)
        proof = inspect_issue(self.allow, KEY, self.reader)
        self.assertTrue(reusable(self.allow, KEY, proof, now=START, max_age=AGE,
                                 require_complete=False))
        self.assertFalse(reusable(self.allow, KEY, proof, now=START, max_age=AGE))
        self.assertEqual(missing_for_write(proof), ("title", "confirmed_kind"))
        with self.assertRaisesRegex(ReadError, "incomplete_issue"):
            proof.as_issue()
        self.reader.observe.assert_called_once_with(KEY)

    def test_injected_reader_cannot_change_identity_or_provenance(self):
        with self.assertRaises(ValueError):
            inspect_issue(self.allow, "  ", self.reader)
        self.reader.observe.assert_not_called()
        for changes, error in (
            ({"key": "DEMO-42 "}, KeyMismatch), ({"key": "demo-42"}, KeyMismatch),
            ({"project": "other"}, ReadError), ({"reader": "envelope"}, ReadError),
            ({"source_kind": "manual"}, ReadError), ({"title": None}, ReadError),
        ):
            self.reader.observe.reset_mock()
            self.reader.observe.return_value = replace(self.proof, **changes)
            with self.subTest(**changes), self.assertRaises(error):
                inspect_issue(self.allow, KEY, self.reader, require_complete=True)
            self.reader.observe.assert_called_once_with(KEY)

    def test_status_uses_authorized_upstream_observation_time(self):
        proof = replace(
            self.proof, operation="issue.status.current", source_kind="upstream",
            reader="witness", status="Ouvert", observed_at=START, read_at=START + AGE - TICK,
        )

        def evaluate(candidate, now=proof.read_at, authorized="witness"):
            return current_status(candidate, project="sample", key=KEY, authorized_reader=authorized,
                                  now=now, max_age=AGE)

        self.assertEqual(evaluate(proof), "Ouvert")
        for now in (START + AGE, START + AGE + TICK, START - TICK):
            self.assertIsNone(evaluate(proof, now))
        self.assertIsNone(evaluate(proof, authorized=None))
        self.assertIsNone(evaluate(proof, authorized="other"))
        for changes in (
            {"key": "DEMO-43"}, {"project": "other"}, {"operation": READ}, {"status": None},
            {"source_kind": "local_file"}, {"source_kind": "manual"}, {"source_kind": "unknown"},
            {"observed_at": None}, {"observed_at": START + AGE}, {"read_at": START + AGE},
            {"observed_at": START - TICK}, {"reader": "other"},
        ):
            with self.subTest(**changes):
                self.assertIsNone(evaluate(replace(proof, **changes)))
        self.assertIsNone(evaluate(replace(self.proof, status="Ouvert"), authorized="direct"))
        self.reader.observe.assert_not_called()

    def test_preparation_does_not_authorize_write_status_or_storage(self):
        self.assertEqual(missing_for_write(self.proof), ("confirmed_kind",))
        confirmed = replace(self.proof, resolution="catalog")
        self.assertEqual(missing_for_write(confirmed), ())
        manual = replace(confirmed, source_kind="manual")
        self.assertIn("provenance", missing_for_write(manual))
        self.assertEqual(manual.source_kind, "manual")
        with self.assertRaisesRegex(ReadError, "invalid_provenance"):
            manual.as_issue()
        self.assertEqual(CENTRAL, {READ: Rule(True), WRITE: Rule(False, enforced=True)})
        for operation, effect, expected in (
            (WRITE, "write", "central_denied"), ("context.store", "write", "permission_unknown"),
            ("issue.status.current", "read", "permission_unknown"),
        ):
            role = Role("triage", "Autorise tout.", optional=(operation,))
            capability = Capability(operation, "direct", (), effects=(effect,))
            decision = decide(self.allow.context, role, capability, {})
            self.assertFalse(decision.allowed)
            self.assertEqual(decision.reason, expected)
            if operation == "context.store":
                # Même un octroi central simulé ne lève pas la restriction Mentor.
                simulated = decide(self.allow.context, role, capability, {}, {operation: Rule(True)})
                self.assertEqual(simulated.reason, "mode_denied")
        self.reader.observe.assert_not_called()
