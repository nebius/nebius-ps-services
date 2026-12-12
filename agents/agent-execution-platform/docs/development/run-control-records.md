# Run control records

Implemented pure private record boundary of
[FEAT-010](../design.md#feat-010-distributed-agent-runs), with local source checks
and independent review. Installed-package and original runtime qualification
remain unfinished. The existing [Run
behavior](../contracts/behavior/distributed-agent-runs.md) and public schemas retain
their owners.

The separate [Run owner records](run-owner-records.md) implement ten additional
inert records and two pure codecs, with 377 focused passing controls in a
2,287-test combined selection and independent zero-finding source review.
This guide's four classes and APIs remain unchanged; the combined run includes
their existing controls, so test counts overlap. Original authority, SQL,
installed-package and runtime qualification remain separate gates.

## Contents

- [Scope and status](#scope-and-status)
- [Codec interfaces](#codec-interfaces)
- [Canonical encoding](#canonical-encoding)
- [Scalar formats](#scalar-formats)
- [Record fields](#record-fields)
- [Run lease target](#run-lease-target)
- [Run fence original](#run-fence-original)
- [Run lease renewal original](#run-lease-renewal-original)
- [Run resume outcome original](#run-resume-outcome-original)
- [Fence matrix](#fence-matrix)
- [Resume outcome matrix](#resume-outcome-matrix)
- [Validation boundary](#validation-boundary)
- [Meaningful tests](#meaningful-tests)
- [Implementation paths](#implementation-paths)
- [Delivery and remaining gates](#delivery-and-remaining-gates)

## Scope and status

Select only `RunLeaseTarget`, `RunFenceOriginal`, `RunLeaseRenewalOriginal` and
`RunResumeOutcomeOriginal`, and the two codecs below. These are inert immutable data
classes at their final production path. Their names do not prove that an original was
produced, a lease exists, or a transition occurred. No ready/qualified/authorized flag
is added.

Pure source preparation may precede SQL migration allocation after canonical
publication, exact dependency pins and fresh isolated coding/test admission. The wider
Run owner foundation, its SQL/table/access/identity/locking/budget decisions, other
records, current-human factory and storage receipt provenance are not selected by this
unit. No public Run route, controller, grant, registry or migration is introduced.

## Codec interfaces

```text
_decode_run_control(kind: str, raw: bytes) -> RunLeaseTarget | RunFenceOriginal | RunLeaseRenewalOriginal | RunResumeOutcomeOriginal
_encode_run_control(record: RunLeaseTarget | RunFenceOriginal | RunLeaseRenewalOriginal | RunResumeOutcomeOriginal) -> bytes
```

`kind` is an exact built-in `str` equal to one of the four class names. Select through a
fixed internal table only after that check; never use dynamic attribute/import lookup.
`raw` is exact built-in `bytes`, checked before length, decoding or iteration. The
encoder accepts only the exact four classes, selected by class identity before any
hashing/equality or field access. Subclasses, duck-typed mappings, sequences and custom
conversion hooks are rejected.

Both functions use `ValueError("run_owner_input")` for malformed input, with no record
values or chained parser diagnostics exposed. The codecs do not report
`run_owner_unavailable` or `run_owner_conflict`, which would imply an actual
owner/current-state check. No current-state or SQL diagnostic translation belongs here.

The four classes are frozen, slotted and detached. Fields contain only exact native
scalars, immutable tuples and the declared nested exact `RunLeaseTarget`; no mutable
dictionary/list or source-object alias survives decoding. Repr identifies the class
without its values. A caller may construct inert data, but the encoder revalidates every
field and matrix; construction is never authority or a substitute for validation. No
other constructor, receipt factory, mutable view, generic serializer, pickle support,
compatibility alias or public package re-export is selected.

## Canonical encoding

Both directions enforce at most 65,536 canonical encoded bytes, including all keys and
nested data; equality at the ceiling is allowed. Decode strict UTF-8 JSON with closed
object keys, required fields and no duplicate members. Reject missing/unknown keys,
malformed Unicode, nonfinite numbers, floats in integer fields, trailing data and
noncanonical encodings. Reuse `ai_support.contracts.strict_json` with the selected byte
limit and `canonical_json`; require exact re-encoding equality with the supplied bytes.
Validate native bytes before invoking either helper. Do not instantiate a
`ContractRegistry` or read its schema file at runtime merely to validate this closed
private format.

Every selected record, including nested `RunLeaseTarget`, requires exact integer
`schema_version=1`. It is never defaulted, omitted, renamed to `version`, or accepted as
a bool/float/subclass. It participates in canonical bytes. This is new private
preparation, with no old-payload migration or dual format. Existing public Command,
CommandReceipt, Run, Binding, CoordinatorIdentity, CoordinatorLease and
HumanIdentityLease schemas remain unchanged.

Wire arrays decode only to the declared exact tuples. Original-ID tuples are already
sorted by full Unicode code-point string and duplicate-free; reject wrong order rather
than silently sorting. Canonical object key ordering remains the existing canonical JSON
helper behavior. Encode a validated fixed-field projection only; no arbitrary `asdict`,
`getattr` discovery, duck typing or caller-defined callback is used. Neither codec
generates IDs, reads a clock, performs IO or computes a current authority verdict.

## Scalar formats

All record keys are required. `null` is accepted only where the field type and intrinsic
matrix allow it; absence is never interpreted as null. Public-schema bounds still apply
where a selected field refers to an existing public identifier.

| Scalar | Exact selected rule |
| --- | --- |
| `ID128` | exact str,1..128 UTF-8 bytes, no NUL; request identity bound unchanged |
| `ID512` | exact str,1..512 Unicode code points, no NUL, strict UTF-8; existing public field constraints still apply |
| `NONNEG` | exact int in0..9007199254740991; bool/float/subclasses rejected |
| `OriginalIDs` | exact tuple of ID512,0..64 entries, sorted by complete Unicode code-point string and duplicate-free; wire array decodes only through exact closed codec, never arbitrary Sequence |
| `POS` | exact int in1..9007199254740991; bool/float/subclasses rejected |
| `SHA256` | exact str matching lowercase [a-f0-9]{64} |
| `UTC6` | exact str YYYY-MM-DDTHH:MM:SS.ffffffZ, valid Gregorian instant with six fractional digits and no leap-second/offset alias; no datetime/tzinfo input accepted at these wire boundaries |
| `V1` | exact int value1; bool/subclass rejected |

`UTC6` is a supplied string, not a datetime or tzinfo object. Validate its exact
six-fraction UTC syntax and Gregorian instant without float epoch conversion, locale
aliases or caller timezone methods. Safe native integer limits apply before numeric
operations. Exact-type checks precede comparisons, hashing, sorting and field iteration.

## Record fields

The field order below names the immutable record fields; canonical JSON object order is
supplied by the existing helper. Only the four record definitions shown here are
selected.

### Run lease target

Exact class: `RunLeaseTarget`.

| Field | Type and intrinsic nullability |
| --- | --- |
| `schema_version` | V1 |
| `task_id` | ID512 |
| `execution_epoch` | POS |
| `lease_id` | ID512 |
| `lease_revision` | POS |
| `expected_renewal_revision` | POS |
| `expected_lease_sha256` | SHA256 |

### Run fence original

Exact class: `RunFenceOriginal`.

| Field | Type and intrinsic nullability |
| --- | --- |
| `schema_version` | V1 |
| `tenant_id` | ID512 |
| `application_project_id` | ID512 |
| `run_id` | ID512 |
| `request_id` | ID128 |
| `expected_head_revision` | POS |
| `expected_cancellation_generation` | NONNEG |
| `expected_authorization_revision` | NONNEG or null; nonnull for authorization_block. Retained-human correspondence is a future owner check. |
| `kind` | exact str enum lease_expired,lease_lost,controller_replaced,authorization_block |
| `authorization_reason` | exact existing WorkAuthorizationState reason enum identity_expired,permission_removed,identity_suspended,provider_changed,recovery_required&#124;null |
| `lease_target` | exact RunLeaseTarget&#124;null |
| `cause_original_id` | ID512&#124;null |
| `cause_original_sha256` | SHA256&#124;null |

### Run lease renewal original

Exact class: `RunLeaseRenewalOriginal`.

| Field | Type and intrinsic nullability |
| --- | --- |
| `schema_version` | V1 |
| `tenant_id` | ID512 |
| `application_project_id` | ID512 |
| `run_id` | ID512 |
| `request_id` | ID128 |
| `task_id` | ID512 |
| `execution_epoch` | POS |
| `expected_head_revision` | POS |
| `expected_renewal_revision` | POS |
| `expected_lease_sha256` | SHA256 |
| `binding_sha256` | SHA256 |
| `lease_id` | ID512 |
| `lease_revision` | POS |
| `controller_original_id` | ID512 |
| `controller_original_sha256` | SHA256 |
| `controller_fence` | POS |
| `authority_original_id` | ID512 |
| `authority_original_sha256` | SHA256 |
| `resource_generation` | POS |
| `renewed_expires_at` | UTC6 |
| `reservation_original_ids` | OriginalIDs;1..64 entries |
| `budget_envelope_ids` | OriginalIDs;1..64 entries |

### Run resume outcome original

Exact class: `RunResumeOutcomeOriginal`.

| Field | Type and intrinsic nullability |
| --- | --- |
| `schema_version` | V1 |
| `tenant_id` | ID512 |
| `application_project_id` | ID512 |
| `run_id` | ID512 |
| `request_id` | ID128 |
| `command_id` | ID512 |
| `expected_head_revision` | POS |
| `authorization_block_revision` | NONNEG |
| `claim_input_sha256` | SHA256 |
| `authority_reference_sha256` | SHA256 |
| `observed_cancellation_generation` | NONNEG |
| `outcome` | exact str enum applied,rejected,expired,canceled |
| `reason` | exact str enum authority_denied,authority_unavailable,selection_stale,reconciliation_incomplete,capacity_unavailable,binding_stale,command_deadline_expired,identity_lease_expired,cancellation_won&#124;null |
| `successor_task_id` | ID512&#124;null |
| `successor_epoch` | POS&#124;null |
| `successor_epoch_original_sha256` | SHA256&#124;null |
| `successor_lease_sha256` | SHA256&#124;null |
| `checkpoint_original_id` | ID512&#124;null |
| `quiescence_original_id` | ID512&#124;null |
| `reconciliation_original_ids` | OriginalIDs |

## Fence matrix

The codec checks only these supplied-value combinations:

| Kind | Authorization reason | Lease target | Cause ID and digest | Expected authorization revision |
| --- | --- | --- | --- | --- |
| `authorization_block` | One existing WorkAuthorizationState reason | Null | Both required | NONNEG required |
| `lease_expired` | Null | Exact RunLeaseTarget required | Both null | NONNEG or null |
| `lease_lost` | Null | Exact RunLeaseTarget required | Both required | NONNEG or null |
| `controller_replaced` | Null | Exact RunLeaseTarget required | Both required | NONNEG or null |

The allowed authorization reasons are exactly `identity_expired`, `permission_removed`,
`identity_suspended`, `provider_changed` and `recovery_required`. No other reason or
partial cause pair is accepted. Presence of an ID/digest establishes shape only; the
codec does not load or authenticate a cause. For lease kinds it cannot know whether the
retained Run has human authorization, so that correspondence remains unchecked. An
expiry kind never proves that any clock has passed an expiry.

## Resume outcome matrix

| Outcome | Allowed reason | Successor quartet | Checkpoint and quiescence | Reconciliation IDs | Existing later public status |
| --- | --- | --- | --- | --- | --- |
| `applied` | Null | All four nonnull | Both nonnull | 1 to 64 sorted unique IDs | applied |
| `rejected` | authority_denied, authority_unavailable, selection_stale, reconciliation_incomplete, capacity_unavailable, binding_stale | All null | Both null | Empty | rejected |
| `expired` | command_deadline_expired, identity_lease_expired | All null | Both null | Empty | expired |
| `canceled` | cancellation_won | All null | Both null | Empty | rejected |

The successor quartet is `successor_task_id`, `successor_epoch`,
`successor_epoch_original_sha256` and `successor_lease_sha256`. Every reason/outcome
mismatch, partial quartet or extra nonapplied evidence is malformed. Public status is
explanatory only: the codec has no CommandReceipt producer or mapping API and does not
add `canceled` to that public enum. A structurally applied record does not prove
reconciliation, a successor commit or current permission.

## Validation boundary

| Pure record checks selected here | Actual owner checks left for later |
| --- | --- |
| Exact field/type/enum/bounds/version and canonical bytes | Authenticated source and original provenance |
| Fence reason/cause/lease-target presence | Actual cause, retained-human nullability, scope/head/lease/revision joins |
| Resume reason/successor/evidence presence | Genuine checkpoint/quiescence/reconciliation, cancellation dominance and successor transaction atomicity |
| Exact digest string and identifier formats | Matching original bytes, current controller and authority |
| Valid supplied UTC6 timestamp | Database clock, freshness, original expiry and temporal ordering |
| Immutable supplied data | Durable persistence, replay, CAS, committed receipt and current-authorized lookup |

Do not compare expected revisions with current state or compare supplied UTC6 with the
wall clock. Do not import Domain, SQL, a store, migration, authority factory or runtime
controller. Do not add placeholder functions returning unavailable, a migration number
sentinel, a schema update or a permission bridge. `CurrentRunHumanEvidence` construction
and `StoredRunReceipt` provenance are inseparable from their later original owners and
excluded completely. The future owner imports these exact codecs directly.

## Meaningful tests

`tests/unit/test_run_owner_records.py` imports the ordinary package path and tests
the actual production codecs, without monkeypatching missing authority into success.
Pure fixtures are invented inert data and are identified as such; they cannot count
as original Run or lease evidence. The focused source run passes 1,610 new controls
and 15 unchanged strict-JSON checks, for 1,625 total.

Implemented controls:

- Exact canonical fixture round-trip for four final records and nested RunLeaseTarget;
  private version enters exact retained bytes.
- All missing/extra/native-type/ID/digest/UTC6/bound/duplicate/order cases,
  including65536-byte boundary.
- Complete intrinsic fence kind/reason/cause/lease-target matrix and complete resume
  outcome/reason/successor/checkpoint/quiescence/reconciliation matrix.
- Public canceled status is never introduced; fields/status mapping does not call the
  public receipt owner.
- Hostile objects trigger zero user hash/equality/iteration/timezone callbacks before
  rejection; immutable exact classes and safe repr.
- No SQL/Domain/authority/store import, no identifier/time generation, no current
  authority or dispatch grant.
- Exercise both codec directions, nested target validation, every exact byte ceiling and
  one beyond it, Unicode code-point ordering versus byte ordering, UTF-8 request-ID
  length, and the maximum native safe integer.
- Freeze original fixture bytes and whole returned values; mutate one field at a time.
  Valid reordered or whitespace-varied JSON must reject as noncanonical. Encode must not
  repair invalid tuple order or drop unknown data.
- Prove tuple/nested immutability and detachment from parsed temporary containers;
  encoder revalidation rejects forged or replaced invalid fields. Repr and fixed errors
  reveal no identifiers or raw bytes.
- Use inert hostile metaclass hash/equality and container/timezone/conversion callbacks
  with counters. Rejection must leave every counter unchanged, including unknown kinds,
  wrong raw types and nonselected record classes.
- Preserve original public schema bytes and fixed public CommandReceipt statuses.
  Validate absence of product IO, identifier/time generation and SQL/authority/store
  import dependencies.

The source run used the existing locked Python 3.12 environment, ordinary package
imports and the unchanged native test setup with network access disabled. Exact
65,535/65,536/65,537-byte renewal fixtures test the inclusive codec ceiling in both
directions without replacing the codec. Ruff, formatting, AST, scoped alignment
and complete independent source/test review passed. All 21 original input pins and
26 independent-review pins stayed unchanged. Initial pytest warnings and formatting
failure were corrected and retained; no functional test failure occurred.

These checks do not establish ordinary installed-package behavior, actual consumer
composition, SQL transitions or original runtime qualification. Those remain separate
evidence classes with their own source and resource admission.

## Implementation paths

| Path | Responsibility |
| --- | --- |
| `src/ai_support/runs/__init__.py` | Package documentation only; no re-export or import-time wiring |
| `src/ai_support/runs/records.py` | Four exact immutable data classes and the two selected private codecs |
| `tests/unit/test_run_owner_records.py` | Focused meaningful pure positive and negative controls |

Reuse only the frozen `ai_support.contracts` canonical/strict JSON helpers and the inert
root package marker as product import dependencies. The pinned public domain schema is
read-only design/test correspondence evidence; do not copy, rewrite or implicitly widen
it. Standard-library parsing and immutable representation support add no new dependency
or framework. No store, authority, migration or SQL file belongs to this isolated coding
lane.

## Delivery and remaining gates

FEAT-010 remains design-ready with unassessed full delivery. This guide records the
implemented pure boundary, its 1,625 local source checks and independent review.
The module was prepared in an isolated checkout with frozen inputs before SQL
numbering. No installed-package result, original admission, controller activation
or runtime qualification is claimed. Source acceptance and later serial integration
preserve every remaining original-owner prerequisite.

The later original Run owner must separately settle
storage/access/authority/locking/bounds choices, exact post-predecessor
migration/catalog closure, current identity/workspace/configuration/positive agent
activation, controller/lease producers, and cancellation/reconciliation/receipt
behavior. It must then consume this same module and qualify its real transitions. A
successful codec round trip never closes one of those gates. Existing graph accounting
and public Run behavior remain unchanged.
