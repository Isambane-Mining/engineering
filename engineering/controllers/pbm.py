import frappe
from datetime import timedelta
from frappe.utils import get_datetime


PBM_REQUIRED_FIELDS = (
    "location",
    "asset_name",
    "downtime_type",
    "breakdown_start_datetime",
    "resolved_datetime",
    "open_closed",
    "exclude_from_au",
    "breakdown_reason",
    "resolution_summary",
    "docstatus",
)


def permitted_rows(doctype, filters, *, order_by="name asc", **kwargs):
    """Read rows through Frappe's permission-aware get_list."""
    result = []

    for offset in range(0, 100000, 500):
        rows = frappe.get_list(
            doctype,
            filters=filters,
            fields=["name"],
            limit_start=offset,
            limit_page_length=500,
            order_by=order_by,
            **kwargs,
        )
        result.extend(rows)

        if len(rows) < 500:
            return result

    raise ValueError("Too many PBM records for one reporting period")


def read_pbm_document(name):
    """Read PBM fields only after document and field-level permission checks."""
    doc = frappe.get_doc("Plant Breakdown or Maintenance", name)
    doc.check_permission("read")

    before = doc.as_dict()
    doc.apply_fieldlevel_read_permissions()
    result = doc.as_dict()

    if any(
        before.get(field) != result.get(field)
        for field in PBM_REQUIRED_FIELDS
    ):
        raise frappe.PermissionError(
            "Read access to PBM calculation fields is required"
        )

    return result


def get_pbm_records(
    site,
    start,
    end,
    assets=None,
    *,
    include_excluded=False,
    include_all_types=False,
    include_all_docstatuses=False,
):
    """Shared permission-checked PBM collection for Engineering and A&U."""
    frappe.has_permission(
        "Plant Breakdown or Maintenance", "read", throw=True
    )

    filters = {
        "breakdown_start_datetime": ["<", end],
    }

    if site:
        filters["location"] = site

    if assets is not None:
        aliases = sorted({
            value
            for asset in assets
            for value in (asset.get("name"), asset.get("asset_name"))
            if value
        })

        if not aliases:
            return []

        filters["asset_name"] = ["in", aliases]

    if not include_all_types:
        filters["downtime_type"] = [
            "in", ["Breakdown", "Planned Maintenance"]
        ]

    if not include_all_docstatuses:
        filters["docstatus"] = ["<", 2]

    if not include_excluded:
        filters["exclude_from_au"] = 0

    rows = permitted_rows(
        "Plant Breakdown or Maintenance",
        filters,
        order_by="breakdown_start_datetime asc",
        or_filters=[
            ["resolved_datetime", ">", start],
            ["open_closed", "=", "Open"],
            ["resolved_datetime", "is", "not set"],
        ],
    )

    return [read_pbm_document(row.name) for row in rows]


def get_adt_availability_segments(
    production_adts, assets, breakdowns, start, end, now, *, all_adts=None
):
    """Calculate two exact, time-weighted 30-minute ADT availability blocks."""
    start = get_datetime(start)
    end = get_datetime(end)
    now = get_datetime(now)

    def unknown_segment(left=0, right=60):
        return [{
            "start_minute": left,
            "end_minute": right,
            "category": "unknown",
            "available": None,
            "unavailable": None,
            "unknown": True,
        }]

    production_adts = set(production_adts or ())
    all_adts = set(all_adts) if all_adts is not None else set(production_adts)

    if not production_adts or not production_adts.issubset(all_adts) or end <= start:
        return unknown_segment()

    assets_by_name = {row["name"]: row for row in assets}
    aliases = {
        alias: row["name"]
        for row in assets
        for alias in (row.get("name"), row.get("asset_name"))
        if alias
    }

    if any(
        asset not in assets_by_name
        or assets_by_name[asset].get("asset_category") != "ADT"
        for asset in all_adts
    ):
        return unknown_segment()

    events = {asset: [] for asset in all_adts}

    for row in breakdowns:
        # Excluded, cancelled and non-availability events never reduce A&U.
        if row.get("exclude_from_au"):
            continue

        if int(row.get("docstatus") or 0) >= 2:
            continue

        if row.get("downtime_type") not in ("Breakdown", "Planned Maintenance"):
            continue

        asset = aliases.get(row.get("asset_name"))
        if asset not in all_adts:
            continue

        if not row.get("breakdown_start_datetime"):
            continue

        try:
            event_start = get_datetime(row["breakdown_start_datetime"])
            status = str(row.get("open_closed") or "").strip().lower()
            resolved = row.get("resolved_datetime")

            if status == "open":
                event_end = now
                uncertain = False
            elif status == "closed" and resolved:
                event_end = get_datetime(resolved)
                uncertain = False
            elif resolved:
                event_end = get_datetime(resolved)
                uncertain = True
            else:
                event_end = now
                uncertain = True

            event_end = min(event_end, now)
        except (TypeError, ValueError):
            continue

        if event_end <= event_start:
            continue

        events[asset].append({
            "start": event_start,
            "end": event_end,
            "uncertain": uncertain,
        })

    def union_seconds(intervals, left, right):
        """Union overlapping PBM intervals so one ADT is never double-counted."""
        clipped = sorted(
            (max(left, a), min(right, b))
            for a, b in intervals
            if a < right and b > left
        )

        if not clipped:
            return 0.0

        total = 0.0
        current_start, current_end = clipped[0]

        for next_start, next_end in clipped[1:]:
            if next_start <= current_end:
                current_end = max(current_end, next_end)
            else:
                total += (current_end - current_start).total_seconds()
                current_start, current_end = next_start, next_end

        total += (current_end - current_start).total_seconds()
        return total

    segments = []
    fleet_total = len(all_adts)

    for half in range(2):
        block_start = start + timedelta(minutes=half * 30)
        block_end = min(block_start + timedelta(minutes=30), end)
        known_end = min(block_end, now)
        offset = half * 30
        block_offset_end = (block_end - start).total_seconds() / 60

        if block_start >= now or known_end <= block_start:
            segments.extend(unknown_segment(offset, block_offset_end))
            continue

        boundaries = {block_start, known_end}

        for asset in all_adts:
            for event in events[asset]:
                if event["start"] < known_end and event["end"] > block_start:
                    boundaries.add(max(block_start, event["start"]))
                    boundaries.add(min(known_end, event["end"]))

        ordered = sorted(boundaries)

        for left, right in zip(ordered, ordered[1:]):
            if right <= left:
                continue

            unavailable_ids = set()
            unknown_ids = set()

            for asset in all_adts:
                active = [
                    event for event in events[asset]
                    if event["start"] <= left < event["end"]
                ]

                if any(not event["uncertain"] for event in active):
                    unavailable_ids.add(asset)
                elif active:
                    unknown_ids.add(asset)

            available_count = fleet_total - len(unavailable_ids)

            if unknown_ids:
                category = "unknown"
                available_value = None
            else:
                shortfall = len(production_adts) - available_count
                if shortfall >= 2:
                    category = "red"
                elif shortfall == 1:
                    category = "orange"
                else:
                    category = "green"
                available_value = available_count

            segments.append({
                "start_minute": (left - start).total_seconds() / 60,
                "end_minute": (right - start).total_seconds() / 60,
                "category": category,
                "available": available_value,
                "unavailable": len(unavailable_ids),
                "unknown": bool(unknown_ids),
            })

        # Never classify the unelapsed part of the current half-hour.
        if known_end < block_end:
            segments.extend(unknown_segment(
                (known_end - start).total_seconds() / 60,
                block_offset_end,
            ))

    return segments or unknown_segment()


