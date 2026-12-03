"""Shared, database-free filter, schedule and summary rules for Machine IoT."""
import json
from collections import defaultdict
from datetime import date, datetime, timedelta

from engineering.controllers.machine_iot_bell import local_datetime, _number, _time


def normalize_filters(value=None, search=''):
    if isinstance(value, str):
        value = json.loads(value)
    if value is not None and not isinstance(value, dict):
        raise ValueError('Invalid report filters.')
    value = value or {}
    result = {key: str(value.get(key) or '').strip() for key in ('date_from','date_to','site','shift','import_status','fleet_number')}
    for key in ('date_from','date_to'):
        if result[key]:
            result[key] = date.fromisoformat(result[key]).isoformat()
    if result['date_from'] and result['date_to'] and result['date_from'] > result['date_to']:
        raise ValueError('Date From must not be later than Date To.')
    for field, allowed in (('shift', ('','All','Day','Night')), ('import_status', ('','All','Success','No Fuel Reading','Failed','Stale'))):
        if result[field] not in allowed:
            raise ValueError('Invalid '+field.replace('_',' ')+'.')
        if result[field] == 'All':result[field] = ''
    sites = value.get("site") or []
    if isinstance(sites, str):
        sites = json.loads(sites) if sites.lstrip().startswith("[") else [sites]
    if not isinstance(sites, list) or any(not isinstance(site, str) for site in sites):
        raise ValueError("Invalid site selection.")
    result["site"] = [] if "All Sites" in sites else list(dict.fromkeys(
        site.strip() for site in sites if site.strip()
    ))
    result['fleet_number'] = (result['fleet_number'] or search or '').strip()[:100]
    return result


def classify_shift(stamp, site, schedules, completed=False):
    stamp = local_datetime(stamp)
    if not stamp or not site:return None, None
    matches = []
    for day in (stamp.date()-timedelta(days=1),stamp.date()):
        category = 'Weekday' if day.weekday()<5 else 'Saturday' if day.weekday()==5 else 'Sunday'
        for schedule in schedules:
            if not schedule.get('enabled') or schedule.get('site') != site or schedule.get('day_of_week') != category:
                continue
            start_time,end_time = _time(schedule.get('shift_start')),_time(schedule.get('shift_end'))
            if not start_time or not end_time:continue
            start,end = datetime.combine(day,start_time),datetime.combine(day,end_time)
            if end<=start:end+=timedelta(days=1)
            if (stamp==end if completed else start<=stamp<end):
                matches.append((schedule.get('shift'),day.isoformat()))
    return matches[0] if len(matches)==1 else (None,None)


def filter_rows(rows, filters, include_status=True):
    result=[]
    for row in rows:
        day=str(row.get('operational_date') or '')[:10]
        if filters['date_from'] and (not day or day<filters['date_from']):continue
        if filters['date_to'] and (not day or day>filters['date_to']):continue
        if filters['site'] and row.get('site') not in filters['site']:continue
        if filters['shift'] and row.get('shift')!=filters['shift']:continue
        if filters['fleet_number'].casefold() not in str(row.get('fleet_number') or '').casefold():continue
        status=filters['import_status']
        if include_status and status:
            if status=='Stale':
                if not row.get('stale'):continue
            elif row.get('import_status')!=status:continue
        result.append(row)
    return result


def summarize(rows, dataset=None):
    unique={}
    for row in rows:
        key=(row.get('_doctype'),row.get('name'))
        previous=unique.get(key)
        if previous is None or row.get('stale'):unique[key]=row
    reporting={r.get('fleet_number') for r in rows if r.get('fleet_number') and r.get('import_status')!='Failed' and not r.get('stale') and r.get('_reporting',True)}
    hours=[r for r in rows if (dataset=='hours' or r.get('_dataset')=='hours') and r.get('import_status')!='Failed']
    def total(field):
        values=[_number(r.get(field)) for r in hours if _number(r.get(field)) is not None]
        return round(sum(values),3) if values else None
    day,night=total('day_hours'),total('night_hours')
    known=[v for v in (day,night) if v is not None]
    summary=dict(machines_reporting=len(reporting),total_hours=round(sum(known),3) if known else None,
                 day_hours=day,night_hours=night,diesel_usage=None,
                 failed_imports=sum(r.get('_failed_imports',r.get('import_status')=='Failed') for r in unique.values()),
                 stale_measurements=sum(bool(r.get('stale')) for r in unique.values()))
    if hours and all(r.get('_doctype')=='Bell Operating Hours Reading' for r in hours):
        # Bell daily totals require all selected shifts, as in the table/export.
        summary['total_hours']=total('total_hours')
    fuel=[r for r in rows if (dataset in ('fuel','fuel_events') or r.get('_dataset')=='fuel') and r.get('import_status')!='Failed' and _number(r.get('diesel_used_24h',r.get('fuel_consumed'))) is not None and _number(r.get('diesel_used_24h',r.get('fuel_consumed')))>=0]
    latest={}
    for row in fuel:
        asset=row.get('fleet_number');stamp=local_datetime(row.get('measurement_timestamp'))
        if asset and stamp and (asset not in latest or stamp>local_datetime(latest[asset].get('measurement_timestamp'))):latest[asset]=row
    if latest:
        totals=defaultdict(float)
        for row in latest.values():
            totals[row.get('diesel_units',row.get('fuel_units')) or 'Unknown units']+=_number(row.get('diesel_used_24h',row.get('fuel_consumed')))
        summary['diesel_usage']={unit:round(value,3) for unit,value in sorted(totals.items())}
    groups=defaultdict(lambda:dict(day_hours=[],night_hours=[]))
    for row in hours:
        for field in ('day_hours','night_hours'):
            if _number(row.get(field)) is not None:groups[row['fleet_number']][field].append(_number(row[field]))
    comparison=[]
    for asset,values in sorted(groups.items()):
        d=round(sum(values['day_hours']),3) if values['day_hours'] else None
        n=round(sum(values['night_hours']),3) if values['night_hours'] else None
        comparison.append(dict(fleet_number=asset,day_hours=d,night_hours=n,difference=round(d-n,3) if d is not None and n is not None else None))
    return dict(summary=summary,comparison=comparison)
