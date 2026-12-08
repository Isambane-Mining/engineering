import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from engineering.templates.pages import (
    engineering_legals_list as portal,
)


class TestSupplierTransfer(unittest.TestCase):

    def setUp(self):
        self.user = "supplier@example.invalid"

        self.draft = MagicMock()
        self.draft.name = "TEST-DRAFT"
        self.draft.doctype = (
            "Engineering Legals supplier Portal Draft"
        )
        self.draft.portal_user = self.user
        self.draft.sent_to_erp = 0
        self.draft.attach_paper = "/private/files/test.pdf"

        self.erp = MagicMock()
        self.erp.name = "TEST-LEGAL"
        self.erp.doctype = "Engineering Legals"
        self.erp.attach_paper = self.draft.attach_paper

        self.file = MagicMock()
        self.file.file_url = self.draft.attach_paper
        self.file.is_private = 1
        self.file.is_remote_file = False
        self.file.exists_on_disk.return_value = True
        self.file.create_attachment_copy.return_value = self.file

        self.db = MagicMock()

    def execute_transfer(self):
        with (
            patch.object(
                frappe.local, "session",
                SimpleNamespace(user=self.user),
                create=True,
            ),
            patch.object(
                frappe.local, "form_dict",
                {"names": '["TEST-DRAFT"]'},
                create=True,
            ),
            patch.object(
                frappe, "get_roles",
                return_value=["Supplier"]
            ),
            patch.object(frappe, "db", self.db),
            patch.object(
                frappe, "get_doc",
                side_effect=[
                    self.draft, self.erp, self.file
                ],
            ),
            patch.object(portal, "authorize_capture"),
            patch.object(
                frappe.utils, "now",
                return_value="2026-12-07 12:00:00"
            ),
            patch.object(
                portal, "_",
                side_effect=lambda message: message
            ),
            patch.object(
                frappe, "throw",
                side_effect=frappe.ValidationError
            ),
        ):
            return portal.send_engineering_legals()

    def test_attachment_copy(self):
        self.db.get_value.side_effect = [
            0, "TEST-FILE"
        ]
        self.db.exists.side_effect = [False, True, True]

        result = self.execute_transfer()

        self.assertTrue(result["ok"])

        self.file.check_permission.assert_called_once_with(
            "read"
        )

        self.file.create_attachment_copy.assert_called_once_with(
            attached_to_doctype="Engineering Legals",
            attached_to_name="TEST-LEGAL",
            attached_to_field="attach_paper",
            ignore_permissions=True,
        )

        self.db.commit.assert_called_once()

        self.assertTrue(
            self.db.get_value.call_args_list[0]
            .kwargs["for_update"]
        )

    def test_public_source_rejected(self):
        self.file.is_private = 0
        self.db.get_value.side_effect = [0, "TEST-FILE"]

        with self.assertRaises(frappe.ValidationError):
            self.execute_transfer()

        self.erp.insert.assert_not_called()
        self.file.create_attachment_copy.assert_not_called()
        self.draft.db_set.assert_not_called()
        self.db.commit.assert_not_called()

    def test_public_url_rejected(self):
        self.draft.attach_paper = "/files/public.pdf"
        self.file.file_url = self.draft.attach_paper
        self.db.get_value.side_effect = [0, "TEST-FILE"]

        with self.assertRaises(frappe.ValidationError):
            self.execute_transfer()

        self.erp.insert.assert_not_called()
        self.db.commit.assert_not_called()

    def test_destination_privacy_required(self):
        self.db.get_value.side_effect = [0, "TEST-FILE"]
        self.db.exists.side_effect = [False, True, False]

        with self.assertRaises(frappe.ValidationError):
            self.execute_transfer()

        filters = self.db.exists.call_args.args[1]
        self.assertEqual(filters["is_private"], 1)

        self.draft.db_set.assert_not_called()
        self.db.commit.assert_not_called()

    def test_existing_linkage_not_duplicated(self):
        self.db.get_value.side_effect = [
            0, "TEST-FILE"
        ]
        self.db.exists.return_value = True

        self.execute_transfer()

        self.file.create_attachment_copy.assert_not_called()
        self.db.commit.assert_called_once()

    def test_missing_source_rejected(self):
        self.db.get_value.side_effect = [0, None]

        with self.assertRaises(frappe.ValidationError):
            self.execute_transfer()

        self.erp.insert.assert_not_called()
        self.db.commit.assert_not_called()

    def test_copy_failure_does_not_commit(self):
        self.db.get_value.side_effect = [
            0, "TEST-FILE"
        ]
        self.db.exists.return_value = False

        self.file.create_attachment_copy.side_effect = (
            frappe.ValidationError
        )

        with self.assertRaises(frappe.ValidationError):
            self.execute_transfer()

        self.db.commit.assert_not_called()
        self.draft.db_set.assert_not_called()

    def test_already_sent_draft_skipped(self):
        self.db.get_value.return_value = 1

        result = self.execute_transfer()

        self.assertEqual(result["sent"], [])
        self.erp.insert.assert_not_called()
        self.db.commit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
