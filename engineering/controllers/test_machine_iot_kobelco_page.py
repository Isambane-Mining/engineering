"""Read-only Kobelco page contracts; no site, importer or scheduler is invoked."""
import unittest
from io import BytesIO
from unittest.mock import patch

from openpyxl import load_workbook
import frappe
from engineering.controllers import machine_iot_api_engine as engine
from engineering.controllers import test_machine_iot_global_matrix as matrix


class KobelcoPageTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_list=matrix.GlobalReportMatrixTests.get_list
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    def snapshots(self):
        base=self.sources['Kobelco Results'][0]
        self.sources['Kobelco Results']=[
            dict(base,name='older',snapshot_timestamp='2026-11-25 21:00:00',fetched_at='2026-11-25 21:05:00'),
            dict(base,name='midnight',snapshot_timestamp='2026-11-25 22:00:00',fetched_at='2026-11-25 22:05:00'),
            dict(base,name='latest',snapshot_timestamp='2026-11-25 23:00:00',fetched_at='2026-11-25 23:05:00'),
        ]

    def test_sections_use_schema_fields_and_keep_raw_json_in_details_only(self):
        expected={'fleet','hours','location','loads','idle','levels','fuel'}
        self.assertTrue(expected <= engine.DATASETS['KOBELCO'].keys())
        for dataset in expected:
            result=self.report('KOBELCO',dataset)
            self.assertNotIn('raw_json',result['rows'][0])
            self.assertEqual(engine.DATASETS['KOBELCO'][dataset]['raw'],['raw_json','raw_response'])
        self.assertNotIn('fuel_tank_capacity',engine.DATASETS['KOBELCO']['levels']['fields'])
        self.assertNotIn('fuel_remaining',engine.DATASETS['KOBELCO']['fuel']['fields'])

    def test_snapshot_calendar_date_preserves_hourly_rows_and_newest_first(self):
        self.snapshots()
        for dataset in ('hours','location','loads','idle','levels','fuel'):
            with self.subTest(dataset=dataset):
                rows=self.report('KOBELCO',dataset,date_from='2026-11-26',date_to='2026-11-26')['rows']
                self.assertEqual([r['name'] for r in rows],['latest','midnight'])
                self.assertEqual(rows[1]['snapshot_timestamp'],'2026-11-26 00:00:00 SAST')
                self.assertEqual(rows[1]['fetched_at'],'2026-11-26 00:05:00 SAST')
                self.assertNotIn('day_hours',rows[0])
                self.assertEqual(rows[0]['operational_date'],'2026-11-26')

    def test_fleet_one_row_per_asset_and_unmapped_separate(self):
        self.snapshots()
        base=self.sources['Kobelco Results'][0]
        self.sources['Kobelco Results'].extend([
            dict(base,name='unmapped-old',asset=None,mapping='mapping-2',mapping_status='Unmapped'),
            dict(base,name='unmapped-new',asset=None,mapping='mapping-2',mapping_status='Unmapped',snapshot_timestamp='2026-11-26 00:00:00')])
        rows=self.report('KOBELCO','fleet')['rows']
        self.assertEqual(len(rows),2)
        mapped=next(r for r in rows if r['fleet_number']=='IS1')
        self.assertEqual(mapped['name'],'latest')
        self.assertEqual(mapped['mapping_status'],'Mapped')
        self.assertEqual(mapped['site'],'Mine')
        self.assertEqual(next(r for r in rows if r['fleet_number']=='Unmapped')['name'],'unmapped-new')
        self.assertEqual(self.report('KOBELCO','fleet',fleet_number='SK350')['rows'],[])
        self.assertEqual(len(self.report('KOBELCO','fleet',site='Mine')['rows']),1)

    def test_zero_missing_status_and_timestamp_warning(self):
        row=self.sources['Kobelco Results'][0]
        row.update(telemetry_version=2,pto_hours=0,pto_hours_available=1,
                   operating_hours=0,operating_hours_available=0,source_time_warning='Invalid OEM time retained',
                   engine_status='Stopped',engine_status_timestamp='2026-11-25 10:01:00')
        result=self.report('KOBELCO','hours')['rows'][0]
        self.assertEqual(result['pto_hours'],0)
        self.assertIsNone(result['operating_hours'])
        self.assertIn('Invalid OEM time retained',result['data_quality'])
        self.assertEqual(self.report('KOBELCO','location')['rows'][0]['engine_status'],'Stopped')

    def test_details_permissions_and_tank_capacity(self):
        self.sources['Kobelco Results'][0].update(raw_json='{"zero":0}',raw_response='{"Fleet":[]}',fuel_tank_capacity=300)
        details=engine.get_record('KOBELCO','levels','kobelco')
        self.assertEqual(details['raw']['raw_json'],'{"zero":0}')
        self.assertEqual(details['record']['fuel_tank_capacity'],300)
        allowed=engine._permitted_fields
        with patch.object(engine,'_permitted_fields',side_effect=lambda dt:allowed(dt)-{'raw_json','raw_response'}):
            self.assertEqual(engine.get_record('KOBELCO','hours','kobelco')['raw'],{})
        with patch.object(frappe,'has_permission',return_value=False), patch.object(frappe,'throw',side_effect=frappe.PermissionError):
            with self.assertRaises(frappe.PermissionError):engine.get_record('KOBELCO','hours','kobelco')

    def test_fresh_snapshot_does_not_hide_a_stale_metric_or_missing_metric_time(self):
        row=self.sources['Kobelco Results'][0]
        row.update(operating_hours_timestamp='2026-11-23 10:00:00',pto_hours=0,pto_hours_timestamp=None)
        result=self.report('KOBELCO','hours')['rows'][0]
        self.assertIn('Stale operating hours measurement',result['data_quality'])
        self.assertIn('Missing pto hours timestamp',result['data_quality'])
        self.assertEqual(len(self.report('KOBELCO','hours',import_status='Stale')['rows']),1)

    def test_filtered_exports_match_snapshot_rows(self):
        self.snapshots()
        selected=dict(date_from='2026-11-26',date_to='2026-11-26',site='Mine',fleet_number='IS1')
        for dataset in ('fleet','hours','location','loads','idle','levels','fuel'):
            result=self.report('KOBELCO',dataset,**selected)
            book=load_workbook(BytesIO(engine.build_export('KOBELCO',dataset,selected)),data_only=True)
            expected=[tuple(f['label'] for f in result['fields'])]+[tuple(r.get(f['fieldname']) for f in result['fields']) for r in result['rows']]
            if dataset in ('fleet','location'):
                self.assertEqual(list(book['Records'].values),expected)
            else:
                self.assertEqual(list(book['Hourly Snapshots'].values),expected)
                self.assertEqual(book['Records'].max_row,2)
                self.assertEqual(book['Records'].cell(2,1).value,'IS1')
                # The latest snapshot supplies every metric; never combine rows.
                self.assertEqual(book['Records'].cell(2, next(i+1 for i,f in enumerate(result['fields']) if f['fieldname']=='snapshot_timestamp')).value,
                                 '2026-11-26 01:00:00 SAST')
