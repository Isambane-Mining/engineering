# Bell shared scheduled Fleet snapshot

Goal: LAB branch juan only. At each existing Operating Hours site/shift attempt,
fetch Fleet once, upsert Bell Results for the due sites, and import Operating Hours
from the same snapshot. Keep manual Sync Now and the blank-hours fix intact.

Implementation: extend the current scheduled pull in bell_operating_hours.py;
add a scheduled snapshot writer in bell.py reusing _store_result and _status.
Use per-record savepoints for Results, and isolate Hours record writes too.
Keep the current scheduler reservation and physical measurement deduplication.
No schema changes, separate schedule, commits, pushes, or production actions.

- [x] Add failing LAB regressions for shared request, site scope, retry, status,
      Results write failure and Hours write failure, plus manual Sync Now.
- [x] Implement snapshot sharing and independent writes using existing helpers.
- [x] Run Bell offline and LAB database regressions, including blank/zero hours.
- [x] Replay an existing LAB schedule using real Fleet data, verify counts/status
      and no duplicate daily Results or successful hour measurements on retry.
- [x] Review focused changes and report saved records and remaining issues.

Validation: 73 offline Bell tests and 11 LAB persistence tests pass. LAB tests
include the existing blank/zero-hour regression, shared scheduler entry point,
backup with complete Hours, API failure, per-dataset write failures, ambiguous
machine records, site scope, retry deduplication, and manual Sync Now. Synthetic
writes are rolled back. Independent focused review passed.

Live replay: first real Fleet POST returned HTTP 405, so Results status correctly
remained Failed and six failed Hours attempts were retained with NULL hours.
The cooldown-respecting retry succeeded: exactly one Fleet HTTP POST created
25 daily Results and six NULL-hour failure records; 19 canonical successful
Hours endpoints were skipped. All 157 pre-existing Hours rows stayed unchanged.
The reserved scheduler retry made no request and created no rows. Results status
is Success (25 created, 0 updated, 0 failed); Hours remains Partial because six
Bell meters do not match the expected endpoint.

Final live counts: Bell Results 50 (25 old + 25 dated 30 November); Hours 163.
Both live replays retained six failed attempt audit rows each, including the
initial HTTP 405 attempt. No synthetic fixtures remain; no commits, pushes,
production changes, settings changes, or schema migrations were performed.
