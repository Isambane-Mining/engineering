"""Daily A&U dashboard adapter regressions (no database writes)."""
import importlib
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import frappe

from engineering.engineering.page.daily_availability_and_utilization_dashboard import (
    daily_availability_and_utilization_dashboard as dashboard,
)

engine = importlib.import_module(
    'engineering.engineering.report.availability_and_utilisation_engine_(24).'
    'availability_and_utilisation_engine_(24)'
)


class DailyAU24Tests(unittest.TestCase):
    def setUp(self):
        self.local = SimpleNamespace(daily_dashboard_au_target_filter='Industry Formula')
        patcher = patch.object(dashboard.frappe, 'local', self.local)
        patcher.start()
        self.addCleanup(patcher.stop)

    def atoms(self):
        specs = [
            ('ADT001', '2026-07-01', 'Day', 9, 2, 1, 12, 0),
            ('ADT001', '2026-07-02', 'Night', 15, 8, 0, 12, 0),
            ('ADT002', '2026-07-01', 'Day', 3, 1, 0, 8, 1),
        ]
        rows = []
        for fleet, day, shift, work, bd, pm, duration, spare in specs:
            row = engine.calculate_shift(work, bd, pm, duration)
            row.update(asset_category='ADT', asset_name=fleet, asset_type='ADT',
                       fleet_number=fleet, site='Koppie', location='Koppie',
                       shift_date=day, shift=shift, indent=3, is_atomic=True,
                       is_spare_swing_unit=spare, asset_id='ASSET-' + fleet)
            row.update(dashboard.industry_dashboard_values(row))
            rows.append(row)
        return rows

    def test_weighted_scope_and_machine_mapping(self):
        rows = self.atoms()
        p, s = dashboard.build_scope_averages_from_source_rows(rows)
        expected = engine.total_row(rows[:2])
        self.assertAlmostEqual(p['ADT']['avail'], 100 * expected['availability_percent'])
        self.assertAlmostEqual(p['ADT']['util'], 100 * expected['use_of_availability_percent'])
        self.assertNotAlmostEqual(p['ADT']['util'], 100 * expected['utilisation_percent'])
        self.assertAlmostEqual(s['ADT']['util'], 100 * rows[2]['use_of_availability_percent'])
        machines = dashboard.build_machine_series_from_source_rows(rows, {'ADT001': 2})['ADT']
        self.assertAlmostEqual(machines[0]['util'], p['ADT']['util'])
        self.assertAlmostEqual(machines[0]['short_haul_percentage'], 200 / expected['use_of_availability_available'])
        self.assertEqual(machines[0]['asset_id'], 'ASSET-ADT001')
        self.assertEqual(dashboard.get_engine_spare_swing_asset_map(rows).keys(), {'ADT002'})
        self.assertIsNone(p['Grader']['avail'])

    def test_report_rows_and_scope_mapping(self):
        atoms = self.atoms()
        report_rows = engine.build_report_tree(atoms)
        assets = [SimpleNamespace(name='ASSET-ADT001', asset_name='ADT001'),
                  SimpleNamespace(name='ASSET-ADT002', asset_name='ADT002')]
        with patch.object(engine, 'check_access') as access, \
             patch.object(engine, 'read_sources', return_value=(assets, {}, {}, [], {("Koppie", "Day", "weekday"): 8})), \
             patch.object(engine, 'build_rows', return_value=(report_rows, [])), \
             patch.object(dashboard.au_engine, 'get_spare_swing_assets', return_value={'ASSET-ADT002'}):
            build = engine.build_rows
            rows = dashboard.fetch_grouped_data('Koppie', '2026-07-01', '2026-07-02',
                                                'Production + Swing/Spare Machines', 'Industry Formula')
        access.assert_called_once()
        self.assertEqual(build.call_args.args[-1], {("Koppie", "Day", "weekday"): 8})
        self.assertFalse(any(row.get('is_total_row') for row in rows))
        root = next(row for row in report_rows if row.get('indent') == 0 and not row.get('is_total_row'))
        avgs = dashboard.build_summary_averages_from_source_rows(rows)
        self.assertAlmostEqual(avgs['ADT']['avail'], 100 * root['availability_percent'])
        self.assertAlmostEqual(avgs['ADT']['util'], 100 * root['use_of_availability_percent'])
        self.assertEqual(set(dashboard.get_engine_spare_swing_asset_map(rows)), {'ADT002'})

    def test_permissions_fail_closed(self):
        with patch.object(engine, 'check_access', side_effect=frappe.PermissionError), \
             patch.object(engine, 'read_sources') as read:
            with self.assertRaises(frappe.PermissionError):
                dashboard.fetch_industry_rows('Koppie', '2026-07-01', '2026-07-02',
                                              'Production Machines', 'Isambane & Excavo Assets')
        read.assert_not_called()

    def test_targets_no_data_and_filter_links(self):
        self.assertIn('green', dashboard.bubble_colour('avail', 85))
        self.assertIn('blue', dashboard.bubble_colour('avail', 75))
        self.assertIn('red', dashboard.bubble_colour('avail', 74.99))
        self.assertIn('green', dashboard.bubble_colour('util', 75))
        self.assertIn('blue', dashboard.bubble_colour('util', 65))
        self.assertIn('red', dashboard.bubble_colour('util', 64.99))
        self.assertEqual(dashboard.fmt_percent(None), '—')
        self.assertEqual(dashboard.fmt_percent(-5), '-5.00%')
        zero = engine.calculate_shift(0, 12, 0, 12)
        self.assertIsNone(dashboard.industry_dashboard_values(zero)['utilisation_percentage'])
        url = dashboard.industry_report_url('Koppie', '2026-07-01', '2026-07-31',
                                            'Swing/Spare Machines', 'Suppliers Assets', ['ASSET-001'])
        filters = parse_qs(urlsplit(url).query)
        self.assertEqual(filters['formula'], ['Industry Formula'])
        self.assertEqual(filters['machine_scope'], ['Spare Machines'])
        self.assertEqual(filters['asset_ownership'], ['Supplier Assets'])
        self.assertEqual(json.loads(filters['sites'][0]), ['Koppie'])
        self.assertEqual(json.loads(filters['assets'][0]), ['ASSET-001'])

    def test_legacy_summary_delegation_and_targets(self):
        for basis in ('85% A & U', '100% A & U'):
            with self.subTest(basis=basis):
                self.local.daily_dashboard_au_target_filter = basis
                summary = {'availability_percentage': 80, 'utilisation_percentage': 60}
                with patch.object(dashboard.au_engine, 'build_summary_row', return_value=summary) as build, \
                     patch.object(dashboard.au_engine, 'apply_au_percentage_basis') as apply, \
                     patch.object(dashboard, 'industry_engine') as industry:
                    self.assertIs(dashboard.dashboard_summary([], basis, indent=0), summary)
                    build.assert_called_once_with([], indent=0)
                    apply.assert_called_once_with([summary], basis)
                    industry.assert_not_called()
                target = 85 if basis.startswith('85') else 100
                self.assertIn('green', dashboard.bubble_colour('util', target))
                self.assertIn('blue', dashboard.bubble_colour('util', target - 10))
                self.assertEqual(dashboard.fmt_percent(None), '0.0%')


if __name__ == '__main__':
    unittest.main()
