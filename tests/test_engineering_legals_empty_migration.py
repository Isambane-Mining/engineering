import tempfile
import unittest
import importlib

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


migration = importlib.import_module(
    "engineering.patches.engineering_legals_migration"
)


class TestEmptyMigration(unittest.TestCase):

    def setUp(self):

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)

        self.directory = (
            Path(temporary.name)
            / "engineering_legals_migration"
        )

        self.fake = SimpleNamespace(
            conf={},
            get_site_path=lambda *args: str(self.directory),
        )

        p = patch.object(
            migration, "frappe", self.fake
        )

        p.start()
        self.addCleanup(p.stop)

    def test_empty_migration_can_skip(self):

        with patch.object(
            migration,
            "_current_migration_candidates",
            return_value=[],
        ):
            self.assertTrue(
                migration._can_skip_empty_migration()
            )

    def test_historical_records_cannot_skip(self):

        with patch.object(
            migration,
            "_current_migration_candidates",
            return_value=["HISTORICAL-RECORD"],
        ):
            self.assertFalse(
                migration._can_skip_empty_migration()
            )

    def test_approved_migration_cannot_skip(self):

        self.fake.conf[
            "engineering_legals_migration_manifest_sha256"
        ] = "approved"

        self.assertFalse(
            migration._can_skip_empty_migration()
        )

    def test_existing_migration_state_cannot_skip(self):

        self.directory.mkdir()

        self.assertFalse(
            migration._can_skip_empty_migration()
        )

    def test_previous_intent_cannot_skip(self):

        self.directory.mkdir()

        (
            self.directory / "migration_intent.json"
        ).write_text("{}")

        self.assertFalse(
            migration._can_skip_empty_migration()
        )

    def test_broken_symlink_cannot_skip(self):

        self.directory.symlink_to(
            self.directory.parent / "missing"
        )

        self.assertFalse(
            migration._can_skip_empty_migration()
        )

    def test_empty_execute_does_not_apply_migration(self):

        with (
            patch.object(
                migration.linkage,
                "_require_administrator",
            ),
            patch.object(
                migration,
                "_current_migration_candidates",
                return_value=[],
            ),
            patch.object(
                migration,
                "_apply_approved_plans",
            ) as apply,
        ):
            migration.execute()
            apply.assert_not_called()


if __name__ == "__main__":
    unittest.main()
