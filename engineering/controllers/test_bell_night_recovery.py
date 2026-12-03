"""Night endpoints are fixed by the shift, independent of worker start time."""
import copy
import unittest
from contextlib import nullcontext
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch
import frappe
from engineering.controllers import bell_operating_hours as bell
from engineering.controllers import test_bell_operating_hours_backup as backup


class NightRecoveryTests(unittest.TestCase):
    setUp = backup.BackupTests.setUp
    get_all = backup.BackupTests.get_all

    def configure(self):
        self.row.shift='Night';self.row.shift_start='18:00:00'
        self.row.shift_end='06:00:00';self.row.pull_time='06:05:00'
        self.day=date(2026,11,30)
        self.db.schedules=[self.row]
        self.db.set_value=self.set_value
        self.db.commit=Mock()
        self.mapping.equipment_id='IS532'
        self.machine.update(operating_hours=0,operating_hours_timestamp='2026-12-01T04:00:00Z',
                            operating_hours_timestamp_raw='2026-12-01T04:00:00Z',operating_hours_raw='0.00')

    def set_value(self, doctype, filters, values, **kwargs):
        if doctype=='Bell Operating Hours Schedule':
            if isinstance(filters,str) or self.row.last_run_key==filters.get('last_run_key'):
                self.row.update(values)
        else:
            for r in self.db.rows.values():
                if self.db.matches(r,filters):r.update(values)

    def run_at(self,hour,minute,snapshot=None,error=None):
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):
                return datetime(2026,12,1,hour,minute,tzinfo=bell.TZ)
        clock=Clock
        self.settings.save=Mock()
        original=self.db.get_doc
        with patch.object(bell,'datetime',clock),patch.object(bell.frappe,'cache') as cache, \
             patch.object(bell.frappe,'get_doc',side_effect=lambda *a,**kw:self.settings if a[0]==bell.SETTINGS else original(*a)), \
             patch.object(bell,'BellClient') as client:
            cache.lock.side_effect=lambda *a,**kw:nullcontext()
            client.return_value.fetch_fleet.side_effect=error
            client.return_value.fetch_fleet.return_value=snapshot or SimpleNamespace(machines=[self.machine],snapshot_timestamp=None)
            result=bell.run_scheduled_retrieval()
            return result,client.return_value.fetch_fleet.call_count

    def test_late_primary_keeps_november_night_and_accepts_zero(self):
        self.configure()
        result,calls=self.run_at(6,42)
        self.assertEqual(calls,1)
        saved=next(iter(self.db.rows.values()))
        self.assertEqual(saved['import_status'],'Success')
        self.assertEqual(saved['operating_hours'],0)
        self.assertEqual(saved['shift_date'],date(2026,11,30))
        self.assertEqual(saved['source_measurement_timestamp'],datetime(2026,12,1,6))
        self.assertTrue(saved['name'].endswith('Night (06:00)'))
        self.assertEqual(self.run_at(6,43)[1],0)

    def test_missing_primary_then_backup_resolves_same_endpoint(self):
        self.configure()
        self.machine['operating_hours']=None
        self.run_at(6,15)
        issue=next(iter(self.db.rows.values()))
        self.assertEqual(issue['shift_end'],datetime(2026,12,1,6))
        original_name = issue['name']
        self.machine['operating_hours']=0
        self.run_at(7,16)
        self.assertEqual(len(self.db.rows), 1)
        saved = next(iter(self.db.rows.values()))
        self.assertEqual(saved['name'], original_name)
        self.assertEqual(saved['import_status'], 'Success')
        self.assertEqual(saved['operating_hours'], 0)
        self.assertEqual(saved['source_measurement_timestamp'], datetime(2026,12,1,6))
        self.assertEqual(len(saved['import_history']), 2)
        self.assertEqual(self.run_at(7,17)[1],0)
        self.assertEqual(self.run_at(7,50)[1],0)
        self.assertEqual(bell._sync_scheduled_results.call_count,2)

    def test_both_missing_leave_blank_and_preserve_each_raw_measurement(self):
        self.configure()
        self.machine.update(operating_hours=123.4,operating_hours_timestamp='2026-11-30T22:00:00Z',
                            operating_hours_timestamp_raw='2026-11-30T22:00:00.000Z',operating_hours_raw='123.40')
        self.run_at(6,15)
        self.machine.update(operating_hours=456.7,operating_hours_raw='456.70')
        self.run_at(7,16)
        issue=next(r for r in self.db.rows.values() if r['import_status']=='No Hours')
        self.assertIsNone(issue['operating_hours'])
        self.assertIsNone(issue['source_measurement_timestamp'])
        history = issue['import_history']
        self.assertEqual(len(history), 2)
        self.assertEqual(issue['shift_end'], datetime(2026,12,1,6))
        self.assertIn('123.40', repr(history[0]))
        self.assertIn('456.70', repr(history[1]))
        for attempt in history:
            self.assertIn('2026-11-30T22:00:00.000Z', repr(attempt))
        self.assertEqual(len(self.db.rows),1)

    def test_cooldown_does_not_consume_backup_and_late_retry_runs(self):
        self.configure()
        self.machine['operating_hours']=None
        self.run_at(6,15)
        primary=self.row.last_run_key
        self.run_at(7,6,error=bell.BellRequestBlocked('cooldown',retry_at=1234))
        self.assertEqual(self.row.last_run_key,primary)
        self.machine['operating_hours']=0
        self.assertEqual(self.run_at(7,42)[1],1)
        self.assertEqual(sum(r['import_status']=='Success' for r in self.db.rows.values()),1)

    def test_backup_runs_when_primary_was_never_started(self):
        self.configure()
        self.assertEqual(self.run_at(7,42)[1],1)
        saved=next(iter(self.db.rows.values()))
        self.assertEqual(saved['source_measurement_timestamp'],datetime(2026,12,1,6))
        self.assertIn('|backup=',self.row.last_run_key)

    def test_old_backup_stops_when_next_site_primary_is_due(self):
        self.configure()
        day=frappe._dict(dict(self.row,name='day',shift='Day',shift_start='06:00:00',
                             shift_end='18:00:00',pull_time='18:05:00'))
        self.settings.operating_hours_schedule.append(day)
        before=bell._due_schedules(self.settings,datetime(2026,12,1,18,4,tzinfo=bell.TZ))
        self.assertEqual([entry[0].name for entry in before],[self.row.name])
        after=bell._due_schedules(self.settings,datetime(2026,12,1,18,5,tzinfo=bell.TZ))
        self.assertEqual([entry[0].name for entry in after],['day'])

    def test_active_pull_rejection_does_not_consume_primary(self):
        self.configure()
        result,_=self.run_at(6,15,error=bell.BellRequestBlocked('Busy',in_progress=True))
        self.assertTrue(result['blocked'])
        self.assertIsNone(self.row.last_run_key)
        self.assertEqual(self.db.rows,{})
        self.assertEqual(self.run_at(6,42)[1],1)

    def test_current_marker_read_prevents_stale_caller_erasing_completed_attempt(self):
        self.configure()
        current=copy.deepcopy(self.settings)
        current.operating_hours_schedule[0].last_run_key=bell._primary_run_key(
            self.row,datetime(2026,12,1,6,5,tzinfo=bell.TZ))
        class Clock(datetime):
            @classmethod
            def now(cls,tz=None):return datetime(2026,12,1,6,15,tzinfo=bell.TZ)
        with patch.object(bell,'datetime',Clock), \
             patch.object(bell.frappe,'get_doc',side_effect=[self.settings,current]) as read, \
             patch.object(bell.frappe,'cache') as cache, patch.object(bell,'_pull') as pull:
            cache.lock.side_effect=lambda *a,**kw:nullcontext()
            bell.run_scheduled_retrieval()
        self.assertTrue(read.call_args.kwargs['for_update'])
        pull.assert_not_called()
        self.assertIn('2026-12-01T06:05:00',current.operating_hours_schedule[0].last_run_key)
