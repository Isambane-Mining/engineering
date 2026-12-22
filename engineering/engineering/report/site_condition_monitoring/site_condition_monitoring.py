# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Site Condition Monitoring: every machine at a site, ranked by its Machine Condition Monitoring findings.

Each machine is graded with Machine Condition Monitoring's own rules, so a
severity here always matches that report. Only IoT and Condition findings count
(Machine Condition Monitoring's RISK_SECTIONS); Shifts checks are left out. Machines rank in
this order:
1. High-severity IoT faults (Critical, then High),
2. other IoT faults (Medium),
then condition findings (breakdowns, oil, open Pre-Use deviations), other Medium findings and
breakdown hours. Machines without IoT data are ranked on the same steps. By
default only machines Machine Condition Monitoring rates High or Critical are shown;
Risk Level "All" lists every machine, the rest at the bottom.

A settled machine is hidden until it gets a new Critical or High finding from
the day after it was settled.

The report runs live, with no background job or cache. It reads the whole site
in one query per source (fetch_site_data): each query is Machine Condition Monitoring's
own, with `= %(asset)s` changed to `IN %(assets)s`, and Machine Condition Monitoring's
rules then run on each machine's share. tests/test_site_condition_monitoring.py checks
the queries still match Machine Condition Monitoring's. Only settled machines being
checked again from their settled date use Machine Condition Monitoring's own fetch.

Everything below "Rules" works on plain dicts without database calls, so the
tests run without a bench.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import get_fullname, nowdate

from engineering.engineering.report.machine_condition_monitoring import machine_condition_monitoring as report

SETTLEMENT = "Machine Risk Settlement"
# Same categories as Machine Condition Monitoring's Asset filter.
PLANT_CATEGORIES = (
	"ADT",
	"Compressors",
	"Diesel Bowsers",
	"Dozer",
	"Drills",
	"Excavator",
	"FEL",
	"Generator",
	"GHT",
	"Grader",
	"LDV",
	"Lightning Plant",
	"Loader",
	"Mobile Crusher",
	"RDT",
	"Service Truck",
	"TLB",
	"Vehicles",
	"Water Bowser",
	"Water pump",
)
SHOW_TOP = {"All": None, "10": 10, "20": 20, "50": 50}
DEFAULT_SHOW_TOP = "All"
# "Risk Level" filter: lowest Machine Condition Monitoring risk level shown.
RISK_LEVELS = {"High and up": 3, "All": 0}
DEFAULT_RISK_LEVEL = "High and up"
MAX_FINDINGS = 3
# Order of the main findings shown per machine, the same as the ranking.
SECTION_ORDER = {report.SECTION_IOT: 0, report.SECTION_CONDITION: 1}
# Fault codes, oil results and deviations that can get a fault ticket, and what the page needs of each.
TICKET_SEVERITIES = report.TICKET_SEVERITIES
FAULT_FIELDS = ("fault_code", "indicator", "detail", "ticket_text", "severity", "fault_first", "fault_last")


def execute(filters=None):
	filters = clean_filters(filters)
	report.check_access("Location", filters["site"])
	result = rank_site(filters)
	return (
		get_columns(),
		build_rows(result, filters),
		None,
		None,
		build_summary(result),
	)


def get_columns():
	return [
		{"fieldname": "asset", "label": _("Machine"), "fieldtype": "Data", "width": 120},
		{"fieldname": "category", "label": _("Category"), "fieldtype": "Data", "width": 130},
		{"fieldname": "breakdowns", "label": _("Breakdowns"), "fieldtype": "Int", "width": 110},
		{
			"fieldname": "breakdown_hours",
			"label": _("Breakdown Hrs"),
			"fieldtype": "Float",
			"precision": 1,
			"width": 130,
		},
		{"fieldname": "findings", "label": _("Main Findings"), "fieldtype": "Data", "width": 320},
		{"fieldname": "risk", "label": _("Report"), "fieldtype": "Data", "width": 100},
		{"fieldname": "iot", "label": _("IoT"), "fieldtype": "Data", "width": 100},
		{"fieldname": "status", "label": _("Settle"), "fieldtype": "Data", "width": 100},
	]


# ---------------------------------------------------------------------------
# Filter defaults
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_default_site():
	"""The Site Dashboard's site, which not every Site Condition Monitoring user may read the settings for.
	Nothing for a user limited to other sites, so the report opens empty instead of refusing."""
	site = frappe.db.get_single_value("Site Dashboard Settings", "site")
	if site and frappe.permissions.has_user_permission(frappe.get_doc("Location", site)):
		return site


@frappe.whitelist()
def get_top_machine(site, from_date=None, to_date=None, asset_category=None, item_code=None):
	"""The site's first-ranked machine for the period, Machine Condition Monitoring's default for a site;
	within Machine Condition Monitoring's Category and Item Code when those are set."""
	if not frappe.get_doc("Report", "Machine Condition Monitoring").is_permitted():
		frappe.throw(_("You don't have access to Machine Condition Monitoring."), frappe.PermissionError)
	filters = clean_filters({"site": site, "from_date": from_date, "to_date": to_date, "risk_level": "All"})
	report.check_access("Location", filters["site"])
	narrowing = {
		key: val for key, val in (("asset_category", asset_category), ("item_code", item_code)) if val
	}
	allowed = set(frappe.get_all("Asset", filters={"location": filters["site"], **narrowing}, pluck="name"))
	return next((m["asset"] for m in rank_site(filters)["machines"] if m["asset"] in allowed), None)


# ---------------------------------------------------------------------------
# Settling
# ---------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def settle_machine(asset, note):
	frappe.has_permission(SETTLEMENT, "create", throw=True)
	report.check_access("Asset", asset)
	doc = frappe.get_doc({"doctype": SETTLEMENT, "asset": asset, "note": note})
	doc.insert()
	return doc.name


@frappe.whitelist(methods=["POST"])
def put_back_machine(settlement):
	"""Put the machine back on the list: reopen all its open settlements, not only this one,
	so an older settlement can't take over again."""
	doc = frappe.get_doc(SETTLEMENT, settlement)
	doc.check_permission("write")
	report.check_access("Asset", doc.asset)
	open_settlements = frappe.get_all(
		SETTLEMENT,
		filters={"asset": doc.asset, "reopened": 0, "fault_code": ["is", "not set"]},
		pluck="name",
	)
	for name in open_settlements:
		other = frappe.get_doc(SETTLEMENT, name)
		other.reopened = 1
		other.save()
	return doc.name


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def rank_site(filters):
	"""The site's ranked machines, each fault with its ticket and who has seen it. Also used by
	the shift fault list (controllers/fault_tickets.py)."""
	assets = site_machines(filters["site"])
	names = [asset["name"] for asset in assets]
	settlements = latest_settlements(names)
	for settlement in settlements.values():
		settlement["settled_by_name"] = (
			get_fullname(settlement["settled_by"]) if settlement["settled_by"] else ""
		)
	handled = {
		"tickets": ticket_records(names),
		"dismissals": report.get_dismissals(names),
		"settlements": settlements,
	}
	handled["closers"] = report.get_ticket_closers([t for rows in handled["tickets"].values() for t in rows])
	result = collect(assets, settlements, filters, grader(fetch_site_data(assets, filters), filters, handled))
	with_faults = [machine for machine in result["machines"] if machine["faults"]]
	attach_machine_tickets(with_faults, handled["tickets"], handled["closers"])
	dismissals = handled["dismissals"]
	# Handled faults are already left out; this dates faults that came back after a dismissal.
	for machine in with_faults:
		report.attach_dismissals(machine["faults"], dismissals.get(machine["asset"], {}))
	views = report.get_views(
		[machine["asset"] for machine in with_faults],
		report.seen_since([fault for machine in with_faults for fault in machine["faults"]]),
	)
	for machine in with_faults:
		report.attach_seen(machine["faults"], views.get(machine["asset"], []))
	return result


def site_machines(site):
	# Like Machine Condition Monitoring, access comes from the report's roles, not Asset permissions:
	# Fleet Manager can open both reports but has no read permission on Asset.
	return frappe.get_all(
		"Asset",
		filters={
			"docstatus": 1,
			"location": site,
			"asset_category": ["in", PLANT_CATEGORIES],
			"status": ["not in", ["Sold", "Scrapped"]],
		},
		fields=["name", "asset_name", "item_name", "asset_category"],
		order_by="name asc",
		limit_page_length=0,
	)


def ticket_records(assets):
	"""{asset: the machine's fault tickets, newest first} (Machine Condition Monitoring's fetch_tickets)."""
	return _group(report.fetch_tickets(assets))


def latest_settlements(assets):
	if not assets:
		return {}
	rows = frappe.get_all(
		SETTLEMENT,
		filters={"asset": ["in", assets], "reopened": 0, "fault_code": ["is", "not set"]},
		fields=["name", "asset", "settled_on", "settled_by", "note"],
		order_by="settled_on desc",
	)
	latest = {}
	for row in rows:
		latest.setdefault(row["asset"], dict(row))
	return latest


def grader(site_data, filters, handled=None):
	"""grade_machine for collect(): the site's batch for the report period, else Machine Condition Monitoring's
	fetch. Faults that are old, dismissed or have a closed ticket (handled: tickets, closers,
	dismissals and machine settlements by asset) don't count."""
	handled = handled or {}

	def grade_machine(asset, from_date, to_date, iot_threshold, today):
		machine_filters = {
			"asset": asset,
			"from_date": from_date,
			"to_date": to_date,
			"iot_threshold": iot_threshold,
			"today": today,
		}
		if from_date == filters["from_date"] and asset in site_data:
			data = site_data[asset]
		else:
			data = report.fetch_machine_data(machine_filters)
		rows = report.attach_tickets(
			report.build_rows(data, machine_filters),
			handled.get("tickets", {}).get(asset, []),
			handled.get("closers"),
		)
		report.attach_dismissals(rows, handled.get("dismissals", {}).get(asset, {}))
		settlement = handled.get("settlements", {}).get(asset)
		if settlement:
			undated = [
				row for row in rows if row["source"] in report.UNDATED_SOURCES and row.get("fault_code")
			]
			report.attach_dismissals(undated, {row["fault_code"]: settlement for row in undated})
		report.drop_old_faults(rows, to_date, today)
		return summarize(rows, data)

	return grade_machine


def fetch_site_data(assets, filters):
	"""Machine Condition Monitoring's fetch_machine_data for every machine at once, keyed by asset."""
	if not assets:
		return {}
	values = {
		"assets": tuple(asset["name"] for asset in assets),
		"start": filters["from_date"],
		"end": filters["to_date"],
		"start_dt": datetime.combine(filters["from_date"], datetime.min.time()),
		"end_dt": datetime.combine(filters["to_date"], datetime.max.time()),
	}
	# None when the is_production table isn't installed, as in Machine Condition Monitoring.
	pre_use = _group_or_none(_fetch_pre_use(values))
	diesel = _group_or_none(_fetch_diesel(values))
	lost_hours = _group_or_none(_fetch_lost_hours(values))
	slots = _fetch_productive_slots(values)
	rates = _fetch_burn_rates(values)
	hours = {row["asset"]: row["operating_hours"] for row in _fetch_bell_hours(values) or []}
	counters = {row["asset"]: row for row in _fetch_bell_counters(values) or []}
	faults = _group(_fetch_faults(values))
	breakdowns = _group(_fetch_breakdowns(values), "asset_name")
	services = _latest_services(_fetch_last_service(values))
	oil = _group(_fetch_oil_samples(values))
	deviations = _group(_fetch_deviations(values), "fleet_number")
	site_data = {}
	for asset in assets:
		name = asset["name"]
		model = asset.get("item_name") or ""
		site_data[name] = {
			"asset": name,
			"item_name": model,
			"asset_category": asset.get("asset_category") or "",
			"location": filters["site"],
			"bell_hours": hours.get(name),
			"pre_use": None if pre_use is None else pre_use.get(name, []),
			"diesel": None if diesel is None else diesel.get(name, []),
			"burn_rate": burn_rate(rates, model),
			"productive_slots": None if slots is None else slots.get(name, {}),
			"lost_hours": None if lost_hours is None else lost_hours.get(name, []),
			"bell_counters": counters.get(name),
			"faults": faults.get(name, []),
			"breakdowns": breakdowns.get(name, []),
			"last_service": services.get(name),
			"oil_samples": oil.get(name, []),
			"deviations": deviations.get(name, []),
		}
	return site_data


# Each query below is Machine Condition Monitoring's fetch of the same name, for many machines.


def _fetch_bell_hours(values):
	"""Highest valid hour-meter reading per machine; the meter only counts up, so it is the latest."""
	if not report._has("Bell Operating Hours Reading"):
		return None
	return report._sql(
		"""
        SELECT asset, MAX(operating_hours) AS operating_hours
        FROM `tabBell Operating Hours Reading`
        WHERE asset IN %(assets)s AND import_status = 'Success'
            AND operating_hours IS NOT NULL
            AND IFNULL(duplicate_of, '') = '' AND IFNULL(superseded_by, '') = ''
            AND IFNULL(measurement_conflict, 0) = 0
            AND source_measurement_timestamp <= %(end_dt)s
        GROUP BY asset
        """,
		values,
	)


def _fetch_pre_use(values):
	if not report._has("Pre-use Assets", "Pre-Use Hours", "Pre-Use Status"):
		return None
	return report._sql(
		"""
        SELECT a.asset_name AS asset, p.shift_date, p.shift, a.eng_hrs_start, a.eng_hrs_end,
            a.working_hours, s.pre_use_avail_status AS status
        FROM `tabPre-Use Hours` p
        JOIN `tabPre-use Assets` a ON a.parent = p.name
        LEFT JOIN `tabPre-Use Status` s ON s.name = a.pre_use_avail_status
        WHERE p.shift_date BETWEEN %(start)s AND %(end)s AND p.docstatus < 2
            AND a.asset_name IN %(assets)s
        ORDER BY p.shift_date, p.shift, p.modified
        """,
		values,
	)


def _fetch_diesel(values):
	if not report._has("Daily Diesel Entries", "Daily Diesel Sheet"):
		return None
	return report._sql(
		"""
        SELECT e.asset_name AS asset, s.daily_sheet_date AS shift_date, s.shift, e.litres_issued,
            e.hours_km
        FROM `tabDaily Diesel Sheet` s
        JOIN `tabDaily Diesel Entries` e ON e.parent = s.name
        WHERE s.daily_sheet_date BETWEEN %(start)s AND %(end)s AND s.docstatus < 2
            AND e.asset_name IN %(assets)s
        """,
		values,
	)


def _fetch_burn_rates(values):
	"""Every OEM burn rate in force by the end date; burn_rate() picks each model's."""
	if not report._has("OEM Diesel Burn Rate"):
		return None
	return report._sql(
		"""
        SELECT model, burn_rate_lph, effective_from
        FROM `tabOEM Diesel Burn Rate`
        WHERE (effective_from IS NULL OR effective_from <= %(end)s)
        ORDER BY effective_from DESC
        """,
		values,
	)


def _fetch_productive_slots(values):
	"""Hour slots per machine and (date, shift) with loads or dozing logged."""
	if not report._has("Hourly Production", "Truck Loads", "Dozer Production"):
		return None
	rows = report._sql(
		"""
        SELECT h.prod_date AS shift_date, h.shift, h.shift_num_hour AS slot,
            t.asset_name_truck AS truck, t.asset_name_shoval AS shovel, NULL AS dozer
        FROM `tabHourly Production` h
        JOIN `tabTruck Loads` t ON t.parent = h.name
        WHERE h.prod_date BETWEEN %(start)s AND %(end)s AND t.loads > 0
            AND (t.asset_name_truck IN %(assets)s OR t.asset_name_shoval IN %(assets)s)
        UNION ALL
        SELECT h.prod_date AS shift_date, h.shift, h.shift_num_hour AS slot,
            NULL AS truck, NULL AS shovel, d.asset_name AS dozer
        FROM `tabHourly Production` h
        JOIN `tabDozer Production` d ON d.parent = h.name
        WHERE h.prod_date BETWEEN %(start)s AND %(end)s AND d.bcm_hour > 0
            AND d.asset_name IN %(assets)s
        """,
		values,
	)
	return slots_by_asset(rows, values["assets"])


def _fetch_lost_hours(values):
	if not report._has("Daily Lost Hours Assets", "Daily Lost Hours Recon"):
		return None
	return report._sql(
		"""
        SELECT c.asset_name AS asset, r.shift_date, r.shift,
            c.total_plant_specific_lost_hours AS plant_specific,
            c.absenteeism_no_replacement_hours AS absenteeism
        FROM `tabDaily Lost Hours Recon` r
        JOIN `tabDaily Lost Hours Assets` c ON c.parent = r.name
        WHERE r.shift_date BETWEEN %(start)s AND %(end)s AND r.docstatus < 2
            AND c.asset_name IN %(assets)s
        """,
		values,
	)


def _fetch_bell_counters(values):
	if not report._has("Bell Results"):
		return None
	return report._sql(
		"""
        SELECT asset, COUNT(*) AS readings,
            MIN(idle_hours) AS idle_min, MAX(idle_hours) AS idle_max,
            MIN(operating_hours) AS hours_min, MAX(operating_hours) AS hours_max
        FROM `tabBell Results`
        WHERE asset IN %(assets)s AND idle_hours IS NOT NULL AND operating_hours IS NOT NULL
            AND fleet_snapshot_timestamp BETWEEN %(start_dt)s AND %(end_dt)s
        GROUP BY asset
        """,
		values,
	)


def _fetch_faults(values):
	if not report._has("Bell Equipment Fault Codes"):
		return []
	return report._sql(
		"""
        SELECT asset, fault_code, severity, fault_source, description, occurred_at
        FROM `tabBell Equipment Fault Codes`
        WHERE asset IN %(assets)s AND record_type = 'Fault Event'
            AND occurred_at BETWEEN %(start_dt)s AND %(end_dt)s
        """,
		values,
	)


def _fetch_breakdowns(values):
	return report._sql(
		"""
        SELECT asset_name, name, breakdown_start_datetime, downtime_type, breakdown_hours,
            breakdown_reason, failure_classification, open_closed
        FROM `tabPlant Breakdown or Maintenance`
        WHERE asset_name IN %(assets)s AND docstatus < 2
            AND breakdown_start_datetime BETWEEN %(start_dt)s AND %(end_dt)s
        """,
		values,
	)


def _fetch_last_service(values):
	"""Planned maintenance up to the end date; _latest_services() keeps each machine's latest."""
	return report._sql(
		"""
        SELECT asset_name, name, breakdown_start_datetime, breakdown_reason, breakdown_hours
        FROM `tabPlant Breakdown or Maintenance`
        WHERE asset_name IN %(assets)s AND docstatus < 2 AND downtime_type = 'Planned Maintenance'
            AND breakdown_start_datetime <= %(end_dt)s
        ORDER BY breakdown_start_datetime DESC
        """,
		values,
	)


def _fetch_oil_samples(values):
	return report._sql(
		"""
        SELECT asset, name, component, sampledate, status, actiontext, creation
        FROM `tabWearCheck Results`
        WHERE asset IN %(assets)s AND sampledate BETWEEN %(oil_start)s AND %(end)s
        ORDER BY sampledate DESC
        """,
		{**values, "oil_start": values["end"] - timedelta(days=report.OIL_LOOKBACK_DAYS)},
	)


def _fetch_deviations(values):
	return report._sql(
		"""
        SELECT fleet_number, name, report_datetime, deviation_details, operating_status, creation
        FROM `tabPre Use Deviation`
        WHERE fleet_number IN %(assets)s AND action_status = 'Open' AND report_datetime <= %(end_dt)s
        ORDER BY report_datetime DESC
        """,
		values,
	)


# ---------------------------------------------------------------------------
# Rules (no database calls below this line)
# ---------------------------------------------------------------------------


def clean_filters(filters=None, today=None):
	filters = dict(filters or {})
	today = today or date.fromisoformat(nowdate())
	site = str(filters.get("site") or "").strip()
	if not site:
		frappe.throw(_("Select a site."))
	to_date = _date(filters.get("to_date")) or today
	from_date = _date(filters.get("from_date")) or to_date - timedelta(days=report.DEFAULT_RANGE_DAYS)
	if from_date > to_date:
		frappe.throw(_("From Date must not be later than To Date."))
	if (to_date - from_date).days > report.MAX_RANGE_DAYS:
		frappe.throw(_("Pick a range of at most {0} days.").format(report.MAX_RANGE_DAYS))
	iot_faults = str(filters.get("iot_faults") or report.DEFAULT_IOT_FILTER)
	if iot_faults not in report.IOT_FILTERS:
		frappe.throw(_("Invalid IoT faults filter."))
	risk_level = str(filters.get("risk_level") or DEFAULT_RISK_LEVEL)
	if risk_level not in RISK_LEVELS:
		frappe.throw(_("Invalid Risk Level filter."))
	show_top = str(filters.get("show_top") or DEFAULT_SHOW_TOP)
	if show_top not in SHOW_TOP:
		frappe.throw(_("Invalid Show Top filter."))
	return {
		"site": site,
		"from_date": from_date,
		"to_date": to_date,
		"iot_faults": iot_faults,
		"iot_threshold": report.IOT_FILTERS[iot_faults],
		"risk_level": risk_level,
		"min_risk": RISK_LEVELS[risk_level],
		"show_top": SHOW_TOP[show_top],
		"show_settled": filters.get("show_settled") in (1, "1", True, "true"),
		"today": today,
	}


def _group(rows, field="asset"):
	grouped = defaultdict(list)
	for row in rows or []:
		grouped[row[field]].append(row)
	return grouped


def _group_or_none(rows):
	return None if rows is None else _group(rows)


def slots_by_asset(rows, assets):
	"""Productive hour slots per machine and (date, shift), as Machine Condition Monitoring keeps them."""
	wanted = set(assets)
	slots = {}
	for row in rows:
		for name in {row.get("truck"), row.get("shovel"), row.get("dozer")} & wanted:
			slots.setdefault(name, {}).setdefault(report._shift_key(row), set()).add(row.get("slot"))
	return slots


def burn_rate(rates, model):
	"""The model's OEM burn rate: latest effective date first, undated last (as MariaDB sorts DESC)."""
	model = str(model or "").strip().lower()
	if not model or not rates:
		return None
	matches = [rate for rate in rates if str(rate.get("model") or "").strip().lower() == model]
	if not matches:
		return None
	matches.sort(
		key=lambda rate: (
			rate.get("effective_from") is not None,
			_date(rate.get("effective_from")) or date.min,
		),
		reverse=True,
	)
	return matches[0].get("burn_rate_lph")


def _latest_services(rows):
	latest = {}
	for row in rows or []:
		when = _datetime(row.get("breakdown_start_datetime")) or datetime.min
		current = latest.get(row["asset_name"])
		if current is None or when > (_datetime(current.get("breakdown_start_datetime")) or datetime.min):
			latest[row["asset_name"]] = row
	return latest


def summarize(rows, data):
	"""Counts of a machine's IoT and Condition findings by severity and section; Shifts rows, old
	faults and handled ones (dismissed or ticket closed) don't count. handled: the latest of those, as a
	settlement, that settles the machine when nothing High or Critical is left."""
	rows = [row for row in rows if not row.get("old")]
	handled = [row for row in rows if row.get("severity") in TICKET_SEVERITIES and report.is_handled(row)]
	rows = [row for row in rows if not report.is_handled(row)]
	summary = {
		"critical": 0,
		"high": 0,
		"medium": 0,
		"iot_critical": 0,
		"iot_high": 0,
		"iot_other": 0,
		"condition_critical": 0,
		"condition": 0,
	}
	findings, iot_faults = [], []
	# Fault codes that can be ticketed, worst first as Machine Condition Monitoring sorts them.
	faults = [
		{field: row.get(field) for field in FAULT_FIELDS}
		for row in rows
		if row.get("fault_code") and row.get("severity") in TICKET_SEVERITIES
	]
	for row in rows:
		section = row.get("section")
		if section not in report.RISK_SECTIONS:
			continue
		severity = row.get("severity")
		rank = report.SEVERITY_RANK.get(severity, 0)
		if section == report.SECTION_IOT and rank >= report.SEVERITY_RANK["Medium"]:
			iot_faults.append(severity)
		if severity in ("Medium", "Watch"):
			summary["medium"] += 1
			if section == report.SECTION_IOT:
				summary["iot_other"] += 1
		if rank < report.SEVERITY_RANK["High"]:
			continue
		summary["critical" if severity == "Critical" else "high"] += 1
		if section == report.SECTION_IOT:
			summary["iot_critical" if severity == "Critical" else "iot_high"] += 1
		else:
			summary["condition"] += 1
			summary["condition_critical"] += severity == "Critical"
		findings.append({"section": section, "indicator": row.get("indicator") or "", "severity": severity})
	# Same order as the ranking: IoT, then condition.
	findings.sort(key=lambda f: (SECTION_ORDER.get(f["section"], 2), -report.SEVERITY_RANK[f["severity"]]))
	breakdowns = [r for r in (data.get("breakdowns") or []) if (r.get("downtime_type") or "") == "Breakdown"]
	summary.update(
		{
			"findings": [finding["indicator"] for finding in findings[:MAX_FINDINGS]],
			"faults": faults,
			"more_findings": max(0, len(findings) - MAX_FINDINGS),
			# Level of the highest IoT finding (Medium and up), shown in the IoT column.
			"iot_level": max(iot_faults, key=report.SEVERITY_RANK.get) if iot_faults else "",
			"breakdowns": len(breakdowns),
			"breakdown_hours": round(sum(_float(r.get("breakdown_hours")) for r in breakdowns), 1),
			"risk": report.risk_level(rows),
			"has_iot": bool(data.get("faults") or data.get("bell_counters") or data.get("bell_hours")),
			"handled": max(
				(handled_as_settlement(row) for row in handled), default=None, key=lambda s: s["settled_on"]
			),
		}
	)
	return summary


def handled_as_settlement(row):
	dismissed = row.get("dismissed")
	if dismissed:
		on, by = dismissed["on"], dismissed["by"]
	else:
		on, by = row.get("ticket_closed_at") or "", row.get("ticket_closed_by") or ""
	return {
		"name": "",
		"settled_on": on,
		"settled_by_name": by,
		"note": _("All High and Critical faults dismissed or ticket closed"),
	}


def rank_key(machine):
	return (
		-machine["iot_critical"],
		-machine["iot_high"],
		-machine["iot_other"],
		-machine["condition_critical"],
		-machine["condition"],
		-machine["medium"],
		-machine["breakdown_hours"],
		-machine["breakdowns"],
		machine["asset"],
	)


def settled_start(from_date, to_date, settled_on):
	"""First date still checked for a settled machine, or None when nothing is left to check."""
	settled_day = _date(settled_on)
	if settled_day is None:
		return from_date
	start = max(from_date, settled_day + timedelta(days=1))
	return start if start <= to_date else None


def collect(assets, settlements, filters, grade_machine):
	"""Rank the site's machines. grade_machine(asset, from, to, iot_threshold, today) -> summary."""
	ranked, settled = [], []
	for asset in assets:
		name = asset["name"]
		settlement = settlements.get(name)
		start = filters["from_date"]
		if settlement:
			start = settled_start(filters["from_date"], filters["to_date"], settlement["settled_on"])
		summary = None
		if start is not None:
			summary = grade_machine(
				name, start, filters["to_date"], filters["iot_threshold"], filters["today"]
			)
		clear = not (summary and summary["critical"] + summary["high"])
		if clear and (settlement or (summary and summary["handled"])):
			settled.append({**asset, "settlement": settlement or summary["handled"]})
			continue
		ranked.append(
			{
				**summary,
				"asset": name,
				"label": asset.get("asset_name") or asset.get("item_name") or name,
				"category": asset.get("asset_category") or "",
				"settlement": settlement,
				"since": start if settlement else None,
			}
		)
	ranked.sort(key=rank_key)
	for position, machine in enumerate(ranked, 1):
		machine["rank"] = position
	shown = [m for m in ranked if report.SEVERITY_RANK.get(m["risk"], 0) >= filters["min_risk"]]
	return {
		"machines": shown if filters["show_top"] is None else shown[: filters["show_top"]],
		"settled": settled,
		"totals": {
			"checked": len(assets),
			"critical": sum(1 for machine in ranked if machine["risk"] == "Critical"),
			"high": sum(1 for machine in ranked if machine["risk"] == "High"),
			"no_iot": sum(1 for machine in ranked if not machine["has_iot"]),
			"settled": len(settled),
		},
	}


def attach_machine_tickets(machines, tickets_by_asset, closers=None):
	for machine in machines:
		report.attach_tickets(machine["faults"], tickets_by_asset.get(machine["asset"], []), closers)
	return machines


def machine_url(asset, filters):
	query = {
		"asset": asset,
		"from_date": filters["from_date"].isoformat(),
		"to_date": filters["to_date"].isoformat(),
		"iot_faults": filters["iot_faults"],
	}
	return "/app/query-report/{0}?{1}".format(quote("Machine Condition Monitoring"), urlencode(query))


def iot_text(machine):
	if not machine["has_iot"]:
		return _("No IoT data")
	return machine["iot_level"] or _("No faults")


def build_rows(result, filters):
	rows = []
	for m in result["machines"]:
		findings = " · ".join(m["findings"])
		if m["more_findings"]:
			findings += " · " + _("+{0} more").format(m["more_findings"])
		rows.append(
			{
				"asset": m["asset"],
				"machine_name": m["label"],
				"category": m["category"],
				"breakdowns": m["breakdowns"],
				"breakdown_hours": m["breakdown_hours"],
				"findings": findings,
				"risk": m["risk"],
				"iot": iot_text(m),
				"iot_level": m["iot_level"],
				"status": _("New finding since {0}").format(_day(m["since"])) if m["settlement"] else "",
				"report_url": machine_url(m["asset"], filters),
				"settlement": "",
				# Not a column: the page's top fault tickets come from these.
				"faults": m["faults"],
			}
		)
	if filters["show_settled"]:
		for entry in result["settled"]:
			settlement = entry["settlement"]
			by = settlement.get("settled_by_name") or settlement.get("settled_by") or ""
			rows.append(
				{
					"asset": entry["name"],
					"machine_name": entry.get("asset_name") or entry.get("item_name") or entry["name"],
					"category": entry.get("asset_category") or "",
					"findings": settlement.get("note") or "",
					"risk": "Settled",
					"iot": "",
					"iot_level": "",
					"status": _("Settled {0} by {1}").format(_day(settlement["settled_on"]), by)
					if by
					else _("Settled {0}").format(_day(settlement["settled_on"])),
					"report_url": machine_url(entry["name"], filters),
					"settlement": settlement["name"],
				}
			)
	return rows


def build_summary(result):
	totals = result["totals"]
	return [
		{"label": _("Machines"), "value": totals["checked"], "datatype": "Int", "indicator": "Blue"},
		{
			"label": _("Critical"),
			"value": totals["critical"],
			"datatype": "Int",
			"indicator": "Red" if totals["critical"] else "Green",
		},
		{
			"label": _("High"),
			"value": totals["high"],
			"datatype": "Int",
			"indicator": "Red" if totals["high"] else "Green",
		},
		{"label": _("Without IoT data"), "value": totals["no_iot"], "datatype": "Int", "indicator": "Grey"},
		{"label": _("Settled"), "value": totals["settled"], "datatype": "Int", "indicator": "Grey"},
	]


def _day(value):
	day = _date(value)
	return day.strftime("%d %b") if day else ""


def _float(value):
	try:
		return float(str(value or 0))
	except ValueError:
		return 0.0


def _datetime(value):
	if isinstance(value, datetime):
		return value
	try:
		return datetime.fromisoformat(str(value)) if value else None
	except ValueError:
		return None


def _date(value):
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value)[:10]) if value else None
	except ValueError:
		return None
