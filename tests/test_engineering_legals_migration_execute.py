import unittest

from types import SimpleNamespace
from unittest.mock import patch

from engineering.patches.engineering_legals_migration import (
    engineering_legals_migration_execute as execution,
)


class TestMigrationPreparation(unittest.TestCase):

    def setUp(self):

        def throw(message):
            raise ValueError(message)

        fake = SimpleNamespace(
            local=SimpleNamespace(site="test.localhost"),
            throw=throw,
        )

        self.plan = {
            "url": "/files/test.pdf",
            "sha256": "a" * 64,
        }

        self.scan = {
            "scan_errors": [],
            "unexpected_references": [],
        }

        for target, name, value in (
            (execution, "frappe", fake),
            (execution, "_require_administrator", lambda: None),
            (
                execution.privacy,
                "preview_public_attachment",
                lambda url: self.plan,
            ),
            (
                execution.preflight,
                "scan_migration_references",
                lambda plans: self.scan,
            ),
        ):
            p = patch.object(target, name, value)
            p.start()
            self.addCleanup(p.stop)

    def test_prepare_one_validates_references(self):
        result = execution.prepare_one(
            "native", self.plan["url"]
        )
        self.assertFalse(result["approved"])
        self.assertEqual(result["plan"], self.plan)
        self.assertEqual(
            result["approval_digest"],
            execution._plan_digest("native", self.plan),
        )

    def test_prepare_rejects_unexpected_references(self):
        self.scan["unexpected_references"] = ["OTHER"]

        with self.assertRaisesRegex(
            ValueError, "reference check failed"
        ):
            execution.prepare_one("native", self.plan["url"])

    def test_prepare_rejects_scan_errors(self):
        self.scan["scan_errors"] = ["ERROR"]

        with self.assertRaisesRegex(
            ValueError, "reference check failed"
        ):
            execution.prepare_one("native", self.plan["url"])

    def test_unsupported_mode_rejected(self):
        with self.assertRaisesRegex(
            ValueError, "Unsupported migration mode"
        ):
            execution.prepare_one("invalid", self.plan["url"])

    def test_changed_plan_changes_approval_digest(self):
        original = execution._plan_digest("native", self.plan)
        self.plan["sha256"] = "b" * 64

        self.assertNotEqual(
            original,
            execution._plan_digest("native", self.plan),
        )
