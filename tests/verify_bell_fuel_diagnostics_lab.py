"""LAB real Error Log persistence; Bell/network/save error mocked, writes rolled back."""
import json,os,sys,unittest
from contextlib import ExitStack
from datetime import datetime
from unittest.mock import patch
import frappe
from MySQLdb import OperationalError
from engineering.controllers import bell_additional as bell
from engineering.controllers import bell_operating_hours as hours
from engineering.controllers import bell_fuel_history as fuel
from engineering.controllers import bell_fuel as importer
import verify_bell_missing_hours_lab as fixtures

class FuelDiagnosticsLAB(unittest.TestCase):
    def setUp(self):
        fixtures.MissingHoursTests.setUp(self)
        self.settings.enabled=1;self.settings.fuel_consumption_enabled=1
        self.settings.fault_codes_enabled=0;self.settings.operating_hours_schedule_enabled=1
        self.settings.machine_mappings=self.settings.machine_mappings[:1]
        self.row.last_fuel_run_key=None
        self.mapping=self.settings.machine_mappings[0]

    def test_error_code_traceback_and_reserved_primary_logged_once(self):
        existing_logs=set(frappe.get_all('Error Log',filters={'method':'Bell Additional Import Failure'},pluck='name'))
        def cleanup_logs():
            # Error Log uses MyISAM, so rollback cannot remove its fixtures.
            for row in frappe.get_all('Error Log',filters={'method':'Bell Additional Import Failure'},fields=['name','error']):
                if row.name in existing_logs:continue
                data=json.loads(row.error)
                if any(slot.get('run_key','').startswith(self.row.name+'|2099-11-30') for slot in data.get('slots',[])):
                    frappe.db.delete('Error Log',{'name':row.name})
        self.addCleanup(cleanup_logs)
        before=len(existing_logs)
        original=frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_fuel_run_key')
        # Do not use actual credentials even for sanitization in this test.
        self.settings.username='DIAGNOSTIC-USER';self.settings.client_id='DIAGNOSTIC-CLIENT'
        self.settings.get_password=lambda field,**kw:'DIAGNOSTIC-SECRET'
        error=OperationalError(1205,'Lock wait timeout exceeded; password=DIAGNOSTIC-SECRET Authorization: Bearer DIAGNOSTIC-TOKEN')
        original_sql=frappe.db.sql
        def sql(query,*args,**kwargs):
            if 'GET_LOCK(' in query or 'RELEASE_LOCK(' in query:return [(1,)]
            return original_sql(query,*args,**kwargs)
        with ExitStack() as stack:
            stack.enter_context(patch.object(importer,'claim_request'))
            stack.enter_context(patch.object(frappe.db,'sql',side_effect=sql))
            stack.enter_context(patch.object(frappe,'get_single',return_value=self.settings))
            stack.enter_context(patch.object(frappe.db,'commit'))
            stack.enter_context(patch.object(bell,'datetime',self.clock))
            stack.enter_context(patch.object(bell,'_credentials',return_value='DIAGNOSTIC-TOKEN'))
            stack.enter_context(patch.object(bell,'_set_machine_status'))
            stack.enter_context(patch.object(bell,'_set_status'))
            fetch=stack.enter_context(patch.object(bell,'_fetch_events',return_value=[(datetime(2099,11,30,16),{'FuelConsumed':'10','FuelUnits':'L'},'<MockFuel/>')]))
            original_record=fuel.record_attempt
            def record(*args,**kwargs):
                if not kwargs.get('error'):raise error
                return original_record(*args,**kwargs)
            stack.enter_context(patch.object(fuel,'record_attempt',side_effect=record))
            stack.enter_context(patch.object(hours,'run_scheduled_retrieval'))
            stack.enter_context(patch('requests.sessions.Session.request',side_effect=AssertionError('No network allowed')))
            bell.run_scheduled_syncs()
            marker=frappe.db.get_value('Bell Operating Hours Schedule',self.row.name,'last_fuel_run_key')
            self.assertNotEqual(marker,original)
            self.row.last_fuel_run_key=marker  # Emulate a fresh settings read on next check.
            self.clock.current=datetime(2099,11,30,18,10,tzinfo=hours.TZ)
            bell.run_scheduled_syncs()
            self.assertEqual(fetch.call_count,1)
        self.assertEqual(frappe.db.count('Error Log',{'method':'Bell Additional Import Failure'}),before+1)
        stored=frappe.get_all('Error Log',filters={'method':'Bell Additional Import Failure'},fields=['error'],order_by='creation desc',limit_page_length=1)[0].error
        data=json.loads(stored)
        self.assertEqual(data['database_error_code'],1205)
        self.assertIn('Traceback (most recent call last)',data['traceback'])
        self.assertIn('run_import',data['traceback'])
        self.assertEqual(data['stage'],'save_records')
        self.assertEqual(data['slots'][0]['run_key'],marker)
        self.assertEqual(data['slots'][0]['attempt_type'],'Primary')
        self.assertEqual(data['slots'][0]['scheduled_at_sast'],'2099-11-30T18:05:00+02:00')
        self.assertNotIn('DIAGNOSTIC-SECRET',stored);self.assertNotIn('DIAGNOSTIC-TOKEN',stored)
        print('PASS LAB: one Error Log with code 1205, stack and Primary slot; marker retained; no second Fuel request.')

if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites');frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
