"""Breakdown intervals the Asset timeline builds from Breakdown History status changes.

Run with: python -m unittest tests.test_asset_timeline_breakdowns
A stand-in frappe module replaces the real one; all rows are made up.
"""

import importlib.util
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

REPORT = (
	Path(__file__).resolve().parents[1]
	/ "engineering/engineering/report/availability_and_utilization_asset_timeline"
	/ "availability_and_utilization_asset_timeline.py"
)


def load_report():
	frappe = types.ModuleType("frappe")
	utils = types.ModuleType("frappe.utils")
	utils.add_days = utils.get_datetime = utils.getdate = lambda *a, **k: None
	frappe.utils = utils
	au = types.ModuleType(
		"engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation"
	)
	au._exclusion_windows = lambda *a, **k: []
	history = types.ModuleType("engineering.controllers.asset_site_history")
	controllers = types.ModuleType("engineering.controllers")
	controllers.asset_site_history = history
	modules = {
		"frappe": frappe,
		"frappe.utils": utils,
		"engineering.controllers": controllers,
		"engineering.controllers.asset_site_history": history,
		au.__name__: au,
	}
	with patch.dict(sys.modules, modules):
		spec = importlib.util.spec_from_file_location("asset_timeline_under_test", REPORT)
		module = importlib.util.module_from_spec(spec)
		spec.loader.exec_module(module)
	return module


timeline = load_report()
START = datetime(2026, 11, 3, 6, 0)
END = datetime(2026, 11, 4, 6, 0)
NOW = datetime(2026, 12, 17, 12, 0)
TYPES = {"BD-1": "Breakdown", "BD-2": "Service"}


def event(hour, status, parent="BD-1", day=3):
	return {
		"update_date_time": datetime(2026, 11, day, hour, 0),
		"breakdown_status": status,
		"parent_breakdown": parent,
	}


def intervals(last_before, events, now=NOW):
	return timeline._breakdown_history_intervals(last_before, events, START, END, TYPES, now)


class BreakdownHistoryIntervalsTest(unittest.TestCase):
	def test_no_history_gives_nothing(self):
		self.assertEqual(intervals(None, []), [])

	def test_breakdown_and_resolve_inside_window(self):
		result = intervals(None, [event(8, "1"), event(11, "3")])
		self.assertEqual(
			result,
			[
				{
					"start": datetime(2026, 11, 3, 8),
					"end": datetime(2026, 11, 3, 11),
					"parent_breakdown": "BD-1",
					"downtime_type": "Breakdown",
				}
			],
		)

	def test_open_before_window_starts_at_window_start(self):
		result = intervals(event(20, "2", "BD-2", day=2), [event(9, "3", "BD-2")])
		self.assertEqual((result[0]["start"], result[0]["end"]), (START, datetime(2026, 11, 3, 9)))
		self.assertEqual(result[0]["downtime_type"], "Service")

	def test_resolved_before_window_is_ignored(self):
		self.assertEqual(intervals(event(20, "3", day=2), []), [])

	def test_still_open_runs_to_window_end(self):
		result = intervals(None, [event(22, "1")])
		self.assertEqual((result[0]["start"], result[0]["end"]), (datetime(2026, 11, 3, 22), END))

	def test_still_open_today_stops_at_now(self):
		now = datetime(2026, 11, 3, 14, 0)
		result = intervals(None, [event(10, "1")], now=now)
		self.assertEqual(result[0]["end"], now)

	def test_status_changes_while_down_keep_first_start(self):
		result = intervals(None, [event(8, "1"), event(9, "2", "BD-2"), event(12, "3")])
		self.assertEqual(len(result), 1)
		self.assertEqual(result[0]["start"], datetime(2026, 11, 3, 8))
		self.assertEqual(result[0]["parent_breakdown"], "BD-1")

	def test_unknown_parent_has_blank_type(self):
		result = intervals(None, [event(8, "1", "BD-9"), event(9, "3", "BD-9")])
		self.assertEqual(result[0]["downtime_type"], "")


if __name__ == "__main__":
	unittest.main()
