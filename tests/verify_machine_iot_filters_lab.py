"""Read-only LAB report/export acceptance audit. Never invokes OEM imports."""
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import sys

from openpyxl import load_workbook
import frappe

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
TABLES=('Bell Operating Hours Reading','Bell Equipment Fuel Consumption','Bell Equipment Fault Codes',
        'Bell Results','Kobelco Results','MPI Results','Bell Operating Hours Schedule')


def snapshot():
    result={}
    for dt in TABLES:
        rows=frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)
        result[dt]=hashlib.sha256(frappe.as_json(rows).encode()).hexdigest()
    return result


def main():
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.local.site=='juan.isambane.co.za'
        frappe.db.sql('START TRANSACTION READ ONLY')
        before=snapshot()
        from engineering.controllers.machine_iot_api_engine import DATASETS,get_dataset,build_export,get_record,_permitted_fields
        from engineering.controllers.machine_iot_reporting import Report
        from engineering.controllers.machine_iot_report import normalize_filters
        from engineering.controllers.bell_operating_hours import _scheduled_fallback_key,_scheduled_run
        smoke=frappe.db.sql("select * from `tabBell Operating Hours Reading` where shift_date='2026-11-26' and shift='Day' and scheduled_pull_time='10:06:00'",as_dict=True)
        assert len(smoke)==23
        scheduled=frappe.db.sql("select * from `tabBell Operating Hours Schedule` where name='efprs8l2rj'",as_dict=True)[0]
        old_keys={r[0] for r in frappe.db.sql('select reading_key from `tabBell Operating Hours Reading`')}
        old_names={r[0] for r in frappe.db.sql('select name from `tabBell Operating Hours Reading`')}
        keys=set();names=set()
        for row in smoke:
            key=_scheduled_fallback_key(row.asset,row.site,scheduled,row.shift_date)
            stamp=_scheduled_run(scheduled,row.shift_date)
            prefix=f'{row.asset} - {stamp:%d-%m-%Y} - {row.shift} ({stamp:%H:%M})'
            name=prefix[:75]+'-'+key
            assert key not in old_keys and name not in old_names
            keys.add(key);names.add(name)
        assert len(keys)==len(names)==23
        cases=[{},dict(date_from='2026-11-25',date_to='2026-11-26'),dict(site='Klipfontein'),dict(shift='Night'),
               dict(import_status='Failed'),dict(import_status='Stale'),dict(import_status='Success'),dict(fleet_number='IS0603'),
               dict(date_from='2026-11-25',date_to='2026-11-26',site='Klipfontein',shift='Day',import_status='Success',fleet_number='IS0603')]
        reports=exports=0
        for oem,datasets in DATASETS.items():
            baseline=None
            for ds in datasets:
                result=get_dataset(oem,ds,page_length=100)
                if baseline is None:baseline=result['summary']
                assert result['summary']==baseline,(oem,ds,'summary scope drift')
                if result['rows']:get_record(oem,ds,result['rows'][0]['name'],filters={})
                for selected in cases:
                    result=get_dataset(oem,ds,filters=selected,page_length=100)
                    reports+=1
                    population=Report(oem,datasets,_permitted_fields,normalize_filters(selected)).populations.get(ds,[])
                    for row in population:
                        if selected.get('site'):assert row['site']==selected['site']
                        if selected.get('shift'):assert row['shift']==selected['shift']
                        if selected.get('fleet_number'):assert selected['fleet_number'].lower() in row['fleet_number'].lower()
                        if selected.get('date_from'):assert row['operational_date'] and row['operational_date']>=selected['date_from']
                        if selected.get('date_to'):assert row['operational_date'] and row['operational_date']<=selected['date_to']
                        if selected.get('import_status') in ('Success','Failed'):assert row['import_status']==selected['import_status']
                        if selected.get('import_status')=='Stale':assert 'stale' in row['data_quality'].lower()
                selected=cases[-1]
                result=get_dataset(oem,ds,filters=selected,page_length=100)
                book=load_workbook(BytesIO(build_export(oem,ds,filters=selected)),data_only=True)
                actual=list(book['Records'].values)
                assert len(actual)-1==result['total']
                for source,exported in zip(result['rows'],actual[1:]):
                    assert list(exported)==[None if source.get(f['fieldname'])=='' else source.get(f['fieldname']) for f in result['fields']]
                summary=dict(book['Summary'].values)
                for key,value in result['summary'].items():
                    if not isinstance(value,dict):assert summary[key]==value
                exports+=1
            print(oem,'datasets',len(datasets),'OEM summary',baseline)
        for oem in ('CTRACK','CAT','VOLVO'):
            assert get_dataset(oem,'fleet',filters=cases[-1])['rows']==[]
        fuel=get_dataset('BELL','fuel',filters=dict(fleet_number='EX546'))
        assert '18:10:12 SAST' in fuel['rows'][0]['retrieved_at']
        assert 'provenance' not in fuel['rows'][0]['data_quality']
        from frappe.desk.desk_page import get
        page=get('machine-iot-api')
        assert all(control in page['script'] for control in ('date_from','date_to','fleet_number','import_status','make_control','with_doctype'))
        assert 'style=' not in page['script']
        stylesheet = ROOT / 'engineering/public/css/engineering.css'
        assert '.mio-filter-bar' in stylesheet.read_text()
        assert snapshot()==before,'Read-only audit changed stored source or schedule rows'
        print('PASS:',reports,'filtered reports;',exports,'XLSX comparisons; all23 preserved smoke rows and all source/schedule hashes unchanged; deterministic identities unused.')
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
