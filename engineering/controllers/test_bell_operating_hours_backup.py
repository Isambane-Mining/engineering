"""Offline scheduler regressions; never initializes a site or contacts Bell."""
import copy
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

import frappe
from engineering.controllers import bell_operating_hours as bell
from engineering.controllers.test_bell_operating_hours import MemoryReadings


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.row = frappe._dict(name='schedule-day', site='Klipfontein', enabled=1,
            day_of_week='Weekday', shift='Day', shift_start='06:00:00',
            shift_end='18:00:00', pull_time='18:05:00', last_run_key=None)
        self.mapping = frappe._dict(asset='IS 532', pin='PIN1')
        self.settings = frappe._dict(enabled=1, operating_hours_schedule_enabled=1,
            operating_hours_schedule=[self.row], machine_mappings=[self.mapping])
        self.day = date(2026, 11, 26)
        self.db = MemoryReadings()
        self.db.set_value = Mock()
        self.db.savepoint = Mock()
        self.db.rollback = Mock()
        self.machine = dict(pin='PIN1', operating_hours=123,
                            operating_hours_timestamp='2026-11-26T16:00:00Z')
        self.patches = [patch.object(bell.frappe, 'db', self.db),
            patch.object(bell.frappe, 'get_doc', self.db.get_doc),
            patch.object(bell, '_settings', return_value=self.settings),
            patch.object(bell, '_set_retrieval_status'), patch.object(bell.frappe, 'log_error'),
            patch.object(bell, '_sync_scheduled_results', return_value={'ok': True}),
            patch.object(bell.frappe, 'clear_document_cache'),
            patch.object(bell.frappe, 'logger'),
            patch.object(bell.frappe, 'get_all', side_effect=self.get_all),
            patch.object(bell, 'now_datetime', return_value=datetime(2026, 11, 26, 19, 5))]
        for p in self.patches:
            p.start(); self.addCleanup(p.stop)

    def get_all(self, doctype, filters=None, fields=None, **kwargs):
        if doctype == 'Bell Operating Hours Schedule':
            return self.settings.operating_hours_schedule
        return self.db.get_all(doctype, filters, fields, **kwargs)

    def entry(self, backup=False):
        entries = bell._due_schedules(self.settings, datetime(2026, 11, 26, 19 if backup else 18, 5, tzinfo=bell.TZ))
        self.assertEqual(len(entries), 1)
        return entries[0]

    def pull(self, backup=False):
        with patch.object(bell, 'BellClient') as client:
            client.return_value.fetch_fleet.return_value = SimpleNamespace(machines=[self.machine], snapshot_timestamp=None)
            return bell._pull([self.entry(backup)])

    def test_backup_exactly_one_hour_after_configured_primary(self):
        self.row.last_run_key = self.entry(False)[2]
        self.assertFalse(bell._due_schedules(self.settings, datetime(2026, 11, 26, 19, 4, tzinfo=bell.TZ)))
        self.assertIn('|backup=', self.entry(True)[2])

    def test_backup_marker_consumes_primary_and_backup_without_touching_fuel(self):
        self.row.fuel_last_run_key = 'keep-fuel'
        entry = self.entry(True)
        self.settings.save = Mock()
        bell._mark_schedules(self.settings, [entry], datetime(2026, 11, 26, 19, 5))
        self.assertFalse(bell._due_schedules(self.settings, datetime(2026, 11, 26, 19, 6, tzinfo=bell.TZ)))
        self.assertEqual(self.row.fuel_last_run_key, 'keep-fuel')
        self.settings.save.assert_not_called()

    def test_backup_preserves_valid_hours_but_fetches_for_results(self):
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        before = copy.deepcopy(self.db.rows)
        with patch.object(bell, 'BellClient') as client:
            result = bell._pull([self.entry(True)])
        client.return_value.fetch_fleet.assert_called_once()
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            for field in ('operating_hours','source_measurement_timestamp','measurement_identity'):
                self.assertEqual(self.db.rows[name].get(field),old.get(field))
        self.assertEqual(result['duplicate'], 1)

    def test_stale_backup_measurement_is_failed_not_stored_as_success(self):
        self.machine['operating_hours_timestamp'] = '2026-11-26T04:00:00Z'
        result = self.pull(True)
        self.assertEqual(result['created'], 0)
        self.assertTrue(all(row['import_status'] == 'No Hours' for row in self.db.rows.values()))
        self.assertEqual(next(iter(self.db.rows.values()))['shift'], 'Day')

    def test_duplicate_does_not_mutate_existing_record(self):
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        before = copy.deepcopy(self.db.rows)
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        self.assertEqual(self.db.rows, before)

    def test_nonfinite_meter_is_failed(self):
        self.machine['operating_hours'] = float('nan')
        result = self.pull(True)
        self.assertEqual(result['created'], 0)
        self.assertEqual(result['status'], 'Failed')

    def test_absent_fleet_machine_records_scheduled_failure(self):
        with patch.object(bell, 'BellClient') as client:
            client.return_value.fetch_fleet.return_value = SimpleNamespace(machines=[], snapshot_timestamp=None)
            result = bell._pull([self.entry(True)])
        self.assertEqual(result['status'], 'Failed')
        record = next(iter(self.db.rows.values()))
        self.assertEqual(record['shift'], 'Day')
        self.assertEqual(record['import_history'][-1]['attempt_type'],'Backup')

    def test_primary_and_backup_reservations_survive_fetch_failure(self):
        from contextlib import nullcontext
        self.settings.save = Mock()
        self.db.commit = Mock()
        clock = Mock(wraps=datetime)
        clock.now.return_value = datetime(2026, 11, 26, 18, 5, tzinfo=bell.TZ)
        original_get_doc = self.db.get_doc
        def get_doc(*args, **kwargs):
            return self.settings if args[0] == bell.SETTINGS else original_get_doc(*args)
        with patch.object(bell.frappe, 'get_doc', side_effect=get_doc), \
             patch.object(bell.frappe, 'cache') as cache, \
             patch.object(bell, 'datetime', clock), \
             patch.object(bell, 'BellClient') as client:
            cache.lock.side_effect = lambda *a, **kw: nullcontext()
            client.return_value.fetch_fleet.side_effect = RuntimeError('offline')
            bell.run_scheduled_retrieval()
            primary_key = self.row.last_run_key
            bell.run_scheduled_retrieval()
            self.assertEqual(client.return_value.fetch_fleet.call_count, 1)
            clock.now.return_value = datetime(2026, 11, 26, 19, 5, tzinfo=bell.TZ)
            bell.run_scheduled_retrieval()
            bell.run_scheduled_retrieval()
        self.assertEqual(client.return_value.fetch_fleet.call_count, 2)
        self.assertEqual(self.db.commit.call_count, 2)
        self.assertTrue(self.row.last_run_key.startswith(primary_key + '|backup='))
        self.assertEqual(len(self.db.rows), 0)  # Fleet outage is logged once per job.
        self.assertEqual(bell.frappe.log_error.call_count, 2)

    def test_stale_occupied_legacy_slot_recovers_without_overwriting(self):
        stale = dict(self.machine, operating_hours_timestamp='2026-11-26T04:00:00Z')
        bell._store_machine(stale, self.mapping, self.row, self.day)
        old = copy.deepcopy(self.db.rows)
        result = self.pull(True)
        self.assertEqual(result['created'], 1)
        self.assertEqual(len(self.db.rows), 2)
        for key, value in old.items():
            for field in ('operating_hours','source_measurement_timestamp','measurement_identity'):
                self.assertEqual(self.db.rows[key].get(field),value.get(field))
        self.assertEqual(self.pull(True)['duplicate'], 1)
        self.assertEqual(len(self.db.rows), 2)

    def test_same_endpoint_conflicting_history_is_not_success(self):
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        old = next(iter(self.db.rows.values()))
        old.update(measurement_identity=None, measurement_conflict=1)
        self.db.rows['conflict'] = dict(old, name='conflict', reading_key='conflict', operating_hours=999)
        before = copy.deepcopy(self.db.rows)
        result = self.pull(True)
        self.assertEqual(result['status'], 'Failed')
        self.assertEqual(result['created'], 0)
        for key, value in before.items():
            for field in ('operating_hours','source_measurement_timestamp','measurement_identity'):
                self.assertEqual(self.db.rows[key].get(field),value.get(field))

    def test_invalid_existing_meter_does_not_overwrite_or_insert_measurement(self):
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        old = next(iter(self.db.rows.values()))
        old['operating_hours'] = None
        result = self.pull(True)
        self.assertEqual(result['created'], 0)
        self.assertEqual(result['status'], 'Failed')
        self.assertEqual(len([row for row in self.db.rows.values() if row['import_status'] == 'Success']), 1)
        self.assertIsNone(old['operating_hours'])

    def test_next_primary_recovers_previous_endpoint_under_original_slot(self):
        self.machine['operating_hours_timestamp'] = '2026-11-25T16:00:00Z'
        result = self.pull(False)
        self.assertEqual(result['status'], 'Failed')  # current expected endpoint remains missing
        recovered = [row for row in self.db.rows.values() if row['import_status'] == 'Success']
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]['shift_date'], date(2026, 11, 25))
        self.assertEqual(recovered[0]['shift_end'], datetime(2026, 11, 25, 18))
        self.assertEqual(result['attempts'][0]['recovered'], [{
            'asset': 'IS 532', 'measurement': '2026-11-25T18:00:00',
            'outcome': 'created', 'shift_date': '2026-11-25', 'shift': 'Day',
        }])
        self.assertEqual(result['attempts'][0]['still_missing'], ['IS 532'])

    def test_multi_machine_backup_only_stores_outstanding_expected_endpoint(self):
        bell._store_machine(self.machine, self.mapping, self.row, self.day)
        before = copy.deepcopy(self.db.rows)
        self.settings.machine_mappings.append(frappe._dict(asset='IS 533', pin='PIN2'))
        with patch.object(bell, 'BellClient') as client:
            client.return_value.fetch_fleet.return_value = SimpleNamespace(
                machines=[dict(self.machine, operating_hours=999), dict(self.machine, pin='PIN2')], snapshot_timestamp=None)
            result = bell._pull([self.entry(True)])
        self.assertEqual(result['created'], 1)
        self.assertEqual(result['duplicate'], 1)
        self.assertEqual(client.return_value.fetch_fleet.call_count, 1)
        for key, value in before.items():
            for field in ('operating_hours','source_measurement_timestamp','measurement_identity'):
                self.assertEqual(self.db.rows[key].get(field),value.get(field))

    def test_sunday_backup_and_night_midnight_rollover_use_configured_pull(self):
        self.row.day_of_week = 'Sunday'
        self.row.shift_end = '14:00:00'
        self.row.pull_time = '14:00:00'
        entries = bell._due_schedules(self.settings, datetime(2026, 11, 22, 15, tzinfo=bell.TZ))
        self.assertEqual(len(entries), 1)
        self.assertIn('|backup=', entries[0][2])
        self.row.shift = 'Night'
        self.row.shift_start = '18:00:00'
        self.row.shift_end = self.row.pull_time = '06:00:00'
        entries = bell._due_schedules(self.settings, datetime(2026, 11, 23, 7, tzinfo=bell.TZ))
        self.assertEqual(entries[0][1], date(2026, 11, 22))

    def test_long_schedule_name_marker_fits_existing_field(self):
        self.row.name = 'S' * 140
        self.assertLessEqual(len(self.entry(True)[2]), 140)


    def test_conflicting_schedule_definitions_are_rejected_before_fetch(self):
        self.settings.operating_hours_schedule.append(frappe._dict(
            **dict(self.row, name='other-day', pull_time='18:10:00')))
        self.assertFalse(bell._due_schedules(self.settings, datetime(2026, 11, 26, 18, 5, tzinfo=bell.TZ)))
        self.assertIsNone(bell._recovery_slot(self.settings, 'Klipfontein', datetime(2026, 11, 26, 18)))

    def test_strict_insert_race_rejects_stale_or_conflicting_winner(self):
        for changes in ({'source_measurement_timestamp': datetime(2026, 11, 26, 6)},
                        {'operating_hours': 999}, {'import_status': 'Failed'}):
            with self.subTest(changes=changes):
                self.db.rows.clear()
                def conflict(row):
                    row.update(changes)
                    self.db.rows[row['name']] = copy.deepcopy(row)
                self.db.race = conflict
                with self.assertRaises(bell.BellError):
                    bell._store_machine(self.machine, self.mapping, self.row, self.day, strict_endpoint=True)

    def test_endpoint_lookup_is_unlimited(self):
        with patch.object(bell.frappe, 'get_all', return_value=[]) as query:
            bell._successful_endpoint('IS 532', 'Klipfontein', datetime(2026, 11, 26, 18))
        self.assertEqual(query.call_args.kwargs['limit_page_length'], 0)



if __name__ == '__main__':
    unittest.main()
