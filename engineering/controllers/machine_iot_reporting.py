"""Permission-aware report population shared by UI and XLSX; no writes."""
from datetime import datetime, timedelta
import json
from zoneinfo import ZoneInfo

import frappe
from engineering.controllers.machine_iot_bell import (
    SAST, calculate_hours, calculate_measurement_hours, classify_bell_measurement, local_datetime, sast_display, select_fuel, _number, _time,
)
from engineering.controllers.machine_iot_report import classify_shift, filter_rows, summarize

TIMESTAMPS = {
    'BELL':dict(payload='payload_timestamp',loads='load_count_timestamp',levels='fuel_remaining_timestamp',regeneration='active_regeneration_hours_timestamp',idle='idle_hours_timestamp',fleet='fleet_snapshot_timestamp',hours='source_measurement_timestamp',fuel='measurement_timestamp',
                location='location_timestamp',faults='occurred_at',source='fleet_snapshot_timestamp',fuel_events='measurement_timestamp'),
    # Snapshot dates organize history; each metric keeps its own OEM timestamp.
    'KOBELCO':dict.fromkeys(('fleet','hours','fuel','location','loads','idle','levels','source'),'snapshot_timestamp'),
    'MPI':dict(fleet='position_timestamp',location='position_timestamp',activity='position_timestamp'),
}
CONTEXT_FIELDS = {'asset','site','shift','shift_date','shift_start','shift_end','scheduled_pull_time',
                  'import_status','import_failed','retrieval_status','retrieved_at','fetched_at','fleet_snapshot_timestamp','telemetry_version'}
PUBLIC_CONTEXT = ['site','shift','operational_date','import_status','data_quality']
CONTEXT_LABELS = dict(site='Site',shift='Shift',operational_date='Operational Date',import_status='Import Status',data_quality='Data Quality')

# The inspection page intentionally excludes MPI driver and device metadata,
# including for users who may read those fields elsewhere.
MPI_FIELDS = {'asset', 'model', 'active', 'latitude', 'longitude', 'speed',
              'direction', 'moving', 'parking_duration', 'zone',
              'position_timestamp', 'current_mileage', 'initial_mileage', 'null_fields'}


def mpi_values(source):
    """Apply the importer's missing-value mask without losing reported zeroes."""
    row = dict(source)
    try:
        nulls = json.loads(row.get('null_fields') or '[]')
        if not isinstance(nulls, list) or any(not isinstance(f, str) for f in nulls):
            raise ValueError('Invalid null mask')
    except (ValueError, TypeError):
        nulls = list(MPI_FIELDS - {'asset', 'model'})
        row['_null_warning'] = 'Invalid missing-value metadata; measurements withheld'
    for field in nulls:
        if field in MPI_FIELDS and field in row:
            row[field] = None
    for original, field in (('moving', 'movement_duration'), ('parking_duration', 'parking_time')):
        seconds = _number(row.get(original))
        row[field] = None
        if seconds is not None and seconds >= 0:
            days, seconds = divmod(int(seconds), 86400)
            hours, seconds = divmod(seconds, 3600)
            minutes, seconds = divmod(seconds, 60)
            row[field] = (f'{days}d ' if days else '') + f'{hours:02}:{minutes:02}:{seconds:02}'
    return row


def source_timezone(oem, dt, field, system_tz):
    if dt == 'Bell Results' and field in ('shift_start', 'shift_end'):
        return SAST
    if dt=='Bell Operating Hours Reading':
        if field=='fleet_snapshot_timestamp':return ZoneInfo('UTC')
        return system_tz if field in ('retrieved_at','last_import_attempt') else SAST
    if dt=='Bell Equipment Fuel Consumption':
        return SAST if field=='measurement_timestamp' else ZoneInfo('UTC')
    if oem=='MPI' or (dt=='Bell Results' and field=='fetched_at'):return system_tz
    return ZoneInfo('UTC')


class Report:
    def __init__(self, oem, datasets, permitted_fields, filters, now=None):
        self.oem,self.datasets,self.permitted_fields,self.filters=oem,datasets,permitted_fields,filters
        if oem=='MPI':self.filters=dict(filters,shift='',import_status='')
        self.now=local_datetime(now or datetime.now(SAST))
        self.system_tz=ZoneInfo(frappe.utils.get_system_timezone())
        self.schedules=frappe.get_all('Bell Operating Hours Schedule',
            filters=dict(parent='API Bell Settings',parenttype='API Bell Settings',parentfield='operating_hours_schedule'),
            fields=['site','enabled','day_of_week','shift','shift_start','shift_end','pull_time'],limit_page_length=0)
        self.sources={};self.allowed={};self.meta={};self.populations={}
        for config in datasets.values():
            dt=config['doctype']
            if dt in self.sources or not frappe.has_permission(dt,'read'):continue
            allowed=permitted_fields(dt);self.allowed[dt]=allowed;self.meta[dt]=frappe.get_meta(dt)
            fields=set(CONTEXT_FIELDS)
            if dt=='Bell Operating Hours Reading':fields.update(('operating_hours','measurement_identity','duplicate_of','measurement_conflict','superseded_by'))
            if dt=='Bell Equipment Fuel Consumption':fields.update(('record_type','period_unverified','superseded_by','shift_start','shift_end','expected_identity'))
            for key,other in datasets.items():
                if other['doctype']==dt:
                    fields.update('asset' if f=='fleet_number' else f for f in other['fields'])
                    fields.add(TIMESTAMPS.get(oem,{}).get(key,''))
            if oem=='KOBELCO':
                fields.update(('mapping','serial_number','snapshot_timestamp','snapshot_time_basis','source_time_warning'))
                fields.update(field+'_available' for field in list(fields))
            fields=(fields & allowed)-set().union(*(set(c['raw']) for c in datasets.values() if c['doctype']==dt))
            filters={'duplicate_of':['is','not set'],'measurement_conflict':0,'superseded_by':['is','not set']} if dt=='Bell Operating Hours Reading' else {}
            if dt=='Bell Equipment Fuel Consumption':filters={'superseded_by':['is','not set']}
            if oem=='MPI':
                fields=(MPI_FIELDS & allowed) | {'modified'}
            self.sources[dt]=frappe.get_list(dt,fields=['name',*sorted(fields)],filters=filters,order_by='modified desc, name desc',limit_page_length=0)
        self.asset_sites={}
        if frappe.has_permission('Asset','read') and 'location' in permitted_fields('Asset'):
            self.asset_sites={r['name']:r.get('location') for r in frappe.get_list('Asset',fields=['name','location'],limit_page_length=0)}
        self.models={r.get('asset'):r.get('model') for r in reversed(self.sources.get('Bell Results',[])) if r.get('asset') and r.get('model')}
        for dataset,config in datasets.items():
            if config['doctype'] in self.sources:
                self.populations[dataset]=self._population(dataset,config)

    def _timezone(self, dt, field):
        return source_timezone(self.oem, dt, field, self.system_tz)

    def _normalize(self, source, dataset, config):
        row=dict(source);dt=config['doctype']
        if self.oem=='MPI':
            row=mpi_values(row)
            row['modified']=local_datetime(row.get('modified'), self.system_tz)
        if self.oem=='KOBELCO' and (_number(row.get('telemetry_version')) or 0)>=2:
            for field in list(row):
                if field.endswith('_available') and row[field] in (0,'0',False):
                    numeric=field[:-10]
                    if numeric in row:row[numeric]=None
        for field in list(row):
            if self.oem=='MPI' and field=='modified':continue
            df=self.meta[dt].get_field(field)
            if df and df.fieldtype=='Datetime':row[field]=local_datetime(row[field],self._timezone(dt,field))
        row['fleet_number']=row.get('asset') or 'Unmapped'
        row['_doctype']=dt;row['_dataset']=dataset
        row['site']=row.get('site') or self.asset_sites.get(row.get('asset'))
        row['site_basis']='Recorded' if source.get('site') else 'Current Asset location' if row.get('site') else 'Unknown'
        field=TIMESTAMPS.get(self.oem,{}).get(dataset)
        stamp=local_datetime(row.get(field))
        metric_times = {
            "payload": ("payload_timestamp", "load_count_timestamp"),
            "levels": ("fuel_remaining_timestamp", "def_remaining_timestamp"),
        }
        if self.oem == "BELL" and dataset in metric_times:
            stamps = [local_datetime(row.get(key)) for key in metric_times[dataset]]
            stamp = max((value for value in stamps if value), default=None)
        if not stamp and self.oem=='KOBELCO' and dataset=='fuel':
            stamp=next((local_datetime(row.get(key)) for key in ('fuel_consumption_timestamp','fuel_remaining_timestamp','def_remaining_timestamp') if local_datetime(row.get(key))),None)
        if not stamp and dataset in ('fleet','source'):
            stamp=local_datetime(row.get('fetched_at') or row.get('fleet_snapshot_timestamp'))
        row['_measurement']=stamp
        if self.oem in ('KOBELCO','MPI'):
            row['mapping_status']=row.get('mapping_status') or ('Mapped' if row.get('asset') else 'Unmapped')
        scheduled=bool(row.get('scheduled_pull_time') and row.get('shift_date') and row.get('shift') in ('Day','Night'))
        if (dataset=='hours' or (dt=='Bell Results' and scheduled)) and row.get('shift_date'):
            row['operational_date']=str(row['shift_date'])[:10]
        elif dataset in ('fuel','fuel_events') and scheduled:
            row['operational_date']=str(row['shift_date'])[:10]
        else:row['operational_date']=stamp.date().isoformat() if stamp else None
        if self.oem!='MPI' and (row.get('shift') not in ('Day','Night') or (dataset in ('fuel','fuel_events') and not scheduled)):
            shift,day=classify_shift(stamp,row.get('site'),self.schedules,completed=dataset=='hours' and self.oem!='KOBELCO')
            row['shift']=shift
            if dataset=='hours' and self.oem!='KOBELCO' and not source.get('shift_date'):row['operational_date']=day
        if dt=='Bell Equipment Fuel Consumption' and row.get('period_unverified'):
            row['shift']=None
            row['operational_date']=stamp.date().isoformat() if stamp else None
        bell_hours=self.oem=='BELL' and dataset=='hours'
        if bell_hours:
            row.update(classify_bell_measurement(row,self.schedules))
            row['operational_date']=row['shift_date']
        row['import_status']='Failed' if row.get('import_failed') else row.get('import_status') or 'Unknown'
        row['stale']=bool(stamp and self.now-stamp>timedelta(hours=24) and dataset!='faults')
        old_measurement=row['stale']
        if bell_hours and stamp and row.get('shift_end') and stamp<row['shift_end']:
            row['stale']=True
        issues=[]
        if self.oem=='KOBELCO' and row.get('source_time_warning'):issues.append(row['source_time_warning'])
        if self.oem=='KOBELCO':
            metric_fields={
                'hours':('operating_hours','pto_hours'), 'loads':('load_count',),
                'idle':('idle_hours',), 'levels':('fuel_remaining','def_remaining'),
                'fuel':('fuel_consumption','fuel_used_last24'),
                'location':('latitude','longitude','engine_status'),
            }.get(dataset,())
            for metric in metric_fields:
                if row.get(metric) in (None,''):continue
                time_field='location_timestamp' if metric in ('latitude','longitude') else metric+'_timestamp'
                measured=row.get(time_field)
                label=metric.replace('_',' ')
                if not measured:issues.append(f'Missing {label} timestamp')
                elif measured>self.now:issues.append(f'Future {label} timestamp')
                elif self.now-measured>timedelta(hours=24):
                    row['stale']=True
                    issues.append(f'Stale {label} measurement (>24 hours)')
        if bell_hours and row.get('pull_quality'):issues.append(row['pull_quality'])
        if row['import_status']=='Failed':issues.append('Failed import')
        if row['import_status']=='No Fuel Reading':issues.append('No Fuel Reading')
        if dt=='Bell Equipment Fuel Consumption' and row.get('period_unverified'):issues.append('Bell fuel period unconfirmed; original measurement timestamp retained')
        if old_measurement:issues.append('Stale measurement (>24 hours)')
        elif row['stale']:issues.append('Stale Bell measurement at expected shift boundary')
        if not stamp:issues.append('Missing source timestamp')
        if not row.get('site'):issues.append('Unknown site')
        if not row.get('shift') and self.oem!='MPI':issues.append('Unknown shift')
        if row['site_basis']=='Current Asset location':issues.append('Site uses current Asset location; historical site unverified')
        if row['import_status']=='Unknown' and self.oem!='MPI':issues.append('Import status not tracked by this source')
        if stamp and stamp>self.now:issues.append('Future source timestamp')
        if self.oem=='MPI':
            row['position_status']=('Missing position time' if not stamp else
                'Future position time' if stamp>self.now else
                'Stale position' if row['stale'] else 'Current position')
            if row.get('_null_warning'):issues.append(row['_null_warning'])
        row['_reporting']=bool(row.get('asset') and stamp and stamp<=self.now and row['import_status']!='Failed' and self.now-stamp<=timedelta(hours=24))
        row['data_quality']='; '.join(issues) or 'OK'
        return row

    def _hours(self, rows, config):
        if self.oem=='BELL':
            return self._bell_hours(rows)
        # Derive completed shift windows for cumulative-only OEM snapshots.
        if self.oem!='BELL':
            derived=[]
            for row in rows:
                if not row.get('shift') or not row.get('operational_date'):continue
                day=datetime.fromisoformat(row['operational_date']).date()
                category='Weekday' if day.weekday()<5 else 'Saturday' if day.weekday()==5 else 'Sunday'
                matches=[s for s in self.schedules if s.get('enabled') and s.get('site')==row.get('site') and s.get('shift')==row['shift'] and s.get('day_of_week')==category]
                if len(matches)!=1:continue
                schedule=matches[0];start=datetime.combine(day,_time(schedule['shift_start']));end=datetime.combine(day,_time(schedule['shift_end']))
                if end<=start:end+=timedelta(days=1)
                derived.append(dict(row,shift_date=day,shift_start=start,shift_end=end,scheduled_pull_time=schedule['pull_time'],
                                    source_measurement_timestamp=row['_measurement'],retrieved_at=row.get('fetched_at'),
                                    import_status='Success' if row['import_status']=='Unknown' and row['_measurement'] else row['import_status']))
            calculations=calculate_hours(derived,self.schedules,now=self.now,latest_only=False,verify_pull=False)
        else:calculations=calculate_hours(rows,self.schedules,self.models,now=self.now,latest_only=False)
        outputs=[]
        original={r['name']:r for r in rows}
        represented=set()

        for calculated in calculations:
            shift_rows=calculated.get('_shift_rows', {})
            if not shift_rows:
                continue

            selected_shift=self.filters.get('shift')
            if selected_shift and selected_shift not in shift_rows:
                continue

            if selected_shift:
                representative_source=shift_rows[selected_shift]
            else:
                representative_name=calculated.get('name')
                representative_source=next(
                    (source for source in shift_rows.values()
                     if source['name']==representative_name),
                    next(iter(shift_rows.values()))
                )

            representative=original.get(representative_source['name'])
            if not representative:
                continue

            represented.update(
                source['name'] for source in shift_rows.values()
            )

            day_hours=calculated.get('day_hours')
            night_hours=calculated.get('night_hours')
            total_hours=calculated.get('total_hours')

            # A selected shift scopes the displayed working-hour total.
            if selected_shift == 'Day':
                night_hours=None
                total_hours=day_hours
            elif selected_shift == 'Night':
                day_hours=None
                total_hours=night_hours

            row=dict(representative)
            row.update(
                day_hours=day_hours,
                night_hours=night_hours,
                total_hours=total_hours,
                difference=None,
                model=row.get('model') or self.models.get(row.get('asset')),
                shift_date=calculated['shift_date'],
                operational_date=calculated['shift_date'],
                shift=selected_shift or '',
            )

            quality=[calculated.get('data_quality')]
            for source in shift_rows.values():
                quality.append(source.get('data_quality'))
                source_row=original.get(source['name'], {})
                quality.append(source_row.get('data_quality'))

            row['data_quality']='; '.join(dict.fromkeys(
                value for value in quality if value and value!='OK'
            )) or 'OK'

            outputs.append(row)

        # Preserve unclassified and failed source readings for inspection.
        for row in rows:
            if row['name'] not in represented:
                outputs.append(dict(
                    row,
                    day_hours=None,
                    night_hours=None,
                    total_hours=None,
                    difference=None,
                ))

        return outputs

    def _bell_hours(self, rows):
        # Bell measurements identify endpoints; retrieval time is diagnostic only.
        calculations=calculate_measurement_hours(rows,self.schedules,self.models,now=self.now)
        outputs=[]
        for calculated in calculations:
            selected=[]
            failures={}
            for shift,source in calculated['_shift_rows'].items():
                candidates=[r for r in rows if r.get('asset')==calculated['fleet_number']
                            and r.get('site')==calculated['_site']
                            and str(r.get('shift_date'))==calculated['shift_date'] and r.get('shift')==shift]
                candidates=filter_rows(candidates,self.filters)
                if not candidates:
                    continue
                failures[shift]=sum(r['import_status']=='Failed' for r in candidates)
                valid_source=next((r for r in candidates if r['name']==source['name']),None)
                # An unsuccessful later probe cannot erase an already valid pair
                # of Bell meters. Explicit Failed filters still show that attempt.
                if source['working_hours'] is not None and valid_source:
                    row=valid_source
                else:
                    row=max(candidates,key=lambda r:(local_datetime(r.get('retrieved_at')) or datetime.min,r['name']))
                computed=dict(source)
                if row['name']!=source['name'] or row['import_status']!='Success':
                    computed['working_hours']=None
                    computed['data_quality']=row['data_quality']
                selected.append((shift,row,computed))
            if not selected:
                continue
            representative=max((r for _,r,_ in selected),key=lambda r:(local_datetime(r.get('retrieved_at')) or datetime.min,r['name']))
            row=dict(representative,day_hours=None,night_hours=None,total_hours=None,difference=None,
                     day_state='Missing',night_state='Missing')
            quality=[]
            for shift,source,computed in selected:
                row[shift.lower()+'_hours']=computed['working_hours']
                row[shift.lower()+'_state']='Failed' if source['import_status']=='Failed' else 'Valid' if computed['working_hours'] is not None else 'Missing'
                quality.extend((source['data_quality'],shift+': '+computed['data_quality'] if computed['data_quality']!='OK' else ''))
            required=('Day','Night')
            for shift in required:
                if shift not in {s for s,_,_ in selected}:
                    quality.append(shift+': missing valid reading')
            if all(row[s.lower()+'_hours'] is not None for s in required):
                row['total_hours']=round(sum(row[s.lower()+'_hours'] for s in required),3)
            row.update(shift=self.filters['shift'] or '',
                       stale=any(r['stale'] for _,r,_ in selected),
                       import_status='Success' if any(r['import_status']=='Success' for _,r,_ in selected) else representative['import_status'],
                       _failed_imports=sum(failures.values()),
                       _reporting=any(r.get('_reporting') for _,r,_ in selected),
                       model=representative.get('model') or self.models.get(row.get('asset')))
            row['data_quality']='; '.join(dict.fromkeys(q for q in quality if q and q!='OK')) or 'OK'
            outputs.append(row)
        # Unknown pulls have no invented shift/date. Resolved slots appear once.
        for source in rows:
            if not source.get('asset') or not source.get('shift'):
                quality=source['data_quality']
                if not source.get('asset'):
                    quality='; '.join(q for q in (quality if quality!='OK' else '', 'Unmapped machine: no cumulative calculation') if q)
                states=dict(day_state='Missing',night_state='Missing')
                if source['import_status']=='Failed' and source.get('shift'):
                    states[source['shift'].lower()+'_state']='Failed'
                outputs.append(dict(source,day_hours=None,night_hours=None,total_hours=None,difference=None,data_quality=quality,**states))
        return outputs

    def _population(self, dataset, config):
        sources=self.sources[config['doctype']]
        if self.oem=='BELL' and dataset=='hours':
            sources=[r for r in sources if not r.get('duplicate_of') and not r.get('measurement_conflict') and not r.get('superseded_by')]
        if config['doctype']=='Bell Equipment Fuel Consumption':sources=[r for r in sources if not r.get('superseded_by')]
        rows=[self._normalize(r,dataset,config) for r in sources]
        if self.oem == 'BELL' and dataset in ('payload', 'loads', 'idle', 'levels'):
            from engineering.controllers.machine_iot_bell_metrics import project_bell_metrics
            rows = project_bell_metrics(rows, dataset, self.schedules, self.now)
            rows = [row for row in rows if row.get("_metric") in config["fields"]]
        if dataset=='hours' and self.oem!='KOBELCO':rows=self._hours(rows,config)
        # Keep full history for cumulative baselines, then constrain visible population.
        rows=filter_rows(rows,self.filters,include_status=False)
        if self.oem=='BELL' and dataset=='fuel':
            by_date = {}
            for row in rows:
                by_date.setdefault(
                    (row.get('operational_date') or '', row.get('shift') or ''),
                    []
                ).append(row)
            visible = []
            for date_rows in by_date.values():
                selected = select_fuel(date_rows, self.now)
                represented = {row['asset'] for row in selected}
                source_quality = {row['name']: row.get('data_quality') for row in date_rows}
                for row in selected:
                    messages = [source_quality.get(row['name']), row.get('data_quality')]
                    row['data_quality'] = '; '.join(dict.fromkeys(
                        message for message in messages if message and message != 'OK'
                    )) or 'OK'
                    row['diesel_used_24h'] = row['fuel_consumed']
                    row['diesel_units'] = row.get('fuel_units')
                missing = {}
                def rank(item):
                    return (
                        local_datetime(item.get('shift_end')) or
                        local_datetime(item.get('measurement_timestamp')) or datetime.min,
                        local_datetime(item.get('retrieved_at')) or datetime.min,
                        item['name'],
                    )
                for row in date_rows:
                    if row.get('asset') in represented:
                        continue
                    if row.get('import_status') not in ('Failed', 'No Fuel Reading', 'Missing'):
                        continue
                    key = row.get('asset') or row['name']
                    if key not in missing or rank(row) > rank(missing[key]):
                        missing[key] = row
                visible.extend(selected)
                visible.extend(dict(row, fuel_consumed=None) for row in missing.values())
            rows = visible
        elif self.oem=='KOBELCO' and dataset=='fuel':
            candidates=[]
            for row in rows:
                row['diesel_used_24h']=None
                row['diesel_units']=row.get('fuel_used_last24_units')
                row['measurement_timestamp']=row.get('fuel_used_last24_timestamp')
                if row.get('import_status')=='Failed':continue
                candidates.append(dict(row,fuel_consumed=row.get('fuel_used_last24'),fuel_units=row.get('fuel_used_last24_units'),
                                       measurement_timestamp=row.get('fuel_used_last24_timestamp'),retrieved_at=row.get('fetched_at'),import_status='Success'))
            originals={r['name']:r for r in rows}
            for selected in select_fuel(candidates,self.now):
                row=originals[selected['name']]
                row['diesel_used_24h']=selected.get('fuel_consumed')
                messages=[row.get('data_quality'),selected.get('data_quality')]
                row['data_quality']='; '.join(dict.fromkeys(message for message in messages if message and message!='OK')) or 'OK'
        rows=filter_rows(rows,self.filters)
        if self.oem=='MPI':
            rows.sort(key=lambda r:(r.get('operational_date') or '',r.get('position_timestamp') or datetime.min),reverse=True)
        if self.oem=='KOBELCO':
            rows.sort(key=lambda row:(row.get('snapshot_timestamp') or datetime.min,
                                      row.get('fetched_at') or datetime.min,row['name']),reverse=True)
            if dataset=='fleet':
                latest={}
                for row in rows:
                    key=('asset',row['asset']) if row.get('asset') else ('unmapped',row.get('mapping') or row.get('serial_number') or row['name'])
                    latest.setdefault(key,row)
                rows=list(latest.values())
        return rows

    def response(self, dataset, start=0, page_length=25):
        rows=self.populations.get(dataset,[])
        config=self.datasets.get(dataset)
        columns=[]
        if config:
            if self.oem=='BELL' and dataset=='hours':
                columns=[
                    'shift_date',
                    'fleet_number',
                    'day_hours',
                    'night_hours',
                    'total_hours',
                ]
            else:
                permitted=self.allowed.get(config['doctype'],set())
                derived={'day_hours','night_hours','total_hours','difference','data_quality','fleet_number','model'} if dataset=='hours' and self.oem!='KOBELCO' else set()
                metric_fields=['day_hours','night_hours','total_hours','difference'] if dataset=='hours' and self.oem!='KOBELCO' else []
                for field in [*config['fields'],*metric_fields,*PUBLIC_CONTEXT]:
                    if field not in columns and (field in PUBLIC_CONTEXT or field in derived or ('asset' if field=='fleet_number' else field) in permitted):columns.append(field)
                if self.oem=='KOBELCO' and dataset=='fleet':columns=[field for field in ('fleet_number','model','mapping_status','site') if field in columns]
                if self.oem=='MPI':
                    columns=(['fleet_number','model','mapping_status','site'] if dataset=='fleet' else
                             [*config['fields'],'site','operational_date','position_status','data_quality'])
        # Hours are per shift/date so global shift and status filters never mix their values.
        public=[]
        for row in rows:
            record={'name':row['name']}
            for field in columns:
                value=row.get(field)
                if isinstance(value,datetime):value=sast_display(value)
                record[field]=value

            # Keep Model available in row data without displaying it
            # as an Operating Hours table column.
            if self.oem == 'BELL' and dataset == 'hours':
                record['model'] = row.get('model')
                # Hidden diagnostics remain available to the existing details panel.
                record['data_quality'] = row.get('data_quality')
                for shift in ('day','night'):
                    if record[shift+'_hours'] is None:
                        record[shift+'_hours']=row.get(shift+'_state','Missing')

            public.append(record)
        metrics=summarize([r for population in self.populations.values() for r in population])

        page_start=start
        previous_start=max(0,start-page_length) if page_length else 0
        has_previous=bool(start)
        next_start=None

        if self.oem == 'BELL' and dataset == 'hours':
            # Keep all machines for a date together on the same page.
            public.sort(key=lambda r: (
                str(r.get('shift_date') or '9999-99-99'),
                str(r.get('fleet_number') or '').casefold()
            ))

            if page_length is None:
                page_rows=public
                page_start=0
                previous_start=0
                has_previous=False
            else:
                boundaries=[0]
                cursor=0

                while cursor < len(public):
                    page_end=cursor

                    while page_end < len(public):
                        group_date=public[page_end].get('shift_date') or ''
                        group_end=page_end+1

                        while (
                            group_end < len(public)
                            and (public[group_end].get('shift_date') or '') == group_date
                        ):
                            group_end += 1

                        # Never split a date group between pages.
                        if page_end > cursor and group_end-cursor > page_length:
                            break

                        page_end=group_end

                        if page_end-cursor >= page_length:
                            break

                    if page_end <= cursor:
                        page_end=min(cursor+page_length,len(public))

                    boundaries.append(page_end)
                    cursor=page_end

                page_index=0
                for index,boundary in enumerate(boundaries[:-1]):
                    if boundary <= start:
                        page_index=index

                page_start=boundaries[page_index]
                page_end=boundaries[page_index+1] if page_index+1 < len(boundaries) else 0
                page_rows=public[page_start:page_end]

                previous_start=boundaries[page_index-1] if page_index else 0
                has_previous=page_index > 0
                next_start=page_end if page_end < len(public) else None

        else:
            page_rows=public[start:start+page_length] if page_length is not None else public
            next_start=(
                start+len(page_rows)
                if page_length is not None and start+len(page_rows)<len(public)
                else None
            )

        return dict(
            oem=self.oem,
            dataset=dataset,
            doctype=config['doctype'] if config else '',
            label=config['label'] if config else 'Unavailable integration',
            columns=columns,
            rows=page_rows,
            start=page_start,
            page_length=page_length,
            has_more=next_start is not None,
            has_previous=has_previous,
            next_start=next_start,
            previous_start=previous_start,
            total=len(public),
            raw_available=bool(config and config['raw']),
            filters=self.filters,
            **metrics,
            summary_scope='Selected OEM across all readable datasets',
            **({'note':'MPI dates use position time. Shift and import-status classifications are not supplied by MPI; those filters do not apply.'} if self.oem=='MPI' else {}),
        )
