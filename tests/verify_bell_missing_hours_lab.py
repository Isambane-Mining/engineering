"""LAB database regressions. Synthetic readings and scheduler markers are rolled back."""
import os
import sys
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

import frappe

from engineering.controllers import bell_operating_hours as bell


class SchedulerClock(datetime):
    current = None

    @classmethod
    def now(cls, tz=None):
        return cls.current


class MissingHoursTests(unittest.TestCase):
    def setUp(self):
        assert frappe.local.site == 'juan.isambane.co.za'
        self.settings = frappe.get_doc(bell.SETTINGS)
        self.row = next(r for r in self.settings.operating_hours_schedule
                        if r.site == 'Klipfontein' and r.day_of_week == 'Weekday' and r.shift == 'Day')
        self.settings.operating_hours_schedule = [self.row]
        self.settings.machine_mappings = [m for m in self.settings.machine_mappings
            if m.asset and frappe.db.get_value('Asset', m.asset, 'location') == self.row.site][:3]
        assert len(self.settings.machine_mappings) == 3
        self.assets = [m.asset for m in self.settings.machine_mappings]
        self.endpoint = datetime(2099, 11, 30, 18)  # Monday; isolated from actual measurements.
        self.clock = SchedulerClock
        self.clock.current = datetime(2099, 11, 30, 18, 5, tzinfo=bell.TZ)
        self.row.last_run_key = None
        self.original_get_doc = frappe.get_doc
        self.addCleanup(frappe.db.rollback)

    def test_scheduler_mixed_batch_and_retry(self):
        machines = [dict(pin=m.pin, serial_number=m.serial_number, operating_hours=hours,
                         operating_hours_timestamp='2099-11-30T16:00:00Z')
                    for m, hours in zip(self.settings.machine_mappings, [None, 0, 123.4])]
        def get_doc(*args, **kwargs):
            if args and args[0] == bell.SETTINGS:
                return self.settings
            return self.original_get_doc(*args, **kwargs)
        with patch.object(bell.frappe, 'get_doc', side_effect=get_doc), \
             patch.object(bell, '_settings', return_value=self.settings), \
             patch.object(bell, 'datetime', self.clock), \
             patch.object(bell.frappe.db, 'commit'), \
             patch.object(bell.frappe, 'log_error') as errors, \
             patch.object(bell, 'BellClient') as client:
            client.return_value.fetch_fleet.return_value = SimpleNamespace(machines=machines, snapshot_timestamp=None, raw_xml='<Fleet/>')
            bell.run_scheduled_retrieval()
            self.assertFalse(errors.called, errors.call_args_list)
            rows = frappe.get_all(bell.READINGS, filters={'asset': ['in', self.assets],
                'shift_end': self.endpoint}, fields=['*'])
            self.assertEqual(len(rows), 3)
            by_asset = {r.asset: r for r in rows}
            failed = by_asset[self.assets[0]]
            self.assertEqual(failed.import_status, 'No Hours')
            self.assertIsNone(failed.operating_hours)
            self.assertIsNone(failed.measurement_identity)
            for field in ('reading_key', 'record_title', 'asset', 'site', 'pin',
                          'shift_date', 'shift', 'shift_start', 'shift_end',
                          'scheduled_pull_time', 'retrieved_at', 'import_error_details'):
                self.assertIsNotNone(failed.get(field), field)
            for asset, hours in zip(self.assets[1:], [0, 123.4]):
                self.assertEqual(by_asset[asset].import_status, 'Success', by_asset[asset].import_error_details)
                self.assertEqual(by_asset[asset].operating_hours, hours)
                self.assertTrue(by_asset[asset].measurement_identity)
            bell.run_scheduled_retrieval()  # Reserved primary: no second request.
            self.assertEqual(client.return_value.fetch_fleet.call_count, 1)
            self.clock.current = datetime(2099, 11, 30, 19, 5, tzinfo=bell.TZ)
            bell.run_scheduled_retrieval()  # Backup retries missing machine only.
            self.assertEqual(client.return_value.fetch_fleet.call_count, 2)
            self.assertFalse(errors.called, errors.call_args_list)
            successful = frappe.get_all(bell.READINGS, filters={'asset': ['in', self.assets],
                'source_measurement_timestamp': self.endpoint, 'import_status': 'Success'}, fields=['name'])
            self.assertEqual(len(successful), 2)
            for asset in self.assets[1:]:
                self.assertEqual(frappe.db.get_value(bell.READINGS, by_asset[asset].name,
                    ['modified', 'operating_hours', 'measurement_identity']),
                    (by_asset[asset].modified, by_asset[asset].operating_hours,
                     by_asset[asset].measurement_identity))
            print('Mixed scheduler: 1 blank failed, 0 and 123.4 successful; retry: 2 successes unchanged, no duplicates.')

    def test_success_update_rejects_invalid_hours(self):
        mapping = self.settings.machine_mappings[1]
        bell._store_machine(dict(operating_hours=0, operating_hours_timestamp='2099-11-30T16:00:00Z'),
                            mapping, self.row, self.endpoint.date())
        name = frappe.db.get_value(bell.READINGS, {'asset': mapping.asset,
            'source_measurement_timestamp': self.endpoint}, 'name')
        for invalid in (None, '', 'abc', -1, float('nan'), float('inf'), True):
            with self.subTest(hours=invalid):
                doc = frappe.get_doc(bell.READINGS, name)
                doc.operating_hours = invalid
                with self.assertRaises((frappe.ValidationError, ValueError)):
                    doc.save(ignore_permissions=True)

    def test_success_insert_rejects_missing_or_invalid_measurement(self):
        for invalid in (None, '', 'abc', -1, float('nan'), float('inf'), True):
            with self.subTest(hours=invalid):
                doc = frappe.get_doc(dict(doctype=bell.READINGS, reading_key='invalid-meter-test',
                    record_title='Invalid meter test', asset=self.assets[0], site=self.row.site,
                    retrieved_at=datetime.now(), import_status='Success', operating_hours=invalid,
                    source_measurement_timestamp=self.endpoint))
                with self.assertRaises((frappe.ValidationError, ValueError)):
                    doc.insert(ignore_permissions=True)

    def test_failed_record_still_requires_identity_fields(self):
        for missing in ('reading_key', 'site', 'retrieved_at'):
            with self.subTest(missing=missing):
                values = dict(doctype=bell.READINGS, reading_key='mandatory-test',
                    record_title='Mandatory fields test', site=self.row.site,
                    retrieved_at=datetime.now(), import_status='Failed', operating_hours=None)
                values[missing] = None
                with self.assertRaises(frappe.MandatoryError):
                    frappe.get_doc(values).insert(ignore_permissions=True)


if __name__ == '__main__':
    os.chdir('/home/juan/juan-bench/sites')
    frappe.init(site='juan.isambane.co.za')
    frappe.connect()
    frappe.set_user('Administrator')
    try:
        result = unittest.main(exit=False).result
    finally:
        frappe.db.rollback()
        frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
