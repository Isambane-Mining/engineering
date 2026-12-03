# Bell Fuel backup on LAB

Add one independently marked backup per configured primary at +60 minutes, retaining its shift start date and end. Keep the current cron and primary window. A deferred backup remains due until the next site primary (maximum 24 hours). Filter exact accepted successes before HTTP; bypass the reporting backoff only for backup machines still unresolved. Reuse Fuel Import History and its idempotent per-job attempts.

Reserve a 300-second Fuel batch interval before authentication using site-scoped Redis, respecting the existing manual button reservation without blocking on the scheduler's own database lock. Keep the separate Fleet guard untouched. Admission failures are job outcomes, never machine failures, and restore the reserved schedule marker only before HTTP begins.

Verify via the real LAB scheduler and rolled-back future fixtures with mocked Bell responses: failed and partial recovery, all-success skip, zero, repeated checks, cooldown deferral, Sunday and overnight endpoints. Run existing Fuel/diagnostics and shared Hours tests. No commit, push, production, schema migration or backfill.

## Verification

125 Bell unit tests; 8 new LAB backup/admission regressions, 8 existing LAB Fuel history tests, 11 shared Hours/Results tests and 1 real diagnostic persistence test passed. Bell HTTP was mocked; future fixtures rolled back. Concurrent admission accepted one of six callers. Actual Redis interval rejected at 299 seconds and admitted at 300. Test suites sharing fixture keys ran sequentially after an initial contention failure. LAB Gunicorn reloaded gracefully (25 workers), ping returned pong. No cron, child pull-time, schema, automatic backfill, commit, push or production change.

Review found and fixed queued manual ownership propagation in run_reserved, with a regression ensuring the queued Fuel & Operating Hours worker is admitted using its validated reservation. Primary and backup reservations use distinct keys in the existing marker field; backup is handled once even if readings remain missing. A cooldown deferral restores the previous marker with compare-and-set and retains eligibility until the next site primary, capped at 24 hours.
