"""Patches that switch Engineering reports between prepared and live.

Run with: python -m unittest tests.test_make_actual_au_engine_prepared
"""

import importlib
import sys
import types
import unittest


class FakeDB:
	def __init__(self, reports):
		self.reports = reports
		self.set_calls = []

	def exists(self, doctype, name):
		return doctype == "Report" and name in self.reports

	def set_value(self, doctype, name, field, value):
		self.set_calls.append((doctype, name, field, value))


def run_patch(reports, patch="make_actual_au_engine_prepared"):
	frappe = types.ModuleType("frappe")
	frappe.db = FakeDB(reports)
	saved = sys.modules.get("frappe")
	sys.modules["frappe"] = frappe
	try:
		module = importlib.import_module(f"engineering.patches.{patch}")
		importlib.reload(module)
		module.execute()
	finally:
		if saved is None:
			sys.modules.pop("frappe", None)
		else:
			sys.modules["frappe"] = saved
	return frappe.db.set_calls


class MakePreparedTest(unittest.TestCase):
	def test_sets_prepared_when_report_exists(self):
		name = "Actual Availability & Utilisation Engine"
		self.assertEqual(run_patch({name}), [("Report", name, "prepared_report", 1)])

	def test_does_nothing_without_report(self):
		self.assertEqual(run_patch(set()), [])


class MakeLiveTest(unittest.TestCase):
	def test_clears_prepared_when_report_exists(self):
		name = "Availability & Utilisation Report"
		self.assertEqual(run_patch({name}, "make_au_report_live"), [("Report", name, "prepared_report", 0)])

	def test_does_nothing_without_report(self):
		self.assertEqual(run_patch(set(), "make_au_report_live"), [])


if __name__ == "__main__":
	unittest.main()
