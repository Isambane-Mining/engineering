"""Bench-free tests for the Top Risk Machines report rules.

Run from the app root: python -m unittest tests.test_top_risk_machines
A stand-in frappe module replaces the real one; all machines and rows are made up.
"""

import importlib.util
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
stand_in_utils.get_fullname = lambda user: user
stand_in.utils = stand_in_utils

ROOT = Path(__file__).resolve().parents[1]


def _load(name, relative):
	spec = importlib.util.spec_from_file_location(name, ROOT / relative)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


report_package = types.ModuleType("engineering.engineering.report.machine_report")
modules = {
	"frappe": stand_in,
	"frappe.utils": stand_in_utils,
	"engineering": types.ModuleType("engineering"),
	"engineering.engineering": types.ModuleType("engineering.engineering"),
	"engineering.engineering.report": types.ModuleType("engineering.engineering.report"),
	"engineering.engineering.report.machine_report": report_package,
}
with patch.dict(sys.modules, modules):
	report = _load(
		"engineering.engineering.report.machine_report.machine_report",
		"engineering/engineering/report/machine_report/machine_report.py",
	)
	report_package.machine_report = report
	top = _load(
		"top_risk_machines_under_test",
		"engineering/engineering/report/top_risk_machines/top_risk_machines.py",
	)

TODAY = date(2026, 12, 11)


def row(section, severity, indicator="Test finding"):
	return {"section": section, "indicator": indicator, "value": "1", "severity": severity}


def summary(
	iot_critical=0,
	iot_high=0,
	paper=0,
	paper_medium=0,
	iot_other=0,
	condition=0,
	medium=0,
	hours=0.0,
	breakdowns=0,
	has_iot=True,
):
	return {
		"critical": iot_critical,
		"high": iot_high + paper + condition,
		"medium": medium + paper_medium + iot_other,
		"iot_critical": iot_critical,
		"iot_high": iot_high,
		"iot_other": iot_other,
		"paper": paper,
		"paper_medium": paper_medium,
		"condition_critical": 0,
		"condition": condition,
		"findings": [],
		"more_findings": 0,
		"breakdowns": breakdowns,
		"breakdown_hours": hours,
		"risk": "High",
		"has_iot": has_iot,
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
		self.assertEqual((result["critical"], result["high"], result["medium"]), (2, 2, 3))
		self.assertEqual((result["iot_critical"], result["iot_high"], result["iot_other"]), (1, 1, 1))
		self.assertEqual((result["paper"], result["paper_medium"]), (1, 1))
		self.assertEqual((result["condition_critical"], result["condition"]), (1, 1))
		self.assertEqual((result["breakdowns"], result["breakdown_hours"]), (2, 4.2))
		self.assertEqual(result["risk"], "Critical")
		self.assertTrue(result["has_iot"])
		# Main findings follow the ranking order: high IoT, then paper, then condition.
		self.assertEqual(result["findings"], ["Engine overheat", "Brake pressure", "Diesel vs benchmark"])
		self.assertEqual(result["more_findings"], 1)

	def test_machine_without_iot_data(self):
		result = top.summarize([row(report.SECTION_SHIFT, "High")], {})
		self.assertFalse(result["has_iot"])
		self.assertEqual((result["paper"], result["breakdowns"]), (1, 0))


class RankingTests(unittest.TestCase):
	def test_high_iot_then_paper_then_other_iot(self):
		grades = {
			"OTHER-IOT": summary(iot_other=5),
			"PAPER-MEDIUM": summary(paper_medium=1, has_iot=False),
			"PAPER-HIGH": summary(paper=1, condition=4, hours=72, has_iot=False),
			"IOT-HIGH": summary(iot_high=1),
			"IOT-CRIT": summary(iot_critical=1),
			"CONDITION": summary(condition=3, has_iot=False),
			"CLEAN": summary(has_iot=False),
		}
		result = run(grades)
		self.assertEqual(
			[m["asset"] for m in result["machines"]],
			["IOT-CRIT", "IOT-HIGH", "PAPER-HIGH", "PAPER-MEDIUM", "OTHER-IOT", "CONDITION", "CLEAN"],
		)
		self.assertEqual([m["rank"] for m in result["machines"]], [1, 2, 3, 4, 5, 6, 7])
		totals = result["totals"]
		self.assertEqual((totals["checked"], totals["at_risk"], totals["no_iot"]), (7, 6, 4))
		self.assertEqual((totals["iot"], totals["paper"]), (2, 1))

	def test_machines_without_iot_or_findings_stay_listed(self):
		result = run({"NO-IOT": summary(has_iot=False)})
		self.assertEqual([m["asset"] for m in result["machines"]], ["NO-IOT"])
		rows = top.build_rows(result, filters())
		self.assertEqual((rows[0]["high_iot"], rows[0]["other_iot"]), ("No IoT data", "—"))

	def test_ties_within_a_step_go_to_the_next_step(self):
		grades = {
			"A": summary(iot_high=2, iot_other=3),
			"B": summary(iot_high=2, paper=1),
			"C": summary(iot_high=2, paper=1, iot_other=1),
		}
		self.assertEqual([m["asset"] for m in run(grades)["machines"]], ["C", "B", "A"])

	def test_show_top_cuts_the_list_but_not_the_totals(self):
		grades = {f"M{i}": summary(paper=i) for i in range(1, 13)}
		result = run(grades, show_top="10")
		self.assertEqual([m["asset"] for m in result["machines"]][:2], ["M12", "M11"])
		self.assertEqual(len(result["machines"]), 10)
		self.assertEqual(result["totals"]["at_risk"], 12)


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
		result = run({"A1": summary(paper=1)}, {"A1": settlement(datetime(2026, 12, 1, 9, 30))})
		self.assertEqual(result["machines"][0]["since"], date(2026, 12, 2))
		self.assertEqual(result["totals"]["settled"], 0)
		rows = top.build_rows(result, filters())
		self.assertEqual(rows[0]["status"], "New finding since 02 Dec")
		self.assertEqual(rows[0]["settlement"], "")

	def test_new_medium_finding_keeps_it_settled(self):
		result = run({"A1": summary(paper_medium=3)}, {"A1": settlement(datetime(2026, 12, 1, 9, 30))})
		self.assertEqual((result["machines"], len(result["settled"])), ([], 1))

	def test_settled_rows_only_with_show_settled(self):
		grades = {"A1": summary(), "A2": summary(iot_high=1)}
		settlements = {"A1": settlement(datetime(2026, 12, 1, 9, 30))}
		hidden = run(grades, settlements)
		self.assertEqual([r["asset"] for r in top.build_rows(hidden, filters())], ["A2"])
		self.assertIn("1 settled machines are hidden", top.build_message(hidden, filters()))
		shown_filters = filters(show_settled=1)
		rows = top.build_rows(run(grades, settlements, show_settled=1), shown_filters)
		self.assertEqual([r["asset"] for r in rows], ["A2", "A1"])
		self.assertEqual(
			(rows[1]["rank"], rows[1]["risk"], rows[1]["settlement"], rows[1]["findings"]),
			("", "Settled", "MRS-00001", "Fixed"),
		)
		self.assertEqual(rows[1]["status"], "Settled 01 Dec by Test User")

	def test_old_settlement_uses_the_whole_period(self):
		self.assertEqual(
			top.settled_start(date(2026, 11, 11), date(2026, 12, 11), datetime(2026, 8, 1)),
			date(2026, 11, 11),
		)


class LinkTests(unittest.TestCase):
	def test_machine_report_link_keeps_the_period_and_iot_filter(self):
		url = top.machine_report_url("TEST ADT/01", filters(iot_faults="High and up"))
		parts = urlsplit(url)
		self.assertEqual(parts.path, "/app/query-report/Machine%20Report")
		self.assertEqual(
			parse_qs(parts.query),
			{
				"asset": ["TEST ADT/01"],
				"from_date": ["2026-11-11"],
				"to_date": ["2026-12-11"],
				"iot_faults": ["High and up"],
			},
		)


class FilterTests(unittest.TestCase):
	def test_defaults(self):
		result = top.clean_filters({"site": " Test Site "}, today=TODAY)
		self.assertEqual(result["site"], "Test Site")
		self.assertEqual((result["from_date"], result["to_date"]), (date(2026, 11, 11), TODAY))
		self.assertEqual((result["iot_faults"], result["iot_threshold"]), ("Medium and up", 2))
		self.assertEqual((result["show_top"], result["show_settled"]), (None, False))

	def test_rejects_bad_filters(self):
		for values in (
			{"site": ""},
			{"site": "S", "from_date": "2026-12-11", "to_date": "2026-12-01"},
			{"site": "S", "from_date": "2025-01-01", "to_date": "2026-12-11"},
			{"site": "S", "iot_faults": "Some"},
			{"site": "S", "show_top": "7"},
		):
			with self.subTest(values=values), self.assertRaises(FrappeError):
				top.clean_filters(values, today=TODAY)


if __name__ == "__main__":
	unittest.main()
