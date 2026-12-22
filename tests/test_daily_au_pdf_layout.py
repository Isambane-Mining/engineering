import unittest
from types import SimpleNamespace
from datetime import datetime
from unittest.mock import patch

import frappe
from engineering.engineering.page.daily_availability_and_utilization_dashboard import (
    daily_availability_and_utilization_dashboard as dashboard,
)


class DailyAUPDFTests(unittest.TestCase):
    def test_pdf_uses_print_header_and_hides_only_duplicate_badges(self):
        source = '<div class="isd-pdf-hide-average">DUPLICATE 99.9%</div><div>Fleet IS579: 83.3%</div>'
        for tab, title in (("au", "A&amp;U Performance"), ("hours", "Hours Based Performance")):
            with self.subTest(tab=tab), patch.object(frappe, 'local', SimpleNamespace(response=frappe._dict())), \
                    patch.object(dashboard, 'get_dashboard_html', return_value=source) as fetch, \
                    patch.object(dashboard, 'get_engineering_css_for_pdf', return_value=''), \
                    patch.object(dashboard, 'nowdate', return_value='2026-12-22'), \
                    patch('frappe.utils.now_datetime', return_value=datetime(2026, 12, 22)), \
                    patch('frappe.utils.pdf.get_pdf', return_value=b'%PDF-test') as renderer:
                dashboard.download_dashboard_pdf(start_date='2026-12-01', end_date='2026-12-31',
                    location='Klipfontein', dashboard_tab=tab, au_target_filter='Industry Formula')
                html = renderer.call_args.args[0]
                self.assertTrue('Daily A&amp;U Engine Dashboard' in html, 'Missing print header')
                self.assertIn(f'<h1>{title}</h1>', html)
                self.assertIn('1 Dec 2026 to 22 Dec 2026', html)
                self.assertRegex(html, r'\.isd-pdf-hide-average\s*\{\s*display:\s*none\s*!important')
                self.assertIn('Fleet IS579: 83.3%', html)
                self.assertEqual(fetch.call_args.kwargs['au_target_filter'], 'Industry Formula')
                self.assertEqual(frappe.local.response.filecontent, b'%PDF-test')
