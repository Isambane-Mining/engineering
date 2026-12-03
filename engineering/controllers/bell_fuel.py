"""Fuel import orchestration using existing Bell HTTP, status and diagnostic helpers."""
from datetime import timedelta, timezone
import frappe
from engineering.controllers import bell_fuel_history as history
from engineering.controllers.bell_import_history import job_identity
from engineering.controllers.bell_additional_diagnostics import log_failure
from engineering.controllers.bell_client import BellRequestBlocked
from redis.exceptions import LockError

FUEL_TIMER = 'bell_fuel_batch_retry_at'


def claim_request():
    """Reserve one Fuel batch, independently of the shared Fleet request timer."""
    if not getattr(frappe.local, 'site', None):
        return
    from engineering.controllers import bell_manual as manual
    try:
        with manual._mutex():
            now = manual._now()
            state = manual._clean(manual._read(), now)
            owner = manual.current_reservation()
            own_manual = bool(owner and owner.get('token') == state.get('token'))
            if not own_manual:
                if state.get('token'):
                    raise BellRequestBlocked('A manual Bell pull is in progress.', in_progress=True)
                if state.get('retry_at', 0) > now:
                    raise BellRequestBlocked('Bell buttons are cooling down.', retry_at=state['retry_at'])
            key = frappe.cache.make_key(FUEL_TIMER)
            retry_at = frappe.cache.get(key)
            if retry_at and float(retry_at) > now:
                raise BellRequestBlocked('Bell Fuel is cooling down.', retry_at=float(retry_at))
            # Raw Redis writes fail closed. Reserve before authentication/HTTP.
            frappe.cache.set(key, str(now + 300), ex=300)
    except LockError:
        raise BellRequestBlocked('Bell Fuel admission is in progress.', in_progress=True) from None


def needs_backup(mapping, entry):
    """Only an exact, accepted success can suppress this machine's backup."""
    row, day, _, _ = entry
    end = bell_fuel_end(row, day)
    candidates = frappe.get_all(history.FUEL, filters={
        'site': row.site, 'asset': mapping.asset, 'measurement_timestamp': end,
        'import_status': 'Success', 'superseded_by': ['is', 'not set'],
    }, fields=['*'])
    return not any(history._valid(candidate, end) for candidate in candidates)



def run_import(settings, scheduled=False, site_filter=None, schedule_entries=None):
    from engineering.controllers import bell_additional as bell
    stage,token='prepare',None
    request_sent=False
    counts=dict(created=0,updated=0,machines=0,failed_machines=0,missing_machines=0,skipped_machines=0)
    failures=[]
    # One stable ID per actual worker/manual request; scheduled entries retain
    # their reservation keys. A later job can resolve an earlier expected end.
    job=job_identity()
    now=bell.datetime.now(timezone.utc)
    try:
        days=int(settings.fuel_consumption_lookback_days or 30)
        if not 1<=days<=365:raise bell.BellAdditionalError('Lookback period must be 1-365 days.')
        initial_start=now-timedelta(days=days)
        mappings=bell._machine_mappings(settings)
        if site_filter is not None:
            mappings=[m for m in mappings if frappe.db.get_value('Asset',m.asset,'location') in site_filter]
            if not mappings:return dict(ok=True,count=0,message='No mapped Bell machines at scheduled sites.')
        entries={entry[0].site:entry for entry in schedule_entries or []}
        if schedule_entries:
            mappings=[m for m in mappings if (entry:=entries.get(frappe.db.get_value('Asset',m.asset,'location')))
                and ('|backup=' not in entry[2] or needs_backup(m,entry))]
            if not mappings:
                return dict(ok=True,count=0,skipped_backup=True,message='All expected Fuel readings succeeded; backup skipped.')
        stage='admission';claim_request()
        stage='authenticate';request_sent=True;token=bell._credentials(settings)
        for mapping in mappings:
            stage='prepare_machine'
            site=frappe.db.get_value('Asset',mapping.asset,'location')
            if site_filter is not None and site not in site_filter:continue
            entry=entries.get(site)
            if schedule_entries is not None and not entry:continue
            checked=bell._as_utc(mapping.get('fuel_consumption_last_checked'))
            if scheduled and not (entry and '|backup=' in entry[2]) and mapping.get('fuel_consumption_status')=='Not Reporting' and checked and now-checked<timedelta(hours=6):
                counts['skipped_machines']+=1
                continue
            successful=bell._as_utc(mapping.get('fuel_consumption_last_successful_at'))
            start=max(successful-timedelta(hours=26),initial_start) if successful else initial_start
            row,day,key,_=entry if entry else (None,None,job,None)
            kind='Backup' if entry and '|backup=' in key else 'Primary' if entry else 'Manual'
            events=[]
            previous_counts=(counts['created'],counts['updated'])
            result=None
            # All writes for this machine, including original off-slot events,
            # succeed or roll back together, preserving other machines' records.
            frappe.db.savepoint('bell_fuel_machine')
            try:
                stage='fetch_events'
                events=bell._fetch_events(settings,token,mapping.pin,'FuelUsedInThePreceding24Hours','FuelUsedLast24',
                    start.strftime('%Y-%m-%dT%H:%M:%SZ'),now.strftime('%Y-%m-%dT%H:%M:%SZ'))
                stage='save_records'
                expected=bell_fuel_end(row,day) if entry else None
                seen=set()
                for event in events:
                    stamp=history.event_time(event)
                    if expected and stamp==expected:continue
                    if stamp in seen:continue
                    seen.add(stamp)
                    # The history helper only recovers an existing exact shift
                    # endpoint; it never infers a period from midnight or date.
                    raw_result=history.record_attempt(mapping,events=[e for e in events if history.event_time(e)==stamp],
                        attempt_type=kind,job_id=key,pulled_at=now,query_start=start.replace(tzinfo=None))
                    counts[raw_result['outcome']]+=1
                    result=raw_result
                if entry:
                    result=history.record_attempt(mapping,row,day,events,kind,key,pulled_at=now,query_start=start.replace(tzinfo=None))
                    counts[result['outcome']]+=1
                elif not events:
                    # No expected endpoint is known for this manual pull. Keep
                    # the empty response at job level rather than guess a shift.
                    failures.append(f'{mapping.asset}: No Fuel Reading (manual response has no timestamp).')
                    counts['missing_machines']+=1
                    continue
                stage='update_machine_status'
                ok=bool(result and result['status']=='Success')
                bell._set_machine_status(mapping,'fuel_consumption',ok,'' if ok else result['status'],now)
                if ok:counts['machines']+=1
                elif result['status']=='No Fuel Reading':counts['missing_machines']+=1
                else:counts['failed_machines']+=1
            except BellRequestBlocked as error:
                return dict(error.response(), request_sent=request_sent)
            except Exception as error:
                frappe.db.rollback(save_point='bell_fuel_machine')
                counts['created'],counts['updated']=previous_counts
                diagnostic=log_failure(error,settings,'fuel_consumption',stage,[entry] if entry else None,mapping,token,scheduled=scheduled)
                reason=diagnostic['error'];failures.append(f'{mapping.asset}: {reason[:180]}')
                counts['failed_machines']+=1
                # A database save error may be transient (e.g. lock timeout).
                # Record the failed attempt after its row savepoint was undone.
                try:
                    if entry:
                        failed=history.record_attempt(mapping,row,day,events,kind,key,error=reason,pulled_at=now,query_start=start.replace(tzinfo=None))
                        counts[failed['outcome']]+=1
                    elif events:
                        failed=history.record_attempt(mapping,events=events[:1],attempt_type=kind,job_id=key,error=reason,pulled_at=now)
                        counts[failed['outcome']]+=1
                    else:
                        dt,values=bell._failed_attempt_values('fuel_consumption',mapping,reason,now,now.date(),'Manual',now.strftime('%H:%M'),site,start)
                        bell._save_record(dt,values)
                    bell._set_machine_status(mapping,'fuel_consumption',False,reason,now)
                except Exception:
                    # The diagnostic already records this failed machine. Do
                    # not invent another attempted Bell pull or roll back peers.
                    frappe.logger('bell_additional').error('Fuel failure status could not be stored for %s; see Bell Additional Import Failure.',mapping.asset)
        if counts['skipped_machines'] and not (counts['machines'] or counts['failed_machines'] or counts['missing_machines']):
            return dict(ok=True,count=0,skipped_machines=counts['skipped_machines'],
                message='No machines due for retry. Existing reporting errors remain flagged.')
        ok=not (counts['failed_machines'] or counts['missing_machines'] or counts['skipped_machines'])
        message=(f"{counts['machines']} successful machines; {counts['missing_machines']} No Fuel Reading; "
                 f"{counts['failed_machines']} failed; {counts['skipped_machines']} temporarily skipped; {counts['created']} created; {counts['updated']} updated.")
        if failures:message+=' '+ '; '.join(failures[:5])
        partial=bool(counts['machines'] and not ok)
        bell._set_status('fuel_consumption',ok,message,partial=partial)
        return dict(ok=ok,partial=partial,count=counts['created']+counts['updated'],message=message,**counts)
    except BellRequestBlocked as error:
        return dict(error.response(), request_sent=request_sent)
    except Exception as error:
        diagnostic=log_failure(error,settings,'fuel_consumption',stage,schedule_entries,token=token,scheduled=scheduled)
        message=diagnostic['error'] if isinstance(error,bell.BellAdditionalError) else f'Bell additional retrieval failed ({type(error).__name__}).'
        bell._set_status('fuel_consumption',False,message)
        return dict(ok=False,message=message)


def bell_fuel_end(row,day):
    from engineering.controllers.bell_operating_hours import _shift_window
    return _shift_window(row,day)[1]
