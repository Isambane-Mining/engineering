# Finalise Bell Operating Hours report (LAB / juan)

The supplied specification is the implementation design: preserve the verified pull-time classifier and meter validation, change only Bell Hours presentation and grouping of failed shifts. Keep numeric calculation values internally; project unavailable shift cells as Failed (actual failed import) or Missing (all other unavailable cases). UI and Records worksheet expose Date, Fleet Number, Day Shift Working Hours, Night Shift Working Hours, Total Working Hours. Orange/red compact badges identify Failed/Missing, with matching Excel formatting. Totals always require both valid selected numeric shifts, including when filters suppress a shift. Diagnostics stay available in record details. Fuel and other OEM paths remain unchanged.

Plan:
1. Capture read-only LAB hashes and unaffected outputs; add failing response/export/browser tests.
2. Extend Bell aggregation to retain per-shift failure state and project five public columns; require complete totals.
3. Render compact badges using separate CSS and format equivalent Excel cells.
4. Update existing assertions for the new report contract; run all relevant offline/browser suites and read-only LAB audits.
5. Compare initial/final historical data and unaffected datasets, record validation and limitations. No database writes, scheduler/importer/credential changes, backup deletion, branch creation, commit or push.

## Final implementation

The verified pull classifier in `machine_iot_bell.py` was not modified. Bell Hours now returns exactly these five fields/labels:

| Field | Column |
|---|---|
| shift_date | Date |
| fleet_number | Fleet Number |
| day_hours | Day Shift Working Hours |
| night_hours | Night Shift Working Hours |
| total_hours | Total Working Hours |

Numeric working hours remain numeric, including zero. Internal calculation values stay numeric/null for cards and comparisons; public shift cells replace null with `Failed` or `Missing` so UI and Excel use the same values. Hidden diagnostics are retained for the existing record details panel and never added as a table/export column.

- `Failed`: an actual failed import attributed to that shift by the unchanged pull classifier. Orange bordered badge with text `Failed`; Excel uses the same orange foreground/light background.
- `Missing`: absent/unclassified reading, stale or incorrect Bell boundary, absent previous valid cumulative endpoint, reset/negative/impossible meter difference, or any other unavailable working-hour value. Red bordered badge with text `Missing`; Excel uses the same red foreground/light background.
- A classified failed shift is merged into its machine/date row, rather than emitted as an extra incomplete daily row. The latest applicable attempt is displayed; an older success cannot hide a newer failed attempt. Success/Failed/Stale filters select eligible source shifts before the daily row is assembled. Successful valid endpoints remain available as calculation baselines independently of presentation filters.
- A total is returned only when BOTH displayed shift values are valid numeric values. A Day-only or Night-only filter therefore leaves the opposite cell Missing and the total null (`—` in the UI, blank Excel cell). No partial row or summary total is created.
- Failed import counts on summary cards remain available when a daily row also contains a successful shift. Existing fuel and other OEM routes/presentation are unchanged.

CSS classes are `mio-shift-badge`, `mio-shift-failed`, `mio-shift-missing`; all styling is in `machine_iot_api.css`.

## Files changed in this task

1. `engineering/controllers/machine_iot_reporting.py`: Bell per-shift state, five-column projection, complete totals and daily failed-row grouping.
2. `engineering/controllers/machine_iot_report.py`: account for failed imports represented inside aggregate Bell daily rows.
3. `engineering/controllers/machine_iot_api_engine.py`: format Failed/Missing shift cells in the Excel Records worksheet.
4. `engineering/engineering/page/machine_iot_api/machine_iot_api.js`: render Bell Hours state badges only.
5. `engineering/engineering/page/machine_iot_api/machine_iot_api.css`: separate compact orange/red badge styling.
6. `engineering/controllers/test_machine_iot_bell_cells.py`: nine new offline tests covering numeric/zero values, both failed shifts, missing shifts, stale/negative/missing-baseline conditions, strict totals, filters, Excel values/colours, diagnostics and failed retries.
7. `engineering/controllers/test_machine_iot_api_engine.py`: align API assertions with Missing cells and removal of the Status column.
8. `engineering/controllers/test_machine_iot_bell_pull.py`: keep all classifier regressions; align unavailable public values/five-column assertions and reset each invalid-reading subtest's fixture independently.
9. `tests/test_machine_iot_api.cjs`: five headers, Failed/Missing badges and computed colours in both Day/Night positions, numeric/zero cells, empty totals, preserved navigation/filter/details/fuel/mobile checks.
10. `tests/verify_bell_pull_lab.py`: inspect the actual five-column LAB response and Missing cells while preserving read-only safety checks.
11. This report.

All pre-existing uncommitted work and backups were retained. This report supersedes the six-column display contract in the earlier Bell pull-classification report; that classification implementation is unchanged.

## Actual LAB validation

The actual report response returns five fields, no Status/Model/timestamp technical columns. All 23 smoke readings still classify as Night, shift date 25 November 2026. Nineteen measurement endpoints match the expected boundary; four remain stale (IS0604, IS532, IS588, IS598). The missing prior Day endpoint still prevents any invented working hours. Each affected report row therefore shows `Missing` in both unavailable shift cells and no total.

Read-only transaction audits passed:

- 105 filtered report responses and 105 complete Excel Records/Summary comparisons in `verify_bell_pull_lab.py`.
- 135 filtered report responses and 15 Excel comparisons in the existing `verify_machine_iot_filters_lab.py`.
- Full-row hashes of all seven source/schedule tables matched before/after each audit.
- Independent initial/final snapshots show unchanged hashes for all 48 Operating Hours records, 18 schedules and fuel records. Every unaffected dataset response is identical, including Bell fuel, all Kobelco datasets and all MPI datasets.
- All 23 smoke records and their legacy identities are unchanged; deterministic genuine scheduled fallback keys remain unused. No import was triggered, manual record inserted, or historical record renamed/deleted/modified.

## Tests and commands

Run from `/home/juan/juan-bench/apps/engineering`:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python -m unittest engineering.controllers.test_machine_iot_bell engineering.controllers.test_machine_iot_report engineering.controllers.test_machine_iot_api_engine engineering.controllers.test_machine_iot_global_matrix engineering.controllers.test_machine_iot_bell_pull engineering.controllers.test_machine_iot_bell_cells engineering.controllers.test_bell_operating_hours engineering.controllers.test_bell engineering.controllers.test_bell_client engineering.controllers.test_kobelco -q
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/run_controller_regressions.py
node tests/test_machine_iot_api.cjs
node tests/test_kobelco_telemetry_format.cjs
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_bell_pull_lab.py
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_machine_iot_filters_lab.py
/home/juan/juan-bench/env/bin/python -m py_compile engineering/controllers/machine_iot_reporting.py engineering/controllers/machine_iot_report.py engineering/controllers/machine_iot_api_engine.py engineering/controllers/test_machine_iot_bell_cells.py engineering/controllers/test_machine_iot_api_engine.py engineering/controllers/test_machine_iot_bell_pull.py tests/verify_bell_pull_lab.py
node --check engineering/engineering/page/machine_iot_api/machine_iot_api.js
node --check tests/test_machine_iot_api.cjs
git diff --check
```

Results:

- Targeted Python suites: 148 tests run, 147 passed, one pre-existing Kobelco error.
- Broader offline controller regressions: 91 passed. Total: **238 Python tests passed; one pre-existing error**.
- Browser checks passed, including five columns, badge text/computed colours, numeric zero, details, filters, export arguments, tabs and mobile layout.
- Eight Kobelco timestamp-format checks passed.
- Python compilation, JavaScript syntax and `git diff --check` passed.
- Independent read-only code review found no important regressions.

The unchanged error is `TestKobelcoMappingMigration.test_existing_mapping_records_stop_migration_before_any_changes`: it imports the intentionally removed `engineering.patches.embed_kobelco_machine_mapping` migration (removed in commit 8a0afd8). Neither that migration nor the unrelated legacy test was altered. Site-writing integration fixtures were not run against LAB.

The confirmed LAB gunicorn master (PID 4110503, port 8007, `/home/juan/juan-bench`) received a graceful worker reload after validation. A connection reset during the reload resolved; the web service is serving and still returns the expected 403 to an unauthenticated report endpoint request.

No implementation blocker remains. Actual smoke-test hours remain unavailable because of missing consecutive baseline data and four stale measurements. No scheduler configuration, API credentials, deterministic identity code, production data/process, historical records or backups were changed. No new branch, commit or push was made.
