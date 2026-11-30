"""Register Bell shift jobs at child-table pull times, including hour-later backups."""
from collections import defaultdict
from datetime import timedelta

import frappe

METHOD = 'engineering.controllers.bell_additional.run_scheduled_syncs'
SETTINGS = 'API Bell Settings'


def _minutes(value):
    if isinstance(value, timedelta):
        seconds = value.total_seconds()
    elif hasattr(value, 'hour'):
        seconds = (value.hour * 3600 + value.minute * 60 + value.second
            + getattr(value, "microsecond", 0) / 1_000_000)
    else:
        hour, minute, *rest = str(value).split(':')
        seconds = int(hour) * 3600 + int(minute) * 60 + (float(rest[0]) if rest else 0)
    if not 0 <= seconds < 86400 or seconds % 60:
        frappe.throw("Bell schedule times must use whole minutes between 00:00 and 23:59.")
    return int(seconds // 60)


def shift_crons(settings):
    """Return exact weekly cron slots; day category belongs to shift START date."""
    if not settings.enabled or not settings.operating_hours_schedule_enabled:
        return []
    slots = defaultdict(set)
    for row in settings.operating_hours_schedule or []:
        if not row.enabled or not row.site:
            continue
        days = {'Weekday': range(1, 6), 'Saturday': [6], 'Sunday': [0]}[row.day_of_week]
        pull = _minutes(row.pull_time)
        offset = int(pull < _minutes(row.shift_start))
        for backup in (0, 60):
            rollover, minute_of_day = divmod(pull + backup, 1440)
            hour, minute = divmod(minute_of_day, 60)
            for day in days:
                slots[minute, hour].add((day + offset + rollover) % 7)
    # Merge only slots sharing an identical minute and weekday set. This avoids
    # cron cross-products creating extra pulls when sites have different times.
    grouped = defaultdict(set)
    for (minute, hour), days in slots.items():
        grouped[minute, tuple(sorted(days))].add(hour)
    return sorted(
        f"{minute} {','.join(map(str, sorted(hours)))} * * {','.join(map(str, days))}"
        for (minute, days), hours in grouped.items()
    )


def sync_shift_jobs():
    """Refresh only Bell shift jobs after settings save or a normal migration.

    Frappe's insert_single_event updates the first match by method, so it cannot
    register several distinct cron expressions for the same shared callback.
    Use Scheduled Job Type documents directly and retain their unique constraint.
    No API calls or explicit transaction commits belong here.
    """
    desired = set(shift_crons(frappe.get_single(SETTINGS)))
    existing = frappe.get_all('Scheduled Job Type', filters={'method': METHOD},
        fields=['name', 'cron_format', 'frequency', 'stopped'])
    event_name = frappe.db.get_value('Scheduler Event', {'scheduled_against': SETTINGS, 'method': METHOD})
    if desired and not event_name:
        event_name = frappe.get_doc(dict(doctype='Scheduler Event',
            scheduled_against=SETTINGS, method=METHOD)).insert(ignore_permissions=True).name
    stopped = int(bool(existing) and all(row.stopped for row in existing))
    kept = set()
    for row in existing:
        if row.frequency == 'Cron' and row.cron_format in desired:
            kept.add(row.cron_format)
            # Frappe preserves Scheduler Event-owned jobs during sync_jobs.
            frappe.db.set_value('Scheduled Job Type', row.name,
                'scheduler_event', event_name, update_modified=False)
        else:
            frappe.delete_doc('Scheduled Job Type', row.name, ignore_permissions=True)
    for expression in sorted(desired - kept):
        frappe.get_doc(dict(doctype='Scheduled Job Type', method=METHOD,
            frequency='Cron', cron_format=expression, stopped=stopped, scheduler_event=event_name)).insert(ignore_permissions=True)
    return sorted(desired)
