"""Read-only Bell metric projections; each value keeps its measurement time."""
from collections import defaultdict
from datetime import datetime, timedelta

from engineering.controllers.machine_iot_bell import local_datetime
from engineering.controllers.machine_iot_report import classify_shift


METRICS = {
    'payload': (('payload', 'payload_timestamp', 'payload_units'),
                ('load_count', 'load_count_timestamp', None)),
    'loads': (('load_count', 'load_count_timestamp', None),),
    'idle': (('idle_hours', 'idle_hours_timestamp', None),),
    'levels': (('fuel_remaining', 'fuel_remaining_timestamp', None),
               ('def_remaining', 'def_remaining_timestamp', None)),
}


def project_bell_metrics(rows, dataset, schedules, now):
    """Project independently before filtering; never change source documents.

    Exact shift endpoints belong to the completed shift. Other measurements
    belong to the configured interval containing the timestamp. Unknown times
    and schedule gaps remain unclassified, never filled from retrieval time.
    """
    now = local_datetime(now)
    definitions = METRICS[dataset]
    output = []
    identities = defaultdict(list)
    for source in rows:
        for field, time_field, unit_field in definitions:
            if source.get(field) in (None, '') and not source.get(time_field):
                continue
            row = dict(source)
            for other_field, other_time, other_unit in definitions:
                row[other_field] = None
                row[other_time] = None
                if other_unit:
                    row[other_unit] = None
            measured = local_datetime(source.get(time_field))
            pulled = local_datetime(source.get('fetched_at'))
            row[field] = source.get(field)
            row[time_field] = measured
            if unit_field:
                row[unit_field] = source.get(unit_field)

            shift, day = classify_shift(measured, row.get('site'), schedules, completed=True)
            if not shift:
                shift, day = classify_shift(measured, row.get('site'), schedules)
            row.update(
                _measurement=measured, _metric=field, shift=shift,
                operational_date=day or (measured.date().isoformat() if measured else None),
                shift_date=day, shift_start=None, shift_end=None,
                scheduled_pull_time=None,
            )
            messages = [part.strip() for part in str(source.get('data_quality') or '').split(';')
                        if part.strip() and part.strip() not in (
                            'OK', 'Unknown shift', 'Missing source timestamp', 'Future source timestamp'
                        ) and not part.strip().startswith('Stale')]
            if not measured:
                messages.append('Missing Bell measurement timestamp')
            if not shift:
                messages.append('Unknown shift')
            if measured and now and measured > now:
                messages.append('Future Bell measurement timestamp')
            if not pulled:
                messages.append('Missing ERP pull timestamp')
            elif measured and measured > pulled:
                messages.append('ERP pull predates Bell measurement')
            row['stale'] = bool(measured and pulled and pulled - measured > timedelta(hours=24))
            if row['stale']:
                messages.append('Stale at pull: Bell measurement older than 24 hours')
            row['_reporting'] = bool(
                row.get('asset') and measured and now and measured <= now
                and row.get('import_status') != 'Failed' and not row['stale']
            )
            row['data_quality'] = '; '.join(dict.fromkeys(messages)) or 'OK'
            if measured:
                identity = (row.get('asset') or row['name'], row.get('site'), field, measured)
                identities[identity].append(row)
            output.append(row)

    # Detect contradictory values at the same source time; do not silently pick one.
    keep = set()
    for readings in identities.values():
        field = readings[0]['_metric']
        unit_field = next(unit for name, _, unit in definitions if name == field)
        values = {(str(row.get(field)), str(row.get(unit_field)) if unit_field else '')
                  for row in readings}
        if len(values) > 1:
            for row in readings:
                old = row['data_quality']
                row['data_quality'] = (old + '; ' if old != 'OK' else '') + 'Conflicting Bell measurement'
        newest = max(readings, key=lambda row: (
            local_datetime(row.get('fetched_at')) or datetime.min, str(row.get('name') or '')
        ))
        keep.add(id(newest))
    return [row for row in output if not row['_measurement'] or id(row) in keep]
