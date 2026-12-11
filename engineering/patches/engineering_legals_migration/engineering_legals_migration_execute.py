"""Read-only Engineering Legals migration preparation."""

import json
import hashlib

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
