import unittest
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree as ET

import frappe
from openpyxl import load_workbook

from engineering.engineering.page.daily_availability_and_utilization_dashboard import (
    daily_availability_and_utilization_dashboard as dashboard,
    summary_export,
)


class DailyAUSummaryExportTests(unittest.TestCase):
    def atom(self, fleet, category, work, breakdown, spare=False):
        row = dashboard.industry_engine().calculate_shift(work, breakdown, 0, 12)
        row.update(indent=3, fleet_number=fleet, asset_name=fleet, asset_category=category,
                   is_spare_swing_unit=int(spare))
        return row

    def test_weighted_groups_targets_and_palette(self):
        atoms = [self.atom('IS1', 'Excavator', 8, 2), self.atom('IS1', 'Excavator', 8, 1),
                 self.atom('IS2', 'ADT', 1, 2, True), self.atom('IS3', 'Grader', 7, 0),
                 dict(indent=0, fleet_number='not an atom')]
        data = summary_export.build_summary_xlsx(atoms, 'Klipfontein', '2026-12-01', '2026-12-02',
                                                 dashboard.INDUSTRY_FORMULA)
        wb = load_workbook(BytesIO(data))
        self.assertEqual(wb.sheetnames, ['Graphs', 'A&U Summary'])
        rows = list(wb['A&U Summary'].values)
        self.assertTrue(any(r[0] == 'ADT • Swing / Spare' for r in rows))
        self.assertTrue(any(r[0] == 'Prime Movers • Summary' for r in rows))
        self.assertTrue(any(r[0] == 'Auxiliary • Summary' for r in rows))
        self.assertTrue(any(r[0] == 'Prime Movers • Summary • Swing / Spare' for r in rows))
        self.assertFalse(any(r[0] == 'not an atom' for r in rows))
        machine = next(r for r in rows if r[0] == 'IS1')
        self.assertEqual(machine[1:3], (16, 3))
        self.assertAlmostEqual(machine[3], 21/24)
        self.assertAlmostEqual(machine[4], 16/21)
        self.assertEqual(machine[5:7], (0.85, 0.8))
        with ZipFile(BytesIO(data)) as z:
            charts = [z.read(name) for name in z.namelist() if name.startswith('xl/charts/chart')]
            self.assertEqual(len(charts), 3)
            self.assertIn(b'KLIPFONTEIN - PRIME MOVERS', charts[0])
            self.assertIn(b'AVAILABILITY vs UTILISATION', charts[0])
            self.assertIn('1–2 December 2026'.encode(), charts[0])
            self.assertIn(b'<dLbls>', charts[0])
            self.assertIn(b'Working Hours', z.read('xl/worksheets/sheet2.xml'))
            ns = {"c": "http://schemas.openxmlformats.org/drawingml/2006/chart"}
            for chart in charts:
                root = ET.fromstring(chart)
                plot = root.find(".//c:plotArea", ns)
                self.assertEqual(len(plot.findall("c:valAx", ns)), 1)
                category, percent = plot.find("c:catAx", ns), plot.find("c:valAx", ns)
                self.assertEqual(category.find("c:axPos", ns).get("val"), "b")
                self.assertEqual(percent.find("c:axPos", ns).get("val"), "l")
                self.assertEqual(percent.find("c:delete", ns).get("val"), "0")
                self.assertEqual(percent.find("c:tickLblPos", ns).get("val"), "low")
                self.assertEqual(percent.find("c:numFmt", ns).get("formatCode"), "0%")
                self.assertEqual(percent.find("c:majorUnit", ns).get("val"), "0.1")
                self.assertIn(b'<strRef>', chart)
                for color in (b'FBB88E', b'7F7F7F', b'B2B2B2', b'FFFF00'):
                    self.assertIn(color, chart)

    def test_endpoint_respects_filters_and_keeps_targets_out_of_reader(self):
        with patch.object(frappe, 'local', type('Local', (), {'response': frappe._dict()})()), \
                patch.object(frappe, 'has_permission', return_value=True), \
                patch.object(dashboard.industry_engine(), 'permitted_sites') as sites, \
                patch.object(dashboard, 'fetch_grouped_data', return_value=[]) as fetch, \
                patch.object(dashboard, 'nowdate', return_value='2026-12-22'):
            dashboard.download_summary_excel(
                '2026-12-01', '2026-12-30', 'Klipfontein', 'Production Machines',
                'All Assets', 'Industry Formula'
            )
            sites.assert_called_once_with(['Klipfontein'])
            self.assertEqual(tuple(map(str, fetch.call_args.args)),
                             ('Klipfontein', '2026-12-01', '2026-12-22',
                              'Production Machines', 'Industry Formula', 'All Assets'))
            self.assertEqual(frappe.local.response.type, 'download')
            self.assertTrue(frappe.local.response.filecontent.startswith(b'PK'))
