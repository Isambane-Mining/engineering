"""Bench-free tests for the Machine Condition Monitoring rules.

Run from the app root: python -m unittest tests.test_machine_condition_monitoring
A stand-in frappe module replaces the real one; all rows are made up.
"""

import importlib.util
import json
import sys
import types
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit


class FrappeError(Exception):
	pass


def _throw(message, exc=None):
	raise FrappeError(message)


stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.throw = _throw
stand_in.whitelist = lambda **kwargs: lambda fn: fn
stand_in.db = types.SimpleNamespace()
# execute() first applies Frappe's User Permission rules to the asset; allowed unless a test says no.
stand_in.get_doc = lambda doctype, name: {"doctype": doctype, "name": name}
stand_in.permissions = types.SimpleNamespace(has_user_permission=lambda doc: True)
stand_in.PermissionError = PermissionError
stand_in_utils = types.ModuleType("frappe.utils")
stand_in_utils.nowdate = lambda: "2026-12-10"
stand_in_utils.get_datetime = lambda value: value
stand_in_utils.get_fullname = lambda user: user
stand_in.utils = stand_in_utils

SOURCE = (
	Path(__file__).resolve().parents[1]
	/ "engineering/engineering/report/machine_condition_monitoring/machine_condition_monitoring.py"
)
spec = importlib.util.spec_from_file_location("machine_condition_monitoring_under_test", SOURCE)
report = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"frappe": stand_in, "frappe.utils": stand_in_utils}):
	spec.loader.exec_module(report)

TODAY = date(2026, 12, 10)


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


def pre_use(day, shift, start, end, hours=None, status="Pre-Use/Production"):
	return {
		"shift_date": day,
		"shift": shift,
		"eng_hrs_start": start,
		"eng_hrs_end": end,
		"working_hours": hours if hours is not None else end - start,
		"status": status,
	}


def diesel(day, shift, litres, hours_km=""):
	return {"shift_date": day, "shift": shift, "litres_issued": litres, "hours_km": hours_km}


class FilterTests(unittest.TestCase):
	def test_asset_is_the_only_required_filter(self):
		with self.assertRaises(FrappeError):
			report.clean_filters({}, today=TODAY)
		filters = report.clean_filters({"asset": "TEST-ADT-01"}, today=TODAY)
		self.assertEqual(filters["to_date"], TODAY)
		self.assertEqual(filters["from_date"], date(2026, 11, 10))
		self.assertEqual(filters["iot_threshold"], report.IOT_FILTERS["Medium and up"])

	def test_today_comes_from_nowdate(self):
		self.assertEqual(report.clean_filters({"asset": "TEST-ADT-01"})["today"], TODAY)

	def test_rejects_reversed_and_too_long_ranges(self):
		with self.assertRaises(FrappeError):
			report.clean_filters({"asset": "A", "from_date": "2026-12-05", "to_date": "2026-12-01"}, TODAY)
		with self.assertRaises(FrappeError):
			report.clean_filters({"asset": "A", "from_date": "2025-01-01", "to_date": "2026-12-01"}, TODAY)

	def test_rejects_unknown_iot_filter(self):
		with self.assertRaises(FrappeError):
			report.clean_filters({"asset": "A", "iot_faults": "Medium"}, TODAY)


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
		rows, hidden = report.fault_rows(events, report.IOT_FILTERS["Medium and up"])
		self.assertEqual(hidden, 0)
		self.assertEqual([row["severity"] for row in rows], ["Critical"])
		self.assertEqual(rows[0]["value"], "2")
		self.assertIn("06 Dec", rows[0]["detail"])

	def test_all_shows_low_and_unrated(self):
		events = [fault("200.5", "Low", "2026-12-05 22:00:00"), fault("300.1", "", "2026-12-05 22:00:00")]
		rows, _hidden = report.fault_rows(events, report.IOT_FILTERS["All"])
		self.assertEqual(len(rows), 2)

	def test_operator_events_shown_even_when_unrated(self):
		rows, _hidden = report.fault_rows(
			[fault("18032.31", "", "2026-12-02 22:00:00")], report.IOT_FILTERS["Critical"]
		)
		self.assertEqual(rows[0]["indicator"], "Harsh braking")

	def test_harsh_braking_is_the_brake_test_not_a_fault(self):
		events = [
			fault("18032.31", "High", "2026-12-02 22:00:00"),
			fault("18036.31", "High", "2026-12-02 22:00:00"),
		]
		rows, _hidden = report.fault_rows(events, report.IOT_FILTERS["All"])
		by_code = {row["fault_code"]: row for row in rows}
		# Still listed, but Unrated: no risk, no fault card, no ticket.
		self.assertEqual(by_code["18032.31"]["severity"], "Unrated")
		self.assertIn("daily brake test, not a fault", by_code["18032.31"]["detail"])
		self.assertFalse(report.is_unattended(by_code["18032.31"]))
		self.assertEqual(report.risk_level(rows), "High")
		self.assertEqual(by_code["18036.31"]["severity"], "High")

	def test_caps_rows_and_counts_hidden(self):
		events = [fault(f"9{n}.1", "High", "2026-12-02 22:00:00") for n in range(13)]
		rows, hidden = report.fault_rows(events, report.IOT_FILTERS["Medium and up"])
		self.assertEqual(len(rows), report.MAX_IOT_ROWS)
		self.assertEqual(hidden, 3)


class ShiftTests(unittest.TestCase):
	def data(self, **overrides):
		data = {
			"asset_category": "ADT",
			"item_name": "Test Truck",
			"burn_rate": 30,
			"pre_use": [
				pre_use("2026-12-03", "Day", 1000, 1010),
				pre_use("2026-12-03", "Night", 1010, 1019),
				pre_use("2026-12-04", "Morning", 1019, 1025),
				pre_use("2026-12-10", "Day", 1025, 1027),
			],
			"productive_slots": {
				(date(2026, 12, 3), "Day"): set(range(10)),
				(date(2026, 12, 3), "Night"): {1, 2},
			},
			"diesel": [
				diesel("2026-12-03", "Day", 300, "1005"),
				diesel("2026-12-03", "Night", 266, "24766"),
				diesel("2026-12-10", "Day", 999, "1026"),
			],
			"lost_hours": None,
		}
		data.update(overrides)
		return data

	def rows(self, **overrides):
		rows = report.shift_rows(self.data(**overrides), date(2026, 11, 10), TODAY)
		return {row["indicator"]: row for row in rows}

	def test_unproductive_hours_add_up_and_name_worst_shift(self):
		row = self.rows()["Unproductive hours"]
		self.assertEqual(row["value"], "7.0 h")
		self.assertEqual(row["reference"], "19.0 h worked")
		self.assertIn("worst 03 Dec Night, 7.0 h", row["detail"])
		self.assertIn("1 Morning/Afternoon shifts not counted", row["detail"])
		self.assertEqual(row["severity"], "High")

	def test_today_is_not_counted_or_flagged(self):
		rows = self.rows()
		self.assertEqual(rows["Diesel vs benchmark"]["value"], "566 L")
		self.assertNotIn("10 Dec", rows["Unproductive hours"]["detail"])

	def test_diesel_compares_range_totals(self):
		row = self.rows()["Diesel vs benchmark"]
		self.assertEqual(row["reference"], "750 L")
		self.assertEqual(row["severity"], "High")

	def test_diesel_without_rate_is_no_data(self):
		row = self.rows(burn_rate=None)["Diesel vs benchmark"]
		self.assertEqual(row["severity"], "No data")
		self.assertIn("Test Truck", row["detail"])

	def test_meter_readings_out_of_range(self):
		row = self.rows()["Meter readings out of range"]
		self.assertEqual(row["value"], "1")
		self.assertEqual(row["reference"], "2 checked")
		self.assertIn("03 Dec Night: 24,766", row["detail"])

	def test_lost_hours_name_worst_shift(self):
		lost = [
			{"shift_date": "2026-12-02", "shift": "Day", "plant_specific": 1, "absenteeism": 0},
			{"shift_date": "2026-12-03", "shift": "Night", "plant_specific": 0, "absenteeism": 4},
		]
		row = self.rows(lost_hours=lost)["Lost hours"]
		self.assertEqual(row["value"], "5.0 h")
		self.assertIn("worst 03 Dec Night, 4.0 h", row["detail"])

	def test_no_pre_use_rows(self):
		flagged = report.shift_rows({"pre_use": []}, date(2026, 11, 10), TODAY)
		self.assertEqual(flagged[0]["severity"], "Data issue")
		self.assertEqual(report.shift_rows({"pre_use": []}, TODAY, TODAY), [])

	def test_production_tables_missing_means_no_shift_rows(self):
		self.assertEqual(report.shift_rows({"pre_use": None}, date(2026, 11, 10), TODAY), [])

	def test_later_sheet_for_same_shift_wins(self):
		shifts = report.shift_map(
			[pre_use("2026-12-03", "Day", 1000, 1004), pre_use("2026-12-03", "Day", 1000, 1010)]
		)
		self.assertEqual(shifts[(date(2026, 12, 3), "Day")]["hours"], 10)

	def test_smr_prefers_bell_then_latest_pre_use(self):
		self.assertEqual(report.smr({"bell_hours": 8736.8, "pre_use": []}), (8736.8, "Bell"))
		self.assertEqual(
			report.smr({"bell_hours": None, "pre_use": self.data()["pre_use"]}), (1027, "Pre-Use")
		)
		self.assertEqual(report.smr({"bell_hours": None, "pre_use": None}), (None, None))


class BreakdownTests(unittest.TestCase):
	def test_repeat_failure_within_72_hours_is_high(self):
		records = [
			breakdown("2026-12-01 19:00:00", 0.5, "Electrical"),
			breakdown("2026-12-03 07:00:00", 3.0, "Electrical"),
			breakdown("2026-12-03 11:00:00", 10.0, "Electrical"),
			breakdown("2026-11-10 07:00:00", 1.0, "Hydraulic"),
		]
		by_name = {row["indicator"]: row for row in report.breakdown_rows(records, None)}
		self.assertEqual(by_name["Breakdowns"]["value"], "4")
		self.assertEqual(by_name["Breakdowns"]["severity"], "Watch")
		self.assertEqual(by_name["Repeat failure: Electrical"]["severity"], "High")
		self.assertEqual(by_name["Last planned maintenance"]["severity"], "No data")

	def test_spread_out_repeats_are_watch(self):
		records = [breakdown(f"2026-11-{day:02d} 08:00:00", 1, "Mechanical") for day in (2, 12, 22)]
		repeat = [
			row for row in report.breakdown_rows(records, None) if row["indicator"].startswith("Repeat")
		]
		self.assertEqual(repeat[0]["severity"], "Watch")

	def test_open_breakdown_and_last_service(self):
		records = [breakdown("2026-12-06 04:00:00", 0, "Engine", "No power", status="Open")]
		service = breakdown("2026-11-19 13:00:00", 2, None, "250 h service", kind="Planned Maintenance")
		rows = report.breakdown_rows(records, service)
		self.assertIn("Open breakdown", [row["indicator"] for row in rows])
		self.assertEqual(rows[-1]["value"], "19 Nov 2026")

	def test_pre_use_without_breakdowns_is_a_data_issue(self):
		rows = report.status_rows(
			[pre_use("2026-12-01", "Day", 1, 2)], [breakdown("2026-12-01 08:00:00", 4, "Mechanical")]
		)
		self.assertEqual(rows[0]["severity"], "Data issue")


class OilAndIdleTests(unittest.TestCase):
	def test_latest_sample_per_component(self):
		samples = [
			{"component": "ENGINE", "sampledate": "2026-11-01", "status": 3, "actiontext": "Drain the oil."},
			{"component": "ENGINE", "sampledate": "2026-06-01", "status": 0, "actiontext": ""},
			{"component": "LFD", "sampledate": "2026-10-01", "status": 0, "actiontext": ""},
		]
		rows = report.oil_rows(samples)
		self.assertEqual([row["indicator"] for row in rows], ["Oil: Engine"])
		self.assertEqual(rows[0]["severity"], "High")
		self.assertEqual(rows[0]["detail"], "taken 01 Nov 2026 · Drain the oil.")

	def test_a_bad_result_is_a_fault_until_handled_and_again_with_the_next_one(self):
		def oil(received, ticket=None, dismissed=None):
			sample = {"name": 7, "component": "Engine ", "sampledate": "2026-11-01", "status": 4}
			rows = report.oil_rows([{**sample, "actiontext": "Drain.\nResample.", "creation": received}])
			tickets = [{"name": "TEST-MSR-1", "fault_code": "OIL ENGINE", **ticket}] if ticket else []
			report.attach_tickets(rows, tickets)
			return report.attach_dismissals(
				rows, {"OIL ENGINE": {"settled_on": dismissed}} if dismissed else {}
			)[0]

		new = oil("2026-11-08 10:00:00")
		self.assertEqual(new["fault_code"], "OIL ENGINE")
		self.assertEqual(
			new["ticket_text"], "Oil: Engine\nSample 7 of 01 Nov 2026, status 4: Drain. Resample."
		)
		self.assertTrue(report.is_unattended(new))
		self.assertEqual(report.risk_level([new]), "Critical")
		# An open ticket stays with the component when its next result comes in.
		self.assertEqual(oil("2026-11-08 10:00:00", ticket={"status": "Open"})["ticket"], "TEST-MSR-1")
		closed = {"status": "Closed", "end_time": "2026-11-05 10:00:00"}
		self.assertTrue(report.is_handled(oil("2026-11-04 10:00:00", ticket=closed)))
		self.assertTrue(report.is_handled(oil("2026-11-04 10:00:00", dismissed="2026-11-05 10:00:00")))
		# Taken before the ticket closed or the dismissal, but the result only came in afterwards.
		self.assertTrue(report.is_unattended(oil("2026-11-08 10:00:00", ticket=closed)))
		self.assertTrue(report.is_unattended(oil("2026-11-08 10:00:00", dismissed="2026-11-05 10:00:00")))

	def test_open_deviations_are_faults_graded_by_operating_status(self):
		def deviation(name, status):
			return {
				"name": name,
				"report_datetime": "2026-12-01 07:00:00",
				"creation": "2026-12-02 09:00:00",
				"deviation_details": "-Hooter not working\n-Strobe light",
				"operating_status": status,
			}

		rows = report.deviation_rows(
			[
				deviation("T-1", "Working"),
				deviation("T-2", "Go But 48 Hours"),
				deviation("T-3", "Don't operate machine"),
			]
		)
		self.assertEqual(
			[(row["fault_code"], row["severity"]) for row in rows],
			[("DEV T-3", "Critical"), ("DEV T-2", "High"), ("DEV T-1", "Low")],
		)
		self.assertEqual(rows[0]["indicator"], "Deviation: Hooter not working -Strobe light")
		self.assertEqual(rows[0]["fault_last"], "2026-12-02 09:00:00")
		self.assertIn("(Don't operate machine): Hooter not working", rows[0]["ticket_text"])
		self.assertEqual(report.deviation_rows([])[0]["severity"], "OK")

	def test_every_operating_status_that_needs_a_repair_is_graded(self):
		path = SOURCE.parents[2] / "doctype/pre_use_deviation/pre_use_deviation.json"
		field = next(
			f for f in json.loads(path.read_text())["fields"] if f["fieldname"] == "operating_status"
		)
		options = set(field["options"].split("\n"))
		self.assertEqual(options - set(report.DEVIATION_SEVERITY), {"Working", "Off Site"})
		self.assertLessEqual(set(report.DEVIATION_SEVERITY), options)

	def test_all_normal_is_one_row(self):
		rows = report.oil_rows([{"component": "ENGINE", "sampledate": "2026-11-01", "status": 0}])
		self.assertEqual(rows[0]["severity"], "OK")

	def test_no_samples(self):
		self.assertEqual(report.oil_rows([])[0]["severity"], "No data")

	def test_idle_share(self):
		rows = report.idle_rows({"idle_min": 100, "idle_max": 140, "hours_min": 1000, "hours_max": 1100})
		self.assertEqual(rows[0]["severity"], "High")


class TicketTests(unittest.TestCase):
	def ticket(self, name, status="Open", end_time=None, code="100.1", action=""):
		return {
			"name": name,
			"fault_code": code,
			"priority": "Critical",
			"artisan_fullname": "Test Artisan",
			"status": status,
			"description_of_work_done": action,
			"end_time": end_time,
		}

	def fault_row(self, when="2026-12-06 22:00:00"):
		rows, _hidden = report.fault_rows([fault("100.1", "CRITICAL!", when, "Coolant level too low")], 0)
		return rows

	def test_fault_rows_keep_code_and_last_seen(self):
		row = self.fault_row()[0]
		self.assertEqual((row["fault_code"], row["fault_last"]), ("100.1", "2026-12-06 22:00:00"))

	def test_latest_open_ticket_is_attached(self):
		tickets = [self.ticket("TEST-MSR-2"), self.ticket("TEST-MSR-1", "Closed", "2026-12-01 10:00:00")]
		row = report.attach_tickets(self.fault_row(), tickets)[0]
		self.assertEqual((row["ticket"], row["ticket_status"]), ("TEST-MSR-2", "Open"))
		self.assertEqual((row["ticket_priority"], row["ticket_assigned_to"]), ("Critical", "Test Artisan"))
		self.assertEqual(row["ticket_url"], "/app/mechanical-service-report/TEST-MSR-2")

	def test_closed_ticket_counts_until_the_fault_comes_back(self):
		closed = [
			{
				**self.ticket("TEST-MSR-1", "Closed", "2026-12-07 08:00:00", action="Topped up"),
				"opened_by": "Test Foreman",
				"creation": "2026-12-07 06:20:00",
			}
		]
		row = report.attach_tickets(self.fault_row(), closed, {"TEST-MSR-1": "Test Supervisor"})[0]
		self.assertEqual((row["ticket_status"], row["ticket_action"]), ("Closed", "Topped up"))
		self.assertEqual(
			(
				row["ticket_opened_by"],
				row["ticket_opened_at"],
				row["ticket_closed_by"],
				row["ticket_closed_at"],
			),
			("Test Foreman", "2026-12-07 06:20:00", "Test Supervisor", "2026-12-07 08:00:00"),
		)
		self.assertFalse(report.is_unattended(row))
		# Back after the close: unattended again from the close, with no ticket.
		again = report.attach_tickets(self.fault_row("2026-12-08 22:00:00"), closed)[0]
		self.assertNotIn("ticket", again)
		self.assertEqual(again["fault_since"], "2026-12-08 22:00:00")
		self.assertTrue(report.is_unattended(again))

	def test_dismissed_until_the_fault_comes_back(self):
		dismissal = {
			"100.1": {
				"settled_on": "2026-12-07 09:00:00",
				"settled_by_name": "Test Foreman",
				"note": "Sensor",
			}
		}
		# Dismissed with an open ticket: set aside all the same.
		row = report.attach_dismissals(
			report.attach_tickets(self.fault_row(), [self.ticket("TEST-MSR-1")]), dismissal
		)[0]
		self.assertEqual(
			row["dismissed"], {"by": "Test Foreman", "on": "2026-12-07 09:00:00", "note": "Sensor"}
		)
		self.assertFalse(report.is_unattended(row))
		# Came in again after the dismissal: unattended from the dismissal on.
		events = [
			fault("100.1", "CRITICAL!", when, "Coolant")
			for when in ("2026-12-06 22:00:00", "2026-12-08 22:00:00")
		]
		again = report.attach_dismissals(
			report.attach_tickets(report.fault_rows(events, 0)[0], []), dismissal
		)[0]
		self.assertNotIn("dismissed", again)
		self.assertEqual(again["fault_since"], "2026-12-07 09:00:00")
		self.assertTrue(report.is_unattended(again))

	def test_seen_by_counts_views_since_the_fault_became_unattended(self):
		rows = report.attach_tickets(self.fault_row(), [])
		self.assertEqual(str(report.seen_since(rows)), "2026-12-06 22:00:00")
		views = [
			("Test Foreman", "2026-12-05 07:00:00"),
			("Test Supervisor", "2026-12-07 06:10:00"),
			("Test Foreman", "2026-12-07 07:45:00"),
			("Test Supervisor", "2026-12-07 09:00:00"),
		]
		row = report.attach_seen(rows, views)[0]
		self.assertEqual(
			row["seen_by"],
			[
				{"by": "Test Foreman", "at": "2026-12-07 07:45:00"},
				{"by": "Test Supervisor", "at": "2026-12-07 09:00:00"},
			],
		)

	def test_faults_older_than_three_months_get_no_card_and_dont_count(self):
		def fault_row(last, to_date=date(2026, 12, 22), **extra):
			row = {"section": report.SECTION_IOT, "severity": "High", "fault_code": "1.1", "fault_last": last}
			return report.drop_old_faults([{**row, **extra}], to_date, date(2026, 12, 22))[0]

		self.assertTrue(report.is_unattended(fault_row("2026-09-23 23:00:00")))
		old = fault_row("2026-09-22 08:00:00")
		self.assertFalse(report.is_unattended(old))
		self.assertEqual(report.risk_level([old]), "No data")
		# In a report of that time it still counted; it just can't be ticketed today.
		then = fault_row("2026-09-22 08:00:00", to_date=date(2026, 9, 30))
		self.assertEqual((report.risk_level([then]), report.is_unattended(then)), ("High", False))
		ticketed = fault_row("2026-09-22 08:00:00", ticket_status="Open")
		self.assertEqual((report.risk_level([ticketed]), report.is_unattended(ticketed)), ("High", True))
		# Dismissed or closed ones stay handled.
		self.assertTrue(report.is_handled(fault_row("2026-09-22 08:00:00", ticket_status="Closed")))

	def test_tickets_for_other_codes_are_ignored(self):
		other = self.ticket("TEST-MSR-3", code="200.5")
		self.assertNotIn("ticket", report.attach_tickets(self.fault_row(), [other])[0])


class LinkTests(unittest.TestCase):
	START, END = date(2026, 11, 10), date(2026, 12, 10)

	def url(self, row):
		return report.attach_links([row], "TEST-ADT-01", self.START, self.END)[0]["source_url"]

	def test_fault_row_links_to_filtered_list(self):
		rows, _hidden = report.fault_rows([fault("100.1", "High", "2026-12-06 22:00:00")], 0)
		url = self.url(rows[0])
		self.assertTrue(url.startswith("/app/bell-equipment-fault-codes?"))
		query = parse_qs(urlsplit(url).query)
		self.assertEqual(query["asset"], ["TEST-ADT-01"])
		self.assertEqual(query["fault_code"], ["100.1"])
		self.assertEqual(query["record_type"], ["Fault Event"])
		self.assertEqual(json.loads(query["occurred_at"][0]), ["Between", ["2026-11-10", "2026-12-10"]])
		self.assertNotIn("ref", rows[0])

	def test_single_records_link_to_the_document(self):
		service = breakdown("2026-11-19 13:00:00", 2, None, "Service", kind="Planned Maintenance")
		service["name"] = "TEST/PBM 01"
		rows = report.breakdown_rows([], service)
		self.assertEqual(self.url(rows[-1]), "/app/plant-breakdown-or-maintenance/TEST%2FPBM%2001")

	def test_repeat_failure_filters_classification_and_breakdowns(self):
		records = [breakdown(f"2026-12-0{day} 08:00:00", 1, "Electrical") for day in (1, 2, 3)]
		row = next(r for r in report.breakdown_rows(records, None) if r["indicator"].startswith("Repeat"))
		query = parse_qs(urlsplit(self.url(row)).query)
		self.assertEqual(query["failure_classification"], ["Electrical"])
		self.assertEqual(query["downtime_type"], ["Breakdown"])

	def test_missing_service_links_to_planned_maintenance(self):
		row = report.breakdown_rows([], None)[-1]
		self.assertEqual(parse_qs(urlsplit(self.url(row)).query)["downtime_type"], ["Planned Maintenance"])

	def test_shift_rows_open_the_worst_shift_sheet(self):
		shifts = report.shift_map([pre_use("2026-12-03", "Night", 1010, 1019)])
		row = report.unproductive_row(shifts, {})
		url = self.url(row)
		self.assertTrue(url.startswith("/app/hourly-production?"))
		query = parse_qs(urlsplit(url).query)
		self.assertEqual(query["prod_date"], ["2026-12-03"])
		self.assertEqual(query["shift"], ["Night"])
		self.assertNotIn("asset", query)

	def test_oil_list_looks_back_a_year(self):
		row = report.oil_rows([])[0]
		query = parse_qs(urlsplit(self.url(row)).query)
		self.assertEqual(json.loads(query["sampledate"][0])[1][0], "2025-11-10")


class ExecuteTests(unittest.TestCase):
	def test_end_to_end_with_made_up_machine(self):
		data = {
			"asset": "TEST-ADT-01",
			"item_name": "Test Truck",
			"asset_category": "ADT",
			"location": "Test Site",
			"bell_hours": 1234.5,
			"pre_use": [pre_use("2026-12-03", "Day", 1224, 1234)],
			"diesel": [diesel("2026-12-03", "Day", 300, "1229")],
			"burn_rate": None,
			"productive_slots": {(date(2026, 12, 3), "Day"): set(range(7))},
			"lost_hours": None,
			"bell_counters": None,
			"faults": [fault("100.1", "CRITICAL!", "2026-12-06 22:00:00", "Oil pressure <low>")],
			"breakdowns": [breakdown("2026-12-03 07:00:00", 3, "Electrical", "Won't start <b>")],
			"last_service": None,
			"oil_samples": [],
		}
		filters = {"asset": "TEST-ADT-01", "from_date": "2026-11-10", "to_date": "2026-12-10"}
		ticket = {"name": "TEST-MSR-1", "fault_code": "100.1", "status": "Open", "end_time": None}
		views = {
			"TEST-ADT-01": [("Test Foreman", "2026-12-06 21:00:00"), ("Test Foreman", "2026-12-07 06:10:00")]
		}
		with (
			patch.object(report, "fetch_machine_data", return_value=data),
			patch.object(report, "get_tickets", return_value=[ticket]),
			patch.object(report, "get_ticket_closers", return_value={}),
			patch.object(report, "get_dismissals", return_value={}),
			patch.object(report, "get_views", return_value=views) as get_views,
		):
			columns, rows, message, chart, summary = report.execute(filters)
		fault_row = next(r for r in rows if r.get("fault_code") == "100.1")
		self.assertEqual(fault_row["ticket"], "TEST-MSR-1")
		# Views are read from when the fault appeared; one before it doesn't count.
		self.assertEqual(str(get_views.call_args.args[1]), "2026-12-06 22:00:00")
		self.assertEqual(fault_row["seen_by"], [{"by": "Test Foreman", "at": "2026-12-07 06:10:00"}])
		self.assertEqual(columns[5]["fieldname"], "severity")
		self.assertIsNone(chart)
		self.assertEqual(summary[1]["label"], "SMR (Bell)")
		self.assertEqual(summary[2]["value"], "Critical")
		self.assertEqual(summary[3]["label"], "Breakdown hours (10 Nov - 10 Dec)")
		self.assertIn("1 critical", summary[4]["value"])
		self.assertIsNone(message)
		self.assertTrue(any(row["indicator"] == "Unproductive hours" for row in rows))


class RiskLevelTests(unittest.TestCase):
	def test_only_iot_and_condition_count(self):
		rows = [
			report._row(report.SECTION_SHIFT, "Diesel vs benchmark", "1", "", "", "High", ""),
			report._row(report.SECTION_SHIFT, "Pre-Use sheet", "0", "", "", "Data issue", ""),
			report._row(report.SECTION_CONDITION, "Breakdowns", "2", "", "", "Watch", ""),
		]
		self.assertEqual(report.risk_level(rows), "Medium")
		self.assertEqual(report.risk_level(rows[:2]), "No data")
		rows.append(report._row(report.SECTION_IOT, "Engine overheat", "1", "", "", "Critical", ""))
		self.assertEqual(report.risk_level(rows), "Critical")
		rows[-1]["dismissed"] = {"by": "Test User", "on": "2026-12-11 08:00:00", "note": "Sensor"}
		self.assertEqual(report.risk_level(rows), "Medium")
		rows[-1].pop("dismissed")
		rows[-1]["ticket_status"] = "Closed"
		self.assertEqual(report.risk_level(rows), "Medium")


class AccessTests(unittest.TestCase):
	def test_refuses_a_machine_the_user_may_not_see_before_reading_anything(self):
		checked = []

		def has_user_permission(doc):
			checked.append(doc)
			return False

		with (
			patch.object(stand_in.permissions, "has_user_permission", side_effect=has_user_permission),
			patch.object(report, "fetch_machine_data", side_effect=AssertionError("read before the check")),
		):
			with self.assertRaises(FrappeError):
				report.execute({"asset": "TEST-ADT-01", "from_date": "2026-11-10", "to_date": "2026-12-10"})
		self.assertEqual(checked, [{"doctype": "Asset", "name": "TEST-ADT-01"}])


if __name__ == "__main__":
	unittest.main()
