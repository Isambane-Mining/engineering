import frappe
from frappe.utils import flt


HOUR_FIELDS = (
    "shift_required_hours",
    "shift_working_hours",
    "shift_available_hours",
    "shift_breakdown_hours",
    "shift_other_lost_hours",
)


def r1(v):
    return round(flt(v), 1)


def calc_availability(req_hrs, avail_hrs):
    req_hrs = flt(req_hrs)
    avail_hrs = flt(avail_hrs)

    if req_hrs <= 0:
        return 0.0

    return r1((avail_hrs / req_hrs) * 100)


def calc_utilisation(work_hrs, avail_hrs):
    work_hrs = flt(work_hrs)
    avail_hrs = flt(avail_hrs)

    if avail_hrs <= 0:
        return 0.0

    return r1((work_hrs / avail_hrs) * 100)


def get_columns():
    return [
        {"label": "Asset Category", "fieldname": "asset_category", "fieldtype": "Data", "width": 140},
        {"label": "Shift Date", "fieldname": "shift_date", "fieldtype": "Date", "width": 110},
        {"label": "Asset", "fieldname": "asset_name", "fieldtype": "Data", "width": 130},
        {"label": "Shift", "fieldname": "shift", "fieldtype": "Data", "width": 70},
        {"label": "Location", "fieldname": "location", "fieldtype": "Data", "width": 90},

        {"label": "Req Hrs", "fieldname": "shift_required_hours", "fieldtype": "Float", "width": 90, "precision": 1},
        {"label": "Work Hrs", "fieldname": "shift_working_hours", "fieldtype": "Float", "width": 90, "precision": 1},
        {"label": "Avail Hrs", "fieldname": "shift_available_hours", "fieldtype": "Float", "width": 90, "precision": 1},
        {"label": "BD Hrs", "fieldname": "shift_breakdown_hours", "fieldtype": "Float", "width": 90, "precision": 1},
        {"label": "Other Lost Hrs", "fieldname": "shift_other_lost_hours", "fieldtype": "Float", "width": 120, "precision": 1},

        {"label": "Avail (%)", "fieldname": "plant_shift_availability", "fieldtype": "Percent", "width": 85, "precision": 1},
        {"label": "Util (%)", "fieldname": "plant_shift_utilisation", "fieldtype": "Percent", "width": 85, "precision": 1},
    ]


def execute(filters=None):
    filters = filters or {}

    columns = get_columns()
    data = get_data(filters)

    return columns, data


def get_data(filters):
    conditions = []
    values = {}

    if filters.get("from_date"):
        conditions.append("shift_date >= %(from_date)s")
        values["from_date"] = filters.get("from_date")

    if filters.get("to_date"):
        conditions.append("shift_date <= %(to_date)s")
        values["to_date"] = filters.get("to_date")

    if filters.get("site") and not filters.get("all_sites"):
        conditions.append("location = %(site)s")
        values["site"] = filters.get("site")

    where_clause = ""
    if conditions:
        where_clause = "WHERE " + " AND ".join(conditions)

    rows = frappe.db.sql(
        f"""
        SELECT
            IFNULL(asset_category, '') AS asset_category,
            shift_date,
            IFNULL(asset_name, '') AS asset_name,
            IFNULL(shift, '') AS shift,
            IFNULL(location, '') AS location,

            IFNULL(shift_required_hours, 0) AS shift_required_hours,
            IFNULL(shift_working_hours, 0) AS shift_working_hours,
            IFNULL(shift_available_hours, 0) AS shift_available_hours,
            IFNULL(shift_breakdown_hours, 0) AS shift_breakdown_hours,
            IFNULL(shift_other_lost_hours, 0) AS shift_other_lost_hours

        FROM `tabAvailability and Utilisation`
        {where_clause}
        ORDER BY
            asset_category,
            shift_date,
            asset_name,
            FIELD(shift, 'Day', 'Night')
        """,
        values,
        as_dict=True,
    )

    for row in rows:
        row["plant_shift_availability"] = calc_availability(
            row.get("shift_required_hours"),
            row.get("shift_available_hours"),
        )
        row["plant_shift_utilisation"] = calc_utilisation(
            row.get("shift_working_hours"),
            row.get("shift_available_hours"),
        )

    grouped = build_tree(rows)
    return grouped


def build_tree(rows):
    by_category = {}

    for row in rows:
        cat = row.get("asset_category") or "Uncategorised"
        dt = row.get("shift_date")
        asset = row.get("asset_name") or ""

        by_category.setdefault(cat, {})
        by_category[cat].setdefault(dt, {})
        by_category[cat][dt].setdefault(asset, [])
        by_category[cat][dt][asset].append(row)

    out = []

    for category in sorted(by_category.keys()):
        category_rows = []
        for shift_date in by_category[category]:
            for asset_name in by_category[category][shift_date]:
                category_rows.extend(by_category[category][shift_date][asset_name])

        category_total = make_total_row(category_rows)
        category_total["asset_category"] = category
        category_total["shift_date"] = None
        category_total["asset_name"] = ""
        category_total["shift"] = ""
        category_total["location"] = ""
        category_total["indent"] = 0
        out.append(category_total)

        for shift_date in sorted(by_category[category].keys()):
            day_rows = []
            for asset_name in by_category[category][shift_date]:
                day_rows.extend(by_category[category][shift_date][asset_name])

            day_total = make_total_row(day_rows)
            day_total["asset_category"] = category
            day_total["shift_date"] = shift_date
            day_total["asset_name"] = ""
            day_total["shift"] = ""
            day_total["location"] = ""
            day_total["indent"] = 1
            out.append(day_total)

            for asset_name in sorted(by_category[category][shift_date].keys()):
                asset_rows = by_category[category][shift_date][asset_name]

                asset_total = make_total_row(asset_rows)
                asset_total["asset_category"] = category
                asset_total["shift_date"] = shift_date
                asset_total["asset_name"] = asset_name
                asset_total["shift"] = ""
                asset_total["location"] = asset_rows[0].get("location") if asset_rows else ""
                asset_total["indent"] = 2
                out.append(asset_total)

                for row in asset_rows:
                    leaf = dict(row)
                    leaf["indent"] = 3
                    out.append(leaf)

    return out


def make_total_row(rows):
    total = {key: 0.0 for key in HOUR_FIELDS}

    for row in rows:
        for key in HOUR_FIELDS:
            total[key] += flt(row.get(key))

    for key in list(total.keys()):
        total[key] = r1(total[key])

    total["plant_shift_availability"] = calc_availability(
        total["shift_required_hours"],
        total["shift_available_hours"],
    )
    total["plant_shift_utilisation"] = calc_utilisation(
        total["shift_working_hours"],
        total["shift_available_hours"],
    )

    return total