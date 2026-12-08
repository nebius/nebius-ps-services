# Original database initialization

The private deployment lifecycle entry point
`installation_database.initialize_original_database` composes original reservation
and journal creation with fresh application schema initialization, followed by
one atomic anchor transaction. It creates the platform anchor and attaches the
exact original journal in that transaction. Schema and anchor creation have
separate retained dispatch permissions. It has no public command or HTTP route and grants
no enrollment, configuration activation, recovery or admission opening.

Use the separate [original-installation observer](installation-observation.md)
when only existing lineage may be read. The initializer can create missing
predecessor state within its authority; it is not the observation entry point.

## Original custody and connection

The same entrusted installation/recovery custodian independently retains the
existing [issuer](installation-issuer.md) and
[journal](installation-journal-initialization.md) originals, plus four fixed
protected files in the environment custody directory:

- `database-authority.json`: closed canonical original database authority.
- `database-ca.pem`: the exact approved PostgreSQL trust root bytes.
- `database-password`: the credential for the approved migration secret reference.
- `application-schema-authority.json`: separate fresh-schema authority binding
  the exact database authority, signed release, migration sidecar and wheel.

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

## Runtime database inputs

The private `runtime_database_inputs` reader shares the original database,
journal, profile, binding, target and CA validator without loading
`database-password`. The installer retains its separate mandatory migration
credential path. Neither path substitutes one role's credential for the other.

The entrusted custodian supplies two additional protected files for runtime
input capture:

- `runtime-database-custody.json`: closed canonical JSON with `format` equal to
  `aep.runtime-database-custody.v1`, plus `database_authority_sha256`,
  `profile_sha256` and `runtime_secret_ref`. All three match the original records
  and the approved application domain binding.
- `runtime-database-password`: only the runtime credential bytes, under the same
  protected-file and 4,096-byte bounds as the installer credential.

The opaque runtime reference selects the existing provisioning credential; it
is not a Kubernetes SecretRef or UID. This reader accepts no caller-selected
password path, URL, credential replacement or connection override. Rechecks
compare captured secret bytes directly, never secret hashes. Its carrier has a
redacted representation and rejects pickle serialization.

This is input separation, not authenticated runtime admission. The reader does
not authenticate the signed release, observe remote lineage, connect to SQL or
grant a dependent effect. It still uses the shared protected original transport
inputs. The concrete runtime owner must compose those checks, runtime-only SQL,
original key custody and mandatory authentication guards separately.

## One creation attempt and atomic state

The initializer invokes the actual journal initializer, including its original
reservation issuer. Supplied locators or constructed observations cannot grant
database creation. Fresh original target, pin and exact genesis observations
precede creation. Its initial current journal head must still be that original
genesis. The [fresh-schema owner](installation-schema-initialization.md) first
authenticates the ordinary wheel and sidecar, creates all 53 application
migrations, and independently verifies their checksums and provenance. It
requires an absent schema and cannot adopt a development database.

A separate deterministic record under the existing independent witness binds
the exact authority, database target, original target and journal identities.
It advances through `prepared`, `sql_dispatched` and `complete`. Only the fresh
successful conditional transition to `sql_dispatched` permits one SQL creation
attempt. Missing state, restored local files, historical reads and ambiguous
conditional writes never grant another attempt. Existing independent retention
and conditional-write qualification requirements still apply.

A read-only preflight checks the database and exact completed schema before
consuming anchor dispatch permission. Every anchor SQL transaction first takes
the foundation migration advisory lock and verifies the complete schema
projection, then takes the existing platform advisory lock. Creation requires
both rows absent, then creates the unenrolled zero-state
platform anchor with immutable original provenance and its exact journal pin
attachment. It commits both or neither. Existing component-level anchors without
that provenance cannot be adopted as original installations.

## Interrupted outcomes and replay

After each owner's dispatch, its reconciliation only reads. A complete schema
witness and fresh SQL verification remain prerequisites for every anchor SQL
attempt. Both anchor rows must match the planned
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

The separate private `runtime_observation.observe_original_runtime` entry takes
the same original-input keywords but reads only the fixed runtime credential
handoff described above. It authenticates signed release/schema capture, review,
target identities and reservation; checks original pin, retained exact genesis
and complete journal/schema/database witnesses; and connects as the runtime
role through its own fixed SQL child. Its bounded read-only transaction checks
the original schema, anchor and pin. It never initializes or advances those
records, and a progressed current journal head is preserved.

Runtime transport retains the original endpoint and CA with hostname verification,
SCRAM and required channel binding. Protected descriptor handoff and a scrubbed
environment keep credentials out of arguments and logs. Cancellation, expiry,
protected-file drift and uncertain cleanup withhold success. The result is
`OriginalRuntimeObservation(state="observed", ...)`; ordinary refusal is
`runtime_observation_unresolved`. Existing concrete cleanup exceptions remain
owned and must be closed before releasing their workspaces. This diagnostic
does not confer permission on another transaction or integrate authentication.

Full producer compositions use real TLS PostgreSQL, the actual signed
journal/issuer chain, authenticated HTTPS fixtures and conditional versioned
storage. Setup supplies roles, databases, TLS and custodian roots, leaving all
application schema and anchor creation to the product. Separate SQL component
tests explicitly establish synthetic schema prerequisites. Cases cover atomicity, contention, connection
isolation, original identity changes, lost replies, cancellation, restored/partial
state and preservation of progressed anchors.

Trials freeze their inputs and record source versus ordinary installed-package
origins separately. Cleanup checks cover recorded children, listeners,
containers, volumes and protected credential workspaces. Earlier failed trials
remain separate evidence. Synthetic progressed
head state in replay fixtures tests preservation and reconciliation; it does not
prove authentication, enrollment or genuine journal history.

Local trials remain separate from live Nebius/Kubernetes, operational custodian
and retention qualification, recovery and complete installation acceptance.
