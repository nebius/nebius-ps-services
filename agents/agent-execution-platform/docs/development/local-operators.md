# Private local-operator owner

`ai_support.local_operators` owns application-DB platform identity state under
the existing protected migration/operator authority. Migration 25 creates
accounts, enrollment operations, attempts, challenges, private sessions and
metadata-only audit/denial outbox records. No row uses a tenant sentinel.
Migration 26 adds private authentication through the checked application runtime
role. Named-column grants expose authentication state while keeping
bootstrap, disclosure and operator lifecycle changes migration-authorized.

This is a private persistence and enrollment boundary. It adds no public login
route, browser cookie, `SessionView`, Domain permission or administration grant.
An `authenticated` private session is not a public administrator session.
Authentication alone leaves external denial acknowledgment `pending`. The separate
journal publisher can verify acknowledgment of its published prefix; neither
authentication nor that prefix reopens restored authority or proves a complete
recovery-safe local-login journey.

## Private runtime authentication

`RuntimeScope.from_profile` validates the complete profile, exact deployment and
declared environment, physical control namespace and protected recovery generation.
It accepts a null bootstrap reference. Runtime authentication and journal commands
receive no bootstrap fields. Protected enrollment instead enters the mandatory
[original-bound operation context](installation-local-operators.md). Only its
initial prepare action requires the original bootstrap reference and Secret.

Both paths retain the SHA-256 of the complete original profile bytes. Removing a
bootstrap reference changes that digest and does not rebind existing enrollment,
journal or opening evidence. The existing digest and generation checks still
apply. Parsing runtime inputs supplies no opening receipt, permission or session.

`runtime_authentication.original_local_authentication` composes the authenticated
original runtime with the original local key, joining installation authority,
scope and profile. Only its concrete live owner constructs `LocalAuthentication`.
Each bounded context admits one async operation and owns its SQL, HTTP and Argon
cleanup. There is no raw-key/pool constructor. It never opens a migration
connection or changes database roles. Protected
`LocalOperators` accepts only the concrete live owner yielded by
`original_local_operators`. It owns enrollment and lifecycle only; it exposes no
raw-key, database-URL or component-initialization route.

The separate private `verify_runtime_original(connection, payload)` predicate
checks original schema, anchor, generation and journal pin under the actual
runtime login and effective role. Fresh schema postconditions version 3 provide
only its named metadata reads; excess grants and role memberships reject. It
preserves the caller's row factory and locks foundation before platform within
the caller's active transaction. The supplied projection is data, not authority.
The protected [runtime database input reader](installation-database-initialization.md#runtime-database-inputs)
captures a separate fixed runtime credential and its original binding without
reading the migration password. Parsed inputs confer no effect authority.
`runtime_observation.observe_original_runtime` now authenticates signed originals
and retained remote lineage, then verifies schema, anchor and pin through a
fixed runtime-role SQL child. Its result is diagnostic only; the private scoped
owner becomes unusable after context exit. Runtime authentication borrows that
owner and the original key, refreshes both before each SQL dispatch and actual
factor GET, and checks the runtime original again inside every transaction.
Each operator and authentication child also checks the persisted
[mutation seal](installation-mutation-seal.md) before dispatching its SQL action.
Late factor results cannot settle pending state after that boundary.
The fixed runtime child carries credentials, requests and replies on protected
inherited file descriptors. Session tokens and the HMAC key stay in the parent;
TOTP material crosses only the protected request descriptor so matching uses
the database clock inside the factor/session transaction. No SQL lock spans
remote custody or Argon work.

Await `challenge(browser, purpose="login", prior_session=None)` in a fresh context.
No username is captured until `password(challenge_id, browser, username, password,
trusted_ip=...)`. The first valid submission permanently binds the keyed username
and observed nullable account/enrollment tuple. An unknown account cannot adopt a
later creation, and an account observed without an active enrollment cannot adopt
a later enrollment. A capacity refusal commits the binding before returning a
generic refusal without factor work. A sensitive challenge naming another account
also retains that binding and cannot be corrected; create a new challenge.

`second_factor(..., trusted_ip=..., recovery=False)` and
`current_session(token, sensitive=False)` retain the existing factor, recovery-only,
deadline and consumption rules. Trusted ingress supplies IP context; callers must
not promote a request field into that authority. No HTTP adapter is supplied here.
Authentication and protected confirmation share one actual Argon future per
process, without a queue. Known no-start refusals settle reservations; canceled or
ambiguous actual work remains durably counted.
Definite unstarted attempts may settle as failed after their challenge expires,
advances or loses current account validity. This denial-only operation retains
the original browser and exact attempt/challenge/account/factor bindings. Each
completion checks those bindings; a reservation cannot authorize another action.
All four operations are async, including `current_session`, which updates idle
expiry and checks the original deadline before commit. Component fixtures exercise
the shared algorithms explicitly and do not qualify original admission.

Invoker guards constrain counters, recovery-slot append order, challenge binding
and stage transitions, attempt settlement, bucket deletion and session lifetimes.
The exclusive platform guard precedes row locks; no lock spans Argon or Secret
I/O. Runtime operator rows are read under that guard without UPDATE grants.
These structural constraints do not verify factors independently or render a
compromised runtime credential harmless.

## Nonsecret denial replay facts

New events include `replay_facts_version: 1`, the anchor's recovery generation and
an ordered array of at most two closed objects, discriminated by `kind`. Initial
prepare records the consumed bootstrap identity before external work. Disclosure,
abandonment, committed enrollment, accepted TOTP/recovery consumption and disabling
record their exact locked subjects. Confirmation captures its predecessor before
replacing the account pointer. Custody and factor-result events add no consumption
facts. No password, verifier, seed, recovery code, nonce, session token or session
hash is exported in these facts.

The existing canonical event hash binds the facts, and the 4096-byte database
record bound remains enforced. A malformed or oversized event rolls back its
transition. Audit, outbox, optional denial and anchor head retain their order;
runtime events name the checked runtime actor and cannot claim installer actions.
Historical migration-25 rows and hashes remain unchanged and are not
retrospectively replay-complete. Fact production adds no external delivery,
acknowledgment, replay application, generation transition or recovery opening.

## Protected installation inputs

The CLI accepts file references only. Each input must be an owned regular file,
have one link and no group/other permissions, and be reached without following
a symlink in any path component. Command/factor input is at most 16 KiB; the full
installation profile is at most 1 MiB. Duplicate JSON keys, extra command fields,
nonfinite numbers, NUL and invalid Unicode are rejected without truncation.

Every protected operator action requires `--installation-inputs-file` and
`--command-file`. The closed manifest resolves independently retained originals,
preview selection, review inputs, pinned verifier, Kubernetes runtime and witness
from protected references. Its schema and bounds are documented in
[original-bound protected operators](installation-local-operators.md#file-only-cli).
The concrete context authenticates these inputs itself; no supplied observation,
verified flag, raw key or database URL grants enrollment admission.

The original authority joins the exact deployment/environment, original profile,
recovery generation, cluster/control Namespace UIDs and immutable key Secret UID.
The original profile's bootstrap reference uses logical `namespace_ref: control`;
its physical namespace must match the authenticated target. Only initial prepare
reads that Secret. Ordinary management retains original provenance after physical
bootstrap removal. A changed current profile is not silently rebound to old rows.

The initial immutable Secret contains one key with a closed JSON object:
`format` (`aep.local-bootstrap.v1`), `bootstrap_id`, `deployment_id`,
`environment_id`, `recovery_generation`, `expires_at`, and `enrollment_grant`.
The grant is 256 random bits encoded as 64 lowercase hexadecimal characters.
Its original expiry must be future and at most 900 seconds away under the
authoritative PostgreSQL clock. Prepare pins
the physical Secret UID and consumes its keyed grant binding under the platform
guard before creating TOTP custody. A changed Secret UID or grant cannot reopen
bootstrap after a completed enrollment exists.

## File-only command interface

Invoke `python -m ai_support.local_operators ACTION` with the required file flags.
Each command contains exactly these fields; deployment and environment come from
the authenticated originals:

| Action | Exact command fields | Additional flags |
| --- | --- | --- |
| `prepare` | `username`, `operator_id`, `expected_revision` | `--factor-file`, `--output-file` |
| `confirm` | `enrollment_id`, `expected_revision` | `--factor-file` |
| `reconcile` | `enrollment_id` | None |
| `abandon` | `enrollment_id` | None |
| `status` | `enrollment_id` | None |
| `disable` | `operator_id`, `expected_revision` | None |

For a new account, prepare requires both `operator_id` and `expected_revision`
to be null. Replacement uses the exact current account ID and positive safe
integer revision. It keeps the old usable enrollment enabled until confirmation
commits. The prepare factor file contains only `password`; confirmation contains
only `password`, `totp` and `confirmation_nonce`. For confirmation, the factor
path must initially be absent. Create that protected file with a current TOTP
only after the CLI prints `Ready for protected confirmation factors.` to stderr.
The wait shares the original deadline and periodically refreshes custody, without
holding SQL locks or reserving a confirmation attempt. Factors use the existing
`local_factors` bounds and algorithms. Do not put their values in shell arguments,
environment variables, examples, logs or evidence artifacts.

The protected CLI has no transport IP and does not invent one. Its enrollment
confirmation uses the consumed operation/account, exact revisions and deadlines,
and at most five failed or pending attempts before abandonment. The private
`challenge`, `password` and `second_factor` methods are separate future-ingress
building blocks. Authentication methods require a trusted transport IP supplied
by that ingress owner; there is no CLI flag or public request field for it.

## Custody, disclosure and confirmation

Prepare leaves a new account inactive. The durable state becomes `unknown`
before the one immutable Secret POST. No database lock spans password hashing
or Secret I/O. A lost response does not authorize another POST. Reconciliation
only GETs the exact persisted name and checks recovered bytes against the keyed
operation binding before pinning the physical UID. Missing, changed or malformed
custody stays unusable. No path deletes an unknown or old Secret.

Before the first output byte, prepare commits the single disclosure claim.
The output path must be absent in an owned private directory. It is created
exclusively, without following symlinks, with mode 0600 and fsynced. Its closed
JSON contains the enrollment/account/scope identity, original deadline, username,
TOTP provisioning values, ten recovery codes and a random confirmation nonce.
It is never returned in stdout, ordinary receipts, audit records or status.

An output error does not erase the durable disclosure claim or permit redisplay.
Possession of the original nonce, password and fresh TOTP can still confirm an
ambiguous output. Otherwise an authorized operator must explicitly abandon and
replace the inactive generation. Reconciliation cannot reconstruct that output.
Receipts expose only safe identity, state, revision, disclosure-claim and pending
external-acknowledgment metadata.

Confirmation rechecks the exact enrollment, account revision, scope, recovery
generation, custody binding/UID and original deadline after waits and external
I/O. Password, nonce and TOTP must all agree. Enabling/replacing the account,
advancing the TOTP counter, fencing old sessions, incrementing the platform
epoch and writing audit/outbox records form one transaction. Last-operator
disabling is refused until another confirmed enabled operator exists.

## Bounded private authentication

The initial policy is `local-operator-v1`: 300-second challenges and sensitive
proofs, 3600-second absolute and 900-second idle session expiry, five failed or
pending attempts per challenge/account within 300 seconds, twenty per trusted
transport IP, 1024 live challenges and 4096 throttle buckets per platform.
These are selected ceilings, not measured throughput/capacity. A future HTTP
owner must separately enforce its body deadline.

Attempt admission is durable and shared across processes. Starting a new
challenge does not reset account/IP counters. Unknown or canceled started work
continues to occupy capacity after the time window. A definite local Argon
no-start refusal is settled as a completed denial rather than left pending.
Argon admission is shared by all owner instances in the process: one actual
future, no waiting queue. Canceling a waiter does not release that slot; closing
one borrower does not shut down another borrower's executor.

Password-only success grants no session. TOTP counters and recovery slots have
one transaction winner. Recovery-code login atomically consumes its slot,
revokes other sessions and creates only `recovery_only` authority. Sensitive
proof requires password plus TOTP and a current predecessor. Original session,
predecessor and challenge deadlines are checked again before commit.

All private platform transactions lock the platform before account/session/
challenge rows. Enrollment uses the migration-role identity check; authentication
uses the checked runtime identity in its fixed SQL child. Both retain bounded
PostgreSQL transactions.
Audit sequence/hash linkage, denial facts,
revision changes and session fencing commit together. Records contain no
password, seed, recovery code, output nonce, browser token or session token.
The implemented protected object-storage receipt/checkpoint owner remains separate
from authentication. An application-DB high-water value or published prefix does
not establish an independent complete denial tail or authorize recovery opening.

## Focused verification boundary

Unit cases exercise strict protected inputs, namespace resolution, private
handles, bounded custody responses and actual Argon future cancellation and
cross-owner capacity. The integration module uses the existing owned PostgreSQL
fixture and a local HTTPS Secret-custody double with runtime-generated private
material. The product performs enrollment, factor and session transitions;
independent SQL reads check authoritative effects. Explicit fault controls cover
lost custody replies, output loss, deadline changes and outbox rollback.

Service allocation requires the reviewed native declaration and root resource
GO. Those tests do not qualify Kubernetes RBAC, installed bootstrap, public
HTTP login, an independent denial tail, recovery reopening or whole SLICE-007.
The existing pure factor suite remains separate evidence.

The ten-file private runtime-authentication contribution has passed independent
source and evidence review: 62 unit cases and all 66 declared PostgreSQL/HTTPS
cases, with no skips. The latter include the original enrollment regression after
a three-line SQL alias correction in the journal guard; the preceding failed
native and causal diagnostic trials remain recorded. Eighteen post-repair unit
cases repeat a subset of the 62 and are not additional coverage.

Independent cleanup recorded 286 successful observations, including repeated
resource identities, and source/runtime inputs remained exact. These checks
qualify the private runtime-role boundary above. Public login, tenant authority,
recovery reopening and complete slice acceptance remain pending.

## Private published journal prefix

The journal owner attaches to an original installation-provisioned immutable
Secret pin and exact versioned genesis. It cannot initialize, replace or reset
either. The protected installation locator supplies the original Kubernetes
origin/namespace, expected Secret UID, pin digest and genesis object version.
The candidate profile cannot redirect that lookup. A missing pin/head, replaced
UID or incomplete installation stays unresolved.

The private journal binding selects exactly
`DeploymentProfile.spec.recovery.journal_binding_id`, with `bucket_kind` equal
to `regular`, an explicit CA file/digest and one pinned immutable credential
Secret. That literal selects the supported configured profile; it does not prove
the actual provider's bucket kind, IAM, retention or conditional atomicity.
Enabled versioning and non-null object versions are required separately.

The existing file-only CLI adds these finite actions:

- `journal-attach`: authenticated original migration owner; verify pin, genesis and current
  head, then record only a secondary immutable database association.
- `journal-publish`: authenticated retained original runtime owner; reserve one exact
  source entry, publish it create-only and advance the head with its observed
  ETag. Verify exact versions before recording publication and acknowledging the
  matching outbox row.
- `journal-reconcile`: authenticated original runtime observation of one retained operation;
  no PUT resend or database settlement is hidden in recovery.
- `journal-freeze`: authenticated original migration owner and exact expected observed
  head; conditionally freeze that published prefix with a unique freeze ID.
- `journal-read`: authenticated original runtime exact-version entry read; one predecessor check
  does not claim whole-prefix verification.

`journal-publish` requires only `--installation-inputs-file`, containing the
dedicated protected
`aep.original-local-journal-publication-inputs.v1` manifest. The concrete owner
derives journal inputs from authenticated originals and uses only the fixed
runtime credential handoff. Its publication window starts after original
admission and lasts at most 60 seconds within the remaining owner lifetime.
It requires no migration password, local binding key or bootstrap Secret.
See [runtime journal publication and observation](installation-runtime-journal.md).

`journal-read` and `journal-reconcile` require `--installation-inputs-file` using
`aep.original-local-journal-observation-inputs.v1`, plus a protected
`--command-file`. Commands contain only `object_version`/`sequence` or
`operation_id`. The observer derives scope and deadline from authenticated inputs,
uses read-only SQL transactions, refreshes custody after reads and admits one
action per context. It cannot publish, settle or freeze. Former raw selectors are
rejected without compatibility aliases.

`journal-attach` and `journal-freeze` require `--installation-inputs-file` using
`aep.original-local-journal-migration-inputs.v1`, plus a protected `--command-file`.
Attachment commands contain `{}`; freeze commands contain only `expected_head`
and `freeze_id`. The owner loads the fixed protected migration password, with no
runtime fallback, binding-key or bootstrap requirement. Former raw selectors are
removed without aliases. Only attachment can rebuild a missing secondary SQL pin
under the exact original anchor/schema; freeze requires the pin already exists.
The manifest bounds the whole context to at most 420 seconds. The action window
is at most 60 seconds inside that expiry and remaining target lifetime;
attachment's window includes its dedicated SQL admission. Waits and transactions
recheck these bounds. See [migration journal operations](installation-migration-journal.md).
This is a finite private operation bound, not measured capacity or a public HTTP
guarantee.

Migration 28 preserves audit rows and adds secondary pins plus immutable dispatch
identities and publication receipts. A pending dispatch is never automatically
resent. Read-only reconciliation may establish an exact external observation
while the database acknowledgment remains pending. Unknown remote outcomes and
unreaped local SDK children are distinct; local cleanup is not remote-writer
quiescence. Network operations hold no platform database guard.

The one-shot journal CLI retains any unreaped SDK child and withholds its normal
result. It emits one fixed cleanup-pending diagnostic, closes unrelated database
and credential-reader resources, then performs only exact-child cleanup until
reaping is positively observed. This abnormal cleanup can outlive the operation
deadline; the child's timer is not exit evidence. The CLI exits unsuccessfully
even if a delayed reap succeeds. Its temporary SIGINT/SIGTERM handlers retain
the first interruption through cleanup, ignore repeated cancellation requests,
restore the prior handlers, and exit 130/143. Library callers retain their own
cancellation policy and must retain concrete cleanup owners until closure succeeds.
The runtime publisher joins the actual storage thread before its borrowed storage
owner closes; an SDK child timer or a canceled awaiter alone proves no quiescence.

The head's conditional freeze fences earlier head updates under this protocol.
Late immutable entry writes can leave orphans but cannot extend that frozen
head. This does not prove process exit, credential revocation, complete denial
history or an independent original-source cut. Public authentication, restored
source replay, successor generations and recovery opening remain closed.

The original runtime observer can separately
[verify every link in a frozen published prefix](installation-journal-prefix.md).
It derives the current head and exact genesis from authenticated originals,
enforces entry/payload limits, checks the whole chain, and withholds success
after final head or custody drift. This adds no source-tail completeness,
writer-fencing, replay or opening authority.

For an already sealed and fully drained source, the same runtime observer can
[verify its exact agreement with the frozen journal](installation-sealed-source.md).
The separate command joins every source entry and verified publication receipt,
rejects incomplete or different cuts, and rechecks originals before returning.
It does not establish unique physical-source lineage or authorize recovery.

The [observed denial command](installation-observed-denials.md) composes that
verification with derivation of unapplied restrictions from the exact same
entries. It rechecks original custody after joined computation and emits prepared
bytes. The result cannot authorize replay application or successor opening.

Initial pure controls cover closed records, stable full-hash identity, original
locator checks and the existing workspace custody facade. Local PostgreSQL and
HTTPS-S3 qualification covers 50 distinct native criteria across two trials:
28 journal criteria, including the SQL counterfactual, and 22 existing shared
custody-wire criteria. The first trial passed 25 cases before an observer query
selected a nonexistent outbox column. After correcting only that query's two
projections, the successor passed the failed case and the 24 previously unrun
cases. The original failure remains evidence; this is not one passing full50 run.

A separate old/new TLS comparison qualifies the fixture's HTTP/1.1 and complete
request-body correction. Product publication, exact outbox acknowledgment and
freeze subsequently passed through the unchanged installed SDK. Exact resource
cleanup and source/runtime integrity were checked independently for both native
trials. The fixture-provisioned pin/genesis is setup, not evidence of a product
first-provisioning owner or qualification of a deployment bucket. Provider
durability/atomicity, independent-tail completeness and recovery opening remain
unqualified.
