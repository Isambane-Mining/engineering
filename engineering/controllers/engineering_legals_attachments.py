import frappe
from frappe import _


def validate_temporary_attachment(doc):
    """Protect attachments before native Frappe relinking."""

    temporary_name = vars(doc).get("__temporary_name")

    if not temporary_name:
        return

    if not isinstance(temporary_name, str):
        frappe.throw(_("Invalid temporary document name."))

    if frappe.db.exists(doc.doctype, temporary_name):
        frappe.throw(
            _("Temporary attachment refers to an existing document."),
            frappe.PermissionError,
        )

    url = doc.attach_paper

    if not url:
        return

    # Lock matching File rows before native relinking.
    rows = frappe.db.sql(
        """
        SELECT name, owner, is_private, is_folder
        FROM `tabFile`
        WHERE attached_to_doctype = %s
          AND attached_to_name = %s
          AND attached_to_field = %s
          AND file_url = %s
        FOR UPDATE
        """,
        (doc.doctype, temporary_name, "attach_paper", url),
        as_dict=True,
    )

    for row in rows:
        if (
            row.owner != frappe.session.user
            or not row.is_private
            or row.is_folder
        ):
            frappe.throw(
                _("Temporary attachment is not permitted."),
                frappe.PermissionError,
            )


def _check_legals_attachment_read(doc, file_doc, url):
    """Authorize exact ERP attachment reuse without widening File access."""

    if (
        doc.doctype == "Engineering Legals"
        and getattr(file_doc, "attached_to_doctype", None)
            == "Engineering Legals"
        and getattr(file_doc, "attached_to_name", None)
        and getattr(file_doc, "attached_to_field", None)
            == "attach_paper"
        and getattr(file_doc, "file_url", None) == url
        and getattr(file_doc, "is_private", False)
        and not getattr(file_doc, "is_folder", False)
        and url.startswith("/private/files/")
    ):
        user = frappe.session.user

        if user and user != "Guest" and "Supplier" not in frappe.get_roles(user):
            parent_name = file_doc.attached_to_name

            parent_url = frappe.db.get_value(
                "Engineering Legals",
                parent_name,
                "attach_paper",
            )

            if (
                parent_url == url
                and frappe.has_permission(
                    "Engineering Legals",
                    ptype="read",
                    doc=parent_name,
                    user=user,
                    ignore_share_permissions=True,
                )
                and file_doc.is_downloadable()
            ):
                return

    # Preserve the existing authorization path for all other cases,
    # especially restricted Supplier users and temporary uploads.
    file_doc.check_permission("read")


def validate_private_attachment(doc):
    validate_temporary_attachment(doc)
    """Validate new or changed Engineering Legals attachments."""

    doc.flags.legals_verified_attachment = None
    url = (doc.attach_paper or "").strip()
    before = doc.get_doc_before_save()

    # Historical attachments require a separate migration.
    # Do not block unrelated edits to existing records.
    if before and before.attach_paper == doc.attach_paper:
        return

    if not url.startswith("/private/files/"):
        frappe.throw(
            _("Engineering Legals requires a private attachment.")
        )

    names = frappe.get_all(
        "File",
        filters={
            "file_url": url,
            "is_private": 1,
            "is_folder": 0,
        },
        pluck="name",
    )

    for name in names:
        file_doc = frappe.get_doc("File", name)

        try:
            _check_legals_attachment_read(doc, file_doc, url)
        except frappe.PermissionError:
            continue

        if file_doc.is_remote_file:
            continue

        if file_doc.exists_on_disk():
            doc.flags.legals_verified_attachment = (
                url, file_doc.name
            )
            return

    frappe.throw(
        _("A valid and accessible private attachment is required."),
        frappe.PermissionError,
    )



def _can_finish_owned_unattached_linkage(
    doc, row, source_name, url
):
    """Finish a previously authorized attachment linkage only."""

    user = frappe.session.user

    from engineering.controllers.engineering_legals_rules import (
        is_legals_supplier_restricted,
        is_legals_supplier_user,
    )

    if doc.doctype == "Engineering Legals":
        if not is_legals_supplier_restricted(user):
            return False
    elif doc.doctype == "Engineering Legals supplier Portal Draft":
        if not is_legals_supplier_user(user):
            return False
    else:
        return False

    if getattr(doc.flags, "legals_verified_attachment", None) != (
        url, source_name
    ):
        return False

    if (
        row.owner != user
        or not row.is_private
        or row.is_folder
        or row.file_url != url
        or not url.startswith("/private/files/")
        or row.attached_to_doctype
        or row.attached_to_name
        or row.attached_to_field
    ):
        return False

    parent = frappe.db.get_value(
        doc.doctype,
        doc.name,
        ["attach_paper", "docstatus"],
        as_dict=True,
        for_update=True,
    )

    if (
        not parent
        or parent.attach_paper != url
        or parent.docstatus != 0
    ):
        return False

    if not frappe.has_permission(
        doc.doctype,
        "write",
        doc=doc.name,
        user=user,
        ignore_share_permissions=True,
    ):
        return False

    # Never authorize an unrelated File alias through this path.
    if frappe.db.get_value(
        "File",
        {
            "file_url": url,
            "name": ["!=", source_name],
        },
        "name",
        for_update=True,
    ):
        return False

    # The only protected parent referencing this URL must be
    # the document currently completing its validated save.
    for doctype in (
        "Engineering Legals",
        "Engineering Legals supplier Portal Draft",
    ):
        filters = {"attach_paper": url}

        if doctype == doc.doctype:
            filters["name"] = ["!=", doc.name]

        if frappe.db.get_value(
            doctype,
            filters,
            "name",
            for_update=True,
        ):
            return False

    return True


def ensure_private_attachment_linkage(doc):
    """Ensure the validated attachment is linked before synchronization."""

    flags = getattr(doc, "flags", None)
    verified = getattr(flags, "legals_verified_attachment", None)

    if not isinstance(verified, tuple):
        return

    url, source_name = verified

    if doc.attach_paper != url:
        frappe.throw(_("Attachment changed after validation."))

    row = frappe.db.get_value(
        "File",
        source_name,
        [
            "file_url", "is_private", "is_folder", "owner",
            "attached_to_doctype", "attached_to_name",
            "attached_to_field",
        ],
        as_dict=True,
        for_update=True,
    )

    if (
        not row
        or row.file_url != url
        or not row.is_private
        or row.is_folder
    ):
        frappe.throw(_("Validated private attachment is unavailable."))

    source_file = frappe.get_doc("File", source_name)

    try:
        _check_legals_attachment_read(doc, source_file, url)
    except frappe.PermissionError:
        # The parent has been persisted but its validated temporary
        # attachment has not yet been linked. Complete only that
        # specific operation without changing general File access.
        if not _can_finish_owned_unattached_linkage(
            doc, row, source_name, url
        ):
            raise

    if source_file.is_remote_file or not source_file.exists_on_disk():
        frappe.throw(_("The physical attachment is unavailable."))

    filters = {
        "attached_to_doctype": doc.doctype,
        "attached_to_name": doc.name,
        "attached_to_field": "attach_paper",
        "file_url": url,
        "is_folder": 0,
    }

    existing = frappe.db.get_value(
        "File", filters, ["name", "is_private"],
        as_dict=True, for_update=True,
    )

    if existing:
        if not existing.is_private:
            frappe.throw(_("Existing attachment linkage is not private."))
        return

    owned_unattached = (
        row.owner == frappe.session.user
        and not row.attached_to_doctype
        and not row.attached_to_name
        and not row.attached_to_field
    )

    temporary_name = doc.get("__temporary_name")

    owned_temporary = (
        row.owner == frappe.session.user
        and temporary_name
        and row.attached_to_doctype == doc.doctype
        and row.attached_to_name == temporary_name
        and row.attached_to_field == "attach_paper"
    )

    if owned_temporary and frappe.db.exists(
        doc.doctype, temporary_name
    ):
        frappe.throw(
            _("Cannot move an attachment from an existing document."),
            frappe.PermissionError,
        )

    if owned_unattached or owned_temporary:
        # Reuse the existing File row, following native Frappe behaviour.
        frappe.db.set_value(
            "File",
            source_name,
            {
                "attached_to_doctype": doc.doctype,
                "attached_to_name": doc.name,
                "attached_to_field": "attach_paper",
            },
        )
    else:
        # Preserve other document linkages and reuse the same physical file.
        copied = source_file.create_attachment_copy(
            attached_to_doctype=doc.doctype,
            attached_to_name=doc.name,
            attached_to_field="attach_paper",
            ignore_permissions=True,
        )

        if copied.file_url != url or not copied.is_private:
            frappe.throw(_("Private attachment reuse could not be verified."))

    if not frappe.db.get_value(
        "File",
        dict(filters, is_private=1),
        "name",
        for_update=True,
    ):
        frappe.throw(_("Private attachment linkage could not be verified."))


def validate_legals_supplier_share(doc, method=None):
    """Prevent new shares that bypass the supplier restrictions."""
    targets = (
        "Engineering Legals",
        "Engineering Legals supplier Portal Draft",
    )

    protected = doc.share_doctype in targets


    if not protected:
        return

    from engineering.controllers.engineering_legals_rules import (
        is_legals_supplier_user,
    )

    if doc.everyone or (
        doc.user and is_legals_supplier_user(doc.user)
    ):
        raise frappe.PermissionError(
            "Engineering Legals supplier access must be "
            "granted through the authorized supplier assignment."
        )
