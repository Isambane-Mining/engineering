# Machine IoT global report filters

User authorizes implementation in existing LAB checkout/juan. No branches, commits, pushes, schema changes, manual inserts, historical updates or scheduler configuration edits. Preserve previous unrelated dirty changes.

Design: one normalized, permission-filtered report population serves table pagination, cards, comparison and XLSX. A common six-filter object persists across all OEM/dataset navigation. Date bounds inclusive SAST; unknown operational dates/sites/shifts do not satisfy explicit filters. Bell hours calculate from complete readable history before applying display filters, preserving outside-range baselines. Report range may contain multiple shift dates. Bell fuel selects one latest successful rolling24h value per asset within date/site/shift/fleet scope, then applies status (never falls back to an older stale value when latest is fresh). Failed attempts remain visible without invented numeric values. Generic datasets retain source fields plus operational context; unsupported metrics unavailable. Existing empty OEM tabs remain empty.

Timestamp provenance: Bell/Kobelco Results source fields UTC; Bell hours/fuel measurement fields SAST; Bell fault occurrence and all Bell additional-history pull/query/attempt timestamps UTC; MPI positions system timezone. Explicit stored site preferred; otherwise permission-filtered current Asset location, clearly labelled as current mapping. Shift derives from enabled matching site schedule; gaps and ambiguity remain unknown. Cumulative operating-hours snapshots require exact completed endpoints for hours, no interpolation. Stale telemetry threshold24h, event age alone does not make fault history stale. No inferred import Success for sources lacking status tracking (Unknown).

User confirmed summary scope: selected OEM across datasets. Cards and comparison combine that OEM’s readable datasets with source-record deduplication; the table shows the active dataset. Unsupported metrics show unavailable. Fuel summary totals at most one latest rolling24h measurement per machine, separated by units. Export includes full filtered rows, cards, comparison and selected filters; raw/OEM identity fields remain private. Read permissions apply identically to export.

- [x] Test-first importer remediation: legacy-slot validation; deterministic fallback key/name; retries/races; immutable smoke history.
- [x] Test-first common date/site/shift/status/fleet filtering, Sunday classification, hours dependencies, fuel selection, metric scope and XLSX parity.
- [x] Integrate permission-aware source normalization, cards/comparison and export endpoints; persistent compact controls and scoped CSS.
- [x] Run offline regressions, browser tests and read-only LAB audit of timestamps, permissions, exports and all23 unchanged smoke rows/schedules. No vendor pulls.

## Implementation and validation record

Changed in this extension:
- `engineering/controllers/machine_iot_api_engine.py`: global dataset/filter-option endpoints, shared full-population export, SAST detail formatting.
- `engineering/controllers/machine_iot_report.py` (new): pure filter validation, inclusive dates, configured shift classification, summary/comparison aggregation.
- `engineering/controllers/machine_iot_reporting.py` (new): permission-aware source queries, actual timestamp provenance, operational date/site/shift/status normalization, full-history hour baselines before display filters, one shared table/card/export population.
- `engineering/controllers/machine_iot_bell.py`: canonical scheduled-slot selection ahead of duplicate detection; multiple shift dates and per-shift metric records; unscheduled OEM snapshots use shift end rather than Bell-specific pull delay.
- `engineering/controllers/bell_operating_hours.py`: approved deterministic scheduled-slot identity remediation. Pre-existing unrelated edits retained.
- `engineering/engineering/page/machine_iot_api/machine_iot_api.js` and `.css`: six compact top controls, persistent navigation state, automatic refresh/debounce, Clear Filters, seven cards, comparison, Excel, stale-request guards. All CSS remains separate.
- Tests: new `test_bell_operating_hours.py`, `test_machine_iot_report.py`, `test_machine_iot_global_matrix.py`; extended `test_machine_iot_bell.py`, `test_machine_iot_api_engine.py`, `tests/test_machine_iot_api.cjs`; new `tests/verify_machine_iot_filters_lab.py` read-only LAB acceptance runner.

### Semantics and limits

Date bounds are inclusive operational dates in SAST. Bell hours use stored Shift Date; unscheduled cumulative snapshots derive completed-shift dates from the configured schedule, including previous-date Night endpoints. Bell fuel uses scheduled shift date when scheduled metadata exists; otherwise measurement date. Faults use occurrence time. Location uses source position/location time. Fleet/source uses source snapshot, with fetch fallback only where source snapshot is absent. Kobelco fuel prioritizes rolling-fuel timestamp, then available fuel/DEF measurement timestamps when the rolling metric is absent. MPI uses position time. Unknown dates/sites/shifts do not match explicit corresponding filters.

Explicit recorded site is preferred. Sources without historical site use the permission-filtered current Asset location and warn that historical site is unverified. The existing enabled Bell site schedule provides the telemetry schedule lookup for all OEMs; where no unique configured site/day window exists, derived shift is unknown. Sunday gap/overlap remains unclassified. No fallback 06:00/18:00 schedule is invented.

Import status is preserved from tracked sources. Sources without import-status tracking show Unknown; they are included under All and excluded under explicit Success/Failed. Stale is a derived telemetry state (>24h old at report time), independent of import Success; historical fault occurrence age alone is not stale. Missing timestamps are unknown, not automatically stale. Machines Reporting counts distinct mapped machines with fresh nonfailed source data within selected scope. Failure and stale counts deduplicate persisted source records referenced by multiple datasets; these are record counts, including filtered history, not counts of machines.

Hours calculate on complete permitted history before filtering, so a preceding endpoint outside Date From can establish the first selected shift. Tables expose per-shift/date records; unclassified source snapshots remain inspectable without invented working hours. Cards total only known valid shift hours. Comparison groups filtered valid shifts per fleet; difference is unknown if either side is unknown. Meter resets, absent endpoints, smoke pulls, stale boundaries, conflicts and impossible differences do not contribute hours.

Fuel card totals at most one latest valid rolling24h reading per machine, grouped by units. Windows may end at different timestamps; stale historical values remain clearly flagged in source rows and Stale filter. Bell fuel table additionally exposes failed attempts with consumption unavailable; source events remain inspectable. Kobelco Fuel & Fluids retains all original snapshots, including remaining/DEF measurements without rolling fuel, while only the selected latest rolling reading can contribute to cards. Conflicting values at the same latest machine/measurement timestamp suppress an arbitrary diesel total. Kobelco availability flags on telemetry_version>=2 preserve missing versus real zero. No other cumulative fuel metric is used as rolling24h diesel.

Excel uses the same full filtered population before pagination. It contains Records, Summary, Day Night Comparison and Filters (including explicit OEM-wide card scope). Export repeats source permissions, excludes raw/OEM identity fields and writes formula-looking strings as literal Excel text.

CTRACK/CAT/VOLVO remain existing navigation tabs without verified stored datasets. Filters persist through them; cards/table show unavailable/empty, with no fabricated integrations.

### Identity remediation

Legacy normal scheduled keys/names and manual behavior remain compatible. For a legacy-key collision, importer compares all stored slot metadata before declaring duplicate. Mismatched smoke history is never updated. A distinct scheduled slot uses SHA-256 of canonical JSON `["bell-operating-hours-slot-v1", asset, site, schedule.name, shift_date, shift, shift_start, shift_end, scheduled_run_iso]`. Actual source timestamp, meter and retrieval time do not affect retry identity. A readable scheduled-run prefix is truncated to75 characters and suffixed with the full64-character digest, within140 characters. Repeated fallback and concurrent inserts verify matching metadata and return duplicate safely. Database unique indexes stay intact. No rows were rekeyed, renamed, annotated, deleted or inserted manually.

All23 actual smoke records generated distinct unused fallback keys and names in a pure dry run. No genuine future18:05 measurement was invented or requested; storage will occur only through the existing normal scheduled retrieval. Worker launcher uses normal RQ forked jobs, so new job execution loads the importer from disk; no scheduler restart/config edit was performed.

### Actual LAB evidence

Read-only transactions tested all15 configured datasets (BELL7/KOBELCO5/MPI3),135 filtered report combinations,15 XLSX-to-report comparisons, all record detail routes and native Page asset loading. Original48 operating-hour rows,700 fuel rows,4195 fault rows, Bell/Kobelco/MPI Results and all18 schedule rows were protected by read-only SQL and compared using full-row hashes before/after. All23 smoke records remain unchanged. No API pulls, manual inserts, migrations or DB-writing test fixtures ran.

No valid consecutive actual LAB operating-hour endpoint pair currently supports working hours, so those cards/comparisons remain unavailable. Bell latest rolling fuel selects23 machines plus one failed attempt visible in the All table. Five latest measurements remain old. Actual Kobelco snapshots have differing rolling-fuel values at the same latest source timestamp for both mapped machines; their raw rows remain visible with conflict warnings and the diesel card is unavailable. Missing status tracking on Kobelco/MPI is explicit.

Correction to the earlier Bell report: inspection of `bell_additional._run` proves `now` is UTC and pull/query metadata is stored as naive UTC. Earlier interpretation as SAST was incorrect. Conversion now happens on read only: EX546 stored25 November16:10:12 UTC displays18:10:12 SAST, consistent with its18:00 measurement. No historical correction was applied.

### Verification commands/results

From apps/engineering, bench env Python:

```sh
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python -m unittest engineering.controllers.test_machine_iot_bell engineering.controllers.test_machine_iot_report engineering.controllers.test_machine_iot_api_engine engineering.controllers.test_machine_iot_global_matrix engineering.controllers.test_bell_operating_hours engineering.controllers.test_bell engineering.controllers.test_bell_client engineering.controllers.test_kobelco -q
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/run_controller_regressions.py
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_machine_iot_filters_lab.py
node tests/test_machine_iot_api.cjs
node tests/test_kobelco_telemetry_format.cjs
node --check engineering/engineering/page/machine_iot_api/machine_iot_api.js
node --check tests/test_machine_iot_api.cjs
git diff --check
```

Python compilation covers the five implementation modules, all five touched test modules and the LAB audit runner. The browser harness covers persistence of all six controls across OEM/dataset changes, Clear Filters, automatic refresh, export parameters, cards/comparison, details, zero/null/escaping and mobile layout with no JS errors. It uses controlled API envelopes; actual LAB controller/export verification is the separate read-only audit.

Database-backed Kobelco scheduler/diagnostic integration suites were not run: their fixtures write database records and the designated isolated-site runner forbids LAB, outside this task's LAB-only/no-inserts scope. The existing offline obsolete migration test still errors: `TestKobelcoMappingMigration.test_existing_mapping_records_stop_migration_before_any_changes` imports `engineering.patches.embed_kobelco_machine_mapping`, intentionally removed by commit8a0afd8. No deleted migration was restored and no unrelated test was removed.

LAB web only was gracefully reloaded using SIGHUP on its verified port8007 master. New workers started successfully; HTTP access to the new filter-options method correctly rejects Guest with403, confirming code loading and authentication. No other bench, production service or scheduler process was changed. No asset build required: native Page loads JS/CSS directly. Remain on juan; no commit/push.

Final results: 122 combined report/importer/Bell/Kobelco offline tests ran:121 passed and the single existing retired-migration import error remains. The91 existing offline controller regressions passed, for212 distinct passing Python tests and one existing error. All76 report/importer-focused tests pass (21 Bell calculations,8 pure global rules,11 API contracts,21 strict matrix tests,15 importer identity tests). Browser harness,8 existing Kobelco timestamp checks, all compilation/syntax checks and git diff --check pass. Final independent review found no remaining blockers. Final read-only LAB acceptance:135 filtered requests and15 Excel comparisons passed with all stored source/schedule hashes unchanged.
