# Private authority transaction and observation protocol — revision 0003

This is a prospective application_db owner contract, not an implemented database
schema, a new public API or a replacement for existing authorization owners.

## Durable rows and unique identities

B owns new tables under the existing application `aep` schema:

| Relation | Key and purpose |
| --- | --- |
| wi_trust_state | TrustKey unique; current exact trust policy digest/bytes, monotonic revision and active/revoked/reconciliation state; independent trust owner only |
| wi_binding_authority | AuthorityKey primary identity; current BindingAuthority |
| wi_source_subjects | exact canonical issuer/subject hash primary key; one admitted scope/consumer/purpose owner; conflicting reuse refuses |
| wi_qualification_observations | (tenant_id, evidence_id) primary key; immutable original bytes/digest/authenticated producer/subject; conflicting replay refuses |
| wi_qualification_validity | exact evidence identity, monotonic revision/state and expiry; never overwrites observation bytes |
| wi_dispatch_attempts | server operation_id primary key; unique (scope, authenticated requester, retry key); request/closure identity immutable |
| wi_denial_journal | (scope, denial_revision) unique append-only chain; persistent original denial and recovery evidence |
| wi_dispatch_outbox | (operation_id, event_kind, event_revision) unique; queued execution/cancellation/reconciliation ownership |

The normal canonical migration owner supplies exact final DDL/constraints and
migration number after current source aggregation. Scope fields are not optional;
project scope has exact project ID, tenant scope has null project ID. All rows have
forced RLS under actual aep.tenant_id and exact project/environment predicates at
the facade. Runtime DB role cannot own tables or bypass RLS. Observation/journal
rows are append-only; only their narrow owner can update current index/attempt
states. Observers use independent read-only access, never seed passing outcomes.

The global source-subject uniqueness guard contains only exact hashes and owner
coordinates, not tokens. Its narrowly privileged owner checks cross-tenant reuse
without disclosing foreign row content to callers; no general RLS bypass is passed
to a tenant request. Final source must prove this owner and index atomically.

## Ordering and serialization

Use the existing outer transaction and current request authorization; never open
an independent side transaction that can commit through a failed outer request.
Fixed applicable lock order:

1. Existing API idempotency receipt, if this call has one.
2. Existing environment desired/denial/recovery guard, exact tenant/project.
3. Source-subject claim guard, when registering or rebinding; deterministic digest
   order when more than one is involved.
4. wi_binding_authority rows, deterministic AuthorityKey order.
5. Current trust rows, sorted TrustKey; the exact complete release/producer dependency union.
6. Qualification validity rows, sorted evidence ID, including revocation writers.
7. Dispatch operation/attempt, then corresponding outbox/audit append.

Actual upstream identity/authorization owners must participate through the same
ordered guard/fence protocol. A stale copied current-authority mapping does not
close the race. Missing canonical guard integration is a setup/design integration
gap, not permission to accept caller versions. All paths use the same ordering;
revocation does not lock an attempt first and then invert the guard order.

The independently authorized trust-update transaction locks ONLY its sorted trust
rows and appends one source-owned trust-revision outbox event; it never subsequently
acquires an environment, binding, qualification or attempt row. It therefore cannot
invert the start path's lock order. The synchronous trust-row commit is the barrier;
async workers later enumerate/reconcile dependent attempts under their own normal
ordered transactions. They cannot delay or waive the current trust comparison at
any admission/result boundary. A start holding the trust lock commits before the
revocation or sees the newer revision and refuses; an original earlier permit is
fenced at completion. The outbox event retains exact trust key/revision and original
owner identity even if a provider or cancellation target is unavailable.

At each admission/claim/start/result boundary, compare exact closure, configuration,
identity/authorization/denial/recovery/binding versions, current release-signing/producer trust key+digest+revision+state, current evidence digest and
validity revision, actual server clock/expiry, current authenticated executor and
existing task/approval/budget/purpose scope. No ambient credentials or target lookup.
Monotonic revisions use compare-and-set; overflow refuses rather than wraps.

## Transition table

| Operation | Allowed before | Durable result / effect boundary |
| --- | --- | --- |
| enqueue | active binding, exact current versions | append queued attempt + execution intent atomically; no credential/provider call |
| claim | queued; exact eligible executor | claimed with unique server claim_id and finite lease; still no handoff authority |
| start | current claimed lease | recheck every guard; commit started once; produce original StartPermit only after commit |
| record_handoff | started; same permit/owner | record actual dispatch observation, state handed_off; absence remains unknown, never assumed not sent |
| finish | started or handed_off, same actual owner | current guards permit completed result; changed/denied guards retain original evidence as result_fenced plus reconciliation |
| deny/invalidate | any binding/qualification state under guards | increment persistent denial/current index, prohibit starts/results, mark relevant claims/attempts and append cancellation/reconciliation intent atomically |
| crash / lost start or handoff response | claimed/started/handed_off | retain ownership and reconciliation_required where effect is uncertain; no blind replay |
| restore | any | compare independently recovered denial high-water and exact authority generations; missing tail => reconciliation_required; no un-revoke path |

Expiry of an unstarted claim may return it to queued only after proving no committed
start for that claim and original executor quiescence. A started attempt is never
requeued merely because its lease expired. Exact duplicate enqueue returns its
original operation only after current authorization; different request bytes
conflict. Duplicate start returns an observation of the original state, never a
fresh executable permit. A lost permit requires reconciliation, not deserialization.

A dispatch after committed start may race denial before the actual socket write.
Classify it as in-flight: request cancellation, fence acceptance, observe actual
external state. Do not claim a distributed atomic SQL/network boundary. No lock
spans SDK token refresh, credential read, network I/O, waiting or cleanup.

## Original owner and evidence

D's fixed trusted dispatcher obtains the permit, calls only its source-registered
adapter for that exact scope/purpose, and retains actual task/client/process custody.
It records original handoff/outcome evidence and returns it to B. There is no generic
execute(callback), caller executable, injected cloud identity or fake effect result.
Cancellation uses that original owner; failed cleanup retains the attempt/fence.
External state can remain unknown even after the process stops. Outcome completion
never implies cleanup or provider rollback. Reconciliation proves both separately.

Disabled adapters refuse before any token file, metadata, SDK constructor, provider
call or trusted credential handle is opened. Positive observation credit requires
independent real invocation/custody records. A test's callback counter or synthetic
row cannot satisfy the complete runtime criterion.

## Independent TDD observations to freeze before implementation

- Real database transactions: concurrent enqueue/start/deny barriers, exact lock
  order, current-version change, evidence expiry/revocation, RLS and foreign scope.
- Denial before claim and between claim/start: zero original credential/network
  handoff; denial after start: actual retained attempt/cancel request and no result
  acceptance, without claiming rollback of a sent effect.
- Crash after commit before response, lost provider response and duplicate retries:
  one immutable operation, no second effect, explicit reconciliation ownership.
- Old configuration/backup restore with newer denial tail: never reactivates;
  inaccessible/missing tail leaves fail closed and cannot be called recovered.
- Independent full returned rows/version chains/outbox identity and read-only
  postconditions, not only booleans or expected exception names.
- Setup failures (producer/authentication/tool/DB/containment/cleanup) remain setup
  failures, never expected policy denials. Valid positive setup precedes negative
  cryptographic/provider trials under their actual qualified owners.

These are source/oracle obligations, not executed tests or a fabricated node count.

## Exact0003 repair obligations

- No B ingestion/activation/start/result path may bypass the current trust guard
  because it received an original C object. Historical authentic bytes are separate
  from current trust eligibility. Missing trust owner integration remains setup.
- Activation repeats exact catalog/entry/schema/configuration/closure equality
  against C's original same-snapshot member data; a different authentic catalog
  cannot authorize a fabricated closure.
- OwnerScope lacks binding_id; AuthorityKey adds the actual per-binding ID. A batch
  compiler validates every selected binding in that scope, not a one-binding slice.
- Add deterministic actual database races for trust change/revocation before start
  and after start before finish, with cancellation workers deliberately delayed.
  Zero post-commit starts and fenced late results must not depend on those workers.

- C receives the original TrustReadContext explicitly. Its catalog result binds
  actual008 policy/public-key inputs to the same current-policy snapshot identity;
  B compares those original dependencies, not an unrelated valid trust identity.
  C evidence ingestion likewise compares actual authentication's policy/material
  identity to the exact original context. Current-state recheck is in addition to,
  never a replacement for, proving which trust material authenticated the bytes.
