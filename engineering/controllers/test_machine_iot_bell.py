"""Database-free Bell dataset calculation regressions."""
import unittest
from datetime import datetime

from engineering.controllers.machine_iot_bell import calculate_hours, select_fuel


def reading(day='2026-11-25', shift='Day', hours=110, **changes):
    start = f'{day} 06:00:00' if shift == 'Day' else f'{day} 18:00:00'
    end = f'{day} 18:00:00' if shift == 'Day' else '2026-11-26 06:00:00'
    row = dict(name=f'{day}-{shift}', asset='IS1', site='Mine', shift_date=day,
               shift=shift, shift_start=start, shift_end=end, operating_hours=hours,
               source_measurement_timestamp=end, retrieved_at=end,
               scheduled_pull_time='18:05:00' if shift == 'Day' else '06:05:00',
               import_status='Success', import_failed=0)
    row.update(changes)
    return row


def schedules():
    return [dict(site='Mine', enabled=1, day_of_week=category, shift=shift,
                 shift_start='06:00:00' if shift == 'Day' else '18:00:00',
                 shift_end=('14:00:00' if category == 'Sunday' else '18:00:00') if shift == 'Day' else '06:00:00',
                 pull_time=('14:00:00' if category == 'Sunday' else '18:05:00') if shift == 'Day' else ('06:00:00' if category == 'Sunday' else '06:05:00'))
            for category in ('Weekday', 'Saturday', 'Sunday') for shift in ('Day', 'Night')]


class HoursTests(unittest.TestCase):
    def setUp(self):
        self.base = reading('2026-11-24', 'Night', 100, shift_end='2026-11-25 06:00:00',
                            source_measurement_timestamp='2026-11-25 06:00:00', retrieved_at='2026-11-25 06:05:00')
        self.day = reading(retrieved_at='2026-11-25 18:05:00')
        self.night = reading(shift='Night', hours=118, retrieved_at='2026-11-26 06:05:00')

    def calc(self, rows):
        return calculate_hours(rows, schedules(), {'IS1': 'B40E'})[0]

    def test_consecutive_readings(self):
        row = self.calc([self.night, self.base, self.day])
        self.assertEqual((row['day_hours'], row['night_hours'], row['total_hours'], row['difference']), (10, 8, 18, 2))
        self.assertEqual(row['model'], 'B40E')
        self.assertEqual(row['shift_date'], '2026-11-25')

    def test_missing_baseline_is_not_zero(self):
        row = self.calc([self.day])
        self.assertIsNone(row['day_hours']); self.assertIsNone(row['total_hours'])
        self.assertIn('previous', row['data_quality'].lower())

    def test_zero_work_is_valid(self):
        self.day['operating_hours'] = 100
        self.assertEqual(self.calc([self.base, self.day])['day_hours'], 0)

    def test_negative_difference(self):
        self.day['operating_hours'] = 90
        row = self.calc([self.base, self.day])
        self.assertIsNone(row['day_hours']); self.assertIn('negative', row['data_quality'].lower())

    def test_missing_shift_cannot_be_allocated(self):
        row = self.calc([self.base, self.night])
        self.assertIsNone(row['night_hours']); self.assertIsNone(row['difference'])

    def test_failed_baseline_is_excluded(self):
        self.base['import_status'] = 'Failed'
        self.assertIsNone(self.calc([self.base, self.day])['day_hours'])

    def test_stale_measurement_and_early_smoke_test(self):
        for changes in (dict(source_measurement_timestamp='2026-11-25 06:00:00'),
                        dict(scheduled_pull_time='10:06:00', retrieved_at='2026-11-25 10:09:00')):
            with self.subTest(changes=changes):
                row = self.calc([self.base, {**self.day, **changes}])
                self.assertIsNone(row['day_hours']); self.assertNotEqual(row['data_quality'], 'OK')

    def test_duplicate_does_not_change_hours(self):
        duplicate = {**self.day, 'name': 'duplicate', 'retrieved_at': '2026-11-25 18:06:00'}
        self.assertEqual(self.calc([self.base, self.day, duplicate, self.night])['total_hours'], 18)

    def test_conflicting_duplicate_is_not_arbitrarily_selected(self):
        duplicate = {**self.day, 'name': 'conflict', 'operating_hours': 111}
        self.assertIsNone(self.calc([self.base, self.day, duplicate])['day_hours'])

    def test_sunday_day_uses_eight_hour_window(self):
        base = reading('2026-11-21', 'Night', 100, shift_end='2026-11-22 06:00:00',
                       source_measurement_timestamp='2026-11-22 06:00:00', retrieved_at='2026-11-22 06:05:00')
        day = reading('2026-11-22', hours=106, shift_end='2026-11-22 14:00:00',
                      source_measurement_timestamp='2026-11-22 14:00:00', retrieved_at='2026-11-22 14:00:00', scheduled_pull_time='14:00:00')
        self.assertEqual(self.calc([base, day])['day_hours'], 6)
        night = reading('2026-11-22', 'Night', 114, shift_end='2026-11-23 06:00:00',
                        source_measurement_timestamp='2026-11-23 06:00:00', retrieved_at='2026-11-23 06:00:00', scheduled_pull_time='06:00:00')
        self.assertIsNone(self.calc([base, day, night])['night_hours'])

    def test_old_latest_shift_is_flagged_as_historical(self):
        row = calculate_hours([self.base, self.day, self.night], schedules(), now=datetime(2026, 11, 28))[0]
        self.assertIn('older than 24 hours', row['data_quality'])
        self.assertEqual(row['total_hours'], 18)

    def test_future_shift_is_not_presented_as_completed(self):
        row = calculate_hours([self.base, self.day], schedules(), now=datetime(2026, 11, 25, 12))[0]
        self.assertIsNone(row['day_hours'])

    def test_real_slot_is_not_conflicted_by_smoke_history(self):
        smoke={**self.day,'name':'smoke','scheduled_pull_time':'10:06:00','retrieved_at':'2026-11-25 10:09:00','source_measurement_timestamp':'2026-11-25 06:00:00'}
        row=self.calc([self.base,smoke,self.day,self.night])
        self.assertEqual(row['day_hours'],10)
        self.assertEqual(smoke['scheduled_pull_time'],'10:06:00')

    def test_report_can_include_all_shift_dates(self):
        rows=calculate_hours([self.base,self.day,self.night],schedules(),latest_only=False)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[-1]['_shift_rows']['Day']['name'],self.day['name'])

    def test_bell_measurement_does_not_require_scheduled_pull_delay(self):
        self.day['retrieved_at']='2026-11-25 18:01:00'
        row=self.calc([self.base,self.day])
        self.assertEqual(row['day_hours'],10)

    def test_impossible_meter_increase(self):
        self.day['operating_hours'] = 130
        self.assertIsNone(self.calc([self.base, self.day])['day_hours'])


    def test_delayed_ex546_measurement_uses_bell_timestamp(self):
        night = reading(
            "2026-11-24", "Night", 31170.8,
            source_measurement_timestamp="2026-11-25 06:00:00",
            retrieved_at="2026-11-25 12:57:29",
        )

        day = reading(
            "2026-11-25", "Day", 31178.0,
            source_measurement_timestamp="2026-11-25 18:00:00",
            retrieved_at="2026-11-26 15:12:46",
            shift_start=None,
            shift_end=None,
            scheduled_pull_time=None,
        )

        results = calculate_hours(
            [night, day],
            schedules(),
            now=datetime(2026, 11, 26, 16),
            latest_only=False,
        )

        result = next(
            row for row in results
            if row["shift_date"] == "2026-11-25"
        )

        self.assertAlmostEqual(result["day_hours"], 7.2)
        self.assertIsNone(result["night_hours"])
        self.assertIsNone(result["total_hours"])


class FuelTests(unittest.TestCase):
    def test_latest_measurement_not_latest_pull_or_sum(self):
        rows = [dict(name='old', asset='IS1', fuel_consumed=50, fuel_units='litre',
                     measurement_timestamp='2026-11-24 18:00:00', retrieved_at='2026-11-26 07:00:00', import_status='Success'),
                dict(name='new', asset='IS1', fuel_consumed=20, fuel_units='litre',
                     measurement_timestamp='2026-11-25 18:00:00', retrieved_at='2026-11-25 18:05:00', import_status='Success')]
        rows += [{**rows[1], 'name': 'duplicate'}, {**rows[1], 'name': 'failed', 'import_status': 'Failed', 'measurement_timestamp': '2026-11-26 06:00:00'}]
        result = select_fuel(rows, datetime(2026, 11, 26, 6))[0]
        self.assertEqual(result['fuel_consumed'], 20)
        self.assertEqual(result['measurement_timestamp'], '2026-11-25 18:00:00')

    def test_stale_fuel_flagged(self):
        row = dict(name='stale', asset='IS1', fuel_consumed=0, fuel_units='litre', import_status='Success',
                   measurement_timestamp='2026-11-20 06:00:00', retrieved_at='2026-11-20 07:00:00')
        result = select_fuel([row], datetime(2026, 11, 26, 6))[0]
        self.assertIn('stale', result['data_quality'].lower())
        self.assertEqual(result['fuel_consumed'], 0)

    def test_pull_time_inconsistency_is_visible_without_guessing_offset(self):
        row = dict(name='clock', asset='IS1', fuel_consumed=124, fuel_units='litre', import_status='Success',
                   measurement_timestamp='2026-11-25 18:00:00', retrieved_at='2026-11-25 16:10:12')
        result = select_fuel([row], datetime(2026, 11, 26, 6))[0]
        self.assertIn('pull', result['data_quality'].lower())
        self.assertEqual(result['retrieved_at'], '2026-11-25 16:10:12')

    def test_conflicting_fuel_duplicates_do_not_supply_arbitrary_value(self):
        row = dict(name='one', asset='IS1', fuel_consumed=20, fuel_units='litre', import_status='Success',
                   measurement_timestamp='2026-11-25 18:00:00', retrieved_at='2026-11-25 18:05:00')
        result = select_fuel([row, {**row, 'name': 'two', 'fuel_consumed': 21}], datetime(2026, 11, 26, 6))[0]
        self.assertIsNone(result['fuel_consumed'])
        self.assertIn('conflicting', result['data_quality'].lower())

    def test_invalid_values_and_attempts_are_excluded(self):
        base = dict(name='bad', asset='IS1', fuel_consumed=-1, measurement_timestamp='2026-11-25 18:00:00', import_status='Success')
        for changes in ({}, dict(fuel_consumed=None), dict(fuel_consumed=float('nan')), dict(fuel_consumed=5, record_type='Retrieval Attempt'), dict(fuel_consumed=5, import_failed=1)):
            self.assertEqual(select_fuel([{**base, **changes}], datetime(2026, 11, 26)), [])


if __name__ == '__main__':
    unittest.main()
