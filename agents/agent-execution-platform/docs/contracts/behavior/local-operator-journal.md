# Private local-operator journal

Selected implementation contract; implementation and provider qualification remain
pending. This owner does not grant public authentication or recovery opening.

## Selected scope

Implement a finite private command owner that publishes the existing local audit
chain to a protected, versioned regular S3 bucket and advances one conditional
external head. Add a protected command that freezes that exact published prefix.
First attach only to an installation-provisioned immutable pin with its original
expected UID and exact genesis/head identity. This increment cannot create or
replace that pin or genesis.
Return `FrozenPublishedPrefix`, never `CompleteRecoveryBarrier` or an opening
authorization. There is no new service, background scheduler, public DTO, or
generic journal framework.

This resolves independent selection of the *published* tail: read the one exact
head key and conditionally freeze it, rather than select a maximum from the
application database, an object listing, timestamps, or a caller's sequence.
It also fences already-issued head updates using an earlier ETag. It does not
prove that the application database had no later, unacknowledged local denial.

## Provider decision and limits

The current Nebius documentation explicitly supports `PutObject` with both
`If-None-Match` and `If-Match`. It expressly limits filesystem buckets to
best-effort, non-atomic conditions. Select **regular buckets only**, with versioning
enabled and non-null object version IDs. ETags are opaque comparison tokens;
content integrity uses exact-version bytes and SHA-256, never ETag-as-MD5.

Use `If-None-Match: *` for immutable entries and `If-Match: <observed ETag>` for
the head. A delete marker can make a create-only condition succeed again, so
deletion/retention authority must be separate; no journal API supports DELETE,
unconditional PUT, multipart upload, or head rollback. Versioning is not WORM.

This is documented provider capability, not qualification of a configured bucket.
The current workspace adapter is explicitly a local qualification profile, and
its MinIO evidence does not qualify Nebius. No deployment bucket, IAM, retention,
failure-domain separation, or live conditional race was inspected here.

Sources, retrieved 2026-12-04 through Nebius documentation MCP:

- [Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)
- [Nebius object versioning](https://docs.nebius.com/object-storage/buckets/versioning)

Conditional request meaning cross-check, retrieved with Tavily Extract:

- [S3 conditional writes](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)

AWS-specific policy/IAM features are not assumed to exist on Nebius.

## Protected inputs and concrete adapters

`JournalBinding.from_profile(raw_profile, scope, raw_binding)` validates the full
DeploymentProfile and exact Scope profile digest, then requires
`raw_binding.service_binding_id == profile.spec.recovery.journal_binding_id`.
Resolve exactly one ServiceBinding with that ID and kind `object_storage`;
missing, duplicate, differently typed or merely otherwise usable object-storage
bindings are rejected before I/O. Never select the first such service.
The protected binding is closed:

`{format, service_binding_id, bucket_kind, bucket, region, key_prefix, credential_secret_ref,
  credential_secret_uid, ca_file, ca_sha256}`.

The required `bucket_kind` is the literal `regular`; missing, filesystem or
other profiles reject before I/O. This selects the protected supported profile;
it does not prove the actual provider bucket type or conditional atomicity.
Enabled versioning cannot substitute for that separate deployment qualification.

Use format `aep.local-journal-binding.v1`. Endpoint and residency come from the
selected ServiceBinding, not an override. The exact credential SecretRef must be
one of that binding's declared refs. Initially support one immutable Secret in
the existing resolved control namespace, read by `LocalCustody.observe` with the
pinned UID and `create=None`. Its closed payload is
`{access_key_id, secret_access_key, session_token}`; session_token is nullable.
Reuse existing ObjectStoreBinding scalar bounds. Do not call the OIDC-only
`KubernetesCredentialResolver.borrow` as if it were a generic S3 credential API.
No ambient AWS credential, endpoint, proxy, region, CA or workload-identity
fallback; unsupported credential profiles fail before S3 I/O.

Require explicit protected CA bytes/digest, HTTPS, exact approved endpoint, fixed
SigV4/path addressing and exact pinned boto3/botocore versions already in the
project. `GetBucketVersioning` must observe Enabled before publication; every
accepted object observation must carry a non-null version ID. The deployment
owner must supply and qualify the exact regular-bucket identity and policies.

Use the existing custody module's bounded SDK-child/one-send/metadata-response
guard implementation through a narrowly extracted shared S3 primitive. The upload
facade, its text media types, metadata, claims, deletion semantics and public
records remain unchanged. Do not fake a journal entry as a workspace upload or
copy an independent second generic transport. The new journal facade exposes
only bounded GetBucketVersioning, GetObject, conditional PutObject and exact
version verification. Preserve finite child self-termination, positive local
reaping, static diagnostics and no secret argv/env/log output. Network I/O never
holds the local platform database guard.

## Closed private records

All records use strict JSON/RFC8785 canonical bytes; reject duplicate/unknown
fields, NUL/surrogates and oversized inputs before I/O. IDs use existing 1..512
Unicode-scalar bounds; hashes are 64 lowercase hexadecimal; counters are exact
integers 0..9007199254740991, never bool. A record/command is at most 16 KiB;
the existing audit record remains at most 4096 bytes. These are format bounds,
not measured throughput claims.

`ScopeIdentity = {deployment_id, environment_id, profile_sha256,
recovery_generation}` is the full validation scope, not the object-key identity.

`JournalIdentity = {deployment_id, environment_id, recovery_generation}` is the
one initialization key. Derive its path-safe component as
SHA256(canonical([deployment_id, environment_id, recovery_generation])); neither
profile digest nor storage binding participates in this hash. A profile change
does not create a new generation, head key or initialization opportunity.

`InitializationPin = {format, identity, initialization_id, profile_sha256, service_binding_id,
endpoint, region, bucket, key_prefix, head_key}` with format
`aep.local-journal-initialization.v1` binds exactly one original head and storage
location to JournalIdentity. head_key is the deterministic fixed path below the
original key_prefix for JournalIdentity. All locator fields are nonsecret and
must agree with the exact original protected profile and runtime binding. The
selected service_binding_id must also equal spec.recovery.journal_binding_id.

The concrete carrier is the existing installation-owned KubernetesRuntime and
bounded LocalCustody reader. Use one installation-provisioned immutable Secret
named `aep-local-journal.<first32hex>.<last32hex>`, where the final two labels
concatenate to the entire JournalIdentity SHA-256, with the fixed data key
`initialization.json`. The original installation API origin and physical namespace
come from its protected runtime/installation artifacts, never from a candidate
profile. Candidate control-namespace mapping must equal that original namespace;
it cannot redirect the lookup. No command accepts a caller-selected pin name.

`InstallationLocator = {format, identity, kubernetes_api_origin, namespace,
pin_uid, pin_sha256, genesis_head}` with format
`aep.local-journal-installation.v1` is read from the retained original environment
through existing protected_read: owned regular, bounded, no-follow protected
file. It is the original installation owner's artifact, not generated by the
candidate or accepted through an HTTP/request dictionary. genesis_head is the
exact original ObjectVersion. Match the authenticated original runtime carrier's
origin and namespace, derive the one pin name, GET with LocalCustody.observe
using expected_uid=pin_uid and create=None, then verify the exact canonical pin
digest and all scope/profile/recovery-journal-binding/storage fields. Validate
the exact genesis version and the current head at the pinned location before
attaching or publishing. No ambient alternate runtime or namespace fallback.

The original installation/recovery authority supplies and independently retains
this locator and provisioned pin/genesis. The private
[first-provisioning owner](../../development/installation-journal-initialization.md)
creates those originals through separately authorized conditional dispatches and
retains their actual UID/version in independent recovery custody. This journal
consumer still cannot create or replace either original.
The [product installation amendment](product-installation.md) assigns that producer
to the existing product deployment lifecycle and selects protected customer Git
for intent/nonsecret observed inventory plus independent recovery custody. It does
not permit a reservation-state issuer or Git metadata to substitute for original
resource readback, journal evidence or recovery qualification. No
function here infers whether missing state is fresh, deleted, restored, or lost.
Kubernetes custody carries the locator, not the independent denial tail; loss or
replacement is unresolved, and a new Secret with the same name/body but a new UID
is not continuity. Every attach, publish, reconcile, freeze and recovery read
uses the original locator; no alternate profile, endpoint, bucket or prefix may
relocate it. If the original artifact/UID/genesis cannot be established, refuse.

The single external head embeds this exact pin and is the authoritative durable
head/profile/storage association. A DB row keyed uniquely by JournalIdentity
mirrors its pin digest and exact external object version only as a secondary
check. Missing or rolled-back DB state never authorizes a second initialization.
Neither protected installation credentials nor 404 at another location permit
this consumer to create a fresh scope. A changed profile is not a new generation.

`ObjectVersion = {key, version_id, sha256, bytes}`. key is bounded by 1024 bytes,
version_id by 1024 printable ASCII bytes and is not `null`; bytes is 1..16384.
The selected binding is owned by the enclosing scope, not caller-overridable.

`Entry = {format, scope, sequence, previous_sha256, event_sha256, record,
previous_entry}` with format `aep.local-journal-entry.v1`. previous_entry is null
only for sequence 1; otherwise it is the exact ObjectVersion of sequence n-1.
record is the existing migration26 event and replay-fact grammar. Recompute
event_sha256 exactly as existing code does: SHA256(canonical([previous_sha256,
record])). Scope/sequence/generation must agree everywhere. No factor material,
session token/hash, password/verifier, recovery code or custody payload is added.

`Head = {format, scope, initialization_pin, revision, phase, sequence, event_sha256, entry,
freeze_id}` with format `aep.local-journal-head.v1`; phase is publishing|frozen.
scope and initialization_pin must agree exactly with the authoritative original
pin and current runtime inputs. The pin is immutable across all head revisions;
alternate profile, journal binding or storage locator fails before publication.
revision starts at 1 and increases exactly once per successful head update.
The externally provisioned exact genesis has revision 1, sequence 0, zero event
hash, null entry and null freeze_id; the embedded original pin includes its exact
initialization_id. This increment only verifies it, never creates it.
Otherwise entry is an exact ObjectVersion. freeze_id is null while publishing,
and a bounded unique operation ID while frozen. No same-generation thaw exists.

`ObservedHead = {head, object_version, etag}` is constructed only from a bounded
authenticated GET plus exact-version byte verification. ETag is retained exactly
as an opaque conditional token (1..1024 printable ASCII bytes; no controls).
Every referenced key must equal the deterministic key for its bound scope and
sequence; references never introduce a URL, endpoint or arbitrary object key.
No caller-constructed instance proves observation.

`PublicationReceipt = {scope, sequence, event_sha256, entry, observed_head}` is
persisted only after the exact entry and the corresponding head publication are
verified. It attests publication, not source-tail completeness.

`FrozenPublishedPrefix = {scope, freeze_id, observed_head}` is produced only
after the freeze CAS is verified. It identifies the selected external prefix
and contains no `complete`, `safe`, `enabled`, or `writers_quiescent` boolean.

Store entries at one deterministic JournalIdentity/sequence key under the pinned
original prefix using
If-None-Match; differing content at that key is a fork and fails closed. Store
the head only at InitializationPin.head_key. Monotonic revision and
irreversible frozen phase prevent an intentional identical-body/ETag ABA.

## Functions and ownership

1. `attach_journal() -> ObservedHead`: concrete authenticated original migration
   owner derives scope and InstallationLocator; perform only
   external GET/readback, validate immutable pin UID/body and original genesis
   version, then validate current head at the sole pinned location. Persist the
   exact immutable secondary DB pin with uniqueness on JournalIdentity. Repeated
   same-identity attachment returns the checked observation; a different profile,
   binding, locator, pin UID, initialization_id or genesis is rejected. A missing
   DB row permits only rebuilding this secondary association from exact original
   external evidence, not new initialization. Require the exact original anchor,
   signed schema and completed original witnesses even when the secondary pin is
   absent. Inspect all pins for the deployment/environment under the shared SQL
   lock; foreign-generation pins are not absence. Insert only the original pin,
   verify before commit and independently read it back before returning.
   No pin/entry/head PUT occurs here.
2. `publish_next() -> PublicationObservation`: concrete retained-original runtime
   owner reads one exact next audit/outbox row after the observed publishing
   head; validates its predecessor and fact grammar; conditionally publishes and
   reads back the entry; CAS-advances head by exactly one; verifies and persists
   the receipt. Read SQL is a short guarded snapshot; all S3 I/O is outside locks;
   final receipt insertion rechecks exact source identity. This call handles one
   entry, with no daemon or hidden retry loop.
3. `reconcile_publication(operation_identity)` uses the concrete retained-original
   runtime observer and performs reads only. Exact observed target means verified;
   unrelated newer state requires
   exact linked-chain verification or remains unresolved. Timeout, 5xx and lost
   reply never mean no effect. Do not automatically resend a PUT.
4. `freeze_published(expected_head, freeze_id)` requires the concrete authenticated
   original migration owner and an existing exact SQL pin. It never implicitly
   attaches. Reserve the exact predecessor/target with a freeze-only SQL action;
   only an acknowledged new reservation permits one conditional head PUT. It CASes
   the same exact head from publishing to frozen, preserving entry/sequence/hash,
   increments revision and verifies readback. Conflict returns conflict; a stale
   observed head never authorizes an unconditional overwrite. Lost reply is
   reconciled by exact identity without resend or settlement. Settlement requires
   the same retained request and exact observed receipt. Once frozen, normal
   publication refuses.
5. `read_verified_entry(version, sequence)` uses the same retained-original runtime
   observer and verifies exact-version bytes,
   shape, hashes and one predecessor. It does not verify the whole prefix.
6. `verify_frozen_prefix(max_entries=..., max_bytes=...)` uses the same observer
   and actual current frozen head. It checks every exact-version entry backward
   through sequence one's null/zero boundary and the independently pinned original
   genesis. The final complete head record, including version and ETag, must still
   match. Return bounded diagnostic metadata only after final original/credential
   refresh and actual quiescence. No partial result, caller head/genesis or resume
   cursor is accepted. This verifies published history, never an unpublished tail,
   writer exclusion, replay, successor generation or recovery opening.

Prefix limits are exact integers: `max_entries` is 0–4096 and `max_bytes` is
1–16777216. Reject booleans and a head beyond the entry limit before traversal
entry reads. Check cumulative declared payload before each GET, then validate
actual size/hash, canonical record/facts, scope, sequence and linked event hash.
The byte cap measures verified entry payload, not total network transfer; a
malformed reply can consume one existing record-bounded read before rejection.
Head/genesis and original admission retain their own existing bounds. Preserve
constant entry memory and the existing finite lifetime. Missing/corrupt history,
exhaustion, drift, deadline or cancellation yields no complete-prefix diagnostic.
Report requested limits, verified count/bytes, exact frozen head and genesis, with
`source_history_complete=false` and `recovery_authorized=false`. The exact genesis
must also match retained original bytes and publishing sequence zero/revision one.

The separate `verify_sealed_source` facade and protected
`journal-verify-sealed-source` command join that traversal to the observed sealed
database. A closed empty `sealed-source` SQL action reads named granted anchor
columns, requires the persisted seal to match the full authenticated original
and current epoch/sequence/head hash, and validates the seal enrollment boolean.
The exact admitted immutable seal trigger binds that flag to the anchor; runtime
does not independently read the enrollment column or receive a new grant.

Read the ordered audit/outbox sequence sets without filtering away rows beyond
the cut, at most 4097 rows each. Require exactly `1..seal.sequence`, a cut no larger
than 4096, and all outbox acknowledgments verified. Require the frozen head to
equal that cut. Visit every entry and compare its entire canonical body with the
stored publication request and exact local source join. Require verified
publication state and full receipt entry-reference equality, including version.
Counts, maximum sequence and a matching final hash alone are insufficient.

Before output, recheck the same seal and source inventory, exact head, original
genesis and authenticated custody. Use READ ONLY before original admission and
preserve existing action limits, actual worker joining and observer capabilities.
The result format `aep.local-journal-sealed-source.v1` includes the mutation seal,
frozen head/genesis, verified extent and limits, with
`sealed_source_matches_prefix=true`. It retains `source_history_complete=false`
and `recovery_authorized=false`: the proof covers equality with this sealed
database, not independent physical-source lineage, wider old-writer exclusion,
replay, successor handoff or recovery opening. See the
[sealed-source command](../../development/installation-sealed-source.md).

Runtime journal contexts derive scope, locator, pin and storage from authenticated
originals and admit one action. Publication and observation have disjoint purposes;
the observer rejects reservation, settlement and PUT. Its pin/observe transactions
set READ ONLY before checking the original runtime identity, schema, anchor and
pin. Existing advisory locks still have blocking effects. Validate exact stored
request digests, operation identity, state, source and receipts. Refresh originals
and credential custody before logical reads and after reads before output; gate
each actual GET and join its worker through cancellation. These observations
detect drift without atomically fencing remote changes. Reconciliation does not
persist a receipt or acknowledge outbox rows, even after a lost publication reply.

The runtime CLI uses dedicated protected original-input manifests. Publication
accepts only `--installation-inputs-file`; read/reconcile/prefix verification also
requires `--command-file` containing only object-version/sequence, operation
identity, or `max_entries`/`max_bytes`, respectively. `journal-verify-prefix` reuses
the protected observation manifest and rejects invalid limits before loading it.
Reject their former raw profile/database/binding/locator selectors. No migration
password, bootstrap or local binding key is required by these runtime contexts.

Migration attachment/freeze uses the separate protected
`aep.original-local-journal-migration-inputs.v1` manifest through
`--installation-inputs-file`, plus `--command-file`: `{}` for attachment or only
`expected_head` and `freeze_id` for freeze. Reject raw profile/database/binding/
locator selectors. Migration custody is mandatory with no runtime fallback;
bootstrap and local binding-key custody are unnecessary. Concrete role owners
share only finite lifecycle/freshness/cleanup mechanics. Attachment permits no
PUT; freeze derives its sole head PUT from its acknowledged reservation.

Return observations distinguish verified, conflict, unknown and rejected, with
positive local-child quiescence separate from remote outcome. An unreaped local
child or ambiguous remote operation remains owned and blocks unsafe settlement.
Each action has an aware UTC deadline, checked before/after waits and I/O.
All contexts derive it from protected inputs: the whole context is bounded by
420 seconds, with an action window of at most 60 seconds inside that expiry and
the remaining target lifetime. The attachment window begins after external
custody setup and includes its dedicated SQL admission. The SDK child inherits that wall
bound and self-terminates; existing connect/read maxima only narrow it. This is
a finite private operation limit, not measured capacity or a public HTTP promise.

The external CAS freeze is the linearization point for *head publication*:
an earlier append wins first (so freeze conflicts) or freeze wins first (so the
earlier append's ETag fails). A late immutable entry PUT can leave an unreferenced
object but cannot extend the frozen head. This does not prove process exit,
credential revocation, or protection from a writer that bypasses this protocol.

The DB change adds the secondary immutable initialization pin and exact publication
receipts, and permits pending->verified only
with their matching composite identity. Runtime gets only required SELECT/INSERT
and narrow transition privileges; historical audit/fact rows are unchanged.
Keep both received-head identity and entry identity, not an acknowledgment string
standing in for external evidence. Migration 28 adds these private tables through the existing
migration owner.

Initialization/attachment crash and loss rules are explicit:

| Observation | Result; permitted effect |
| --- | --- |
| Original installation locator missing or incomplete | Unavailable; no remote creation or DB attachment. |
| Deterministic pin absent, inaccessible, or UID changed | Unavailable/unknown or mismatch; never a first-creation grant. |
| Pin exists, head is 404 after partial provisioning or lost reply | Unknown; no S3 PUT/resend/reset. The external first-provisioning owner must reconcile its exact operation. |
| Exact pin and genesis/current head verified, DB attachment reply lost | Re-read the unique exact DB association; resume the same attachment, never replace it. |
| DB pin absent/restored, exact original external evidence intact | Rebuild only the secondary exact association under protected authority. |
| Same deployment/environment/generation with another profile/store | Rejected before publication; no second name/location is selected. |
| Publication or freeze reply lost | Read and reconcile the exact retained operation identity; otherwise unknown. |

All S3 creation in this increment is create-only publication of journal entries
after attachment. Head mutation is only checked append CAS or freeze CAS.

## Recovery boundary that remains closed

Fresh schema postconditions3 now provide a local persisted-source mutation seal.
The original migration owner derives its immutable record from the locked original
anchor: original installation, completed enrollment, epoch, sequence and head
hash. Source-table triggers lock that anchor and reject later operator/auth writes,
scope changes and protected truncation. This covers late factor/custody settlement,
capacity denial and session idle updates. Pending pre-seal work remains retained
when its later settlement is refused. Only exact receipt-bound outbox acknowledgment
and existing journal processing remain writable. Separate read-only seal observation
never retries an uncertain seal write or manufactures original authority.

This local fence does not revoke already-dispatched external effects or establish
unique physical-source custody across privileged restore/clones. Full original
source authority, complete drain, external freeze and successor exclusion still
belong to the recovery/deployment owner. See the
[mutation-seal contract and commands](../../development/installation-mutation-seal.md).

The existing design commits local denial plus pending outbox before external
acknowledgment. Loss of that database can lose an unacknowledged tail. Therefore
the frozen published prefix is not proof that all relevant local facts exist
outside the database. No caller-provided high-water or protected boolean repairs
this epistemic gap.

An eventual complete live barrier must first fence every local mutation path under
the same platform guard, wait out prior committing transactions, capture the
original current source's exact cut, drain every row through that cut, and freeze
the external head at that cut. A normal database max query or restored database
cannot supply the original-source/fence authority. Pending out-of-lock custody or
factor work must be unable to commit afterwards. This requires concrete source
lineage and old-writer fencing/quiescence evidence from the recovery/deployment
owner; the local seal alone does not establish that wider authority.

If the original source/tail is unavailable, keep the scope quarantined. A verified
published prefix, older planned checkpoint, successful PITR or current Secret is
insufficient to reopen. A write-ahead external attempt protocol could address
additional disaster cases, but is a separate architecture decision, not hidden
inside this increment. Likewise this increment does not add replay application,
successor generation, opening receipt, public login or platform grants.

## Selected opening producer and preserved recovery prerequisites

The protected opening producer remains in the existing local-operator owner.
It reads the original InstallationLocator, observes exact pin UID/bytes and
genesis/current versions, and reconciles actual local and external records.
Caller-supplied FrozenPublishedPrefix, complete flags, maximum sequence and pending
acknowledgment counts are not opening evidence. Existing publication/freeze commands
retain their limited meaning and cannot publish opening on their own.

Fresh installation needs original once-only provisioning lineage and actual
independent recovery qualification. For restoration, fence all writers through the
platform guard, reject late out-of-lock commits, retain the original source's
exact cut, drain/verify/freeze through that cut, apply complete deny-only replay
and establish old-writer exclusion before a protected successor generation serves.
Qualification must demonstrate recovery without the original cluster or Entra,
using selected independent journal copies and protected MFA recovery custody.
Local fixtures and a successful published-prefix read qualify only their components.

The existing v1 genesis has sequence zero and zero event hash; the current anchor
forbids generation changes and audit sequence rollback. A successor-generation
chain/replay handoff must therefore be selected and implemented before restored
opening. This addition authorizes no reset, same-generation thaw, copied-history
relabeling, alternate prefix or initialization backfill. Unknown original lineage,
missing tail, unqualified recovery or unavailable handoff leaves the scope closed
or fenced. Preserve all original pin/genesis and audit history immutably.

## Bounded denial derivation

`local_operators.replay.derive_denials` is a pure prerequisite. Its positional
inputs are the existing RuntimeScope and JournalBinding. Keyword-only inputs
are canonical `pin` and frozen `head` bytes, exact `head_version` ObjectVersion,
`entries_descending` tuples of ObjectVersion/bytes, and `max_entries`/`max_bytes`.
The caller owns provenance and authenticated observation. This function performs
no I/O, custody lookup, SQL, state application or successor/opening operation.

Validate scope, pin and frozen head, each exact key/version/hash/size, every
descending sequence/event-hash link and terminal zero/null predecessor. Reject
truncation and extra input with at most head-sequence-plus-one reads. Limits
remain 0..4096 entries and 1..16 MiB total entry bytes, plus independent existing
16 KiB head/pin/entry record limits. Buffer bounded validated records and reduce
in ascending sequence. Timestamps do not order facts; denied outcomes do not
discard retained facts. Return no partial projection on rejection.

DenialProjection holds immutable canonical bytes. Its `values()` method returns
a separate decoded copy. Format `aep.local-journal-denials.v1` binds full scope,
pin digest, exact frozen-head ObjectVersion, sequence, terminal event hash,
counted entry bytes and limits. Sorted bootstrap associations retain bootstrap
ID, Secret UID, enrollment and operator. Sorted enrollment restrictions retain
operator, disclosure, abandonment, permanent predecessor revocation, committed
revision, TOTP counter floor and consumed recovery slots. Sorted operator
restrictions retain revision floor, latest observed committed enrollment and
separate disable revision floor. Unknown subjects remain identifiers; no account,
factor, session, seed, credential or enablement decision is created.

Reject conflicting ownership, repeated/rebound bootstrap identifiers, duplicate
disclosure/abandonment/commitment, abandonment versus commitment, non-increasing
counters/revisions, duplicate slots and self/cross-operator predecessor links.
Abandonment and predecessor replacement permanently forbid later commitment/use,
including predecessors whose commitment was not observed. Bootstrap/disclosure
cannot follow observed terminal enrollment state. A known current enrollment
from commitment/disable constrains later predecessor, consumption and disable
subjects; explicitly null current state differs from unknown state. Disable
blocks consumption until a valid later commitment, and repeated disable requires
an intervening commitment. Commitment precedes its paired TOTP fact. A later
higher-revision commitment of a different non-tombstoned enrollment may follow
disable while the historical disable floor remains. New pending replacement
disclosure remains valid while an account is disabled.

These are checks among supplied observations, not a complete producer lifecycle
or source-history proof. The result always retains source_history_complete=false
and recovery_authorized=false. Original-source observation has the separate
composition below. Persistent replay destination/admission, application, durable
progress, successor generation and old-writer exclusion remain unfinished owners.
Original mutation-seal
guards are unchanged; this reducer cannot manufacture an ObservedHead proof.

## Pure destination denial reconciliation

`local_operators.reconciliation.plan_denials` composes the pure reducer with a
supplied nonsecret destination snapshot. It takes the same exact chain arguments
as `derive_denials`, plus `destination`, `max_subjects`, `max_destination_bytes`
and `max_output_bytes`. It accepts no report/projection instead of the chain.
There is no I/O, destination authentication, SQL, application or opening operation.

The closed canonical `aep.local-journal-destination-snapshot.v1` document contains
full scope, completed_enrollment, operators and enrollments. Operator rows have
operator_id, revision, enabled and active_enrollment. Enrollment rows have
enrollment_id, operator_id, recovery_generation, profile_sha256, state,
disclosure_claimed, last_counter, consumed_slots, bootstrap_id and bootstrap_uid.
Use existing five states and -1 unused-counter sentinel. No credentials, usernames,
custody material or sessions are accepted. This is not a complete database export.

Require closed shapes, canonical bytes, strict types/ranges, unique identities
and slots, exact scope/generation/profile, paired bootstrap fields and cross-row
ownership. An enabled account references its own confirmed enrollment. Disclosure
requires custodied, confirmed or abandoned state. Preserve consumed-slot order.
Entry limits remain 0..4096 and 1..16 MiB. Destination bytes are 1..16 MiB;
max_subjects is 0..16384 over the union of operator IDs, enrollment IDs and bootstrap
IDs across both views, counted by category. Secret UIDs are independently injective,
not a second subject count. Output is bounded to 1..64 MiB. Validate limits before
traversal and return no partial plan. Shared strict JSON decoding uses explicit
schema-derived node budgets: `32 * max_subjects + 64` for snapshots and
`128 * 16384 + 256` for plan decoding. Other callers retain 100000 nodes; depth 32,
duplicate-member, finite-number and canonical-number checks remain unchanged.

Reject cross-operator enrollment links and bootstrap ID/UID/enrollment/operator
rebinding. An enabled equal-revision identity must agree with a commitment observed
at that revision, including historical commitments. Disabled rows claim no current
authority and may retain a different active identity after a prior denial plan.
A later revision alone is not an identity contradiction. Preserve higher revisions
and existing disablement. Propose disable when the existing revision is below the
observed floor, at/below a disable floor, or uses a permanently tombstoned enrollment.
Never enable, change active_enrollment or manufacture confirmation/identity/factors.

Keep the higher TOTP counter and the original slot array, appending missing
observed slots sorted. Accumulate disclosure only in a representable state;
prepared/unknown disclosures remain explicit representation requirements.
Retain abandonment/predecessor tombstones without inventing a revoked SQL state.
Missing subjects keep their complete restrictions. Preserve existing abandonment
and stronger denials. completed_enrollment can only move false to true after an
observed commitment; no bootstrap authority is issued. Replanning a snapshot with
the proposed changes must remain valid and must not revive authority.

`DenialPlan` contains immutable canonical `aep.local-journal-denial-plan.v1` bytes;
`values()` returns a separate copy. Bind the complete source projection, exact
destination SHA256, full scope and limits. Return deterministic operator/enrollment
before/after changes, completed_enrollment before/after, missing subject IDs and
representation requirements. Always retain applied=false,
destination_authenticated=false, source_history_complete=false and
recovery_authorized=false. A plan does not supply destination admission, persistence,
atomic progress, lost-commit reconciliation, old-writer exclusion or successor
handoff. See the [planner guide](../../development/installation-denial-reconciliation.md).

## Original-bound observed denial derivation

`LocalJournalObserver.derive_sealed_denials(max_entries=..., max_bytes=...)`
composes the sealed-source traversal and pure derivation within one original
observation. It retains only the bounded exact ObjectVersion/raw-byte pairs
actually read and joined to original verified publication receipts. Derivation
uses the same observed frozen-head bytes/version and the original journal pin;
it never accepts another report/projection or fetches a second chain.

The closed `aep.local-journal-observed-denials.v1` envelope has `sealed_source`
with the existing complete agreement report, `denial_projection` with the pure
result, and `applied=false`, `source_history_complete=false` and
`recovery_authorized=false`. Scope, pin, exact head/version/cut and original seal
remain bound by their existing checks. It is observation evidence, not a
transferable capability to apply restrictions.

Complete reduction and canonical envelope serialization use the finite owner's
existing joined worker before the final seal/head/original freshness checks.
Cancellation or expiry withholds success and joins actual computation before
return; no detached thread may survive cleanup. Only a current, quiescent
observation issues a result. The protected `journal-derive-denials` command uses
the same original observation manifest and closed bounds as sealed verification,
validated before credential loading. Prepared output bytes are emitted without
decoding or reserializing after owner closure. Valid output expansion may exceed
the generic JSON input default. Freshness applies at issuance, not during blocked
stdout delivery. Existing verification reports, SQL actions, grants and schema
are unchanged. See the [command guide](../../development/installation-observed-denials.md).

## Implementation surfaces

- New `local_operators/journal.py`: closed records, DB receipt owner and finite
  command operations.
- New `local_operators/journal_storage.py`: narrow journal S3 facade.
- One small extracted shared bounded S3 primitive plus the mechanical caller
  change in `cloud_workspaces/custody.py`; preserve the workspace public facade.
- New local journal migration 28 and its single `db/migrate.py` registration;
  the existing migration owner serially registers it.
- Narrow `local_operators/__main__.py` and `inputs.py` additions for protected
  installation locator/binding/command dispatch; reuse LocalCustody unchanged.
- New unit/backend journal tests and scoped local-operators guide additions.

Do not edit API/Domain/OpenAPI/session/grants, old migrations25/26 or public
workspace profiles. The shared transport extraction needs explicit ownership and
affected upload transport regressions, rather than silently broadening scope.

## Meaningful verification and external prerequisites

Deterministic and actual bounded PG/HTTPS-S3 controls must cover two concurrent
append CAS writers; create-only same/different bytes; append-vs-freeze race; late
old-ETag request; lost entry/head/freeze replies; exact-version tamper; non-null
version requirement; forbidden filesystem/version-disabled profile; duplicate,
gap, branch, unknown fact and old missing-fact records; bounded responses and
child cancellation; denied runtime freeze; selection of an object-storage binding
other than spec.recovery.journal_binding_id; duplicate binding IDs; same identity
with changed profile digest, endpoint, bucket or prefix; concurrent attachment
attempts with different pins; missing/rolled-back DB pin with an
existing exact external head; pin replacement UID, pin-present/head-404 and lost
attachment reply; missing original installation locator; receipt rollback and crash between
external publication and receipt commit. Preserve the existing local-only proof
boundary and retained failure evidence. Fixture provisioning explicitly supplies
the pin/genesis before product attachment and is not product initialization proof.
No local double qualifies provider IAM,
durability or real conditional atomicity.
Include an exact generated-name acceptance control through the existing
LocalCustody parser (17/32/32-character labels, total 83 characters) and rejection
of any name not equal to the recomputed full-hash name. No truncation or alias.

Externally supplied prerequisites for deployment qualification are exact regular
bucket identity/region/endpoint, enabled versioning, current controlled publisher
identities, an independently durable unique InitializationPin for each canonical
JournalIdentity plus its original protected InstallationLocator/expected UID and
exact genesis, which candidate profiles cannot replace,
no delete/lifecycle interference during the supported retention,
retention >= longest recoverable backup plus reconciliation margin, separately
administered verified recovery-copy policy, and actual selected-provider
conditional-race/readback qualification. The complete recovery owner additionally
needs original-source completeness and exact old-writer fencing/quiescence. None
is replaced by a settings boolean or automatically provisioned by this owner.
