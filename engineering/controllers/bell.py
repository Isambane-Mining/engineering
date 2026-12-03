"""Bell Equipment ISO 15143-3 ERPNext integration."""

import hashlib
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from contextlib import suppress

import frappe
from frappe.utils import now_datetime
from redis.exceptions import LockError

from engineering.controllers.bell_client import BellClient, BellError, BellRequestBlocked
from engineering.controllers.bell_manual import manual_action, current_reservation, run_reserved


SETTINGS = "API Bell Settings"
RESULTS = "Bell Results"


def _settings(require_enabled=True):
    frappe.has_permission(SETTINGS, "write", throw=True)
    settings = frappe.get_doc(SETTINGS, SETTINGS)

    if require_enabled and not settings.enabled:
        frappe.throw("Bell integration is disabled. Enable API Bell Settings first.")

    return settings


def _status(ok, message):
    values = {
        "last_sync_timestamp": now_datetime(),
        "last_sync_status": "Success" if ok else "Failed",
        "last_sync_message": message,
    }

    if ok:
        values["last_successful_sync"] = now_datetime()

    frappe.db.set_single_value(SETTINGS, values)
    frappe.clear_document_cache(SETTINGS, SETTINGS)


def _machine_key(machine):
    pin = (machine.get("pin") or "").strip().upper()
    serial = (machine.get("serial_number") or "").strip().upper()

    if pin:
        return "PIN-" + pin
    if serial:
        return "SERIAL-" + serial

    raise BellError("Bell machine has no reliable identifier.")


def _daily_result_key(machine, mapping):
    day = datetime.now(
        ZoneInfo("Africa/Johannesburg")
    ).strftime("%Y%m%d")

    prefix = (mapping.asset or "").strip()

    if not prefix:
        prefix = "UNMAPPED-" + _machine_key(machine).split("-", 1)[-1]

    return f"{prefix}-{day}"


def _discover(machine, settings):
    pin = (machine.get("pin") or "").strip().upper()
    serial = (machine.get("serial_number") or "").strip().upper()

    rows = settings.machine_mappings or []

    by_pin = next(
        (r for r in rows if pin and (r.pin or "").upper() == pin), None
    )
    by_serial = next(
        (r for r in rows if serial and (r.serial_number or "").upper() == serial),
        None,
    )

    if by_pin and by_serial and by_pin.name != by_serial.name:
        raise BellError("Bell PIN and serial number point to different mappings.")

    row = by_pin or by_serial

    if row:
        if row.pin and pin and row.pin.upper() != pin:
            raise BellError("Bell PIN conflict. Review machine mapping.")
        if row.serial_number and serial and row.serial_number.upper() != serial:
            raise BellError("Bell serial number conflict. Review machine mapping.")
    else:
        row = settings.append("machine_mappings", {})

    # Refresh discovery information without changing a manually selected Asset.
    row.equipment_id = machine.get("equipment_id") or row.equipment_id
    row.pin = row.pin or pin or None
    row.serial_number = row.serial_number or serial or None
    row.oem = machine.get("oem")
    row.model = machine.get("model")
    row.last_seen = now_datetime()
    row.mapping_status = "Mapped" if row.asset else "Unmapped"

    return row


def _checksum(machine):
    raw = json.dumps(
        machine,
        sort_keys=True,
        ensure_ascii=False,
        default=lambda value: value.isoformat() if hasattr(value, "isoformat") else str(value),
        separators=(",", ":"),
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _shift_result_context(asset, entry):
    from engineering.controllers.bell_operating_hours import _shift_window
    row, day, _, _ = entry
    if not asset or not row.site or row.shift not in ('Day', 'Night') or not day:
        raise BellError('Scheduled Bell Results require an asset, site and known shift start date.')
    start, end = _shift_window(row, day)
    identity = json.dumps(['bell-shift-v1', row.site, asset, day.isoformat(), row.shift], separators=(',', ':'))
    key = f'{asset} - {day:%d-%m-%Y} - {row.shift}'
    if len(key) > 140:
        raise BellError('Bell shift snapshot name exceeds 140 characters.')
    return dict(external_key=key, shift_identity=hashlib.sha256(identity.encode()).hexdigest(),
                site=row.site, shift_date=day, shift=row.shift, shift_start=start, shift_end=end,
                scheduled_pull_time=row.pull_time)


def _existing_daily_result(machine, mapping, key):
    today = datetime.now(ZoneInfo('Africa/Johannesburg')).date().isoformat()
    existing = frappe.db.exists(RESULTS, key)
    if existing:
        return existing
    legacy = frappe.db.exists(RESULTS, _machine_key(machine))
    if legacy:
        record = frappe.db.get_value(RESULTS, legacy, ['fetched_at', 'shift_identity'], as_dict=True)
        if record and not record.shift_identity and record.fetched_at and str(record.fetched_at)[:10] == today:
            return legacy
    # A mapping change must not rename old daily IDs or make Sync Now duplicate
    # today's pre-mapping record. Scheduled snapshots are explicitly excluded.
    matches = [r.name for r in frappe.get_all(RESULTS, filters={'mapping': mapping.name},
        fields=['name', 'fetched_at', 'shift_identity'], limit_page_length=0)
        if not r.shift_identity and r.fetched_at and str(r.fetched_at)[:10] == today]
    if len(matches) > 1:
        raise BellError('Multiple daily Bell Results exist for this mapping; review before syncing.')
    return matches[0] if matches else None


def _store_result(machine, mapping, raw_xml, shift_entry=None):
    context = _shift_result_context(mapping.asset, shift_entry) if shift_entry else None
    key = context['external_key'] if context else _daily_result_key(machine, mapping)
    existing = (frappe.db.get_value(RESULTS, {'shift_identity': context['shift_identity']}, 'name')
                or frappe.db.exists(RESULTS, key)) if context else _existing_daily_result(machine, mapping, key)

    doc = (
        frappe.get_doc(RESULTS, existing)
        if existing else frappe.new_doc(RESULTS)
    )
    if existing:
        identity = doc.get('shift_identity')
        if (context and identity != context['shift_identity']) or (not context and identity):
            raise BellError('Bell snapshot identity conflict; existing record was preserved.')

    running = machine.get("engine_running")
    engine_status = (
        "Running" if running == 1
        else "Stopped" if running == 0
        else None
    )

    values = {
        "external_key": existing or key,
        "equipment_id": machine.get("equipment_id"),
        "pin": machine.get("pin"),
        "serial_number": machine.get("serial_number"),
        "oem": machine.get("oem"),
        "model": machine.get("model"),
        "asset": mapping.asset,
        "mapping": mapping.name,
        "mapping_status": mapping.mapping_status,
        "unit_install_timestamp": machine.get("unit_install_timestamp"),
        "fleet_snapshot_timestamp": machine.get("fleet_snapshot_timestamp"),
        "fetched_at": now_datetime(),
        "idle_hours": machine.get("idle_hours"),
        "idle_hours_timestamp": machine.get("idle_hours_timestamp"),
        "load_count": machine.get("load_count"),
        "load_count_timestamp": machine.get("load_count_timestamp"),
        "payload": machine.get("payload"),
        "payload_units": machine.get("payload_units"),
        "payload_timestamp": machine.get("payload_timestamp"),
        "fuel_remaining": machine.get("fuel_remaining"),
        "fuel_remaining_timestamp": machine.get("fuel_remaining_timestamp"),
        "def_remaining": machine.get("def_remaining"),
        "def_tank_capacity_units": machine.get("def_tank_capacity_units"),
        "def_remaining_timestamp": machine.get("def_remaining_timestamp"),
        "odometer": machine.get("odometer"),
        "odometer_units": machine.get("odometer_units"),
        "odometer_timestamp": machine.get("odometer_timestamp"),
        "latitude": machine.get("latitude"),
        "longitude": machine.get("longitude"),
        "location_timestamp": machine.get("location_timestamp"),
        "engine_number": machine.get("engine_number"),
        "engine_running": engine_status,
        "engine_status_timestamp": machine.get("engine_status_timestamp"),
        "raw_xml": raw_xml,
        "source_checksum": _checksum(machine),
    }

    if context:
        values.update(context)
        # Keep the immutable existing ID even if its display convention changes.
        if existing:
            values['external_key'] = existing
    doc.update(values)

    if existing:
        doc.save(ignore_permissions=True)
        outcome = "updated"
    else:
        doc.insert(ignore_permissions=True)
        outcome = "created"

    # Explicitly preserve the original XML source response.
    frappe.db.set_value(
        RESULTS,
        doc.name,
        "raw_xml",
        raw_xml,
        update_modified=False,
    )

    return outcome


def _save_scheduled_results(snapshot, settings, sites, error=None, schedule_entries=None):
    """Persist one snapshot per mapped machine and configured shift."""
    from engineering.controllers.bell_operating_hours import _mapping_index

    created = updated = failed = 0
    if error:
        _status(False, error)
        return {"ok": False, "created": 0, "updated": 0, "failed": 0, "message": error}

    mappings = _mapping_index(settings)
    entries = {}
    for entry in schedule_entries or []:
        entries.setdefault(entry[0].site, []).append(entry)
    candidates = {}
    for machine in snapshot.machines:
        mapping = next((mappings[value] for field in ("pin", "serial_number")
                        if (value := (machine.get(field) or "").strip().upper()) in mappings), None)
        if not mapping or not mapping.asset:
            continue
        if frappe.db.get_value("Asset", mapping.asset, "location") not in sites:
            continue
        candidates.setdefault(mapping.asset, []).append((machine, mapping))

    for asset, machines in candidates.items():
        if len(machines) != 1:
            failed += 1
            frappe.log_error(f"Ambiguous Bell Fleet records for {asset}.", "Bell Scheduled Results Save")
            continue
        machine, mapping = machines[0]
        frappe.db.savepoint("bell_scheduled_result_row")
        try:
            site = frappe.db.get_value('Asset', mapping.asset, 'location')
            if len(entries.get(site, [])) != 1:
                raise BellError('Scheduled Bell Results require exactly one known shift for the site.')
            outcome = _store_result(machine, mapping, snapshot.raw_xml, shift_entry=entries[site][0])
            created += outcome == "created"
            updated += outcome == "updated"
        except Exception:
            frappe.db.rollback(save_point="bell_scheduled_result_row")
            failed += 1
            frappe.log_error(frappe.get_traceback(), "Bell Scheduled Results Save")

    ok = bool(created + updated) and not failed
    message = f"Scheduled Bell Results: {created} created; {updated} updated; {failed} failed."
    _status(ok, message)
    return {"ok": ok, "created": created, "updated": updated, "failed": failed, "message": message}


def _run(store_results):
    settings = _settings()

    try:
        lock_key = frappe.cache.make_key("bell_manual_sync")

        with frappe.cache.lock(
            lock_key,
            timeout=600,
            blocking_timeout=1,
        ):
            snapshot = BellClient(settings).fetch_fleet()

            savepoint_created = False

            try:
                frappe.db.savepoint("bell_sync")
                savepoint_created = True

                # Reload after HTTP so manual Asset selections are preserved.
                settings = frappe.get_doc(SETTINGS, SETTINGS, for_update=True)

                keys = [_machine_key(m) for m in snapshot.machines]
                if len(keys) != len(set(keys)):
                    raise BellError("Bell returned duplicate machine identifiers.")

                mappings = [
                    _discover(machine, settings)
                    for machine in snapshot.machines
                ]

                settings.save(ignore_permissions=True)

                created = 0
                updated = 0

                if store_results:
                    for machine, mapping in zip(snapshot.machines, mappings):
                        outcome = _store_result(
                            machine,
                            mapping,
                            snapshot.raw_xml,
                        )
                        created += outcome == "created"
                        updated += outcome == "updated"

                unmapped = sum(not row.asset for row in mappings)

                message = (
                    f"Fetched {len(snapshot.machines)} Bell machines. "
                    f"{unmapped} unmapped."
                )

                if store_results:
                    message += (
                        f" {created} results created; {updated} updated."
                    )
                    _status(True, message)

                return {
                    "ok": True,
                    "count": len(snapshot.machines),
                    "unmapped": unmapped,
                    "created": created,
                    "updated": updated,
                    "message": message,
                }

            except Exception:
                if savepoint_created:
                    frappe.db.rollback(save_point="bell_sync")
                raise

    except LockError:
        return BellRequestBlocked(
            "A Bell fetch or sync is already running.", in_progress=True
        ).response()

    except BellRequestBlocked as error:
        return error.response()

    except BellError as error:
        message = str(error)
        if store_results:
            with suppress(Exception):
                _status(False, message)
        return {"ok": False, "message": message}

    except Exception as error:
        message = f"Bell operation failed ({type(error).__name__})."
        if store_results:
            with suppress(Exception):
                _status(False, message)
        with suppress(Exception):
            frappe.log_error(message=message, title="Bell API Integration")
        return {"ok": False, "message": message}


@frappe.whitelist(methods=["POST"])
@manual_action('Test Connection', fleet=True)
def test_connection():
    settings = _settings(require_enabled=False)

    try:
        snapshot = BellClient(settings).fetch_fleet()
        return {
            "ok": True,
            "count": len(snapshot.machines),
            "message": (
                f"Bell connection successful. "
                f"{len(snapshot.machines)} machines returned."
            ),
        }
    except BellRequestBlocked as error:
        return error.response()

    except BellError as error:
        return {"ok": False, "message": str(error)}
    except Exception as error:
        return {
            "ok": False,
            "message": f"Bell connection failed ({type(error).__name__}).",
        }


@frappe.whitelist(methods=["POST"])
@manual_action('Fetch Fleet', fleet=True)
def fetch_fleet():
    return _run(store_results=False)


@frappe.whitelist(methods=["POST"])
@manual_action('Sync Now', fleet=True)
def sync_now():
    return _run(store_results=True)


@frappe.whitelist(methods=["POST"])
def pull_fault_codes():
    from engineering.controllers.bell_additional import pull_fault_codes as pull
    return pull()


@frappe.whitelist(methods=["POST"])
def pull_fuel_consumption():
    from engineering.controllers.bell_additional import pull_fuel_consumption as pull
    return pull()


def run_fuel_and_operating_hours_sync(manual_token=None):
    if manual_token:
        return run_reserved(manual_token, _run_fuel_and_operating_hours_sync)
    return manual_action("Fuel & Operating Hours", fleet=True)(
        _run_fuel_and_operating_hours_sync
    )()


def _run_fuel_and_operating_hours_sync():
    """Background worker for the separate historical Bell datasets."""
    from engineering.controllers.bell_additional import _run as run_additional
    from engineering.controllers.bell_operating_hours import (
        _pull as pull_hours,
        _set_retrieval_status,
    )

    try:
        with frappe.cache.lock(
            frappe.cache.make_key("bell_manual_sync"),
            timeout=1200,
            blocking_timeout=1,
        ):
            settings = frappe.get_doc(SETTINGS, SETTINGS)

            if settings.fuel_consumption_enabled:
                fuel_result = run_additional("fuel_consumption", scheduled=False)
            else:
                fuel_result = {
                    "ok": False,
                    "message": "Fuel retrieval is disabled.",
                }
                frappe.db.set_single_value(SETTINGS, {
                    "last_fuel_consumption_status": "Failed",
                    "last_fuel_consumption_message": fuel_result["message"],
                })

            try:
                hours_result = pull_hours(manual=True)
            except BellRequestBlocked as error:
                hours_result = error.response()
            except Exception as error:
                _set_retrieval_status(
                    "Failed",
                    f"Operating Hours retrieval failed ({type(error).__name__}).",
                )
                frappe.log_error(
                    frappe.get_traceback(),
                    "Bell Manual Operating Hours Retrieval",
                )
                hours_result = {
                    "ok": False,
                    "message": "Operating Hours retrieval failed.",
                }

            frappe.db.commit()
            return {
                "fuel": fuel_result,
                "operating_hours": hours_result,
            }

    except LockError:
        return {"ok": False, "blocked": True, "status": "in_progress",
                "message": "Another Bell Fleet retrieval is running."}
    except Exception:
        frappe.log_error(
            frappe.get_traceback(),
            "Bell Combined Historical Retrieval",
        )
        _set_retrieval_status("Failed", "Combined historical retrieval failed.")
        frappe.db.set_single_value(SETTINGS, {
            "last_fuel_consumption_status": "Failed",
            "last_fuel_consumption_message": "Combined historical retrieval failed.",
        })
        frappe.db.commit()


@frappe.whitelist(methods=["POST"])
@manual_action('Fuel & Operating Hours', fleet=True, queued=True)
def pull_fuel_and_operating_hours_now():
    """Queue both historical datasets without holding the browser request open."""
    _settings()

    reservation = current_reservation()

    frappe.enqueue(
        "engineering.controllers.bell.run_fuel_and_operating_hours_sync",
        queue="long",
        timeout=1200,
        enqueue_after_commit=True,
        job_id=reservation["job_id"],
        deduplicate=True,
        manual_token=reservation["token"],
    )

    frappe.clear_document_cache(SETTINGS, SETTINGS)

    return {
        "ok": True,
        "message": "Fuel and Operating Hours retrieval queued. Refresh the settings to see their statuses.",
    }
