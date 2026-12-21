from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from engineering.engineering.report.down_time import downtime_verification as report


class TestDownTimeClassification(TestCase):
    def setUp(self):
        self.scope = dict(report_date="2026-05-08", site="Uitgevallen", shift="",
                          department="Engineering", breakdown_name="BD-1")
        self.doc = SimpleNamespace(
            name="BD-1", location="Uitgevallen", downtime_type="Breakdown",
            docstatus=0, modified="2026-05-08 11:03:00", failure_classification="Cooling",
            ai_classification_audit=None, ai_classification_correction_reason=None,
            check_permission=Mock(), save=Mock(),
        )
        self.enterContext(patch.object(report, "_", side_effect=lambda message: message))
        def reject(message, exc=report.frappe.ValidationError):
            raise exc(message)
        self.enterContext(patch.object(report.frappe, "throw", side_effect=reject))
        self.enterContext(patch.object(report, "get_scope",
            return_value=("2026-05-08", "Uitgevallen", "", "All Shifts")))
        self.permission = self.enterContext(patch.object(report, "check_verification_permission"))
        self.required = self.enterContext(patch.object(report, "get_required_records",
            return_value={"BD-1": {"breakdown_docname": "BD-1"}}))
        self.get_doc = self.enterContext(patch.object(report.frappe, "get_doc", return_value=self.doc))
        self.lookup = self.enterContext(patch.object(report.frappe, "get_list", return_value=["Hydraulic"]))
        self.db = self.enterContext(patch.object(report.frappe, "db", Mock()))

    def update(self, **kwargs):
        return report.update_breakdown_classification(
            **{**self.scope, "classification": "Hydraulic", "expected_modified": self.doc.modified, **kwargs}
        )

    def test_save_updates_only_the_target_record_with_normal_permissions(self):
        result = self.update()
        self.assertEqual(result["classification"], "Hydraulic")
        self.permission.assert_called_once_with("Engineering", "Uitgevallen")
        self.get_doc.assert_called_once_with("Plant Breakdown or Maintenance", "BD-1", for_update=True)
        self.doc.check_permission.assert_called_once_with("write")
        self.doc.save.assert_called_once_with()
        self.assertIsNone(self.doc.ai_classification_correction_reason)
        self.db.set_value.assert_not_called()

    def test_maintenance_and_out_of_scope_fail_before_save(self):
        self.doc.downtime_type = "Planned Maintenance"
        with self.assertRaisesRegex(report.frappe.ValidationError, "only applies to Breakdown"):
            self.update()
        self.required.return_value = {}
        with self.assertRaises(report.frappe.PermissionError):
            self.update()
        self.doc.save.assert_not_called()

    def test_write_permission_and_concurrent_changes_are_enforced(self):
        self.doc.check_permission.side_effect = report.frappe.PermissionError
        with self.assertRaises(report.frappe.PermissionError):
            self.update()
        self.doc.check_permission.side_effect = None
        with self.assertRaises(report.frappe.TimestampMismatchError):
            self.update(expected_modified="stale")
        self.doc.save.assert_not_called()

    def test_audited_change_requires_a_new_reason(self):
        self.doc.ai_classification_audit = "audit"
        self.db.get_value.return_value = "Finalised"
        self.doc.ai_classification_correction_reason = "Old reason"
        self.assertTrue(report.get_breakdown_classification_edit(**self.scope)["requires_reason"])
        for bad_reason in ("", "Old reason"):
            with self.assertRaisesRegex(report.frappe.ValidationError, "new Classification Correction Reason"):
                self.update(correction_reason=bad_reason)
        self.doc.save.assert_not_called()
        self.update(correction_reason="Verified against the mechanic's log")
        self.assertEqual(self.doc.ai_classification_correction_reason, "Verified against the mechanic's log")
        self.doc.save.assert_called_once_with()

    def test_unavailable_classification_is_not_saved(self):
        self.lookup.return_value = []
        with self.assertRaisesRegex(report.frappe.ValidationError, "available Failure Classification"):
            self.update()
        self.doc.save.assert_not_called()
