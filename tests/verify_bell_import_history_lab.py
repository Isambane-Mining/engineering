"""LAB only, real child persistence, no Bell HTTP and no retained fixture writes."""
import os,sys,unittest
from datetime import date,datetime
from unittest.mock import patch
import frappe
from engineering.controllers import bell_import_history as history,bell_operating_hours as hours
import verify_bell_missing_hours_lab as fixture

class ImportHistoryLAB(unittest.TestCase):
    def setUp(self):
        fixture.MissingHoursTests.setUp(self)
        self.mapping=self.settings.machine_mappings[0]
        self.day=date(2099,12,1)
        self.row=next(r for r in self.original_get_doc(hours.SETTINGS).operating_hours_schedule
                      if r.site==self.row.site and r.day_of_week=='Weekday' and r.shift=='Night')

    def attempt(self,kind,job,meter=123,stamp='2099-12-01T16:00:00Z'):
        return history.record_attempt(dict(operating_hours=meter,operating_hours_raw=str(meter) if meter is not None else None,
            operating_hours_timestamp=stamp,operating_hours_timestamp_raw=stamp),self.mapping,self.row,self.day,kind,job)

    def test_primary_backup_and_recovery_keep_same_id_and_history(self):
        a=self.attempt('Primary','p')
        self.attempt('Backup','b',124)
        parent=frappe.get_doc(hours.READINGS,a['name'])
        self.assertEqual(parent.import_status,'No Hours');self.assertIsNone(parent.operating_hours)
        self.assertIsNone(parent.source_measurement_timestamp);self.assertEqual(len(parent.import_history),2)
        self.assertEqual([r.attempt_type for r in parent.import_history],['Primary','Backup'])
        c=self.attempt('Manual','m',0,'2099-12-02T04:00:00Z')
        self.assertEqual(a['name'],c['name'])
        parent=frappe.get_doc(hours.READINGS,a['name'])
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.operating_hours,0)
        self.assertEqual(parent.source_measurement_timestamp,datetime(2099,12,2,6))
        self.assertEqual(len(parent.import_history),3)
        self.attempt('Backup','stale-again',900)
        parent=frappe.get_doc(hours.READINGS,a['name'])
        self.assertEqual(parent.import_status,'Success');self.assertEqual(parent.operating_hours,0)
        self.assertEqual(parent.import_history[-1].outcome,'No Hours')
        self.assertEqual(frappe.db.count(hours.READINGS,{'site':self.row.site,'asset':self.mapping.asset,'shift_end':datetime(2099,12,2,6)}),1)
        self.assertIn(a['name'],history.get_active_names())

    def test_same_job_and_other_shift(self):
        first=self.attempt('Primary','same',None)
        self.attempt('Primary','same',None)
        self.assertEqual(len(frappe.get_doc(hours.READINGS,first['name']).import_history),1)
        self.day=date(2099,12,2)
        other=self.attempt('Primary','same',None)
        self.assertNotEqual(first['name'],other['name'])

    def test_legacy_issue_id_and_details_survive(self):
        hours._record_failed_reading({},self.mapping,self.row,self.day,error='Bell response has no valid finite operating-hours meter.',attempt_type='primary')
        old=frappe.get_all(hours.READINGS,filters={'asset':self.mapping.asset,'shift_end':datetime(2099,12,2,6)},fields=['name','import_error_details'])[0]
        saved=self.attempt('Backup','recover',0,'2099-12-02T04:00:00Z')
        self.assertEqual(saved['name'],old.name)
        parent=frappe.get_doc(hours.READINGS,old.name)
        self.assertEqual(parent.import_status,'Success')
        self.assertEqual(parent.import_error_details,old.import_error_details)
        self.assertEqual(len(parent.import_history),2)

    def test_exact_legacy_rows_fold_lazily_and_manual_unknown_stays_separate(self):
        import uuid
        endpoint=datetime(2099,12,2,6)
        rows=[]
        for label,end in [('first',endpoint),('second',endpoint),('manual',None)]:
            doc=frappe.get_doc(dict(doctype=hours.READINGS,reading_key=uuid.uuid4().hex,
                record_title='History legacy '+label,site=self.row.site,asset=self.mapping.asset,
                retrieved_at=datetime.now(),shift_end=end,import_status='No Hours',
                operating_hours=None,import_failed=1,import_error_details=label+' original diagnostics'))
            doc.insert(ignore_permissions=True)
            rows.append(doc.name)
        saved=self.attempt('Backup','fold-exact',0,'2099-12-02T04:00:00Z')
        self.assertIn(saved['name'],rows[:2])
        parent=frappe.get_doc(hours.READINGS,saved['name'])
        self.assertEqual(len(parent.import_history),3)
        self.attempt('Backup','fold-exact',0,'2099-12-02T04:00:00Z')
        self.assertEqual(len(frappe.get_doc(hours.READINGS,saved['name']).import_history),3)
        active=history.get_active_names()
        self.assertEqual(sum(name in active for name in rows[:2]),1)
        self.assertIn(rows[2],active)
        self.assertEqual(frappe.db.get_value(hours.READINGS,rows[2],'import_status'),'No Hours')
        for name in rows:self.assertTrue(frappe.db.exists(hours.READINGS,name))

    def test_history_cannot_be_edited_by_normal_document_save(self):
        saved=self.attempt('Primary','readonly')
        parent=frappe.get_doc(hours.READINGS,saved['name'])
        # An unchanged browser JSON roundtrip must remain saveable.
        parent=frappe.get_doc(__import__('json').loads(parent.as_json()))
        parent.save(ignore_permissions=True)
        parent.flags.bell_import_history_write=True  # A JSON-supplied boolean is not importer authorization.
        parent.import_history[0].reason='tampered'
        with self.assertRaises(frappe.ValidationError):parent.save(ignore_permissions=True)

if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites');frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        with patch.object(frappe.db,'commit'):result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
