"""Rules for where a moved machine counts, shift by shift.

Run with: python -m unittest tests.test_asset_site_history
"""

import unittest
from datetime import date, datetime

from engineering.controllers import asset_site_history as history


class Row(dict):
	"""Stand-in for frappe._dict."""

	__getattr__ = dict.get

	def __setattr__(self, key, value):
		self[key] = value

	def copy(self):
		return Row(self)


MOVED = datetime(2026, 12, 11, 9, 30)
# made-up machine: received at Site A, moved to Site B on 11 Dec at 09:30
MOVES = [
	(datetime(2021, 12, 2), None, "Site A"),
	(MOVED, "Site A", "Site B"),
]


class TimelineTests(unittest.TestCase):
	def test_site_before_and_after_a_move(self):
		timeline = history.site_timeline(MOVES, "Site B")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 10, 6)), "Site A")
		self.assertEqual(history.site_at(timeline, MOVED), "Site B")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 14)), "Site B")

	def test_no_moves_keeps_current_location(self):
		timeline = history.site_timeline([], "Site A")
		self.assertEqual(history.site_at(timeline, datetime(2020, 1, 1)), "Site A")

	def test_current_location_wins_after_last_move(self):
		# the Asset says Site C even though the last movement went to Site B
		timeline = history.site_timeline(MOVES, "Site C")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 14)), "Site C")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 10)), "Site A")

	def test_moves_without_a_site_are_ignored(self):
		timeline = history.site_timeline([*MOVES, (datetime(2026, 12, 12), "Site B", None)], "Site B")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 13)), "Site B")

	def test_moves_dated_in_the_future_are_ignored(self):
		# a receipt mistyped as 2031 forces later transfers to 2031 too; use the current site
		moves = [(datetime(2031, 8, 16), None, "Site A"), (datetime(2031, 8, 16, 14), "Site A", "Site B")]
		timeline = history.site_timeline(moves, "Site B", now=datetime(2026, 12, 15))
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 1)), "Site B")

	def test_moves_in_any_order(self):
		timeline = history.site_timeline(list(reversed(MOVES)), "Site B")
		self.assertEqual(history.site_at(timeline, datetime(2026, 12, 10)), "Site A")

	def test_sites_during_a_period(self):
		timeline = history.site_timeline(MOVES, "Site B")
		self.assertEqual(
			history.sites_during(timeline, datetime(2026, 12, 1), datetime(2026, 12, 16)),
			{"Site A", "Site B"},
		)
		self.assertEqual(
			history.sites_during(timeline, datetime(2026, 12, 12), datetime(2026, 12, 16)), {"Site B"}
		)


class ShiftTests(unittest.TestCase):
	def test_shift_starts(self):
		day = date(2026, 12, 11)
		self.assertEqual(history.shift_start("2x12Hour", "Day", day), datetime(2026, 12, 11, 6))
		self.assertEqual(history.shift_start("2x12Hour", "Night", day), datetime(2026, 12, 11, 18))
		self.assertEqual(history.shift_start("3x8Hour", "Afternoon", day), datetime(2026, 12, 11, 14))
		self.assertEqual(history.shift_start("", "Night", day), datetime(2026, 12, 11, 22))

	def test_whole_shift_counts_at_site_at_shift_start(self):
		timeline = history.site_timeline(MOVES, "Site B")
		at_a = Row(name="M1", location="Site A", site_timeline=timeline)
		at_b = Row(name="M1", location="Site B", site_timeline=timeline)
		day = date(2026, 12, 11)
		# moved 09:30: the day shift started at 06:00 at Site A, the night shift at Site B
		self.assertTrue(history.at_site(at_a, "2x12Hour", "Day", day))
		self.assertFalse(history.at_site(at_b, "2x12Hour", "Day", day))
		self.assertTrue(history.at_site(at_b, "2x12Hour", "Night", day))
		self.assertFalse(history.at_site(at_a, "2x12Hour", "Night", day))

	def test_rows_without_a_timeline_always_count(self):
		self.assertTrue(history.at_site(Row(name="M1", location="Site A"), "2x12Hour", "Day", date.today()))


class SplitTests(unittest.TestCase):
	def test_moved_machine_shows_at_both_sites(self):
		machine = Row(name="M1", asset_name="M1", location="Site B")
		timelines = {"M1": history.site_timeline(MOVES, "Site B")}
		rows = history.split_by_site(
			[machine], timelines, ["Site A", "Site B"], date(2026, 12, 1), date(2026, 12, 15)
		)
		self.assertEqual([r.location for r in rows], ["Site A", "Site B"])
		self.assertEqual(machine.location, "Site B")  # the original row is not changed

	def test_moved_machine_shows_at_old_site_only_when_filtered(self):
		timelines = {"M1": history.site_timeline(MOVES, "Site B")}
		rows = history.split_by_site(
			[Row(name="M1", location="Site B")], timelines, ["Site A"], date(2026, 12, 1), date(2026, 12, 15)
		)
		self.assertEqual([r.location for r in rows], ["Site A"])

	def test_period_after_the_move_drops_old_site(self):
		timelines = {"M1": history.site_timeline(MOVES, "Site B")}
		rows = history.split_by_site(
			[Row(name="M1", location="Site B")], timelines, ["Site A"], date(2026, 12, 12), date(2026, 12, 15)
		)
		self.assertEqual(rows, [])

	def test_no_timeline_keeps_row_at_filtered_site(self):
		rows = history.split_by_site(
			[Row(name="M2", location="Site A")], {}, ["Site A"], date(2026, 12, 1), date(2026, 12, 15)
		)
		self.assertEqual([r.name for r in rows], ["M2"])


if __name__ == "__main__":
	unittest.main()
