"""Physical Bell measurement identity and naming, independent of retrieval slots."""
import hashlib
import json
from decimal import Decimal, InvalidOperation

from engineering.controllers.machine_iot_bell import local_datetime, classify_bell_measurement


def measurement_identity(site, asset, timestamp):
    stamp=local_datetime(timestamp)
    if not site or not asset or stamp is None:
        raise ValueError('Bell measurement identity requires site, ERP asset and a valid measurement timestamp.')
    physical=['bell-measurement-v1',site,asset,stamp.isoformat(timespec='microseconds')]
    return hashlib.sha256(json.dumps(physical,separators=(',',':'),ensure_ascii=True).encode()).hexdigest()


def meter_value(value):
    try:
        result=Decimal(str(value))
        if result.is_finite() and result>=0:
            return result
    except (InvalidOperation,ValueError,TypeError):
        pass
    raise ValueError('Bell cumulative meter must be finite and nonnegative.')


def measurement_title(asset,timestamp,site,schedules):
    stamp=local_datetime(timestamp)
    if not asset or stamp is None:
        raise ValueError('Bell measurement name requires asset and measurement timestamp.')
    slot=classify_bell_measurement(dict(asset=asset,site=site,source_measurement_timestamp=stamp),schedules)
    day=slot.get('shift_date')
    label=slot.get('shift') or 'Unclassified'
    from datetime import date
    naming_day=date.fromisoformat(day) if day else stamp.date()
    return f'{asset} - {naming_day:%d-%m-%Y} - {label} ({stamp:%H:%M})',slot
