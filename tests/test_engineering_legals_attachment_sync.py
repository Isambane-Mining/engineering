import unittest
from unittest.mock import MagicMock, patch

from engineering.engineering.doctype.engineering_legals import (
    engineering_legals as legals,
)


class TestAttachmentSync(unittest.TestCase):

    def setUp(self):
        self.doc = MagicMock()
        self.doc.name = "TEST-LEGAL-001"
        self.doc.doctype = "Engineering Legals"
        self.doc.attach_paper = "/private/files/correct.pdf"

        self.file = MagicMock()
        self.file.file_url = self.doc.attach_paper

    def test_exact_attachment_is_uploaded(self):
        with (
            patch.object(
                legals.frappe, "db",
                MagicMock(**{"exists.return_value": True})
            ),
            patch.object(legals.frappe, "get_doc",
                         side_effect=[self.doc, self.file]),
            patch.object(legals.frappe, "get_value",
                         return_value=legals.frappe._dict(
                             name="correct-file"
                         )) as lookup,
            patch.object(legals,
                         "upload_engineering_legals_to_sharepoint") as upload,
            patch.object(legals,
                         "_mark_sharepoint_sync_success") as success,
            patch.object(legals,
                         "_mark_sharepoint_sync_failure") as failure,
            patch.object(legals, "record_sharepoint_status"),
            patch.object(legals,
                         "move_engineering_legal_file_to_folder"),
        ):
            legals.run_engineering_legals_sharepoint_sync(
                self.doc.name
            )

            filters = lookup.call_args.args[1]

            self.assertEqual(
                filters["file_url"], self.doc.attach_paper
            )
            self.assertEqual(
                filters["attached_to_name"], self.doc.name
            )

            upload.assert_called_once_with(
                self.doc, source_file_doc=self.file
            )

            success.assert_called_once_with(self.doc.name)
            failure.assert_not_called()
            self.doc.db_set.assert_not_called()

    def test_missing_exact_attachment_stops_upload(self):
        with (
            patch.object(
                legals.frappe, "db",
                MagicMock(**{"exists.return_value": True})
            ),
            patch.object(legals.frappe, "get_doc",
                         return_value=self.doc),
            patch.object(legals.frappe, "get_value",
                         return_value=None),
            patch.object(legals,
                         "upload_engineering_legals_to_sharepoint") as upload,
            patch.object(legals,
                         "_mark_sharepoint_sync_failure") as failure,
            patch.object(legals,
                         "_mark_sharepoint_sync_success") as success,
        ):
            legals.run_engineering_legals_sharepoint_sync(
                self.doc.name
            )

            upload.assert_not_called()
            success.assert_not_called()

            failure.assert_called_once_with(
                self.doc.name,
                "No File row found for attached document."
            )

            self.doc.db_set.assert_not_called()


if __name__ == "__main__":
    unittest.main()
