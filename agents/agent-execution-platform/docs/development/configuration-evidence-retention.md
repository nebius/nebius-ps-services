# Protected configuration evidence retention

The protected application migration identity can retain historical configuration
and merged-review evidence in one immutable deployment/environment row. This is a
local library operation, with no HTTP endpoint or runtime grant. It does not
reserve a desired generation, publish a current head, activate configuration,
qualify dependency closure or authenticate a worker.

`retain_configuration_evidence` accepts an idle, caller-owned application
migration connection, its validated database binding, three operation/evidence
identifiers and the closed raw-input dictionaries of the existing assembly and
merged-review owners. The review dictionary explicitly includes nullable
`prior_desired_commit_sha`. Public trust and mutable input objects are detached
before asynchronous observation. The common release manifest is stored once.

The owner authenticates before historical lookup. A matching operation returns
its original receipt without contacting the provider or rechecking signatures.
New retention closes this transaction before invoking both original signature
chains and the merged-content reader. It joins the signed review ID and **merge
commit**, payload, release, schema, policy and canonical intent. The reviewed head
is retained separately. Only the reader's existing direct-Git approved profile is
supported; no application-publication provenance is synthesized.

Commit reauthenticates, acquires the global operation lock followed by the
existing deployment/environment lock, checks bounds after waiting, and repeats
lookup before inserting. Conflicting operation intent or scoped evidence IDs
fail. All role and transaction settings are local; the connection returns idle.
Fixed error text contains no original document, credential or database detail.

`read_configuration_evidence` resolves `evidence_artifact_id` under the actual
migration identity and exact deployment/environment scope. This is a C10
historical resolver, separate from the tenant/project `Artifact` DTO. Returned
byte snapshots are immutable; receipt and normalized review projections are
detached. Historical hashes and byte relationships are checked before return.
They do not establish current review or grant import authority.

Migration 31 requires application migrations 15 and 29, independently of Case
migration 30. The table has immutable update/delete enforcement, global operation
uniqueness and scoped review/artifact uniqueness. It grants no application-runtime
access and performs no backfill. Registration belongs to the application migration
owner; calling this module does not implicitly apply a migration.

Original inputs retain their existing limits. Canonical merged-review evidence is
limited to 8 MiB, and metadata plus every retained byte column is limited to
16 MiB. The semantic request includes public trust, original byte identities,
reader secret **reference**, TLS trust, scope and review selectors. Credential
values, local executable paths, generated observation times and implementation
hashes do not change replay identity. Credentials are neither persisted nor
included in receipts.

Unit checks separate modeled transaction controls from actual independent
signature/reader composition. The backend tests declare synthetic signed inputs
and controlled HTTPS provider data as prerequisites; the retention owner must
perform every evidence insert. PostgreSQL roles, concurrency and TLS execution
remain a separate native qualification. Local observations do not qualify an
external provider, prove its state stayed unchanged until commit, or satisfy
complete import, Linux deployment or runtime admission.
