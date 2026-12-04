"""Queue an exact-match, resumable enrichment of existing Bell fault events."""
import json
from collections import defaultdict
from datetime import timedelta, timezone

import frappe
from frappe.utils import get_datetime
from engineering.controllers.bell_additional import (
    BellAdditionalError, _credentials, _fetch_events, _diagnostic_fault_fields,
)
from engineering.controllers.bell_manual import manual_action

DT = "Bell Equipment Fault Codes"
RESULT_KEY = "bell_fault_severity_backfill_v1_result"


def execute():
    frappe.enqueue(
        "engineering.patches.backfill_bell_fault_severity_v1.run",
        queue="long", timeout=3600, enqueue_after_commit=True,
        job_name="Bell fault severity backfill v1",
    )


def utc_naive(value):
    value = get_datetime(value)
    return (value.astimezone(timezone.utc).replace(tzinfo=None)
            if value.tzinfo else value)


def event_key(pin, code, measured):
    return str(pin).strip(), str(code).strip(), utc_naive(measured)


def missing_values(current, matches):
    if len(matches) != 1:
        return {}
    severity, controller = next(iter(matches))
    values = {}
    if not current.get("severity") and severity:
        values["severity"] = severity
    if not current.get("fault_source") and controller:
        values["fault_source"] = controller
    return values


@manual_action("Backfill Bell Fault Severity")
def _guarded_run():
    settings = frappe.get_single("API Bell Settings")
    if not settings.enabled or not settings.fault_codes_enabled:
        return {"ok": False, "skipped": "Bell fault integration disabled"}
    fields = ["name", "asset", "pin", "fault_code", "occurred_at",
              "severity", "fault_source"]
    records = frappe.get_all(
        DT, filters={"record_type": "Fault Event", "import_status": "Success"},
        fields=fields, limit_page_length=0,
    )
    groups = defaultdict(list)
    result = dict(ok=True, eligible=0, updated=0, unmatched=0,
                  ambiguous=0, unchanged=0, invalid=0, failures=[])
    for row in records:
        if row.severity and row.fault_source:
            continue
        if not row.pin or not row.fault_code or not row.occurred_at:
            result["invalid"] += 1
            continue
        groups[row.pin].append(row)
        result["eligible"] += 1
    if not groups:
        return result
    token = _credentials(settings)
    stamp = lambda value: value.strftime("%Y-%m-%dT%H:%M:%SZ")
    for pin, rows in groups.items():
        # Fetch completely before writing this machine. Other machines can progress.
        diagnostics = defaultdict(set)
        try:
            start = min(utc_naive(r.occurred_at) for r in rows)
            end = max(utc_naive(r.occurred_at) for r in rows) + timedelta(seconds=1)
            while start < end:
                stop = min(start + timedelta(days=3), end)
                for measured, data, _xml in _fetch_events(
                    settings, token, pin, "DiagnosticTroubleCode", "FaultCode",
                    stamp(start), stamp(stop), allow_empty_404=False,
                ):
                    parsed = _diagnostic_fault_fields(data)
                    diagnostics[event_key(pin, parsed["fault_code"], measured)].add(
                        (parsed["severity"], parsed["fault_source"])
                    )
                start = stop
        except Exception as error:
            message = str(error) if isinstance(error, BellAdditionalError) else type(error).__name__
            result["failures"].append({"fleet": rows[0].asset, "error": message})
            continue

        counts = dict(updated=0, unmatched=0, ambiguous=0, unchanged=0)
        try:
            for row in rows:
                matches = diagnostics.get(event_key(pin, row.fault_code, row.occurred_at), set())
                if not matches:
                    counts["unmatched"] += 1
                    continue
                if len(matches) != 1:
                    counts["ambiguous"] += 1
                    continue
                current = frappe.db.get_value(
                    DT, row.name, fields, as_dict=True, for_update=True,
                )
                if not current or event_key(current.pin, current.fault_code, current.occurred_at) != event_key(pin, row.fault_code, row.occurred_at):
                    counts["unchanged"] += 1
                    continue
                values = missing_values(current, matches)
                if values:
                    frappe.db.set_value(DT, row.name, values, update_modified=False)
                    counts["updated"] += 1
                else:
                    counts["unchanged"] += 1
            frappe.db.commit()
        except Exception as error:
            frappe.db.rollback()
            result["failures"].append({"fleet": rows[0].asset, "error": type(error).__name__})
            continue
        for key, count in counts.items():
            result[key] += count
    result["ok"] = not result["failures"]
    return result


def run():
    try:
        result = _guarded_run()
    except Exception as error:
        frappe.db.rollback()
        result = {"ok": False, "error_type": type(error).__name__}
    frappe.cache.set_value(RESULT_KEY, result, expires_in_sec=604800)
    frappe.logger("bell_fault_severity_backfill").info(json.dumps(result, default=str))
    return result
