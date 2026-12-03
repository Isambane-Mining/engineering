"""Exact Fuel shift identities and append-only attempts; no inferred measurement periods."""
import hashlib
import json
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import frappe
from frappe.utils import get_datetime, getdate
from engineering.controllers.bell_import_history import IMPORT_HISTORY_WRITE, _lock, job_identity
from engineering.controllers.bell_measurement_identity import measurement_identity, meter_value

FUEL = 'Bell Equipment Fuel Consumption'
TZ = ZoneInfo('Africa/Johannesburg')
HISTORY_FIELDS = ('attempt_identity','job_identity','pulled_at','attempt_type','outcome','reason',
                  'returned_litres','returned_units','returned_timestamp','returned_measurements','legacy_reading')


def litres(value, units):
    if isinstance(value, bool) or str(units or '').strip().lower() not in ('l','litre','litres','liter','liters'):
        raise ValueError('Fuel requires finite nonnegative litres and recognised litre units.')
    try:return float(meter_value(value))
    except ValueError:raise ValueError('Fuel litres must be finite and nonnegative.') from None


def event_time(event):
    # Bell event timestamps are UTC. Persist their original instant as SAST.
    stamp=get_datetime(event[0])
    if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(TZ).replace(tzinfo=None)


def _valid(row, end=None):
    try:
        litres(row.get('fuel_consumed'),row.get('fuel_units'))
        return (row.get('import_status')=='Success' and not row.get('import_failed')
                and row.get('measurement_timestamp') and (end is None or get_datetime(row.get('measurement_timestamp'))==end))
    except (ValueError,TypeError):return False


def _append(doc, job, pulled, kind, outcome, reason, events, legacy=None):
    job_key=hashlib.sha256(str(job).encode()).hexdigest()
    if any(r.get('job_identity')==job_key for r in doc.get('import_history',[])):return False
    measurements=[dict(value=None if data.get('FuelConsumed') is None else str(data['FuelConsumed']),
        units=data.get('FuelUnits'),timestamp=str(stamp),sast=event_time((stamp,data,raw)).isoformat())
        for stamp,data,raw in events]
    expected=get_datetime(doc.shift_end) if doc.get('shift_end') else None
    returned=next((r for r in measurements if expected and get_datetime(r['sast'])==expected),None)
    returned=returned or (max(measurements,key=lambda r:r['sast']) if measurements else {})
    doc.append('import_history',dict(attempt_identity=hashlib.sha256(f'{doc.external_key}|{job_key}'.encode()).hexdigest(),
        job_identity=job_key,pulled_at=pulled,attempt_type=kind,outcome=outcome,reason=str(reason or '')[:500],
        returned_litres=returned.get('value'),returned_units=returned.get('units'),
        returned_timestamp=returned.get('sast'),returned_measurements=json.dumps(measurements),legacy_reading=legacy))
    return True


def _legacy(doc, old):
    if old.get('import_history'):
        for row in old.import_history:
            if any(r.get('job_identity')==row.job_identity for r in doc.get('import_history',[])):continue
            values={f:row.get(f) for f in HISTORY_FIELDS}
            values['attempt_identity']=hashlib.sha256(f'{doc.external_key}|{row.job_identity}'.encode()).hexdigest()
            values['legacy_reading']=row.get('legacy_reading') or old.name
            doc.append('import_history',values)
        return
    events=[]
    if old.get('measurement_timestamp'):
        stamp=get_datetime(old.measurement_timestamp).replace(tzinfo=TZ).astimezone(timezone.utc)
        events=[(stamp,dict(FuelConsumed=old.fuel_consumed,FuelUnits=old.fuel_units),'')]
    pulled=get_datetime(old.get('last_import_attempt') or old.retrieved_at).replace(tzinfo=timezone.utc).astimezone(TZ).replace(tzinfo=None)
    _append(doc,'legacy:'+old.name,pulled,'Manual',old.import_status,
        old.get('import_error_details') or old.get('import_error'),events,old.name)


def record_attempt(mapping, schedule=None, shift_date=None, events=None, attempt_type='Manual', job_id=None,
                   error=None, pulled_at=None, query_start=None):
    from engineering.controllers.bell_operating_hours import _shift_window
    from engineering.controllers.bell_additional import _identity, _key
    events=events or []
    now=pulled_at or datetime.now(timezone.utc)
    if now.tzinfo is None:now=now.replace(tzinfo=timezone.utc)
    pulled=now.astimezone(TZ).replace(tzinfo=None)
    site=schedule.site if schedule else frappe.db.get_value('Asset',mapping.asset,'location')
    if not site or not mapping.asset:raise frappe.ValidationError('Fuel requires an approved machine and site.')
    start,end=_shift_window(schedule,getdate(shift_date)) if schedule and shift_date else (None,None)
    if not end and events:
        # A manual/later response may recover an existing explicit endpoint only.
        known=frappe.db.get_value(FUEL,dict(site=site,asset=mapping.asset,shift_end=event_time(events[0]),
            expected_identity=['is','set']),['name','shift_date','shift','shift_start','shift_end','scheduled_pull_time'],as_dict=True)
        if known:
            schedule=frappe._dict(site=site,shift=known.shift,pull_time=known.scheduled_pull_time)
            shift_date=getdate(known.shift_date);start=get_datetime(known.shift_start);end=get_datetime(known.shift_end)
    source=end or (event_time(events[0]) if events else None)
    if source is None:raise frappe.ValidationError('Unscheduled Fuel attempts require an original measurement timestamp.')
    identity=measurement_identity(site,mapping.asset,source)
    _lock(identity,namespace='fuel')
    if not end:
        current=frappe.db.get_values(FUEL,dict(site=site,asset=mapping.asset,shift_end=source,
            expected_identity=['is','set']),['name','shift','shift_date','shift_start','shift_end','scheduled_pull_time'],as_dict=True,for_update=True)
        if current:
            known=current[0]
            schedule=frappe._dict(site=site,shift=known.shift,pull_time=known.scheduled_pull_time)
            shift_date=getdate(known.shift_date);start=get_datetime(known.shift_start);end=get_datetime(known.shift_end)
    # Current reads under the transaction-held lock also see a concurrent winner.
    candidates=frappe.db.get_values(FUEL,dict(site=site,asset=mapping.asset,measurement_timestamp=source),['name'],as_dict=True,for_update=True)
    if end:
        candidates+=frappe.db.get_values(FUEL,dict(site=site,asset=mapping.asset,shift_end=end),['name'],as_dict=True,for_update=True)
    docs=[frappe.get_doc(FUEL,r.name,for_update=True) for r in {r.name:r for r in candidates}.values()]
    choice=next((r for r in docs if r.get('expected_identity')==identity),None)
    choice=choice or next((r for r in docs if _valid(r,source)),None)
    choice=choice or next((r for r in docs if not r.get('superseded_by') and r.import_status in ('No Fuel Reading','Failed')),None)
    existing=choice is not None
    if existing:doc=choice
    else:
        title=(f'{mapping.asset} - {getdate(shift_date):%d-%m-%Y} - {schedule.shift} ({end:%H:%M})' if end
               else f'{mapping.asset} - {source:%d-%m-%Y %H:%M:%S} - Fuel (24h)')
        if frappe.db.exists(FUEL,{'record_title':title}):title+=f' - {identity[-8:]}'
        key='FUEL-SHIFT-'+identity if end else _key('FUEL24',mapping.pin,(get_datetime(events[0][0]).replace(tzinfo=None).isoformat(),))
        doc=frappe.get_doc(dict(doctype=FUEL,external_key=key,record_title=title,**_identity(mapping),site=site,
            import_status='No Fuel Reading',fuel_consumed=None,retrieved_at=now.replace(tzinfo=None)))
    was_success=bool(_valid(doc,source))
    original_details=doc.get('import_error_details')
    for old in docs:
        if old.name!=doc.name or not doc.get('import_history'):_legacy(doc,old)
    accepted_docs=[old for old in docs if _valid(old,source)]
    if len({litres(old.fuel_consumed,old.fuel_units) for old in accepted_docs})>1:
        raise frappe.ValidationError('Conflicting existing fuel values at the same expected endpoint.')
    if not was_success:
        if accepted_docs:
            # Exact historical acceptance is evidence even when this response
            # is empty. Preserve the expected parent's ID and its earlier issues.
            old=accepted_docs[0]
            for field in ('fuel_consumed','fuel_units','measurement_timestamp','retrieved_at',
                          'source_event_xml','source_checksum'):
                doc.set(field,old.get(field))
            doc.import_status='Success';doc.import_failed=0;doc.retrieval_status='Reporting'
            doc.import_error='';was_success=True
    matching=[event for event in events if event_time(event)==source]
    accepted=None
    reason=error
    outcome='Failed' if error else 'No Fuel Reading'
    if not error and matching:
        nonempty=[e for e in matching if e[1].get('FuelConsumed') not in (None,'')]
        if nonempty:
            try:
                values={litres(e[1]['FuelConsumed'],e[1].get('FuelUnits')) for e in nonempty}
                if len(values)!=1:raise ValueError('Conflicting fuel values at the same measurement timestamp.')
                accepted=nonempty[0];outcome='Success';reason=''
            except (ValueError,TypeError) as exc:outcome='Failed';reason=str(exc)
    if outcome=='No Fuel Reading':reason='Bell returned no fuel measurement matching the expected shift end.' if end else 'Bell returned no fuel litres.'
    if outcome=='Success' and was_success and litres(doc.fuel_consumed,doc.fuel_units)!=litres(accepted[1]['FuelConsumed'],accepted[1].get('FuelUnits')):
        outcome='Failed';reason='Conflicting returned litres; the accepted successful reading was preserved.'
    if end:
        doc.expected_identity=identity;doc.shift_start=start;doc.shift_end=end
        doc.shift_date=getdate(shift_date);doc.shift=schedule.shift;doc.scheduled_pull_time=schedule.pull_time
        doc.period_unverified=0
    else:
        doc.period_unverified=1;doc.shift='Manual';doc.shift_date=None;doc.scheduled_pull_time=None
    added=_append(doc,job_identity(job_id),pulled,attempt_type,outcome,reason,events)
    if added:
        doc.last_import_attempt=now.replace(tzinfo=None)
        if not was_success:
            doc.import_status=outcome;doc.import_failed=int(outcome=='Failed')
            doc.import_error=str(reason or '')[:140];doc.import_error_details=str(reason or '')[:4000]
            doc.retrieval_status='Reporting' if outcome=='Success' else 'Not Reporting'
            doc.retrieved_at=now.astimezone(timezone.utc).replace(tzinfo=None)
            doc.fuel_consumed=litres(accepted[1]['FuelConsumed'],accepted[1].get('FuelUnits')) if outcome=='Success' else None
            doc.fuel_units=accepted[1].get('FuelUnits') if outcome=='Success' else ''
            doc.measurement_timestamp=source if outcome=='Success' or not end else None
            if accepted:
                doc.source_event_xml=accepted[2];doc.source_checksum=hashlib.sha256(accepted[2].encode()).hexdigest()
            doc.query_start=query_start;doc.query_end=now.astimezone(timezone.utc).replace(tzinfo=None)
    if original_details:doc.import_error_details=original_details
    doc.flags.bell_import_history_write=IMPORT_HISTORY_WRITE
    if existing:doc.save(ignore_permissions=True)
    else:doc.insert(ignore_permissions=True)
    for old in docs:
        if old.name!=doc.name:frappe.db.set_value(FUEL,old.name,{'superseded_by':doc.name},update_modified=False)
    return dict(name=doc.name,status=doc.import_status,attempt_added=added,
                outcome='updated' if existing else 'created')


@frappe.whitelist()
def get_active_names():
    frappe.has_permission(FUEL,'read',throw=True)
    rows=frappe.get_list(FUEL,fields=['name','site','asset','shift_end','measurement_timestamp','superseded_by',
        'import_status','import_failed','fuel_consumed','fuel_units','expected_identity'],order_by='creation asc, name asc',limit_page_length=0)
    groups={}
    for row in rows:
        if row.superseded_by:continue
        stamp=row.shift_end or row.measurement_timestamp
        key=(row.site,row.asset,str(stamp)) if row.site and row.asset and stamp else (row.name,)
        rank=(bool(_valid(row,row.shift_end)),bool(row.expected_identity))
        if key not in groups or rank>groups[key][0]:groups[key]=(rank,row.name)
    return [value[1] for value in groups.values()]
