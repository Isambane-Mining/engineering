# Copyright (c) 2026, Isambane Mining (Pty) Ltd
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.utils import getdate, get_datetime, now_datetime, time_diff_in_hours
from datetime import datetime, time, timedelta


CATEGORY_ORDER = {
    "ADT": 1,
    "Excavator": 2,
    "Dozer": 3,
    "Water Bowser": 4,
    "Diesel Bowser": 5,
    "Service Truck": 6,
    "FEL": 7,
    "Grader": 8,
    "TLB": 9,
}



def execute(filters=None):
    filters = frappe._dict(filters or {})
    return get_columns(), get_data(filters)


def get_columns():
    return [
        {"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 120},
        {"label": _("Site"), "fieldname": "site", "fieldtype": "Data", "width": 140},
        {"label": _("Plant No."), "fieldname": "plant_no", "fieldtype": "Data", "width": 120},
        {"label": _("Plant Category"), "fieldname": "category_group", "fieldtype": "Data", "width": 160},
        {"label": _("Plant Model"), "fieldname": "item_name", "fieldtype": "Data", "width": 180},
        {"label": _("Reason"), "fieldname": "reason", "fieldtype": "Small Text", "width": 300},
        {"label": _("Start Time"), "fieldname": "start_time", "fieldtype": "Datetime", "width": 190},
        {"label": _("Resolved Time"), "fieldname": "resolved_time", "fieldtype": "Datetime", "width": 190},
        {"label": _("Open Hours at Hour End"), "fieldname": "open_hours", "fieldtype": "Float", "precision": 2, "width": 170},
        {"label": _("Breakdown Document"), "fieldname": "breakdown_docname", "fieldtype": "Data", "width": 180, "hidden": 1},
    ]


def get_hour_end(filters):
    report_date = getdate(filters.get("report_date")) if filters.get("report_date") else getdate(now_datetime())
    hour_slot = str(filters.get("hour_slot") or "").strip()

    if not hour_slot:
        current_hour = now_datetime().hour
        next_hour = current_hour + 1
        hour_slot = "23:00-24:00" if next_hour >= 24 else f"{current_hour:02d}:00-{next_hour:02d}:00"

    start_text, end_text = hour_slot.split("-")
    end_hour = int(end_text.split(":")[0])

    if end_hour == 24:
        return datetime.combine(report_date + timedelta(days=1), time.min)

    return datetime.combine(report_date, time(end_hour, 0, 0))


def get_category_group(asset_category):
    value = str(asset_category or "").strip().lower()

    if "adt" in value:
        return "ADT"
    if "excavator" in value:
        return "Excavator"
    if "dozer" in value:
        return "Dozer"
    if "water" in value and "bowser" in value:
        return "Water Bowser"
    if "diesel" in value and "bowser" in value:
        return "Diesel Bowser"
    if "service" in value and "truck" in value:
        return "Service Truck"
    if value == "fel" or "front end loader" in value:
        return "FEL"
    if "grader" in value:
        return "Grader"
    if "tlb" in value:
        return "TLB"

    return ""


def get_data(filters, assets=None):
    """`assets` may be passed in (from get_report_assets) so callers that
    run many hours for the same site only query the fleet once."""
    hour_end = get_hour_end(filters)
    hour_start = hour_end - timedelta(hours=1)

    if assets is None:
        assets = get_report_assets(filters.get("site"))

    asset_names = [
        asset.name for asset in assets
    ]

    pbm_records = get_pbm_records_for_hour(
        asset_names, hour_start, hour_end,
        site=filters.get("site"), assets=assets,
    )

    event_map = get_breakdowns_for_hour(
        asset_names, hour_start, hour_end,
        site=filters.get("site"), assets=assets,
        records=pbm_records,
    )

    data = []

    for asset in assets:
        breakdown = event_map.get(asset.name)

        if breakdown:
            breakdown_start = get_datetime(
                breakdown.breakdown_start_datetime
            )
            resolved = (
                get_datetime(breakdown.resolved_datetime)
                if breakdown.resolved_datetime
                else None
            )

            overlap_start = max(
                breakdown_start,
                hour_start,
            )
            overlap_end = min(
                resolved or hour_end,
                hour_end,
            )

            hours = round(
                max(
                    (
                        overlap_end - overlap_start
                    ).total_seconds() / 3600,
                    0,
                ),
                2,
            )

            is_open_at_end = (
                not resolved
                or resolved > hour_end
            )

            data.append({
                "status": (
                    "❌ OPEN"
                    if is_open_at_end
                    else "✅ CLOSED"
                ),
                "status_key": (
                    "open"
                    if is_open_at_end
                    else "closed"
                ),
                "site": asset.location,
                "plant_no": asset.name,
                "asset_category": asset.asset_category,
                "category_group": asset.category_group,
                "category_order": asset.category_order,
                "item_name": asset.item_name,
                "reason": breakdown.breakdown_reason or "-",
                "start_time": breakdown.breakdown_start_datetime,
                "resolved_time": breakdown.resolved_datetime,
                "open_hours": hours,
                "breakdown_docname": breakdown.name,
                "exclude_from_au": bool(breakdown.get("exclude_from_au")),
                "au_unavailable": bool(breakdown.get("_au_unavailable")),
            })
        else:
            data.append({
                "status": "✅ AVAILABLE",
                "status_key": "available",
                "site": asset.location,
                "plant_no": asset.name,
                "asset_category": asset.asset_category,
                "category_group": asset.category_group,
                "category_order": asset.category_order,
                "item_name": asset.item_name,
                "reason": "-",
                "start_time": "",
                "resolved_time": "",
                "open_hours": 0,
                "breakdown_docname": "",
                "exclude_from_au": False,
                "au_unavailable": False,
            })

    data.sort(key=lambda row: (
        row.get("category_order") or 999,
        row.get("plant_no") or "",
    ))

    availability = get_adt_hourly_availability(
        assets, pbm_records, hour_start, hour_end, now_datetime()
    )

    for row in data:
        if row.get("asset_category") == "ADT":
            row["adt_average_available"] = availability["available"]
            row["adt_fleet_total"] = availability["fleet_total"]
            row["adt_availability_verified"] = availability["verified"]

    return data


def get_report_assets(site=None):
    conditions = [
        "a.docstatus = 1",
        "ifnull(a.location, '') != ''",
        "a.name != 'UIT Main Tank'",
    ]
    values = {}

    if site:
        conditions.append("a.location = %(site)s")
        values["site"] = site

    assets = frappe.db.sql(
        f"""
        SELECT
            a.name,
            a.location,
            a.asset_category,
            a.item_name
        FROM `tabAsset` a
        WHERE {" AND ".join(conditions)}
        ORDER BY a.location, a.asset_category, a.name
        """,
        values,
        as_dict=True,
    )

    filtered_assets = []

    for asset in assets:
        category_group = get_category_group(
            asset.asset_category
        )

        if not category_group:
            continue

        asset.category_group = category_group
        asset.category_order = CATEGORY_ORDER.get(
            category_group,
            999,
        )
        filtered_assets.append(asset)

    return filtered_assets


def get_pbm_records_for_hour(
    asset_names, hour_start, hour_end, *, site=None, assets=None
):
    """Load all permitted PBM records for hourly history and availability."""
    if not asset_names:
        return []

    from engineering.controllers.pbm import get_pbm_records

    source_assets = assets if assets is not None else [
        {"name": name} for name in asset_names
    ]

    return get_pbm_records(
        site, hour_start, hour_end, source_assets,
        include_excluded=True,
        include_all_types=True,
        include_all_docstatuses=True,
    )


def get_adt_hourly_availability(assets, records, start, end, now):
    """Use the same time-weighted calculation as ADT Avail."""
    from engineering.controllers.pbm import get_adt_availability_segments

    adt_assets = [
        asset for asset in assets
        if asset.get("asset_category") == "ADT"
    ]
    all_adts = {
        asset.get("name") for asset in adt_assets
        if asset.get("name")
    }

    if not all_adts:
        return {"available": None, "fleet_total": 0, "verified": False}

    segments = get_adt_availability_segments(
        all_adts, adt_assets, records, start, end, now,
        all_adts=all_adts,
    )

    weighted = 0.0
    minutes = 0.0
    unknown = False

    for segment in segments:
        duration = (
            float(segment["end_minute"])
            - float(segment["start_minute"])
        )
        if duration <= 0:
            continue
        if segment.get("unknown") or segment.get("available") is None:
            unknown = True
        else:
            weighted += float(segment["available"]) * duration
            minutes += duration

    verified = not unknown and abs(minutes - 60) < 0.001

    return {
        "available": weighted / 60 if verified else None,
        "fleet_total": len(all_adts),
        "verified": verified,
    }


def get_breakdowns_for_hour(
    asset_names, hour_start, hour_end, *,
    site=None, assets=None, records=None
):
    """Select one display event per machine without discarding PBM intervals."""
    if not asset_names:
        return {}

    if records is None:
        records = get_pbm_records_for_hour(
            asset_names, hour_start, hour_end,
            site=site, assets=assets,
        )

    asset_names = set(asset_names)
    grouped = {}

    for record in records:
        row = frappe._dict(record)
        asset_name = row.get("asset_name")

        if asset_name not in asset_names:
            continue
        if not row.get("breakdown_start_datetime"):
            continue

        start_time = get_datetime(row.breakdown_start_datetime)
        resolved = (
            get_datetime(row.resolved_datetime)
            if row.get("resolved_datetime") else None
        )
        is_open = not resolved or resolved > hour_end

        try:
            docstatus = int(row.get("docstatus") or 0)
        except (TypeError, ValueError):
            docstatus = 2

        affects_au = (
            not bool(row.get("exclude_from_au"))
            and docstatus < 2
            and row.get("downtime_type") in (
                "Breakdown", "Planned Maintenance"
            )
        )

        grouped.setdefault(asset_name, []).append({
            "row": row,
            "start": start_time,
            "is_open": is_open,
            "affects_au": affects_au,
        })

    event_map = {}

    for asset_name, events in grouped.items():
        eligible_open = [
            e for e in events if e["is_open"] and e["affects_au"]
        ]
        open_events = [e for e in events if e["is_open"]]
        candidates = eligible_open or open_events or events

        selected = max(
            candidates,
            key=lambda e: (
                e["start"],
                str(e["row"].get("modified") or ""),
            ),
        )

        row = selected["row"]
        row["_status"] = "open" if selected["is_open"] else "closed"
        row["_au_unavailable"] = bool(eligible_open)
        event_map[asset_name] = row

    return event_map
