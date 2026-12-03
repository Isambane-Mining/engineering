"""Shift snapshots on LAB only; HTTP mocked and all data writes rolled back."""
import os,sys,copy,unittest
from contextlib import ExitStack
from datetime import datetime,date
from unittest.mock import patch
import frappe
from engineering.controllers import bell as results, bell_operating_hours as hours
from engineering.controllers.machine_iot_reporting import Report
from engineering.controllers.machine_iot_api_engine import DATASETS
import verify_bell_shared_schedule_lab as shared

class ShiftResultsLAB(unittest.TestCase):
    setUp=shared.SharedScheduleTests.setUp
    scheduler=shared.SharedScheduleTests.scheduler
    batch=shared.SharedScheduleTests.batch

    def test_day_night_sunday_backup_manual_and_history(self):
        original=frappe.get_all(results.RESULTS,fields=['*'],limit_page_length=0)
        asset=self.assets[0];mapping=self.settings.machine_mappings[0]
        snapshots=[]
        with ExitStack() as stack:
            self.settings.machine_mappings=self.settings.machine_mappings[:1]
            fetch=self.scheduler(stack,self.batch())
            day=self.endpoint.date()
            cases=[(day,'Day','06:00:00','18:00:00','18:05:00'),
                   (date(2099,11,30),'Night','18:00:00','06:00:00','06:05:00'),
                   (date(2099,11,29),'Day','06:00:00','14:00:00','14:00:00')]
            for shift_day,shift,start,end,pull in cases:
                self.row.shift=shift;self.row.shift_start=start;self.row.shift_end=end;self.row.pull_time=pull
                self.row.day_of_week='Sunday' if shift_day.weekday()==6 else 'Weekday'
                self.row.last_run_key=None
                endpoint=hours._shift_window(self.row,shift_day)[1]
                scheduled=hours._scheduled_run(self.row,shift_day)
                from datetime import timedelta
                stamp=(endpoint-timedelta(hours=2)).isoformat()+'Z'
                snapshot=self.batch();snapshot.machines=snapshot.machines[:1]
                snapshot.machines[0].update(operating_hours=0,operating_hours_timestamp=stamp)
                snapshot.raw_xml=f'<Fleet>{shift}-{shift_day}</Fleet>'
                fetch.return_value=snapshot
                self.clock.current=scheduled
                hours.run_scheduled_retrieval()
                name=f'{asset} - {shift_day:%d-%m-%Y} - {shift}'
                saved=frappe.get_doc(results.RESULTS,name)
                self.assertEqual(str(saved.shift_date),shift_day.isoformat())
                self.assertEqual(saved.shift_end,endpoint)
                self.assertTrue(saved.shift_identity)
                fetch.return_value=copy.copy(snapshot);fetch.return_value.raw_xml=snapshot.raw_xml+'backup'
                self.clock.current=scheduled+timedelta(hours=1)
                hours.run_scheduled_retrieval()
                self.assertEqual(frappe.db.get_value(results.RESULTS,name,'raw_xml'),snapshot.raw_xml+'backup')
                self.assertEqual(frappe.db.count(results.RESULTS,{'shift_identity':saved.shift_identity}),1)
                snapshots.append(frappe.get_doc(results.RESULTS,name).as_dict())
            self.assertEqual(fetch.call_count,6,'One shared Fleet call per primary/backup')
            from engineering.controllers.machine_iot_api_engine import get_dataset,get_record
            night=snapshots[1]
            view=get_dataset('BELL','source',filters={'date_from':'2099-11-30',
                'date_to':'2099-11-30','shift':'Night','fleet_number':asset})
            self.assertTrue(any(r['name']==night['name'] for r in view['rows']))
            detail=get_record('BELL','source',night['name'])
            self.assertEqual(detail['record']['name'],night['name'])
            # Manual storage remains daily; settings save cannot rename shift rows.
            self.assertIn(results._store_result(snapshot.machines[0],mapping,'<Fleet>manual</Fleet>'),('created','updated'))
            settings=self.original_get_doc(hours.SETTINGS)
            with patch.object(settings,'_validate_configuration'),patch.object(settings,'_validate_mappings'):
                settings.on_update()
            for saved in snapshots:
                self.assertEqual(frappe.get_doc(results.RESULTS,saved['name']).as_dict(),saved)
            # Unmapped has no site/shift identity and cannot address shift names.
            unmapped=frappe._dict(mapping.as_dict());unmapped.asset=None;unmapped.mapping_status='Unmapped'
            with patch.object(results,'_daily_result_key',return_value='UNMAPPED-SHIFT-TEST-20991201'):
                results._store_result(dict(snapshot.machines[0],pin='SHIFT-TEST-UNMAPPED'),unmapped,'unmapped')
            for saved in snapshots:
                self.assertEqual(frappe.get_doc(results.RESULTS,saved['name']).as_dict(),saved)
        # Scheduling never edits daily history. Ignore the explicit manual update above.
        manual_key=results._daily_result_key(snapshot.machines[0],mapping)
        for record in original:
            if record.name==manual_key:continue
            self.assertEqual(frappe.db.get_value(results.RESULTS,record.name,'*',as_dict=True),record)
        print('Names:',*[r['name'] for r in snapshots],sep='\n')

if __name__=='__main__':
    os.chdir('/home/juan/juan-bench/sites');frappe.init(site='juan.isambane.co.za');frappe.connect();frappe.set_user('Administrator')
    try:result=unittest.main(exit=False).result
    finally:frappe.db.rollback();frappe.destroy()
    sys.exit(0 if result.wasSuccessful() else 1)
