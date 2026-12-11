# Protected project configuration review evidence

The internal `retain_project_configuration_evidence` owner retains authenticated
historical project approval in `aep.project_configuration_evidence`. It accepts
original configuration/release bytes and independent repository review inputs.
Direct Git review is supported without a ConfigurationChange service. No HTTP
route, browser policy selector, desired-head update, import, enrollment,
qualification or activation is added by this component.

## Current authority

The caller supplies the actual Domain and authenticated Request. The existing
session context requires both `project.integrations.manage` and
`project.credentials.manage`, with no browser-activity refresh. A private,
nonserializable admission record carries the principal and session hash only in
memory; it grants no authority by itself and is never retained in evidence.

The protected writer authenticates the configured migration identity, requires
the Domain's exact application-database binding and resolves the actual current
session, project and grants on that same connection. Matching database names
alone do not prove physical database identity. Authority is checked before
historical replay, between external phases, after lock waits and before commit.
The exact-scope resolver repeats current authorization before returning detached
historical bytes. Tenant/session locks precede operation and project-evidence locks.

## Original signatures and review

Closed, bounded input capture detaches original bytes, public trust configuration
and review policy. The operator supplies policy, repository binding, reader
SecretRef, ephemeral reader credential and TLS trust; the browser cannot choose
a weaker policy. Reader credentials and executable paths are not retained.
Configuration and release signatures are independently verified before the
existing GitHub reader obtains two agreeing observations of the merged change,
reviewers, policy and original Git objects. The pure join binds the authenticated
configuration to those observed repository bytes and the exact project scope.

Each selected-scope native declaration is compared with its immutable database
revision, including scope, identity, revision, canonical configuration, digest,
connection and original stored record. Native profiles, repository bindings and
artifact destinations use distinct closed configuration shapes and exact revision
readers. Destination visibility/conflict settings remain intent, with null draft
evidence references. A later head,
profile disablement or connection disconnection does not
rewrite historical evidence. Other project declarations grant no authority to
the selected project. Historical approval does not establish current applicability.

Signature verification and provider I/O run without an open database transaction
or privileged local role. Cancellation, expiry, authority loss or failed insertion
prevents a successful receipt. The receipt is returned only after commit; a retry
must resolve current authority before reading any retained result.

## Immutable storage and replay

Migration 56 creates a separate project history table. It preserves the
deployment-only migration-31 owner and all historical migrations. The table has a
real project foreign key, forced tenant/project RLS, no PUBLIC or runtime SQL
grants, scoped review/artifact uniqueness and globally unique operation IDs.
Bounds and hashes bind identity columns, metadata bytes and retained originals.
The metadata version is mandatory; UPDATE, DELETE and TRUNCATE are prohibited.

Fresh-schema postconditions version 6 check exact columns, constraints, indexes,
policy, grants, guard functions and triggers. They also verify all four internal
foreign-key triggers on the referencing and referenced tables, including their
enabled state. A validated foreign-key catalog entry alone is insufficient.

Replay identity includes the action/version, actor, project/environment scope,
operation/evidence IDs, original bytes, public trust and review intent. It excludes
ephemeral reader credentials, executable paths and provider observation times.
An exact replay returns its retained receipt after current authorization. Changed
intent, reused scoped evidence identities and competing operations fail closed.
Concurrent identical requests retain one result; conflicting intents cannot both
commit. Returned history is detached and grants no current execution authority.

## Verification boundary

Unit tests cover closed original capture, signed project evidence, scope binding,
semantic replay, detachment and admission-context exit. Local backend tests use
actual project sessions, product-created native revisions, independently signed
configuration/release inputs, controlled HTTPS Git review and PostgreSQL.
They exercise historical revisions, authorization changes, expiry during lock
waits, atomic commit failure, conflicting writes, resolver isolation and immutable
storage. Schema fault trials separately alter catalogs and verify refusal.

These are local component checks. They do not qualify a real GitHub repository,
prove another provider adapter, activate a native profile or complete GRA-01,
SLICE016 or the full accepted implementation plan. Repository qualification,
connection enrollment, current applicability and activation remain separate owners.
