import unittest
from unittest.mock import patch

from engineering.patches.engineering_legals_migration import (
    engineering_legals_privacy_migration as migration
)


class TestHistoricalLinkageCoverage(unittest.TestCase):

    def setUp(self):
        self.a = ("Engineering Legals", "TEST-A")
        self.b = ("Engineering Legals", "TEST-B")

    def test_single_linkage(self):
        migration._validate_linkage_coverage(
            {self.a}, [self.a]
        )

    def test_duplicate_metadata_preserved(self):
        migration._validate_linkage_coverage(
            {self.a}, [self.a, self.a]
        )

    def test_multiple_documents_with_duplicates(self):
        migration._validate_linkage_coverage(
            {self.a, self.b},
            [self.a, self.a, self.b, self.b],
        )

    def test_missing_document_linkage_rejected(self):
        with patch.object(
            migration.frappe,
            "throw",
            side_effect=ValueError("Missing linkage"),
        ):
            with self.assertRaises(ValueError):
                migration._validate_linkage_coverage(
                    {self.a, self.b},
                    [self.a, self.a],
                )

    def test_external_document_rejected(self):
        with patch.object(
            migration.frappe,
            "throw",
            side_effect=ValueError("External linkage"),
        ):
            with self.assertRaises(ValueError):
                migration._validate_linkage_coverage(
                    {self.a},
                    [self.a, self.b],
                )

    def test_empty_linkages_rejected(self):
        with patch.object(
            migration.frappe,
            "throw",
            side_effect=ValueError("Empty linkage"),
        ):
            with self.assertRaises(ValueError):
                migration._validate_linkage_coverage(
                    {self.a}, []
                )
