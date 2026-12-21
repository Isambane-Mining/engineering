"""Run Month End Industry data and the Dashboard route generator without Frappe."""
from collections import defaultdict
from datetime import date
from pathlib import Path
from types import SimpleNamespace
import ast
from urllib.parse import parse_qs, quote, urlsplit, urlencode
import unittest

BASE = Path(__file__).resolve().parents[1]
MONTH_END = BASE / "engineering/engineering/report/availability_and_utilisation_month_end_report/availability_and_utilisation_month_end_report.py"
DASHBOARD = BASE / "engineering/engineering/page/daily_availability_and_utilization_dashboard/daily_availability_and_utilization_dashboard.py"


def load_fn(path, name, namespace):
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
    return namespace[name]


class MonthEndIndustry(unittest.TestCase):
    def test_exact_bubble_filters(self):
        route = load_fn(DASHBOARD, "month_end_bubble_url", {"urlencode": urlencode, "quote": quote})
        url = route("Kriel Rehabilitation", "2026-12-14", "2026-12-18", "ADT",
                    "Swing/Spare Machines", "Suppliers Assets", "Industry Formula")
        self.assertEqual(urlsplit(url).path, "/app/query-report/Availability%20and%20Utilisation%20Month%20End%20Report")
        self.assertEqual(parse_qs(urlsplit(url).query), {
            "from_date": ["2026-12-14"], "to_date": ["2026-12-18"], "location": ["Kriel Rehabilitation"],
            "asset_category": ["ADT"], "machine_scope": ["Swing/Spare Machines"],
            "asset_ownership": ["Suppliers Assets"], "au_target_filter": ["Industry Formula"],
        })

    def test_month_end_omits_validation_column(self):
        columns = load_fn(MONTH_END, "get_columns", {"_": lambda label: label})()
        fields = [col["fieldname"] for col in columns]
        self.assertNotIn("au_validation_status", fields)
        self.assertIn("avail_percent", fields)
        self.assertIn("util_percent", fields)

    def test_industry_col_shows_only_operational_utilisation(self):
        ns = dict(
            _=lambda x: x,
            get_columns=lambda: [
                {"label": "Avail (%)", "fieldname": "avail_percent", "width": 90},
                {"label": "Util (%)", "fieldname": "util_percent", "width": 90},
            ],
            _month_end_add_planned_reason_column=lambda _: None,
            _month_end_industry_rows=lambda _: [{
                "use_of_availability_percent": 80,
                "util_percent": 66.7,
            }],
        )
        execute = load_fn(MONTH_END, "_execute_month_end_industry", ns)
        columns, rows, note = execute({})
        self.assertEqual([(c["fieldname"], c["label"]) for c in columns], [
            ("avail_percent", "Avail (%)"),
            ("use_of_availability_percent", "Utilisation (%) - Use of Availability"),
        ])
        self.assertEqual(rows[0], {"use_of_availability_percent": 80, "util_percent": 66.7})
        self.assertIsNone(note)

    def test_industry_rows_keep_both_metrics_and_forward_configured_hours(self):
        supply = ([SimpleNamespace(name="asset-1", asset_name="IS001")], {}, {}, [],
                  {("Klipfontein", "Day", "Weekday"): 9})
        config = {"scope": None, "sources": None}
        def validate(filters):
            config["scope"] = filters
            return SimpleNamespace(**filters)
        def rows(filters, *sources):
            config["sources"] = sources
            return ([dict(is_atomic=True, asset_type=category, fleet_number=fleet, site=site)
                     for category, fleet, site in [
                         ("ADT", "IS001", "Klipfontein"), ("Dozer", "D001", "Klipfontein"),
                         ("ADT", "IS999", "Koppie")]], [])
        def total(rows, formula):
            self.assertEqual(formula, "Industry Formula")
            self.assertTrue(all(row["fleet_number"] == "IS001" for row in rows))
            return dict(total_hours=9, effective_working_hours=6, availability_available=7.5,
                        use_of_availability_available=7.5, breakdown_hours=1,
                        planned_maintenance_hours=.5, availability_percent=7.5/9,
                        utilisation_percent=6/9, use_of_availability_percent=6/7.5)
        engine = SimpleNamespace(
            check_access=lambda: None, validate_filters=validate, read_sources=lambda _: supply,
            build_rows=rows, total_row=total, sources=SimpleNamespace(get_spare_swing_assets=lambda *_: []),
            filter_assets_by_scope=lambda *_: [],
        )
        ns = dict(
            _=lambda x: x, frappe=SimpleNamespace(throw=lambda m: self.fail(m)),
            import_module=lambda _: engine, defaultdict=defaultdict, CATEGORY_MAP={}, INDUSTRY_FORMULA="Industry Formula",
            getdate=lambda x: date.fromisoformat(x) if isinstance(x, str) else x, nowdate=lambda: "2026-12-18",
            _month_end_get_filter_value=lambda f, *keys: next((f[k] for k in keys if f.get(k)), None),
            _month_end_industry_reasons=lambda *args: {},
        )
        runner = load_fn(MONTH_END, "_month_end_industry_rows", ns)
        result = runner(dict(location="Klipfontein", from_date="2026-12-14", to_date="2026-12-18",
                             machine_scope="Production Machines", asset_ownership="Suppliers Assets", asset_category="ADT"))
        self.assertEqual(config["sources"], supply)
        self.assertEqual(config["scope"]["asset_ownership"], "Supplier Assets")
        self.assertEqual(config["scope"]["machine_scope"], "Production Machines")
        machine = next(row for row in result if row.get("asset_name"))
        self.assertEqual(machine["work_hrs"], 6)
        self.assertAlmostEqual(machine["util_percent"], 66.6666667)
        self.assertAlmostEqual(machine["use_of_availability_percent"], 80)
        self.assertAlmostEqual(machine["avail_percent"], 83.3333333)


    def test_report_tree_groups_existing_totals_and_machines_without_recalculating(self):
        def total(category, scope, amount):
            return dict(asset_category=category, asset_name="", summary_scope=scope,
                        is_scope_total=1, available_hrs=amount)

        sample = [
            total("Diesel Bowsers", "overall", 5),
            total("Dozer", "overall", 7),
            total("Excavator", "overall", 15),
            total("Excavator", "production", 11),
            total("Excavator", "spare", 4),
            dict(asset_category="Excavator", asset_name="EX02", available_hrs=4, is_spare_swing_unit=1),
            dict(asset_category="Excavator", asset_name="EX01", available_hrs=11),
            total("ADT", "overall", 3),
        ]
        build = load_fn(MONTH_END, "_month_end_report_tree", {"defaultdict": defaultdict,
            "MONTH_END_PRIME_CATEGORIES": ("ADT", "Excavator", "Dozer")})
        rows = build(sample)
        self.assertEqual([row["asset_category"] for row in rows if row["indent"] == 0],
                         ["ADT", "Excavator", "Dozer", "Diesel Bowsers"])
        self.assertEqual([(row.get("summary_scope") or row["asset_name"], row["indent"], row["available_hrs"])
                          for row in rows if row["asset_category"] == "Excavator"],
                         [("overall", 0, 15), ("production", 1, 11), ("EX01", 2, 11),
                          ("spare", 1, 4), ("EX02", 2, 4)])
        self.assertTrue(all("indent" not in row for row in sample))

    def test_report_uses_industry_when_unset_and_preserves_an_explicit_selection(self):
        parsed = ast.parse(MONTH_END.read_text())
        entry = [n for n in parsed.body if isinstance(n, ast.FunctionDef) and n.name == "execute"][-1]
        ns = dict(frappe=SimpleNamespace(_dict=dict), INDUSTRY_FORMULA="Industry Formula",
                  _execute_month_end_industry=lambda f: ([], [{"formula": f["au_target_filter"]}]),
                  _month_end_execute_before_is538_dedupe=lambda f: ([], [{"formula": f["au_target_filter"]}]),
                  _month_end_remove_duplicate_is538=lambda rows: rows, _month_end_report_tree=lambda rows: rows)
        exec(compile(ast.Module(body=[entry], type_ignores=[]), str(MONTH_END), "exec"), ns)
        self.assertEqual(ns["execute"]()[1][0]["formula"], "Industry Formula")
        self.assertEqual(ns["execute"]({"au_target_filter": "85% A & U"})[1][0]["formula"], "85% A & U")


if __name__ == "__main__":
    unittest.main()
