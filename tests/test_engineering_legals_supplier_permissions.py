import unittest

from types import SimpleNamespace
from unittest.mock import patch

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


class NativeFile:

    def __init__(self, allowed=True):
        self.native_allowed = allowed
        self.native_calls = 0

    def is_downloadable(self):
        self.native_calls += 1
        return self.native_allowed


class ProtectedFile(
    attachments.EngineeringLegalsFileMixin,
    NativeFile,
):
    pass


class TestPrivateDownloadPermission(unittest.TestCase):

    def test_supplier_denial_blocks_native_access(self):
        file = ProtectedFile()

        with patch.object(
            attachments,
            "supplier_file_has_permission",
            return_value=False,
        ):
            self.assertFalse(file.is_downloadable())

        self.assertEqual(file.native_calls, 0)

    def test_authorized_download_preserves_native_check(self):
        file = ProtectedFile()

        with patch.object(
            attachments,
            "supplier_file_has_permission",
            return_value=True,
        ):
            self.assertTrue(file.is_downloadable())

        self.assertEqual(file.native_calls, 1)

    def test_supplier_hook_cannot_override_native_denial(self):
        file = ProtectedFile(allowed=False)

        with patch.object(
            attachments,
            "supplier_file_has_permission",
            return_value=True,
        ):
            self.assertFalse(file.is_downloadable())

    def test_permission_exception_blocks_download(self):
        file = ProtectedFile()

        with patch.object(
            attachments,
            "supplier_file_has_permission",
            side_effect=frappe.PermissionError,
        ):
            self.assertFalse(file.is_downloadable())

        self.assertEqual(file.native_calls, 0)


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

    def test_file_owner_cannot_override_parent_denial(self):

        file = SimpleNamespace(
            doctype="File",
            name="TEST-FILE",
            owner=USER,
            attached_to_doctype="Engineering Legals",
            attached_to_name="TEST-ERP",
            file_url="/private/files/test.pdf",
        )

        with patch.object(
            attachments,
            "_has_legals_parent_access",
            return_value=False,
        ):
            self.assertFalse(
                attachments.supplier_file_has_permission(
                    file, "read", USER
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



class TestSupplierFileMutation(unittest.TestCase):

    setUp = TestSupplierPermissionPolicy.setUp

    def make_file(self, **changes):
        fields = {
            "doctype": "File",
            "name": "TEST-FILE",
            "file_url": "/private/files/test.pdf",
            "attached_to_doctype": "Engineering Legals",
            "attached_to_name": "TEST-ERP",
            "attached_to_field": "attach_paper",
            "is_private": 1,
            "owner": USER,
            "content_hash": "test-hash",
            "get_doc_before_save": lambda: None,
        }

        fields.update(changes)
        return SimpleNamespace(**fields)

    def test_protected_url_reuse_requires_authorized_source(self):

        doc = self.make_file()

        with (
            patch.object(
                attachments,
                "_has_legals_url_reference",
                return_value=True,
            ),
            patch.object(
                frappe,
                "get_all",
                return_value=["SOURCE"],
            ),
            patch.object(
                frappe,
                "get_doc",
                return_value=self.make_file(name="SOURCE"),
            ),
            patch.object(
                attachments,
                "supplier_file_has_permission",
                return_value=False,
            ),
            self.assertRaises(frappe.PermissionError),
        ):
            attachments.validate_supplier_private_reuse(
                doc, USER
            )

    def test_authorized_source_can_be_reused(self):

        doc = self.make_file()

        with (
            patch.object(
                attachments,
                "_has_legals_url_reference",
                return_value=True,
            ),
            patch.object(
                frappe,
                "get_all",
                return_value=["SOURCE"],
            ),
            patch.object(
                frappe,
                "get_doc",
                return_value=self.make_file(name="SOURCE"),
            ),
            patch.object(
                attachments,
                "supplier_file_has_permission",
                return_value=True,
            ),
            patch.object(
                frappe,
                "has_permission",
                return_value=True,
            ),
        ):
            attachments.validate_supplier_private_reuse(
                doc, USER
            )

    def test_new_record_cannot_authorize_itself(self):

        doc = self.make_file()

        with (
            patch.object(
                attachments,
                "_has_legals_url_reference",
                return_value=True,
            ),
            patch.object(
                frappe,
                "get_all",
                return_value=[doc.name],
            ),
            self.assertRaises(frappe.PermissionError),
        ):
            attachments.validate_supplier_private_reuse(
                doc, USER
            )

    def test_public_legals_attachment_denied(self):

        doc = self.make_file(
            is_private=0,
            file_url="/files/test.pdf",
        )

        with self.assertRaises(frappe.PermissionError):
            attachments.validate_supplier_file_mutation(
                doc, USER
            )

    def test_protected_file_reassignment_denied(self):

        before = self.make_file()

        doc = self.make_file(
            attached_to_name="OTHER-ERP",
            get_doc_before_save=lambda: before,
        )

        with self.assertRaises(frappe.PermissionError):
            attachments.validate_supplier_file_mutation(
                doc, USER
            )

    def test_unchanged_protected_metadata_allowed(self):

        before = self.make_file()

        doc = self.make_file(
            get_doc_before_save=lambda: before,
        )

        attachments.validate_supplier_file_mutation(
            doc, USER
        )


if __name__ == "__main__":
    unittest.main()
