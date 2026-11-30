"""Bell Hours five-column display contract, with no site writes."""
import copy
from io import BytesIO
import unittest

from openpyxl import load_workbook
from engineering.controllers import machine_iot_api_engine as engine
from engineering.controllers import test_machine_iot_global_matrix as matrix


class BellShiftCellTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_list=matrix.GlobalReportMatrixTests.get_list
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    def selected(self, **filters):
        return self.report(date_from='2026-11-25',date_to='2026-11-25',**filters)

    def test_five_columns_and_numeric_values(self):
        result=self.selected()
        self.assertEqual([f['label'] for f in result['fields']],['Date','Fleet Number','End of Day Shift Machine Hours','End of Night Shift Machine Hours','Total Machine Hours'])
        self.assertEqual([(r['day_hours'],r['night_hours'],r['total_hours']) for r in result['rows']],[(10,8,18)])

    def test_failed_shift_is_distinct_and_preserves_valid_other_shift(self):
        for index,failed,other in ((1,'day_hours','night_hours'),(2,'night_hours','day_hours')):
            with self.subTest(failed=failed):
                original=copy.deepcopy(self.sources['Bell Operating Hours Reading'])
                self.sources['Bell Operating Hours Reading'][index]['import_status']='Failed'
                result=self.selected()
                self.assertEqual(len(result['rows']),1)
                self.assertEqual(result['rows'][0][failed],'Failed')
                self.assertIsNone(result['rows'][0]['total_hours'])
                self.assertEqual(result['summary']['failed_imports'],1)
                if index==2:self.assertEqual(result['rows'][0][other],10)
                else:self.assertEqual(result['rows'][0][other],'Missing') # failed Day cannot be a Night baseline
                self.sources['Bell Operating Hours Reading']=original

    def test_missing_readings_and_invalid_values_are_missing_not_zero(self):
        original=copy.deepcopy(self.sources['Bell Operating Hours Reading'])
        for changes in ('missing_day','missing_night','missing_baseline','stale','negative'):
            with self.subTest(changes=changes):
                self.sources['Bell Operating Hours Reading']=copy.deepcopy(original)
                rows=self.sources['Bell Operating Hours Reading']
                if changes=='missing_day':rows.pop(1);field='day_hours'
                elif changes=='missing_night':rows.pop(2);field='night_hours'
                elif changes=='missing_baseline':rows.pop(0);field='day_hours'
                elif changes=='stale':rows[2]['source_measurement_timestamp']='2026-11-25 06:00:00';field='night_hours'
                else:rows[2]['operating_hours']=105;field='night_hours'
                result=self.selected()
                self.assertEqual(result['rows'][0][field],'Missing')
                self.assertIsNone(result['rows'][0]['total_hours'])
                self.assertIsNone(result['summary']['total_hours'])

    def test_shift_filter_never_produces_partial_total(self):
        for shift,field,other,expected in (('Day','day_hours','night_hours',10),('Night','night_hours','day_hours',8)):
            with self.subTest(shift=shift):
                row=self.selected(shift=shift,site='Mine',fleet_number='is1',import_status='Success')['rows'][0]
                self.assertEqual(row[field],expected)
                self.assertEqual(row[other],'Missing')
                self.assertIsNone(row['total_hours'])
        self.assertEqual(self.selected(site='Other')['rows'],[])

    def test_failed_filter_only_attributes_failed_shift(self):
        self.sources['Bell Operating Hours Reading'][2]['import_failed']=1
        result=self.selected(import_status='Failed',shift='Night')
        self.assertEqual(len(result['rows']),1)
        self.assertEqual((result['rows'][0]['day_hours'],result['rows'][0]['night_hours']),('Missing','Failed'))
        self.assertIsNone(result['rows'][0]['total_hours'])

    def test_zero_is_valid_numeric_work(self):
        self.sources['Bell Operating Hours Reading'][2]['operating_hours']=110
        row=self.selected()['rows'][0]
        self.assertEqual((row['day_hours'],row['night_hours'],row['total_hours']),(10,0,10))
        self.assertIsInstance(row['night_hours'],(int,float))

    def test_excel_matches_cells_and_colors(self):
        self.sources['Bell Operating Hours Reading'][2]['import_status']='Failed'
        filters=dict(date_from='2026-11-25',date_to='2026-11-25')
        result=engine.get_dataset('BELL','hours',filters=filters)
        book=load_workbook(BytesIO(engine.build_export('BELL','hours',filters=filters)),data_only=True)
        sheet=book['Records']
        self.assertEqual(sheet.max_column,5)
        self.assertEqual(list(sheet.values)[1:], [tuple(r.get(f['fieldname']) for f in result['fields']) for r in result['rows']])
        self.assertEqual(sheet['D2'].value,'Failed')
        self.assertEqual(sheet['D2'].font.color.rgb,'FF9A3412')
        self.assertEqual(sheet['C2'].value,10)
        self.assertIsNone(sheet['E2'].value)
        self.sources['Bell Operating Hours Reading'][2]['import_status']='Success'
        self.sources['Bell Operating Hours Reading'][2]['operating_hours']=105
        missing=load_workbook(BytesIO(engine.build_export('BELL','hours',filters=filters)),data_only=True)['Records']['D2']
        self.assertEqual(missing.value,'Missing')
        self.assertEqual(missing.font.color.rgb,'FFB91C1C')

    def test_detail_keeps_diagnostics_without_adding_table_column(self):
        row=self.selected()['rows'][0]
        details=engine.get_record('BELL','hours',row['name'])['record']
        self.assertIn('data_quality',details)
        self.assertIn('retrieved_at',details)
        self.assertNotIn('data_quality',[f['fieldname'] for f in self.selected()['fields']])

    def test_successful_endpoint_is_preserved_and_failed_filter_shows_failed_attempt(self):
        source=self.sources['Bell Operating Hours Reading'][2]
        self.sources['Bell Operating Hours Reading'].append(dict(source,name='failed-retry',retrieved_at='2026-11-26 06:09:00',import_status='Failed'))
        for selected in ({},{'import_status':'Failed'}):
            with self.subTest(selected=selected):
                row=self.selected(**selected)['rows'][0]
                self.assertEqual(row['night_hours'],'Failed' if selected else 8)
                if selected:self.assertIsNone(row['total_hours'])
                else:self.assertEqual(row['total_hours'],18)
