"""Real LAB persistence tests; all fixtures/markers/status changes are rolled back."""
from contextlib import ExitStack
from datetime import datetime
import os
import sys
from types import SimpleNamespace
import unittest
from inspect import unwrap
from unittest.mock import patch

import frappe
from engineering.controllers import bell as results
from engineering.controllers import bell_operating_hours as hours
from engineering.controllers import bell_additional as shared
from engineering.controllers import bell_import_history as history
import verify_bell_missing_hours_lab as lab


class SharedScheduleTests(lab.MissingHoursTests):
    def batch(self):
        return SimpleNamespace(raw_xml='<Fleet>shared-test</Fleet>', snapshot_timestamp=None,
            machines=[dict(pin=m.pin, serial_number=m.serial_number, equipment_id=m.equipment_id,
                operating_hours=value, operating_hours_timestamp='2099-11-30T16:00:00Z')
                for m, value in zip(self.settings.machine_mappings, [None, 0, 123.4])])

    def scheduler(self, stack, snapshot):
        def get_doc(*args, **kwargs):
            if args and isinstance(args[0], str) and args[0] == hours.SETTINGS:
                return self.settings
            return self.original_get_doc(*args, **kwargs)
        stack.enter_context(patch.object(frappe, 'get_doc', side_effect=get_doc))
        stack.enter_context(patch.object(hours, '_settings', return_value=self.settings))
        stack.enter_context(patch.object(hours, 'datetime', self.clock))
        stack.enter_context(patch.object(frappe.db, 'commit'))
        client = stack.enter_context(patch.object(hours, 'BellClient'))
        client.return_value.fetch_fleet.return_value = snapshot
        return client.return_value.fetch_fleet

    def daily_names(self):
        return [results._shift_result_context(mapping.asset, (self.row, self.endpoint.date(), 'test', None))['external_key']
                for machine, mapping in zip(self.batch().machines, self.settings.machine_mappings)]

    def test_shared_scheduler_scope_and_retry(self):
        snapshot = self.batch()
        other = next(m for m in self.original_get_doc(hours.SETTINGS).machine_mappings
                     if m.asset and frappe.db.get_value('Asset', m.asset, 'location') != self.row.site)
        snapshot.machines.append(dict(pin=other.pin, serial_number=other.serial_number,
            operating_hours=9, operating_hours_timestamp='2099-11-30T16:00:00Z'))
        untouched = frappe.get_all(results.RESULTS, filters={'asset': other.asset}, fields=['*'])
        with ExitStack() as stack:
            fetch = self.scheduler(stack, snapshot)
            self.settings.fault_codes_enabled = self.settings.fuel_consumption_enabled = 0
            stack.enter_context(patch.object(frappe, 'get_single', return_value=self.settings))
            shared.run_scheduled_syncs()
            self.assertEqual(fetch.call_count, 1)
            for name in self.daily_names():
                self.assertEqual(frappe.db.get_value(results.RESULTS, name, 'raw_xml'), snapshot.raw_xml)
            self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, 'last_sync_status'), 'Success')
            names = frappe.get_all(results.RESULTS, pluck='name', limit_page_length=0)
            shared.run_scheduled_syncs()
            self.assertEqual(fetch.call_count, 1)
            self.clock.current = datetime(2099, 11, 30, 19, 5, tzinfo=hours.TZ)
            shared.run_scheduled_syncs()
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(set(frappe.get_all(results.RESULTS, pluck='name', limit_page_length=0)), set(names))
            self.assertEqual(frappe.db.count(hours.READINGS, {'asset': ['in', self.assets],
                'source_measurement_timestamp': self.endpoint, 'import_status': 'Success'}), 2)
            self.assertEqual(frappe.get_all(results.RESULTS, filters={'asset': other.asset}, fields=['*']), untouched)

    def test_backup_updates_results_when_all_hours_already_saved(self):
        snapshot = self.batch()
        snapshot.machines[0]['operating_hours'] = 1
        with ExitStack() as stack:
            fetch = self.scheduler(stack, snapshot)
            hours.run_scheduled_retrieval()
            self.clock.current = datetime(2099, 11, 30, 19, 5, tzinfo=hours.TZ)
            hours.run_scheduled_retrieval()
            self.assertEqual(fetch.call_count, 2)
        self.assertEqual(frappe.db.count(hours.READINGS, {'source_measurement_timestamp': self.endpoint,
            'asset': ['in', self.assets]}), 3)
        self.assertIn('3 updated', frappe.db.get_single_value(hours.SETTINGS, 'last_sync_message'))

    def test_fetch_failure_sets_both_statuses_without_claiming_results_saved(self):
        successful_sync = frappe.db.get_single_value(hours.SETTINGS, 'last_successful_sync')
        reading_count=frappe.db.count(hours.READINGS)
        history_count=frappe.db.count('Bell Operating Hours Import Attempt')
        with ExitStack() as stack:
            fetch = self.scheduler(stack, self.batch())
            fetch.side_effect = RuntimeError('Injected Fleet outage')
            hours.run_scheduled_retrieval()
            self.assertEqual(fetch.call_count, 1)
        self.assertEqual(frappe.db.count(hours.READINGS),reading_count)
        self.assertEqual(frappe.db.count('Bell Operating Hours Import Attempt'),history_count)
        for field in ('last_sync_status', 'last_operating_hours_status'):
            self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, field), 'Failed')
        self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, 'last_successful_sync'), successful_sync)

    def test_ambiguous_machine_does_not_overwrite_daily_result(self):
        snapshot = self.batch()
        snapshot.machines.append(dict(snapshot.machines[0], model='Conflicting duplicate'))
        name = self.daily_names()[0]
        before = frappe.db.get_value(results.RESULTS, name, 'source_checksum')
        with ExitStack() as stack:
            self.scheduler(stack, snapshot)
            hours.run_scheduled_retrieval()
        self.assertEqual(frappe.db.get_value(results.RESULTS, name, 'source_checksum'), before)
        self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, 'last_sync_status'), 'Failed')

    def test_results_failure_preserves_hours_and_other_results(self):
        original_store = results._store_result
        def store(machine, mapping, raw_xml, **kwargs):
            outcome = original_store(machine, mapping, raw_xml, **kwargs)
            if mapping.asset == self.assets[1]:
                raise RuntimeError('Injected after Results write')
            return outcome
        before = frappe.get_doc(results.RESULTS, self.daily_names()[1]).as_dict() if frappe.db.exists(results.RESULTS, self.daily_names()[1]) else None
        with ExitStack() as stack:
            self.scheduler(stack, self.batch())
            stack.enter_context(patch.object(results, '_store_result', side_effect=store))
            hours.run_scheduled_retrieval()
        self.assertEqual(frappe.db.count(hours.READINGS, {'source_measurement_timestamp': self.endpoint,
            'asset': ['in', self.assets], 'import_status': 'Success'}), 2)
        self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, 'last_sync_status'), 'Failed')
        after = frappe.get_doc(results.RESULTS, self.daily_names()[1]).as_dict() if frappe.db.exists(results.RESULTS, self.daily_names()[1]) else None
        self.assertEqual(before, after)
        for name in (self.daily_names()[0], self.daily_names()[2]):
            self.assertEqual(frappe.db.get_value(results.RESULTS, name, 'raw_xml'), self.batch().raw_xml)

    def test_hours_failure_preserves_results_and_other_hours(self):
        original_store = history.record_attempt
        def store(machine, mapping, *args, **kwargs):
            outcome = original_store(machine, mapping, *args, **kwargs)
            if mapping.asset == self.assets[1]:
                raise RuntimeError('Injected after hours write')
            return outcome
        with ExitStack() as stack:
            self.scheduler(stack, self.batch())
            stack.enter_context(patch.object(history, 'record_attempt', side_effect=store))
            hours.run_scheduled_retrieval()
        for name in self.daily_names():
            self.assertEqual(frappe.db.get_value(results.RESULTS, name, 'raw_xml'), self.batch().raw_xml)
        self.assertEqual(frappe.db.get_single_value(hours.SETTINGS, 'last_sync_status'), 'Success')
        successful = frappe.get_all(hours.READINGS, filters={'source_measurement_timestamp': self.endpoint,
            'asset': ['in', self.assets], 'import_status': 'Success'}, pluck='asset')
        self.assertEqual(successful, [self.assets[2]])

    def test_manual_sync_now_still_upserts_results(self):
        with patch.object(results, '_settings', return_value=self.original_get_doc(hours.SETTINGS)), \
             patch.object(results, 'BellClient') as client:
            client.return_value.fetch_fleet.return_value = self.batch()
            first = unwrap(results.sync_now)()
            second = unwrap(results.sync_now)()
        self.assertTrue(first['ok'], first)
        self.assertTrue(second['ok'], second)
        self.assertEqual(second['created'], 0)
        self.assertEqual(second['updated'], 3)


if __name__ == '__main__':
    os.chdir('/home/juan/juan-bench/sites')
    frappe.init(site='juan.isambane.co.za'); frappe.connect(); frappe.set_user('Administrator')
    try:
        result = unittest.main(exit=False).result
    finally:
        frappe.db.rollback(); frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
