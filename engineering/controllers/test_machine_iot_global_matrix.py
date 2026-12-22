"""Offline global-report integration matrix using real DocType metadata and strict projections."""

import copy
import json
import unittest
from datetime import datetime
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from openpyxl import load_workbook

from engineering.controllers import machine_iot_api_engine as engine
from engineering.controllers import machine_iot_reporting as reporting
from engineering.controllers.test_machine_iot_bell import reading, schedules


class GlobalReportMatrixTests(unittest.TestCase):
    def setUp(self):
        self.metadata = {}
        self.sources = {}
        self.queries = []
        self.schedule_rows = schedules()
        self.system_timezone = 'Africa/Johannesburg'
        self.now = datetime(2026, 11, 26, 8)
        self.root = Path(engine.__file__).resolve().parents[1] / 'engineering' / 'doctype'
        self.assets = [dict(name='IS1', location='Mine', item_code='Bell B40E'), dict(name='IS2', location='Other', item_code='Other')]

        self.sources['Bell Results'] = [self.row('Bell Results', name='bell-fleet', asset='IS1', model='B40E',
            fleet_snapshot_timestamp='2026-11-25 10:00:00', fetched_at='2026-11-25 12:05:00',
            location_timestamp='2026-11-25 10:00:00', latitude=-25.1, longitude=29.2,
            payload=42, payload_units='tonnes', payload_timestamp='2026-11-25 10:00:00',
            load_count=5, load_count_timestamp='2026-11-25 10:00:00',
            fuel_remaining=75, fuel_remaining_timestamp='2026-11-25 10:00:00',
            def_remaining=55, def_remaining_timestamp='2026-11-25 10:00:00',
            active_regeneration_hours=0,
            active_regeneration_hours_timestamp='2026-11-25 10:00:00',
            idle_hours=3, idle_hours_timestamp='2026-11-25 10:00:00')]
        self.sources['Bell Operating Hours Reading'] = [
            self.row('Bell Operating Hours Reading', **reading('2026-11-24', 'Night', 100,
                shift_end='2026-11-25 06:00:00', source_measurement_timestamp='2026-11-25 06:00:00',
                retrieved_at='2026-11-25 06:05:00')),
            self.row('Bell Operating Hours Reading', **reading(retrieved_at='2026-11-25 18:05:00')),
            self.row('Bell Operating Hours Reading', **reading(shift='Night', hours=118,
                retrieved_at='2026-11-26 06:05:00')),
        ]
        self.sources['Bell Equipment Fuel Consumption'] = [self.row('Bell Equipment Fuel Consumption',
            name='bell-fuel', asset='IS1', site='Mine', model='B40E', fuel_consumed=12, fuel_units='litre',
            measurement_timestamp='2026-11-25 18:00:00', retrieved_at='2026-11-25 16:05:00',
            import_status='Success', import_failed=0)]
        self.sources['Bell Equipment Fault Codes'] = [self.row('Bell Equipment Fault Codes',
            name='bell-fault', asset='IS1', model='B40E', fault_code='E123', description='Example fault',
            occurred_at='2026-11-25 10:00:00', retrieved_at='2026-11-25 10:05:00',
            import_status='Success', import_failed=0)]
        self.sources['Kobelco Results'] = [self.row('Kobelco Results', name='kobelco', asset='IS1',
            model='SK350', snapshot_timestamp='2026-11-25 10:00:00', fetched_at='2026-11-25 10:05:00',
            operating_hours=110, operating_hours_timestamp='2026-11-25 16:00:00',
            fuel_used_last24=9, fuel_used_last24_units='litre', fuel_used_last24_timestamp='2026-11-25 10:00:00',
            location_timestamp='2026-11-25 10:00:00', latitude=-25.1, longitude=29.2)]
        self.sources['MPI Results'] = [self.row('MPI Results', name='mpi', asset='IS1', model='Truck',
            vehicle_name='Truck 1', position_timestamp='2026-11-25 12:00:00', latitude=-25.1,
            longitude=29.2, current_mileage=1000, initial_mileage=100, active=1)]

        original_report = reporting.Report
        owner = self
        class FixedTimeReport(original_report):
            def __init__(self, *args, **kwargs):
                kwargs['now'] = owner.now
                super().__init__(*args, **kwargs)

        patches = [patch.object(frappe, 'get_doc', side_effect=AssertionError('Do not read shared API settings')),
                   patch.object(frappe, 'get_meta', side_effect=self.meta),
                   patch.object(frappe, 'has_permission', return_value=True),
                   patch.object(frappe, 'get_list', side_effect=self.get_list),
                   patch.object(frappe, 'get_all', side_effect=self.get_all),
                   patch('frappe.utils.get_system_timezone', side_effect=lambda: self.system_timezone),
                   patch.object(reporting, 'Report', FixedTimeReport)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def meta(self, doctype):
        if doctype not in self.metadata:
            name = frappe.scrub(doctype)
            path = self.root / name / (name + '.json')
            if doctype == 'Asset':
                path = Path('/home/juan/juan-bench/apps/erpnext/erpnext/assets/doctype/asset/asset.json')
            fields = [frappe._dict(field, permlevel=field.get('permlevel', 0))
                      for field in json.loads(path.read_text())['fields']]
            self.metadata[doctype] = SimpleNamespace(fields=fields,
                get_field=lambda key: next((field for field in fields if field.fieldname == key), None))
        return self.metadata[doctype]

    def row(self, doctype, **values):
        names = {field.fieldname for field in self.meta(doctype).fields}
        self.assertFalse(set(values) - names - {'name'}, f'Fixture has non-schema fields in {doctype}')
        if doctype=='Bell Operating Hours Reading':values.setdefault('measurement_conflict',0)
        return {**dict.fromkeys(names), **values}

    def get_list(self, doctype, **kwargs):
        fields = kwargs['fields']
        self.assertTrue(fields and '*' not in fields, 'Report must request explicit fields')
        allowed = {field.fieldname for field in self.meta(doctype).fields} | {'name', 'modified'}
        self.assertFalse(set(fields) - allowed, f'Non-schema query fields for {doctype}')
        self.queries.append((doctype, copy.deepcopy(kwargs)))
        rows = self.assets if doctype == 'Asset' else self.sources[doctype]
        filters = kwargs.get('filters', {})
        for key, value in filters.items():
            if value==['is','not set']:
                rows=[row for row in rows if not row.get(key)]
            elif isinstance(value, list) and len(value) == 2 and value[0] == 'in':
                rows=[row for row in rows if row.get(key) in value[1]]
            else:
                self.assertIsInstance(value, (str, int), 'Add explicit fake support before using complex SQL filters')
                rows = [row for row in rows if row.get(key,0 if key=='measurement_conflict' else None) == value]
        # Returning only requested fields is essential: fixture-wide dictionaries hide missing inputs.
        return [frappe._dict({field: row.get(field) for field in fields}) for row in rows]

    def get_all(self, doctype, **kwargs):
        if doctype == 'Bell Machine Mapping':
            self.assertEqual(set(kwargs['fields']), {'asset', 'model'})
            filters = kwargs['filters']
            self.assertEqual((filters['parent'], filters['parenttype'], filters['parentfield']),
                             ('API Bell Settings', 'API Bell Settings', 'machine_mappings'))
            self.queries.append((doctype, copy.deepcopy(kwargs)))
            return [frappe._dict(asset=asset, model=model) for asset, model in
                    [('IS1', 'B40E')] if asset in filters['asset'][1]]
        self.assertEqual(doctype, 'Bell Operating Hours Schedule')
        fields = kwargs['fields']
        return [frappe._dict({field: row.get(field) for field in fields}) for row in self.schedule_rows]

    def test_bell_fleet_opens_without_shared_settings_permission(self):
        visible = [a for a in self.assets if a['location'] == 'Mine']
        original_get_list = self.get_list

        def site_scoped_list(doctype, **kwargs):
            results = original_get_list(doctype, **kwargs)
            if doctype == 'Asset':
                return [r for r in results if r['name'] in {a['name'] for a in visible}]
            return results

        with patch.object(frappe, 'get_doc', side_effect=frappe.PermissionError(
            'No permission for API Bell Settings'
        )), patch.object(frappe, 'get_list', side_effect=site_scoped_list), patch.object(
            frappe, 'has_permission', side_effect=lambda dt, *a, **kw: dt != 'API Bell Settings'
        ):
            result = self.report(dataset='fleet')
            self.assertEqual([(r['fleet_number'], r['site'], r['mapping_status']) for r in result['rows']],
                             [('IS1', 'Mine', 'Mapped')])
            mapping_queries = [query for dt, query in self.queries if dt == 'Bell Machine Mapping']
            self.assertEqual(mapping_queries[0]['filters']['asset'], ['in', ['IS1']])
            self.assertEqual(self.report(dataset='fleet', site='Other')['rows'], [])

    def report(self, oem='BELL', dataset='hours', **filters):
        return engine.get_dataset(oem, dataset, filters=filters)

    def test_all_fifteen_routes_use_real_fields_and_global_date_site_fleet_filters(self):
        count = 0
        for oem, datasets in engine.DATASETS.items():
            for dataset, config in datasets.items():
                with self.subTest(oem=oem, dataset=dataset):
                    result = self.report(oem, dataset, date_from='2026-11-25', date_to='2026-11-25',
                                         site='Mine', fleet_number='is1')
                    self.assertEqual(result['doctype'], config['doctype'])
                    self.assertTrue(result['rows'])
                    self.assertEqual({row['fleet_number'] for row in result['rows']}, {'IS1'})
                    if oem in ('BELL','KOBELCO','MPI') and dataset=='fleet':
                        self.assertEqual([f['fieldname'] for f in result['fields']],
                                         ['fleet_number','model','mapping_status','site'])
                    else:
                        date_field='shift_date' if oem=='BELL' and dataset=='hours' else 'operational_date'
                        self.assertEqual({row[date_field] for row in result['rows']}, {'2026-11-25'})
                    if not(oem=='BELL' and dataset in ('hours', 'fleet')):
                        self.assertEqual({row['site'] for row in result['rows']}, {'Mine'})
                    self.assertNotIn('raw_xml', result['rows'][0])
                    count += 1
        self.assertEqual(count, sum(len(datasets) for datasets in engine.DATASETS.values()))

    def test_each_individual_filter_and_combination_eliminates_every_dataset(self):
        filters = [dict(date_from='2027-01-01'), dict(date_to='2020-01-01'), dict(site='Missing'),
                   dict(fleet_number='Missing'), dict(import_status='Failed'),
                   dict(date_from='2026-11-25', date_to='2026-11-25', site='Missing', shift='Day',
                        import_status='Success', fleet_number='IS1')]
        for oem, datasets in engine.DATASETS.items():
            for dataset in datasets:
                for selected in filters:
                    with self.subTest(oem=oem, dataset=dataset, filters=selected):
                        result = self.report(oem, dataset, **selected)
                        if oem=='BELL' and dataset=='fleet' and set(selected).issubset(
                            {'date_from', 'date_to', 'import_status'}
                        ):
                            self.assertEqual(len(result['rows']), 1)
                            continue
                        if oem=='MPI' and selected==dict(import_status='Failed'):
                            self.assertEqual(len(result['rows']),1)
                            continue
                        self.assertEqual(result['rows'], [])
                        self.assertEqual(result['summary']['machines_reporting'], 0)
                        self.assertIsNone(result['summary']['total_hours'])
                        self.assertIsNone(result['summary']['diesel_usage'])
                        self.assertEqual(result['comparison'], [])

    def test_shift_filter_and_combination_keep_baseline_outside_display_range(self):
        result = self.report(shift='Day', date_from='2026-11-25', date_to='2026-11-25',
                             site='Mine', import_status='Success', fleet_number='is1')
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['rows'][0]['day_hours'], 10)
        self.assertEqual(result['summary']['day_hours'], 10)
        self.assertIsNone(result['summary']['night_hours'])
        self.assertEqual(result['comparison'], [dict(fleet_number='IS1', day_hours=10, night_hours=None, difference=None)])

    def test_selected_oem_cards_comparison_and_export_do_not_depend_on_dataset_or_page(self):
        selected = dict(date_from='2026-11-25', date_to='2026-11-25', site='Mine', fleet_number='IS1')
        expected = None
        for dataset in engine.DATASETS['BELL']:
            result = engine.get_dataset('BELL', dataset, page_length=1, filters=selected)
            metrics = (result['summary'], result['comparison'])
            if expected is None:
                expected = metrics
            self.assertEqual(metrics, expected)
            self.assertEqual(result['summary']['total_hours'], 18)
            self.assertEqual(result['summary']['diesel_usage'], {'litre': 12})
            self.assertEqual(result['summary']['machines_reporting'], 1)
        page = engine.get_dataset('BELL', 'hours', start=1, page_length=1, filters=selected)
        self.assertEqual((page['summary'], page['comparison']), expected)
        workbook = load_workbook(BytesIO(engine.build_export('BELL', 'hours', filters=selected)), data_only=True)
        self.assertEqual(workbook.sheetnames, ['Records', 'Summary', 'Day Night Comparison', 'Filters'])
        self.assertEqual(workbook['Records'].max_row, 2)
        summary = dict(workbook['Summary'].values)
        self.assertEqual(summary['total_hours'], 18)
        self.assertEqual(summary['diesel_usage'], '12.0 litre' if isinstance(expected[0]['diesel_usage']['litre'], float) else '12 litre')
        self.assertEqual(list(workbook['Day Night Comparison'].values)[1:], [('IS1', 10, 8, 2)])
        self.assertEqual(dict(workbook['Filters'].values)['site'], 'Mine')
        self.assertEqual(dict(workbook['Filters'].values)['OEM'], 'BELL')

    def test_utc_source_and_bell_local_pull_cross_midnight_independently(self):
        row = self.sources['Bell Results'][0]
        row.update(fleet_snapshot_timestamp='2026-11-25 23:30:00', fetched_at='2026-11-25 23:40:00')
        result = self.report('BELL', 'source', date_from='2026-11-26', date_to='2026-11-26')
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['rows'][0]['fleet_snapshot_timestamp'], '2026-11-26 01:30:00 SAST')
        self.assertEqual(result['rows'][0]['fetched_at'], '2026-11-25 23:40:00 SAST')
        self.assertEqual(result['rows'][0]['shift'], 'Night')
        self.assertEqual(self.report('BELL', 'source', date_from='2026-11-25', date_to='2026-11-25')['rows'], [])

    def test_kobelco_utc_and_mpi_system_timezone_resolve_actual_calendar_dates(self):
        self.system_timezone = 'America/New_York'
        self.sources['Kobelco Results'][0]['snapshot_timestamp'] = '2026-11-25 23:30:00'
        self.sources['MPI Results'][0]['position_timestamp'] = '2026-11-25 18:30:00'
        for oem, timestamp in [('KOBELCO', 'snapshot_timestamp'), ('MPI', 'position_timestamp')]:
            with self.subTest(oem=oem):
                result = self.report(oem, 'source' if oem == 'KOBELCO' else 'location',
                                     date_from='2026-11-26', date_to='2026-11-26', shift='Night')
                self.assertEqual(len(result['rows']), 1)
                self.assertEqual(result['rows'][0][timestamp], '2026-11-26 01:30:00 SAST')

    def test_bell_hours_midnight_pull_does_not_trust_stored_night_label(self):
        night = self.sources['Bell Operating Hours Reading'][-1]
        night.update(source_measurement_timestamp='2026-11-26 00:30:00', retrieved_at='2026-11-26 00:35:00')
        result = self.report('BELL', 'hours', date_from='2026-11-25', date_to='2026-11-25', shift='Night')
        self.assertEqual(result['rows'], [])
        unclassified = next(r for r in self.report()['rows'] if r['name']==night['name'])
        self.assertIsNone(unclassified['shift_date'])
        self.assertIn('Unclassified',unclassified['data_quality'])

    def test_fuel_uses_recorded_shift_date_only_when_pull_proves_schedule(self):
        fuel = self.sources['Bell Equipment Fuel Consumption'][0]
        fuel.update(measurement_timestamp='2026-11-26 00:30:00', retrieved_at='2026-11-26 00:40:00',
                    shift='Night', shift_date='2026-11-25', scheduled_pull_time='06:05:00')
        for dataset in ('fuel', 'fuel_events'):
            result = self.report('BELL', dataset, date_from='2026-11-25', date_to='2026-11-25')
            self.assertEqual([row['name'] for row in result['rows']], ['bell-fuel'])
        fuel['scheduled_pull_time'] = None
        for dataset in ('fuel', 'fuel_events'):
            self.assertEqual(self.report('BELL', dataset, date_from='2026-11-25', date_to='2026-11-25')['rows'], [])
            result = self.report('BELL', dataset, date_from='2026-11-26', date_to='2026-11-26')
            self.assertEqual(result['rows'][0]['operational_date'], '2026-11-26')
            self.assertEqual(result['rows'][0]['measurement_timestamp'], '2026-11-26 00:30:00 SAST')

    def test_failed_and_stale_filters_are_source_statuses_not_fabricated_success(self):
        fault = self.sources['Bell Equipment Fault Codes'][0]
        fault.update(import_failed=1, import_status='Success')
        result = self.report('BELL', 'faults', import_status='Failed')
        self.assertEqual([row['name'] for row in result['rows']], ['bell-fault'])
        self.assertEqual(result['summary']['failed_imports'], 1)
        self.assertEqual(self.report('BELL', 'faults', import_status='Success')['rows'], [])
        self.sources['MPI Results'][0]['position_timestamp'] = '2026-11-20 12:00:00'
        stale = self.report('MPI', 'location', import_status='Stale')
        self.assertEqual(len(stale['rows']), 1)
        self.assertEqual(stale['summary']['machines_reporting'], 0)
        self.assertEqual(stale['summary']['stale_measurements'], 1)
        self.assertEqual(self.report('MPI', 'location', import_status='Success')['rows'], stale['rows'])

    def test_sunday_gap_and_ambiguous_schedule_remain_inspectable_but_not_shift_filtered(self):
        self.sources['MPI Results'][0]['position_timestamp'] = '2026-11-22 15:00:00'
        for duplicate in (False, True):
            if duplicate:
                self.sources['MPI Results'][0]['position_timestamp'] = '2026-11-22 12:00:00'
                self.schedule_rows += copy.deepcopy(self.schedule_rows)
            result = self.report('MPI', 'location')
            self.assertEqual(len(result['rows']), 1)
            self.assertNotIn('shift', result['rows'][0])
            self.assertNotIn('Unknown shift', result['rows'][0]['data_quality'])
            for shift in ('Day', 'Night'):
                self.assertEqual(self.report('MPI', 'location', shift=shift)['rows'], result['rows'])

    def test_unavailable_oems_have_no_source_rows_or_invented_metrics(self):
        for oem in ('CTRACK', 'CAT', 'VOLVO'):
            with self.subTest(oem=oem):
                result = self.report(oem, 'fleet', site='Mine', shift='Night')
                self.assertEqual(result['rows'], [])
                self.assertEqual(result['summary']['machines_reporting'], 0)
                self.assertIsNone(result['summary']['total_hours'])
                self.assertIsNone(result['summary']['diesel_usage'])
                self.assertEqual(result['comparison'], [])

    def test_kobelco_hours_show_snapshot_calendar_date_without_invented_shift_hours(self):
        template = self.sources['Kobelco Results'][0]
        self.sources['Kobelco Results'] = [
            {**template, 'name': 'night', 'snapshot_timestamp': '2026-11-25 22:00:00',
             'operating_hours': 118, 'operating_hours_timestamp': '2026-11-25 21:00:00',
             'fetched_at': '2026-11-25 22:05:00'},
        ]
        result = self.report('KOBELCO', 'hours', date_from='2026-11-26', date_to='2026-11-26', shift='Night')
        self.assertEqual([row['name'] for row in result['rows']], ['night'])
        self.assertEqual(result['rows'][0]['operational_date'], '2026-11-26')
        self.assertEqual(result['rows'][0]['operating_hours'], 118)
        self.assertNotIn('night_hours', result['rows'][0])
        self.assertIsNone(result['summary']['night_hours'])

    def test_kobelco_fuel_keeps_remaining_and_def_rows_without_rolling_value(self):
        template = self.sources['Kobelco Results'][0]
        self.sources['Kobelco Results'] = [
            {**template, 'name': 'old', 'fuel_used_last24': 20,
             'fuel_used_last24_timestamp': '2026-11-24 10:00:00'},
            {**template, 'name': 'latest-valid'},
            {**template, 'name': 'remaining-only', 'fuel_used_last24': None,
             'fuel_used_last24_timestamp': None, 'fuel_remaining': 72, 'def_remaining': 31},
        ]
        result = self.report('KOBELCO', 'fuel')
        self.assertEqual({row['name'] for row in result['rows']}, {'old', 'latest-valid', 'remaining-only'})
        levels = self.report('KOBELCO', 'levels')
        remaining = next(row for row in levels['rows'] if row['name'] == 'remaining-only')
        self.assertEqual((remaining['fuel_remaining'], remaining['def_remaining']), (72, 31))
        self.assertEqual(result['summary']['diesel_usage'], {'litre': 9})
        self.assertEqual(self.report('KOBELCO', 'fuel', import_status='Success')['rows'], [])

    def test_stale_filter_cannot_replace_fresh_kobelco_diesel_with_older_value(self):
        template = self.sources['Kobelco Results'][0]
        self.sources['Kobelco Results'] = [
            {**template, 'name': 'old', 'fuel_used_last24': 20,
             'fuel_used_last24_timestamp': '2026-11-24 10:00:00'},
            {**template, 'name': 'fresh'},
        ]
        result = self.report('KOBELCO', 'fuel', import_status='Stale')
        self.assertEqual([row['name'] for row in result['rows']], ['old'])
        self.assertIsNone(result['summary']['diesel_usage'])

    def test_unmapped_machine_is_inspectable_but_does_not_count_as_reporting(self):
        self.sources['MPI Results'][0]['asset'] = None
        result = self.report('MPI', 'location')
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['rows'][0]['fleet_number'], 'Unmapped')
        self.assertEqual(result['summary']['machines_reporting'], 0)

    def test_all_route_exports_match_filtered_records_and_oem_scoped_cards(self):
        selected = dict(date_from='2026-11-25', date_to='2026-11-25', site='Mine', fleet_number='IS1')
        for oem, datasets in engine.DATASETS.items():
            previous = None
            for dataset in datasets:
                with self.subTest(oem=oem, dataset=dataset):
                    result = engine.get_dataset(oem, dataset, page_length=100, filters=selected)
                    metrics = result['summary'], result['comparison']
                    if previous is not None:
                        self.assertEqual(metrics, previous)
                    previous = metrics
                    workbook = load_workbook(BytesIO(engine.build_export(oem, dataset, filters=selected)), data_only=True)
                    fields = result['fields']
                    expected = [tuple(field['label'] for field in fields)]
                    expected += [tuple(None if row.get(field['fieldname'])=='' else row.get(field['fieldname']) for field in fields) for row in result['rows']]
                    self.assertEqual(list(workbook['Records'].values), expected)
                    summary = dict(workbook['Summary'].values)
                    for field in ('machines_reporting', 'total_hours', 'day_hours', 'night_hours', 'failed_imports', 'stale_measurements'):
                        self.assertEqual(summary[field], result['summary'][field])
                    self.assertEqual(dict(workbook['Filters'].values)['Dataset'], dataset)
                    self.assertEqual(dict(workbook['Filters'].values)['Summary scope'], result['summary_scope'])

    def test_conflicting_kobelco_rolling_values_keep_sources_and_withhold_diesel_card(self):
        template = self.sources['Kobelco Results'][0]
        snapshots = [{**template, 'name': 'first', 'fuel_used_last24': 9},
                     {**template, 'name': 'second', 'fuel_used_last24': 11}]
        for rows in (snapshots, list(reversed(snapshots))):
            self.sources['Kobelco Results'] = rows
            result = self.report('KOBELCO', 'fuel')
            self.assertEqual({row['name']: row['fuel_used_last24'] for row in result['rows']},
                             {'first': 9, 'second': 11})
            self.assertIsNone(result['summary']['diesel_usage'])
            self.assertTrue(any('Conflicting duplicate' in row['data_quality'] for row in result['rows']))
            self.assertIsNone(self.report('KOBELCO', 'fleet')['summary']['diesel_usage'])
        workbook = load_workbook(BytesIO(engine.build_export('KOBELCO', 'fuel')), data_only=True)
        self.assertEqual(workbook['Records'].max_row, 2)
        self.assertEqual(workbook['Hourly Snapshots'].max_row, 3)
        self.assertIsNone(dict(workbook['Summary'].values)['diesel_usage'])

    def test_kobelco_availability_flags_distinguish_missing_from_true_zero(self):
        source=self.sources['Kobelco Results'][0]
        source.update(telemetry_version=2,fuel_used_last24=0,fuel_used_last24_available=0,operating_hours=0,operating_hours_available=0)
        result=self.report('KOBELCO','fuel')
        self.assertIsNone(result['rows'][0]['fuel_used_last24'])
        self.assertIsNone(result['summary']['diesel_usage'])
        self.assertIsNone(self.report('KOBELCO','hours')['rows'][0]['operating_hours'])
        source['fuel_used_last24_available']=1
        result=self.report('KOBELCO','fuel')
        self.assertEqual(result['rows'][0]['fuel_used_last24'],0)
        self.assertEqual(result['summary']['diesel_usage'],{'litre':0})

    def test_formula_looking_fleet_number_and_filter_export_as_literal_text(self):
        fleet = '=1+1'
        self.sources['MPI Results'][0]['asset'] = fleet
        result = self.report('MPI', 'fleet', fleet_number=fleet)
        self.assertEqual(result['rows'][0]['fleet_number'], fleet)
        workbook = load_workbook(BytesIO(engine.build_export('MPI', 'fleet', filters=dict(fleet_number=fleet))),
                                 data_only=False)
        records = workbook['Records']
        headers = [cell.value for cell in records[1]]
        cell = records.cell(2, headers.index('Fleet Number') + 1)
        self.assertEqual((cell.value, cell.data_type), (fleet, 's'))
        filters = workbook['Filters']
        fleet_cell = next(row[1] for row in filters if row[0].value == 'fleet_number')
        self.assertEqual((fleet_cell.value, fleet_cell.data_type), (fleet, 's'))

    def test_selected_source_permission_denial_matches_dataset_and_export(self):
        def denied(message, *args, **kwargs):
            raise frappe.PermissionError(message)
        with patch.object(frappe, 'has_permission', return_value=False), \
                patch.object(frappe, 'throw', side_effect=denied):
            for call in (lambda: engine.get_dataset('BELL', 'hours'),
                         lambda: engine.build_export('BELL', 'hours')):
                with self.assertRaises(frappe.PermissionError):
                    call()
        self.assertEqual(self.queries, [])

    def test_unreadable_other_sources_are_excluded_from_cards_and_export(self):
        excluded = {'Bell Operating Hours Reading', 'Bell Equipment Fuel Consumption'}
        with patch.object(frappe, 'has_permission', side_effect=lambda doctype, *args: doctype not in excluded):
            result = self.report('BELL', 'fleet')
            self.assertTrue(result['rows'])
            self.assertIsNone(result['summary']['total_hours'])
            self.assertIsNone(result['summary']['diesel_usage'])
            self.assertEqual(result['comparison'], [])
            workbook = load_workbook(BytesIO(engine.build_export('BELL', 'fleet')), data_only=True)
            summary = dict(workbook['Summary'].values)
            self.assertIsNone(summary['total_hours'])
            self.assertIsNone(summary['diesel_usage'])
        self.assertFalse(excluded & {doctype for doctype, _ in self.queries})


if __name__ == '__main__':
    unittest.main()
