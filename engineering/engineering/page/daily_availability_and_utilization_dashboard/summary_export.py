"""Presentation workbook for the Daily A&U Dashboard's selected Engine data."""

from collections import defaultdict
from io import BytesIO

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.chart.data_source import AxDataSource, StrRef
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import daily_availability_and_utilization_dashboard as dashboard

TARGETS = (0.85, 0.80)
BAR_COLOURS = ("FBB88E", "7F7F7F")
TARGET_COLOURS = ("B2B2B2", "FFFF00")
PRIME_MOVERS = ("Excavator", "Dozer", "ADT")
CATEGORY_ORDER = PRIME_MOVERS + tuple(c for c in dashboard.UI_CATEGORIES if c not in PRIME_MOVERS)
HEADERS = ("Fleet Number", "Hours", "Breakdown Hours", "Availability", "Utilisation",
           "Availability Target", "Utilisation Target")
NAVY = "122B43"


def _metrics(rows, basis):
    if basis == dashboard.INDUSTRY_FORMULA:
        summary = dashboard.industry_engine().total_row(rows)
        return (summary["working_hours"], summary["breakdown_hours"],
                summary["availability_percent"], summary["use_of_availability_percent"])
    summary = dashboard.dashboard_summary(rows, basis, indent=0)
    def ratio(field):
        value = summary.get(field)
        return value / 100 if value is not None else None
    return (summary["work_hours"], summary["breakdown_hours"],
            ratio("availability_percentage"), ratio("utilisation_percentage"))


def _sections(source_rows, basis):
    groups = defaultdict(lambda: defaultdict(list))
    for row in source_rows:
        if dashboard.get_indent(row) != 3 or row.get("is_formula_row") or row.get("is_total_row"):
            continue
        category, fleet = dashboard.get_category(row), dashboard.get_machine(row)
        if category in CATEGORY_ORDER and fleet:
            spare = bool(int(row.get("is_spare_swing_unit") or 0))
            groups[category, spare][fleet].append(row)
    for category in CATEGORY_ORDER:
        for spare in (False, True):
            fleets = groups.get((category, spare))
            if not fleets:
                continue
            atoms = [atom for rows in fleets.values() for atom in rows]
            label = "Swing / Spare" if spare else "Production" if category in PRIME_MOVERS else ""
            name = f"{category} • {label}" if label else category
            yield (name, [(fleet, *_metrics(rows, basis)) for fleet, rows in sorted(fleets.items())],
                   _metrics(atoms, basis), spare)
    for name, categories in (("Prime Movers", PRIME_MOVERS),
                             ("Auxiliary", CATEGORY_ORDER[len(PRIME_MOVERS):])):
        totals = []
        for spare in (False, True):
            category_rows = [(category, [atom for rows in groups.get((category, spare), {}).values()
                                         for atom in rows]) for category in categories]
            category_rows = [(category, rows) for category, rows in category_rows if rows]
            if not category_rows:
                continue
            suffix = " • Swing / Spare" if spare else ""
            totals.append((f"{name} • Summary{suffix}",
                           [(category, *_metrics(rows, basis)) for category, rows in category_rows],
                           _metrics([atom for _, rows in category_rows for atom in rows], basis), spare))
        yield from totals


def _text(cell, value):
    cell.value = value
    if isinstance(value, str):
        cell.data_type = "s"  # Site and fleet labels must remain literal spreadsheet text.


def _band(sheet, row, last_col, text, fill, size=11, colour="FFFFFF"):
    sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_col)
    c = sheet.cell(row, 1)
    _text(c, text)
    c.fill = PatternFill("solid", fgColor=fill)
    c.font = Font(name="Calibri", size=size, bold=True, color=colour)
    c.alignment = Alignment(vertical="center")
    sheet.row_dimensions[row].height = 32 if size > 15 else 22


def _table_row(sheet, row, values, fill, header=False, total=False):
    for col, value in enumerate(values, 1):
        cell = sheet.cell(row, col)
        _text(cell, value)
        cell.fill = PatternFill("solid", fgColor=fill)
        cell.font = Font(name="Calibri", color=NAVY, bold=header or total)
        cell.alignment = Alignment(vertical="center")
        if not header and col >= 2:
            cell.number_format = "#,##0.00" if col <= 3 else "0.0%"
    sheet.row_dimensions[row].height = 19


def _add_chart(graphs, sheet, title, header, last, slot):
    bars, lines = BarChart(), LineChart()
    bars.type = "col"
    bars.grouping = "clustered"
    bars.overlap = 0
    bars.add_data(Reference(sheet, min_col=4, max_col=5, min_row=header, max_row=last), titles_from_data=True)
    lines.add_data(Reference(sheet, min_col=6, max_col=7, min_row=header, max_row=last), titles_from_data=True)
    categories = Reference(sheet, min_col=1, min_row=header + 1, max_row=last)
    for series in (*bars.series, *lines.series):
        series.cat = AxDataSource(strRef=StrRef(f=str(categories)))
    for series, colour in zip(bars.series, BAR_COLOURS, strict=True):
        series.graphicalProperties.solidFill = colour
        series.graphicalProperties.line.noFill = True
    for series, colour in zip(lines.series, TARGET_COLOURS, strict=True):
        series.graphicalProperties.line.solidFill = colour
        series.graphicalProperties.line.width = 31000
        if last == header + 1:
            series.marker.symbol = "circle"
            series.marker.size = 5
            series.marker.graphicalProperties.solidFill = colour
            series.marker.graphicalProperties.line.solidFill = colour
    bars.y_axis.numFmt = "0%"
    bars.y_axis.scaling.min = 0
    bars.y_axis.majorUnit = 0.1
    bars.y_axis.crosses = "autoZero"
    bars.x_axis.title = None
    bars.legend.position = "b"
    bars.title = title
    bars.width, bars.height = 17, 8.4
    lines.y_axis = bars.y_axis
    bars += lines
    graphs.add_chart(bars, f"{'A' if slot % 2 == 0 else 'I'}{5 + (slot // 2) * 17}")


def build_summary_xlsx(source_rows, location, start_date, end_date, basis):
    workbook = Workbook()
    graphs = workbook.active
    graphs.title = "Graphs"
    sheet = workbook.create_sheet("A&U Summary")
    subtitle = f"{location}  |  {start_date} to {end_date}  |  {basis}"
    for ws, last_col, title in ((graphs, 16, "DAILY A&U  |  PERFORMANCE TRACKER"),
                                (sheet, 7, "DAILY A&U  |  EXPORT SUMMARY")):
        ws.sheet_view.showGridLines = False
        ws.page_setup.orientation = "landscape"
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
        _band(ws, 1, last_col, title, NAVY, 19)
        _band(ws, 2, last_col, subtitle, "173954")
        _band(ws, 3, last_col, "Export targets only: Availability 85%  |  Utilisation 80%",
              "EEF4F8", colour=NAVY)
    for col, width in enumerate((32, 18, 20, 18, 18, 21, 21), 1):
        sheet.column_dimensions[get_column_letter(col)].width = width
    for col in range(1, 17):
        graphs.column_dimensions[get_column_letter(col)].width = 10
    sheet.freeze_panes = "B4"
    sections = list(_sections(source_rows, basis))
    if not sections:
        for ws in (graphs, sheet):
            _text(ws["A5"], "No equipment data for the selected filters.")
    chart_specs = []
    row = 5
    for title, details, total, spare in sections:
        _band(sheet, row, 7, title, "674982" if spare else "205469")
        header = row + 1
        _table_row(sheet, header, HEADERS, "DCE7F0", header=True)
        for offset, detail in enumerate(details, 1):
            _table_row(sheet, header + offset, (*detail, *TARGETS),
                       "FFFFFF" if offset % 2 else "F3F7FA")
        last = header + len(details)
        _table_row(sheet, last + 1, ("Total", *total, *TARGETS), "D4E9EC", total=True)
        chart_specs.append((title, header, last))
        row = last + 3
    chart_specs.sort(key=lambda spec: " • Summary" not in spec[0])
    for slot, (title, header, last) in enumerate(chart_specs):
        _add_chart(graphs, sheet, title, header, last, slot)
    sheet.print_area = f"A1:G{max(5, row - 2)}"
    graphs.print_area = f"A1:P{max(5, 4 + ((len(chart_specs) + 1) // 2) * 17)}"
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
