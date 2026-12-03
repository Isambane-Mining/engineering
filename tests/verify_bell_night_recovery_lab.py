"""LAB scheduler persistence tests with mock Fleet responses and rolled-back writes."""
from contextlib import ExitStack
from datetime import datetime
import os
import sys
import unittest
from unittest.mock import patch
import frappe
from engineering.controllers import bell_operating_hours as hours
from engineering.controllers import bell as results
from engineering.controllers.bell_client import BellRequestBlocked, FleetSnapshot
import verify_bell_missing_hours_lab as fixtures


class NightRecoveryLAB(unittest.TestCase):
    def setUp(self):
        fixtures.MissingHoursTests.setUp(self)
        self.row=next(r for r in self.original_get_doc(hours.SETTINGS).operating_hours_schedule
                      if r.site=='Klipfontein' and r.day_of_week=='Weekday' and r.shift=='Night')
        self.row.last_run_key=None
        self.settings.operating_hours_schedule=[self.row]
        self.settings.machine_mappings=self.settings.machine_mappings[:1]
        self.expected=datetime(2099,12,1,6)
        self.machine=dict(pin=self.settings.machine_mappings[0].pin,
            serial_number=self.settings.machine_mappings[0].serial_number,
            operating_hours=0,operating_hours_raw='0.00',
            operating_hours_timestamp='2099-12-01T04:00:00Z',
            operating_hours_timestamp_raw='2099-12-01T04:00:00.000Z')
        self.stack=ExitStack();self.addCleanup(self.stack.close)
        def get_doc(*args,**kwargs):
            if args and args[0]==hours.SETTINGS:return self.settings
            return self.original_get_doc(*args,**kwargs)
        self.stack.enter_context(patch.object(frappe,'get_doc',side_effect=get_doc))
        self.stack.enter_context(patch.object(hours,'_settings',return_value=self.settings))
        self.stack.enter_context(patch.object(frappe.db,'commit'))
        self.stack.enter_context(patch.object(hours,'datetime',fixtures.SchedulerClock))
        self.fetch=self.stack.enter_context(patch.object(hours,'BellClient')).return_value.fetch_fleet
        self.save_results=self.stack.enter_context(patch.object(results,'_save_scheduled_results',wraps=results._save_scheduled_results))

    def run_at(self,hour,minute):
        fixtures.SchedulerClock.current=datetime(2099,12,1,hour,minute,tzinfo=hours.TZ)
        self.fetch.return_value=FleetSnapshot(machines=[dict(self.machine)],snapshot_timestamp=None,raw_xml='<Fleet>night-test</Fleet>')
        return hours.run_scheduled_retrieval()

    def rows(self):
        return frappe.get_all(hours.READINGS,filters={'asset':self.assets[0],'shift_end':self.expected},fields=['*'])

    def test_late_primary_saves_zero_once_with_night_start_date(self):
        result=self.run_at(6,42)
        self.assertEqual(result['created'],1)
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(self.save_results.call_count,1)
        self.assertTrue(result['results']['ok'])
        saved=self.rows()[0]
        self.assertEqual(saved.import_status,'Success');self.assertEqual(saved.operating_hours,0)
        self.assertEqual(saved.source_measurement_timestamp,self.expected)
        self.assertEqual(str(saved.shift_date),'2099-11-30')
        self.assertEqual(saved.name,f'{self.assets[0]} - 30-11-2099 - Night (06:00)')
        self.run_at(6,43)
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(len(self.rows()),1)

    def test_backup_after_missing_primary_resolves_exact_issue(self):
        self.machine['operating_hours']=None
        self.run_at(6,15)
        issue=self.rows()[0]
        self.assertEqual(issue.import_status,'No Hours')
        self.machine['operating_hours']=0
        result=self.run_at(7,16)
        self.assertEqual(result['created'],1)
        self.assertEqual(self.fetch.call_count,2);self.assertEqual(self.save_results.call_count,2)
        resolved=frappe.get_doc(hours.READINGS,issue.name)
        self.assertEqual(resolved.import_status,'Success')
        self.assertEqual(resolved.operating_hours,0)
        self.assertEqual(len(resolved.import_history),2)
        self.run_at(7,17)
        self.assertEqual(self.fetch.call_count,2);self.assertEqual(len(self.rows()),1)

    def test_both_attempts_missing_have_blank_hours_and_both_diagnostics(self):
        self.machine.update(operating_hours=12.3,operating_hours_raw='12.30',
            operating_hours_timestamp='2099-11-30T22:00:00Z',
            operating_hours_timestamp_raw='2099-11-30T22:00:00.000Z')
        self.run_at(6,15)
        self.machine.update(operating_hours=45.6,operating_hours_raw='45.60')
        self.run_at(7,16)
        rows=self.rows();self.assertEqual(len(rows),1)
        self.assertEqual(rows[0].import_status,'No Hours')
        self.assertIsNone(rows[0].operating_hours);self.assertIsNone(rows[0].source_measurement_timestamp)
        history=frappe.get_doc(hours.READINGS,rows[0].name).import_history
        self.assertEqual([a.returned_meter for a in history],['12.30','45.60'])
        self.assertEqual([a.attempt_type for a in history],['Primary','Backup'])
        self.assertTrue(all(a.raw_timestamp=='2099-11-30T22:00:00.000Z' for a in history))
        self.assertEqual(rows[0].shift_end,self.expected)
        self.assertEqual(self.fetch.call_count,2);self.assertEqual(self.save_results.call_count,2)

    def test_cooldown_does_not_consume_backup_slot(self):
        self.machine['operating_hours']=None
        self.run_at(6,15);marker=self.row.last_run_key
        stamp=frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_run_at')
        self.fetch.side_effect=BellRequestBlocked('Fleet cooldown',retry_at=1234)
        blocked=self.run_at(7,6)
        self.assertTrue(blocked['blocked'])
        self.assertEqual(frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_run_key'),marker)
        self.assertEqual(frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_run_at'),stamp)
        self.fetch.side_effect=None;self.machine['operating_hours']=0
        self.run_at(7,42)
        self.assertEqual(sum(r.import_status=='Success' for r in self.rows()),1)
        self.assertEqual(len(self.rows()),1)
        self.assertEqual(self.save_results.call_count,2)


if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
