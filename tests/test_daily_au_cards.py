"""Daily availability cards and tyre drilldown regression tests."""
import unittest
from unittest.mock import patch

import frappe

from engineering.engineering.page.daily_availability_and_utilization_dashboard import (
    daily_availability_and_utilization_dashboard as dashboard,
)
from engineering.engineering.page.daily_availability_and_utilization_dashboard.tyre_damage import au_kpi_row


class DailyCardTests(unittest.TestCase):
    def test_all_dashboard_categories_get_average_cards(self):
        for category in dashboard.UI_CATEGORIES:
            with self.subTest(category=category):
                html = au_kpi_row(category, {"avail": 71.5, "util": None}, 0)
                self.assertEqual(html.count('frappe-card daily-au-average'), 2)
                self.assertIn('71.5%', html)
                self.assertIn('—', html)
                self.assertEqual('frappe-card daily-tyre-kpi' in html, category == "ADT")

    def test_adt_card_uses_tyre_related_breakdowns_title(self):
        html = au_kpi_row("ADT", {}, 2)
        self.assertIn(">ADT Tyre-Related Breakdowns<", html)
        self.assertNotIn("Tyre / Wheel Breakdowns", html)

    def test_drilldown_returns_saved_classification_and_requested_field(self):
        pbm = frappe._dict(name="PBM-1", asset_name="A1", breakdown_reason="Sidewall",
                           failure_classification="Tyres / Wheels",
                           breakdown_start_datetime="2026-12-16 06:30:00", resolved_datetime="2026-12-16 08:00:00")
        with patch.object(frappe, "has_permission", return_value=True), \
             patch.object(frappe, "get_list", return_value=[pbm]) as get_list, \
             patch.object(dashboard, "fetch_grouped_data", return_value=[]), \
             patch("engineering.controllers.tyre_damage.fetch_tyre_damage_records", return_value=[
                 {"name": "PBM-1", "category": "ADT", "machine": "IS001"},
             ]):
            result = dashboard.get_tyre_breakdown_details("ADT", "Klipfontein", "2026-12-14", "2026-12-18")
        self.assertIn("failure_classification", get_list.call_args.kwargs["fields"])
        self.assertEqual(result["rows"][0]["failure_classification"], "Tyres / Wheels")
        self.assertEqual(result["total_records"], 1)
        self.assertEqual(result["total_standing_hours"], 1.5)
