"""Where a machine was at a given time, from its submitted Asset Movements.

A machine moved from one site to another counts at the old site up to the move and at
the new site after it. A whole shift counts at the site the machine was at when the
shift started.
"""

from bisect import bisect_right
from datetime import datetime, time, timedelta

# shift start times, as in Availability and Utilisation's get_shift_timings
SHIFT_STARTS = {
	("3x8hour", "Morning"): time(6),
	("3x8hour", "Afternoon"): time(14),
	("3x8hour", "Night"): time(22),
	("2x12hour", "Day"): time(6),
	("2x12hour", "Night"): time(18),
}


def site_timeline(movements, current_location, now=None):
	"""Return [(from datetime or None, site)] in time order.

	movements: [(moved_at, source_location, target_location)] for one machine, any order.
	Moves without a target site (e.g. issued to an employee) are ignored, and so are moves
	dated after `now` (mistyped dates such as 2031). The site after the last move is the
	machine's current location, so the timeline always ends where the Asset says the
	machine is now.
	"""
	moves = sorted((m for m in movements if m[2] and (now is None or m[0] <= now)), key=lambda m: m[0])
	if not moves:
		return [(None, current_location)]
	_first_at, first_source, first_target = moves[0]
	timeline = [(None, first_source or first_target)]
	for moved_at, _source, target in moves[:-1]:
		timeline.append((moved_at, target))
	timeline.append((moves[-1][0], current_location or moves[-1][2]))
	return timeline


def site_at(timeline, when):
	"""The site of the timeline at a datetime."""
	starts = [start for start, _site in timeline[1:]]
	return timeline[bisect_right(starts, when)][1]


def sites_during(timeline, start, end):
	"""Every site of the timeline from start up to end (datetimes)."""
	sites = {site_at(timeline, start)}
	sites.update(site for moved_at, site in timeline[1:] if start < moved_at < end)
	return sites


def shift_start(shift_system, shift, shift_date):
	"""When a shift starts; unknown systems count as 3x8, like the A&U Engine's get_shifts."""
	system = (shift_system or "").strip().lower()
	if system != "2x12hour":
		system = "3x8hour"
	return datetime.combine(shift_date, SHIFT_STARTS.get((system, shift), time(6)))


def period_bounds(from_date, to_date):
	"""The datetimes an A&U date range covers: from the first day to the end of the last."""
	return datetime.combine(from_date, time.min), datetime.combine(to_date + timedelta(days=1), time.min)


def split_by_site(assets, timelines, locations, from_date, to_date):
	"""One copy of each asset row per filtered site it was at during the period.

	Each copy carries its site in `location` and the machine's `site_timeline`, so a shift
	can be checked with at_site(). Rows without a timeline are kept as they are.
	"""
	start, end = period_bounds(from_date, to_date)
	wanted = set(locations or ())
	out = []
	for asset in assets:
		timeline = timelines.get(asset.name)
		if not timeline:
			if not wanted or asset.location in wanted:
				out.append(asset)
			continue
		for site in sorted(
			s for s in sites_during(timeline, start, end) if s and (not wanted or s in wanted)
		):
			row = asset.copy()
			row.location = site
			row.site_timeline = timeline
			out.append(row)
	return out


def at_site(asset, shift_system, shift, shift_date):
	"""True when the asset row's machine was at its row's site when the shift started."""
	timeline = asset.get("site_timeline")
	if not timeline:
		return True
	return site_at(timeline, shift_start(shift_system, shift, shift_date)) == asset.location


def get_timelines(asset_rows):
	"""{asset name: timeline} for the given Asset rows (name, location), from the database."""
	import frappe

	names = [a.name for a in asset_rows]
	if not names:
		return {}
	movements = frappe.db.sql(
		"""
		SELECT item.asset, movement.transaction_date, item.source_location, item.target_location
		FROM `tabAsset Movement Item` item
		JOIN `tabAsset Movement` movement ON movement.name = item.parent
		WHERE movement.docstatus = 1 AND item.asset IN %(names)s
		""",
		{"names": tuple(names)},
	)
	by_asset = {}
	for asset, moved_at, source, target in movements:
		by_asset.setdefault(asset, []).append((moved_at, source, target))
	now = frappe.utils.now_datetime()
	return {a.name: site_timeline(by_asset.get(a.name, []), a.location, now) for a in asset_rows}


def get_visiting_assets(locations, from_date, to_date):
	"""Names of assets moved into or out of the sites around the period, from the database."""
	import frappe

	if not locations:
		return []
	start, end = period_bounds(from_date, to_date)
	return frappe.db.sql_list(
		"""
		SELECT DISTINCT item.asset
		FROM `tabAsset Movement Item` item
		JOIN `tabAsset Movement` movement ON movement.name = item.parent
		WHERE movement.docstatus = 1
			AND movement.transaction_date <= NOW()
			AND (
				(item.target_location IN %(locations)s AND movement.transaction_date < %(end)s)
				OR (item.source_location IN %(locations)s AND movement.transaction_date > %(start)s)
			)
		""",
		{"locations": tuple(locations), "start": start, "end": end},
	)
