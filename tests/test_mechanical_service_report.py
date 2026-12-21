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
	def describe(self, reason, description="Typed by hand"):
		doc = types.SimpleNamespace(breakdown_reason=reason, description_of_breakdown=description)
		msr.MechanicalServiceReport.set_breakdown_description(doc)
		return doc.description_of_breakdown

	def test_a_listed_reason_is_the_description(self):
		self.assertEqual(self.describe("Oil Leak"), "Oil Leak")
		# Other, or no reason (older MSRs), keeps what was typed.
		self.assertEqual(self.describe("Other"), "Typed by hand")
		self.assertEqual(self.describe(""), "Typed by hand")


if __name__ == "__main__":
	unittest.main()
