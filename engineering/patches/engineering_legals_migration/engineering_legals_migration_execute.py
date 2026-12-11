"""Controlled Engineering Legals migration execution.

Administrator-only, dedicated maintenance process.
Not whitelisted and not an automatic deployment patch.
"""

import os
import json
import hashlib
from pathlib import Path

import frappe

from engineering.patches.engineering_legals_migration.engineering_legals_attachment_migration import (
    _require_administrator,
)

from engineering.patches.engineering_legals_migration import (
    engineering_legals_privacy_migration as privacy,
    engineering_legals_migration_preflight as preflight,
)


def _plan_digest(mode, plan):
    payload = json.dumps(
        {"mode": mode, "plan": plan},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode("utf-8")

    return hashlib.sha256(payload).hexdigest()


def prepare_one(mode, url):
    _require_administrator()

    methods = {
        "native": privacy.preview_public_attachment,
        "shared_hash": privacy.preview_shared_hash_attachment,
        "isolated": privacy.preview_isolated_public_attachment,
    }

    if mode not in methods:
        frappe.throw("Unsupported migration mode.")

    plan = methods[mode](url)

    result = preflight.scan_migration_references([plan])

    if (
        result["scan_errors"]
        or result["unexpected_references"]
    ):
        frappe.throw("Migration reference check failed.")

    return {
        "site": frappe.local.site,
        "mode": mode,
        "plan": plan,
        "approval_digest": _plan_digest(mode, plan),
        "approved": False,
    }


def execute_one(
    mode,
    url,
    expected_site,
    approved_digest,
    backup_reference,
    journal_dir,
    references_verified=False,
    maintenance_confirmed=False,
):
    _require_administrator()

    if frappe.local.site != expected_site:
        frappe.throw("Migration site mismatch.")

    if (
        references_verified is not True
        or maintenance_confirmed is not True
        or not backup_reference
    ):
        frappe.throw(
            "Backup, maintenance and reference approval required."
        )

    # Dedicated transaction only.
    frappe.db.rollback()

    prepared = prepare_one(mode, url)

    if prepared["approval_digest"] != approved_digest:
        frappe.throw(
            "Migration plan has changed. Fresh approval required."
        )


    return _execute_prepared(
        mode, url, expected_site, approved_digest,
        backup_reference, journal_dir, prepared,
    )


def _execute_prepared(
    mode, url, expected_site, approved_digest,
    backup_reference, journal_dir, prepared,
):
    _require_administrator()

    plan = prepared["plan"]

    directory = Path(journal_dir).resolve(strict=True)

    if not directory.is_dir():
        frappe.throw("Journal directory is unavailable.")

    info = directory.stat()

    if info.st_uid != os.getuid() or info.st_mode & 0o077:
        frappe.throw(
            "Journal directory must be privately owned and secured."
        )

    journal_id = hashlib.sha256(
        (expected_site + "|" + url).encode()
    ).hexdigest()

    journal = directory / (journal_id + ".jsonl")

    # Existing journals require reconciliation, not blind retries.
    fd = os.open(
        journal,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )

    with os.fdopen(fd, "w") as stream:

        def record(status, details=None):
            stream.write(json.dumps({
                "timestamp": frappe.utils.now(),
                "site": expected_site,
                "status": status,
                "details": details,
            }, default=str) + "\n")

            stream.flush()
            os.fsync(stream.fileno())

        record("intent", {
            "mode": mode,
            "plan": plan,
            "approval_digest": approved_digest,
            "backup_reference": backup_reference,
        })

        directory_fd = os.open(directory, os.O_RDONLY)

        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)

        commit_started = False

        try:
            if mode == "native":
                method = privacy.apply_public_attachment
            else:
                method = privacy.apply_shared_hash_attachment

            result = method(
                approved_plan=plan,
                expected_site=expected_site,
                references_verified=True,
                maintenance_confirmed=True,
            )

            if result["status"] != "migrated":
                frappe.throw(
                    "Unexpected migration state requires review."
                )

            record("validated", result)

            record("commit_started")

            commit_started = True

            frappe.db.commit()

            record("committed", result)

            return result

        except Exception as error:

            if commit_started:
                # Commit may have succeeded.
                # Do not automatically reverse physical files.
                record("outcome_unknown", {
                    "error": type(error).__name__,
                })

            else:
                try:
                    frappe.db.rollback()
                except Exception:
                    record("rollback_requires_review")
                    raise

                record("rolled_back", {
                    "error": type(error).__name__,
                })

            raise




def _validate_native_batch(batch, expected_site, approved_digest):

    payload = dict(batch)
    supplied_digest = payload.pop("batch_digest", None)

    calculated = hashlib.sha256(json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode()).hexdigest()

    if not (
        calculated == supplied_digest == approved_digest
    ):
        frappe.throw("Batch approval digest mismatch.")

    if (
        batch.get("pull_request") != 180
        or batch.get("site") != expected_site
        or batch.get("approved") is not False
        or batch.get("execution_enabled") is not False
    ):
        frappe.throw("Invalid batch approval manifest.")

    entries = batch.get("entries", [])

    if not entries:
        frappe.throw("Empty migration batch.")

    hashes = set()
    urls = set()
    references = set()
    files = set()

    for row in entries:

        if row.get("mode") != "native":
            frappe.throw("Native migration groups only.")

        plan = row["plan"]

        if plan["site"] != expected_site:
            frappe.throw("Attachment site mismatch.")

        if _plan_digest("native", plan) != row["approval_digest"]:
            frappe.throw("Individual approval digest mismatch.")

        content_hash = plan["content_hash"].lower()

        if content_hash in hashes:
            frappe.throw("Repeated content hash.")

        hashes.add(content_hash)

        for url in (plan["url"], plan["private_url"]):

            normalized = preflight._normalize_url(url)

            if not normalized or normalized in urls:
                frappe.throw("Overlapping attachment URLs.")

            urls.add(normalized)

        for ref in plan["references"]:

            identity = (ref["doctype"], ref["name"])

            if identity in references:
                frappe.throw("Overlapping document references.")

            references.add(identity)

        for file in plan["files"]:

            if file["name"] in files:
                frappe.throw("Overlapping File records.")

            files.add(file["name"])

    return entries


def _fresh_native_plan(row):

    fresh = privacy.preview_public_attachment(
        row["plan"]["url"]
    )

    if _plan_digest("native", fresh) != row["approval_digest"]:
        frappe.throw("Attachment plan changed.")

    return fresh


def _file_sha256(path):

    digest = hashlib.sha256()

    with path.open("rb") as stream:
        for block in iter(
            lambda: stream.read(1024 * 1024), b""
        ):
            digest.update(block)

    return digest.hexdigest()


def execute_native_batch(
    batch,
    expected_site,
    approved_digest,
    database_backup,
    attachment_backups,
    journal_dir,
    references_verified=False,
    maintenance_confirmed=False,
):
    """Execute independent native migrations in isolated maintenance.

    Each group commits separately. Stop on the first failure.
    Never retry an uncertain execution without reconciliation.
    """

    _require_administrator()

    if (
        frappe.local.site != expected_site
        or references_verified is not True
        or maintenance_confirmed is not True
        or not frappe.conf.get("maintenance_mode")
    ):
        frappe.throw("Isolated maintenance approval required.")

    database = Path(database_backup)

    if (
        not database.is_file()
        or database.is_symlink()
        or database.stat().st_size == 0
    ):
        frappe.throw("Database backup unavailable.")

    entries = _validate_native_batch(
        batch, expected_site, approved_digest
    )

    expected_urls = {
        row["plan"]["url"] for row in entries
    }

    if set(attachment_backups) != expected_urls:
        frappe.throw("Attachment backup inventory mismatch.")

    frappe.db.rollback()

    fresh_plans = [
        _fresh_native_plan(row) for row in entries
    ]

    scan = preflight.scan_migration_references(fresh_plans)

    if (
        scan["scan_errors"]
        or scan["unexpected_references"]
    ):
        frappe.throw("Consolidated reference preflight failed.")

    # Verify every attachment backup before the first write.

    for plan in fresh_plans:

        item = attachment_backups[plan["url"]]
        backup = Path(item["backup"])

        if (
            not backup.is_file()
            or backup.is_symlink()
            or backup.stat().st_size != plan["size"]
            or _file_sha256(backup) != plan["sha256"]
        ):
            frappe.throw("Attachment backup integrity failed.")

    frappe.db.rollback()

    results = []

    for index, row in enumerate(entries, start=1):

        # Refresh after each independently committed group.

        frappe.db.rollback()

        plan = _fresh_native_plan(row)

        item = attachment_backups[plan["url"]]

        source, destination, private_url = privacy._paths(
            plan["url"]
        )

        if (
            source.stat().st_ino != item["inode"]
            or source.stat().st_dev != item["device"]
            or destination.exists()
        ):
            frappe.throw("Physical attachment state changed.")

        prepared = {
            "site": expected_site,
            "mode": "native",
            "plan": plan,
            "approval_digest": row["approval_digest"],
            "approved": False,
        }

        result = _execute_prepared(
            mode="native",
            url=plan["url"],
            expected_site=expected_site,
            approved_digest=row["approval_digest"],
            backup_reference=(
                str(database) + " | " + item["backup"]
            ),
            journal_dir=journal_dir,
            prepared=prepared,
        )

        if (
            source.exists()
            or not destination.is_file()
            or destination.stat().st_ino != item["inode"]
            or destination.stat().st_dev != item["device"]
            or destination.stat().st_size != plan["size"]
            or _file_sha256(destination) != plan["sha256"]
        ):
            frappe.throw("Committed physical verification failed.")

        for ref in plan["references"]:

            value = frappe.db.get_value(
                ref["doctype"],
                ref["name"],
                "attach_paper",
            )

            if value != private_url:
                frappe.throw("Committed document reference mismatch.")

        for original in plan["files"]:

            current = frappe.db.get_value(
                "File",
                original["name"],
                [
                    "file_url",
                    "is_private",
                    "attached_to_doctype",
                    "attached_to_name",
                    "attached_to_field",
                    "content_hash",
                    "file_size",
                ],
                as_dict=True,
            )

            if not current or (
                current.file_url != private_url
                or int(current.is_private or 0) != 1
                or current.attached_to_doctype
                    != original["attached_to_doctype"]
                or current.attached_to_name
                    != original["attached_to_name"]
                or current.attached_to_field != "attach_paper"
                or current.content_hash != plan["content_hash"]
                or int(current.file_size or 0) != plan["size"]
            ):
                frappe.throw("Committed File metadata mismatch.")

        if frappe.db.exists(
            "File", {"file_url": plan["url"]}
        ):
            frappe.throw("Old public File metadata remains.")

        if frappe.db.count(
            "File", {"file_url": private_url}
        ) != len(plan["files"]):
            frappe.throw("Private File record count mismatch.")

        results.append({
            "plan": plan,
            "result": result,
        })

        if index % 100 == 0 or index == len(entries):
            print(
                f"Groups committed and verified: {index}/{len(entries)}",
                flush=True,
            )

    frappe.db.rollback()

    return results
