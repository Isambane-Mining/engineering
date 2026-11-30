# Bell Machine IoT dataset implementation and validation

> Subsequent global-filter implementation and timestamp-provenance correction: see [the global filters report](2026-11-26-machine-iot-global-filters.md). The statements below record the earlier revision; Bell fuel/fault pull metadata is UTC at rest, and the approved prospective identity remediation is now implemented without changing historical rows.

Scope: LAB checkout, branch juan. User's detailed request is the specification and authorizes direct implementation. Preserve existing work; no commits, branches, scheduler edits, schema changes or historical writes.

Approach: extend only Bell hours/fuel routes. Keep generic OEM routes and layout. Pure calculation helpers operate on permission-filtered source rows. Hours use recorded shift/date/windows verified against enabled site/day schedules. Only exact consecutive boundary measurements establish full-shift hours; an early, stale, conflicting, missing or spanning reading never supplies a guessed value. One machine row shows its latest recorded shift date, explicit missing values, date and quality. Both shifts must be known for total/difference. Model comes from permission-filtered Bell Results (hours has no model field). Fuel selects newest successful finite nonnegative measurement per asset, never sums rolling values. Time output explicitly SAST; naive Bell source values are already SAST; pull times follow writer timezone (hours system timezone, fuel current writer SAST).

Alternatives: deriving hours from Bell Results loses historical boundaries; deriving from measurement clock alone misclassifies Sunday and smoke tests. Retain recorded shifts and fail closed when boundaries cannot establish the interval.

- [x] Write/run failing unit tests: consecutive/zero readings, absent baseline, negative/reset, missing shifts, failed/stale/duplicate/conflicting readings, Sunday windows/gap, rolling fuel selection.
- [x] Implement pure helper and permission-preserving endpoint integration; retain details/search/pagination.
- [x] Update rendering for quality, date/timestamps and move existing inline styles into separate CSS without layout changes.
- [x] Run helper/controller/OEM regressions, JS behavior/syntax, compilation and diff checks; read-only actual LAB endpoint and collision audit. Record limitations and results.

Safety discovery: 23 smoke-test Day readings dated 2026-11-26 at scheduled pull 10:06 share current Weekday Day schedule keys, which do not incorporate pull time. Genuine 18:05 calls will hit duplicate handling and leave old cumulative/source values in place. Report only; do not repair.

## Validation and data-quality report

Changed files: `engineering/controllers/machine_iot_api_engine.py`, new `engineering/controllers/machine_iot_bell.py`, new `engineering/controllers/test_machine_iot_bell.py`, new `engineering/controllers/test_machine_iot_api_engine.py`, `engineering/engineering/page/machine_iot_api/machine_iot_api.js`, `engineering/engineering/page/machine_iot_api/machine_iot_api.css`, new `tests/test_machine_iot_api.cjs`, this plan/report.

### Calculation contract

Hours: one machine row for its latest recorded shift date. Preserve recorded shift/site/date and verify against the enabled Weekday/Saturday/Sunday schedule. Bell source measurements must be at the configured shift end, with a successful predecessor ending exactly at current shift start. Require same asset and site. Current minus previous meter gives working hours; negative, nonfinite or physically impossible deltas remain unknown. Zero is valid. Failed imports never supply meters; conflicting duplicates invalidate the interval. Missing shifts and Sunday 14:00–18:00 gap cannot be allocated. Total and Day-minus-Night difference require both shifts; otherwise null/—. Date and separate Day/Night timestamps remain visible. Old latest measurements are flagged. No boundary tolerance or interpolation is invented.

Fuel: only successful finite nonnegative Fuel Reading records with measurement timestamps not in the future. Latest Bell measurement timestamp per asset wins, with latest pull/name as deterministic tie breakers for identical duplicates. Never sum or split. Conflicting duplicate measurements show no arbitrary value. Staleness (>24 hours), missing units and inconsistent pull times are flagged. Value represents the 24 hours ending at Bell measurement time, including for stale historical measurements.

Source mapping: hours uses Bell Operating Hours Reading asset, shift/date/site/window/pull, operating_hours, source_measurement_timestamp, retrieved_at, import_status/import_failed. Hours model comes from permission-filtered Bell Results (no model field exists on hours history). Fuel uses Bell Equipment Fuel Consumption asset/model/fuel_consumed/fuel_units/measurement_timestamp/retrieved_at/import_status/import_failed/record_type. Bell source measurement fields are already stored as SAST by the current writers; hours pulls use site timezone (LAB is Africa/Johannesburg), current fuel pulls use SAST. Bell fleet snapshot timestamps are stored as UTC and converted for detail display. No historical timezone offsets are guessed.

### Actual LAB acceptance

Read-only Frappe connection to juan.isambane.co.za; rollback/destroy on exit, no vendor calls. Verified every returned fuel value and source timestamp against the newest successful source row. Verified all row details and search (one exact fleet and no-match) for both datasets. Native Page.load_assets loads updated JS and separate CSS; no build/schema migration needed. All 13 untouched BELL/KOBELCO/MPI dataset responses match original HEAD engine responses in the same transaction. OEM tabs and navigation retained; unavailable CTRACK/CAT/VOLVO behavior retained. Permission-filtered source queries continue using get_list, no permission bypass for telemetry.

48 hours source rows project to 25 machines, currently all working-hour outputs unknown: no valid consecutive endpoint pair. 23 latest Day rows are early smoke tests with Bell timestamps before Day end; missing Night rows and older/stale endpoints prevent inference. Four smoke-test machines have measurements older than 24 hours: IS0604 (19 November), IS598 (25 November 06:00), IS588 (30 July), IS532 (25 November 00:00). EX538 and EX546 latest hours are also old.

700 fuel rows: 699 successful, one failed. Projection returns 23 machines. Five latest measurements are stale: EX538, IS0604, IS532, IS597, IS598. IS532 latest failed attempt is excluded and its latest successful historical value (110 litre, 25 November 00:00) is flagged stale. EX546 latest source has Bell measurement 25 November 18:00 but stored pull 16:10:12; flagged as inconsistent. No offset correction inferred.

### Reading-key collisions: action deliberately deferred

23 smoke-test readings dated 26 November 2026, Day, scheduled_pull_time 10:06 share keys with genuine configured Weekday Day 18:05 readings:

IS0601, IS0602, IS0603, IS0604, IS0605, IS0606, IS532, IS537, IS542, IS587, IS588, IS589, IS590, IS591, IS592, IS593, IS594, IS595, IS596, IS597, IS598, IS599, IS600.

Verified with existing `_reading_key`: asset + schedule.name + shift_date + shift, SHA-256. Pull time and measurement timestamp do not contribute for scheduled rows. Current `_store_machine` duplicate branch changes reporting/import status only and returns duplicate; it does not replace the stored meter, measurement time, or pull time. Thus the genuine 18:05 call can be blocked from storing its proper reading. No scheduler configuration, source record or importer was changed by this task. Resolving these collisions requires separate authorization because the user expressly prohibited historical/scheduler changes.

### Test results

- 24 new helper/controller tests passed; missing baseline, consecutive/zero/negative meters, missing shifts, Sunday eight-hour Day and off-shift gap, failed/stale/duplicate/conflicting data, future shift, old history, rolling fuel, pagination, details, permission denial and OEM routing.
- Combined helper/controller/Bell/Bell client/Kobelco run: 70 tests, 69 passed, one existing error: `TestKobelcoMappingMigration.test_existing_mapping_records_stop_migration_before_any_changes` cannot import absent `engineering.patches.embed_kobelco_machine_mapping`. No such tracked module exists in this checkout. Outside this change; not fabricated or repaired.
- Existing offline controller regression runner: 91 passed. Total distinct Python results across these runs: 160 passed, one existing error.
- Browser harness passed: OEM tabs, all seven Bell datasets, search, details, null versus zero, escaping, read-only navigation, separate CSS, mobile single-column layout, no JS errors. Uses mocked API envelopes; actual LAB source/endpoint validation is separate above.
- Eight existing Kobelco timestamp formatter checks passed.
- Python compilation of four changed/new Python modules passed. Both JS syntax checks and git diff --check passed. Independent review found no blocking issue; its old-hours staleness test gap was addressed.
- Original 48 hours records, 700 fuel records and all 18 schedule rows compare equal to inspection snapshots after verification. Existing unrelated dirty files preserved. Branch remains juan. No commit/push.

Verification scripts/artifacts: `/tmp/mio-inspect.py`, `/tmp/mio-verify-lab.py`, `/tmp/mio-{hours,fuel,schedules}.json`, `/tmp/mio-result-{hours,fuel}.json`. Read-only acceptance audit can be rerun with `./env/bin/python /tmp/mio-verify-lab.py` from bench. Unit commands run from apps/engineering with bench env Python; browser command `node tests/test_machine_iot_api.cjs`.
