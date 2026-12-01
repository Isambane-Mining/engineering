"""Scheduled snapshot names and identities are independent of retrieval dates."""
import unittest
from datetime import date
from types import SimpleNamespace
from unittest.mock import Mock, patch
from datetime import datetime
from engineering.controllers import bell

class ShiftResultTests(unittest.TestCase):
    def entry(self,day,shift,start,end,pull):
        return (SimpleNamespace(site='Klipfontein',shift=shift,shift_start=start,shift_end=end,pull_time=pull),day,'attempt',None)

    def test_night_uses_start_date_and_backup_same_identity(self):
        entry=self.entry(date(2026,11,30),'Night','18:00:00','06:00:00','06:05:00')
        context=bell._shift_result_context('IS0606',entry)
        self.assertEqual(context['external_key'],'IS0606 - 30-11-2026 - Night')
        self.assertEqual(context['shift_end'].isoformat(),'2026-12-01T06:00:00')
        backup=(*entry[:2],'attempt|backup=',entry[3])
        self.assertEqual(context,bell._shift_result_context('IS0606',backup))

    def test_day_and_sunday_day_names(self):
        for day,end,pull in [(date(2026,12,1),'18:00:00','18:05:00'),(date(2026,11,29),'14:00:00','14:00:00')]:
            context=bell._shift_result_context('IS0606',self.entry(day,'Day','06:00:00',end,pull))
            self.assertEqual(context['external_key'],f'IS0606 - {day:%d-%m-%Y} - Day')

    def test_unmapped_cannot_claim_scheduled_identity(self):
        with self.assertRaises(bell.BellError):
            bell._shift_result_context(None,self.entry(date(2026,12,1),'Day','06:00:00','18:00:00','18:05:00'))

    def test_old_legacy_pin_record_is_preserved_across_daily_pulls(self):
        import frappe
        db=Mock()
        db.exists.side_effect=[None,'PIN-ONE']
        db.get_value.return_value=frappe._dict(fetched_at=datetime(2020,1,1),shift_identity=None)
        with patch.object(bell.frappe,'db',db),patch.object(bell.frappe,'get_all',return_value=[]):
            self.assertIsNone(bell._existing_daily_result({'pin':'ONE'},SimpleNamespace(name='mapping'),'daily'))

    def test_today_legacy_id_is_reused_without_rename(self):
        import frappe
        from zoneinfo import ZoneInfo
        db=Mock();db.exists.side_effect=[None,'PIN-ONE']
        db.get_value.return_value=frappe._dict(fetched_at=datetime.now(ZoneInfo('Africa/Johannesburg')),shift_identity=None)
        with patch.object(bell.frappe,'db',db):
            self.assertEqual(bell._existing_daily_result({'pin':'ONE'},SimpleNamespace(name='mapping'),'daily'),'PIN-ONE')
