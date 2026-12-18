from collections import defaultdict
from datetime import timedelta

import frappe
from frappe.utils import add_days, get_datetime, getdate

from engineering.controllers import asset_site_history
from engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation import (
    _exclusion_windows,
)


START_HOUR = 6
RESOLVED_STATUS = "3"

SATURDAY_15_00_SITES = {
    "uitgevallen",
    "koppie",
    "kriel rehabilitation",
    "bankfontein",
}

SATURDAY_18_06_SITES = {
    "klipfontein",
    "gwab",
}




def execute(filters=None):
    filters = filters or {}

    site = (
        (
            filters.get("site")
            or filters.get("location")
            or frappe.defaults.get_user_default("location")
            or ""
        )
    ).strip()

    if not site:
        frappe.throw("Site is required (set the Site filter at the top of the report).")

    asset_category = (filters.get("asset_category") or "").strip()

    start_date = getdate(filters.get("start_date"))
    end_date = getdate(filters.get("end_date") or filters.get("start_date"))

    if end_date < start_date:
        frappe.throw("End Date must be >= Start Date")

    max_slots = _get_max_slots_for_range(site, start_date, end_date)
    columns = _get_columns(max_slots)

    assets = _add_site_history(_get_assets(site, asset_category), site, asset_category, start_date, end_date)
    hourly_presence_map, hourly_active_map = _get_hourly_activity_maps(
        site=site,
        start_date=start_date,
        end_date=end_date,
    )

    data = []
    row_no = 1
    show_date_in_asset = start_date != end_date

    d = start_date
    while d <= end_date:
        window_cfg = _get_window_config(site, d)
        window_start = window_cfg["window_start"]
        window_end = window_cfg["window_end"]
        slot_count = window_cfg["slot_count"]

        shift_system = _get_shift_system(site, d)
        fixed = _fixed_windows(site, d, window_start, shift_system)

        intervals_map = _get_breakdown_intervals_map(
            site=site,
            asset_list=[a["plant_no"] for a in assets],
            window_start=window_start,
            window_end=window_end,
        )

        for asset in assets:
            timeline = asset.get("site_timeline")
            if timeline and site not in asset_site_history.sites_during(timeline, window_start, window_end):
                continue  # the machine was at another site all day

            asset_id = asset.get("asset_id") or ""
            plant_no = asset.get("plant_no") or asset_id
            asset_cat = (asset.get("asset_category") or "").strip()
            asset_keys = _asset_match_keys(asset_id, plant_no)

            breakdown_intervals = intervals_map.get(plant_no) or intervals_map.get(asset_id) or []

            display_asset = plant_no
            if show_date_in_asset:
                display_asset = f"{plant_no} ({d})"

            row = {"no": row_no, "asset": display_asset}

            for i, (hs, he) in enumerate(_hour_slots(window_start, slot_count)):
                cell_value = ""

                if timeline and asset_site_history.site_at(timeline, hs) != site:
                    pass  # the machine was at another site this hour

                elif _overlaps_any(hs, he, fixed["startup"]):
                    cell_value = "S"

                elif _overlaps_any(hs, he, fixed["fatigue"]):
                    cell_value = "F"

                else:
                    breakdown_info = _get_breakdown_doc_for_slot(hs, he, breakdown_intervals)

                    if breakdown_info:
                        breakdown_docname = breakdown_info.get("parent_breakdown") or ""
                        downtime_type = breakdown_info.get("downtime_type") or ""
                        cell_value = f"B::{breakdown_docname}::{downtime_type}"

                    elif _is_green_standby_candidate(asset_cat):
                        # Standby only for exact hours that exist in Hourly Production
                        if hs in hourly_presence_map:
                            active_assets = hourly_active_map.get(hs, set())
                            if not (asset_keys & active_assets):
                                cell_value = "G"

                row[f"h_{i:02d}"] = cell_value

            for i in range(slot_count, max_slots):
                row[f"h_{i:02d}"] = ""

            row["end_marker"] = ""
            data.append(row)
            row_no += 1

        d = add_days(d, 1)

    return columns, data


def _get_max_slots_for_range(site, start_date, end_date):
    max_slots = 0
    d = start_date
    while d <= end_date:
        cfg = _get_window_config(site, d)
        max_slots = max(max_slots, cfg["slot_count"])
        d = add_days(d, 1)
    return max_slots or 24


def _get_window_config(site, shift_date):
    loc = (site or "").strip().lower()
    window_start = get_datetime(f"{shift_date} {START_HOUR:02d}:00:00")

    if shift_date.weekday() == 5 and loc in SATURDAY_15_00_SITES:
        return {
            "window_start": window_start,
            "window_end": get_datetime(f"{shift_date} 23:59:59"),
            "slot_count": 18,
        }

    return {
        "window_start": window_start,
        "window_end": get_datetime(f"{add_days(shift_date, 1)} {START_HOUR:02d}:00:00"),
        "slot_count": 24,
    }


def _get_columns(slot_count):
    cols = [
        {"label": "No", "fieldname": "no", "fieldtype": "Int", "width": 50},
        {"label": "ASSETS", "fieldname": "asset", "fieldtype": "Data", "width": 180},
    ]

    for i in range(slot_count):
        start_h = (START_HOUR + i) % 24
        end_h = (start_h + 1) % 24
        label = f"{start_h:02d}:00 - {end_h:02d}:00"
        cols.append(
            {
                "label": label,
                "fieldname": f"h_{i:02d}",
                "fieldtype": "Data",
                "width": 130,
            }
        )

    cols.append({"label": "", "fieldname": "end_marker", "fieldtype": "Data", "width": 30})
    return cols


def _get_assets(site, asset_category):
    assets = []

    if frappe.db.exists("DocType", "Asset"):
        try:
            meta = frappe.get_meta("Asset")
            filters = {"docstatus": 1}

            if meta.has_field("location"):
                filters["location"] = site

            if asset_category and meta.has_field("asset_category"):
                filters["asset_category"] = asset_category

            rows = frappe.get_all(
                "Asset",
                filters=filters,
                fields=["name", "asset_name", "asset_category"],
                order_by="asset_name asc",
            )

            for r in rows:
                asset_id = (r.get("name") or "").strip()
                if not asset_id:
                    continue

                plant_no = (r.get("asset_name") or asset_id).strip()

                assets.append(
                    {
                        "asset_id": asset_id,
                        "plant_no": plant_no,
                        "asset_category": (r.get("asset_category") or "").strip(),
                    }
                )

            if assets:
                return assets
        except Exception:
            pass

    rows = frappe.db.sql(
        """
        select distinct
            asset_name,
            asset_category
        from `tabPlant Breakdown or Maintenance`
        where location = %s
          and ifnull(asset_name, '') != ''
          and (%s = '' or ifnull(asset_category, '') = %s)
        order by asset_name asc
        """,
        (site, asset_category, asset_category),
        as_dict=True,
    )

    for r in rows:
        plant_no = (r.get("asset_name") or "").strip()
        if not plant_no:
            continue

        assets.append(
            {
                "asset_id": plant_no,
                "plant_no": plant_no,
                "asset_category": (r.get("asset_category") or "").strip(),
            }
        )

    return assets


def _add_site_history(assets, site, asset_category, start_date, end_date):
    """Add machines moved in or out of the site during the period, and give every
    machine its site timeline from Asset Movement, so hours spent at another site
    stay blank."""
    visiting = asset_site_history.get_visiting_assets([site], start_date, end_date)
    known = {a["asset_id"] for a in assets}
    filters = {"docstatus": 1, "name": ["in", sorted(set(visiting) - known)]}
    if asset_category:
        filters["asset_category"] = asset_category
    if len(filters["name"][1]):
        for r in frappe.get_all("Asset", filters=filters, fields=["name", "asset_name", "asset_category"]):
            assets.append(
                {
                    "asset_id": r.name,
                    "plant_no": (r.asset_name or r.name).strip(),
                    "asset_category": (r.asset_category or "").strip(),
                }
            )
        assets.sort(key=lambda a: a["plant_no"])

    if not assets:
        return assets

    current = frappe.get_all(
        "Asset",
        filters={"name": ["in", [a["asset_id"] for a in assets]]},
        fields=["name", "location"],
    )
    timelines = asset_site_history.get_timelines(current, start_date, end_date)
    for asset in assets:
        asset["site_timeline"] = timelines.get(asset["asset_id"])
    return assets


def _get_shift_system(site, shift_date):
    loc = (site or "").strip().lower()

    if shift_date.weekday() == 5:
        if loc in SATURDAY_15_00_SITES:
            return "SATURDAY_2X9"
        if loc in SATURDAY_18_06_SITES:
            return "SATURDAY_2X12"

    if frappe.db.exists("DocType", "Monthly Production Planning"):
        row = frappe.get_all(
            "Monthly Production Planning",
            filters={
                "location": site,
                "site_status": "Producing",
                "prod_month_start_date": ["<=", shift_date],
                "prod_month_end_date": [">=", shift_date],
            },
            fields=["shift_system"],
            limit=1,
        )
        if row and row[0].get("shift_system"):
            return (row[0]["shift_system"] or "").strip()

    return "2x12Hour"


def _fixed_windows(site, shift_date, window_start, shift_system):
    window_end = _get_window_end(site, shift_date)

    day_start = get_datetime(f"{shift_date} 06:00:00")
    day_end = get_datetime(f"{shift_date} 18:00:00")

    night_start = get_datetime(f"{shift_date} 18:00:00")
    night_end = get_datetime(f"{add_days(shift_date, 1)} 06:00:00")

    day_windows = _exclusion_windows(
        site,
        "Day",
        day_start,
        day_end,
    )

    night_windows = _exclusion_windows(
        site,
        "Night",
        night_start,
        night_end,
    )

    startup = []
    fatigue = []

    if len(day_windows) >= 1:
        startup.append(day_windows[0])

    if len(day_windows) >= 2:
        fatigue.append(day_windows[1])

    if len(night_windows) >= 1:
        startup.append(night_windows[0])

    if len(night_windows) >= 2:
        fatigue.append(night_windows[1])

    return {
        "startup": _clip_to_window(startup, window_start, window_end),
        "fatigue": _clip_to_window(fatigue, window_start, window_end),
    }


def _get_window_end(site, shift_date):
    return _get_window_config(site, shift_date)["window_end"]


def _clip_to_window(intervals, w_start, w_end):
    out = []
    for s, e in intervals:
        if e <= w_start or s >= w_end:
            continue
        out.append((max(s, w_start), min(e, w_end)))
    return out


def _get_breakdown_intervals_map(site, asset_list, window_start, window_end):
    out = defaultdict(list)
    if not asset_list:
        return out

    downtime_type_by_parent = {}

    if frappe.db.exists("DocType", "Plant Breakdown or Maintenance"):
        pbm_rows = frappe.get_all(
            "Plant Breakdown or Maintenance",
            filters={
                "location": site,
                "asset_name": ["in", asset_list],
                "exclude_from_au": 0,
                "breakdown_start_datetime": ["<", window_end],
            },
            fields=[
                "name",
                "asset_name",
                "downtime_type",
                "breakdown_start_datetime",
                "resolved_datetime",
                "open_closed",
                "asset_category",
            ],
            order_by="asset_name asc, breakdown_start_datetime asc",
        )

        now_dt = get_datetime()

        for r in pbm_rows:
            plant_no = r.get("asset_name")
            start_dt = r.get("breakdown_start_datetime")
            end_dt = r.get("resolved_datetime")
            open_closed = (r.get("open_closed") or "").strip().lower()
            downtime_type = (r.get("downtime_type") or "").strip()

            if not plant_no or not start_dt:
                continue

            start_dt = get_datetime(start_dt)
            downtime_type_by_parent[r.get("name")] = downtime_type

            if not end_dt and open_closed == "open":
                if window_start <= now_dt < window_end:
                    end_dt = min(now_dt, window_end)
                else:
                    end_dt = window_end
            elif not end_dt:
                continue
            else:
                end_dt = get_datetime(end_dt)

            if end_dt > window_start and start_dt < window_end:
                out[plant_no].append(
                    {
                        "start": max(start_dt, window_start),
                        "end": min(end_dt, window_end),
                        "parent_breakdown": r.get("name"),
                        "downtime_type": downtime_type,
                    }
                )

    if frappe.db.exists("DocType", "Breakdown History"):
        missing_assets = [a for a in asset_list if not out.get(a)]
        history = _get_breakdown_history_map(site, missing_assets, window_start, window_end)
        now_dt = get_datetime()
        for plant_no in missing_assets:
            last_before, events = history.get(plant_no, (None, []))
            fallback_intervals = _breakdown_history_intervals(
                last_before,
                events,
                window_start,
                window_end,
                downtime_type_by_parent,
                now_dt,
            )
            if fallback_intervals:
                out[plant_no].extend(fallback_intervals)

    return out


def _get_breakdown_history_map(site, plant_nos, window_start, window_end):
    """Per machine: its last Breakdown History row before the window, and its rows in it.

    Two queries for all machines instead of two per machine: the table has no index on
    asset_name, so each query is a full scan.
    """
    out = {}
    if not plant_nos:
        return out

    last_rows = frappe.db.sql(
        """
        SELECT asset_name, update_date_time, breakdown_status, parent_breakdown
        FROM (
            SELECT
                asset_name, update_date_time, breakdown_status, parent_breakdown,
                ROW_NUMBER() OVER (PARTITION BY asset_name ORDER BY update_date_time DESC) AS rn
            FROM `tabBreakdown History`
            WHERE location = %(site)s
                AND asset_name IN %(plant_nos)s
                AND exclude_from_au = 0
                AND update_date_time < %(window_start)s
        ) last_row
        WHERE rn = 1
        """,
        {"site": site, "plant_nos": tuple(plant_nos), "window_start": window_start},
        as_dict=True,
    )
    for r in last_rows:
        out[r.asset_name] = (r, [])

    events = frappe.get_all(
        "Breakdown History",
        filters={
            "location": site,
            "asset_name": ["in", plant_nos],
            "exclude_from_au": 0,
            "update_date_time": ["between", [window_start, window_end]],
        },
        fields=["asset_name", "update_date_time", "breakdown_status", "parent_breakdown"],
        order_by="asset_name asc, update_date_time asc",
    )
    for ev in events:
        out.setdefault(ev.asset_name, (None, []))[1].append(ev)

    return out


def _breakdown_history_intervals(
    last_before, events, window_start, window_end, downtime_type_by_parent, now_dt
):
    """Breakdown intervals inside the window from one machine's status changes (no database)."""
    downtime_type_by_parent = downtime_type_by_parent or {}

    if not last_before and not events:
        return []

    in_breakdown = False
    current_start = None
    current_parent_breakdown = None
    intervals = []

    if last_before and str(last_before.get("breakdown_status") or "") != RESOLVED_STATUS:
        in_breakdown = True
        current_start = window_start
        current_parent_breakdown = last_before.get("parent_breakdown")

    for ev in events:
        ev_time = ev.get("update_date_time")
        if not ev_time:
            continue

        ev_status = str(ev.get("breakdown_status") or "")
        ev_parent_breakdown = ev.get("parent_breakdown")

        if ev_status != RESOLVED_STATUS and not in_breakdown:
            in_breakdown = True
            current_start = ev_time
            current_parent_breakdown = ev_parent_breakdown

        elif ev_status == RESOLVED_STATUS and in_breakdown:
            s = max(current_start, window_start)
            e = min(ev_time, window_end)

            if e > s:
                intervals.append(
                    {
                        "start": s,
                        "end": e,
                        "parent_breakdown": current_parent_breakdown,
                        "downtime_type": downtime_type_by_parent.get(
                            current_parent_breakdown, ""
                        ),
                    }
                )

            in_breakdown = False
            current_start = None
            current_parent_breakdown = None

    if in_breakdown and current_start:
        s = max(current_start, window_start)

        if window_start <= now_dt < window_end:
            e = min(now_dt, window_end)
        else:
            e = window_end

        if e > s:
            intervals.append(
                {
                    "start": s,
                    "end": e,
                    "parent_breakdown": current_parent_breakdown,
                    "downtime_type": downtime_type_by_parent.get(
                        current_parent_breakdown, ""
                    ),
                }
            )

    return intervals


def _get_hourly_activity_maps(site, start_date, end_date):
    """
    Build two maps:
    1) presence_map: exact Hourly Production hours that exist
    2) active_map: exact assets that are active in that hour

    IMPORTANT:
    A truck row exists for every truck, so a truck is only active if it has real activity.
    Mirror Hourly Production logic:
      loads > 0 OR
      bcms > 0 OR
      asset_name_shoval present OR
      excavator_plant_no present OR
      mining_areas_trucks present OR
      geo_mat_layer_truck present
    Excavators are active when assigned.
    """
    presence_map = set()
    active_map = defaultdict(set)

    if not frappe.db.exists("DocType", "Hourly Production"):
        return presence_map, active_map

    buffered_end_date = add_days(end_date, 1)

    hp_rows = frappe.db.sql(
        """
        select
            name,
            prod_date,
            hour_slot
        from `tabHourly Production`
        where docstatus < 2
          and location = %s
          and prod_date between %s and %s
        """,
        (site, start_date, buffered_end_date),
        as_dict=True,
    )

    hourly_docs = {}

    for r in hp_rows:
        slot_start = _get_slot_start_datetime(r.get("prod_date"), r.get("hour_slot"))
        if not slot_start:
            continue

        hourly_docs[r.get("name")] = slot_start
        presence_map.add(slot_start)

    if not hourly_docs:
        return presence_map, active_map

    if frappe.db.exists("DocType", "Truck Loads"):
        tl_rows = frappe.db.sql(
            """
            select
                parent,
                asset_name_truck,
                truck_plant_no,
                asset_name_shoval,
                excavator_plant_no,
                loads,
                bcms,
                mining_areas_trucks,
                geo_mat_layer_truck
            from `tabTruck Loads`
            where parenttype = 'Hourly Production'
              and parentfield = 'truck_loads'
              and parent in %(parents)s
            """,
            {"parents": tuple(hourly_docs.keys())},
            as_dict=True,
        )

        for r in tl_rows:
            slot_start = hourly_docs.get(r.get("parent"))
            if not slot_start:
                continue

            truck_keys = _asset_match_keys(r.get("asset_name_truck"), r.get("truck_plant_no"))
            excavator_keys = _asset_match_keys(r.get("asset_name_shoval"), r.get("excavator_plant_no"))

            loads = float(r.get("loads") or 0)
            bcms = float(r.get("bcms") or 0)

            has_activity = bool(
                loads > 0
                or bcms > 0
                or (r.get("asset_name_shoval") or "").strip()
                or (r.get("excavator_plant_no") or "").strip()
                or (r.get("mining_areas_trucks") or "").strip()
                or (r.get("geo_mat_layer_truck") or "").strip()
            )

            if has_activity:
                for key in truck_keys:
                    active_map[slot_start].add(key)

            if (r.get("asset_name_shoval") or "").strip() or (r.get("excavator_plant_no") or "").strip():
                for key in excavator_keys:
                    active_map[slot_start].add(key)

    return presence_map, active_map


def _get_slot_start_datetime(prod_date, hour_slot):
    if not prod_date or not hour_slot:
        return None

    try:
        prod_date = getdate(prod_date)
        slot_text = str(hour_slot).strip()

        if "-" in slot_text:
            start_text = slot_text.split("-")[0].strip()
        else:
            start_text = slot_text

        start_hour = int(start_text.split(":")[0])

        slot_date = prod_date
        if start_hour < START_HOUR:
            slot_date = add_days(prod_date, 1)

        return get_datetime(f"{slot_date} {start_hour:02d}:00:00")
    except Exception:
        return None


def _normalize_asset_value(value):
    return (value or "").strip().lower()


def _asset_match_keys(*values):
    keys = set()
    for value in values:
        normalized = _normalize_asset_value(value)
        if normalized:
            keys.add(normalized)
    return keys


def _is_green_standby_candidate(asset_category):
    cat = (asset_category or "").strip().lower()
    return (
        "adt" in cat
        or "rigid" in cat
        or "excavat" in cat
        or "shovel" in cat
        or "shoval" in cat
    )


def _hour_slots(window_start, slot_count):
    for i in range(slot_count):
        hs = window_start + timedelta(hours=i)
        he = hs + timedelta(hours=1)
        yield hs, he


def _overlaps_any(a_start, a_end, intervals):
    for item in intervals:
        if isinstance(item, dict):
            s = item.get("start")
            e = item.get("end")
        else:
            s, e = item

        if e > a_start and s < a_end:
            return True
    return False


def _get_breakdown_doc_for_slot(a_start, a_end, intervals):
    for item in intervals:
        s = item.get("start")
        e = item.get("end")
        parent_breakdown = item.get("parent_breakdown")

        if e > a_start and s < a_end and parent_breakdown:
            return {
                "parent_breakdown": parent_breakdown,
                "downtime_type": item.get("downtime_type") or "",
            }

    return None