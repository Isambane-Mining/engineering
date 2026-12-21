"""Bench-free tests for the fault messages and the ticket closer (controllers/fault_tickets.py).

Run from the app root: python -m unittest tests.test_fault_tickets
A stand-in frappe module replaces the real one; all machines and people are made up.
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.whitelist = lambda **kwargs: lambda fn: fn
stand_in_utils = types.ModuleType("frappe.utils")
for name in ("nowdate", "get_datetime", "get_fullname", "get_url", "now_datetime"):
	setattr(stand_in_utils, name, None)
stand_in.utils = stand_in_utils
email = types.ModuleType("frappe.core.doctype.communication.email")
email.make = None

ROOT = Path(__file__).resolve().parents[1]


def _load(name, relative):
	spec = importlib.util.spec_from_file_location(name, ROOT / relative)
	module = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


with patch.dict(sys.modules, {"frappe": stand_in, "frappe.utils": stand_in_utils}):
	report = _load(
		"machine_report_for_alerts", "engineering/engineering/report/machine_report/machine_report.py"
	)
	history = _load("asset_site_history_for_alerts", "engineering/controllers/asset_site_history.py")
	modules = {
		"frappe": stand_in,
		"frappe.utils": stand_in_utils,
		"frappe.core.doctype.communication.email": email,
		"engineering.controllers.asset_site_history": history,
		"engineering.engineering.report.machine_report": types.SimpleNamespace(machine_report=report),
		"engineering.engineering.report.top_risk_machines": types.SimpleNamespace(top_risk_machines=None),
	}
	with patch.dict(sys.modules, modules):
		alerts = _load("fault_tickets_under_test", "engineering/controllers/fault_tickets.py")


class Row(dict):
	__getattr__ = dict.get


def fault(code, severity, ticket=None, status=None, **extra):
	row = {"fault_code": code, "indicator": f"Fault {code}", "severity": severity, **extra}
	if ticket:
		row.update(ticket=ticket, ticket_status=status, ticket_url=f"/app/mechanical-service-report/{ticket}")
	return row


class RecipientTests(unittest.TestCase):
	def test_only_the_sites_rows_with_an_email_for_that_message(self):
		rows = [
			Row(location="Site A", email="a@example.com", shift_summary=1, critical_alerts=0),
			Row(
				location="Site A",
				email="",
				whatsapp_number="+27 82 000 0000",
				shift_summary=1,
				critical_alerts=1,
			),
			Row(location="Site A", email="c@example.com", shift_summary=0, critical_alerts=1),
			Row(location="Site B", email="d@example.com", shift_summary=1, critical_alerts=1),
		]
		self.assertEqual(alerts.pick_emails(rows, "Site A", "shift_summary"), ["a@example.com"])
		self.assertEqual(alerts.pick_emails(rows, "Site A", "critical_alerts"), ["c@example.com"])

	def test_shift_start_hours(self):
		self.assertEqual(alerts.shift_start_hours("2x12Hour"), [6, 18])
		self.assertEqual(alerts.shift_start_hours("3x8Hour"), [6, 14, 22])
		self.assertEqual(alerts.shift_start_hours(None), [6, 14, 22])


MACHINES = [
	{
		"asset": "TEST-ADT-01",
		"label": "TEST-ADT-01",
		"faults": [
			fault(
				"1.1",
				"High",
				"TEST-MSR-1",
				"Open",
				ticket_opened_by="Test Foreman",
				ticket_opened_at="2026-12-07 06:20:00",
			),
			fault("1.2", "Critical", "TEST-MSR-2", "Closed"),
			fault("1.3", "Medium"),
		],
	},
	{
		"asset": "TEST-DOZ-02",
		"label": "Test <Dozer>",
		"faults": [
			fault("2.1", "Critical", seen_by=[{"by": "Test Supervisor", "at": "2026-12-07 07:45:00"}])
		],
	},
]


class FaultListTests(unittest.TestCase):
	def test_unattended_critical_first_closed_and_medium_left_out(self):
		items = alerts.unattended_faults(MACHINES)
		self.assertEqual(
			[(m["asset"], f["fault_code"]) for m, f in items],
			[("TEST-DOZ-02", "2.1"), ("TEST-ADT-01", "1.1")],
		)

	def test_email_rows_are_escaped_and_link_back(self):
		items = alerts.unattended_faults(MACHINES)
		links = {
			"TEST-ADT-01": "https://site.test/app/query-report/Machine%20Report?asset=TEST-ADT-01",
			"TEST-DOZ-02": "https://site.test/x",
		}
		html = alerts.fault_list_html("Unattended at <Site A>", items, "https://site.test", links)
		self.assertIn("Unattended at &lt;Site A&gt;", html)
		self.assertIn("Test &lt;Dozer&gt;", html)
		# A label that is only the machine code isn't repeated.
		self.assertNotIn("TEST-ADT-01</a><br>", html)
		self.assertIn('href="https://site.test/app/mechanical-service-report/TEST-MSR-1"', html)
		self.assertIn("open since 07 Dec 06:20 (Test Foreman)", html)
		self.assertIn("Test Supervisor 07 Dec 07:45", html)
		self.assertIn("Not seen yet", html)
		self.assertNotIn("TEST-MSR-2", html)

	def test_shift_summary_has_the_report_cards_its_faults_and_a_link(self):
		items = alerts.unattended_faults(MACHINES)
		links = {"TEST-ADT-01": "https://site.test/a", "TEST-DOZ-02": "https://site.test/d"}
		summary = [{"label": "Machines", "value": 12}, {"label": "Critical", "value": 1}]
		html = alerts.shift_summary_html(
			"Site <A>", summary, items[:1], 14, "https://site.test", links, "https://site.test/trm"
		)
		self.assertIn("Top Risk Machines at Site &lt;A&gt;", html)
		self.assertIn("<td>Machines<br><b>12</b></td><td>Critical<br><b>1</b></td>", html)
		self.assertIn("Top 1 of 14 unattended High and Critical faults", html)
		self.assertIn('<a href="https://site.test/trm">Open Top Risk Machines for Site &lt;A&gt;</a>', html)
		none = alerts.shift_summary_html(
			"Site A", summary, [], 0, "https://site.test", {}, "https://site.test/trm"
		)
		self.assertIn("No unattended High or Critical faults.", none)
		self.assertIn("https://site.test/trm", none)


class TicketCloserTests(unittest.TestCase):
	def ticket(self, status, changed=True, description="[1.1] Fault 1.1\nPriority: High"):
		doc = MagicMock(status=status, description_of_breakdown=description)
		doc.has_value_changed.return_value = changed
		return doc

	def test_comment_only_when_a_fault_ticket_closes(self):
		closing = self.ticket("Closed")
		alerts.record_ticket_closer(closing)
		closing.add_comment.assert_called_once_with("Info", "Fault ticket closed")
		for doc in (
			self.ticket("Closed", changed=False),
			self.ticket("Open"),
			self.ticket("Closed", description="R/H strut"),
		):
			alerts.record_ticket_closer(doc)
			doc.add_comment.assert_not_called()


if __name__ == "__main__":
	unittest.main()
