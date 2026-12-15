# Agent activation invocation custody

Activation first admits a protected, immutable invocation. It does not run a
model or execute reviewer/verifier duties. A later transaction may publish an
active version only after all genuine predecessors are available. The first
profile contains exactly root, reviewer and verifier; helpers, scorers and
request-time or duty model overrides remain unavailable in this profile. Preserve
the authored definition's stored `model_selection` as configured selection;
this custody pack performs no model resolution.

The authenticated pending-admission and current-read custody pack is implemented.
Candidate binding, current model consumption, forward registration and successful
activation retain separate verification boundaries.

## Types and bounded records

Every object below is closed. `I` is the existing bounded identifier, `H` is a
lowercase SHA256 digest, `P` is an exact positive safe integer, `N` also permits
zero, and `T` is the canonical UTC timestamp. Booleans are not integers. Reuse
the existing canonical JSON and bounded byte encoding. Bound original documents
to 64 KiB and parse before hashing; public request bounds remain unchanged.

`AuthoredReference` contains exactly `agent_definition_id:I`, `revision:P`,
`candidate_digest:H` and `author_principal_id:I`. Authors come from protected
definition originals, never request fields.

`InvocationHumanReference` contains exactly:

```text
principal_id:I
session_hash:H
identity_provider_id:I
provider_revision:N
principal_authorization_revision:N
tenant_authorization_revision:N
project_authorization_revision:N
recovery_generation:I
original_session_expires_at:T
identity_validated_at:T
```

This reference stays in protected storage. It is not a capability and must not
appear in public receipts, logs or workflow history.

`AgentInvocationOriginal` contains exactly:

```text
schema_version:1
kind:"agent_activation_invocation"
invocation_id:I
tenant_id:I
application_project_id:I
canonical_target:I
request_bytes:bytes
request_sha256:H
root:AuthoredReference
reviewer:AuthoredReference
verifier:AuthoredReference
assignment_id:I
assignment_revision:P
assignment_original_sha256:H
policy_publication_id:I
policy_original_sha256:H
server_contract_identity_sha256:H
human:InvocationHumanReference
created_at:T
expires_at:T
original_sha256:H
```

The canonical target is the root definition ID. Hash the complete canonical
original excluding only `original_sha256`. Verify request bytes against their
digest and the existing `AgentDefinitionCommand`. Generate a new invocation ID
through `domain.identifier()` only on first admission; existing idempotency owns
retry identity.

`AgentInvocationHead` contains exactly:

```text
schema_version:1
tenant_id:I
application_project_id:I
invocation_id:I
revision:P
state:"pending"|"applied"|"rejected"|"expired"|"canceled"
original_sha256:H
cancellation_generation:N
result_version_id:H|null
result_version_sha256:H|null
updated_at:T
```

Initial revision is one. Exactly one terminal transition advances it to two;
terminal heads are immutable. Both version references are populated exactly
for `applied`. The first custody implementation may create pending, expired and
canceled states only. It cannot fabricate a rejection decision or applied
version before their genuine owners exist.

## Authenticated command and read

Retain the existing authenticated POST at
`/v1/tenants/{tenant}/projects/{project}/agents/{id}/activate` and its existing
`AgentDefinitionCommand`. Require current `project.agents.manage` and
`project.agents.read`, normal Origin/CSRF, contract identity and idempotency.
Current permission and scope checks occur before historical replay and after
waits. A model/default consumer separately checks its actual read permission;
activation admission does not imply credential-management rights.

First admission returns HTTP 202 with this exact receipt:

```text
schema_version:1
invocation_id:I
agent_definition_id:I
revision:P
candidate_digest:H
state:"pending"
expires_at:T
```

The revision and candidate digest identify the requested root definition.
`active_revision` and active state remain unchanged. A valid invocation requires
the genuine current assignment and policy, three distinct non-disabled authored
definitions and exact locked current revision/digest pins. Preserve the author
independence rule: reviewer/verifier authors may coincide with each other, but
neither they nor the assignment publisher may equal the root author.

Expiry is the earlier of database admission time plus 120 seconds and the
original session expiry; refuse if no time remains. Retries never extend it.
Permit at most one pending invocation per tenant/project/root definition.
A different admitted request while one remains pending conflicts. Expire a due
pending head under the same ordered locks before admitting a replacement, so an
abandoned invocation cannot permanently block the definition.

GET beneath that same agent at `/activation-invocations/{invocation_id}` requires
current `project.agents.read`. Return exactly `receipt` (the immutable receipt)
and `head` (the public head below). It performs no resolution or expiry write.
Return not-found for absent or foreign scope, without exposing hidden records.

```text
head:{revision:P,state:"pending"|"applied"|"rejected"|"expired"|"canceled",
      cancellation_generation:N,result_version_id:H|null,
      result_version_sha256:H|null,updated_at:T}
```

HTTP replay reauthorizes the current requester and returns the saved 202 receipt
without renewing it, even if the original invocation later became terminal.
Consumption additionally rechecks the original human reference, current denials,
expiry, cancellation/recovery identity and all pinned authored predecessors.
Disablement cancels a pending invocation atomically. Definition, assignment,
policy or recovery changes never retarget an existing invocation.

The selected disable command requires both current `project.agents.read` and
`project.agents.manage`: its concrete transaction owner reads and cancels pending
invocation state before returning the definition. This strengthens the earlier
manage-only declaration. Read-only and manage-only callers refuse, including on
historical replay; both grants are rechecked after waits and before commit.
Preserve the existing command body and current-authority issuer.

## SQL ownership and transaction boundaries

The authenticated route mints a private transaction-bound
`CurrentAgentInvocationAuthority` only after actual current human authorization.
It binds the exact connection/transaction, scope, original human, cancellation
custody and recovery identity. No public constructor, supplied Boolean, callback,
arbitrary SQL role or caller-provided context substitutes for that owner.

Retain immutable canonical originals and mutable heads in separate scoped
relations. Enforce original/head correspondence, unique tenant/project/definition
pending ownership, canonical bytes/digests and terminal immutability in SQL.
Use FORCE RLS, existing fixed role identities and least-privilege grants.
The original and initial head commit atomically with the existing idempotency
result. Successful activation later commits its immutable version, active-head
CAS, terminal invocation and result in one transaction.

Follow current human/scope and command admission before ordered agent, policy
and assignment locks. Sort multiple definition identities consistently. Reuse
the assignment owner's ordering rather than adding a late lock acquisition.
Recheck permission, current heads, recovery and database time after waits and
before commit. Use existing 2/5/10/5-second transaction bounds. Perform no network
or inference work under SQL locks. Cancellation joins owned work before return.

Prepare the schema through an explicit isolated fixture first. The lead
registers a new ordinary successor after the enrollment migration is accepted;
never modify an existing migration's source closure or checksum. Fixture SQL
proves mechanics, not ordinary installation or active-agent readiness.

## Candidate binding and active Run binding

The next participant exposes separate internal interfaces:

```text
read_activation_binding_context(CurrentAgentInvocationAuthority, invocation_id)
    -> CurrentActivationBindingContext
read_run_binding_context(CurrentRunAdmissionAuthority, run_admission_id)
    -> BindingContext
```

Neither accepts definitions, slots, eligibility lists or a role parameter.
Activation rereads the original, assignment, policy and exact authored revisions.
Its slots are root, reviewer and verifier; the root has no parent and both duty
slots refer to root for model fallback only. The packaged mandatory policy owns
review and verification purposes. Existing template/profile mapping owns the
root purpose. There is no activation workspace or attachment sentinel.

Use a distinct candidate context type. Preserve the existing Run path's genuine
active `AgentVersion`, workspace, attachment and admission-original requirements.
An authored candidate cannot satisfy them. Share only pure purpose, graph and
precedence logic: configured selection, then current project purpose default,
then parent fallback. Read defaults only when that tier is reached. No duty
override, recursive delegation or shared cancellation authority follows.

The first adapter reads candidate facts only. Its private factory requires the
actual transaction-bound invocation authority and calls the existing current
invocation reader before reading the three exact authored settings records.
Recheck their canonical digests and identity correspondence under the existing
ordered locks. Preserve the stored model selection, including an absent selection;
do not read defaults, infer eligibility or resolve a model in this participant.

Return an immutable, nonserializable candidate context with invocation and scope
identity, original invocation/assignment/policy digests, expiry and three candidate
slots. Each slot retains its actual authored reference, immutable settings, purpose
and parent relationship. A private recheck returns through the same authority and
original reader; a closed transaction, changed head or original, expired invocation,
revoked human permission or cancellation invalidates the context. Detached copies
of exposed settings cannot mutate its retained facts or become authority.

Reuse the existing pure specialist purpose mapping against those actual candidate
facts, and the packaged policy's exact review and verification purposes. The
historical specialist source is frozen in a migration closure; do not refactor it
for this adapter. Never call the active-Run evaluator, construct a Run binding
context or invent an active version, workspace, attachment or eligibility list.
Original-owner native tests must cover authority expiry and revocation, changed
heads/assignments/policy, wrong transaction/scope, cancellation and immutable
snapshots. This participant creates no new SQL records or successful activation.

## Current consumption and eventual active version

A later `ModelConsumerAuthority` is minted by the concrete activation or Run
admission owner in its transaction. It binds invocation identity/digest, scope,
human/recovery identity and cancellation custody. It is nonserializable and
cannot borrow `PublisherAdmission` or publisher-administration permissions.

`resolve_current_invocation_models(authority, invocation_id)` resolves its own
stored slots and returns transaction-bound `CurrentModelConsumption` values
with `recheck()`. Each immutable original joins the invocation and slot, authored
definition, purpose, selected/resolved model, selection source, actual defaults
revision/digest when used, active configuration/qualification and gateway
registration/designation/boot/load originals, current authority, recovery,
observation time and fixed expiry. One invocation/slot has one immutable result;
changed semantics require a new invocation.

Reuse active configuration, qualification, gateway load, settings and cache
owners. Preserve their active-publication expiry rules. Factor shared SQL fact
validation without sharing publisher or consumer issuance authority. The first
model profile remains the existing anonymous project Responses qualification.
This participant makes no model request or reservation; actual calls still need
C20 task/runtime/lease authority and genuine workload TLS identity.

Successful activation publishes a separate immutable AgentVersion joining the
root definition, invocation, assignment, policy, three resolved model bindings
and consumption originals, configuration/runtime/resource/budget originals and
every selected extension original. Exactly one of each required predecessor and
complete extension coverage are mandatory. Definitions and identifiers alone
cannot substitute for those originals. Version identity hashes canonical
schema version, kind, tenant, project, definition, revision and candidate digest;
its content digest covers the complete version excluding that digest.

Activation does not activate its duty definitions automatically. Each may admit
its own candidate invocation. A later Run requires actual active versions for
all three definitions and a genuine Run-admission producer. Missing predecessors
keep successful activation and execution unavailable.

## Verification and serial delivery

First verify invocation records and authenticated custody: actual login/CSRF,
permission separation, exact source/author pins, historical replay, competing
pending requests, expiry/replacement, disablement, membership/recovery changes,
both lock arrival orders, rollback and direct-SQL/RLS immutability. Independently
observe unchanged active revision and absence of network/model effects.

Then verify the typed candidate adapter and current consumption participant
against accepted predecessors. Positive native consumption requires genuine
published configuration and qualification; supplied fixtures cannot qualify it.
Ordinary migration registration, installed qualification, successful activation,
Run admission, independent duty execution and C20 remain separate acceptance work.

The composed custody checks cover 1,560 selected Python unit cases and all 56
native invocation cases against the current M67 predecessor, with the invocation
DDL installed explicitly by the fixture. The first native run retained one stale
M66 assertion; its corrected focused rerun passes. Current permission maps agree,
the generator check is current, and its TypeScript 5.9.3 output type-checks after
the recursive Case Jira JSON alias correction. These checks establish source and
fixture behavior, not ordinary migration or installed activation qualification.

## Selected ordinary registration

Register the empty invocation catalog as application M68 with installation
postconditions 18, following the exact M67 predecessor. Knowledge and Memory
remain M3/postconditions 2. Preserve all historical migration units and every
source byte they reference, including the M67/M3 catalog closure. New forward
modules own the invocation DDL and complete resulting catalog; replay verifies
that catalog without repeating historical DDL. Append the ledger row atomically
only after exact schema, functions, constraints, triggers, policies and grants
pass verification. Wrong identities, domains, prefixes and extra privileges refuse.

Keep nonapplication inventory correspondence pinned to the M67 enrollment unit,
not the latest application unit. Advance current application origin/checksum
bounds, ordinary dispatch and installation verification together. Fresh signed
origins retain the absent-predecessor contract. Existing physical installations
require their separate authenticated upgrade lifecycle; changing a version
constant grants no upgrade authority. Controlled fixture upgrades establish SQL
mechanics only. Ordinary package capture, signed fresh initialization and installed
custody must be qualified separately from positive activation.

## Ordinary migration source evidence

Application M68/postconditions 18 now registers the existing empty invocation
catalog after exact M67. Complete catalog validation runs before ledger append
and on replay without recreating DDL. Knowledge/Memory retain exact M67 source
correspondence. All 100 historical source files and every historical unit remain
unchanged. The ordinary HTTPS fixture no longer installs invocation DDL separately.

Independent review found zero scoped findings. Retained checks cover 429 unit,
46 migration, 56 actual HTTPS and 66 enrollment cases; 26 fixture owners are absent
and 58 protocol lifecycles joined. Original failed attempts remain retained.
Package, signed fresh initialization, installed qualification, successful
activation and model execution remain unproven by this contribution.

## Candidate binding source evidence

The current candidate binding reader now derives exactly three authored slots
through the authenticated invocation owner. It preserves canonical settings,
purpose and absent model selections, and rechecks the same transaction, human,
policy, assignment, authored heads, cancellation and expiry. The immutable context
does not create active versions or resolve models. Independent review found zero
scoped findings; retained evidence covers 197 unit and 31 authenticated native M68
cases, three fixture owners absent and 67 protocol lifecycles joined. The original
cancellation failure remains retained. Installed and successful activation,
ModelConsumer and model-runtime qualification remain separate.

## Selected model-choice preparation

The next nonspending participant is
`prepare_activation_model_choices(CurrentAgentInvocationAuthority, invocation_id)`.
Its private immutable result retains the actual binding context and three slots,
with current agent read/manage and `project.models.read` authority. It uses configured
selection, then the exact-purpose default, then the whole parent selection. A
present invalid value refuses instead of falling through. Configured selection
bypasses defaults; distinguish unconsulted defaults, absent defaults and present
revision/digest/member. Each present member retains its M63 configuration revision
and candidate digest. New desired drafts do not replace an active predecessor.

Discover genuine originals and lock agent, policy and assignment first. Before
the invocation-head lock, acquire the same tenant/project defaults identity guard
used by `ModelDefaults.save`, in shared mode, only when defaults are consulted.
This also serializes absent-default creation. Then obtain the binding context and
verify correspondence; never acquire that earlier lock after a returned context.
Recheck the same transaction, permissions, recovery, cancellation, expiry and
consulted defaults. The preparation performs no SQL writes, network call, spending
or model admission and cannot become a retained consumption original.

Full model consumption still needs a least-privilege protected SQL access owner
within the same transaction, current allocation, executing gateway and genuine
settings/cache capability originals. Publisher administration, a second elevated
connection, copied fixtures or invented capability digests cannot fill these gaps.

## Fresh entry and retained defaults lock

Preparation refuses when the actual backend already holds a row-lock-enabling
or stronger relation lock on agent_invocation_heads, before discovery or any
new earlier lock. This enforces fresh entry without a caller flag or changes to
the frozen binding owner. Binding-first followed by preparation must refuse for
both configured and default selections; normal preparation followed by recheck
remains supported.

An enclosing savepoint rollback can release the defaults advisory lock while
the outer transaction identity remains unchanged. Recheck must prove that the
same backend still holds the exact bigint-key advisory shared lock used by
ModelDefaults.save; it never reacquires that earlier guard after binding.

Current fixtures can compare a genuine M63 original revision with a newer desired
draft while active revision is null. They do not establish actual active-publication
predecessor preservation: that requires genuine gateway and qualification originals.

## Model-choice source evidence

The private nonspending model-choice participant is integrated. It retains the
actual invocation authority, three authored slots and configured/default/whole-parent
provenance. Current agent read/manage and models.read, recovery, cancellation,
expiry and the same transaction remain mandatory. Configured selections bypass
defaults; consulted defaults retain exact M63 revision/member/digest originals.

Fresh entry refuses an already held invocation-head relation lock before any
locking freshness check. Consulted defaults use the exact ModelDefaults.save shared
advisory identity; recheck proves that the same backend still holds it after
possible savepoint rollback, without reacquiring an earlier lock.

Independent review found zero scoped findings. Final evidence has 65 unit and
22 native passes; two separate boundary controls repeat cases in that native set.
Seven fixture resource sets are absent and 85 protocol lifecycles joined. Earlier
regression failures and unavailable dependency launches remain retained. Replacement
dependency verification restored tooling; the deletion cause remains unknown.
The newer-desired-draft control has active_revision null and therefore proves no
active-publication predecessor. Protected original access, allocation, genuine
capabilities, gateway execution and successful activation remain separate work.
