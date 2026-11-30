# Permanent Bell Operating Hours measurement deduplication (LAB / juan)

Identity is SHA256 of a versioned canonical JSON tuple (Site, ERP Asset, exact SAST Bell measurement timestamp). It excludes slot/run/retrieval/name/meter values. Keep existing reading_key slot identity unchanged. Unique nullable measurement_identity belongs only to canonical successful valid measurements; duplicate_of links historical copies without renaming/deleting them. Conflicting historical meters are explicitly marked measurement_conflict and excluded rather than choosing a winner.

Implementation plan:
1. Inspect existing slot importer, actual LAB groups/references/indexes and migration conventions; snapshot source rows/indexes and protected metadata before DB changes.
2. Test shared identity, naming, importer duplicate/conflict/race behavior; migration agent separately tests deterministic canonical selection and conflict preservation.
3. Add unique field and duplicate/conflict metadata. Backfill standard-name-first / earliest-retrieval canonical selection. Preserve all pre-existing fields including name, record_title, reading_key, values, timestamps and modified. Register a post-model-sync patch.
4. Route primary, backup, manual and recovery inserts through one physical-identity guard and DB unique constraint. Name new readings from configured measurement boundaries only; explicitly Unclassified for off-boundary times. Never append scheduler/hash suffixes to successful document names. A genuine distinct measurement whose required title collides with an immutable historical ID must fail explicitly rather than invent a suffix or overwrite.
5. Exclude duplicate/conflict rows from Bell operational source population and endpoint calculations; retain Failed attempts and five-column Missing/Failed/Excel behavior. Protect direct new DocType inserts with identity/title assignment.
6. Run focused offline tests; dry-run actual LAB migration. Create private backup, sync only the reading DocType and execute only this patch under scheduler/manual locks. No full bench migration or live API pull. Verify preserved data, idempotency, unique index and real DB duplicate rejection using rolled-back savepoints.
7. Validate actual report/export calculations and hashes of schedules/fuel, document counts/conflicts and results. No production, credentials, scheduler-time, branch, commit, push or existing backup changes.

## Applied LAB result

Host `isex2.isambane.co.za`, bench `/home/juan/juan-bench`, site `juan.isambane.co.za`, branch `juan` verified. Synced only `Bell Operating Hours Reading` and ran only `engineering.patches.backfill_bell_measurement_identity` through Frappe's patch handler. The patch is recorded in Patch Log; no full bench migration or other pending patch was run.

- Documents before/after: **118 / 118**.
- Physical measurements/canonical identities: **66**.
- Identical measurement groups containing copies: **38**.
- Historical duplicate documents marked: **52**.
- Conflicting measurement groups: **0**.
- The earlier34group count covers classified boundaries. The current raw identity audit also includes four unclassified00:00 groups (EX538, IS0604, IS532, IS588), adding ten duplicate documents. Those groups received identity/link metadata only; no shift/date reclassification was performed.

Private0600backup:
`/home/juan/juan-bench/sites/juan.isambane.co.za/private/backups/bell_measurement_dedupe_20261127_131539.json.gz`

The backup contains all original reading columns, table definition/indexes, schedules, protected schedule/fuel hashes and the dry-run plan. Every original field in all118documents matches the backup, including IDs, names, record_title, reading_key, meters, shift fields, source timestamps, retrieval timestamps, creation and modified. Only measurement_identity, duplicate_of and measurement_conflict were added/backfilled. Schedule and fuel hashes also match. All23 smoke readings remain intact, identified by their original26November10:09retrieval timestamps; some stored labels/names/pull metadata had already changed before this task, so the existing read-only validator now identifies these records through that stable retrieval evidence rather than assuming their earlier labels.

## Shared identity, conflicts and names

`bell_measurement_identity.measurement_identity` hashes canonical JSON containing a version tag, exact Site, ERP Asset and Bell measurement datetime normalized to naive SAST with six fractional-second digits. Equivalent UTC/SAST timestamps produce the same identity. It includes no scheduler, reading key, retrieval timestamp, title, name, shift, meter or pull time.

Primary, backup, manual and recovery imports all call `_store_machine`, which uses this identity before slot-key handling. Same identity/same meter returns `duplicate` without writes; different meter or conflicting historical evidence raises a Bell measurement conflict. Existing canonical evidence must also match the physical tuple and successful status. A unique-insert race performs a current locking read and compares the winner's actual measurement and meter. It never treats an unrelated document-name/reading-key collision as a measurement duplicate.

The DocType's `before_insert` hook independently assigns the identity and standard title for every new successful document, normalizes the measurement timestamp, clears any supplied duplicate/conflict bypass flags and rejects existing/conflicting measurements. The database unique index is the final concurrent-insertion guard.

New successful document names and record_title use configured completed measurement boundaries:

- `IS0601 - 26-11-2026 - Day (18:00)`.
- `IS0601 - 25-11-2026 - Night (06:00)`.
- Sunday14:00uses the same Sunday's Day date.
- Off-boundary timestamps use an explicit `Unclassified` title and no invented shift/shift date, for example `IS0601 - 26-11-2026 - Unclassified (00:00)`.

No scheduler/pull-time/hash suffix is added to successful names. Existing historical IDs/titles remain unchanged, including nonstandard legacy names. A distinct physical measurement whose required standard title is already occupied, or whose full title exceeds140characters, fails clearly rather than renaming history, truncating the fleet identifier or inventing a suffix. Existing reading_key identity functions continue to track scheduler slots; the collision/recovery key remains separate from measurement_identity.

## Historical migration and operational reporting

The post-model-sync patch assigns identity only to a successful finite nonnegative-meter canonical record. An existing standard name wins; otherwise the earliest retrieval wins, with deterministic creation/name tie-breaks. Copies receive duplicate_of and NULL identity. Different valid meter values for one physical tuple flag every group member as measurement_conflict, assign no winning identity and retain all evidence. The pure plan and actual metadata state are idempotent.

The patch locks rows, changes only three new metadata columns, verifies every original field before commit and verifies a full-column unique index. It does not call reading save/rename/delete hooks. Existing external Link references were inspected before migration; none targeted this DocType. The new duplicate_of links point to existing canonical IDs and introduce no cycles or dangling references.

Bell report queries exclude duplicate_of/conflict rows in the database, independently of whether those fields are included by field permissions. Pure cumulative calculations also ignore flagged rows when called directly. Failed attempts remain available; valid Day/Night values, Missing/Failed badges, totals, date groups, pagination, details and five-column Excel behavior are preserved. No fuel or other OEM production path was changed.

## Database constraint verification

MariaDB `SHOW INDEX` confirms all three unique keys remain:

- PRIMARY(name).
- reading_key(reading_key).
- **measurement_identity(measurement_identity)**, non_unique=0, full column (no prefix).

A transaction savepoint attempted to assign one canonical identity to a second existing row's new metadata field. MariaDB rejected it with error1062. The savepoint was rolled back, and the original identity was verified unchanged. No test reading was inserted and no source field was modified. This verifies database enforcement independently of Python checks.

## Files changed in this task

1. `engineering/controllers/bell_measurement_identity.py` (new): shared pure identity, meter comparison and measurement naming.
2. `engineering/controllers/bell_operating_hours.py`: common identity guard across import modes, conflict/race handling and normal names; preserved slot keys and schedule times.
3. `engineering/engineering/doctype/bell_operating_hours_reading/bell_operating_hours_reading.json`: unique identity, duplicate Link and conflict Check metadata.
4. `engineering/engineering/doctype/bell_operating_hours_reading/bell_operating_hours_reading.py`: new successful-insert protection and naming.
5. `engineering/patches/backfill_bell_measurement_identity.py` (new): evidence-preserving canonical backfill.
6. `engineering/patches.txt`: register the post-model-sync patch.
7. `engineering/controllers/machine_iot_reporting.py`: canonical-only database population filtering and metadata fields.
8. `engineering/controllers/machine_iot_bell.py`: direct calculation exclusion of marked duplicate/conflict inputs.
9. `engineering/controllers/test_bell_measurement_identity.py` (new): normalization/naming, cross-path duplicates, meter conflicts, unique races, direct controller hooks, calculations and field-permission exclusion.
10. `engineering/controllers/test_bell_measurement_migration.py` (new): canonical selection, conflicts, midnight preservation, idempotency and evidence preservation.
11. `engineering/controllers/test_bell_operating_hours.py`: meaningful legacy slot/collision tests adapted to physical identity and standard names; improved in-memory DB uniqueness/time/schedule support.
12. `engineering/controllers/test_bell_operating_hours_backup.py`: backup/recovery/failed/conflict assertions and schedule mocks aligned with shared identity.
13. `engineering/controllers/test_machine_iot_global_matrix.py`: model canonical metadata defaults and database exclusion filters faithfully.
14. `tests/verify_bell_measurement_identity_lab.py` (new): read-only live index/canonical/link/protected-evidence/report audit.
15. `tests/verify_bell_measurement_lab.py`: stable smoke-record identification compatible with pre-existing historical metadata corrections.
16. This report.

Other uncommitted work, including monthly assurance changes and all existing backups, was retained.

## Focused validation results

- **164 relevant Python tests passed, zero failed**: shared identity/migration, direct insertion hooks, existing Bell primary/backup/recovery/client suites and Machine IoT calculations/global matrix/cells/report suites.
- Existing Machine IoT browser checks passed.
- Python compilation, JavaScript syntax and `git diff --check` passed.
- New read-only LAB audit verifies118documents,66canonical measurements,52marked copies, zero conflicts, valid Links, idempotent plan, unique index and original-field preservation.
- Existing measurement LAB audit passes:19numeric shift cells cross-checked, five filtered Excel exports matched,18configured backup due-time pairs unchanged.
- EX54625November Day remains **7.20**; IS060126November Day remains **9.00**. Their missing Night values and unavailable totals are preserved.
- The review-found field-permission issue was reproduced before fixing it with database filters. Direct controller insertion tests were added to cover the hook that importer mocks bypass.

Commands from `/home/juan/juan-bench/apps/engineering`:

```bash
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python -m unittest engineering.controllers.test_bell_measurement_identity engineering.controllers.test_bell_measurement_migration engineering.controllers.test_machine_iot_measurement_hours engineering.controllers.test_machine_iot_bell engineering.controllers.test_machine_iot_report engineering.controllers.test_machine_iot_api_engine engineering.controllers.test_machine_iot_global_matrix engineering.controllers.test_machine_iot_bell_cells engineering.controllers.test_machine_iot_bell_pull engineering.controllers.test_bell_operating_hours engineering.controllers.test_bell_operating_hours_backup engineering.controllers.test_bell engineering.controllers.test_bell_client -q
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_bell_measurement_identity_lab.py --backup /home/juan/juan-bench/sites/juan.isambane.co.za/private/backups/bell_measurement_dedupe_20261127_131539.json.gz
PYTHONDONTWRITEBYTECODE=1 /home/juan/juan-bench/env/bin/python tests/verify_bell_measurement_lab.py
node tests/test_machine_iot_api.cjs
/home/juan/juan-bench/env/bin/python -m py_compile engineering/controllers/bell_measurement_identity.py engineering/controllers/bell_operating_hours.py engineering/controllers/machine_iot_bell.py engineering/controllers/machine_iot_reporting.py engineering/patches/backfill_bell_measurement_identity.py engineering/engineering/doctype/bell_operating_hours_reading/bell_operating_hours_reading.py engineering/controllers/test_bell_measurement_identity.py engineering/controllers/test_bell_measurement_migration.py tests/verify_bell_measurement_identity_lab.py tests/verify_bell_measurement_lab.py
node --check engineering/engineering/page/machine_iot_api/machine_iot_api.js
node --check engineering/engineering/doctype/bell_operating_hours_reading/bell_operating_hours_reading_list.js
git diff --check
```

The targeted migration initially completed successfully but the first post-check compared SQL datetime objects against JSON strings. The verification script was corrected to normalize both representations; it confirmed zero original-field changes. The existing LAB audit's obsolete smoke-label assertion was also corrected to use retrieval evidence. Final validations are passing.

LAB web master PID386756 on port8007 was gracefully reloaded to load the canonical report behavior. No live Bell pull or scheduler execution was triggered. No scheduler times, credentials, fuel markers or production were changed. No branch creation, commit or push. No historical document was deleted or renamed. No implementation blocker remains; pre-existing missing Night/Sunday measurements still display Missing rather than invented hours.
