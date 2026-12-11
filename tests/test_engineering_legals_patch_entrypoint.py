import hashlib
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import MagicMock, patch

from engineering.patches import (
    engineering_legals_migration as migration
)


class TestEngineeringLegalsPatchEntrypoint(unittest.TestCase):

    def setUp(self):

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.root = Path(temporary.name)

        self.directory = self.root / "migration"
        self.directory.mkdir(mode=0o700)

        self.database = self.root / "database.sql"
        self.database.write_bytes(b"Synthetic database backup")

        self.attachment = self.root / "attachment.pdf"
        self.attachment.write_bytes(b"Synthetic attachment backup")

        self.site = "synthetic.example.invalid"

        self.frappe = MagicMock()
        self.frappe.local.site = self.site
        self.frappe.get_site_path.return_value = str(
            self.directory
        )

        self.frappe.conf = {
            "maintenance_mode": 1,
        }

        def throw(message, *args, **kwargs):
            raise ValueError(message)

        self.frappe.throw.side_effect = throw

        self.mock_object(
            migration, "frappe", self.frappe
        )

        self.mock_object(
            migration.linkage,
            "_require_administrator",
        )

        self.plan = {
            'content_hash': 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
            'private_url': "/private" + ('/files/synthetic.pdf'),
            'files': [{"name": "TEST-FILE-001"}],
            "url": "/files/synthetic.pdf",
            "sha256": self.sha256(self.attachment),
            "references": [
                {
                    "doctype": "Engineering Legals",
                    "name": "Synthetic Legal",
                }
            ],
        }

        self.preview = self.mock_object(
            migration.privacy,
            "preview_public_attachment",
            return_value=self.plan,
        )

        self.apply = self.mock_object(
            migration.privacy,
            "apply_public_attachment",
            return_value={"status": "migrated"},
        )

        self.scan = self.mock_object(
            migration.preflight,
            "scan_migration_references",
            return_value={
                "scan_errors": [],
                "unexpected_references": [],
            },
        )

        self.candidates = self.mock_object(
            migration,
            "_current_migration_candidates",
            return_value={
                (
                    "Engineering Legals",
                    "Synthetic Legal",
                    self.plan["url"],
                )
            },
        )

        self.manifest = {
            "schema_version": 1,
            "site": self.site,
            "approved": True,
            "references_verified": True,
            "maintenance_confirmed": True,
            "database_backup": {
                "path": str(self.database),
                "sha256": self.sha256(self.database),
            },
            "privacy": [
                {
                    "mode": "native",
                    "plan": self.plan,
                    "approval_digest": migration._plan_digest(
                        "native", self.plan
                    ),
                    "backup": str(self.attachment),
                }
            ],
            "linkage": [],
            "held": [],
        }

        self.intent = (
            self.directory / "migration_intent.json"
        )

        self.write_manifest()

    def mock_object(self, obj, name, *args, **kwargs):

        patcher = patch.object(
            obj, name, *args, **kwargs
        )

        result = patcher.start()

        self.addCleanup(patcher.stop)

        return result

    @staticmethod
    def sha256(path):

        return hashlib.sha256(
            path.read_bytes()
        ).hexdigest()

    def write_manifest(self):

        path = (
            self.directory / "approved_manifest.json"
        )

        path.write_text(
            json.dumps(self.manifest)
        )

        self.frappe.conf[
            "engineering_legals_migration_manifest_sha256"
        ] = self.sha256(path)

    def assert_no_migration(self):

        self.apply.assert_not_called()
        self.frappe.db.commit.assert_not_called()
        self.assertFalse(self.intent.exists())

    def test_complete_approved_execution(self):

        migration.execute()

        self.assertTrue(self.intent.is_file())

        journal = json.loads(
            self.intent.read_text()
        )

        self.assertEqual(
            journal["site"], self.site
        )

        self.assertEqual(
            journal["manifest"], self.manifest
        )

        self.assertEqual(
            journal["manifest_sha256"],
            self.frappe.conf[
                "engineering_legals_migration_manifest_sha256"
            ],
        )

        self.assertEqual(
            self.intent.stat().st_mode & 0o777,
            0o600,
        )

        self.apply.assert_called_once()
        self.scan.assert_called_once()

        self.frappe.db.commit.assert_not_called()
        self.frappe.db.rollback.assert_not_called()

    def test_invalid_manifest_checksum(self):

        self.frappe.conf[
            "engineering_legals_migration_manifest_sha256"
        ] = "incorrect-checksum"

        with self.assertRaisesRegex(
            ValueError, "checksum mismatch"
        ):
            migration.execute()

        self.assert_no_migration()

    def test_corrupted_database_backup(self):

        self.database.write_bytes(
            b"Changed database backup"
        )

        with self.assertRaisesRegex(
            ValueError, "backup checksum mismatch"
        ):
            migration.execute()

        self.assert_no_migration()

    def test_corrupted_attachment_backup(self):

        self.attachment.write_bytes(
            b"Changed attachment backup"
        )

        with self.assertRaisesRegex(
            ValueError, "backup checksum mismatch"
        ):
            migration.execute()

        self.assert_no_migration()

    def test_incomplete_manifest(self):

        self.manifest["privacy"] = []

        self.write_manifest()

        with self.assertRaisesRegex(
            ValueError, "unclassified"
        ):
            migration.execute()

        self.assert_no_migration()

    def test_stale_approved_plan(self):

        self.preview.return_value = {
            **self.plan,
            "sha256": "different-content",
        }

        with self.assertRaisesRegex(
            ValueError, "plan has changed"
        ):
            migration.execute()

        self.assert_no_migration()

    def test_existing_intent_blocks_retry(self):

        self.intent.write_text(
            "Previous migration requires reconciliation"
        )

        with self.assertRaisesRegex(
            ValueError, "requires reconciliation"
        ):
            migration.execute()

        self.apply.assert_not_called()
        self.frappe.db.commit.assert_not_called()

    def test_failed_operation_preserves_intent(self):

        self.apply.side_effect = RuntimeError(
            "Synthetic migration failure"
        )

        with self.assertRaisesRegex(
            RuntimeError, "Synthetic migration failure"
        ):
            migration.execute()

        self.assertTrue(self.intent.is_file())

        self.frappe.db.commit.assert_not_called()

        with self.assertRaisesRegex(
            ValueError, "requires reconciliation"
        ):
            migration.execute()

        self.apply.assert_called_once()


if __name__ == "__main__":
    unittest.main()
