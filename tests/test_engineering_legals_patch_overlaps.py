import unittest

from copy import deepcopy
from unittest.mock import patch

from engineering.patches import (
    engineering_legals_migration as migration,
)


class TestMigrationOverlaps(unittest.TestCase):

    def setUp(self):

        def require(condition, message):
            if not condition:
                raise ValueError(message)

        guard = patch.object(
            migration, "_require", side_effect=require
        )

        guard.start()
        self.addCleanup(guard.stop)

        self.first = {
            "content_hash": "a" * 32,
            "url": "/files/first.pdf",
            "private_url": "/private/files/first.pdf",
            "files": [{"name": "FILE-001"}],
        }

        self.second = {
            "content_hash": "b" * 32,
            "url": "/files/second.pdf",
            "private_url": "/private/files/second.pdf",
            "files": [{"name": "FILE-002"}],
        }

    def validate(self):

        migration._validate_privacy_group_overlaps([
            ("native", self.first),
            ("isolated", self.second),
        ])

    def test_independent_groups_allowed(self):
        self.validate()

    def test_empty_groups_allowed(self):
        migration._validate_privacy_group_overlaps([])

    def test_repeated_content_hash_rejected(self):

        self.second["content_hash"] = (
            self.first["content_hash"].upper()
        )

        with self.assertRaisesRegex(
            ValueError, "content hashes"
        ):
            self.validate()

    def test_repeated_source_url_rejected(self):

        self.second["url"] = self.first["url"]

        with self.assertRaisesRegex(
            ValueError, "attachment URLs"
        ):
            self.validate()

    def test_repeated_destination_rejected(self):

        self.second["private_url"] = (
            self.first["private_url"]
        )

        with self.assertRaisesRegex(
            ValueError, "attachment URLs"
        ):
            self.validate()

    def test_source_destination_overlap_rejected(self):

        self.second["url"] = self.first["private_url"]

        with self.assertRaisesRegex(
            ValueError, "attachment URLs"
        ):
            self.validate()

    def test_overlapping_file_records_rejected(self):

        self.second["files"] = deepcopy(
            self.first["files"]
        )

        with self.assertRaisesRegex(
            ValueError, "File records"
        ):
            self.validate()

    def test_duplicate_file_within_group_rejected(self):

        self.first["files"].append(
            deepcopy(self.first["files"][0])
        )

        with self.assertRaisesRegex(
            ValueError, "File records"
        ):
            self.validate()


if __name__ == "__main__":
    unittest.main()
