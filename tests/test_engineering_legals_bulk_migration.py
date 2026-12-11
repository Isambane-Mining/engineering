import copy
import json
import hashlib
import unittest

from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from engineering.patches.engineering_legals_migration import (
    engineering_legals_migration_execute as execution
)


class TestNativeBulkMigration(unittest.TestCase):

    def setUp(self):

        self.site = "kosie.isambane.co.za"

        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        self.database = self.root / "database.sql.gz"
        self.database.write_bytes(b"synthetic test backup")

        self.batch = {
            "pull_request": 180,
            "site": self.site,
            "batch_number": 2,
            "approved": False,
            "execution_enabled": False,
            "entries": [],
        }

        self.backups = {}
        self.paths = {}

        for index in (1, 2):

            content = f"synthetic attachment {index}".encode()

            url = f"/files/test-{index}.pdf"
            private = f"/private/files/test-{index}.pdf"

            source = self.root / f"public-{index}.pdf"
            destination = self.root / f"private-{index}.pdf"
            backup = self.root / f"backup-{index}.pdf"

            source.write_bytes(content)
            backup.write_bytes(content)

            plan = {
                "site": self.site,
                "url": url,
                "private_url": private,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
                "content_hash": hashlib.md5(
                    content, usedforsecurity=False
                ).hexdigest(),
                "references": [{
                    "doctype": "Engineering Legals",
                    "name": f"TEST-{index}",
                }],
                "files": [{
                    "name": f"FILE-{index}",
                    "attached_to_doctype": "Engineering Legals",
                    "attached_to_name": f"TEST-{index}",
                    "attached_to_field": "attach_paper",
                }],
            }

            self.batch["entries"].append({
                "mode": "native",
                "plan": plan,
            })

            self.paths[url] = (source, destination, private)

            self.backups[url] = {
                "backup": str(backup),
                "inode": source.stat().st_ino,
                "device": source.stat().st_dev,
            }

        self.seal(self.batch)

        self.db = MagicMock()

        patches = [
            patch.object(
                execution, "_require_administrator"
            ),
            patch.object(
                execution.frappe, "local",
                SimpleNamespace(site=self.site)
            ),
            patch.object(
                execution.frappe, "conf",
                {"maintenance_mode": 1}
            ),
            patch.object(
                execution.frappe, "db", self.db
            ),
            patch.object(
                execution.frappe, "throw",
                side_effect=ValueError("Migration blocked")
            ),
        ]

        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def seal(self, batch):

        batch.pop("batch_digest", None)

        for row in batch["entries"]:
            row["approval_digest"] = execution._plan_digest(
                row["mode"], row["plan"]
            )

        batch["batch_digest"] = hashlib.sha256(
            json.dumps(
                batch,
                sort_keys=True,
                separators=(",", ":"),
                default=str,
            ).encode()
        ).hexdigest()

    def validate(self, batch):

        return execution._validate_native_batch(
            batch,
            self.site,
            batch["batch_digest"],
        )

    def execute(self, **overrides):

        arguments = {
            "batch": self.batch,
            "expected_site": self.site,
            "approved_digest": self.batch["batch_digest"],
            "database_backup": str(self.database),
            "attachment_backups": self.backups,
            "journal_dir": str(self.root),
            "references_verified": True,
            "maintenance_confirmed": True,
        }

        arguments.update(overrides)

        return execution.execute_native_batch(**arguments)

    def test_valid_independent_batch(self):

        self.assertEqual(
            len(self.validate(self.batch)), 2
        )

    def test_changed_manifest_rejected(self):

        batch = copy.deepcopy(self.batch)

        batch["batch_number"] = 99

        with self.assertRaises(ValueError):
            self.validate(batch)

    def test_repeated_hash_rejected(self):

        batch = copy.deepcopy(self.batch)

        batch["entries"][1]["plan"]["content_hash"] = (
            batch["entries"][0]["plan"]["content_hash"]
        )

        self.seal(batch)

        with self.assertRaises(ValueError):
            self.validate(batch)

    def test_overlapping_urls_rejected(self):

        batch = copy.deepcopy(self.batch)

        batch["entries"][1]["plan"]["private_url"] = (
            batch["entries"][0]["plan"]["private_url"]
        )

        self.seal(batch)

        with self.assertRaises(ValueError):
            self.validate(batch)

    def test_overlapping_documents_rejected(self):

        batch = copy.deepcopy(self.batch)

        batch["entries"][1]["plan"]["references"] = (
            batch["entries"][0]["plan"]["references"]
        )

        self.seal(batch)

        with self.assertRaises(ValueError):
            self.validate(batch)

    def test_overlapping_file_records_rejected(self):

        batch = copy.deepcopy(self.batch)

        batch["entries"][1]["plan"]["files"][0]["name"] = (
            batch["entries"][0]["plan"]["files"][0]["name"]
        )

        self.seal(batch)

        with self.assertRaises(ValueError):
            self.validate(batch)

    def test_maintenance_required(self):

        with patch.object(execution, "_execute_prepared") as apply:

            with self.assertRaises(ValueError):
                self.execute(maintenance_confirmed=False)

            apply.assert_not_called()

    def test_invalid_backup_inventory_rejected(self):

        with patch.object(execution, "_execute_prepared") as apply:

            with self.assertRaises(ValueError):
                self.execute(attachment_backups={})

            apply.assert_not_called()

    def test_unexpected_references_block_execution(self):

        with (
            patch.object(
                execution, "_fresh_native_plan",
                side_effect=lambda row: row["plan"],
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": [],
                    "unexpected_references": {"test": ["blocked"]},
                },
            ),
            patch.object(
                execution, "_execute_prepared"
            ) as apply,
        ):

            with self.assertRaises(ValueError):
                self.execute()

            apply.assert_not_called()

    def test_corrupt_attachment_backup_blocks_execution(self):

        first = next(iter(self.backups.values()))

        Path(first["backup"]).write_bytes(b"incorrect")

        with (
            patch.object(
                execution, "_fresh_native_plan",
                side_effect=lambda row: row["plan"],
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": [],
                    "unexpected_references": {},
                },
            ),
            patch.object(
                execution, "_execute_prepared"
            ) as apply,
        ):

            with self.assertRaises(ValueError):
                self.execute()

            apply.assert_not_called()

    def test_first_failure_stops_remaining_groups(self):

        with (
            patch.object(
                execution, "_fresh_native_plan",
                side_effect=lambda row: row["plan"],
            ),
            patch.object(
                execution.preflight,
                "scan_migration_references",
                return_value={
                    "scan_errors": [],
                    "unexpected_references": {},
                },
            ) as scan,
            patch.object(
                execution.privacy, "_paths",
                side_effect=lambda url: self.paths[url],
            ),
            patch.object(
                execution, "_execute_prepared",
                side_effect=RuntimeError("Synthetic failure"),
            ) as apply,
        ):

            with self.assertRaises(RuntimeError):
                self.execute()

            scan.assert_called_once()
            apply.assert_called_once()

            self.db.commit.assert_not_called()

            for source, destination, _ in self.paths.values():
                self.assertTrue(source.exists())
                self.assertFalse(destination.exists())
