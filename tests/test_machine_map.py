"""Bench-free tests for the Machine Map report rules.

Run from the app root: python -m unittest tests.test_machine_map
A stand-in frappe module replaces the real one; all machines and points are made up.
"""

import importlib.util
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo


class FrappeError(Exception):
	pass


def _throw(message, exc=None):
	raise FrappeError(message)


stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.throw = _throw
stand_in.whitelist = lambda **kwargs: lambda fn: fn
stand_in.validate_and_sanitize_search_inputs = lambda fn: fn
stand_in_utils = types.ModuleType("frappe.utils")
stand_in_utils.nowdate = lambda: "2026-12-14"
stand_in_utils.get_system_timezone = lambda: "Africa/Johannesburg"
stand_in.utils = stand_in_utils

ROOT = Path(__file__).resolve().parents[1]
report_package = types.ModuleType("engineering.engineering.report.machine_condition_monitoring")
report_package.machine_condition_monitoring = types.ModuleType("machine_condition_monitoring")
modules = {
	"frappe": stand_in,
	"frappe.utils": stand_in_utils,
	"engineering": types.ModuleType("engineering"),
	"engineering.engineering": types.ModuleType("engineering.engineering"),
	"engineering.engineering.report": types.ModuleType("engineering.engineering.report"),
	"engineering.engineering.report.machine_condition_monitoring": report_package,
}
with patch.dict(sys.modules, modules):
	spec = importlib.util.spec_from_file_location(
		"machine_map", ROOT / "engineering/engineering/report/machine_map/machine_map.py"
	)
	machine_map = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(machine_map)

ZONE = ZoneInfo("Africa/Johannesburg")


def point(asset, stamp, lat=-26.1, lng=28.9, engine="Running"):
	return {
		"asset": asset,
		"location_timestamp": stamp,
		"latitude": lat,
		"longitude": lng,
		"engine_running": engine,
	}


class CleanFilters(unittest.TestCase):
	def test_defaults_to_the_last_seven_days(self):
		filters = machine_map.clean_filters({"site": "Test Site"}, today=date(2026, 12, 14))
		self.assertEqual(filters["from_date"], date(2026, 12, 7))
		self.assertEqual(filters["to_date"], date(2026, 12, 14))
		self.assertEqual(filters["asset"], "")

	def test_needs_a_site(self):
		with self.assertRaises(FrappeError):
			machine_map.clean_filters({})

	def test_rejects_reversed_and_long_ranges(self):
		with self.assertRaises(FrappeError):
			machine_map.clean_filters({"site": "S", "from_date": "2026-12-10", "to_date": "2026-12-01"})
		with self.assertRaises(FrappeError):
			machine_map.clean_filters({"site": "S", "from_date": "2026-10-01", "to_date": "2026-12-01"})


class UtcRange(unittest.TestCase):
	def test_local_days_become_utc(self):
		filters = {"from_date": date(2026, 12, 6), "to_date": date(2026, 12, 6)}
		start, end = machine_map.utc_range(filters, ZONE)
		self.assertEqual(start, datetime(2026, 12, 5, 22, 0))
		self.assertEqual(end, datetime(2026, 12, 6, 22, 0))


class RoutePoints(unittest.TestCase):
	def test_converts_to_local_time_and_engine_text(self):
		[row] = machine_map.route_points([point("TEST-01", datetime(2026, 12, 6, 12, 0))], ZONE)
		self.assertEqual(row["time"], datetime(2026, 12, 6, 14, 0))
		self.assertEqual(row["engine"], "Running")

	def test_drops_repeated_snapshots_of_the_same_point(self):
		stamp = datetime(2026, 12, 6, 12, 0)
		rows = machine_map.route_points([point("TEST-01", stamp), point("TEST-01", stamp)], ZONE)
		self.assertEqual(len(rows), 1)

	def test_same_time_on_two_machines_is_kept(self):
		stamp = datetime(2026, 12, 6, 12, 0)
		rows = machine_map.route_points([point("TEST-01", stamp), point("TEST-02", stamp)], ZONE)
		self.assertEqual([r["asset"] for r in rows], ["TEST-01", "TEST-02"])

	def test_drops_missing_zero_and_impossible_positions(self):
		stamp = datetime(2026, 12, 6, 12, 0)
		rows = machine_map.route_points(
			[
				point("TEST-01", stamp, lat=None),
				point("TEST-02", stamp, lat=0, lng=0),
				point("TEST-03", stamp, lat=95),
				point("TEST-05", stamp, lat=-90, lng=180),
				point("TEST-04", None),
			],
			ZONE,
		)
		self.assertEqual(rows, [])

	def test_unknown_engine_status_is_blank(self):
		[row] = machine_map.route_points([point("TEST-01", datetime(2026, 12, 6), engine=None)], ZONE)
		self.assertEqual(row["engine"], "")


class SitePoint(unittest.TestCase):
	def test_a_filled_in_location(self):
		self.assertEqual(machine_map.site_point({"latitude": -25.0, "longitude": 29.0}), [-25.0, 29.0])

	def test_ignores_empty_and_frappe_default_coordinates(self):
		for lat, lng in ((0, 0), (19.08, 72.8961), (None, None)):
			with self.subTest(lat=lat, lng=lng):
				self.assertIsNone(machine_map.site_point({"latitude": lat, "longitude": lng}))
		self.assertIsNone(machine_map.site_point(None))


class Located(unittest.TestCase):
	def test_own_parent_or_machine_position(self):
		def place(name, lat=0, lng=0, parent=None):
			return {"name": name, "latitude": lat, "longitude": lng, "parent_location": parent}

		locations = [
			place("Own", -25.8, 29.4),
			place("Parent", -25.8, 29.4),
			place("Child", 19.08, 72.8961, parent="Parent"),
			place("Machines"),
			place("Nowhere"),
			place("Default", 19.08, 72.8961),
			place("Sold Assets"),
		]
		self.assertEqual(
			machine_map.located(locations, ["Machines", "Sold Assets"]),
			["Child", "Machines", "Own", "Parent"],
		)


class MachinePoints(unittest.TestCase):
	def test_keeps_only_real_positions(self):
		rows = [
			{"latitude": -26.1, "longitude": 28.9},
			{"latitude": 0, "longitude": 0},
			{"latitude": -90, "longitude": 180},
		]
		self.assertEqual(machine_map.machine_points(rows), [[-26.1, 28.9]])


if __name__ == "__main__":
	unittest.main()
