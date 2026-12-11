# Private model gateway loading

This component implements the private registration, boot, whole-publication load
and acknowledgement protocol described in
[model-provider administration](../contracts/behavior/model-provider-administration.md).
It does not establish production model readiness. The executing gateway runtime
observer is unavailable: `require_executing_runtime` refuses every positive load.
Signed image and lock declarations describe expected bytes; they are not evidence
that those bytes execute in the current gateway process.

## Authority and wiring

The existing protected registrar creates a `model-gateway` registration from the
actual leaf certificate and designates it for one deployment and environment.
The global certificate fingerprint uniqueness constraint remains intact.
`RegisteredLifecycle` retains its existing `lifecycle-jobs` behavior. A gateway
cannot register, designate, replace or revoke itself.

`GatewayApplication` must use the existing `private_config` TLS listener with
`CERT_REQUIRED` and `peer_from_scope`. Its `GatewayControl` must be constructed by
the protected control owner with its checked migration binding, server-selected
scope and actual `Domain`. It is deliberately absent from the public API. Do not
give the public API, lifecycle runtime or gateway process migration credentials
to mount this application. M36 grants those callers no gateway table access.

The fixed POST routes beneath `/internal/v1/model-gateway` are:

| Route | Body | Effect |
| --- | --- | --- |
| `/boot` | Operation ID, expected designation/boot epoch, fresh boot ID | Boot CAS |
| `/loads/prepare` | Operation ID, genuine pending publication ID, designation/boot | Issue immutable whole-P load |
| `/loads/{load_id}/inputs` | Operation ID, load ID, designation/boot | Return bounded original verification inputs |
| `/loads/{load_id}/acknowledge` | Operation ID, load ID/generation, designation/boot, four loaded digests | Retain historical load assertion |
| `/loads/{load_id}/status` | Operation ID, load ID, designation/boot | Read current authoritative association |
| `/catalog/discover` | Approved project, ordered cursor and current boot pins | Read at most eight pending selectors; no dispatch authority |
| `/catalog/claim` | Original catalog operation, project and boot pins | Retain one exact staged-credential claim |
| `/catalog/dispatch` | Original operation, claim and boot pins | Grant one committed send decision |
| `/catalog/complete` | Exact claim and bounded sanitized observation | Retain one correlated outcome |
| `/catalog/status` | Original operation and boot pins | Read retained catalog metadata |

Registration, instance and scope come from the verified peer and protected
registration. Request bodies cannot supply authority flags, expiry extensions,
qualification success or replacement credentials. Boot and load command replay
returns its immutable receipt without restoring any head, local state or expiry. A new
operation must pass current fences even when its content resembles an old one.
Catalog dispatch replay never restores send permission. See
[staged credential catalog observation](model-catalog-check.md) for its separate
claim, custody, uncertainty and composition boundaries.

## Loading and activation

The C10 owner supplies a genuine immutable pending publication and original
signed payload, registry, release, model artifacts and public trust inputs.
`GatewayLoader.load_pending` runs `verify_configuration_references`, checks every
exact signed project mapping, verifies the complete mapping set and invokes the
fixed executing-runtime observer before changing local state. The cosign binary
path is protected local setup, never an input from the request.

The initial profile uses one load ID for the complete publication and one
designated gateway. Its mapping digest covers the canonical ordered declaration
list. Every process starts with empty holders. Each model has at most one ACTIVE
and one PENDING immutable snapshot. Loading or acknowledging B leaves active A
unchanged. Acknowledgement requires installed bytes; it is historical evidence,
not continuous liveness, old-process quiescence or independent runtime proof.

The final C10 transaction owns complete affected-set discovery and current
publisher authority. It acquires sorted tenant/project guards, deployment guard,
gateway designation/registration/boot, connection/model rows and operation/load
rows in that order. Gateway-only boot and designation do not acquire tenant locks
after their deployment guard. Network, signature verification and loading happen
outside the SQL transaction.

Within that single final transaction C10 invokes `validate_publication_loads`
and `promote_publication_loads`, then updates every actual model head and the
global active publication. It rechecks complete membership, authority, exact
predecessors, all fences and finite qualification/load expiry after waits and
before commit. Changed sets retry; partial activation is prohibited.

M36 binds each non-null M11 active model revision to exactly one active gateway
association in the same tenant, project, configuration and environment. Deferred
foreign keys enforce agreement in both directions at commit. Deactivation must
clear both the model active revision and the association's active load/revision
in the same transaction. Existing orphan active heads fail migration; migration
does not invent associations or adopt historical success. Fresh migration and
replay require an explicit transaction before any SQL mutation. Under its table
lock, the exact table owner temporarily removes FORCE for global predecessor
validation while ordinary runtime RLS remains enabled, then restores FORCE before
success; SQL errors require rollback. Replay also rejects historical orphans.
No role receives bypass privileges. Subsequent constraints use
[PostgreSQL's referential integrity enforcement across RLS](https://www.postgresql.org/docs/18/ddl-rowsecurity.html)
and their
[deferred checks](https://www.postgresql.org/docs/18/sql-createtable.html)
permit the atomic multi-table transition.

The protected association index discovers candidate affected scopes. It must
agree with the exact signed predecessor mapping set; after acquiring project
guards, the owner reads and rechecks each actual RLS-scoped model head. The index
does not replace model or project authority.

`current_model_snapshot` requires a fresh authenticated database-current status
and matching local bytes. Network failure never falls back to cached authority.
The dedicated protected status reader derives and locks project scopes from the
genuine immutable signed pending record; it does not restore the historical
human publisher session. Session expiry therefore does not revoke a retained
active association. Current designated peer, registration and boot remain
mandatory, and status only reports current database metadata. It supplies no
current human authority, provider reachability or runtime observation. Prepare,
acknowledgement, input retrieval and final activation retain the current publisher
authority and fresh fences required by their owners.
Preparing B does not invalidate A merely by advancing the issuance generation.
The latest candidate's draft/validation/review/failure state does not erase the
separate active revision; explicit disabled or revoked state denies use.
The returned mapping is not per-request model effect admission; ordinary dispatch
still requires its owning permission and budget path.

## Remaining qualification

The separate [installed catalog command](model-catalog-check.md#installed-process-command)
consumes original protected inputs and owns signal-driven joined shutdown for
catalog observations. It does not supply the inference-runtime observation or
installation-origin publication required below.

The runtime observer requires the protected workload/process owner's evidence of
the current executing gateway artifact and runtime lock, bound to its actual
registration, designation, boot and issued load. A caller-supplied digest,
acknowledgement or successful predicate cannot substitute for that producer.
No observer callback, proof boolean or new attestation service is introduced.
The fixed seam is `require_executing_runtime(expected_load_bytes=...,
selected_runner_artifact_id=..., selected_runner_digest=...,
runtime_lock_sha256=...)`: the exact issued
load bytes carry the expected scope, registration, designation, boot, generation
and publication/release binding. Parsing that tuple does not authenticate it.
Selected model-runner pins and the executing gateway digest remain distinct;
their compatibility cannot be established by assuming those hashes are equal.

Unit tests exercise strict parsing, modeled ACTIVE/PENDING transitions, refusal
of missing runtime observations, request cancellation cleanup and control-channel
failure handling. They do not qualify SQL transactions, TLS, signed artifact
composition or executing runtime. Integration additionally requires central
M34/M35/M36 migration wiring, the accepted C10 and mapping producers, actual TLS
registration/boot controls and PostgreSQL atomicity/rollback checks. Deployment
mounting and positive executing-runtime qualification remain explicit gates.
