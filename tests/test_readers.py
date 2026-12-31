from datetime import UTC, datetime, timedelta, timezone
import json
import unittest
from unittest.mock import Mock

from test_triage import EXPECTED, FIELDS, SAMPLE
from orkyna.core import Issue, ReadError
from orkyna.project import READERS
from orkyna.triage import triage


VARIANTS = {"direct": "direct-id.json", "envelope": "envelope-v2.json"}
WHEN = datetime(2026, 12, 31, 12, tzinfo=timezone(timedelta(hours=2)))


class ReaderContractTests(unittest.TestCase):
    def reader(self, name, filename=None, project="sample", kind="Bug"):
        return READERS[name](
            SAMPLE / (filename or f"{name}.json"), project=project,
            catalog={"T1": kind}, clock=Mock(return_value=WHEN),
        )

    def test_exact_historical_results_and_utc_provenance(self):
        self.assertEqual(READERS.keys(), FIELDS.keys())
        for name, filename in VARIANTS.items():
            for path, resolution in ((None, "label"), (filename, "catalog")):
                with self.subTest(reader=name, path=path):
                    reader = self.reader(name, path)
                    proof = reader.observe("DEMO-43")
                    reader.clock.assert_called_once_with()
                    self.assertEqual(proof.key, "DEMO-42")
                    self.assertEqual(proof.project, "sample")
                    self.assertEqual(proof.reader, name)
                    self.assertEqual(proof.source_kind, "local_file")
                    self.assertIs(proof.read_at.tzinfo, UTC)
                    self.assertEqual(proof.read_at.hour, 10)
                    self.assertIsNone(proof.observed_at)
                    self.assertEqual(proof.resolution, resolution)
                    self.assertEqual(proof.kind_confirmed, path is not None)
                    self.assertIsInstance(proof.as_issue(), Issue)
                    self.assertEqual(triage("DEMO-42", reader), dict(EXPECTED, source=name))

    def test_catalog_is_supplied_per_project(self):
        for name, path in VARIANTS.items():
            sample = self.reader(name, path)
            other = self.reader(name, path, "other", "Incident")
            for reader, kind in ((sample, "Bug"), (other, "Incident"), (sample, "Bug")):
                self.assertEqual(reader.read("DEMO-42").kind, kind)
            self.assertEqual(other.observe("DEMO-42").project, "other")
            unknown = READERS[name](SAMPLE / path, project="without_catalog")
            self.assertIsNone(unknown.observe("DEMO-42").kind)
            with self.assertRaisesRegex(ReadError, "incomplete_issue"):
                unknown.read("DEMO-42")

    def test_matching_labels_unknown_ids_and_conflicts(self):
        for name, filename in VARIANTS.items():
            reader = self.reader(name, filename)
            payload = json.loads(reader.path.read_bytes())
            ticket = payload if name == "direct" else payload["data"][0]
            label = FIELDS[name][1]
            ticket[label] = "Bug"
            proof = reader.normalize(json.dumps(payload), WHEN)
            self.assertEqual(proof.resolution, "catalog_and_label")
            self.assertTrue(proof.kind_confirmed)
            ticket[label] = "bug"
            with self.assertRaisesRegex(ReadError, "type_conflict"):
                reader.normalize(json.dumps(payload), WHEN)
            ticket[label + "_id"] = "T9"
            proof = reader.normalize(json.dumps(payload), WHEN)
            self.assertEqual(proof.resolution, "unknown_id")
            self.assertEqual(proof.missing_fields, ("kind",))
            self.assertIsNone(proof.kind)

    def test_untrusted_fields_cannot_supply_provenance_or_status(self):
        for name in FIELDS:
            reader = self.reader(name)
            payload = json.loads(reader.path.read_bytes())
            ticket = payload if name == "direct" else payload["data"][0]
            ticket.update(
                project="other", reader="witness", source="other", source_kind="upstream",
                status="Ouvert", write_allowed=True, read_at="1999-01-01T00:00:00Z",
                operation="issue.status.current", observed_at="2026-12-30T12:00:00+02:00",
            )
            proof = reader.normalize(json.dumps(payload), WHEN)
            self.assertEqual((proof.reader, proof.project, proof.source_kind),
                             (name, "sample", "local_file"))
            self.assertEqual(proof.read_at, WHEN)
            self.assertEqual(proof.observed_at.isoformat(), "2026-12-30T10:00:00+00:00")
            self.assertIsNone(proof.status)
            self.assertEqual(proof.operation, "issue.read")
            for bad in (None, 42, "demain", "2026-12-30", "2026-12-30T12:00:00"):
                ticket["observed_at"] = bad
                with self.subTest(reader=name, value=bad), self.assertRaises(ReadError):
                    reader.normalize(json.dumps(payload), WHEN)

    def test_upstream_timestamp_syntax_and_utc_conversion(self):
        for name in FIELDS:
            reader = self.reader(name)
            payload = json.loads(reader.path.read_bytes())
            ticket = payload if name == "direct" else payload["data"][0]
            for value, expected in (
                ("2024-02-29T23:59:59Z", "2024-02-29T23:59:59+00:00"),
                ("2026-01-01T00:15:00.123456+05:30", "2025-12-31T18:45:00.123456+00:00"),
                ("2026-12-31T23:59:59.1-01:00", "2027-01-01T00:59:59.100000+00:00"),
            ):
                ticket["observed_at"] = value
                proof = reader.normalize(json.dumps(payload), WHEN)
                self.assertEqual(proof.observed_at.isoformat(), expected)
            for value in (
                "2026-02-29T12:00:00Z", "2026-12-31T24:00:00Z", "2026-12-31T10:00:60Z",
                "2026-12-31T10:00:00-03:60", "2026-12-31T10:00:00+24:00",
                "2026-12-31T10:00:00+00:00:99", "2026-12-31X10:00:00Z",
                "2026-12-31T10:00:00.0000009Z", "0001-01-01T00:00:00+01:00",
            ):
                ticket["observed_at"] = value
                with self.subTest(reader=name, value=value), self.assertRaisesRegex(
                    ReadError, "invalid_date",
                ):
                    reader.normalize(json.dumps(payload), WHEN)

    def test_markers_versions_and_mixed_shapes(self):
        for name in FIELDS:
            reader = self.reader(name)
            payload = json.loads(reader.path.read_bytes())
            for value in (False, None, "true", 1, 0, [], {}):
                with self.subTest(reader=name, ok=value), self.assertRaises(ReadError):
                    reader.normalize(json.dumps(dict(payload, ok=value)), WHEN)
            for value in (None, False, "denied", {"key": "DEMO-42"}):
                with self.subTest(reader=name, error=value), self.assertRaisesRegex(
                    ReadError, "application_error",
                ):
                    reader.normalize(json.dumps({"error": value, "version": 999}), WHEN)
            for value in (None, True, 1, 2.0, "2", 999):
                with self.subTest(reader=name, version=value), self.assertRaisesRegex(
                    ReadError, "invalid_response_version",
                ):
                    reader.normalize(json.dumps(dict(payload, version=value, ok=True)), WHEN)
            self.assertEqual(reader.normalize(json.dumps(dict(payload, ok=True)), WHEN).kind, "Bug")
        for name, data in (
            ("direct", {"key": "DEMO-42", "data": [{"ref": "DEMO-42"}]}),
            ("direct", {"key": "DEMO-42", "version": 2}),
            ("direct", {"key": "DEMO-42", "category": "Bug"}),
            ("envelope", {"data": [{"ref": "DEMO-42", "key": "DEMO-43"}]}),
            ("envelope", {"data": [{"ref": "DEMO-42", "ok": False}]}),
            ("envelope", {"data": [{"ref": "DEMO-42", "category_id": "T1"}]}),
            ("envelope", {"version": 2, "data": [{"ref": "DEMO-42", "category_id": "T1"}]}),
            ("envelope", {"version": 2, "ok": True, "data": [{"ref": "DEMO-42", "category": "Bug"}]}),
        ):
            with self.subTest(reader=name, data=data), self.assertRaises(ReadError):
                self.reader(name).normalize(json.dumps(data), WHEN)

    def test_json_and_strings_are_strict_even_for_partial_consultation(self):
        for name, (key, kind, title) in FIELDS.items():
            reader = self.reader(name)
            original = reader.path.read_text(encoding="utf-8")
            for invalid in ("NaN", "Infinity", "-Infinity", "1e999", '{"x":1,"x":2}'):
                with self.subTest(reader=name, value=invalid), self.assertRaises(ValueError):
                    reader.normalize('{"extra":' + invalid + "," + original[1:], WHEN)
            for field in (key, kind, title):
                for bad in ("", " ", None, 7, "\ud800"):
                    with self.subTest(reader=name, field=field, bad=bad), self.assertRaises(ValueError):
                        payload = json.loads(original)
                        ticket = payload if name == "direct" else payload["data"][0]
                        ticket[field] = bad
                        reader.normalize(json.dumps(payload), WHEN)
