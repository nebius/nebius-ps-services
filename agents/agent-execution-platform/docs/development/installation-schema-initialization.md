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

## Selected authenticated application context

Prepare a fixed fresh-installation context from the existing authenticated
database lineage. The private producer borrows the original profile's exact
three domain bindings and `application_service_database_binding`, joined to the
authenticated deployment/environment. It retains the complete database origin
and schema projection, including release, captured migration manifest, wheel,
package files, runtime lock, target/postconditions and unit-checksum identities.

The context is closed installation data under the existing child-dispatch
custody, not a bearer grant. The parent derives it from the original lineage;
callers cannot supply a dictionary as authority. Carry it only in the schema
child's bounded private-descriptor request. Preserve the generic database
payload, credential channel, current lineage rechecks, deadlines, cancellation
and owned-child cleanup. The child validates the exact projection against its
already captured schema/package inputs before opening the SQL connection.
Knowledge and Memory retain their existing behavior with an explicit absent
application context. Use one canonical schema-child interface without fallback.

The context transport was verified against M71 and postconditions v21 before
Archive registration. It preserves the historical migrations and cannot upgrade
an existing schema. The Archive adapter below uses the same owned migration
connection and transaction. The URL/binding-only path stops at M71 and
`apply_installation` remains unavailable.

Required controls reject profile/service/domain/scope/package mismatches before
SQL dispatch, caller-created authority, stale lineage, cancellation and unjoined
children. Preserve generic database transport, nonapplication behavior,
historical checksums and existing-schema refusal. Pure and simulated transport
tests establish mechanics only; signed installation and runtime proof remain
separate. DDL context supplies neither Case producer admission nor Knowledge
grant-write authority.

The nine-path source component is integrated. Independent review confirms the
schema and complete-origin type corrections. Worker and actual destination
cohorts each pass the same 234 distinct pure/simulated cases and 702 phases;
overlapping runs are not additive. Retained controls demonstrate the original
boolean/integral-float gaps and their repairs before capture or connection.
Historical migrations, generic transport and nonapplication behavior remain
preserved. The first destination harness omitted two selectors while declaring
the full denominator; its 153 passing cases and failed harness verdict remain
retained, followed by the corrected full cohort. Native child, SQL, installed
and runtime qualification remain open.

## Selected fresh Application Archive registration

Fresh Application installations now register M72 and postconditions v22 through
one adapter that requires authenticated installation context. Knowledge and
Memory remain at migration 3 and postconditions v2. Amount, custody, funding,
notification and Case successors remain separate contributions.

The combined source passed 1,013 distinct unit tests covering the adapter,
installation, migration inventory and dependent callers. All 71 earlier records
and 118 historical source files were preserved. The M72 checksum matched the
frozen 49-file input. The two historical catalog controls use M71 and v21.
They were collected only. Native SQL, signed installation, installed-package
verification and runtime qualification remain open.

The canonical creation path is SchemaChildOwner -> installation_schema_child.execute
-> existing transaction -> installation_schema.create_schema(connection, payload,
application_context) -> application_installation_migrations.migrate_fresh_application(
connection, ledger, payload, application_context). Use this single creation
signature without overload or fallback. Application observation retains
verify_schema(connection, binding, projection). Nonapplication creation uses its
explicit existing branch and absent application context.

Before DDL, validate the exact private context against the captured payload,
application scope, target72/postconditions22 and exactly72 unit records. Use the
existing migration connection, owner identity and transaction; no factory,
callback, alternative contributor or caller-selected version. Initial creation
requires an empty newly created ledger, executes preserved M1–M71 and verifies
the complete ordinary catalog, then calls the frozen Archive contributor directly.
Internal exact M72 replay uses the existing complete verifier without mutation;
partial/unexpected suffixes refuse. The outer fresh path continues to reject
every existing schema. The context-free URL/binding migrate_application remains
limited to M1–M71 and its M71 verifier even when the current inventory includes72.

Preserve every M1–M71 metadata/source checksum and the existing sorted49-path M72
unit closure, entrypoint and checksum preimage. Do not add the new adapter/context
to that frozen unit closure. Bind their complete bytes, current schema/child/
bootstrap and dependencies through the signed whole-wheel file manifest and
package_files_sha256. Captured-package verification and loaded-module-origin
checks remain mandatory; missing or substituted adapter/context bytes refuse.

Installed postconditions require exact ledger/checksum rows1–72, captured
projection, one matching provenance original and checksum version constraint1–72.
Use the existing M72 installed verifier's complete reverse comparison, fixed
unit metadata and actual source hashes. Require exactly the frozen182 relations
plus application_migration_checksums and application_schema_origin. Copy that
exact declaration into the installation owner; do not add a runtime dependency
on Case census or replace exact comparison with a count. Preserve owner, ACL,
RLS, mutation seals, immutable provenance and metadata-read restrictions.

Preserve the foundation lock and caller transaction, Archive relation-lock order
and post-wait predecessor verification. Write final checksums/provenance and
verify the installed catalog before commit. Deadline/cancellation/lineage and
owned-child cleanup remain enforced. Ambiguous commit or post-commit expiry stays
uncertain; never label it clean rollback or blindly resend.

Preserve historical test meaning through an explicit test-only M71/v21 schema
snapshot, not a production legacy overload. Historical M69/M70/M71 fixtures keep
their targets, catalog assertions and failures. Current fresh tests use explicit
synthetic context and label component mechanics. Cover rollback at Archive DDL,
ledger, checksum, provenance and final-verification boundaries; exact replay;
partial suffixes; unknown catalog objects; source/privilege/RLS/provenance drift;
existing-schema refusal; expiry after waits; cancellation; unjoined children and
uncertain commit. Current apply_installation remains unavailable. Native SQL,
signed/installed and runtime qualification require separate declared evidence.
