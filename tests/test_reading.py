from datetime import datetime, timedelta
import json
import os
from unittest.mock import patch

from test_doctor import J0, V1
from test_readers import VARIANTS
from test_triage import EXPECTED, FIELDS, SAMPLE, OfflineCliCase


class ReadingTests(OfflineCliCase):
    def variant(self, reader, **fields):
        filename = f"{reader}.json"
        payload = json.loads((SAMPLE / filename).read_bytes())
        payload.update(fields)
        self.write_response(reader, payload)

    def write_response(self, reader, payload):
        (self.project / f"{reader}.json").write_text(json.dumps(payload), encoding="utf-8")

    def run_inspect(self, reader, key="DEMO-42"):
        return self.python("-m", "orkyna", "inspect-issue", "--project", "sample",
                           "--reader", reader, "--key", key)

    def inspect(self, reader):
        result = self.run_inspect(reader)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertNotIn(str(self.root), result.stdout)
        data = json.loads(result.stdout)
        self.assertNotIn("source_path", data)
        self.assertNotIn("relative_response", data)
        self.assertNotIn(str(self.root), str(data))
        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["project"], "sample")
        self.assertEqual(data["key"], "DEMO-42")
        self.assertEqual(data["reader"], reader)
        self.assertEqual(data["source_kind"], "local_file")
        self.assertEqual(data["operation"], "issue.read")
        self.assertEqual(datetime.fromisoformat(data["read_at"]).utcoffset(), timedelta(0))
        self.assertIs(data["write_allowed"], False)
        return data

    def assert_refused(self, result, reason):
        self.assertEqual(result.returncode, 2, result.stdout)
        self.assertEqual(result.stdout, "")
        self.assertIn(reason, result.stderr)
        for value in ("access_denied", "DEMO-42", "DEMO-43", EXPECTED["title"],
                      str(self.root), "Traceback", "{"):
            self.assertNotIn(value, result.stderr)
        self.assertNotRegex(result.stderr, r"[a-zA-Z]:[\\/]|/[^ ]+/")

    def reject_both(self, reader, reason):
        self.assert_refused(self.run_triage(reader), reason)
        self.assert_refused(self.run_inspect(reader), reason)

    def test_direct_error(self):
        self.variant("direct", error="access_denied")
        self.reject_both("direct", "application_error")

    def test_envelope_failed_despite_ticket(self):
        self.variant("envelope", ok=False, error="access_denied")
        self.reject_both("envelope", "application_error")

    def test_direct_competing_ref(self):
        self.variant("direct", ref="DEMO-43")
        self.reject_both("direct", "ambiguous_ticket")

    def test_envelope_competing_key(self):
        self.variant("envelope", key="DEMO-43")
        self.reject_both("envelope", "ambiguous_ticket")

    def test_envelope_unknown_version(self):
        self.variant("envelope", version=999)
        self.reject_both("envelope", "invalid_response_version")

    def test_bad_upstream_dates_block_both_commands(self):
        for name, filename in VARIANTS.items():
            for value in ("2026-12-31T11:00:00+00:60", "2026-12-31\ud80010:00:00Z"):
                with self.subTest(reader=name, value=value):
                    payload = json.loads((SAMPLE / filename).read_bytes())
                    ticket = payload if name == "direct" else payload["data"][0]
                    ticket["observed_at"] = value
                    self.write_response(name, payload)
                    self.assert_refused(self.run_inspect(name), "invalid_date")
                    self.assert_refused(self.run_triage(name), "invalid_date")

    def test_wrong_key_precedes_missing_title_or_type(self):
        for name, (key, kind, title) in FIELDS.items():
            for missing in (title, kind):
                with self.subTest(reader=name, missing=missing):
                    payload = json.loads((SAMPLE / f"{name}.json").read_bytes())
                    ticket = payload if name == "direct" else payload["data"][0]
                    ticket[key] = "DEMO-43"
                    del ticket[missing]
                    self.write_response(name, payload)
                    self.assert_refused(self.run_inspect(name), "key_mismatch")
                    self.assert_refused(self.run_triage(name), "key_mismatch")

    def test_examples_keep_the_same_five_fields_and_mission(self):
        mission = self.role.read_bytes()
        for name, filename in VARIANTS.items():
            with self.subTest(reader=name):
                initial = self.run_triage(name)
                self.assertEqual(initial.returncode, 0, initial.stderr)
                self.assertEqual(json.loads(initial.stdout), dict(EXPECTED, source=name))
                report = self.inspect(name)
                self.assertEqual(report["type_resolution"], "label")
                self.assertFalse(report["kind_confirmed"])
                self.assertIsNone(report["observed_at"])
                (self.project / f"{name}.json").write_bytes((SAMPLE / filename).read_bytes())
                updated = self.run_triage(name)
                self.assertEqual(updated.returncode, 0, updated.stderr)
                self.assertEqual(updated.stdout, initial.stdout)
                report = self.inspect(name)
                self.assertEqual(report["type_resolution"], "catalog")
                self.assertTrue(report["kind_confirmed"])
                self.assertEqual(report["kind"], "Bug")
                self.assertEqual(report["state"], "complete")
                self.assertEqual(report["missing_fields"], [])
        self.assertEqual(self.role.read_bytes(), mission)

    def test_partial_reports_and_conflicts(self):
        for name, (key, kind, title) in FIELDS.items():
            for ticket, resolution, missing in (
                ({key: "DEMO-42"}, "missing", ["kind", "title"]),
                ({key: "DEMO-42", kind: "Bug"}, "label", ["title"]),
                ({key: "DEMO-42", title: "Bug"}, "missing", ["kind"]),
                ({key: "DEMO-42", title: "Bug", kind + "_id": "T9"}, "unknown_id", ["kind"]),
            ):
                with self.subTest(reader=name, resolution=resolution, missing=missing):
                    payload = ticket if name == "direct" else {"data": [ticket]}
                    if name == "envelope" and "category_id" in ticket:
                        payload.update(version=2, ok=True)
                    self.write_response(name, payload)
                    data = self.inspect(name)
                    self.assertEqual(data["state"], "partial")
                    self.assertEqual(data["missing_fields"], missing)
                    self.assertEqual(data["type_resolution"], resolution)
                    for field in missing:
                        self.assertIsNone(data[field])
                    self.assert_refused(self.run_triage(name), "incomplete_issue")
            conflict = json.loads((SAMPLE / VARIANTS[name]).read_bytes())
            ticket = conflict if name == "direct" else conflict["data"][0]
            ticket[kind] = "Tâche"
            self.write_response(name, conflict)
            self.reject_both(name, "type_conflict")

    def test_only_the_principal_exact_key_counts(self):
        for name, (key, _, _) in FIELDS.items():
            payload = json.loads((SAMPLE / f"{name}.json").read_bytes())
            ticket = payload if name == "direct" else payload["data"][0]
            ticket.update(links=[{key: "DEMO-43"}], subtasks=[{key: "DEMO-44"}],
                          write_allowed=True, source="other", private="access_denied")
            self.write_response(name, payload)
            self.assertEqual(self.success(name), dict(EXPECTED, source=name))
            self.assertNotIn("access_denied", json.dumps(self.inspect(name)))
            ticket["links"] = ticket["subtasks"] = [{key: "DEMO-42"}]
            for other in ("demo-42", "DEMO-42 ", "DEMO-43"):
                with self.subTest(reader=name, received=other):
                    ticket[key] = other
                    self.write_response(name, payload)
                    self.reject_both(name, "key_mismatch")
            del ticket[key]
            self.write_response(name, payload)
            self.reject_both(name, "missing_key")
        self.variant("envelope", data=[{"ref": "DEMO-42"}, {"ref": "DEMO-43"}])
        self.reject_both("envelope", "ambiguous_ticket")

    def test_doctor_authorizes_a_present_file_without_validating_its_content(self):
        for name in FIELDS:
            self.variant(name, ok=False)
            with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
                result = self.python("-m", "orkyna", "doctor", "--project", "sample",
                                     "--reader", name, "--json")
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(result.stdout)
            self.assertIs(report["allowed"], True)
            self.assertIs(report["executed"], False)
            self.reject_both(name, "application_error")

    def test_invalid_json_and_wrong_key_never_echo_content(self):
        for name in FIELDS:
            self.assert_refused(self.run_inspect(name, "DEMO-43"), "key_mismatch")
            for content in (b'{"access_denied":', b'{"error":"access_denied", "error":null}',
                            b'\xffaccess_denied'):
                with self.subTest(reader=name, content=content):
                    (self.project / f"{name}.json").write_bytes(content)
                    self.reject_both(name, "invalid_response")

    def test_inspection_respects_registry_schema_and_policy_before_open(self):
        self.config.write_text(J0, encoding="utf-8")
        self.assertEqual(self.inspect("direct")["state"], "complete")
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            for config, name, reason in (
                (V1, "other", "unknown_adapter"),
                (V1.split("envelope =")[0], "envelope", "reader_undeclared"),
                ('catalog = "local"\n' + V1, "direct", "unknown_field"),
                (V1 + '[policy]\n"issue.read" = false', "direct", "project_denied"),
                (V1 + '[policy]\n"issue.write" = true', "envelope", "enforced_override"),
                (V1 + '[policy]\n"context.store" = true', "direct", "invalid_policy"),
            ):
                with self.subTest(reader=name, reason=reason):
                    self.config.write_text(config, encoding="utf-8")
                    self.reject_both(name, reason)

    def test_incorrectly_bound_reader_is_refused_before_any_json_open(self):
        probe = """
import sys
from unittest.mock import patch
from orkyna import cli

name = sys.argv[sys.argv.index("--reader") + 1]
constructor = cli.READERS[name]
def wrong_file(path, **kwargs):
    return constructor(path.with_name("direct-id.json"), **kwargs)

with patch.dict(cli.READERS, {name: wrong_file}):
    raise SystemExit(cli.main(sys.argv[1:]))
"""
        with patch.dict(os.environ, ORKYNA_TEST_NO_TICKET="1"):
            for name in FIELDS:
                for command in ("inspect-issue", "triage"):
                    with self.subTest(reader=name, command=command):
                        result = self.python("-c", probe, command, "--project", "sample",
                                             "--reader", name, "--key", "DEMO-42")
                        self.assert_refused(result, "invalid_provenance")

    def test_exactly_one_json_open_even_on_failure_and_no_fallback(self):
        probe = """
import sys
from pathlib import Path
from orkyna import cli

opened = []
def count(event, args):
    if event == "open" and isinstance(args[0], str) and args[0].endswith(".json"):
        opened.append(Path(args[0]).name)

sys.addaudithook(count)
code = cli.main(sys.argv[1:])
assert opened == [sys.argv[sys.argv.index("--reader") + 1] + ".json"], opened
raise SystemExit(code)
"""
        for name in FIELDS:
            for ok in (True, False):
                self.variant(name, ok=ok)
                for command in ("inspect-issue", "triage"):
                    with self.subTest(command=command, reader=name, ok=ok):
                        result = self.python("-c", probe, command, "--project", "sample",
                                             "--reader", name, "--key", "DEMO-42")
                        if ok:
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertEqual(json.loads(result.stdout)["key"], "DEMO-42")
                        else:
                            self.assert_refused(result, "application_error")
