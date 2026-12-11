"""Once-off Engineering Legals historical attachment migration."""

import os
import json
import hashlib

from pathlib import Path

import frappe

from . import engineering_legals_attachment_migration as linkage
from . import engineering_legals_privacy_migration as privacy
from . import engineering_legals_migration_preflight as preflight
from .engineering_legals_migration_execute import _plan_digest


def _require(condition, message):
    if not condition:
        frappe.throw(message)


def _sha256(path):
    digest = hashlib.sha256()

    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)

    return digest.hexdigest()


def _verify_backup(item, expected_sha256):

    path = Path(item)

    _require(
        path.is_absolute()
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_size > 0,
        "Migration backup is unavailable.",
    )

    _require(
        _sha256(path) == expected_sha256,
        "Migration backup checksum mismatch.",
    )


def _validate_privacy_group_overlaps(privacy_plans):
    """Reject overlapping File records, hashes and attachment URLs."""

    seen_content_hashes = set()
    seen_urls = set()
    seen_files = set()

    for mode, plan in privacy_plans:

        content_hash = plan["content_hash"].lower()

        _require(
            content_hash
            and content_hash not in seen_content_hashes,
            "Overlapping migration content hashes.",
        )

        seen_content_hashes.add(content_hash)

        for url in (
            plan["url"],
            plan["private_url"],
        ):

            normalized = preflight._normalize_url(url)

            _require(
                normalized and normalized not in seen_urls,
                "Overlapping migration attachment URLs.",
            )

            seen_urls.add(normalized)

        for row in plan["files"]:

            name = row["name"]

            _require(
                name and name not in seen_files,
                "Overlapping migration File records.",
            )

            seen_files.add(name)


def _prepare_approved_manifest(manifest):
    """Validate every approved operation before making changes."""

    _require(
        manifest["site"] == frappe.local.site,
        "Migration site mismatch.",
    )

    _require(
        manifest["approved"] is True
        and manifest["references_verified"] is True
        and manifest["maintenance_confirmed"] is True,
        "Explicit migration approval is required.",
    )

    database_backup = manifest["database_backup"]

    _verify_backup(
        database_backup["path"],
        database_backup["sha256"],
    )

    privacy_methods = {
        "native": privacy.preview_public_attachment,
        "shared_hash": privacy.preview_shared_hash_attachment,
        "isolated": privacy.preview_isolated_public_attachment,
    }

    privacy_plans = []
    linkage_plans = []

    seen_urls = set()
    seen_hashes = set()
    seen_targets = set()

    for row in manifest["privacy"]:

        mode = row["mode"]

        _require(
            mode in privacy_methods,
            "Unsupported privacy migration mode.",
        )

        url = row["plan"]["url"]

        current = privacy_methods[mode](url)

        _require(
            _plan_digest(mode, current)
            == row["approval_digest"]
            == _plan_digest(mode, row["plan"]),
            "Approved privacy migration plan has changed.",
        )

        _require(
            url not in seen_urls
            and current["sha256"] not in seen_hashes,
            "Overlapping privacy migration groups.",
        )

        seen_urls.add(url)
        seen_hashes.add(current["sha256"])

        for ref in current["references"]:

            target = (ref["doctype"], ref["name"])

            _require(
                target not in seen_targets,
                "Overlapping migration document references.",
            )

            seen_targets.add(target)

        _verify_backup(
            row["backup"],
            current["sha256"],
        )

        privacy_plans.append((mode, current))

    for row in manifest["linkage"]:

        _require(
            row["business_verified"] is True,
            "Historical linkage requires business approval.",
        )

        target = (row["doctype"], row["name"])

        _require(
            target not in seen_targets,
            "Overlapping historical linkage operations.",
        )

        current = linkage.preview_missing_linkage(
            row["doctype"],
            row["name"],
            row["source_file"],
        )

        _require(
            _plan_digest("linkage", current)
            == row["approval_digest"],
            "Approved historical linkage plan has changed.",
        )

        _require(
            current["status"] == "approval_required"
            and current["docstatus"] != 2
            and current["sha256"] not in seen_hashes,
            "Historical linkage requires separate review.",
        )

        _verify_backup(
            row["backup"],
            current["sha256"],
        )

        seen_targets.add(target)
        linkage_plans.append((row, current))

    _validate_privacy_group_overlaps(privacy_plans)

    if privacy_plans:

        result = preflight.scan_migration_references(
            [plan for _, plan in privacy_plans]
        )

        _require(
            not result["scan_errors"]
            and not result["unexpected_references"],
            "Migration reference preflight failed.",
        )

    return linkage_plans, privacy_plans


def _current_migration_candidates():
    """Identify outstanding historical attachment references."""

    candidates = set()

    doctypes = (
        "Engineering Legals",
        "Engineering Legals supplier Portal Draft",
    )

    for doctype in doctypes:

        rows = frappe.db.sql(
            f"""
            SELECT
                parent.name,
                parent.attach_paper AS url,
                NOT EXISTS (
                    SELECT 1
                    FROM `tabFile` AS attachment
                    WHERE attachment.attached_to_doctype = %s
                    AND BINARY attachment.attached_to_name
                        = BINARY parent.name
                    AND BINARY attachment.file_url
                        = BINARY parent.attach_paper
                ) AS missing_linkage
            FROM `tab{doctype}` AS parent
            WHERE COALESCE(parent.attach_paper, '') != ''
            """,
            (doctype,),
            as_dict=True,
        )

        for row in rows:

            if (
                row["url"].startswith("/files/")
                or int(row["missing_linkage"])
            ):
                candidates.add((
                    doctype,
                    row["name"],
                    row["url"],
                ))

    return candidates


def _validate_manifest_coverage(
    candidates,
    linkage_plans,
    privacy_plans,
    held,
):
    """Require explicit classification of every candidate."""

    classified = set()

    def add(key):

        _require(
            key not in classified,
            "Duplicate migration classification.",
        )

        _require(
            key in candidates,
            "Migration classification is stale or unexpected.",
        )

        classified.add(key)

    for row, plan in linkage_plans:

        add((
            row["doctype"],
            row["name"],
            plan["url"],
        ))

    for _, plan in privacy_plans:

        for ref in plan["references"]:

            add((
                ref["doctype"],
                ref["name"],
                plan["url"],
            ))

    for row in held:

        _require(
            isinstance(row.get("reason"), str)
            and bool(row["reason"].strip()),
            "Held migration reference requires a reason.",
        )

        add((
            row["doctype"],
            row["name"],
            row["url"],
        ))

    missing = candidates - classified

    _require(
        not missing,
        f"Migration manifest has {len(missing)} "
        "unclassified historical references.",
    )


def _apply_approved_plans(linkage_plans, privacy_plans):
    """Apply approved operations without independent commits."""

    site = frappe.local.site

    for row, plan in linkage_plans:

        result = linkage.repair_missing_linkage(
            doctype=row["doctype"],
            name=row["name"],
            source_file=row["source_file"],
            expected_site=site,
            approved_url=plan["url"],
            approved_sha256=plan["sha256"],
            approved_modified=plan["modified"],
            business_verified=True,
        )

        _require(
            result["status"] == "repaired",
            "Unexpected historical linkage result.",
        )

    for mode, plan in privacy_plans:

        method = (
            privacy.apply_public_attachment
            if mode == "native"
            else privacy.apply_shared_hash_attachment
        )

        result = method(
            approved_plan=plan,
            expected_site=site,
            references_verified=True,
            maintenance_confirmed=True,
        )

        _require(
            result["status"] == "migrated",
            "Unexpected privacy migration result.",
        )

    # The native patch handler owns the final commit.
    # Do not commit here.


def _write_intent(directory, manifest_digest, manifest):
    """Record durable intent before changing database or files."""

    path = directory / "migration_intent.json"

    fd = os.open(
        path,
        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        0o600,
    )

    with os.fdopen(fd, "w") as stream:

        json.dump(
            {
                "site": frappe.local.site,
                "manifest_sha256": manifest_digest,
                "manifest": manifest,
            },
            stream,
            indent=2,
        )

        stream.flush()
        os.fsync(stream.fileno())

    directory_fd = os.open(directory, os.O_RDONLY)

    try:
        os.fsync(directory_fd)
    finally:
        os.close(directory_fd)


def _can_skip_empty_migration():
    """Skip only when no historical work or migration state exists."""

    if frappe.conf.get(
        "engineering_legals_migration_manifest_sha256"
    ):
        return False

    directory = Path(
        frappe.get_site_path(
            "private",
            "engineering_legals_migration",
        )
    )

    # Existing migration state must never be bypassed.
    # lexists also detects broken symbolic links.
    if os.path.lexists(directory):
        return False

    return not _current_migration_candidates()


def execute():
    """Apply the approved Engineering Legals historical backfill."""

    linkage._require_administrator()

    if _can_skip_empty_migration():
        print(
            "Engineering Legals migration: "
            "no historical corrections required.",
            flush=True,
        )
        return

    _require(
        frappe.conf.get("maintenance_mode"),
        "Engineering Legals migration requires maintenance mode.",
    )

    directory = Path(
        frappe.get_site_path(
            "private",
            "engineering_legals_migration",
        )
    )

    _require(
        directory.is_dir()
        and not directory.is_symlink(),
        "Approved migration directory is unavailable.",
    )

    info = directory.stat()

    _require(
        info.st_uid == os.getuid()
        and not info.st_mode & 0o077,
        "Migration directory must be privately secured.",
    )

    manifest_path = directory / "approved_manifest.json"

    _require(
        manifest_path.is_file()
        and not manifest_path.is_symlink(),
        "Approved migration manifest is unavailable.",
    )

    manifest_bytes = manifest_path.read_bytes()

    actual_digest = hashlib.sha256(
        manifest_bytes
    ).hexdigest()

    approved_digest = frappe.conf.get(
        "engineering_legals_migration_manifest_sha256"
    )

    _require(
        approved_digest
        and actual_digest == approved_digest,
        "Migration manifest approval checksum mismatch.",
    )

    _require(
        not (directory / "migration_intent.json").exists(),
        "Previous migration attempt requires reconciliation.",
    )

    manifest = json.loads(manifest_bytes)

    _require(
        manifest["schema_version"] == 1
        and isinstance(manifest["held"], list),
        "Unsupported migration manifest.",
    )

    linkage_plans, privacy_plans = (
        _prepare_approved_manifest(manifest)
    )

    _validate_manifest_coverage(
        _current_migration_candidates(),
        linkage_plans,
        privacy_plans,
        manifest["held"],
    )

    _write_intent(
        directory,
        actual_digest,
        manifest,
    )

    _apply_approved_plans(
        linkage_plans,
        privacy_plans,
    )

    print(
        "Engineering Legals migration validated:",
        len(linkage_plans), "linkage repairs;",
        len(privacy_plans), "privacy migrations;",
        len(manifest["held"]), "held exceptions.",
        flush=True,
    )

    # Frappe's patch handler records the Patch Log and commits.
    # The durable intent remains available for reconciliation.
