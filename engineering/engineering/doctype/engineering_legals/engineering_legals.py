import os
import time
import mimetypes
from typing import Optional
from urllib.parse import quote

import requests
import frappe
from frappe.model.document import Document
from frappe.utils import now, getdate, cint

from engineering.engineering.doctype.engineering_legals_sharepoint_config.engineering_legals_sharepoint_config import (
    describe_graph_error,
    get_graph_access_token,
    get_sharepoint_config,
    record_sharepoint_status,
)


NEW_SHAREPOINT_ROOT = "Isambane Mining"

NEW_SHAREPOINT_SITE_MAPPING = {
    "Gwab": "gwab",
    "Klipfontein": "klp",
}

NEW_SHAREPOINT_SECTION_MAPPING = {
    "Fire Suppression": ["01. Automatic Fire Suppression"],

    "Illumination Baseline": ["02. Condition Monitoring"],
    "Noise Level Baseline & Measurement": ["02. Condition Monitoring"],
    "NDT": ["02. Condition Monitoring"],
    "Machine NDT": ["02. Condition Monitoring"],

    "Brake Test": ["03. Dynamic Brake Testing"],
    "Brake Tester Calibration Certificate": [
        "03. Dynamic Brake Testing"
    ],
    "Brake Test Authorisations": [
        "03. Dynamic Brake Testing"
    ],

    "CoC for Containers, Offices, Workshops": [
        "04. Earth Leakage Testing & CoC"
    ],
    "Multi-meter Calibration Certificate": [
        "04. Earth Leakage Testing & CoC"
    ],
    "Authorised LV Person": [
        "04. Earth Leakage Testing & CoC"
    ],
    "Earth Leakage Testing": [
        "04. Earth Leakage Testing & CoC"
    ],

    "FRCS": ["06. FRCS Compliance"],

    "Lifting Equipment": ["07. Load Testing"],

    "Machine Service Records": [
        "08. Maintenance Schedules",
        "Maintenance-Services",
    ],
    "Service Schedule": [
        "08. Maintenance Schedules",
        "Maintenance-Services",
    ],
    "Wearcheck": [
        "08. Maintenance Schedules",
        "Maintenance-Services",
    ],
    "Brake Wear Measurements": [
        "08. Maintenance Schedules",
        "Maintenance-Services",
    ],
    "Tyre Inspection Report": [
        "08. Maintenance Schedules",
        "Tyre Surveys",
    ],
    "C-Track Inspection": [
        "08. Maintenance Schedules",
        "Track Surveys",
    ],
    "Track Surveys": [
        "02. Condition Monitoring",
        "Track Surveys",
    ],

    "PDS": ["09. PDS-MPI Maintenance"],

    "Pressure Vessels": ["10. Pressure Vessels"],
}


class EngineeringLegals(Document):
    """Controller for Engineering Legals DocType."""

    def on_update(self):
        from engineering.controllers.engineering_legals_attachments import (
            ensure_private_attachment_linkage,
        )

        ensure_private_attachment_linkage(self)
        sync_engineering_legals_from_doc(self, "on_update")

    def validate(self):
        from engineering.controllers.engineering_legals_rules import apply_document_rules, authorize_capture

        if "Supplier" in frappe.get_roles():
            authorize_capture(self)
            before = self.get_doc_before_save()
            if before:
                # Reassigning another supplier's record to an owned asset must not grant access.
                authorize_capture(before)
        from engineering.controllers.engineering_legals_attachments import (
            validate_private_attachment,
        )

        validate_private_attachment(self)
        apply_document_rules(self)
        section = (self.sections or "").strip()

        # -----------------------------
        # HSEC integration requirements
        # -----------------------------
        # Always populate external qualification code from Sections
        self.hsec_qualification_id_external = section or None

        # Auto-send only for HSEC sections
        HSEC_SEND_SECTIONS = {"Brake Test", "FRCS"}
        self.hsec_send = 1 if section in HSEC_SEND_SECTIONS else 0

        if getattr(self, "hsec_send", 0):
            # Required by HSEC: Qualification_ID_External
            if not getattr(self, "hsec_qualification_id_external", None):
                frappe.throw("HSEC External Qualification Code is required when 'Send to HSEC' is enabled.")

            # Keep the original creation timestamp only once
            if not self.hsec_inserted_at:
                self.hsec_inserted_at = now()
        else:
            # Keep clean when not sending
            self.hsec_inserted_at = None


def _get_engineering_legals_path_parts(doc: Document):
    """
    Folder path format:
    <site>/<month>/<date>/<section>/<asset>
    """
    site = (doc.site or "Unknown Site").strip() or "Unknown Site"
    section = (doc.sections or "Unclassified").strip() or "Unclassified"
    asset = (doc.fleet_number or "No Fleet").strip() or "No Fleet"

    raw_date = getattr(doc, "start_date", None)
    if raw_date:
        dt = getdate(raw_date)
        month_folder = dt.strftime("%Y-%m")
        date_folder = dt.strftime("%Y-%m-%d")
    else:
        month_folder = "No Month"
        date_folder = "No Date"

    return {
        "site": site,
        "month": month_folder,
        "date": date_folder,
        "section": section,
        "asset": asset,
    }


def move_engineering_legal_file_to_folder(doc: Document):
    """Move the File linked in doc.attach_paper into the desired folder tree."""

    file_url = getattr(doc, "attach_paper", None)
    if not file_url:
        return

    parts = _get_engineering_legals_path_parts(doc)

    root_folder = "Home/Engineering Legals"
    target_folder_path = os.path.join(
        root_folder,
        parts["site"],
        parts["month"],
        parts["date"],
        parts["section"],
        parts["asset"],
    )

    target_folder_name = ensure_file_folder_tree(target_folder_path)

    file_doc = frappe.get_value(
        "File",
        {
            "file_url": file_url,
            "attached_to_doctype": doc.doctype,
            "attached_to_name": doc.name,
        },
        ["name", "folder"],
        as_dict=True,
    )

    if not file_doc:
        return

    file_name = file_doc.name

    # Keep the original privacy/file_url as-is.
    # Changing DB values alone does not move the physical file on disk.
    for attempt in range(2):
        fresh_file_doc = frappe.get_doc("File", file_name)
        fresh_file_doc.reload()

        if fresh_file_doc.folder == target_folder_name:
            return

        try:
            fresh_file_doc.db_set("folder", target_folder_name, update_modified=False)
            return
        except Exception:
            if attempt == 0:
                frappe.db.rollback()
                continue
            raise


class SharePointVersionChanged(Exception):
    """The synchronization job no longer represents the current document."""


def _sharepoint_version(doc):
    from frappe.utils import get_datetime

    return (
        get_datetime(doc.modified) if doc.modified else None,
        doc.attach_paper,
    )


def _assert_sharepoint_version(docname, expected_version):
    current = frappe.db.get_value(
        "Engineering Legals",
        docname,
        ["modified", "attach_paper"],
        as_dict=True,
        for_update=True,
    )

    if not current or _sharepoint_version(current) != expected_version:
        raise SharePointVersionChanged(docname)


def _safe_sharepoint_status_update(
    docname, values, expected_version
):
    for attempt in range(3):
        try:
            _assert_sharepoint_version(
                docname, expected_version
            )

            frappe.db.sql(
                """
                UPDATE `tabEngineering Legals`
                SET sharepoint_synced = %s,
                    sharepoint_synced_at = %s,
                    sharepoint_sync_error = %s
                WHERE name = %s
                """,
                (
                    values.get("sharepoint_synced"),
                    values.get("sharepoint_synced_at"),
                    values.get("sharepoint_sync_error"),
                    docname,
                ),
            )

            frappe.db.commit()
            return

        except SharePointVersionChanged:
            frappe.db.rollback()
            raise

        except Exception:
            frappe.db.rollback()

            if attempt < 2:
                time.sleep(0.5)
                continue

            frappe.log_error(
                title="Engineering Legals SharePoint status update failed",
                message=frappe.get_traceback(),
            )
            raise


def _mark_sharepoint_sync_success(
    docname, expected_version
):
    _safe_sharepoint_status_update(
        docname,
        {
            "sharepoint_synced": 1,
            "sharepoint_synced_at": now(),
            "sharepoint_sync_error": None,
        },
        expected_version,
    )


def _mark_sharepoint_sync_failure(
    docname, expected_version, error_message
):
    _safe_sharepoint_status_update(
        docname,
        {
            "sharepoint_synced": 0,
            "sharepoint_synced_at": None,
            "sharepoint_sync_error": (
                error_message or ""
            )[:1400],
        },
        expected_version,
    )


def _sanitize_sharepoint_part(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return "Unknown"

    for ch in ['"', '*', ':', '<', '>', '?', '/', '\\', '|']:
        value = value.replace(ch, "-")

    return value.strip().rstrip(".") or "Unknown"


def _graph_request(method: str, url: str, token: str, **kwargs):
    headers = kwargs.pop("headers", {}) or {}
    headers["Authorization"] = f"Bearer {token}"

    response = requests.request(method, url, headers=headers, timeout=60, **kwargs)

    # Microsoft Graph access tokens can expire while a scheduled job is
    # processing. Refresh once on HTTP 401 and retry the same request.
    #
    # Do not automatically retry 403 responses because those may indicate
    # a genuine permissions/configuration problem rather than token expiry.
    if response.status_code == 401:
        refreshed_token = get_graph_access_token(
            "Engineering Legals automatic 401 retry"
        )
        headers["Authorization"] = f"Bearer {refreshed_token}"

        response = requests.request(
            method,
            url,
            headers=headers,
            timeout=60,
            **kwargs,
        )

    if not response.ok:

        # SharePoint item/folder already exists.
        # Treat as non-fatal so uploads do not fail.
        if response.status_code == 409:
            try:
                return response.json()
            except Exception:
                return {
                    "status_code": 409,
                    "text": response.text,
                }

        frappe.throw("Graph request failed: " + describe_graph_error(response))

    if response.text:
        content_type = response.headers.get("Content-Type", "")
        if "application/json" in content_type.lower():
            return response.json()

    return None


def _get_sharepoint_site_id(settings: dict, token: str) -> str:
    site_path = settings["site_path"].lstrip("/")
    url = f"https://graph.microsoft.com/v1.0/sites/{settings['hostname']}:/{site_path}"
    data = _graph_request("GET", url, token)
    return data["id"]


def _get_sharepoint_drive_id(settings: dict, site_id: str, token: str) -> str:
    url = f"https://graph.microsoft.com/v1.0/sites/{site_id}/drives"
    data = _graph_request("GET", url, token)

    target_name = (settings["drive_name"] or "").strip().lower()

    for row in data.get("value", []):
        if (row.get("name") or "").strip().lower() == target_name:
            return row["id"]

    available = ", ".join([row.get("name") or "" for row in data.get("value", [])])
    frappe.throw(
        f"SharePoint document library '{settings['drive_name']}' not found. Available: {available}"
    )


def _get_sharepoint_folder_parts(doc: Document, settings: dict) -> list[str]:
    """Return the existing/legacy SharePoint folder path."""
    site = (doc.site or "Unknown Site").strip() or "Unknown Site"
    section = (doc.sections or "Unclassified").strip() or "Unclassified"

    raw_date = getattr(doc, "start_date", None)
    if raw_date:
        dt = getdate(raw_date)
        year_folder = dt.strftime("%Y")
        month_folder = dt.strftime("%B %Y")
    else:
        year_folder = "No Year"
        month_folder = "No Month"

    return [
        _sanitize_sharepoint_part(site),
        _sanitize_sharepoint_part(year_folder),
        _sanitize_sharepoint_part(section),
        _sanitize_sharepoint_part(month_folder),
    ]


def _get_new_sharepoint_folder_parts(doc: Document) -> Optional[list[str]]:
    """
    Return the new monthly SharePoint path.

    Only sites and sections configured in the new structure are uploaded
    here. All records still upload to the legacy path as well.
    """
    from engineering.controllers.engineering_legals_rules import get_record_sharepoint_parts

    new_site, category_parts = get_record_sharepoint_parts(doc)

    if not new_site or not category_parts:
        return None

    raw_date = getattr(doc, "start_date", None)

    if not raw_date:
        raw_date = getattr(doc, "creation", None)

    if raw_date:
        month_folder = getdate(raw_date).strftime("%m.%b-%y").replace(".Jun-", ".June-")
    else:
        month_folder = "No-Month"

    return [
        NEW_SHAREPOINT_ROOT,
        month_folder,
        new_site,
        *category_parts,
    ]

def _ensure_sharepoint_folder(drive_id: str, folder_parts: list[str], token: str):
    parent_item_id = "root"

    for folder_name in folder_parts:
        encoded_name = quote(folder_name)
        lookup_url = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/items/{parent_item_id}:/{encoded_name}"

        response = requests.get(
            lookup_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=30,
        )

        if response.status_code == 200:
            parent_item_id = response.json()["id"]
            continue

        if response.status_code != 404:
            frappe.throw(f"Graph folder lookup failed: {response.status_code} - {response.text}")

        create_url = f"https://graph.microsoft.com/v1.0/drives/{drive_id}/items/{parent_item_id}/children"
        payload = {
            "name": folder_name,
            "folder": {},
            "@microsoft.graph.conflictBehavior": "replace",
        }
        created = _graph_request("POST", create_url, token, json=payload)
        parent_item_id = created["id"]

    return parent_item_id


def upload_engineering_legals_to_sharepoint(doc: Document, source_file_doc: Optional[Document] = None):
    file_doc = source_file_doc

    if not file_doc:
        file_url = getattr(doc, "attach_paper", None)
        if not file_url:
            return

        file_row = frappe.get_value(
            "File",
            {
                "attached_to_doctype": doc.doctype,
                "attached_to_name": doc.name,
                "file_url": file_url,
                "is_folder": 0,
            },
            ["name", "file_name"],
            as_dict=True,
        )

        if not file_row:
            return

        file_doc = frappe.get_doc("File", file_row.name)

    content = file_doc.get_content()
    if content is None:
        frappe.throw(f"Could not read attached file content: {file_doc.file_url}")

    if isinstance(content, str):
        data = content.encode("utf-8")
    else:
        data = content

    settings = get_sharepoint_config()
    token = get_graph_access_token("Engineering Legals upload")
    site_id = _get_sharepoint_site_id(settings, token)
    drive_id = _get_sharepoint_drive_id(settings, site_id, token)

    folder_parts = _get_sharepoint_folder_parts(doc, settings)
    parent_item_id = _ensure_sharepoint_folder(drive_id, folder_parts, token)

    raw_date = getattr(doc, "start_date", None)
    if raw_date:
        date_part = getdate(raw_date).strftime("%Y-%m-%d")
    else:
        date_part = "No-Date"

    original_ext = os.path.splitext(file_doc.file_name or "")[1] or ".pdf"

    filename = _sanitize_sharepoint_part(
        f"{(doc.fleet_number or 'No Fleet').strip()}-{(doc.sections or 'Unclassified').strip()}-{date_part}{original_ext}"
    )
    encoded_filename = quote(filename)

    upload_url = (
        f"https://graph.microsoft.com/v1.0/drives/{drive_id}"
        f"/items/{parent_item_id}:/{encoded_filename}:/content"
    )
    mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

    # Upload to the existing legacy SharePoint folder.
    _graph_request(
        "PUT",
        upload_url,
        token,
        data=data,
        headers={"Content-Type": mime_type},
    )

    # Also upload Gwab and Klipfontein records into the new monthly
    # Isambane Mining folder structure.
    new_folder_parts = _get_new_sharepoint_folder_parts(doc)

    if new_folder_parts:
        new_parent_item_id = _ensure_sharepoint_folder(
            drive_id,
            new_folder_parts,
            token,
        )

        new_upload_url = (
            f"https://graph.microsoft.com/v1.0/drives/{drive_id}"
            f"/items/{new_parent_item_id}:/{encoded_filename}:/content"
        )

        _graph_request(
            "PUT",
            new_upload_url,
            token,
            data=data,
            headers={"Content-Type": mime_type},
        )


def ensure_file_folder_tree(path: str) -> str:
    """
    Ensure that a nested folder path like
    'Home/Engineering Legals/GWAB/NDT/EX014'
    exists in the File DocType.

    Returns the File.name of the deepest folder.
    """

    parts = path.split("/")
    if not parts or parts[0] != "Home":
        raise ValueError("Folder path must start with 'Home'")

    parent_name = "Home"

    # Walk through Engineering Legals / Site / Section / Fleet
    for part in parts[1:]:
        if not part:
            continue

        folder_name = f"{parent_name}/{part}"

        existing = frappe.get_value(
            "File",
            {"name": folder_name, "is_folder": 1},
            "name",
        )

        if existing:
            parent_name = existing
            continue

        # Create new folder
        folder_doc = frappe.get_doc(
            {
                "doctype": "File",
                "file_name": part,
                "is_folder": 1,
                "folder": parent_name,
            }
        )
        folder_doc.insert(ignore_permissions=True)
        parent_name = folder_doc.name

    return parent_name


def sync_engineering_legals_from_doc(doc, method=None):
    try:
        if not getattr(doc, "attach_paper", None):
            return

        # Reset within the save's own transaction. _safe_sharepoint_status_update
        # commits, which would persist a half-finished insert if a later hook fails.
        doc.db_set(
            {"sharepoint_synced": 0, "sharepoint_synced_at": None, "sharepoint_sync_error": None},
            update_modified=False,
        )

        frappe.enqueue(
            "engineering.engineering.doctype.engineering_legals.engineering_legals.run_engineering_legals_sharepoint_sync",
            queue="short",
            timeout=300,
            enqueue_after_commit=True,
            docname=doc.name,
        )

    except Exception:
        frappe.log_error(
            title="Engineering Legals doc-trigger enqueue failed",
            message=frappe.get_traceback(),
        )


def _queue_sharepoint_concurrency_retry(docname, lock_attempt=0):
    frappe.enqueue(
        "engineering.engineering.doctype.engineering_legals."
        "engineering_legals.run_engineering_legals_sharepoint_sync",
        queue="short",
        timeout=300,
        enqueue_after_commit=False,
        docname=docname,
        lock_attempt=lock_attempt,
    )


def run_engineering_legals_sharepoint_sync(
    docname: str, lock_attempt: int = 0
):
    if not docname:
        return

    cache = frappe.cache

    key = cache.make_key(
        f"engineering-legals-sharepoint:{docname}"
    )

    lock = cache.lock(
        key,
        timeout=600,
        blocking_timeout=30,
    )

    if not lock.acquire():
        if lock_attempt >= 20:
            raise RuntimeError(
                "Engineering Legals SharePoint lock retry limit reached."
            )

        _queue_sharepoint_concurrency_retry(
            docname, lock_attempt + 1
        )
        return

    retry_latest = False

    try:
        _run_engineering_legals_sharepoint_sync(docname)

    except SharePointVersionChanged:
        frappe.db.rollback()
        retry_latest = True

    finally:
        lock.release()

    if retry_latest:
        _queue_sharepoint_concurrency_retry(docname)


def _run_engineering_legals_sharepoint_sync(docname: str):
    expected_version = None
    try:
        if not docname:
            return

        if not frappe.db.exists("Engineering Legals", docname):
            return

        doc = frappe.get_doc("Engineering Legals", docname)
        expected_version = _sharepoint_version(doc)

        if not getattr(doc, "attach_paper", None):
            _mark_sharepoint_sync_failure(docname, expected_version, "Attach Paper is empty.")
            return

        file_row = frappe.get_value(
            "File",
            {
                "attached_to_doctype": doc.doctype,
                "attached_to_name": doc.name,
                "file_url": doc.attach_paper,
                "is_folder": 0,
            },
            ["name"],
            as_dict=True,
            order_by="creation desc",
        )

        if not file_row:
            # Preserve the original attachment recovery workaround,
            # but never replace an existing attachment blindly.
            candidates = frappe.get_all(
                "File",
                filters={
                    "attached_to_doctype": doc.doctype,
                    "attached_to_name": doc.name,
                    "is_folder": 0,
                },
                fields=["name", "file_url", "attached_to_field"],
                order_by="creation desc",
            )

            candidates = [
                row for row in candidates
                if row.file_url
                and row.attached_to_field in (None, "", "attach_paper")
            ]

            if not candidates:
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "No File row found for attached document.",
                )
                return

            if len({row.file_url for row in candidates}) != 1:
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "Conflicting attachment references require review.",
                )
                return

            if frappe.db.exists(
                "File",
                {"file_url": doc.attach_paper, "is_folder": 0},
            ):
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "Existing attachment has no matching File linkage.",
                )
                return

            # Do not overwrite an existing physical attachment
            # simply because its File metadata is missing.
            from pathlib import Path
            from urllib.parse import unquote

            requested_url = unquote(doc.attach_paper)

            if requested_url.startswith("/private/files/"):
                root = Path(
                    frappe.get_site_path("private", "files")
                ).resolve()
                relative = requested_url[len("/private/files/"):]
            elif requested_url.startswith("/files/"):
                root = Path(
                    frappe.get_site_path("public", "files")
                ).resolve()
                relative = requested_url[len("/files/"):]
            else:
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "Unsupported attachment URL requires review.",
                )
                return

            requested_path = (root / relative).resolve()

            if not requested_path.is_relative_to(root):
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "Invalid attachment path.",
                )
                return

            try:
                requested_path.stat()
            except FileNotFoundError:
                pass
            else:
                _mark_sharepoint_sync_failure(
                    docname, expected_version,
                    "Original physical attachment exists without linkage.",
                )
                return

            file_row = candidates[0]

        file_doc = frappe.get_doc("File", file_row.name)

        if (
            not file_doc.is_private
            or not (file_doc.file_url or "").startswith("/private/files/")
        ):
            _mark_sharepoint_sync_failure(
                docname, expected_version,
                "Engineering Legals requires a private attachment.",
            )
            return

        if file_doc.is_remote_file or not file_doc.exists_on_disk():
            _mark_sharepoint_sync_failure(
                docname, expected_version,
                "The physical attachment is unavailable.",
            )
            return

        # Retain the original DocType recovery functionality
        # only after validating the replacement attachment.
        # Lock briefly and verify the version before any recovery.
        _assert_sharepoint_version(docname, expected_version)

        if doc.attach_paper != file_doc.file_url:
            frappe.db.set_value(
                "Engineering Legals",
                docname,
                "attach_paper",
                file_doc.file_url,
                update_modified=False,
            )

            doc.attach_paper = file_doc.file_url
            expected_version = _sharepoint_version(doc)

        # Release the database row lock before external network requests.
        frappe.db.commit()

        upload_engineering_legals_to_sharepoint(doc, source_file_doc=file_doc)
        _mark_sharepoint_sync_success(docname, expected_version)
        record_sharepoint_status(f"Engineering Legals {docname}")

        try:
            move_engineering_legal_file_to_folder(doc)
        except Exception:
            frappe.log_error(
                title="Engineering Legals file move warning",
                message=frappe.get_traceback(),
            )

    except SharePointVersionChanged:
        frappe.db.rollback()
        raise

    except Exception as e:
        frappe.db.rollback()

        if expected_version is None:
            raise

        _mark_sharepoint_sync_failure(docname, expected_version, frappe.get_traceback())
        record_sharepoint_status(f"Engineering Legals {docname}", error=str(e) or type(e).__name__)
        frappe.log_error(
            title="Engineering Legals background SharePoint sync failed",
            message=frappe.get_traceback(),
        )


def queue_unsynced_engineering_legals():
    rows = frappe.get_all(
        "Engineering Legals",
        filters={
            "attach_paper": ["is", "set"],
            "sharepoint_synced": 0,
            "docstatus": 1,
        },
        pluck="name",
        order_by="modified asc",
        limit_page_length=200,
    )

    for name in rows:
        frappe.enqueue(
            "engineering.engineering.doctype.engineering_legals.engineering_legals.run_engineering_legals_sharepoint_sync",
            queue="short",
            timeout=300,
            enqueue_after_commit=False,
            docname=name,
        )


def supplier_has_permission(
    doc, ptype=None, user=None, debug=False
):
    from engineering.controllers.engineering_legals_rules import (
        deny_legals_supplier_permission,
        has_legals_supplier_asset_access,
        is_legals_supplier_restricted,
    )

    user = user or frappe.session.user

    if not is_legals_supplier_restricted(user):
        return True

    if ptype == "share":
        return deny_legals_supplier_permission(doc, user)

    if has_legals_supplier_asset_access(doc.fleet_number, user):
        return True

    return deny_legals_supplier_permission(doc, user)


def supplier_permission_query_conditions(user=None):
    from engineering.controllers.engineering_legals_rules import (
        is_legals_supplier_restricted,
        legals_supplier_asset_condition,
    )

    user = user or frappe.session.user

    if not is_legals_supplier_restricted(user):
        return ""

    return legals_supplier_asset_condition(
        "`tabEngineering Legals`.`fleet_number`",
        user,
    )
