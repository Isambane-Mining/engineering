from collections import defaultdict
from datetime import timedelta
from importlib import import_module

import frappe
from frappe import _
from frappe.utils import cint, get_datetime, getdate, now_datetime

from engineering.engineering.doctype.site_dashboard_settings.site_dashboard_settings import (
    SETTINGS,
    check_site_access,
    covering_plan,
)

CATEGORIES = {"excavator": "excavators", "dozer": "dozers", "adt": "adts"}
DAILY_SUMMARY = "Daily Production Summary"
DIESEL_CAP = "Diesel Cap Report"
INCIDENT = "Incident Report"
AU_REPORT = "Availability and Utilisation Engine (24)"
BREAKDOWNS = "Plant Breakdown or Maintenance"
TOP_RISK = "Site Condition Monitoring"
RISK_CACHE_SECONDS = 15 * 60
DOWN_YELLOW_HOURS = 24
DOWN_RED_HOURS = 72
DOWN_LIMIT = 5
RISK_LIMIT = 5


def can_read(doctype):
    return frappe.db.exists("DocType", doctype) and frappe.has_permission(doctype, "read")


def effective_period(settings, today):
    if cint(settings.override_dates):
        if settings.from_date and settings.to_date:
            start, end = getdate(settings.from_date), getdate(settings.to_date)
            if start <= end:
                return start, end
        return None

    plan = covering_plan(settings.site, today)
    if not plan:
        return None
    return getdate(plan["prod_month_start_date"]), getdate(plan["prod_month_end_date"])


def production_metrics(site, start, end):
    plan = covering_plan(site, end) if start <= end else None
    snapshots = []
    if start <= end and can_read(DAILY_SUMMARY):
        snapshots = frappe.get_list(
            DAILY_SUMMARY,
            filters={"site": site, "report_date": ["between", [start, end]], "source_hour_count": [">", 0]},
            fields=["report_date", "daily_bcm", "daily_target", "actual_hourly_rate",
                    "monthly_target_bcm", "forecast_bcm", "production_to_date", "source_data_missing"],
            order_by="report_date desc, name desc",
            limit=1,
        )
    if snapshots:
        row = snapshots[0]
        target, actual = row["daily_target"], row["daily_bcm"]
        return {
            "date": row["report_date"], "target": target, "actual": actual,
            "variance": actual - target if actual is not None and target is not None else None,
            "achievement": 100 * actual / target if actual is not None and target else None,
            "bcm_per_hour": row["actual_hourly_rate"], "month_target": row["monthly_target_bcm"],
            "month_forecast": row["forecast_bcm"], "month_to_date": row["production_to_date"],
            "partial": bool(row["source_data_missing"]),
            "bcm_per_hour_target": plan["target_bcm_hour"] if plan else None,
        }

    if not plan:
        return {}
    return {
        "target": plan["target_bcm_day"], "bcm_per_hour": plan["mtd_bcm_hour"],
        "bcm_per_hour_target": plan["target_bcm_hour"],
        "month_target": plan["monthly_target_bcm"], "month_forecast": plan["month_forecated_bcm"],
    }


def production_trend(site, start, last_snapshot):
    """One calendar slot per day from the period start to the latest available daily snapshot."""
    if not last_snapshot:
        return []
    end = getdate(last_snapshot)
    rows = frappe.get_list(
        DAILY_SUMMARY,
        filters={"site": site, "report_date": ["between", [start, end]], "source_hour_count": [">", 0]},
        fields=["report_date", "daily_bcm", "daily_target", "production_to_date", "source_data_missing"],
        order_by="report_date desc, name desc",
        limit_page_length=0,
    )
    by_date = {}
    for row in rows:
        by_date.setdefault(getdate(row["report_date"]), row)

    trend = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        row = by_date.get(day, {})
        trend.append({"date": day, "actual": row.get("daily_bcm"), "target": row.get("daily_target"),
                      "to_date": row.get("production_to_date"), "partial": bool(row.get("source_data_missing"))})
    return trend


def top_breakdowns(rows):
    hours_by_fleet = defaultdict(float)
    category_by_fleet = {}
    for row in rows:
        fleet = row.get("fleet_number")
        hours = row.get("breakdown_hours")
        if row.get("is_atomic") and fleet and hours and hours > 0:
            hours_by_fleet[fleet] += hours
            category_by_fleet[fleet] = row.get("asset_type")

    fleets = sorted(hours_by_fleet, key=lambda fleet: (-hours_by_fleet[fleet], fleet))
    return [{"fleet": fleet, "category": category_by_fleet[fleet], "hours": hours_by_fleet[fleet]}
            for fleet in fleets[:5]]


def fleet_key(asset_type):
    """The board's fleet group (excavators, dozers, adts) of an A&U category, or None."""
    return CATEGORIES.get((asset_type or "").strip().casefold().removesuffix("s").rstrip("'’"))


def fleet_days(rows):
    """Each fleet group's availability, utilisation and breakdown hours per day: the engine's day rows."""
    days = defaultdict(list)
    for row in rows:
        key = fleet_key(row.get("asset_type"))
        if row.get("indent") == 1 and key and row.get("shift_date"):
            days[key].append({
                "date": row["shift_date"], "availability": row.get("availability_percent"),
                "utilisation": row.get("utilisation_percent"), "breakdown_hours": row.get("breakdown_hours"),
            })
    return {key: sorted(values, key=lambda value: str(value["date"])) for key, values in days.items()}


def engineering_metrics(site, start, end):
    if not frappe.db.exists("Report", AU_REPORT) or not all(can_read(doctype) for doctype in (
        "Monthly Production Planning", "Asset", "Pre-Use Hours", "Plant Breakdown or Maintenance",
    )):
        return {}
    engine = import_module(
        "engineering.engineering.report.availability_and_utilisation_engine_(24)."
        "availability_and_utilisation_engine_(24)"
    )
    try:
        engine.check_access()
    except frappe.PermissionError:
        frappe.clear_last_message()
        return {}
    filters = engine.validate_filters({
        "sites": [site], "from_date": start, "to_date": end, "formula": "Industry Formula",
    })
    rows, _warnings = engine.build_rows(filters, *engine.read_sources(filters))
    fleets = {row["fleet_number"] for row in rows if row.get("is_atomic") and row.get("fleet_number")}
    availability_target, utilisation_target = engine.TARGETS["Industry Formula"]
    metrics = {"availability_target": availability_target, "utilisation_target": utilisation_target}
    for row in rows:
        if row.get("is_total_row") or row["indent"] != 0:
            continue
        key = fleet_key(row.get("asset_type"))
        if key:
            metrics[key] = {
                "availability": row.get("availability_percent"),
                "utilisation": row.get("use_of_availability_percent"),
            }
    metrics["reporting_fleet"] = len(fleets) if fleets else None
    if fleets:
        metrics["top_breakdowns"] = top_breakdowns(rows)
        metrics["fleet_days"] = fleet_days(rows)
    return metrics


def ltifr(site_config, config):
    """The site's LTIFR and its target, or the company's while the site has no target set (Site Start Dates)."""
    if (site_config.get("ltifr_target") or 0) > 0:
        return {"ltifr": site_config.get("ltifr"), "ltifr_target": site_config["ltifr_target"], "ltifr_scope": "site"}
    if (config.get("_company_ltifr_target") or 0) > 0:
        return {"ltifr": config.get("_company_ltifr_actual"), "ltifr_target": config["_company_ltifr_target"],
                "ltifr_scope": "company"}
    return {}


def safety_metrics(site, start, end):
    """Site counts and streaks only. They are read without the viewer's safety permissions, so everyone who may
    open the board sees them; no incident details leave the server."""
    if not frappe.db.exists("DocType", INCIDENT):
        return {}

    result, site_start = {}, None
    if frappe.db.exists("DocType", "Site Start Dates"):
        from safety.safety.report.site_safe_days import site_safe_days

        config = site_safe_days.get_site_start_config()
        site_config = config.get(site) or {}
        result.update(ltifr(site_config, config))
        site_start = site_config.get("start_date")
        if site_start and site_start > end:
            site_start = None

    rows = frappe.get_all(
        INCIDENT,
        filters={
            "site": site, "docstatus": ["<", 2],
            "datetime_incident": ["between", [
                f"{min(start, site_start) if site_start else start} 00:00:00", f"{end} 23:59:59",
            ]],
        },
        fields=["name", "datetime_incident", "event_category"],
        order_by="datetime_incident desc",
        limit_page_length=0,
    )
    incidents = [row for row in rows if (row["event_category"] or "").strip() in ("", "Incident (INC)")]
    result["incidents"] = sum(getdate(row["datetime_incident"]) >= start for row in incidents)
    if site_start:
        # Site Safe Days' streaks: LTI-free resets on a lost time injury, scratch-free (its TIF) on any injury.
        streaks = {"lti_free_days": "lti", "scratch_free_days": "tif"}
        result.update(dict.fromkeys(streaks, (end - site_start).days))
        for row in incidents:
            day = getdate(row["datetime_incident"])
            if day < site_start or not streaks:
                break
            if day == end:
                continue  # Site Safe Days measures the streak at the start of the displayed day.
            flags = site_safe_days.get_incident_flags_from_report(frappe.get_doc(INCIDENT, row["name"]))
            for key, flag in list(streaks.items()):
                if flags[flag]:
                    result[key] = (end - day).days - 1
                    del streaks[key]
    return result


def diesel_cap(site, start, end):
    """The Diesel Cap Report's litres per BCM for the period, with the Diesel L/BCM Tracker's green and amber
    limits. Site totals only, so like safety they don't depend on the viewer's production permissions."""
    if "is_production" not in frappe.get_installed_apps() or not frappe.db.exists("Report", DIESEL_CAP):
        return None
    try:
        report = import_module("is_production.production.report.diesel_cap_report.diesel_cap_report")
        row = report.execute({"start_date": start, "end_date": end, "site": site})[1][0]
        limits = import_module("is_production.production.controllers.diesel_tracker").settings()
    except Exception:
        # One failing panel must not stop the whole board refreshing on an unattended screen.
        frappe.clear_last_message()
        frappe.log_error(title=f"Site dashboard: {DIESEL_CAP} failed for {site}")
        return None
    bcm = row["selected_period_bcm"]
    return {
        "litres": row["total_diesel_litres"], "bcm": bcm, "cap": row["diesel_cap"] if bcm else None,
        "green_limit": limits["green"], "amber_limit": limits["amber"],
    }


def month_outlook(production, period_end, today):
    """Month to date against the month target, and the BCM a day still needed by the period end.

    Days left count from the snapshot day, or from yesterday when the snapshot is older: days that have
    passed without a snapshot are gone, so they cannot carry any of the remaining BCM.
    """
    target, to_date, day = production.get("month_target"), production.get("month_to_date"), production.get("date")
    if target is None or to_date is None or not day:
        return {}
    days_left = (period_end - max(day, today - timedelta(days=1))).days
    remaining = max(0.0, target - to_date)
    return {
        "date": day, "month_to_date": to_date, "month_target": target, "forecast": production.get("month_forecast"),
        "achievement": to_date / target if target else None, "remaining": remaining, "days_left": days_left,
        "needed_per_day": remaining / days_left if days_left > 0 else None, "daily_target": production.get("target"),
    }


def down_indicator(hours):
    """Green inside a day, yellow from DOWN_YELLOW_HOURS, red from DOWN_RED_HOURS."""
    if hours >= DOWN_RED_HOURS:
        return "red"
    return "yellow" if hours >= DOWN_YELLOW_HOURS else "green"


def down_rows(records, now):
    """Open breakdowns, longest first, with the hours down and their indicator colour."""
    rows = []
    for record in records:
        started = record.get("breakdown_start_datetime")
        if not started:
            continue
        hours = max(0.0, (now - started).total_seconds() / 3600)
        rows.append({
            "machine": record.get("asset_name"), "category": record.get("asset_category"),
            "reason": record.get("breakdown_reason"), "since": started, "hours": hours,
            "indicator": down_indicator(hours),
        })
    rows.sort(key=lambda row: (-row["hours"], row["machine"] or ""))
    return rows


def risk_rows(rows, indicators):
    """The Site Condition Monitoring rows (already graded and ordered) cut to what the board shows.

    indicators is Machine Condition Monitoring's SUMMARY_INDICATOR (risk level -> colour).
    """
    graded = [row for row in rows if row.get("risk") in ("Critical", "High")]
    return {
        "critical": sum(row["risk"] == "Critical" for row in graded),
        "high": sum(row["risk"] == "High" for row in graded),
        "machines": [
            {"machine": row.get("machine_name") or row.get("asset"), "category": row.get("category"),
             "risk": row["risk"], "indicator": (indicators.get(row["risk"]) or "gray").lower(),
             "findings": row.get("findings")}
            for row in graded[:RISK_LIMIT]
        ],
    }


def machines_down(site):
    if not can_read(BREAKDOWNS):
        return None
    records = frappe.get_list(
        BREAKDOWNS,
        filters={"location": site, "docstatus": ["<", 2], "resolved_datetime": ["is", "not set"],
                 "breakdown_start_datetime": ["is", "set"]},
        fields=["asset_name", "asset_category", "breakdown_reason", "breakdown_start_datetime"],
        limit_page_length=0,
    )
    for record in records:
        record["breakdown_start_datetime"] = get_datetime(record["breakdown_start_datetime"])
    rows = down_rows(records, now_datetime())
    return {
        "count": len(rows), "red": sum(row["indicator"] == "red" for row in rows),
        "red_hours": DOWN_RED_HOURS, "machines": rows[:DOWN_LIMIT],
    }


def top_risk(site):
    """Site Condition Monitoring's own grading (Machine Condition Monitoring severities), cached per site for RISK_CACHE_SECONDS."""
    if not frappe.db.exists("Report", TOP_RISK) or not frappe.get_doc("Report", TOP_RISK).is_permitted():
        return None
    key = f"engineering:site_dashboard:top_risk:{site}"
    result = frappe.cache.get_value(key)
    if result is None:
        module = import_module("engineering.engineering.report.site_condition_monitoring.site_condition_monitoring")
        try:
            rows = module.execute({"site": site})[1]
        except frappe.PermissionError:
            frappe.clear_last_message()
            return None
        except Exception:
            # One failing panel must not stop the whole board refreshing on an unattended screen.
            frappe.clear_last_message()
            frappe.log_error(title=f"Site dashboard: {TOP_RISK} failed for {site}")
            return None
        result = risk_rows(rows, module.report.SUMMARY_INDICATOR)
        frappe.cache.set_value(key, result, expires_in_sec=RISK_CACHE_SECONDS)
    return result


@frappe.whitelist()
def get_dashboard_data():
    settings = frappe.get_single(SETTINGS)
    can_edit = frappe.has_permission(SETTINGS, "write")
    if not settings.site:
        return {"can_edit": can_edit, "message": _("Select a site in Site Dashboard Settings to get started.")}

    check_site_access(settings.site)
    today = getdate()
    result = {
        "site": settings.site, "can_edit": can_edit, "override_dates": bool(cint(settings.override_dates)),
        "announcement_title": settings.announcement_title, "announcement_message": settings.announcement_message,
    }
    period = effective_period(settings, today)
    if not period:
        result["message"] = _("No reporting period is available. Check the site's current MPP or set a date override.")
        return result

    start, end = period
    cutoff = min(today, end)
    result.update(from_date=start, to_date=end)
    if start > cutoff:
        result["message"] = _("The selected reporting period has not started.")
        return result
    production = production_metrics(settings.site, start, cutoff)
    result.update(
        through_date=cutoff,
        production=production,
        production_trend=production_trend(settings.site, start, production.get("date")),
        engineering=engineering_metrics(settings.site, start, cutoff),
        safety=safety_metrics(settings.site, start, cutoff),
        diesel=diesel_cap(settings.site, start, cutoff),
        month_outlook=month_outlook(production, end, today),
        machines_down=machines_down(settings.site),
        top_risk=top_risk(settings.site),
    )
    return result
