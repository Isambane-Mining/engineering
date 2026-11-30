"""Read-only LAB acceptance check for Bell pull-time classification. No imports/jobs."""
import hashlib
import json
import os
from pathlib import Path
import sys

import frappe
from openpyxl import load_workbook
from io import BytesIO

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.local.site=='juan.isambane.co.za'
        frappe.db.sql('START TRANSACTION READ ONLY')
        from engineering.controllers.machine_iot_bell import classify_bell_pull, local_datetime
        from engineering.controllers.machine_iot_api_engine import DATASETS,get_dataset,build_export,_permitted_fields,_report
        from engineering.controllers.machine_iot_reporting import Report
        from engineering.controllers.machine_iot_report import normalize_filters
        from engineering.controllers.bell_operating_hours import _scheduled_fallback_key
        tables=('Bell Operating Hours Reading','Bell Equipment Fuel Consumption','Bell Equipment Fault Codes',
                'Bell Results','Kobelco Results','MPI Results','Bell Operating Hours Schedule')
        def hashes():
            return {dt:hashlib.sha256(frappe.as_json(frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)).encode()).hexdigest() for dt in tables}
        before=hashes()
        smoke=frappe.db.sql("select * from `tabBell Operating Hours Reading` where shift_date='2026-11-26' and shift='Day' and scheduled_pull_time='10:06:00' order by asset",as_dict=True)
        schedules=frappe.get_all('Bell Operating Hours Schedule',filters={'parent':'API Bell Settings'},fields=['*'],limit_page_length=0)
        assert len(smoke)==23
        genuine=next(s for s in schedules if s.site=='Klipfontein' and s.day_of_week=='Weekday' and s.shift=='Day')
        rows=get_dataset('BELL','hours',filters={'shift':'Night','date_from':'2026-11-25','date_to':'2026-11-25'},page_length=100)['rows']
        lookup={r['fleet_number']:r for r in rows}
        stale=0
        print('Fleet | Classified shift date | Shift | Bell measurement SAST | Boundary valid | Day | Night | Total')
        for source in smoke:
            derived=classify_bell_pull(source,schedules)
            assert derived['shift']=='Night' and derived['shift_date']=='2026-11-25'
            assert 'Delayed' in derived['pull_quality']
            valid=local_datetime(source.source_measurement_timestamp)==derived['shift_end']
            stale+=not valid
            result=lookup[source.asset]
            assert result['day_hours']=='Missing' and result['night_hours']=='Missing' and result['total_hours'] is None
            assert 'Delayed' in result['data_quality']
            key=_scheduled_fallback_key(source.asset,source.site,genuine,source.shift_date)
            assert not frappe.db.exists('Bell Operating Hours Reading',{'reading_key':key})
            print(source.asset,derived['shift_date'],derived['shift'],source.source_measurement_timestamp,valid,'Missing','Missing','—',sep=' | ')
        checks=exports=0
        cases=({},dict(shift='Night'),dict(shift='Day'),dict(import_status='Stale'),dict(import_status='Failed'),
               dict(import_status='Success'),dict(date_from='2026-11-25',date_to='2026-11-25',site='Klipfontein',shift='Night',import_status='Success',fleet_number='IS0603'))
        for oem,datasets in DATASETS.items():
            for selected in cases:
                filters=normalize_filters(selected)
                report=Report(oem,datasets,_permitted_fields,filters)
                summary=None
                for dataset in datasets:
                    response=_report(oem,dataset,filters=selected,page_length=None)
                    if summary is None:summary=response['summary']
                    assert summary==response['summary']
                    for row in report.populations.get(dataset,[]):
                        if filters['site']:assert row['site']==filters['site']
                        if filters['shift']:assert row['shift']==filters['shift']
                        if filters['date_from']:assert row['operational_date']>=filters['date_from']
                        if filters['date_to']:assert row['operational_date']<=filters['date_to']
                        if filters['fleet_number']:assert filters['fleet_number'].lower() in row['fleet_number'].lower()
                        if filters['import_status']=='Stale':assert row['stale']
                        elif filters['import_status']:assert row['import_status']==filters['import_status']
                    book=load_workbook(BytesIO(build_export(oem,dataset,filters=selected)),data_only=True)
                    expected=[tuple(f['label'] for f in response['fields'])]+[tuple(None if r.get(f['fieldname'])=='' else r.get(f['fieldname']) for f in response['fields']) for r in response['rows']]
                    assert list(book['Records'].values)==expected,(oem,dataset,selected)
                    cards=dict(book['Summary'].values)
                    for field in ('machines_reporting','total_hours','day_hours','night_hours','failed_imports','stale_measurements'):
                        assert cards[field]==response['summary'][field]
                    if oem=='BELL' and dataset=='hours':assert len(response['fields'])==5
                    checks+=1;exports+=1
        assert hashes()==before,'Historical source/schedule content changed'
        print(f'PASS: all 23 smoke records classify Night; {23-stale} matching endpoints, {stale} stale endpoints; no valid consecutive baselines; {checks} filtered reports and {exports} matching exports; source/schedule hashes unchanged.')
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
