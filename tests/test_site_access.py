"""Bench-free tests for engineering/controllers/site_access.py.

Run from the app root: python -m unittest tests.test_site_access
"""

import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


class FrappeError(Exception):
	pass


def _throw(message, exc=None):
	raise FrappeError(message)


stand_in = types.ModuleType("frappe")
stand_in._ = lambda text: text
stand_in.throw = _throw
stand_in.PermissionError = FrappeError

SOURCE = Path(__file__).resolve().parents[1] / "engineering/controllers/site_access.py"
spec = importlib.util.spec_from_file_location("site_access_under_test", SOURCE)
site_access = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {"frappe": stand_in}):
	spec.loader.exec_module(site_access)


def run_as(user, roles, sites, site):
	stand_in.session = types.SimpleNamespace(user=user)
	stand_in.get_roles = lambda user=None: roles
	stand_in.get_all = lambda doctype, filters=None, pluck=None, **kwargs: (
		sites if doctype == "User Permission" and filters == {"user": user, "allow": "Location"} else []
	)
	return site_access.check_site_access(site)


class SiteAccessTests(unittest.TestCase):
	def test_site_allowed(self):
		self.assertTrue(site_access.site_allowed("Koppie", []))
		self.assertTrue(site_access.site_allowed("Koppie", ["Koppie", "Gwab"]))
		self.assertFalse(site_access.site_allowed("Klipfontein", ["Koppie"]))
		self.assertTrue(site_access.site_allowed("Klipfontein", ["Koppie"], unrestricted=True))

	def test_restricted_user_only_gets_their_sites(self):
		run_as("a@example.com", ["Engineering User"], ["Koppie"], "Koppie")
		with self.assertRaises(FrappeError):
			run_as("a@example.com", ["Engineering User"], ["Koppie"], "Klipfontein")
		with self.assertRaises(FrappeError):
			run_as("a@example.com", ["Engineering User"], ["Koppie"], None)

	def test_unrestricted_users_get_every_site(self):
		run_as("b@example.com", ["Engineering Foreman"], [], "Klipfontein")
		run_as("c@example.com", ["System Manager"], ["Koppie"], "Klipfontein")
		run_as("Administrator", [], ["Koppie"], "Klipfontein")


if __name__ == "__main__":
	unittest.main()
