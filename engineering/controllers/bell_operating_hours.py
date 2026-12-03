"""Historical Bell operating-hour retrieval and site shift scheduling."""

import hashlib
import json
import math
from datetime import datetime, timedelta, time, timezone
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import now_datetime
from redis.exceptions import LockError

from engineering.controllers.bell_client import BellClient, BellError, BellRequestBlocked
from engineering.controllers.bell_manual import manual_action
from engineering.controllers.bell_measurement_identity import measurement_identity, measurement_title, meter_value

SETTINGS = "API Bell Settings"
READINGS = "Bell Operating Hours Reading"
TZ = ZoneInfo("Africa/Johannesburg")


def _set_retrieval_status(status, message):
    frappe.db.set_single_value(
        SETTINGS,
        {
            "last_operating_hours_sync": now_datetime(),
            "last_operating_hours_status": status,
            "last_operating_hours_message": str(message)[:500],
        },
    )
    frappe.clear_document_cache(SETTINGS, SETTINGS)


def _settings():
    settings = frappe.get_doc(SETTINGS, SETTINGS)
    if not settings.enabled:
        raise BellError("Bell integration is disabled.")
    return settings


def _as_time(value):
    if isinstance(value, time):
        return value
    if hasattr(value, "total_seconds"):
        seconds = int(value.total_seconds()) % 86400
        return time(
            seconds // 3600,
            (seconds % 3600) // 60,
            seconds % 60,
        )
    return time.fromisoformat(str(value))


def _as_datetime(value):
    if isinstance(value, datetime):
        return value
    if value:
        return datetime.fromisoformat(str(value))
    return None


def _mapping_index(settings):
    result = {}
    for row in settings.machine_mappings or []:
        for field in ("pin", "serial_number"):
            value = (row.get(field) or "").strip().upper()
            if value:
                result[value] = row
    return result


def _shift_window(row, shift_date):
    start_time = _as_time(row.shift_start)
    end_time = _as_time(row.shift_end)
    start = datetime.combine(shift_date, start_time)
    end = datetime.combine(shift_date, end_time)
    if end <= start:
        end += timedelta(days=1)
    return start, end


def _scheduled_run(row, shift_date):
    pull_time = _as_time(row.pull_time)
    start_time = _as_time(row.shift_start)
    pull_date = shift_date + timedelta(days=1) if pull_time < start_time else shift_date
    return datetime.combine(pull_date, pull_time).replace(tzinfo=TZ)


def _primary_run_key(row, scheduled_at):
    name = row.name
    # Leave room for the backup suffix in the existing Data(140) marker.
    if len(name) > 60:
        name = hashlib.sha256(name.encode()).hexdigest()[:32]
    return f"{name}|{scheduled_at.isoformat()}"


def _backup_run_key(primary, scheduled_at):
    return f"{primary}|backup={scheduled_at.isoformat()}"


def _schedule_identity(row):
    return row.site, row.day_of_week, row.shift


def _ambiguous_schedule_keys(settings):
    seen, ambiguous = set(), set()
    for row in settings.operating_hours_schedule or []:
        if row.enabled and row.site:
            key = _schedule_identity(row)
            if key in seen:
                ambiguous.add(key)
            seen.add(key)
    return ambiguous


def _due_schedules(settings, now, marker_field="last_run_key"):
    due = []
    ambiguous = _ambiguous_schedule_keys(settings)
    if ambiguous:
        frappe.log_error(str(sorted(ambiguous)), "Ambiguous Bell Operating Hours Schedules")
    for row in settings.operating_hours_schedule or []:
        if not row.enabled or not row.site or _schedule_identity(row) in ambiguous:
            continue
        for shift_date in (now.date(), now.date() - timedelta(days=1), now.date() - timedelta(days=2)):
            weekday = shift_date.weekday()
            category = "Weekday" if weekday < 5 else "Saturday" if weekday == 5 else "Sunday"
            if category != row.day_of_week:
                continue
            scheduled_at = _scheduled_run(row, shift_date)
            primary = _primary_run_key(row, scheduled_at)
            backup = _backup_run_key(primary, scheduled_at)
            marker = getattr(row, marker_field, None)
            age = (now - scheduled_at).total_seconds()
            if 0 <= age < 3600 and marker not in (primary, backup):
                due.append((row, shift_date, primary, scheduled_at))
            elif 3600 <= age and now < _attempt_deadline(settings, row.site, scheduled_at) and marker != backup:
                due.append((row, shift_date, backup, scheduled_at))
    return due


def _attempt_deadline(settings, site, scheduled_at):
    """A delayed backup stays due until the site's next primary, at most 24h."""
    deadline = scheduled_at + timedelta(days=1)
    for row in settings.operating_hours_schedule or []:
        if not row.enabled or row.site != site:
            continue
        for offset in (-1, 0, 1):
            day = scheduled_at.date() + timedelta(days=offset)
            category = 'Weekday' if day.weekday() < 5 else 'Saturday' if day.weekday() == 5 else 'Sunday'
            if category != row.day_of_week:
                continue
            candidate = _scheduled_run(row, day)
            if scheduled_at < candidate < deadline:
                deadline = candidate
    return deadline


def _attempt_type(entry):
    return "backup" if "|backup=" in entry[2] else "primary"


def _finite_meter(value):
    if isinstance(value, bool):
        return False
    try:
        return value is not None and math.isfinite(float(value)) and float(value) >= 0
    except (TypeError, ValueError, OverflowError):
        return False


def _source_local(machine):
    source = _as_datetime(machine.get("operating_hours_timestamp"))
    if source is None:
        return None
    # BellClient normalizes timestamps to naive UTC. Stored readings are SAST.
    if source.tzinfo is None:
        source = source.replace(tzinfo=timezone.utc)
    return source.astimezone(TZ).replace(tzinfo=None)


def _valid_endpoint_readings(asset, site, endpoint, for_update=False):
    filters = {"asset": asset, "site": site, "source_measurement_timestamp": endpoint}
    fields = ["name", "operating_hours", "import_status", "import_failed", "duplicate_of", "measurement_conflict"]
    if for_update:
        rows = frappe.db.get_values(READINGS, filters, fields, as_dict=True, for_update=True)
    else:
        rows = frappe.get_all(READINGS, filters=filters, fields=fields, limit_page_length=0)
    return [row for row in rows if _valid_reading(row)]


def _valid_reading(row):
    return (row.get("import_status") == "Success" and not row.get("import_failed")
            and not row.get("duplicate_of") and not row.get("measurement_conflict")
            and _finite_meter(row.get("operating_hours")))


def _successful_endpoint(asset, site, endpoint):
    valid = _valid_endpoint_readings(asset, site, endpoint)
    # Conflicting successful measurements must remain unresolved, never overwritten.
    successful = bool(valid) and len({float(row.get("operating_hours")) for row in valid}) == 1
    if successful:
        _resolve_failures(asset, site, endpoint)
    return successful


def _resolve_failures(asset, site, endpoint):
    """Resolve only an explicitly recorded expected endpoint, never a date."""
    if not asset or not site or endpoint is None:
        return 0
    # A current read also sees a concurrent insert winner after the unique-key
    # collision path, even if this transaction already has an older snapshot.
    valid = _valid_endpoint_readings(asset, site, endpoint, for_update=True)
    if not valid or len({float(r.get('operating_hours')) for r in valid}) != 1:
        return 0
    canonical = sorted(r['name'] for r in valid)[0]
    resolved = 0
    for failure in frappe.db.get_values(READINGS,
        {'asset': asset, 'site': site, 'shift_end': endpoint},
        ['name', 'import_status'], as_dict=True, for_update=True):
        if failure.import_status not in ('Failed', 'No Hours'):
            continue
        frappe.db.set_value(READINGS,
            {'name': failure.name, 'import_status': failure.import_status},
            {'import_status': 'Resolved', 'resolved_by': canonical, 'resolved_at': now_datetime()})
        resolved += 1
    return resolved


def _issue_status(error):
    text = str(error)
    if 'ambiguous' in text.lower():
        return 'Failed'
    missing = ('did not contain operating hours and measurement timestamp',
               'no valid finite operating-hours meter',
               'does not match the expected shift boundary',
               'omitted the machine')
    return 'No Hours' if any(message in text for message in missing) else 'Failed'


def reconcile_reading_issues():
    """Explicit maintenance operation, deliberately not registered as a patch."""
    counts = {'resolved': 0, 'no_hours': 0}
    for failure in frappe.get_all(READINGS, fields=['name', 'asset', 'site', 'shift_end',
        'import_status', 'import_error_details'], limit_page_length=0):
        if failure.import_status not in ('Failed', 'No Hours'):
            continue
        if failure.shift_end and failure.asset and failure.site:
            counts['resolved'] += _resolve_failures(failure.asset, failure.site, failure.shift_end)
        current = frappe.db.get_value(READINGS, {'name': failure.name}, 'import_status')
        if current == 'Failed' and _issue_status(failure.import_error_details) == 'No Hours':
            frappe.db.set_value(READINGS, {'name': failure.name, 'import_status': 'Failed'},
                                {'import_status': 'No Hours'})
            counts['no_hours'] += 1
    return counts


def _reading_key(asset, source_time, schedule=None, shift_date=None):
    if schedule and shift_date:
        identity = f"{asset}|{schedule.name}|{shift_date.isoformat()}|{schedule.shift}"
    else:
        identity = f"{asset}|{source_time.isoformat()}"

    return hashlib.sha256(identity.encode()).hexdigest()


def _scheduled_slot_reading(key, for_update=False):
    return frappe.db.get_value(
        READINGS, {"reading_key": key},
        ["asset", "site", "shift_date", "shift", "shift_start", "shift_end",
         "scheduled_pull_time", "source_measurement_timestamp", "operating_hours",
         "import_status", "import_failed"],
        as_dict=True, for_update=for_update,
    )


def _matches_scheduled_slot(reading, asset, site, schedule, shift_date):
    if not reading:
        return False
    start, end = _shift_window(schedule, shift_date)
    try:
        return (
            reading.get("asset") == asset
            and reading.get("site") == site
            and str(reading.get("shift_date")) == shift_date.isoformat()
            and reading.get("shift") == schedule.shift
            and _as_datetime(reading.get("shift_start")) == start
            and _as_datetime(reading.get("shift_end")) == end
            and _as_time(reading.get("scheduled_pull_time")) == _as_time(schedule.pull_time)
        )
    except (TypeError, ValueError):
        # Incomplete historical metadata cannot establish slot identity.
        return False


def _scheduled_fallback_key(asset, site, schedule, shift_date):
    start, end = _shift_window(schedule, shift_date)
    identity = [
        "bell-operating-hours-slot-v1", asset, site, schedule.name,
        shift_date.isoformat(), schedule.shift, start.isoformat(), end.isoformat(),
        _scheduled_run(schedule, shift_date).isoformat(),
    ]
    canonical = json.dumps(identity, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()






def _import_fields(status, error, attempted_at):
    message = str(error or "")
    return {
        "import_failed": 1 if status in ("Failed", "No Hours") else 0,
        "last_import_attempt": attempted_at,
        "import_status": status,
        "import_error": message[:140],
        "import_error_details": message[:4000],
    }


def _record_failed_reading(
    machine, mapping, schedule=None, shift_date=None,
    manual=False, error="Operating Hours retrieval failed.", attempt_type=None, issue_status=None,
):
    retrieved = now_datetime()
    asset = mapping.asset if mapping else None
    equipment_id = (
        machine.get("equipment_id")
        or (mapping.equipment_id if mapping else None)
        or machine.get("pin")
        or machine.get("serial_number")
        or "Unknown Bell Machine"
    )
    pin = machine.get("pin") or (mapping.pin if mapping else None)
    site = frappe.db.get_value("Asset", asset, "location") if asset else None

    shift_label = schedule.shift if schedule else "Manual"
    reading_date = shift_date or retrieved.date()
    pull_time = (
        str(schedule.pull_time)[:5]
        if schedule else retrieved.strftime("%H:%M")
    )
    message = f"{attempt_type}: {error}" if attempt_type else str(error)
    key = hashlib.sha256(
        f"FAILED|{asset}|{equipment_id}|{pin}|{reading_date}|"
        f"{shift_label}|{attempt_type}|{retrieved.isoformat()}".encode()
    ).hexdigest()

    record_title = (
        f"{asset or equipment_id} - {reading_date:%d-%m-%Y} - "
        f"{shift_label} ({pull_time}) - FAILED - {key[-6:]}"
    )

    start, end = _shift_window(schedule, shift_date) if schedule and shift_date else (None, None)
    diagnostic = _measurement_diagnostic(machine, end, attempt_type, retrieved)
    details = message + '\nBell measurement diagnostics: ' + json.dumps(diagnostic, default=str, ensure_ascii=True)
    status = issue_status or _issue_status(error)
    if end is not None and asset and site and frappe.db.exists(READINGS,
            {'expected_identity': measurement_identity(site, asset, end)}):
        from engineering.controllers.bell_import_history import record_attempt
        return record_attempt(machine, mapping, schedule, shift_date,
            (attempt_type or 'Manual').title(), reason=error)['name']
    if end is not None and asset and site:
        # A retry updates the outstanding issue rather than inventing another
        # reading. Existing historical attempts are never deleted or merged.
        existing = frappe.db.get_value(READINGS,
            {'asset': asset, 'site': site, 'shift_end': end, 'import_status': status}, 'name')
        if existing:
            previous = frappe.db.get_value(READINGS, {'name': existing}, 'import_error_details') or ''
            frappe.db.set_value(READINGS, {'name': existing}, {
                'last_import_attempt': retrieved,
                'import_error_details': previous + '\n' + details,
            })
            return existing
    values = {
        "doctype": READINGS,
        "reading_key": key,
        "record_title": record_title,
        "shift_start": start,
        "shift_end": end,
        "asset": asset,
        "equipment_id": equipment_id,
        "pin": pin,
        "site": site,
        "shift_date": reading_date,
        "day_of_week": reading_date.strftime("%A"),
        "shift": shift_label,
        "scheduled_pull_time": schedule.pull_time if schedule else None,
        "retrieval_status": "Not Reporting",
        "operating_hours": None,
        "source_measurement_timestamp": None,
        "retrieved_at": retrieved,
        "fleet_snapshot_timestamp": machine.get("fleet_snapshot_timestamp"),
        "source_checksum": hashlib.sha256(message.encode()).hexdigest(),
        **_import_fields(status, message, retrieved),
        'import_error_details': details,
    }

    frappe.get_doc(values).insert(ignore_permissions=True)


def _measurement_diagnostic(machine, endpoint, attempt_type, retrieved):
    try:
        source = _source_local(machine)
    except (ValueError, TypeError):
        source = None
    returned = machine.get('operating_hours')
    if isinstance(returned, float) and not math.isfinite(returned):
        returned = str(returned)
    return {
        'attempt': attempt_type, 'retrieved_at_sast': retrieved.isoformat(),
        'expected_shift_end_sast': endpoint.isoformat() if endpoint else None,
        'expected_shift_end_utc': endpoint.replace(tzinfo=TZ).astimezone(timezone.utc).isoformat() if endpoint else None,
        'returned_meter': returned, 'raw_meter': machine.get('operating_hours_raw'),
        'raw_timestamp': machine.get('operating_hours_timestamp_raw'),
        'normalized_timestamp_utc': machine.get('operating_hours_timestamp'),
        'returned_timestamp_sast': source.isoformat() if source else None,
    }


def _measurement_duplicate(identity, asset, site, stamp, hours, for_update=False):
    fields=["name","operating_hours","measurement_identity","measurement_conflict","duplicate_of",
            "site","asset","source_measurement_timestamp","import_status","import_failed"]
    existing=frappe.db.get_value(READINGS,{"measurement_identity":identity},fields,
                                 as_dict=True,for_update=for_update)
    if existing:
        try:
            valid=(_valid_reading(existing) and measurement_identity(existing.get('site'),existing.get('asset'),
                    existing.get('source_measurement_timestamp'))==identity and meter_value(existing.get("operating_hours"))==meter_value(hours))
        except ValueError:
            valid=False
        if not valid:
            raise BellError(f"Bell measurement conflict for {asset} at {stamp}: existing meter differs.")
        return True
    # Covers flagged conflict groups and an interrupted/pre-backfill migration;
    # the unique identity remains the authority for concurrent new inserts.
    rows=frappe.get_all(READINGS,filters={"asset":asset,"site":site,
        "source_measurement_timestamp":stamp,"import_status":"Success"},
        fields=fields,limit_page_length=0)
    rows=[r for r in rows if not r.get("import_failed")]
    if rows:
        try:
            conflict=any(r.get("measurement_conflict") or meter_value(r.get("operating_hours"))!=meter_value(hours) for r in rows)
        except ValueError:
            conflict=True
        if conflict:
            raise BellError(f"Bell measurement conflict for {asset} at {stamp}: historical meters disagree.")
        return True
    return False


def _store_machine(machine, mapping, schedule=None, shift_date=None, manual=False, strict_endpoint=False):
    asset = mapping.asset
    if not asset:
        _record_failed_reading(
            machine, mapping, schedule, shift_date, manual,
            "No approved ERPNext Asset mapping exists for this Bell machine.",
        )
        return "unmapped"

    site = frappe.db.get_value("Asset", asset, "location")
    if not site:
        _record_failed_reading(
            machine, mapping, schedule, shift_date, manual,
            "Mapped ERPNext Asset has no assigned site.",
        )
        return "no_site"

    # Do not store a reading under a site the machine has already left.
    if schedule and site != schedule.site:
        _record_failed_reading(
            machine, mapping, schedule, shift_date, manual,
            f"Machine site changed: expected {schedule.site}, found {site}.",
        )
        return "site_changed"

    hours = machine.get("operating_hours")
    if schedule and shift_date and frappe.db.exists(READINGS, {
            'expected_identity': measurement_identity(site, asset, _shift_window(schedule, shift_date)[1])}):
        from engineering.controllers.bell_import_history import record_attempt
        return record_attempt(machine, mapping, schedule, shift_date, 'Manual')['outcome']
    source_time = _as_datetime(machine.get("operating_hours_timestamp"))

    if not _finite_meter(hours) or source_time is None:
        _record_failed_reading(
            machine, mapping, schedule, shift_date, manual,
            "Bell Fleet response did not contain operating hours and measurement timestamp.",
        )
        return "missing_measurement"

    source_time_utc = source_time
    if source_time_utc.tzinfo:
        source_time_utc = source_time_utc.astimezone(
            timezone.utc
        ).replace(tzinfo=None)

    source_time_display = _source_local(machine)
    identity = measurement_identity(site, asset, source_time_display)
    if strict_endpoint and schedule and source_time_display != _shift_window(schedule, shift_date)[1]:
        raise BellError("Bell measurement does not match the expected shift boundary.")
    if not schedule:
        active = frappe.db.get_value(READINGS, {'expected_identity': identity},
            ['shift', 'shift_date', 'shift_start', 'shift_end', 'scheduled_pull_time'], as_dict=True)
        if active:
            from frappe.utils import getdate
            from engineering.controllers.bell_import_history import record_attempt
            row = frappe._dict(site=site, shift=active.shift, shift_start=active.shift_start.time(),
                shift_end=active.shift_end.time(), pull_time=active.scheduled_pull_time)
            return record_attempt(machine, mapping, row, getdate(active.shift_date), 'Manual')['outcome']
    if _measurement_duplicate(identity, asset, site, source_time_display, hours):
        _resolve_failures(asset, site, source_time_display)
        return "duplicate"

    # reading_key continues to track the requested scheduler slot. It is never
    # the physical measurement identity and cannot authorize a duplicate.
    key = _reading_key(asset, source_time_utc, schedule, shift_date)
    if schedule and shift_date:
        existing = _scheduled_slot_reading(key)
        if existing and not _matches_scheduled_slot(existing, asset, site, schedule, shift_date):
            key = _scheduled_fallback_key(asset, site, schedule, shift_date)
            existing = _scheduled_slot_reading(key)
        if existing:
            key = hashlib.sha256(
                f"{_scheduled_fallback_key(asset, site, schedule, shift_date)}|measurement={source_time_display.isoformat()}".encode()
            ).hexdigest()
            if _scheduled_slot_reading(key):
                raise BellError("Bell scheduler reading key is already occupied by another measurement.")

    schedules = frappe.get_all("Bell Operating Hours Schedule",
        filters={"parent":SETTINGS,"parenttype":SETTINGS,"parentfield":"operating_hours_schedule"},
        fields=["site","enabled","day_of_week","shift","shift_start","shift_end","pull_time"],limit_page_length=0)
    record_title, slot = measurement_title(asset, source_time_display, site, schedules)
    if len(record_title)>140:
        raise BellError("Bell measurement standard name exceeds the 140-character document limit.")
    shift_label, reading_date = slot.get("shift"), slot.get("shift_date")
    from datetime import date
    reading_date = date.fromisoformat(reading_date) if reading_date else None
    retrieved = now_datetime()

    values = {
        "doctype": READINGS,
        "reading_key": key,
        "measurement_identity": identity,
        "record_title": record_title,
        "retrieval_status": "Reporting",
        **_import_fields("Success", "", retrieved),
        "asset": asset,
        "site": site,
        "shift_date": reading_date,
        "day_of_week": reading_date.strftime("%A") if reading_date else None,
        "shift": shift_label,
        "operating_hours": hours,
        "source_measurement_timestamp": source_time_display,
        "retrieved_at": retrieved,
        "fleet_snapshot_timestamp": machine.get("fleet_snapshot_timestamp"),
        "source_checksum": hashlib.sha256(
            f"{asset}|{hours}|{source_time_utc}".encode()
        ).hexdigest(),
    }

    if schedule:
        values.update({
            "shift_start": slot.get('shift_start'),
            "shift_end": slot.get('shift_end'),
            "scheduled_pull_time": schedule.pull_time,
        })

    try:
        frappe.get_doc(values).insert(ignore_permissions=True)
    except (frappe.DuplicateEntryError, frappe.UniqueValidationError):
        # A locking read sees a concurrent canonical winner under repeatable read.
        if _measurement_duplicate(identity, asset, site, source_time_display, hours, for_update=True):
            _resolve_failures(asset, site, source_time_display)
            return "duplicate"
        raise BellError(f"Bell measurement naming/slot conflict: {record_title}. No record was overwritten.")
    _resolve_failures(asset, site, source_time_display)
    return "created"


def _recovery_slot(settings, site, source_local):
    """A later primary can recover a boundary, using that boundary's own slot."""
    if source_local is None:
        return None
    candidates = []
    for row in settings.operating_hours_schedule or []:
        if not row.enabled or row.site != site:
            continue
        for day in (source_local.date(), source_local.date() - timedelta(days=1)):
            weekday = day.weekday()
            category = "Weekday" if weekday < 5 else "Saturday" if weekday == 5 else "Sunday"
            if row.day_of_week == category and _shift_window(row, day)[1] == source_local:
                candidates.append((row, day))
    return candidates[0] if len(candidates) == 1 else None


def _sync_scheduled_results(snapshot, settings, sites, error, entries=None):
    from engineering.controllers.bell import _save_scheduled_results, _status

    frappe.db.savepoint("bell_scheduled_results")
    try:
        return _save_scheduled_results(snapshot, settings, sites, error=error, schedule_entries=entries)
    except Exception as exc:
        frappe.db.rollback(save_point="bell_scheduled_results")
        message = f"Scheduled Bell Results failed ({type(exc).__name__})."
        _status(False, message)
        frappe.log_error(frappe.get_traceback(), "Bell Scheduled Results Save")
        return {"ok": False, "message": message}


def _pull_scheduled(settings, entries):
    ambiguous = _ambiguous_schedule_keys(settings)
    if any(_schedule_identity(entry[0]) in ambiguous for entry in entries):
        raise BellError("Ambiguous Bell Operating Hours schedule configuration.")
    counts = {key: 0 for key in (
        "created", "duplicate", "unmapped", "no_site", "missing_measurement",
        "site_changed", "ambiguous_schedule",
    )}
    audits = []
    targets = []
    for entry in entries:
        row, day, _, scheduled_at = entry
        endpoint = _shift_window(row, day)[1]
        audit = {"attempt_type": _attempt_type(entry), "schedule": row.name,
                 "scheduled_at": scheduled_at.isoformat(), "expected_measurement": endpoint.isoformat(),
                 "attempted": [], "successful": [], "failed": [], "still_missing": [], "recovered": []}
        audits.append(audit)
        seen_assets = set()
        for mapping in settings.machine_mappings or []:
            asset = mapping.asset
            if not asset or asset in seen_assets:
                continue
            seen_assets.add(asset)
            if frappe.db.get_value("Asset", asset, "location") != row.site:
                continue
            audit["attempted"].append(asset)
            targets.append((mapping, entry, audit))

    snapshot = None
    error = None
    # Results also needs this scheduled snapshot when Hours is already complete.
    # The primary/backup reservation prevents repeated requests for the same attempt.
    try:
        snapshot = BellClient(settings).fetch_fleet()
    except BellRequestBlocked as exc:
        return exc.response()
    except Exception as exc:
        error = f"Bell Fleet request failed: {exc}"

    results = _sync_scheduled_results(snapshot, settings, {e[0].site for e in entries}, error, entries)
    if error:
        # Transport/auth/Fleet errors describe this job, not individual meters.
        frappe.log_error(error, 'Bell Operating Hours Fleet Retrieval')
        _set_retrieval_status('Failed', error)
        return {'ok': False, 'status': 'Failed', 'message': error,
                **counts, 'attempts': audits, 'results': results}

    machines_by_asset = {}
    mappings = _mapping_index(settings)
    for machine in snapshot.machines if snapshot else []:
        mapping = next((mappings[value] for field in ("pin", "serial_number")
                        if (value := (machine.get(field) or "").strip().upper()) in mappings), None)
        if mapping and mapping.asset:
            machines_by_asset.setdefault(mapping.asset, []).append(machine)

    from engineering.controllers.bell_import_history import record_attempt
    for mapping, entry, audit in targets:
        row, day, run_key, _ = entry
        machines = machines_by_asset.get(mapping.asset, [])
        machine = machines[0] if len(machines) == 1 else {}
        failure = None
        frappe.db.savepoint("bell_scheduled_hours_row")
        try:
            if not machines:
                failure = "Bell Fleet response omitted the machine."
            elif len(machines) > 1:
                failure = "Bell Fleet response returned ambiguous machine records."
            try:
                source = _source_local(machine)
            except (TypeError, ValueError):
                source = None
            endpoint = _shift_window(row, day)[1]
            if source and source != endpoint and _finite_meter(machine.get('operating_hours')):
                recovery = _recovery_slot(settings, row.site, source) if audit['attempt_type'] == 'primary' else None
                if recovery and source < endpoint:
                    recovery_row, recovery_day = recovery
                    recovered = record_attempt(machine, mapping, recovery_row, recovery_day,
                        'Primary', run_key)
                    audit['recovered'].append(dict(asset=mapping.asset,measurement=source.isoformat(),
                        outcome=recovered['outcome'],shift_date=recovery_day.isoformat(),shift=recovery_row.shift))
            attempt = record_attempt(machine, mapping, row, day, audit['attempt_type'].title(), run_key, reason=failure)
            counts[attempt['outcome']] += 1
            if attempt['status'] == 'Success':
                audit['successful'].append(mapping.asset)
            else:
                audit['failed'].append(mapping.asset)
                audit['still_missing'].append(mapping.asset)
        except Exception:
            frappe.db.rollback(save_point="bell_scheduled_hours_row")
            counts['missing_measurement'] += 1
            audit['failed'].append(mapping.asset)
            audit['still_missing'].append(mapping.asset)
            frappe.log_error(frappe.get_traceback(), 'Bell Scheduled Hours Attempt Save')

    successful = counts["created"] + counts["duplicate"]
    failed = counts["missing_measurement"]
    status = "Partial" if successful and failed else "Failed" if failed else "Success"
    message = json.dumps(audits, default=str, separators=(",", ":"))
    # The full asset lists are retained in the application log; the existing
    # settings diagnostic field contains a concise last-attempt summary.
    frappe.logger("bell_operating_hours").info(message)
    _set_retrieval_status(status, message)
    return {"ok": status != "Failed", "status": status, "message": message,
            **counts, "attempts": audits, "results": results,
            "machines_received": len(snapshot.machines) if snapshot else 0,
            "fleet_snapshot_timestamp": snapshot.snapshot_timestamp if snapshot else None,
            "retrieved_at": now_datetime()}


def _pull(schedule_entries=None, manual=False):
    settings = _settings()
    if schedule_entries:
        return _pull_scheduled(settings, schedule_entries)

    # One Bell Fleet request supplies all mapped machines.
    mappings = _mapping_index(settings)
    try:
        snapshot = BellClient(settings).fetch_fleet()
    except BellRequestBlocked:
        raise
    except Exception as error:
        frappe.log_error(f'Bell Fleet request failed: {error}', 'Bell Operating Hours Fleet Retrieval')
        _set_retrieval_status("Failed", str(error))
        return {'ok': False, 'status': 'Failed', 'message': f'Bell Fleet request failed: {error}'}

    by_site = {}
    for entry in schedule_entries or []:
        row, shift_date, run_key, scheduled_at = entry
        by_site.setdefault(row.site, []).append(entry)

    counts = {
        "created": 0, "duplicate": 0, "unmapped": 0,
        "no_site": 0, "missing_measurement": 0,
        "site_changed": 0, "ambiguous_schedule": 0,
    }

    for machine in snapshot.machines:
        identifiers = [
            (machine.get(field) or "").strip().upper()
            for field in ("pin", "serial_number")
        ]
        mapping = next(
            (mappings[value] for value in identifiers if value in mappings),
            None,
        )

        if not mapping or not mapping.asset:
            _record_failed_reading(
                machine, mapping, manual=manual,
                error="No approved ERPNext Asset mapping exists for this Bell machine.",
            )
            counts["unmapped"] += 1
            continue

        site = frappe.db.get_value("Asset", mapping.asset, "location")
        if not site:
            counts["no_site"] += 1
            continue

        entries = by_site.get(site, []) if schedule_entries else []
        if schedule_entries and not entries:
            continue

        if len(entries) > 1:
            counts["ambiguous_schedule"] += 1
            continue

        entry = entries[0] if entries else None
        from engineering.controllers.bell_import_history import record_attempt, job_identity
        try:
            source = _source_local(machine)
        except (TypeError, ValueError):
            source = None
        slot = _recovery_slot(settings, site, source)
        attempt = record_attempt(machine, mapping, slot[0] if slot else None,
            slot[1] if slot else None, 'Manual', job_identity())
        outcome = attempt['outcome']
        counts[outcome] = counts.get(outcome, 0) + 1

    issues = sum(
        counts[key] for key in (
            "unmapped", "no_site", "missing_measurement",
            "site_changed", "ambiguous_schedule",
        )
    )
    successful = counts["created"] + counts["duplicate"]

    status = (
        "Failed" if successful == 0
        else "Partial" if issues
        else "Success"
    )

    message = (
        f"{counts['created']} new readings; "
        f"{counts['duplicate']} duplicates; "
        f"{counts['unmapped']} unmapped; "
        f"{counts['no_site']} without site; "
        f"{counts['missing_measurement']} missing measurements."
    )
    _set_retrieval_status(status, message)

    return {
        "ok": status != "Failed",
        "status": status,
        "message": message,
        **counts,
        "machines_received": len(snapshot.machines),
        "fleet_snapshot_timestamp": snapshot.snapshot_timestamp,
        "retrieved_at": now_datetime(),
    }


def _mark_schedules(settings, entries, retrieved_at):
    for row, shift_date, run_key, scheduled_at in entries:
        frappe.db.set_value(
            "Bell Operating Hours Schedule", row.name,
            {"last_run_key": run_key, "last_run_at": retrieved_at},
            update_modified=False,
        )
        row.last_run_key = run_key
        row.last_run_at = retrieved_at
    # Do not save the parent settings: its on_update also synchronizes/renames
    # historical Bell Results. Only these operating-hours markers are changed.
    frappe.clear_document_cache(SETTINGS, SETTINGS)


@frappe.whitelist(methods=["POST"])
@manual_action("Operating Hours", fleet=True)
def pull_operating_hours_now():
    frappe.has_permission(SETTINGS, "write", throw=True)
    try:
        with frappe.cache.lock(
            "bell_operating_hours_manual", timeout=600, blocking_timeout=1
        ):
            result = _pull(manual=True)

        result["message"] = (
            f"Bell returned {result['machines_received']} machines. "
            f"{result['created']} new readings stored; "
            f"{result['duplicate']} duplicate readings skipped; "
            f"{result['unmapped']} unmapped machines."
        )
        return result
    except LockError:
        return BellRequestBlocked(
            "An operating-hours retrieval is already running.", in_progress=True
        ).response()
    except BellRequestBlocked as exc:
        return exc.response()
    except BellError as exc:
        _set_retrieval_status("Failed", str(exc))
        return {"ok": False, "status": "Failed", "message": str(exc)}
    except Exception as exc:
        _set_retrieval_status("Failed", f"Retrieval failed ({type(exc).__name__}).")
        frappe.log_error(frappe.get_traceback(), "Bell Manual Operating Hours Retrieval")
        return {"ok": False, "status": "Failed", "message": "Operating Hours retrieval failed."}


def run_scheduled_retrieval():
    settings = frappe.get_doc(SETTINGS, SETTINGS)
    if not settings.enabled or not settings.operating_hours_schedule_enabled:
        return

    now = datetime.now(TZ).replace(second=0, microsecond=0)
    entries = _due_schedules(settings, now)
    if not entries:
        return

    # A single scheduled run may include multiple sites, but only one
    # applicable shift per site at the same pull time.
    sites = [entry[0].site for entry in entries]
    if len(sites) != len(set(sites)):
        frappe.log_error(
            "Multiple Bell shift schedules are due for the same site and minute.",
            "Bell Operating Hours Schedule",
        )
        return

    try:
        with frappe.cache.lock(
            "bell_operating_hours_schedule", timeout=600, blocking_timeout=1,
        ):
            # A global lock prevents overlapping due batches with different sites.
            # Refresh child markers with a current read after acquiring the lock;
            # an older transaction snapshot must not restore a stale reservation.
            settings = frappe.get_doc(SETTINGS, SETTINGS, for_update=True)
            entries = _due_schedules(settings, now)
            if not entries:
                return
            # Reserve before I/O, including failed attempts. A durable reservation
            # survives scheduler worker failure and cannot re-run a primary.
            previous = {row.name: (row.last_run_key, row.get('last_run_at')) for row, *_ in entries}
            _mark_schedules(settings, entries, now_datetime())
            frappe.db.commit()
            try:
                result = _pull(schedule_entries=entries)
            except BellRequestBlocked as exc:
                result = exc.response()
            if result and result.get('blocked'):
                # Admission is not an attempted pull. Restore the primary or
                # backup marker so the existing scheduler can retry it.
                for row, _, run_key, _ in entries:
                    key, stamp = previous[row.name]
                    frappe.db.set_value('Bell Operating Hours Schedule',
                        {'name': row.name, 'last_run_key': run_key},
                        {'last_run_key': key, 'last_run_at': stamp}, update_modified=False)
                    row.last_run_key, row.last_run_at = key, stamp
                frappe.clear_document_cache(SETTINGS, SETTINGS)
                frappe.db.commit()
            return result

    except LockError:
        return
    except BellRequestBlocked as exc:
        return exc.response()
    except BellError as exc:
        _set_retrieval_status("Failed", str(exc))
        frappe.log_error(str(exc), "Bell Operating Hours Scheduled Retrieval")
    except Exception:
        _set_retrieval_status("Failed", "Scheduled Operating Hours retrieval failed.")
        frappe.log_error(
            frappe.get_traceback(),
            "Bell Operating Hours Scheduled Retrieval",
        )
