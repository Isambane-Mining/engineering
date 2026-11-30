"""Database-free global report filter and aggregation contracts."""
import unittest
from datetime import datetime
from engineering.controllers.machine_iot_report import normalize_filters, classify_shift, filter_rows, summarize
from engineering.controllers.test_machine_iot_bell import schedules

NOW = datetime(2026, 11, 26, 12)

class ReportTests(unittest.TestCase):
    def test_inclusive_date_site_shift_status_and_fleet_across_oems(self):
        for oem in ('BELL','KOBELCO','MPI','CTRACK','CAT','VOLVO'):
            rows=[dict(name='one',fleet_number='IS1',site='Mine',shift='Night',operational_date='2026-11-25',import_status='Success',stale=False),
                  dict(name='two',fleet_number='IS2',site='Other',shift='Day',operational_date='2026-11-26',import_status='Failed',stale=False)]
            filters=normalize_filters(dict(date_from='2026-11-25',date_to='2026-11-25',site='Mine',shift='Night',import_status='Success',fleet_number='is1'))
            with self.subTest(oem=oem):self.assertEqual([r['name'] for r in filter_rows(rows,filters)],['one'])

    def test_missing_metadata_does_not_match_explicit_filter(self):
        row=dict(name='unknown',fleet_number='IS1')
        for f in (dict(site='Mine'),dict(shift='Day'),dict(date_from='2026-11-25'),dict(import_status='Success')):
            self.assertEqual(filter_rows([row],normalize_filters(f)),[])
        self.assertEqual(len(filter_rows([row],normalize_filters({}))),1)

    def test_sunday_gap_and_night_date(self):
        self.assertEqual(classify_shift(datetime(2026,11,22,13),'Mine',schedules()),('Day','2026-11-22'))
        self.assertEqual(classify_shift(datetime(2026,11,22,15),'Mine',schedules()),(None,None))
        self.assertEqual(classify_shift(datetime(2026,11,23,5),'Mine',schedules()),('Night','2026-11-22'))
        self.assertEqual(classify_shift(datetime(2026,11,22,14),'Mine',schedules(),completed=True),('Day','2026-11-22'))

    def test_ambiguous_schedule_is_unknown(self):
        self.assertEqual(classify_shift(datetime(2026,11,25,12),'Mine',schedules()+schedules()),(None,None))

    def test_stale_is_distinct_from_failed_and_success(self):
        rows=[dict(name='stale',stale=True,import_status='Success'),dict(name='failed',stale=False,import_status='Failed')]
        self.assertEqual([r['name'] for r in filter_rows(rows,normalize_filters(dict(import_status='Stale')))],['stale'])
        self.assertEqual([r['name'] for r in filter_rows(rows,normalize_filters(dict(import_status='Failed')))],['failed'])

    def test_invalid_filters_rejected(self):
        for f in (dict(date_from='oops'),dict(date_from='2026-11-26',date_to='2026-11-25'),dict(shift='Early'),dict(import_status='Pending')):
            with self.assertRaises(ValueError):normalize_filters(f)

    def test_cards_and_comparison_use_valid_hours(self):
        rows=[dict(name='day',fleet_number='IS1',day_hours=10,night_hours=None,import_status='Success',stale=False),
              dict(name='night',fleet_number='IS1',day_hours=None,night_hours=8,import_status='Success',stale=False),
              dict(name='failed',fleet_number='IS2',day_hours=None,night_hours=None,import_status='Failed',stale=False)]
        result=summarize(rows,'hours')
        self.assertEqual(result['summary']['total_hours'],18)
        self.assertEqual(result['summary']['machines_reporting'],1)
        self.assertEqual(result['summary']['failed_imports'],1)
        self.assertEqual(result['comparison'],[dict(fleet_number='IS1',day_hours=10,night_hours=8,difference=2)])

    def test_fuel_card_does_not_sum_overlapping_readings(self):
        rows=[dict(name='old',fleet_number='IS1',fuel_consumed=100,fuel_units='litre',measurement_timestamp='2026-11-25 06:00:00',import_status='Success'),
              dict(name='new',fleet_number='IS1',fuel_consumed=20,fuel_units='litre',measurement_timestamp='2026-11-26 06:00:00',import_status='Success')]
        self.assertEqual(summarize(rows,'fuel')['summary']['diesel_usage'],{'litre':20})
        self.assertIsNone(summarize(rows,'fleet')['summary']['total_hours'])

if __name__=='__main__':unittest.main()
