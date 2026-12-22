# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Machine Condition Monitoring: one machine's shifts, IoT faults and condition over a date range.

Engineering data (Bell fault codes and hours, breakdowns, WearCheck, open Pre-Use
deviations) always loads.
The shift rows read is_production tables (Pre-Use, diesel, hourly production,
lost hours) and are left out when a table isn't installed. Shift queries start
from the small parent tables filtered by date, then reach the large child
tables (Truck Loads has close to a million rows) through their `parent` index.

Today's shifts are usually only partly captured, so they are never flagged and
never picked as the worst shift. Shifts rows are shown but don't count toward the
risk level: only IoT and Condition findings do.

Everything below "Rules" works on plain dicts without database calls, so the
tests run without a bench.
"""

import json
from collections import Counter
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import get_datetime, get_fullname, nowdate

SEVERITY_RANK = {
	"No data": 0,
	"OK": 0,
	"Unrated": 1,
	"Low": 1,
	"Data issue": 2,
	"Watch": 2,
	"Medium": 2,
	"High": 3,
	"Critical": 4,
}
SUMMARY_INDICATOR = {
	"Critical": "Red",
	"High": "Red",
	"Medium": "Orange",
	"Watch": "Orange",
	"Low": "Yellow",
	"Data issue": "Yellow",
	"OK": "Green",
}
# "IoT faults" filter: lowest severity rank shown.
IOT_FILTERS = {"All": 0, "Medium and up": 2, "High and up": 3, "Critical": 4}
DEFAULT_IOT_FILTER = "Medium and up"
DEFAULT_RANGE_DAYS = 30
MAX_RANGE_DAYS = 366
WEARCHECK_STATUS = {0: "OK", 1: "Low", 2: "Medium", 3: "High", 4: "Critical"}
# Bell events about how the machine is driven; shown even when Bell leaves them unrated.
OPERATOR_EVENT_CODES = {
	"18028.31": "Excessive idle",
	"18031.31": "Over rated payload",
	"18032.31": "Harsh braking",
	"18036.31": "Park brake burnout",
	"18043.31": "Turbo spin-down interrupted",
}
# Bell events that are routine, not faults: shown, but always Unrated, so they never count toward
# the risk or get a ticket. Harsh braking comes in once a day on nearly every truck: the daily brake test.
NOT_A_FAULT_CODES = {"18032.31": "daily brake test, not a fault"}
PRODUCTION_CATEGORIES = {"ADT", "Dozer", "Excavator", "Loader", "RDT", "FEL"}
# Hourly Production only records these shifts.
HOURLY_SHIFTS = ("Day", "Night")
# Proposed cut-offs; production and engineering still need to agree on them.
THRESHOLDS = {
	"diesel_watch_pct": 5,
	"diesel_high_pct": 15,
	"unproductive_watch_pct": 10,
	"unproductive_high_pct": 20,
	"idle_watch_pct": 20,
	"idle_high_pct": 30,
	"breakdown_watch": 2,
	"breakdown_high": 5,
	"breakdown_hours_high": 24,
	"repeat_count": 3,
	"repeat_within_hours": 72,
}
MAX_IOT_ROWS = 10
OIL_LOOKBACK_DAYS = 365
# A flagged oil result is ticketed and dismissed like a fault code: this prefix and the component.
OIL_CODE = "OIL {0}"
# So is an open Pre-Use deviation: this prefix and the deviation.
DEVIATION_CODE = "DEV {0}"
# How bad an open deviation is, from the Operating Status chosen on it; Low for the others (Working).
DEVIATION_SEVERITY = {
	"Don't operate machine": "Critical",
	"Repair within 24 hours": "High",
	"Go But 48 Hours": "High",
	"Repair within 1 week": "Medium",
	"Go But Plan ASP (WEEK)": "Medium",
	"Pending Incident report": "Medium",
	"Parts Order": "Medium",
}
# Findings read whatever the report's dates are, so settling a machine has to dismiss them.
UNDATED_SOURCES = ("WearCheck Results", "Pre Use Deviation")
SECTION_SHIFT = "Shifts"
SECTION_IOT = "IoT"
SECTION_CONDITION = "Condition"
# Sections that count toward the risk level. Shift checks are shown but not graded as risk.
RISK_SECTIONS = (SECTION_IOT, SECTION_CONDITION)
# A fault ticket is a Mechanical Service Report opened from a fault card, so it carries the fault
# code (OIL_CODE or DEVIATION_CODE for those). It is closed once the MSR is Closed (it has an end time).
TICKET_DOCTYPE = "Mechanical Service Report"
TICKET_SEVERITIES = ("Critical", "High")
# A fault that last came in longer ago than this gets no ticket and doesn't count toward the risk.
FAULT_MAX_AGE_DAYS = 90
TICKET_FIELDS = [
	"name",
	"asset",
	"fault_code",
	"priority",
	"artisan_fullname",
	"end_time",
	"description_of_work_done",
	"status",
	"owner",
	"creation",
]
# Dismissing a fault card settles that one fault code: a Machine Risk Settlement with a fault code.
DISMISSAL_DOCTYPE = "Machine Risk Settlement"
# Timeline comment added when a ticket is closed (controllers/fault_tickets.py); its author is who closed it.
TICKET_CLOSED_COMMENT = "Fault ticket closed"


def execute(filters=None):
	filters = clean_filters(filters)
	check_access("Asset", filters["asset"])
	data = fetch_machine_data(filters)
	tickets = get_tickets(filters["asset"])
	rows = attach_tickets(build_rows(data, filters), tickets, get_ticket_closers(tickets))
	attach_dismissals(rows, get_dismissals([filters["asset"]]).get(filters["asset"], {}))
	drop_old_faults(rows, filters["to_date"], filters["today"])
	attach_seen(rows, get_views([filters["asset"]], seen_since(rows)).get(filters["asset"], []))
	return get_columns(), rows, None, None, build_summary(rows, data, filters)


@frappe.whitelist(methods=["POST"])
def log_seen(asset, since):
	"""Record that the user opened a machine with unattended High or Critical faults: one View
	Log on the Asset, unless the user already has one since the newest of those faults appeared.
	The report itself runs read-only, so the page calls this after it loads."""
	if not frappe.get_doc("Report", "Machine Condition Monitoring").is_permitted():
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	check_access("Asset", asset)
	seen = {
		"viewed_by": frappe.session.user,
		"reference_doctype": "Asset",
		"reference_name": asset,
	}
	if frappe.db.exists("View Log", {**seen, "creation": [">=", get_datetime(since)]}):
		return False
	frappe.get_doc({"doctype": "View Log", **seen}).insert(ignore_permissions=True)
	return True


@frappe.whitelist(methods=["POST"])
def dismiss_fault(asset, fault_code, note):
	"""Settle one fault code of a machine: it leaves the fault cards until it comes in again."""
	frappe.has_permission(DISMISSAL_DOCTYPE, "create", throw=True)
	check_access("Asset", asset)
	doc = frappe.get_doc(
		{"doctype": DISMISSAL_DOCTYPE, "asset": asset, "fault_code": fault_code, "note": note}
	)
	doc.insert()
	return doc.name


def check_access(doctype, name):
	"""Frappe's own User Permission rules for this record: a user limited to certain sites (or
	companies) only gets machines there. Users without restrictions get everything."""
	if not frappe.permissions.has_user_permission(frappe.get_doc(doctype, name)):
		frappe.throw(_("You don't have access to {0} {1}.").format(_(doctype), name), frappe.PermissionError)


def get_columns():
	return [
		{"fieldname": "section", "label": _("Section"), "fieldtype": "Data", "width": 110},
		{"fieldname": "indicator", "label": _("Indicator"), "fieldtype": "Data", "width": 240},
		{"fieldname": "value", "label": _("Value"), "fieldtype": "Data", "width": 100},
		{"fieldname": "reference", "label": _("Reference"), "fieldtype": "Data", "width": 130},
		{"fieldname": "detail", "label": _("Detail"), "fieldtype": "Data", "width": 320},
		{"fieldname": "severity", "label": _("Severity"), "fieldtype": "Data", "width": 110},
		{"fieldname": "source", "label": _("Read from"), "fieldtype": "Data", "width": 230},
	]


def clean_filters(filters=None, today=None):
	filters = dict(filters or {})
	today = today or date.fromisoformat(nowdate())
	asset = str(filters.get("asset") or "").strip()
	if not asset:
		frappe.throw(_("Select an asset."))
	to_date = _date(filters.get("to_date")) or today
	from_date = _date(filters.get("from_date")) or to_date - timedelta(days=DEFAULT_RANGE_DAYS)
	if from_date > to_date:
		frappe.throw(_("From Date must not be later than To Date."))
	if (to_date - from_date).days > MAX_RANGE_DAYS:
		frappe.throw(_("Pick a range of at most {0} days.").format(MAX_RANGE_DAYS))
	iot_faults = str(filters.get("iot_faults") or DEFAULT_IOT_FILTER)
	if iot_faults not in IOT_FILTERS:
		frappe.throw(_("Invalid IoT faults filter."))
	return {
		"asset": asset,
		"from_date": from_date,
		"to_date": to_date,
		"iot_threshold": IOT_FILTERS[iot_faults],
		"today": today,
	}


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def fetch_machine_data(filters):
	asset = filters["asset"]
	info = (
		frappe.db.get_value("Asset", asset, ["item_name", "asset_category", "location"], as_dict=True) or {}
	)
	values = {
		"asset": asset,
		"start": filters["from_date"],
		"end": filters["to_date"],
		"start_dt": datetime.combine(filters["from_date"], datetime.min.time()),
		"end_dt": datetime.combine(filters["to_date"], datetime.max.time()),
	}
	model = info.get("item_name") or ""
	pre_use = _fetch_pre_use(values)
	return {
		"asset": asset,
		"item_name": model,
		"asset_category": info.get("asset_category") or "",
		"location": info.get("location") or "",
		"bell_hours": _fetch_bell_hours(values),
		"pre_use": pre_use,
		"diesel": _fetch_diesel(values),
		"burn_rate": _fetch_burn_rate(model, values),
		"productive_slots": _fetch_productive_slots(values),
		"lost_hours": _fetch_lost_hours(values),
		"bell_counters": _fetch_bell_counters(values),
		"faults": _fetch_faults(values),
		"breakdowns": _fetch_breakdowns(values),
		"last_service": _fetch_last_service(values),
		"oil_samples": _fetch_oil_samples(values),
		"deviations": _fetch_deviations(values),
	}


def _has(*doctypes):
	return all(frappe.db.table_exists(doctype) for doctype in doctypes)


def _sql(query, values):
	return frappe.db.sql(query, values, as_dict=True)


def _fetch_bell_hours(values):
	if not _has("Bell Operating Hours Reading"):
		return None
	rows = _sql(
		"""
        SELECT operating_hours
        FROM `tabBell Operating Hours Reading`
        WHERE asset = %(asset)s AND import_status = 'Success'
            AND operating_hours IS NOT NULL
            AND IFNULL(duplicate_of, '') = '' AND IFNULL(superseded_by, '') = ''
            AND IFNULL(measurement_conflict, 0) = 0
            AND source_measurement_timestamp <= %(end_dt)s
        ORDER BY source_measurement_timestamp DESC
        LIMIT 1
        """,
		values,
	)
	return rows[0].operating_hours if rows else None


def _fetch_pre_use(values):
	if not _has("Pre-use Assets", "Pre-Use Hours", "Pre-Use Status"):
		return None
	return _sql(
		"""
        SELECT p.shift_date, p.shift, a.eng_hrs_start, a.eng_hrs_end, a.working_hours,
            s.pre_use_avail_status AS status
        FROM `tabPre-Use Hours` p
        JOIN `tabPre-use Assets` a ON a.parent = p.name
        LEFT JOIN `tabPre-Use Status` s ON s.name = a.pre_use_avail_status
        WHERE p.shift_date BETWEEN %(start)s AND %(end)s AND p.docstatus < 2
            AND a.asset_name = %(asset)s
        ORDER BY p.shift_date, p.shift, p.modified
        """,
		values,
	)


def _fetch_diesel(values):
	if not _has("Daily Diesel Entries", "Daily Diesel Sheet"):
		return None
	return _sql(
		"""
        SELECT s.daily_sheet_date AS shift_date, s.shift, e.litres_issued, e.hours_km
        FROM `tabDaily Diesel Sheet` s
        JOIN `tabDaily Diesel Entries` e ON e.parent = s.name
        WHERE s.daily_sheet_date BETWEEN %(start)s AND %(end)s AND s.docstatus < 2
            AND e.asset_name = %(asset)s
        """,
		values,
	)


def _fetch_burn_rate(model, values):
	if not model or not _has("OEM Diesel Burn Rate"):
		return None
	rows = _sql(
		"""
        SELECT burn_rate_lph
        FROM `tabOEM Diesel Burn Rate`
        WHERE LOWER(TRIM(model)) = LOWER(TRIM(%(model)s))
            AND (effective_from IS NULL OR effective_from <= %(end)s)
        ORDER BY effective_from DESC
        LIMIT 1
        """,
		{**values, "model": model},
	)
	return rows[0].burn_rate_lph if rows else None


def _fetch_productive_slots(values):
	"""Hour slots per (date, shift) with loads or dozing logged for the asset."""
	if not _has("Hourly Production", "Truck Loads", "Dozer Production"):
		return None
	rows = _sql(
		"""
        SELECT h.prod_date AS shift_date, h.shift, h.shift_num_hour AS slot
        FROM `tabHourly Production` h
        JOIN `tabTruck Loads` t ON t.parent = h.name
        WHERE h.prod_date BETWEEN %(start)s AND %(end)s AND t.loads > 0
            AND (t.asset_name_truck = %(asset)s OR t.asset_name_shoval = %(asset)s)
        UNION
        SELECT h.prod_date AS shift_date, h.shift, h.shift_num_hour AS slot
        FROM `tabHourly Production` h
        JOIN `tabDozer Production` d ON d.parent = h.name
        WHERE h.prod_date BETWEEN %(start)s AND %(end)s AND d.bcm_hour > 0
            AND d.asset_name = %(asset)s
        """,
		values,
	)
	slots = {}
	for row in rows:
		slots.setdefault(_shift_key(row), set()).add(row.slot)
	return slots


def _fetch_lost_hours(values):
	if not _has("Daily Lost Hours Assets", "Daily Lost Hours Recon"):
		return None
	return _sql(
		"""
        SELECT r.shift_date, r.shift, c.total_plant_specific_lost_hours AS plant_specific,
            c.absenteeism_no_replacement_hours AS absenteeism
        FROM `tabDaily Lost Hours Recon` r
        JOIN `tabDaily Lost Hours Assets` c ON c.parent = r.name
        WHERE r.shift_date BETWEEN %(start)s AND %(end)s AND r.docstatus < 2
            AND c.asset_name = %(asset)s
        """,
		values,
	)


def _fetch_bell_counters(values):
	if not _has("Bell Results"):
		return None
	rows = _sql(
		"""
        SELECT COUNT(*) AS readings,
            MIN(idle_hours) AS idle_min, MAX(idle_hours) AS idle_max,
            MIN(operating_hours) AS hours_min, MAX(operating_hours) AS hours_max
        FROM `tabBell Results`
        WHERE asset = %(asset)s AND idle_hours IS NOT NULL AND operating_hours IS NOT NULL
            AND fleet_snapshot_timestamp BETWEEN %(start_dt)s AND %(end_dt)s
        """,
		values,
	)
	return rows[0] if rows and rows[0].readings else None


def _fetch_faults(values):
	if not _has("Bell Equipment Fault Codes"):
		return []
	return _sql(
		"""
        SELECT fault_code, severity, fault_source, description, occurred_at
        FROM `tabBell Equipment Fault Codes`
        WHERE asset = %(asset)s AND record_type = 'Fault Event'
            AND occurred_at BETWEEN %(start_dt)s AND %(end_dt)s
        """,
		values,
	)


def get_tickets(asset):
	"""Fault tickets of the machine, newest first. Not part of fetch_machine_data: they don't
	count toward the risk level, so Site Condition Monitoring doesn't need them."""
	return fetch_tickets([asset])


def fetch_tickets(assets):
	"""The machines' fault tickets, newest first."""
	if not assets:
		return []
	tickets = frappe.get_all(
		TICKET_DOCTYPE,
		filters={"asset": ["in", assets], "fault_code": ["is", "set"]},
		fields=TICKET_FIELDS,
		order_by="creation desc",
		limit_page_length=0,
	)
	for ticket in tickets:
		ticket["status"] = "Closed" if ticket["status"] == "Closed" else "Open"
		ticket["opened_by"] = get_fullname(ticket["owner"])
	return tickets


def get_ticket_closers(tickets):
	"""{ticket: full name of who closed it}, from the comment added on closing."""
	if not tickets:
		return {}
	comments = frappe.get_all(
		"Comment",
		filters={
			"reference_doctype": TICKET_DOCTYPE,
			"reference_name": ["in", [ticket["name"] for ticket in tickets]],
			"comment_type": "Info",
			"content": TICKET_CLOSED_COMMENT,
		},
		fields=["reference_name", "comment_email"],
		order_by="creation asc",
	)
	return {comment["reference_name"]: get_fullname(comment["comment_email"]) for comment in comments}


def get_dismissals(assets):
	"""{asset: {fault code: newest standing dismissal}}, with who dismissed it."""
	if not assets:
		return {}
	rows = frappe.get_all(
		DISMISSAL_DOCTYPE,
		filters={"asset": ["in", assets], "fault_code": ["is", "set"], "reopened": 0},
		fields=["asset", "fault_code", "settled_on", "settled_by", "note"],
		order_by="settled_on desc",
		limit_page_length=0,
	)
	dismissals = {}
	for row in rows:
		row["settled_by_name"] = get_fullname(row["settled_by"]) if row["settled_by"] else ""
		dismissals.setdefault(row["asset"], {}).setdefault(row["fault_code"], row)
	return dismissals


def get_views(assets, since):
	"""{asset: [(full name, when), ...]} from the View Logs on the machines since a time, oldest first."""
	if not assets or since is None:
		return {}
	logs = frappe.get_all(
		"View Log",
		filters={
			"reference_doctype": "Asset",
			"reference_name": ["in", list(assets)],
			"creation": [">=", since],
		},
		fields=["reference_name", "viewed_by", "creation"],
		order_by="creation asc",
		limit_page_length=0,
	)
	views = {}
	for log in logs:
		views.setdefault(log["reference_name"], []).append((get_fullname(log["viewed_by"]), log["creation"]))
	return views


def _fetch_breakdowns(values):
	return _sql(
		"""
        SELECT name, breakdown_start_datetime, downtime_type, breakdown_hours, breakdown_reason,
            failure_classification, open_closed
        FROM `tabPlant Breakdown or Maintenance`
        WHERE asset_name = %(asset)s AND docstatus < 2
            AND breakdown_start_datetime BETWEEN %(start_dt)s AND %(end_dt)s
        """,
		values,
	)


def _fetch_last_service(values):
	rows = _sql(
		"""
        SELECT name, breakdown_start_datetime, breakdown_reason, breakdown_hours
        FROM `tabPlant Breakdown or Maintenance`
        WHERE asset_name = %(asset)s AND docstatus < 2 AND downtime_type = 'Planned Maintenance'
            AND breakdown_start_datetime <= %(end_dt)s
        ORDER BY breakdown_start_datetime DESC
        LIMIT 1
        """,
		values,
	)
	return rows[0] if rows else None


def _fetch_oil_samples(values):
	return _sql(
		"""
        SELECT name, component, sampledate, status, actiontext, creation
        FROM `tabWearCheck Results`
        WHERE asset = %(asset)s AND sampledate BETWEEN %(oil_start)s AND %(end)s
        ORDER BY sampledate DESC
        """,
		{**values, "oil_start": values["end"] - timedelta(days=OIL_LOOKBACK_DAYS)},
	)


def _fetch_deviations(values):
	return _sql(
		"""
        SELECT name, report_datetime, deviation_details, operating_status, creation
        FROM `tabPre Use Deviation`
        WHERE fleet_number = %(asset)s AND action_status = 'Open' AND report_datetime <= %(end_dt)s
        ORDER BY report_datetime DESC
        """,
		values,
	)


# ---------------------------------------------------------------------------
# Rules (no database calls below this line)
# ---------------------------------------------------------------------------


def build_rows(data, filters):
	today = filters["today"]
	rows = []
	rows += shift_rows(data, filters["from_date"], today)
	rows += idle_rows(data.get("bell_counters"))
	faults, hidden = fault_rows(data.get("faults") or [], filters["iot_threshold"])
	rows += faults
	if hidden:
		rows.append(
			_row(
				SECTION_IOT,
				_("More fault codes"),
				str(hidden),
				"",
				_("Not shown; narrow the dates or raise the IoT faults filter"),
				"Low",
				"Bell Equipment Fault Codes",
			)
		)
	rows += breakdown_rows(data.get("breakdowns") or [], data.get("last_service"))
	rows += status_rows(data.get("pre_use"), data.get("breakdowns") or [])
	rows += oil_rows(data.get("oil_samples") or [])
	rows += deviation_rows(data.get("deviations") or [])
	return attach_links(rows, data.get("asset"), filters["from_date"], filters["to_date"])


def shift_map(pre_use_rows):
	"""Pre-Use rows keyed by (date, shift); a later sheet for the same shift wins."""
	shifts = {}
	for row in pre_use_rows or []:
		key = _shift_key(row)
		start = _float(row.get("eng_hrs_start"))
		end = _float(row.get("eng_hrs_end"))
		shifts[key] = {
			"start": start,
			"end": end,
			"hours": _float(row.get("working_hours")) or max(0.0, end - start),
			"status": row.get("status") or "",
		}
	return shifts


def shift_rows(data, from_date, today):
	pre_use = data.get("pre_use")
	if pre_use is None:
		return []
	shifts = shift_map(pre_use)
	if not shifts:
		if from_date >= today:
			return []
		return [
			_row(
				SECTION_SHIFT,
				_("Pre-Use sheet"),
				"0",
				_("shifts"),
				_("Machine not on any Pre-Use sheet in this period"),
				"Data issue",
				"Pre-use Assets",
			)
		]
	closed = {key: shift for key, shift in shifts.items() if _before(key[0], today)}
	rows = []
	slots = data.get("productive_slots")
	if data.get("asset_category") in PRODUCTION_CATEGORIES and slots is not None:
		rows.append(unproductive_row(closed, slots))
	diesel = [entry for entry in (data.get("diesel") or []) if _before(_date(entry.get("shift_date")), today)]
	if diesel:
		rows.append(diesel_row(closed, diesel, data.get("burn_rate"), data.get("item_name")))
		meter = meter_row(closed, diesel)
		if meter:
			rows.append(meter)
	lost = data.get("lost_hours")
	if lost:
		rows.append(lost_hours_row(lost, today))
	return [row for row in rows if row]


def unproductive_row(shifts, slots_by_key):
	source = "Pre-use Assets, Hourly Production"
	counted = {key: s for key, s in shifts.items() if key[1] in HOURLY_SHIFTS and s["hours"] > 0}
	skipped = sum(1 for key, s in shifts.items() if key[1] not in HOURLY_SHIFTS and s["hours"] > 0)
	if not counted:
		return None
	unaccounted = {key: max(0.0, s["hours"] - len(slots_by_key.get(key, ()))) for key, s in counted.items()}
	total_hours = sum(s["hours"] for s in counted.values())
	total = sum(unaccounted.values())
	pct = 100 * total / total_hours
	severity = _grade(pct, THRESHOLDS["unproductive_watch_pct"], THRESHOLDS["unproductive_high_pct"])
	parts = [_("{0} of hours worked").format(_pct(pct))]
	worst = max(unaccounted, key=lambda key: (unaccounted[key], key))
	if unaccounted[worst] > 0:
		parts.append(_("worst {0}, {1}").format(_shift_label(worst), _hours(unaccounted[worst])))
	if skipped:
		parts.append(_("{0} Morning/Afternoon shifts not counted").format(skipped))
	reference = _("{0} worked").format(_hours(total_hours))
	row = _row(
		SECTION_SHIFT, _("Unproductive hours"), _hours(total), reference, "; ".join(parts), severity, source
	)
	return _ref(row, shift=worst if unaccounted[worst] > 0 else None)


def diesel_row(shifts, entries, rate, model):
	source = "Daily Diesel Entries, OEM Diesel Burn Rate"
	litres = sum(_float(entry.get("litres_issued")) for entry in entries)
	hours = sum(s["hours"] for s in shifts.values())
	if not rate:
		detail = _("No OEM burn rate for {0}").format(model or _("this model"))
		return _row(SECTION_SHIFT, _("Diesel vs benchmark"), _litres(litres), "—", detail, "No data", source)
	if hours <= 0:
		detail = _("No hours on the Pre-Use sheets")
		return _row(SECTION_SHIFT, _("Diesel vs benchmark"), _litres(litres), "—", detail, "No data", source)
	expected = _float(rate) * hours
	variance = litres - expected
	pct = 100 * variance / expected
	severity = _grade(pct, THRESHOLDS["diesel_watch_pct"], THRESHOLDS["diesel_high_pct"])
	detail = _("{0} ({1}); {2} L/h x {3}").format(
		_signed_litres(variance), _signed_pct(pct), _number(rate), _hours(hours)
	)
	return _row(
		SECTION_SHIFT, _("Diesel vs benchmark"), _litres(litres), _litres(expected), detail, severity, source
	)


def meter_row(shifts, entries):
	source = "Pre-use Assets, Daily Diesel Entries"
	checked, outside = 0, []
	for entry in entries:
		reading = _float(entry.get("hours_km"))
		shift = shifts.get(_shift_key(entry))
		if not reading or not shift or not shift["end"]:
			continue
		checked += 1
		low = (shift["start"] or shift["end"]) - 1
		if not low <= reading <= shift["end"] + 1:
			outside.append((_shift_key(entry), reading))
	if not checked:
		return None
	reference = _("{0} checked").format(checked)
	if not outside:
		detail = _("All refuel readings within the Pre-Use readings")
		return _row(SECTION_SHIFT, _("Meter readings"), "0", reference, detail, "OK", source)
	outside.sort()
	detail = "; ".join("{0}: {1}".format(_shift_label(key), _number(reading)) for key, reading in outside[:3])
	row = _row(
		SECTION_SHIFT,
		_("Meter readings out of range"),
		str(len(outside)),
		reference,
		detail,
		"Data issue",
		source,
	)
	return _ref(row, shift=outside[0][0])


def lost_hours_row(records, today):
	by_shift = Counter()
	plant = absent = 0.0
	for record in records:
		plant_hours = _float(record.get("plant_specific"))
		absent_hours = _float(record.get("absenteeism"))
		plant += plant_hours
		absent += absent_hours
		key = _shift_key(record)
		if _before(key[0], today):
			by_shift[key] += plant_hours + absent_hours
	total = plant + absent
	parts = [_("Plant-specific {0}, absenteeism {1}").format(_hours(plant), _hours(absent))]
	worst = None
	if by_shift and max(by_shift.values()) > 0:
		worst = max(by_shift, key=lambda key: (by_shift[key], key))
		parts.append(_("worst {0}, {1}").format(_shift_label(worst), _hours(by_shift[worst])))
	severity = "Watch" if sum(by_shift.values()) > 0 else "OK"
	row = _row(
		SECTION_SHIFT,
		_("Lost hours"),
		_hours(total),
		"0 h",
		"; ".join(parts),
		severity,
		"Daily Lost Hours Assets",
	)
	return _ref(row, shift=worst)


def idle_rows(counters):
	if not counters:
		return []
	idle = _float(counters.get("idle_max")) - _float(counters.get("idle_min"))
	hours = _float(counters.get("hours_max")) - _float(counters.get("hours_min"))
	if hours <= 0 or idle < 0:
		return []
	pct = 100 * idle / hours
	severity = _grade(pct, THRESHOLDS["idle_watch_pct"], THRESHOLDS["idle_high_pct"])
	detail = _("{0} of {1} engine hours").format(_pct(pct), _hours(hours))
	reference = "≤ {0}%".format(THRESHOLDS["idle_watch_pct"])
	return [_row(SECTION_IOT, _("Idle time"), _hours(idle), reference, detail, severity, "Bell Results")]


def normalize_bell_severity(value):
	value = str(value or "").strip().rstrip("!").lower()
	return {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}.get(value, "Unrated")


def fault_rows(events, threshold):
	"""One row per fault code. Returns (rows, number of codes left out by MAX_IOT_ROWS)."""
	groups = {}
	for event in events:
		code = str(event.get("fault_code") or "").strip() or "?"
		group = groups.setdefault(
			code,
			{"count": 0, "severity": "Unrated", "first": None, "last": None, "description": "", "source": ""},
		)
		group["count"] += 1
		severity = "Unrated" if code in NOT_A_FAULT_CODES else normalize_bell_severity(event.get("severity"))
		if SEVERITY_RANK[severity] > SEVERITY_RANK[group["severity"]]:
			group["severity"] = severity
		when = _datetime(event.get("occurred_at"))
		if when and (group["first"] is None or when < group["first"]):
			group["first"] = when
		if when and (group["last"] is None or when > group["last"]):
			group["last"] = when
			group["description"] = event.get("description") or group["description"]
			group["source"] = event.get("fault_source") or group["source"]
	kept = [
		(code, group)
		for code, group in groups.items()
		if SEVERITY_RANK[group["severity"]] >= threshold or code in OPERATOR_EVENT_CODES
	]
	kept.sort(key=lambda item: (-SEVERITY_RANK[item[1]["severity"]], -item[1]["count"], item[0]))
	rows = []
	for code, group in kept[:MAX_IOT_ROWS]:
		name = OPERATOR_EVENT_CODES.get(code) or _shorten(group["description"], 60) or code
		parts = [" ".join(part for part in (group["source"], code) if part)]
		if group["last"]:
			parts.append(_("last {0}").format(group["last"].strftime("%d %b")))
		if code in NOT_A_FAULT_CODES:
			parts.append(_(NOT_A_FAULT_CODES[code]))
		detail = " · ".join(parts)
		row = _row(
			SECTION_IOT,
			name,
			str(group["count"]),
			"0",
			detail,
			group["severity"],
			"Bell Equipment Fault Codes",
		)
		row["fault_code"] = code
		row["fault_first"] = group["first"].isoformat(sep=" ") if group["first"] else ""
		row["fault_last"] = group["last"].isoformat(sep=" ") if group["last"] else ""
		rows.append(_ref(row, fault_code=code))
	return rows, max(0, len(kept) - MAX_IOT_ROWS)


def attach_tickets(rows, tickets, closers=None):
	"""Give each fault row its latest ticket (tickets come newest first). A ticket closed before
	the fault was last seen no longer counts, so the fault can be ticketed again.

	Each fault row also gets fault_since: when it last became unattended, which is its first
	occurrence in the period, or the close of a ticket it came back after."""
	closers = closers or {}
	latest = {}
	for ticket in tickets:
		latest.setdefault(str(ticket.get("fault_code") or "").strip(), ticket)
	for row in rows:
		if not row.get("fault_code"):
			continue
		row["fault_since"] = row.get("fault_first") or ""
		ticket = latest.get(row["fault_code"])
		if not ticket:
			continue
		closed = _datetime(ticket.get("end_time"))
		last = _datetime(row.get("fault_last"))
		if ticket.get("status") == "Closed" and closed and last and closed < last:
			first = _datetime(row.get("fault_first"))
			row["fault_since"] = max(closed, first).isoformat(sep=" ") if first else closed.isoformat(sep=" ")
			continue
		row.update(
			{
				"ticket": ticket["name"],
				"ticket_status": ticket.get("status") or "Open",
				"ticket_priority": ticket.get("priority") or "",
				"ticket_assigned_to": ticket.get("artisan_fullname") or "",
				"ticket_action": ticket.get("description_of_work_done") or "",
				"ticket_opened_by": ticket.get("opened_by") or "",
				"ticket_opened_at": _iso(ticket.get("creation")),
				"ticket_closed_by": closers.get(ticket["name"], ""),
				"ticket_closed_at": _iso(closed),
				"ticket_url": "/app/{0}/{1}".format(
					_slug(TICKET_DOCTYPE), quote(str(ticket["name"]), safe="")
				),
			}
		)
	return rows


def attach_dismissals(rows, dismissals):
	"""Mark the fault rows dismissed since they last came in (dismissed: by, on, note). A fault
	that came in again after its dismissal is unattended again from the dismissal on."""
	for row in rows:
		found = dismissals.get(row.get("fault_code") or "")
		if not found:
			continue
		settled = _datetime(found.get("settled_on"))
		last = _datetime(row.get("fault_last"))
		if settled and last and last > settled:
			since = _datetime(row.get("fault_since"))
			if since is None or since < settled:
				row["fault_since"] = settled.isoformat(sep=" ")
			continue
		row["dismissed"] = {
			"by": found.get("settled_by_name") or "",
			"on": _iso(settled),
			"note": found.get("note") or "",
		}
	return rows


def drop_old_faults(rows, to_date, today):
	"""Faults over FAULT_MAX_AGE_DAYS old at the end of the report's period are marked old: they don't
	count toward the risk. Those that old today lose their fault code: no card and not unattended.
	One with an open ticket stays as it is until the ticket is closed."""
	for row in rows:
		last = _date(row.get("fault_last"))
		if not last or row.get("ticket_status") == "Open":
			continue
		if (to_date - last).days > FAULT_MAX_AGE_DAYS:
			row["old"] = True
		if (today - last).days > FAULT_MAX_AGE_DAYS:
			row.pop("fault_code", None)
			row.pop("fault_since", None)
	return rows


def is_handled(row):
	"""A fault dismissed, or with its ticket closed, since it last came in: it no longer counts."""
	return bool(row.get("dismissed")) or row.get("ticket_status") == "Closed"


def is_unattended(row):
	"""A High or Critical fault code that isn't handled: not dismissed, and no ticket or its
	ticket is still open."""
	return bool(row.get("fault_code")) and row.get("severity") in TICKET_SEVERITIES and not is_handled(row)


def seen_since(rows):
	"""Earliest time an unattended fault became unattended, or None: how far back to read views."""
	times = [_datetime(row.get("fault_since")) for row in rows if is_unattended(row)]
	times = [when for when in times if when]
	return min(times) if times else None


def attach_seen(rows, views):
	"""Give each unattended fault row seen_by: who opened the machine since the fault became
	unattended, each person once at their latest view, oldest first. views: [(name, when)]."""
	for row in rows:
		if not is_unattended(row):
			continue
		since = _datetime(row.get("fault_since"))
		latest = {}
		for name, when in views:
			when = _datetime(when)
			if since is None or when >= since:
				latest[name] = when
		row["seen_by"] = [
			{"by": name, "at": _iso(when)} for name, when in sorted(latest.items(), key=lambda item: item[1])
		]
	return rows


def breakdown_rows(records, last_service):
	source = "Plant Breakdown or Maintenance"
	breakdowns = [r for r in records if (r.get("downtime_type") or "") == "Breakdown"]
	rows = []
	hours = sum(_float(r.get("breakdown_hours")) for r in breakdowns)
	classes = Counter((r.get("failure_classification") or _("Unclassified")) for r in breakdowns)
	if not breakdowns:
		rows.append(
			_row(SECTION_CONDITION, _("Breakdowns"), "0", "0 h", _("No breakdowns logged"), "OK", source)
		)
	else:
		if len(breakdowns) >= THRESHOLDS["breakdown_high"] or hours >= THRESHOLDS["breakdown_hours_high"]:
			severity = "High"
		elif len(breakdowns) >= THRESHOLDS["breakdown_watch"]:
			severity = "Watch"
		else:
			severity = "OK"
		detail = " · ".join("{0} {1}".format(name, count) for name, count in classes.most_common(4))
		rows.append(
			_row(
				SECTION_CONDITION,
				_("Breakdowns"),
				str(len(breakdowns)),
				_hours(hours),
				detail,
				severity,
				source,
			)
		)
	for record in sorted(
		breakdowns, key=lambda r: _datetime(r.get("breakdown_start_datetime")) or datetime.min
	):
		if str(record.get("open_closed") or "").strip().lower() == "open":
			started = _datetime(record.get("breakdown_start_datetime"))
			row = _row(
				SECTION_CONDITION,
				_("Open breakdown"),
				started.strftime("%d %b %H:%M") if started else "—",
				"",
				_shorten(record.get("breakdown_reason"), 80),
				"High",
				source,
			)
			rows.append(_ref(row, name=record.get("name")))
	for name, count in classes.most_common():
		if name == _("Unclassified") or count < THRESHOLDS["repeat_count"]:
			continue
		same = sorted(
			(r for r in breakdowns if (r.get("failure_classification") or "") == name),
			key=lambda r: _datetime(r.get("breakdown_start_datetime")) or datetime.min,
		)
		severity = "High" if _clustered(same) else "Watch"
		row = _row(
			SECTION_CONDITION,
			_("Repeat failure: {0}").format(name),
			str(count),
			_hours(sum(_float(r.get("breakdown_hours")) for r in same)),
			_("Latest: {0}").format(_shorten(same[-1].get("breakdown_reason"), 70)),
			severity,
			source,
		)
		rows.append(_ref(row, failure_classification=name))
	if last_service:
		when = _datetime(last_service.get("breakdown_start_datetime"))
		row = _row(
			SECTION_CONDITION,
			_("Last planned maintenance"),
			when.strftime("%d %b %Y") if when else "—",
			_hours(_float(last_service.get("breakdown_hours"))),
			_shorten(last_service.get("breakdown_reason"), 80),
			"OK",
			source,
		)
		rows.append(_ref(row, name=last_service.get("name")))
	else:
		row = _row(
			SECTION_CONDITION, _("Last planned maintenance"), "—", "", _("None logged"), "No data", source
		)
		rows.append(_ref(row, downtime_type="Planned Maintenance"))
	return rows


def _clustered(records):
	"""True when repeat_count breakdowns started within repeat_within_hours of each other."""
	starts = [_datetime(r.get("breakdown_start_datetime")) for r in records]
	starts = [s for s in starts if s]
	size = THRESHOLDS["repeat_count"]
	span = timedelta(hours=THRESHOLDS["repeat_within_hours"])
	return any(starts[i + size - 1] - starts[i] <= span for i in range(len(starts) - size + 1))


def status_rows(pre_use_rows, records):
	if pre_use_rows is None:
		return []
	shifts = shift_map(pre_use_rows)
	if not shifts:
		return []
	labels = Counter(shift["status"].lower() for shift in shifts.values())
	production = sum(n for label, n in labels.items() if "production" in label)
	breakdown = sum(n for label, n in labels.items() if "breakdown" in label)
	standing = sum(n for label, n in labels.items() if "standing" in label)
	logged = sum(1 for r in records if (r.get("downtime_type") or "") == "Breakdown")
	detail = _("Production {0} · Breakdown {1} · Standing {2}").format(production, breakdown, standing)
	severity = "OK"
	if not breakdown and logged:
		severity = "Data issue"
		detail = _("No breakdown shifts on Pre-Use, but {0} breakdowns logged").format(logged)
	return [
		_row(
			SECTION_CONDITION,
			_("Pre-Use status split"),
			"{0}/{1}".format(production, len(shifts)),
			_("shifts in production"),
			detail,
			severity,
			"Pre-use Assets",
		)
	]


def oil_rows(samples):
	"""The latest sample of each component that isn't normal, as a fault that can be ticketed. It
	came in when WearCheck's result did, days after the sample was taken: a bad result that arrives
	after a dismissal or a closed ticket is a new one, whatever its sample date."""
	source = "WearCheck Results"
	if not samples:
		return [
			_row(
				SECTION_CONDITION,
				_("Oil analysis"),
				"—",
				"",
				_("No samples in the last year"),
				"No data",
				source,
			)
		]
	latest = {}
	for sample in samples:
		component = str(sample.get("component") or "?").strip().upper()
		when = _date(sample.get("sampledate"))
		if component not in latest or (
			when and when > (_date(latest[component].get("sampledate")) or date.min)
		):
			latest[component] = sample
	flagged = []
	for component, sample in sorted(latest.items()):
		status = int(_float(sample.get("status")))
		severity = WEARCHECK_STATUS.get(status, "Unrated")
		if severity == "OK":
			continue
		when = _date(sample.get("sampledate"))
		taken = when.strftime("%d %b %Y") if when else "?"
		row = _row(
			SECTION_CONDITION,
			_("Oil: {0}").format(component.title()),
			_("Status {0}").format(status),
			"",
			_("taken {0} · {1}").format(taken, _shorten(sample.get("actiontext"), 90)),
			severity,
			source,
		)
		received = _datetime(sample.get("creation")) or _datetime(sample.get("sampledate"))
		row["fault_code"] = OIL_CODE.format(component)
		row["fault_first"] = row["fault_last"] = received.isoformat(sep=" ") if received else ""
		row["ticket_text"] = _("{0}\nSample {1} of {2}, status {3}: {4}").format(
			row["indicator"],
			sample.get("name") or "?",
			taken,
			status,
			_shorten(sample.get("actiontext"), 1000),
		)
		flagged.append(_ref(row, name=sample.get("name")))
	if flagged:
		flagged.sort(key=lambda row: -SEVERITY_RANK[row["severity"]])
		return flagged
	detail = _("Latest sample normal for every component")
	return [
		_row(SECTION_CONDITION, _("Oil analysis"), str(len(latest)), _("components"), detail, "OK", source)
	]


def deviation_rows(deviations):
	"""One row per open Pre-Use deviation. Closing the deviation itself also takes it off."""
	source = "Pre Use Deviation"
	if not deviations:
		return [
			_row(SECTION_CONDITION, _("Pre-Use deviations"), "0", "", _("None open"), "OK", source),
		]
	rows = []
	for deviation in deviations:
		details = _shorten(deviation.get("deviation_details"), 1000).lstrip("- ")
		status = deviation.get("operating_status") or ""
		when = _datetime(deviation.get("report_datetime"))
		reported = when.strftime("%d %b %Y") if when else "?"
		row = _row(
			SECTION_CONDITION,
			_("Deviation: {0}").format(_shorten(details, 50)),
			status or "—",
			"",
			_("reported {0} · {1}").format(reported, status or _("no operating status")),
			DEVIATION_SEVERITY.get(status, "Low"),
			source,
		)
		received = _datetime(deviation.get("creation")) or when
		row["fault_code"] = DEVIATION_CODE.format(deviation.get("name"))
		row["fault_first"] = row["fault_last"] = received.isoformat(sep=" ") if received else ""
		row["ticket_text"] = _("Pre-Use deviation reported {0} ({1}): {2}").format(
			reported, status or _("no operating status"), details
		)
		rows.append(_ref(row, name=deviation.get("name")))
	rows.sort(key=lambda row: -SEVERITY_RANK[row["severity"]])
	return rows


def risk_level(rows):
	"""Worst IoT or Condition finding; Shifts rows and handled or old faults don't count."""
	ranked = [
		row["severity"]
		for row in rows
		if row.get("section") in RISK_SECTIONS
		and row["severity"] not in ("No data", "Unrated")
		and not is_handled(row)
		and not row.get("old")
	]
	if not ranked:
		return "No data"
	worst = max(ranked, key=lambda label: SEVERITY_RANK[label])
	return {"Watch": "Medium", "Data issue": "Low"}.get(worst, worst)


def build_summary(rows, data, filters):
	risk = risk_level(rows)
	period = "{0:%d %b} - {1:%d %b}".format(filters["from_date"], filters["to_date"])
	breakdowns = [r for r in (data.get("breakdowns") or []) if (r.get("downtime_type") or "") == "Breakdown"]
	breakdown_hours = sum(_float(r.get("breakdown_hours")) for r in breakdowns)
	faults = data.get("faults") or []
	critical = sum(1 for f in faults if normalize_bell_severity(f.get("severity")) == "Critical")
	smr_value, smr_source = smr(data)
	return [
		{
			"label": _("Machine"),
			"value": " · ".join(part for part in (data.get("asset"), data.get("item_name")) if part),
			"datatype": "Data",
			"indicator": "Blue",
		},
		{
			"label": _("SMR ({0})").format(smr_source) if smr_source else _("SMR"),
			"value": _hours(smr_value) if smr_value else "—",
			"datatype": "Data",
		},
		{
			"label": _("Risk level"),
			"value": risk,
			"datatype": "Data",
			"indicator": SUMMARY_INDICATOR.get(risk, "Grey"),
		},
		{
			"label": _("Breakdown hours ({0})").format(period),
			"value": _hours(breakdown_hours),
			"datatype": "Data",
			"indicator": "Orange" if breakdown_hours else "Green",
		},
		{
			"label": _("IoT events ({0})").format(period),
			"value": _("{0} · {1} critical").format(len(faults), critical),
			"datatype": "Data",
			"indicator": "Red" if critical else "Grey",
		},
	]


def smr(data):
	"""Latest hour meter: Bell when available, else the latest Pre-Use end reading in the period."""
	if data.get("bell_hours"):
		return _float(data["bell_hours"]), "Bell"
	shifts = shift_map(data.get("pre_use"))
	readings = [(key, shift["end"]) for key, shift in shifts.items() if shift["end"] > 0]
	if readings:
		return max(readings)[1], "Pre-Use"
	return None, None


# ---------------------------------------------------------------------------
# Links to the source records
# ---------------------------------------------------------------------------

# Where each source opens: list doctype, asset field, date field and extra list filters.
# Child-table sources open their parent sheets, since a list view can't show child rows.
SOURCE_LISTS = {
	"Bell Equipment Fault Codes": (
		"Bell Equipment Fault Codes",
		"asset",
		"occurred_at",
		{"record_type": "Fault Event"},
	),
	"Bell Results": ("Bell Results", "asset", "fleet_snapshot_timestamp", {}),
	"Plant Breakdown or Maintenance": (
		"Plant Breakdown or Maintenance",
		"asset_name",
		"breakdown_start_datetime",
		{},
	),
	"WearCheck Results": ("WearCheck Results", "asset", "sampledate", {}),
	"Pre Use Deviation": ("Pre Use Deviation", "fleet_number", "report_datetime", {"action_status": "Open"}),
	"Pre-use Assets, Hourly Production": ("Hourly Production", None, "prod_date", {}),
	"Daily Diesel Entries, OEM Diesel Burn Rate": ("Daily Diesel Sheet", None, "daily_sheet_date", {}),
	"Pre-use Assets, Daily Diesel Entries": ("Daily Diesel Sheet", None, "daily_sheet_date", {}),
	"Daily Lost Hours Assets": ("Daily Lost Hours Recon", None, "shift_date", {}),
	"Pre-use Assets": ("Pre-Use Hours", None, "shift_date", {}),
}


def attach_links(rows, asset, from_date, to_date):
	for row in rows:
		row["source_url"] = source_url(row, asset, from_date, to_date)
		row.pop("ref", None)
	return rows


def source_url(row, asset, from_date, to_date):
	ref = row.get("ref") or {}
	target = SOURCE_LISTS.get(row.get("source"))
	if not target:
		return ""
	doctype, asset_field, date_field, extra = target
	if ref.get("name"):
		return "/app/{0}/{1}".format(_slug(doctype), quote(str(ref["name"]), safe=""))
	filters = dict(extra)
	if asset_field and asset:
		filters[asset_field] = asset
	shift = ref.get("shift")
	if shift and shift[0]:
		filters[date_field] = shift[0].isoformat()
		if shift[1]:
			filters["shift"] = shift[1]
	else:
		start = from_date - timedelta(days=OIL_LOOKBACK_DAYS) if doctype == "WearCheck Results" else from_date
		filters[date_field] = ["Between", [start.isoformat(), to_date.isoformat()]]
	for key, value in ref.items():
		if key not in ("name", "shift"):
			filters[key] = value
	if doctype == "Plant Breakdown or Maintenance":
		filters.setdefault("downtime_type", "Breakdown")
	query = {key: json.dumps(value) if isinstance(value, list) else value for key, value in filters.items()}
	return "/app/{0}?{1}".format(_slug(doctype), urlencode(query))


def _slug(doctype):
	return doctype.lower().replace(" ", "-")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _ref(row, **values):
	"""Remember what a row points at, for attach_links; None values are dropped."""
	row["ref"] = {key: value for key, value in values.items() if value is not None}
	return row


def _row(section, indicator, value, reference, detail, severity, source):
	return {
		"section": section,
		"indicator": indicator,
		"value": value,
		"reference": reference,
		"detail": detail or "",
		"severity": severity,
		"source": source,
	}


def _shift_key(row):
	return (_date(row.get("shift_date")), str(row.get("shift") or ""))


def _shift_label(key):
	day, shift = key
	return "{0:%d %b} {1}".format(day, shift).strip() if day else shift


def _before(day, today):
	return day is not None and day < today


def _grade(pct, watch, high):
	if abs(pct) > high:
		return "High"
	if abs(pct) > watch:
		return "Watch"
	return "OK"


def _float(value):
	try:
		return float(str(value).replace(",", "").strip()) if value not in (None, "") else 0.0
	except ValueError:
		return 0.0


def _date(value):
	if value in (None, ""):
		return None
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	return date.fromisoformat(str(value)[:10])


def _iso(value):
	when = _datetime(value)
	return when.isoformat(sep=" ", timespec="seconds") if when else ""


def _datetime(value):
	if value in (None, ""):
		return None
	if isinstance(value, datetime):
		return value
	if isinstance(value, date):
		return datetime.combine(value, datetime.min.time())
	return datetime.fromisoformat(str(value).split(".")[0])


def _shorten(value, limit):
	text = " ".join(str(value or "").split())
	return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _number(value):
	value = _float(value)
	return "{0:,.0f}".format(value) if value == int(value) else "{0:,.1f}".format(value)


def _hours(value):
	return "{0:,.1f} h".format(value)


def _litres(value):
	return "{0:,.0f} L".format(value)


def _signed_litres(value):
	return "{0:+,.0f} L".format(value)


def _pct(value):
	return "{0:.0f}%".format(value)


def _signed_pct(value):
	return "{0:+.1f}%".format(value)
