from unittest import TestCase
from unittest.mock import Mock, patch

import frappe

from engineering.controllers import pbm


class TestSharedPBMService(TestCase):

    def test_default_mode_applies_au_eligibility_filters(self):
        row = frappe._dict(name="PBM-TEST")
        record = {"name": "PBM-TEST"}

        with patch.object(frappe, "has_permission") as permission, \
             patch.object(pbm, "permitted_rows", return_value=[row]) as query, \
             patch.object(pbm, "read_pbm_document", return_value=record):

            result = pbm.get_pbm_records(
                "Uitgevallen",
                "2026-12-09 03:00:00",
                "2026-12-09 04:00:00",
                [{"name": "EX243"}],
            )

        permission.assert_called_once_with(
            "Plant Breakdown or Maintenance", "read", throw=True
        )

        filters = query.call_args.args[1]

        self.assertEqual(filters["location"], "Uitgevallen")
        self.assertEqual(filters["asset_name"], ["in", ["EX243"]])
        self.assertEqual(filters["exclude_from_au"], 0)
        self.assertEqual(filters["docstatus"], ["<", 2])
        self.assertEqual(
            filters["downtime_type"],
            ["in", ["Breakdown", "Planned Maintenance"]],
        )
        self.assertEqual(result, [record])

    def test_history_mode_includes_excluded_records(self):
        row = frappe._dict(name="PBM-EX243")
        record = {
            "name": "PBM-EX243",
            "asset_name": "EX243",
            "exclude_from_au": 1,
        }

        with patch.object(frappe, "has_permission"), \
             patch.object(pbm, "permitted_rows", return_value=[row]) as query, \
             patch.object(pbm, "read_pbm_document", return_value=record):

            result = pbm.get_pbm_records(
                "Uitgevallen",
                "2026-12-09 03:00:00",
                "2026-12-09 04:00:00",
                [{"name": "EX243"}],
                include_excluded=True,
            )

        filters = query.call_args.args[1]

        self.assertNotIn("exclude_from_au", filters)
        self.assertEqual(filters["docstatus"], ["<", 2])
        self.assertEqual(result, [record])

    def test_history_mode_can_include_all_record_types_and_statuses(self):
        with patch.object(frappe, "has_permission"), \
             patch.object(pbm, "permitted_rows", return_value=[]) as query:

            result = pbm.get_pbm_records(
                "Uitgevallen",
                "2026-12-09 03:00:00",
                "2026-12-09 04:00:00",
                [{"name": "EX243"}],
                include_excluded=True,
                include_all_types=True,
                include_all_docstatuses=True,
            )

        filters = query.call_args.args[1]

        self.assertNotIn("exclude_from_au", filters)
        self.assertNotIn("downtime_type", filters)
        self.assertNotIn("docstatus", filters)
        self.assertEqual(result, [])
