"""Read-only reference checks for approved attachment migration planning."""

import posixpath

from collections import defaultdict
from urllib.parse import unquote, urlsplit

import frappe

from engineering.patches.engineering_legals_migration.engineering_legals_attachment_migration import (
    _require_administrator,
)


def _normalize_url(value):
    if not isinstance(value, str):
        return None

    try:
        value = unquote(urlsplit(value.strip()).path)
    except ValueError:
        return None

    if not value.startswith("/"):
        return None

    return posixpath.normpath(value).casefold()


def _identifier(value):
    return "`" + value.replace("`", "``") + "`"


def scan_migration_references(plans):
    _require_administrator()

    expected = defaultdict(set)
    tracked = defaultdict(set)

    for plan in plans:

        old = _normalize_url(plan["url"])
        new = _normalize_url(plan["private_url"])

        if not old or not new or old == new:
            frappe.throw("Invalid migration URL pair.")

        tracked[old].add(plan["url"])
        tracked[new].add(plan["url"])

        for ref in plan["references"]:
            expected[old].add((
                ref["doctype"],
                ref["name"],
                "attach_paper",
            ))

        for row in plan["files"]:
            expected[old].add((
                "File",
                row["name"],
                "file_url",
            ))

    schema = defaultdict(set)

    for row in frappe.db.sql("""
        SELECT TABLE_NAME, COLUMN_NAME
        FROM information_schema.COLUMNS
        WHERE TABLE_SCHEMA = DATABASE()
    """, as_dict=True):

        schema[row.TABLE_NAME].add(
            row.COLUMN_NAME
        )

    unexpected = defaultdict(list)
    errors = []
    scanned = 0

    def inspect(dt, name, field, value):

        key = _normalize_url(value)

        if key not in tracked:
            return

        identity = (dt, name, field)

        if identity in expected[key]:
            return

        for url in tracked[key]:
            unexpected[url].append({
                "doctype": dt,
                "name": name,
                "field": field,
            })

    for dt in frappe.get_all(
        "DocType", pluck="name"
    ):

        table = "tab" + dt

        if "name" not in schema.get(table, set()):
            continue

        try:
            meta = frappe.get_meta(dt)

            fields = sorted({
                df.fieldname
                for df in meta.fields
                if (
                    df.fieldtype in (
                        "Attach",
                        "Attach Image",
                    )
                    or (
                        df.fieldtype == "Data"
                        and df.options == "URL"
                    )
                )
                and df.fieldname in schema[table]
            })

            if dt == "File":
                fields = sorted(
                    set(fields)
                    | (
                        {"file_url", "thumbnail_url"}
                        & schema[table]
                    )
                )

            if not fields:
                continue

            columns = ", ".join(
                _identifier(field) for field in fields
            )

            conditions = " OR ".join(
                _identifier(field) + " LIKE %s"
                for field in fields
            )

            query = (
                f"SELECT name, {columns} "
                f"FROM {_identifier(table)} "
                f"WHERE {conditions}"
            )

            rows = frappe.db.sql(
                query,
                tuple("%files%" for _ in fields),
                as_dict=True,
            )

            for row in rows:
                for field in fields:
                    inspect(
                        dt,
                        row.name,
                        field,
                        row.get(field),
                    )

            scanned += 1

        except Exception as error:

            errors.append({
                "doctype": dt,
                "error": type(error).__name__,
            })

    for row in frappe.db.sql("""
        SELECT doctype, field, value
        FROM `tabSingles`
        WHERE value LIKE %s
    """, ("%files%",), as_dict=True):

        inspect(
            row.doctype,
            row.doctype,
            row.field,
            row.value,
        )

    return {
        "site": frappe.local.site,
        "doctypes_scanned": scanned,
        "scan_errors": errors,
        "unexpected_references": dict(unexpected),
        "scope": "Structured attachment and URL fields, File metadata and Singles",
        "approved": False,
    }
