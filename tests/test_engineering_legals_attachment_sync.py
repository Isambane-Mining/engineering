import unittest
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

from engineering.engineering.doctype.engineering_legals import (
    engineering_legals as legals,
)


class TestAttachmentSync(unittest.TestCase):

    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

        self.root = Path(self.temp.name)

        for folder in ("private", "public"):
            (self.root / folder / "files").mkdir(parents=True)

        self.doc = MagicMock()
        self.doc.name = "TEST-LEGAL-001"
        self.doc.doctype = "Engineering Legals"
        self.doc.modified = datetime(2026, 12, 8, 10, 0, 0)
        self.doc.attach_paper = "/private/files/correct.pdf"

        self.file = MagicMock()
        self.file.name = "correct-file"
        self.file.file_url = self.doc.attach_paper
        self.file.is_private = 1
        self.file.is_remote_file = False
        self.file.exists_on_disk.return_value = True

    def candidate(self, url, name="correct-file",
                  field="attach_paper"):
        return legals.frappe._dict(
            name=name,
            file_url=url,
            attached_to_field=field,
        )

    def run_sync(self, exact=True, candidates=None,
                 original_exists=False, stale=False):

        with ExitStack() as stack:
            db = MagicMock()
            self.db = db

            current = legals.frappe._dict(
                modified=self.doc.modified,
                attach_paper=self.doc.attach_paper,
            )

            if stale:
                current.attach_paper = "/private/files/newer.pdf"

            db.get_value.return_value = current

            def update_attachment(dt, name, field, value, **kwargs):
                current[field] = value

            db.set_value.side_effect = update_attachment

            cache = MagicMock()
            cache.make_key.return_value = b"lab|legals-test"
            cache.lock.return_value.acquire.return_value = True

            self.lock = cache.lock.return_value

            stack.enter_context(
                patch.object(legals.frappe, "cache", cache)
            )

            self.retry = stack.enter_context(patch.object(
                legals, "_queue_sharepoint_concurrency_retry"
            ))
            db.exists.side_effect = (
                lambda dt, *a, **kw:
                original_exists if dt == "File" else True
            )

            stack.enter_context(
                patch.object(legals.frappe, "db", db)
            )

            stack.enter_context(patch.object(
                legals.frappe, "get_doc",
                side_effect=lambda dt, name:
                    self.file if dt == "File" else self.doc
            ))

            self.lookup = stack.enter_context(patch.object(
                legals.frappe, "get_value",
                return_value=legals.frappe._dict(
                    name=self.file.name
                ) if exact else None
            ))

            self.candidates = stack.enter_context(patch.object(
                legals.frappe, "get_all",
                return_value=candidates or []
            ))

            stack.enter_context(patch.object(
                legals.frappe, "get_site_path",
                side_effect=lambda *parts:
                    str(self.root.joinpath(*parts))
            ))

            self.upload = stack.enter_context(patch.object(
                legals,
                "upload_engineering_legals_to_sharepoint"
            ))

            def verify_upload_transaction(*args, **kwargs):
                self.assertTrue(
                    db.commit.called,
                    "Database lock must be released before upload"
                )

            self.upload.side_effect = verify_upload_transaction

            self.success = stack.enter_context(patch.object(
                legals, "_mark_sharepoint_sync_success"
            ))

            self.failure = stack.enter_context(patch.object(
                legals, "_mark_sharepoint_sync_failure"
            ))

            stack.enter_context(patch.object(
                legals, "record_sharepoint_status"
            ))

            stack.enter_context(patch.object(
                legals, "move_engineering_legal_file_to_folder"
            ))

            stack.enter_context(patch.object(
                legals.frappe, "log_error"
            ))

            legals.run_engineering_legals_sharepoint_sync(
                self.doc.name
            )

    def assert_blocked(self, message):
        self.upload.assert_not_called()
        self.success.assert_not_called()
        self.doc.db_set.assert_not_called()
        self.db.set_value.assert_not_called()

        self.failure.assert_called_once_with(
            self.doc.name, legals._sharepoint_version(self.doc), message
        )

    def test_newer_attachment_prevents_stale_recovery(self):
        self.doc.attach_paper = "/private/files/stale.pdf"

        self.run_sync(
            exact=False,
            candidates=[self.candidate(self.file.file_url)],
            stale=True,
        )

        self.db.set_value.assert_not_called()
        self.upload.assert_not_called()
        self.success.assert_not_called()
        self.failure.assert_not_called()

        self.retry.assert_called_once_with(self.doc.name)
        self.lock.release.assert_called_once()

    def test_exact_attachment_is_uploaded(self):
        self.run_sync()

        filters = self.lookup.call_args.args[1]

        self.assertEqual(
            filters["file_url"], self.doc.attach_paper
        )
        self.assertEqual(
            filters["attached_to_name"], self.doc.name
        )

        self.upload.assert_called_once_with(
            self.doc, source_file_doc=self.file
        )
        self.success.assert_called_once_with(
            self.doc.name, legals._sharepoint_version(self.doc)
        )
        self.failure.assert_not_called()
        self.doc.db_set.assert_not_called()
        self.db.set_value.assert_not_called()
        self.candidates.assert_not_called()

    def test_missing_exact_attachment_stops_upload(self):
        self.run_sync(exact=False)

        self.assert_blocked(
            "No File row found for attached document."
        )

    def test_original_workaround_recovers_stale_url(self):
        self.doc.attach_paper = "/private/files/old.pdf"

        self.run_sync(
            exact=False,
            candidates=[self.candidate(self.file.file_url)]
        )

        self.db.set_value.assert_called_once_with(
            "Engineering Legals",
            self.doc.name,
            "attach_paper",
            self.file.file_url,
            update_modified=False,
        )
        self.doc.reload.assert_not_called()
        self.upload.assert_called_once_with(
            self.doc, source_file_doc=self.file
        )
        self.success.assert_called_once_with(
            self.doc.name, legals._sharepoint_version(self.doc)
        )
        self.failure.assert_not_called()

    def test_existing_original_linkage_is_preserved(self):
        self.run_sync(
            exact=False,
            candidates=[
                self.candidate("/private/files/other.pdf")
            ],
            original_exists=True
        )

        self.assert_blocked(
            "Existing attachment has no matching File linkage."
        )

    def test_existing_physical_attachment_is_preserved(self):
        path = self.root / "private/files/correct.pdf"
        path.write_bytes(b"Original test attachment")

        self.run_sync(
            exact=False,
            candidates=[
                self.candidate("/private/files/other.pdf")
            ]
        )

        self.assert_blocked(
            "Original physical attachment exists without linkage."
        )
        self.assertEqual(
            path.read_bytes(), b"Original test attachment"
        )

    def test_conflicting_attachments_are_rejected(self):
        self.run_sync(
            exact=False,
            candidates=[
                self.candidate("/private/files/first.pdf"),
                self.candidate("/private/files/second.pdf"),
            ]
        )

        self.assert_blocked(
            "Conflicting attachment references require review."
        )

    def test_public_attachment_is_rejected(self):
        self.doc.attach_paper = "/files/public.pdf"
        self.file.file_url = self.doc.attach_paper
        self.file.is_private = 0

        self.run_sync()

        self.assert_blocked(
            "Engineering Legals requires a private attachment."
        )

    def test_incorrect_privacy_flag_is_rejected(self):
        self.file.is_private = 0

        self.run_sync()

        self.assert_blocked(
            "Engineering Legals requires a private attachment."
        )

    def test_private_flag_with_public_url_is_rejected(self):
        self.doc.attach_paper = "/files/public.pdf"
        self.file.file_url = self.doc.attach_paper

        self.run_sync()

        self.assert_blocked(
            "Engineering Legals requires a private attachment."
        )

    def test_missing_physical_file_is_rejected(self):
        self.file.exists_on_disk.return_value = False

        self.run_sync()

        self.assert_blocked(
            "The physical attachment is unavailable."
        )

    def test_remote_attachment_is_rejected(self):
        self.file.is_remote_file = True

        self.run_sync()

        self.assert_blocked(
            "The physical attachment is unavailable."
        )

    def test_empty_attachment_is_rejected(self):
        self.doc.attach_paper = ""

        self.run_sync()

        self.assert_blocked("Attach Paper is empty.")

    def test_unrelated_attachment_field_is_ignored(self):
        self.run_sync(
            exact=False,
            candidates=[
                self.candidate(
                    "/private/files/other.pdf",
                    field="other_attachment"
                )
            ]
        )

        self.assert_blocked(
            "No File row found for attached document."
        )


if __name__ == "__main__":
    unittest.main()
