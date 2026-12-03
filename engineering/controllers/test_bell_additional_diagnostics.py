"""Fuel diagnostics, entirely mocked; never contact Bell or change a site."""
import json
import unittest
from contextlib import ExitStack
from datetime import datetime,timezone
from unittest.mock import Mock,patch
from zoneinfo import ZoneInfo

import frappe
from MySQLdb import OperationalError
from engineering.controllers import bell_additional as bell
from engineering.controllers import bell_operating_hours as hours
from engineering.controllers import bell_fuel_history as fuel
from engineering.controllers import bell_fuel as importer

TZ=ZoneInfo('Africa/Johannesburg')
class Clock(datetime):
    current=datetime(2026,12,3,6,5,tzinfo=TZ)
    @classmethod
    def now(cls,tz=None):return cls.current.astimezone(tz or timezone.utc)

class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        self.row=frappe._dict(name='mock-night',site='Mock LAB',enabled=1,day_of_week='Weekday',shift='Night',
            shift_start='18:00:00',shift_end='06:00:00',pull_time='06:05:00',last_fuel_run_key=None)
        self.mapping=frappe._dict(asset='MOCK-ASSET',equipment_id='MOCK-EQUIPMENT',pin='MOCK-PIN')
        self.settings=frappe._dict(enabled=1,fuel_consumption_enabled=1,fault_codes_enabled=0,
            operating_hours_schedule_enabled=1,operating_hours_schedule=[self.row],machine_mappings=[self.mapping],
            username='private-user',client_id='private-client',fuel_consumption_lookback_days=1)
        self.settings.get_password=lambda field,**kwargs: {'password':'private-password','client_secret':'private-secret'}[field]
        self.secret_message=('Lock wait timeout exceeded; password=private-password client_secret=private-secret '
            'Authorization: Bearer private-token https://private.invalid/path?secret=private-secret')
        self.error=OperationalError(1205,self.secret_message)
        self.db=Mock();self.db.sql.return_value=[(1,)];self.db.get_value.side_effect=lambda dt,name,field,**kw: frappe._dict(last_fuel_run_key=self.row.last_fuel_run_key,last_fuel_run_at=self.row.get('last_fuel_run_at')) if dt=='Bell Operating Hours Schedule' else self.row.site
        self.db.set_value.side_effect=lambda dt,name,values,**kw:self.row.update(values)
        self.logger=Mock();self.documents=[]
        def get_doc(values):
            self.documents.append(values)
            return Mock(insert=Mock(return_value=values))
        self.fetch=Mock(return_value=[(datetime(2026,12,3,4),{'FuelConsumed':'10','FuelUnits':'L'},'<MockFuel/>')])
        self.store=Mock(side_effect=self.error)
        self.status=Mock();self.machine_status=Mock()
        stack=ExitStack();self.addCleanup(stack.close)
        for obj,name,value in [(frappe,'db',self.db),(frappe,'get_single',Mock(return_value=self.settings)),
            (frappe,'get_doc',get_doc),(frappe,'logger',Mock(return_value=self.logger)),
            (importer,'claim_request',Mock()),(importer,'needs_backup',Mock(return_value=True)),
            (bell,'datetime',Clock),(bell,'_credentials',Mock(return_value='private-token')),
            (bell,'_fetch_events',self.fetch),(bell,'_save_record',self.store),(fuel,'record_attempt',self.store),
            (bell,'_set_status',self.status),(bell,'_set_machine_status',self.machine_status),
            (hours,'run_scheduled_retrieval',Mock()),
            (__import__('requests').sessions.Session,'request',Mock(side_effect=AssertionError('Network forbidden')))]:
            stack.enter_context(patch.object(obj,name,value))
        Clock.current=datetime(2026,12,3,6,5,tzinfo=TZ)

    def diagnostic(self,expected_class="OperationalError"):
        self.assertEqual(len(self.documents),1)
        payload=json.loads(self.documents[0]['error'])
        self.assertEqual(payload['database_error_code'],1205)
        self.assertEqual(payload['exception_class'],expected_class)
        self.assertIn('Lock wait timeout exceeded',payload['error'])
        self.assertIn('Traceback (most recent call last)',payload['traceback'])
        self.assertIn('run_import',payload['traceback'])
        self.assertNotIn('self.secret_message',payload['traceback'])
        text=json.dumps(self.documents)+str(self.logger.mock_calls)+str(self.machine_status.mock_calls)
        for secret in ('private-password','private-secret','private-token','private-user','private-client','private.invalid'):
            self.assertNotIn(secret,text)
        self.assertFalse(any(call.args[0]=='Bell import failure: %s' for call in self.logger.error.call_args_list))
        return payload

    def test_save_failure_logs_once_and_leaves_reserved_marker(self):
        bell.run_scheduled_syncs()
        payload=self.diagnostic()
        self.assertEqual(payload['stage'],'save_records')
        slot=payload['slots'][0]
        self.assertEqual(slot['attempt_type'],'Primary')
        self.assertEqual(slot['shift_date'],'2026-12-02')
        self.assertEqual(slot['scheduled_at_sast'],'2026-12-03T06:05:00+02:00')
        self.assertEqual(slot['run_key'],self.row.last_fuel_run_key)
        self.db.rollback.assert_called_once_with(save_point='bell_fuel_machine')
        self.assertEqual(self.db.commit.call_count,2)
        Clock.current=datetime(2026,12,3,6,10,tzinfo=TZ);bell.run_scheduled_syncs()
        self.assertEqual(self.fetch.call_count,1)
        self.assertEqual(len(self.documents),1)

    def test_explicit_backup_context_is_logged(self):
        scheduled=datetime(2026,12,3,6,5,tzinfo=TZ)
        key=f'{self.row.name}|{scheduled.isoformat()}|backup={scheduled.isoformat()}'
        result=bell._run('fuel_consumption',True,{self.row.site},[(self.row,datetime(2026,12,2).date(),key,scheduled)])
        self.assertFalse(result['ok'])
        slot=self.diagnostic()['slots'][0]
        self.assertEqual(slot['attempt_type'],'Backup')
        self.assertEqual(slot['scheduled_at_sast'],'2026-12-03T07:05:00+02:00')
        self.assertEqual(slot['run_key'],key)

    def test_machine_failure_logged_once_and_existing_failure_record_is_redacted(self):
        self.fetch.side_effect=self.error;self.store.side_effect=None;self.store.return_value={'name':'mock','status':'Failed','outcome':'created'}
        bell.run_scheduled_syncs()
        self.assertEqual(self.diagnostic()['stage'],'fetch_events')
        values=self.store.call_args.kwargs
        self.assertIn('error',values)
        for secret in ('private-password','private-secret','private-token'):
            self.assertNotIn(secret,json.dumps(values,default=str))

    def test_error_log_write_failure_uses_one_sanitized_fallback(self):
        with patch.object(frappe,'get_doc',side_effect=RuntimeError('private-password')):
            bell.run_scheduled_syncs()
        calls=[call for call in self.logger.error.call_args_list if call.args[0]=='Bell import failure: %s']
        self.assertEqual(len(calls),1)
        payload=json.loads(calls[0].args[-1])
        self.assertEqual(payload['database_error_code'],1205)
        self.assertIn('Traceback',payload['traceback'])
        self.assertNotIn('private-password',str(self.logger.error.call_args))
        self.assertIsNotNone(self.row.last_fuel_run_key)

    def test_wrapped_database_error_keeps_code_and_only_one_diagnostic(self):
        self.store.side_effect=frappe.QueryTimeoutError(self.error)
        bell.run_scheduled_syncs()
        payload=self.diagnostic('QueryTimeoutError')
        self.assertEqual(payload['exception_class'],'QueryTimeoutError')
        self.assertIn('OperationalError',payload['traceback'])

    def test_manual_failure_has_manual_context_and_no_slot(self):
        result=bell._run('fuel_consumption')
        self.assertFalse(result['ok'])
        payload=self.diagnostic()
        self.assertEqual(payload['attempt_type'],'Manual')
        self.assertEqual(payload['slots'],[])

    def test_json_escaped_password_cannot_expose_a_credential_suffix(self):
        secret='first-half"credential-tail\\é'
        self.settings.get_password=lambda field,**kw:secret
        from engineering.controllers.bell_additional_diagnostics import _redactor
        redacted=_redactor(self.settings,None)(json.dumps({'password':secret}))
        self.assertNotIn('credential-tail',redacted)
        self.store.side_effect=RuntimeError(json.dumps({'detail':'Lock wait timeout exceeded','password':secret}))
        bell.run_scheduled_syncs()
        self.assertEqual(len(self.documents),1)
        payload=json.loads(self.documents[0]['error'])
        self.assertNotIn('credential-tail',json.dumps(payload))
        self.assertNotIn('first-half',json.dumps(payload))

    def test_scheduled_machine_backoff_still_skips_recent_failure(self):
        self.mapping.fuel_consumption_status='Not Reporting'
        self.mapping.fuel_consumption_last_checked=datetime(2026,12,3,4)
        bell.run_scheduled_syncs()
        self.fetch.assert_not_called()
        self.store.assert_not_called()
        self.assertEqual(self.documents,[])
        self.assertIsNotNone(self.row.last_fuel_run_key)
