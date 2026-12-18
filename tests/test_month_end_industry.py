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

    def test_operational_utilisation_is_first_and_diagnostic_stays_separate(self):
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
            ("util_percent", "Scheduled-Hours Utilisation (%)"),
        ])
        self.assertEqual(rows[0], {"use_of_availability_percent": 80, "util_percent": 66.7})
        self.assertIn("diagnostic", note)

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


if __name__ == "__main__":
    unittest.main()
