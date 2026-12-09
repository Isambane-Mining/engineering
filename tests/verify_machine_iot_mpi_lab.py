"""Read-only LAB stored-result audit; no API imports or writes."""
from collections import Counter
from io import BytesIO
import hashlib
import json
import os
from pathlib import Path
import sys
import frappe
from openpyxl import load_workbook
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

def main():
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:
        frappe.db.sql('START TRANSACTION READ ONLY')
        from engineering.controllers.machine_iot_api_engine import _report,get_record,build_export
        from engineering.controllers.machine_iot_reporting import mpi_values,source_timezone
        from engineering.controllers.machine_iot_bell import sast_display
        from zoneinfo import ZoneInfo
        def hashes():
            return {dt:hashlib.sha256(frappe.as_json(frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)).encode()).hexdigest() for dt in ('MPI Results','Bell Results','Kobelco Results')}
        before=hashes()
        sources=frappe.get_list('MPI Results',fields=['name','asset','modified','position_timestamp','null_fields','latitude','longitude','speed','current_mileage','initial_mileage','moving','parking_duration'],limit_page_length=0)
        lookup={r.name:r for r in sources}
        counts=Counter();exports=0;zero=missing=0
        for dataset in ('fleet','location','activity'):
            result=_report('MPI',dataset,page_length=None)
            assert len(result['rows'])==len(sources)
            assert len({r['name'] for r in result['rows']})==len(sources)
            if dataset=='location':counts.update(r['position_status'] for r in result['rows'])
            for row in result['rows']:
                source=lookup[row['name']];values=mpi_values(source)
                assert row['fleet_number']==(source.asset or 'Unmapped')
                for field in ('latitude','longitude','speed','current_mileage','initial_mileage','movement_duration','parking_time'):
                    if field in row:
                        assert row[field]==values.get(field)
                        zero+=row[field]==0;missing+=row[field] is None
                if dataset!='fleet':
                    tz=source_timezone('MPI','MPI Results','position_timestamp',ZoneInfo(frappe.utils.get_system_timezone()))
                    assert row['position_timestamp']==sast_display(values.get('position_timestamp'),tz)
                    assert row['modified']==sast_display(source.modified,tz)
                detail=get_record('MPI',dataset,row['name'])['record']
                assert not {'driver_name','driver_phone','imei','vin','configuration','folder','info','sensors_status','mapping','agentid','uniqid','vehiclenumber','plate'} & detail.keys()
            selections=[{},dict(shift='Night',import_status='Failed')]
            for mapped in (True,False):
                row=next((r for r in result['rows'] if (r['fleet_number']!='Unmapped')==mapped),None)
                assert row is not None
                day=lookup[row['name']].position_timestamp.date().isoformat()
                selected=dict(date_from=day,date_to=day,fleet_number=row['fleet_number'])
                if row.get('site'):selected['site']=[row['site']]
                selections.append(selected)
            for selected in selections:
                filtered=_report('MPI',dataset,filters=selected,page_length=None)
                book=load_workbook(BytesIO(build_export('MPI',dataset,selected)),data_only=True)
                expected=[tuple(f['label'] for f in filtered['fields'])]+[tuple(r.get(f['fieldname']) for f in filtered['fields']) for r in filtered['rows']]
                actual=list(book['Records'].values)
                assert len(actual)==len(expected)
                for a,b in zip(actual,expected):
                    for index,(left,right) in enumerate(zip(a,b)):
                        if isinstance(right,float):
                            assert abs(left-right)<=max(1e-9,abs(right)*1e-14), (dataset,index,left,right)
                        else:assert left==(None if right=='' else right), (dataset,index,left,right)
                assert 'Hourly Snapshots' not in book.sheetnames
                exports+=1
            print('MPI',dataset,len(result['rows']),'latest vehicle rows; details and filtered exports agree')
        mapped=sum(bool(r.asset) for r in sources)
        assert hashes()==before
        print('PASS',len(sources),'preserved results;',mapped,'mapped;',len(sources)-mapped,'unmapped;',dict(counts),';',zero,'zero values;',missing,'missing values;',exports,'exports; source hashes unchanged')
    finally:
        frappe.db.rollback();frappe.destroy()

if __name__=='__main__':main()
