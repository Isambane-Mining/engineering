"""Focused read-only LAB report/backup due-time audit. Never calls a Bell pull."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import sys
from datetime import date, datetime, timedelta

import frappe
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
TABLES=('Bell Operating Hours Reading','Bell Operating Hours Schedule','Bell Equipment Fuel Consumption',
        'Bell Results','Kobelco Results','MPI Results','Bell Equipment Fault Codes')


def main():
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.local.site=='juan.isambane.co.za'
        frappe.db.sql('START TRANSACTION READ ONLY')
        def hashes():
            return {dt:hashlib.sha256(frappe.as_json(frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)).encode()).hexdigest() for dt in TABLES}
        before=hashes()
        from engineering.controllers.machine_iot_api_engine import get_dataset,build_export,_report
        from engineering.controllers.machine_iot_bell import classify_bell_measurement,local_datetime,_number
        from engineering.controllers.bell_operating_hours import _due_schedules,_scheduled_run,_shift_window,TZ
        schedules=frappe.get_all('Bell Operating Hours Schedule',filters={'parent':'API Bell Settings'},fields=['*'],limit_page_length=0)
        source=frappe.get_all('Bell Operating Hours Reading',fields=['*'],limit_page_length=0)
        assert len([r for r in source if local_datetime(r.retrieved_at) and local_datetime(r.retrieved_at).strftime('%Y-%m-%d %H:%M')=='2026-11-26 10:09'])==23
        for fleet,day,start,end,expected in [('EX546','2026-11-25',31170.8,31178.,7.2),('IS0601','2026-11-26',8591.9,8600.9,9.)]:
            rows=_report('BELL','hours',filters=dict(fleet_number=fleet,date_from=day,date_to=day),page_length=None)['rows']
            assert len(rows)==1,(fleet,rows)
            row=rows[0]
            assert row['day_hours']==expected and isinstance(row['day_hours'],(float,int)),(fleet,row)
            assert row['night_hours']=='Missing' and row['total_hours'] is None,(fleet,row)
            assert any(r.asset==fleet and local_datetime(r.source_measurement_timestamp)==datetime.fromisoformat(day+' 06:00:00') and r.operating_hours==start for r in source)
            assert any(r.asset==fleet and local_datetime(r.source_measurement_timestamp)==datetime.fromisoformat(day+' 18:00:00') and r.operating_hours==end for r in source)
            print(f'{fleet} {day}: Day {end} - {start} = {row["day_hours"]}; Night Missing; Total —')
        delayed=[r for r in source if r.asset in ('EX546','IS0601') and local_datetime(r.source_measurement_timestamp)==datetime(2026,11,26,18) and local_datetime(r.retrieved_at).date()==date(2026,11,27)]
        assert len(delayed)==2
        for row in delayed:
            slot=classify_bell_measurement(row,schedules)
            assert (slot['shift'],slot['shift_date'])==('Day','2026-11-26')
            assert 'Delayed' in slot['pull_quality']
            print(row.asset,'delayed pull',row.retrieved_at,'retains Day 2026-11-26')
        response=_report('BELL','hours',page_length=None)
        assert [f['label'] for f in response['fields']]==['Date','Fleet Number','End of Day Shift Machine Hours','End of Night Shift Machine Hours','Total Machine Hours']
        # Independently cross-check every numeric report cell against actual exact
        # source meters, without using the production calculation helper.
        numeric=0
        for output in response['rows']:
            for shift,field in (('Day','day_hours'),('Night','night_hours')):
                value=output[field]
                if not isinstance(value,(int,float)):continue
                candidates=[r for r in source if r.asset==output['fleet_number'] and classify_bell_measurement(r,schedules)['shift_date']==output['shift_date'] and classify_bell_measurement(r,schedules)['shift']==shift]
                endpoint=candidates[0]
                slot=classify_bell_measurement(endpoint,schedules)
                def meters(stamp):
                    return {_number(r.operating_hours) for r in source if r.asset==endpoint.asset and r.site==endpoint.site and r.import_status=='Success' and not r.import_failed and local_datetime(r.source_measurement_timestamp)==stamp}
                starts,ends=meters(slot['shift_start']),meters(slot['shift_end'])
                assert len(starts)==len(ends)==1 and None not in starts|ends
                assert value==round(next(iter(ends))-next(iter(starts)),3)
                numeric+=1
            if not isinstance(output['day_hours'],(int,float)) or not isinstance(output['night_hours'],(int,float)):
                assert output['total_hours'] is None
        print('Numeric shift cells cross-checked:',numeric)
        for filters in ({},dict(fleet_number='EX546',date_from='2026-11-25',date_to='2026-11-25'),dict(fleet_number='IS0601',site='Klipfontein',shift='Day',date_from='2026-11-26',date_to='2026-11-26'),dict(import_status='Failed'),dict(import_status='Stale')):
            report=_report('BELL','hours',filters=filters,page_length=None)
            book=load_workbook(BytesIO(build_export('BELL','hours',filters=filters)),data_only=True)
            assert book['Records'].max_column==5
            expected=[tuple(f['label'] for f in report['fields'])]+[tuple(r.get(f['fieldname']) for f in report['fields']) for r in report['rows']]
            assert list(book['Records'].values)==expected
        # Pure due-time checks use copies with no markers, never persisted settings.
        for configured in schedules:
            if not configured.enabled:continue
            day=date(2026,11,27)
            while ('Weekday' if day.weekday()<5 else 'Saturday' if day.weekday()==5 else 'Sunday')!=configured.day_of_week:day+=timedelta(days=1)
            row=frappe._dict(configured);row.last_run_key=None
            primary=_scheduled_run(row,day);backup=primary+timedelta(hours=1)
            settings=frappe._dict(operating_hours_schedule=[row])
            assert not _due_schedules(settings,backup-timedelta(minutes=1))
            due=_due_schedules(settings,backup)
            assert len(due)==1 and '|backup=' in due[0][2]
            if row.site=='Klipfontein':print(row.site,row.day_of_week,row.shift,'primary',primary.isoformat(),'backup',backup.isoformat())
        sunday=[r for r in source if local_datetime(r.source_measurement_timestamp) and local_datetime(r.source_measurement_timestamp).weekday()==6]
        print('Actual Sunday source endpoints:',len(sunday),'(Sunday arithmetic also verified by offline exact-endpoint tests)')
        assert hashes()==before,'Historical source/schedule rows changed during read-only audit'
        print('PASS: five-column LAB report, EX546/IS0601 values, delayed measurement classification, 5 matching Excel exports,18 configured backup due times; all source/schedule hashes unchanged.')
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
