"""Annotate historical Bell measurements without changing their source evidence.

Run after the reading DocType has been synced. Maintenance must pause Bell
writers for the duration; the advisory lock serializes migration invocations,
while row locks protect the complete read/plan/write transaction.
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from engineering.controllers.bell_measurement_identity import measurement_identity, measurement_title


DOCTYPE = "Bell Operating Hours Reading"
MIGRATION_LOCK = "bell_measurement_identity_migration"
METADATA_FIELDS = ("measurement_identity", "duplicate_of", "measurement_conflict")


def _meter(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        meter = Decimal(str(value))
    except (ValueError, TypeError, InvalidOperation):
        return None
    return meter if meter.is_finite() and meter >= 0 else None


def _order_time(value):
    try:
        stamp = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # Frappe stores naive local timestamps; use a common ordering zone for
        # historical timestamps that happen to include offsets.
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone(timedelta(hours=2)))
        return stamp.astimezone(timezone.utc).replace(tzinfo=None)
    except (ValueError, TypeError, OverflowError):
        return datetime.max


def build_plan(readings, schedules):
    """Return deterministic metadata updates; never mutate the supplied rows."""
    updates = {}
    groups = defaultdict(list)
    counts = dict(duplicates=0, conflicting_groups=0, canonical=0, ineligible=0)
    conflicts = []
    for row in readings:
        name = row["name"]
        if name in updates:
            raise ValueError(f"Duplicate reading name in migration input: {name}")
        updates[name] = dict(measurement_identity=None, duplicate_of=None, measurement_conflict=0)
        meter = _meter(row.get("operating_hours"))
        identity = None
        if (row.get("import_status") == "Success" and row.get("import_failed") in (None, 0, False, "0", "")
                and meter is not None and str(row.get("site") or "").strip()
                and str(row.get("asset") or "").strip()):
            try:
                identity = measurement_identity(row["site"], row["asset"], row.get("source_measurement_timestamp"))
            except (ValueError, TypeError, OverflowError):
                pass
        if row.get("measurement_identity") and row["measurement_identity"] != identity:
            raise ValueError(f"Existing measurement identity does not match source evidence: {name}")
        if not identity:
            counts["ineligible"] += 1
            continue
        groups[identity].append((row, meter))

    for identity, members in sorted(groups.items()):
        if len({meter for _, meter in members}) > 1:
            names = sorted(row["name"] for row, _ in members)
            conflicts.append(names)
            counts["conflicting_groups"] += 1
            for name in names:
                updates[name]["measurement_conflict"] = 1
            continue

        def canonical_order(member):
            row = member[0]
            title, slot = measurement_title(row["asset"], row["source_measurement_timestamp"], row["site"], schedules)
            standard_name = bool(slot and slot.get("shift") in ("Day", "Night") and row["name"] == title)
            return (not standard_name, _order_time(row.get("retrieved_at")),
                    _order_time(row.get("creation")), row["name"])

        canonical = min(members, key=canonical_order)[0]["name"]
        updates[canonical]["measurement_identity"] = identity
        counts["canonical"] += 1
        for row, _ in members:
            if row["name"] != canonical:
                updates[row["name"]]["duplicate_of"] = canonical
                counts["duplicates"] += 1
    return dict(updates=updates, counts=counts, conflicts=sorted(conflicts))


def _has_unique_identity_index(db):
    indexes = defaultdict(list)
    for index in db.sql("SHOW INDEX FROM `tabBell Operating Hours Reading`", as_dict=True):
        if not index["Non_unique"]:
            indexes[index["Key_name"]].append(index)
    return any(len(parts) == 1 and parts[0]["Column_name"] == "measurement_identity"
               and parts[0].get("Sub_part") is None for parts in indexes.values())


def execute():
    """Backfill and verify in a transaction, then enforce nullable uniqueness."""
    import frappe

    if not frappe.db.table_exists(DOCTYPE):
        return dict(duplicates=0, conflicting_groups=0, canonical=0, ineligible=0)
    for field in METADATA_FIELDS:
        if not frappe.db.has_column(DOCTYPE, field):
            raise RuntimeError(f"Reload {DOCTYPE} before running Bell identity backfill: missing {field}")
    acquired = frappe.db.sql("SELECT GET_LOCK(%s, 0)", (MIGRATION_LOCK,))
    if not acquired or acquired[0][0] != 1:
        raise RuntimeError("Bell measurement identity migration is already running")
    try:
        rows = frappe.db.sql("SELECT * FROM `tabBell Operating Hours Reading` ORDER BY name FOR UPDATE", as_dict=True)
        schedules = frappe.get_all("Bell Operating Hours Schedule",
                                   filters={"parent": "API Bell Settings", "parenttype": "API Bell Settings",
                                            "parentfield": "operating_hours_schedule"},
                                   limit_page_length=0, fields=["site", "day_of_week", "shift", "shift_start", "shift_end", "pull_time", "enabled"])
        plan = build_plan(rows, schedules)
        # Release old identities first so deterministic canonical selection can
        # safely move an identity even when the unique index already exists.
        for row in rows:
            if row.get("measurement_identity") is not None:
                frappe.db.sql("UPDATE `tabBell Operating Hours Reading` SET measurement_identity=NULL WHERE name=%s", (row["name"],))
        for name, values in plan["updates"].items():
            frappe.db.sql("""UPDATE `tabBell Operating Hours Reading`
                SET measurement_identity=%s, duplicate_of=%s, measurement_conflict=%s WHERE name=%s""",
                          (values["measurement_identity"], values["duplicate_of"], values["measurement_conflict"], name))
        after = {row["name"]: row for row in frappe.db.sql("SELECT * FROM `tabBell Operating Hours Reading`", as_dict=True)}
        if set(after) != {row["name"] for row in rows}:
            raise RuntimeError("Reading set changed during Bell identity migration")
        for before in rows:
            current = after[before["name"]]
            if any(current.get(field) != value for field, value in before.items() if field not in METADATA_FIELDS):
                raise RuntimeError(f"Source evidence changed during Bell identity migration: {before['name']}")
            if any(current.get(field) != value for field, value in plan["updates"][before["name"]].items()):
                raise RuntimeError(f"Bell identity metadata verification failed: {before['name']}")
        if not _has_unique_identity_index(frappe.db):
            # Frappe commits before ALTER TABLE; all evidence checks precede it.
            frappe.db.add_unique(DOCTYPE, ["measurement_identity"])
        if not _has_unique_identity_index(frappe.db):
            raise RuntimeError("Bell measurement identity unique index is missing")
        frappe.db.commit()
        logger = frappe.logger("bell_measurement_identity")
        logger.info({"counts": plan["counts"], "conflicts": plan["conflicts"]})
        return plan["counts"]
    except Exception:
        frappe.db.rollback()
        raise
    finally:
        frappe.db.sql("SELECT RELEASE_LOCK(%s)", (MIGRATION_LOCK,))
