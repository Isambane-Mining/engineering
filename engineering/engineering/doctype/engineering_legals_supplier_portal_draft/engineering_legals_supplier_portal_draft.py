# Copyright (c) 2026, BuFf0k and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document

from engineering.controllers.engineering_legals_rules import authorize_capture, calculate


class EngineeringLegalssupplierPortalDraft(Document):
    def validate(self):
        if "Supplier" in frappe.get_roles(frappe.session.user):
            if self.portal_user != frappe.session.user:
                raise frappe.PermissionError("You can only edit your own draft.")
            before = self.get_doc_before_save()
            if before and getattr(before, "portal_user", None) != frappe.session.user:
                raise frappe.PermissionError("You can only edit your own draft.")
            if before and before.sent_to_erp:
                raise frappe.PermissionError("Sent supplier drafts cannot be edited.")

            # Transfer metadata is controlled by the authorized
            # ERP transfer endpoint, not by a generic draft save.
            for field in ("sent_to_erp", "sent_on", "erp_document"):
                current = getattr(self, field, None)
                previous = getattr(before, field, None) if before else None

                if field == "sent_to_erp":
                    current = bool(current)
                    previous = bool(previous)
                else:
                    current = current or None
                    previous = previous or None

                if current != previous:
                    raise frappe.PermissionError(
                        "Supplier transfer metadata cannot be edited."
                    )
        authorize_capture(self)

        from engineering.controllers.engineering_legals_attachments import (
            validate_private_attachment,
        )

        validate_private_attachment(self)
        result = calculate(self)
        for field in ("expiry_date", "start_date", "vehicle_type", "lifting_type", "brake_wear_type"):
            setattr(self, field, result[field])


    def on_update(self):
        from engineering.controllers.engineering_legals_attachments import (
            ensure_private_attachment_linkage,
        )

        ensure_private_attachment_linkage(self)


def supplier_has_permission(
    doc, ptype=None, user=None, debug=False
):
    from engineering.controllers.engineering_legals_rules import (
        deny_legals_supplier_permission,
        is_legals_supplier_user,
    )

    user = user or frappe.session.user

    if not is_legals_supplier_user(user):
        return True

    if doc.portal_user != user:
        return deny_legals_supplier_permission(doc, user)

    if ptype == "share":
        return deny_legals_supplier_permission(doc, user)

    if doc.sent_to_erp and ptype in (
        "create", "write", "delete", "submit",
        "cancel", "amend", "import",
    ):
        return deny_legals_supplier_permission(doc, user)

    return True


def supplier_permission_query_conditions(user=None):
    from engineering.controllers.engineering_legals_rules import (
        is_legals_supplier_user,
    )

    user = user or frappe.session.user

    if not is_legals_supplier_user(user):
        return ""

    return (
        "`tabEngineering Legals supplier Portal Draft`."
        f"`portal_user` = {frappe.db.escape(user)}"
    )
