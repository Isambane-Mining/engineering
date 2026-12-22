"""Bench-free tests for the Risk Alert Recipients checks (doctype/risk_alert_recipients).

Run from the app root: python -m unittest tests.test_risk_alert_recipients
A stand-in frappe module replaces the real one; the people are made up.
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch


class Thrown(Exception):
	pass


def throw(message, *args, **kwargs):
	raise Thrown(message)


def check_email(email):
	return email if email.count("@") == 1 and "." in email.split("@")[1] else ""


stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.whitelist = lambda **kwargs: lambda fn: fn
stand_in.throw = throw
stand_in.bold = lambda text: text
stand_in_utils = types.ModuleType("frappe.utils")
stand_in_utils.validate_email_address = check_email
stand_in_utils.validate_phone_number_with_country_code = MagicMock()
document = types.ModuleType("frappe.model.document")
document.Document = object
permissions = types.ModuleType("frappe.permissions")
permissions.AUTOMATIC_ROLES = ()

ROOT = Path(__file__).resolve().parents[1]
modules = {
	"frappe": stand_in,
	"frappe.utils": stand_in_utils,
	"frappe.model.document": document,
	"frappe.permissions": permissions,
}
with patch.dict(sys.modules, modules):
	spec = importlib.util.spec_from_file_location(
		"risk_alert_recipients_under_test",
		ROOT / "engineering/engineering/doctype/risk_alert_recipients/risk_alert_recipients.py",
	)
	page = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(page)


class Row(dict):
	__getattr__ = dict.get

	def set(self, key, value):
		self[key] = value


def validate(**row):
	doc = types.SimpleNamespace(recipients=[Row(idx=1, site="Site A", **row)])
	page.RiskAlertRecipients.validate(doc)
	return doc.recipients[0]


class RecipientCheckTests(unittest.TestCase):
	def test_enter_manually_is_never_kept_and_values_are_trimmed(self):
		row = validate(role="Enter manually", full_name=" Test Person ", email=" test@example.com ")
		self.assertEqual((row.role, row.full_name, row.email), ("", "Test Person", "test@example.com"))

	def test_a_row_needs_an_email_or_a_whatsapp_number(self):
		with self.assertRaises(Thrown):
			validate(full_name="Test Person", email="Enter manually")
		self.assertEqual(validate(whatsapp_number="+27 82 000 0000").email, "")

	def test_one_valid_email_per_row(self):
		for email in ("test@", "test.example.com", "a@example.com, b@example.com"):
			with self.subTest(email=email), self.assertRaises(Thrown):
				validate(email=email)

	def test_the_whatsapp_number_is_checked_with_its_country_code(self):
		check = stand_in_utils.validate_phone_number_with_country_code
		check.reset_mock()
		validate(whatsapp_number=" +27 82 000 0000 ")
		self.assertEqual(check.call_args.args[0], "+27 82 000 0000")


if __name__ == "__main__":
	unittest.main()
