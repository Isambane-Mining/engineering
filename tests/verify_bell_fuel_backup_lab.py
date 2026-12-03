"""Real LAB scheduler/persistence, mocked HTTP and rolled-back future fixtures."""
import os,sys,unittest
from contextlib import ExitStack
from datetime import datetime,timedelta
from unittest.mock import patch
import frappe
from MySQLdb import OperationalError
from engineering.controllers import bell_additional as bell, bell_fuel as importer, bell_fuel_history as history
from engineering.controllers import bell_operating_hours as hours
from engineering.controllers.bell_client import BellRequestBlocked
import verify_bell_fuel_history_lab as fixtures

class FuelBackupLAB(unittest.TestCase):
    setUp=fixtures.FuelHistoryLAB.setUp
    events=fixtures.FuelHistoryLAB.events

    def scheduler(self):
        self.settings.enabled=1;self.settings.fuel_consumption_enabled=1
        self.settings.fault_codes_enabled=0;self.settings.operating_hours_schedule_enabled=1
        self.row=frappe.copy_doc(self.row)
        self.row.name='fuel-backup-test-2099';self.row.docstatus=0
        self.row.db_insert()
        self.settings.operating_hours_schedule=[self.row]
        self.row.last_fuel_run_key=None;self.row.last_fuel_run_at=None
        for m in self.settings.machine_mappings:
            m.fuel_consumption_status='Reporting';m.fuel_consumption_last_checked=None
        stack=ExitStack();self.addCleanup(stack.close)
        original_sql=frappe.db.sql
        def sql(query,values=(),**kwargs):
            if ('GET_LOCK(' in query or 'RELEASE_LOCK(' in query) and values==('bell_additional_telemetry_scheduler',):return [(1,)]
            return original_sql(query,values,**kwargs)
        stack.enter_context(patch.object(frappe.db,'sql',side_effect=sql))
        stack.enter_context(patch.object(frappe,'get_single',return_value=self.settings))
        stack.enter_context(patch.object(frappe.db,'commit'))
        stack.enter_context(patch.object(bell,'datetime',self.clock))
        stack.enter_context(patch.object(hours,'run_scheduled_retrieval'))
        stack.enter_context(patch.object(bell,'_set_status'))
        stack.enter_context(patch.object(bell,'_set_machine_status'))
        self.auth=stack.enter_context(patch.object(bell,'_credentials',return_value='mock-token'))
        self.fetch=stack.enter_context(patch.object(bell,'_fetch_events'))
        self.admit=stack.enter_context(patch.object(importer,'claim_request',create=True))
        stack.enter_context(patch('requests.sessions.Session.request',side_effect=AssertionError('No real network')))

    def rows(self):
        return {r.asset:r for r in frappe.get_all(bell.FUEL_DOCTYPE,
            filters={'asset':['in',self.assets],'shift_end':self.end},fields=['*'])}

    def advance(self,hour,minute=5):
        self.clock.current=datetime(2099,11,30,hour,minute,tzinfo=hours.TZ)
        bell.run_scheduled_syncs()

    def test_partial_primary_backup_same_ids_and_no_duplicates(self):
        self.scheduler();self.fetch.side_effect=[[],self.events(0),self.events(20)]
        self.advance(18);first=self.rows();self.assertEqual(len(first),3)
        self.fetch.side_effect=None;self.fetch.return_value=self.events(10)
        self.advance(19);after=self.rows();self.assertEqual(self.fetch.call_count,4)
        for asset in self.assets:
            self.assertEqual(first[asset].name,after[asset].name);self.assertEqual(after[asset].import_status,'Success')
            attempts=frappe.get_doc(bell.FUEL_DOCTYPE,after[asset].name).import_history
            self.assertEqual([a.attempt_type for a in attempts],['Primary','Backup'] if asset==self.assets[0] else ['Primary'])
        self.assertEqual(after[self.assets[1]].fuel_consumed,0)
        self.advance(19,10);self.advance(20,5);self.assertEqual(self.fetch.call_count,4)

    def test_failed_primary_recovers_despite_not_reporting_backoff(self):
        self.scheduler();original=history.record_attempt
        def fail(*args,**kwargs):
            if not kwargs.get('error'):raise OperationalError(1205,'Synthetic future 2099 import timeout')
            return original(*args,**kwargs)
        self.fetch.return_value=self.events(12)
        with patch.object(history,'record_attempt',side_effect=fail):self.advance(18)
        first=self.rows();self.assertTrue(all(r.import_status=='Failed' for r in first.values()))
        for m in self.settings.machine_mappings:
            m.fuel_consumption_status='Not Reporting';m.fuel_consumption_last_checked=datetime(2099,11,30,16,5)
        self.advance(19)
        for asset,row in self.rows().items():
            self.assertEqual(row.name,first[asset].name);self.assertEqual(row.import_status,'Success')
            self.assertEqual([a.outcome for a in frappe.get_doc(bell.FUEL_DOCTYPE,row.name).import_history],['Failed','Success'])
        self.assertEqual(self.fetch.call_count,6)

    def test_all_success_skips_backup_without_authentication(self):
        self.scheduler();self.fetch.return_value=self.events(0)
        self.advance(18);self.advance(19)
        self.assertEqual(self.fetch.call_count,3);self.assertEqual(self.auth.call_count,1);self.assertEqual(self.admit.call_count,1)

    def test_cooldown_keeps_backup_eligible_and_no_extra_history(self):
        self.scheduler();self.fetch.return_value=[];self.advance(18)
        primary=self.row.last_fuel_run_key;stamp=self.row.last_fuel_run_at
        self.admit.side_effect=BellRequestBlocked('Cooldown',retry_at=self.clock.current.timestamp()+3900)
        self.advance(19)
        self.assertEqual(self.row.last_fuel_run_key,primary);self.assertEqual(self.row.last_fuel_run_at,stamp)
        self.assertEqual(frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_fuel_run_key'),primary)
        self.assertEqual(self.fetch.call_count,3);self.assertEqual(self.auth.call_count,1)
        self.admit.side_effect=None;self.fetch.return_value=self.events(0);self.advance(19,10)
        self.assertIn('|backup=',self.row.last_fuel_run_key)
        self.assertTrue(all(r.import_status=='Success' for r in self.rows().values()))
        for row in self.rows().values():self.assertEqual(len(frappe.get_doc(bell.FUEL_DOCTYPE,row.name).import_history),2)

    def test_missing_backup_runs_only_once(self):
        self.scheduler();self.fetch.return_value=[]
        for hour in (18,19,20,21):self.advance(hour)
        self.assertEqual(self.fetch.call_count,6)
        for row in self.rows().values():
            self.assertEqual(row.import_status,'No Fuel Reading');self.assertIsNone(row.fuel_consumed)
            self.assertEqual(len(frappe.get_doc(bell.FUEL_DOCTYPE,row.name).import_history),2)

    def test_real_redis_admission_enforces_300_seconds_and_manual_timer(self):
        from engineering.controllers import bell_manual as manual
        from uuid import uuid4
        state={}
        timer='bell_fuel_backup_test_'+uuid4().hex
        key=frappe.cache.make_key(timer)
        self.addCleanup(lambda:frappe.cache.delete(key))
        with patch.object(importer,'FUEL_TIMER',timer), patch.object(manual,'_read',side_effect=lambda:state), \
             patch.object(manual,'_clean',side_effect=lambda state,now:state), \
             patch.object(manual,'current_reservation',return_value=None), patch.object(manual,'_now',return_value=1000) as clock:
            importer.claim_request()
            clock.return_value=1299
            with self.assertRaises(BellRequestBlocked) as blocked:importer.claim_request()
            self.assertEqual(blocked.exception.retry_at,1300)
            clock.return_value=1300;importer.claim_request()
            self.assertEqual(float(frappe.cache.get(key)),1600)
            clock.return_value=1600;state.update(retry_at=1700)
            with self.assertRaises(BellRequestBlocked) as blocked:importer.claim_request()
            self.assertEqual(blocked.exception.retry_at,1700)
            self.assertEqual(float(frappe.cache.get(key)),1600)
            state.update(token='other-user')
            with self.assertRaises(BellRequestBlocked) as blocked:importer.claim_request()
            self.assertTrue(blocked.exception.in_progress)
            # A manual Fuel execution owns its already-reserved button timer.
            with patch.object(manual,'current_reservation',return_value={'token':'other-user'}):
                importer.claim_request()
            self.assertEqual(float(frappe.cache.get(key)),1900)

    def test_concurrent_fuel_admission_reserves_only_one_batch(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from uuid import uuid4
        from engineering.controllers import bell_manual as manual
        timer='bell_fuel_backup_test_'+uuid4().hex
        key=frappe.cache.make_key(timer);barrier=Barrier(6)
        self.addCleanup(lambda:frappe.cache.delete(key))
        def attempt(_):
            frappe.init(site='juan.isambane.co.za')
            try:
                barrier.wait()
                try:importer.claim_request();return 'reserved'
                except BellRequestBlocked:return 'blocked'
            finally:frappe.destroy()
        with patch.object(importer,'FUEL_TIMER',timer),patch.object(manual,'_read',return_value={}), \
             patch.object(manual,'_now',return_value=1000),ThreadPoolExecutor(max_workers=6) as pool:
            results=list(pool.map(attempt,range(6)))
        self.assertEqual(results.count('reserved'),1);self.assertEqual(results.count('blocked'),5)
        self.assertEqual(float(frappe.cache.get(key)),1300)

    def test_night_and_sunday_keep_original_shift_end(self):
        self.scheduler()
        for category,shift,pull,end in [('Weekday','Night',datetime(2099,12,1,6,5),datetime(2099,12,1,6)),
                                      ('Sunday','Day',datetime(2099,11,29,14),datetime(2099,11,29,14))]:
            row=next(r for r in self.original_get_doc(bell.SETTINGS).operating_hours_schedule if r.site==self.row.site and r.day_of_week==category and r.shift==shift)
            self.settings.operating_hours_schedule=[row];row.last_fuel_run_key=None
            primary=bell._due_fuel_schedules(self.settings,pull.replace(tzinfo=hours.TZ))[0]
            row.last_fuel_run_key=primary[2]
            backup=bell._due_fuel_schedules(self.settings,(pull+timedelta(hours=1)).replace(tzinfo=hours.TZ))[0]
            self.assertIn('|backup=',backup[2]);self.assertEqual(primary[1:2],backup[1:2])
            self.assertEqual(primary[3],backup[3]);self.assertEqual(importer.bell_fuel_end(row,backup[1]),end)

if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites');frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        with patch.object(frappe.db,'commit'):result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
