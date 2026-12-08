"""MPI stored-result presentation, permissions and export contracts."""
import unittest
from io import BytesIO
from openpyxl import load_workbook
from engineering.controllers import machine_iot_api_engine as engine
from engineering.controllers import test_machine_iot_global_matrix as matrix


class MPIPageTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    get_list=matrix.GlobalReportMatrixTests.get_list

    def test_fleet_and_unmapped_never_expose_device_identifiers(self):
        base=self.sources['MPI Results'][0]
        base.update(imei='private-device',driver_name='private-driver',configuration='private-config')
        self.sources['MPI Results'].append(dict(base,name='unmapped',asset=None))
        result=self.report('MPI','fleet')
        self.assertEqual([f['fieldname'] for f in result['fields']],['fleet_number','model','mapping_status','site'])
        self.assertEqual([r['fleet_number'] for r in result['rows']],['IS1','Unmapped'])
        self.assertEqual(result['rows'][1]['mapping_status'],'Unmapped')
        self.assertEqual(self.report('MPI','fleet',fleet_number='private-device')['rows'],[])
        detail=engine.get_record('MPI','fleet','mpi')['record']
        for field in ('imei','driver_name','driver_phone','configuration','mapping','vin','agentid','uniqid'):
            self.assertNotIn(field,detail)

    def test_nulls_durations_and_distinct_sast_times(self):
        self.sources['MPI Results'][0].update(speed=0,current_mileage=0,moving=0,parking_duration=90061,
            null_fields='["speed", "current_mileage"]',modified='2026-11-26 07:59:00',position_timestamp='2026-11-24 23:59:00')
        row=self.report('MPI','activity')['rows'][0]
        self.assertIsNone(row['current_mileage'])
        self.assertEqual(row['movement_duration'],'00:00:00')
        self.assertEqual(row['parking_time'],'1d 01:01:01')
        self.assertEqual(row['position_timestamp'],'2026-11-24 23:59:00 SAST')
        self.assertEqual(row['modified'],'2026-11-26 07:59:00 SAST')
        self.assertEqual(row['position_status'],'Stale position')
        self.assertEqual(row['operational_date'],'2026-11-24')
        detail=engine.get_record('MPI','activity','mpi')['record']
        self.assertIsNone(detail['speed'])
        self.assertEqual(detail['movement_duration'],'00:00:00')
        self.assertEqual(detail['modified'],row['modified'])

    def test_only_supported_filters_apply_and_export_matches(self):
        selected=dict(date_from='2026-11-25',date_to='2026-11-25',site='Mine',fleet_number='IS1',shift='Night',import_status='Failed')
        for dataset in ('fleet','location','activity'):
            result=self.report('MPI',dataset,**selected)
            self.assertEqual(len(result['rows']),1)
            self.assertFalse({'shift','import_status'} & {f['fieldname'] for f in result['fields']})
            book=load_workbook(BytesIO(engine.build_export('MPI',dataset,selected)),data_only=True)
            expected=[tuple(f['label'] for f in result['fields'])]+[tuple(r.get(f['fieldname']) for f in result['fields']) for r in result['rows']]
            self.assertEqual(list(book['Records'].values),expected)
            self.assertNotIn('Hourly Snapshots',book.sheetnames)
            self.assertEqual(self.report('MPI',dataset,site='Other')['rows'],[])
            self.assertEqual(self.report('MPI',dataset,date_from='2026-11-26')['rows'],[])

    def test_missing_future_and_midnight_position_times(self):
        source=self.sources['MPI Results'][0]
        for value,expected in ((None,'Missing position time'),('2026-11-27 00:00:00','Future position time'),('2026-11-26 00:00:00','Current position')):
            source['position_timestamp']=value
            row=self.report('MPI','location')['rows'][0]
            self.assertEqual(row['position_status'],expected)
            if value:self.assertEqual(row['operational_date'],value[:10])
            self.assertNotIn('Unknown shift',row['data_quality'])
            self.assertNotIn('Import status',row['data_quality'])
