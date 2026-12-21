"""MSR rules, without a bench: a stand-in frappe module replaces the real one."""

import importlib
import sys
import types
import unittest
from unittest.mock import MagicMock, patch

document = types.ModuleType("frappe.model.document")
document.Document = object
utils = types.ModuleType("frappe.utils")
utils.now_datetime = utils.cstr = None
modules = {
	"frappe": MagicMock(),
	"frappe.model": types.ModuleType("frappe.model"),
	"frappe.model.document": document,
	"frappe.utils": utils,
}
with patch.dict(sys.modules, modules):
	msr = importlib.import_module(
		"engineering.engineering.doctype.mechanical_service_report.mechanical_service_report"
	)


class BreakdownReasonTest(unittest.TestCase):
	def describe(self, reason, description=""):
		field = types.SimpleNamespace(options="\nOil Leak\nBrakes\nOther")
		doc = types.SimpleNamespace(
			breakdown_reason=reason,
			description_of_breakdown=description,
			meta=types.SimpleNamespace(get_field=lambda fieldname: field),
		)
		msr.MechanicalServiceReport.set_breakdown_description(doc)
		return doc.description_of_breakdown

	def test_a_listed_reason_is_the_description_unless_it_has_its_own(self):
		self.assertEqual(self.describe("Oil Leak"), "Oil Leak")
		# Picking another reason replaces the last one.
		self.assertEqual(self.describe("Brakes", "Oil Leak"), "Brakes")
		# A fault's text or a typed description stays; so does anything under Other or no reason.
		fault_text = "[18036.31] Park Brake Burnout"
		self.assertEqual(self.describe("Brakes", fault_text), fault_text)
		self.assertEqual(self.describe("Other", "Typed by hand"), "Typed by hand")
		self.assertEqual(self.describe("", "Typed by hand"), "Typed by hand")


if __name__ == "__main__":
	unittest.main()
