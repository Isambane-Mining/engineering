# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Top Risk Machines: every machine at a site, ranked by its Machine Report findings.

Each machine is graded with the Machine Report's own fetch and rules, so a
severity here always matches that report. Machines rank in this order:
1. High-severity IoT faults (Critical, then High),
2. paper shift checks (High, then Medium),
3. other IoT faults (Medium),
then condition findings (breakdowns, oil), other Medium findings and
breakdown hours. Machines without IoT data are ranked on the same steps and
stay in the list even with no findings, at the bottom.

A settled machine is hidden until it gets a new Critical or High finding from
the day after it was settled. Results per machine are cached for ten minutes,
so running the report again doesn't query every machine again.

Everything below "Rules" works on plain dicts without database calls, so the
tests run without a bench.
"""

import html
from datetime import date, datetime, timedelta
from urllib.parse import quote, urlencode

import frappe
from frappe import _
from frappe.utils import get_fullname, nowdate

from engineering.engineering.report.machine_report import machine_report as report

SETTLEMENT = "Machine Risk Settlement"
# Same categories as the Machine Report's Asset filter.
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
MAX_MACHINES = 80
CACHE_SECONDS = 600
MAX_FINDINGS = 3
# Order of the main findings shown per machine, the same as the ranking.
SECTION_ORDER = {report.SECTION_IOT: 0, report.SECTION_SHIFT: 1}


def execute(filters=None):
	filters = clean_filters(filters)
	assets = site_machines(filters["site"])
	if len(assets) > MAX_MACHINES:
		frappe.throw(
			_("{0} has more than {1} machines. Pick a smaller site.").format(filters["site"], MAX_MACHINES)
		)
	settlements = latest_settlements([asset["name"] for asset in assets])
	for settlement in settlements.values():
		settlement["settled_by_name"] = (
			get_fullname(settlement["settled_by"]) if settlement["settled_by"] else ""
		)
	result = collect(assets, settlements, filters, grade)
	return (
		get_columns(),
		build_rows(result, filters),
		build_message(result, filters),
		None,
		build_summary(result),
	)


def get_columns():
	return [
		{"fieldname": "rank", "label": _("#"), "fieldtype": "Data", "width": 50},
		{"fieldname": "asset", "label": _("Machine"), "fieldtype": "Data", "width": 140},
		{"fieldname": "machine_name", "label": _("Name"), "fieldtype": "Data", "width": 160},
		{"fieldname": "category", "label": _("Category"), "fieldtype": "Data", "width": 90},
		{"fieldname": "high_iot", "label": _("1. High IoT (C / H)"), "fieldtype": "Data", "width": 120},
		{"fieldname": "paper", "label": _("2. Paper High"), "fieldtype": "Int", "width": 100},
		{"fieldname": "paper_medium", "label": _("2. Paper Medium"), "fieldtype": "Int", "width": 115},
		{"fieldname": "other_iot", "label": _("3. Other IoT"), "fieldtype": "Data", "width": 95},
		{"fieldname": "condition", "label": _("Condition High"), "fieldtype": "Int", "width": 110},
		{"fieldname": "breakdowns", "label": _("Breakdowns"), "fieldtype": "Int", "width": 95},
		{"fieldname": "breakdown_hours", "label": _("Breakdown Hours"), "fieldtype": "Float", "width": 120},
		{"fieldname": "findings", "label": _("Main Findings"), "fieldtype": "Data", "width": 300},
		{"fieldname": "risk", "label": _("Machine Report"), "fieldtype": "Data", "width": 120},
		{"fieldname": "status", "label": _("Settled"), "fieldtype": "Data", "width": 220},
	]


# ---------------------------------------------------------------------------
# Settling
# ---------------------------------------------------------------------------


@frappe.whitelist(methods=["POST"])
def settle_machine(asset, note):
	frappe.has_permission(SETTLEMENT, "create", throw=True)
	doc = frappe.get_doc({"doctype": SETTLEMENT, "asset": asset, "note": note})
	doc.insert()
	return doc.name


@frappe.whitelist(methods=["POST"])
def put_back_machine(settlement):
	doc = frappe.get_doc(SETTLEMENT, settlement)
	doc.check_permission("write")
	if not doc.reopened:
		doc.reopened = 1
		doc.save()
	return doc.name


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def site_machines(site):
	return frappe.get_list(
		"Asset",
		filters={
			"docstatus": 1,
			"location": site,
			"asset_category": ["in", PLANT_CATEGORIES],
			"status": ["not in", ["Sold", "Scrapped"]],
		},
		fields=["name", "asset_name", "item_name", "asset_category"],
		order_by="name asc",
		limit_page_length=MAX_MACHINES + 1,
	)


def latest_settlements(assets):
	if not assets:
		return {}
	rows = frappe.get_all(
		SETTLEMENT,
		filters={"asset": ["in", assets], "reopened": 0},
		fields=["name", "asset", "settled_on", "settled_by", "note"],
		order_by="settled_on desc",
	)
	latest = {}
	for row in rows:
		latest.setdefault(row["asset"], dict(row))
	return latest


def grade(asset, from_date, to_date, iot_threshold, today):
	"""One machine's Machine Report rows, summarised. Cached for CACHE_SECONDS."""
	key = f"top_risk_machines:{asset}:{from_date}:{to_date}:{iot_threshold}:{today}"
	cached = frappe.cache().get_value(key)
	if cached:
		return cached
	filters = {
		"asset": asset,
		"from_date": from_date,
		"to_date": to_date,
		"iot_threshold": iot_threshold,
		"today": today,
	}
	data = report.fetch_machine_data(filters)
	summary = summarize(report.build_rows(data, filters), data)
	frappe.cache().set_value(key, summary, expires_in_sec=CACHE_SECONDS)
	return summary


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
	show_top = str(filters.get("show_top") or DEFAULT_SHOW_TOP)
	if show_top not in SHOW_TOP:
		frappe.throw(_("Invalid Show Top filter."))
	return {
		"site": site,
		"from_date": from_date,
		"to_date": to_date,
		"iot_faults": iot_faults,
		"iot_threshold": report.IOT_FILTERS[iot_faults],
		"show_top": SHOW_TOP[show_top],
		"show_settled": filters.get("show_settled") in (1, "1", True, "true"),
		"today": today,
	}


def summarize(rows, data):
	"""Counts of a machine's Machine Report findings by severity and section."""
	summary = {
		"critical": 0,
		"high": 0,
		"medium": 0,
		"iot_critical": 0,
		"iot_high": 0,
		"iot_other": 0,
		"paper": 0,
		"paper_medium": 0,
		"condition_critical": 0,
		"condition": 0,
	}
	findings = []
	for row in rows:
		severity = row.get("severity")
		rank = report.SEVERITY_RANK.get(severity, 0)
		section = row.get("section")
		if severity in ("Medium", "Watch"):
			summary["medium"] += 1
			if section == report.SECTION_IOT:
				summary["iot_other"] += 1
			elif section == report.SECTION_SHIFT:
				summary["paper_medium"] += 1
		if rank < report.SEVERITY_RANK["High"]:
			continue
		summary["critical" if severity == "Critical" else "high"] += 1
		if section == report.SECTION_IOT:
			summary["iot_critical" if severity == "Critical" else "iot_high"] += 1
		elif section == report.SECTION_SHIFT:
			summary["paper"] += 1
		else:
			summary["condition"] += 1
			summary["condition_critical"] += severity == "Critical"
		findings.append({"section": section, "indicator": row.get("indicator") or "", "severity": severity})
	findings.sort(key=lambda f: (SECTION_ORDER.get(f["section"], 2), -report.SEVERITY_RANK[f["severity"]]))
	breakdowns = [r for r in (data.get("breakdowns") or []) if (r.get("downtime_type") or "") == "Breakdown"]
	summary.update(
		{
			"findings": [finding["indicator"] for finding in findings[:MAX_FINDINGS]],
			"more_findings": max(0, len(findings) - MAX_FINDINGS),
			"breakdowns": len(breakdowns),
			"breakdown_hours": round(sum(_float(r.get("breakdown_hours")) for r in breakdowns), 1),
			"risk": report.risk_level(rows),
			"has_iot": bool(data.get("faults") or data.get("bell_counters") or data.get("bell_hours")),
		}
	)
	return summary


def at_risk(machine):
	return bool(machine["critical"] + machine["high"] + machine["medium"])


def rank_key(machine):
	return (
		-machine["iot_critical"],
		-machine["iot_high"],
		-machine["paper"],
		-machine["paper_medium"],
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
		if settlement and not (summary and summary["critical"] + summary["high"]):
			settled.append({**asset, "settlement": settlement})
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
	return {
		"machines": ranked if filters["show_top"] is None else ranked[: filters["show_top"]],
		"settled": settled,
		"totals": {
			"checked": len(assets),
			"at_risk": sum(1 for machine in ranked if at_risk(machine)),
			"iot": sum(machine["iot_critical"] + machine["iot_high"] for machine in ranked),
			"paper": sum(machine["paper"] for machine in ranked),
			"no_iot": sum(1 for machine in ranked if not machine["has_iot"]),
			"settled": len(settled),
		},
	}


def machine_report_url(asset, filters):
	query = {
		"asset": asset,
		"from_date": filters["from_date"].isoformat(),
		"to_date": filters["to_date"].isoformat(),
		"iot_faults": filters["iot_faults"],
	}
	return "/app/query-report/{0}?{1}".format(quote("Machine Report"), urlencode(query))


def build_rows(result, filters):
	rows = []
	for m in result["machines"]:
		findings = " · ".join(m["findings"])
		if m["more_findings"]:
			findings += " · " + _("+{0} more").format(m["more_findings"])
		settlement = m["settlement"]
		rows.append(
			{
				"rank": str(m["rank"]),
				"asset": m["asset"],
				"machine_name": m["label"],
				"category": m["category"],
				"high_iot": "{0} / {1}".format(m["iot_critical"], m["iot_high"])
				if m["has_iot"]
				else _("No IoT data"),
				"paper": m["paper"],
				"paper_medium": m["paper_medium"],
				"other_iot": str(m["iot_other"]) if m["has_iot"] else "—",
				"condition": m["condition"],
				"breakdowns": m["breakdowns"],
				"breakdown_hours": m["breakdown_hours"],
				"findings": findings,
				"risk": m["risk"],
				"status": _("New finding since {0}").format(_day(m["since"])) if settlement else "",
				"report_url": machine_report_url(m["asset"], filters),
				"settlement": "",
			}
		)
	if filters["show_settled"]:
		for entry in result["settled"]:
			settlement = entry["settlement"]
			by = settlement.get("settled_by_name") or settlement.get("settled_by") or ""
			rows.append(
				{
					"rank": "",
					"asset": entry["name"],
					"machine_name": entry.get("asset_name") or entry.get("item_name") or entry["name"],
					"category": entry.get("asset_category") or "",
					"findings": settlement.get("note") or "",
					"risk": "Settled",
					"status": _("Settled {0} by {1}").format(_day(settlement["settled_on"]), by),
					"report_url": machine_report_url(entry["name"], filters),
					"settlement": settlement["name"],
				}
			)
	return rows


def build_message(result, filters):
	totals = result["totals"]
	lines = [
		_(
			"Ranked by: 1. High IoT faults (Critical, then High), 2. paper checks (High, then Medium), "
			"3. other IoT faults, then condition and breakdown hours."
		)
	]
	if totals["settled"] and not filters["show_settled"]:
		lines.append(
			_("{0} settled machines are hidden. Tick Show Settled to see them.").format(totals["settled"])
		)
	return "".join("<p>{0}</p>".format(html.escape(line)) for line in lines)


def build_summary(result):
	totals = result["totals"]
	return [
		{"label": _("Machines"), "value": totals["checked"], "datatype": "Int", "indicator": "Blue"},
		{
			"label": _("At risk"),
			"value": totals["at_risk"],
			"datatype": "Int",
			"indicator": "Red" if totals["at_risk"] else "Green",
		},
		{
			"label": _("High IoT faults"),
			"value": totals["iot"],
			"datatype": "Int",
			"indicator": "Red" if totals["iot"] else "Green",
		},
		{
			"label": _("Paper findings (High)"),
			"value": totals["paper"],
			"datatype": "Int",
			"indicator": "Orange" if totals["paper"] else "Green",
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


def _date(value):
	if isinstance(value, datetime):
		return value.date()
	if isinstance(value, date):
		return value
	try:
		return date.fromisoformat(str(value)[:10]) if value else None
	except ValueError:
		return None
