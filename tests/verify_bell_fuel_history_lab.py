"""LAB Fuel persistence and real importer tests; no Bell HTTP, all fixture writes rolled back."""
import json,os,sys,unittest
from contextlib import ExitStack
from datetime import date,datetime,timezone
from unittest.mock import patch
import frappe
from engineering.controllers import bell_additional as bell
from engineering.controllers import bell_fuel_history as fuel
import verify_bell_missing_hours_lab as fixtures

class FuelHistoryLAB(unittest.TestCase):
    def setUp(self):
        fixtures.MissingHoursTests.setUp(self)
        self.mapping=self.settings.machine_mappings[0]
        self.day=date(2099,11,30)
        self.end=datetime(2099,11,30,18)
        existing=set(frappe.get_all('Error Log',filters={'method':'Bell Additional Import Failure'},pluck='name'))
        def cleanup():
            for log in frappe.get_all('Error Log',filters={'method':'Bell Additional Import Failure'},fields=['name','error']):
                if log.name not in existing and '2099-' in log.error:frappe.db.delete('Error Log',{'name':log.name})
        self.addCleanup(cleanup)

    def events(self,value=10,stamp=datetime(2099,11,30,16)):
        return [(stamp,{'FuelConsumed':value,'FuelUnits':'litre'},'<MockFuel/>')]

    def attempt(self,events,job,error=None):
        return fuel.record_attempt(self.mapping,self.row,self.day,events,'Primary',job,error=error)

    def test_missing_to_zero_success_same_id_and_stale_does_not_downgrade(self):
        a=self.attempt(self.events(12,datetime(2099,11,29,22)),'missing')
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,a['name'])
        self.assertEqual(parent.import_status,'No Fuel Reading');self.assertIsNone(parent.fuel_consumed)
        self.assertIsNone(parent.measurement_timestamp)
        self.assertEqual(parent.import_history[0].returned_litres,'12')
        b=self.attempt(self.events(0),'recover')
        self.assertEqual(a['name'],b['name'])
        self.attempt(self.events(99,datetime(2099,11,29,22)),'later-stale')
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,a['name'])
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.fuel_consumed,0)
        self.assertEqual(parent.measurement_timestamp,self.end)
        self.assertEqual(len(parent.import_history),3)
        self.assertEqual(parent.import_history[-1].outcome,'No Fuel Reading')

    def test_failed_to_success_and_job_deduplication_and_different_shifts(self):
        a=self.attempt([],'failed','Injected redacted import error')
        self.assertEqual(a['status'],'Failed')
        b=self.attempt(self.events(12),'recover')
        self.assertEqual(a['name'],b['name'])
        self.attempt(self.events(12),'recover')
        self.assertEqual(len(frappe.get_doc(bell.FUEL_DOCTYPE,a['name']).import_history),2)
        self.day=date(2099,12,1)
        other=self.attempt([],'other')
        self.assertNotEqual(a['name'],other['name'])
        self.assertEqual(other['status'],'No Fuel Reading')

    def test_existing_exact_success_fills_blank_canonical_parent_even_on_empty_pull(self):
        first=self.attempt([],'initial-missing')
        legacy=frappe.get_doc(dict(doctype=bell.FUEL_DOCTYPE,external_key='fuel-second-legacy-fixture',
            record_title='Second exact legacy fuel fixture',**bell._identity(self.mapping),site=self.row.site,
            import_status='Success',fuel_consumed=7,fuel_units='litre',measurement_timestamp=self.end,
            retrieved_at=datetime.now())).insert(ignore_permissions=True)
        result=self.attempt([],'empty-after-legacy')
        self.assertEqual(result['name'],first['name'])
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,first['name'])
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.fuel_consumed,7)
        self.assertEqual(frappe.db.get_value(bell.FUEL_DOCTYPE,legacy.name,'superseded_by'),parent.name)
        self.assertEqual(len(parent.import_history),3)

    def test_conflicting_legacy_successes_are_not_superseded_or_overwritten(self):
        names=[]
        for i,value in enumerate((50,70)):
            doc=frappe.get_doc(dict(doctype=bell.FUEL_DOCTYPE,external_key='fuel-conflict-'+str(i),
                record_title='Fuel conflict fixture '+str(i),**bell._identity(self.mapping),site=self.row.site,
                import_status='Success',fuel_consumed=value,fuel_units='litre',measurement_timestamp=self.end,
                retrieved_at=datetime.now())).insert(ignore_permissions=True)
            names.append(doc.name)
        with self.assertRaises(frappe.ValidationError):self.attempt([],'conflict')
        for name,value in zip(names,(50,70)):
            row=frappe.get_doc(bell.FUEL_DOCTYPE,name)
            self.assertEqual(row.import_status,'Success');self.assertEqual(row.fuel_consumed,value)
            self.assertFalse(row.superseded_by)

    def test_exact_legacy_success_reused_and_history_is_readonly(self):
        machine=dict(bell._identity(self.mapping),external_key='fuel-history-legacy-fixture',
            record_title='Fuel history legacy fixture',site=self.row.site,import_status='Success',
            fuel_consumed=10,fuel_units='litre',measurement_timestamp=self.end,retrieved_at=datetime.now())
        legacy=frappe.get_doc(dict(doctype=bell.FUEL_DOCTYPE,**machine)).insert(ignore_permissions=True)
        result=self.attempt(self.events(10),'adopt')
        self.assertEqual(result['name'],legacy.name)
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,legacy.name)
        self.assertEqual(len(parent.import_history),2)
        parent=frappe.get_doc(json.loads(parent.as_json()));parent.save(ignore_permissions=True)
        parent.flags.bell_import_history_write=True
        parent.import_history[0].reason='tampered'
        with self.assertRaises(frappe.ValidationError):parent.save(ignore_permissions=True)
        child=frappe.get_doc('Bell Fuel Import Attempt',parent.import_history[0].name)
        child.reason='tampered'
        with self.assertRaises(frappe.ValidationError):child.save(ignore_permissions=True)

    def test_failed_import_recovers_and_does_not_block_other_machines(self):
        from MySQLdb import OperationalError
        original=fuel.record_attempt
        def record(*args,**kwargs):
            if args[0].asset==self.mapping.asset and not kwargs.get('error'):
                raise OperationalError(1205,'Injected lock wait timeout')
            return original(*args,**kwargs)
        with patch.object(fuel,'record_attempt',side_effect=record):
            result=self.importer([self.events(10),self.events(0),self.events(25)],'database-error')
        self.assertFalse(result['ok']);self.assertEqual(result['machines'],2)
        row=frappe.db.get_value(bell.FUEL_DOCTYPE,dict(asset=self.mapping.asset,shift_end=self.end),['name','import_status'],as_dict=True)
        self.assertEqual(row.import_status,'Failed')
        self.importer([self.events(0),self.events(0),self.events(25)],'after-error')
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,row.name)
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.fuel_consumed,0)
        self.assertEqual([a.outcome for a in parent.import_history],['Failed','Success'])
        self.assertEqual(frappe.db.count(bell.FUEL_DOCTYPE,dict(asset=self.mapping.asset,shift_end=self.end)),1)

    def test_later_shift_pull_recovers_exact_earlier_endpoint(self):
        self.settings.machine_mappings=self.settings.machine_mappings[:1]
        night=next(r for r in self.original_get_doc(bell.SETTINGS).operating_hours_schedule
                   if r.site==self.row.site and r.day_of_week=='Weekday' and r.shift=='Night')
        previous=fuel.record_attempt(self.mapping,night,date(2099,11,29),[],'Primary','night-missing')
        self.importer([self.events(65,datetime(2099,11,30,4))],'later-day')
        parent=frappe.get_doc(bell.FUEL_DOCTYPE,previous['name'])
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.fuel_consumed,65)
        self.assertEqual(parent.measurement_timestamp,datetime(2099,11,30,6))
        day=frappe.db.get_value(bell.FUEL_DOCTYPE,dict(asset=self.mapping.asset,shift_end=self.end),'import_status')
        self.assertEqual(day,'No Fuel Reading')

    def importer(self,responses,job):
        from engineering.controllers import bell_fuel
        self.settings.enabled=1;self.settings.fuel_consumption_enabled=1
        scheduled=datetime(2099,11,30,18,5,tzinfo=bell.ZoneInfo('Africa/Johannesburg'))
        entries=[(self.row,self.day,job,scheduled)]
        with ExitStack() as stack:
            stack.enter_context(patch.object(bell_fuel,'claim_request'))
            stack.enter_context(patch.object(frappe,'get_single',return_value=self.settings))
            stack.enter_context(patch.object(bell,'_credentials',return_value='mock-token'))
            stack.enter_context(patch.object(bell,'_fetch_events',side_effect=responses))
            stack.enter_context(patch.object(bell,'_set_machine_status'))
            stack.enter_context(patch.object(bell,'_set_status'))
            stack.enter_context(patch('requests.sessions.Session.request',side_effect=AssertionError('Network forbidden')))
            return bell._run('fuel_consumption',True,{self.row.site},entries)

    def test_importer_preserves_midnight_and_recovers_missing_on_later_job(self):
        self.settings.machine_mappings=self.settings.machine_mappings[:1]
        first=self.importer([self.events(25,datetime(2099,11,29,22))],'first')
        rows=frappe.get_all(bell.FUEL_DOCTYPE,filters={'asset':self.mapping.asset,'expected_identity':['is','set']},fields=['name','import_status','fuel_consumed'])
        row=next(r for r in rows if '2099' in r.name)
        self.assertEqual(row.import_status,'No Fuel Reading')
        raw=frappe.get_all(bell.FUEL_DOCTYPE,filters={'asset':self.mapping.asset,'measurement_timestamp':datetime(2099,11,30)},fields=['name','period_unverified','shift','shift_date'])
        self.assertEqual(len(raw),1);self.assertTrue(raw[0].period_unverified)
        self.assertIsNone(raw[0].shift_date);self.assertEqual(raw[0].shift,'Manual')
        self.importer([self.events(0)],'later')
        self.assertEqual(frappe.db.get_value(bell.FUEL_DOCTYPE,row.name,'import_status'),'Success')
        self.assertEqual(frappe.db.get_value(bell.FUEL_DOCTYPE,row.name,'fuel_consumed'),0)
        self.importer([self.events(0)],'later')
        self.assertEqual(len(frappe.get_doc(bell.FUEL_DOCTYPE,row.name).import_history),2)

if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites');frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        with patch.object(frappe.db,'commit'):result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
