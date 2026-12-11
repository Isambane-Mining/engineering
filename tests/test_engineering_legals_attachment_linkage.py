import unittest

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from engineering.controllers import (
    engineering_legals_attachments as helper
)


class AttachmentRejected(Exception):
    pass


from frappe.exceptions import PermissionError as _LinkagePermissionError
from unittest.mock import patch as _linkage_patch


class TestCentralAttachmentLinkage(unittest.TestCase):

    def setUp(self):
        self.url = "/private/files/test.pdf"
        self.user = "engineering.test@example.invalid"

        patcher = patch.object(helper, "frappe")
        self.frappe = patcher.start()
        self.addCleanup(patcher.stop)

        translator = patch.object(
            helper, "_", side_effect=lambda value: value
        )
        translator.start()
        self.addCleanup(translator.stop)

        self.frappe.session.user = self.user
        self.frappe.throw.side_effect = AttachmentRejected

        self.db = self.frappe.db
        self.db.exists.return_value = False

        self.doc = MagicMock()
        self.doc.doctype = "Engineering Legals"
        self.doc.name = "LEGALS-TEST"
        self.doc.attach_paper = self.url
        self.doc.flags.legals_verified_attachment = (
            self.url, "FILE-TEST"
        )
        self.doc.get.return_value = None

        self.row = SimpleNamespace(
            file_url=self.url,
            is_private=1,
            is_folder=0,
            owner=self.user,
            attached_to_doctype=None,
            attached_to_name=None,
            attached_to_field=None,
        )

        self.source = MagicMock()
        self.source.name = "FILE-TEST"
        self.source.file_url = self.url
        self.source.is_private = 1
        self.source.is_remote_file = False
        self.source.exists_on_disk.return_value = True

        self.source.create_attachment_copy.return_value = (
            SimpleNamespace(
                name="FILE-COPY",
                file_url=self.url,
                is_private=1
            )
        )

        self.frappe.get_doc.return_value = self.source

        self.db.get_value.side_effect = [
            self.row, None, "FILE-TEST"
        ]

    def run_linkage(self):
        helper.frappe.PermissionError = _LinkagePermissionError
        helper.ensure_private_attachment_linkage(self.doc)

    def assert_no_changes(self):
        self.db.set_value.assert_not_called()
        self.source.create_attachment_copy.assert_not_called()

    def test_existing_private_linkage(self):
        self.db.get_value.side_effect = [
            self.row,
            SimpleNamespace(name="EXISTING", is_private=1)
        ]
        self.run_linkage()
        self.assert_no_changes()

    def test_reuse_owned_unattached_file(self):
        self.run_linkage()

        self.db.set_value.assert_called_once_with(
            "File", "FILE-TEST",
            {
                "attached_to_doctype": self.doc.doctype,
                "attached_to_name": self.doc.name,
                "attached_to_field": "attach_paper",
            }
        )

        self.source.create_attachment_copy.assert_not_called()

    def test_reuse_owned_temporary_attachment(self):
        self.doc.get.return_value = "new-legals-test"
        self.row.attached_to_doctype = self.doc.doctype
        self.row.attached_to_name = "new-legals-test"
        self.row.attached_to_field = "attach_paper"

        self.run_linkage()

        self.db.set_value.assert_called_once()
        self.source.create_attachment_copy.assert_not_called()

    def test_shared_attachment_preserves_original(self):
        self.row.attached_to_doctype = self.doc.doctype
        self.row.attached_to_name = "OTHER-DOCUMENT"
        self.row.attached_to_field = "attach_paper"

        self.run_linkage()

        self.db.set_value.assert_not_called()

        self.source.create_attachment_copy.assert_called_once_with(
            attached_to_doctype=self.doc.doctype,
            attached_to_name=self.doc.name,
            attached_to_field="attach_paper",
            ignore_permissions=True,
        )

    def test_supplier_draft_linkage(self):
        self.doc.doctype = (
            "Engineering Legals supplier Portal Draft"
        )

        self.run_linkage()

        self.db.set_value.assert_called_once_with(
            "File", "FILE-TEST",
            {
                "attached_to_doctype": self.doc.doctype,
                "attached_to_name": self.doc.name,
                "attached_to_field": "attach_paper",
            }
        )

    def test_unauthorized_attachment_rejected(self):
        with _linkage_patch.object(
            helper,
            "_can_finish_owned_unattached_linkage",
            return_value=False,
        ) as finish:
            self.source.check_permission.side_effect = (
                _LinkagePermissionError("Access denied")
            )

            with self.assertRaises(_LinkagePermissionError):
                self.run_linkage()

            self.assert_no_changes()
            finish.assert_called_once()

    def test_public_source_rejected(self):
        self.row.is_private = 0

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_existing_public_linkage_rejected(self):
        self.db.get_value.side_effect = [
            self.row,
            SimpleNamespace(name="PUBLIC", is_private=0)
        ]

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_missing_physical_file_rejected(self):
        self.source.exists_on_disk.return_value = False

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_remote_file_rejected(self):
        self.source.is_remote_file = True

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_changed_attachment_rejected(self):
        self.doc.attach_paper = "/private/files/other.pdf"

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_missing_source_record_rejected(self):
        self.db.get_value.side_effect = [None]

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()

    def test_unverified_linkage_rejected(self):
        self.db.get_value.side_effect = [
            self.row, None, None
        ]

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

    def test_copy_with_different_url_rejected(self):
        self.row.attached_to_name = "OTHER-DOCUMENT"

        self.source.create_attachment_copy.return_value.file_url = (
            "/private/files/duplicate.pdf"
        )

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.db.set_value.assert_not_called()

    def test_copy_with_public_flag_rejected(self):
        self.row.attached_to_name = "OTHER-DOCUMENT"

        self.source.create_attachment_copy.return_value.is_private = 0

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.db.set_value.assert_not_called()

    def test_unchanged_historical_attachment_not_modified(self):
        self.doc.flags.legals_verified_attachment = None

        self.run_linkage()

        self.db.get_value.assert_not_called()
        self.assert_no_changes()


    def test_saved_document_rejected_before_native_relink(self):
        setattr(self.doc, "__temporary_name", "SAVED-DOCUMENT")
        self.db.exists.return_value = True

        with self.assertRaises(AttachmentRejected):
            helper.validate_private_attachment(self.doc)

        self.db.sql.assert_not_called()
        self.assert_no_changes()

    def test_foreign_temporary_attachment_rejected(self):
        setattr(self.doc, "__temporary_name", "TEMP-DOCUMENT")

        self.db.sql.return_value = [
            SimpleNamespace(
                owner="another.user@example.invalid",
                is_private=1,
                is_folder=0,
            )
        ]

        with self.assertRaises(AttachmentRejected):
            helper.validate_temporary_attachment(self.doc)

        self.assert_no_changes()

    def test_public_temporary_attachment_rejected(self):
        setattr(self.doc, "__temporary_name", "TEMP-DOCUMENT")

        self.db.sql.return_value = [
            SimpleNamespace(
                owner=self.user,
                is_private=0,
                is_folder=0,
            )
        ]

        with self.assertRaises(AttachmentRejected):
            helper.validate_temporary_attachment(self.doc)

        self.assert_no_changes()

    def test_temporary_folder_rejected(self):
        setattr(self.doc, "__temporary_name", "TEMP-DOCUMENT")

        self.db.sql.return_value = [
            SimpleNamespace(
                owner=self.user,
                is_private=1,
                is_folder=1,
            )
        ]

        with self.assertRaises(AttachmentRejected):
            helper.validate_temporary_attachment(self.doc)

        self.assert_no_changes()

    def test_owned_private_temporary_attachment_allowed(self):
        setattr(self.doc, "__temporary_name", "TEMP-DOCUMENT")

        self.db.sql.return_value = [
            SimpleNamespace(
                owner=self.user,
                is_private=1,
                is_folder=0,
            )
        ]

        helper.validate_temporary_attachment(self.doc)

        self.db.sql.assert_called_once()
        self.frappe.throw.assert_not_called()
        self.assert_no_changes()

    def test_no_temporary_name_requires_no_lookup(self):
        helper.validate_temporary_attachment(self.doc)

        self.db.exists.assert_not_called()
        self.db.sql.assert_not_called()

    def test_invalid_temporary_name_rejected(self):
        setattr(self.doc, "__temporary_name", ["INVALID"])

        with self.assertRaises(AttachmentRejected):
            helper.validate_temporary_attachment(self.doc)

        self.db.sql.assert_not_called()
        self.assert_no_changes()

    def test_saved_document_attachment_cannot_be_moved(self):
        self.doc.get.return_value = "SAVED-DOCUMENT"

        self.row.attached_to_doctype = self.doc.doctype
        self.row.attached_to_name = "SAVED-DOCUMENT"
        self.row.attached_to_field = "attach_paper"

        self.db.exists.return_value = True

        with self.assertRaises(AttachmentRejected):
            self.run_linkage()

        self.assert_no_changes()


if __name__ == "__main__":
    unittest.main()
