import unittest

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from frappe.exceptions import PermissionError

from engineering.controllers import (
    engineering_legals_attachments as attachments
)


ERP = "Engineering Legals"
DRAFT = "Engineering Legals supplier Portal Draft"
URL = "/private/files/synthetic-attachment.pdf"


class TestInternalAttachmentAccess(unittest.TestCase):

    def setUp(self):

        self.frappe = MagicMock()
        self.frappe.session.user = "engineering@example.invalid"

        self.frappe.get_roles.return_value = [
            "Engineering User"
        ]

        self.frappe.has_permission.return_value = True
        self.frappe.db.get_value.return_value = URL

        self.doc = SimpleNamespace(doctype=ERP)

        self.file = MagicMock()
        self.file.attached_to_doctype = ERP
        self.file.attached_to_name = "Synthetic ERP record"
        self.file.attached_to_field = "attach_paper"
        self.file.file_url = URL
        self.file.is_private = 1
        self.file.is_folder = 0

        self.file.is_downloadable.return_value = True

        self.file.check_permission.side_effect = (
            PermissionError("General File read denied")
        )

        patcher = patch.object(
            attachments, "frappe", self.frappe
        )

        patcher.start()
        self.addCleanup(patcher.stop)

    def authorize(self):

        return attachments._check_legals_attachment_read(
            self.doc, self.file, URL
        )

    def assert_denied(self):

        with self.assertRaises(PermissionError):
            self.authorize()

        self.file.check_permission.assert_called_once_with(
            "read"
        )

    def test_internal_user_can_reuse_authorized_erp_attachment(self):

        self.authorize()

        self.frappe.has_permission.assert_called_once_with(
            ERP,
            ptype="read",
            doc="Synthetic ERP record",
            user="engineering@example.invalid",
            ignore_share_permissions=True,
        )

        self.file.is_downloadable.assert_called_once_with()

        self.file.check_permission.assert_not_called()

    def test_supplier_cannot_use_internal_exception(self):

        self.frappe.get_roles.return_value = [
            "Engineering User", "Supplier"
        ]

        self.assert_denied()

        self.file.is_downloadable.assert_not_called()

    def test_guest_cannot_use_internal_exception(self):

        self.frappe.session.user = "Guest"

        self.assert_denied()

        self.file.is_downloadable.assert_not_called()

    def test_supplier_draft_destination_cannot_use_exception(self):

        self.doc.doctype = DRAFT

        self.assert_denied()

        self.frappe.has_permission.assert_not_called()

    def test_supplier_draft_source_cannot_use_exception(self):

        self.file.attached_to_doctype = DRAFT

        self.assert_denied()

        self.frappe.has_permission.assert_not_called()

    def test_invalid_file_metadata_cannot_use_exception(self):

        cases = [
            ("is_private", 0),
            ("is_folder", 1),
            ("attached_to_name", None),
            ("attached_to_field", "other_attachment"),
            ("file_url", "/private/files/different.pdf"),
        ]

        for field, value in cases:

            with self.subTest(field=field):

                original = getattr(self.file, field)
                setattr(self.file, field, value)

                self.file.check_permission.reset_mock()

                self.assert_denied()

                setattr(self.file, field, original)

        self.frappe.has_permission.assert_not_called()

    def test_missing_or_mismatched_source_parent_is_denied(self):

        for parent_url in (None, "/private/files/other.pdf"):

            with self.subTest(parent_url=parent_url):

                self.frappe.db.get_value.return_value = parent_url
                self.file.check_permission.reset_mock()

                self.assert_denied()

        self.file.is_downloadable.assert_not_called()

    def test_unauthorized_erp_parent_is_denied(self):

        self.frappe.has_permission.return_value = False

        self.assert_denied()

        self.file.is_downloadable.assert_not_called()

    def test_native_download_denial_is_not_bypassed(self):

        self.file.is_downloadable.return_value = False

        self.assert_denied()

        self.file.is_downloadable.assert_called_once_with()

    def test_existing_general_file_permission_path_is_preserved(self):

        self.file.attached_to_doctype = None
        self.file.attached_to_name = None
        self.file.attached_to_field = None

        self.file.check_permission.side_effect = None

        self.authorize()

        self.file.check_permission.assert_called_once_with(
            "read"
        )

        self.frappe.has_permission.assert_not_called()


if __name__ == "__main__":
    unittest.main()
