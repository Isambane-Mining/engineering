"""Bell measurement endpoints, never retrieval time, identify worked shifts."""
from datetime import datetime
import unittest
from engineering.controllers import machine_iot_bell as bell
from engineering.controllers.test_machine_iot_bell import reading, schedules
from engineering.controllers import test_machine_iot_global_matrix as matrix


class MeasurementHoursTests(unittest.TestCase):
    def endpoint(self, stamp, meter, **changes):
        return dict(reading(),name=stamp,source_measurement_timestamp=stamp,
                    operating_hours=meter,retrieved_at='2026-11-30 10:09:00',**changes)

    def classify(self, stamp):
        return bell.classify_bell_measurement(self.endpoint(stamp,100),schedules())

    def test_exact_completed_boundaries_ignore_arbitrary_pull_and_stored_labels(self):
        for stamp,shift,day in [('2026-11-26 18:00:00','Day','2026-11-26'),
                               ('2026-11-27 06:00:00','Night','2026-11-26'),
                               ('2026-11-29 14:00:00','Day','2026-11-29'),
                               ('2026-11-30 06:00:00','Night','2026-11-29')]:
            with self.subTest(stamp=stamp):
                classified=self.classify(stamp)
                self.assertEqual((classified['shift'],classified['shift_date']),(shift,day))

    def test_ambiguous_schedule_and_off_boundary_are_unclassified(self):
        row=self.endpoint('2026-11-26 18:00:00',100)
        self.assertIsNone(bell.classify_bell_measurement(row,schedules()+[schedules()[0]])['shift'])
        self.assertIsNone(self.classify('2026-11-26 17:59:00')['shift'])

    def calculate(self, rows, day='2026-11-26'):
        normalized=[dict(r,**bell.classify_bell_measurement(r,schedules())) for r in rows]
        return next(r for r in bell.calculate_measurement_hours(normalized,schedules(),now=datetime(2026,11,30,12)) if r['shift_date']==day)

    def test_day_calculates_without_night(self):
        row=self.calculate([self.endpoint('2026-11-26 06:00:00',100),self.endpoint('2026-11-26 18:00:00',109)])
        self.assertEqual(row['day_hours'],9)
        self.assertIsNone(row['night_hours']);self.assertIsNone(row['total_hours'])

    def test_night_calculates_without_valid_day(self):
        row=self.calculate([self.endpoint('2026-11-26 18:00:00',100),self.endpoint('2026-11-27 06:00:00',108)])
        self.assertIsNone(row['day_hours']);self.assertEqual(row['night_hours'],8)
        self.assertIsNone(row['total_hours'])

    def test_complete_total_and_sunday_independent_start(self):
        rows=[self.endpoint('2026-11-29 06:00:00',100),self.endpoint('2026-11-29 14:00:00',106),
              self.endpoint('2026-11-29 18:00:00',107),self.endpoint('2026-11-30 06:00:00',115)]
        row=self.calculate(rows,'2026-11-29')
        self.assertEqual((row['day_hours'],row['night_hours'],row['total_hours']),(6,8,14))
        row=self.calculate(rows[:2]+rows[3:],'2026-11-29')
        self.assertEqual(row['day_hours'],6);self.assertIsNone(row['night_hours'])

    def test_superseded_legacy_endpoint_does_not_conflict_with_active_meter(self):
        base=self.endpoint('2026-11-26 06:00:00',100)
        end=self.endpoint('2026-11-26 18:00:00',109)
        historical=dict(end,name='historical',operating_hours=120,superseded_by=end['name'])
        self.assertEqual(self.calculate([base,end,historical])['day_hours'],9)

    def test_negative_impossible_failed_and_conflicting_endpoints_are_rejected(self):
        base=self.endpoint('2026-11-26 06:00:00',100)
        for changes in ({'operating_hours':99},{'operating_hours':113},{'import_status':'Failed'}):
            with self.subTest(changes=changes):
                end=self.endpoint('2026-11-26 18:00:00',109);end.update(changes)
                self.assertIsNone(self.calculate([base,end])['day_hours'])
        end=self.endpoint('2026-11-26 18:00:00',109)
        self.assertEqual(self.calculate([base,end,dict(end,name='duplicate')])['day_hours'],9)
        self.assertIsNone(self.calculate([base,end,dict(end,name='conflict',operating_hours=110)])['day_hours'])


class MeasurementReportTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_list=matrix.GlobalReportMatrixTests.get_list
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    def test_following_morning_pull_still_reports_day_with_five_labels(self):
        source=self.sources['Bell Operating Hours Reading'][1]
        source.update(retrieved_at='2026-11-26 06:08:00',shift='Night',shift_date='2026-11-25')
        result=self.report(date_from='2026-11-25',date_to='2026-11-25',shift='Day',site='Mine')
        self.assertEqual(result['rows'][0]['day_hours'],10)
        self.assertEqual(result['rows'][0]['night_hours'],'Missing')
        self.assertIsNone(result['rows'][0]['total_hours'])
        self.assertEqual([f['label'] for f in result['fields']],['Date','Fleet Number','End of Day Shift Machine Hours','End of Night Shift Machine Hours','Total Machine Hours'])

    def test_failed_probe_does_not_hide_previously_valid_machine_hours(self):
        day=self.sources['Bell Operating Hours Reading'][1]
        self.sources['Bell Operating Hours Reading'].append(dict(day,name='later-failed',
            operating_hours=None,source_measurement_timestamp=None,import_status='Failed',
            import_failed=1,retrieved_at='2026-11-26 07:05:00'))
        result=self.report(date_from='2026-11-25',date_to='2026-11-25')
        row=result['rows'][0]
        self.assertEqual((row['day_hours'],row['night_hours'],row['total_hours']),(10,8,18))
        self.assertEqual(result['summary']['failed_imports'],1)
