"""LAB-only persistence regression; upstream never called and all fixtures rolled back."""
import os
import sys
import unittest
from datetime import timedelta
from unittest.mock import patch
import frappe
from engineering.controllers import bell_operating_hours as hours
import verify_bell_missing_hours_lab as fixtures


class ReadingIssuesLAB(unittest.TestCase):
    setUp = fixtures.MissingHoursTests.setUp

    def issue(self, day=None, manual=False):
        hours._record_failed_reading({}, self.settings.machine_mappings[0],
            None if manual else self.row, None if manual else day or self.endpoint.date(),
            manual=manual, error='Bell response has no valid finite operating-hours meter.')

    def test_retry_resolves_exact_shift_and_zero_with_history_intact(self):
        self.issue()
        self.issue(self.endpoint.date()+timedelta(days=1))
        self.issue(manual=True)
        before=frappe.get_all(hours.READINGS,filters={'asset':self.assets[0], 'import_status':'No Hours'},fields=['*'])
        expected=next(r for r in before if r.shift_end==self.endpoint)
        machine=dict(operating_hours=0,operating_hours_timestamp='2099-11-30T16:00:00Z')
        self.assertEqual(hours._store_machine(machine,self.settings.machine_mappings[0],self.row,self.endpoint.date()),'created')
        self.assertEqual(hours._store_machine(machine,self.settings.machine_mappings[0],self.row,self.endpoint.date()),'duplicate')
        issue=frappe.get_doc(hours.READINGS,expected.name)
        self.assertEqual(issue.import_status,'Resolved')
        self.assertEqual(frappe.get_doc(hours.READINGS,issue.resolved_by).operating_hours,0)
        self.assertTrue(issue.resolved_at)
        self.assertEqual(issue.import_error_details,expected.import_error_details)
        for other in before:
            if other.name!=expected.name:
                self.assertEqual(frappe.db.get_value(hours.READINGS,other.name,'import_status'),'No Hours')
        self.assertEqual(frappe.db.count(hours.READINGS,{'asset':self.assets[0],
            'source_measurement_timestamp':self.endpoint,'import_status':'Success'}),1)

    def test_existing_success_and_manual_reconciliation_are_idempotent(self):
        machine=dict(operating_hours=123.4,operating_hours_timestamp='2099-11-30T16:00:00Z')
        hours._store_machine(machine,self.settings.machine_mappings[0],self.row,self.endpoint.date())
        self.issue()
        self.assertTrue(hours._successful_endpoint(self.assets[0],self.row.site,self.endpoint))
        rows=frappe.get_all(hours.READINGS,filters={'asset':self.assets[0],'shift_end':self.endpoint},fields=['name','import_status','resolved_by'])
        self.assertEqual(sum(r.import_status=='Resolved' for r in rows),1)
        self.assertEqual(hours._resolve_failures(self.assets[0],self.row.site,self.endpoint),0)
        self.assertEqual(rows,frappe.get_all(hours.READINGS,filters={'asset':self.assets[0],'shift_end':self.endpoint},fields=['name','import_status','resolved_by']))

    def test_repeated_missing_attempt_is_one_outstanding_issue(self):
        self.issue();self.issue()
        self.assertEqual(frappe.db.count(hours.READINGS,{'asset':self.assets[0],
            'shift_end':self.endpoint,'import_status':'No Hours'}),1)


if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        with patch.object(frappe.db,'commit'):
            result=unittest.main(exit=False).result
    finally:
        frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
