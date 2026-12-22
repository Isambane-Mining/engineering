# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Machine Map: where a site's machines were, from the Bell Results snapshots.

v1 reads Bell Results only: one point each time the Bell Fleet snapshot was pulled.
machine_map.js draws the rows on a map, one line per machine. Bell stores times in
UTC; the report shows them in the system timezone.

Everything below "Rules" works on plain values without database calls, so the tests
run without a bench.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import frappe
from frappe import _
from frappe.utils import get_system_timezone, nowdate

from engineering.engineering.report.machine_condition_monitoring import machine_condition_monitoring as report

DEFAULT_RANGE_DAYS = 7
MAX_RANGE_DAYS = 31
# Frappe's default Location coordinates (Mumbai): not a real site position.
FRAPPE_DEFAULT_POSITION = (19.08, 72.8961)
# Locations that aren't sites.
HIDDEN_LOCATIONS = ("Duplicate Assets", "Sold Assets")


def execute(filters=None):
	filters = clean_filters(filters)
	report.check_access("Location", filters["site"])
	zone = ZoneInfo(get_system_timezone())
	assets = site_machines(filters)
	rows = fetch_locations(assets, *utc_range(filters, zone)) if assets else []
	return get_columns(), route_points(rows, zone)


@frappe.whitelist()
def site_view(site):
	"""Where to open the map when the range has no points: the site's Location
	coordinates, else its parent Location's (the Plot 22 sub-locations), else where the
	site's machines were last seen in Bell."""
	if not frappe.get_cached_doc("Report", "Machine Map").is_permitted():
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	report.check_access("Location", site)
	fields = ["latitude", "longitude", "parent_location"]
	location = frappe.db.get_value("Location", site, fields, as_dict=True)
	parent = location and location.parent_location
	for place in (location, parent and frappe.db.get_value("Location", parent, fields, as_dict=True)):
		if site_point(place):
			return [site_point(place)]
	assets = site_machines({"site": site, "asset": ""})
	return machine_points(last_positions(assets) if assets else [])


@frappe.whitelist()
def located_sites():
	"""The sites the map can open over (as in site_view): the Site filter offers only these."""
	if not frappe.get_cached_doc("Report", "Machine Map").is_permitted():
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	locations = frappe.get_all("Location", fields=["name", "latitude", "longitude", "parent_location"])
	with_machines = frappe.db.sql_list(
		"""
		SELECT DISTINCT a.location
		FROM `tabAsset` a
		JOIN `tabBell Results` b ON b.asset = a.name
		WHERE a.docstatus = 1 AND ABS(b.latitude) < 90 AND ABS(b.longitude) < 180
			AND NOT (b.latitude = 0 AND b.longitude = 0)
		"""
	)
	return located(locations, with_machines)


@frappe.whitelist()
@frappe.validate_and_sanitize_search_inputs
def machine_query(doctype, txt, searchfield, start, page_len, filters):
	"""Machine filter search: the site's machines that have a Bell position."""
	if not frappe.get_cached_doc("Report", "Machine Map").is_permitted():
		frappe.throw(_("Not permitted."), frappe.PermissionError)
	site = (filters or {}).get("site")
	if not site:
		return []
	report.check_access("Location", site)
	return frappe.db.sql(
		"""
		SELECT a.name, a.asset_name
		FROM `tabAsset` a
		WHERE a.docstatus = 1 AND a.location = %(site)s
			AND (a.name LIKE %(txt)s OR a.asset_name LIKE %(txt)s)
			AND EXISTS (
				SELECT 1 FROM `tabBell Results` b
				WHERE b.asset = a.name AND ABS(b.latitude) < 90 AND ABS(b.longitude) < 180
					AND NOT (b.latitude = 0 AND b.longitude = 0)
			)
		ORDER BY a.name
		LIMIT %(start)s, %(page_len)s
		""",
		{"site": site, "txt": f"%{txt}%", "start": start, "page_len": page_len},
	)


def get_columns():
	return [
		{"fieldname": "asset", "label": _("Machine"), "fieldtype": "Link", "options": "Asset", "width": 120},
		{"fieldname": "time", "label": _("Time"), "fieldtype": "Datetime", "width": 178},
		{"fieldname": "latitude", "label": _("Latitude"), "fieldtype": "Float", "precision": 6, "width": 120},
		{
			"fieldname": "longitude",
			"label": _("Longitude"),
			"fieldtype": "Float",
			"precision": 6,
			"width": 120,
		},
		{"fieldname": "engine", "label": _("Engine"), "fieldtype": "Data", "width": 90},
	]


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def site_machines(filters):
	# Like Machine Condition Monitoring, access comes from the report's roles, not Asset permissions.
	conditions = {"docstatus": 1, "location": filters["site"]}
	if filters["asset"]:
		conditions["name"] = filters["asset"]
	return frappe.get_all("Asset", filters=conditions, pluck="name")


def fetch_locations(assets, start, end):
	return frappe.get_all(
		"Bell Results",
		filters=[
			["asset", "in", assets],
			["location_timestamp", ">=", start],
			["location_timestamp", "<", end],
		],
		fields=["asset", "location_timestamp", "latitude", "longitude", "engine_running"],
		# Newest first in the grid; machine_map.js puts each route back in time order.
		order_by="location_timestamp desc, asset asc",
		limit_page_length=0,
	)


def last_positions(assets):
	return frappe.db.sql(
		"""
		SELECT b.latitude, b.longitude
		FROM `tabBell Results` b
		JOIN (
			SELECT asset, MAX(location_timestamp) AS last_seen
			FROM `tabBell Results`
			WHERE asset IN %(assets)s AND ABS(latitude) < 90 AND ABS(longitude) < 180
				AND NOT (latitude = 0 AND longitude = 0)
			GROUP BY asset
		) last ON last.asset = b.asset AND last.last_seen = b.location_timestamp
		""",
		{"assets": assets},
		as_dict=True,
	)


# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------


def clean_filters(filters=None, today=None):
	filters = dict(filters or {})
	today = today or date.fromisoformat(nowdate())
	site = str(filters.get("site") or "").strip()
	if not site:
		frappe.throw(_("Select a site."))
	to_date = _date(filters.get("to_date")) or today
	from_date = _date(filters.get("from_date")) or to_date - timedelta(days=DEFAULT_RANGE_DAYS)
	if from_date > to_date:
		frappe.throw(_("From Date must not be later than To Date."))
	if (to_date - from_date).days > MAX_RANGE_DAYS:
		frappe.throw(_("Pick a range of at most {0} days.").format(MAX_RANGE_DAYS))
	return {
		"site": site,
		"asset": str(filters.get("asset") or "").strip(),
		"from_date": from_date,
		"to_date": to_date,
	}


def utc_range(filters, zone):
	"""The filter days, local midnight to midnight, as naive UTC like Bell Results stores them."""

	def utc(day):
		local = datetime.combine(day, time.min, tzinfo=zone)
		return local.astimezone(UTC).replace(tzinfo=None)

	return utc(filters["from_date"]), utc(filters["to_date"] + timedelta(days=1))


def route_points(rows, zone):
	"""One row per machine and time, in local time. Snapshots often repeat the last
	location, and a missing or 0,0 location is no position."""
	points, seen = [], set()
	for row in rows:
		lat, lng, stamp = row.get("latitude"), row.get("longitude"), row.get("location_timestamp")
		if not stamp or not is_position(lat, lng) or (row["asset"], stamp) in seen:
			continue
		seen.add((row["asset"], stamp))
		points.append(
			{
				"asset": row["asset"],
				"time": stamp.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None),
				"latitude": lat,
				"longitude": lng,
				"engine": row.get("engine_running") or "",
			}
		)
	return points


def located(locations, with_machines):
	"""Names of the sites with a position of their own, their parent's, or their machines'."""
	by_name = {location["name"]: location for location in locations}
	with_machines = set(with_machines)
	return sorted(
		location["name"]
		for location in locations
		if location["name"] not in HIDDEN_LOCATIONS
		and (
			location["name"] in with_machines
			or site_point(location)
			or site_point(by_name.get(location["parent_location"]))
		)
	)


def site_point(location):
	"""A Location's [lat, lng], or None while it still has 0,0 or Frappe's default."""
	if not location or not is_position(location["latitude"], location["longitude"]):
		return None
	position = (float(location["latitude"]), float(location["longitude"]))
	return None if position == FRAPPE_DEFAULT_POSITION else list(position)


def machine_points(rows):
	"""[lat, lng] of each machine position that is a real position."""
	return [
		[float(r["latitude"]), float(r["longitude"])]
		for r in rows
		if is_position(r["latitude"], r["longitude"])
	]


def is_position(lat, lng):
	"""A missing or 0,0 location is no position, and neither is -90,180: Bell's units send
	that when they have no GPS fix (IS537, IS546 and IS588 always do)."""
	if lat is None or lng is None or (not lat and not lng):
		return False
	return abs(lat) < 90 and abs(lng) < 180


def _date(value):
	if not value:
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value))
	except ValueError:
		frappe.throw(_("Invalid date {0}.").format(value))
