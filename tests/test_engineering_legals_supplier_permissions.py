import importlib
import unittest

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import frappe

from engineering.controllers import (
    engineering_legals_attachments as attachments,
    engineering_legals_rules as rules,
)

from engineering.engineering.doctype.engineering_legals import (
    engineering_legals as erp,
)

from engineering.engineering.doctype.engineering_legals_supplier_portal_draft import (
    engineering_legals_supplier_portal_draft as draft,
)


USER = "supplier-test@example.invalid"








class TestSupplierPermissionPolicy(unittest.TestCase):

    def setUp(self):

        roles = patch.object(
            frappe,
            "get_roles",
            return_value=["Supplier"],
        )

        roles.start()
        self.addCleanup(roles.stop)

        database = patch.object(
            frappe,
            "db",
            SimpleNamespace(
                exists=lambda *args, **kwargs: False
            ),
        )

        database.start()
        self.addCleanup(database.stop)

        self.legal = SimpleNamespace(
            doctype="Engineering Legals",
            name="TEST-ERP",
            fleet_number="TEST-ASSET",
        )

        self.draft = SimpleNamespace(
            doctype="Engineering Legals supplier Portal Draft",
            name="TEST-DRAFT",
            portal_user=USER,
            sent_to_erp=0,
        )

    def test_unassigned_supplier_denied(self):

        with patch.object(
            rules,
            "get_legals_supplier_ids",
            return_value=[],
        ):
            self.assertFalse(
                rules.has_legals_supplier_asset_access(
                    "TEST-ASSET", USER
                )
            )

            self.assertEqual(
                erp.supplier_permission_query_conditions(USER),
                "1 = 0",
            )

    def test_unrelated_erp_document_denied(self):

        with patch.object(
            rules,
            "has_legals_supplier_asset_access",
            return_value=False,
        ):
            self.assertFalse(
                erp.supplier_has_permission(
                    self.legal, "read", USER
                )
            )

    def test_authorized_erp_document_allowed(self):

        with patch.object(
            rules,
            "has_legals_supplier_asset_access",
            return_value=True,
        ):
            self.assertTrue(
                erp.supplier_has_permission(
                    self.legal, "read", USER
                )
            )

    def test_own_unsent_draft_allowed(self):

        for permission in ("read", "write"):
            self.assertTrue(
                draft.supplier_has_permission(
                    self.draft, permission, USER
                )
            )

    def test_other_supplier_draft_denied(self):

        self.draft.portal_user = "other@example.invalid"

        for permission in ("read", "write", "delete"):
            self.assertFalse(
                draft.supplier_has_permission(
                    self.draft, permission, USER
                )
            )

    def test_sent_draft_read_only(self):

        self.draft.sent_to_erp = 1

        self.assertTrue(
            draft.supplier_has_permission(
                self.draft, "read", USER
            )
        )

        for permission in ("write", "delete"):
            self.assertFalse(
                draft.supplier_has_permission(
                    self.draft, permission, USER
                )
            )


    def test_engineering_user_unchanged(self):

        with patch.object(
            frappe,
            "get_roles",
            return_value=["Engineering User"],
        ):
            self.assertTrue(
                erp.supplier_has_permission(
                    self.legal, "read", USER
                )
            )

            self.assertEqual(
                erp.supplier_permission_query_conditions(USER),
                "",
            )

    def test_combined_supplier_engineering_role_restricted(self):

        with patch.object(
            frappe,
            "get_roles",
            return_value=["Supplier", "Engineering User"],
        ):
            self.assertTrue(
                rules.is_legals_supplier_restricted(USER)
            )

    def test_existing_manager_exemption_preserved(self):

        with patch.object(
            frappe,
            "get_roles",
            return_value=["Supplier", "Engineering Manager"],
        ):
            self.assertFalse(
                rules.is_legals_supplier_restricted(USER)
            )






class TestNativeFileAccess(unittest.TestCase):
    """Exercise installed Frappe File authorization."""

    def setUp(self):

        self.native = importlib.import_module(
            "frappe.core.doctype.file.file"
        )

        self.fake = MagicMock()
        self.fake.session.user = USER
        self.fake.share.get_shared.return_value = []
        self.fake.PermissionError = frappe.PermissionError
        self.fake.throw.side_effect = frappe.PermissionError

        self.parent = MagicMock()
        self.parent.has_permission.return_value = False

        self.fake.get_lazy_doc.return_value = self.parent

        self.file = SimpleNamespace(
            name="TEST-FILE",
            owner="Administrator",
            is_private=1,
            attached_to_doctype="Engineering Legals",
            attached_to_name="TEST-ERP",
            file_url="/private/files/test.pdf",
        )

        for name, value in (
            ("frappe", self.fake),
            ("_", lambda message: message),
        ):
            patcher = patch.object(
                self.native, name, value
            )
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_non_owner_denied_when_parent_denied(self):

        self.assertFalse(
            self.native.File.is_downloadable(self.file)
        )

        self.parent.has_permission.assert_called()

    def test_authorized_parent_allows_download(self):

        self.parent.has_permission.return_value = True

        self.assertTrue(
            self.native.File.is_downloadable(self.file)
        )

    def test_native_owner_access_is_intentional(self):

        self.file.owner = USER

        self.assertTrue(
            self.native.File.is_downloadable(self.file)
        )

        self.parent.has_permission.assert_not_called()

    def test_native_explicit_share_allows_access(self):

        self.fake.share.get_shared.return_value = [
            self.file.name
        ]

        self.assertTrue(
            self.native.File.is_downloadable(self.file)
        )

        self.parent.has_permission.assert_not_called()

    def test_guest_denied_private_attachment(self):

        self.fake.session.user = "Guest"

        self.assertFalse(
            self.native.File.is_downloadable(self.file)
        )

    def make_reuse_candidate(self):

        candidate = MagicMock()

        candidate.file_url = self.file.file_url
        candidate.get_site_url_prefix.return_value = ""
        candidate.is_new.return_value = True

        self.fake.get_all.return_value = [
            SimpleNamespace(
                name=self.file.name,
                owner=self.file.owner,
            )
        ]

        self.fake.get_doc.return_value = self.file

        return candidate

    def test_unauthorized_private_reuse_denied(self):

        candidate = self.make_reuse_candidate()

        with self.assertRaises(frappe.PermissionError):

            self.native.File.validate_private_file_access(
                candidate
            )

    def test_native_owner_can_reuse_attachment(self):

        self.file.owner = USER

        candidate = self.make_reuse_candidate()

        self.native.File.validate_private_file_access(
            candidate
        )

        self.fake.throw.assert_not_called()

    def test_authorized_parent_allows_private_reuse(self):

        self.parent.has_permission.return_value = True

        candidate = self.make_reuse_candidate()

        self.native.File.validate_private_file_access(
            candidate
        )

        self.fake.throw.assert_not_called()

    def test_reassignment_checks_existing_file_permission(self):

        before = MagicMock()
        before.attached_to_doctype = "Engineering Legals"
        before.attached_to_name = "OLD-ERP"

        before.check_permission.side_effect = (
            frappe.PermissionError
        )

        candidate = MagicMock()
        candidate.get_doc_before_save.return_value = before

        candidate.flags.ignore_permissions = False

        candidate.attached_to_doctype = "Engineering Legals"
        candidate.attached_to_name = "NEW-ERP"

        self.fake.flags.in_install = False

        with self.assertRaises(frappe.PermissionError):

            self.native.File.validate_attachment_change(
                candidate
            )

        before.check_permission.assert_called_once_with(
            "write"
        )


if __name__ == "__main__":
    unittest.main()
