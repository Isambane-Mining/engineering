"""Read-only Bell history projections. No database or scheduler side effects."""

from collections import defaultdict
from datetime import date, datetime, time, timedelta
from math import isfinite
from zoneinfo import ZoneInfo

SAST = ZoneInfo('Africa/Johannesburg')


def local_datetime(value, naive_timezone=SAST):
    """Bell measurement fields are stored in SAST; pulls follow their writer."""
    if not value:
        return None
    try:
        result = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return result.replace(tzinfo=naive_timezone).astimezone(SAST).replace(tzinfo=None) if result.tzinfo is None else result.astimezone(SAST).replace(tzinfo=None)
    except (TypeError, ValueError):
        return None


def _number(value):
    try:
        number = float(value) if value is not None and value != '' else None
        return number if number is not None and isfinite(number) else None
    except (TypeError, ValueError):
        return None


def _successful(row):
    return row.get('import_status') == 'Success' and not row.get('import_failed')


def _time(value):
    if isinstance(value, time):
        return value
    if isinstance(value, timedelta):
        seconds = int(value.total_seconds()) % 86400
        return time(seconds // 3600, seconds % 3600 // 60, seconds % 60)
    try:
        return time.fromisoformat(str(value).zfill(8))
    except ValueError:
        return None


def classify_bell_pull(row, schedules):
    """Classify Bell readings exclusively by their SAST measurement boundary."""

    empty = dict(
        shift=None, shift_date=None, shift_start=None, shift_end=None,
        scheduled_pull_time=None, pull_quality=""
    )

    def unknown(reason):
        return dict(empty, pull_quality="Unclassified: " + reason)

    site = row.get("site")
    configured = [
        s for s in schedules
        if s.get("enabled") and s.get("site") == site
    ]

    if not site or not configured:
        return unknown("missing configured site schedule")

    measured = local_datetime(row.get("source_measurement_timestamp"))

    # Failed attempts have no Bell measurement. Recover their intended
    # slot only from an unambiguous configured scheduled attempt.
    if not measured:
        failed = (
            row.get("import_status") == "Failed"
            or bool(row.get("import_failed"))
        )

        if not failed:
            return unknown("missing Bell measurement timestamp")

        try:
            day = date.fromisoformat(str(row.get("shift_date"))[:10])
        except (TypeError, ValueError):
            return unknown("failed attempt has no intended shift date")

        shift = row.get("shift")
        category = (
            "Weekday" if day.weekday() < 5
            else "Saturday" if day.weekday() == 5
            else "Sunday"
        )

        matches = [
            s for s in configured
            if s.get("day_of_week") == category
            and s.get("shift") == shift
        ]

        if len(matches) != 1:
            return unknown("failed attempt has ambiguous configured shift")

        schedule = matches[0]
        start_time = _time(schedule.get("shift_start"))
        end_time = _time(schedule.get("shift_end"))
        pull_time = _time(schedule.get("pull_time"))

        if not all((start_time, end_time, pull_time)):
            return unknown("invalid failed-attempt schedule")

        if (
            _time(row.get("scheduled_pull_time")) is not None
            and _time(row.get("scheduled_pull_time")) != pull_time
        ):
            return unknown("failed attempt does not match configured pull")

        start = datetime.combine(day, start_time)
        end = datetime.combine(day, end_time)
        if end <= start:
            end += timedelta(days=1)

        return dict(
            shift=shift,
            shift_date=day.isoformat(),
            shift_start=start,
            shift_end=end,
            scheduled_pull_time=pull_time,
            pull_quality="Failed Bell import; measurement unavailable",
        )

    # Successful readings are assigned by the exact Bell measurement
    # boundary, never by ERP retrieval time or stored shift metadata.
    candidates = []

    for day in (measured.date() - timedelta(days=1), measured.date()):
        category = (
            "Weekday" if day.weekday() < 5
            else "Saturday" if day.weekday() == 5
            else "Sunday"
        )

        for schedule in configured:
            if schedule.get("day_of_week") != category:
                continue

            shift = schedule.get("shift")
            if shift not in ("Day", "Night"):
                continue

            start_time = _time(schedule.get("shift_start"))
            end_time = _time(schedule.get("shift_end"))
            pull_time = _time(schedule.get("pull_time"))

            if not all((start_time, end_time, pull_time)):
                continue

            start = datetime.combine(day, start_time)
            end = datetime.combine(day, end_time)

            if end <= start:
                end += timedelta(days=1)

            if end == measured:
                expected = datetime.combine(
                    day + timedelta(days=pull_time < start_time),
                    pull_time,
                )
                candidates.append(
                    (schedule, day, start, end, expected)
                )

    if len(candidates) != 1:
        return unknown(
            "no unique configured shift matches Bell measurement boundary"
        )

    schedule, day, start, end, expected = candidates[0]

    same_slot = [
        s for s in configured
        if s.get("day_of_week") == schedule.get("day_of_week")
        and s.get("shift") == schedule.get("shift")
    ]

    if len(same_slot) != 1:
        return unknown("duplicate or conflicting configured shift schedules")

    pulled = local_datetime(row.get("retrieved_at"))
    quality = ""

    if pulled and pulled < measured:
        quality = "Isambane pull predates Bell measurement"
    elif pulled:
        delay = (pulled - expected).total_seconds()
        if delay > 1800:
            quality = (
                f"Delayed Isambane pull ({delay / 60:.1f} minutes)"
            )

    return dict(
        shift=schedule["shift"],
        shift_date=day.isoformat(),
        shift_start=start,
        shift_end=end,
        scheduled_pull_time=_time(schedule["pull_time"]),
        pull_quality=quality,
    )



def classify_bell_measurement(row, schedules):
    """Explicit name for the existing measurement-boundary classifier."""
    return classify_bell_pull(row, schedules)


def calculate_measurement_hours(readings, schedules, models=None, now=None):
    """Subtract exact start/end meters independently for each configured shift.

    A start meter need not be another shift's ending meter: Sunday Night starts
    at 18:00, four hours after Sunday's Day endpoint. No interpolation is used.
    """
    now = local_datetime(now)
    endpoints, slots = defaultdict(list), defaultdict(list)
    for source in readings:
        if source.get('duplicate_of') or source.get('measurement_conflict') or source.get('superseded_by'):
            continue
        row = dict(source, **classify_bell_measurement(source, schedules))
        asset, site = row.get('asset'), row.get('site')
        if not asset or not site:
            continue
        measured = local_datetime(row.get('source_measurement_timestamp'))
        if measured and (not now or measured <= now):
            endpoints[(asset, site, measured)].append(row)
        if row.get('shift') and row.get('shift_date'):
            slots[(asset, site, row['shift_date'], row['shift'])].append(row)

    def endpoint(asset, site, stamp):
        candidates = [r for r in endpoints.get((asset, site, stamp), []) if _successful(r)]
        if not candidates:
            return None, 'Missing valid cumulative endpoint'
        meters = {_number(r.get('operating_hours')) for r in candidates}
        if len(meters) != 1:
            return None, 'Conflicting duplicate Bell measurement'
        meter = next(iter(meters))
        if meter is None or meter < 0:
            return None, 'Missing or invalid cumulative meter'
        return meter, None

    outputs = []
    for asset, site, day in sorted({key[:3] for key in slots}):
        shift_rows = {}
        result = dict(fleet_number=asset, _site=site, shift_date=day,
                      model=(models or {}).get(asset), day_hours=None,
                      night_hours=None, total_hours=None, difference=None)
        quality = []
        for shift in ('Day', 'Night'):
            candidates = slots.get((asset, site, day, shift), [])
            if not candidates:
                quality.append(shift + ': missing reading')
                continue
            successful = [r for r in candidates if _successful(r)]
            row = dict(max(successful or candidates,
                           key=lambda r: (local_datetime(r.get('retrieved_at')) or datetime.min, r['name'])))
            start, end = row['shift_start'], row['shift_end']
            issue = None
            value = None
            if not _successful(row):
                issue = 'Failed or unconfirmed import'
            elif now and end > now:
                issue = 'Shift has not completed yet'
            else:
                ending, issue = endpoint(asset, site, end)
                starting, previous_issue = endpoint(asset, site, start)
                if not issue and previous_issue:
                    issue = 'Missing valid previous reading: ' + previous_issue
                if not issue:
                    delta = ending - starting
                    if delta < 0:
                        issue = 'Negative meter difference / reset'
                    elif delta > (end - start).total_seconds() / 3600 + 0.001:
                        issue = 'Meter difference exceeds shift duration'
                    else:
                        value = round(delta, 3)
            row.update(working_hours=value, data_quality=issue or 'OK')
            shift_rows[shift] = row
            result[shift.lower() + '_hours'] = value
            if issue:
                quality.append(shift + ': ' + issue)
        representative = max(shift_rows.values(), key=lambda r: (local_datetime(r.get('retrieved_at')) or datetime.min, r['name']))
        result.update(name=representative['name'], _shift_rows=shift_rows,
                      data_quality='; '.join(quality) or 'OK')
        if result['day_hours'] is not None and result['night_hours'] is not None:
            result['total_hours'] = round(result['day_hours'] + result['night_hours'], 3)
            result['difference'] = round(result['day_hours'] - result['night_hours'], 3)
        outputs.append(result)
    return outputs


def _window(row, schedules, verify_pull=True):
    """Validate a completed shift using Bell's measurement timestamp."""

    slot = classify_bell_pull(row, schedules)

    if not slot.get("shift"):
        return None, slot.get("pull_quality") or "Unclassified Bell measurement"

    if (
        slot["shift"] != row.get("shift")
        or slot["shift_date"] != str(row.get("shift_date"))[:10]
    ):
        return None, "Stored shift conflicts with Bell measurement time"

    if not _successful(row):
        return None, "Failed or unconfirmed import"

    measured = local_datetime(row.get("source_measurement_timestamp"))
    if not measured or measured != slot["shift_end"]:
        return None, "Bell measurement does not match shift boundary"

    pulled = local_datetime(row.get("retrieved_at"))

    # A delayed retrieval is acceptable. A retrieval before the actual
    # Bell measurement is not chronologically valid.
    if pulled and pulled < measured:
        return None, "Isambane pull predates Bell measurement"

    meter = _number(row.get("operating_hours"))
    if meter is None or meter < 0:
        return None, "Missing or invalid cumulative meter"

    # Stored shift_start, shift_end and scheduled_pull_time are deliberately
    # not used to validate successful Bell readings.
    return (slot["shift_start"], slot["shift_end"]), None



def matches_schedule(row, schedules):
    """Match a reading against its Bell measurement-derived schedule slot."""

    slot = classify_bell_pull(row, schedules)

    return bool(
        slot.get("shift")
        and slot["shift"] == row.get("shift")
        and slot["shift_date"] == str(row.get("shift_date"))[:10]
    )



def calculate_hours(readings, schedules, models=None, now=None, latest_only=True, verify_pull=True):
    """One row per machine/latest recorded shift date; unknown never becomes zero.

    Exact source boundaries are required: differences spanning absent shifts or
    off-shift gaps cannot establish hours for a single shift. No interpolation.
    """
    now = local_datetime(now)
    slots = defaultdict(list)
    for row in readings:
        if row.get('duplicate_of') or row.get('measurement_conflict') or row.get('superseded_by'):
            continue
        if row.get('asset') and row.get('shift_date') and row.get('shift') in ('Day', 'Night'):
            slots[(row['asset'], str(row['shift_date']), row['shift'])].append(row)
    resolved = {}
    for key, candidates in slots.items():
        configured = [r for r in candidates if matches_schedule(r, schedules)]
        candidates = configured or candidates
        successful = [r for r in candidates if _successful(r)]
        pool = successful or candidates
        chosen = max(pool, key=lambda r: (local_datetime(r.get('retrieved_at')) or datetime.min, r['name']))
        signatures = {
            (local_datetime(r.get('source_measurement_timestamp')),
             _number(r.get('operating_hours')))
            for r in successful
        }
        window, issue = _window(chosen, schedules, verify_pull=verify_pull)
        if window and now and window[1] > now:
            window, issue = None, 'Shift has not completed yet'
        if len(signatures) > 1:
            window, issue = None, 'Conflicting duplicate shift readings'
        resolved[key] = (chosen, window, issue)

    results = []
    for asset, shift_date in sorted({(key[0], key[1]) for key in resolved}):
        if latest_only and shift_date != max(key[1] for key in resolved if key[0] == asset):
            continue
        entries = [resolved[(asset, shift_date, shift)] for shift in ('Day', 'Night') if (asset, shift_date, shift) in resolved]
        representative = max((entry[0] for entry in entries), key=lambda r: (local_datetime(r.get('retrieved_at')) or datetime.min, r['name']))
        result = dict(name=representative['name'], fleet_number=asset, model=(models or {}).get(asset),
                      shift_date=shift_date, day_hours=None, night_hours=None, total_hours=None, difference=None,
                      source_measurement_timestamp=None, retrieved_at=None)
        issues, measurements, pulls = [], [], []
        result['_shift_rows'] = {}
        for shift in ('Day', 'Night'):
            entry = resolved.get((asset, shift_date, shift))
            if not entry:
                issues.append(f'{shift}: missing reading')
                continue
            row, window, issue = entry
            measurements.append(f"{shift}: {sast_display(row.get('source_measurement_timestamp')) or '—'}")
            pulls.append(f"{shift}: {sast_display(row.get('retrieved_at')) or '—'}")
            result[f'{shift.lower()}_reading'] = row['name']
            if not issue:
                start, end = window
                # A predecessor must be the immediately preceding configured shift,
                # ending exactly at this shift's start, on the same site.
                previous = [entry for k, entry in resolved.items() if k[0] == asset and entry[1]
                            and entry[1][1] == start and entry[0].get('site') == row.get('site')]
                if len(previous) != 1:
                    issue = 'Missing valid previous reading / missing shift or off-shift gap'
                else:
                    baseline = previous[0][0]
                    delta = _number(row.get('operating_hours')) - _number(baseline.get('operating_hours'))
                    if delta < 0:
                        issue = 'Negative meter difference / reset'
                    elif delta > (end - start).total_seconds() / 3600 + 0.001:
                        issue = 'Meter difference exceeds shift duration'
                    else:
                        result[f'{shift.lower()}_hours'] = round(delta, 3)
                        result[f'{shift.lower()}_previous_reading'] = baseline['name']
            source = dict(row)
            source['working_hours'] = result[f'{shift.lower()}_hours']
            source['data_quality'] = issue or 'OK'
            result['_shift_rows'][shift] = source
            if issue:
                issues.append(f'{shift}: {issue}')
        if result['day_hours'] is not None and result['night_hours'] is not None:
            result['total_hours'] = round(result['day_hours'] + result['night_hours'], 3)
            result['difference'] = round(result['day_hours'] - result['night_hours'], 3)
        result['source_measurement_timestamp'] = ' | '.join(measurements)
        result['retrieved_at'] = ' | '.join(pulls)
        latest_measurement = max((local_datetime(entry[0].get('source_measurement_timestamp')) or datetime.min for entry in entries))
        if now and now - latest_measurement > timedelta(hours=24):
            issues.append('Stale: latest Bell measurement is older than 24 hours')
        result['data_quality'] = '; '.join(issues) or 'OK'
        results.append(result)
    return results


def sast_display(value, naive_timezone=SAST):
    stamp = local_datetime(value, naive_timezone)
    return stamp.strftime('%Y-%m-%d %H:%M:%S SAST') if stamp else None


def select_fuel(readings, now):
    """Select latest successful rolling 24h measurement, never sum overlapping windows."""
    groups = defaultdict(list)
    now = local_datetime(now)
    for row in readings:
        measured = local_datetime(row.get('measurement_timestamp'))
        if row.get('superseded_by'):continue
        value = _number(row.get('fuel_consumed'))
        if (row.get('asset') and _successful(row) and measured and measured <= now
                and value is not None and value >= 0 and row.get('record_type') != 'Retrieval Attempt'):
            groups[row['asset']].append(row)
    results = []
    for asset, rows in sorted(groups.items()):
        latest = max(local_datetime(r['measurement_timestamp']) for r in rows)
        candidates = [r for r in rows if local_datetime(r['measurement_timestamp']) == latest]
        row = dict(max(candidates, key=lambda r: (local_datetime(r.get('retrieved_at')) or datetime.min, r['name'])))
        issues = []
        if len({(_number(r['fuel_consumed']), r.get('fuel_units')) for r in candidates}) > 1:
            row['fuel_consumed'] = None
            issues.append('Conflicting duplicate Bell measurement')
        if now - latest > timedelta(hours=24):
            issues.append('Stale: latest Bell measurement is older than 24 hours')
        pulled = local_datetime(row.get('retrieved_at'))
        if not pulled or latest > pulled:
            issues.append('Missing/inconsistent stored pull time; verify timestamp provenance')
        if not row.get('fuel_units'):
            issues.append('Missing fuel units')
        row['fleet_number'] = asset
        row['data_quality'] = '; '.join(issues) or 'OK'
        results.append(row)
    return results
