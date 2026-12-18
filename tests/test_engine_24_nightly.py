"""Which production months the nightly Engine (24) run prepares.

Run with: python -m unittest tests.test_engine_24_nightly
"""

import sys
import unittest
from datetime import date
from types import ModuleType, SimpleNamespace

sys.modules.setdefault("frappe", ModuleType("frappe"))
sys.modules.setdefault("frappe.utils", SimpleNamespace(getdate=None, nowdate=None))

from engineering.controllers.engine_24_nightly import get_dashboard_periods


def plan(site, start, end):
	return SimpleNamespace(location=site, prod_month_start_date=start, prod_month_end_date=end)


class DashboardPeriodTests(unittest.TestCase):
	def test_latest_plan_per_site_up_to_today(self):
		plans = [
			plan("Site A", date(2026, 11, 23), date(2026, 12, 20)),
			plan("Site A", date(2026, 10, 19), date(2026, 11, 22)),
			plan("Site B", date(2026, 12, 1), date(2026, 12, 31)),
		]
		self.assertEqual(
			get_dashboard_periods(plans, date(2026, 12, 18)),
			[
				("Site A", date(2026, 11, 23), date(2026, 12, 18)),
				("Site B", date(2026, 12, 1), date(2026, 12, 18)),
			],
		)

	def test_closed_month_kept_a_week_for_late_captures(self):
		plans = [
			plan("Ended yesterday", date(2026, 11, 23), date(2026, 12, 17)),
			plan("Ended last month", date(2026, 11, 1), date(2026, 11, 30)),
			plan("Starts next week", date(2026, 12, 25), date(2027, 1, 24)),
		]
		self.assertEqual(
			get_dashboard_periods(plans, date(2026, 12, 18)),
			[("Ended yesterday", date(2026, 11, 23), date(2026, 12, 17))],
		)


if __name__ == "__main__":
	unittest.main()
