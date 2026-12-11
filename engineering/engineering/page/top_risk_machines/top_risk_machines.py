# Copyright (c) 2026, Isambane Mining and contributors
# For license information, please see license.txt
"""Top Risk Machines: a site's machines ranked by their Machine Report findings.

Each machine is graded with the Machine Report's own fetch and rules, so a
severity here always matches that report. Machines rank in this order:
1. High-severity IoT faults (Critical, then High),
2. paper shift checks (High, then Medium),
3. other IoT faults (Medium),
then condition findings (breakdowns, oil), other Medium findings and
breakdown hours.

A settled machine stays off the list until it gets a new Critical or High
finding from the day after it was settled. Results per machine are cached for
ten minutes, so opening the page again doesn't query every machine again.

Everything below "Rules" works on plain dicts without database calls, so the
tests run without a bench.
"""

from datetime import date, datetime, timedelta

import frappe
from frappe import _
from frappe.utils import get_fullname, nowdate

from engineering.engineering.report.machine_report import machine_report as report

SETTLEMENT = "Machine Risk Settlement"
REPORT = "Machine Report"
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
SHOW_TOP = (5, 10, 20, 50)
DEFAULT_SHOW_TOP = 10
MAX_MACHINES = 80
CACHE_SECONDS = 600
MAX_FINDINGS = 3
# Order of the main findings shown per machine, the same as the ranking.
SECTION_ORDER = {report.SECTION_IOT: 0, report.SECTION_SHIFT: 1}


# ---------------------------------------------------------------------------
# Page API
# ---------------------------------------------------------------------------


@frappe.whitelist()
def get_top_risk_machines(site=None, from_date=None, to_date=None, iot_faults=None, show_top=None):
	check_access()
	filters = clean_filters(site, from_date, to_date, iot_faults, show_top)
	assets = site_machines(filters["site"])
	if len(assets) > MAX_MACHINES:
		frappe.throw(
			_("{0} has more than {1} machines. Pick a smaller site.").format(filters["site"], MAX_MACHINES)
		)
	settlements = latest_settlements([asset["name"] for asset in assets])
	result = collect(assets, settlements, filters, grade)
	for entry in result["settled"]:
		entry["settled_by_name"] = get_fullname(entry["settled_by"]) if entry["settled_by"] else ""
	return result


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


def check_access():
	if not frappe.get_cached_doc("Report", REPORT).is_permitted():
		frappe.throw(_("You need access to the Machine Report to see this page."), frappe.PermissionError)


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
		latest.setdefault(row["asset"], row)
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


def clean_filters(site=None, from_date=None, to_date=None, iot_faults=None, show_top=None, today=None):
	today = today or date.fromisoformat(nowdate())
	site = str(site or "").strip()
	if not site:
		frappe.throw(_("Select a site."))
	to_date = _date(to_date) or today
	from_date = _date(from_date) or to_date - timedelta(days=report.DEFAULT_RANGE_DAYS)
	if from_date > to_date:
		frappe.throw(_("From Date must not be later than To Date."))
	if (to_date - from_date).days > report.MAX_RANGE_DAYS:
		frappe.throw(_("Pick a range of at most {0} days.").format(report.MAX_RANGE_DAYS))
	iot_faults = str(iot_faults or report.DEFAULT_IOT_FILTER)
	if iot_faults not in report.IOT_FILTERS:
		frappe.throw(_("Invalid IoT faults filter."))
	try:
		show_top = int(str(show_top or DEFAULT_SHOW_TOP))
	except ValueError:
		show_top = 0
	if show_top not in SHOW_TOP:
		frappe.throw(_("Show Top must be one of {0}.").format(", ".join(map(str, SHOW_TOP))))
	return {
		"site": site,
		"from_date": from_date,
		"to_date": to_date,
		"iot_faults": iot_faults,
		"iot_threshold": report.IOT_FILTERS[iot_faults],
		"show_top": show_top,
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
		findings.append(
			{
				"section": section,
				"indicator": row.get("indicator") or "",
				"value": row.get("value") or "",
				"severity": severity,
			}
		)
	findings.sort(key=lambda f: (SECTION_ORDER.get(f["section"], 2), -report.SEVERITY_RANK[f["severity"]]))
	breakdowns = [r for r in (data.get("breakdowns") or []) if (r.get("downtime_type") or "") == "Breakdown"]
	summary.update(
		{
			"findings": findings[:MAX_FINDINGS],
			"more_findings": max(0, len(findings) - MAX_FINDINGS),
			"breakdowns": len(breakdowns),
			"breakdown_hours": round(sum(_float(r.get("breakdown_hours")) for r in breakdowns), 1),
			"risk": report.risk_level(rows),
			"has_iot": bool(data.get("faults") or data.get("bell_counters") or data.get("bell_hours")),
		}
	)
	return summary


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
		back = bool(summary and settlement and summary["critical"] + summary["high"])
		if settlement and not back:
			settled.append(settled_entry(asset, settlement, back=False))
			continue
		if settlement:
			settled.append(settled_entry(asset, settlement, back=True))
		if not summary or not summary["critical"] + summary["high"] + summary["medium"]:
			continue
		ranked.append(
			{
				**summary,
				"asset": name,
				"label": asset.get("asset_name") or asset.get("item_name") or name,
				"category": asset.get("asset_category") or "",
				"since": str(start) if settlement else None,
			}
		)
	ranked.sort(key=rank_key)
	shown = ranked[: filters["show_top"]]
	for position, machine in enumerate(shown, 1):
		machine["rank"] = position
	return {
		"machines": shown,
		"settled": settled,
		"totals": {
			"checked": len(assets),
			"at_risk": len(ranked),
			"iot": sum(machine["iot_critical"] + machine["iot_high"] for machine in ranked),
			"paper": sum(machine["paper"] for machine in ranked),
			"settled": sum(1 for entry in settled if not entry["back"]),
		},
		"scope": {
			"site": filters["site"],
			"from_date": str(filters["from_date"]),
			"to_date": str(filters["to_date"]),
			"iot_faults": filters["iot_faults"],
			"show_top": filters["show_top"],
		},
	}


def settled_entry(asset, settlement, back):
	return {
		"settlement": settlement["name"],
		"asset": asset["name"],
		"label": asset.get("asset_name") or asset.get("item_name") or asset["name"],
		"settled_on": str(settlement["settled_on"] or ""),
		"settled_by": settlement.get("settled_by") or "",
		"note": settlement.get("note") or "",
		"back": back,
	}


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
