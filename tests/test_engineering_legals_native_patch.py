import unittest

from unittest.mock import MagicMock, patch

from engineering.patches import (
    engineering_legals_migration as migration
)


class TestEngineeringLegalsNativePatch(unittest.TestCase):

    def setUp(self):

        self.frappe = MagicMock()

        self.frappe.local.site = "synthetic.example.invalid"

        def raise_validation_error(message, *args, **kwargs):
            raise ValueError(message)

        self.frappe.throw.side_effect = raise_validation_error

        patcher = patch.object(
            migration, "frappe", self.frappe
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def test_linkage_uses_native_patch_transaction(self):

        row = {
            "doctype": "Engineering Legals",
            "name": "Synthetic legal",
            "source_file": "synthetic-file",
        }

        plan = {
            "url": "/private/files/synthetic.pdf",
            "sha256": "synthetic-sha256",
            "modified": "2026-12-01 00:00:00",
        }

        with patch.object(
            migration.linkage,
            "repair_missing_linkage",
            return_value={"status": "repaired"},
        ) as repair:

            migration._apply_approved_plans(
                [(row, plan)], []
            )

            repair.assert_called_once_with(
                doctype=row["doctype"],
                name=row["name"],
                source_file=row["source_file"],
                expected_site=self.frappe.local.site,
                approved_url=plan["url"],
                approved_sha256=plan["sha256"],
                approved_modified=plan["modified"],
                business_verified=True,
            )

        self.frappe.db.commit.assert_not_called()

    def test_native_privacy_uses_patch_transaction(self):

        plan = {"url": "/files/synthetic.pdf"}

        with patch.object(
            migration.privacy,
            "apply_public_attachment",
            return_value={"status": "migrated"},
        ) as apply:

            migration._apply_approved_plans(
                [], [("native", plan)]
            )

            apply.assert_called_once_with(
                approved_plan=plan,
                expected_site=self.frappe.local.site,
                references_verified=True,
                maintenance_confirmed=True,
            )

        self.frappe.db.commit.assert_not_called()

    def test_shared_and_isolated_modes(self):

        plans = [
            ("shared_hash", {"url": "/files/shared.pdf"}),
            ("isolated", {"url": "/files/isolated.pdf"}),
        ]

        with patch.object(
            migration.privacy,
            "apply_shared_hash_attachment",
            return_value={"status": "migrated"},
        ) as apply:

            migration._apply_approved_plans(
                [], plans
            )

            self.assertEqual(apply.call_count, 2)

        self.frappe.db.commit.assert_not_called()

    def test_unexpected_result_stops_patch(self):

        with patch.object(
            migration.privacy,
            "apply_public_attachment",
            return_value={"status": "unexpected"},
        ):

            with self.assertRaises(ValueError):

                migration._apply_approved_plans(
                    [],
                    [("native", {"url": "/files/test.pdf"})],
                )

        self.frappe.db.commit.assert_not_called()

    def test_wrong_site_is_rejected(self):

        with self.assertRaisesRegex(
            ValueError, "site mismatch"
        ):

            migration._prepare_approved_manifest({
                "site": "different.example.invalid"
            })

    def test_missing_approval_is_rejected(self):

        with self.assertRaisesRegex(
            ValueError, "approval"
        ):

            migration._prepare_approved_manifest({
                "site": self.frappe.local.site,
                "approved": False,
                "references_verified": True,
                "maintenance_confirmed": True,
            })

    def test_maintenance_mode_required(self):

        from unittest.mock import patch

        with patch(
            "engineering.patches.engineering_legals_migration"
            "._can_skip_empty_migration",
            return_value=False,
        ):
            self.frappe.conf.get.return_value = False

            with patch.object(
                migration.linkage,
                "_require_administrator",
            ):

                with self.assertRaisesRegex(
                    ValueError, "maintenance mode"
                ):

                    migration.execute()

            self.frappe.db.commit.assert_not_called()



    def test_complete_manifest_coverage(self):

        public = (
            "Engineering Legals",
            "Public record",
            "/files/public.pdf",
        )

        private = (
            "Engineering Legals",
            "Private record",
            "/private/files/private.pdf",
        )

        held = (
            "Engineering Legals",
            "Held record",
            "/files/held.pdf",
        )

        migration._validate_manifest_coverage(
            {public, private, held},
            [
                (
                    {
                        "doctype": private[0],
                        "name": private[1],
                    },
                    {"url": private[2]},
                )
            ],
            [
                (
                    "native",
                    {
                        "url": public[2],
                        "references": [
                            {
                                "doctype": public[0],
                                "name": public[1],
                            }
                        ],
                    },
                )
            ],
            [
                {
                    "doctype": held[0],
                    "name": held[1],
                    "url": held[2],
                    "reason": "Manual verification required",
                }
            ],
        )

    def test_incomplete_manifest_rejected(self):

        candidates = {
            (
                "Engineering Legals",
                "Unclassified",
                "/files/test.pdf",
            )
        }

        with self.assertRaisesRegex(
            ValueError, "unclassified"
        ):

            migration._validate_manifest_coverage(
                candidates, [], [], []
            )

    def test_duplicate_classification_rejected(self):

        row = {
            "doctype": "Engineering Legals",
            "name": "Duplicate",
            "url": "/files/test.pdf",
            "reason": "Manual review",
        }

        candidates = {
            (
                row["doctype"],
                row["name"],
                row["url"],
            )
        }

        with self.assertRaisesRegex(
            ValueError, "Duplicate"
        ):

            migration._validate_manifest_coverage(
                candidates, [], [], [row, row]
            )

    def test_stale_classification_rejected(self):

        row = {
            "doctype": "Engineering Legals",
            "name": "Stale",
            "url": "/files/test.pdf",
            "reason": "Manual review",
        }

        with self.assertRaisesRegex(
            ValueError, "stale"
        ):

            migration._validate_manifest_coverage(
                set(), [], [], [row]
            )

    def test_held_reference_requires_reason(self):

        row = {
            "doctype": "Engineering Legals",
            "name": "Held",
            "url": "/files/test.pdf",
            "reason": " ",
        }

        candidates = {
            (
                row["doctype"],
                row["name"],
                row["url"],
            )
        }

        with self.assertRaisesRegex(
            ValueError, "requires a reason"
        ):

            migration._validate_manifest_coverage(
                candidates, [], [], [row]
            )

    def test_current_candidate_inventory(self):

        self.frappe.db.sql.side_effect = [
            [
                {
                    "name": "Public",
                    "url": "/files/public.pdf",
                    "missing_linkage": 0,
                },
                {
                    "name": "Missing",
                    "url": "/private/files/missing.pdf",
                    "missing_linkage": 1,
                },
                {
                    "name": "Already migrated",
                    "url": "/private/files/complete.pdf",
                    "missing_linkage": 0,
                },
            ],
            [],
        ]

        result = migration._current_migration_candidates()

        self.assertEqual(
            result,
            {
                (
                    "Engineering Legals",
                    "Public",
                    "/files/public.pdf",
                ),
                (
                    "Engineering Legals",
                    "Missing",
                    "/private/files/missing.pdf",
                ),
            },
        )


if __name__ == "__main__":
    unittest.main()
