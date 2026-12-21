from engineering.controllers.engineering_legals_rules import filter_expiry_range, optional_snapshot_fields
from engineering.controllers import engineering_legals_transfers as transfers
import csv
import io
import os
import re
import zipfile

import frappe
from frappe.utils import getdate, add_days, today, now_datetime
EXCLUDED_SITES = ("Duplicate Assets",)
from collections import defaultdict
from urllib.parse import quote






def _get_asset_site_field():
    meta = frappe.get_meta("Asset")

    for fn in ("location", "site", "custom_location", "custom_site"):
        if meta.has_field(fn):
            return fn

    return None


@frappe.whitelist()
def get_assets(site=None, section=None, asset=None, as_at_date=None, bucket=None, from_expiry_date=None, to_expiry_date=None):
    from engineering.engineering.report.engineering_legals_report.engineering_legals_report import _assets_view

    as_at = getdate(as_at_date) if as_at_date else frappe.utils.getdate()
    cols, rows, msg, chart = _assets_view(
        as_at,
        site,
        section,
        asset,
        bucket,
        getdate(from_expiry_date) if from_expiry_date else None,
        getdate(to_expiry_date) if to_expiry_date else None,
    )
    return {"rows": rows}


@frappe.whitelist()
def get_asset_category_counts(site=None):
    """
    Returns counts of Assets per Asset Category for the selected Site (Location).
    Output: [{"category":"ADT","count":15}, ...]
    """
    asset_dt = "Asset"
    meta = frappe.get_meta(asset_dt)

    # choose which field holds site/location on Asset
    site_field = None
    for fn in ("location", "site", "custom_location", "custom_site"):
        if meta.has_field(fn):
            site_field = fn
            break

    # group by asset_category
    if not meta.has_field("asset_category"):
        return []

    included = (
        "LDV",
        "ADT",
        "Excavator",
        "Dozer",
        "Diesel Bowsers",
        "Drills",
        "Water Bowser",
        "Service Truck",
        "Grader",
        "TLB",
        "Loader",
        "Lightning Plant",
        "Water pump",
    )

    rows = frappe.get_all(
        "Asset", filters={"docstatus": 1, "asset_category": ["in", included]},
        fields=["name", "asset_category", site_field or "name"], limit_page_length=0,
    )
    assets = [frappe._dict(name=r.name, location=r.get(site_field)) for r in rows]
    now = now_datetime()
    histories = transfers.load_histories(assets, now.date())
    counts = defaultdict(int)
    for row in rows:
        owner = transfers.responsible_site(histories.get(row.name), now)
        if owner and owner not in EXCLUDED_SITES and (not site or owner == site):
            counts[row.asset_category] += 1
    return [{"category": category, "count": count} for category, count in
            sorted(counts.items(), key=lambda item: (-item[1], item[0]))]





RECENTLY_DONE_EARLY_DAYS = 10
RECENTLY_DONE_LATE_DAYS = 15


def _get_expiry_bucket(expiry_date, as_at):
    if not expiry_date:
        return ""

    days_left = (getdate(expiry_date) - as_at).days

    if days_left < 0:
        return "Overdue"
    if days_left <= 7:
        return "0-7 days"
    if days_left <= 14:
        return "8-14 days"
    if days_left <= 21:
        return "15-21 days"
    if days_left <= 28:
        return "22-28 days"

    return ""


def _is_recently_done(previous_expiry_date, latest_start_date):
    if not previous_expiry_date or not latest_start_date:
        return False

    previous_expiry_date = getdate(previous_expiry_date)
    latest_start_date = getdate(latest_start_date)

    window_start = add_days(previous_expiry_date, -RECENTLY_DONE_EARLY_DAYS)
    window_end = add_days(previous_expiry_date, RECENTLY_DONE_LATE_DAYS)

    return window_start <= latest_start_date <= window_end


def _build_combined_status(latest_doc, previous_doc, as_at):
    statuses = []

    prev_expiry = previous_doc.get("expiry_date") if previous_doc else None
    latest_start = latest_doc.get("start_date")
    latest_expiry = latest_doc.get("expiry_date")

    is_recent = _is_recently_done(prev_expiry, latest_start)
    expiry_bucket = _get_expiry_bucket(latest_expiry, as_at)

    if is_recent:
        statuses.append("✅ Recently done")

    if expiry_bucket and not (is_recent and expiry_bucket == "Overdue"):
        if expiry_bucket == "Overdue":
            statuses.append("❌ Overdue")
        else:
            statuses.append(expiry_bucket)

    return " | ".join(statuses) if statuses else "-"



def _get_service_msr_rows(site=None, asset=None, asset_category=None):
    filters = [
        ["docstatus", "<", 2],
        ["service_breakdown", "=", "Service"],
        ["site", "not in", EXCLUDED_SITES],
    ]

    if site:
        filters.append(["site", "=", site])

    if asset:
        filters.append(["asset", "=", asset])

    if asset_category:
        filters.append(["asset_category", "=", asset_category])

    rows = frappe.get_all(
        "Mechanical Service Report",
        filters=filters,
        fields=[
            "name",
            "site",
            "asset",
            "service_date",
            "service_interval",
            "current_hours",
            "plant_man_forman_name",
            "artisan_fullname",
            "description_of_work_done",
            "attach",
            "modified",
        ],
        order_by="service_date desc, modified desc",
        limit_page_length=0,
    )

    out = []
    for r in rows:
        out.append({
            "name": r.get("name"),
            "site": r.get("site"),
            "section": "Machine Service Records",
            "fleet_number": r.get("asset"),
            "start_date": r.get("service_date"),
            "expiry_date": None,
            "modified": r.get("modified"),
            "attach_paper": r.get("attach"),
            "status": f"Service | {r.get('service_interval') or '-'}",
            "record_url": f"/app/mechanical-service-report/{quote(r.get('name') or '')}",
            "service_interval": r.get("service_interval"),
            "current_hours": r.get("current_hours"),
            "plant_man_name": r.get("plant_man_forman_name"),
            "artisan_fullname": r.get("artisan_fullname"),
            "description_of_work_done": r.get("description_of_work_done"),
        })

    return out


@frappe.whitelist()
def get_category_summary(site=None, asset_category=None, section=None, from_expiry_date=None, to_expiry_date=None):
    if not asset_category:
        return {"rows": [], "sections": []}

    site_field = _get_asset_site_field()

    asset_filters = {
        "docstatus": 1,
        "asset_category": asset_category,
    }
    asset_records = frappe.get_all(
        "Asset", filters=asset_filters, fields=list(dict.fromkeys(["name", site_field or "name"])),
        limit_page_length=0,
    )
    assets = [frappe._dict(name=row.name, location=row.get(site_field)) for row in asset_records]
    fleet_numbers = [row.name for row in assets]

    out = []
    as_at = getdate(today())

    snapshot_fields = optional_snapshot_fields()
    if fleet_numbers and (section != "Machine Service Records" or snapshot_fields):
        legal_filters = [
            ["docstatus", "<", 2],
            ["fleet_number", "in", fleet_numbers],
        ]
        if section:
            legal_filters.append(["sections", "=", section])
        if section == "Machine Service Records":
            legal_filters.append(["expiry_rule_source", "=", "Site Configuration"])


        docs = frappe.get_all(
            "Engineering Legals",
            filters=legal_filters,
            fields=[
                "name",
                "site",
                "sections",
                "fleet_number",
                "start_date",
                "creation",
                "expiry_date",
                "modified",
                "attach_paper",
                "vehicle_type",
                "lifting_type",
            ] + snapshot_fields,
            order_by="fleet_number asc, sections asc, start_date desc, expiry_date desc, modified desc",
            limit_page_length=0,
        )

        current = transfers.report_documents(docs, assets, as_at)
        for latest_doc in filter_expiry_range(current, from_expiry_date, to_expiry_date):
            current_site = latest_doc["responsible_site"]
            if site and current_site != site:
                continue
            # The receiving site gets the countdown, not a second copy of the paper.
            origin_record = latest_doc.get("site") == current_site
            if latest_doc["carried_from"]:
                days = (getdate(latest_doc["expiry_date"]) - as_at).days
                base_status = (
                    f"{days} day{'s' if days != 1 else ''} left" if days >= 0
                    else f"Overdue by {-days} day{'s' if days != -1 else ''}"
                )
            elif latest_doc["transfer_review"]:
                base_status = ""
            else:
                base_status = _build_combined_status(latest_doc, latest_doc["previous_document"], as_at)
            out.append({
                "name": latest_doc.get("name") if origin_record else None,
                "site": current_site,
                "section": latest_doc["sections"],
                "fleet_number": latest_doc["fleet_number"],
                "start_date": latest_doc.get("start_date"),
                "expiry_date": latest_doc.get("expiry_date"),
                "modified": latest_doc.get("modified") if origin_record else None,
                "attach_paper": latest_doc.get("attach_paper") if origin_record else None,
                "record_url": f"/app/engineering-legals/{quote(latest_doc.get('name') or '')}" if origin_record else None,
                "status": transfers.status_label(latest_doc, base_status),
            })

    if not section or section == "Machine Service Records":
        out.extend(_get_service_msr_rows(site=site, asset_category=asset_category))

    out.sort(key=lambda x: (
        (x.get("section") or "").lower(),
        (x.get("fleet_number") or "").lower(),
        str(x.get("start_date") or "")
    ))

    sections = sorted({
        (r.get("section") or "").strip()
        for r in out
        if (r.get("section") or "").strip()
    })

    return {
        "rows": out,
        "sections": sections,
    }
























@frappe.whitelist()
def get_recent_submitted_legals(site=None, asset=None, days=10, as_at_date=None):
    base = getdate(as_at_date) if as_at_date else today()
    cutoff = add_days(base, -int(days or 10))
    """
    Returns last N days submitted Engineering Legals (docstatus=1),
    filtered by the site on the original record.
    """

    filters = {
        "docstatus": 1,
        "modified": (">=", cutoff),
    }
    if asset:
        filters["fleet_number"] = asset

    rows = frappe.get_all(
        "Engineering Legals",
        filters=filters,
        fields=["name", "site", "fleet_number", "modified"],
        order_by="modified desc",
        limit_page_length=200,
    )

    out = []
    for r in rows:
        fleet = (r.get("fleet_number") or "").strip()
        current_site = (r.get("site") or "").strip()

        if not fleet:
            continue
        if current_site in EXCLUDED_SITES:
            continue
        if site and current_site != site:
            continue

        out.append({"name": r["name"], "fleet_number": fleet})

    return out

























@frappe.whitelist()
def get_doc_history_tree_meta(site=None, section=None, asset=None, from_expiry_date=None, to_expiry_date=None):
    counts = defaultdict(lambda: defaultdict(lambda: defaultdict(int)))

    legal_filters = [["docstatus", "<", 2]]
    if section:
        legal_filters.append(["sections", "=", section])
    if asset:
        legal_filters.append(["fleet_number", "=", asset])

    if from_expiry_date:
        legal_filters.append(["expiry_date", ">=", getdate(from_expiry_date)])
    if to_expiry_date:
        legal_filters.append(["expiry_date", "<=", getdate(to_expiry_date)])

    legal_rows = frappe.get_all(
        "Engineering Legals",
        filters=legal_filters,
        fields=["site", "sections", "fleet_number"],
        order_by="site asc, sections asc, fleet_number asc",
        limit_page_length=0,
    )

    for r in legal_rows:
        fleet = (r.get("fleet_number") or "Unknown").strip()
        st = (r.get("site") or "Unknown").strip()
        sec = (r.get("sections") or "Unknown").strip()

        if st in EXCLUDED_SITES:
            continue
        if site and st != site:
            continue

        counts[st][sec][fleet] += 1

    if not section or section == "Machine Service Records":
        msr_filters = [
            ["docstatus", "<", 2],
            ["service_breakdown", "=", "Service"],
            ["site", "not in", EXCLUDED_SITES],
        ]
        if site:
            msr_filters.append(["site", "=", site])
        if asset:
            msr_filters.append(["asset", "=", asset])

        msr_rows = frappe.get_all(
            "Mechanical Service Report",
            filters=msr_filters,
            fields=["site", "asset"],
            order_by="site asc, asset asc",
            limit_page_length=0,
        )

        for r in msr_rows:
            st = (r.get("site") or "Unknown").strip()
            sec = "Machine Service Records"
            fleet = (r.get("asset") or "Unknown").strip()
            counts[st][sec][fleet] += 1

    out_sites = []
    for st in sorted(counts.keys()):
        st_node = {"label": st, "count": 0, "children": []}
        for sec in sorted(counts[st].keys()):
            sec_node = {"label": sec, "count": 0, "children": []}
            for fleet in sorted(counts[st][sec].keys()):
                n = int(counts[st][sec][fleet])
                sec_node["children"].append({"label": fleet, "count": n})
                sec_node["count"] += n
                st_node["count"] += n
            st_node["children"].append(sec_node)
        out_sites.append(st_node)

    return {"tree": out_sites}




































def _stored_history_site_filter(site):
    return ["site", "is", "not set"] if site == "Unknown" else ["site", "=", site]


@frappe.whitelist()
def get_doc_history_docs(site=None, section=None, fleet_number=None, asset=None, from_expiry_date=None, to_expiry_date=None, limit=50, offset=0):
    if not fleet_number:
        return {"rows": [], "limit": int(limit or 50), "offset": int(offset or 0)}

    if section == "Machine Service Records":
        include_configured = bool(optional_snapshot_fields())
        page_offset, page_limit = int(offset or 0), int(limit or 50)
        filters = [
            ["docstatus", "<", 2],
            ["service_breakdown", "=", "Service"],
            ["site", "not in", EXCLUDED_SITES],
            ["asset", "=", fleet_number],
        ]
        if site:
            filters.append(["site", "=", site])
        if asset:
            filters.append(["asset", "=", asset])

        rows = frappe.get_all(
            "Mechanical Service Report",
            filters=filters,
            fields=["name", "service_date", "modified", "attach"],
            order_by="service_date desc, modified desc",
            limit_start=0 if include_configured else page_offset,
            limit_page_length=page_offset + page_limit if include_configured else page_limit,
        )

        out = []
        for r in rows:
            out.append({
                "name": r.get("name"),
                "fleet_number": fleet_number,
                "start_date": r.get("service_date"),
                "expiry_date": None,
                "modified": r.get("modified"),
                "attach_paper": r.get("attach"),
                "record_url": f"/app/mechanical-service-report/{quote(r.get('name') or '')}",
            })

        if include_configured:
            legal_filters = [
                ["docstatus", "<", 2],
                ["fleet_number", "=", fleet_number],
                ["sections", "=", "Machine Service Records"],
                ["expiry_rule_source", "=", "Site Configuration"],
            ]
            if site:
                legal_filters.append(_stored_history_site_filter(site))
            if asset:
                legal_filters.append(["fleet_number", "=", asset])
            if from_expiry_date:
                legal_filters.append(["expiry_date", ">=", getdate(from_expiry_date)])
            if to_expiry_date:
                legal_filters.append(["expiry_date", "<=", getdate(to_expiry_date)])
            legal_rows = frappe.get_all(
                "Engineering Legals", filters=legal_filters,
                fields=["name", "site", "fleet_number", "start_date", "expiry_date", "modified", "attach_paper"],
                order_by="start_date desc, modified desc", limit_start=0,
                limit_page_length=page_offset + page_limit,
            )
            out.extend(dict(r, record_url=f"/app/engineering-legals/{quote(r.get('name') or '')}") for r in legal_rows)
            out.sort(key=lambda r: (str(r.get("start_date") or ""), str(r.get("modified") or "")), reverse=True)
            out = out[page_offset:page_offset + page_limit]
        return {"rows": out, "limit": page_limit, "offset": page_offset}

    filters = [["docstatus", "<", 2], ["fleet_number", "=", fleet_number]]
    if site:
        filters.append(_stored_history_site_filter(site))
    if site != "Unknown":
        filters.append(["site", "not in", EXCLUDED_SITES])
    if section:
        filters.append(["sections", "=", section])
    if asset:
        filters.append(["fleet_number", "=", asset])

    if from_expiry_date:
        filters.append(["expiry_date", ">=", getdate(from_expiry_date)])
    if to_expiry_date:
        filters.append(["expiry_date", "<=", getdate(to_expiry_date)])

    rows = frappe.get_all(
        "Engineering Legals",
        filters=filters,
        fields=["name", "site", "fleet_number", "start_date", "expiry_date", "modified", "attach_paper"],
        order_by="start_date desc, modified desc",
        limit_start=int(offset or 0),
        limit_page_length=int(limit or 50),
    )

    out = []
    for r in rows:
        x = dict(r)
        x["record_url"] = f"/app/engineering-legals/{quote(r.get('name') or '')}"
        out.append(x)

    return {"rows": out, "limit": int(limit or 50), "offset": int(offset or 0)}
































@frappe.whitelist()
def get_doc_history_tree(site=None, section=None):
    """
    Doc History tree (ALL records):
      Site (filtered) -> Sections -> Fleet -> Docs
    """
    filters = [["docstatus", "<", 2], ["site", "not in", EXCLUDED_SITES]]
    if site:
        filters.append(["site", "=", site])
    if section:
        filters.append(["sections", "=", section])

    rows = frappe.get_all(
        "Engineering Legals",
        filters=filters,
        fields=[
            "name",
            "site",
            "sections",
            "fleet_number",
            "start_date",
            "expiry_date",
            "modified",
        ],
        order_by="site asc, sections asc, fleet_number asc, modified desc",
        limit_page_length=5000,
    )

    # Site -> Section -> Fleet -> Docs
    tree = {}
    for r in rows:
        st = (r.get("site") or "Unknown").strip()
        sec = (r.get("sections") or "Unknown").strip()
        fleet = (r.get("fleet_number") or "Unknown").strip()

        tree.setdefault(st, {}).setdefault(sec, {}).setdefault(fleet, []).append(
            {
                "name": r.get("name"),
                "fleet_number": r.get("fleet_number"),
                "start_date": r.get("start_date"),
                "expiry_date": r.get("expiry_date"),
                "modified": r.get("modified"),
                "site": st,
                "section": sec,
            }
        )

    out_sites = []
    for st, sections in tree.items():
        st_count = sum(len(docs) for fleets in sections.values() for docs in fleets.values())
        st_node = {"label": st, "count": st_count, "children": []}

        for sec, fleets in sections.items():
            sec_count = sum(len(docs) for docs in fleets.values())
            sec_node = {"label": sec, "count": sec_count, "children": []}

            for fleet, docs in fleets.items():
                sec_node["children"].append({"label": fleet, "count": len(docs), "rows": docs})

            sec_node["children"].sort(key=lambda x: x["label"])
            st_node["children"].append(sec_node)

        st_node["children"].sort(key=lambda x: x["label"])
        out_sites.append(st_node)

    out_sites.sort(key=lambda x: x["label"])

    return {"tree": out_sites}





def _safe_export_name(value, fallback="Unknown"):
    value = str(value or "").strip() or fallback
    value = re.sub(r'[<>:"/\\|?*]+', "-", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:120] or fallback


def _get_file_doc_from_url(file_url):
    if not file_url:
        return None

    candidates = {
        file_url,
        file_url.replace("/private/files/", "/files/"),
        file_url.replace("/files/", "/private/files/"),
    }

    for url in candidates:
        file_name = frappe.db.get_value("File", {"file_url": url}, "name")
        if file_name:
            return frappe.get_doc("File", file_name)

    return None


def _add_file_to_zip(zip_file, row, manifest_rows, used_paths):
    file_url = (row.get("attach_paper") or "").strip()

    manifest_row = {
        "record_type": row.get("record_type") or "",
        "record_name": row.get("name") or "",
        "site": row.get("site") or "",
        "fleet_number": row.get("fleet_number") or "",
        "section": row.get("section") or "",
        "start_date": row.get("start_date") or "",
        "expiry_date": row.get("expiry_date") or "",
        "modified": row.get("modified") or "",
        "source_file": file_url,
        "exported_file": "",
        "status": "",
    }

    if not file_url:
        manifest_row["status"] = "Missing attachment"
        manifest_rows.append(manifest_row)
        return 0

    file_doc = _get_file_doc_from_url(file_url)
    if not file_doc:
        manifest_row["status"] = "File record not found"
        manifest_rows.append(manifest_row)
        return 0

    content = file_doc.get_content()
    if content is None:
        manifest_row["status"] = "File content not readable"
        manifest_rows.append(manifest_row)
        return 0

    if isinstance(content, str):
        content = content.encode("utf-8")

    original_filename = _safe_export_name(file_doc.file_name or os.path.basename(file_url), "document.pdf")
    site = _safe_export_name(row.get("site"), "Unknown Site")
    fleet = _safe_export_name(row.get("fleet_number"), "No Fleet")
    section = _safe_export_name(row.get("section"), "Unclassified")
    doc_date = _safe_export_name(row.get("start_date") or row.get("expiry_date"), "No Date")
    record_name = _safe_export_name(row.get("name"), "Record")

    zip_path = f"{site}/{fleet}/{section}/{doc_date} - {record_name} - {original_filename}"

    base, ext = os.path.splitext(zip_path)
    counter = 2
    while zip_path in used_paths:
        zip_path = f"{base} ({counter}){ext}"
        counter += 1

    used_paths.add(zip_path)
    zip_file.writestr(zip_path, content)

    manifest_row["exported_file"] = zip_path
    manifest_row["status"] = "Exported"
    manifest_rows.append(manifest_row)
    return 1


@frappe.whitelist()
def export_filtered_documents(site=None, section=None, asset=None, from_expiry_date=None, to_expiry_date=None):
    legal_rows = []

    if section != "Machine Service Records" or optional_snapshot_fields():
        legal_filters = [["docstatus", "<", 2], ["site", "not in", EXCLUDED_SITES]]

        if site:
            legal_filters.append(["site", "=", site])
        if section:
            legal_filters.append(["sections", "=", section])
        if section == "Machine Service Records":
            legal_filters.append(["expiry_rule_source", "=", "Site Configuration"])
        if asset:
            legal_filters.append(["fleet_number", "=", asset])
        if from_expiry_date:
            legal_filters.append(["expiry_date", ">=", getdate(from_expiry_date)])
        if to_expiry_date:
            legal_filters.append(["expiry_date", "<=", getdate(to_expiry_date)])

        legal_rows = frappe.get_all(
            "Engineering Legals",
            filters=legal_filters,
            fields=[
                "name",
                "site",
                "sections",
                "fleet_number",
                "start_date",
                "expiry_date",
                "modified",
                "attach_paper",
            ],
            order_by="site asc, fleet_number asc, sections asc, start_date desc, modified desc",
            limit_page_length=0,
        )

        for row in legal_rows:
            row["record_type"] = "Engineering Legals"
            row["section"] = row.get("sections")

    msr_rows = []

    if not section or section == "Machine Service Records":
        msr_filters = [
            ["docstatus", "<", 2],
            ["service_breakdown", "=", "Service"],
            ["site", "not in", EXCLUDED_SITES],
        ]

        if site:
            msr_filters.append(["site", "=", site])
        if asset:
            msr_filters.append(["asset", "=", asset])
        if from_expiry_date:
            msr_filters.append(["service_date", ">=", getdate(from_expiry_date)])
        if to_expiry_date:
            msr_filters.append(["service_date", "<=", getdate(to_expiry_date)])

        msr_rows = frappe.get_all(
            "Mechanical Service Report",
            filters=msr_filters,
            fields=["name", "site", "asset", "service_date", "modified", "attach"],
            order_by="site asc, asset asc, service_date desc, modified desc",
            limit_page_length=0,
        )

        for row in msr_rows:
            row["record_type"] = "Mechanical Service Report"
            row["section"] = "Machine Service Records"
            row["fleet_number"] = row.get("asset")
            row["start_date"] = row.get("service_date")
            row["expiry_date"] = None
            row["attach_paper"] = row.get("attach")

    rows = list(legal_rows) + list(msr_rows)

    if not rows:
        frappe.throw("No documents found for the selected filters.")

    zip_buffer = io.BytesIO()
    manifest_rows = []
    used_paths = set()
    files_added = 0

    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zip_file:
        for row in rows:
            files_added += _add_file_to_zip(zip_file, row, manifest_rows, used_paths)

        manifest_buffer = io.StringIO()
        fieldnames = [
            "record_type",
            "record_name",
            "site",
            "fleet_number",
            "section",
            "start_date",
            "expiry_date",
            "modified",
            "source_file",
            "exported_file",
            "status",
        ]
        writer = csv.DictWriter(manifest_buffer, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(manifest_rows)

        zip_file.writestr("Export Manifest.csv", manifest_buffer.getvalue())

    if files_added == 0:
        frappe.throw("No attached files could be exported. Check the Export Manifest rules/attachments.")

    timestamp = now_datetime().strftime("%Y%m%d_%H%M%S")
    frappe.local.response.filename = f"Engineering_Legals_Export_{timestamp}.zip"
    frappe.local.response.filecontent = zip_buffer.getvalue()
    frappe.local.response.type = "download"
