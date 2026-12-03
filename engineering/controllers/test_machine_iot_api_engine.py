"""Read-only API contract and OEM routing regressions (no database connection)."""
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import frappe
from engineering.controllers import machine_iot_api_engine as engine
from engineering.controllers.test_machine_iot_bell import reading, schedules


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.hours = [reading(retrieved_at='2026-11-25 18:05:00')]
        self.fuel = [dict(name='fuel', asset='IS1', model='B40E', fuel_consumed=12,
                          fuel_units='litre', measurement_timestamp='2026-11-25 18:00:00',
                          retrieved_at='2026-11-25 18:05:00', import_status='Success', import_failed=0)]
        self.queries = []
        root = Path(engine.__file__).resolve().parents[1] / 'engineering' / 'doctype'

        def meta(dt):
            path = root / frappe.scrub(dt) / (frappe.scrub(dt) + '.json')
            if dt == 'Asset':
                path = Path('/home/juan/juan-bench/apps/erpnext/erpnext/assets/doctype/asset/asset.json')
            fields = [frappe._dict(f, permlevel=f.get('permlevel', 0)) for f in json.loads(path.read_text())['fields']]
            return SimpleNamespace(fields=fields, get_field=lambda name: next((f for f in fields if f.fieldname == name), None))

        def get_list(dt, **kwargs):
            self.queries.append((dt, kwargs))
            if dt == 'Bell Operating Hours Reading':
                return [{key:r.get(key) for key in kwargs['fields']} for r in self.hours if not kwargs.get('filters',{}).get('name') or r['name']==kwargs['filters']['name']]
            if dt == 'Bell Equipment Fuel Consumption':
                return [{key:r.get(key) for key in kwargs['fields']} for r in self.fuel if not kwargs.get('filters',{}).get('name') or r['name']==kwargs['filters']['name']]
            return [dict(name='generic', asset='IS1', model='B40E')]

        self.stack = []
        for p in (patch.object(frappe, 'get_meta', side_effect=meta),
                  patch.object(frappe, 'has_permission', return_value=True),
                  patch.object(frappe, 'get_list', side_effect=get_list),
                  patch.object(frappe, 'get_all', return_value=[frappe._dict(r) for r in schedules()]),
                  patch('frappe.utils.get_system_timezone', return_value='Africa/Johannesburg')):
            p.start(); self.addCleanup(p.stop)

    def test_hours_uses_history_and_does_not_invent_model_or_baseline(self):
        result = engine.get_dataset('BELL', 'hours')
        self.assertEqual(result['doctype'], 'Bell Operating Hours Reading')
        self.assertEqual(result['rows'][0]['day_hours'],'Missing')
        self.assertEqual(result['rows'][0]['model'], 'B40E')
        self.assertNotIn('data_quality', [f['fieldname'] for f in result['fields']])

    def test_fuel_uses_rolling_source(self):
        result = engine.get_dataset('BELL', 'fuel')
        self.assertEqual(result['doctype'], 'Bell Equipment Fuel Consumption')
        self.assertEqual(result['rows'][0]['fuel_consumed'], 12)
        self.assertFalse(result['has_more'])

    def test_pagination_after_machine_projection(self):
        self.fuel += [{**self.fuel[0], 'asset': 'IS2', 'name': 'fuel2'}]
        result = engine.get_dataset('BELL', 'fuel', page_length=1)
        self.assertTrue(result['has_more'])
        self.assertEqual(result['rows'][0]['fleet_number'], 'IS1')
        result = engine.get_dataset('BELL', 'fuel', start=1, page_length=1)
        self.assertEqual(result['rows'][0]['fleet_number'], 'IS2')

    def test_record_details_keep_source_and_calculation(self):
        result = engine.get_record('BELL', 'hours', self.hours[0]['name'])
        self.assertEqual(result['doctype'], 'Bell Operating Hours Reading')
        self.assertEqual(result['record']['day_hours'],'Missing')
        self.assertNotIn('reading_key', result['record'])
        self.assertIn('SAST', result['record']['retrieved_at'])

    def test_other_oem_and_bell_datasets_keep_existing_routes(self):
        for oem, dataset, dt in [('BELL', 'fleet', 'Bell Results'), ('BELL', 'fuel_events', 'Bell Equipment Fuel Consumption'),
                                 ('KOBELCO', 'hours', 'Kobelco Results'), ('MPI', 'location', 'MPI Results')]:
            with self.subTest(oem=oem, dataset=dataset):
                result = engine.get_dataset(oem, dataset)
                self.assertEqual(result['doctype'], dt)
                self.assertEqual(result['rows'][0]['fleet_number'], 'IS1')

    def test_scheduled_bell_snapshot_keeps_night_start_date_in_report(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from engineering.controllers.machine_iot_reporting import Report
        from engineering.controllers.machine_iot_report import normalize_filters
        report=Report('BELL',engine.DATASETS['BELL'],engine._permitted_fields,normalize_filters({}),
                      now=datetime(2026,12,1,8,tzinfo=ZoneInfo('Africa/Johannesburg')))
        source=dict(name='IS1 - 30-11-2026 - Night',asset='IS1',site='Mine',
            shift='Night',shift_date='2026-11-30',scheduled_pull_time='06:05:00',
            shift_start='2026-11-30 18:00:00',shift_end='2026-12-01 06:00:00',
            fleet_snapshot_timestamp='2026-12-01 04:05:00',fetched_at='2026-12-01 06:05:00')
        row=report._normalize(source,'source',engine.DATASETS['BELL']['source'])
        self.assertEqual(row['operational_date'],'2026-11-30')
        self.assertEqual(row['shift'],'Night')
        self.assertEqual(row['shift_end'].hour,6)

    def test_no_source_permission_raises(self):
        def denied(message, *args):
            raise PermissionError(message)
        with patch.object(frappe, 'has_permission', return_value=False), patch.object(frappe, 'throw', side_effect=denied):
            with self.assertRaises(PermissionError):
                engine.get_dataset('BELL', 'hours')


if __name__ == '__main__':
    unittest.main()

class GlobalFilterTests(unittest.TestCase):
    def setUp(self):
        EngineTests.setUp(self)
        self.hours=[reading('2026-11-24','Night',100,shift_end='2026-11-25 06:00:00',source_measurement_timestamp='2026-11-25 06:00:00',retrieved_at='2026-11-25 06:05:00'),
                    reading(retrieved_at='2026-11-25 18:05:00'),reading(shift='Night',hours=118,retrieved_at='2026-11-26 06:05:00')]
        self.fuel=[{**self.fuel[0],'site':'Mine','shift_date':'2026-11-25','shift':'Day','scheduled_pull_time':'18:05:00'}]

    def test_hours_outside_range_baseline_and_shift_filter(self):
        result=engine.get_dataset('BELL','hours',filters=dict(date_from='2026-11-25',date_to='2026-11-25',site='Mine',shift='Day',import_status='Success',fleet_number='IS1'))
        self.assertEqual(len(result['rows']),1)
        self.assertEqual(result['summary']['day_hours'],10)
        self.assertIsNone(result['summary']['night_hours'])
        self.assertEqual(result['rows'][0]['day_hours'],10)
        self.assertEqual(result['summary']['diesel_usage'],{'litre':12})

    def test_cards_across_oem_datasets_when_fleet_table_selected(self):
        result=engine.get_dataset('BELL','fleet',filters=dict(date_from='2026-11-25',date_to='2026-11-25'))
        self.assertEqual(result['summary']['total_hours'],18)
        self.assertEqual(result['comparison'][0]['difference'],2)

    def test_no_matching_filters_clear_every_component(self):
        result=engine.get_dataset('BELL','hours',filters=dict(site='No such site'))
        self.assertEqual(result['rows'],[])
        self.assertEqual(result['summary']['machines_reporting'],0)
        self.assertIsNone(result['summary']['total_hours'])
        self.assertIsNone(result['summary']['diesel_usage'])
        self.assertEqual(result['comparison'],[])

    def test_workbook_matches_filtered_report(self):
        from io import BytesIO
        from openpyxl import load_workbook
        f=dict(date_from='2026-11-25',date_to='2026-11-25',shift='Day',fleet_number='IS1')
        result=engine.get_dataset('BELL','hours',filters=f)
        workbook=load_workbook(BytesIO(engine.build_export('BELL','hours',filters=f)),data_only=True)
        self.assertEqual(workbook['Records'].max_row,len(result['rows'])+1)
        summary=dict(workbook['Summary'].values)
        self.assertEqual(summary['day_hours'],10)
        self.assertIn('Filters',workbook.sheetnames)

    def test_empty_oem_tabs_have_explicit_empty_report(self):
        for oem in ('CTRACK','CAT','VOLVO'):
            result=engine.get_dataset(oem,'fleet',filters=dict(shift='Night'))
            self.assertEqual(result['rows'],[])
            self.assertEqual(result['summary']['machines_reporting'],0)
