"""Offline regression tests: all database access stays inside the in-memory double."""

import copy
import hashlib
import unittest
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from unittest.mock import Mock

import frappe

from engineering.controllers import bell_operating_hours as bell


class MemoryReadings:
    def __init__(self):
        self.rows = {}
        self.race = None
        self.schedules = []
        self.after_commit=SimpleNamespace(add=Mock())
        self.after_rollback=SimpleNamespace(add=Mock())
        self.sql=Mock(return_value=[(1,)])

    @staticmethod
    def matches(row, filters):
        for key, expected in filters.items():
            actual = row.get(key)
            if key in ('source_measurement_timestamp', 'shift_start', 'shift_end'):
                parse = lambda value: datetime.fromisoformat(str(value)) if value else None
                if parse(actual) != parse(expected):
                    return False
            elif actual != expected:
                return False
        return True

    def get_all(self, doctype, filters=None, fields=None, **kwargs):
        if doctype == 'Bell Operating Hours Schedule':
            return [frappe._dict(dict(enabled=1, day_of_week='Weekday') | (row if isinstance(row, dict) else vars(row)))
                    for row in self.schedules]
        assert doctype == bell.READINGS
        return [frappe._dict({field: row.get(field) for field in fields}) if fields else frappe._dict(row)
                for row in self.rows.values() if self.matches(row, filters or {})]

    def get_values(self, doctype, filters, fields, **kwargs):
        return self.get_all(doctype, filters, fields)

    def get_value(self, doctype, filters, fields=None, **kwargs):
        if doctype == 'Asset':
            return 'Klipfontein'
        assert doctype == bell.READINGS
        filters={'name':filters} if isinstance(filters,str) else filters
        row = next((row for row in self.rows.values()
                    if self.matches(row, filters)), None)
        if row is None:
            return None
        if kwargs.get('as_dict'):
            return frappe._dict({field: row.get(field) for field in fields})
        return row.get(fields or 'name')

    def exists(self, doctype, filters):
        return self.get_value(doctype, filters)

    def set_value(self, doctype, filters, values, **kwargs):
        filters={'name':filters} if isinstance(filters,str) else filters
        for row in self.rows.values():
            if all(row.get(key) == value for key, value in filters.items()):
                row.update(values)

    def get_doc(self, values, name=None, **kwargs):
        database=self
        data=copy.deepcopy(self.rows[name]) if name else dict(values)
        class Doc(frappe._dict):
            def as_dict(self):return dict(self)
            def append(self,field,value):
                self.setdefault(field,[]).append(frappe._dict(value))
            def save(self,**kwargs):
                database.rows[self.name].clear();database.rows[self.name].update(copy.deepcopy(dict(self)))
                return self
            def insert(self,**kwargs):return insert(self)
        doc=Doc(data);doc.flags=frappe._dict()
        def insert(document):
            stored = {**document, 'name': document['record_title']}
            if self.race:
                race, self.race = self.race, None
                race(stored)
            if any(row['reading_key'] == stored['reading_key'] or row['name'] == stored['name']
                   or (stored.get('measurement_identity') is not None
                       and row.get('measurement_identity') == stored['measurement_identity'])
                   for row in self.rows.values()):
                raise frappe.DuplicateEntryError('duplicate reading')
            self.rows[stored['name']] = copy.deepcopy(stored)
            document.name=stored['name']
            return document
        return doc


class ScheduledIdentityTests(unittest.TestCase):
    def setUp(self):
        self.db = MemoryReadings()
        self.schedule = SimpleNamespace(name='efprs8l2rj', site='Klipfontein', shift='Day',
                                        shift_start='06:00:00', shift_end='18:00:00', pull_time='18:05:00')
        self.db.schedules = [self.schedule]
        self.day = date(2026, 11, 26)
        self.machine = dict(operating_hours=123, operating_hours_timestamp='2026-11-26T16:00:00Z')
        self.mapping = SimpleNamespace(asset='IS 532')
        for target, replacement in (('db', self.db), ('get_doc', self.db.get_doc), ('get_all', self.db.get_all)):
            patcher = patch.object(bell.frappe, target, replacement)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = patch.object(bell, 'now_datetime', return_value=datetime(2026, 11, 26, 18, 5))
        patcher.start()
        self.addCleanup(patcher.stop)

    def store(self):
        return bell._store_machine(self.machine, self.mapping, self.schedule, self.day)

    def seed(self, pull='10:06:00', **changes):
        key = hashlib.sha256(b'IS 532|efprs8l2rj|2026-11-26|Day').hexdigest()
        row = dict(name='IS 532 - 26-11-2026 - Day (06:00)', reading_key=key,
                   asset='IS 532', site='Klipfontein', shift_date='2026-11-26', shift='Day',
                   shift_start='2026-11-26 06:00:00', shift_end='2026-11-26 18:00:00',
                   scheduled_pull_time=pull, operating_hours=101, import_status='Success',
                   source_measurement_timestamp='2026-11-26 06:00:00',
                   retrieved_at='2026-11-26 10:09:00', source_checksum='historical checksum')
        row.update(changes)
        self.db.rows[row['name']] = row
        return row

    def test_valid_legacy_slot_stays_duplicate_with_database_time_types(self):
        old = self.seed(pull=timedelta(hours=18, minutes=5), shift_date=self.day,
                        name='IS 532 - 26-11-2026 - Day (18:00)', operating_hours=123,
                        source_measurement_timestamp=datetime(2026, 11, 26, 18),
                        shift_start=datetime(2026, 11, 26, 6), shift_end=datetime(2026, 11, 26, 18))
        self.assertEqual(self.store(), 'duplicate')
        self.assertEqual(len(self.db.rows), 1)
        self.assertEqual(old['operating_hours'], 123)
        self.assertEqual(old['import_status'], 'Success')

    def test_smoke_collision_preserves_old_row_and_creates_safe_identity(self):
        old = self.seed()
        before = copy.deepcopy(old)
        self.assertEqual(self.store(), 'created')
        self.assertEqual(old, before)
        new = next(row for row in self.db.rows.values() if row is not old)
        self.assertNotEqual(new['reading_key'], old['reading_key'])
        self.assertEqual(new['name'], 'IS 532 - 26-11-2026 - Day (18:00)')
        self.assertLessEqual(len(new['name']), 140)
        self.assertEqual(new['scheduled_pull_time'], '18:05:00')

    def test_normal_slot_keeps_legacy_key_and_title(self):
        self.assertEqual(self.store(), 'created')
        row = next(iter(self.db.rows.values()))
        self.assertEqual(row['reading_key'], hashlib.sha256(b'IS 532|efprs8l2rj|2026-11-26|Day').hexdigest())
        self.assertEqual(row['name'], 'IS 532 - 26-11-2026 - Day (18:00)')

    def test_every_legacy_slot_component_is_checked(self):
        for changes in ({'asset': 'Other'}, {'site': 'Other'}, {'shift_date': '2026-11-25'},
                        {'shift': 'Night'}, {'shift_start': '2026-11-26 07:00:00'},
                        {'shift_end': '2026-11-26 17:00:00'}, {'scheduled_pull_time': None}):
            with self.subTest(changes=changes):
                self.db.rows.clear()
                old = self.seed(pull='18:05:00', **changes)
                before = copy.deepcopy(old)
                self.assertEqual(self.store(), 'created')
                self.assertEqual(old, before)

    def test_overlong_asset_title_is_rejected_without_hash_or_truncation(self):
        self.mapping.asset = 'Machine ' + 'A' * 130
        self.seed(asset=self.mapping.asset, reading_key=hashlib.sha256(
            f'{self.mapping.asset}|efprs8l2rj|2026-11-26|Day'.encode()).hexdigest())
        before = copy.deepcopy(self.db.rows)
        with self.assertRaisesRegex(bell.BellError, '140-character'):
            self.store()
        self.assertEqual(self.db.rows, before)

    def test_fallback_retry_deduplicates_measurement_but_keeps_new_measurement(self):
        self.seed()
        self.assertEqual(self.store(), 'created')
        before = copy.deepcopy(self.db.rows)
        self.schedule.pull_time = '18:06:00'
        self.assertEqual(self.store(), 'duplicate')
        self.assertEqual(self.db.rows, before)
        self.machine.update(operating_hours=124, operating_hours_timestamp='2026-11-26T16:01:00Z')
        self.assertEqual(self.store(), 'created')
        for name, row in before.items():
            self.assertEqual(self.db.rows[name], row)
        self.assertIn('IS 532 - 26-11-2026 - Unclassified (18:01)', self.db.rows)

    def test_fallback_name_depends_on_source_time_instead_of_scheduled_pull(self):
        names = []
        for source in ('2026-11-26T16:00:00Z', '2026-11-26T16:01:00Z'):
            self.db.rows.clear()
            self.seed()
            self.machine['operating_hours_timestamp'] = source
            self.assertEqual(self.store(), 'created')
            new = next(row for row in self.db.rows.values() if row.get('operating_hours') == 123)
            names.append(new['name'])
            self.assertNotIn(new['reading_key'], new['name'])
        self.assertEqual(names, ['IS 532 - 26-11-2026 - Day (18:00)',
                                 'IS 532 - 26-11-2026 - Unclassified (18:01)'])

    def test_twenty_three_assets_have_distinct_keys_and_names(self):
        for number in range(23):
            self.mapping.asset = f'IS {number:03}'
            old = self.seed(asset=self.mapping.asset,
                            reading_key=hashlib.sha256(f'{self.mapping.asset}|efprs8l2rj|2026-11-26|Day'.encode()).hexdigest(),
                            name=f'Old {number}')
            self.assertEqual(self.store(), 'created')
        self.assertEqual(len(self.db.rows), 46)
        self.assertEqual(len({row['reading_key'] for row in self.db.rows.values()}), 46)

    def test_changed_pull_keeps_same_measurement_duplicate(self):
        self.seed()
        self.assertEqual(self.store(), 'created')
        self.schedule.pull_time = '18:06:00'
        self.assertEqual(self.store(), 'duplicate')
        self.assertEqual(len(self.db.rows), 2)

    def test_sunday_night_scheduled_run_is_next_calendar_date(self):
        self.day = date(2026, 11, 22)
        self.schedule.shift = 'Night'
        self.schedule.shift_start = '14:00:00'
        self.schedule.shift_end = '06:00:00'
        self.schedule.pull_time = '06:00:00'
        self.assertEqual(bell._scheduled_run(self.schedule, self.day).isoformat(), '2026-11-23T06:00:00+02:00')
        canonical = ('["bell-operating-hours-slot-v1","IS 532","Klipfontein","efprs8l2rj",'
                     '"2026-11-22","Night","2026-11-22T14:00:00","2026-11-23T06:00:00",'
                     '"2026-11-23T06:00:00+02:00"]')
        self.assertEqual(bell._scheduled_fallback_key('IS 532', 'Klipfontein', self.schedule, self.day),
                         hashlib.sha256(canonical.encode()).hexdigest())

    def test_existing_fallback_with_wrong_metadata_is_rejected(self):
        self.seed()
        self.assertEqual(self.store(), 'created')
        new = next(row for row in self.db.rows.values() if row.get('operating_hours') == 123)
        new['site'] = 'Other'
        before = copy.deepcopy(self.db.rows)
        with self.assertRaises(bell.BellError):
            self.store()
        self.assertEqual(self.db.rows, before)

    def test_non_unique_insert_failure_propagates(self):
        self.seed()
        def broken(row):
            raise RuntimeError('storage unavailable')
        self.db.race = broken
        with self.assertRaisesRegex(RuntimeError, 'storage unavailable'):
            self.store()

    def test_identical_concurrent_insert_is_duplicate(self):
        self.seed()
        self.db.race = lambda row: self.db.rows.update({row['name']: copy.deepcopy(row)})
        self.assertEqual(self.store(), 'duplicate')
        self.assertEqual(len(self.db.rows), 2)

    def test_concurrent_conflicting_slot_is_not_silently_accepted(self):
        self.seed()
        def conflict(row):
            row = {**row, 'operating_hours': 999}
            self.db.rows[row['name']] = row
        self.db.race = conflict
        with self.assertRaises(bell.BellError):
            self.store()

    def test_manual_identity_and_duplicate_behavior_unchanged(self):
        self.assertEqual(bell._store_machine(self.machine, self.mapping), 'created')
        self.assertEqual(bell._store_machine(self.machine, self.mapping), 'duplicate')
        self.assertEqual(len(self.db.rows), 1)


if __name__ == '__main__':
    unittest.main()
