"""Regression checks for the independent Bell measurement-time projections."""
import copy
import unittest
from datetime import datetime, timedelta

from engineering.controllers.machine_iot_bell_metrics import project_bell_metrics
from engineering.controllers.machine_iot_report import filter_rows


class MeasurementTimeTests(unittest.TestCase):
    def setUp(self):
        self.schedules = [dict(site='Test Site', enabled=1, day_of_week=day,
                              shift=shift, shift_start=start, shift_end=end)
                          for day in ('Weekday', 'Saturday', 'Sunday')
                          for shift, start, end in [('Day', '06:00:00', '18:00:00'),
                                                    ('Night', '18:00:00', '06:00:00')]]
        self.now = datetime(2026, 12, 10, 12)
        self.row = dict(name='record-1', asset='IS532', fleet_number='IS532', site='Test Site',
                        shift='Day', shift_date='2026-12-04', operational_date='2026-12-04',
                        scheduled_pull_time='late', import_status='Unknown',
                        data_quality='Stale measurement (>24 hours); Unknown shift',
                        fetched_at=datetime(2026, 12, 4, 8),
                        payload=100, payload_units='kilogram',
                        payload_timestamp=datetime(2026, 12, 3, 18),
                        load_count=10, load_count_timestamp=datetime(2026, 12, 4, 6))

    def project(self, rows=None, dataset='payload'):
        return project_bell_metrics(rows or [self.row], dataset, self.schedules, self.now)

    def metric(self, rows, field):
        return next(r for r in rows if r['_metric'] == field)

    def test_independent_values_follow_own_measurement_timestamp(self):
        rows = self.project()
        payload = self.metric(rows, 'payload')
        loads = self.metric(rows, 'load_count')
        self.assertEqual((payload['operational_date'], payload['shift']), ('2026-12-03', 'Day'))
        self.assertEqual((loads['operational_date'], loads['shift']), ('2026-12-03', 'Night'))
        self.assertIsNone(payload['load_count'])
        self.assertIsNone(loads['payload'])

    def test_different_measurement_dates_split(self):
        self.row['payload_timestamp'] = datetime(2026, 12, 2, 18)
        rows = self.project()
        self.assertEqual(self.metric(rows, 'payload')['operational_date'], '2026-12-02')
        self.assertEqual(self.metric(rows, 'load_count')['operational_date'], '2026-12-03')

    def test_history_does_not_become_stale_because_today_changed(self):
        for row in self.project():
            self.assertFalse(row['stale'])
            self.assertNotIn('Stale', row['data_quality'])

    def test_old_measurement_at_pull_is_still_flagged(self):
        self.row['fetched_at'] = datetime(2026, 12, 5, 12)
        self.assertTrue(all(row['stale'] for row in self.project()))

    def test_cannot_assign_missing_time_to_pull_date(self):
        self.row['payload_timestamp'] = None
        payload = self.metric(self.project(), 'payload')
        self.assertIsNone(payload['operational_date'])
        self.assertIsNone(payload['shift'])
        self.assertIn('Missing Bell measurement timestamp', payload['data_quality'])

    def test_zero_and_source_documents_preserved(self):
        self.row['load_count'] = 0
        original = copy.deepcopy(self.row)
        self.assertEqual(self.metric(self.project(), 'load_count')['load_count'], 0)
        self.assertEqual(original, self.row)

    def test_midnight_belongs_to_preceding_night(self):
        self.row['load_count_timestamp'] = datetime(2026, 12, 4, 0, 30)
        row = self.metric(self.project(), 'load_count')
        self.assertEqual((row['operational_date'], row['shift']), ('2026-12-03', 'Night'))

    def test_utc_timestamp_converts_to_sast_before_classification(self):
        self.row['payload_timestamp'] = '2026-12-03T16:00:00Z'
        row = self.metric(self.project(), 'payload')
        self.assertEqual(row['payload_timestamp'], datetime(2026, 12, 3, 18))
        self.assertEqual(row['shift'], 'Day')

    def test_repeated_pull_does_not_create_another_measurement(self):
        repeated = dict(self.row, name='repeat', fetched_at=datetime(2026, 12, 4, 9))
        rows = self.project([self.row, repeated])
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row['name'] == 'repeat' for row in rows))

    def test_conflicting_duplicate_is_flagged(self):
        conflict = dict(self.row, name='conflict', payload=200)
        row = self.metric(self.project([self.row, conflict]), 'payload')
        self.assertIn('Conflicting Bell measurement', row['data_quality'])

    def test_date_and_shift_filters_apply_to_measurement_not_pull(self):
        filters = dict(date_from='2026-12-03', date_to='2026-12-03', site=[],
                       shift='Night', import_status='', fleet_number='IS532')
        rows = filter_rows(self.project(), filters)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['_metric'], 'load_count')

    def test_idle_and_levels_keep_their_own_times(self):
        self.row.update(idle_hours=0, idle_hours_timestamp=datetime(2026, 12, 3, 18),
                        fuel_remaining=50, fuel_remaining_timestamp=datetime(2026, 12, 3, 18),
                        def_remaining=0, def_remaining_timestamp=datetime(2026, 12, 4, 6))
        idle = self.project(dataset='idle')[0]
        self.assertEqual((idle['shift'], idle['idle_hours']), ('Day', 0))
        levels = self.project(dataset='levels')
        self.assertEqual(self.metric(levels, 'fuel_remaining')['shift'], 'Day')
        self.assertEqual(self.metric(levels, 'def_remaining')['shift'], 'Night')

    def test_measurement_after_pull_is_timestamp_warning(self):
        self.row['fetched_at'] = datetime(2026, 12, 3, 10)
        self.assertIn('ERP pull predates', self.project()[0]['data_quality'])

    def test_schedule_gap_is_not_guessed(self):
        schedules = [s for s in self.schedules if s['shift'] != 'Night']
        self.row['payload_timestamp'] = datetime(2026, 12, 3, 23)
        row = self.metric(project_bell_metrics([self.row], 'payload', schedules, self.now), 'payload')
        self.assertIsNone(row['shift'])
        self.assertEqual(row['operational_date'], '2026-12-03')


if __name__ == '__main__':
    unittest.main()
