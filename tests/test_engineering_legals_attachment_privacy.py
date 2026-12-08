import unittest
from unittest.mock import MagicMock, patch
from contextlib import ExitStack

import frappe

from engineering.controllers import (
    engineering_legals_attachments as attachments,
)


class TestAttachmentPrivacy(unittest.TestCase):

    def setUp(self):
        self.doc = MagicMock()
        self.doc.attach_paper = "/private/files/test.pdf"
        self.doc.get_doc_before_save.return_value = None

        self.file = MagicMock()
        self.file.is_private = 1
        self.file.file_url = self.doc.attach_paper
        self.file.is_remote_file = False
        self.file.exists_on_disk.return_value = True

        self.stack = ExitStack()
        self.addCleanup(self.stack.close)

        self.lookup = self.stack.enter_context(
            patch.object(
                frappe, "get_all",
                return_value=["test-file"]
            )
        )

        self.stack.enter_context(
            patch.object(
                frappe, "get_doc",
                return_value=self.file
            )
        )

        self.stack.enter_context(
            patch.object(attachments, "_",
                         side_effect=lambda text: text)
        )

        def reject(message, exc=frappe.ValidationError):
            raise exc(message)

        self.stack.enter_context(
            patch.object(frappe, "throw",
                         side_effect=reject)
        )

    def validate(self):
        attachments.validate_private_attachment(self.doc)

    def test_valid_private_attachment(self):
        self.validate()

        filters = self.lookup.call_args.kwargs["filters"]

        self.assertEqual(filters["is_private"], 1)
        self.assertEqual(filters["file_url"],
                         self.doc.attach_paper)

        self.file.check_permission.assert_called_once_with(
            "read"
        )

    def test_public_attachment_rejected(self):
        self.doc.attach_paper = "/files/public.pdf"

        with self.assertRaises(frappe.ValidationError):
            self.validate()

        self.lookup.assert_not_called()

    def test_empty_attachment_rejected(self):
        self.doc.attach_paper = ""

        with self.assertRaises(frappe.ValidationError):
            self.validate()

    def test_missing_file_record_rejected(self):
        self.lookup.return_value = []

        with self.assertRaises(frappe.PermissionError):
            self.validate()

    def test_unauthorized_attachment_rejected(self):
        self.file.check_permission.side_effect = (
            frappe.PermissionError
        )

        with self.assertRaises(frappe.PermissionError):
            self.validate()

    def test_missing_physical_file_rejected(self):
        self.file.exists_on_disk.return_value = False

        with self.assertRaises(frappe.PermissionError):
            self.validate()

    def test_remote_file_rejected(self):
        self.file.is_remote_file = True

        with self.assertRaises(frappe.PermissionError):
            self.validate()

    def test_unchanged_historical_attachment(self):
        self.doc.attach_paper = "/files/historical.pdf"

        before = MagicMock()
        before.attach_paper = self.doc.attach_paper

        self.doc.get_doc_before_save.return_value = before

        self.validate()
        self.lookup.assert_not_called()

    def test_replacement_public_attachment_rejected(self):
        before = MagicMock()
        before.attach_paper = "/private/files/old.pdf"

        self.doc.get_doc_before_save.return_value = before
        self.doc.attach_paper = "/files/replacement.pdf"

        with self.assertRaises(frappe.ValidationError):
            self.validate()


if __name__ == "__main__":
    unittest.main()
