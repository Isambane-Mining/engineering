"""Controlled Engineering Legals migration execution.

Administrator-only, dedicated maintenance process.
Not whitelisted and not an automatic deployment patch.
"""

import os
import json
import hashlib
from pathlib import Path

import frappe

from engineering.controllers.engineering_legals_attachment_migration import (
    _require_administrator,
)

from engineering.controllers import (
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
