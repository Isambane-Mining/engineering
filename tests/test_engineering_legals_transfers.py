from datetime import date, datetime
from unittest import TestCase

from engineering.controllers import engineering_legals_transfers as transfers


class TestEngineeringLegalsTransfer(TestCase):
    def setUp(self):
        self.source = "Klipfontein"
        self.target = "Gwab"
        self.history = {
            "timeline": [(None, self.source), (datetime(2026, 12, 15, 10), self.target)],
            "worked": [],
            "breakdowns": [],
        }
        self.document = {
            "name": "EL-1", "site": self.source, "sections": "Brake Test",
            "fleet_number": "LDV001", "vehicle_type": "TMM",
            "start_date": date(2026, 12, 1), "expiry_date": date(2026, 12, 30),
        }

    def current(self, day, docs=None, with_policy=lambda row, site, day: True):
        rows = transfers.current_documents(
            [self.document] if docs is None else docs, {"LDV001": self.history},
            day, transfer_allowed=with_policy,
        )
        self.assertEqual(len(rows), 1)
        return rows[0]

    def test_transfer_day_has_only_new_owner_and_original_countdown(self):
        row = self.current(date(2026, 12, 15))
        self.assertEqual(row["responsible_site"], self.target)
        self.assertEqual(row["carried_from"], self.source)
        self.assertEqual(row["expiry_date"], date(2026, 12, 30))
        self.assertEqual(self.document["site"], self.source)
        self.assertEqual(self.current(date(2026, 12, 14))["responsible_site"], self.source)

    def test_new_site_renewal_supersedes_but_does_not_modify_old_record(self):
        new = dict(self.document, name="EL-NEW", site=self.target,
                   start_date=date(2026, 12, 16), expiry_date=date(2027, 1, 16))
        row = self.current(date(2026, 12, 20), [new, self.document])
        self.assertEqual(row["name"], "EL-NEW")
        self.assertFalse(row["carried_from"])
        self.assertEqual(self.document["expiry_date"], date(2026, 12, 30))

    def test_future_document_is_not_used(self):
        new = dict(self.document, name="EL-FUTURE", site=self.target,
                   start_date=date(2026, 12, 16), expiry_date=date(2027, 1, 16))
        self.assertEqual(self.current(date(2026, 12, 15), [new, self.document])["name"], "EL-1")

    def test_flag_overdue_only_if_document_expired_under_new_sites_responsibility(self):
        self.assertFalse(self.current(date(2026, 12, 31))["transfer_review"])
        self.document["expiry_date"] = date(2026, 12, 12)
        row = self.current(date(2026, 12, 16))
        self.assertTrue(row["transfer_review"])
        self.assertFalse(row["carried_from"])
        self.assertEqual(row["responsible_site"], self.target)

    def test_expiry_date_is_inclusive_and_same_day_transfer_inherits_it(self):
        self.document["expiry_date"] = date(2026, 12, 15)
        row = self.current(date(2026, 12, 15))
        self.assertEqual(row["carried_from"], self.source)
        self.assertFalse(self.current(date(2026, 12, 16))["transfer_review"])

    def test_site_specific_or_ambiguous_document_is_not_counted_as_covered(self):
        row = self.current(date(2026, 12, 15), with_policy=lambda *args: False)
        self.assertTrue(row["transfer_review"])
        self.assertFalse(row["carried_from"])
        self.document["site"] = None
        self.assertTrue(self.current(date(2026, 12, 15))["transfer_review"])

    def test_late_movement_does_not_erase_prior_work_or_revert_after_the_shift(self):
        self.history["timeline"][1] = (datetime(2026, 12, 17, 10), self.target)
        self.history["worked"] = [(datetime(2026, 12, 15, 6), datetime(2026, 12, 15, 18), self.target)]
        self.assertEqual(self.current(date(2026, 12, 16))["responsible_site"], self.target)

    def test_expiry_with_intermediate_site_and_later_second_transfer_is_not_reassigned(self):
        self.history["timeline"].append((datetime(2026, 12, 31, 9), "Uitgevallen"))
        row = self.current(date(2027, 1, 1))
        self.assertEqual(row["responsible_site"], "Uitgevallen")
        self.assertTrue(row["transfer_review"])

    def test_matching_document_does_not_reset_expiry_to_a_new_calendar_month(self):
        self.document["expiry_date"] = date(2027, 1, 3)
        row = self.current(date(2027, 1, 1))
        self.assertEqual(row["expiry_date"], date(2027, 1, 3))
        self.assertEqual(row["carried_from"], self.source)

    def test_recorded_movement_target_beats_a_manual_location_for_legals_only(self):
        from engineering.controllers.asset_site_history import site_timeline

        when = datetime(2026, 12, 15, 10)
        moves = [(when, self.source, self.target)]
        self.assertEqual(site_timeline(moves, "Manual override")[-1][1], "Manual override")
        timeline = site_timeline(moves, "Manual override", recorded_movement_targets=True)
        self.assertEqual(timeline[-1][1], self.target)

    def test_site_specific_documents_and_legacy_site_certificates_require_review(self):
        from unittest.mock import patch

        with patch.object(transfers.rules, "load_configuration", return_value=None):
            allowed = transfers.carryover_policy()
            day = date(2026, 12, 15)
            self.assertTrue(allowed(self.document, self.target, day))
            nonportable = dict(self.document, expiry_rule_snapshot='{"source":"Site Configuration"}')
            self.assertFalse(allowed(nonportable, self.target, day))
            self.assertFalse(allowed(dict(self.document, sections="Earth Leakage Testing"), self.target, day))
            self.assertFalse(allowed(dict(self.document, expiry_rule_snapshot="broken"), self.target, day))

    def test_breakdown_cannot_claim_responsibility_again_after_work_elsewhere(self):
        self.history["timeline"] = [(None, self.source)]
        self.history["breakdowns"] = [(datetime(2026, 12, 14, 8), datetime(2026, 12, 21, 8), self.source)]
        self.history["worked"] = [(datetime(2026, 12, 15, 6), datetime(2026, 12, 15, 18), self.target)]
        self.assertEqual(self.current(date(2026, 12, 16))["responsible_site"], self.target)

    def test_historical_details_query_the_stored_site(self):
        from unittest.mock import patch
        from engineering.engineering.report.engineering_legals_report import fetch_second_table as report

        with patch.object(report.frappe, "get_all", return_value=[self.document]) as query:
            result = report.get_doc_history_docs(site=self.source, section="Brake Test", fleet_number="LDV001")
        self.assertIn(["site", "=", self.source], query.call_args.kwargs["filters"])
        self.assertEqual(result["rows"][0]["site"], self.source)
