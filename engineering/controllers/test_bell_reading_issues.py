"""Outstanding issue resolution must use physical endpoints, never retrieval dates."""
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
from engineering.controllers import test_bell_operating_hours as identity
from engineering.controllers import bell_operating_hours as bell


class ReadingIssueTests(unittest.TestCase):
    setUp = identity.ScheduledIdentityTests.setUp
    store = identity.ScheduledIdentityTests.store
    def failure(self, end=None, **extra):
        self.mapping.equipment_id = 'IS532'
        self.mapping.pin = 'PIN532'
        self.schedule.site = 'Klipfontein'
        bell._record_failed_reading({}, self.mapping, self.schedule, self.day,
                                   error='Bell response has no valid finite operating-hours meter.',
                                   issue_status='No Hours')
        row = next(r for r in self.db.rows.values() if r['import_status'] == 'No Hours')
        if end is not None: row['shift_end'] = end
        row.update(extra)
        return row

    def test_retry_resolves_only_same_endpoint_and_repeated_retry_is_idempotent(self):
        issue = self.failure()
        other = dict(issue, name='different shift', reading_key='other', shift_end=datetime(2026,11,27,6))
        manual = dict(issue, name='manual without endpoint', reading_key='manual', shift='Manual',shift_end=None)
        self.db.rows[other['name']] = other
        self.db.rows[manual['name']] = manual
        self.machine['operating_hours'] = 0
        self.assertEqual(self.store(), 'created')
        saved = next(r for r in self.db.rows.values() if r['import_status']=='Success')
        self.assertEqual(issue['import_status'],'Resolved')
        self.assertEqual(issue['resolved_by'], saved['name'])
        self.assertEqual(other['import_status'],'No Hours')
        self.assertEqual(manual['import_status'],'No Hours')
        self.assertEqual(self.store(),'duplicate')
        self.assertEqual(len(self.db.rows),4)

    def test_existing_success_resolves_exact_failure(self):
        self.store()
        issue = self.failure()
        self.assertTrue(bell._successful_endpoint(self.mapping.asset,'Klipfontein',datetime(2026,11,26,18)))
        self.assertEqual(issue['import_status'],'Resolved')

    def test_resolution_uses_current_read_despite_old_snapshot(self):
        issue = self.failure()
        self.store()
        issue['import_status'] = 'No Hours'
        with patch.object(bell.frappe, 'get_all', return_value=[]) as snapshot, \
             patch.object(self.db, 'get_values', wraps=self.db.get_values) as current:
            self.assertEqual(bell._resolve_failures(self.mapping.asset,'Klipfontein',
                             datetime(2026,11,26,18)), 1)
            snapshot.assert_not_called()
            self.assertTrue(all(c.kwargs['for_update'] for c in current.call_args_list))

    def test_repeated_missing_attempt_does_not_insert_duplicate(self):
        self.failure()
        self.failure()
        self.assertEqual(len(self.db.rows),1)

    def test_wrong_site_machine_and_conflict_cannot_resolve(self):
        issue = self.failure()
        self.store()
        success = next(r for r in self.db.rows.values() if r['import_status']=='Success')
        for changes in ({'site': 'Other Site'}, {'asset': 'Other Machine'},
                        {'measurement_conflict': 1}, {'duplicate_of': 'another reading'},
                        {'operating_hours': None}):
            original = dict(success)
            issue['import_status'] = 'No Hours'
            success.update(changes)
            self.assertEqual(bell._resolve_failures(self.mapping.asset, 'Klipfontein',
                             datetime(2026,11,26,18)), 0)
            self.assertEqual(issue['import_status'], 'No Hours')
            success.clear(); success.update(original)

    def test_fleet_error_is_job_level_not_machine_failure(self):
        settings=SimpleNamespace(machine_mappings=[self.mapping])
        with patch.object(bell,'_settings',return_value=settings), \
             patch.object(bell,'_mapping_index',return_value={}), \
             patch.object(bell,'BellClient') as client, \
             patch.object(bell,'_set_retrieval_status'), patch.object(bell.frappe,'log_error') as log:
            client.return_value.fetch_fleet.side_effect=RuntimeError('Fleet unavailable')
            result=bell._pull(manual=True)
        self.assertFalse(result['ok'])
        self.assertEqual(self.db.rows,{})
        log.assert_called_once()

    def test_ambiguous_records_are_failed_not_no_hours(self):
        self.assertEqual(bell._issue_status('Bell Fleet response omitted the machine.'), 'No Hours')
        self.assertEqual(bell._issue_status('Bell Fleet response returned ambiguous machine records.'), 'Failed')
        self.assertEqual(bell._issue_status('Bell Fleet response omitted the machine or returned ambiguous machine records.'), 'Failed')
