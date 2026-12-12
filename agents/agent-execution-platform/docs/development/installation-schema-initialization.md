# Fresh application schema initialization

The private original-database initializer creates the application schema before
creating the platform anchor and journal attachment. Schema creation has separate
custodian authority and a separate retained dispatch witness. No enrollment,
activation, public installer command or admission permission follows.

## Original inputs

The existing protected original, journal and database authorities still apply.
The custodian also retains canonical `application-schema-authority.json` with:

- `format`: `aep.installation-schema-authority.v1`.
- `database_authority_sha256`: the exact retained database authority.
- `operation_id`: distinct from reservation, journal and database operations.
- `release_manifest_sha256`: the original signed release manifest.
- `migration_artifact_id` and `migration_manifest_sha256`: the exact migration
  sidecar instance and its captured bytes.
- `wheel_artifact_id` and `wheel_sha256`: the exact ordinary application wheel.

These inputs authorize only creation from an absent `aep` schema. Existing
credentials alone grant no creation permission. Passwords stay in protected
runtime files and inherited descriptors; neither values nor secret-derived
hashes enter the schema records. Custodian issuance remains an operational
prerequisite, not an effect of this initializer.

The ordinary wheel and sidecar must belong to the same authenticated release
and selected dependency closure as the issuer and journal inputs. Each invocation
verifies those original signatures and captures their exact bytes. A fixed
isolated child verifies every captured first-party file before importing the
schema runner. The trusted interpreter, full locked third-party environment and
native libraries remain separate prerequisites.

## Dispatch and reconciliation

The retained `schema_initializations/<JournalIdentity SHA-256>` record has three
phases. The record binds the complete planned schema projection and original
journal lineage.

| Phase | Permitted behavior |
| --- | --- |
| `prepared` | Read-only absence preflight and a conditional dispatch transition. |
| `sql_dispatched` | Read-only reconciliation; no second creation attempt. |
| `complete` | Fresh read-only verification on every replay. |

Only the invocation receiving an acknowledged conditional transition to
`sql_dispatched` may send one create. A lost transition reply grants no send.
After dispatch, even a known rollback cannot restore permission. Missing,
partial, different or restored state remains unresolved for separately selected
recovery. A local success receipt is never accepted as authority.

The create transaction checks the migration role and database owner, takes the
foundation migration advisory lock, requires schema absence, and runs all 62
canonical application migrations. It writes the exact version/checksum pairs
and singleton provenance in the same transaction. Fresh schema postconditions
version 12 grant the runtime role SELECT only on ledger `version`, checksum
`version`/`checksum`, schema-origin `singleton`/`origin`, and platform
`original_installation` and `mutation_seal`. Existing authentication column grants
remain unchanged. The nullable seal and exact source-mutation guards enforce the
[irreversible local mutation boundary](installation-mutation-seal.md), including
verified journal acknowledgment draining after sealing.
Runtime receives no table-wide metadata privilege, metadata mutation, DDL or
grant option; PUBLIC remains excluded. Mutation triggers preserve the records.
Historical migrations 1–56 are unchanged. Earlier projections are rejected;
this operation does not upgrade, backfill or adopt existing databases.

Migration 54 adds the inert extension installation and validation records.
Fresh-schema checks also require their six forced-RLS tables, exact guard and
deferred consistency functions and triggers, and narrow runtime privileges.
The runtime cannot write the upload reference flag directly; the live installation
references derive it. These checks preserve the schema boundary without granting
extension activation or execution authority. Migration 55 adds immutable
qualification claims and observations. Postconditions verify forced RLS and the
exact sole scope policy on each table, including its name, commands, roles,
permissiveness and both tenant/project predicates. Missing, additional or changed
policies refuse preflight. Narrow grants, exact guard functions and deferred
consistency triggers on both relations and upload transfer attempts are also
verified. See
[extension installation](extension-installation.md) for the selected lifecycle.

Migration 56 adds separate immutable
[project configuration review evidence](project-configuration-evidence.md), with a
project foreign key, forced tenant/project RLS and no PUBLIC/runtime privileges.
Fresh-schema checks require exact bounded byte/hash constraints, scoped/global
uniqueness, policy and ACL definitions, UPDATE/DELETE/TRUNCATE guards and the four
enabled internal foreign-key triggers across both related tables. The metadata
version is mandatory. Retention grants no enrollment or activation authority.

Migration 57 adds the empty private
[domain spending participant](domain-budget-reservations.md). Fresh application
postconditions verify exact columns/defaults, constraints/indexes, forced scope
policies, ACLs, function bodies/security attributes and enabled triggers. Runtime
gets scoped reads and only the fixed reservation function; protected allocation,
envelope and fence ownership remain unavailable through ordinary runtime paths.
The equivalent knowledge/memory installation does not inherit application schema
provenance. These tables provide no allocation or spending authority.

A separate child must read back the exact migration ledger, all checksums and
provenance, with fixed catalog predicates. The lifecycle then publishes complete
witness state. Every original-anchor transaction independently repeats the schema
checks under the foundation lock before taking the platform lock. The existing
anchor origin grammar remains unchanged.

The private `verify_runtime_original` predicate uses the same schema verifier
inside the caller's active runtime transaction. Both login and effective identity
must be the bound runtime role, with no role memberships. A tuple cursor preserves
the caller's row factory. Existing SQL bounds and foundation-before-platform
locking protect exact schema, original anchor, recovery generation and journal-pin
readback. Extra, missing or grantable metadata privileges fail verification.
Guard functions must belong to the explicit database owner, regardless of caller.

This predicate never connects, changes roles or repairs state. Its caller still
owns authenticated original inputs, TLS, cancellation, the dependent operation
and commit. Supplied projections and a successful check grant no permission.
Mandatory runtime authentication and protected credential integration remain
unfinished.

## Limits and evidence

The operation uses the original 420-second aggregate deadline, 10-second SQL
transaction bound, explicit TLS/SCRAM connection parameters, protected CA and
credential descriptors, and retained child cleanup. An uncertain cleanup blocks
success and retains the actual owner. Cancellation and expiry are checked again
after cleanup.

Catalog checks cover the required owners, columns, RLS flags, guards and privilege
exclusions. They are not a full catalog fingerprint or a proof of physical
PostgreSQL incarnation. Cooperative advisory locking cannot fence arbitrary
privileged writers; hostname TLS cannot distinguish a restored clone. The
existing trusted-host and independently retained witness assumptions still apply.

Fresh-schema trials provision only roles, databases and TLS before product use.
They leave application schema and anchor rows absent and pass a real ordinary
wheel through the actual signed issuer/journal chain. SQL-component tests may
establish synthetic prerequisites explicitly, but do not prove authenticated
schema creation. Source and ordinary installed-package results are separate.
Operational custodian issuance, live Kubernetes/Nebius, retention, recovery,
enrollment and combined installation remain outside these local proofs.

Migration 58 adds repository revisions and heads with exact canonical configuration,
connection scope, forced RLS, immutable history and a deferred committed-head guard.
Postconditions 8 check their exact columns, constraints (including the deferred
trigger constraint), indexes, policies, function definitions and runtime/PUBLIC
privileges. Historical migrations remain unchanged.

Migration 59 adds immutable artifact-destination revisions and heads. Postconditions
9 retain predecessor checks and verify exact destination columns, constraints,
trigger constraints, indexes, RLS, function bodies, triggers and grants. These checks
prove draft storage shape, not provider qualification or publication authority.
