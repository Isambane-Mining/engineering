"""Explicitly approved Engineering Legals historical attachment repairs.

Not a deployment patch or whitelisted endpoint.
No automatic execution during migration or application installation.
"""

import hashlib
from pathlib import Path
from urllib.parse import unquote

import frappe


TARGET_DOCTYPES = {
    "Engineering Legals",
    "Engineering Legals supplier Portal Draft",
}


def _require_administrator():
    if frappe.session.user != "Administrator":
        frappe.throw(
            "Administrator authorization is required.",
            frappe.PermissionError,
        )


def _physical_fingerprint(url):
    prefix = "/private/files/"

    if not url.startswith(prefix):
        frappe.throw("A private attachment is required.")

    root = Path(
        frappe.get_site_path("private", "files")
    ).resolve()

    relative = unquote(url[len(prefix):])

    path = (root / relative).resolve()

    if not path.is_relative_to(root) or not path.is_file():
        frappe.throw("Physical attachment is unavailable.")

    sha256 = hashlib.sha256()
    md5 = hashlib.md5(usedforsecurity=False)
    size = 0

    with path.open("rb") as stream:
        for block in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            sha256.update(block)
            md5.update(block)
            size += len(block)

    return {
        "sha256": sha256.hexdigest(),
        "md5": md5.hexdigest(),
        "size": size,
    }


def _inspect_linkage(
    doctype, name, source_file, lock=False
):
    if doctype not in TARGET_DOCTYPES:
        frappe.throw("Unsupported migration DocType.")

    target = frappe.db.get_value(
        doctype,
        name,
        ["name", "attach_paper", "modified", "docstatus"],
        as_dict=True,
        for_update=lock,
    )

    if not target:
        frappe.throw("Target document does not exist.")

    url = target.attach_paper or ""

    if not url.startswith("/private/files/"):
        frappe.throw("Target attachment must be private.")

    source = frappe.db.get_value(
        "File",
        source_file,
        [
            "name",
            "file_url",
            "is_private",
            "is_folder",
            "content_hash",
            "file_size",
            "attached_to_doctype",
            "attached_to_name",
            "attached_to_field",
        ],
        as_dict=True,
        for_update=lock,
    )

    if not source:
        frappe.throw("Approved source File does not exist.")

    if (
        source.file_url != url
        or not source.is_private
        or source.is_folder
    ):
        frappe.throw("Source File does not match target URL.")

    fingerprint = _physical_fingerprint(url)

    if (
        not source.content_hash
        or source.content_hash.lower()
        != fingerprint["md5"]
    ):
        frappe.throw("Source content hash requires review.")

    if (
        source.file_size is not None
        and int(source.file_size) != fingerprint["size"]
    ):
        frappe.throw("Source physical file size mismatch.")

    query = """
        SELECT name, is_private, attached_to_field
        FROM `tabFile`
        WHERE attached_to_doctype = %s
          AND attached_to_name = %s
          AND file_url = %s
          AND is_folder = 0
    """

    if lock:
        query += " FOR UPDATE"

    existing = frappe.db.sql(
        query,
        (doctype, name, url),
        as_dict=True,
    )

    if not existing:
        status = "approval_required"

    elif (
        len(existing) == 1
        and existing[0].is_private
        and existing[0].attached_to_field == "attach_paper"
    ):
        status = "already_linked"

    else:
        status = "existing_linkage_requires_review"

    return {
        "site": frappe.local.site,
        "doctype": doctype,
        "name": name,
        "url": url,
        "modified": str(target.modified),
        "docstatus": target.docstatus,
        "source_file": source_file,
        "source_doctype": source.attached_to_doctype,
        "source_document": source.attached_to_name,
        "source_field": source.attached_to_field,
        "sha256": fingerprint["sha256"],
        "size": fingerprint["size"],
        "status": status,
    }


def preview_missing_linkage(
    doctype, name, source_file
):
    _require_administrator()

    return _inspect_linkage(
        doctype, name, source_file
    )


def repair_missing_linkage(
    doctype,
    name,
    source_file,
    expected_site,
    approved_url,
    approved_sha256,
    approved_modified,
    business_verified=False,
):
    _require_administrator()

    if frappe.local.site != expected_site:
        frappe.throw("Migration site mismatch.")

    if business_verified is not True:
        frappe.throw(
            "Explicit business verification is required."
        )

    plan = _inspect_linkage(
        doctype, name, source_file, lock=True
    )

    if (
        plan["url"] != approved_url
        or plan["sha256"] != approved_sha256
    ):
        frappe.throw("Approved attachment has changed.")

    if plan["status"] == "already_linked":
        return plan

    if plan["modified"] != approved_modified:
        frappe.throw("Target document has changed.")

    if plan["status"] != "approval_required":
        frappe.throw("Existing linkage requires review.")

    if plan["docstatus"] == 2:
        frappe.throw("Cancelled document requires review.")

    source = frappe.get_doc("File", source_file)

    if (
        source.file_url != approved_url
        or not source.is_private
        or source.is_folder
        or source.is_remote_file
    ):
        frappe.throw("Source File validation failed.")

    copied = source.create_attachment_copy(
        attached_to_doctype=doctype,
        attached_to_name=name,
        attached_to_field="attach_paper",
        ignore_permissions=True,
    )

    if (
        copied.file_url != approved_url
        or not copied.is_private
        or copied.content_hash != source.content_hash
    ):
        frappe.throw("Native attachment reuse failed.")

    result = _inspect_linkage(
        doctype, name, source_file, lock=True
    )

    if (
        result["status"] != "already_linked"
        or result["sha256"] != approved_sha256
    ):
        frappe.throw("Post-repair verification failed.")

    result["status"] = "repaired"
    result["created_file_link"] = copied.name

    # Transaction management belongs to the approved caller.
    # Do not commit or trigger SharePoint synchronization here.
    return result
