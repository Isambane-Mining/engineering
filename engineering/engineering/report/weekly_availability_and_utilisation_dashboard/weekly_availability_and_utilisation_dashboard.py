# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

import re
from datetime import timedelta
from importlib import import_module

import frappe
from frappe.utils import getdate

industry = import_module(
    "engineering.engineering.report.availability_and_utilisation_engine_(24)."
    "availability_and_utilisation_engine_(24)"
)

CATEGORY_MAP = {
    "ADT": "ADTs",
    "Excavator": "Excavators",
    "Dozer": "Dozers",
}

UI_CATEGORIES = list(CATEGORY_MAP.values())


def execute(filters=None):
    filters = frappe._dict(filters or {})

    from ..availability_util_shared import dashboard_date_range, dashboard_sites

    default_from_date, default_to_date = dashboard_date_range()

    from_date = getdate(filters.get("from_date") or default_from_date)
    to_date = getdate(filters.get("to_date") or default_to_date)

    filters["from_date"] = from_date
    filters["to_date"] = to_date

    industry.check_access()
    requested_sites = dashboard_sites(filters)
    permitted = set(industry.permitted_sites(requested_sites))
    sites = [site for site in requested_sites if site in permitted]
    date_list = get_date_list(from_date, to_date)

    engine_rows = fetch_engine_rows(
        sites,
        from_date,
        to_date,
        filters.get("asset_ownership")
        or "Isambane & Excavo Assets",
    )

    data = []

    for idx, site in enumerate(sites):
        site_rows = [
            row
            for row in engine_rows
            if row.get("site") == site
        ]

        daily_series = build_daily_series(
            site_rows,
            date_list,
        )
        asset_series = build_asset_series(
            site_rows
        )
        avgs = build_weekly_totals(site_rows)

        data.append({
            "site": site,
            "site_order": idx,
            "from_date": from_date,
            "to_date": to_date,
            "date_list_json": frappe.as_json(date_list),
            "averages_json": frappe.as_json(avgs),
            "series_json": frappe.as_json(daily_series),
            "asset_series_json": frappe.as_json(asset_series),
        })

    return get_columns(), data


def get_columns():
    return [
        {
            "label": "Site",
            "fieldname": "site",
            "fieldtype": "Data",
            "width": 180,
        },
        {
            "label": "Site Order",
            "fieldname": "site_order",
            "fieldtype": "Int",
            "width": 80,
            "hidden": 1,
        },
        {
            "label": "From Date",
            "fieldname": "from_date",
            "fieldtype": "Date",
            "width": 110,
        },
        {
            "label": "To Date",
            "fieldname": "to_date",
            "fieldtype": "Date",
            "width": 110,
        },
        {
            "label": "Date List JSON",
            "fieldname": "date_list_json",
            "fieldtype": "Long Text",
            "width": 80,
            "hidden": 1,
        },
        {
            "label": "Averages JSON",
            "fieldname": "averages_json",
            "fieldtype": "Long Text",
            "width": 80,
            "hidden": 1,
        },
        {
            "label": "Daily Series JSON",
            "fieldname": "series_json",
            "fieldtype": "Long Text",
            "width": 80,
            "hidden": 1,
        },
        {
            "label": "Asset Series JSON",
            "fieldname": "asset_series_json",
            "fieldtype": "Long Text",
            "width": 80,
            "hidden": 1,
        },
    ]


def get_date_list(start, end):
    current = start
    out = []

    while current <= end:
        out.append(str(current))
        current += timedelta(days=1)

    return out


def fetch_engine_rows(sites, from_date, to_date, asset_ownership):
    """Use the same permission-checked entry point as the Engine (24) report."""
    if not sites:
        return []

    _, rows, *_ = industry.execute({
        "from_date": from_date,
        "to_date": to_date,
        "sites": sites,
        "formula": "Industry Formula",
        "machine_scope": "All Machines",
        "asset_ownership": (
            "Supplier Assets" if asset_ownership == "Suppliers Assets" else asset_ownership
        ),
    })
    return [
        row for row in rows
        if row.get("is_atomic") and not row.get("is_total_row")
        and row.get("asset_type") in CATEGORY_MAP
    ]


def industry_totals(rows):
    summary = industry.total_row(rows) if rows else {}

    def percent(field):
        value = summary.get(field)
        return None if value is None else value * 100

    return {
        "avail": percent("availability_percent"),
        "util": percent("utilisation_percent"),
    }


def build_daily_series(rows, date_list):
    grouped = {}
    for row in rows:
        date = str(row.get("shift_date") or "")
        label = CATEGORY_MAP[row["asset_type"]]
        grouped.setdefault((label, date), []).append(row)
        grouped.setdefault(("All", date), []).append(row)

    return {
        label: [
            {"date": date, **industry_totals(grouped.get((label, date), []))}
            for date in date_list
        ]
        for label in [*UI_CATEGORIES, "All"]
    }


def build_asset_series(rows):
    grouped = {}
    for row in rows:
        fleet = row.get("fleet_number")
        if fleet:
            grouped.setdefault((row["asset_type"], fleet), []).append(row)

    output = {label: [] for label in UI_CATEGORIES}
    for (category, fleet), source_rows in grouped.items():
        output[CATEGORY_MAP[category]].append({
            "plant_no": fleet,
            **industry_totals(source_rows),
        })

    for items in output.values():
        items.sort(key=lambda item: natural_sort_key(item["plant_no"]))
    return output


def build_weekly_totals(rows):
    grouped = {}
    for row in rows:
        grouped.setdefault(row["asset_type"], []).append(row)
    return {
        label: industry_totals(grouped.get(category, []))
        for category, label in CATEGORY_MAP.items()
    }


def natural_sort_key(value):
    value = str(value or "")

    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", value)
    ]
