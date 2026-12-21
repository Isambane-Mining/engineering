from unittest import TestCase
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from engineering.engineering.report.engineering_legals_report import fetch_second_table as report


class TestMechanicalServiceReportDrilldown(TestCase):
    def test_queries_current_foreman_field_and_preserves_response_key(self):
        record = {
            "name": "MSR-TEST", "site": "Klipfontein", "asset": "LDV001",
            "service_date": "2026-12-15", "service_interval": "250",
            "plant_man_forman_name": "Sample Foreman", "artisan_fullname": "Sample Artisan",
        }
        with patch.object(report.frappe, "get_all", return_value=[record]) as query:
            rows = report._get_service_msr_rows(site="Klipfontein", asset_category="LDV")

        self.assertEqual(query.call_args.args[0], "Mechanical Service Report")
        self.assertIn("plant_man_forman_name", query.call_args.kwargs["fields"])
        self.assertNotIn("plant_man_name", query.call_args.kwargs["fields"])
        self.assertIn(["site", "=", "Klipfontein"], query.call_args.kwargs["filters"])
        self.assertIn(["asset_category", "=", "LDV"], query.call_args.kwargs["filters"])
        self.assertEqual(rows[0]["plant_man_name"], "Sample Foreman")
        self.assertEqual(rows[0]["artisan_fullname"], "Sample Artisan")
        self.assertEqual(rows[0]["record_url"], "/app/mechanical-service-report/MSR-TEST")
        self.assertEqual(rows[0]["status"], "Service | 250")


    def test_asset_site_lookup_batches_unique_assets_only(self):
        from engineering.engineering.report.engineering_legals_report import engineering_legals_report

        for module in (engineering_legals_report,):
            with self.subTest(module=module.__name__):
                asset = SimpleNamespace(name=MagicMock(), location=MagicMock())
                qb = MagicMock()
                qb.from_.return_value.select.return_value.where.return_value.run.return_value = [
                    {"name": "LDV001", "current_site": "Klipfontein"},
                    {"name": "LDV002", "current_site": "Gwab"},
                ]
                with (
                    patch.object(module, "DocType", return_value=asset),
                    patch.object(module, "_get_asset_site_field", return_value="location"),
                    patch.object(module.frappe, "qb", qb),
                ):
                    site_map = module._get_asset_site_map(["LDV001", "", "LDV001", None, "LDV002"])
                asset.name.isin.assert_called_once_with(["LDV001", "LDV002"])
                self.assertEqual(site_map, {"LDV001": "Klipfontein", "LDV002": "Gwab"})
