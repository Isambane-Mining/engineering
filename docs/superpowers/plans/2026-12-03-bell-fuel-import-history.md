# Bell Fuel Import History — LAB juan

Authorized scope: implement the Operating Hours record/history pattern for Fuel, preserving schedule, cooldown, diagnostics and historical IDs. No commit, push or production changes.

1. Add a read-only Fuel Import Attempt child DocType and expected shift identity/bounds to Fuel. Keep nullable accepted litres; validate successful litres including zero and exact expected endpoints. Guard parent and direct-child history writes.
2. Add fuel record/history persistence using transaction-held identity locks, stable job identities and exact matching. Adopt exact legacy successes lazily, preserve their IDs and diagnostics, and supersede exact duplicates without deleting them. Never match failure dates alone. Preserve raw off-slot timestamps and flag unknown measurement periods.
3. Extend the existing importer through a Fuel implementation that reuses HTTP retrieval, diagnostics and status helpers. Match current/past pending shift endpoints exactly. Isolate machine errors, record Failed attempts when possible, keep global authentication errors at job level. Keep scheduler and admission/cooldown functions unchanged.
4. Filter superseded Fuel rows from default list/report and IoT views. Keep unverified periods unclassified in fuel views.
5. Verify missing/failed-to-success on the same ID, zero, stale-after-success, job retry and concurrent worker deduplication, distinct shifts, raw midnight measurements, lazy legacy reuse, readonly history and credential-safe diagnostic persistence. Sync schema on LAB and isolated test site only. Roll back transactional fixtures and explicitly remove own MyISAM Error Log fixtures. Reload LAB workers and verify health; stop before commit/push.
