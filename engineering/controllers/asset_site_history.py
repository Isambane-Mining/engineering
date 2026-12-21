"""Where a machine was at a given time.

The site of a moment comes from, in this order:
1. a shift the machine was recorded working at a site (Pre-Use Hours, Hourly Production);
2. a breakdown logged at a site, from its start until it is resolved or the machine is
   next recorded working at another site;
3. its submitted Asset Movements: the old site up to a move and the new site after it
   (movements are often captured late, so they come last);
4. the Asset's current location.

A whole shift counts at the site the machine was at when the shift started. Pre-Use,
Hourly Production and breakdowns don't change when a machine moves, so a past period
always gives the same sites.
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


def site_timeline(movements, current_location, now=None, *, recorded_movement_targets=False):
	"""Return [(from datetime or None, site)] in time order.

	movements: [(moved_at, source_location, target_location)] for one machine, any order.
	Moves without a target site (e.g. issued to an employee) are ignored, and so are moves
	dated after `now` (mistyped dates such as 2031). The site after the last move is the
	machine's current location, unless recorded_movement_targets is enabled to
	retain the latest submitted target for compliance.
	"""
	moves = sorted((m for m in movements if m[2] and (now is None or m[0] <= now)), key=lambda m: m[0])
	if not moves:
		return [(None, current_location)]
	_first_at, first_source, first_target = moves[0]
	timeline = [(None, first_source or first_target)]
	for moved_at, _source, target in moves[:-1]:
		timeline.append((moved_at, target))
	last_at, _last_source, last_target = moves[-1]
	timeline.append((last_at, last_target if recorded_movement_targets else current_location or last_target))
	return timeline


def site_history(timeline, worked=(), breakdowns=()):
	"""A machine's movement timeline with the windows that outrank it.

	worked and breakdowns: [(start, end, site)] datetimes. A breakdown ends early when the
	machine is recorded working at another site, so one left open doesn't hold it forever.
	"""
	worked = sorted(w for w in worked if w[2])
	capped = []
	for start, end, site in sorted(b for b in breakdowns if b[2]):
		elsewhere = [w_start for w_start, _end, w_site in worked if w_start > start and w_site != site]
		capped.append((start, min([end, *elsewhere]), site))
	return {"timeline": timeline, "worked": worked, "breakdowns": capped}


def _parts(history):
	"""(timeline, worked, breakdowns) of a site_history or a plain movement timeline."""
	if isinstance(history, dict):
		return history["timeline"], history.get("worked") or [], history.get("breakdowns") or []
	return history, [], []


def _window_site(windows, when):
	for start, end, site in windows:
		if start <= when < end:
			return site
	return None


def site_at(history, when):
	"""The site of a machine at a datetime: worked, then breakdown, then movements."""
	timeline, worked, breakdowns = _parts(history)
	if worked:
		# shift windows don't overlap, so only the last one starting by `when` can hold it
		index = bisect_right([start for start, _end, _site in worked], when) - 1
		if index >= 0 and when < worked[index][1]:
			return worked[index][2]
	site = _window_site(breakdowns, when)
	if site:
		return site
	starts = [start for start, _site in timeline[1:]]
	return timeline[bisect_right(starts, when)][1]


def sites_during(history, start, end):
	"""Every site the machine may count at from start up to end (datetimes)."""
	timeline, worked, breakdowns = _parts(history)
	sites = {site_at(timeline, start)}
	sites.update(site for moved_at, site in timeline[1:] if start < moved_at < end)
	sites.update(site for w_start, w_end, site in [*worked, *breakdowns] if w_start < end and w_end > start)
	return sites


def _system(shift_system):
	system = (shift_system or "").strip().lower()
	return system if system == "2x12hour" else "3x8hour"


def shift_start(shift_system, shift, shift_date):
	"""When a shift starts; unknown systems count as 3x8, like the A&U Engine's get_shifts."""
	return datetime.combine(shift_date, SHIFT_STARTS.get((_system(shift_system), shift), time(6)))


def shift_window(shift_system, shift, shift_date, site):
	"""(start, end, site) of a shift the machine worked at a site."""
	start = shift_start(shift_system, shift, shift_date)
	return start, start + timedelta(hours=12 if _system(shift_system) == "2x12hour" else 8), site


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


def get_timelines(asset_rows, from_date=None, to_date=None, *, recorded_movement_targets=False):
	"""{asset name: site history} for the given Asset rows (name, location), from the database.

	With from_date and to_date, the shifts each machine worked and its breakdowns in the
	period outrank its Asset Movements; without them only the movements are used.
	"""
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
	timelines = {
		a.name: site_timeline(
			by_asset.get(a.name, []), a.location, now, recorded_movement_targets=recorded_movement_targets
		)
		for a in asset_rows
	}
	if not (from_date and to_date):
		return timelines
	worked = _worked_windows(names, from_date, to_date)
	breakdowns = _breakdown_windows(names, from_date, to_date, now)
	return {
		name: site_history(timeline, worked.get(name, []), breakdowns.get(name, []))
		for name, timeline in timelines.items()
	}


def _has(*doctypes):
	"""is_production's tables (Pre-Use, Hourly Production) only exist when it is installed."""
	import frappe

	return all(frappe.db.table_exists(doctype) for doctype in doctypes)


# Where a machine is recorded working, per source: (tables, FROM clause, date column, asset
# columns). The parent is always `p`; a truck load names both the truck and the shovel.
WORKED_SOURCES = (
	(
		("Pre-Use Hours", "Pre-use Assets"),
		"`tabPre-Use Hours` p JOIN `tabPre-use Assets` c ON c.parent = p.name",
		"p.shift_date",
		("c.asset_name",),
	),
	(
		("Hourly Production", "Truck Loads"),
		"`tabHourly Production` p JOIN `tabTruck Loads` c ON c.parent = p.name",
		"p.prod_date",
		("c.asset_name_truck", "c.asset_name_shoval"),
	),
	(
		("Hourly Production", "Dozer Production"),
		"`tabHourly Production` p JOIN `tabDozer Production` c ON c.parent = p.name",
		"p.prod_date",
		("c.asset_name",),
	),
)


def _worked_rows(names=None, locations=None, from_date=None, to_date=None):
	"""Every (asset, shift_date, shift, shift_system, location) recorded worked in the period,
	for the given assets, or at the given locations. One query per source."""
	import frappe

	values = {
		"from_date": from_date,
		"to_date": to_date,
		"names": tuple(names or ()),
		"locations": tuple(locations or ()),
	}
	wanted = set(names or ())
	rows = []
	for doctypes, tables, date_column, asset_columns in WORKED_SOURCES:
		if not _has(*doctypes):
			continue
		if names:
			where = "(" + " OR ".join(f"{column} IN %(names)s" for column in asset_columns) + ")"
		else:
			where = "p.location IN %(locations)s"
		found = frappe.db.sql(
			f"""
			SELECT DISTINCT {", ".join(asset_columns)}, {date_column}, p.shift, p.shift_system, p.location
			FROM {tables}
			WHERE p.docstatus < 2 AND {date_column} BETWEEN %(from_date)s AND %(to_date)s AND {where}
			""",
			values,
		)
		count = len(asset_columns)
		for row in found:
			for asset in row[:count]:
				if asset and (not wanted or asset in wanted):
					rows.append((asset, *row[count:]))
	return rows


def _worked_windows(names, from_date, to_date):
	"""{asset: [(start, end, site)]} of the shifts each machine was recorded working."""
	windows = {}
	for asset, shift_date, shift, shift_system, location in _worked_rows(names, None, from_date, to_date):
		if asset and shift_date and location:
			windows.setdefault(asset, set()).add(shift_window(shift_system, shift, shift_date, location))
	return {asset: sorted(found) for asset, found in windows.items()}


def _breakdown_windows(names, from_date, to_date, now):
	"""{asset: [(start, end, site)]} of breakdowns open during the period; open ones run to now."""
	import frappe

	start, end = period_bounds(from_date, to_date)
	rows = frappe.db.sql(
		"""
		SELECT asset_name, breakdown_start_datetime, resolved_datetime, location
		FROM `tabPlant Breakdown or Maintenance`
		WHERE docstatus < 2 AND asset_name IN %(names)s AND IFNULL(location, '') != ''
			AND breakdown_start_datetime < %(end)s
			AND (resolved_datetime IS NULL OR resolved_datetime > %(start)s)
		""",
		{"names": tuple(names), "start": start, "end": end},
	)
	windows = {}
	for asset, began, resolved, location in rows:
		if began:
			windows.setdefault(asset, []).append((began, min(resolved or now, now), location))
	return windows


def get_visiting_assets(locations, from_date, to_date):
	"""Names of assets that may have been at the sites during the period: moved in or out
	around it, recorded working there, or broken down there. From the database."""
	import frappe

	if not locations:
		return []
	start, end = period_bounds(from_date, to_date)
	moved = frappe.db.sql_list(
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
	broken = frappe.db.sql_list(
		"""
		SELECT DISTINCT asset_name
		FROM `tabPlant Breakdown or Maintenance`
		WHERE docstatus < 2 AND location IN %(locations)s AND IFNULL(asset_name, '') != ''
			AND breakdown_start_datetime < %(end)s
			AND (resolved_datetime IS NULL OR resolved_datetime > %(start)s)
		""",
		{"locations": tuple(locations), "start": start, "end": end},
	)
	worked = {row[0] for row in _worked_rows(None, locations, from_date, to_date)}
	return sorted({*moved, *broken, *worked})
