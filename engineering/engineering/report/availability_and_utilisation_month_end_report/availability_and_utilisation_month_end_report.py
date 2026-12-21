# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

import frappe
from engineering.engineering.machine_exclusions import is_pre_use_au_excluded
from datetime import timedelta
from importlib import import_module
from frappe.utils import flt, get_datetime, getdate, nowdate

_ = frappe._
INDUSTRY_FORMULA = "Industry Formula"

MONTH_END_CATEGORIES = [
    "ADT",
    "Dozer",
    "Excavator",
    "Grader",
    "Service Truck",
    "TLB",
    "Water Bowser",
    "Diesel Bowsers",
    "Drills",
    "Loader",
]



CATEGORY_MAP = {
    "ADT": "ADT",
    "ADT's": "ADT",
    "Dozer": "Dozer",
    "Dozer's": "Dozer",
    "Excavator": "Excavator",
    "Excavator's": "Excavator",
    "Grader": "Grader",
    "Service Truck": "Service Truck",
    "TLB": "TLB",
    "Water Bowser": "Water Bowser",
    "Diesel Bowsers": "Diesel Bowsers",
    "Drills": "Drills",
    "Loader": "Loader",
}

UI_CATEGORIES = [
    "ADT",
    "Dozer",
    "Excavator",
    "Grader",
    "Service Truck",
    "TLB",
    "Water Bowser",
    "Diesel Bowsers",
    "Drills",
    "Loader",
]

from is_production.production.report.avail_and_util_summary import (
    avail_and_util_summary as summary,
)

from is_production.production.report.avail_and_util_report import (
    avail_and_util_report as detailed_au,
)

from engineering.engineering.report.availability_and_utilisation_engine import (
    availability_and_utilisation_engine as au_engine,
)

def safe_msr_datetime(value, service_date=None):
    if value in (None, ""):
        return None

    value_text = str(value).strip()
    if not value_text:
        return None

    service_date_text = str(service_date).strip() if service_date else None

    if (
        "0000-00-00" in value_text
        or "-00-" in value_text
        or value_text.startswith("2008-00-00")
    ):
        if service_date_text and " " in value_text:
            time_text = value_text.split()[-1].split(".")[0]
            try:
                return safe_msr_datetime(f"{service_date_text} {time_text}")
            except Exception:
                return None
        return None

    try:
        return get_datetime(value)
    except Exception:
        if service_date_text and ":" in value_text:
            time_text = value_text.split()[-1].split(".")[0]
            try:
                return safe_msr_datetime(f"{service_date_text} {time_text}")
            except Exception:
                return None
        return None


def safe_getdate(value):
    if value in (None, ""):
        return None

    value_text = str(value).strip()
    if not value_text:
        return None

    if "0000-00-00" in value_text or "-00-" in value_text or value_text.startswith("2008-00-00"):
        return None

    try:
        return getdate(value)
    except Exception:
        return None

def get_au_target_multiplier(filters):
	filters = filters or {}
	au_target_filter = filters.get("au_target_filter") or "85% A & U"

	if au_target_filter == "85% A & U":
		return 0.85

	return 1.0


def apply_au_target(value, filters):
	if value in (None, ""):
		return value

	multiplier = get_au_target_multiplier(filters)

	return summary.r1(flt(value) * multiplier)

def execute(filters=None):
	filters = filters or {}

	# "All Equipment" means no Asset Category filter.
	if filters.get("asset_category") == "All Equipment":
	    filters["asset_category"] = None

	columns = get_columns()
	data = get_data(filters)

	return columns, data


def get_columns():
	return [
		{"label": _("Asset Category"), "fieldname": "asset_category", "fieldtype": "Data", "width": 265},
		{"label": _("Asset Name"), "fieldname": "asset_name", "fieldtype": "Data", "width": 110},
		{"label": _("Req Hrs"), "fieldname": "required_hrs", "fieldtype": "Float", "precision": 1, "width": 90},
		{"label": _("Work Hrs"), "fieldname": "work_hrs", "fieldtype": "Float", "precision": 1, "width": 90},
		{"label": _("Avail Hrs"), "fieldname": "available_hrs", "fieldtype": "Float", "precision": 1, "width": 95},
		{"label": _("Avail Hrs Above 100"), "fieldname": "available_hrs_above_100", "fieldtype": "Float", "precision": 1, "width": 155},
		{"label": _("Mechanical Downtime"), "fieldname": "mechanical_downtime", "fieldtype": "Float", "precision": 1, "width": 160},
		{"label": _("Avail (%)"), "fieldname": "avail_percent", "fieldtype": "Percent", "precision": 1, "width": 100},
		{"label": _("Util (%)"), "fieldname": "util_percent", "fieldtype": "Percent", "precision": 1, "width": 100},
		{"label": _("Breakdown Reason"), "fieldname": "breakdown_reason", "fieldtype": "Small Text", "width": 300},
		{"label": _("Other Delay Reason"), "fieldname": "other_delay_reason", "fieldtype": "Small Text", "width": 300},
	]






def get_data(filters):
	filters = frappe._dict(filters or {})

	# Do not calculate dates after today.
	to_date = filters.get("to_date") or filters.get("end_date")

	if to_date and getdate(to_date) > getdate(nowdate()):
		filters["to_date"] = nowdate()
		filters["end_date"] = nowdate()

	machine_scope = (
		filters.get("machine_scope")
		or "Production + Swing/Spare Machines"
	)

	source_machine_scope = machine_scope

	if machine_scope == "Production + Swing/Spare Machines":
		source_machine_scope = "Include Swing/Spare"

	summary_filters = {
		"start_date": filters.get("from_date"),
		"end_date": filters.get("to_date"),
		"location": filters.get("location"),
		"machine_scope": source_machine_scope,
	}

	summary_rows = summary.get_grouped_data(summary_filters)

	machine_rows = [
		row for row in summary_rows
		if row.get("indent") == 2
	]

	if filters.get("asset_category"):
		machine_rows = [
			row for row in machine_rows
			if row.get("asset_category") == filters.get("asset_category")
		]

	grouped = {}

	for row in machine_rows:
		key = (
			row.get("asset_category"),
			row.get("asset_name"),
			row.get("location"),
		)

		if key not in grouped:
			grouped[key] = {
				"asset_category": row.get("asset_category"),
				"asset_name": row.get("asset_name"),
				"location": row.get("location"),
				"shift_required_hours": 0,
				"shift_working_hours": 0,
				"shift_breakdown_hours": 0,
				"shift_available_hours": 0,
				"shift_other_lost_hours": 0,
				"avail_percentages": [],
				"true_avail_percentages": [],
				"util_percentages": [],
				"emp_avail_percentages": [],
				"breakdown_reason": [],
				"other_delay_reason": [],
			}

		target = grouped[key]

		target["shift_required_hours"] += flt(row.get("shift_required_hours"))
		target["shift_working_hours"] += flt(row.get("shift_working_hours"))
		target["shift_breakdown_hours"] += flt(row.get("shift_breakdown_hours"))
		target["shift_available_hours"] += flt(row.get("shift_available_hours"))
		target["shift_other_lost_hours"] += flt(row.get("shift_other_lost_hours"))

		target["avail_percentages"].append(
			flt(row.get("plant_shift_availability"))
		)

		target["true_avail_percentages"].append(
			flt(row.get("true_availability_percent"))
		)

		target["util_percentages"].append(
			flt(row.get("plant_shift_utilisation"))
		)

		target["emp_avail_percentages"].append(
			flt(row.get("employee_availability"))
		)

		if row.get("breakdown_reason"):
			target["breakdown_reason"].append(row.get("breakdown_reason"))

		if row.get("other_delay_reason"):
			target["other_delay_reason"].append(row.get("other_delay_reason"))

	data = []

	use_true_availability = (
		filters.get("au_target_filter")
		== "85% A & U"
	)

	availability_list_field = (
		"true_avail_percentages"
		if use_true_availability
		else "avail_percentages"
	)

	category_total_rows = [
		row for row in summary_rows
		if row.get("indent") == 0
	]

	if filters.get("asset_category"):
		category_total_rows = [
			row for row in category_total_rows
			if row.get("asset_category") == filters.get("asset_category")
		]

	for row in category_total_rows:
		category = row.get("asset_category")

		category_machines = [
			machine
			for machine in grouped.values()
			if machine.get("asset_category") == category
		]

		machine_avail_values = [
			average_percent(
				machine.get(
					availability_list_field
				)
				or []
			)
			for machine in category_machines
		]

		machine_util_values = [
			average_percent(machine.get("util_percentages") or [])
			for machine in category_machines
		]

		data.append({
			"asset_category": category,
			"asset_name": "",
			"required_hrs": summary.r1(row.get("shift_required_hours")),
			"work_hrs": summary.r1(row.get("shift_working_hours")),
			"mechanical_downtime": summary.r1(row.get("shift_breakdown_hours")),
			"avail_percent": summary.r1(
				average_percent(
					machine_avail_values
				)
			),
			"util_percent": apply_au_target(
				average_percent(machine_util_values),
				filters,
			),
			"emp_avail_percent": summary.r1(
				row.get("employee_availability")
			),
			"breakdown_reason": "",
			"other_delay_reason": "",
			"is_category_total": 1,
		})

	data.append({
		"asset_category": "",
		"asset_name": "",
		"required_hrs": None,
		"work_hrs": None,
		"mechanical_downtime": None,
		"avail_percent": None,
		"util_percent": None,
		"emp_avail_percent": None,
		"breakdown_reason": "",
		"other_delay_reason": "",
		"is_separator": 1,
	})

	for row in grouped.values():
		required_hrs = flt(row["shift_required_hours"])
		work_hrs = flt(row["shift_working_hours"])
		mechanical_downtime = flt(row["shift_breakdown_hours"])

		data.append({
			"asset_category": row["asset_category"],
			"asset_name": row["asset_name"],
			"required_hrs": summary.r1(required_hrs),
			"work_hrs": summary.r1(work_hrs),
			"mechanical_downtime": summary.r1(mechanical_downtime),
			"avail_percent": summary.r1(
				average_percent(
					row.get(
						availability_list_field
					)
					or []
				)
			),
			"util_percent": apply_au_target(
				average_percent(row["util_percentages"]),
				filters,
			),
			"emp_avail_percent": average_percent(
				row["emp_avail_percentages"]
			),
			"breakdown_reason": clean_join(row["breakdown_reason"]),
			"other_delay_reason": clean_join(row["other_delay_reason"]),
		})

	return data


def ensure_all_category_total_rows(data):
    existing_categories = {
        row.get("asset_category")
        for row in data
        if row.get("asset_category") and not row.get("asset_name")
    }

    insert_at = 0

    for category in UI_CATEGORIES:
        if category in existing_categories:
            continue

        data.insert(insert_at, {
            "asset_category": category,
            "asset_name": "",
            "required_hrs": 0,
            "work_hrs": 0,
            "mechanical_downtime": 0,
            "avail_percent": 0,
            "util_percent": 0,
            "emp_avail_percent": 0,
            "breakdown_reason": "",
            "other_delay_reason": "",
            "is_category_total": 1,
        })

        insert_at += 1

    data.sort(
        key=lambda row: (
            UI_CATEGORIES.index(row.get("asset_category"))
            if row.get("asset_category") in UI_CATEGORIES
            else 999,
            0 if not row.get("asset_name") else 1,
            row.get("asset_name") or "",
        )
    )

    return data


def average_percent(values):
	valid_values = [
		flt(value)
		for value in values
		if value is not None
	]

	if not valid_values:
		return 0

	return summary.r1(
		sum(valid_values)
		/ len(valid_values)
	)


def average_percent_or_none(values):
	valid_values = [
		flt(value)
		for value in values
		if value not in (None, "")
	]

	if not valid_values:
		return None

	return summary.r1(
		sum(valid_values)
		/ len(valid_values)
	)




def clean_join(values):
	cleaned = []

	for value in values:
		if not value:
			continue

		for part in str(value).split(";"):
			part = part.strip()
			if part and part not in cleaned:
				cleaned.append(part)

	return "\n".join(cleaned)


def clean_reason_details(details):
    grouped = {}
    order = []

    for detail in details or []:
        date_value = str(
            detail.get("date") or ""
        )[:10]

        start_datetime = str(
            detail.get("start_datetime") or ""
        )[:16]

        resolved_datetime = str(
            detail.get("resolved_datetime") or ""
        )[:16]

        total_minutes = int(
            flt(detail.get("total_minutes"))
        )

        startup_fatigue_minutes = int(
            flt(
                detail.get(
                    "startup_fatigue_minutes"
                )
            )
        )

        sunday_minutes = int(
            flt(detail.get("sunday_minutes"))
        )

        au_minutes = int(
            flt(detail.get("au_minutes"))
        )

        interval_key = (
            date_value,
            start_datetime,
            resolved_datetime,
        )

        if interval_key not in grouped:
            grouped[interval_key] = {
                "date": date_value,
                "start_datetime": start_datetime,
                "resolved_datetime": resolved_datetime,
                "total_minutes": total_minutes,
                "startup_fatigue_minutes": (
                    startup_fatigue_minutes
                ),
                "sunday_minutes": sunday_minutes,
                "au_minutes": au_minutes,
                "reasons": [],
            }

            order.append(interval_key)

        reason_value = str(
            detail.get("reason") or ""
        )

        for part in (
            reason_value
            .replace("\n", ";")
            .split(";")
        ):
            part = part.strip()

            if (
                part
                and part
                not in grouped[
                    interval_key
                ]["reasons"]
            ):
                grouped[
                    interval_key
                ]["reasons"].append(part)

    cleaned = []

    for interval_key in order:
        grouped_row = grouped[interval_key]

        cleaned.append({
            "date": grouped_row["date"],
            "start_datetime": (
                grouped_row[
                    "start_datetime"
                ]
            ),
            "resolved_datetime": (
                grouped_row[
                    "resolved_datetime"
                ]
            ),
            "total_minutes": (
                grouped_row[
                    "total_minutes"
                ]
            ),
            "startup_fatigue_minutes": (
                grouped_row[
                    "startup_fatigue_minutes"
                ]
            ),
            "sunday_minutes": (
                grouped_row[
                    "sunday_minutes"
                ]
            ),
            "au_minutes": (
                grouped_row[
                    "au_minutes"
                ]
            ),
            "reason": "\n".join(
                grouped_row["reasons"]
            ),
        })

    return cleaned


def get_required_downtime_minutes_for_breakdown(
    filters,
    asset_name,
    start_datetime,
    resolved_datetime,
):
    """Calculate PBM overlap using Engine planning data.

    Shift system and required hours come from Monthly Production
    Planning. Startup/fatigue exclusions come from the configured
    Startup and Fatigue specification.
    """

    empty_result = {
        "total_minutes": 0,
        "required_downtime_minutes": 0,
        "excluded_minutes": 0,
        "sunday_minutes": 0,
    }

    if not start_datetime or not resolved_datetime:
        return empty_result

    filters = frappe._dict(filters or {})

    location = _month_end_get_filter_value(
        filters,
        "location",
        "site",
        "production_site",
    )

    if not location:
        return empty_result

    start_dt = get_datetime(start_datetime)
    end_dt = get_datetime(resolved_datetime)

    if not start_dt or not end_dt or end_dt <= start_dt:
        return empty_result

    from engineering.engineering.report.availability_and_utilisation_engine import (
        availability_and_utilisation_engine as engine,
    )

    # This helper reads Startup and Fatigue specification records.
    # It does not read Availability and Utilisation shift records.
    from engineering.engineering.doctype.availability_and_utilisation.availability_and_utilisation import (
        _exclusion_windows,
    )

    planning_from_date = (
        getdate(start_dt)
        - timedelta(days=1)
    )

    planning_to_date = (
        getdate(end_dt)
        + timedelta(days=1)
    )

    planning_rows = engine.get_planning_rows(
        planning_from_date,
        planning_to_date,
        [location],
    )

    planning_map = engine.build_planning_map(
        planning_rows
    )

    def overlap_hours(
        first_start,
        first_end,
        second_start,
        second_end,
    ):
        overlap_start = max(
            first_start,
            second_start,
        )

        overlap_end = min(
            first_end,
            second_end,
        )

        if overlap_end <= overlap_start:
            return 0.0

        return (
            overlap_end - overlap_start
        ).total_seconds() / 3600.0

    def get_shift_window(
        shift_system,
        shift,
        shift_date,
    ):
        shift_system = str(
            shift_system or ""
        ).strip().lower()

        shift_date = getdate(shift_date)

        if shift_system == "2x12hour":
            timings = {
                "Day": (6, 18, 0),
                "Night": (18, 6, 1),
            }
        else:
            timings = {
                "Morning": (6, 14, 0),
                "Afternoon": (14, 22, 0),
                "Night": (22, 6, 1),
            }

        timing = timings.get(shift)

        if not timing:
            return None, None

        start_hour, end_hour, end_day_offset = timing

        shift_start = get_datetime(
            f"{shift_date} {start_hour:02d}:00:00"
        )

        shift_end_date = (
            shift_date
            + timedelta(days=end_day_offset)
        )

        shift_end = get_datetime(
            f"{shift_end_date} {end_hour:02d}:00:00"
        )

        return shift_start, shift_end

    raw_overlap_hours = 0.0
    required_downtime_hours = 0.0
    excluded_overlap_hours = 0.0
    sunday_overlap_hours = 0.0

    current_date = planning_from_date

    while current_date <= planning_to_date:
        planning = planning_map.get(
            (
                location,
                str(current_date),
            )
        )

        if not planning:
            current_date += timedelta(days=1)
            continue

        shift_system = planning.get(
            "shift_system"
        )

        for shift in engine.get_shifts(
            shift_system
        ):
            shift_start, shift_end = (
                get_shift_window(
                    shift_system,
                    shift,
                    current_date,
                )
            )

            if not shift_start or not shift_end:
                continue

            shift_overlap_hours = overlap_hours(
                start_dt,
                end_dt,
                shift_start,
                shift_end,
            )

            if shift_overlap_hours <= 0:
                continue

            raw_overlap_hours += shift_overlap_hours

            excluded_hours = 0.0

            for window_start, window_end in (
                _exclusion_windows(
                    location,
                    shift,
                    shift_start,
                    shift_end,
                )
            ):
                excluded_hours += overlap_hours(
                    start_dt,
                    end_dt,
                    window_start,
                    window_end,
                )

            excluded_hours = min(
                excluded_hours,
                shift_overlap_hours,
            )

            valid_overlap_hours = max(
                shift_overlap_hours
                - excluded_hours,
                0,
            )

            excluded_overlap_hours += (
                excluded_hours
            )

            required_hours = max(
                flt(
                    engine.get_required_hours(
                        planning,
                        shift,
                    )
                ),
                0,
            )

            if (
                current_date.weekday() == 6
                and required_hours <= 0
            ):
                sunday_overlap_hours += (
                    valid_overlap_hours
                )
                continue

            if required_hours <= 0:
                continue

            required_downtime_hours += min(
                valid_overlap_hours,
                required_hours,
            )

        current_date += timedelta(days=1)

    return {
        "total_minutes": int(round(
            raw_overlap_hours * 60
        )),
        "required_downtime_minutes": int(round(
            required_downtime_hours * 60
        )),
        "excluded_minutes": int(round(
            excluded_overlap_hours * 60
        )),
        "sunday_minutes": int(round(
            sunday_overlap_hours * 60
        )),
    }


def get_plant_breakdown_reason_details(filters, asset_names, allowed_names=None):
	if not asset_names:
		return {}

	if not frappe.db.exists(
		"DocType",
		"Plant Breakdown or Maintenance",
	):
		return {}

	filters = frappe._dict(filters or {})

	from_date = _month_end_get_filter_value(
		filters,
		"from_date",
		"start_date",
	)

	to_date = _month_end_get_filter_value(
		filters,
		"to_date",
		"end_date",
	)

	location = _month_end_get_filter_value(
		filters,
		"location",
		"site",
		"production_site",
	)

	if not from_date or not to_date:
		return {}

	report_start = get_datetime(
		f"{getdate(from_date)} 06:00:00"
	)

	report_end_date = getdate(to_date) + timedelta(
		days=1
	)

	report_end = get_datetime(
		f"{report_end_date} 06:00:00"
	)

	values = {
		"from_datetime": report_start,
		"to_datetime": report_end,
		"asset_names": tuple(asset_names),
		"plant_breakdown_trust_datetime": (
			"2026-01-01 00:00:00"
		),
	}

	conditions = [
		"IFNULL(asset_name, '') != ''",
		"IFNULL(breakdown_reason, '') != ''",
		"IFNULL(exclude_from_au, 0) = 0",
		"asset_name IN %(asset_names)s",
		(
			"breakdown_start_datetime >= "
			"%(plant_breakdown_trust_datetime)s"
		),
		(
			"breakdown_start_datetime <= "
			"%(to_datetime)s"
		),
		(
			"(resolved_datetime >= "
			"%(from_datetime)s "
			"OR resolved_datetime IS NULL)"
		),
	]

	if location:
		conditions.append(
			"location = %(location)s"
		)

		values["location"] = location

	if allowed_names is not None:
		if not allowed_names:
			return {}
		conditions.append("name IN %(allowed_names)s")
		values["allowed_names"] = tuple(allowed_names)

	rows = frappe.db.sql(
		f"""
		SELECT
			asset_name,
			location,
			breakdown_start_datetime,
			resolved_datetime,
			breakdown_reason
		FROM `tabPlant Breakdown or Maintenance`
		WHERE {" AND ".join(conditions)}
		ORDER BY breakdown_start_datetime ASC
		""",
		values,
		as_dict=True,
	)

	details_by_asset = {}
	seen_intervals = set()

	for row in rows:
		start_datetime = row.get(
			"breakdown_start_datetime"
		)

		resolved_datetime = row.get(
			"resolved_datetime"
		)

		if not start_datetime:
			continue

		start_dt = get_datetime(
			start_datetime
		)

		end_dt = (
			get_datetime(
				resolved_datetime
			)
			if resolved_datetime
			else report_end
		)

		clipped_start = max(
			start_dt,
			report_start,
		)

		clipped_end = min(
			end_dt,
			report_end,
		)

		if clipped_end <= clipped_start:
			continue

		interval_key = (
			row.get("asset_name"),
			row.get("location"),
			str(clipped_start),
			str(clipped_end),
			row.get("breakdown_reason"),
		)

		if interval_key in seen_intervals:
			continue

		seen_intervals.add(
			interval_key
		)

		row_filters = frappe._dict(
			filters.copy()
		)

		row_filters["location"] = (
			row.get("location")
		)

		current_date = getdate(
			clipped_start
		)

		current_day_start = get_datetime(
			f"{current_date} 06:00:00"
		)

		if clipped_start < current_day_start:
			current_date = (
				current_date
				- timedelta(days=1)
			)

		while True:
			day_start = get_datetime(
				f"{current_date} 06:00:00"
			)

			day_end = (
				day_start
				+ timedelta(days=1)
			)

			if day_start >= clipped_end:
				break

			segment_start = max(
				clipped_start,
				day_start,
			)

			segment_end = min(
				clipped_end,
				day_end,
			)

			if segment_end > segment_start:
				required_downtime = (
					get_required_downtime_minutes_for_breakdown(
						row_filters,
						row.get(
							"asset_name"
						),
						segment_start,
						segment_end,
					)
				)

				details_by_asset.setdefault(
					row.get("asset_name"),
					[],
				).append({
					"date": str(
						current_date
					),
					"start_datetime": (
						segment_start
					),
					"resolved_datetime": (
						segment_end
					),
					"total_minutes": (
						required_downtime[
							"total_minutes"
						]
					),
					"startup_fatigue_minutes": (
						required_downtime[
							"excluded_minutes"
						]
					),
					"sunday_minutes": (
						required_downtime[
							"sunday_minutes"
						]
					),
					"au_minutes": (
						required_downtime[
							"required_downtime_minutes"
						]
					),
					"reason": row.get(
						"breakdown_reason"
					),
				})

			current_date = (
				current_date
				+ timedelta(days=1)
			)

	return details_by_asset


def get_breakdown_reason(row, filters):
	if not frappe.db.exists("DocType", "Breakdown History"):
		return None

	meta = frappe.get_meta("Breakdown History")
	possible_fields = [
		"breakdown_reason",
		"reason",
		"remarks",
		"description",
		"comment",
		"comments",
	]

	reason_field = None
	for fieldname in possible_fields:
		if meta.has_field(fieldname):
			reason_field = fieldname
			break

	if not reason_field:
		return None

	reasons = frappe.db.sql(
		f"""
		select distinct `{reason_field}`
		from `tabBreakdown History`
		where asset_name = %(asset_name)s
			and location = %(location)s
			and date(update_date_time) between %(from_date)s and %(to_date)s
			and ifnull(`{reason_field}`, '') != ''
		order by update_date_time asc
		""",
		{
			"asset_name": row.asset_name,
			"location": row.location,
			"from_date": filters.get("from_date"),
			"to_date": filters.get("to_date"),
		},
		as_dict=True,
	)

	return "; ".join([d.get(reason_field) for d in reasons if d.get(reason_field)])







def get_other_delay_reason(row):
	reasons = []

	if flt(row.other_lost_hrs) > 0:
		reasons.append("Other lost hours")

	return "\n".join(reasons) if reasons else None

# GLH_MONTH_END_MACHINE_REASON_HELPER_START

def get_general_lost_hour_machine_reason_details(
    filters,
    asset_rows,
    categories,
):
    """
    General Lost Hours for Month End popup.

    Rules:
    - Specific machine -> that machine only
    - ALL Equipment    -> every applicable machine
    - Blank machine    -> ignored

    Saved Draft Daily Lost Hours Recon records are included.
    """

    filters = frappe._dict(
        filters or {}
    )

    from_date = (
        filters.get("from_date")
        or filters.get("start_date")
    )

    to_date = (
        filters.get("to_date")
        or filters.get("end_date")
    )

    location = filters.get(
        "location"
    )


    if (
        not from_date
        or not to_date
    ):
        return {}


    if not frappe.db.exists(
        "DocType",
        "Daily General Lost Hours",
    ):
        return {}


    if not frappe.db.exists(
        "DocType",
        "Daily Lost Hours Recon",
    ):
        return {}


    # ========================================================
    # MONTH END MACHINE LIST
    # ========================================================

    asset_category_by_name = {}

    machines = []


    for asset in asset_rows or []:

        if hasattr(
            asset,
            "get",
        ):
            asset_name = (
                asset.get(
                    "asset_name"
                )
            )

            asset_category = (
                asset.get(
                    "asset_category"
                )
            )

        else:
            asset_name = getattr(
                asset,
                "asset_name",
                None,
            )

            asset_category = getattr(
                asset,
                "asset_category",
                None,
            )


        asset_name = str(
            asset_name or ""
        ).strip()

        asset_category = str(
            asset_category or ""
        ).strip()


        if not asset_name:
            continue


        if (
            categories
            and asset_category
            not in categories
        ):
            continue


        asset_category_by_name[
            asset_name
        ] = asset_category


        if asset_name not in machines:
            machines.append(
                asset_name
            )


    if not machines:
        return {}


    # ========================================================
    # GENERAL LOST HOURS
    # ========================================================

    conditions = [
        (
            "r.shift_date BETWEEN "
            "%(from_date)s AND %(to_date)s"
        ),
        (
            "IFNULL(TRIM(g.machine), '') != ''"
        ),
    ]


    values = {
        "from_date": from_date,
        "to_date": to_date,
    }


    if location:

        conditions.append(
            "r.location = %(location)s"
        )

        values[
            "location"
        ] = location


    rows = frappe.db.sql(
        f"""
        SELECT
            r.name AS recon_name,
            r.location,
            r.shift_date,
            r.shift,

            g.idx,
            g.machine,
            g.lost_hour_category,
            g.reason_description,
            g.start_time,
            g.end_time,
            g.total_hours,
            g.location AS delay_location

        FROM `tabDaily Lost Hours Recon` r

        INNER JOIN `tabDaily General Lost Hours` g
            ON g.parent = r.name

        WHERE
            {" AND ".join(conditions)}

        ORDER BY
            r.shift_date ASC,
            r.shift ASC,
            g.idx ASC
        """,
        values,
        as_dict=True,
    )


    result = {}


    # ========================================================
    # FORMAT TIME
    # ========================================================

    def clean_time(value):

        if value is None:
            return ""

        value = str(
            value
        ).strip()


        if "." in value:
            value = value.split(
                ".",
                1,
            )[0]


        parts = value.split(
            ":"
        )


        if (
            len(parts) >= 2
            and len(parts[0]) == 1
        ):
            value = (
                "0"
                + value
            )


        return value


    # ========================================================
    # ADD ONE CAPTURE TO ONE MACHINE
    # ========================================================

    def append_reason(
        target_machine,
        row,
    ):

        target_machine = str(
            target_machine or ""
        ).strip()


        if not target_machine:
            return


        category = (
            asset_category_by_name.get(
                target_machine
            )
        )


        if not category:
            return


        if (
            categories
            and category
            not in categories
        ):
            return


        key = (
            category,
            target_machine,
        )


        lost_hour_category = str(
            row.get(
                "lost_hour_category"
            )
            or ""
        ).strip()


        reason_description = str(
            row.get(
                "reason_description"
            )
            or ""
        ).strip()


        start_time = clean_time(
            row.get(
                "start_time"
            )
        )


        end_time = clean_time(
            row.get(
                "end_time"
            )
        )


        total_hours = round(
            flt(
                row.get(
                    "total_hours"
                )
            ),
            2,
        )


        delay_location = str(
            row.get(
                "delay_location"
            )
            or ""
        ).strip()


        reason_text = (
            reason_description
            or lost_hour_category
        )


        detail = {
            "detail_type":
                "general_lost_hour",

            "is_general_lost_hour":
                1,

            "date":
                str(
                    row.get(
                        "shift_date"
                    )
                    or ""
                )[:10],

            "machine":
                target_machine,

            "lost_hour_category":
                lost_hour_category,

            "reason_description":
                reason_description,

            # Keep standard reason field so existing
            # Month End logic continues to work.
            "reason":
                reason_text,

            "start_time":
                start_time,

            "end_time":
                end_time,

            "total_hours":
                total_hours,

            "location":
                delay_location,
        }


        result.setdefault(
            key,
            {
                "other_delay_reason_details": [],
            },
        )


        existing_keys = {
            (
                str(
                    existing.get(
                        "date"
                    )
                    or ""
                )[:10],

                str(
                    existing.get(
                        "reason_description"
                    )
                    or existing.get(
                        "reason"
                    )
                    or ""
                ).strip(),

                str(
                    existing.get(
                        "start_time"
                    )
                    or ""
                ),

                str(
                    existing.get(
                        "end_time"
                    )
                    or ""
                ),

                round(
                    flt(
                        existing.get(
                            "total_hours"
                        )
                    ),
                    2,
                ),

                str(
                    existing.get(
                        "location"
                    )
                    or ""
                ).strip(),
            )

            for existing
            in result[
                key
            ][
                "other_delay_reason_details"
            ]
        }


        detail_key = (
            detail[
                "date"
            ],

            detail[
                "reason_description"
            ],

            detail[
                "start_time"
            ],

            detail[
                "end_time"
            ],

            detail[
                "total_hours"
            ],

            detail[
                "location"
            ],
        )


        if detail_key not in existing_keys:

            result[
                key
            ][
                "other_delay_reason_details"
            ].append(
                detail
            )


    # ========================================================
    # MACHINE RULE
    # ========================================================

    for row in rows:

        captured_machine = str(
            row.get(
                "machine"
            )
            or ""
        ).strip()


        if not captured_machine:
            # Blank machine applies to nobody.
            continue


        if (
            captured_machine.casefold()
            ==
            "ALL Equipment".casefold()
        ):

            for asset_name in machines:

                append_reason(
                    asset_name,
                    row,
                )

        else:

            # Specific machine only.
            append_reason(
                captured_machine,
                row,
            )


    return result

# GLH_MONTH_END_MACHINE_REASON_HELPER_END

# BEGIN DIRECT AU MONTH END TOTALS

MONTH_END_CATEGORIES = [
    "ADT",
    "Dozer",
    "Excavator",
    "Grader",
    "Service Truck",
    "TLB",
    "Water Bowser",
    "Diesel Bowsers",
    "Drills",
    "Loader",
]


def _month_end_get_filter_value(filters, *keys):
    filters = frappe._dict(filters or {})
    for key in keys:
        value = filters.get(key)
        if value not in (None, ""):
            return value
    return None


def _month_end_category_sort(category):
    return MONTH_END_CATEGORIES.index(category) if category in MONTH_END_CATEGORIES else 999


def _month_end_percent(value):
    value = flt(value)

    if value < 0:
        return 0

    if value > 100:
        return 100

    return round(value, 1)


def _month_end_calc_row(
    asset_category,
    asset_name,
    required_hrs,
    work_hrs,
    available_hrs,
    available_hrs_above_100,
    mechanical_downtime,
):
    required_hrs = flt(required_hrs)
    work_hrs = flt(work_hrs)
    available_hrs = flt(available_hrs)
    available_hrs_above_100 = flt(
        available_hrs_above_100
    )
    mechanical_downtime = flt(
        mechanical_downtime
    )

    avail_percent = _month_end_percent(
        (
            available_hrs
            / required_hrs
            * 100
        )
        if required_hrs
        else 0
    )

    util_percent = _month_end_percent(
        (
            work_hrs
            / available_hrs
            * 100
        )
        if available_hrs
        else 0
    )

    emp_avail_percent = _month_end_percent(
        (
            mechanical_downtime
            / required_hrs
            * 100
        )
        if required_hrs
        else 0
    )

    return {
        "asset_category": asset_category,
        "asset_name": asset_name or "",
        "required_hrs": round(
            required_hrs,
            1,
        ),
        "work_hrs": round(
            work_hrs,
            1,
        ),
        "available_hrs": round(
            available_hrs,
            1,
        ),
        "available_hrs_above_100": round(
            available_hrs_above_100,
            1,
        ),
        "mechanical_downtime": round(
            mechanical_downtime,
            3,
        ),
        "avail_percent": _month_end_percent(
            avail_percent
        ),
        "util_percent": _month_end_percent(
            util_percent
        ),
        "emp_avail_percent": _month_end_percent(
            emp_avail_percent
        ),
        "breakdown_reason": "",
        "other_delay_reason": "",
        "is_category_total": (
            0 if asset_name else 1
        ),
    }


def _asset_columns():
    return {row.Field for row in frappe.db.sql("SHOW COLUMNS FROM `tabAsset`", as_dict=True)}


def _asset_condition_and_values(
    categories,
    location,
    asset_ownership=None,
):
    columns = _asset_columns()
    conditions = ["asset_category in %(categories)s"]
    values = {"categories": tuple(categories)}

    if "docstatus" in columns:
        conditions.append("docstatus = 1")

    location_field = None
    for candidate in ["location", "current_location", "custodian_location"]:
        if candidate in columns:
            location_field = candidate
            break

    if location and location_field:
        conditions.append(f"{location_field} = %(location)s")
        values["location"] = location

    if asset_ownership == "Isambane & Excavo Assets":
        conditions.append(
            "("
            "asset_owner = 'Company' "
            "OR IFNULL(TRIM(asset_owner), '') = ''"
            ")"
        )
    elif asset_ownership == "Suppliers Assets":
        conditions.append(
            "asset_owner IN ('Supplier', 'Customer')"
        )

    return conditions, values

SPARE_SWING_PURPLE = "#e6d6ff"
SPARE_SWING_TEXT = "#4b0082"


def add_asset_identifiers(asset_set, asset_name):
    if not asset_name:
        return

    value = str(asset_name).strip()
    if not value:
        return

    asset_set.add(value)

    try:
        asset_doc = frappe.db.get_value("Asset", value, ["name", "asset_name"], as_dict=True)
        if asset_doc:
            if asset_doc.get("name"):
                asset_set.add(str(asset_doc.get("name")).strip())
            if asset_doc.get("asset_name"):
                asset_set.add(str(asset_doc.get("asset_name")).strip())
    except Exception:
        pass


def get_spare_swing_asset_map(filters):
    filters = frappe._dict(filters or {})

    start_date = _month_end_get_filter_value(filters, "from_date", "start_date")
    end_date = _month_end_get_filter_value(filters, "to_date", "end_date")
    location = _month_end_get_filter_value(filters, "location", "site", "production_site")

    if not start_date or not end_date:
        return {}

    args = {
        "start_date": start_date,
        "end_date": end_date,
    }

    conditions = [
        "mpp.docstatus < 2",
        "mpp.prod_month_start_date <= %(end_date)s",
        "mpp.prod_month_end_date >= %(start_date)s",
    ]

    if location:
        conditions.append("mpp.location = %(location)s")
        args["location"] = location

    condition_sql = " AND ".join(conditions)
    spare_map = {}

    def add_reason(asset_name, reason):
        identifiers = set()
        add_asset_identifiers(identifiers, asset_name)

        for identifier in identifiers:
            spare_map.setdefault(identifier, set()).add(reason)

    try:
        truck_rows = frappe.db.sql(f"""
            SELECT DISTINCT etl.truck AS asset_name
            FROM `tabMonthly Production Planning` mpp
            INNER JOIN `tabExcavator Truck Link` etl
                ON etl.parent = mpp.name
               AND etl.parenttype = 'Monthly Production Planning'
            WHERE {condition_sql}
              AND IFNULL(etl.truck, '') != ''
              AND IFNULL(etl.excavator, '') = ''
        """, args, as_dict=True)

        for row in truck_rows:
            add_reason(row.get("asset_name"), "Spare/Swing unit Truck")
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Month End Spare/Swing Trucks")
        frappe.clear_messages()

    try:
        excavator_rows = frappe.db.sql(f"""
            SELECT DISTINCT etl.excavator AS asset_name
            FROM `tabMonthly Production Planning` mpp
            INNER JOIN `tabExcavator Truck Link` etl
                ON etl.parent = mpp.name
               AND etl.parenttype = 'Monthly Production Planning'
            WHERE {condition_sql}
              AND IFNULL(etl.excavator, '') != ''
              AND IFNULL(etl.truck, '') = ''
              AND NOT EXISTS (
                  SELECT 1
                  FROM `tabExcavator Truck Link` assigned_etl
                  WHERE assigned_etl.parent = etl.parent
                    AND assigned_etl.parenttype = etl.parenttype
                    AND assigned_etl.excavator = etl.excavator
                    AND IFNULL(assigned_etl.truck, '') != ''
              )
        """, args, as_dict=True)

        for row in excavator_rows:
            add_reason(row.get("asset_name"), "Spare/Swing unit Excavator")
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Month End Spare/Swing Excavators")
        frappe.clear_messages()

    try:
        dozer_rows = frappe.db.sql(f"""
            SELECT DISTINCT dp.asset_name AS asset_name
            FROM `tabMonthly Production Planning` mpp
            INNER JOIN `tabDozers Planned` dp
                ON dp.parent = mpp.name
               AND dp.parenttype = 'Monthly Production Planning'
            WHERE {condition_sql}
              AND IFNULL(dp.asset_name, '') != ''
              AND IFNULL(dp.dozing_type, '') = ''
        """, args, as_dict=True)

        for row in dozer_rows:
            add_reason(row.get("asset_name"), "Spare/Swing unit Dozer")
    except Exception:
        frappe.log_error(frappe.get_traceback(), "Month End Spare/Swing Dozers")
        frappe.clear_messages()

    return {
        asset_name: ", ".join(sorted(reasons))
        for asset_name, reasons in spare_map.items()
    }


def is_spare_swing_asset(asset_name, spare_swing_asset_map):
    if not asset_name or not spare_swing_asset_map:
        return False

    value = str(asset_name).strip()
    if value in spare_swing_asset_map:
        return True

    identifiers = set()
    add_asset_identifiers(identifiers, value)
    return any(identifier in spare_swing_asset_map for identifier in identifiers)


def get_spare_swing_reason(asset_name, spare_swing_asset_map):
    if not asset_name or not spare_swing_asset_map:
        return ""

    value = str(asset_name).strip()
    if value in spare_swing_asset_map:
        return spare_swing_asset_map.get(value) or ""

    identifiers = set()
    add_asset_identifiers(identifiers, value)

    for identifier in identifiers:
        if identifier in spare_swing_asset_map:
            return spare_swing_asset_map.get(identifier) or ""

    return ""


def apply_spare_swing_flags(row, spare_swing_asset_map):
    reason = get_spare_swing_reason(row.get("asset_name"), spare_swing_asset_map)

    if reason:
        row["is_spare_swing_unit"] = 1
        row["spare_swing_reason"] = reason
        row["spare_swing_background"] = SPARE_SWING_PURPLE
        row["spare_swing_text_colour"] = SPARE_SWING_TEXT

    return row


def _get_submitted_assets(
    categories,
    location,
    asset_ownership=None,
):
    columns = _asset_columns()

    if "asset_category" not in columns or "name" not in columns:
        return []

    conditions, values = _asset_condition_and_values(
        categories,
        location,
        asset_ownership,
    )

    rows = frappe.db.sql(
        f"""
        SELECT
            asset_category,
            name AS asset_name
        FROM `tabAsset`
        WHERE {" AND ".join(conditions)}
        ORDER BY asset_category, name
        """,
        values,
        as_dict=True,
    )

    return rows or []



# MONTH_END_MPP_EXCLUSION_V1
def _month_end_mpp_excluded_asset_keys(location, from_date, to_date):
    """Resolve exclusions only for a complete matching planning period."""
    from frappe.utils import getdate

    if not location or not from_date or not to_date:
        return set()

    start = getdate(from_date)
    end = getdate(to_date)

    plans = frappe.get_all(
        "Monthly Production Planning",
        filters={
            "location": location,
            "prod_month_start_date": ["<=", end],
            "prod_month_end_date": [">=", start],
            "docstatus": ["<", 2],
        },
        fields=[
            "name",
            "prod_month_start_date",
            "prod_month_end_date",
            "modified",
        ],
        order_by="modified desc",
        limit_page_length=0,
    )

    selected_exclusions = set()

    for plan in plans:
        excluded_rows = frappe.get_all(
            "Excluded Production Machine",
            filters={
                "parent": plan.name,
                "parenttype": "Monthly Production Planning",
                "parentfield": "excluded_production_machines",
            },
            fields=["asset"],
            limit_page_length=0,
        )

        asset_ids = {
            str(row.asset or "").strip()
            for row in excluded_rows
            if row.asset
        }

        if not asset_ids:
            continue

        covers_report = (
            getdate(plan.prod_month_start_date) <= start
            and getdate(plan.prod_month_end_date) >= end
        )

        if not covers_report:
            frappe.throw(
                "The selected A&U period overlaps Monthly Production "
                "Planning exclusions without covering a single complete "
                "exclusion period. Run the report within one planning "
                "period until date-level exclusions are supported."
            )

        selected_exclusions.update(asset_ids)

    if not selected_exclusions:
        return set()

    keys = {
        value.casefold()
        for value in selected_exclusions
    }

    asset_rows = frappe.get_all(
        "Asset",
        filters={
            "name": ["in", sorted(selected_exclusions)],
        },
        fields=["name", "asset_name"],
        limit_page_length=0,
    )

    for asset in asset_rows:
        for value in (asset.name, asset.asset_name):
            if value:
                keys.add(str(value).strip().casefold())

    return keys

def _month_end_attach_au_validation(row, summary, source_rows):
    """Expose investigation flags without changing the Engine's hour totals."""
    row["au_validation_level"] = summary.get("au_validation_level")
    row["au_problem_day_count"] = summary.get("au_problem_day_count", 0)
    details = []
    for source in source_rows:
        reasons = []
        if source.get("invalid_pre_use"):
            reasons.append(source.get("invalid_pre_use_status") or "Invalid Pre-Use")
        if source.get("au_validation_level") in ("warning", "invalid"):
            reasons.append(source.get("au_validation_status") or "A&U investigation required")
        if reasons:
            details.append({
                "date": str(source.get("shift_date") or ""),
                "shift": source.get("shift"),
                "asset_name": source.get("asset_name"),
                "reason": "; ".join(reasons),
            })
    row["au_validation_details"] = details
    row["au_validation_status"] = "\n".join([
        summary.get("au_validation_status") or "Valid",
        *(f"{detail['date']} {detail['shift']} {detail['asset_name']}: {detail['reason']}"
          for detail in details),
    ])


def _month_end_direct_rows(filters):
    filters = frappe._dict(filters or {})

    from_date = _month_end_get_filter_value(
        filters,
        "from_date",
        "start_date",
    )

    selected_to_date = _month_end_get_filter_value(
        filters,
        "to_date",
        "end_date",
    )

    location = _month_end_get_filter_value(
        filters,
        "location",
        "site",
        "production_site",
    )

    # Use the complete user-selected period. The A&U Engine already
    # reads every Monthly Production Planning record that overlaps it.
    # Clamping to one plan's end date can incorrectly reduce a month
    # to a single day when plans overlap or contain partial periods.
    possible_end_dates = [
        getdate(value)
        for value in [
            selected_to_date,
            nowdate(),
        ]
        if value
    ]

    to_date = (
        min(possible_end_dates)
        if possible_end_dates
        else getdate(nowdate())
    )

    filters["to_date"] = to_date
    filters["end_date"] = to_date
    selected_category = _month_end_get_filter_value(
        filters,
        "asset_category",
    )

    machine_scope = (
        _month_end_get_filter_value(
            filters,
            "machine_scope",
        )
        or "Include Swing/Spare"
    )

    asset_ownership = (
        _month_end_get_filter_value(
            filters,
            "asset_ownership",
        )
        or "All Assets"
    )

    use_true_availability = (
        filters.get("au_target_filter")
        == "85% A & U"
    )

    spare_swing_asset_map = get_spare_swing_asset_map(
        filters
    )

    mpp_excluded_keys = _month_end_mpp_excluded_asset_keys(
        location,
        from_date,
        to_date,
    )

    categories = [selected_category] if selected_category else list(MONTH_END_CATEGORIES)

    asset_rows = _get_submitted_assets(
        categories,
        location,
        asset_ownership,
    )

    # Shared Pre Use / A&U exclusions must not enter
    # the Month End machine population.
    asset_rows = [
        row
        for row in asset_rows
        if not is_pre_use_au_excluded(
            location,
            (
                row.get("asset_name")
                if hasattr(row, "get")
                else getattr(row, "asset_name", None)
            ),
        )
    ]

    detailed_machine_scope = machine_scope

    if (
        detailed_machine_scope
        == "Production + Swing/Spare Machines"
    ):
        detailed_machine_scope = "Include Swing/Spare"

    # -----------------------------------------------------
    # Availability and Utilisation Engine is the source of
    # truth for all A&U hours and percentages.
    #
    # detailed_au remains below only for supplementary
    # employee-availability / other-delay information.
    # -----------------------------------------------------

    percentage_basis = (
        filters.get("au_target_filter")
        or filters.get("au_percentage_basis")
        or "85% A & U"
    )

    engine_filters = frappe._dict({
        "from_date": from_date,
        "to_date": to_date,
        "locations": (
            [location]
            if location
            else []
        ),
        "assets": [],
        "companies": [],
        "free_hours": 0,
        "production_machines_only": 0,
        "asset_ownership": asset_ownership,

        # Build summaries from raw Engine hours first.
        # Apply the selected basis after grouping.
        "au_percentage_basis": "100% A & U",
    })

    engine_data = (
        au_engine.get_data(
            engine_filters
        )
        or []
    )

    engine_shift_rows = [
        row
        for row in engine_data
        if isinstance(row, dict)
        and int(
            row.get("indent")
            or 0
        ) == 3
        and not row.get(
            "is_formula_row"
        )
        and row.get(
            "asset_category"
        ) in categories
    ]

    engine_rows_by_key = {}

    for row in engine_shift_rows:
        category = row.get(
            "asset_category"
        )
        asset_name = row.get(
            "asset_name"
        )

        if not category or not asset_name:
            continue

        key = (
            category,
            asset_name,
        )

        engine_rows_by_key.setdefault(
            key,
            [],
        ).append(row)

    au_by_key = {}

    for key, rows in engine_rows_by_key.items():
        category, asset_name = key

        engine_summary = (
            au_engine.build_summary_row(
                rows,
                indent=2,
                asset_category=category,
                asset_name=asset_name,
                location=location,
            )
        )

        au_engine.apply_au_percentage_basis(
            [engine_summary],
            percentage_basis,
        )

        au_by_key[key] = (
            engine_summary
        )

    # -----------------------------------------------------
    # Supplementary data only.
    # These rows are NOT used for A&U calculations.
    # -----------------------------------------------------

    summary_filters = {
        "start_date": from_date,
        "end_date": to_date,
        "location": location,
        "machine_scope": detailed_machine_scope,
        "asset_ownership": asset_ownership,
        "include_excluded_asset_categories": 1,
    }

    detailed_au_rows = (
        detailed_au.get_grouped_data(
            summary_filters
        )
        or []
    )

    other_delay_reasons_by_key = {}
    legacy_rows_by_key = {}

    machines_by_category = {
        category: set()
        for category in categories
    }

    for row in asset_rows:
        if (
            row.asset_category
            in machines_by_category
            and row.asset_name
        ):
            machines_by_category[
                row.asset_category
            ].add(
                row.asset_name
            )

    for key in engine_rows_by_key:
        category, asset_name = key

        machines_by_category.setdefault(
            category,
            set(),
        ).add(
            asset_name
        )

    for row in detailed_au_rows:
        if row.get("indent") != 2:
            continue

        category = row.get(
            "asset_category"
        )
        asset_name = row.get(
            "asset_name"
        )

        if not category or not asset_name:
            continue

        if category not in categories:
            continue

        key = (
            category,
            asset_name,
        )

        legacy_rows_by_key.setdefault(
            key,
            [],
        ).append(row)

        reason_date = (
            row.get("shift_date")
            or row.get("date")
            or row.get("posting_date")
            or ""
        )

        other_delay_reasons_by_key.setdefault(
            key,
            {
                "other_delay_reason_details": [],
            },
        )

        if row.get(
            "other_delay_reason"
        ):
            other_delay_reasons_by_key[
                key
            ][
                "other_delay_reason_details"
            ].append({
                "date": reason_date,
                "reason": row.get(
                    "other_delay_reason"
                ),
            })


    # GLH_MONTH_END_DIRECT_REASON_MERGE_START

    # --------------------------------------------------------
    # Read General Lost Hours DIRECTLY from the saved child
    # table. Do not depend only on detailed_au.get_grouped_data
    # for Other Delay popup reasons.
    # --------------------------------------------------------

    direct_general_delay_reasons = (
        get_general_lost_hour_machine_reason_details(
            filters,
            asset_rows,
            categories,
        )
    )


    for (
        key,
        direct_reason_row,
    ) in direct_general_delay_reasons.items():

        target = (
            other_delay_reasons_by_key.setdefault(
                key,
                {
                    "other_delay_reason_details": [],
                },
            )
        )


        existing = {
            (
                str(
                    detail.get(
                        "date"
                    )
                    or ""
                )[:10],

                str(
                    detail.get(
                        "reason"
                    )
                    or ""
                ).strip(),
            )
            for detail
            in target.get(
                "other_delay_reason_details"
            )
            or []
        }


        for detail in (
            direct_reason_row.get(
                "other_delay_reason_details"
            )
            or []
        ):

            detail_key = (
                str(
                    detail.get(
                        "date"
                    )
                    or ""
                )[:10],

                str(
                    detail.get(
                        "reason"
                    )
                    or ""
                ).strip(),
            )


            if detail_key in existing:
                continue


            target[
                "other_delay_reason_details"
            ].append(
                detail
            )


            existing.add(
                detail_key
            )

    # GLH_MONTH_END_DIRECT_REASON_MERGE_END

    employee_availability_by_key = {}

    for key, rows in (
        legacy_rows_by_key.items()
    ):
        category, asset_name = key

        legacy_summary = (
            detailed_au.summary_row(
                rows,
                indent=2,
                asset_category=category,
                asset_name=asset_name,
                location=location,
            )
        )

        employee_availability_by_key[
            key
        ] = legacy_summary.get(
            "employee_availability"
        )


    all_asset_names = sorted({
        asset_name
        for asset_names in machines_by_category.values()
        for asset_name in asset_names
        if asset_name
    })

    plant_breakdown_details_by_asset = get_plant_breakdown_reason_details(filters, all_asset_names)

    output = []

    for category in categories:
        machine_rows = []

        for asset_name in sorted(machines_by_category.get(category) or []):

            # Final shared machine exclusion for Month End.
            if is_pre_use_au_excluded(
                location,
                asset_name,
            ):
                continue

            # Exclude machines removed in Monthly Production Planning.
            # The remaining machine rows form all scope totals.
            if str(asset_name or "").strip().casefold() in mpp_excluded_keys:
                continue

            is_spare = is_spare_swing_asset(asset_name, spare_swing_asset_map)

            if machine_scope == "Production Machines" and is_spare:
                continue

            if machine_scope == "Swing/Spare Machines" and not is_spare:
                continue

            au_row = au_by_key.get((category, asset_name))

            breakdown_details = clean_reason_details(
                plant_breakdown_details_by_asset.get(asset_name) or []
            )

            if au_row:
                machine_row = _month_end_calc_row(
                    category,
                    asset_name,
                    au_row.get(
                        "required_hours"
                    ),
                    au_row.get(
                        "work_hours"
                    ),
                    au_row.get(
                        "utilisation_available_hours"
                    ),
                    au_row.get(
                        "availability_available_hours"
                    ),
                    au_row.get(
                        "pbm_total_downtime"
                    ),
                )

                # Percentages are copied directly from
                # Availability and Utilisation Engine.
                machine_row["avail_percent"] = (
                    au_row.get(
                        "availability_percentage"
                    )
                )

                machine_row["util_percent"] = (
                    au_row.get(
                        "utilisation_percentage"
                    )
                )

                # Employee Availability is supplementary
                # and is not currently exposed by Engine.
                machine_row[
                    "emp_avail_percent"
                ] = (
                    employee_availability_by_key.get(
                        (
                            category,
                            asset_name,
                        )
                    )
                )

                _month_end_attach_au_validation(
                    machine_row,
                    au_row,
                    engine_rows_by_key.get((category, asset_name), []),
                )

                machine_row["_au_source_row"] = (
                    au_row
                )

                machine_row["_au_source_rows"] = (
                    engine_rows_by_key.get(
                        (
                            category,
                            asset_name,
                        ),
                        [],
                    )
                )

                reason_row = (
                    other_delay_reasons_by_key.get(
                        (
                            category,
                            asset_name,
                        ),
                        {},
                    )
                )

                other_delay_details = clean_reason_details(reason_row.get("other_delay_reason_details") or [])

                machine_row["breakdown_reason_details"] = breakdown_details
                machine_row["other_delay_reason_details"] = other_delay_details

                machine_row["breakdown_reason"] = "\n".join([d.get("reason") for d in breakdown_details])
                machine_row["other_delay_reason"] = "\n".join([d.get("reason") for d in other_delay_details])
            else:
                machine_row = _month_end_calc_row(
                    category,
                    asset_name,
                    0,
                    0,
                    0,
                    0,
                    0,
                )


                machine_row["breakdown_reason_details"] = breakdown_details
                machine_row["other_delay_reason_details"] = []
                machine_row["breakdown_reason"] = "\n".join([d.get("reason") for d in breakdown_details])


            # GLH_MONTH_END_FINAL_REASON_ASSIGN_START

            # Always assign Other Delay reasons after both
            # machine-row branches.
            #
            # This prevents a valid General Lost Hour reason
            # from being cleared when the machine has no
            # legacy AU source row.

            final_reason_row = (
                other_delay_reasons_by_key.get(
                    (
                        category,
                        asset_name,
                    ),
                    {},
                )
            )


            final_other_delay_details = (
                clean_reason_details(
                    final_reason_row.get(
                        "other_delay_reason_details"
                    )
                    or []
                )
            )


            machine_row[
                "other_delay_reason_details"
            ] = final_other_delay_details


            machine_row[
                "other_delay_reason"
            ] = "\n".join(
                [
                    detail.get(
                        "reason"
                    )
                    for detail
                    in final_other_delay_details
                    if detail.get(
                        "reason"
                    )
                ]
            )

            # GLH_MONTH_END_FINAL_REASON_ASSIGN_END

            machine_rows.append(apply_spare_swing_flags(machine_row, spare_swing_asset_map))

        if not machine_rows:
            continue

        production_machine_rows = [
            row
            for row in machine_rows
            if not row.get(
                "is_spare_swing_unit"
            )
        ]

        spare_machine_rows = [
            row
            for row in machine_rows
            if row.get(
                "is_spare_swing_unit"
            )
        ]

        def build_scope_total_row(
            scope_rows,
            summary_scope,
            summary_label,
        ):
            source_rows = [
                source_row
                for machine_row in scope_rows
                for source_row in (
                    machine_row.get(
                        "_au_source_rows"
                    )
                    or []
                )
            ]

            if source_rows:
                au_scope_row = (
                    au_engine.build_summary_row(
                        source_rows,
                        indent=0,
                        asset_category=category,
                        location=location,
                    )
                )

                au_engine.apply_au_percentage_basis(
                    [au_scope_row],
                    percentage_basis,
                )

                scope_row = _month_end_calc_row(
                    category,
                    "",
                    au_scope_row.get(
                        "required_hours"
                    ),
                    au_scope_row.get(
                        "work_hours"
                    ),
                    au_scope_row.get(
                        "utilisation_available_hours"
                    ),
                    au_scope_row.get(
                        "availability_available_hours"
                    ),
                    au_scope_row.get(
                        "pbm_total_downtime"
                    ),
                )

                scope_row["avail_percent"] = (
                    au_scope_row.get(
                        "availability_percentage"
                    )
                )

                scope_row["util_percent"] = (
                    au_scope_row.get(
                        "utilisation_percentage"
                    )
                )

                _month_end_attach_au_validation(
                    scope_row, au_scope_row, source_rows,
                )

                # Keep the existing Employee Availability
                # aggregation because Engine does not
                # currently expose this percentage.
                emp_values = [
                    row.get(
                        "emp_avail_percent"
                    )
                    for row in scope_rows
                    if row.get(
                        "emp_avail_percent"
                    ) is not None
                ]

                scope_row[
                    "emp_avail_percent"
                ] = (
                    round(
                        sum(
                            flt(value)
                            for value in emp_values
                        )
                        / len(emp_values),
                        1,
                    )
                    if emp_values
                    else None
                )
            else:
                scope_row = _month_end_calc_row(
                    category,
                    "",
                    0,
                    0,
                    0,
                    0,
                    0,
                )

            scope_row["summary_scope"] = (
                summary_scope
            )

            scope_row["summary_label"] = (
                summary_label
            )

            scope_row["is_scope_total"] = 1

            if summary_scope == "spare":
                scope_row[
                    "is_spare_scope_total"
                ] = 1

            return scope_row

        overall_row = build_scope_total_row(
            machine_rows,
            "overall",
            f"{category} - Overall Total",
        )

        production_row = build_scope_total_row(
            production_machine_rows,
            "production",
            f"{category} - Production Machines",
        )

        spare_row = build_scope_total_row(
            spare_machine_rows,
            "spare",
            f"{category} - Swing/Spare Machines",
        )

        # MONTH_END_OVERALL_PRIORITY_V1
        # Actual Overall is calculated first and remains the
        # preferred value when it is the highest.
        #
        # Only the Overall Total displayed percentages change.
        # Do not modify underlying hours, downtime, or the
        # Production and Swing/Spare summary rows.
        for percentage_field in (
            "avail_percent",
            "util_percent",
        ):
            actual_overall = overall_row.get(
                percentage_field
            )

            candidates = [
                actual_overall,
            ]

            if production_machine_rows:
                candidates.append(
                    production_row.get(percentage_field)
                )

            if spare_machine_rows:
                candidates.append(
                    spare_row.get(percentage_field)
                )

            available_values = [
                value
                for value in candidates
                if value is not None
            ]

            if available_values:
                overall_row[percentage_field] = max(
                    available_values
                )

        output.append(overall_row)

        if production_machine_rows:
            output.append(production_row)
            output.extend(production_machine_rows)

        if spare_machine_rows:
            output.append(spare_row)
            output.extend(spare_machine_rows)

    return output


def get_data(filters):
    return _month_end_direct_rows(filters)

# END DIRECT AU MONTH END TOTALS

# GLH_DIRECT_POPUP_API_START

@frappe.whitelist()
def get_general_lost_hour_popup_rows(
    asset_name,
    from_date=None,
    to_date=None,
    location=None,
):
    """
    Return General Lost Hours popup rows directly from capture.

    Rules:
    - Specific machine = that machine only
    - ALL Equipment = applies to every machine
    - Blank machine = ignored
    """

    asset_name = str(
        asset_name or ""
    ).strip()


    if not asset_name:
        return []


    if not from_date:
        from_date = "1900-01-01"


    if not to_date:
        to_date = "2999-12-31"


    conditions = [
        "r.shift_date BETWEEN %(from_date)s AND %(to_date)s",
        (
            "("
            "TRIM(g.machine) = %(asset_name)s "
            "OR LOWER(TRIM(g.machine)) = 'all equipment'"
            ")"
        ),
    ]


    values = {
        "asset_name": asset_name,
        "from_date": from_date,
        "to_date": to_date,
    }


    if location:

        conditions.append(
            "r.location = %(location)s"
        )

        values[
            "location"
        ] = location


    rows = frappe.db.sql(
        f"""
        SELECT
            r.shift_date,
            r.shift,

            g.machine,
            g.lost_hour_category,
            g.reason_description,
            g.start_time,
            g.end_time,
            g.total_hours,
            g.location AS delay_location

        FROM `tabDaily Lost Hours Recon` r

        INNER JOIN `tabDaily General Lost Hours` g
            ON g.parent = r.name

        WHERE
            {" AND ".join(conditions)}

        ORDER BY
            r.shift_date ASC,
            g.start_time ASC,
            g.idx ASC
        """,
        values,
        as_dict=True,
    )


    result = []


    def clean_time(value):

        if value is None:
            return ""

        value = str(
            value
        ).strip()

        if "." in value:
            value = value.split(
                ".",
                1,
            )[0]

        parts = value.split(
            ":"
        )

        if (
            len(parts) >= 2
            and len(parts[0]) == 1
        ):
            value = "0" + value

        return value


    for row in rows:

        result.append({
            "date":
                str(
                    row.shift_date
                    or ""
                )[:10],

            "shift":
                row.shift or "",

            "machine":
                row.machine or "",

            "lost_hour_category":
                row.lost_hour_category or "",

            "reason_description":
                row.reason_description or "",

            "start_time":
                clean_time(
                    row.start_time
                ),

            "end_time":
                clean_time(
                    row.end_time
                ),

            "total_hours":
                round(
                    flt(
                        row.total_hours
                    ),
                    2,
                ),

            "location":
                row.delay_location or "",
        })


    return result

# GLH_DIRECT_POPUP_API_END

# MONTH_END_PLANNED_REASON_SPLIT_START


def get_month_end_pbm_reason_details_by_type(
    filters,
    asset_names,
    downtime_type,
    include_classification=False,
):
    """
    Return Month End PBM detail rows for one downtime type.

    Used only for reason display/export.

    downtime_type:
        Breakdown
        Planned Maintenance

    IMPORTANT:
        This does not change any Month End A&U calculations.
    """

    from datetime import timedelta

    from frappe.utils import (
        getdate,
        get_datetime,
    )


    if not asset_names:
        return {}


    if not frappe.db.exists(
        "DocType",
        "Plant Breakdown or Maintenance",
    ):
        return {}


    filters = frappe._dict(
        filters or {}
    )


    from_date = _month_end_get_filter_value(
        filters,
        "from_date",
        "start_date",
    )


    to_date = _month_end_get_filter_value(
        filters,
        "to_date",
        "end_date",
    )


    location = _month_end_get_filter_value(
        filters,
        "location",
        "site",
        "production_site",
    )


    if not from_date or not to_date:
        return {}


    # ========================================================
    # MONTH END OPERATIONAL WINDOW
    #
    # From date 06:00
    # through day after To date 06:00.
    # ========================================================

    report_start = get_datetime(
        f"{getdate(from_date)} 06:00:00"
    )


    report_end_date = (
        getdate(to_date)
        + timedelta(
            days=1
        )
    )


    report_end = get_datetime(
        f"{report_end_date} 06:00:00"
    )


    values = {
        "from_datetime":
            report_start,

        "to_datetime":
            report_end,

        "asset_names":
            tuple(
                asset_names
            ),

        "downtime_type":
            downtime_type,

        "plant_breakdown_trust_datetime":
            "2026-01-01 00:00:00",
    }


    conditions = [
        (
            "IFNULL(asset_name, '') != ''"
        ),
        (
            "IFNULL(breakdown_reason, '') != ''"
        ),
        (
            "IFNULL(exclude_from_au, 0) = 0"
        ),
        (
            "asset_name IN %(asset_names)s"
        ),
        (
            "LOWER(TRIM(IFNULL(downtime_type, ''))) "
            "= LOWER(%(downtime_type)s)"
        ),
        (
            "breakdown_start_datetime >= "
            "%(plant_breakdown_trust_datetime)s"
        ),
        (
            "breakdown_start_datetime <= "
            "%(to_datetime)s"
        ),
        (
            "("
            "resolved_datetime >= %(from_datetime)s "
            "OR resolved_datetime IS NULL"
            ")"
        ),
    ]


    if location:

        conditions.append(
            "location = %(location)s"
        )

        values[
            "location"
        ] = location


    rows = frappe.db.sql(
        f"""
        SELECT
            asset_name,
            location,
            downtime_type,
            breakdown_start_datetime,
            resolved_datetime,
            breakdown_reason{" , name AS pbm_name, failure_classification" if include_classification else ""}

        FROM `tabPlant Breakdown or Maintenance`

        WHERE
            {" AND ".join(conditions)}

        ORDER BY
            asset_name ASC,
            breakdown_start_datetime ASC
        """,
        values,
        as_dict=True,
    )


    details_by_asset = {}

    seen_intervals = set()


    for row in rows:

        start_datetime = row.get(
            "breakdown_start_datetime"
        )


        resolved_datetime = row.get(
            "resolved_datetime"
        )


        if not start_datetime:
            continue


        start_dt = get_datetime(
            start_datetime
        )


        end_dt = (
            get_datetime(
                resolved_datetime
            )
            if resolved_datetime
            else report_end
        )


        # Clip to selected report range.
        clipped_start = max(
            start_dt,
            report_start,
        )


        clipped_end = min(
            end_dt,
            report_end,
        )


        if clipped_end <= clipped_start:
            continue


        interval_key = (
            row.get(
                "asset_name"
            ),

            row.get(
                "location"
            ),

            row.get(
                "downtime_type"
            ),

            str(
                clipped_start
            ),

            str(
                clipped_end
            ),

            row.get(
                "breakdown_reason"
            ),
        )


        if interval_key in seen_intervals:
            continue


        seen_intervals.add(
            interval_key
        )


        row_filters = frappe._dict(
            filters.copy()
        )


        row_filters[
            "location"
        ] = row.get(
            "location"
        )


        # ====================================================
        # SPLIT LONG PBM RECORD INTO OPERATIONAL DAYS
        #
        # This matches the current Month End popup structure.
        # ====================================================

        current_date = getdate(
            clipped_start
        )


        current_day_start = get_datetime(
            f"{current_date} 06:00:00"
        )


        if clipped_start < current_day_start:

            current_date = (
                current_date
                - timedelta(
                    days=1
                )
            )


        while True:

            day_start = get_datetime(
                f"{current_date} 06:00:00"
            )


            day_end = (
                day_start
                + timedelta(
                    days=1
                )
            )


            if day_start >= clipped_end:
                break


            segment_start = max(
                clipped_start,
                day_start,
            )


            segment_end = min(
                clipped_end,
                day_end,
            )


            if segment_end > segment_start:

                # Reuse exactly the same A&U exclusion calculation
                # currently used by the Month End breakdown popup.
                required_downtime = (
                    get_required_downtime_minutes_for_breakdown(
                        row_filters,
                        row.get(
                            "asset_name"
                        ),
                        segment_start,
                        segment_end,
                    )
                )


                details_by_asset.setdefault(
                    row.get(
                        "asset_name"
                    ),
                    [],
                ).append({

                    "date":
                        str(
                            current_date
                        ),

                    "start_datetime":
                        segment_start,

                    "resolved_datetime":
                        segment_end,

                    "total_minutes":
                        required_downtime[
                            "total_minutes"
                        ],

                    "startup_fatigue_minutes":
                        required_downtime[
                            "excluded_minutes"
                        ],

                    "sunday_minutes":
                        required_downtime[
                            "sunday_minutes"
                        ],

                    "au_minutes":
                        required_downtime[
                            "required_downtime_minutes"
                        ],

                    "reason":
                        row.get(
                            "breakdown_reason"
                        ),

                    "downtime_type":
                        row.get(
                            "downtime_type"
                        ),
                    **({
                        "pbm_name": row.get("pbm_name"),
                        "failure_classification":
                            row.get("failure_classification"),
                    } if include_classification else {}),

                })


            current_date = (
                current_date
                + timedelta(
                    days=1
                )
            )


    return details_by_asset


def _month_end_add_planned_reason_column(
    columns,
):
    """
    Insert Planned Maintenance Reason directly after
    Breakdown Reason.
    """

    if not columns:
        return


    existing = {
        column.get(
            "fieldname"
        )
        for column in columns
        if isinstance(
            column,
            dict,
        )
    }


    if (
        "planned_maintenance_reason"
        in existing
    ):
        return


    new_column = {
        "label":
            _("Planned Maintenance Reason"),

        "fieldname":
            "planned_maintenance_reason",

        "fieldtype":
            "Data",

        "width":
            175,
    }


    for index, column in enumerate(
        columns
    ):

        if (
            isinstance(
                column,
                dict,
            )
            and column.get(
                "fieldname"
            )
            == "breakdown_reason"
        ):

            columns.insert(
                index + 1,
                new_column,
            )

            return


    # Fallback: place before Other Delay Reason.
    for index, column in enumerate(
        columns
    ):

        if (
            isinstance(
                column,
                dict,
            )
            and column.get(
                "fieldname"
            )
            == "other_delay_reason"
        ):

            columns.insert(
                index,
                new_column,
            )

            return


    columns.append(
        new_column
    )


def _month_end_split_pbm_reasons(
    data,
    filters,
):
    """
    Separate PBM reasons into:

        Breakdown Reason
        Planned Maintenance Reason

    This is deliberately performed AFTER the existing report
    calculations, so Mechanical Downtime, Required Hours,
    Availability and Utilisation are not recalculated.
    """

    if not data:
        return


    asset_names = sorted({
        str(
            row.get(
                "asset_name"
            )
            or ""
        ).strip()

        for row in data

        if (
            isinstance(
                row,
                dict,
            )
            and row.get(
                "asset_name"
            )
        )
    })


    if not asset_names:
        return


    breakdown_map = (
        get_month_end_pbm_reason_details_by_type(
            filters,
            asset_names,
            "Breakdown",
        )
    )


    planned_map = (
        get_month_end_pbm_reason_details_by_type(
            filters,
            asset_names,
            "Planned Maintenance",
        )
    )


    for row in data:

        if not isinstance(
            row,
            dict,
        ):
            continue


        asset_name = str(
            row.get(
                "asset_name"
            )
            or ""
        ).strip()


        # Category / scope total rows stay blank.
        if not asset_name:

            row[
                "planned_maintenance_reason"
            ] = ""

            row[
                "planned_maintenance_reason_details"
            ] = []

            continue


        breakdown_details = clean_reason_details(
            breakdown_map.get(
                asset_name
            )
            or []
        )


        planned_details = clean_reason_details(
            planned_map.get(
                asset_name
            )
            or []
        )


        # ====================================================
        # BREAKDOWN ONLY
        # ====================================================

        row[
            "breakdown_reason_details"
        ] = breakdown_details


        row[
            "breakdown_reason"
        ] = "\n".join(
            [
                detail.get(
                    "reason"
                )
                for detail
                in breakdown_details
                if detail.get(
                    "reason"
                )
            ]
        )


        # ====================================================
        # PLANNED MAINTENANCE ONLY
        # ====================================================

        row[
            "planned_maintenance_reason_details"
        ] = planned_details


        row[
            "planned_maintenance_reason"
        ] = "\n".join(
            [
                detail.get(
                    "reason"
                )
                for detail
                in planned_details
                if detail.get(
                    "reason"
                )
            ]
        )


# ------------------------------------------------------------
# WRAP EXISTING EXECUTE
#
# Existing Month End calculations happen FIRST.
# We modify reason display/export only afterwards.
# ------------------------------------------------------------

_month_end_execute_before_pbm_reason_split = execute


def execute(filters=None):

    result = (
        _month_end_execute_before_pbm_reason_split(
            filters
        )
    )


    if not result:
        return result


    if (
        not isinstance(
            result,
            (tuple, list),
        )
        or len(result) < 2
    ):
        return result


    columns = result[0]

    data = result[1]


    _month_end_add_planned_reason_column(
        columns
    )


    _month_end_split_pbm_reasons(
        data,
        filters,
    )


    if isinstance(
        result,
        tuple,
    ):

        return (
            columns,
            data,
            *result[2:],
        )


    result = list(
        result
    )

    result[0] = columns

    result[1] = data

    return result


# MONTH_END_PLANNED_REASON_SPLIT_END


# ============================================================
# MONTH END IS538 DUPLICATE CLEANUP
#
# IS538 can enter the Month End machine population under more
# than one source identifier. Only one machine row must be
# displayed. If duplicates exist, retain the row containing
# the most meaningful A&U values.
# ============================================================

_month_end_execute_before_is538_dedupe = execute


def _month_end_is538_score(row):
    """
    Rank duplicate IS538 rows.

    Always prefer the row created from the
    Availability and Utilisation Engine.
    """

    if not hasattr(row, "get"):
        return (-1, -1, -1)

    def number(fieldname):
        try:
            return float(
                row.get(fieldname)
                or 0
            )
        except Exception:
            return 0.0

    has_engine_source = bool(
        row.get("_au_source_row")
    )

    work_hours = number(
        "work_hrs"
    )

    required_hours = number(
        "required_hrs"
    )

    return (
        1 if has_engine_source else 0,
        work_hours,
        required_hours,
    )


def _month_end_remove_duplicate_is538(rows):
    if not rows:
        return rows

    target_indexes = []

    for index, row in enumerate(rows):
        if not hasattr(row, "get"):
            continue

        asset_name = "".join(
            str(
                row.get("asset_name")
                or ""
            )
            .strip()
            .upper()
            .split()
        )

        # Only individual IS538 machine rows.
        if (
            asset_name == "IS538"
            and row.get("asset_name")
        ):
            target_indexes.append(index)

    if len(target_indexes) <= 1:
        return rows

    keep_index = max(
        target_indexes,
        key=lambda index: _month_end_is538_score(
            rows[index]
        ),
    )

    return [
        row
        for index, row in enumerate(rows)
        if (
            index == keep_index
            or index not in target_indexes
        )
    ]


def _month_end_industry_reasons(assets, location, from_date, to_date):
    """Supplementary text from permission-checked PBMs; never used to calculate hours."""
    if not assets or not frappe.has_permission("Plant Breakdown or Maintenance", "read"):
        return {}
    fleets = {name: asset.asset_name for asset in assets for name in (asset.name, asset.asset_name) if name}
    start = f"{from_date} 06:00:00"
    finish = f"{to_date + timedelta(days=1)} 06:00:00"
    records = frappe.get_list(
        "Plant Breakdown or Maintenance",
        filters={
            "docstatus": ["<", 2], "location": location, "asset_name": ["in", sorted(fleets)],
            "exclude_from_au": 0, "downtime_type": ["in", ["Breakdown", "Planned Maintenance"]],
            "breakdown_start_datetime": ["<", finish],
        },
        or_filters=[["resolved_datetime", ">=", start], ["resolved_datetime", "is", "not set"]],
        fields=["name", "asset_name", "failure_classification", "breakdown_reason",
                "breakdown_start_datetime", "resolved_datetime", "downtime_type"],
        order_by="breakdown_start_datetime asc, name asc", limit_page_length=0,
    )
    reasons = defaultdict(list)
    for record in records:
        if not record.breakdown_reason:
            continue
        field = "breakdown_reason" if record.downtime_type == "Breakdown" else "planned_maintenance_reason"
        reasons[(fleets[record.asset_name], field)].append({
            "date": str(record.breakdown_start_datetime)[:10], "reason": record.breakdown_reason,
            "failure_classification": record.failure_classification,
        })
    return reasons


def _month_end_industry_rows(filters):
    location = _month_end_get_filter_value(filters, "location", "site", "production_site")
    start = _month_end_get_filter_value(filters, "from_date", "start_date")
    end = _month_end_get_filter_value(filters, "to_date", "end_date")
    if not (location and start and end):
        frappe.throw(_("From Date, To Date and Site are required."))
    end = min(getdate(end), getdate(nowdate()))
    selected = filters.get("asset_category")
    if selected == "All Equipment":
        selected = None
    scope = {
        "Include Swing/Spare": "All Machines",
        "Production + Swing/Spare Machines": "All Machines",
        "Production Machines": "Production Machines",
        "Swing/Spare Machines": "Spare Machines",
    }.get(filters.get("machine_scope") or "Include Swing/Spare")
    if not scope:
        frappe.throw(_("Invalid machine filter."))
    ownership = filters.get("asset_ownership") or "All Assets"
    name = "availability_and_utilisation_engine_(24)"
    engine = import_module(f"engineering.engineering.report.{name}.{name}")
    engine.check_access()
    engine_filters = engine.validate_filters({
        "from_date": start, "to_date": end, "sites": [location], "formula": INDUSTRY_FORMULA,
        "machine_scope": scope, "asset_ownership": "Supplier Assets" if ownership == "Suppliers Assets" else ownership,
    })
    engine_sources = engine.read_sources(engine_filters)
    assets = engine_sources[0]
    tree, _warnings = engine.build_rows(engine_filters, *engine_sources)
    grouped = defaultdict(lambda: defaultdict(list))
    for row in tree:
        if not row.get("is_atomic") or row.get("site") != location or not row.get("fleet_number"):
            continue
        category = CATEGORY_MAP.get(row.get("asset_type"), row.get("asset_type"))
        if category and (not selected or category == selected):
            grouped[category][row["fleet_number"]].append(row)

    spare_ids = engine.sources.get_spare_swing_assets(engine_filters.from_date, engine_filters.to_date, [location])
    spares = {a.asset_name for a in engine.filter_assets_by_scope(assets, spare_ids, "Spare Machines")}
    included_fleets = {fleet for group in grouped.values() for fleet in group}
    reason_assets = [a for a in assets if a.asset_name in included_fleets]
    reasons = _month_end_industry_reasons(reason_assets, location, engine_filters.from_date, end)

    def display_row(category, source, fleet=""):
        values = engine.total_row(source, INDUSTRY_FORMULA)

        def percent(key):
            value = values[key]
            return None if value is None else value * 100

        return {
            "asset_category": category, "asset_name": fleet,
            "required_hrs": values["total_hours"], "work_hrs": values["effective_working_hours"],
            "available_hrs": values["availability_available"],
            "available_hrs_above_100": values["use_of_availability_available"],
            "mechanical_downtime": max(0, values["total_hours"] - values["availability_available"]),
            "avail_percent": percent("availability_percent"),
            "util_percent": percent("utilisation_percent"),
            "use_of_availability_percent": percent("use_of_availability_percent"),
        }

    result = []
    for category, by_fleet in sorted(grouped.items()):
        ordered = sorted(by_fleet, key=lambda fleet: (fleet in spares, fleet))
        all_rows = [row for fleet in ordered for row in by_fleet[fleet]]
        result.append(dict(display_row(category, all_rows), summary_scope="overall",
                           summary_label=f"{category} - Overall Total", is_scope_total=1))
        for is_spare, tag, label in (
            (False, "production", "Production Machines"),
            (True, "spare", "Swing/Spare Machines"),
        ):
            team_rows = [row for fleet in ordered if (fleet in spares) == is_spare for row in by_fleet[fleet]]
            if team_rows:
                result.append(dict(display_row(category, team_rows), summary_scope=tag,
                                   summary_label=f"{category} - {label}", is_scope_total=1,
                                   is_spare_scope_total=int(is_spare)))
        for fleet in ordered:
            metrics = dict(display_row(category, by_fleet[fleet], fleet), is_spare_swing_unit=int(fleet in spares))
            for field in ("breakdown_reason", "planned_maintenance_reason"):
                details = reasons.get((fleet, field), [])
                metrics[field + "_details"] = details
                metrics[field] = "\n".join(dict.fromkeys(item["reason"] for item in details))
            result.append(metrics)
    return result


def _execute_month_end_industry(filters):
    columns = get_columns()
    for column in columns:
        label = {
            "required_hrs": "Calculation Hours",
            "available_hrs": "Availability Hours",
            "available_hrs_above_100": "Use of Availability Hours",
            "mechanical_downtime": "Breakdown / Maintenance Hours",
        }.get(column["fieldname"])
        if label:
            column["label"] = _(label)
            column["width"] = max(column["width"], 155)
    index = next(i for i, column in enumerate(columns) if column["fieldname"] == "util_percent")
    columns[index] = dict(label=_("Utilisation (%) - Use of Availability"), fieldname="use_of_availability_percent",
                               fieldtype="Percent", precision=1, width=210)
    _month_end_add_planned_reason_column(columns)
    return (
        columns, _month_end_industry_rows(filters), None,
    )


MONTH_END_PRIME_CATEGORIES = ("ADT", "Excavator", "Dozer")


def _month_end_report_tree(rows):
    """Arrange existing calculated rows for Frappe’s native indent-based tree."""
    categories = defaultdict(list)
    other = []
    for row in rows or ():
        category = row.get("asset_category")
        if category:
            categories[category].append(row)
        elif not row.get("is_separator"):
            other.append(dict(row, indent=0))

    priority = {category: i for i, category in enumerate(MONTH_END_PRIME_CATEGORIES)}
    output = []
    for category in sorted(categories, key=lambda key: priority.get(key, len(priority))):
        group = categories[category]
        scopes = {r.get("summary_scope"): r for r in group if r.get("is_scope_total")}
        if "overall" not in scopes:
            output.extend(dict(r, indent=0) for r in group)
            continue

        output.append(dict(scopes["overall"], indent=0))
        machines_by_scope = defaultdict(list)
        for row in group:
            if not row.get("is_scope_total"):
                tag = "spare" if row.get("is_spare_swing_unit") else "production"
                machines_by_scope[tag].append(row)

        for tag in ("production", "spare"):
            if tag not in scopes:
                output.extend(dict(r, indent=1) for r in machines_by_scope[tag])
        for tag in ("production", "spare"):
            if tag in scopes:
                output.append(dict(scopes[tag], indent=1))
                output.extend(dict(r, indent=2) for r in machines_by_scope[tag])

    return output + other


def execute(filters=None):
    filters = frappe._dict(filters or {})
    filters["au_target_filter"] = filters.get("au_target_filter") or INDUSTRY_FORMULA
    if filters["au_target_filter"] == INDUSTRY_FORMULA:
        columns, rows, *tail = _execute_month_end_industry(filters)
        return columns, _month_end_report_tree(rows), *tail

    result = _month_end_execute_before_is538_dedupe(filters)
    if isinstance(result, tuple) and len(result) > 1:
        columns, rows, *tail = result
        return columns, _month_end_report_tree(_month_end_remove_duplicate_is538(rows)), *tail
    if isinstance(result, list):
        return _month_end_report_tree(_month_end_remove_duplicate_is538(result))
    return result


# MONTH END ENHANCED EXCEL EXPORT

"""Dedicated Month End A&U Excel export helpers."""

from collections import defaultdict
from decimal import Decimal


def get_top_five_by_classification(details_by_asset, limit=5):
    totals = defaultdict(lambda: defaultdict(Decimal))

    for asset_name, details in details_by_asset.items():
        for row in details:
            classification = (
                row.get("failure_classification")
                or "Unclassified"
            ).strip() or "Unclassified"

            minutes = Decimal(str(row["au_minutes"]))

            if not minutes.is_finite() or minutes < 0:
                raise ValueError("Invalid adjusted downtime")

            if minutes == 0:
                continue

            totals[classification][asset_name] += minutes

    result = {}

    for classification, machines in sorted(totals.items()):
        ranked = sorted(
            machines.items(),
            key=lambda item: (-item[1], item[0])
        )[:limit]

        result[classification] = [
            {
                "rank": rank,
                "asset_name": asset_name,
                "adjusted_minutes": float(minutes),
                "adjusted_hours": float(minutes / 60),
            }
            for rank, (asset_name, minutes)
            in enumerate(ranked, start=1)
        ]

    return result


# MONTH END EXCEL WORKBOOK V1

from copy import copy
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.worksheet.hyperlink import Hyperlink
from openpyxl.chart import BarChart, Reference


def _excel_link(cell, sheet, address, label="View"):
    cell.value = label
    cell.hyperlink = Hyperlink(
        ref=cell.coordinate,
        location="'{}'!{}".format(
            sheet.title.replace("'", "''"),
            address
        ),
        display=label,
    )
    font = copy(cell.font)
    font.color = "0563C1"
    font.underline = "single"
    cell.font = font


def _excel_header(sheet, row, headings):
    for col, heading in enumerate(headings, 1):
        cell = sheet.cell(row, col, heading)
        cell.fill = PatternFill(
            "solid", fgColor="203864"
        )
        cell.font = Font(
            bold=True, color="FFFFFF"
        )
        cell.alignment = Alignment(
            vertical="center", wrap_text=True
        )
    sheet.row_dimensions[row].height = 30


def _excel_sheet(workbook, name, headings, widths):
    sheet = workbook.create_sheet(name)
    sheet.sheet_view.showGridLines = False
    sheet["A1"] = name.upper()
    sheet["A1"].font = Font(
        bold=True, size=16, color="203864"
    )
    _excel_header(sheet, 3, headings)
    sheet.freeze_panes = "B4"

    for column, width in widths.items():
        sheet.column_dimensions[column].width = width

    return sheet


def _excel_text(cell, value):
    cell.value = "" if value is None else str(value)
    cell.data_type = "s"


def build_month_end_workbook(
    workbook,
    main,
    machines,
    daily_by_date,
    breakdowns,
    maintenance,
    breakdown_col,
    maintenance_col,
    options=None,
):
    options = normalize_export_options(options)
    below_target = options["below_target"]
    daily_target = options["daily_target"]
    delay_limit = options["delay_limit"]
    classification_limit = options["classification_limit"]

    below = _excel_sheet(
        workbook,
        f"Below {below_target:g}% Availability",
        ["Fleet Number", "Availability (%)",
         "Mechanical Downtime (hrs)",
         "Breakdown Reason", "Planned Maintenance Reason"],
        {"A": 20, "B": 22, "C": 28, "D": 24, "E": 28}
    )

    daily = _excel_sheet(
        workbook,
        f"Daily {daily_target:g}% Availability",
        ["Date", "ADTs Reported",
         f"ADTs at or above {daily_target:g}%", "ADTs Without Daily Data"],
        {"A": 18, "B": 22, "C": 22, "D": 30}
    )

    refs = workbook.create_sheet("View References")
    refs.sheet_view.showGridLines = False

    for column, width in {
        "A": 24, "B": 24, "C": 18,
        "D": 22, "E": 18, "F": 18,
        "G": 65
    }.items():
        refs.column_dimensions[column].width = width

    delays = _excel_sheet(
        workbook,
        f"Top {delay_limit} Delays",
        ["Rank", "Fleet Number",
         "Mechanical Downtime (hrs)",
         "Availability (%)", "Breakdown Reason"],
        {"A": 12, "B": 20, "C": 28, "D": 22, "E": 24}
    )

    classified = _excel_sheet(
        workbook,
        f"Top {classification_limit} by Classification",
        ["Classification", "Rank", "Fleet Number",
         "Adjusted Downtime (hrs)", "Breakdown Reason"],
        {"A": 36, "B": 12, "C": 20, "D": 28, "E": 24}
    )

    anchors = {}
    ref_row = 1

    for asset, machine in machines.items():
        for kind, data, column in (
            ("Breakdown", breakdowns, breakdown_col),
            ("Planned Maintenance", maintenance, maintenance_col),
        ):
            entries = data.get(asset, [])

            if not entries:
                continue

            anchors[(asset, kind)] = f"A{ref_row}"

            _excel_text(
                refs.cell(ref_row, 1),
                f"{asset} - {kind} Reasons"
            )
            refs.cell(ref_row, 1).font = Font(
                bold=True, size=14, color="203864"
            )

            _excel_link(
                refs.cell(ref_row + 1, 1),
                main,
                f"A{machine['row']}",
                "Back to Report"
            )

            _excel_link(
                main.cell(machine["row"], column),
                refs,
                f"A{ref_row}"
            )

            _excel_header(
                refs, ref_row + 3,
                ["Start", "Resolved", "Total Time",
                 "Start-up + Fatigue", "Sunday Hours",
                 "A&U Time", "Reason"]
            )

            totals = [0.0] * 4
            current = ref_row + 4

            for entry in entries:
                _excel_text(
                    refs.cell(current, 1),
                    entry.get("start_datetime", entry.get("start"))
                )
                _excel_text(
                    refs.cell(current, 2),
                    entry.get("resolved_datetime", entry.get("resolved"))
                )

                for i, field in enumerate((
                    "total_minutes",
                    "startup_fatigue_minutes",
                    "sunday_minutes",
                    "au_minutes"
                )):
                    hours = float(entry[field]) / 60
                    totals[i] += hours
                    cell = refs.cell(current, i + 3, hours)
                    cell.number_format = "0.00"

                _excel_text(
                    refs.cell(current, 7),
                    entry.get("reason")
                )
                refs.cell(current, 7).alignment = Alignment(
                    wrap_text=True, vertical="top"
                )
                current += 1

            refs.cell(current, 1, "TOTAL")

            for i, value in enumerate(totals, 3):
                cell = refs.cell(current, i, value)
                cell.number_format = "0.00"
                cell.font = Font(bold=True)

            ref_row = current + 3

    def add_view(cell, asset, kind):
        anchor = anchors.get((asset, kind))
        if anchor:
            _excel_link(cell, refs, anchor)

    low_machines = sorted(
        (
            (asset, machine)
            for asset, machine in machines.items()
            if machine["availability"] is not None
            and machine["availability"] < below_target
        ),
        key=lambda item: (
            item[1]["machine_scope"] != "Production",
            item[1]["availability"], item[0]
        )
    )

    for asset, machine in low_machines:
        below.append([
            asset,
            machine["availability"],
            machine["downtime"]
        ])
        row = below.max_row
        below.cell(row, 2).number_format = '0.00"%"'
        below.cell(row, 3).number_format = "0.00"
        add_view(below.cell(row, 4), asset, "Breakdown")
        add_view(
            below.cell(row, 5),
            asset, "Planned Maintenance"
        )

    daily_counts = []

    for day, values in sorted(daily_by_date.items()):
        reported = [
            value for asset, value in values.items()
            if asset in machines and value is not None
        ]

        count = (
            sum(
                Decimal(str(value)) >= Decimal(str(daily_target))
                for value in reported
            )
            if reported else None
        )

        daily.append([
            str(day), len(reported), count,
            sum(
                m.get("asset_category", "ADT") == "ADT"
                for m in machines.values()
            ) - len(reported)
        ])

        if count is not None:
            daily_counts.append(count)

    daily["A2"] = "Average per day with reported data"
    if daily_counts:
        daily["C2"] = sum(daily_counts) / len(daily_counts)
        daily["C2"].number_format = "0.00"

    top_five = sorted(
        (
            (asset, machine)
            for asset, machine in machines.items()
            if machine["downtime"] is not None
            and machine["downtime"] > 0
        ),
        key=lambda item: (-item[1]["downtime"], item[0])
    )[:delay_limit]

    for rank, (asset, machine) in enumerate(top_five, 1):
        delays.append([
            rank, asset,
            machine["downtime"],
            machine["availability"]
        ])
        row = delays.max_row
        delays.cell(row, 3).number_format = "0.00"
        delays.cell(row, 4).number_format = '0.00"%"'
        add_view(delays.cell(row, 5), asset, "Breakdown")

    if top_five:
        chart = BarChart()
        chart.type = "bar"
        chart.title = f"Top {delay_limit} Mechanical Downtime"
        chart.x_axis.title = "Hours"
        chart.legend = None
        chart.add_data(
            Reference(
                delays, min_col=3, min_row=3,
                max_row=delays.max_row
            ),
            titles_from_data=True
        )
        chart.set_categories(
            Reference(
                delays, min_col=2, min_row=4,
                max_row=delays.max_row
            )
        )
        chart.y_axis.reverseOrder = True
        delays.add_chart(chart, f"A{delays.max_row + 3}")

    rankings = get_top_five_by_classification({
        asset: breakdowns.get(asset, [])
        for asset in machines
    }, limit=classification_limit)

    for classification, entries in rankings.items():
        for entry in entries:
            classified.append([
                classification,
                entry["rank"],
                entry["asset_name"],
                entry["adjusted_hours"]
            ])
            row = classified.max_row
            classified.cell(row, 4).number_format = "0.00"
            add_view(
                classified.cell(row, 5),
                entry["asset_name"],
                "Breakdown"
            )

    add_machine_scope_details(
        workbook, machines, daily_by_date, daily_target
    )

    workbook.active = workbook.index(main)
    return workbook


# MONTH END DAILY AVAILABILITY V1

from datetime import timedelta
from copy import deepcopy


def _get_daily_availability_raw(
    engine,
    shift_rows,
    eligible_keys,
    from_date,
    to_date,
    location=None,
):
    from frappe.utils import getdate

    start = getdate(from_date)
    end = getdate(to_date)

    if start > end:
        raise ValueError("Invalid reporting date range")

    grouped = defaultdict(list)

    for row in shift_rows:
        key = (
            row.get("asset_category"),
            row.get("asset_name"),
        )

        if key not in eligible_keys:
            continue

        if row.get("is_formula_row"):
            continue

        if int(row.get("indent") or 0) != 3:
            continue

        if not row.get("shift_date"):
            continue

        day = getdate(row["shift_date"])

        if start <= day <= end:
            grouped[(day, key)].append(row)

    daily = {}
    day = start

    while day <= end:
        daily[day] = {}
        day += timedelta(days=1)

    for (day, key), rows in grouped.items():
        category, asset = key

        summary = engine.build_summary_row(
            deepcopy(rows),
            indent=2,
            asset_category=category,
            asset_name=asset,
            location=location,
        )

        engine.apply_au_percentage_basis(
            [summary],
            "100% A & U",
        )

        if "availability_percentage" not in summary:
            raise ValueError(
                "Daily availability field not found"
            )

        if "required_hours" not in summary:
            raise ValueError(
                "Daily required hours field not found"
            )

        if float(summary.get("required_hours") or 0) <= 0:
            continue

        value = summary.get("availability_percentage")

        daily[day][asset] = (
            float(value)
            if value is not None
            else None
        )

    return daily


# MONTH END NATIVE EXCEL V1

REPORT_NAME = "Availability and Utilisation Month End Report"


def build_native_main_workbook(filters):
    import frappe

    from frappe.desk.query_report import run, build_xlsx_data
    from frappe.utils.xlsxutils import make_xlsx
    from openpyxl import load_workbook
    from io import BytesIO

    filters = frappe._dict(filters or {})

    ref_doctype = frappe.get_cached_value(
        "Report", REPORT_NAME, "ref_doctype"
    )

    frappe.permissions.can_export(
        ref_doctype,
        raise_exception=True,
    )

    data = frappe._dict(run(
        REPORT_NAME,
        filters,
        ignore_prepared_report=True,
        are_default_filters=False,
    ))

    data.filters = filters
    data.applied_filters = {}

    xlsx_data, column_widths, styles = build_xlsx_data(
        data,
        include_indentation=False,
        include_filters=False,
        include_hidden_columns=False,
        build_styles=True,
    )

    content = make_xlsx(
        xlsx_data,
        REPORT_NAME,
        column_widths=column_widths,
        styles=styles,
    )

    if isinstance(content, bytes):
        content = BytesIO(content)

    content.seek(0)

    return load_workbook(content), data


# MONTH END COMPLETE EXPORT V1


def _extend_native_workbook_with_scope(workbook, data, filters, options=None):
    import frappe


    from engineering.engineering.report.availability_and_utilisation_engine import availability_and_utilisation_engine as engine

    filters = frappe._dict(filters)
    main = workbook.active
    rows = data.result

    headers = [c.value for c in main[1]]

    def get_column(field):
        column = next(
            c for c in data.columns
            if c.get("fieldname") == field
        )

        label = column.get("label")

        if headers.count(label) != 1:
            raise ValueError(
                "Native Excel column mismatch: " + field
            )

        return headers.index(label) + 1

    asset_col = get_column("asset_name")
    breakdown_col = get_column("breakdown_reason")
    maintenance_col = get_column(
        "planned_maintenance_reason"
    )

    if main.max_row != len(rows) + 1:
        raise ValueError("Native Excel row mismatch")

    candidates = sorted({
        r["asset_name"].strip()
        for r in rows
        if r.get("asset_name")
        and r.get("asset_category")
    })

    assets = set(frappe.get_list(
        "Asset",
        filters={"name": ["in", candidates]},
        pluck="name",
        limit_page_length=len(candidates),
    )) if candidates else set()

    if set(candidates) - assets:
        frappe.throw(
            "Report contains unidentified or restricted machines",
            frappe.PermissionError,
        )

    machines = {}
    scope_map = get_spare_swing_asset_map(filters)

    for row_number, row in enumerate(rows, 2):
        raw_asset = row.get("asset_name")
        asset = (
            raw_asset.strip()
            if isinstance(raw_asset, str)
            else raw_asset
        )

        if asset not in assets:
            continue

        if str(main.cell(row_number, asset_col).value or "").strip() != asset:
            raise ValueError(
                "Excel machine row mismatch: " + asset
            )

        if asset in machines:
            raise ValueError("Duplicate machine: " + asset)

        machines[asset] = {
            "row": row_number,
            "asset_category": row.get("asset_category"),
            "machine_scope": (
                "Swing/Spare"
                if get_spare_swing_reason(asset, scope_map)
                else "Production"
            ),
            "availability": row.get("avail_percent"),
            "downtime": row.get("mechanical_downtime"),
        }

    if not machines:
        raise ValueError("No accessible machine rows")

    engine_filters = frappe._dict({
        "from_date": filters.from_date,
        "to_date": filters.to_date,
        "locations": (
            [filters.location]
            if filters.get("location") else []
        ),
        "assets": [],
        "companies": [],
        "free_hours": 0,
        "production_machines_only": 0,
        "asset_ownership": filters.asset_ownership,
        "au_percentage_basis": "100% A & U",
    })

    shifts = engine.get_data(engine_filters) or []

    eligible = {
        (machine["asset_category"], asset)
        for asset, machine in machines.items()
        if machine["asset_category"] == "ADT"
    }

    daily = get_daily_availability(
        engine, shifts, eligible,
        filters.from_date,
        filters.to_date,
        filters.get("location"),
    )

    breakdowns = get_month_end_pbm_reason_details_by_type(
        filters, list(machines), "Breakdown",
        include_classification=True,
    )

    maintenance = get_month_end_pbm_reason_details_by_type(
        filters, list(machines), "Planned Maintenance",
        include_classification=True,
    )

    validate_detail_permissions(filters, breakdowns)
    validate_detail_permissions(filters, maintenance)

    return build_month_end_workbook(
        workbook, main, machines, daily,
        breakdowns, maintenance,
        breakdown_col, maintenance_col,
        options=options,
    )


def build_complete_workbook(filters, options=None):
    validate_export_permissions(filters)

    workbook, data = build_native_main_workbook(filters)
    # Legacy supplementary sheets rewrite percentages using the Isambane basis.
    if (filters or {}).get("au_target_filter") == INDUSTRY_FORMULA:
        return workbook

    return extend_native_workbook(
        workbook, data, filters,
        options=options,
    )


# MONTH END EXPORT SECURITY V1


def validate_export_permissions(filters):
    import frappe

    user = frappe.session.user
    filters = frappe._dict(filters or {})

    if not user or user == "Guest":
        frappe.throw(
            "Authentication required",
            frappe.PermissionError
        )

    report_doc = frappe.get_cached_doc(
        "Report", REPORT_NAME
    )

    report_roles = {
        row.role for row in report_doc.roles
    }

    if user != "Administrator":
        if not report_roles.intersection(
            frappe.get_roles(user)
        ):
            frappe.throw(
                "Report role permission required",
                frappe.PermissionError,
            )

    for doctype in (
        "Availability and Utilisation",
        "Plant Breakdown or Maintenance",
    ):
        if not frappe.has_permission(
            doctype, ptype="read"
        ):
            frappe.throw(
                "Report read permission required",
                frappe.PermissionError
            )

        frappe.permissions.can_export(
            doctype,
            raise_exception=True,
        )

    location = filters.get("location")

    if not isinstance(location, str) or not location.strip():
        frappe.throw(
            "Select a Production Site before exporting"
        )

    allowed = frappe.get_list(
        "Location",
        filters={"name": location},
        pluck="name",
        limit_page_length=1,
    )

    if location not in allowed:
        frappe.throw(
            "You are not authorised to export this site",
            frappe.PermissionError,
        )

    if user != "Administrator":
        restrictions = frappe.get_all(
            "User Permission",
            filters={"user": user},
            fields=["allow", "for_value"],
            limit_page_length=0,
        )

        assigned_locations = {
            r.for_value for r in restrictions
            if r.allow == "Location"
        }

        if not assigned_locations:
            frappe.throw(
                "No export site has been assigned",
                frappe.PermissionError,
            )

        if location not in assigned_locations:
            frappe.throw(
                "Site is outside your assigned locations",
                frappe.PermissionError,
            )

        # Fail closed until additional permission
        # scopes have been verified.
        unsupported = {
            r.allow for r in restrictions
            if r.allow in ("Company", "Branch", "Asset")
        }

        if unsupported:
            frappe.throw(
                "Additional export permission scope "
                "requires verification",
                frappe.PermissionError,
            )

    return True


# MONTH END RECORD SECURITY V1


def validate_detail_permissions(filters, details):
    import frappe

    doctype = "Plant Breakdown or Maintenance"
    records = {}

    for asset, entries in details.items():
        for entry in entries:
            name = entry.get("pbm_name")

            if not name:
                frappe.throw(
                    "Missing breakdown record identifier",
                    frappe.PermissionError,
                )

            if name in records and records[name] != asset:
                frappe.throw(
                    "Breakdown asset mismatch",
                    frappe.PermissionError,
                )

            records[name] = asset

    names = sorted(records)

    for start in range(0, len(names), 200):
        batch = names[start:start + 200]

        permitted = set(frappe.get_list(
            doctype,
            filters={"name": ["in", batch]},
            pluck="name",
            limit_page_length=len(batch),
        ))

        if permitted != set(batch):
            frappe.throw(
                "Report contains restricted breakdown records",
                frappe.PermissionError,
            )

        for name in batch:
            doc = frappe.get_doc(doctype, name)

            if (
                doc.location != filters.get("location")
                or doc.asset_name != records[name]
                or not frappe.has_permission(
                    doctype, ptype="read", doc=doc
                )
            ):
                frappe.throw(
                    "Breakdown record access denied",
                    frappe.PermissionError,
                )

    return True


# MONTH END DOWNLOAD V1

import frappe


@frappe.whitelist(methods=["POST"])
def download_enhanced_excel(filters, options=None):
    from io import BytesIO

    if isinstance(filters, str):
        filters = frappe.parse_json(filters)

    if not isinstance(filters, dict):
        frappe.throw("Invalid report filters")

    try:
        options = normalize_export_options(options)
    except ValueError as exc:
        frappe.throw(str(exc))

    workbook = build_complete_workbook(
        filters, options=options
    )

    format_month_end_workbook(workbook)

    output = BytesIO()
    workbook.save(output)

    frappe.local.response.update({
        "filename":
            "Availability and Utilisation Month End Report.xlsx",
        "filecontent": output.getvalue(),
        "type": "download",
        "content_type":
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet",
    })


# DYNAMIC EXCEL OPTIONS V1

def normalize_export_options(options=None):
    import json
    from decimal import InvalidOperation

    if isinstance(options, str):
        options = json.loads(options)

    if options is None:
        options = {}

    if not isinstance(options, dict):
        raise ValueError("Invalid Excel export options")

    defaults = {
        "below_target": 81,
        "below_utilization_target": 80,
        "daily_target": 100,
        "delay_limit": 5,
        "classification_limit": 5,
    }

    result = {}

    for key, default in defaults.items():
        try:
            value = Decimal(str(options.get(key, default)))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError("Invalid value for " + key)

        if not value.is_finite():
            raise ValueError("Invalid value for " + key)

        if key.endswith("_target"):
            if not 0 <= value <= 100:
                raise ValueError(
                    "Availability must be between 0 and 100"
                )

            if value != value.quantize(Decimal("0.01")):
                raise ValueError(
                    "Use a maximum of two decimal places"
                )

            result[key] = float(value)

        else:
            if not 1 <= value <= 100 or value != int(value):
                raise ValueError(
                    "Top machine count must be 1 to 100"
                )

            result[key] = int(value)

    return result


# MONTH END EXCEL PRESENTATION V1

def format_month_end_workbook(workbook):
    from copy import copy
    from math import ceil
    from openpyxl.styles import (
        Border, Side, Font,
        PatternFill, Alignment
    )
    from openpyxl.utils import get_column_letter

    navy = "203864"
    blue = "305496"
    pale = "DCE8F7"
    stripe = "F2F6FC"

    line = Side(style="thin", color="B8C8DB")

    grid = Border(
        left=line, right=line,
        top=line, bottom=line
    )

    def paint(
        sheet, row, fill,
        color="24374D",
        bold=False,
        header=False
    ):
        height = 20

        for cell in sheet[row]:
            cell.border = grid

            cell.fill = PatternFill(
                "solid", fgColor=fill
            )

            font = copy(cell.font)
            font.name = "Calibri"
            font.sz = 11
            font.bold = bold
            font.color = color

            if cell.hyperlink:
                font.color = "0563C1"
                font.underline = "single"

            cell.font = font

            cell.alignment = Alignment(
                vertical="center",
                wrap_text=True,
                horizontal=(
                    "center"
                    if header or cell.hyperlink
                    else "right"
                    if isinstance(cell.value, (int, float))
                    else "left"
                )
            )

            if cell.value is not None:
                width = sheet.column_dimensions[
                    cell.column_letter
                ].width

                lines = sum(
                    max(1, ceil(len(x) / max(5, width - 2)))
                    for x in str(cell.value).splitlines()
                )

                height = max(
                    height,
                    min(180, 15 * lines + 6)
                )

        sheet.row_dimensions[row].height = max(
            height, 32 if header else 20
        )

    for index, sheet in enumerate(workbook.worksheets):

        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.sheet_properties.tabColor = (
            navy if index == 0 else blue
        )

        if index == 0:

            widths = [
                18, 15, 13, 13, 13, 18, 19,
                30, 14, 14, 22, 25, 34
            ]

            for col, width in enumerate(widths, 1):
                dim = sheet.column_dimensions[
                    get_column_letter(col)
                ]
                dim.min = dim.max = col
                dim.width = width

            paint(sheet, 1, navy, "FFFFFF", True, True)

            for row in range(2, sheet.max_row + 1):
                group = (
                    not sheet.cell(row, 2).value
                    and bool(sheet.cell(row, 1).value)
                )

                paint(
                    sheet, row,
                    pale if group else
                    stripe if row % 2 == 0 else "FFFFFF",
                    bold=group
                )

            sheet.freeze_panes = "C2"
            sheet.print_title_rows = "1:1"

        elif sheet.title == "View References":

            for col, width in enumerate(
                [25, 25, 18, 22, 18, 18, 65], 1
            ):
                sheet.column_dimensions[
                    get_column_letter(col)
                ].width = width

            for row in range(1, sheet.max_row + 1):

                first = sheet.cell(row, 1).value

                if first == "Start":
                    paint(
                        sheet, row, blue,
                        "FFFFFF", True, True
                    )

                elif first == "TOTAL":
                    paint(sheet, row, pale, bold=True)

                elif (
                    isinstance(first, str)
                    and first.endswith("Reasons")
                ):
                    paint(sheet, row, navy, "FFFFFF", True)

                    sheet.merge_cells(
                        start_row=row,
                        start_column=1,
                        end_row=row,
                        end_column=7
                    )

                    sheet.row_dimensions[row].height = 28

                elif sheet.cell(row, 1).hyperlink:
                    sheet.row_dimensions[row].height = 22

                elif first is not None:
                    paint(
                        sheet, row,
                        stripe if row % 2 == 0
                        else "FFFFFF"
                    )

                    for col in range(3, 7):
                        sheet.cell(row, col).number_format = (
                            '0.00" h"'
                        )

                if first == "TOTAL":
                    for col in range(3, 7):
                        sheet.cell(row, col).number_format = (
                            '0.00" h"'
                        )

        else:

            paint(sheet, 1, navy, "FFFFFF", True)

            sheet.merge_cells(
                start_row=1,
                start_column=1,
                end_row=1,
                end_column=sheet.max_column
            )

            sheet["A1"].font = Font(
                name="Calibri",
                size=15,
                bold=True,
                color="FFFFFF"
            )

            sheet.row_dimensions[1].height = 30

            if sheet.title.startswith("Daily "):
                paint(sheet, 2, pale, bold=True)
                sheet.merge_cells("A2:B2")
                sheet.row_dimensions[2].height = 34

            paint(sheet, 3, blue, "FFFFFF", True, True)

            for row in range(4, sheet.max_row + 1):
                paint(
                    sheet, row,
                    stripe if row % 2 == 0
                    else "FFFFFF"
                )

                if sheet.title.startswith("Below "):
                    cell = sheet.cell(row, 2)

                    cell.fill = PatternFill(
                        "solid", fgColor="FCE8E6"
                    )

                    cell.font = Font(
                        name="Calibri",
                        size=11,
                        bold=True,
                        color="A61C1C"
                    )

            sheet.print_title_rows = "1:3"

    apply_machine_scope_colours(workbook)
    format_main_summary_headings(workbook.worksheets[0])
    append_utilization_sheet(workbook)
    apply_excel_au_formulas(workbook)
    append_working_delay_references(workbook)
    return workbook


# MONTH END MACHINE SCOPE V2

def get_daily_availability(
    engine, shift_rows, eligible_keys,
    from_date, to_date, location
):
    from copy import copy

    eligible = set(eligible_keys)
    normalized = []
    aliases = {}

    for original in shift_rows:
        row = copy(original)
        raw = row.get("asset_name")

        if isinstance(raw, str):
            clean = raw.strip()
            category = row.get("asset_category")

            if (category, clean) in eligible:

                if row.get("indent") == 3:
                    key = (
                        category, clean,
                        str(row.get("shift_date"))
                    )

                    aliases.setdefault(key, set()).add(raw)

                    if len(aliases[key]) > 1:
                        raise ValueError(
                            "Ambiguous daily fleet labels: "
                            + clean
                        )

                row["asset_name"] = clean

        normalized.append(row)

    return _get_daily_availability_raw(
        engine, normalized, eligible_keys,
        from_date, to_date, location
    )


def add_machine_scope_details(
    workbook, machines, daily_by_date, target
):
    main, below, daily, refs, delays, classified = (
        workbook.worksheets
    )

    def add_column(sheet, row):
        col = sheet.max_column + 1
        cell = sheet.cell(row, col, "Machine Scope")
        sheet.column_dimensions[cell.column_letter].width = 22
        return col

    col = add_column(main, 1)

    for asset, machine in machines.items():
        main.cell(
            machine["row"], col,
            machine["machine_scope"]
        )

    for sheet, asset_col in (
        (below, 1),
        (delays, 2),
        (classified, 3),
    ):
        col = add_column(sheet, 3)

        for row in range(4, sheet.max_row + 1):
            asset = sheet.cell(row, asset_col).value

            if asset in machines:
                sheet.cell(
                    row, col,
                    machines[asset]["machine_scope"]
                )

    headings = [
        f"Production ADTs at or above {target:g}%",
        f"Swing/Spare ADTs at or above {target:g}%",
        "Production ADTs Reported",
        "Swing/Spare ADTs Reported",
    ]

    for col, heading in enumerate(headings, 5):
        cell = daily.cell(3, col, heading)
        daily.column_dimensions[cell.column_letter].width = 28

    averages = {"Production": [], "Swing/Spare": []}

    for row, (day, values) in enumerate(
        sorted(daily_by_date.items()), 4
    ):
        for scope, count_col, reported_col in (
            ("Production", 5, 7),
            ("Swing/Spare", 6, 8),
        ):
            reported = [
                value
                for asset, value in values.items()
                if asset in machines
                and machines[asset]["machine_scope"] == scope
                and value is not None
            ]

            count = sum(
                Decimal(str(value)) >= Decimal(str(target))
                for value in reported
            )

            daily.cell(row, reported_col, len(reported))

            if reported:
                daily.cell(row, count_col, count)
                averages[scope].append(count)

    for scope, col in (
        ("Production", 5),
        ("Swing/Spare", 6),
    ):
        values = averages[scope]

        if values:
            daily.cell(
                2, col, sum(values) / len(values)
            ).number_format = "0.00"

    for row in range(1, refs.max_row + 1):
        cell = refs.cell(row, 1)
        title = str(cell.value or "")

        if title.endswith("Reasons"):
            asset = title.split(" - ", 1)[0]

            if asset in machines:
                cell.value = title.replace(
                    " - ",
                    " - " + machines[asset]["machine_scope"] + " - ",
                    1
                )


def apply_machine_scope_colours(workbook):
    from copy import copy
    from openpyxl.styles import PatternFill

    main, below, daily, refs, delays, classified = (
        workbook.worksheets
    )

    colours = {
        "Production": ("D9E7FC", "174EA6"),
        "Swing/Spare": ("E8D5FA", "651A91"),
    }

    def paint(cell, scope):
        background, foreground = colours[scope]

        cell.fill = PatternFill(
            "solid", fgColor=background
        )

        font = copy(cell.font)
        font.bold = True
        font.color = foreground
        cell.font = font

    main.column_dimensions["A"].width = 32

    for sheet, header in (
        (main, 1),
        (below, 3),
        (delays, 3),
        (classified, 3),
    ):
        col = next(
            c.column for c in sheet[header]
            if c.value == "Machine Scope"
        )

        for row in range(header + 1, sheet.max_row + 1):
            cell = sheet.cell(row, col)

            if cell.value in colours:
                paint(cell, cell.value)

                if sheet is main:
                    paint(sheet.cell(row, 1), cell.value)
                    paint(sheet.cell(row, 2), cell.value)

            elif sheet is main:
                label = str(
                    sheet.cell(row, 1).value or ""
                ).lower()

                prod = "production" in label
                swing = "swing" in label or "spare" in label

                if prod != swing and "overall" not in label:
                    scope = "Production" if prod else "Swing/Spare"

                    for item in sheet[row]:
                        paint(item, scope)

    for row in range(2, daily.max_row + 1):
        for col, scope in (
            (5, "Production"),
            (6, "Swing/Spare"),
            (7, "Production"),
            (8, "Swing/Spare"),
        ):
            paint(daily.cell(row, col), scope)

    for row in range(1, refs.max_row + 1):
        title = str(refs.cell(row, 1).value or "")

        if title.endswith("Reasons"):
            for scope in colours:
                if f" - {scope} - " in title:
                    for cell in refs[row]:
                        paint(cell, scope)
                    break


# MAIN REPORT SUMMARY HEADINGS V1

def format_main_summary_headings(sheet):
    from copy import copy
    from openpyxl.styles import PatternFill

    headings = {
        "overall total": ("PRODUCTION AND SWING", "FFFF00"),
        "production and swing": ("PRODUCTION AND SWING", "FFFF00"),
        "production": ("PRODUCTION", "0070C0"),
        "production machines": ("PRODUCTION", "0070C0"),
        "production total": ("PRODUCTION", "0070C0"),
        "swing": ("SWING", "B1A0C7"),
        "swing/spare": ("SWING", "B1A0C7"),
        "swing/spare machines": ("SWING", "B1A0C7"),
        "swing/spare total": ("SWING", "B1A0C7"),
    }

    categories = {
        str(sheet.cell(row, 1).value).strip()
        for row in range(2, sheet.max_row + 1)
        if sheet.cell(row, 2).value
        and sheet.cell(row, 1).value
    }

    for row in range(2, sheet.max_row + 1):

        if sheet.cell(row, 2).value:
            continue

        label = str(sheet.cell(row, 1).value or "").strip()

        parts = label.rsplit(" - ", 1)
        key = parts[-1].strip().lower()

        if key not in headings:
            continue

        title, colour = headings[key]

        if len(categories) > 1 and len(parts) == 2:
            title = parts[0] + " - " + title

        sheet.cell(row, 1).value = title

        for cell in sheet[row]:
            cell.fill = PatternFill(
                "solid", fgColor=colour
            )

            font = copy(cell.font)
            font.bold = True
            font.color = "24374D"
            cell.font = font


# MAIN REPORT SUMMARY SCOPE V2

def extend_native_workbook(
    workbook, data, filters, options=None
):
    workbook = _extend_native_workbook_with_scope(
        workbook, data, filters, options=options
    )

    main = workbook.worksheets[0]

    titles = {
        "overall": "PRODUCTION AND SWING",
        "production": "PRODUCTION",
        "spare": "SWING",
    }

    categories = {
        row.get("asset_category")
        for row in data.result
        if row.get("asset_name")
        and row.get("asset_category")
    }

    scopes = {}

    for row in data.result:
        if row.get("is_scope_total"):
            scopes.setdefault(
                row.get("asset_category"), set()
            ).add(row.get("summary_scope"))

    for number, row in enumerate(data.result, 2):

        if not row.get("is_scope_total"):
            continue

        if row.get("asset_name"):
            continue

        scope = row.get("summary_scope")
        category = row.get("asset_category")

        if scope not in titles:
            continue

        if scope == "overall" and not {
            "production", "spare"
        }.issubset(scopes.get(category, set())):
            continue

        if main.cell(number, 2).value:
            raise ValueError(
                "Summary row alignment mismatch"
            )

        if main.cell(number, 1).value != category:
            raise ValueError(
                "Summary category alignment mismatch"
            )

        title = titles[scope]

        if len(categories) > 1:
            title = category + " - " + title

        main.cell(number, 1).value = title



    workbook._utilization_export = (
        normalize_export_options(options),
        list(data.result)
    )
    return workbook


# BELOW UTILIZATION EXPORT V2

def append_utilization_sheet(workbook):
    from copy import copy
    from decimal import Decimal
    from openpyxl.styles import PatternFill

    options, rows = workbook._utilization_export
    target = options["below_utilization_target"]

    main = workbook.worksheets[0]

    headers = {
        c.value: c.column for c in main[1]
    }

    columns = [
        ("Asset Name", "Asset Name", 18),
        ("Util (%)", "Utilization (%)", 20),
        ("Work Hrs", "Work Hrs", 16),
        ("Avail Hrs", "Available Hours (Capped)", 25),
        ("Avail (%)", "Availability (%)", 18),
        ("Breakdown Reason", "Breakdown Reason", 24),
        ("Planned Maintenance Reason",
         "Planned Maintenance Reason", 28),
        ("Machine Scope", "Machine Scope", 22),
    ]

    sheet = workbook.create_sheet(
        f"Below {target:g}% Utilization"
    )

    sheet["A1"] = sheet.title
    sheet["A1"]._style = copy(
        workbook.worksheets[1]["A1"]._style
    )

    sheet.merge_cells("A1:H1")
    sheet.row_dimensions[1].height = 30

    for col, (old, new, width) in enumerate(columns, 1):
        cell = sheet.cell(3, col, new)
        cell._style = copy(main.cell(1, headers[old])._style)
        sheet.column_dimensions[cell.column_letter].width = width

    sheet.row_dimensions[3].height = 36

    selected = []

    for row_number, row in enumerate(rows, 2):
        scope = main.cell(
            row_number, headers["Machine Scope"]
        ).value

        if scope not in ("Production", "Swing/Spare"):
            continue

        value = row.get("util_percent")

        if value is None or value == "":
            continue

        value = Decimal(str(value))

        if not value.is_finite():
            raise ValueError("Invalid utilization")

        if value < Decimal(str(target)):
            selected.append((scope, value, row_number))

    selected.sort(key=lambda item: (
        item[0] != "Production", item[1], item[2]
    ))

    for number, (_, _, source_row) in enumerate(selected, 4):

        for col, (old, new, width) in enumerate(columns, 1):
            original = main.cell(source_row, headers[old])
            cell = sheet.cell(number, col)

            cell.value = original.value
            cell.data_type = original.data_type
            cell._style = copy(original._style)

            if original.hyperlink:
                cell.hyperlink = copy(original.hyperlink)

        cell = sheet.cell(number, 2)
        cell.fill = PatternFill("solid", fgColor="FCE8E6")

        font = copy(cell.font)
        font.bold = True
        font.color = "A61C1C"
        cell.font = font

        sheet.row_dimensions[number].height = 24

    sheet.freeze_panes = "B4"
    sheet.sheet_view.showGridLines = False
    sheet.page_setup.orientation = "landscape"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.print_title_rows = "1:3"

    workbook.move_sheet(
        sheet, offset=2 - workbook.index(sheet)
    )

    # Rename only the requested main report headings.
    for old, new in (
        ("Avail Hrs", "Available Hours (Capped)"),
        ("Avail Hrs Above 100", "Available Hrs (Not Capped)")
    ):
        cell = main.cell(1, headers[old])
        cell.value = new
        main.column_dimensions[cell.column_letter].width = 24

    main.row_dimensions[1].height = 36


# EXCEL DIRECT HOURS FORMULAS V2


def apply_excel_au_formulas(workbook):
    apply_excel_summary_hours(workbook)
    from openpyxl.utils import get_column_letter

    main = workbook.worksheets[0]

    _, rows = workbook._utilization_export

    headers = {c.value: c.column for c in main[1]}

    required = get_column_letter(headers["Req Hrs"])
    work = get_column_letter(headers["Work Hrs"])

    capped = get_column_letter(
        headers["Available Hours (Capped)"]
    )

    uncapped = get_column_letter(
        headers["Available Hrs (Not Capped)"]
    )

    for number, row in enumerate(rows, 2):

        if not (
            row.get("asset_name")
            or row.get("is_scope_total")
        ):
            continue

        availability = main.cell(
            number, headers["Avail (%)"]
        )

        utilization = main.cell(
            number, headers["Util (%)"]
        )

        availability.value = (
            f"=IFERROR({uncapped}{number}/"
            f"{required}{number}*100,0)"
        )

        utilization.value = (
            f"=IFERROR({work}{number}/"
            f"{capped}{number}*100,0)"
        )

        availability.number_format = '0.00"%"'
        utilization.number_format = '0.00"%"'

    workbook.calculation.calcMode = "auto"
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True


# EXCEL SUMMARY HOURS FORMULAS V1

def apply_excel_summary_hours(workbook):
    from openpyxl.utils import get_column_letter

    main = workbook.worksheets[0]
    _, rows = workbook._utilization_export

    headers = {c.value: c.column for c in main[1]}

    fields = (
        "Req Hrs",
        "Work Hrs",
        "Available Hours (Capped)",
        "Available Hrs (Not Capped)",
        "Mechanical Downtime",
    )

    groups = {}

    for number, row in enumerate(rows, 2):

        category = row.get("asset_category")

        group = groups.setdefault(category, {
            "Production": [],
            "Swing/Spare": [],
            "totals": {},
        })

        if row.get("is_scope_total"):
            scope = row.get("summary_scope")

            if scope in group["totals"]:
                raise ValueError("Duplicate summary scope")

            group["totals"][scope] = number

        elif row.get("asset_name"):

            scope = main.cell(
                number, headers["Machine Scope"]
            ).value

            if scope not in ("Production", "Swing/Spare"):
                raise ValueError("Unknown machine scope")

            group[scope].append(number)

    def ranges(numbers, letter):
        if not numbers:
            return ""

        result = []
        start = end = numbers[0]

        for number in numbers[1:]:
            if number == end + 1:
                end = number
            else:
                result.append(
                    f"{letter}{start}:{letter}{end}"
                    if start != end else f"{letter}{start}"
                )
                start = end = number

        result.append(
            f"{letter}{start}:{letter}{end}"
            if start != end else f"{letter}{start}"
        )

        return ",".join(result)

    for group in groups.values():

        totals = group["totals"]

        for heading in fields:

            column = headers[heading]
            letter = get_column_letter(column)

            for scope, machine_scope in (
                ("production", "Production"),
                ("spare", "Swing/Spare"),
            ):
                if scope not in totals:
                    continue

                references = ranges(
                    group[machine_scope], letter
                )

                main.cell(
                    totals[scope], column
                ).value = (
                    f"=SUM({references})"
                    if references else "=0"
                )

            if "overall" in totals:

                references = []

                for scope, machine_scope in (
                    ("production", "Production"),
                    ("spare", "Swing/Spare"),
                ):
                    if scope in totals:
                        references.append(
                            f"{letter}{totals[scope]}"
                        )
                    elif group[machine_scope]:
                        references.append(
                            ranges(
                                group[machine_scope],
                                letter
                            )
                        )

                main.cell(
                    totals["overall"], column
                ).value = (
                    "=SUM(" + ",".join(references) + ")"
                    if references else "=0"
                )


# WORKING DELAY VIEW LINKS V2

def append_working_delay_references(workbook):
    from openpyxl.styles import (
        Font, Alignment, Border, Side, PatternFill
    )

    main = workbook.worksheets[0]
    refs = workbook["View References"]

    _, rows = workbook._utilization_export

    headers = {c.value: c.column for c in main[1]}

    delay_col = headers["Other Delay Reason"]
    asset_col = headers["Asset Name"]
    scope_col = headers["Machine Scope"]

    ref_row = refs.max_row + 3

    side = Side(style="thin", color="B4C6E7")

    border = Border(
        left=side, right=side,
        top=side, bottom=side
    )

    for number, row in enumerate(rows, 2):

        asset = row.get("asset_name")

        if not asset or row.get("is_scope_total"):
            continue

        asset = asset.strip()

        assert str(
            main.cell(number, asset_col).value or ""
        ).strip() == asset

        scope = main.cell(number, scope_col).value

        assert scope in ("Production", "Swing/Spare")

        original = main.cell(number, delay_col)
        text = str(original.value or "").strip()

        entries = []

        for detail in (
            row.get("other_delay_reason_details") or []
        ):
            reason = str(
                detail.get("reason") or ""
            ).strip()

            if reason:
                entries.append((
                    detail.get("date") or "",
                    reason
                ))

        combined = "\n".join(
            reason for _, reason in entries
        )

        if text and " ".join(text.split()) != " ".join(
            combined.split()
        ):
            entries.append(("", text))

        if not entries:
            continue

        _excel_text(
            refs.cell(ref_row, 1),
            f"{asset} - {scope} - Working Delay Reasons"
        )

        refs.merge_cells(
            start_row=ref_row,
            start_column=1,
            end_row=ref_row,
            end_column=7
        )

        title = refs.cell(ref_row, 1)

        title.font = Font(
            bold=True, size=14, color="FFFFFF"
        )

        title.fill = PatternFill(
            "solid", fgColor="203864"
        )

        title.alignment = Alignment(vertical="center")

        refs.row_dimensions[ref_row].height = 28

        _excel_link(
            refs.cell(ref_row + 1, 1),
            main,
            f"A{number}",
            "Back to Report"
        )

        _excel_link(original, refs, f"A{ref_row}")

        header = ref_row + 3

        _excel_header(
            refs, header,
            ["Date", "Fleet Number", "Working Delay Reason"]
        )

        refs.merge_cells(
            start_row=header,
            start_column=3,
            end_row=header,
            end_column=7
        )

        current = ref_row + 4

        for date, reason in entries:

            _excel_text(
                refs.cell(current, 1),
                str(date)[:10]
            )

            _excel_text(
                refs.cell(current, 2), asset
            )

            _excel_text(
                refs.cell(current, 3), reason
            )

            refs.merge_cells(
                start_row=current,
                start_column=3,
                end_row=current,
                end_column=7
            )

            for col in range(1, 8):

                cell = refs.cell(current, col)
                cell.border = border

                cell.fill = PatternFill(
                    "solid",
                    fgColor=(
                        "F0F4FA"
                        if current % 2 == 0
                        else "FFFFFF"
                    )
                )

                cell.alignment = Alignment(
                    vertical="top",
                    wrap_text=True
                )

            line_count = sum(
                max(1, (len(line) + 119) // 120)
                for line in reason.splitlines()
            )

            refs.row_dimensions[current].height = min(
                400, max(25, line_count * 16 + 8)
            )

            current += 1

        ref_row = current + 3
