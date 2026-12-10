# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Machine Report: one machine's last shift, IoT faults and condition on one page.

Engineering data (Bell fault codes and hours, breakdowns, WearCheck) always loads.
The last-shift rows read is_production tables (Pre-Use, diesel, hourly production,
lost hours) and are left out when a table isn't installed.

Everything below "Rules" works on plain dicts without database calls, so the
tests run without a bench.
"""

import html
from collections import Counter
from datetime import date, datetime, timedelta

import frappe
from frappe import _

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
MIN_SEVERITIES = ("Low", "Medium", "High", "Critical")
SHIFTS = ("Day", "Night", "Morning", "Afternoon")
WEARCHECK_STATUS = {0: "OK", 1: "Low", 2: "Medium", 3: "High", 4: "Critical"}
# Bell events about how the machine is driven; shown even when Bell leaves them unrated.
OPERATOR_EVENT_CODES = {
	"18028.31": "Excessive idle",
	"18031.31": "Over rated payload",
	"18032.31": "Harsh braking",
	"18036.31": "Park brake burnout",
	"18043.31": "Turbo spin-down interrupted",
}
PRODUCTION_CATEGORIES = {"ADT", "Dozer", "Excavator", "Loader", "RDT", "FEL"}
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
SECTION_SHIFT = "Last shift"
SECTION_IOT = "IoT"
SECTION_CONDITION = "Condition"


def execute(filters=None):
	filters = clean_filters(filters)
	data = fetch_machine_data(filters)
	rows = build_rows(data, filters)
	return get_columns(), rows, build_message(rows), None, build_summary(rows, data, filters)


def get_columns():
	return [
		{"fieldname": "section", "label": _("Section"), "fieldtype": "Data", "width": 110},
		{"fieldname": "indicator", "label": _("Indicator"), "fieldtype": "Data", "width": 240},
		{"fieldname": "value", "label": _("Value"), "fieldtype": "Data", "width": 100},
		{"fieldname": "reference", "label": _("Reference"), "fieldtype": "Data", "width": 120},
		{"fieldname": "detail", "label": _("Detail"), "fieldtype": "Data", "width": 300},
		{"fieldname": "severity", "label": _("Severity"), "fieldtype": "Data", "width": 110},
		{"fieldname": "source", "label": _("Read from"), "fieldtype": "Data", "width": 230},
	]


def clean_filters(filters=None):
	filters = dict(filters or {})
	asset = str(filters.get("asset") or "").strip()
	if not asset:
		frappe.throw(_("Select an asset."))
	shift = str(filters.get("shift") or "Day")
	if shift not in SHIFTS:
		frappe.throw(_("Invalid shift."))
	min_severity = str(filters.get("min_severity") or "Medium")
	if min_severity not in MIN_SEVERITIES:
		frappe.throw(_("Invalid minimum severity."))
	window_days = int(filters.get("window_days") or 30)
	if not 1 <= window_days <= 365:
		frappe.throw(_("Window must be between 1 and 365 days."))
	shift_date = _date(filters.get("shift_date")) or date.today()
	return {
		"asset": asset,
		"shift_date": shift_date,
		"shift": shift,
		"window_days": window_days,
		"window_start": shift_date - timedelta(days=window_days - 1),
		"min_severity": min_severity,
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
		"date": filters["shift_date"],
		"shift": filters["shift"],
		"start": filters["window_start"],
		"end": filters["shift_date"],
		"start_dt": datetime.combine(filters["window_start"], datetime.min.time()),
		"end_dt": datetime.combine(filters["shift_date"], datetime.max.time()),
	}
	model = info.get("item_name") or ""
	return {
		"asset": asset,
		"item_name": model,
		"asset_category": info.get("asset_category") or "",
		"location": info.get("location") or "",
		"smr": _fetch_smr(values),
		"pre_use": _fetch_pre_use_shift(values),
		"status_counts": _fetch_status_counts(values),
		"diesel": _fetch_diesel(values),
		"burn_rate": _fetch_burn_rate(model, values),
		"productive_slots": _fetch_productive_slots(values),
		"lost_hours": _fetch_lost_hours(values),
		"bell_counters": _fetch_bell_counters(values),
		"faults": _fetch_faults(values),
		"breakdowns": _fetch_breakdowns(values),
		"last_service": _fetch_last_service(values),
		"oil_samples": _fetch_oil_samples(values),
	}


def _has(*doctypes):
	return all(frappe.db.table_exists(doctype) for doctype in doctypes)


def _sql(query, values):
	return frappe.db.sql(query, values, as_dict=True)


def _fetch_smr(values):
	if _has("Bell Operating Hours Reading"):
		rows = _sql(
			"""
            SELECT operating_hours, source_measurement_timestamp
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
		if rows:
			return {"hours": rows[0].operating_hours, "source": "Bell"}
	if _has("Pre-use Assets", "Pre-Use Hours"):
		rows = _sql(
			"""
            SELECT a.eng_hrs_end
            FROM `tabPre-use Assets` a
            JOIN `tabPre-Use Hours` p ON p.name = a.parent
            WHERE a.asset_name = %(asset)s AND p.docstatus < 2 AND a.eng_hrs_end > 0
                AND p.shift_date <= %(end)s
            ORDER BY p.shift_date DESC, p.modified DESC
            LIMIT 1
            """,
			values,
		)
		if rows:
			return {"hours": rows[0].eng_hrs_end, "source": "Pre-Use"}
	return None


def _fetch_pre_use_shift(values):
	if not _has("Pre-use Assets", "Pre-Use Hours", "Pre-Use Status"):
		return None
	rows = _sql(
		"""
        SELECT a.eng_hrs_start, a.eng_hrs_end, a.working_hours, a.employee,
            a.employee_full_name, s.pre_use_avail_status AS status
        FROM `tabPre-use Assets` a
        JOIN `tabPre-Use Hours` p ON p.name = a.parent
        LEFT JOIN `tabPre-Use Status` s ON s.name = a.pre_use_avail_status
        WHERE a.asset_name = %(asset)s AND p.shift_date = %(date)s AND p.shift = %(shift)s
            AND p.docstatus < 2
        ORDER BY p.modified DESC
        LIMIT 1
        """,
		values,
	)
	return rows[0] if rows else {}


def _fetch_status_counts(values):
	if not _has("Pre-use Assets", "Pre-Use Hours", "Pre-Use Status"):
		return None
	rows = _sql(
		"""
        SELECT s.pre_use_avail_status AS status, COUNT(*) AS shifts
        FROM `tabPre-use Assets` a
        JOIN `tabPre-Use Hours` p ON p.name = a.parent
        LEFT JOIN `tabPre-Use Status` s ON s.name = a.pre_use_avail_status
        WHERE a.asset_name = %(asset)s AND p.docstatus < 2
            AND p.shift_date BETWEEN %(start)s AND %(end)s
        GROUP BY s.pre_use_avail_status
        """,
		values,
	)
	return {row.status or "": row.shifts for row in rows}


def _fetch_diesel(values):
	if not _has("Daily Diesel Entries", "Daily Diesel Sheet"):
		return None
	return _sql(
		"""
        SELECT e.litres_issued, e.hours_km, e.time_issued
        FROM `tabDaily Diesel Entries` e
        JOIN `tabDaily Diesel Sheet` s ON s.name = e.parent
        WHERE e.asset_name = %(asset)s AND s.daily_sheet_date = %(date)s AND s.shift = %(shift)s
            AND s.docstatus < 2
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
            AND (effective_from IS NULL OR effective_from <= %(date)s)
        ORDER BY effective_from DESC
        LIMIT 1
        """,
		{**values, "model": model},
	)
	return rows[0].burn_rate_lph if rows else None


def _fetch_productive_slots(values):
	"""Hour slots of this shift with loads or dozing logged for the asset."""
	if values["shift"] not in ("Day", "Night"):
		return None
	if not _has("Hourly Production", "Truck Loads", "Dozer Production"):
		return None
	rows = _sql(
		"""
        SELECT h.shift_num_hour AS slot
        FROM `tabHourly Production` h
        JOIN `tabTruck Loads` t ON t.parent = h.name
        WHERE h.prod_date = %(date)s AND h.shift = %(shift)s AND t.loads > 0
            AND (t.asset_name_truck = %(asset)s OR t.asset_name_shoval = %(asset)s)
        UNION
        SELECT h.shift_num_hour AS slot
        FROM `tabHourly Production` h
        JOIN `tabDozer Production` d ON d.parent = h.name
        WHERE h.prod_date = %(date)s AND h.shift = %(shift)s AND d.asset_name = %(asset)s
            AND d.bcm_hour > 0
        """,
		values,
	)
	return len({row.slot for row in rows})


def _fetch_lost_hours(values):
	if not _has("Daily Lost Hours Assets", "Daily Lost Hours Recon"):
		return None
	rows = _sql(
		"""
        SELECT COUNT(*) AS rows_found,
            SUM(c.total_plant_specific_lost_hours) AS plant_specific,
            SUM(c.absenteeism_no_replacement_hours) AS absenteeism
        FROM `tabDaily Lost Hours Assets` c
        JOIN `tabDaily Lost Hours Recon` r ON r.name = c.parent
        WHERE c.asset_name = %(asset)s AND r.shift_date = %(date)s AND r.shift = %(shift)s
            AND r.docstatus < 2
        """,
		values,
	)
	return rows[0] if rows and rows[0].rows_found else None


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


def _fetch_breakdowns(values):
	return _sql(
		"""
        SELECT breakdown_start_datetime, downtime_type, breakdown_hours, breakdown_reason,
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
        SELECT breakdown_start_datetime, breakdown_reason, breakdown_hours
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
        SELECT component, sampledate, status, actiontext
        FROM `tabWearCheck Results`
        WHERE asset = %(asset)s AND sampledate BETWEEN %(oil_start)s AND %(end)s
        ORDER BY sampledate DESC
        """,
		{**values, "oil_start": values["end"] - timedelta(days=OIL_LOOKBACK_DAYS)},
	)


# ---------------------------------------------------------------------------
# Rules (no database calls below this line)
# ---------------------------------------------------------------------------


def build_rows(data, filters):
	rows = []
	rows += shift_rows(data)
	rows += idle_rows(data.get("bell_counters"), filters["window_days"])
	faults, hidden = fault_rows(data.get("faults") or [], filters["min_severity"])
	rows += faults
	if hidden:
		rows.append(
			_row(
				SECTION_IOT,
				_("More fault codes"),
				str(hidden),
				"",
				_("Not shown; raise the window or severity filter"),
				"Low",
				"Bell Equipment Fault Codes",
			)
		)
	rows += breakdown_rows(data.get("breakdowns") or [], data.get("last_service"))
	rows += status_rows(data.get("status_counts"), data.get("breakdowns") or [])
	rows += oil_rows(data.get("oil_samples") or [])
	return rows


def shift_rows(data):
	pre_use = data.get("pre_use")
	if pre_use is None:
		return []
	if not pre_use:
		return [
			_row(
				SECTION_SHIFT,
				_("Pre-Use sheet"),
				"—",
				"",
				_("Machine not on the Pre-Use sheet for this shift"),
				"Data issue",
				"Pre-use Assets",
			)
		]
	start = _float(pre_use.get("eng_hrs_start"))
	end = _float(pre_use.get("eng_hrs_end"))
	hours = _float(pre_use.get("working_hours")) or max(0.0, end - start)
	rows = []
	if data.get("asset_category") in PRODUCTION_CATEGORIES and data.get("productive_slots") is not None:
		rows.append(unproductive_row(hours, data["productive_slots"]))
	diesel = data.get("diesel")
	if diesel:
		litres = sum(_float(entry.get("litres_issued")) for entry in diesel)
		rows.append(diesel_row(litres, data.get("burn_rate"), hours, data.get("item_name")))
		readings = [_float(entry.get("hours_km")) for entry in diesel if _float(entry.get("hours_km"))]
		if readings and end:
			rows.append(meter_row(start, end, readings))
	if data.get("lost_hours"):
		rows.append(lost_hours_row(data["lost_hours"]))
	return rows


def unproductive_row(hours, productive_slots):
	source = "Pre-use Assets, Hourly Production"
	if hours <= 0:
		return _row(SECTION_SHIFT, _("Unproductive hours"), "—", "", _("No hours worked"), "No data", source)
	unaccounted = max(0.0, hours - productive_slots)
	pct = 100 * unaccounted / hours
	severity = _grade(pct, THRESHOLDS["unproductive_watch_pct"], THRESHOLDS["unproductive_high_pct"])
	detail = _("{0} of {1} worked, {2} hour slots with production").format(
		_pct(pct), _hours(hours), productive_slots
	)
	return _row(SECTION_SHIFT, _("Unproductive hours"), _hours(unaccounted), "0 h", detail, severity, source)


def diesel_row(litres, rate, hours, model):
	source = "Daily Diesel Entries, OEM Diesel Burn Rate"
	if not rate:
		detail = _("No OEM burn rate for {0}").format(model or _("this model"))
		return _row(SECTION_SHIFT, _("Diesel vs benchmark"), _litres(litres), "—", detail, "No data", source)
	if hours <= 0:
		detail = _("No hours on the Pre-Use sheet")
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


def meter_row(start, end, readings):
	source = "Pre-use Assets, Daily Diesel Entries"
	low, high = (start or end) - 1, end + 1
	outside = [reading for reading in readings if not low <= reading <= high]
	reference = "{0} - {1}".format(_number(start), _number(end))
	if outside:
		detail = _("Refuel reading {0} outside the Pre-Use readings").format(_number(outside[0]))
		return _row(
			SECTION_SHIFT,
			_("Meter reading check"),
			_number(outside[0]),
			reference,
			detail,
			"Data issue",
			source,
		)
	detail = _("Refuel reading within the Pre-Use readings")
	return _row(
		SECTION_SHIFT, _("Meter reading check"), _number(readings[0]), reference, detail, "OK", source
	)


def lost_hours_row(lost):
	plant = _float(lost.get("plant_specific"))
	absent = _float(lost.get("absenteeism"))
	severity = "Watch" if plant + absent > 0 else "OK"
	detail = _("Plant-specific {0}, absenteeism {1}").format(_hours(plant), _hours(absent))
	return _row(
		SECTION_SHIFT,
		_("Lost hours"),
		_hours(plant + absent),
		"0 h",
		detail,
		severity,
		"Daily Lost Hours Assets",
	)


def idle_rows(counters, window_days):
	if not counters:
		return []
	idle = _float(counters.get("idle_max")) - _float(counters.get("idle_min"))
	hours = _float(counters.get("hours_max")) - _float(counters.get("hours_min"))
	if hours <= 0 or idle < 0:
		return []
	pct = 100 * idle / hours
	severity = _grade(pct, THRESHOLDS["idle_watch_pct"], THRESHOLDS["idle_high_pct"])
	detail = _("{0} of {1} engine hours, last {2} days").format(_pct(pct), _hours(hours), window_days)
	return [
		_row(
			SECTION_IOT,
			_("Idle time"),
			_hours(idle),
			"≤ {0}%".format(THRESHOLDS["idle_watch_pct"]),
			detail,
			severity,
			"Bell Results",
		)
	]


def normalize_bell_severity(value):
	value = str(value or "").strip().rstrip("!").lower()
	return {"critical": "Critical", "high": "High", "medium": "Medium", "low": "Low"}.get(value, "Unrated")


def fault_rows(events, min_severity):
	"""One row per fault code. Returns (rows, number of codes left out by MAX_IOT_ROWS)."""
	groups = {}
	for event in events:
		code = str(event.get("fault_code") or "").strip() or "?"
		group = groups.setdefault(
			code, {"count": 0, "severity": "Unrated", "last": None, "description": "", "source": ""}
		)
		group["count"] += 1
		severity = normalize_bell_severity(event.get("severity"))
		if SEVERITY_RANK[severity] > SEVERITY_RANK[group["severity"]]:
			group["severity"] = severity
		when = _datetime(event.get("occurred_at"))
		if when and (group["last"] is None or when > group["last"]):
			group["last"] = when
			group["description"] = event.get("description") or group["description"]
			group["source"] = event.get("fault_source") or group["source"]
	threshold = SEVERITY_RANK[min_severity]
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
		detail = " · ".join(parts)
		rows.append(
			_row(
				SECTION_IOT,
				name,
				str(group["count"]),
				"0",
				detail,
				group["severity"],
				"Bell Equipment Fault Codes",
			)
		)
	return rows, max(0, len(kept) - MAX_IOT_ROWS)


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
			rows.append(
				_row(
					SECTION_CONDITION,
					_("Open breakdown"),
					started.strftime("%d %b %H:%M") if started else "—",
					"",
					_shorten(record.get("breakdown_reason"), 80),
					"High",
					source,
				)
			)
	for name, count in classes.most_common():
		if name == _("Unclassified") or count < THRESHOLDS["repeat_count"]:
			continue
		same = sorted(
			(r for r in breakdowns if (r.get("failure_classification") or "") == name),
			key=lambda r: _datetime(r.get("breakdown_start_datetime")) or datetime.min,
		)
		severity = "High" if _clustered(same) else "Watch"
		latest = same[-1]
		rows.append(
			_row(
				SECTION_CONDITION,
				_("Repeat failure: {0}").format(name),
				str(count),
				_hours(sum(_float(r.get("breakdown_hours")) for r in same)),
				_("Latest: {0}").format(_shorten(latest.get("breakdown_reason"), 70)),
				severity,
				source,
			)
		)
	if last_service:
		when = _datetime(last_service.get("breakdown_start_datetime"))
		rows.append(
			_row(
				SECTION_CONDITION,
				_("Last planned maintenance"),
				when.strftime("%d %b %Y") if when else "—",
				_hours(_float(last_service.get("breakdown_hours"))),
				_shorten(last_service.get("breakdown_reason"), 80),
				"OK",
				source,
			)
		)
	else:
		rows.append(
			_row(
				SECTION_CONDITION, _("Last planned maintenance"), "—", "", _("None logged"), "No data", source
			)
		)
	return rows


def _clustered(records):
	"""True when repeat_count breakdowns started within repeat_within_hours of each other."""
	starts = [_datetime(r.get("breakdown_start_datetime")) for r in records]
	starts = [s for s in starts if s]
	size = THRESHOLDS["repeat_count"]
	span = timedelta(hours=THRESHOLDS["repeat_within_hours"])
	return any(starts[i + size - 1] - starts[i] <= span for i in range(len(starts) - size + 1))


def status_rows(status_counts, records):
	if status_counts is None:
		return []
	total = sum(status_counts.values())
	if not total:
		return [
			_row(
				SECTION_CONDITION,
				_("Pre-Use status"),
				"—",
				"",
				_("No Pre-Use rows in the window"),
				"No data",
				"Pre-use Assets",
			)
		]
	production = sum(n for label, n in status_counts.items() if "production" in label.lower())
	breakdown = sum(n for label, n in status_counts.items() if "breakdown" in label.lower())
	standing = sum(n for label, n in status_counts.items() if "standing" in label.lower())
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
			"{0}/{1}".format(production, total),
			_("shifts in production"),
			detail,
			severity,
			"Pre-use Assets",
		)
	]


def oil_rows(samples):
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
		severity = WEARCHECK_STATUS.get(int(_float(sample.get("status"))), "Unrated")
		if severity == "OK":
			continue
		when = _date(sample.get("sampledate"))
		flagged.append(
			_row(
				SECTION_CONDITION,
				_("Oil: {0}").format(component.title()),
				_("Status {0}").format(int(_float(sample.get("status")))),
				when.strftime("%d %b %Y") if when else "",
				_shorten(sample.get("actiontext"), 90),
				severity,
				source,
			)
		)
	if flagged:
		flagged.sort(key=lambda row: -SEVERITY_RANK[row["severity"]])
		return flagged
	detail = _("Latest sample normal for every component")
	return [
		_row(SECTION_CONDITION, _("Oil analysis"), str(len(latest)), _("components"), detail, "OK", source)
	]


def risk_level(rows):
	ranked = [row["severity"] for row in rows if row["severity"] not in ("No data", "Unrated")]
	if not ranked:
		return "No data"
	worst = max(ranked, key=lambda label: SEVERITY_RANK[label])
	return {"Watch": "Medium", "Data issue": "Low"}.get(worst, worst)


def build_summary(rows, data, filters):
	smr = data.get("smr")
	risk = risk_level(rows)
	breakdowns = [r for r in (data.get("breakdowns") or []) if (r.get("downtime_type") or "") == "Breakdown"]
	breakdown_hours = sum(_float(r.get("breakdown_hours")) for r in breakdowns)
	faults = data.get("faults") or []
	critical = sum(1 for f in faults if normalize_bell_severity(f.get("severity")) == "Critical")
	days = filters["window_days"]
	return [
		{
			"label": _("Machine"),
			"value": " · ".join(part for part in (data.get("asset"), data.get("item_name")) if part),
			"datatype": "Data",
			"indicator": "Blue",
		},
		{
			"label": _("SMR ({0})").format(smr["source"]) if smr else _("SMR"),
			"value": _hours(_float(smr["hours"])) if smr else "—",
			"datatype": "Data",
		},
		{
			"label": _("Risk level"),
			"value": risk,
			"datatype": "Data",
			"indicator": SUMMARY_INDICATOR.get(risk, "Grey"),
		},
		{
			"label": _("Breakdown hours ({0} d)").format(days),
			"value": _hours(breakdown_hours),
			"datatype": "Data",
			"indicator": "Orange" if breakdown_hours else "Green",
		},
		{
			"label": _("IoT events ({0} d)").format(days),
			"value": _("{0} · {1} critical").format(len(faults), critical),
			"datatype": "Data",
			"indicator": "Red" if critical else "Grey",
		},
	]


def build_message(rows):
	engineering, production, data_notes = [], [], []
	for row in rows:
		rank = SEVERITY_RANK[row["severity"]]
		text = "{0} ({1})".format(row["indicator"], row["detail"]) if row["detail"] else row["indicator"]
		if row["severity"] in ("Data issue", "No data"):
			data_notes.append(text)
		elif row["section"] == SECTION_SHIFT and rank >= 2:
			production.append(text)
		elif row["section"] == SECTION_IOT and row["indicator"] in OPERATOR_EVENT_CODES.values():
			production.append("{0}: {1}".format(row["indicator"], row["value"]))
		elif rank >= 3:
			engineering.append(text)
	lines = [
		(_("Engineering"), engineering),
		(_("Production"), production),
		(_("Data"), data_notes),
	]
	paragraphs = [
		"<p><b>{0}:</b> {1}</p>".format(html.escape(label), html.escape("; ".join(items[:4])))
		for label, items in lines
		if items
	]
	return "".join(paragraphs) or "<p>{0}</p>".format(
		html.escape(_("No findings for this shift and window."))
	)


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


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
