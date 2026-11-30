# Bell reliable Operating Hours retrieval and measurement-based reporting

LAB only, branch juan; preserve all uncommitted work. No live OEM requests, database changes during validation, scheduler configuration changes, schema migrations, credentials, production, backup deletion, commits or pushes.

The supplied specification supersedes prior pull-based classification. Completed shift identity comes exclusively from exact Bell measurement endpoints and enabled site schedules. Pull timestamps supply delay diagnostics only. Each shift requires a valid exact starting and ending cumulative meter, independent of whether another shift's calculated hours exist. Sunday Night uses an explicit Sunday18:00 starting meter, avoiding the14:00–18:00 gap. Keep failed/missing safeguards and five columns; labels become End of Day Shift Machine Hours, End of Night Shift Machine Hours, Total Machine Hours.

Implementation units:
1. `machine_iot_bell.py` pure endpoint classification/calculation helper; preserve old general/OEM helpers and fuel.
2. Bell-only normalization/calculation integration in `machine_iot_reporting.py`, five labels in engine, matching browser tests. Current invalid/no-measurement attempts may retain an unambiguous configured attempted slot solely for Failed badges; they are never meter endpoints.
3. `bell_operating_hours.py` and focused new scheduler tests: derive primary and +1hour backup from existing schedules, durable idempotency markers in existing operating-hours marker fields, preserve fuel markers, retrieve full fleet at most once per due batch and process only outstanding successful expected endpoints. Do not overwrite readings or consume an expected-slot identity with an incorrect stale measurement. Preserve deterministic legacy/fallback key protections; add measurement identity only when recovering a different endpoint from a previously occupied slot. Persist attempt type/outcomes in existing diagnostics/log facilities without a schema migration. A backup is reserved once, including failures; a later normal primary may recover outstanding endpoints when Bell returns them. No additional cron registration.
4. Tests first for exact boundaries, arbitrary delayed pull, Sunday endpoint/gap, independent Day/Night, totals, duplicate/conflicting endpoints, backup due/skip/idempotency/failures and unchanged fuel. Run focused Bell/Machine IoT tests, browser, compilation, diff check.
5. Read-only LAB snapshot/report verification: EX54625Nov Day7.20; IS060126Nov Day9.00; delayed following-morning18:00 measurements remain Day. Audit Sunday availability and compute upcoming backup times without invoking retrieval; compare before/after rows and schedules plus unaffected datasets.

## Implementation report

This task supersedes prior pull-time classification requirements. The working tree already contained a measurement-based implementation under the compatibility name `classify_bell_pull`; it was retained. `classify_bell_measurement` makes its actual responsibility explicit. Existing general/OEM and fuel helpers were preserved.

### Files changed

- `engineering/controllers/bell_operating_hours.py`: primary/backup due detection, durable reservations, marker-only writes, exact expected measurement validation, outstanding-machine fleet processing, append-only failures, recovery of older boundaries and audit logs.
- `engineering/controllers/machine_iot_bell.py`: explicit measurement-classifier entry point and independent exact endpoint calculations.
- `engineering/controllers/machine_iot_reporting.py`: Bell-only use of the endpoint calculation, site isolation and preservation of valid hours when a later probe fails; failed attempts still count and remain visible under Failed filtering.
- `engineering/controllers/machine_iot_api_engine.py`: Bell Hours five-column labels required by this specification.
- `engineering/controllers/test_bell_operating_hours_backup.py`: 18 new offline scheduler/retrieval tests.
- `engineering/controllers/test_machine_iot_measurement_hours.py`: eight new pure/report endpoint regressions.
- `engineering/controllers/test_machine_iot_bell_pull.py`: align earlier pull-based assertions with measurement truth; preserve retrieval diagnostics and data-quality coverage.
- `engineering/controllers/test_machine_iot_bell_cells.py`: new labels and valid-measurement preservation after a failed retry.
- `tests/test_machine_iot_api.cjs`: required five column labels; retain badge, numeric/zero, filter, details, navigation, export argument and mobile checks.
- `tests/verify_bell_measurement_lab.py`: focused read-only LAB verification, source-meter comparisons and backup due-time checks.
- This plan/report.

No hooks, configuration, DocTypes, credentials, fuel implementation/schedule markers, CSS, historical records or backups were changed in this task. All pre-existing uncommitted work remains in place. No branch creation, commit or push.

### Correct machine hours

Classify successful readings only when Bell's SAST measurement exactly matches one unambiguous configured shift end. A delayed/missing/inconsistent pull timestamp supplies diagnostics and cannot change the measurement's shift. Failed attempts without a measurement can identify their intended slot only through unambiguous configured attempt metadata; they cannot supply meters.

For each machine/site, deduplicate exact timestamps and require successful finite nonnegative cumulative meters. Conflicting values at the same endpoint withhold the calculation. Each configured shift independently subtracts its exact starting meter from its exact ending meter. A start meter does not require another shift's worked-hours result or even another completed shift at that time. Negative deltas, future endpoints and increases beyond configured duration are rejected.

Normal Day uses06:00→18:00; Night uses18:00→next06:00. Sunday Day uses06:00→14:00; Sunday Night independently requires18:00→Monday06:00. The14:00→18:00 gap is never added to Night. Either valid individual shift displays even when the other is unavailable. Total requires both valid numeric displayed values, including under filters. An unsuccessful later probe does not hide valid existing endpoint-derived hours; explicit Failed filtering continues to expose failures.

Table and Excel Records worksheet retain exactly:

`Date | Fleet Number | End of Day Shift Machine Hours | End of Night Shift Machine Hours | Total Machine Hours`

Numeric values/zero stay numeric. Actual failed attempts use orange Failed badges; other unavailable values use red Missing badges. Total is `—` in the page / blank in Excel unless complete. Detailed diagnostics remain in record details. Existing CSS badge classes and global filters/cards/pagination/export remain active.

### Primary and backup retrieval

The existing every-minute registration remains unchanged:

`engineering.controllers.bell_additional.run_scheduled_syncs` → `run_scheduled_retrieval`.

Primary times derive from each enabled site's configured schedule. Backup becomes due exactly60minutes after that primary. Both retain the existing30minute scheduler catch-up window. Each due occurrence is durably reserved before I/O, even on API failure. The backup marker incorporates the primary identity and a deterministic backup suffix; it also consumes that primary so backup cannot re-trigger it. Markers fit the existing140character Data field, including long schedule names. A global Operating Hours lock plus re-read/reservation prevents overlapping batches from repeating a slot.

Only `last_run_key` and `last_run_at` on existing Operating Hours schedule child rows are written by the runtime reservation code. It deliberately bypasses parent `settings.save()` because that parent's hooks may synchronize historical Bell Results. Fuel markers and all configurable schedule fields are untouched. No schema migration or additional cron entry was added. During this task/testing no scheduler markers were actually written.

For every mapped machine at the scheduled site, first check for a successful finite expected SAST endpoint. Existing valid endpoints are skipped without updating them. If everything is present, no Fleet request is made. Otherwise one Fleet response serves the due batch, processing only outstanding assets/expected measurements. Missing machines, ambiguous mappings, invalid meters and wrong timestamps create classified failed-attempt records only when the real runtime scheduler executes; they never consume a successful expected-boundary identity.

Successful existing rows are never overwritten, including on duplicate, site/meter failure or retry. Legacy deterministic slot keys and the full-metadata smoke-collision fallback remain intact. If a stale/invalid historical measurement already occupies the real slot, the genuine endpoint uses a deterministic measurement-specific recovery identity. Strict insertion races accept only a winner with the identical valid slot, exact timestamp and meter; conflicts fail safely.

A later normal primary can recover an older returned completed boundary under that boundary's own configured slot, while retaining the current endpoint's failure/missing status. It cannot manufacture measurements Bell does not return. Recovery is separately recorded in the audit as asset, measurement, outcome, shift date and shift.

The `bell_operating_hours` logger records primary/backup, schedule/expected timestamp, attempted, successful, failed, still-missing and recovered machine lists. Existing last-retrieval settings contain a concise summary. Backup runs once per slot, including failure; a future normal schedule remains available for recovery.

### Actual LAB results (read-only)

| Machine | Shift date | Start meter SAST | End meter SAST | Day hours | Night hours | Total |
|---|---|---|---|---:|---|---|
| EX546 |2026-11-25|06:00=31,170.80|18:00=31,178.00|7.20|Missing|—|
| IS0601 |2026-11-26|06:00=8,591.90|18:00=8,600.90|9.00|Missing|—|

EX546 and IS0601 readings measured26November18:00 but retrieved27November06:08 remain26November Day. Their stored legacy Night label does not alter the report. No historical labels/records were changed.

The audit independently cross-checked all19 numeric report shift cells against exact stored start/end meters. Five filtered Excel exports matched report rows exactly. All18 configured primary/backup due pairs were checked in memory using copies of actual LAB schedules. Klipfontein examples (other sites retain their own settings):

- Weekday Day27November18:05 → backup19:05 SAST.
- Weekday Night for27November: primary28November06:05 → backup07:05.
- Saturday Day28November18:05 → backup19:05.
- Saturday Night for28November: primary29November06:05 → backup07:05.
- Sunday Day29November14:00 → backup15:00.
- Sunday Night for29November: primary30November06:00 → backup07:00.

There are no Sunday measurement rows in the current LAB source population. Sunday calculations were verified with in-memory fixtures using actual schedule conventions, including a distinct Sunday18:00 starting meter and rejection when it is absent. The current scheduled Sunday pulls alone do not guarantee that18:00 starting measurement will be available; if Bell does not supply it, Night remains Missing. No extra pull/configuration was introduced.

Independent before/after hashes match for all118 Operating Hours records,18 schedules and fuel records. All23 smoke records are preserved byte-for-byte in the source snapshots. The read-only audit also hashes all seven source/schedule tables within its transaction. Bell non-hours/fuel and MPI outputs match the initial snapshot. Existing automatic Kobelco polling continued during the task, changing its latest row windows; its production code was untouched and the offline multi-OEM regression matrix passed. No claim is made that the live Kobelco dataset stayed frozen while polling continued.

### Validation

From `/home/juan/juan-bench/apps/engineering`:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python -m unittest engineering.controllers.test_machine_iot_measurement_hours engineering.controllers.test_machine_iot_bell engineering.controllers.test_machine_iot_report engineering.controllers.test_machine_iot_api_engine engineering.controllers.test_machine_iot_global_matrix engineering.controllers.test_machine_iot_bell_cells engineering.controllers.test_machine_iot_bell_pull engineering.controllers.test_bell_operating_hours engineering.controllers.test_bell_operating_hours_backup engineering.controllers.test_bell engineering.controllers.test_bell_client -q
node tests/test_machine_iot_api.cjs
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_bell_measurement_lab.py
/home/juan/juan-bench/env/bin/python -m py_compile engineering/controllers/bell_operating_hours.py engineering/controllers/machine_iot_bell.py engineering/controllers/machine_iot_reporting.py engineering/controllers/machine_iot_api_engine.py engineering/controllers/test_bell_operating_hours_backup.py engineering/controllers/test_machine_iot_measurement_hours.py tests/verify_bell_measurement_lab.py
node --check engineering/engineering/page/machine_iot_api/machine_iot_api.js
node --check tests/test_machine_iot_api.cjs
git diff --check
```

Results: **146 focused Python tests passed**, browser checks passed, read-only LAB audit passed, compilation/JavaScript syntax/diff checks passed. Independent review of report and scheduler identified the valid-hours/failed-probe issue; a failing regression was added before fixing it. Runtime reservation tests assert the parent settings save is never called and fuel marker values remain unchanged. No unrelated broad site-writing suites or live Bell pulls were run. Earlier pull-based LAB scripts describe superseded behavior; this task uses the new measurement-based LAB audit instead.

The confirmed LAB gunicorn master PID4120174 on port8007 received a graceful reload for the report. The scheduler service was not restarted or manually invoked. Its existing per-minute job loads the new Python scheduler implementation. The report endpoint remains authenticated (guest403).

Remaining data limitations: EX546 lacks its26November06:00 Night ending meter; IS0601 lacks its27November06:00 Night ending meter. Sunday endpoints are not present in LAB. These unavailable measurements are not invented or replaced with zero. No implementation blocker remains; live OEM delivery/recovery was intentionally not tested, as requested.
