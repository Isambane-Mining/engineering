# Engineering Legals Historical Migration

## Execution architecture

The historical attachment migration is registered as a
post-model-sync Frappe patch:

engineering.patches.engineering_legals_migration

Frappe owns the final database commit and Patch Log.

The previous independent transaction executors have been
removed. Preparation and reference scanning remain read-only.

## Deployment prerequisites

Do not deploy to a site with outstanding migration candidates
until its migration manifest and maintenance window are approved.

Before execution:

1. Verify the destination site and deployed source revision.
2. Identify historical public attachments and missing linkage.
3. Prepare fresh destination-specific migration plans.
4. Review external references and business ownership.
5. Stop conflicting background activity and enable maintenance.
6. Create and verify database and attachment backups.
7. Verify backup restoration readiness.
8. Obtain explicit approval for migrations and held exceptions.

Never reuse a LAB manifest on LIVE.

## Approved manifest

Store the approved manifest in:

private/engineering_legals_migration/approved_manifest.json

The directory must be privately owned by the executing
service account and inaccessible to other users.

The manifest contains:

- schema_version: 1
- site
- approved: true
- references_verified: true
- maintenance_confirmed: true
- database_backup: path and sha256
- privacy: approved migration groups
- linkage: approved historical linkage repairs
- held: explicitly reviewed unresolved references

Privacy entries contain the mode, fresh plan, approval
digest and verified attachment backup path.

Supported privacy modes:

- native
- shared_hash
- isolated

Linkage entries contain the target doctype and name,
source_file, approval_digest, backup and business_verified.

Each held entry requires doctype, name, url and reason.

Every current migration candidate must be classified exactly
once. Held exceptions must not be used to bypass legitimate
migration work.

Set engineering_legals_migration_manifest_sha256 in the
destination site configuration to the approved manifest digest.

Do not store manifests, backups or confidential attachment
information in Git.

## Empty migration

A site with no outstanding migration candidates, no approval
checksum and no existing migration directory may complete
without migration changes.

## Execution

After approval and maintenance preparation, execute the normal
Frappe site migration under the authorized deployment account.

Do not invoke the removed standalone execution functions.

## Post-commit reconciliation

Before restoring normal operations, verify:

- Successful native Patch Log entry.
- All approved parent attachment references.
- Original public URLs removed for migrated groups.
- Private attachment SHA-256 and file size.
- Exact File metadata and attachment linkage.
- Unrelated shared File records preserved.
- Expected historical linkage repairs completed.
- Held exceptions unchanged and recorded.
- Authenticated authorized and unauthorized attachment access.
- SharePoint synchronization operates correctly.

Pre-commit validation checks physical file identity. The
post-commit checks must confirm the final committed state.

A successful Patch Log alone is not sufficient acceptance.

## Interrupted or uncertain migration

The patch records durable migration intent before mutation.

If execution fails or the commit outcome is uncertain:

1. Keep the site in controlled maintenance.
2. Preserve migration_intent.json and all backups.
3. Inspect Patch Log, database references and physical files.
4. Establish whether the transaction committed or rolled back.
5. Reconcile against the original approved migration plans.
6. Obtain authorization before recovery or another execution.

Never blindly delete the intent file, rerun the migration,
or restore files without confirming the database state.

## Security acceptance

Native File ownership and sharing behaviour must be considered
when approving access rules.

Sampled permission checks and unit tests are not substitutes
for authenticated HTTP access verification.

## Approval

LAB acceptance must be completed before LIVE deployment.

Production execution requires the responsible manager's
authorization.
