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
