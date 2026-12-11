> **Updated migration architecture:** Historical execution now uses a single native Frappe patch. For deployment, approval and recovery instructions, see [the native migration runbook](engineering_legals_native_patch_runbook.md). Previous standalone execution instructions are superseded.

# Engineering Legals Historical Attachment Migration

## Scope

Included in PR #180:
- Missing File linkage repair.
- Historical public-to-private attachment migration.
- Shared content hash protection.
- Isolated private destinations for filename conflicts.
- Reference preflight and approval-controlled execution.
- Persistent migration journal and recovery controls.

## Safety requirements

Migration is not executed automatically during deployment.

Before execution:
1. Generate a fresh inventory on the destination site.
2. Verify physical files and content hashes.
3. Review document ownership and business association.
4. Check structured references and review external consumers.
5. Approve the current migration plan.
6. Verify database and physical file backups.
7. Establish an isolated maintenance window.
8. Prevent concurrent users, scheduled jobs and other writers.

Do not reuse LAB migration manifests on production.
Do not commit business records or migration manifests to Git.

## Execution

Use the migration execution controller for one approved
attachment group per transaction.

Verify physical content, File metadata and parent references
before committing.

Maintain the execution journal outside the repository.

Stop on any failed validation or unexpected migration state.

Shared-hash plans must be refreshed when related attachment
groups change.

Independent native bulk execution is supported.

Use a fresh approved batch manifest, distinct content hashes,
non-overlapping attachment references, verified database backup
and exact physical attachment backups.

Perform consolidated reference preflight during isolated
maintenance and revalidate each group immediately before execution.

Each group commits independently. Stop on the first failure.
Previously committed groups remain committed.

Reconcile execution journals and actual physical and database
state before preparing any replacement batch.

Shared-hash and isolated migrations require separate planning.

## Recovery

Before commit, roll back the database transaction and verify
physical file restoration.

If commit status is uncertain, reconcile the database,
physical files and execution journal before retrying.

Do not blindly rerun interrupted migrations.

Recovery from process termination may require restoration
using the verified backup.

## Acceptance

- Original file content preserved.
- No unnecessary additional physical copies.
- All legitimate document references preserved.
- Unrelated File records unchanged.
- Public access removed for migrated URLs.
- Authorized private attachment access confirmed.
- Unauthorized attachment access denied.
- SharePoint synchronization verified.
- Held and failed records reconciled.

## Outstanding exceptions

Unlinked metadata and unsupported attachment associations
require individual business verification.

Missing physical files require recovery from a verified backup
or original document.

Identical content available under another public URL requires
additional security and ownership review.

The structured reference scanner does not guarantee detection
of embedded links, external consumers or custom code.

## Supplier attachment security and acceptance

### Authorization

- Restrict Supplier access to Engineering Legals records associated
  with their authorized supplier asset assignments.
- Restrict Supplier Portal Draft access to the owning portal user.
- Preserve the existing Engineering Manager and System Manager
  handling for Engineering Legals.
- Apply Supplier draft ownership restrictions to Supplier users,
  including users with combined roles.
- Align supplier report authorization with the supplier assignment
  resolver used by capture and transfer.
- Contact-only supplier associations are not a substitute for an
  authorized supplier assignment.
- Protect File access, private URL reuse, metadata mutations and
  document sharing against unauthorized access.
- Prevent transferred Supplier drafts from being modified or
  transferred repeatedly.

### Attachment integrity

- Require valid, accessible private attachments for new or changed
  attachment references.
- Reuse an existing owned temporary File record when completing
  an authorized attachment linkage.
- Restrict the linkage exception to the previously validated
  attachment, authorized parent and unambiguous private File record.
- Preserve separate draft and ERP File metadata while reusing the
  same physical PDF.
- Roll back failed portal saves so that a parent attachment reference
  cannot remain partially saved after a linkage failure.
- Preserve native Frappe behavior without modifying Frappe core.

### LAB acceptance

- All 163 Engineering Legals Python regression tests passed.
- The existing JavaScript regression suites passed before the final
  Python-only attachment correction.
- The original attachment linkage failure was reproduced and the
  corrected controller transition was verified against LAB.
- An authenticated rejected portal save preserved the original
  database state.
- The committed Supplier draft and ERP transfer were reconciled.
- Both records retained valid private File metadata referencing
  one physical PDF.
- All 14 final transferred-record and security checks passed.
- Repeat transfer did not create a duplicate ERP record.
- Modification of the transferred draft was denied.
- Authorized Supplier PDF access succeeded.
- Unauthorized Supplier and Guest PDF access was denied.
- Temporary acceptance accounts were disabled and API credentials
  revoked after testing.

### Outstanding acceptance and production controls

- Normal authenticated session form submission has passed
  server-side HTTPS acceptance. Interactive browser JavaScript
  execution remains outside the automated acceptance scope.
- The original first-time transfer HTTP response was not retained.
  The committed ERP record and File linkages were reconciled instead.
- Actual SharePoint delivery requires verification against an
  approved configured environment.
- Historical migration exceptions require individual business
  verification and approval.
- Missing physical certificates require verified source recovery.
- LAB migration manifests must not be reused for production.
- Production requires a fresh inventory, preview, backup,
  approved execution manifest and post-execution reconciliation.
- Production migration is not automatically executed by deployment.
- Synthetic acceptance fixtures must be cleaned up after the
  outstanding acceptance checks have been completed.

## Supplier portal CSRF acceptance

- Initialize the CSRF token using Frappe's native session API.
- Render the generated token in the existing Supplier portal form.
- Preserve authentication, role restrictions and CSRF enforcement.
- No Frappe core modifications or security bypasses are required.
- All 168 Python regression tests passed, including five new
  targeted CSRF regression tests.
- Authenticated HTTPS acceptance verified the rendered token
  against the native hashed Frappe session.
- An invalid token returned HTTP 400 with the entire draft unchanged.
- The equivalent valid form submission returned HTTP 301 and
  committed the expected draft values.
- Private attachment linkage and physical PDF integrity were preserved.
- All 18 final session acceptance checks passed.
- Temporary accounts were disabled and API credentials revoked.
- Interactive browser JavaScript and actual SharePoint delivery
  remain separate acceptance requirements.

## Internal Engineering User attachment authorization

The installed Frappe version can authorize private PDF downloads
through a readable Engineering Legals parent while its general
File permission check denies access to the File metadata.

The Engineering Legals attachment controller now provides a
narrowly scoped authorization path for internal non-Supplier
users reusing an existing ERP-linked private attachment.

Authorization requires:

- An Engineering Legals destination.
- An existing Engineering Legals source parent.
- Exact attach_paper field and private File URL agreement.
- Direct source parent read permission without relying on sharing.
- Successful native File download authorization.

The authorization is checked during initial validation and again
before completing attachment linkage. Existing authorization for
temporary uploads and Supplier users remains unchanged.

Supplier users, including mixed-role Supplier users, cannot use
the new internal authorization exception.

No native Frappe code or role permission configuration is changed.

LAB verification completed:

- 178 Python regression tests passed.
- 28 authenticated Engineering acceptance checks passed.
- Existing ERP attachment reuse succeeded.
- Fresh private upload and ERP record creation succeeded.
- Unauthorized Supplier-only attachment reuse was denied.
- Supplier, mixed-role Supplier and guest restrictions passed.
- Physical attachment identity and SHA-256 content were preserved.
- All five temporary accounts were disabled and credentials revoked.

Interactive browser JavaScript acceptance and actual SharePoint
delivery remain outside the completed automated acceptance scope.
