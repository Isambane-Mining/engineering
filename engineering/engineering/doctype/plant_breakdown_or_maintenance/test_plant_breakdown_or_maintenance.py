# Copyright (c) 2025, BuFf0k and Contributors
# See license.txt

from datetime import timedelta
from unittest import TestCase

import frappe
from frappe.utils import now_datetime


class TestPlantBreakdownorMaintenance(TestCase):
    def make_record(self, downtime_type, resolved_datetime):
        return frappe.get_doc(
            {
                "doctype": "Plant Breakdown or Maintenance",
                "downtime_type": downtime_type,
                "failure_classification": "Test Classification",
                "resolved_datetime": resolved_datetime,
            }
        )

    def test_rejects_future_return_time_for_breakdown_and_maintenance(self):
        future = now_datetime() + timedelta(minutes=1)
        for downtime_type in ("Breakdown", "Planned Maintenance"):
            with self.subTest(downtime_type=downtime_type):
                with self.assertRaisesRegex(frappe.ValidationError, "cannot be in the future"):
                    self.make_record(downtime_type, future).validate()

    def test_accepts_past_return_time_and_open_record(self):
        for resolved in (now_datetime() - timedelta(minutes=1), None):
            with self.subTest(resolved=resolved):
                self.make_record("Breakdown", resolved).validate()
