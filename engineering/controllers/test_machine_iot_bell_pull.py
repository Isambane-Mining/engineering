"""Measurement classification and retrieval diagnostics; all fixtures stay in memory."""
import copy
import unittest
from datetime import datetime

from engineering.controllers import machine_iot_bell as bell
from engineering.controllers.test_machine_iot_bell import reading, schedules
from engineering.controllers import test_machine_iot_global_matrix as matrix


class PullClassificationTests(unittest.TestCase):
    def classify(self, stamp, configured=None, measured='2026-11-26 06:00:00'):
        # Stored metadata deliberately describes the wrong Day smoke-test slot.
        source=reading('2026-11-26', 'Day', 118, retrieved_at=stamp,
                       scheduled_pull_time='10:06:00', source_measurement_timestamp=measured)
        before=copy.deepcopy(source)
        result=bell.classify_bell_pull(source, configured if configured is not None else schedules())
        self.assertEqual(source,before)
        return result

    def test_pull_clock_does_not_override_measurement_boundary(self):
        for clock,shift,day in [('06:00','Night','2026-11-25'),('06:05','Night','2026-11-25'),
                                ('10:09','Night','2026-11-25'),('18:00','Night','2026-11-25'),
                                ('18:05','Night','2026-11-25'),('18:09','Night','2026-11-25')]:
            with self.subTest(clock=clock):
                result=self.classify('2026-11-26 '+clock)
                self.assertEqual((result['shift'],result['shift_date']),(shift,day))
                self.assertNotEqual(result['scheduled_pull_time'],'10:06:00')

    def test_delayed_pull_is_flagged(self):
        self.assertIn('Delayed',self.classify('2026-11-26 10:09')['pull_quality'])

    def test_missing_or_arbitrary_pull_does_not_change_classification(self):
        for stamp in (None,'2026-11-26 12:05','2026-11-26 16:00','2026-11-29 22:00'):
            with self.subTest(stamp=stamp):
                result=self.classify(stamp)
                self.assertEqual((result['shift'],result['shift_date']),('Night','2026-11-25'))

    def test_timezone_is_sast(self):
        self.assertEqual(self.classify('2026-11-26T04:05:00Z')['shift'],'Night')

    def test_duplicate_and_conflicting_configurations_are_unclassified(self):
        for change in ({},{'pull_time':'06:10:00'}):
            configured=schedules();configured.append(dict(configured[1],**change))
            self.assertIsNone(self.classify('2026-11-26 06:05',configured)['shift'])

    def test_saturday_and_sunday_use_shift_date_schedule(self):
        for stamp,shift,day,pull in [('2026-11-28 18:05','Day','2026-11-28','18:05:00'),
                                   ('2026-11-29 06:05','Night','2026-11-28','06:05:00'),
                                   ('2026-11-29 14:00','Day','2026-11-29','14:00:00'),
                                   ('2026-11-30 06:00','Night','2026-11-29','06:00:00')]:
            with self.subTest(stamp=stamp):
                boundary=stamp[:10]+(' 18:00:00' if shift=='Day' and '14:00' not in stamp else ' 14:00:00' if shift=='Day' else ' 06:00:00')
                row=self.classify(stamp,measured=boundary)
                self.assertEqual((row['shift'],row['shift_date'],str(row['scheduled_pull_time'])),(shift,day,pull))


class PullReportTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_list=matrix.GlobalReportMatrixTests.get_list
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    def set_smoke(self, **changes):
        self.now=datetime(2026,11,26,11)
        source=self.sources['Bell Operating Hours Reading'][-1]
        source.update(shift='Day',shift_date='2026-11-26',scheduled_pull_time='10:06:00',
                      retrieved_at='2026-11-26 10:09:00',shift_start='2026-11-26 06:00:00',shift_end='2026-11-26 18:00:00')
        source.update(changes)
        return source

    def test_smoke_reclassified_and_filters_export_use_derived_shift_date(self):
        source=self.set_smoke();before=copy.deepcopy(source)
        result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25',site='Mine',fleet_number='IS1')
        self.assertEqual(len(result['rows']),1)
        row=result['rows'][0]
        self.assertEqual(row['shift_date'],'2026-11-25')
        self.assertEqual(row['night_hours'],8)
        self.assertIn('Delayed',row['data_quality'])
        self.assertEqual(result['summary']['night_hours'],8)
        self.assertEqual(source,before)
        self.assertEqual([f['label'] for f in result['fields']],['Date','Fleet Number','End of Day Shift Machine Hours','End of Night Shift Machine Hours','Total Machine Hours'])
        from engineering.controllers import machine_iot_api_engine as engine
        from openpyxl import load_workbook
        from io import BytesIO
        book=load_workbook(BytesIO(engine.build_export('BELL','hours',filters=dict(shift='Night',date_from='2026-11-25',date_to='2026-11-25'))),data_only=True)
        self.assertEqual(book['Records'].cell(2,4).value,8)

    def test_measurement_outside_selected_slot_does_not_get_reassigned_by_pull(self):
        for stamp in ('2026-11-25 06:00:00','2026-11-26 07:00:00',None):
            with self.subTest(stamp=stamp):
                self.set_smoke(source_measurement_timestamp=stamp)
                result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25')
                self.assertEqual(result['rows'],[])

    def test_missing_pull_does_not_discard_valid_measurement_endpoints(self):
        self.set_smoke(retrieved_at=None)
        result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(result['rows'][0]['night_hours'],8)
        self.assertEqual(result['rows'][0]['shift_date'],'2026-11-25')

    def test_partial_day_has_no_invented_daily_or_summary_total(self):
        self.sources['Bell Operating Hours Reading'].pop()
        result=self.report(date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(result['rows'][0]['day_hours'],10)
        self.assertIsNone(result['rows'][0]['total_hours'])
        self.assertIsNone(result['summary']['total_hours'])

    def test_invalid_deltas_or_missing_baseline_do_not_supply_hours(self):
        original=dict(self.sources['Bell Operating Hours Reading'][-1])
        for changes in ({'operating_hours':105},{'operating_hours':140},
                        {'import_status':'Failed'},{'source_measurement_timestamp':'2026-11-26 07:00:00'}):
            with self.subTest(changes=changes):
                self.sources['Bell Operating Hours Reading'][-1]=dict(original)
                self.set_smoke(**changes)
                result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25')
                if changes.get('source_measurement_timestamp'):
                    self.assertEqual(result['rows'],[])
                else:
                    self.assertEqual(result['rows'][0]['night_hours'],'Failed' if changes.get('import_status')=='Failed' else 'Missing')
        self.set_smoke(operating_hours=118,import_status='Success',source_measurement_timestamp='2026-11-26 06:00:00')
        self.sources['Bell Operating Hours Reading'].pop(1)
        self.assertEqual(self.report(shift='Night',date_from='2026-11-25')['rows'][0]['night_hours'],'Missing')

    def test_conflicting_measurement_boundary_is_not_reassigned_to_night(self):
        self.set_smoke(source_measurement_timestamp='2026-11-25 18:00:00')
        result=self.report(date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(result['rows'][0]['day_hours'],'Missing')
        self.assertIn('Conflicting',result['rows'][0]['data_quality'])
        self.assertEqual(self.report(shift='Night',date_from='2026-11-25')['rows'],[])

    def test_ambiguous_schedule_does_not_supply_baselines(self):
        self.set_smoke()
        self.schedule_rows.append(dict(self.schedule_rows[1]))
        self.assertEqual(self.report(shift='Night')['rows'],[])
        self.assertTrue(all(r['night_hours']=='Missing' for r in self.report()['rows']))

    def test_duplicate_smoke_measurement_does_not_duplicate_hours(self):
        source=self.set_smoke()
        self.sources['Bell Operating Hours Reading'].append(dict(source,name='duplicate'))
        result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(len(result['rows']),1)
        self.assertEqual(result['summary']['night_hours'],8)
        self.sources['Bell Operating Hours Reading'][-1]['operating_hours']=119
        self.assertEqual(self.report(shift='Night',date_from='2026-11-25')['rows'][0]['night_hours'],'Missing')

    def test_unmapped_successful_reading_remains_inspectable(self):
        source=self.set_smoke(asset=None)
        result=self.report()
        row=next(r for r in result['rows'] if r['name']==source['name'])
        self.assertEqual(row['fleet_number'],'Unmapped')
        self.assertEqual(row['night_hours'],'Missing')
        self.assertIn('Unmapped',row['data_quality'])

    def test_evening_pull_with_morning_measurement_remains_night(self):
        self.set_smoke(retrieved_at='2026-11-26 18:09:00')
        self.now=datetime(2026,11,26,19)
        result=self.report(shift='Night',date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(result['rows'][0]['night_hours'],8)
        self.assertEqual(self.report(shift='Day',date_from='2026-11-26')['rows'],[])

    def test_weekend_consecutive_readings_preserve_sunday_gap(self):
        base=reading('2026-11-28','Night',100,shift_end='2026-11-29 06:00:00',
                     source_measurement_timestamp='2026-11-29 06:00:00',retrieved_at='2026-11-29 06:05:00')
        day=reading('2026-11-29','Day',106,shift_end='2026-11-29 14:00:00',
                    source_measurement_timestamp='2026-11-29 14:00:00',retrieved_at='2026-11-29 14:00:00')
        night=reading('2026-11-29','Night',114,shift_end='2026-11-30 06:00:00',
                      source_measurement_timestamp='2026-11-30 06:00:00',retrieved_at='2026-11-30 06:00:00')
        self.sources['Bell Operating Hours Reading']=[base,day,night]
        self.now=datetime(2026,11,30,8)
        row=self.report(date_from='2026-11-29',date_to='2026-11-29')['rows'][0]
        self.assertEqual(row['day_hours'],6)
        self.assertEqual(row['night_hours'],'Missing')
        self.assertIsNone(row['total_hours'])
