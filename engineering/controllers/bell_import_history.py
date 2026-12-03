"""One active expected Bell reading with append-only, job-deduplicated attempts."""
import hashlib
import json
from uuid import uuid4
import frappe
from frappe.utils import get_datetime
from engineering.controllers.bell_measurement_identity import measurement_identity

READINGS='Bell Operating Hours Reading'
IMPORT_HISTORY_WRITE=object()


def job_identity(explicit=None):
    if explicit:
        return explicit
    from engineering.controllers.bell_manual import current_reservation
    reservation=current_reservation()
    if reservation:
        return reservation['token']
    from rq import get_current_job
    job=get_current_job()
    if job:
        return job.id
    token=getattr(frappe.local,'bell_import_job_id',None)
    if not token:
        token=uuid4().hex
        frappe.local.bell_import_job_id=token
    return token


def _lock(identity, namespace="hours"):
    name='bell-'+namespace+'-'+identity[:48]
    if frappe.db.sql('SELECT GET_LOCK(%s, 10)',(name,))[0][0]!=1:
        raise frappe.ValidationError('This Bell shift is being imported; retry the job.')
    # Hold through transaction completion, including inserts not yet visible to
    # another connection. A current read inside this lock avoids stale snapshots.
    release=lambda: frappe.db.sql('SELECT RELEASE_LOCK(%s)',(name,))
    frappe.db.after_commit.add(release)
    frappe.db.after_rollback.add(release)


def _append(doc, identity, pulled, kind, outcome, reason, machine, legacy=None):
    key=hashlib.sha256(f'{doc.reading_key}|{identity}'.encode()).hexdigest()
    if any(row.attempt_identity==key for row in doc.get('import_history',[])):
        return False
    from engineering.controllers.bell_operating_hours import _source_local
    try:
        stamp=_source_local(machine)
    except (ValueError,TypeError):
        stamp=None
    meter=machine.get('operating_hours_raw')
    if meter is None and machine.get('operating_hours') is not None:
        meter=str(machine['operating_hours'])
    raw=machine.get('operating_hours_timestamp_raw')
    if raw is None and machine.get('operating_hours_timestamp') is not None:
        raw=str(machine['operating_hours_timestamp'])
    doc.append('import_history',dict(attempt_identity=key,pulled_at=pulled,
        attempt_type=kind,outcome=outcome,reason=str(reason or '')[:500],
        returned_meter=meter,returned_timestamp=stamp,raw_timestamp=raw,
        legacy_reading=legacy))
    return True


def _legacy(doc, old):
    """Copy recoverable diagnostics on touch; retain source records and text."""
    if old.get('import_history'):
        for row in old.import_history:
            key=hashlib.sha256(f'{doc.reading_key}|imported|{row.attempt_identity}'.encode()).hexdigest()
            if not any(r.attempt_identity==key for r in doc.get('import_history',[])):
                values={key:row.get(key) for key in ('attempt_identity','pulled_at','attempt_type','outcome',
                    'reason','returned_meter','returned_timestamp','raw_timestamp','legacy_reading')}
                values['attempt_identity']=key
                values['legacy_reading']=values['legacy_reading'] or old.name
                doc.append('import_history',values)
        return
    text=old.get('import_error_details') or old.get('import_error') or ''
    found=False
    lines=text.splitlines()
    for i,line in enumerate(lines):
        if not line.startswith('Bell measurement diagnostics: '):continue
        try:
            data=json.loads(line.split(': ',1)[1])
        except (ValueError,TypeError):continue
        pulled=get_datetime(data.get('retrieved_at_sast') or old.retrieved_at)
        machine=dict(operating_hours=data.get('returned_meter'),operating_hours_raw=data.get('raw_meter'),
            operating_hours_timestamp=data.get('normalized_timestamp_utc'),operating_hours_timestamp_raw=data.get('raw_timestamp'))
        _append(doc,f'legacy:{old.name}:{i}',pulled,(data.get('attempt') or 'Manual').title(),
            'No Hours' if old.import_status in ('No Hours','Resolved') else old.import_status,lines[i-1] if i else '',machine,old.name)
        found=True
    if not found:
        kind='Primary' if text.lower().startswith('primary:') else 'Backup' if text.lower().startswith('backup:') else 'Manual'
        # Legacy accepted timestamps are already SAST; convert back to UTC only
        # for the shared diagnostic formatter. Never infer an expected endpoint.
        from engineering.controllers.bell_operating_hours import TZ,timezone
        stamp=old.get('source_measurement_timestamp')
        utc=get_datetime(stamp).replace(tzinfo=TZ).astimezone(timezone.utc) if stamp else None
        _append(doc,'legacy:'+old.name,old.get('last_import_attempt') or old.retrieved_at,kind,
            old.import_status if old.import_status!='Resolved' else 'No Hours',text,
            dict(operating_hours=old.get('operating_hours'),operating_hours_timestamp=utc),old.name)


def record_attempt(machine,mapping,schedule=None,shift_date=None,attempt_type='Manual',job_id=None,reason=None):
    from engineering.controllers.bell_operating_hours import (_shift_window,_source_local,_finite_meter,
        _valid_reading,_import_fields,_issue_status,now_datetime)
    asset=mapping.asset
    site=schedule.site if schedule else frappe.db.get_value('Asset',asset,'location')
    if not asset or not site:
        raise frappe.ValidationError('An approved machine and site are required for Bell Import History.')
    pulled=now_datetime();job=job_identity(job_id)
    start,end=_shift_window(schedule,shift_date) if schedule and shift_date else (None,None)
    try:source=_source_local(machine)
    except (TypeError,ValueError):source=None
    valid=_finite_meter(machine.get('operating_hours')) and source is not None and (end is None or source==end)
    identity=measurement_identity(site,asset,end) if end else hashlib.sha256(f'manual|{site}|{asset}|{job}'.encode()).hexdigest()
    _lock(identity)
    filters={'site':site,'asset':asset,'shift_end':end} if end else ({'site':site,'asset':asset,'source_measurement_timestamp':source,'import_status':'Success'} if valid else {'reading_key':identity})
    fields=['name','import_status','operating_hours','shift_end',
        'source_measurement_timestamp','import_failed','duplicate_of','measurement_conflict','expected_identity']
    candidates=frappe.db.get_values(READINGS,filters,fields,as_dict=True,for_update=True)
    if end:
        physical=frappe.db.get_values(READINGS,{'site':site,'asset':asset,
            'source_measurement_timestamp':end,'import_status':'Success'},fields,as_dict=True,for_update=True)
        candidates += [r for r in physical if not r.shift_end and not any(c.name==r.name for c in candidates)]
    if end:
        # A legacy row's expected end alone cannot turn a stale accepted meter
        # into a valid reading for this shift.
        successes=[r for r in candidates if _valid_reading(r) and get_datetime(r.source_measurement_timestamp)==end]
        if len({float(r.operating_hours) for r in successes})>1:
            raise frappe.ValidationError('Conflicting Bell meters for this expected shift end.')
    else:successes=[r for r in candidates if _valid_reading(r)]
    eligible=[r for r in candidates if r.import_status in ('No Hours','Failed') and not r.duplicate_of and not r.measurement_conflict]
    choice=next((r for r in successes if r.expected_identity==identity),None) or (successes[0] if successes else None)
    choice=choice or next((r for r in eligible if r.expected_identity==identity),None) or (eligible[0] if eligible else None)
    existing=bool(choice)
    if existing:
        doc=frappe.get_doc(READINGS,choice.name,for_update=True)
    else:
        title=(f'{asset} - {shift_date:%d-%m-%Y} - {schedule.shift} ({end:%H:%M})' if end
               else f'{asset} - {pulled:%d-%m-%Y} - Manual - {identity[-8:]}')
        doc=frappe.get_doc(dict(doctype=READINGS,reading_key=identity,record_title=title,asset=asset,site=site,
            shift_date=shift_date,shift=schedule.shift if schedule else 'Manual',shift_start=start,shift_end=end,
            scheduled_pull_time=schedule.pull_time if schedule else None,retrieved_at=pulled,
            pin=mapping.get('pin') if hasattr(mapping,'get') else getattr(mapping,'pin',None),
            equipment_id=machine.get('equipment_id') or getattr(mapping,'equipment_id',None),
            day_of_week=shift_date.strftime('%A') if shift_date else None,
            operating_hours=None,import_status='No Hours'))
    was_success=_valid_reading(doc.as_dict()) and (not end or get_datetime(doc.source_measurement_timestamp)==end)
    historical_details=doc.get('import_error_details')
    for old in candidates:
        full=frappe.get_doc(READINGS,old.name)
        if not (old.name==doc.name and doc.get('import_history')):_legacy(doc,full)
    if reason is None and not valid:
        reason=('Bell Fleet response did not contain operating hours and measurement timestamp.'
                if not _finite_meter(machine.get('operating_hours')) or source is None
                else 'Bell measurement does not match the expected shift boundary.')
    outcome='Success' if valid and not reason else _issue_status(reason)
    if valid and was_success and float(doc.operating_hours)!=float(machine['operating_hours']):
        outcome='Failed';reason='Conflicting returned meter; the accepted successful reading was preserved.'
    added=_append(doc,job,pulled,attempt_type.title(),outcome,reason,machine)
    if end:
        # Transfer the active identity under the same transaction lock when a
        # valid legacy success supersedes an earlier expected issue.
        for old in candidates:
            if old.name!=doc.name and old.expected_identity==identity:
                frappe.db.set_value(READINGS,old.name,{'expected_identity':None},update_modified=False)
        doc.expected_identity=identity
        doc.shift_start=start;doc.shift_end=end;doc.shift_date=shift_date;doc.shift=schedule.shift
        doc.scheduled_pull_time=schedule.pull_time
        doc.record_title=f'{asset} - {shift_date:%d-%m-%Y} - {schedule.shift} ({end:%H:%M})'
    if added and outcome=='Success' and not was_success:
        doc.update(_import_fields('Success','',pulled))
        doc.operating_hours=machine['operating_hours'];doc.source_measurement_timestamp=source
        doc.measurement_identity=measurement_identity(site,asset,source)
        doc.retrieval_status='Reporting';doc.resolved_by=None;doc.resolved_at=None
        doc.duplicate_of=None;doc.superseded_by=None
        doc.retrieved_at=pulled
        doc.fleet_snapshot_timestamp=machine.get('fleet_snapshot_timestamp')
        doc.source_checksum=hashlib.sha256(f"{asset}|{machine['operating_hours']}|{source}".encode()).hexdigest()
    elif not was_success and outcome!='Success':
        doc.update(_import_fields(outcome,reason,pulled))
        doc.operating_hours=None;doc.source_measurement_timestamp=None;doc.measurement_identity=None
        doc.retrieval_status='Not Reporting'
        doc.retrieved_at=pulled
    if added:doc.last_import_attempt=pulled
    if historical_details:doc.import_error_details=historical_details
    # Preserve original diagnostic text and IDs when adopting a legacy row.
    doc.flags.bell_import_history_write=IMPORT_HISTORY_WRITE
    if not existing:doc.insert(ignore_permissions=True)
    else:doc.save(ignore_permissions=True)
    for old in candidates:
        if old.name!=doc.name:
            frappe.db.set_value(READINGS,old.name,{'superseded_by':doc.name},update_modified=False)
    return dict(name=doc.name,status=doc.import_status,attempt_added=added,
                outcome='duplicate' if was_success else 'created' if doc.import_status=='Success' else 'missing_measurement')


@frappe.whitelist()
def get_active_names():
    frappe.has_permission(READINGS,'read',throw=True)
    rows=frappe.get_list(READINGS,fields=['name','site','asset','shift_end','import_status','expected_identity',
        'operating_hours','source_measurement_timestamp','import_failed','duplicate_of','measurement_conflict','superseded_by'],
        order_by='creation asc, name asc',limit_page_length=0)
    groups={}
    from engineering.controllers.bell_operating_hours import _valid_reading
    for row in rows:
        if row.superseded_by or row.duplicate_of or row.import_status=='Resolved':continue
        key=(row.site,row.asset,str(row.shift_end)) if row.site and row.asset and row.shift_end else (row.name,)
        valid=_valid_reading(row) and (not row.shift_end or row.source_measurement_timestamp==row.shift_end)
        rank=(bool(valid),bool(row.expected_identity))
        if key not in groups or rank>groups[key][0]:groups[key]=(rank,row.name)
    return [value[1] for value in groups.values()]
