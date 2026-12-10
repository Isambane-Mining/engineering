from datetime import datetime
from unittest import TestCase
from unittest.mock import patch

import frappe

from engineering.controllers import pbm
from engineering.engineering.report.hourly_downtime_report import (
    hourly_downtime_report as report,
)
from engineering.engineering.doctype.hourly_downtime_summary import (
    hourly_downtime_summary as summary,
)


class TestHourlyDowntimeAvailability(TestCase):

    @patch.object(report, "get_hour_end")
    def test_excluded_open_adt_remains_visible_but_available(self, mock_end):
        mock_end.return_value = datetime(2026, 12, 9, 4)

        names = ["EX243"] + [
            f"EX{220 + index}" for index in range(1, 16)
        ]

        assets = [
            frappe._dict(
                name=name,
                location="Uitgevallen",
                asset_category="ADT",
                category_group="ADT",
                category_order=1,
                item_name="ADT",
            )
            for name in names
        ]

        records = []

        for index, name in enumerate(names[:5]):
            excluded = index == 0

            records.append(frappe._dict({
                "name": f"PBM-{name}",
                "asset_name": name,
                "location": "Uitgevallen",
                "downtime_type": (
                    "Planned Maintenance" if index == 4
                    else "Breakdown"
                ),
                "exclude_from_au": 1 if excluded else 0,
                "docstatus": 0,
                "breakdown_reason": "Test breakdown",
                "breakdown_start_datetime": "2026-12-09 02:00:00",
                "resolved_datetime": None,
                "open_closed": "Open",
                "modified": "2026-12-09 02:00:00",
            }))

        with patch.object(
            pbm, "get_pbm_records", return_value=records
        ) as shared:
            data = report.get_data(
                {
                    "site": "Uitgevallen",
                    "report_date": "2026-12-09",
                    "hour_slot": "03:00-04:00",
                },
                assets=assets,
            )

        shared.assert_called_once()
        self.assertTrue(shared.call_args.kwargs["include_excluded"])
        self.assertTrue(shared.call_args.kwargs["include_all_types"])
        self.assertTrue(shared.call_args.kwargs["include_all_docstatuses"])

        by_machine = {
            row["plant_no"]: row for row in data
        }

        self.assertEqual(len(data), 16)
        self.assertEqual(
            sum(row["au_unavailable"] for row in data), 4
        )
        self.assertEqual(
            sum(row["status_key"] == "open" for row in data), 5
        )

        self.assertEqual(by_machine["EX243"]["status_key"], "open")
        self.assertTrue(by_machine["EX243"]["exclude_from_au"])
        self.assertFalse(by_machine["EX243"]["au_unavailable"])

        message = summary.build_summary_message(
            site="Uitgevallen",
            report_date="2026-12-09",
            hour_slot="03:00-04:00",
            data=data,
        )

        self.assertIn("Open at Hour End: 5", message)
        self.assertIn("Open but excluded from A&U: 1", message)
        self.assertIn("Available at Hour End: 12", message)
        self.assertIn("Fleet Total: 16", message)


    def test_old_unresolved_eligible_pbm_is_not_dropped(self):
        record = frappe._dict({
            "name": "PBM-OLD",
            "asset_name": "EXOLD",
            "location": "Uitgevallen",
            "downtime_type": "Breakdown",
            "exclude_from_au": 0,
            "docstatus": 0,
            "breakdown_reason": "Historical unresolved breakdown",
            "breakdown_start_datetime": "2026-02-28 23:00:00",
            "resolved_datetime": None,
            "open_closed": "Open",
            "modified": "2026-02-28 23:00:00",
        })

        with patch.object(
            pbm, "get_pbm_records", return_value=[record]
        ) as shared:
            result = report.get_breakdowns_for_hour(
                ["EXOLD"],
                datetime(2026, 12, 9, 3),
                datetime(2026, 12, 9, 4),
                site="Uitgevallen",
                assets=[{"name": "EXOLD"}],
            )

        self.assertTrue(shared.call_args.kwargs["include_all_types"])
        self.assertIn("EXOLD", result)
        self.assertTrue(result["EXOLD"]["_au_unavailable"])


    def test_hourly_adt_average_matches_shared_time_weighted_calculation(self):
        start = datetime(2026, 8, 1, 9)
        end = datetime(2026, 8, 1, 10)

        assets = [
            frappe._dict(
                name=name,
                location="Uitgevallen",
                asset_category="ADT",
                category_group="ADT",
                category_order=1,
                item_name="ADT",
            )
            for name in ("ADT-1", "ADT-2")
        ]

        records = [{
            "name": "PBM-ADT-1",
            "asset_name": "ADT-1",
            "location": "Uitgevallen",
            "downtime_type": "Breakdown",
            "exclude_from_au": 0,
            "docstatus": 0,
            "breakdown_reason": "Test",
            "breakdown_start_datetime": start.replace(minute=45),
            "resolved_datetime": end,
            "open_closed": "Closed",
            "modified": start,
        }]

        with patch.object(report, "get_hour_end", return_value=end), \
             patch.object(report, "now_datetime", return_value=end), \
             patch.object(pbm, "get_pbm_records", return_value=records) as loader:
            data = report.get_data(
                {
                    "site": "Uitgevallen",
                    "report_date": "2026-08-01",
                    "hour_slot": "09:00-10:00",
                },
                assets=assets,
            )

        loader.assert_called_once()
        self.assertEqual(len(data), 2)

        for row in data:
            self.assertTrue(row["adt_availability_verified"])
            self.assertEqual(row["adt_fleet_total"], 2)
            self.assertAlmostEqual(row["adt_average_available"], 1.75)

        message = summary.build_summary_message(
            "Uitgevallen", "2026-08-01", "09:00-10:00", data
        )
        self.assertIn(
            "Average ADTs Available During Hour: 1.75 / 2",
            message,
        )
