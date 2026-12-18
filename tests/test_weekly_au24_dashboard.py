"""Weekly dashboard must match the Engine (24) Industry report."""
import json
import unittest
from importlib import import_module
from unittest.mock import patch

import frappe

from engineering.engineering.report.weekly_availability_and_utilisation_dashboard import (
    weekly_availability_and_utilisation_dashboard as weekly,
)
from engineering.engineering.report.availability_and_utilisation_engine import (
    availability_and_utilisation_engine as legacy,
)

engine = import_module(
    "engineering.engineering.report.availability_and_utilisation_engine_(24)."
    "availability_and_utilisation_engine_(24)"
)


def atom(fleet, day, working, breakdown, duration, *, category="ADT", site="Klipfontein", idle_spare=False):
    row = engine.calculate_shift(working, breakdown, 0, duration)
    row.update(site=site, asset_type=category, fleet_number=fleet,
               shift_date=day, is_atomic=True, shift="Day")
    if idle_spare:
        row.update(utilisation_available=0.0, utilisation_percent=None, utilisation_excluded=True)
    return row


class WeeklyIndustryTests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(frappe.utils, "nowdate", return_value="2026-12-18")
        clock.start()
        self.addCleanup(clock.stop)
        self.filters = dict(
            from_date="2026-12-11", to_date="2026-12-17",
            site_group="Seriti Sites", asset_ownership="Suppliers Assets",
        )

    def render(self, rows, expected_ownership="Supplier Assets"):
        with patch.object(engine, "check_access") as access, \
             patch.object(engine, "permitted_sites", return_value=["Klipfontein"]), \
             patch.object(engine, "execute", return_value=([], rows, None, None, None, True)) as execute, \
             patch.object(legacy, "get_data", return_value=[]) as old:
            _, result = weekly.execute(self.filters)
        access.assert_called_once()
        old.assert_not_called()
        filters = execute.call_args.args[0]
        self.assertEqual(filters["formula"], "Industry Formula")
        self.assertEqual(filters["machine_scope"], "All Machines")
        self.assertEqual(filters["asset_ownership"], expected_ownership)
        self.assertEqual(filters["sites"], ["Klipfontein"])
        self.assertEqual([r["site"] for r in result], ["Klipfontein"])
        return result[0]

    def test_badges_bars_and_trends_use_weighted_engine_use_of_availability(self):
        rows = [
            atom("ADT001", "2026-12-11", 6, 3, 12),
            atom("ADT001", "2026-12-13", 9, 0, 8),
            atom("ADT002", "2026-12-13", 0, 2, 8, idle_spare=True),
            atom("EX001", "2026-12-13", 2, 2, 8, category="Excavator"),
            atom("ADT003", "2026-12-13", 1, 6, 8, site="Gwab"),
        ]
        report_rows = engine.build_report_tree(rows, "Industry Formula")
        result = self.render(report_rows)
        summary = json.loads(result["averages_json"])
        series = json.loads(result["series_json"])
        machines = json.loads(result["asset_series_json"])["ADTs"]
        self.assertAlmostEqual(summary["ADTs"]["avail"], 100 * 23 / 28)
        self.assertAlmostEqual(summary["ADTs"]["util"], 100 * 14 / 23)
        self.assertEqual(machines[0]["plant_no"], "ADT001")
        self.assertEqual(machines[0]["avail"], 85.0)
        self.assertAlmostEqual(machines[0]["util"], 100 * 14 / 17)
        self.assertEqual(machines[1], {"plant_no": "ADT002", "avail": 75.0, "util": 0.0})
        self.assertEqual(series["ADTs"][1], {"date": "2026-12-12", "avail": None, "util": None})
        self.assertEqual(series["ADTs"][2]["date"], "2026-12-13")
        self.assertEqual(series["ADTs"][2]["avail"], 87.5)
        self.assertAlmostEqual(series["ADTs"][2]["util"], 100 * 8 / 14)
        self.assertAlmostEqual(series["All"][2]["avail"], 100 * 20 / 24)
        self.assertEqual(series["All"][2]["util"], 50.0)
        self.assertAlmostEqual(series["ADTs"][0]["util"], 100 * 6 / 9)
        self.assertNotEqual(series["ADTs"][0]["util"], 50.0)

    def test_missing_ownership_defaults_to_all_assets(self):
        self.filters.pop("asset_ownership")
        self.render([], expected_ownership="All Assets")

    def test_no_data_is_not_shown_as_zero(self):
        row = self.render([])
        self.assertEqual(json.loads(row["averages_json"])["ADTs"], {"avail": None, "util": None})
        self.assertEqual(json.loads(row["asset_series_json"])["ADTs"], [])

    def test_permission_failure_is_not_bypassed(self):
        with patch.object(engine, "check_access", side_effect=frappe.PermissionError), \
             patch.object(legacy, "get_data", return_value=[]):
            with self.assertRaises(frappe.PermissionError):
                weekly.execute(self.filters)


if __name__ == "__main__":
    unittest.main()
