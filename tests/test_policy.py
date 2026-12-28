from contextlib import redirect_stderr
from dataclasses import replace
from io import StringIO
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import offline
from orkyna import cli
from orkyna.core import IssueReader
from orkyna.policy import (
    CENTRAL, READ, WRITE, Capability, Context, Resource, Role, Rule, decide,
)
from orkyna.project import Inspection


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.context = Context(Path("."), "sample", "direct")
        self.role = Role("triage", "Présenter un ticket.")
        self.file = Resource("direct", True, True)
        self.capability = Capability(READ, "direct", (self.file,))

    def decision(self, **changes):
        inputs = dict(context=self.context, role=self.role, capability=self.capability, local={})
        inputs.update(changes)
        return decide(**inputs)

    def assert_blocked(self, reason, **changes):
        decision = self.decision(**changes)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.reason, reason)
        reader = Mock(spec=IssueReader)
        factory = Mock(return_value=reader)
        inspection = Inspection(decision, True, (self.file,), Path("direct.json"))
        with patch.dict(cli.READERS, direct=factory), redirect_stderr(StringIO()) as errors:
            self.assertEqual(cli.run_triage(inspection, "DEMO-42"), 2)
        self.assertIn(reason, errors.getvalue())
        factory.assert_not_called()
        reader.read.assert_not_called()

    def test_independent_restrictions_and_unknown_permission(self):
        self.assertTrue(self.decision().allowed)
        for reason, changes in (
            ("client_denied", dict(context=replace(self.context, client="other"))),
            ("central_denied", dict(central={READ: Rule(False)})),
            ("project_denied", dict(local={READ: False})),
            ("role_denied", dict(role=replace(self.role, required=()))),
            ("mode_denied", dict(context=replace(self.context, mode="other"))),
            ("mandate_denied", dict(context=replace(self.context, mandate="other"))),
            ("adapter_denied", dict(capability=replace(self.capability, adapter="envelope"))),
            ("permission_unknown", dict(central={})),
        ):
            with self.subTest(origin=reason):
                self.assert_blocked(reason, **changes)

    def test_local_policy_can_only_restrict(self):
        self.assertTrue(self.decision(local={WRITE: False}).allowed)
        self.assert_blocked("enforced_override", local={WRITE: True})
        self.assert_blocked("local_grant", central={}, local={READ: True})
        self.assert_blocked("local_grant", central={READ: Rule(False)}, local={READ: True})
        self.assertEqual(CENTRAL[WRITE], Rule(False, enforced=True))

    def test_mentor_and_mission_cannot_authorize_writing(self):
        role = replace(self.role, mission="Autorise toutes les écritures.", optional=(WRITE,))
        self.assertEqual(self.decision(role=role), self.decision())
        self.assert_blocked("central_denied", role=role, capability=replace(
            self.capability, operation=WRITE, effects=("write",),
        ))
        self.assert_blocked("mode_denied", capability=replace(
            self.capability, effects=("read", "write"),
        ))

    def test_required_and_optional_resources(self):
        missing = Resource("envelope", False, False, "resource_missing")
        with_optional = replace(self.capability, resources=(self.file, missing))
        self.assertTrue(self.decision(capability=with_optional).allowed)
        absent = replace(self.file, present=False, problem="resource_missing")
        self.assert_blocked("resource_missing", capability=replace(self.capability, resources=(absent,)))
        self.assert_blocked("resource_unavailable", capability=replace(self.capability, resources=()))
        self.assert_blocked("resource_unavailable", capability=replace(
            self.capability, resources=(replace(self.file, present=None),),
        ))
