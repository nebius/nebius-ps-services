# Original database initialization

The private deployment lifecycle entry point
`installation_database.initialize_original_database` composes original reservation
and journal creation with one atomic application-database initialization. It
creates the platform anchor and attaches the exact original journal in the same
transaction. Source and ordinary installed-package trials pass at the local
verification boundary below. It has no public command or HTTP route and grants
no enrollment, configuration activation, recovery or admission opening.

## Original custody and connection

The same entrusted installation/recovery custodian independently retains the
existing [issuer](installation-issuer.md) and
[journal](installation-journal-initialization.md) originals, plus three fixed
protected files in the environment custody directory:

- `database-authority.json`: closed canonical original database authority.
- `database-ca.pem`: the exact approved PostgreSQL trust root bytes.
- `database-password`: the credential for the approved migration secret reference.

The authority format is `aep.installation-database-authority.v1`. Its exact fields
are `format`, `original_authority_sha256`, `journal_authority_sha256`, `identity`,
`operation_id`, `profile_sha256`, `binding_sha256` and `target`. The identity is
the existing deployment/environment/recovery-generation tuple. Its stable
operation ID differs from reservation and journal operation IDs. The binding
digest covers the approved profile's application DomainDatabaseBinding.

The target contains one DNS `hostname`, integer TCP `port` and `ca_sha256`.
The product checks the logical database and migration role separately from this
physical connection destination. Captured CA bytes authenticate that hostname;
they do not identify a unique database incarnation or establish restored-state
freshness. The product cannot issue, replace or rotate these custodian originals.

All SQL runs through a fixed product child with isolated Python startup and an
explicit environment. Ambient PostgreSQL variables, service/password files,
client certificates and loader overrides cannot select another connection.
The password travels through an owned descriptor and never appears in process
arguments, environment, records, logs or secret-derived identity digests.
The connection requires full TLS verification, SCRAM authentication and channel
binding, with the captured CA and explicit migration identity. The child requires
the binary Psycopg implementation and libpq 18.x before opening a connection.

## One creation attempt and atomic state

The initializer invokes the actual journal initializer, including its original
reservation issuer. Supplied locators or constructed observations cannot grant
database creation. Fresh original target, pin and exact genesis observations
precede the first SQL dispatch. Its initial current journal head must still be
that original genesis.

A separate deterministic record under the existing independent witness binds
the exact authority, database target, original target and journal identities.
It advances through `prepared`, `sql_dispatched` and `complete`. Only the fresh
successful conditional transition to `sql_dispatched` permits one SQL creation
attempt. Missing state, restored local files, historical reads and ambiguous
conditional writes never grant another attempt. Existing independent retention
and conditional-write qualification requirements still apply.

A read-only preflight checks the database, schema ownership and migration 53
before consuming dispatch permission. The initializer does not run migrations.
The creation transaction takes the existing platform
advisory lock, requires both rows absent, then creates the unenrolled zero-state
platform anchor with immutable original provenance and its exact journal pin
attachment. It commits both or neither. Existing component-level anchors without
that provenance cannot be adopted as original installations.

## Interrupted outcomes and replay

After dispatch, reconciliation only reads. Both rows must match the planned
immutable provenance and attachment; progressed enrollment, epoch, sequence and
head values are preserved. A lost COMMIT response can be resolved by observing
that exact pair. Killing a child does not establish whether COMMIT happened.

Missing, partial, conflicting or unproven rows remain unresolved. An empty
restored database does not authorize recreation, even if an earlier rollback is
known. Recovery requires its own selected protocol. The complete witness is
written only after independent SQL readback, and matching replay repeats the
original journal checks and exact SQL observation. No local success file stands
in for those observations.

A 420-second aggregate deadline covers the predecessor chain, witness and SQL
work, with a final deadline check after cleanup. Successful return requires all
owned work to be joined. Uncertain cleanup retains the concrete owners and
protected workspace, including after the deadline; it cannot produce success.

## Private caller contract

The async entry takes the same keyword inputs as the journal initializer:
`environment_root`, `private_directory`, `runtime`, `witness`, `original_inputs`,
`selection`, `review_inputs`, `verifier` and `cancel_event`. Supply a fresh empty
protected workspace for each invocation while retaining the same original
custodian files and operation identities. A workspace is not a retry permit.

Success returns an `OriginalDatabaseObservation` containing `state="present"`,
the original `operation_id`, `implementation` and `libpq_version`. It grants no
subsequent effect authority. Ordinary refusal uses the fixed
`installation_database_unresolved` error. `InstallationDatabaseCleanupPending`
retains an aggregate `owner`; await its `close()` and preserve the workspace
while cleanup remains unconfirmed. Predecessor cleanup exceptions retain their
own concrete owners and must not be discarded or replaced by a success result.

## Qualification boundary

The same 46 cases pass from source and ordinary installed packages: 24 full
producer compositions and 22 SQL cases. They use real TLS PostgreSQL, the actual
journal/issuer chain, authenticated HTTPS fixtures and conditional versioned
storage. Setup supplies schema and custodian roots without precreating the SQL
rows whose creation is under test. Cases cover atomicity, contention, connection
isolation, original identity changes, lost replies, cancellation, restored/partial
state and preservation of progressed anchors.

Frozen inputs remain unchanged. Independent postflight verifies cleanup of
recorded children, listeners, containers, volumes and protected credential
workspaces. Earlier failed trials remain separate evidence. Synthetic progressed
head state in replay fixtures tests preservation and reconciliation; it does not
prove authentication, enrollment or genuine journal history.

Local trials remain separate from live Nebius/Kubernetes, operational custodian
and retention qualification, recovery and complete installation acceptance.
