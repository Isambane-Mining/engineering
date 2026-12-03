"""One physical measurement across every Bell import path, including races."""
import copy
import unittest
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from engineering.controllers import bell_operating_hours as bell
from engineering.controllers import bell_measurement_identity as identity
from engineering.controllers.test_bell_operating_hours import MemoryReadings
from engineering.controllers.test_machine_iot_bell import schedules


class MeasurementIdentityTests(unittest.TestCase):
    def test_identity_normalizes_sast_and_keeps_site_and_asset(self):
        key=identity.measurement_identity('Mine','IS1','2026-11-26 18:00:00')
        self.assertEqual(key,identity.measurement_identity('Mine','IS1','2026-11-26T16:00:00Z'))
        self.assertEqual(len(key),64)
        self.assertNotEqual(key,identity.measurement_identity('Other','IS1','2026-11-26 18:00:00'))
        self.assertNotEqual(key,identity.measurement_identity('Mine','IS2','2026-11-26 18:00:00'))

    def test_title_uses_measurement_boundary_and_explicit_unclassified(self):
        for stamp,title,day,shift in [('2026-11-26 18:00:00','IS1 - 26-11-2026 - Day (18:00)','2026-11-26','Day'),
                                     ('2026-11-26 06:00:00','IS1 - 25-11-2026 - Night (06:00)','2026-11-25','Night'),
                                     ('2026-11-29 14:00:00','IS1 - 29-11-2026 - Day (14:00)','2026-11-29','Day'),
                                     ('2026-11-26 00:00:00','IS1 - 26-11-2026 - Unclassified (00:00)',None,None)]:
            with self.subTest(stamp=stamp):
                actual,slot=identity.measurement_title('IS1',stamp,'Mine',schedules())
                self.assertEqual(actual,title)
                self.assertEqual((slot['shift_date'],slot['shift']),(day,shift))


class ImportIdentityTests(unittest.TestCase):
    def setUp(self):
        self.db=MemoryReadings()
        self.schedule=frappe._dict(name='day',site='Mine',shift='Day',shift_start='06:00:00',shift_end='18:00:00',pull_time='18:05:00',enabled=1,day_of_week='Weekday')
        self.machine=dict(operating_hours=123,operating_hours_timestamp='2026-11-26T16:00:00Z')
        self.mapping=frappe._dict(asset='IS1')
        def get_value(dt,*args,**kwargs):
            return 'Mine' if dt=='Asset' else MemoryReadings.get_value(self.db,dt,*args,**kwargs)
        self.db.get_value=get_value
        def get_all(dt,filters=None,fields=None,**kwargs):
            if dt=='Bell Operating Hours Schedule':return schedules()
            return [frappe._dict(r) for r in self.db.rows.values() if all(r.get(k)==v for k,v in (filters or {}).items())]
        for p in (patch.object(frappe,'db',self.db),patch.object(frappe,'get_doc',self.db.get_doc),
                  patch.object(frappe,'get_all',side_effect=get_all),patch.object(bell,'now_datetime',return_value=datetime(2026,11,27,7))):
            p.start();self.addCleanup(p.stop)

    def store(self, manual=False):
        return bell._store_machine(self.machine,self.mapping,None if manual else self.schedule,None if manual else date(2026,11,26),manual=manual)

    def test_primary_backup_manual_and_fallback_share_one_measurement(self):
        self.assertEqual(self.store(),'created')
        before=copy.deepcopy(self.db.rows)
        self.schedule.pull_time='19:05:00'
        self.assertEqual(self.store(),'duplicate')
        self.assertEqual(self.store(manual=True),'duplicate')
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])
        self.assertEqual(len(self.db.rows),1)
        row=next(iter(self.db.rows.values()))
        self.assertEqual(row['measurement_identity'],identity.measurement_identity('Mine','IS1','2026-11-26 18:00:00'))
        self.assertEqual(row['record_title'],row['name'])
        self.assertEqual(row['name'],'IS1 - 26-11-2026 - Day (18:00)')

    def test_backup_first_then_manual_skips_before_insertion(self):
        self.schedule.pull_time='19:05:00'
        self.assertEqual(self.store(),'created')
        before=copy.deepcopy(self.db.rows)
        with patch.object(frappe,'get_doc',wraps=self.db.get_doc) as insertion:
            self.assertEqual(self.store(manual=True),'duplicate')
        insertion.assert_not_called()
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])

    def test_new_measurement_timestamp_creates_a_new_canonical_record(self):
        self.assertEqual(self.store(),'created')
        before=copy.deepcopy(self.db.rows)
        # The meter may be unchanged when the machine has not worked. Only the
        # new measurement timestamp makes this a new physical measurement.
        self.machine['operating_hours_timestamp']='2026-11-27T16:00:00Z'
        # A manual retrieval has no scheduler-slot identity to rely on.
        self.assertEqual(self.store(manual=True),'created')
        self.assertEqual(len(self.db.rows),2)
        self.assertEqual(len({row['measurement_identity'] for row in self.db.rows.values()}),2)
        self.assertIn('IS1 - 27-11-2026 - Day (18:00)',self.db.rows)
        for name,row in before.items():
            self.assertEqual(self.db.rows[name],row)

    def test_different_meter_conflicts_without_overwrite(self):
        self.store();before=copy.deepcopy(self.db.rows)
        self.machine['operating_hours']=124
        with self.assertRaisesRegex(bell.BellError,'[Cc]onflict'):
            self.store(manual=True)
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])

    def test_unique_constraint_race_rechecks_the_measurement(self):
        def race(row):
            winner=dict(row,reading_key='different-slot',name='race-winner')
            self.db.rows[winner['name']]=winner
            raise frappe.UniqueValidationError('measurement_identity unique')
        self.db.race=race
        with patch.object(bell,'_measurement_duplicate',wraps=bell._measurement_duplicate) as guard:
            self.assertEqual(self.store(),'duplicate')
        self.assertFalse(guard.call_args_list[0].kwargs.get('for_update',False))
        self.assertTrue(guard.call_args_list[-1].kwargs['for_update'])
        self.assertEqual(len(self.db.rows),1)

    def test_unique_constraint_race_with_different_meter_is_conflict(self):
        def race(row):
            winner=dict(row,operating_hours=124,reading_key='other',name='race-conflict')
            self.db.rows[winner['name']]=winner
            raise frappe.UniqueValidationError('measurement_identity unique')
        self.db.race=race
        with self.assertRaisesRegex(bell.BellError,'[Cc]onflict'):
            self.store()
        self.assertEqual(len(self.db.rows),1)
        self.assertEqual(self.db.rows['race-conflict']['operating_hours'],124)


from engineering.controllers import test_bell_operating_hours_backup as backup


class RetrievalPathIdentityTests(unittest.TestCase):
    """Exercise real pull routing with Bell I/O and persistence isolated."""
    setUp=backup.BackupTests.setUp
    get_all=backup.BackupTests.get_all
    entry=backup.BackupTests.entry
    pull=backup.BackupTests.pull

    def test_primary_then_backup_keeps_exactly_one_record(self):
        self.assertEqual(self.pull(False)['created'],1)
        before=copy.deepcopy(self.db.rows)
        result=self.pull(True)
        self.assertEqual((result['created'],result['duplicate']),(0,1))
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])
        self.assertEqual(len(self.db.rows),1)

    def test_backup_then_manual_pull_keeps_exactly_one_record(self):
        self.assertEqual(self.pull(True)['created'],1)
        before=copy.deepcopy(self.db.rows)
        with patch.object(bell,'BellClient') as client:
            client.return_value.fetch_fleet.return_value=SimpleNamespace(
                machines=[self.machine],snapshot_timestamp=None)
            result=bell._pull(manual=True)
        self.assertEqual((result['created'],result['duplicate']),(0,1))
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])

    def test_recovery_of_existing_measurement_skips_successful_insertion(self):
        self.machine['operating_hours_timestamp']='2026-11-25T16:00:00Z'
        self.assertEqual(bell._store_machine(self.machine,self.mapping,manual=True),'created')
        before=copy.deepcopy(self.db.rows)
        result=self.pull(False)
        recovered=result['attempts'][0]['recovered']
        self.assertEqual(len(recovered),1)
        self.assertEqual(recovered[0]['outcome'],'duplicate')
        successes={name:row for name,row in self.db.rows.items() if row['import_status']=='Success'}
        self.assertEqual(set(successes),set(before))
        for name,old in before.items():
            self.assertEqual(successes[name]['operating_hours'],old['operating_hours'])
        # The current requested endpoint is still missing: retain its separate
        # failed-attempt indicator, never fabricate another successful reading.
        self.assertEqual(result['attempts'][0]['still_missing'],[self.mapping.asset])

class CanonicalReportTests(unittest.TestCase):
    def test_marked_duplicates_and_conflicts_cannot_supply_endpoints(self):
        from engineering.controllers.machine_iot_bell import calculate_measurement_hours
        def row(name,stamp,meter,**extra):
            return dict(name=name,site='Mine',asset='IS1',source_measurement_timestamp=stamp,
                        operating_hours=meter,import_status='Success',retrieved_at=stamp,**extra)
        base=row('base','2026-11-26 06:00:00',100)
        end=row('end','2026-11-26 18:00:00',109)
        ignored=row('ignored','2026-11-26 06:00:00',99,duplicate_of='base')
        results=calculate_measurement_hours([base,end,ignored],schedules())
        self.assertEqual(next(r for r in results if r['shift_date']=='2026-11-26')['day_hours'],9)
        base['measurement_conflict']=1
        results=calculate_measurement_hours([base,end,ignored],schedules())
        self.assertIsNone(next(r for r in results if r['shift_date']=='2026-11-26')['day_hours'])

class DirectInsertHookTests(unittest.TestCase):
    setUp=ImportIdentityTests.setUp

    def test_hook_sets_physical_identity_and_canonical_title(self):
        from engineering.engineering.doctype.bell_operating_hours_reading.bell_operating_hours_reading import BellOperatingHoursReading
        doc=SimpleNamespace(asset='IS1',site='Mine',import_status='Success',import_failed=0,
            operating_hours=123,source_measurement_timestamp='2026-11-26T16:00:00Z',
            record_title='incorrect',shift='Night',shift_date='2026-11-25')
        BellOperatingHoursReading.before_insert(doc)
        self.assertEqual(doc.record_title,'IS1 - 26-11-2026 - Day (18:00)')
        self.assertEqual(doc.measurement_identity,identity.measurement_identity('Mine','IS1','2026-11-26 18:00:00'))
        self.assertEqual((doc.shift,doc.shift_date),('Day','2026-11-26'))

    def test_hook_rejects_conflicting_existing_measurement(self):
        from engineering.engineering.doctype.bell_operating_hours_reading.bell_operating_hours_reading import BellOperatingHoursReading
        bell._store_machine(self.machine,self.mapping,manual=True)
        before=copy.deepcopy(self.db.rows)
        doc=SimpleNamespace(asset='IS1',site='Mine',import_status='Success',import_failed=0,
            operating_hours=124,source_measurement_timestamp='2026-11-26 18:00:00')
        with self.assertRaisesRegex(bell.BellError,'[Cc]onflict'):
            BellOperatingHoursReading.before_insert(doc)
        self.assertEqual(set(self.db.rows),set(before))
        for name,old in before.items():
            self.assertEqual(self.db.rows[name]['operating_hours'],old['operating_hours'])
            self.assertEqual(self.db.rows[name]['source_measurement_timestamp'],old['source_measurement_timestamp'])


from engineering.controllers import test_machine_iot_global_matrix as matrix
class CanonicalPermissionTests(unittest.TestCase):
    setUp=matrix.GlobalReportMatrixTests.setUp
    meta=matrix.GlobalReportMatrixTests.meta
    row=matrix.GlobalReportMatrixTests.row
    get_list=matrix.GlobalReportMatrixTests.get_list
    get_all=matrix.GlobalReportMatrixTests.get_all
    report=matrix.GlobalReportMatrixTests.report

    def test_database_exclusion_is_independent_of_metadata_field_permissions(self):
        from engineering.controllers import machine_iot_api_engine as engine
        original=self.sources['Bell Operating Hours Reading'][1]
        self.sources['Bell Operating Hours Reading'].append(dict(original,name='historical-duplicate',
            duplicate_of=original['name'],operating_hours=111))
        allowed=engine._permitted_fields
        def restricted(dt):
            result=allowed(dt)
            return result-{'duplicate_of','measurement_conflict'} if dt=='Bell Operating Hours Reading' else result
        with patch.object(engine,'_permitted_fields',side_effect=restricted):
            result=self.report(date_from='2026-11-25',date_to='2026-11-25')
        self.assertEqual(result['rows'][0]['day_hours'],10)
