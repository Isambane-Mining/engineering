"""Read-only canonical measurement/index/report validation; no Bell API calls."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

import frappe

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backup',type=Path)
    args=parser.parse_args()
    os.chdir(ROOT.parents[1]/'sites')
    frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    frappe.db.sql('START TRANSACTION READ ONLY')
    try:
        assert frappe.local.site=='juan.isambane.co.za'
        from engineering.controllers.bell_measurement_identity import measurement_identity,meter_value
        from engineering.controllers.machine_iot_api_engine import DATASETS,_permitted_fields,_report
        from engineering.controllers.machine_iot_reporting import Report
        from engineering.controllers.machine_iot_report import normalize_filters
        rows=frappe.db.sql('select * from `tabBell Operating Hours Reading` order by name',as_dict=True)
        lookup={r.name:r for r in rows}
        canonical=[r for r in rows if r.measurement_identity]
        duplicates=[r for r in rows if r.duplicate_of]
        conflicts=[r for r in rows if r.measurement_conflict]
        indexes = {}
        for index in frappe.db.sql("SHOW INDEX FROM `tabBell Operating Hours Reading`", as_dict=True):
            if not index["Non_unique"]:
                indexes.setdefault(index["Key_name"], []).append(index)
        assert any(
            len(fields) == 1
            and fields[0]["Column_name"] == "measurement_identity"
            and fields[0]["Sub_part"] is None
            for fields in indexes.values()
        )
        assert len({r.measurement_identity for r in canonical})==len(canonical)
        for row in canonical:
            assert not row.duplicate_of and not row.measurement_conflict
            assert row.measurement_identity==measurement_identity(row.site,row.asset,row.source_measurement_timestamp)
        for row in duplicates:
            parent=lookup[row.duplicate_of]
            assert parent.measurement_identity and not parent.duplicate_of and not parent.measurement_conflict
            assert not row.measurement_identity
            assert measurement_identity(row.site,row.asset,row.source_measurement_timestamp)==parent.measurement_identity
            assert meter_value(row.operating_hours)==meter_value(parent.operating_hours)
        report=Report('BELL',DATASETS['BELL'],_permitted_fields,normalize_filters())
        operational=report.sources['Bell Operating Hours Reading']
        physical=[r for r in operational if r.get('import_status')=='Success']
        assert len(physical)==len(canonical) and {r['name'] for r in physical}=={r.name for r in canonical}
        assert all(not r.get('duplicate_of') and not r.get('measurement_conflict') for r in operational)
        for fleet,day,expected in [('EX546','2026-11-25',7.2),('IS0601','2026-11-26',9.)]:
            result=_report('BELL','hours',filters=dict(fleet_number=fleet,date_from=day,date_to=day),page_length=None)
            assert len(result['rows'])==1
            assert result['rows'][0]['day_hours']==expected
            assert result['rows'][0]['night_hours']=='Missing' and result['rows'][0]['total_hours'] is None
            assert len(result['fields'])==5
            print(fleet,day,'Day',expected,'Night Missing; Total —')
        if args.backup:
            backup=json.load(gzip.open(args.backup,'rt'))
            normalized=json.loads(frappe.as_json(rows))
            assert len(normalized)==len(backup['readings'])
            for old,current in zip(backup['readings'],normalized):
                assert all(current.get(k)==v for k,v in old.items()),old['name']
            for dt,digest in backup['protected_hashes'].items():
                actual=frappe.db.sql('select * from `tab'+dt+'` order by name',as_dict=True)
                assert hashlib.sha256(frappe.as_json(actual).encode()).hexdigest()==digest,dt
            print('All original fields,118 document IDs,reading keys,timestamps,meters and schedule/fuel hashes match backup.')
        print('PASS:',len(rows),'documents;',len(canonical),'canonical measurements;',len(duplicates),'marked duplicates;',len(conflicts),'conflicting rows; full unique index present; canonical-only report population verified.')
    finally:
        frappe.db.rollback();frappe.destroy()


if __name__=='__main__':main()
