"""Bench-free tests for the Site dashboard rules.

Run from the app root: python -m unittest tests.test_site_dashboard
A stand-in frappe module replaces the real one; all machines and figures are made up.
"""

import importlib.util
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import ClassVar
from unittest.mock import Mock, patch

stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.whitelist = lambda **kwargs: lambda fn: fn
stand_in_utils = types.ModuleType("frappe.utils")
for name in ("cint", "get_datetime", "getdate", "now_datetime"):
	setattr(stand_in_utils, name, lambda value=None: value)
stand_in.utils = stand_in_utils

settings_module = types.ModuleType("site_dashboard_settings")
settings_module.SETTINGS = "Site Dashboard Settings"
settings_module.check_site_access = lambda site: None
settings_module.covering_plan = lambda site, day: None

ROOT = Path(__file__).resolve().parents[1]
modules = {
	"frappe": stand_in,
	"frappe.utils": stand_in_utils,
	"engineering": types.ModuleType("engineering"),
	"engineering.engineering": types.ModuleType("engineering.engineering"),
	"engineering.engineering.doctype": types.ModuleType("engineering.engineering.doctype"),
	"engineering.engineering.doctype.site_dashboard_settings": types.ModuleType(
		"site_dashboard_settings_pkg"
	),
	"engineering.engineering.doctype.site_dashboard_settings.site_dashboard_settings": settings_module,
}
with patch.dict(sys.modules, modules):
	spec = importlib.util.spec_from_file_location(
		"site_dashboard", ROOT / "engineering/engineering/page/site_dashboard/site_dashboard.py"
	)
	dashboard = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(dashboard)


FRESH = date(2026, 12, 7)  # the day after the snapshot


class IndustryEngineeringMetricsTest(unittest.TestCase):
    def test_fleet_kpi_uses_available_hours_not_scheduled_hours(self):
        engine = Mock()
        engine.TARGETS = {"Industry Formula": (0.85, 0.75)}
        engine.read_sources.return_value = ()
        engine.build_rows.return_value = ([
            {"asset_type": "ADT", "indent": 0, "availability_percent": 9 / 12,
             "utilisation_percent": 6 / 12, "use_of_availability_percent": 6 / 9},
            {"asset_type": "Dozer", "indent": 0, "availability_percent": 0,
             "utilisation_percent": 0, "use_of_availability_percent": None},
        ], [])
        with patch.object(dashboard.frappe, "db", new=Mock(), create=True), \
             patch.object(dashboard, "can_read", return_value=True), \
             patch.object(dashboard, "import_module", return_value=engine):
            result = dashboard.engineering_metrics("Klipfontein", FRESH, FRESH)
        self.assertEqual(result["adts"]["availability"], 0.75)
        self.assertAlmostEqual(result["adts"]["utilisation"], 6 / 9)
        self.assertIsNone(result["dozers"]["utilisation"])
        self.assertEqual(result["utilisation_target"], 0.75)
        self.assertEqual(engine.validate_filters.call_args.args[0]["formula"], "Industry Formula")


class MonthOutlookTest(unittest.TestCase):
	production: ClassVar[dict] = {
		"date": date(2026, 12, 6),
		"month_to_date": 340000.0,
		"month_target": 860000.0,
		"month_forecast": 680000.0,
		"target": 34000.0,
	}

	def test_needed_per_day_spreads_the_gap_over_the_days_left(self):
		outlook = dashboard.month_outlook(self.production, date(2026, 12, 20), FRESH)
		self.assertEqual(outlook["days_left"], 14)
		self.assertEqual(outlook["remaining"], 520000.0)
		self.assertAlmostEqual(outlook["needed_per_day"], 520000.0 / 14)
		self.assertAlmostEqual(outlook["achievement"], 340000.0 / 860000.0)
		self.assertEqual(outlook["daily_target"], 34000.0)

	def test_stale_snapshot_counts_days_from_yesterday(self):
		outlook = dashboard.month_outlook(self.production, date(2026, 12, 20), date(2026, 12, 14))
		self.assertEqual(outlook["days_left"], 7, "14 to 20 Dec")
		self.assertAlmostEqual(outlook["needed_per_day"], 520000.0 / 7)

	def test_snapshot_from_today_counts_the_days_after_it(self):
		outlook = dashboard.month_outlook(self.production, date(2026, 12, 20), date(2026, 12, 6))
		self.assertEqual(outlook["days_left"], 14)

	def test_stale_snapshot_after_the_period_has_no_rate(self):
		outlook = dashboard.month_outlook(self.production, date(2026, 12, 20), date(2026, 12, 22))
		self.assertEqual(outlook["days_left"], -1)
		self.assertIsNone(outlook["needed_per_day"])

	def test_target_already_met_needs_nothing(self):
		outlook = dashboard.month_outlook(
			{**self.production, "month_to_date": 900000.0}, date(2026, 12, 20), FRESH
		)
		self.assertEqual(outlook["remaining"], 0.0)
		self.assertEqual(outlook["needed_per_day"], 0.0)

	def test_last_day_has_no_rate(self):
		outlook = dashboard.month_outlook(self.production, date(2026, 12, 6), FRESH)
		self.assertEqual(outlook["days_left"], 0)
		self.assertIsNone(outlook["needed_per_day"])

	def test_missing_figures_give_nothing(self):
		self.assertEqual(dashboard.month_outlook({}, date(2026, 12, 20), FRESH), {})
		self.assertEqual(
			dashboard.month_outlook({**self.production, "month_to_date": None}, date(2026, 12, 20), FRESH), {}
		)


class DownRowsTest(unittest.TestCase):
	now = datetime(2026, 12, 14, 12, 0)

	def test_longest_first_with_hours_and_indicator(self):
		rows = dashboard.down_rows(
			[
				{
					"asset_name": "TEST-ADT-1",
					"asset_category": "ADT",
					"breakdown_start_datetime": datetime(2026, 12, 14, 0, 0),
				},
				{
					"asset_name": "TEST-EX-1",
					"asset_category": "Excavator",
					"breakdown_reason": "Hydraulic hose",
					"breakdown_start_datetime": datetime(2026, 12, 10, 12, 0),
				},
				{"asset_name": "TEST-DZ-1", "asset_category": "Dozer", "breakdown_start_datetime": None},
			],
			self.now,
		)
		self.assertEqual([row["machine"] for row in rows], ["TEST-EX-1", "TEST-ADT-1"])
		self.assertEqual(rows[0]["hours"], 96.0)
		self.assertEqual(rows[0]["indicator"], "red")
		self.assertEqual(rows[0]["reason"], "Hydraulic hose")
		self.assertEqual(rows[1]["hours"], 12.0)
		self.assertEqual(rows[1]["indicator"], "green")

	def test_indicator_thresholds(self):
		self.assertEqual(dashboard.down_indicator(0), "green")
		self.assertEqual(dashboard.down_indicator(23.9), "green")
		self.assertEqual(dashboard.down_indicator(24), "yellow")
		self.assertEqual(dashboard.down_indicator(71.9), "yellow")
		self.assertEqual(dashboard.down_indicator(72), "red")

	def test_future_start_counts_as_zero(self):
		rows = dashboard.down_rows(
			[{"asset_name": "TEST-ADT-3", "breakdown_start_datetime": datetime(2026, 12, 15, 0, 0)}], self.now
		)
		self.assertEqual(rows[0]["hours"], 0.0)


INDICATORS = {"Critical": "Red", "High": "Red", "Medium": "Orange"}


class RiskRowsTest(unittest.TestCase):
	def test_keeps_report_order_and_counts_levels(self):
		rows = [
			{
				"asset": "TEST-1",
				"machine_name": "Test One",
				"category": "ADT",
				"risk": "Critical",
				"findings": "Coolant",
			},
			{"asset": "TEST-2", "category": "Dozer", "risk": "High", "findings": "Breakdowns"},
			{"asset": "TEST-3", "category": "ADT", "risk": "Medium", "findings": "Idle"},
		] + [{"asset": f"TEST-H{i}", "category": "ADT", "risk": "High"} for i in range(6)]
		result = dashboard.risk_rows(rows, INDICATORS)
		self.assertEqual(result["critical"], 1)
		self.assertEqual(result["high"], 7)
		self.assertEqual(len(result["machines"]), dashboard.RISK_LIMIT)
		self.assertEqual(
			result["machines"][0],
			{
				"machine": "Test One",
				"category": "ADT",
				"risk": "Critical",
				"indicator": "red",
				"findings": "Coolant",
			},
		)
		self.assertEqual(result["machines"][1]["machine"], "TEST-2")
		self.assertNotIn("TEST-3", [row["machine"] for row in result["machines"]])

	def test_no_graded_machines(self):
		self.assertEqual(dashboard.risk_rows([], INDICATORS), {"critical": 0, "high": 0, "machines": []})


class TopRiskTest(unittest.TestCase):
	"""top_risk with stand-ins for the report, its permission and the cache."""

	def setUp(self):
		self.cache = {}
		self.logged = []
		self.cleared = []
		self.report = types.SimpleNamespace(
			report=types.SimpleNamespace(SUMMARY_INDICATOR={"Critical": "Red", "High": "Red"}),
			execute=lambda filters: (
				[],
				[{"asset": "TEST-1", "category": "ADT", "risk": "Critical", "findings": "Coolant"}],
			),
		)
		cache = types.SimpleNamespace(
			get_value=self.cache.get,
			set_value=lambda key, value, expires_in_sec=None: self.cache.__setitem__(key, value),
		)
		frappe_patch = {
			"db": types.SimpleNamespace(exists=lambda doctype, name: True),
			"get_doc": lambda doctype, name: types.SimpleNamespace(is_permitted=lambda: True),
			"cache": cache,
			"PermissionError": type("PermissionError", (Exception,), {}),
			"clear_last_message": lambda: self.cleared.append(True),
			"log_error": lambda title=None: self.logged.append(title),
		}
		patcher = patch.multiple(dashboard.frappe, create=True, **frappe_patch)
		patcher.start()
		self.addCleanup(patcher.stop)
		module_patcher = patch.object(dashboard, "import_module", lambda name: self.report)
		module_patcher.start()
		self.addCleanup(module_patcher.stop)

	def test_grades_and_caches(self):
		result = dashboard.top_risk("Test Site")
		self.assertEqual(result["critical"], 1)
		self.assertEqual(result["machines"][0]["indicator"], "red")
		self.assertIn("engineering:site_dashboard:top_risk:Test Site", self.cache)

	def test_report_error_blanks_only_this_panel(self):
		def fail(filters):
			raise ValueError("bad record")

		self.report.execute = fail
		self.assertIsNone(dashboard.top_risk("Test Site"))
		self.assertEqual(self.logged, ["Site dashboard: Site Condition Monitoring failed for Test Site"])
		self.assertEqual(self.cleared, [True])
		self.assertEqual(self.cache, {}, "a failure is not cached")

	def test_permission_error_is_quiet(self):
		def deny(filters):
			raise dashboard.frappe.PermissionError

		self.report.execute = deny
		self.assertIsNone(dashboard.top_risk("Test Site"))
		self.assertEqual(self.logged, [])


class LtifrTest(unittest.TestCase):
	company: ClassVar[dict] = {"_company_ltifr_target": 1.39, "_company_ltifr_actual": 0.45}

	def test_site_target_wins(self):
		result = dashboard.ltifr({"ltifr": 2.55, "ltifr_target": 2.2}, self.company)
		self.assertEqual(result, {"ltifr": 2.55, "ltifr_target": 2.2, "ltifr_scope": "site"})

	def test_company_while_the_site_has_no_target(self):
		result = dashboard.ltifr({"ltifr": 0.0, "ltifr_target": 0.0}, self.company)
		self.assertEqual(result, {"ltifr": 0.45, "ltifr_target": 1.39, "ltifr_scope": "company"})

	def test_nothing_without_any_target(self):
		self.assertEqual(dashboard.ltifr({}, {}), {})


class FleetDaysTest(unittest.TestCase):
	def test_day_rows_by_fleet_group_in_date_order(self):
		rows = [
			{"indent": 0, "asset_type": "Excavator", "availability_percent": 0.9},
			{"indent": 1, "asset_type": "ADTs", "shift_date": "2026-12-02", "availability_percent": 0.7,
			 "utilisation_percent": 0.5, "breakdown_hours": 4},
			{"indent": 1, "asset_type": "ADT", "shift_date": "2026-12-01", "availability_percent": 0.8,
			 "utilisation_percent": 0.6, "breakdown_hours": 2},
			{"indent": 1, "asset_type": "Grader", "shift_date": "2026-12-01", "availability_percent": 0.5},
			{"indent": 2, "asset_type": "ADT", "shift_date": "2026-12-01", "fleet_number": "TEST-1"},
		]
		self.assertEqual(dashboard.fleet_days(rows), {"adts": [
			{"date": "2026-12-01", "availability": 0.8, "utilisation": 0.6, "breakdown_hours": 2},
			{"date": "2026-12-02", "availability": 0.7, "utilisation": 0.5, "breakdown_hours": 4},
		]})

	def test_fleet_key(self):
		self.assertEqual([dashboard.fleet_key(name) for name in ("Excavators", " dozer", "ADT’s", "Grader", None)],
						 ["excavators", "dozers", "adts", None, None])


if __name__ == "__main__":
	unittest.main()
