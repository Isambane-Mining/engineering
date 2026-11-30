# Bell pull-time classification correction (LAB, branch juan)

Implementation plan:
1. Snapshot LAB source/schedule hashes and unaffected dataset output in a read-only transaction.
2. Add failing pull-time and report/filter/export regressions.
3. Classify Bell operating-hours copies from actual SAST retrieved_at and enabled site schedule occurrences, ignoring recorded slot metadata. Use the nearest scheduled pull; ties, duplicate/conflicting slot schedules, invalid configurations, absent pulls, distances exceeding six hours, or a future slot before its completed boundary are unclassified. Flag delays beyond 30 minutes as warnings; the warning alone does not establish or invalidate meter endpoints.
4. Rebuild report-only slot metadata, validate measurement exactly at completed boundary, calculate consecutive meter deltas with existing checks. Preserve original database rows and source detail metadata.
5. Apply global filters consistently to contributing shifts, retain six columns, keep fuel and other OEM paths unchanged.
6. Run pure/in-memory regressions, read-only LAB verification and syntax/diff checks; document actual affected fleet outcomes and outstanding data quality.

No scheduler/importer configuration, historical data, backups, branch, commit or push changes.

## Implementation and validation results

Changed for this task (pre-existing unrelated working-tree changes retained):
- `engineering/controllers/machine_iot_bell.py`: pure pull classifier.
- `engineering/controllers/machine_iot_reporting.py`: Bell-only report normalization/aggregation; filter contributing shifts before aggregation; retain unclassified, failed and unmapped records with null hours.
- `engineering/controllers/machine_iot_report.py`: Bell summary totals use validated report totals rather than adding incomplete shifts.
- `engineering/controllers/test_machine_iot_bell_pull.py`: 17 new in-memory regressions, including all requested clock examples, wrong stored metadata, timezone, schedules, stale/failed/duplicate readings, valid/missing/reset/impossible meters, Sunday gap, filtered export, partial totals and unmapped records.
- `engineering/controllers/test_machine_iot_global_matrix.py`: align old assertions with the existing six-column aggregate report, new pull-based midnight behavior, and Excel empty-string round trips.
- `tests/test_machine_iot_api.cjs`: adapt existing browser harness to existing native Frappe controls; verify six report fields, filters, export arguments, tabs, details, missing/zero values, escaping and mobile layout.
- `tests/verify_machine_iot_filters_lab.py`: adapt existing read-only audit to six public columns and native controls; inspect internal filtered metadata for filter assertions.
- `tests/verify_bell_pull_lab.py`: new read-only LAB audit, all 23 fleets, configured slots, report/export consistency and source/schedule hashes.
- `engineering/engineering/page/machine_iot_api/machine_iot_api.js`: hide the decorative row-number column only for Bell Hours, keeping exactly the six requested table columns.
- This report.

No fuel calculation, other OEM production path, importer identity handling, CSS, historical data, scheduler configuration or backups changed in this task. LAB web master PID 3449217 (port 8007, verified bench path) received a graceful HUP so newly forked workers load the report module. Guest report access still returns 403.

### Classification and calculation

The classifier constructs enabled site schedule occurrences around the actual SAST `retrieved_at`, using each occurrence's shift-date category (weekday/Saturday/Sunday), then selects the unique nearest expected pull. It ignores stored shift, shift date, shift windows and scheduled pull time. Night occurrences ending next morning carry the previous calendar shift date; Day carries its schedule date. Duplicate/conflicting schedules for the chosen slot, equidistant pulls, missing/invalid pull/site/schedule, a distance over six hours or an unfinished closest shift remain unclassified. Pull delay over30 minutes is an explicit Status warning; this threshold is report policy, not a scheduler setting.

A valid cumulative endpoint must have a successful import, finite nonnegative meter, Bell measurement exactly at the configured completed boundary and no future boundary. An endpoint's predecessor must be a valid same-machine/same-site reading ending exactly at its configured start. Missing shifts and Sunday's14:00–18:00 gap do not get allocated. Negative deltas or deltas beyond shift duration are rejected. Exact duplicate endpoints appear once; conflicting ones withhold hours. Both valid shift values are required for an unfiltered daily total; a specific Shift filter totals only that selected valid shift. The same population feeds table, cards and Excel.

### Actual LAB results

All 23 smoke records are still stored with their original Day/26 November/10:06 labels and unchanged keys and content. Their actual pulls were26 November 2026 10:09:18.505765–10:09:18.854661 SAST: closest to06:05, therefore **Night, shift date25 November 2026**, approximately244.3 minutes delayed. No genuine25 November Day endpoint exists, so **all 23 Night hours and totals remain unavailable**, including the 19 matching boundary measurements. No meter difference spanning that gap is presented.

| Fleet | Derived shift date | Shift | Bell measurement (SAST) | Boundary endpoint | Hours / total |
|---|---|---|---|---|---|
| IS0601 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS0602 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS0603 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS0604 | 2026-11-25 | Night | 2026-11-19 00:00:00 | Stale; rejected | — / — |
| IS0605 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS0606 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS532 | 2026-11-25 | Night | 2026-11-25 00:00:00 | Stale; rejected | — / — |
| IS537 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS542 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS587 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS588 | 2026-11-25 | Night | 2026-07-30 00:00:00 | Stale; rejected | — / — |
| IS589 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS590 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS591 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS592 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS593 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS594 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS595 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS596 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS597 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS598 | 2026-11-25 | Night | 2026-11-25 06:00:00 | Stale; rejected | — / — |
| IS599 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |
| IS600 | 2026-11-25 | Night | 2026-11-26 06:00:00 | Matches; missing previous Day endpoint | — / — |

The four stale endpoints are IS0604 (19 November00:00), IS532 (25 November00:00), IS588 (30 July00:00), and IS598 (25 November06:00). Older12:57 retrievals cannot be safely classified as completed Day pulls merely because that is their closest scheduled occurrence; they remain unclassified with null hours. Current site configuration has 18 enabled schedules; no duplicate/conflicting configuration was found. Sunday Day 06:00–14:00/pull 14:00 and Sunday Night 18:00–06:00/pull 06:00 are preserved.

Read-only audits confirm all 23 deterministic genuine scheduled fallback identities remain unused; importer remediation remains intact. The next real import was not triggered or simulated through database writes.

### Validation commands and outcomes

Run from `/home/juan/juan-bench/apps/engineering`:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python -m unittest engineering.controllers.test_machine_iot_bell engineering.controllers.test_machine_iot_report engineering.controllers.test_machine_iot_api_engine engineering.controllers.test_machine_iot_global_matrix engineering.controllers.test_machine_iot_bell_pull engineering.controllers.test_bell_operating_hours engineering.controllers.test_bell engineering.controllers.test_bell_client engineering.controllers.test_kobelco -q
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/run_controller_regressions.py
node tests/test_machine_iot_api.cjs
node tests/test_kobelco_telemetry_format.cjs
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_bell_pull_lab.py
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_machine_iot_filters_lab.py
/home/juan/juan-bench/env/bin/python -m py_compile engineering/controllers/machine_iot_bell.py engineering/controllers/machine_iot_reporting.py engineering/controllers/machine_iot_report.py engineering/controllers/test_machine_iot_bell_pull.py engineering/controllers/test_machine_iot_global_matrix.py tests/verify_bell_pull_lab.py tests/verify_machine_iot_filters_lab.py
node --check engineering/engineering/page/machine_iot_api/machine_iot_api.js
node --check tests/test_machine_iot_api.cjs
git diff --check
```

- Controller suite:139 tests,138 passed,1 pre-existing Kobelco migration import error.
- Broader offline suite:91 passed. Total229 Python tests passed,1 existing error.
- Browser harness passed, including exactly six Bell Hours headers (without an extra row-number column); 8 Kobelco timestamp formatting checks passed.
- New LAB audit:105 filtered reports and105 complete Excel exports passed.
- Existing LAB audit:135 filtered reports and15 Excel comparisons passed.
- Compilation, JavaScript syntax, diff whitespace checks passed.
- Initial/final full-row SHA256 hashes match for48 Operating Hours records,18 schedules and all fuel records. Both read-only audit transactions also hash all 7source/schedule tables before/after and verify equality. All unaffected dataset row outputs match the pre-change snapshot, including Bell fuel, Kobelco and MPI.

The sole test error is `TestKobelcoMappingMigration.test_existing_mapping_records_stop_migration_before_any_changes`, importing `engineering.patches.embed_kobelco_machine_mapping`. That LAB-only migration was intentionally removed in commit8a0afd8. It is unrelated to Bell classification; neither the historical migration nor its legacy test was changed here. Site-writing integration fixtures were not run against LAB because they create/modify database records.

Remaining limitations: the missing consecutive baseline and four stale Bell endpoints prevent actual smoke-test working-hour values. They cannot safely be reconstructed from the available data. No commit, push, branch creation, production change or historical write was performed.
