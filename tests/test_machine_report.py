"""Bench-free tests for the Machine Report rules.

Run from the app root: python -m unittest tests.test_machine_report
A stand-in frappe module replaces the real one; all rows are made up.
"""

import importlib.util
import sys
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch


class FrappeError(Exception):
	pass


def _throw(message):
	raise FrappeError(message)


stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.throw = _throw
stand_in.db = types.SimpleNamespace()
sys.modules.setdefault("frappe", stand_in)

SOURCE = (
	Path(__file__).resolve().parents[1] / "engineering/engineering/report/machine_report/machine_report.py"
)
spec = importlib.util.spec_from_file_location("machine_report_under_test", SOURCE)
report = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"frappe": stand_in}):
	spec.loader.exec_module(report)
report.frappe = stand_in
report._ = stand_in._


def breakdown(when, hours, classification, reason="Test reason", kind="Breakdown", status="Closed"):
	return {
		"breakdown_start_datetime": when,
		"downtime_type": kind,
		"breakdown_hours": hours,
		"breakdown_reason": reason,
		"failure_classification": classification,
		"open_closed": status,
	}


def fault(code, severity, when, description="Test fault", source="ECU"):
	return {
		"fault_code": code,
		"severity": severity,
		"fault_source": source,
		"description": description,
		"occurred_at": when,
	}


class FilterTests(unittest.TestCase):
	def test_asset_is_required(self):
		with self.assertRaises(FrappeError):
			report.clean_filters({})

	def test_defaults_and_window(self):
		filters = report.clean_filters({"asset": "TEST-ADT-01", "shift_date": "2026-12-06"})
		self.assertEqual(filters["shift"], "Day")
		self.assertEqual(filters["min_severity"], "Medium")
		self.assertEqual(filters["window_start"], date(2026, 11, 7))

	def test_rejects_unknown_shift(self):
		with self.assertRaises(FrappeError):
			report.clean_filters({"asset": "TEST-ADT-01", "shift": "Evening"})


class FaultTests(unittest.TestCase):
	def test_severity_names(self):
		self.assertEqual(report.normalize_bell_severity("CRITICAL!"), "Critical")
		self.assertEqual(report.normalize_bell_severity("medium"), "Medium")
		self.assertEqual(report.normalize_bell_severity(None), "Unrated")

	def test_groups_by_code_and_keeps_worst_severity(self):
		events = [
			fault("100.1", "", "2026-12-01 22:00:00"),
			fault("100.1", "CRITICAL!", "2026-12-06 22:00:00", "Oil pressure low"),
			fault("200.5", "Low", "2026-12-05 22:00:00"),
		]
		rows, hidden = report.fault_rows(events, "Medium")
		self.assertEqual(hidden, 0)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["severity"], "Critical")
		self.assertEqual(rows[0]["value"], "2")
		self.assertIn("06 Dec", rows[0]["detail"])

	def test_operator_events_shown_even_when_unrated(self):
		rows, _hidden = report.fault_rows([fault("18032.31", "", "2026-12-02 22:00:00")], "High")
		self.assertEqual(rows[0]["indicator"], "Harsh braking")
		self.assertEqual(rows[0]["severity"], "Unrated")

	def test_caps_rows_and_counts_hidden(self):
		events = [fault(f"9{n}.1", "High", "2026-12-02 22:00:00") for n in range(13)]
		rows, hidden = report.fault_rows(events, "Medium")
		self.assertEqual(len(rows), report.MAX_IOT_ROWS)
		self.assertEqual(hidden, 3)


class BreakdownTests(unittest.TestCase):
	def test_repeat_failure_within_72_hours_is_high(self):
		records = [
			breakdown("2026-12-01 19:00:00", 0.5, "Electrical"),
			breakdown("2026-12-03 07:00:00", 3.0, "Electrical"),
			breakdown("2026-12-03 11:00:00", 10.0, "Electrical"),
			breakdown("2026-11-10 07:00:00", 1.0, "Hydraulic"),
		]
		rows = report.breakdown_rows(records, None)
		by_name = {row["indicator"]: row for row in rows}
		self.assertEqual(by_name["Breakdowns"]["value"], "4")
		self.assertEqual(by_name["Breakdowns"]["severity"], "Watch")
		self.assertEqual(by_name["Repeat failure: Electrical"]["severity"], "High")
		self.assertEqual(by_name["Last planned maintenance"]["severity"], "No data")

	def test_spread_out_repeats_are_watch(self):
		records = [breakdown(f"2026-11-{day:02d} 08:00:00", 1, "Mechanical") for day in (2, 12, 22)]
		rows = report.breakdown_rows(records, None)
		repeat = [row for row in rows if row["indicator"].startswith("Repeat")]
		self.assertEqual(repeat[0]["severity"], "Watch")

	def test_open_breakdown_and_last_service(self):
		records = [breakdown("2026-12-06 04:00:00", 0, "Engine", "No power", status="Open")]
		service = breakdown("2026-11-19 13:00:00", 2, None, "250 h service", kind="Planned Maintenance")
		rows = report.breakdown_rows(records, service)
		names = [row["indicator"] for row in rows]
		self.assertIn("Open breakdown", names)
		self.assertEqual(rows[-1]["value"], "19 Nov 2026")

	def test_pre_use_without_breakdowns_is_a_data_issue(self):
		rows = report.status_rows(
			{"Pre-Use/Production": 20}, [breakdown("2026-12-01 08:00:00", 4, "Mechanical")]
		)
		self.assertEqual(rows[0]["severity"], "Data issue")


class ShiftTests(unittest.TestCase):
	def test_diesel_without_rate_is_no_data(self):
		row = report.diesel_row(300, None, 10, "Test Truck")
		self.assertEqual(row["severity"], "No data")
		self.assertIn("Test Truck", row["detail"])

	def test_diesel_variance_grades(self):
		self.assertEqual(report.diesel_row(833, 77, 10, "Test Dozer")["severity"], "Watch")
		self.assertEqual(report.diesel_row(1000, 77, 10, "Test Dozer")["severity"], "High")
		self.assertEqual(report.diesel_row(780, 77, 10, "Test Dozer")["severity"], "OK")

	def test_unproductive_hours(self):
		row = report.unproductive_row(10, 7)
		self.assertEqual(row["value"], "3.0 h")
		self.assertEqual(row["severity"], "High")

	def test_meter_reading_outside_range(self):
		self.assertEqual(report.meter_row(100, 110, [105])["severity"], "OK")
		self.assertEqual(report.meter_row(100, 110, [1050])["severity"], "Data issue")

	def test_missing_from_pre_use_sheet(self):
		rows = report.shift_rows({"pre_use": {}})
		self.assertEqual(rows[0]["severity"], "Data issue")

	def test_production_tables_missing_means_no_shift_rows(self):
		self.assertEqual(report.shift_rows({"pre_use": None}), [])


class OilAndIdleTests(unittest.TestCase):
	def test_latest_sample_per_component(self):
		samples = [
			{"component": "ENGINE", "sampledate": "2026-11-01", "status": 3, "actiontext": "Drain the oil."},
			{"component": "ENGINE", "sampledate": "2026-06-01", "status": 0, "actiontext": ""},
			{"component": "LFD", "sampledate": "2026-10-01", "status": 0, "actiontext": ""},
		]
		rows = report.oil_rows(samples)
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["indicator"], "Oil: Engine")
		self.assertEqual(rows[0]["severity"], "High")

	def test_all_normal_is_one_row(self):
		rows = report.oil_rows([{"component": "ENGINE", "sampledate": "2026-11-01", "status": 0}])
		self.assertEqual(rows[0]["severity"], "OK")

	def test_no_samples(self):
		self.assertEqual(report.oil_rows([])[0]["severity"], "No data")

	def test_idle_share(self):
		rows = report.idle_rows({"idle_min": 100, "idle_max": 140, "hours_min": 1000, "hours_max": 1100}, 30)
		self.assertEqual(rows[0]["severity"], "High")


class ExecuteTests(unittest.TestCase):
	def test_end_to_end_with_made_up_machine(self):
		data = {
			"asset": "TEST-ADT-01",
			"item_name": "Test Truck",
			"asset_category": "ADT",
			"location": "Test Site",
			"smr": {"hours": 1234.5, "source": "Bell"},
			"pre_use": {"eng_hrs_start": 1224, "eng_hrs_end": 1234, "working_hours": 10},
			"status_counts": {"Pre-Use/Production": 50, "Pre-Use/Breakdown": 4},
			"diesel": [{"litres_issued": 300, "hours_km": "1229"}],
			"burn_rate": None,
			"productive_slots": 7,
			"lost_hours": None,
			"bell_counters": None,
			"faults": [fault("100.1", "CRITICAL!", "2026-12-06 22:00:00", "Oil pressure <low>")],
			"breakdowns": [breakdown("2026-12-03 07:00:00", 3, "Electrical", "Won't start <b>")],
			"last_service": None,
			"oil_samples": [],
		}
		with patch.object(report, "fetch_machine_data", return_value=data):
			columns, rows, message, chart, summary = report.execute(
				{"asset": "TEST-ADT-01", "shift_date": "2026-12-06", "shift": "Day"}
			)
		self.assertEqual(columns[5]["fieldname"], "severity")
		self.assertIsNone(chart)
		self.assertEqual(summary[2]["value"], "Critical")
		self.assertEqual(summary[2]["indicator"], "Red")
		self.assertIn("1 critical", summary[4]["value"])
		self.assertIn("&lt;low&gt;", message)
		self.assertNotIn("<low>", message)
		self.assertTrue(any(row["indicator"] == "Unproductive hours" for row in rows))


if __name__ == "__main__":
	unittest.main()
