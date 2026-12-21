"""Totals and tree of the Availability & Utilisation Report.

Run with: python -m unittest tests.test_au_report
A stand-in frappe module replaces the real one; all rows are made up.
"""

import importlib.util
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

REPORT = (
	Path(__file__).resolve().parents[1]
	/ "engineering/engineering/report/availability_&_utilisation_report"
	/ "availability_&_utilisation_report.py"
)


def load_report():
	frappe = types.ModuleType("frappe")
	utils = types.ModuleType("frappe.utils")
	utils.flt = lambda value: float(value or 0)
	frappe.utils = utils
	with patch.dict(sys.modules, {"frappe": frappe, "frappe.utils": utils}):
		spec = importlib.util.spec_from_file_location("au_report_under_test", REPORT)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	return module


report = load_report()


def shift(asset, day, name, required=12, working=8, available=10, breakdown=2, lost=2):
	return {
		"asset_category": "ADT",
		"shift_date": date(2026, 11, day),
		"asset_name": asset,
		"shift": name,
		"location": "Site A",
		"shift_required_hours": required,
		"shift_working_hours": working,
		"shift_available_hours": available,
		"shift_breakdown_hours": breakdown,
		"shift_other_lost_hours": lost,
	}


class TotalsTest(unittest.TestCase):
	def test_sums_hours_and_derives_percentages(self):
		total = report.make_total_row(
			[shift("ADT01", 3, "Day"), shift("ADT01", 3, "Night", available=6, working=3)]
		)
		self.assertEqual(total["shift_required_hours"], 24.0)
		self.assertEqual(total["shift_available_hours"], 16.0)
		self.assertEqual(total["shift_working_hours"], 11.0)
		self.assertEqual(total["shift_breakdown_hours"], 4.0)
		self.assertEqual(total["shift_other_lost_hours"], 4.0)
		self.assertEqual(total["plant_shift_availability"], 66.7)
		self.assertEqual(total["plant_shift_utilisation"], 68.8)

	def test_no_required_hours_gives_zero_not_error(self):
		total = report.make_total_row([shift("ADT01", 3, "Day", required=0, available=0)])
		self.assertEqual(total["plant_shift_availability"], 0.0)
		self.assertEqual(total["plant_shift_utilisation"], 0.0)

	def test_columns_exist_in_query(self):
		fields = {c["fieldname"] for c in report.get_columns()}
		self.assertTrue(set(report.HOUR_FIELDS) <= fields)


class TreeTest(unittest.TestCase):
	def test_category_day_machine_shift_levels(self):
		rows = report.build_tree(
			[shift("ADT02", 4, "Day"), shift("ADT01", 3, "Night"), shift("ADT01", 3, "Day")]
		)
		self.assertEqual(
			[(r["indent"], str(r["shift_date"] or ""), r["asset_name"], r["shift"]) for r in rows],
			[
				(0, "", "", ""),
				(1, "2026-11-03", "", ""),
				(2, "2026-11-03", "ADT01", ""),
				(3, "2026-11-03", "ADT01", "Night"),
				(3, "2026-11-03", "ADT01", "Day"),
				(1, "2026-11-04", "", ""),
				(2, "2026-11-04", "ADT02", ""),
				(3, "2026-11-04", "ADT02", "Day"),
			],
		)
		self.assertEqual(rows[0]["shift_required_hours"], 36.0)


if __name__ == "__main__":
	unittest.main()
