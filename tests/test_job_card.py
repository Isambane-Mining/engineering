"""Job card hours, without a bench: a stand-in frappe module replaces the real one."""

import importlib
import sys
import types
import unittest
from datetime import datetime, time
from unittest.mock import patch

stand_in = types.ModuleType("frappe")
model = types.ModuleType("frappe.model")
document = types.ModuleType("frappe.model.document")
document.Document = object
utils = types.ModuleType("frappe.utils")
utils.get_datetime = lambda value: datetime.fromisoformat(str(value))
utils.get_time = lambda value: time.fromisoformat(str(value))

with patch.dict(
	sys.modules,
	{"frappe": stand_in, "frappe.model": model, "frappe.model.document": document, "frappe.utils": utils},
):
	job_card = importlib.import_module(
		"engineering.engineering.doctype.isambane_opencast_mining_job_card.isambane_opencast_mining_job_card"
	)


class JobCardHoursTest(unittest.TestCase):
	def test_downtime_is_end_minus_start(self):
		self.assertEqual(job_card.hours_between("2026-10-12 23:02:00", "2026-10-13 00:15:00"), 1.22)
		self.assertEqual(job_card.hours_between("2026-10-13 08:00:00", "2026-10-13 07:00:00"), 0)
		self.assertEqual(job_card.hours_between("2026-10-13 08:00:00", None), 0)

	def test_labour_hours_run_past_midnight(self):
		self.assertEqual(job_card.shift_hours("07:00:00", "15:30:00"), 8.5)
		self.assertEqual(job_card.shift_hours("22:00:00", "02:00:00"), 4)
		self.assertEqual(job_card.shift_hours("", "02:00:00"), 0)


if __name__ == "__main__":
	unittest.main()
