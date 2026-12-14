"""Database-free regression tests for report-local downtime caching."""

import unittest

from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe

from engineering.engineering.report.availability_and_utilisation_engine import (
    availability_and_utilisation_engine as engine,
)


class TestPlannedDowntimeCache(unittest.TestCase):

    def setUp(self):
        self.configuration = SimpleNamespace(
            startup_start=timedelta(hours=6),
            startup_end=timedelta(hours=6, minutes=30),
            fatigue_start=timedelta(hours=12),
            fatigue_end=timedelta(hours=13),
        )

        self.database = Mock()

        self.database.get_value.return_value = (
            self.configuration
        )

        self.enterContext(
            patch.object(
                frappe,
                "db",
                self.database,
                create=True,
            )
        )

        self.log = self.enterContext(
            patch.object(frappe, "log_error")
        )

        self.cache = {}

    def calculate(
        self,
        site="Gwab",
        day=date(2026, 12, 1),
        shift="Day",
    ):
        return engine.get_shift_planned_downtime(
            site,
            day,
            shift,
            cache=self.cache,
        )

    def test_existing_arithmetic_preserved(self):
        self.assertAlmostEqual(
            self.calculate(),
            1.5,
        )

        self.log.assert_not_called()

    def test_repeated_weekday_lookup_is_cached(self):
        first = self.calculate()

        second = self.calculate(
            day=date(2026, 12, 2)
        )

        self.assertEqual(first, second)

        self.database.get_value.assert_called_once()

    def test_different_sites_use_separate_cache_keys(self):
        self.calculate(site="Gwab")
        self.calculate(site="Klipfontein")

        self.assertEqual(
            self.database.get_value.call_count,
            2,
        )

    def test_different_shifts_use_separate_cache_keys(self):
        self.calculate(shift="Day")
        self.calculate(shift="Night")

        self.assertEqual(
            self.database.get_value.call_count,
            2,
        )

    def test_weekday_saturday_and_sunday_are_separate(self):
        for day in (
            date(2026, 12, 4),
            date(2026, 12, 5),
            date(2026, 12, 6),
        ):
            self.calculate(day=day)

        self.assertEqual(
            self.database.get_value.call_count,
            3,
        )

        day_types = {
            call.args[1]["day_type"]
            for call in self.database.get_value.call_args_list
        }

        self.assertEqual(
            day_types,
            {"Weekday", "Saturday", "Sunday"},
        )

    def test_missing_configuration_is_cached(self):
        self.database.get_value.return_value = None

        self.assertEqual(self.calculate(), 0.0)
        self.assertEqual(self.calculate(), 0.0)

        self.database.get_value.assert_called_once()
        self.log.assert_called_once()

    def test_independent_caches_do_not_share_values(self):
        self.assertAlmostEqual(
            self.calculate(),
            1.5,
        )

        self.database.get_value.return_value = None

        self.cache = {}

        self.assertEqual(self.calculate(), 0.0)

        self.assertEqual(
            self.database.get_value.call_count,
            2,
        )

    def test_existing_callers_without_cache_still_work(self):
        for _ in range(2):
            result = engine.get_shift_planned_downtime(
                "Gwab",
                date(2026, 12, 1),
                "Day",
            )

            self.assertAlmostEqual(result, 1.5)

        self.assertEqual(
            self.database.get_value.call_count,
            2,
        )


if __name__ == "__main__":
    unittest.main()
