"""Bench-free tests for the Site Condition Monitoring report rules.

Run from the app root: python -m unittest tests.test_site_condition_monitoring
A stand-in frappe module replaces the real one; all machines and rows are made up.
"""

import importlib.util
import re
import sys
import types
import unittest
from datetime import date, datetime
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
stand_in_utils = types.ModuleType("frappe.utils")
stand_in_utils.nowdate = lambda: "2026-12-11"
stand_in_utils.get_datetime = lambda value: value
stand_in_utils.get_fullname = lambda user: user
stand_in.utils = stand_in_utils

ROOT = Path(__file__).resolve().parents[1]


def _load(name, relative):
	spec = importlib.util.spec_from_file_location(name, ROOT / relative)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


report_package = types.ModuleType("engineering.engineering.report.machine_condition_monitoring")
modules = {
	"frappe": stand_in,
	"frappe.utils": stand_in_utils,
	"engineering": types.ModuleType("engineering"),
	"engineering.engineering": types.ModuleType("engineering.engineering"),
	"engineering.engineering.report": types.ModuleType("engineering.engineering.report"),
	"engineering.engineering.report.machine_condition_monitoring": report_package,
}
with patch.dict(sys.modules, modules):
	report = _load(
		"engineering.engineering.report.machine_condition_monitoring.machine_condition_monitoring",
		"engineering/engineering/report/machine_condition_monitoring/machine_condition_monitoring.py",
	)
	report_package.machine_condition_monitoring = report
	top = _load(
		"site_condition_monitoring_under_test",
		"engineering/engineering/report/site_condition_monitoring/site_condition_monitoring.py",
	)

TODAY = date(2026, 12, 11)


def row(section, severity, indicator="Test finding"):
	return {"section": section, "indicator": indicator, "value": "1", "severity": severity}


def summary(
	iot_critical=0,
	iot_high=0,
	iot_other=0,
	condition=0,
	medium=0,
	hours=0.0,
	breakdowns=0,
	has_iot=True,
	risk="High",
	iot_level="",
	handled=None,
):
	return {
		"critical": iot_critical,
		"high": iot_high + condition,
		"medium": medium + iot_other,
		"iot_critical": iot_critical,
		"iot_high": iot_high,
		"iot_other": iot_other,
		"condition_critical": 0,
		"condition": condition,
		"findings": [],
		"faults": [],
		"more_findings": 0,
		"breakdowns": breakdowns,
		"breakdown_hours": hours,
		"risk": risk,
		"has_iot": has_iot,
		"iot_level": iot_level,
		"handled": handled,
	}


def filters(**overrides):
	values = {"site": "Test Site", "from_date": "2026-11-11", "to_date": "2026-12-11", **overrides}
	return top.clean_filters(values, today=TODAY)


def asset(name):
	return {"name": name, "asset_name": f"Machine {name}", "asset_category": "ADT"}


def run(grades, settlements=None, **filter_values):
	return top.collect(
		[asset(name) for name in grades],
		settlements or {},
		filters(**filter_values),
		lambda name, *args: grades[name],
	)


def settlement(settled_on):
	return {
		"name": "MRS-00001",
		"settled_on": settled_on,
		"settled_by": "tester",
		"settled_by_name": "Test User",
		"note": "Fixed",
	}


class SummarizeTests(unittest.TestCase):
	def test_counts_by_severity_and_section(self):
		rows = [
			row(report.SECTION_CONDITION, "Critical", "Oil: Engine"),
			row(report.SECTION_SHIFT, "High", "Diesel vs benchmark"),
			row(report.SECTION_IOT, "High", "Brake pressure"),
			row(report.SECTION_IOT, "Critical", "Engine overheat"),
			row(report.SECTION_IOT, "Medium"),
			row(report.SECTION_SHIFT, "Watch"),
			row(report.SECTION_CONDITION, "Watch"),
			row(report.SECTION_SHIFT, "Data issue"),
			row(report.SECTION_CONDITION, "OK"),
		]
		data = {
			"faults": [{"fault_code": "1"}],
			"breakdowns": [
				{"downtime_type": "Breakdown", "breakdown_hours": 4.25},
				{"downtime_type": "Breakdown", "breakdown_hours": None},
				{"downtime_type": "Planned Maintenance", "breakdown_hours": 9},
			],
		}
		result = top.summarize(rows, data)
		# Shifts rows (Diesel vs benchmark, Watch, Data issue) don't count.
		self.assertEqual((result["critical"], result["high"], result["medium"]), (2, 1, 2))
		self.assertEqual((result["iot_critical"], result["iot_high"], result["iot_other"]), (1, 1, 1))
		self.assertNotIn("paper", result)
		self.assertEqual((result["condition_critical"], result["condition"]), (1, 1))
		self.assertEqual((result["breakdowns"], result["breakdown_hours"]), (2, 4.2))
		self.assertEqual(result["risk"], "Critical")
		self.assertTrue(result["has_iot"])
		self.assertEqual(result["iot_level"], "Critical")
		# Main findings follow the ranking order: high IoT, then condition.
		self.assertEqual(result["findings"], ["Engine overheat", "Brake pressure", "Oil: Engine"])
		self.assertEqual(result["more_findings"], 0)

	def test_machine_without_iot_data(self):
		result = top.summarize([row(report.SECTION_CONDITION, "High")], {})
		self.assertFalse(result["has_iot"])
		self.assertEqual(result["iot_level"], "")
		self.assertEqual((result["condition"], result["breakdowns"]), (1, 0))

	def test_shift_findings_alone_are_no_risk(self):
		rows = [row(report.SECTION_SHIFT, "High", "Diesel vs benchmark"), row(report.SECTION_SHIFT, "Watch")]
		result = top.summarize(rows, {})
		self.assertEqual((result["critical"], result["high"], result["medium"]), (0, 0, 0))
		self.assertEqual((result["findings"], result["risk"]), ([], "No data"))

	def test_dismissed_and_closed_faults_are_no_risk(self):
		dismissed = row(report.SECTION_IOT, "Critical", "Engine overheat")
		dismissed["dismissed"] = {"by": "Test User", "on": "2026-12-11 08:00:00", "note": "Sensor"}
		closed = row(report.SECTION_IOT, "High", "Brake pressure")
		closed.update(ticket_status="Closed", ticket_closed_at="2026-12-10 16:00:00", ticket_closed_by="")
		result = top.summarize([dismissed, closed, row(report.SECTION_CONDITION, "Watch")], {})
		self.assertEqual((result["critical"], result["high"], result["medium"]), (0, 0, 1))
		self.assertEqual((result["findings"], result["faults"], result["risk"]), ([], [], "Medium"))
		# The latest one settles the machine.
		handled = result["handled"]
		self.assertEqual(
			(handled["settled_on"], handled["settled_by_name"], handled["name"]),
			("2026-12-11 08:00:00", "Test User", ""),
		)
		self.assertIsNone(top.summarize([row(report.SECTION_IOT, "High")], {})["handled"])


class FaultTicketTests(unittest.TestCase):
	def fault_row(self, code, severity, name):
		return {
			**row(report.SECTION_IOT, severity, name),
			"fault_code": code,
			"detail": "ECU " + code,
			"fault_last": "2026-12-06 22:00:00",
		}

	def test_summary_keeps_high_and_critical_fault_codes(self):
		rows = [
			self.fault_row("1.1", "Critical", "Coolant low"),
			self.fault_row("2.2", "High", "Harsh braking"),
			self.fault_row("3.3", "Medium", "Detorque"),
			row(report.SECTION_CONDITION, "High", "Breakdowns"),
		]
		faults = top.summarize(rows, {})["faults"]
		self.assertEqual([f["fault_code"] for f in faults], ["1.1", "2.2"])
		self.assertEqual(set(faults[0]), set(top.FAULT_FIELDS))

	def test_tickets_attach_per_machine_and_reach_the_rows(self):
		grades = {
			"A1": {**summary(iot_critical=1), "faults": [self.fault_row("1.1", "Critical", "Coolant low")]},
			"A2": {**summary(iot_high=1), "faults": [self.fault_row("1.1", "High", "Coolant low")]},
		}
		result = run(grades)
		ticket = {
			"name": "TEST-MSR-1",
			"fault_code": "1.1",
			"artisan_fullname": "Test Artisan",
			"status": "Open",
			"end_time": None,
		}
		top.attach_machine_tickets(result["machines"], {"A1": [ticket]})
		rows = {r["asset"]: r for r in top.build_rows(result, filters())}
		self.assertEqual(rows["A1"]["faults"][0]["ticket"], "TEST-MSR-1")
		self.assertEqual(rows["A1"]["faults"][0]["ticket_assigned_to"], "Test Artisan")
		self.assertNotIn("ticket", rows["A2"]["faults"][0])


class RankingTests(unittest.TestCase):
	def test_high_iot_then_other_iot_then_condition(self):
		grades = {
			"OTHER-IOT": summary(iot_other=5),
			"CONDITION": summary(condition=4, hours=72, has_iot=False),
			"IOT-HIGH": summary(iot_high=1),
			"IOT-CRIT": summary(iot_critical=1),
			"MEDIUM": summary(medium=3, has_iot=False),
			"CLEAN": summary(has_iot=False),
		}
		result = run(grades)
		self.assertEqual(
			[m["asset"] for m in result["machines"]],
			["IOT-CRIT", "IOT-HIGH", "OTHER-IOT", "CONDITION", "MEDIUM", "CLEAN"],
		)
		self.assertEqual([m["rank"] for m in result["machines"]], [1, 2, 3, 4, 5, 6])
		totals = result["totals"]
		self.assertEqual((totals["checked"], totals["high"], totals["no_iot"]), (6, 6, 3))

	def test_only_high_and_critical_by_default(self):
		grades = {
			"CRIT": summary(iot_critical=1, risk="Critical", iot_level="Critical"),
			"HIGH": summary(condition=1, risk="High", has_iot=False),
			"MEDIUM": summary(iot_other=1, risk="Medium", iot_level="Medium"),
			"CLEAN": summary(risk="OK"),
			"NO-DATA": summary(risk="No data", has_iot=False),
		}
		self.assertEqual([m["asset"] for m in run(grades)["machines"]], ["CRIT", "HIGH"])
		every = run(grades, risk_level="All")
		self.assertEqual(
			[m["asset"] for m in every["machines"]], ["CRIT", "MEDIUM", "HIGH", "CLEAN", "NO-DATA"]
		)
		totals = every["totals"]
		self.assertEqual((totals["checked"], totals["critical"], totals["high"]), (5, 1, 1))

	def test_row_columns_and_iot_level(self):
		grades = {
			"A1": summary(
				iot_critical=1, condition=1, risk="Critical", iot_level="Critical", hours=6.5, breakdowns=2
			),
			"NO-IOT": summary(condition=1, has_iot=False),
			"QUIET": summary(condition=1),
		}
		for machine in grades.values():
			machine["findings"] = ["Engine overheat", "Open breakdown"]
		rows = top.build_rows(run(grades), filters())
		self.assertEqual(
			[column["fieldname"] for column in top.get_columns()],
			["asset", "category", "breakdowns", "breakdown_hours", "findings", "risk", "iot", "status"],
		)
		self.assertEqual(top.get_columns()[3]["precision"], 1)
		first = rows[0]
		self.assertEqual(
			(first["asset"], first["category"], first["breakdowns"], first["breakdown_hours"]),
			("A1", "ADT", 2, 6.5),
		)
		self.assertEqual((first["findings"], first["risk"]), ("Engine overheat · Open breakdown", "Critical"))
		self.assertEqual((first["iot"], first["iot_level"]), ("Critical", "Critical"))
		by_asset = {row["asset"]: row for row in rows}
		self.assertEqual((by_asset["NO-IOT"]["iot"], by_asset["NO-IOT"]["iot_level"]), ("No IoT data", ""))
		self.assertEqual((by_asset["QUIET"]["iot"], by_asset["QUIET"]["iot_level"]), ("No faults", ""))

	def test_ties_within_a_step_go_to_the_next_step(self):
		grades = {
			"A": summary(iot_high=2, iot_other=1),
			"B": summary(iot_high=2, condition=1),
			"C": summary(iot_high=2, iot_other=1, condition=1),
		}
		self.assertEqual([m["asset"] for m in run(grades)["machines"]], ["C", "A", "B"])

	def test_show_top_cuts_the_list_but_not_the_totals(self):
		grades = {f"M{i}": summary(condition=i) for i in range(1, 13)}
		result = run(grades, show_top="10")
		self.assertEqual([m["asset"] for m in result["machines"]][:2], ["M12", "M11"])
		self.assertEqual(len(result["machines"]), 10)
		self.assertEqual(result["totals"]["high"], 12)


class SettledTests(unittest.TestCase):
	def test_settled_machine_checks_only_after_the_settled_day(self):
		calls = []

		def grade(name, start, end, threshold, today):
			calls.append((name, start, end))
			return summary()

		result = top.collect(
			[asset("A1")], {"A1": settlement(datetime(2026, 12, 1, 9, 30))}, filters(), grade
		)
		self.assertEqual(calls, [("A1", date(2026, 12, 2), date(2026, 12, 11))])
		self.assertEqual(result["machines"], [])
		self.assertEqual(result["totals"]["settled"], 1)

	def test_settled_today_is_not_checked_again(self):
		def grade(*args):
			raise AssertionError("no dates left to check")

		result = top.collect([asset("A1")], {"A1": settlement("2026-12-11 07:00:00")}, filters(), grade)
		self.assertEqual((result["machines"], len(result["settled"])), ([], 1))

	def test_new_high_finding_puts_it_back_on_the_list(self):
		result = run({"A1": summary(condition=1)}, {"A1": settlement(datetime(2026, 12, 1, 9, 30))})
		self.assertEqual(result["machines"][0]["since"], date(2026, 12, 2))
		self.assertEqual(result["totals"]["settled"], 0)
		rows = top.build_rows(result, filters())
		self.assertEqual(rows[0]["status"], "New finding since 02 Dec")
		self.assertEqual(rows[0]["settlement"], "")

	def test_machine_with_all_faults_handled_is_settled(self):
		handled = {"name": "", "settled_on": "2026-12-10 16:00:00", "settled_by_name": "", "note": "Handled"}
		grades = {
			"A1": summary(medium=1, risk="Medium", handled=handled),
			"A2": summary(condition=1, handled=handled),
		}
		result = run(grades, show_settled=1)
		# A2 still has a High condition finding, so it stays on the list.
		self.assertEqual([m["asset"] for m in result["machines"]], ["A2"])
		rows = top.build_rows(result, filters(show_settled=1))
		self.assertEqual(
			(rows[1]["asset"], rows[1]["risk"], rows[1]["settlement"], rows[1]["status"]),
			("A1", "Settled", "", "Settled 10 Dec"),
		)

	def test_new_medium_finding_keeps_it_settled(self):
		result = run({"A1": summary(medium=3)}, {"A1": settlement(datetime(2026, 12, 1, 9, 30))})
		self.assertEqual((result["machines"], len(result["settled"])), ([], 1))

	def test_settled_rows_only_with_show_settled(self):
		grades = {"A1": summary(), "A2": summary(iot_high=1)}
		settlements = {"A1": settlement(datetime(2026, 12, 1, 9, 30))}
		hidden = run(grades, settlements)
		self.assertEqual([r["asset"] for r in top.build_rows(hidden, filters())], ["A2"])
		self.assertEqual(hidden["totals"]["settled"], 1)
		two = run(
			{"A1": summary(), "A3": summary()},
			{"A1": settlements["A1"], "A3": {**settlements["A1"], "name": "MRS-00002"}},
		)
		self.assertEqual(two["totals"]["settled"], 2)
		shown_filters = filters(show_settled=1)
		rows = top.build_rows(run(grades, settlements, show_settled=1), shown_filters)
		self.assertEqual([r["asset"] for r in rows], ["A2", "A1"])
		self.assertEqual(
			(rows[1]["iot"], rows[1]["risk"], rows[1]["settlement"], rows[1]["findings"]),
			("", "Settled", "MRS-00001", "Fixed"),
		)
		self.assertEqual(rows[1]["status"], "Settled 01 Dec by Test User")

	def test_old_settlement_uses_the_whole_period(self):
		self.assertEqual(
			top.settled_start(date(2026, 11, 11), date(2026, 12, 11), datetime(2026, 8, 1)),
			date(2026, 11, 11),
		)


class LinkTests(unittest.TestCase):
	def test_machine_link_keeps_the_period_and_iot_filter(self):
		url = top.machine_url("TEST ADT/01", filters(iot_faults="High and up"))
		parts = urlsplit(url)
		self.assertEqual(parts.path, "/app/query-report/Machine%20Condition%20Monitoring")
		self.assertEqual(
			parse_qs(parts.query),
			{
				"asset": ["TEST ADT/01"],
				"from_date": ["2026-11-11"],
				"to_date": ["2026-12-11"],
				"iot_faults": ["High and up"],
			},
		)


def capture_sql(call, rows_for=lambda query: [], tables=True):
	"""Run call() with a stand-in frappe.db; returns (result, [normalised queries])."""
	queries = []

	def sql(query, values=None, as_dict=False):
		queries.append(" ".join(query.split()))
		return rows_for(" ".join(query.split()))

	stand_in.db.sql = sql
	stand_in.db.table_exists = tables if callable(tables) else (lambda doctype: tables)
	stand_in.db.get_value = lambda *args, **kwargs: {}
	return call(), queries


def where_clauses(query):
	return re.findall(r"WHERE (.*?)(?= ORDER BY| GROUP BY| LIMIT| UNION|$)", query)


def joins(query):
	return re.findall(r"FROM (.*?) WHERE", query)


def column_names(query):
	names = []
	for select in re.findall(r"SELECT (.*?) FROM", query):
		for column in select.split(", "):
			names.append(column.split(" AS ")[-1].split(".")[-1].strip())
	return names


VALUES = {
	"asset": "X",
	"assets": ("X",),
	"start": date(2026, 11, 11),
	"end": date(2026, 12, 11),
	"start_dt": datetime(2026, 11, 11),
	"end_dt": datetime(2026, 12, 11, 23, 59, 59),
}
# Machine Condition Monitoring fetch -> Site Condition Monitoring batched fetch.
PAIRS = {
	"_fetch_bell_hours": "_fetch_bell_hours",
	"_fetch_pre_use": "_fetch_pre_use",
	"_fetch_diesel": "_fetch_diesel",
	"_fetch_burn_rate": "_fetch_burn_rates",
	"_fetch_productive_slots": "_fetch_productive_slots",
	"_fetch_lost_hours": "_fetch_lost_hours",
	"_fetch_bell_counters": "_fetch_bell_counters",
	"_fetch_faults": "_fetch_faults",
	"_fetch_breakdowns": "_fetch_breakdowns",
	"_fetch_last_service": "_fetch_last_service",
	"_fetch_oil_samples": "_fetch_oil_samples",
	"_fetch_deviations": "_fetch_deviations",
}


class BatchedQueryTests(unittest.TestCase):
	"""The batched queries must stay Machine Condition Monitoring's, with IN instead of = for the asset."""

	def test_every_machine_condition_monitoring_fetch_has_a_batched_copy(self):
		fetches = {name for name in vars(report) if name.startswith("_fetch_")}
		self.assertEqual(fetches, set(PAIRS))
		data, _ = capture_sql(
			lambda: report.fetch_machine_data(
				{"asset": "X", "from_date": VALUES["start"], "to_date": VALUES["end"]}
			)
		)
		site, _ = capture_sql(
			lambda: top.fetch_site_data(
				[{"name": "X", "item_name": "M"}], filters(from_date="2026-11-11", to_date="2026-12-11")
			)
		)
		self.assertEqual(set(site["X"]), set(data))

	def test_same_tables_conditions_and_columns(self):
		for theirs, ours in PAIRS.items():
			with self.subTest(fetch=theirs):
				if theirs == "_fetch_burn_rate":
					_, (expected,) = capture_sql(lambda: report._fetch_burn_rate("M", VALUES))
					expected = expected.replace("LOWER(TRIM(model)) = LOWER(TRIM(%(model)s)) AND ", "")
				else:
					_, (expected,) = capture_sql(lambda name=theirs: getattr(report, name)(VALUES))
				_, (actual,) = capture_sql(lambda name=ours: getattr(top, name)(VALUES))
				self.assertEqual(
					where_clauses(actual),
					[clause.replace("= %(asset)s", "IN %(assets)s") for clause in where_clauses(expected)],
				)
				self.assertEqual(joins(actual), joins(expected))
				self.assertLessEqual(set(column_names(expected)), set(column_names(actual)))


class SiteDataTests(unittest.TestCase):
	def rows_for(self, query):
		if "`tabTruck Loads`" in query:
			return [
				{
					"shift_date": "2026-12-01",
					"shift": "Day",
					"slot": 3,
					"truck": "A1",
					"shovel": "E1",
					"dozer": None,
				},
				{
					"shift_date": "2026-12-01",
					"shift": "Day",
					"slot": 4,
					"truck": "Z9",
					"shovel": "E1",
					"dozer": None,
				},
				{
					"shift_date": "2026-12-01",
					"shift": "Day",
					"slot": 4,
					"truck": None,
					"shovel": None,
					"dozer": "D1",
				},
			]
		if "`tabOEM Diesel Burn Rate`" in query:
			return [
				{"model": " B45E ", "burn_rate_lph": 30, "effective_from": date(2026, 6, 1)},
				{"model": "b45e", "burn_rate_lph": 25, "effective_from": date(2025, 1, 1)},
				{"model": "B45E", "burn_rate_lph": 20, "effective_from": None},
			]
		if "downtime_type = 'Planned Maintenance'" in query:
			return [
				{"asset_name": "A1", "name": "PBM-2", "breakdown_start_datetime": datetime(2026, 10, 1)},
				{"asset_name": "A1", "name": "PBM-1", "breakdown_start_datetime": datetime(2026, 11, 1)},
			]
		if "`tabBell Equipment Fault Codes`" in query:
			return [{"asset": "A1", "fault_code": "1"}, {"asset": "E1", "fault_code": "2"}]
		return []

	def test_rows_go_to_each_machine(self):
		assets = [
			{"name": "A1", "item_name": "B45E"},
			{"name": "E1", "item_name": "Excavator"},
			{"name": "D1", "item_name": ""},
		]
		site, queries = capture_sql(lambda: top.fetch_site_data(assets, filters()), self.rows_for)
		self.assertEqual(len(queries), 12)
		self.assertTrue(all("%(assets)s" in query for query in queries if "Burn Rate" not in query))
		key = (date(2026, 12, 1), "Day")
		self.assertEqual(site["A1"]["productive_slots"], {key: {3}})
		self.assertEqual(site["E1"]["productive_slots"], {key: {3, 4}})
		self.assertEqual(site["D1"]["productive_slots"], {key: {4}})
		self.assertEqual((site["A1"]["burn_rate"], site["E1"]["burn_rate"]), (30, None))
		self.assertEqual(site["A1"]["last_service"]["name"], "PBM-1")
		self.assertIsNone(site["E1"]["last_service"])
		self.assertEqual([f["fault_code"] for f in site["E1"]["faults"]], ["2"])
		self.assertEqual((site["D1"]["pre_use"], site["D1"]["bell_counters"]), ([], None))

	def test_missing_is_production_tables_stay_none(self):
		site, _ = capture_sql(
			lambda: top.fetch_site_data([{"name": "A1"}], filters()),
			tables=lambda doctype: doctype.startswith("Bell"),
		)
		for key in ("pre_use", "diesel", "productive_slots", "lost_hours", "burn_rate"):
			self.assertIsNone(site["A1"][key], key)

	def test_settled_machines_checked_again_use_the_machine_condition_monitoring_fetch(self):
		site = {"A1": {"asset": "A1", "breakdowns": [{"downtime_type": "Breakdown", "breakdown_hours": 2}]}}
		grade = top.grader(site, filters())
		calls = []
		with (
			patch.object(
				report, "fetch_machine_data", side_effect=lambda f: calls.append(f) or {"asset": "A1"}
			),
			patch.object(report, "build_rows", return_value=[]),
		):
			self.assertEqual(grade("A1", date(2026, 11, 11), date(2026, 12, 11), 2, TODAY)["breakdowns"], 1)
			self.assertEqual(calls, [])
			grade("A1", date(2026, 12, 2), date(2026, 12, 11), 2, TODAY)
			self.assertEqual(calls[0]["from_date"], date(2026, 12, 2))

	def test_settling_a_machine_holds_for_its_oil_results_until_a_new_one(self):
		def ranked(received):
			sample = {"name": 7, "component": "ENGINE", "sampledate": "2026-11-20", "status": 4}
			data = {"asset": "A1", "oil_samples": [{**sample, "actiontext": "Drain.", "creation": received}]}
			settlements = {"A1": settlement("2026-12-02 09:00:00")}
			with patch.object(report, "fetch_machine_data", return_value=data):
				grade = top.grader({"A1": data}, filters(), {"settlements": settlements})
				return top.collect([asset("A1")], settlements, filters(), grade)

		held = ranked("2026-11-27 08:00:00")
		self.assertEqual((held["machines"], len(held["settled"])), ([], 1))
		back = ranked("2026-12-03 08:00:00")["machines"]
		self.assertEqual([fault["fault_code"] for fault in back[0]["faults"]], ["OIL ENGINE"])
		self.assertIn("Drain.", back[0]["faults"][0]["ticket_text"])


class AccessTests(unittest.TestCase):
	def test_every_engineering_role_can_open_it(self):
		import json

		settings = json.loads(
			(
				ROOT
				/ "engineering/engineering/report/site_condition_monitoring/site_condition_monitoring.json"
			).read_text()
		)
		self.assertEqual(
			{row["role"] for row in settings["roles"]},
			{
				"System Manager",
				"Engineering Manager",
				"Engineering Area Manager",
				"Engineering Plant Manager",
				"Engineering Supervisor",
				"Engineering Foreman",
				"Engineering User",
				"Fleet Manager",
			},
		)
		# Frappe also needs Report permission on the report's doctype: our own, so every role
		# that can open the report has it (Fleet Manager has none on Plant Breakdown or Maintenance).
		self.assertEqual(settings["ref_doctype"], "Machine Risk Settlement")
		doctype = json.loads(
			(
				ROOT / "engineering/engineering/doctype/machine_risk_settlement/machine_risk_settlement.json"
			).read_text()
		)
		can_report = {row["role"] for row in doctype["permissions"] if row.get("read") and row.get("report")}
		self.assertLessEqual({row["role"] for row in settings["roles"]}, can_report)
		can_settle = {row["role"] for row in doctype["permissions"] if row.get("create")}
		self.assertEqual(can_settle, {"System Manager", "Engineering Manager", "Fleet Manager"})


class PutBackTests(unittest.TestCase):
	def test_reopens_every_open_settlement_for_the_machine(self):
		saved = []

		class Settlement:
			def __init__(self, name):
				self.name, self.asset, self.reopened = name, "TEST-ADT-01", 0

			def check_permission(self, ptype):
				pass

			def save(self):
				saved.append(self.name)

		stand_in.get_doc = lambda doctype, name: Settlement(name)
		stand_in.get_all = lambda doctype, filters=None, pluck=None, **kwargs: (
			# Only machine settlements: a dismissed fault code stays dismissed.
			["MRS-00002", "MRS-00001"]
			if doctype == top.SETTLEMENT
			and filters["reopened"] == 0
			and filters["fault_code"] == ["is", "not set"]
			else []
		)
		with patch.object(report, "check_access") as check:
			self.assertEqual(top.put_back_machine("MRS-00002"), "MRS-00002")
		check.assert_called_once_with("Asset", "TEST-ADT-01")
		self.assertEqual(saved, ["MRS-00002", "MRS-00001"])


class FilterDefaultTests(unittest.TestCase):
	def test_default_site_only_for_users_who_may_see_it(self):
		for allowed, expected in ((True, "Test Site"), (False, None)):
			permissions = types.SimpleNamespace(has_user_permission=lambda doc, allowed=allowed: allowed)
			with (
				self.subTest(allowed=allowed),
				patch.object(stand_in, "permissions", permissions, create=True),
				patch.object(stand_in, "get_doc", lambda doctype, name: name, create=True),
				patch.object(stand_in.db, "get_single_value", lambda *args: "Test Site", create=True),
			):
				self.assertEqual(top.get_default_site(), expected)

	def test_top_machine_is_the_first_ranked_one_within_the_filters(self):
		ranked = {"machines": [{"asset": "TEST-DOZ-01"}, {"asset": "TEST-ADT-01"}, {"asset": "TEST-ADT-02"}]}
		permitted = types.SimpleNamespace(is_permitted=lambda: True)

		def get_all(doctype, filters, pluck):
			if filters.get("asset_category") == "ADT":
				return ["TEST-ADT-02", "TEST-ADT-01"]
			return [] if filters.get("item_code") else ["TEST-ADT-01", "TEST-ADT-02", "TEST-DOZ-01"]

		with (
			patch.object(stand_in, "get_doc", lambda *args: permitted, create=True),
			patch.object(stand_in, "get_all", get_all, create=True),
			patch.object(report, "check_access") as check,
			patch.object(top, "rank_site", return_value=ranked),
		):
			self.assertEqual(top.get_top_machine("Test Site"), "TEST-DOZ-01")
			self.assertEqual(top.get_top_machine("Test Site", asset_category="ADT"), "TEST-ADT-01")
			self.assertIsNone(top.get_top_machine("Test Site", item_code="Test Truck"))
		check.assert_called_with("Location", "Test Site")

	def test_top_machine_needs_the_machine_condition_monitoring_role(self):
		refused = types.SimpleNamespace(is_permitted=lambda: None)
		with (
			patch.object(stand_in, "get_doc", lambda *args: refused, create=True),
			patch.object(stand_in, "PermissionError", PermissionError, create=True),
			self.assertRaises(FrappeError),
		):
			top.get_top_machine("Test Site")


class FilterTests(unittest.TestCase):
	def test_defaults(self):
		result = top.clean_filters({"site": " Test Site "}, today=TODAY)
		self.assertEqual(result["site"], "Test Site")
		self.assertEqual((result["from_date"], result["to_date"]), (date(2026, 11, 11), TODAY))
		self.assertEqual((result["iot_faults"], result["iot_threshold"]), ("Medium and up", 2))
		self.assertEqual((result["show_top"], result["show_settled"]), (None, False))
		self.assertEqual((result["risk_level"], result["min_risk"]), ("High and up", 3))

	def test_rejects_bad_filters(self):
		for values in (
			{"site": ""},
			{"site": "S", "from_date": "2026-12-11", "to_date": "2026-12-01"},
			{"site": "S", "from_date": "2025-01-01", "to_date": "2026-12-11"},
			{"site": "S", "iot_faults": "Some"},
			{"site": "S", "show_top": "7"},
			{"site": "S", "risk_level": "Some"},
		):
			with self.subTest(values=values), self.assertRaises(FrappeError):
				top.clean_filters(values, today=TODAY)


if __name__ == "__main__":
	unittest.main()
