import hashlib
import tempfile
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from engineering.patches import (
    engineering_legals_migration as migration,
)


class TestNativeBatchExecution(unittest.TestCase):

    def setUp(self):

        def require(condition, message):
            if not condition:
                raise ValueError(message)

        self.fake = SimpleNamespace(
            local=SimpleNamespace(site="test.localhost"),
            db=MagicMock(),
        )

        for name, value in (
            ("frappe", self.fake),
            ("_require", require),
        ):
            p = patch.object(migration, name, value)
            p.start()
            self.addCleanup(p.stop)

        self.plans = [
            ("native", {"url": "/files/first.pdf"}),
            ("native", {"url": "/files/second.pdf"}),
        ]

    def test_valid_batch_has_no_independent_commit(self):
        with patch.object(
            migration.privacy,
            "apply_public_attachment",
            return_value={"status": "migrated"},
        ) as apply:
            migration._apply_approved_plans([], self.plans)

        self.assertEqual(apply.call_count, 2)
        self.fake.db.commit.assert_not_called()

    def test_first_failure_stops_remaining_groups(self):
        with patch.object(
            migration.privacy,
            "apply_public_attachment",
            side_effect=ValueError("Failed migration"),
        ) as apply:

            with self.assertRaisesRegex(
                ValueError, "Failed migration"
            ):
                migration._apply_approved_plans([], self.plans)

        self.assertEqual(apply.call_count, 1)
        self.fake.db.commit.assert_not_called()

    def test_unexpected_result_stops_remaining_groups(self):
        with patch.object(
            migration.privacy,
            "apply_public_attachment",
            return_value={"status": "already_migrated"},
        ) as apply:

            with self.assertRaisesRegex(
                ValueError, "Unexpected privacy migration result"
            ):
                migration._apply_approved_plans([], self.plans)

        self.assertEqual(apply.call_count, 1)
        self.fake.db.commit.assert_not_called()

    def test_scoped_migration_uses_scoped_handler(self):
        plan = {"url": "/files/scoped.pdf"}

        with patch.object(
            migration.privacy,
            "apply_shared_hash_attachment",
            return_value={"status": "migrated"},
        ) as apply:

            migration._apply_approved_plans(
                [], [("isolated", plan)]
            )

        apply.assert_called_once_with(
            approved_plan=plan,
            expected_site="test.localhost",
            references_verified=True,
            maintenance_confirmed=True,
        )

        self.fake.db.commit.assert_not_called()

    def test_corrupt_attachment_backup_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            backup = Path(directory) / "backup.pdf"
            backup.write_bytes(b"corrupted")

            approved = hashlib.sha256(b"original").hexdigest()

            with self.assertRaisesRegex(
                ValueError, "backup checksum mismatch"
            ):
                migration._verify_backup(backup, approved)

    def test_valid_backup_accepted(self):
        with tempfile.TemporaryDirectory() as directory:
            backup = Path(directory) / "backup.pdf"
            backup.write_bytes(b"original")

            approved = hashlib.sha256(b"original").hexdigest()

            migration._verify_backup(backup, approved)

    def test_missing_backup_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "missing.pdf"

            with self.assertRaisesRegex(
                ValueError, "backup is unavailable"
            ):
                migration._verify_backup(missing, "a" * 64)
