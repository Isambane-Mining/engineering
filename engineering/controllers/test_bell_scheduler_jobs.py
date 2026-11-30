"""Offline regressions for independent Bell shift and Fault Codes jobs."""
from datetime import datetime, timedelta, timezone
from unittest import TestCase
from unittest.mock import Mock, patch

from croniter import croniter
import frappe
from engineering import hooks
from engineering.controllers import bell_additional as bell
from engineering.controllers import bell_shift_schedule as shift_jobs


class Clock(datetime):
    current = None

    @classmethod
    def now(cls, tz=None):
        return cls.current.astimezone(tz) if tz else cls.current.replace(tzinfo=None)


class SchedulerJobsTests(TestCase):
    def setUp(self):
        self.settings = frappe._dict(enabled=1, fault_codes_enabled=1,
            fault_codes_interval_seconds=320, fuel_consumption_enabled=0,
            operating_hours_schedule_enabled=1)
        self.last = None
        self.db = Mock()
        self.db.sql.return_value = [(1,)]
        self.db.get_single_value.side_effect = lambda *a, **kwargs: self.last
        def set_marker(doctype, field, value, **kwargs):
            self.last = value
        self.db.set_single_value.side_effect = set_marker
        Clock.current = datetime(2026, 12, 1, 4, 5, tzinfo=timezone.utc)
        self.patches = [patch.object(bell.frappe, 'db', self.db),
            patch.object(bell.frappe, 'get_single', return_value=self.settings),
            patch.object(bell.frappe, 'logger'), patch.object(bell, 'datetime', Clock)]
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def test_shift_job_does_not_poll_fault_codes(self):
        with patch.object(bell, '_run') as poll, patch(
                'engineering.controllers.bell_operating_hours.run_scheduled_retrieval') as hours:
            bell.run_scheduled_syncs()
        poll.assert_not_called()
        hours.assert_called_once()
        self.db.set_single_value.assert_not_called()

    def test_shift_crons_are_registered_from_settings_not_periodic_checks(self):
        method = 'engineering.controllers.bell_additional.run_scheduled_syncs'
        self.assertFalse(any(method in methods for methods in hooks.scheduler_events['cron'].values()))
        self.assertIn('engineering.controllers.bell_shift_schedule.sync_shift_jobs', hooks.after_migrate)

    def test_fault_job_has_its_own_scheduler_entry(self):
        method = 'engineering.controllers.bell_additional.run_scheduled_fault_codes'
        expressions = [expression for expression, methods in hooks.scheduler_events['cron'].items() if method in methods]
        self.assertEqual(len(expressions), 1)
        self.assertTrue(callable(bell.run_scheduled_fault_codes))
        self.assertEqual(croniter(expressions[0], datetime(2026, 12, 1, 6)).get_next(datetime), datetime(2026, 12, 1, 6, 45))

    def test_fault_minimum_interval_and_reserved_retry(self):
        with patch.object(bell, '_run', return_value={'ok': True}) as poll:
            bell.run_scheduled_fault_codes()
            bell.run_scheduled_fault_codes()
            Clock.current += timedelta(seconds=319)
            bell.run_scheduled_fault_codes()
            self.assertEqual(poll.call_count, 1)
            Clock.current += timedelta(seconds=1)
            bell.run_scheduled_fault_codes()
            self.assertEqual(poll.call_count, 2)
            poll.assert_called_with('fault_codes', scheduled=True)
            self.db.get_single_value.assert_called_with(
                bell.SETTINGS, 'last_fault_codes_scheduled_at', cache=False, for_update=True
            )

    def test_fault_lock_busy_never_reserves_or_polls(self):
        self.db.sql.return_value = [(0,)]
        with patch.object(bell, '_run') as poll:
            bell.run_scheduled_fault_codes()
        poll.assert_not_called()
        self.db.set_single_value.assert_not_called()

    def test_fault_lock_released_after_exception_and_retry_waits(self):
        with patch.object(bell, '_run', side_effect=RuntimeError('offline')) as poll:
            with self.assertRaises(RuntimeError):
                bell.run_scheduled_fault_codes()
            self.assertIsNotNone(self.last)
            self.assertIn('RELEASE_LOCK', self.db.sql.call_args.args[0])
            bell.run_scheduled_fault_codes()
            self.assertEqual(poll.call_count, 1)

    def test_shift_and_fault_jobs_have_independent_locks(self):
        with patch.object(bell, '_run', return_value={'ok': True}), patch(
                'engineering.controllers.bell_operating_hours.run_scheduled_retrieval'):
            bell.run_scheduled_fault_codes()
            bell.run_scheduled_syncs()
        names = {call.args[1][0] for call in self.db.sql.call_args_list if 'GET_LOCK' in call.args[0]}
        self.assertEqual(names, {'bell_fault_codes_scheduler', 'bell_additional_telemetry_scheduler'})

    def test_interval_guard_with_four_minute_invocations(self):
        start = Clock.current
        with patch.object(bell, '_run', return_value={'ok': True}) as poll:
            times = []
            for minutes in range(0, 29, 4):
                Clock.current = start + timedelta(minutes=minutes)
                before = poll.call_count
                bell.run_scheduled_fault_codes()
                if poll.call_count > before:times.append(minutes)
        self.assertEqual(times, [0, 8, 16, 24])

    def test_larger_configured_fault_interval_is_preserved(self):
        self.settings.fault_codes_interval_seconds = 900
        start = Clock.current
        with patch.object(bell, '_run', return_value={'ok': True}) as poll:
            times = []
            for minutes in range(0, 25, 4):
                Clock.current = start + timedelta(minutes=minutes)
                before = poll.call_count
                bell.run_scheduled_fault_codes()
                if poll.call_count > before:times.append(minutes)
        self.assertEqual(times, [0, 16])


class ShiftCronTests(TestCase):
    def setUp(self):
        self.settings = frappe._dict(enabled=1, operating_hours_schedule_enabled=1,
            operating_hours_schedule=[])
        for category, end in [('Weekday', '18:05:00'), ('Saturday', '18:05:00'), ('Sunday', '14:00:00')]:
            for shift, start, pull in [('Day', '06:00:00', end),
                    ('Night', '18:00:00', '06:00:00' if category=='Sunday' else '06:05:00')]:
                self.settings.operating_hours_schedule.append(frappe._dict(
                    name=category+shift, enabled=1, site='Klipfontein', day_of_week=category,
                    shift=shift, shift_start=start, pull_time=pull))

    def slots(self, start, end):
        found = set()
        for expression in shift_jobs.shift_crons(self.settings):
            iterator = croniter(expression, start)
            value = iterator.get_next(datetime)
            while value < end:
                found.add(value)
                value = iterator.get_next(datetime)
        return found

    def test_exact_weekday_and_sunday_slots_and_rollover(self):
        slots=self.slots(datetime(2026,11,30),datetime(2026,12,7))
        expected=set()
        for day in range(7):
            for hour,minute in ([(6,0),(7,0),(18,5),(19,5)] if day==0 else
                    [(6,5),(7,5),(14,0),(15,0)] if day==6 else
                    [(6,5),(7,5),(18,5),(19,5)]):
                expected.add(datetime(2026,11,30)+timedelta(days=day,hours=hour,minutes=minute))
        self.assertEqual(slots,expected)
        self.assertEqual(len(slots),28)

    def test_sites_sharing_times_create_one_job_per_slot(self):
        original=shift_jobs.shift_crons(self.settings)
        self.settings.operating_hours_schedule += [frappe._dict(row|{'site':'Koppie'})
            for row in list(self.settings.operating_hours_schedule)]
        self.assertEqual(shift_jobs.shift_crons(self.settings),original)

    def test_different_site_times_do_not_create_cross_product_slots(self):
        self.settings.operating_hours_schedule.append(frappe._dict(enabled=1,
            site='Other',day_of_week='Sunday',shift='Day',shift_start='06:00:00',pull_time='13:10:00'))
        slots=self.slots(datetime(2026,12,6),datetime(2026,12,7))
        self.assertEqual({(v.hour,v.minute) for v in slots},
            {(6,5),(7,5),(13,10),(14,10),(14,0),(15,0)})

    def test_backup_rolls_over_to_next_calendar_day(self):
        self.settings.operating_hours_schedule=[frappe._dict(enabled=1,site='Other',
            day_of_week='Sunday',shift='Day',shift_start='06:00:00',pull_time='23:30:00')]
        self.assertEqual(self.slots(datetime(2026,12,6),datetime(2026,12,8)),
            {datetime(2026,12,6,23,30),datetime(2026,12,7,0,30)})

    def test_disabled_settings_and_rows_register_no_jobs(self):
        self.settings.enabled=0
        self.assertEqual(shift_jobs.shift_crons(self.settings),[])
        self.settings.enabled=1
        self.settings.operating_hours_schedule_enabled=0
        self.assertEqual(shift_jobs.shift_crons(self.settings),[])
        self.settings.operating_hours_schedule_enabled=1
        for row in self.settings.operating_hours_schedule:row.enabled=0
        self.assertEqual(shift_jobs.shift_crons(self.settings),[])

    def test_fuel_primary_backup_and_reserved_retries(self):
        for row in self.settings.operating_hours_schedule:
            row.last_run_key=None
            row.last_fuel_run_key=None
        row=next(row for row in self.settings.operating_hours_schedule if row.name=='SundayNight')
        primary=datetime(2026,12,7,6,tzinfo=bell.ZoneInfo('Africa/Johannesburg'))
        entries=bell._due_fuel_schedules(self.settings,primary)
        self.assertEqual(len(entries),1)
        self.assertEqual(entries[0][0],row)
        self.assertEqual(entries[0][1].isoformat(),'2026-12-06')
        row.last_fuel_run_key=entries[0][2]
        self.assertEqual(bell._due_fuel_schedules(self.settings,primary),[])
        entries=bell._due_fuel_schedules(self.settings,primary+timedelta(hours=1))
        self.assertEqual(len(entries),1)
        self.assertIn('|backup=',entries[0][2])
        row.last_fuel_run_key=entries[0][2]
        self.assertEqual(bell._due_fuel_schedules(self.settings,primary+timedelta(hours=1)),[])
        self.assertIsNone(row.last_run_key)

    def test_subminute_schedule_shows_clear_validation_error(self):
        for value in ('18:05:30', datetime(2026,12,1,18,5,0,500000).time(),
                timedelta(hours=18,minutes=5,microseconds=500000)):
            self.settings.operating_hours_schedule[0].pull_time=value
            with self.subTest(value=value), patch.object(frappe,'throw',side_effect=ValueError('whole minutes')) as error:
                with self.assertRaisesRegex(ValueError,'whole minutes'):
                    shift_jobs.shift_crons(self.settings)
            self.assertIn('whole minutes',error.call_args.args[0])
