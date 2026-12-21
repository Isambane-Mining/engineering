"""Regression checks for the Down Time previous-day Industry cards."""
from datetime import date
import unittest
from unittest.mock import patch

from engineering.engineering.report.down_time import down_time as report


DAY = date(2026, 12, 20)


class IndustryCardTests(unittest.TestCase):
    def setUp(self):
        self.engine = report.daily_au_dashboard.industry_engine()

    def atomic(self, fleet, *, shift_hours, working, breakdown, category="ADT"):
        return dict(
            self.engine.calculate_shift(working=working, breakdown=breakdown, shift_hours=shift_hours),
            is_atomic=True, asset_type=category, fleet_number=fleet,
        )

    def test_weights_atomic_shifts_and_uses_use_of_availability(self):
        rows = [
            self.atomic("ADT1", shift_hours=8, working=6, breakdown=2),
            self.atomic("ADT2", shift_hours=12, working=4, breakdown=4),
            # Repeated parent/total rows would corrupt the weighted ratios.
            dict(self.atomic("Parent", shift_hours=50, working=1, breakdown=20), is_atomic=False),
            self.atomic("EX1", shift_hours=8, working=5, breakdown=0, category="Excavator"),
        ]
        with patch.object(self.engine, "execute", return_value=([], rows, None, None, None, True)) as execute:
            result = report.get_industry_avail_util_scope_summary(DAY, "Klipfontein", "Production Machines")
        self.assertEqual(execute.call_args.args[0], {
            "from_date": DAY, "to_date": DAY, "sites": ["Klipfontein"],
            "formula": "Industry Formula", "machine_scope": "Production Machines",
            "asset_ownership": "Isambane & Excavo Assets",
        })
        self.assertEqual(result["adts"]["availability"], 70)
        self.assertAlmostEqual(result["adts"]["utilisation"], 100 * 10 / 14)
        self.assertEqual(result["adts"]["working_hours"], 5)
        self.assertEqual(result["adts"]["breakdown_hours"], 3)
        self.assertEqual(result["excavators"]["utilisation"], 62.5)
        self.assertIsNone(result["dozers"]["utilisation"])

    def test_blank_site_keeps_all_sites_and_spare_scope(self):
        with patch.object(self.engine, "execute", return_value=([], [], None, None, None, True)) as execute:
            result = report.get_industry_avail_util_scope_summary(DAY, "", "Swing/Spare Machines")
        sent = execute.call_args.args[0]
        self.assertEqual(sent["sites"], [])
        self.assertEqual(sent["machine_scope"], "Spare Machines")
        self.assertIsNone(result["adts"]["availability"])
        self.assertIsNone(result["adts"]["utilisation"])

    def test_uses_industry_cards_and_preserves_previous_day_breakdown_list(self):
        with (
            patch.object(report, "get_industry_avail_util_scope_summary", side_effect=[{"p": 1}, {"s": 2}]) as cards,
            patch.object(report, "get_previous_day_breakdown_summary", return_value=[{"plant_no": "ADT1"}]) as items,
            patch.object(report, "get_avail_util_scope_summary", side_effect=AssertionError("legacy cards called")),
        ):
            output = report.get_previous_day_avail_util_summary("2026-12-21", "Klipfontein")
        self.assertEqual(cards.call_args_list[0].args, (DAY, "Klipfontein", "Production Machines"))
        self.assertEqual(cards.call_args_list[1].args, (DAY, "Klipfontein", "Swing/Spare Machines"))
        items.assert_called_once_with(DAY, "Klipfontein")
        self.assertEqual(output, {"previous_date": DAY, "production": {"p": 1}, "spare": {"s": 2},
                                  "previous_day_breakdowns": [{"plant_no": "ADT1"}]})
