import unittest
from datetime import date,datetime
from unittest.mock import patch
import frappe
from engineering.controllers import bell_import_history as history
from engineering.controllers import test_bell_operating_hours as fixtures

class ImportHistoryTests(unittest.TestCase):
    setUp=fixtures.ScheduledIdentityTests.setUp

    def attempt(self,kind,job,value=None,stamp='2026-11-26T04:00:00Z'):
        return history.record_attempt(dict(operating_hours=value,operating_hours_timestamp=stamp,
            operating_hours_timestamp_raw=stamp,operating_hours_raw=str(value) if value is not None else None),
            self.mapping,self.schedule,self.day,kind,job)

    def test_two_stale_attempts_then_zero_recovery_keep_one_id_and_history(self):
        a=self.attempt('Primary','primary',123)
        b=self.attempt('Backup','backup',124)
        self.assertEqual(a['name'],b['name'])
        parent=self.db.rows[a['name']]
        self.assertEqual(parent['import_status'],'No Hours');self.assertIsNone(parent['operating_hours'])
        self.assertEqual(len(parent['import_history']),2)
        c=self.attempt('Manual','recovery',0,'2026-11-26T16:00:00Z')
        self.assertEqual(c['name'],a['name'])
        self.assertEqual(parent['import_status'],'Success');self.assertEqual(parent['operating_hours'],0)
        self.assertEqual(len(parent['import_history']),3)
        self.assertEqual(len(self.db.rows),1)

    def test_same_job_retry_deduplicates_and_later_stale_never_downgrades(self):
        a=self.attempt('Primary','job',0,'2026-11-26T16:00:00Z')
        self.attempt('Primary','job',0,'2026-11-26T16:00:00Z')
        self.attempt('Backup','later',99)
        parent=self.db.rows[a['name']]
        self.assertEqual(len(parent['import_history']),2)
        self.assertEqual(parent['import_status'],'Success');self.assertEqual(parent['operating_hours'],0)
        self.assertEqual(parent['import_history'][-1]['outcome'],'No Hours')

    def test_different_shift_is_not_merged(self):
        first=self.attempt('Primary','one')
        self.day=date(2026,11,27)
        second=self.attempt('Primary','two')
        self.assertNotEqual(first['name'],second['name'])
        self.assertEqual(len(self.db.rows),2)
