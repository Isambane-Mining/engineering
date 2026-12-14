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

from engineering.engineering.report.machine_report import machine_report as report

DEFAULT_RANGE_DAYS = 7
MAX_RANGE_DAYS = 31


def execute(filters=None):
	filters = clean_filters(filters)
	report.check_access("Location", filters["site"])
	zone = ZoneInfo(get_system_timezone())
	assets = site_machines(filters)
	rows = fetch_locations(assets, *utc_range(filters, zone)) if assets else []
	return get_columns(), route_points(rows, zone)


def get_columns():
	return [
		{"fieldname": "asset", "label": _("Machine"), "fieldtype": "Link", "options": "Asset", "width": 120},
		{"fieldname": "time", "label": _("Time"), "fieldtype": "Datetime", "width": 170},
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
	# Like the Machine Report, access comes from the report's roles, not Asset permissions.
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
		order_by="asset asc, location_timestamp asc",
		limit_page_length=0,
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
		if lat is None or lng is None or not stamp or (not lat and not lng):
			continue
		if abs(lat) > 90 or abs(lng) > 180 or (row["asset"], stamp) in seen:
			continue
		seen.add((row["asset"], stamp))
		points.append(
			{
				"asset": row["asset"],
				"time": stamp.replace(tzinfo=UTC).astimezone(zone).replace(tzinfo=None),
				"latitude": lat,
				"longitude": lng,
				"engine": {1: _("On"), 0: _("Off")}.get(row.get("engine_running"), ""),
			}
		)
	return points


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
