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
            "label": "Fleet",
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
        "payload": {'doctype': 'Bell Results',
         'label': 'Payload',
         'fields': ['fleet_number',
                    'fetched_at',
                    'payload',
                    'payload_timestamp',
                    'payload_units'],
         'search': ['fleet_number'],
         'raw': []},
        "loads": {'doctype': 'Bell Results',
         'label': 'Loads',
         'fields': ['fleet_number', 'fetched_at', 'load_count', 'load_count_timestamp'],
         'search': ['fleet_number'],
         'raw': []},
        "levels": {
            "doctype": "Bell Results",
            "label": "Fuel & DEF Levels",
            "fields": [
                "fleet_number",
                "fetched_at",
                "fuel_remaining",
                "fuel_remaining_timestamp",
                "def_remaining",
                "def_remaining_timestamp"
            ],
            "search": [
                "fleet_number"
            ],
            "raw": []
        },
        "regeneration": {
            "doctype": "Bell Results",
            "label": "Active Regeneration",
            "fields": [
                "fleet_number",
                "fetched_at",
                "active_regeneration_hours",
                "active_regeneration_hours_timestamp"
            ],
            "search": [
                "fleet_number"
            ],
            "raw": []
        },
        "idle": {
            "doctype": "Bell Results",
            "label": "Idling Time",
            "fields": [
                "fleet_number", "idle_hours", "idle_hours_timestamp", "fetched_at",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "fuel": {
            "doctype": "Bell Equipment Fuel Consumption",
            "label": "Fuel Usage",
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
                "engine_status_timestamp", "fetched_at",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "faults": {
            "doctype": "Bell Equipment Fault Codes",
            "label": "Fault Codes & Events",
            "fields": [
                "fleet_number", "model", "fault_code", "severity", "fault_source",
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
            "label": "Fleet",
            "fields": [
                "fleet_number", "model", "mapping_status",
                "site",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "hours": {
            "doctype": "Kobelco Results",
            "label": "Operating Hours",
            "fields": [
                "fleet_number", "operating_hours", "operating_hours_timestamp",
                "pto_hours", "pto_hours_timestamp", "snapshot_timestamp",
                "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "location": {
            "doctype": "Kobelco Results",
            "label": "Location & Movement",
            "fields": [
                "fleet_number", "latitude", "longitude",
                "location_timestamp", "altitude", "altitude_units",
                "engine_status", "engine_status_timestamp", "snapshot_timestamp",
                "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "loads": {
            "doctype": "Kobelco Results",
            "label": "Payload & Loads",
            "fields": [
                "fleet_number", "load_count", "load_count_timestamp",
                "snapshot_timestamp", "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "idle": {
            "doctype": "Kobelco Results",
            "label": "Idling Time",
            "fields": [
                "fleet_number", "idle_hours", "idle_hours_timestamp",
                "snapshot_timestamp", "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "levels": {
            "doctype": "Kobelco Results",
            "label": "Fuel & DEF Levels",
            "fields": [
                "fleet_number", "fuel_remaining", "fuel_remaining_timestamp",
                "def_remaining", "def_remaining_timestamp", "snapshot_timestamp",
                "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "fuel": {
            "doctype": "Kobelco Results",
            "label": "Fuel Usage",
            "fields": [
                "fleet_number", "fuel_consumption", "fuel_units",
                "fuel_consumption_timestamp", "fuel_used_last24", "fuel_used_last24_units",
                "fuel_used_last24_timestamp", "snapshot_timestamp", "fetched_at",
                "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
        "source": {
            "doctype": "Kobelco Results",
            "label": "API Source Data",
            "fields": [
                "fleet_number", "model", "fleet_snapshot_timestamp",
                "fleet_version", "snapshot_time_basis", "snapshot_timestamp",
                "fetched_at", "source_time_warning",
            ],
            "search": ["fleet_number"],
            "raw": ["raw_json", "raw_response"],
        },
    },
    "MPI": {
        "fleet": {
            "doctype": "MPI Results",
            "label": "Fleet",
            "fields": ["fleet_number", "model", "mapping_status"],
            "search": ["fleet_number"],
            "raw": [],
        },
        "location": {
            "doctype": "MPI Results",
            "label": "Location & Movement",
            "fields": [
                "fleet_number", "latitude", "longitude", "speed",
                "direction", "zone", "position_timestamp", "modified",
            ],
            "search": ["fleet_number"],
            "raw": [],
        },
        "activity": {
            "doctype": "MPI Results",
            "label": "Vehicle Activity",
            "fields": [
                "fleet_number", "current_mileage", "initial_mileage",
                "movement_duration", "parking_time", "position_timestamp", "active", "modified",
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
def _bell_fleet_inventory(report, selected):
    """One row per readable Bell asset."""
    import re

    if not frappe.has_permission("Asset", "read"):
        return []
    if not {"item_code", "location"}.issubset(_permitted_fields("Asset")):
        frappe.throw("Asset Item Code and Location access is required.", frappe.PermissionError)

    asset_filters = {}
    if selected.get("site"):
        asset_filters["location"] = ["in", selected["site"]]
    assets = frappe.get_list(
        "Asset", filters=asset_filters,
        fields=["name", "item_code", "location"],
        order_by="name asc", limit_page_length=0,
    )
    if not assets:
        return []

    # The report exposes only mapping status/model for readable Assets. Do not
    # read the shared settings document (it contains other sites and credentials).
    mapping_rows = frappe.get_all(
        "Bell Machine Mapping",
        filters={
            "parent": "API Bell Settings",
            "parenttype": "API Bell Settings",
            "parentfield": "machine_mappings",
            "asset": ["in", [asset.name for asset in assets]],
        },
        fields=["asset", "model"],
        order_by="idx asc",
        limit_page_length=0,
    )
    mappings = {}
    for mapping in mapping_rows:
        mappings.setdefault(mapping.asset, mapping)

    reporting = {
        row.get("asset") for row in report.populations.get("fleet", [])
        if row.get("_measurement") and row["_measurement"] <= report.now
        and row.get("import_status") != "Failed"
        and not row.get("import_failed")
    }
    search = (selected.get("fleet_number") or "").casefold()
    rows = []
    for asset in assets:
        item_code = str(asset.get("item_code") or "")
        if asset.name not in mappings and not re.match(r"^bell(?:\b|_)", item_code, re.I):
            continue
        if search and search not in asset.name.casefold():
            continue
        mapping = mappings.get(asset.name)
        status = "Unmapped" if mapping is None else (
            "Mapped" if asset.name in reporting else "Non-reporting"
        )
        rows.append({
            "name": asset.name,
            "fleet_number": asset.name,
            "model": (mapping.get("model") if mapping else None) or report.models.get(asset.name),
            "mapping_status": status,
            "site": asset.get("location"),
        })
    return rows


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
    if oem == "BELL" and dataset == "fleet":
        rows = _bell_fleet_inventory(report, selected)
        summary = dict(result.get("summary") or {})
        summary["machines_reporting"] = sum(
            row["mapping_status"] == "Mapped" for row in rows
        )
        result.update(
            label="Fleet", rows=rows, total=len(rows), start=0,
            columns=["fleet_number", "model", "mapping_status", "site"],
            has_more=False, has_previous=False, previous_start=0, next_start=None,
            summary=summary,
            comparison=result.get('comparison', []),
        )
    if oem == "BELL" and dataset == "fuel":
        result["columns"] = ["operational_date", "fleet_number", "shift_fuel", "fuel_status"]
        sources = {row["name"]: row for row in report.populations.get("fuel", [])}
        for row in result["rows"]:
            source = sources.get(row["name"], {})
            status = source.get("import_status")
            value = row.get("fuel_consumed")
            units = str(source.get("fuel_units") or "").strip().casefold()
            if status == "Failed":
                row["fuel_status"] = "Failed"
                row["fuel_consumed"] = None
            elif status in ("No Fuel Reading", "Missing"):
                row["fuel_status"] = "Missing"
                row["fuel_consumed"] = None
            elif value is None:
                row["fuel_status"] = "Check reading"
            elif units not in ("l", "litre", "litres", "liter", "liters"):
                row["fuel_status"] = "Check units"
                row["fuel_consumed"] = None
            elif source.get("period_unverified"):
                row["fuel_status"] = "Unconfirmed"
            else:
                row["fuel_status"] = "Success"
            shift = row.get("shift") or "Unconfirmed"
            reading = row.get("fuel_consumed")
            row["shift_fuel"] = f"{shift}: {reading if reading is not None else '—'}"
    labels = dict(CONTEXT_LABELS, **BELL_LABELS)
    if oem == "KOBELCO":
        labels.update(operating_hours="Cumulative Operating Hours", pto_hours="Cumulative PTO Hours",
                      idle_hours="Cumulative Idle Hours", fuel_consumption="Cumulative Fuel Consumption",
                      fuel_used_last24="Fuel Used — Last 24 Hours", snapshot_timestamp="Snapshot (SAST)",
                      fetched_at="ERP Pull (SAST)")
    if oem == "MPI":
        labels.update(position_timestamp="MPI Position Time (SAST)", modified="ERP Record Updated (SAST)",
                      position_status="Position Status", movement_duration="Movement Duration", parking_time="Parking Duration",
                      speed="Speed (API units)", current_mileage="Current Mileage (API units)",
                      initial_mileage="Initial Mileage (API units)")
    if oem == "BELL" and dataset == "fuel":
        labels.update(operational_date="Date", fuel_status="Status",
                      shift_fuel="Shift Fuel Reading (L)")
    if oem == "BELL" and dataset == "hours":
        labels["shift_date"] = "Date"
        labels["data_quality"] = "Status"
        labels["day_hours"] = "End of Day Shift Machine Hours"
        labels["night_hours"] = "End of Night Shift Machine Hours"
        labels["total_hours"] = "Total Machine Hours"
    meta = frappe.get_meta(result["doctype"]) if result["doctype"] else None
    result["fields"] = []
    columns = result.pop("columns")
    if oem == "BELL" and dataset == "fleet":
        columns = [field for field in ("fleet_number", "model", "mapping_status", "site") if field in columns]
    for field in columns:
        df = meta.get_field("asset" if field == "fleet_number" else field) if meta else None
        label = labels.get(field) or (df.label if df else field.replace("_", " ").title())
        result["fields"].append({"fieldname": field, "label": label})
    return result


@frappe.whitelist()
def get_dataset(oem, dataset, search="", start=0, page_length=25, filters=None, show_all=False):
    try:
        start = max(0, int(start))
        page_length = min(100, max(1, int(page_length)))
    except (TypeError, ValueError):
        frappe.throw("Invalid pagination values.")
    if str(show_all).lower() in ("1", "true"):
        start, page_length = 0, None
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
    export_rows = result["rows"]
    if result['oem']=='KOBELCO' and dataset in ('hours','fuel','loads','idle','levels'):
        # The compact daily row and its hourly drill-down share the same filtered
        # source population. Keep each metric from the same latest snapshot.
        hourly = workbook.create_sheet('Hourly Snapshots')
        append(hourly, [f['label'] for f in fields])
        latest = {}
        for row in sorted(export_rows, key=lambda r:(r.get('snapshot_timestamp') or '',
                          r.get('fetched_at') or '',r['name']), reverse=True):
            fleet = row.get('fleet_number')
            key = (row.get('operational_date'), fleet if fleet and fleet!='Unmapped' else row['name'])
            latest.setdefault(key,row)
        for row in export_rows:
            append(hourly,[row.get(f['fieldname']) for f in fields])
        import re
        export_rows = sorted(latest.values(),key=lambda r:[int(v) if v.isdigit() else v.casefold()
                             for v in re.split(r'(\d+)',str(r.get('fleet_number') or ''))])
        export_rows.sort(key=lambda r:r.get('operational_date') or '',reverse=True)
    append(sheet, [f["label"] for f in fields])
    for row in export_rows:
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
        append(selected, [key, (", ".join(value) if isinstance(value, list) else value) or "All"])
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
    if (oem or "").upper() == "BELL" and dataset == "fleet":
        result = _report(oem, dataset, filters, page_length=None)
        row = next((row for row in result["rows"] if row["name"] == name), None)
        if row is None:
            frappe.throw("Fleet asset is unavailable for these filters.", frappe.PermissionError)
        return {"doctype": "Asset", "record": row, "raw": {}}

    config, doctype = _dataset(oem, dataset)
    permitted = _permitted_fields(doctype)

    fields = ["name"] + sorted(permitted)
    if oem.upper() == "MPI":
        from engineering.controllers.machine_iot_reporting import MPI_FIELDS
        fields = ['name', 'modified', *sorted(permitted & MPI_FIELDS)]
    rows = frappe.get_list(
        doctype,
        filters={"name": name},
        fields=fields,
        page_length=1,
    )

    if not rows:
        frappe.throw("Record not found or you do not have permission to view it.")

    record = rows[0]
    if oem.upper() == "MPI":
        from engineering.controllers.machine_iot_reporting import mpi_values
        record = mpi_values(record)
        record.pop('null_fields', None)
        # Durations replace the raw seconds in this read-only presentation.
        record.pop('moving', None)
        record.pop('parking_duration', None)
        record['modified'] = sast_display(record.get('modified'), ZoneInfo(frappe.utils.get_system_timezone()))
    if oem.upper() == "KOBELCO" and (record.get("telemetry_version") or 0) >= 2:
        for field, value in list(record.items()):
            if field.endswith("_available") and value in (0, "0", False):
                if field[:-10] in record:
                    record[field[:-10]] = None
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
