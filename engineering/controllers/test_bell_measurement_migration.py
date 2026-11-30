"""Offline checks for the metadata-only Bell identity migration."""

import copy
import unittest

from unittest.mock import patch
from types import SimpleNamespace

from engineering.controllers.bell_measurement_identity import measurement_title
from engineering.patches.backfill_bell_measurement_identity import build_plan, execute


SCHEDULES = [dict(site="Klipfontein", enabled=1, day_of_week="Weekday", shift="Day",
                  shift_start="06:00:00", shift_end="18:00:00", pull_time="18:05:00")]


def reading(name="legacy", **values):
    return dict(name=name, site="Klipfontein", asset="IS 532", operating_hours=123.0,
                source_measurement_timestamp="2026-11-26 18:00:00", import_status="Success",
                import_failed=0, retrieved_at="2026-11-26 18:05:00", creation="2026-11-26 18:05:00",
                modified="2026-11-27 09:00:00", reading_key=name, record_title=name,
                shift="Manual", shift_date="2026-11-26") | values


class MigrationPlanTests(unittest.TestCase):
    def test_standard_name_wins_over_earlier_retrieval(self):
        title, _ = measurement_title("IS 532", "2026-11-26 18:00:00", "Klipfontein", SCHEDULES)
        rows = [reading("legacy"), reading(title, retrieved_at="2026-11-27 18:05:00")]
        plan = build_plan(rows, SCHEDULES)
        self.assertTrue(plan["updates"][title]["measurement_identity"])
        self.assertEqual(plan["updates"]["legacy"]["duplicate_of"], title)
        self.assertEqual(plan["counts"], dict(duplicates=1, conflicting_groups=0, canonical=1, ineligible=0))

    def test_conflicting_values_have_no_winner(self):
        rows = [reading("a"), reading("b", operating_hours=124)]
        plan = build_plan(rows, SCHEDULES)
        for update in plan["updates"].values():
            self.assertEqual(update, dict(measurement_identity=None, duplicate_of=None, measurement_conflict=1))
        self.assertEqual(plan["counts"]["conflicting_groups"], 1)
        self.assertEqual(plan["counts"]["canonical"], 0)
        self.assertEqual(plan["conflicts"], [["a", "b"]])

    def test_midnight_uses_earliest_retrieval_without_reclassifying(self):
        rows = [reading("later", source_measurement_timestamp="2026-11-26 00:00:00"),
                reading("earlier", source_measurement_timestamp="2026-11-26 00:00:00",
                        retrieved_at="2026-11-26 01:00:00")]
        before = copy.deepcopy(rows)
        plan = build_plan(rows, SCHEDULES)
        self.assertEqual(plan["updates"]["later"]["duplicate_of"], "earlier")
        self.assertTrue(plan["updates"]["earlier"]["measurement_identity"])
        self.assertEqual(rows, before)
        for row in rows:
            updated = row | plan["updates"][row["name"]]
            for field, value in row.items():
                self.assertEqual(updated[field], value)

    def test_plan_is_idempotent(self):
        rows = [reading("a"), reading("b")]
        first = build_plan(rows, SCHEDULES)
        rows = [row | first["updates"][row["name"]] for row in rows]
        self.assertEqual(build_plan(rows, SCHEDULES), first)

    def test_ineligible_rows_never_get_identity(self):
        cases = [dict(import_failed=1), dict(import_status="Failed"), dict(site=""), dict(asset=None),
                 dict(source_measurement_timestamp=None), dict(source_measurement_timestamp="invalid"),
                 dict(operating_hours=None), dict(operating_hours=""), dict(operating_hours=-1),
                 dict(operating_hours=float("nan")), dict(operating_hours=float("inf"))]
        rows = [reading(str(i), **values) for i, values in enumerate(cases)]
        plan = build_plan(rows, SCHEDULES)
        self.assertEqual(plan["counts"]["ineligible"], len(cases))
        for update in plan["updates"].values():
            self.assertEqual(update, dict(measurement_identity=None, duplicate_of=None, measurement_conflict=0))

    def test_mismatched_existing_identity_aborts(self):
        with self.assertRaisesRegex(ValueError, "identity"):
            build_plan([reading(measurement_identity="unexpected")], SCHEDULES)

    def test_ties_are_deterministic_and_numeric_values_equal(self):
        rows = [reading("z", operating_hours="123.00"), reading("a", operating_hours=123)]
        first = build_plan(rows, SCHEDULES)
        self.assertEqual(first, build_plan(list(reversed(rows)), SCHEDULES))
        self.assertEqual(first["updates"]["z"]["duplicate_of"], "a")


class MigrationExecutionTests(unittest.TestCase):
    def test_execute_preserves_evidence_and_is_idempotent_without_live_database(self):
        import frappe

        rows = [reading("a"), reading("b"), reading("failed", import_failed=1)]
        for row in rows:
            row.update(measurement_identity=None, duplicate_of=None, measurement_conflict=0)
        original = copy.deepcopy(rows)
        commits = []
        queries = []

        def sql(query, values=None, **kwargs):
            queries.append(query)
            if "GET_LOCK" in query:
                return [(1,)]
            if "RELEASE_LOCK" in query:
                return [(1,)]
            if "SHOW INDEX" in query:
                return [dict(Non_unique=0, Key_name="measurement_identity", Column_name="measurement_identity", Sub_part=None)]
            if query.startswith("SELECT *"):
                return copy.deepcopy(rows)
            if query.startswith("UPDATE"):
                if "SET measurement_identity=NULL" in query:
                    row = next(row for row in rows if row["name"] == values[0])
                    row["measurement_identity"] = None
                else:
                    row = next(row for row in rows if row["name"] == values[3])
                    row.update(measurement_identity=values[0], duplicate_of=values[1], measurement_conflict=values[2])
                return []
            raise AssertionError(query)

        db = SimpleNamespace(table_exists=lambda *args: True, has_column=lambda *args: True, sql=sql,
                             commit=lambda: commits.append(True), rollback=lambda: self.fail("Unexpected rollback"))
        with patch.object(frappe, "db", db, create=True), patch.object(frappe, "get_all", return_value=SCHEDULES), \
                patch.object(frappe, "logger", return_value=SimpleNamespace(info=lambda message: None)):
            summary = execute()
            first = copy.deepcopy(rows)
            self.assertEqual(execute(), summary)
            self.assertEqual(rows, first)
        for before, after in zip(original, rows):
            evidence = lambda row: {key: value for key, value in row.items()
                                    if key not in ("measurement_identity", "duplicate_of", "measurement_conflict")}
            self.assertEqual(evidence(before), evidence(after))
        self.assertEqual(summary, dict(duplicates=1, conflicting_groups=0, canonical=1, ineligible=1))
        self.assertEqual(len(commits), 2)
        self.assertTrue(any("FOR UPDATE" in query for query in queries))


if __name__ == "__main__":
    unittest.main()
