"""Approval-controlled historical Engineering Legals privacy migration.

Not a deployment patch or whitelisted endpoint.
Execute one approved URL group per transaction.
"""

import hashlib
import os
import stat
import posixpath
from urllib.parse import unquote, urlsplit
from pathlib import Path

import frappe

from engineering.patches.engineering_legals_migration.engineering_legals_attachment_migration import (
    TARGET_DOCTYPES,
    _require_administrator,
)


def _paths(url):
    if url.startswith("/private/files/"):
        filename = url[len("/private/files/"):]
        private = True
    elif url.startswith("/files/"):
        filename = url[len("/files/"):]
        private = False
    else:
        frappe.throw("Unsupported attachment URL.")

    if (
        not filename
        or filename != Path(filename).name
        or filename in {".", ".."}
        or "%" in filename
        or "\\" in filename
    ):
        frappe.throw("Attachment filename requires review.")

    public = Path(
        frappe.get_site_path("public", "files")
    ).resolve() / filename

    secured = Path(
        frappe.get_site_path("private", "files")
    ).resolve() / filename

    if public.is_symlink() or secured.is_symlink():
        frappe.throw("Symbolic link requires review.")

    return (
        secured if private else public,
        public if private else secured,
        "/private/files/" + filename,
    )


def _fingerprint(path):
    if not path.is_file():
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

    return sha256.hexdigest(), md5.hexdigest(), size


def _references(url, lock=False):
    references = []

    for dt in sorted(TARGET_DOCTYPES):
        query = f"""
            SELECT name, attach_paper, modified, docstatus
            FROM `tab{dt}`
            WHERE attach_paper = %s
            ORDER BY name
        """

        if lock:
            query += " FOR UPDATE"

        rows = frappe.db.sql(
            query, (url,), as_dict=True
        )

        for row in rows:
            if row.attach_paper != url:
                frappe.throw("Attachment URL mismatch.")

            if row.docstatus == 2:
                frappe.throw(
                    "Cancelled document requires review."
                )

            references.append({
                "doctype": dt,
                "name": row.name,
                "modified": str(row.modified),
            })

    return references


def _verified_attachment_field(row, url, lock=False):
    """Accept legacy empty fields only with exact parent evidence."""

    if row.attached_to_field == "attach_paper":
        return True

    if row.attached_to_field not in (None, ""):
        return False

    if (
        row.attached_to_doctype not in TARGET_DOCTYPES
        or not row.attached_to_name
    ):
        return False

    meta = frappe.get_meta(row.attached_to_doctype)

    fields = [
        df.fieldname
        for df in meta.get(
            "fields",
            {"fieldtype": ["in", ["Attach", "Attach Image"]]},
        )
    ]

    if "attach_paper" not in fields:
        return False

    parent = frappe.db.get_value(
        row.attached_to_doctype,
        row.attached_to_name,
        fields,
        as_dict=True,
        for_update=lock,
    )

    if not parent:
        return False

    matches = [
        field for field in fields
        if parent.get(field) == url
    ]

    return matches == ["attach_paper"]


def _validate_linkage_coverage(expected, linked):
    """Preserve existing duplicate metadata without creating more."""

    if not expected or set(linked) != expected:
        frappe.throw(
            "Missing or unexpected File linkages."
        )



def _isolated_private_url(url):
    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    _paths(url)

    suffix = Path(url).suffix

    if suffix and (
        len(suffix) > 16
        or not suffix[1:].isascii()
        or not suffix[1:].isalnum()
    ):
        frappe.throw("Attachment extension requires review.")

    digest = hashlib.sha256(url.encode("utf-8")).hexdigest()

    return "/private/files/legals-" + digest + suffix


def _migration_paths(url, paired_url=None):
    source, destination, private_url = _paths(url)

    if not paired_url:
        return source, destination, private_url

    if url.startswith("/files/"):
        if paired_url != _isolated_private_url(url):
            frappe.throw("Invalid isolated private destination.")

        destination = _paths(paired_url)[0]
        private_url = paired_url

    else:
        if url != _isolated_private_url(paired_url):
            frappe.throw("Invalid original public destination.")

        destination = _paths(paired_url)[0]

    return source, destination, private_url


def preview_isolated_public_attachment(url):
    _require_administrator()

    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    source, ordinary_destination, ordinary_url = _paths(url)

    if (
        not ordinary_destination.exists()
        and not frappe.db.exists(
            "File", {"file_url": ordinary_url}
        )
    ):
        frappe.throw("No original destination conflict.")

    private_url = _isolated_private_url(url)

    return _inspect(
        url,
        scoped=True,
        paired_url=private_url,
    )


def _inspect(
    url, lock=False, scoped=False, paired_url=None
):
    source, destination, private_url = _migration_paths(
        url, paired_url
    )

    if destination.exists():
        frappe.throw(
            "Alternate physical destination already exists."
        )

    sha256, md5, size = _fingerprint(source)

    private = int(url.startswith("/private/files/"))

    fields = [
        "name",
        "file_url",
        "is_private",
        "is_folder",
        "content_hash",
        "file_size",
        "attached_to_doctype",
        "attached_to_name",
        "attached_to_field",
    ]

    has_thumbnail = frappe.get_meta("File").has_field(
        "thumbnail_url"
    )

    if has_thumbnail:
        fields.append("thumbnail_url")

    columns = ", ".join(
        f"`{field}`" for field in fields
    )

    query = f"""
        SELECT {columns}
        FROM `tabFile`
        WHERE file_url = %s OR content_hash = %s
        ORDER BY name
    """

    if lock:
        query += " FOR UPDATE"

    files = frappe.db.sql(
        query, (url, md5), as_dict=True
    )

    if scoped:
        other_files = [
            row for row in files
            if row.file_url != url
        ]

        files = [
            row for row in files
            if row.file_url == url
        ]

        alternate_url = paired_url or (
            "/files/" + source.name
            if url.startswith("/private/files/")
            else private_url
        )

        if frappe.db.get_value(
            "File",
            {"file_url": alternate_url},
            "name",
            for_update=lock,
        ):
            frappe.throw(
                "Alternate destination metadata requires review."
            )

        protected_paths = {
            url.casefold(),
            alternate_url.casefold(),
        }

        for row in other_files:
            try:
                alias = posixpath.normpath(
                    unquote(
                        urlsplit(row.file_url or "").path
                    )
                ).casefold()
            except ValueError:
                frappe.throw(
                    "Unsupported shared attachment URL."
                )

            if alias in protected_paths:
                frappe.throw(
                    "Shared attachment path alias requires review."
                )

    if not files:
        frappe.throw("File metadata is missing.")

    references = _references(url, lock=lock)

    if not references:
        frappe.throw("No eligible document references.")

    expected = {
        (row["doctype"], row["name"])
        for row in references
    }

    linked = []

    for row in files:

        if (
            row.file_url != url
            or row.is_folder
            or int(row.is_private or 0) != private
            or (row.content_hash or "").lower() != md5
        ):
            frappe.throw(
                "Shared or inconsistent File metadata."
            )

        if row.file_size is None or int(row.file_size) != size:
            frappe.throw("Physical file size mismatch.")

        if has_thumbnail and row.thumbnail_url:
            frappe.throw(
                "Thumbnail reference requires review."
            )

        target = (
            row.attached_to_doctype,
            row.attached_to_name,
        )

        if (
            target not in expected
            or not _verified_attachment_field(row, url, lock=lock)
        ):
            frappe.throw(
                "External or unsupported attachment linkage."
            )

        linked.append(target)

    _validate_linkage_coverage(expected, linked)

    plan = {
        "site": frappe.local.site,
        "url": url,
        "private_url": private_url,
        "sha256": sha256,
        "content_hash": md5,
        "size": size,
        "files": [dict(row) for row in files],
        "references": references,
    }

    if scoped:
        plan["mode"] = "url_scoped"
        plan["other_files"] = [
            dict(row) for row in other_files
        ]

    return plan


def preview_public_attachment(url):
    _require_administrator()

    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    return _inspect(url)


def _identities(plan):
    return (
        sorted(
            (
                row["doctype"],
                row["name"],
            )
            for row in plan["references"]
        ),
        sorted(
            (
                row["name"],
                row["attached_to_doctype"],
                row["attached_to_name"],
                row["attached_to_field"] or "attach_paper",
            )
            for row in plan["files"]
        ),
    )


def _verify_moved_file_identity(original, destination):
    """Confirm the original physical file was preserved."""

    current = destination.stat()

    if (
        current.st_dev != original.st_dev
        or current.st_ino != original.st_ino
    ):
        frappe.throw(
            "Physical attachment identity changed."
        )


def apply_public_attachment(
    approved_plan,
    expected_site,
    references_verified=False,
    maintenance_confirmed=False,
):
    _require_administrator()

    if (
        frappe.local.site != expected_site
        or approved_plan.get("site") != expected_site
    ):
        frappe.throw("Migration site mismatch.")

    if references_verified is not True:
        frappe.throw(
            "External reference verification is required."
        )

    if maintenance_confirmed is not True:
        frappe.throw(
            "Approved maintenance window is required."
        )

    url = approved_plan["url"]

    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    source, destination, private_url = _paths(url)

    try:
        # Support repeat execution after a successful migration.
        if not source.exists() and destination.is_file():

            current = _inspect(private_url, lock=True)

            if (
                current["sha256"] != approved_plan["sha256"]
                or current["size"] != approved_plan["size"]
                or _identities(current)
                != _identities(approved_plan)
                or _references(url)
                or frappe.db.exists(
                    "File", {"file_url": url}
                )
            ):
                frappe.throw(
                    "Previously migrated group requires review."
                )

            return {
                "status": "already_migrated",
                "references": len(current["references"]),
            }

        current = _inspect(url, lock=True)

        if current != approved_plan:
            frappe.throw(
                "Approved migration plan has changed."
            )

        # Require a same-filesystem move.
        original_stat = source.stat()

        if original_stat.st_dev != destination.parent.stat().st_dev:
            frappe.throw(
                "Cross-filesystem migration requires review."
            )

        # Normalize only verified historical empty attachment fields.
        # All affected File and parent records have been locked.
        normalized = 0

        for row in current["files"]:
            if row["attached_to_field"] in (None, ""):
                frappe.db.set_value(
                    "File",
                    row["name"],
                    "attached_to_field",
                    "attach_paper",
                    update_modified=False,
                )
                normalized += 1

        primary = frappe.get_doc(
            "File", current["files"][0]["name"]
        )

        if primary.is_remote_file:
            frappe.throw("Remote attachment is unsupported.")

        # Reuse Frappe native privacy conversion.
        # Frappe also registers its physical rollback callback.
        primary.is_private = 1
        primary.save(ignore_permissions=True)

        if primary.file_url != private_url:
            frappe.throw(
                "Unexpected native privacy conversion result."
            )

        # Native conversion updates File rows by content hash.
        # Explicitly update every verified parent reference.
        for ref in current["references"]:

            value = frappe.db.get_value(
                ref["doctype"],
                ref["name"],
                "attach_paper",
                for_update=True,
            )

            if value == url:
                frappe.db.set_value(
                    ref["doctype"],
                    ref["name"],
                    "attach_paper",
                    private_url,
                    update_modified=True,
                )

            elif value != private_url:
                frappe.throw(
                    "Document attachment changed."
                )

        migrated = _inspect(private_url, lock=True)

        _verify_moved_file_identity(
            original_stat, destination
        )

        if any(
            row["attached_to_field"] != "attach_paper"
            for row in migrated["files"]
        ):
            frappe.throw(
                "Attachment field normalization failed."
            )

        if (
            migrated["sha256"] != current["sha256"]
            or migrated["size"] != current["size"]
            or _identities(migrated)
            != _identities(current)
            or source.exists()
            or _references(url)
            or frappe.db.exists(
                "File", {"file_url": url}
            )
        ):
            frappe.throw(
                "Post-migration verification failed."
            )

        # Commit is the approved caller's responsibility.
        return {
            "status": "migrated",
            "normalized_legacy_fields": normalized,
            "references": len(migrated["references"]),
            "private_url": private_url,
            "sha256": migrated["sha256"],
            "size": migrated["size"],
        }

    except Exception:
        # Full transaction rollback is required to invoke
        # Frappe's native physical file rollback callback.
        frappe.db.rollback()
        raise



def _move_without_copy(source, destination, register_rollback):
    """Move one physical inode without overwriting a destination."""

    source = Path(source)
    destination = Path(destination)

    original = source.lstat()

    if not stat.S_ISREG(original.st_mode):
        raise ValueError("Regular physical file required.")

    if original.st_nlink != 1:
        raise ValueError("Existing hard links require review.")

    if original.st_dev != destination.parent.stat().st_dev:
        raise ValueError("Cross-filesystem move is unsupported.")

    identity = (original.st_dev, original.st_ino)

    state = {"linked": False}

    def file_identity(path):
        value = path.lstat()
        return value.st_dev, value.st_ino

    def rollback():
        if not state["linked"]:
            return

        if file_identity(destination) != identity:
            raise RuntimeError(
                "Migration rollback destination changed."
            )

        if source.exists() or source.is_symlink():
            if file_identity(source) != identity:
                raise RuntimeError(
                    "Migration rollback refuses to overwrite a file."
                )
        else:
            os.link(
                destination, source,
                follow_symlinks=False,
            )

        destination.unlink()
        state["linked"] = False

    register_rollback(rollback)

    # os.link fails if the destination already exists.
    # Both paths briefly reference the same physical inode.
    os.link(
        source, destination,
        follow_symlinks=False,
    )

    state["linked"] = True

    if file_identity(destination) != identity:
        raise RuntimeError("Physical file identity changed.")

    source.unlink()


def preview_shared_hash_attachment(url):
    _require_administrator()

    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    plan = _inspect(url, scoped=True)

    if not plan["other_files"]:
        frappe.throw(
            "Use native migration for exclusive content hashes."
        )

    return plan


def apply_shared_hash_attachment(
    approved_plan,
    expected_site,
    references_verified=False,
    maintenance_confirmed=False,
):
    _require_administrator()

    if (
        frappe.local.site != expected_site
        or approved_plan.get("site") != expected_site
    ):
        frappe.throw("Migration site mismatch.")

    if (
        references_verified is not True
        or maintenance_confirmed is not True
    ):
        frappe.throw(
            "Reference verification and maintenance approval required."
        )

    if approved_plan.get("mode") != "url_scoped":
        frappe.throw("Incorrect migration plan.")

    url = approved_plan["url"]

    if not url.startswith("/files/"):
        frappe.throw("Public attachment URL required.")

    ordinary_url = _paths(url)[2]
    approved_destination = approved_plan["private_url"]

    paired_url = (
        approved_destination
        if approved_destination != ordinary_url
        else None
    )

    source, destination, private_url = _migration_paths(
        url, paired_url
    )

    try:
        if not source.exists() and destination.is_file():
            current = _inspect(
                private_url,
                lock=True,
                scoped=True,
                paired_url=url if paired_url else None,
            )

            if (
                current["sha256"] != approved_plan["sha256"]
                or current["size"] != approved_plan["size"]
                or _identities(current)
                != _identities(approved_plan)
                or current["other_files"]
                != approved_plan["other_files"]
                or _references(url)
                or frappe.db.exists("File", {"file_url": url})
            ):
                frappe.throw(
                    "Previously migrated group requires review."
                )

            return {
                "status": "already_migrated",
                "references": len(current["references"]),
            }

        current = _inspect(
            url,
            lock=True,
            scoped=True,
            paired_url=paired_url,
        )

        if current != approved_plan:
            frappe.throw(
                "Approved migration plan has changed."
            )

        if not paired_url and not current["other_files"]:
            frappe.throw("Shared content hash required.")

        original_stat = source.stat()

        _move_without_copy(
            source,
            destination,
            frappe.db.after_rollback.add,
        )

        # Deliberately update exact verified File identities.
        # Do not invoke native global content-hash conversion.
        for row in current["files"]:
            frappe.db.set_value(
                "File",
                row["name"],
                {
                    "file_url": private_url,
                    "is_private": 1,
                    "attached_to_field": "attach_paper",
                },
                update_modified=False,
            )

        for ref in current["references"]:
            value = frappe.db.get_value(
                ref["doctype"],
                ref["name"],
                "attach_paper",
                for_update=True,
            )

            if value != url:
                frappe.throw(
                    "Document attachment changed."
                )

            frappe.db.set_value(
                ref["doctype"],
                ref["name"],
                "attach_paper",
                private_url,
                update_modified=True,
            )

        migrated = _inspect(
            private_url,
            lock=True,
            scoped=True,
            paired_url=url if paired_url else None,
        )

        _verify_moved_file_identity(
            original_stat, destination
        )

        if (
            migrated["sha256"] != current["sha256"]
            or migrated["size"] != current["size"]
            or _identities(migrated)
            != _identities(current)
            or migrated["other_files"]
            != current["other_files"]
            or source.exists()
            or _references(url)
            or frappe.db.exists("File", {"file_url": url})
            or any(
                row["attached_to_field"] != "attach_paper"
                for row in migrated["files"]
            )
        ):
            frappe.throw(
                "Scoped migration verification failed."
            )

        return {
            "status": "migrated",
            "references": len(migrated["references"]),
            "unrelated_file_records_preserved":
                len(migrated["other_files"]),
            "private_url": private_url,
            "sha256": migrated["sha256"],
            "size": migrated["size"],
        }

    except Exception:
        frappe.db.rollback()
        raise
