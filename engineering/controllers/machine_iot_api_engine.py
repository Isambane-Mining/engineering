"""Read-only OEM API data browser for Engineering."""

import frappe
from zoneinfo import ZoneInfo

from engineering.controllers.machine_iot_bell import (
    SAST, sast_display,
)

HIDDEN_OEM_ID_FIELDS = {
    "equipment_id", "pin", "serial_number", "engine_number",
    "imei", "plate", "vehiclenumber", "agentid", "uniqid", "typeid",
}


DATASETS = {
    "BELL": {
        "fleet": {
            "doctype": "Bell Results",
            "label": "Machine & Fleet",
            "fields": ["fleet_number", "model", "mapping_status"],
            "search": ["fleet_number"],
            "raw": [],
        },
        "hours": {
            "doctype": "Bell Operating Hours Reading",
            "label": "Operating Hours",
            "fields": ["fleet_number", "model", "day_hours", "night_hours",
                       "total_hours", "difference", "source_measurement_timestamp",
                       "retrieved_at", "shift_date", "data_quality"],
            "search": ["fleet_number"],
            "raw": [],
        },
        "fuel": {
            "doctype": "Bell Equipment Fuel Consumption",
            "label": "Fuel & Fluids",
            "fields": ["fleet_number", "model", "fuel_consumed", "fuel_units",
                       "measurement_timestamp", "retrieved_at", "import_status", "data_quality"],
            "search": ["fleet_number"],
            "raw": ["source_event_xml"],
        },
        "location": {
            "doctype": "Bell Results",
            "label": "Location & Movement",
            "fields": [
                "fleet_number", "model", "latitude", "longitude",
                "location_timestamp", "odometer", "odometer_units",
                "odometer_timestamp", "engine_running",
                "engine_status_timestamp",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "faults": {
            "doctype": "Bell Equipment Fault Codes",
            "label": "Fault Codes & Events",
            "fields": [
                "fleet_number", "model", "fault_code",
                "description", "occurred_at", "retrieved_at",
            ],
            "search": ["fleet_number"],
            "raw": ["source_event_xml"],
        },
        "source": {
            "doctype": "Bell Results",
            "label": "API Source Data",
            "fields": ["fleet_number", "model", "fetched_at", "fleet_snapshot_timestamp"],
            "search": ["fleet_number"],
            "raw": ["raw_xml"],
        },
        "fuel_events": {
            "doctype": "Bell Equipment Fuel Consumption",
            "label": "Fuel Consumption Events",
            "fields": [
                "fleet_number", "model", "fuel_consumed",
                "fuel_units", "measurement_timestamp", "retrieved_at",
            ],
            "search": ["fleet_number"],
            "raw": ["source_event_xml"],
        },
    },
    "KOBELCO": {
        "fleet": {
            "doctype": "Kobelco Results",
            "label": "Machine & Fleet",
            "fields": ["fleet_number", "model", "mapping_status"],
            "search": ["fleet_number"],
            "raw": [],
        },
        "hours": {
            "doctype": "Kobelco Results",
            "label": "Operating Hours",
            "fields": [
                "fleet_number", "model", "operating_hours",
                "operating_hours_timestamp", "idle_hours",
                "idle_hours_timestamp", "pto_hours",
                "pto_hours_timestamp", "snapshot_timestamp", "fetched_at",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "fuel": {
            "doctype": "Kobelco Results",
            "label": "Fuel & Fluids",
            "fields": [
                "fleet_number", "model", "fuel_consumption", "fuel_units",
                "fuel_consumption_timestamp", "fuel_used_last24",
                "fuel_used_last24_units", "fuel_used_last24_timestamp",
                "fuel_remaining", "fuel_remaining_timestamp",
                "def_remaining", "def_remaining_timestamp",
                "fuel_tank_capacity", "fuel_tank_capacity_units",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "location": {
            "doctype": "Kobelco Results",
            "label": "Location & Movement",
            "fields": [
                "fleet_number", "model", "latitude", "longitude",
                "location_timestamp", "altitude", "altitude_units",
                "engine_status", "engine_status_timestamp",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "source": {
            "doctype": "Kobelco Results",
            "label": "API Source Data",
            "fields": [
                "fleet_number", "model", "snapshot_timestamp",
                "fleet_snapshot_timestamp", "fetched_at", "fleet_version",
                "snapshot_time_basis", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
    },
    "MPI": {
        "fleet": {
            "doctype": "MPI Results",
            "label": "Machine & Fleet",
            "fields": ["fleet_number", "vehicle_name", "model", "active"],
            "search": ["fleet_number"],
            "raw": [],
        },
        "location": {
            "doctype": "MPI Results",
            "label": "Location & Movement",
            "fields": [
                "fleet_number", "latitude", "longitude", "speed",
                "direction", "moving", "parking_duration", "zone",
                "position_timestamp",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "activity": {
            "doctype": "MPI Results",
            "label": "Vehicle Activity",
            "fields": [
                "fleet_number", "current_mileage", "initial_mileage",
                "position_timestamp", "active",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
    },
}


def _dataset(oem, dataset):
    oem = (oem or "").upper()
    config = DATASETS.get(oem, {}).get(dataset)
    if not config:
        frappe.throw("This OEM dataset is not available yet.")
    doctype = config["doctype"]
    if not frappe.has_permission(doctype, "read"):
        frappe.throw("You do not have permission to view this dataset.", frappe.PermissionError)
    return config, doctype


def _permitted_fields(doctype):
    """Only expose fields at permission level zero."""
    meta = frappe.get_meta(doctype)
    return {
        df.fieldname
        for df in meta.fields
        if df.fieldname and (df.permlevel or 0) == 0
    }


@frappe.whitelist()
def get_catalogue():
    result = {oem: [] for oem in (
        "BELL", "KOBELCO", "MPI", "CTRACK", "CAT", "VOLVO"
    )}
    for oem, datasets in DATASETS.items():
        result[oem] = [
            {"key": key, "label": value["label"], "doctype": value["doctype"]}
            for key, value in datasets.items()
            if frappe.has_permission(value["doctype"], "read")
        ]
    return result


BELL_LABELS = {
    "fleet_number": "Fleet Number", "model": "Model",
    "day_hours": "Day Shift Machine Hours", "night_hours": "Night Shift Machine Hours",
    "total_hours": "Total Machine Hours", "difference": "Day vs Night Difference",
    "source_measurement_timestamp": "Bell Measurement Time", "retrieved_at": "Isambane Pull Time",
    "shift_date": "Shift Date", "data_quality": "Data Quality",
    "fuel_consumed": "Diesel Used (Last 24 Hours)", "fuel_units": "Fuel Units",
    "measurement_timestamp": "Bell Measurement Time", "import_status": "Import Status",
}
def _report(oem, dataset, filters=None, search="", start=0, page_length=25):
    from engineering.controllers.machine_iot_report import normalize_filters
    from engineering.controllers.machine_iot_reporting import Report, CONTEXT_LABELS
    oem = (oem or "").upper()
    if oem not in ("BELL", "KOBELCO", "MPI", "CTRACK", "CAT", "VOLVO"):
        frappe.throw("Unknown OEM.")
    try:
        selected = normalize_filters(filters, search)
    except (TypeError, ValueError) as error:
        frappe.throw(str(error))
    if oem in DATASETS:
        _dataset(oem, dataset)
    report = Report(oem, DATASETS.get(oem, {}), _permitted_fields, selected)
    result = report.response(dataset, start, page_length)
    labels = dict(CONTEXT_LABELS, **BELL_LABELS)
    if oem == "BELL" and dataset == "hours":
        labels["shift_date"] = "Date"
        labels["data_quality"] = "Status"
        labels["day_hours"] = "End of Day Shift Machine Hours"
        labels["night_hours"] = "End of Night Shift Machine Hours"
        labels["total_hours"] = "Total Machine Hours"
    meta = frappe.get_meta(result["doctype"]) if result["doctype"] else None
    result["fields"] = []
    for field in result.pop("columns"):
        df = meta.get_field("asset" if field == "fleet_number" else field) if meta else None
        label = labels.get(field) or (df.label if df else field.replace("_", " ").title())
        result["fields"].append({"fieldname": field, "label": label})
    return result


@frappe.whitelist()
def get_dataset(oem, dataset, search="", start=0, page_length=25, filters=None):
    try:
        start = max(0, int(start))
        page_length = min(100, max(1, int(page_length)))
    except (TypeError, ValueError):
        frappe.throw("Invalid pagination values.")
    return _report(oem, dataset, filters, search, start, page_length)


@frappe.whitelist()
def get_filter_options():
    sites = []
    if frappe.has_permission("Location", "read"):
        sites = [r["name"] for r in frappe.get_list("Location", fields=["name"], order_by="name", limit_page_length=0)]
    return {"sites": sites}


def build_export(oem, dataset, filters=None, search=""):
    """Use precisely the UI population, including all pages, without database writes."""
    from io import BytesIO
    from openpyxl import Workbook
    result = _report(oem, dataset, filters, search, page_length=None)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Records"
    def append(target, values):
        # Force all strings to literal Excel text, including formula-looking source values.
        from openpyxl.cell.cell import Cell
        cells = []
        for value in values:
            cell = Cell(target, value=value)
            if isinstance(value, str):
                cell.data_type = "s"
            cells.append(cell)
        target.append(cells)
    fields = result["fields"]
    append(sheet, [f["label"] for f in fields])
    for row in result["rows"]:
        append(sheet, [row.get(f["fieldname"]) for f in fields])
        if result['oem']=='BELL' and result['dataset']=='hours':
            from openpyxl.styles import Font, PatternFill
            for column,field in enumerate(fields,1):
                if field['fieldname'] not in ('day_hours','night_hours'):
                    continue
                cell=sheet.cell(sheet.max_row,column)
                colors={'Failed':('FF9A3412','FFFFF7ED'),'Missing':('FFB91C1C','FFFEF2F2')}
                if cell.value in colors:
                    foreground,background=colors[cell.value]
                    cell.font=Font(color=foreground,bold=True)
                    cell.fill=PatternFill('solid',fgColor=background)
    summary = workbook.create_sheet("Summary")
    for key, value in result["summary"].items():
        if isinstance(value, dict):
            value = "; ".join(f"{amount} {unit}" for unit, amount in value.items())
        append(summary, [key, value])
    compare = workbook.create_sheet("Day Night Comparison")
    append(compare, ["Fleet Number", "Day Hours", "Night Hours", "Difference"])
    for row in result["comparison"]:
        append(compare, [row.get(f) for f in ("fleet_number", "day_hours", "night_hours", "difference")])
    selected = workbook.create_sheet("Filters")
    append(selected, ["OEM", result["oem"]])
    append(selected, ["Dataset", result["dataset"]])
    append(selected, ["Summary scope", result["summary_scope"]])
    for key, value in result["filters"].items():
        append(selected, [key, value or "All"])
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()


@frappe.whitelist()
def export_excel(oem, dataset, filters=None, search=""):
    content = build_export(oem, dataset, filters, search)
    frappe.local.response.filename = "machine-iot-report.xlsx"
    frappe.local.response.filecontent = content
    frappe.local.response.type = "binary"


@frappe.whitelist()
def get_record(oem, dataset, name, filters=None):
    config, doctype = _dataset(oem, dataset)
    permitted = _permitted_fields(doctype)

    fields = ["name"] + sorted(permitted)
    rows = frappe.get_list(
        doctype,
        filters={"name": name},
        fields=fields,
        page_length=1,
    )

    if not rows:
        frappe.throw("Record not found or you do not have permission to view it.")

    record = rows[0]
    raw_fields = [field for field in config["raw"] if field in permitted]
    raw = {field: record.get(field) for field in raw_fields}

    if oem.upper() == "BELL" and dataset in ("hours", "fuel"):
        projection = next((row for row in _report(oem, dataset, filters, page_length=None)["rows"]
                           if row["name"] == name), None)
        if projection:
            record.update({key: value for key, value in projection.items()
                           if key in config["fields"] or key.endswith("_reading")})
        record.pop("reading_key", None)
        record.pop("external_key", None)

    from engineering.controllers.machine_iot_reporting import source_timezone
    meta = frappe.get_meta(doctype)
    system_tz = ZoneInfo(frappe.utils.get_system_timezone())
    for field in list(record):
        df = meta.get_field(field)
        if df and df.fieldtype == "Datetime":
            value = record.get(field)
            if isinstance(value, str) and "SAST" in value:
                continue
            record[field] = sast_display(value, source_timezone(oem.upper(), doctype, field, system_tz))

    record["fleet_number"] = record.get("asset") or "Unmapped"
    for field in (
        "asset", *HIDDEN_OEM_ID_FIELDS,
    ):
        record.pop(field, None)

    # Do not send large source payloads as part of the ordinary detail object.
    for field in raw_fields:
        record.pop(field, None)

    return {
        "doctype": doctype,
        "record": record,
        "raw": raw,
        "raw_available": bool(raw_fields),
    }
