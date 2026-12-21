"""AU24 shift caps, weighted totals, source preservation and Isambane regressions."""
import importlib
import json
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

MODULE = 'engineering.engineering.report.availability_and_utilisation_engine_(24).availability_and_utilisation_engine_(24)'
ROOT = Path(__file__).resolve().parents[1]


class Engine24Tests(unittest.TestCase):
    def test_machine_scope_classification(self):
        from types import SimpleNamespace
        module = importlib.import_module(MODULE)
        filter_assets_by_scope = module.filter_assets_by_scope

        assets = [
            SimpleNamespace(name="ASSET-001", asset_name="ADT001"),
            SimpleNamespace(name="ASSET-002", asset_name="ADT002"),
            SimpleNamespace(name="ASSET-003", asset_name="ADT003"),
        ]
        spares = {"ASSET-002", "ADT003"}

        self.assertEqual(
            len(filter_assets_by_scope(assets, spares, "All Machines")), 3
        )
        self.assertEqual(
            [a.asset_name for a in filter_assets_by_scope(assets, spares, "Production Machines")],
            ["ADT001"],
        )
        self.assertEqual(
            [a.asset_name for a in filter_assets_by_scope(assets, spares, "Spare Machines")],
            ["ADT002", "ADT003"],
        )

    def test_exclude_assets_matches_document_name_or_fleet_number(self):
        from types import SimpleNamespace
        module = importlib.import_module(MODULE)

        assets = [
            SimpleNamespace(name="DOC-001", asset_name=" IS313 "),
            SimpleNamespace(name="IS558", asset_name="IS558"),
            SimpleNamespace(name="DOC-003", asset_name="EX227"),
            SimpleNamespace(name="DOC-004", asset_name="IS314"),
        ]

        remaining = module.filter_assets_by_exclusion(
            assets, ["IS313", " IS558 ", "EX227"]
        )

        self.assertEqual(
            [asset.name for asset in remaining],
            ["DOC-004"],
        )
        self.assertEqual(
            module.filter_assets_by_exclusion(assets, []),
            assets,
        )

    def test_industry_shift_level_calculations_and_weighted_totals(self):
        c = importlib.import_module(MODULE)

        day = c.calculate_shift(
            working=9,
            breakdown=2,
            planned_maintenance=1,
        )
        night = c.calculate_shift(
            working=7,
            breakdown=1,
            planned_maintenance=0,
        )

        self.assertEqual(day["total_hours"], 12)
        self.assertEqual(day["availability_available"], 9)
        self.assertEqual(day["use_of_availability_available"], 9)
        self.assertEqual(day["utilisation_available"], 12)
        self.assertAlmostEqual(day["availability_percent"], .75)
        self.assertAlmostEqual(day["use_of_availability_percent"], 1)
        self.assertAlmostEqual(day["utilisation_percent"], .75)

        self.assertEqual(night["total_hours"], 12)
        self.assertEqual(night["availability_available"], 11)
        self.assertEqual(night["use_of_availability_available"], 11)
        self.assertEqual(night["utilisation_available"], 12)
        self.assertAlmostEqual(night["availability_percent"], 11 / 12)
        self.assertAlmostEqual(night["use_of_availability_percent"], 7 / 11)
        self.assertAlmostEqual(night["utilisation_percent"], 7 / 12)

        total = c.total_row([day, night])
        self.assertEqual(total["total_hours"], 24)
        self.assertEqual(total["working_hours"], 16)
        self.assertEqual(total["availability_available"], 20)
        self.assertEqual(total["use_of_availability_available"], 20)
        self.assertEqual(total["utilisation_available"], 24)
        self.assertAlmostEqual(total["availability_percent"], 20 / 24)
        self.assertAlmostEqual(total["use_of_availability_percent"], 16 / 20)
        self.assertAlmostEqual(total["utilisation_percent"], 16 / 24)

    def test_industry_shift_overrun_and_negative_availability(self):
        c = importlib.import_module(MODULE)

        overrun = c.calculate_shift(
            working=13,
            breakdown=0,
            planned_maintenance=0,
        )
        self.assertEqual(overrun["utilisation_percent"], 1)
        self.assertTrue(overrun["utilisation_inconsistent"])
        self.assertTrue(overrun["use_of_availability_inconsistent"])

        overdrawn = c.calculate_shift(
            working=0,
            breakdown=13,
            planned_maintenance=0,
        )
        self.assertEqual(overdrawn["availability_available"], -1)
        self.assertAlmostEqual(overdrawn["availability_percent"], -1 / 12)
        self.assertIsNone(overdrawn["use_of_availability_percent"])

    def test_approved_saturday_use_of_availability_uses_configured_hours_only(self):
        c = importlib.import_module(MODULE)
        day = c.calculate_shift(working=4, breakdown=2, planned_maintenance=1,
                                shift_hours=12, use_calculation_hours=9)
        self.assertEqual(day["total_hours"], 12)
        self.assertEqual(day["availability_available"], 9)
        self.assertAlmostEqual(day["availability_percent"], 9 / 12)
        self.assertEqual(day["use_of_availability_available"], 6)
        self.assertAlmostEqual(day["use_of_availability_percent"], 4 / 6)

        fully_down = c.calculate_shift(working=1, breakdown=9, shift_hours=12,
                                       use_calculation_hours=9)
        self.assertEqual(fully_down["use_of_availability_available"], 0)
        self.assertIsNone(fully_down["use_of_availability_percent"])
        self.assertEqual(fully_down["availability_available"], 3)
        total = c.total_row([day, fully_down])
        self.assertEqual(total["working_hours"], 5)
        self.assertAlmostEqual(total["use_of_availability_percent"], 4 / 6)

    def test_industry_use_availability_denominator_does_not_expand_to_working_hours(self):
        c = importlib.import_module(MODULE)

        result = c.calculate_shift(
            working=11,
            breakdown=2,
            planned_maintenance=1,
        )

        self.assertEqual(result["availability_available"], 9)
        self.assertEqual(result["use_of_availability_available"], 9)
        self.assertAlmostEqual(result["use_of_availability_percent"], 11 / 9)
        self.assertTrue(result["use_of_availability_inconsistent"])

        total = c.total_row([result])
        self.assertEqual(total["availability_available"], 9)
        self.assertEqual(total["use_of_availability_available"], 9)
        self.assertAlmostEqual(total["use_of_availability_percent"], 11 / 9)

    def test_extreme_recorded_hours_are_preserved_but_calculations_are_capped(self):
        c = importlib.import_module(MODULE)
        row = c.calculate_shift(working=33163, breakdown=2, planned_maintenance=1)
        self.assertEqual(row['working_hours'], 33163)
        self.assertEqual(row['effective_working_hours'], 12)
        self.assertEqual(row['availability_available'], 9)
        self.assertEqual(row['availability_percent'], .75)
        self.assertEqual(row['use_of_availability_available'], 9)
        self.assertAlmostEqual(row['use_of_availability_percent'], 12 / 9)
        self.assertEqual(row['utilisation_percent'], 1)
        self.assertTrue(row['working_hours_anomaly'])

    def test_capped_day_night_and_weighted_tree_totals_warn_only_on_shifts(self):
        c = importlib.import_module(MODULE)
        atoms = []
        for day, shift, work, bd in [('2026-12-01', 'Day', 33163, 3),
                                     ('2026-12-01', 'Night', 20, 0),
                                     ('2026-12-02', 'Day', 6, 2)]:
            row = c.calculate_shift(working=work, breakdown=bd)
            row.update(asset_type='ADT', site='LAB', fleet_number='IS01',
                       shift_date=day, shift=shift, is_atomic=True)
            atoms.append(row)
        daily = c.total_row(atoms[:2])
        self.assertEqual(daily['working_hours'], 24)
        self.assertEqual(daily['effective_working_hours'], 24)
        tree = c.build_report_tree(atoms)
        for row in tree:
            if not row.get('is_atomic'):
                self.assertEqual(row['working_hours'], row['effective_working_hours'])
                self.assertFalse(row.get('working_hours_anomaly'))
                self.assertFalse(row.get('use_of_availability_inconsistent'))
                self.assertFalse(row.get('utilisation_inconsistent'))
        total = tree[-1]
        self.assertEqual(total['effective_working_hours'], 30)
        self.assertEqual(total['working_hours'], 30)
        self.assertEqual(total['use_of_availability_available'], 31)
        self.assertAlmostEqual(total['use_of_availability_percent'], 30 / 31)
        self.assertAlmostEqual(total['utilisation_percent'], 30 / 36)
        normal = atoms[-1]
        self.assertEqual(normal['effective_working_hours'], 6)
        self.assertFalse(normal['working_hours_anomaly'])
        self.assertEqual(normal['use_of_availability_percent'], .6)

    def test_scheduled_eight_hour_shift_caps_at_eight(self):
        c = importlib.import_module(MODULE)
        row = c.calculate_shift(working=10, shift_hours=8)
        self.assertEqual(row['effective_working_hours'], 8)
        self.assertEqual(row['total_hours'], 8)
        self.assertEqual(row['utilisation_percent'], 1)

    def test_source_meter_readings_remain_unchanged(self):
        import copy
        import frappe
        c = importlib.import_module(MODULE)
        f = frappe._dict(from_date=date(2026, 12, 1), to_date=date(2026, 12, 1),
                         formula='Industry Formula')
        asset = frappe._dict(name='IS01', asset_name='IS01', location='LAB', asset_category='ADT')
        preuse = {('LAB', '2026-12-01', 'Day', 'IS01'):
                  dict(eng_hrs_start=100, eng_hrs_end=33263)}
        original = copy.deepcopy(preuse)
        with patch.object(c, '_', side_effect=lambda text: text), \
                patch.object(c, 'now_datetime', return_value=datetime(2026, 12, 8)):
            tree, warnings = c.build_rows(f, [asset],
                {('LAB', '2026-12-01'): dict(shift_system='2x12Hour', shift_day_hours=9, shift_night_hours=9)}, preuse, [])
        self.assertEqual(preuse, original)
        day = next(row for row in tree if row.get('is_atomic') and row['shift'] == 'Day')
        self.assertEqual(day['working_hours'], 33163)
        self.assertTrue(day['working_hours_anomaly'])
        self.assertEqual(tree[-1]['working_hours'], 12)
        self.assertEqual(tree[-1]['effective_working_hours'], 12)
        self.assertTrue(warnings)

    def test_breakdown_columns_follow_the_full_shift_and_machine(self):
        import frappe
        c = importlib.import_module(MODULE)
        day = date(2026, 12, 1)
        asset = frappe._dict(name='DOC-01', asset_name='IS01', location='LAB', asset_category='ADT')
        f = frappe._dict(from_date=day, to_date=day, formula='Industry Formula')
        days = {('LAB', str(day)): dict(shift_system='2x12Hour', shift_day_hours=9, shift_night_hours=9)}

        def pbm(site, machine, kind, start, end, reason, classification):
            return frappe._dict(location=site, asset_name=machine, downtime_type=kind,
                breakdown_start_datetime=datetime(2026, 12, 1, start),
                resolved_datetime=datetime(2026, 12, 1, end) if end else None,
                breakdown_reason=reason, failure_classification=classification)

        records = [
            pbm('LAB', 'IS01', 'Breakdown', 17, None, 'Hose burst', 'Hydraulic'),
            pbm('LAB', 'DOC-01', 'Breakdown', 9, 11, 'Oil leak', 'Hydraulic'),
            pbm('LAB', 'IS01', 'Breakdown', 8, 10, '', 'Electrical'),
            pbm('LAB', 'IS01', 'Planned Maintenance', 11, 12, 'Servicing', 'Ignore class'),
            pbm('OTHER', 'IS01', 'Breakdown', 10, 11, 'Wrong site', 'Ignore class'),
            pbm('LAB', 'IS02', 'Breakdown', 10, 11, 'Wrong machine', 'Ignore class'),
        ]
        with patch.object(c, '_', side_effect=lambda text: text), \
                patch.object(c, 'now_datetime', return_value=datetime(2026, 12, 2, 6)):
            tree, _ = c.build_rows(f, [asset], days, {}, records,
                                   {('LAB', 'Day', 'Weekday'): 10, ('LAB', 'Night', 'Weekday'): 12})
            filtered = c.build_report_tree([r for r in tree if r.get('is_atomic') and r['shift'] == 'Day'])
        rows = {r['asset']: r for r in tree if not r.get('is_total_row')}
        self.assertEqual(rows['Day']['breakdown_reason'], 'Oil leak | Hose burst')
        self.assertEqual(rows['Day']['breakdown_classification'], 'Electrical | Hydraulic')
        self.assertEqual(rows['Night']['breakdown_reason'], 'Hose burst')
        self.assertEqual(rows['Night']['breakdown_classification'], 'Hydraulic')
        self.assertEqual(rows['IS01']['breakdown_reason'], 'Oil leak | Hose burst')
        self.assertEqual(rows['IS01']['breakdown_classification'], 'Electrical | Hydraulic')
        self.assertEqual(next(r for r in filtered if r['asset'] == 'IS01')['breakdown_reason'], 'Oil leak | Hose burst')
        self.assertEqual(rows['Day']['breakdown_hours'], 4)
        self.assertEqual(rows['Day']['use_of_availability_available'], 6)
        self.assertEqual(rows['Night']['breakdown_hours'], 12)
        self.assertNotIn('breakdown_reason', tree[-1])

    def test_isambane_breakdown_columns_use_a_permission_filtered_query_and_real_shift_overlap(self):
        import frappe
        c = importlib.import_module(MODULE)
        day = date(2026, 12, 1)
        filters = frappe._dict(from_date=day, to_date=day, formula='Isambane Formula',
            isambane_basis='100% A & U', asset_ownership='All Assets', companies=[])
        asset = frappe._dict(name='DOC1', asset_name='IS01', location='LAB', asset_category='ADT')
        days = {('LAB', str(day)): dict(shift_system='3x8hour')}
        old_rows = [dict(required_hours=8, work_hours=6, breakdown_hours=2,
            pbm_total_downtime=2, planned_maintenance_hours=0, asset_category='ADT',
            asset_name='IS01', location='LAB', shift_date=day, shift=shift, indent=3,
            invalid_pre_use=shift == 'Afternoon')
            for shift in ('Morning', 'Afternoon')]
        records = [frappe._dict(location='LAB', asset_name='DOC1', downtime_type='Breakdown',
            breakdown_start_datetime='2026-12-01 12:00:00', resolved_datetime='2026-12-01 14:00:00',
            breakdown_reason='Starter failure', failure_classification='Electrical')]
        with patch.object(c, '_', side_effect=lambda value: value), \
                patch.object(c, 'now_datetime', return_value=datetime(2026, 12, 2)), \
                patch.object(c, 'read_assets', return_value=([asset], days)), \
                patch.object(c.sources, 'get_data', return_value=old_rows), \
                patch.object(c.frappe, 'get_list', return_value=records) as query:
            tree, warnings = c.build_isambane_rows(filters)
        rows = {r['asset']: r for r in tree if r.get('is_atomic')}
        self.assertEqual(rows['Morning']['breakdown_reason'], 'Starter failure')
        self.assertEqual(rows['Morning']['breakdown_classification'], 'Electrical')
        self.assertFalse(rows['Afternoon'].get('breakdown_reason'))
        self.assertEqual(rows['Morning']['breakdown_hours'], 2)
        query.assert_called_once()
        self.assertEqual(query.call_args.args[0], 'Plant Breakdown or Maintenance')
        self.assertEqual(query.call_args.kwargs['filters']['downtime_type'], 'Breakdown')
        self.assertEqual(query.call_args.kwargs['filters']['location'], ['in', ['LAB']])
        self.assertIn('failure_classification', query.call_args.kwargs['fields'])
        self.assertEqual(tree[-1]['working_hours'], 6)
        self.assertTrue(warnings)

    def test_both_formula_column_sets_include_breakdown_descriptions(self):
        c = importlib.import_module(MODULE)
        with patch.object(c, '_', side_effect=lambda value: value):
            for formula in c.FORMULAS:
                columns = {col['fieldname']: col['label'] for col in c.get_columns(formula)}
                self.assertEqual(columns['breakdown_reason'], 'Breakdown Reason')
                self.assertEqual(columns['breakdown_classification'], 'Breakdown Classification')

    def test_industry_mpp_and_site_configured_hours(self):
        import frappe
        c = importlib.import_module(MODULE)
        configs = {('Koppie', 'Day', 'Saturday'): 9,
                   ('Koppie', 'Night', 'Saturday'): 8}
        f = frappe._dict(from_date=date(2026, 12, 18), to_date=date(2026, 12, 20),
                         formula='Industry Formula')
        asset = frappe._dict(name='IS01', asset_name='IS01', location='Koppie', asset_category='ADT')
        days = {('Koppie', '2026-12-18'): dict(shift_system='2x12Hour', shift_day_hours=9, shift_night_hours=9),
                ('Koppie', '2026-12-19'): dict(shift_system='2x12Hour', shift_day_hours=7, shift_night_hours=6),
                ('Koppie', '2026-12-20'): dict(shift_system='2x12Hour', shift_day_hours=0, shift_night_hours=0)}
        preuse = {('Koppie', '2026-12-19', 'Day', 'IS01'): dict(eng_hrs_start=100, eng_hrs_end=107),
                  ('Koppie', '2026-12-20', 'Day', 'IS01'): dict(eng_hrs_start=107, eng_hrs_end=110)}
        pbm = [frappe._dict(location='Koppie', asset_name='IS01', downtime_type='Breakdown',
                           breakdown_start_datetime=datetime(2026, 12, 19, 14),
                           resolved_datetime=datetime(2026, 12, 19, 17))]
        with patch.object(c, '_', side_effect=lambda text: text), \
                patch.object(c, 'now_datetime', return_value=datetime(2026, 12, 21)):
            tree, warnings = c.build_rows(f, [asset], days, preuse, pbm, configs)
        atoms = {(row['shift_date'], row['shift']): row for row in tree if row.get('is_atomic')}
        self.assertEqual(len(atoms), 4)
        day = atoms[('2026-12-19', 'Day')]
        self.assertEqual(day['total_hours'], 12)
        self.assertEqual(day['breakdown_hours'], 3)
        self.assertEqual(day['availability_available'], 9)
        self.assertEqual(day['use_of_availability_available'], 8)
        self.assertAlmostEqual(day['use_of_availability_percent'], 7 / 8)
        self.assertEqual(atoms[('2026-12-19', 'Night')]['total_hours'], 12)
        self.assertEqual(atoms[('2026-12-19', 'Night')]['use_of_availability_available'], 8)
        self.assertEqual(tree[-1]['total_hours'], 48)
        self.assertEqual(tree[-1]['working_hours'], 7)
        self.assertAlmostEqual(tree[-1]['utilisation_percent'], 7 / 41)

    def test_zero_planned_shift_and_site_specific_fallback(self):
        c = importlib.import_module(MODULE)
        day = date(2026, 12, 20)
        cfg = {('Koppie', 'Day', 'Sunday'): 8}
        self.assertEqual(c.industry_shift_hours(dict(shift_day_hours=0), 'Koppie', day, 'Day', 12, cfg), 0)
        self.assertEqual(c.industry_shift_hours(dict(shift_day_hours=6), 'Koppie', day, 'Day', 12, cfg), 8)
        self.assertEqual(c.industry_shift_hours(dict(shift_day_hours=6), 'Other', day, 'Day', 12, cfg), 12)

    def test_industry_all_machine_idle_spare_shifts_excluded_from_use_of_availability(self):
        import frappe
        c = importlib.import_module(MODULE)
        f = frappe._dict(from_date=date(2026, 12, 18), to_date=date(2026, 12, 19),
                         formula='Industry Formula', machine_scope='All Machines')
        assets = [frappe._dict(name=name, asset_name=fleet, location='Koppie', asset_category='ADT')
                  for name, fleet in [('ASSET-SPARE', 'IS01'), ('ASSET-PROD', 'IS02')]]
        days = {('Koppie', str(day)): dict(shift_system='2x12Hour', shift_day_hours=9,
                    shift_night_hours=9, spare_assets={'ASSET-SPARE'})
                for day in [f.from_date, f.to_date]}
        preuse = {('Koppie', '2026-12-18', 'Day', 'IS01'): dict(eng_hrs_start=100, eng_hrs_end=107),
                  ('Koppie', '2026-12-19', 'Day', 'IS01'): dict(eng_hrs_start=107, eng_hrs_end=107),
                  ('Koppie', '2026-12-19', 'Night', 'IS02'): dict(eng_hrs_start=100, eng_hrs_end=106)}
        pbm = [frappe._dict(location='Koppie', asset_name='IS01', downtime_type='Breakdown',
                           breakdown_start_datetime=datetime(2026, 12, 19, 6),
                           resolved_datetime=datetime(2026, 12, 19, 8))]
        with patch.object(c, '_', side_effect=lambda text: text), \
                patch.object(c, 'now_datetime', return_value=datetime(2026, 12, 21)):
            tree, warnings = c.build_rows(f, assets, days, preuse, pbm)
            scopes = {(row["fleet_number"], row["shift_date"]): row["is_spare_swing_unit"]
                      for row in tree if row.get("indent") == 2}
            self.assertEqual(scopes, {("IS01", "2026-12-18"): True, ("IS01", "2026-12-19"): True,
                                      ("IS02", "2026-12-18"): False, ("IS02", "2026-12-19"): False})
            atoms = [row for row in tree if row.get('is_atomic')]
            idle = [row for row in atoms if row['fleet_number']=='IS01' and row['shift_date']=='2026-12-19']
            active = [row for row in atoms if row['fleet_number']=='IS01' and row['shift_date']=='2026-12-18']
            self.assertEqual(len(idle), 2)
            self.assertTrue(all(row['utilisation_excluded'] for row in idle))
            self.assertTrue(all(row['utilisation_percent'] is None for row in idle))
            self.assertTrue(all(row['utilisation_available'] == 12 for row in active))
            self.assertEqual(tree[-1]['total_hours'], 96)
            self.assertEqual(tree[-1]['availability_available'], 94)
            self.assertEqual(tree[-1]['use_of_availability_available'], 60)
            self.assertAlmostEqual(tree[-1]['use_of_availability_percent'], 13 / 60)
            self.assertTrue(all(row['use_of_availability_available'] == 0 for row in idle))
            self.assertTrue(all(row['use_of_availability_percent'] is None for row in idle))
            day = next(row for row in active if row["shift"] == "Day")
            night = next(row for row in active if row["shift"] == "Night")
            self.assertAlmostEqual(day["use_of_availability_percent"], 7 / 12)
            self.assertIsNone(night["use_of_availability_percent"])
            self.assertEqual(night["use_of_availability_available"], 0)
            self.assertTrue(night["use_of_availability_excluded"])
            self.assertFalse(night.get("utilisation_excluded"))
            self.assertEqual(night["availability_percent"], 1)
            self.assertEqual(sum(row['use_of_availability_available'] for row in active), 12)
            idle_production = [row for row in atoms if row['fleet_number'] == 'IS02' and not row['working_hours']]
            self.assertTrue(all(row['use_of_availability_percent'] == 0 for row in idle_production))
            self.assertTrue(all(row['use_of_availability_available'] == 12 for row in idle_production))
            self.assertEqual(tree[-1]['utilisation_available'], 72)
            self.assertAlmostEqual(tree[-1]['utilisation_percent'], 13 / 72)
            self.assertAlmostEqual(tree[-1]['availability_percent'], 94 / 96)
            filtered = c.build_report_tree(idle)
            self.assertEqual(filtered[-1]['total_hours'], 24)
            self.assertIsNone(filtered[-1]['utilisation_percent'])
            self.assertIsNone(filtered[-1]['use_of_availability_percent'])
            self.assertEqual(filtered[-1]['availability_available'], 22)
            self.assertTrue(filtered[-1]['utilisation_excluded'])

            f.machine_scope = 'Spare Machines'
            spare_tree, _ = c.build_rows(f, assets[:1], days, preuse, pbm)
            self.assertEqual(spare_tree[-1]['utilisation_available'], 48)
            self.assertAlmostEqual(spare_tree[-1]['utilisation_percent'], 7 / 48)
            self.assertAlmostEqual(spare_tree[-1]['use_of_availability_percent'], 7 / 46)

    def test_industry_all_machine_spare_classification_is_site_and_plan_specific(self):
        import frappe
        c = importlib.import_module(MODULE)
        plans = [frappe._dict(name='first', location='Koppie'),
                 frappe._dict(name='next', location='Koppie'),
                 frappe._dict(name='other', location='Other')]
        maps = {('Koppie', '2026-12-18'): dict(shift_system='2x12Hour'),
                ('Koppie', '2026-12-19'): dict(shift_system='2x12Hour'),
                ('Other', '2026-12-18'): dict(shift_system='2x12Hour')}
        with patch.object(c.sources, 'build_planning_map', side_effect=[{k:v} for k,v in maps.items()]), \
                patch.object(c.sources, 'get_spare_swing_assets', side_effect=[{'IS01'}, set(), {'IS02'}]) as lookup:
            days = c.build_industry_planning_map(plans, date(2026,12,18), date(2026,12,19))
        self.assertEqual(days[('Koppie','2026-12-18')]['spare_assets'], {'IS01'})
        self.assertEqual(days[('Koppie','2026-12-19')]['spare_assets'], set())
        self.assertEqual(days[('Other','2026-12-18')]['spare_assets'], {'IS02'})
        self.assertEqual([call.kwargs['planning_names'] for call in lookup.call_args_list],
                         [['first'], ['next'], ['other']])

    def test_spare_lookup_exact_mpp_constraint_is_opt_in(self):
        c = importlib.import_module(MODULE)
        engine = c.sources
        with patch.object(engine, 'frappe') as frappe_mock:
            db = frappe_mock.db
            db.sql.return_value = []
            self.assertEqual(engine.get_spare_swing_assets(date(2026,12,18),
                date(2026,12,19), ['Koppie'], planning_names=['MPP-1']), set())
            self.assertEqual(db.sql.call_count, 3)
            for call in db.sql.call_args_list:
                sql, params = call.args
                self.assertIn("mpp.name IN %(planning_names)s", sql)
                self.assertEqual(params['planning_names'], ('MPP-1',))
            db.sql.reset_mock()
            engine.get_spare_swing_assets(date(2026,12,18), date(2026,12,19), ['Koppie'])
            for call in db.sql.call_args_list:
                self.assertNotIn("mpp.name IN %(planning_names)s", call.args[0])

    def test_isambane_weighted_tree_and_basis_remain_original_engine_results(self):
        c = importlib.import_module(MODULE)
        engine = c.sources
        shifts = []
        for shift, work in [('Day', 11), ('Night', 7)]:
            row = dict(required_hours=12, work_hours=work, pbm_total_downtime=1,
                       breakdown_hours=1, planned_maintenance_hours=0,
                       asset_category='ADT', asset_name='IS01', location='LAB',
                       shift_date='2026-12-01', shift=shift, indent=3)
            engine.calculate_availability_values(row)
            row['availability_percentage'] = row['availability_available_hours'] / 12 * 100
            row['utilisation_percentage'] = work / row['utilisation_available_hours'] * 100
            shifts.append(row)
        for basis, multiplier in [('100% A & U', 1), ('85% A & U', .85)]:
            atoms = []
            for source in shifts:
                row = dict(source)
                engine.apply_au_percentage_basis([row], basis)
                atom = c.engine_values(row)
                atom.update(engine_shift=dict(row, is_spare_swing_unit=1), asset_type='ADT', fleet_number='IS01',
                            site='LAB', shift_date='2026-12-01', shift=row['shift'], is_atomic=True)
                atoms.append(atom)
            tree = c.build_report_tree(atoms, 'Isambane Formula', basis)
            self.assertIs(next(row for row in tree if row["indent"] == 2)["is_spare_swing_unit"], True)
            total = tree[-1]
            self.assertEqual(total['working_hours'], 18)
            self.assertEqual(total['availability_available'], 22)
            self.assertAlmostEqual(total['availability_percent'], round(22 / 24 * 100 * multiplier, 3) / 100)
            self.assertAlmostEqual(total['utilisation_percent'], round(18 / 22 * 100 * multiplier, 3) / 100)

    def test_isambane_original_engine_formula_and_ratios(self):
        c = importlib.import_module(MODULE)
        from engineering.engineering.report.availability_and_utilisation_engine import availability_and_utilisation_engine as engine
        # Actual canonical formula used by the Isambane report path, not a copy.
        row = dict(required_hours=18, work_hours=12, pbm_total_downtime=4)
        engine.calculate_availability_values(row)
        self.assertEqual(row['availability_available_hours'], 14)
        self.assertEqual(row['utilisation_available_hours'], 14)
        self.assertAlmostEqual(c.ratio(row['availability_available_hours'], 18), 14 / 18)
        self.assertAlmostEqual(c.ratio(12, row['utilisation_available_hours']), 12 / 14)
        self.assertEqual(c.TARGETS['Isambane Formula'], (.85, .85))
        print('Isambane example: R=18; PBM=4; W=12; A/U hours=14; A ratio=0.7777777778; U ratio=0.8571428571')


class MetadataTests(unittest.TestCase):
    def test_original_startup_fatigue_metadata(self):
        doc = json.loads((ROOT / 'engineering/engineering/doctype/startup_and_fatigue_spesification/startup_and_fatigue_spesification.json').read_text())
        fields = {f['fieldname']: f for f in doc['fields']}

        self.assertEqual(fields['shift']['options'].splitlines(), ['Day', 'Night'])
        self.assertEqual(fields['day_type']['options'].splitlines(), ['Weekday', 'Saturday', 'Sunday'])

        for key in ('site', 'shift', 'day_type', 'startup_start', 'startup_end', 'fatigue_start', 'fatigue_end'):
            self.assertIn(key, fields)

        self.assertFalse((ROOT / 'engineering/engineering/doctype/site_specific_startup_and_fatigue').exists())

    def test_report_is_resolvable_by_frappe_exact_name(self):
        # Frappe scrub retains parentheses; do not silently use a different title.
        package = 'engineering.engineering.report.availability_and_utilisation_engine_(24).availability_and_utilisation_engine_(24)'
        module = importlib.import_module(package)
        self.assertTrue(callable(module.execute))



if __name__ == '__main__':
    unittest.main()
