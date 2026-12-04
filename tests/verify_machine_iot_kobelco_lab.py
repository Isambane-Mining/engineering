"""Read-only stored-record/page/export audit on the designated LAB site."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
import frappe
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        assert frappe.local.site=='juan.isambane.co.za'
        frappe.db.sql('START TRANSACTION READ ONLY')
        from engineering.controllers.machine_iot_api_engine import _report, get_record, build_export
        from engineering.controllers.machine_iot_bell import local_datetime, sast_display
        tables=('Kobelco Results','Bell Results','MPI Results')
        def hashes():
            return {dt:hashlib.sha256(frappe.as_json(frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)).encode()).hexdigest() for dt in tables}
        before=hashes()
        source=frappe.get_list('Kobelco Results',fields=['*'],limit_page_length=0)
        lookup={r.name:r for r in source}
        assert source
        zeros=missing=midnight=exports=0
        sections=('hours','location','loads','idle','levels','fuel')
        for fleet in ('EX01','IS0330'):
            actual=[r for r in source if r.asset==fleet]
            assert len(actual)>1
            latest=max(actual,key=lambda r:r.snapshot_timestamp)
            day=local_datetime(latest.snapshot_timestamp, ZoneInfo('UTC')).date().isoformat()
            selected=dict(date_from=day[:7]+'-01',date_to=day,fleet_number=fleet)
            for dataset in sections:
                result=_report('KOBELCO',dataset,filters=selected,page_length=None)
                rows=result['rows'];assert len(rows)>1
                assert rows==sorted(rows,key=lambda r:(r['snapshot_timestamp'],r['fetched_at'],r['name']),reverse=True)
                for row in rows:
                    original=lookup[row['name']]
                    stamp=local_datetime(original.snapshot_timestamp,ZoneInfo('UTC'))
                    assert row['operational_date']==stamp.date().isoformat()
                    assert row['snapshot_timestamp']==sast_display(original.snapshot_timestamp,ZoneInfo('UTC'))
                    assert row['fetched_at']==sast_display(original.fetched_at,ZoneInfo('UTC'))
                    if stamp.hour==0:midnight+=1
                    for field in ('operating_hours','pto_hours','load_count','idle_hours','fuel_remaining','def_remaining','fuel_consumption','fuel_used_last24','latitude','longitude','altitude'):
                        if field not in row:continue
                        available=original.get(field+'_available')
                        if (original.telemetry_version or 0)>=2 and available==0:
                            assert row[field] is None;missing+=1
                        else:
                            assert row[field]==original.get(field),(dataset,row['name'],field)
                            if row[field]==0:zeros+=1
                    if 'engine_status' in row:assert row['engine_status']==original.engine_status
                    if original.source_time_warning:assert original.source_time_warning in row['data_quality']
                workbook=load_workbook(BytesIO(build_export('KOBELCO',dataset,selected)),data_only=True)
                expected=[tuple(f['label'] for f in result['fields'])]+[tuple(r.get(f['fieldname']) for f in result['fields']) for r in rows]
                if dataset=='location':
                    assert list(workbook['Records'].values)==expected
                else:
                    assert list(workbook['Hourly Snapshots'].values)==expected
                    latest_daily={}
                    for row in rows:latest_daily.setdefault(row['operational_date'],row)
                    compact=[expected[0]]+[tuple(r.get(f['fieldname']) for f in result['fields']) for r in latest_daily.values()]
                    assert list(workbook['Records'].values)==compact
                exports+=1
                details=get_record('KOBELCO',dataset,rows[0]['name'])
                assert details['raw']['raw_json']==lookup[rows[0]['name']].raw_json
                assert 'fuel_tank_capacity' in details['record']
            fleet_rows=_report('KOBELCO','fleet',filters=selected,page_length=None)['rows']
            assert len(fleet_rows)==1 and fleet_rows[0]['fleet_number']==fleet
            site=frappe.db.get_value('Asset',fleet,'location')
            if site:
                assert _report('KOBELCO','hours',filters=dict(selected,site=[site]),page_length=None)['rows']
                assert not _report('KOBELCO','hours',filters=dict(selected,site=['__missing_site__']),page_length=None)['rows']
            print(fleet, len(actual),'stored snapshots; MTD',len(_report('KOBELCO','hours',filters=selected,page_length=None)['rows']),
                  'hourly rows; latest cumulative',latest.operating_hours,'PTO',latest.pto_hours,'site',site)
        assert midnight and zeros,(midnight,zeros)
        for oem,dataset in (('BELL','fleet'),('BELL','location'),('BELL','idle'),('MPI','fleet'),('MPI','location')):
            report=_report(oem,dataset,page_length=None)
            workbook=load_workbook(BytesIO(build_export(oem,dataset)),data_only=True)
            assert workbook['Records'].max_row==len(report['rows'])+1
            print(oem,dataset,len(report['rows']),'rows; export agrees')
        assert hashes()==before,'Source records changed during audit'
        print('PASS:',midnight,'SAST midnight rows;',zeros,'real zero values;',missing,'unavailable values in the selected LAB rows (missing-value regression uses offline fixtures);',exports,'Kobelco exports match; source rows unchanged')
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
