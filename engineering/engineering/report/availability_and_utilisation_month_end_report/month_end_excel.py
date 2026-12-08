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

    from engineering.engineering.report.availability_and_utilisation_month_end_report import availability_and_utilisation_month_end_report as report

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
    scope_map = report.get_spare_swing_asset_map(filters)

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
                if report.get_spare_swing_reason(asset, scope_map)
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

    breakdowns = report.get_month_end_pbm_reason_details_by_type(
        filters, list(machines), "Breakdown",
        include_classification=True,
    )

    maintenance = report.get_month_end_pbm_reason_details_by_type(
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
    from frappe.utils import cint

    # Enable only after site-specific security acceptance.
    if not cint(frappe.conf.get(
        "au_month_end_enhanced_excel_enabled", 0
    )):
        frappe.throw(
            "Enhanced Excel export is not enabled for this site",
            frappe.PermissionError,
        )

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
