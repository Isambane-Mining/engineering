import json
import unittest

from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch

from engineering.patches.engineering_legals_migration import (
    engineering_legals_migration_execute as execution
)


class TestMigrationExecution(unittest.TestCase):

    def setUp(self):

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.site = "kosie.isambane.co.za"
        self.url = "/files/synthetic-test.pdf"

        self.plan = {
            "site": self.site,
            "url": self.url,
            "private_url": "/private/files/synthetic-test.pdf",
        }

        self.digest = execution._plan_digest(
            "native", self.plan
        )

        self.prepared = {
            "site": self.site,
            "mode": "native",
            "plan": self.plan,
            "approval_digest": self.digest,
            "approved": False,
        }

        self.db = MagicMock()

        patches = [
            patch.object(
                execution.frappe,
                "local",
                SimpleNamespace(site=self.site),
            ),
            patch.object(execution.frappe, "db", self.db),
            patch.object(
                execution.frappe,
                "throw",
                side_effect=ValueError("Migration blocked"),
            ),
            patch.object(
                execution,
                "_require_administrator",
            ),
            patch.object(
                execution.frappe.utils,
                "now",
                return_value="2026-12-08 12:00:00",
            ),
            patch.object(
                execution.privacy,
                "apply_public_attachment",
                return_value={"status": "migrated"},
            ),
        ]

        mocks = []

        for item in patches:
            mocks.append(item.start())
            self.addCleanup(item.stop)

        self.authorization = mocks[3]
        self.apply = mocks[5]

    def execute(self, **overrides):

        arguments = {
            "mode": "native",
            "url": self.url,
            "expected_site": self.site,
            "approved_digest": self.digest,
            "backup_reference": "SYNTHETIC-TEST-BACKUP",
            "journal_dir": self.temp.name,
            "references_verified": True,
            "maintenance_confirmed": True,
        }

        arguments.update(overrides)

        with patch.object(
            execution,
            "prepare_one",
            return_value=self.prepared,
        ):
            return execution.execute_one(**arguments)

    def journal_statuses(self):

        files = list(
            Path(self.temp.name).glob("*.jsonl")
        )

        self.assertEqual(len(files), 1)

        return [
            json.loads(line)["status"]
            for line in files[0].read_text().splitlines()
        ]

    def test_prepare_one_validates_references(self):

        with (
            patch.object(
                execution.privacy,
                "preview_public_attachment",
                return_value=self.plan,
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": [],
                    "unexpected_references": {},
                },
            ),
        ):
            result = execution.prepare_one(
                "native", self.url
            )

        self.assertEqual(
            result["approval_digest"], self.digest
        )

        self.assertFalse(result["approved"])

        self.apply.assert_not_called()

    def test_prepare_rejects_unexpected_references(self):

        with (
            patch.object(
                execution.privacy,
                "preview_public_attachment",
                return_value=self.plan,
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": [],
                    "unexpected_references": {
                        self.url: ["Unexpected reference"]
                    },
                },
            ),
        ):
            with self.assertRaises(ValueError):
                execution.prepare_one(
                    "native", self.url
                )

        self.apply.assert_not_called()

    def test_prepare_rejects_scan_errors(self):

        with (
            patch.object(
                execution.privacy,
                "preview_public_attachment",
                return_value=self.plan,
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": ["Scan failed"],
                    "unexpected_references": {},
                },
            ),
        ):
            with self.assertRaises(ValueError):
                execution.prepare_one(
                    "native", self.url
                )

        self.apply.assert_not_called()

    def test_successful_execution_journal(self):

        result = self.execute()

        self.assertEqual(
            result["status"], "migrated"
        )

        self.apply.assert_called_once()
        self.db.commit.assert_called_once()

        self.assertEqual(
            self.journal_statuses(),
            [
                "intent",
                "validated",
                "commit_started",
                "committed",
            ],
        )

    def test_changed_approval_digest_rejected(self):

        with self.assertRaises(ValueError):
            self.execute(
                approved_digest="outdated-plan"
            )

        self.apply.assert_not_called()
        self.db.commit.assert_not_called()

    def test_missing_maintenance_approval_rejected(self):

        with self.assertRaises(ValueError):
            self.execute(
                maintenance_confirmed=False
            )

        self.apply.assert_not_called()

    def test_wrong_site_rejected(self):

        with self.assertRaises(ValueError):
            self.execute(
                expected_site="incorrect-site"
            )

        self.apply.assert_not_called()

    def test_existing_journal_prevents_blind_retry(self):

        self.execute()

        with self.assertRaises(FileExistsError):
            self.execute()

        self.apply.assert_called_once()
        self.db.commit.assert_called_once()

    def test_failed_migration_rolls_back(self):

        self.apply.side_effect = RuntimeError(
            "Synthetic migration failure"
        )

        with self.assertRaises(RuntimeError):
            self.execute()

        self.db.commit.assert_not_called()
        self.assertEqual(
            self.db.rollback.call_count, 2
        )

        self.assertEqual(
            self.journal_statuses(),
            ["intent", "rolled_back"],
        )

    def test_uncertain_commit_requires_reconciliation(self):

        self.db.commit.side_effect = RuntimeError(
            "Synthetic interrupted commit"
        )

        with self.assertRaises(RuntimeError):
            self.execute()

        self.assertEqual(
            self.db.rollback.call_count, 1
        )

        self.assertEqual(
            self.journal_statuses(),
            [
                "intent",
                "validated",
                "commit_started",
                "outcome_unknown",
            ],
        )

    def test_unauthorized_execution_rejected(self):

        self.authorization.side_effect = PermissionError(
            "Unauthorized user"
        )

        with self.assertRaises(PermissionError):
            self.execute()

        self.apply.assert_not_called()
        self.db.commit.assert_not_called()
