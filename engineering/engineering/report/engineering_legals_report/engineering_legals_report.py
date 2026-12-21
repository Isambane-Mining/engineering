from engineering.controllers.engineering_legals_rules import filter_expiry_range, optional_snapshot_fields, skip_no_expiry_section
from engineering.controllers import engineering_legals_transfers as transfers
# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

# import frappe



import frappe
from frappe.utils import getdate, today
from collections import defaultdict
from frappe.query_builder import DocType
from engineering.engineering.report.engineering_legals_report.fetch_second_table import (
    _get_expiry_bucket,
)


NO_EXPIRY_SECTIONS = (
    "Machine Service Records",
    "Service Schedule",
    "Wearcheck",
)


def _get_asset_site_field():
    meta = frappe.get_meta("Asset")

    for fn in ("location", "site", "custom_location", "custom_site"):
        if meta.has_field(fn):
            return fn

    return None


def _get_asset_site_map(asset_names):
    # Many legal records can point to the same asset; bind each name once.
    asset_names = list(dict.fromkeys(a for a in (asset_names or []) if a))
    if not asset_names:
        return {}

    site_field = _get_asset_site_field()
    if not site_field:
        return {}

    Asset = DocType("Asset")

    rows = (
        frappe.qb.from_(Asset)
        .select(
            Asset.name,
            getattr(Asset, site_field).as_("current_site"),
        )
        .where(Asset.name.isin(asset_names))
    ).run(as_dict=True)

    return {
        (r.get("name") or "").strip(): (r.get("current_site") or "").strip()
        for r in rows
    }





def execute(filters=None):
    filters = filters or {}

    as_at = getdate(today())
    site = (filters.get("site") or "").strip() or None
    section = (filters.get("section") or "").strip() or None
    asset = (filters.get("asset") or "").strip() or None
    from_expiry_date = getdate(filters.get("from_expiry_date")) if filters.get("from_expiry_date") else None
    to_expiry_date = getdate(filters.get("to_expiry_date")) if filters.get("to_expiry_date") else None
    view = (filters.get("view") or "Summary").strip() or "Summary"
    bucket = (filters.get("bucket") or "").strip() or None

    # Click behaviour:
    # - Summary view (default): show section rows + bucket counts
    # - Assets view: show list of assets inside one chosen bucket (and optional section/asset)
    if view == "Assets" and bucket:
        return _assets_view(as_at, site, section, asset, bucket, from_expiry_date, to_expiry_date)

    return _summary_view(as_at, site, section, asset, from_expiry_date, to_expiry_date)


def _active_expiring_documents(as_at, site, section, asset, from_expiry, to_expiry):
    filters = [["docstatus", "<", 2], ["fleet_number", "is", "set"]]
    if section:
        filters.append(["sections", "=", section])
    if asset:
        filters.append(["fleet_number", "=", asset])
    docs = frappe.get_all(
        "Engineering Legals", filters=filters,
        fields=[
            "name", "site", "sections", "fleet_number", "start_date", "creation",
            "expiry_date", "modified", "vehicle_type", "lifting_type",
        ] + optional_snapshot_fields(),
        limit_page_length=0,
    )
    locations = _get_asset_site_map([d.get("fleet_number") for d in docs])
    assets = [frappe._dict(name=name, location=location) for name, location in locations.items()]
    current = transfers.report_documents(docs, assets, as_at)
    return [
        d for d in filter_expiry_range(current, from_expiry, to_expiry)
        if d.get("expiry_date") and not skip_no_expiry_section(d, NO_EXPIRY_SECTIONS)
        and (not site or d["responsible_site"] == site)
    ]


_BUCKET_KEYS = {
    "Overdue": "overdue", "0-7 days": "d0_7", "8-14 days": "d8_14",
    "15-21 days": "d15_21", "22-28 days": "d22_28",
    transfers.TRANSFER_REVIEW: "transfer_review",
}


def _document_bucket(doc, as_at):
    if doc["transfer_review"]:
        return transfers.TRANSFER_REVIEW
    return _get_expiry_bucket(doc["expiry_date"], as_at)


def _summary_view(as_at, site, section, asset, from_expiry_date=None, to_expiry_date=None):
    columns = [
        {"label": "Section", "fieldname": "section", "fieldtype": "Data", "width": 220},
        {"label": "🔴 Overdue", "fieldname": "overdue", "fieldtype": "Int", "width": 110},
        {"label": "🟠 0–7", "fieldname": "d0_7", "fieldtype": "Int", "width": 90},
        {"label": "🟡 8–14", "fieldname": "d8_14", "fieldtype": "Int", "width": 90},
        {"label": "🟩 15–21", "fieldname": "d15_21", "fieldtype": "Int", "width": 95},
        {"label": "🟦 22–28", "fieldname": "d22_28", "fieldtype": "Int", "width": 95},
        {"label": "Transfer review", "fieldname": "transfer_review", "fieldtype": "Int", "width": 130},
    ]
    summary = defaultdict(lambda: dict.fromkeys(_BUCKET_KEYS.values(), 0))
    for doc in _active_expiring_documents(as_at, site, section, asset, from_expiry_date, to_expiry_date):
        sec = doc["sections"]
        row = summary[sec]
        row["section"] = sec
        bucket = _BUCKET_KEYS.get(_document_bucket(doc, as_at))
        if bucket:
            row[bucket] += 1

    return columns, [summary[sec] for sec in sorted(summary)], None, None


def _assets_view(as_at, site, section, asset, bucket, from_expiry_date=None, to_expiry_date=None):
    columns = [
        {"label": "Asset", "fieldname": "asset", "fieldtype": "Link", "options": "Asset", "width": 130},
        {"label": "Site", "fieldname": "site", "fieldtype": "Link", "options": "Location", "width": 120},
        {"label": "Section", "fieldname": "section", "fieldtype": "Data", "width": 170},
        {"label": "Start Date", "fieldname": "start_date", "fieldtype": "Date", "width": 110},
        {"label": "Expiry Date", "fieldname": "expiry_date", "fieldtype": "Date", "width": 110},
        {"label": "Days Left", "fieldname": "days_left", "fieldtype": "Int", "width": 90},
        {"label": "Status", "fieldname": "status", "fieldtype": "Data", "width": 240},
    ]
    data = []
    for doc in _active_expiring_documents(as_at, site, section, asset, from_expiry_date, to_expiry_date):
        status = _document_bucket(doc, as_at)
        if _BUCKET_KEYS.get(status) != bucket:
            continue
        expiry = doc["expiry_date"]
        data.append({
            "asset": doc["fleet_number"], "site": doc["responsible_site"], "section": doc["sections"],
            "start_date": doc.get("start_date"), "expiry_date": expiry,
            "days_left": None if doc["transfer_review"] else (getdate(expiry) - as_at).days,
            "status": transfers.status_label(doc, status),
        })

    data.sort(key=lambda row: (
        row["days_left"] if row["days_left"] is not None else 999999, row["section"], row["asset"],
    ))
    return columns, data, f"Assets view: Bucket={bucket}, As-at={as_at}", None
