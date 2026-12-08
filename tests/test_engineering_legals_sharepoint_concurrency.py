import unittest

from datetime import datetime
from unittest.mock import MagicMock, patch

from engineering.engineering.doctype.engineering_legals import (
    engineering_legals as legals,
)


class TestSharePointConcurrency(unittest.TestCase):

    def setUp(self):
        self.docname = "TEST-LEGAL-001"

        self.cache = MagicMock()
        self.cache.make_key.return_value = b"lab|document-lock"

        self.lock = self.cache.lock.return_value
        self.lock.acquire.return_value = True

        self.db = MagicMock()

        patches = [
            patch.object(legals.frappe, "cache", self.cache),
            patch.object(legals.frappe, "db", self.db),
            patch.object(
                legals, "_run_engineering_legals_sharepoint_sync"
            ),
            patch.object(
                legals, "_queue_sharepoint_concurrency_retry"
            ),
        ]

        mocks = []

        for patcher in patches:
            mocks.append(patcher.start())
            self.addCleanup(patcher.stop)

        self.worker = mocks[2]
        self.retry = mocks[3]

    def test_document_lock_acquired_and_released(self):
        legals.run_engineering_legals_sharepoint_sync(self.docname)

        self.cache.make_key.assert_called_once_with(
            "engineering-legals-sharepoint:" + self.docname
        )

        self.cache.lock.assert_called_once_with(
            b"lab|document-lock",
            timeout=600,
            blocking_timeout=30,
        )

        self.lock.acquire.assert_called_once()
        self.worker.assert_called_once_with(self.docname)
        self.lock.release.assert_called_once()
        self.retry.assert_not_called()

    def test_lock_contention_requeues_job(self):
        self.lock.acquire.return_value = False

        legals.run_engineering_legals_sharepoint_sync(
            self.docname, lock_attempt=2
        )

        self.worker.assert_not_called()
        self.lock.release.assert_not_called()

        self.retry.assert_called_once_with(
            self.docname, 3
        )

    def test_lock_contention_limit_is_visible_failure(self):
        self.lock.acquire.return_value = False

        with self.assertRaises(RuntimeError):
            legals.run_engineering_legals_sharepoint_sync(
                self.docname, lock_attempt=20
            )

        self.worker.assert_not_called()
        self.retry.assert_not_called()

    def test_worker_failure_releases_lock(self):
        self.worker.side_effect = RuntimeError("Upload failed")

        with self.assertRaises(RuntimeError):
            legals.run_engineering_legals_sharepoint_sync(
                self.docname
            )

        self.lock.release.assert_called_once()

    def test_stale_job_requeued_after_lock_release(self):
        self.worker.side_effect = legals.SharePointVersionChanged(
            self.docname
        )

        def verify_release(*args, **kwargs):
            self.lock.release.assert_called_once()

        self.retry.side_effect = verify_release

        legals.run_engineering_legals_sharepoint_sync(
            self.docname
        )

        self.db.rollback.assert_called()
        self.retry.assert_called_once_with(self.docname)

    def test_current_version_status_update(self):
        row = legals.frappe._dict(
            modified=datetime(2026, 12, 8, 10, 0, 0),
            attach_paper="/private/files/current.pdf",
        )

        self.db.get_value.return_value = row

        legals._safe_sharepoint_status_update(
            self.docname,
            {
                "sharepoint_synced": 1,
                "sharepoint_synced_at": row.modified,
                "sharepoint_sync_error": None,
            },
            legals._sharepoint_version(row),
        )

        self.assertTrue(
            self.db.get_value.call_args.kwargs["for_update"]
        )

        self.db.sql.assert_called_once()
        self.db.commit.assert_called_once()

    def test_stale_version_cannot_update_status(self):
        old = legals.frappe._dict(
            modified=datetime(2026, 12, 8, 10, 0, 0),
            attach_paper="/private/files/old.pdf",
        )

        new = legals.frappe._dict(
            modified=datetime(2026, 12, 8, 10, 1, 0),
            attach_paper="/private/files/new.pdf",
        )

        self.db.get_value.return_value = new

        with self.assertRaises(legals.SharePointVersionChanged):
            legals._safe_sharepoint_status_update(
                self.docname,
                {"sharepoint_synced": 1},
                legals._sharepoint_version(old),
            )

        self.db.sql.assert_not_called()
        self.db.commit.assert_not_called()
        self.db.rollback.assert_called_once()


if __name__ == "__main__":
    unittest.main()
