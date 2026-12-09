import unittest

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from engineering.controllers import (
    engineering_legals_attachments as attachments,
)

from engineering.templates.pages import (
    engineering_legals_sup as portal,
)


class AttachmentTransitionTests(unittest.TestCase):

    def setUp(self):
        self.user = "supplier@example.invalid"
        self.url = "/private/files/test.pdf"
        self.source = "TEMP-FILE"

        self.doc = SimpleNamespace(
            doctype="Engineering Legals supplier Portal Draft",
            name="OWN-DRAFT",
            attach_paper=self.url,
            flags=SimpleNamespace(
                legals_verified_attachment=(self.url, self.source)
            ),
        )

        self.row = SimpleNamespace(
            owner=self.user,
            file_url=self.url,
            is_private=1,
            is_folder=0,
            attached_to_doctype=None,
            attached_to_name=None,
            attached_to_field=None,
        )

        self.parent = SimpleNamespace(
            attach_paper=self.url,
            docstatus=0,
        )

        self.fake = MagicMock()
        self.fake.session.user = self.user
        self.fake.PermissionError = frappe.PermissionError
        self.fake.has_permission.return_value = True

        self.alias = None
        self.other_reference = None

        def get_value(doctype, filters, fields, **kwargs):
            if filters == self.doc.name:
                return self.parent

            if doctype == "File":
                return self.alias

            return self.other_reference

        self.fake.db.get_value.side_effect = get_value

        self.p1 = patch.object(
            attachments, "frappe", self.fake
        )

        self.p2 = patch.object(
            attachments,
            "_supplier_protected_legals_doctypes",
            return_value=[
                "Engineering Legals",
                self.doc.doctype,
            ],
        )

        self.p1.start()
        self.p2.start()

        self.addCleanup(self.p1.stop)
        self.addCleanup(self.p2.stop)

    def allowed(self):
        return attachments._can_finish_owned_unattached_linkage(
            self.doc, self.row, self.source, self.url
        )

    def test_own_validated_temporary_file(self):
        self.assertTrue(self.allowed())

    def test_other_supplier_file_denied(self):
        self.row.owner = "another@example.invalid"
        self.assertFalse(self.allowed())

    def test_public_file_denied(self):
        self.row.is_private = 0
        self.assertFalse(self.allowed())

    def test_already_linked_file_denied(self):
        self.row.attached_to_name = "OTHER-DRAFT"
        self.assertFalse(self.allowed())

    def test_unvalidated_source_denied(self):
        self.doc.flags.legals_verified_attachment = None
        self.assertFalse(self.allowed())

    def test_different_source_denied(self):
        self.doc.flags.legals_verified_attachment = (
            self.url, "OTHER-FILE"
        )
        self.assertFalse(self.allowed())

    def test_changed_parent_url_denied(self):
        self.parent.attach_paper = "/private/files/other.pdf"
        self.assertFalse(self.allowed())

    def test_parent_write_denied(self):
        self.fake.has_permission.return_value = False
        self.assertFalse(self.allowed())

    def test_other_parent_reference_denied(self):
        self.other_reference = "OTHER-DRAFT"
        self.assertFalse(self.allowed())

    def test_file_alias_denied(self):
        self.alias = "OTHER-FILE"
        self.assertFalse(self.allowed())

    def test_non_draft_parent_denied(self):
        self.parent.docstatus = 1
        self.assertFalse(self.allowed())

    def test_folder_denied(self):
        self.row.is_folder = 1
        self.assertFalse(self.allowed())


class PortalTransactionTests(unittest.TestCase):

    def test_failed_update_rolls_back(self):
        fake = MagicMock()
        doc = MagicMock()

        doc.save.side_effect = frappe.PermissionError(
            "Attachment denied"
        )

        with patch.object(portal, "frappe", fake):
            with self.assertRaises(frappe.PermissionError):
                portal._save_portal_draft(doc, "OWN-DRAFT")

        fake.db.rollback.assert_called_once_with()
        doc.save.assert_called_once_with(ignore_permissions=True)

    def test_failed_insert_rolls_back(self):
        fake = MagicMock()
        doc = MagicMock()

        doc.insert.side_effect = frappe.PermissionError(
            "Attachment denied"
        )

        with patch.object(portal, "frappe", fake):
            with self.assertRaises(frappe.PermissionError):
                portal._save_portal_draft(doc, None)

        fake.db.rollback.assert_called_once_with()

    def test_successful_save_does_not_roll_back(self):
        fake = MagicMock()
        doc = MagicMock()

        with patch.object(portal, "frappe", fake):
            portal._save_portal_draft(doc, "OWN-DRAFT")

        doc.save.assert_called_once_with(ignore_permissions=True)
        fake.db.rollback.assert_not_called()


if __name__ == "__main__":
    unittest.main()
