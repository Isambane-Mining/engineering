"""Fuel validation and projections, without database or network access."""
import unittest
from engineering.controllers import bell_fuel_history as history
from engineering.controllers import test_machine_iot_global_matrix as fixtures

class FuelValuesTests(unittest.TestCase):
    def test_zero_litres_and_invalid_values(self):
        self.assertEqual(history.litres(0,'litre'),0)
        self.assertEqual(history.litres('0.0','L'),0)
        for value,units in [(None,'L'),('', 'L'),(-1,'L'),(float('nan'),'L'),(float('inf'),'L'),(True,'L'),(False,'L'),(1,'gallon'),(0,None)]:
            with self.subTest(value=value,units=units):
                with self.assertRaises(ValueError):history.litres(value,units)

class FuelProjectionTests(unittest.TestCase):
    setUp=fixtures.GlobalReportMatrixTests.setUp
    meta=fixtures.GlobalReportMatrixTests.meta
    row=fixtures.GlobalReportMatrixTests.row
    get_list=fixtures.GlobalReportMatrixTests.get_list
    get_all=fixtures.GlobalReportMatrixTests.get_all
    report=fixtures.GlobalReportMatrixTests.report

    def test_midnight_unknown_period_stays_unclassified(self):
        source=self.sources['Bell Equipment Fuel Consumption'][0]
        source.update(period_unverified=1,measurement_timestamp='2026-11-26 00:00:00',
            retrieved_at='2026-11-26 00:05:00',shift='Manual')
        for dataset in ('fuel','fuel_events'):
            result=self.report('BELL',dataset)
            self.assertEqual(len(result['rows']),1)
            row=result['rows'][0]
            self.assertIsNone(row['shift'])
            self.assertEqual(row['operational_date'],'2026-11-26')
            self.assertEqual(row['measurement_timestamp'],'2026-11-26 00:00:00 SAST')
            self.assertIn('period unconfirmed',row['data_quality'])

    def test_no_fuel_issue_visible_and_superseded_source_excluded(self):
        source=self.sources['Bell Equipment Fuel Consumption'][0]
        source.update(import_status='No Fuel Reading',fuel_consumed=None,measurement_timestamp=None,
            shift='Day',shift_date='2026-11-25',scheduled_pull_time='18:05:00')
        duplicate=dict(source,name='old-attempt',superseded_by=source['name'])
        self.sources['Bell Equipment Fuel Consumption'].append(duplicate)
        for dataset in ('fuel','fuel_events'):
            result=self.report('BELL',dataset,import_status='No Fuel Reading')
            self.assertEqual([r['name'] for r in result['rows']],[source['name']])
            self.assertEqual(result['rows'][0]['import_status'],'No Fuel Reading')
            self.assertIsNone(result['rows'][0]['fuel_consumed'])
