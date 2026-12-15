# Run owner records

Implemented pure-data component for FEAT-010: ten owner records and two codecs.
The composed source selection passes 2,288 tests, including 378 owner-codec cases
and 1,910 existing control, human-parser and strict-JSON cases. Independent review
found zero remaining material issues. The accepted four
[Run control records](run-control-records.md) and their APIs remain unchanged;
their earlier 1,625 checks overlap this selection. Installed packaging, SQL,
original issuance and runtime remain separate qualification boundaries.

The existing [Run behavior](../contracts/behavior/distributed-agent-runs.md), public schemas and
[FEAT-010 requirements](../requirements.md#req-010-distributed-agent-runs) remain unchanged.
This guide specifies exact record data and intrinsic validation; it does not grant authority,
create an execution lease or claim a committed transition.

## Contents

- [Scope and status](#scope-and-status)
- [Interfaces and accepted dependencies](#interfaces-and-accepted-dependencies)
- [ByteRecord and canonical encoding](#byterecord-and-canonical-encoding)
- [Scalar formats](#scalar-formats)
- [Selected record fields](#selected-record-fields)
  - [DependencyOriginal](#dependencyoriginal)
  - [RunCommandHandoff](#runcommandhandoff)
  - [RunCommandTuple](#runcommandtuple)
  - [RunControlInput](#runcontrolinput)
  - [RunHead](#runhead)
  - [RunLeaseHead](#runleasehead)
  - [RunOriginalHumanReference](#runoriginalhumanreference)
  - [RunOwnerCustody](#runownercustody)
  - [RunResumeClaim](#runresumeclaim)
  - [RunWorkflowBinding](#runworkflowbinding)
- [Refused record formats](#refused-record-formats)
  - [RunAdmissionOriginal](#runadmissionoriginal)
  - [RunEpochOriginal](#runepochoriginal)
  - [RunOwnerHistory](#runownerhistory)
- [Producer dispatch](#producer-dispatch)
  - [Agent budget profile](#agent-budget-profile)
  - [Agent settings revision](#agent-settings-revision)
  - [Distributed execution policy](#distributed-execution-policy)
  - [Human identity lease](#human-identity-lease)
  - [Resource management policy](#resource-management-policy)
- [Operation and digest domains](#operation-and-digest-domains)
- [Target and current-authority boundary](#target-and-current-authority-boundary)
- [Custody accounting](#custody-accounting)
- [Meaningful tests](#meaningful-tests)
  - [T01 Every selected selector](#t01-every-selected-selector)
  - [T02 Every field and representation](#t02-every-field-and-representation)
  - [T03 Canonical parsing and ByteRecord](#t03-canonical-parsing-and-byterecord)
  - [T04 DependencyOriginal closed dispatch](#t04-dependencyoriginal-closed-dispatch)
  - [T05 Operation and semantic matrix](#t05-operation-and-semantic-matrix)
  - [T06 Command and handoff originals](#t06-command-and-handoff-originals)
  - [T07 Head, lease, human reference and claim](#t07-head-lease-human-reference-and-claim)
  - [T08 Custody and charge boundaries](#t08-custody-and-charge-boundaries)
  - [T09 Purity and existing control non-regression](#t09-purity-and-existing-control-non-regression)
  - [T10 Future gated owner tests, not this pure unit](#t10-future-gated-owner-tests-not-this-pure-unit)
- [Implementation and remaining gates](#implementation-and-remaining-gates)
- [Selected authenticated human prerequisite](#selected-authenticated-human-prerequisite)

## Scope and status

The selected exact class names are `DependencyOriginal`, `RunCommandHandoff`, `RunCommandTuple`,
`RunControlInput`, `RunHead`, `RunLeaseHead`, `RunOriginalHumanReference`, `RunOwnerCustody`,
`RunResumeClaim`, `RunWorkflowBinding`. All are inert frozen/slotted data; names and matching
hashes establish no actual producer, source custody, current permission or transition. No
ready/qualified/authorized flag is added.

`RunAdmissionOriginal`, `RunEpochOriginal` and `RunOwnerHistory` are refused codec selectors.
Their tables below expose real missing producer/replay schemas, rather than permitting arbitrary
payloads. `CurrentRunHumanEvidence` and `StoredRunReceipt` remain provenance-bound factory
results of the future actual owners; no generic constructor or codec for them is selected.

Access, record, identity, lock and finite-bound architecture is selected as preparation only.
Actual SQL/catalog allocation, current authority, original producer composition and runtime
qualification remain open. No migration number, new table, public route, permission bridge,
scheduler or controller is introduced by this pure unit.

## Interfaces and accepted dependencies

```text
_decode_run_owner_record(kind: str, raw: bytes, *, registry: ContractRegistry) -> DependencyOriginal | RunOriginalHumanReference | RunWorkflowBinding | RunCommandHandoff | RunCommandTuple | RunControlInput | RunHead | RunLeaseHead | RunResumeClaim | RunOwnerCustody
_encode_run_owner_record(record: DependencyOriginal | RunOriginalHumanReference | RunWorkflowBinding | RunCommandHandoff | RunCommandTuple | RunControlInput | RunHead | RunLeaseHead | RunResumeClaim | RunOwnerCustody, *, registry: ContractRegistry) -> bytes
```

- Exact existing ContractRegistry only, provided by trusted composition; reject subclasses/duck
  objects before method access. Do not instantiate registry or load files inside either API.
  Registry schema/current base is frozen by root before tests or use.
- Closed literal selector names above; exact str before equality/hash. Encoder uses
  identity-only exact class selection before dictionary lookup or class equality. No dynamic
  import, getattr dispatch, asdict, pickle, custom Mapping/Sequence or coercion.
- Output exact frozen/slotted record classes with only declared native fields; bytes retained
  verbatim; tuples immutable. No connection, authority object, clock, callback, hidden runtime
  state or lazy reference. Fixed redacted repr for byte/reference-bearing records.
- Decode exact nonempty built-in bytes before len/parsing; enforce outer cap first; strict UTF-8
  JSON duplicate/nonfinite/unknown/missing-key/type/version rejection; existing canonical_json
  equality against entire raw bytes. Use explicit bounded depth32 and node100000 checks
  inherited from strict_json; total input bounded by record cap.
- Encoder validates every scalar/nested value and intrinsic matrix using same closed rules
  before canonical encoding; reject record/class/str/int/bytes/tuple subclasses, hostile
  metaclasses, floats where a private integer is declared and unknown keys without executing
  caller callbacks.
- All errors for malformed/unsupported data or exact-registry mismatch are
  ValueError("run_owner_input") with no value-bearing details. No
  unavailable/conflict/current-authority/HTTP outcome from a pure codec.
- Existing four Run control controls and _decode_run_control/_encode_run_control retain their
  exact fields/semantics/signatures/error behavior; new APIs do not alias or widen them. No
  StoredRunReceipt or CurrentRunHumanEvidence factory/encoder.
- No SQL, file/network I/O, current clock, signing, provider lookup, dispatch, randomness,
  authority assertion or import of future unaccepted worker code.
- The supplied exact ContractRegistry is a trusted existing owner dependency. Exact-class
  rejection prevents duck/subclass callback substitution; it does not claim to sandbox an
  already compromised registry instance or its frozen source/schema. Root pins/reconciles that
  dependency before dispatch.

The accepted `ai_support.human_lease_records._validate_original(raw, *, registry)` is the sole
validator for nested HumanIdentityLease payloads. It returns the unchanged original bytes after
its intrinsic checks. The accepted module and its original tests are integrated into this source checkout, with the
[human identity lease contract](human-identity-leases.md). The new consumer must reuse that
exact dependency. This integration adds no new-consumer or runtime qualification. No
duplicate nine-field parser, copied helper or authority substitute is permitted.

After exact ByteRecord/bytes/registry admission, call that helper directly; parse its unchanged
result only for outer tenant, lease-ID, revision-null and SHA correspondence. Translate its
fixed ValueError to `run_owner_input` without chained diagnostic values. The helper proves
neither token/session custody nor original issuance, SQL/current revocation or permission.
Token-expiry evidence is absent from the dependency payload and remains with its actual custody
owner.

| Path | Selected responsibility / status |
| --- | --- |
| `src/ai_support/runs/owner_records.py` | Ten exact immutable classes and two pure codecs implemented and reviewed. |
| `tests/unit/test_run_owner_record_codecs.py` | 378 focused positive/negative codec controls pass in the 2,288-test composed selection. |
| `src/ai_support/runs/records.py` | Accepted four control classes and APIs; unchanged. |
| `tests/unit/test_run_owner_records.py` | Accepted control tests and their evidence; unchanged, no new-codec credit. |
| `src/ai_support/human_lease_records.py` | Accepted original parser reused directly with exact-registry correspondence controls. |
| `src/ai_support/contracts.py` | Existing strict/canonical JSON and exact caller-owned ContractRegistry; no new registry loader. |

## ByteRecord and canonical encoding

Each byte field is exact built-in `bytes` natively and a closed ByteRecord on the wire:

```json
{"data":"<canonical standard padded base64>","encoding":"base64","sha256":"<lowercase SHA256 of decoded original bytes>"}
```

The three exact keys are `encoding`, `sha256` and `data`, with no extra version field inside the
wrapper. Strict standard base64 decoding followed by exact re-encoding equality rejects
whitespace, URL-safe alphabet, omitted/surplus padding and nonzero unused padding bits. Every
decoded original remains byte-for-byte unchanged. Its raw SHA and the enclosing record SHA have
distinct preimages.

Structured originals also require their actual schema and strict canonical JSON equality.
`DependencyOriginal.canonical_bytes` means the payload, never its own DependencyOriginal or
ByteRecord envelope recursively. No path, URL, lazy lookup, pickle, caller conversion or public
timestamp normalization is accepted. Explicit nullable fields use JSON null; empty bytes are not
absence.

Decode exact bytes before length/parsing. Apply the encoded outer cap first, existing strict
UTF-8 JSON duplicate/nonfinite/depth32/node100000 checks and exact RFC8785 re-encoding equality.
Every selected private record has required exact integer `schema_version=1`; bool, float,
subclass, unknown/missing keys and aliases reject. Encoding revalidates the same native types,
fields and matrices; no sorting or repair of invalid caller data.

Both decoded component caps and encoded composite caps apply. Base64 expansion can make a valid
maximum-sized component too large for a particular outer envelope; that composite rejects
without raising its cap. Original human bytes additionally retain their accepted
32,768-byte/64-node ceiling. Public numeric/time formats remain governed by their unchanged
schema plus the explicit producer profile where selected.

For public date-time comparisons, first validate the unchanged public record using the supplied
registry. Preserve raw bytes; compare accepted finite RFC3339 values using Gregorian
day/whole-second offset arithmetic and exact fractional digit strings, padded only for
comparison. Do not truncate to microseconds, convert through floats, normalize wire text or
invoke caller timezone methods. The private UTC6 string format remains exactly six fractional
digits with Z.

## Scalar formats

Every listed field is required. A union with null accepts only None/JSON null; omission is not a
null alias. Exact type checks precede hashing, comparisons, sorting, iteration and field access.
A field constant/subset/minimum/maximum narrows the common scalar type. Public nested bytes stay
bytes in the native object; they do not become mutable caller mappings.

| Type | Exact native/wire rule |
| --- | --- |
| `V1` | Exact int1. |
| `ID512` | Exact str;1..512 Unicode code points, strict UTF-8, no NUL; public field constraints still apply. |
| `ID128` | Exact str;1..128 UTF-8 bytes, no NUL; distinct from HTTP retry-key syntax. |
| `SHA256` | Exact str of64 lowercase hexadecimal characters. |
| `POS` | Exact int1..9007199254740991; bool/subclasses rejected. |
| `NONNEG` | Exact int0..9007199254740991; bool/subclasses rejected. |
| `BOOL` | Exact bool only. |
| `UTC6` | Exact str YYYY-MM-DDTHH:MM:SS.ffffffZ; valid Gregorian years0001..9999, no leap second/offset alias or datetime/tzinfo input. |
| `TARGET` | Exact str;1..4096 UTF-8 bytes, no NUL; preserve exact Domain target text with no URL encoding/decoding/normalization. Text alone is not route/scope/run authority. |
| `OPERATION` | Exact create_project_run, cancel_project_run or resume_project_run_authorization; field subset may narrow it. |
| `OriginalIDs` | Exact tuple of0..64 ID512 strings, strictly increasing full Unicode code-point order and unique; wire array preserves order. |
| `PermissionKeys` | Exact tuple of1..64 strings, strictly sorted/unique; exactly the selected operation core permission set below. |
| `DependencyTuple` | Exact tuple of0..64 exact DependencyOriginal objects; wire closed objects sorted by (kind,original_id), unique; containing scope must match. |
| `BYTES` | Exact bytes; wire ByteRecord with declared decoded schema/cap and outer cap. |
| `ENUM` | Exact str from the field closed list, checked before membership/hash. |
| `null` | None singleton / JSON null only. |

## Selected record fields

Each table is a closed exact key set. Canonical JSON object order comes from the existing
helper; the listed native fields do not add an alternate wire order. The component/default outer
limit is1,048,576 bytes; the explicit control-like limits below are65,536 bytes.

### DependencyOriginal

Maximum encoded outer bytes: 1,048,576.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `kind` | `ENUM`; agent_settings_revision, resource_management_policy, agent_budget_profile, distributed_execution_policy, human_identity_lease |
| `original_id` | `ID512` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `revision` | `NONNEG&#124;null` |
| `sha256` | `SHA256` |
| `canonical_bytes` | `BYTES`; ByteRecord of dispatch below; decoded bytes1..1048576 |

- sha256 equals SHA256 of exact decoded canonical_bytes, not SHA256 of the DependencyOriginal
  envelope; ByteRecord.sha256 must equal the same hash.
- Apply every explicit kind-to-schema, ID, scope and revision mapping in producer_dispatch. No
  dynamic selector/schema lookup from unvalidated text.
- canonical_bytes is the payload itself. A DependencyOriginal envelope, ByteRecord envelope,
  public AgentDefinition projection or a payload for another kind is rejected.
- Outer scope is the owner association when payload has no scope; a pure codec cannot
  authenticate that association or assert that revision/current policy was accepted.

### RunCommandHandoff

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `state` | `ENUM`; pending |
| `workflow_binding_id` | `ID512` |
| `command_id` | `ID512` |
| `sequence` | `POS` |
| `handoff_kind` | `ENUM`; start, cancel, resume_authorization |
| `start_expires_at` | `UTC6&#124;null` |

- Initial original only: state is pending. Legitimate consumed/nonpending handoffs are outside
  this codec and refused, not reclassified as invalid product state.
- start requires non-null finite start_expires_at; cancel/resume_authorization require null. Do
  not add the null field to existing Case handoffs.
- When nested in RunCommandTuple the expiry is after Command.received_at and no later than
  Command.deadline and RunWorkflowBinding.deadline; this does not start a workflow.

### RunCommandTuple

Maximum encoded outer bytes: 1,048,576.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `workflow_binding_bytes` | `BYTES`; ByteRecord of RunWorkflowBinding; decoded bytes1..65536 |
| `command_bytes` | `BYTES`; ByteRecord of public Command; decoded bytes1..65536 |
| `receipt_bytes` | `BYTES`; ByteRecord of public CommandReceipt; decoded bytes1..65536 |
| `handoff_bytes` | `BYTES`; ByteRecord of RunCommandHandoff; decoded bytes1..65536 |

- Decode private binding/handoff with selected codec; validate public Command/CommandReceipt
  using exact supplied registry. Preserve their original canonical bytes and public time syntax.
- Command.kind is create/cancel/resume_authorization and handoff_kind maps to
  start/cancel/resume_authorization respectively.
- All occurrences of command_id, workflow_binding_id and sequence are equal. Command scope/run
  and nullable Case/generation equal workflow binding; receipt scope fields that exist
  (case_id,generation,run_id) equal Command. Command.run_id is non-null.
- Command.payload_ref == Command.command_id. Command.expected_objective_revision ==
  binding.objective_revision. binding.next_sequence == Command.sequence + 1, within safe integer
  range.
- Receipt.status == received and projection_version == 0; no reason_code. This selector
  represents the original admitted tuple, not a later receipt projection.
- Command.received_at < Command.deadline <= binding.deadline as exact instants under unchanged
  public date-time schema; public originals are never normalized. start expiry obeys handoff
  rule.
- Command.payload_digest must equal SHA256 exact retained RunAdmissionOriginal original_bytes
  for create, or SHA256 exact retained RunControlInput control_input_bytes for
  cancel/resume_authorization. Command.payload_ref is the matching original command_id. This
  explicit selected Run owner retained-payload association is a future store join; the
  referenced payload is not inside the tuple, so the codec checks only SHA syntax and identity
  fields it actually has. It never substitutes raw public body, Domain or semantic hash.
- No current identity, dispatch admission or commit is proven by this tuple.

### RunControlInput

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `command_id` | `ID512` |
| `source_operation` | `OPERATION`; only cancel_project_run, resume_project_run_authorization |
| `canonical_target` | `TARGET` |
| `request_bytes` | `BYTES`; ByteRecord of public RunCancel or RunResumeAuthorization; decoded bytes1..65536 |
| `semantic_sha256` | `SHA256` |
| `kind` | `ENUM`; cancel, resume_authorization |
| `expected_objective_revision` | `POS` |
| `expected_cancellation_generation` | `NONNEG&#124;null` |
| `expected_authorization_revision` | `NONNEG&#124;null` |
| `expected_execution_epoch` | `null` |
| `authority_reference_bytes` | `BYTES`; ByteRecord of RunOriginalHumanReference; decoded bytes1..65536 |
| `deadline` | `UTC6` |
| `created_at` | `UTC6` |

- cancel maps only to cancel_project_run and exact RunCancel; expected_objective_revision equals
  its body field; cancellation/authorization/epoch expectations are null.
- resume_authorization maps only to resume_project_run_authorization and exact
  RunResumeAuthorization; all three named expectations equal body; expected_execution_epoch is
  null.
- No fence, ordinary RunResumeCommand, steer or caller-supplied internal execution-epoch branch.
  Fences stay exclusively RunFenceOriginal/record_run_fence.
- Decode authority reference: outer tenant/project, source_operation and canonical_target equal
  the reference exactly. Its selected permission tuple must match operation. The run_id is bound
  by semantic identity; actual HTTP target-to-run equivalence is a gated producer check, not
  inferred by URL formatting.
- created_at < deadline <= authority_reference.original_session_expires_at;
  identity_validated_at <= created_at. These are inert intrinsic ceilings, not a claim that the
  original is current.
- semantic_sha256 == SHA256(canonical_json(the exact selected control_semantic field
  projection)); raw request-byte SHA is the ByteRecord digest. Enclosing record hash separately
  covers all retained fields.
- Only the known human reference format is supported. A future service authority original
  requires a separately selected real producer format and branch.

### RunHead

Maximum encoded outer bytes: 1,048,576.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `head_revision` | `POS` |
| `admission_sha256` | `SHA256` |
| `run_projection_bytes` | `BYTES`; ByteRecord of public Run; decoded bytes1..1048576 |
| `current_root_epoch` | `POS&#124;null` |
| `authority_original_id` | `ID512` |
| `pending_steer_command_id` | `ID512&#124;null` |
| `cancellation_command_id` | `ID512&#124;null` |
| `deadline` | `UTC6` |
| `last_history_id` | `ID512` |

- Run tenant/project/run equal outer scope/run. Public Run schema is unchanged and parsed using
  exact supplied registry.
- cancellation_command_id is null iff projection.cancellation_generation == 0; otherwise
  non-null. Monotonicity and immutable original-command identity require the future retained
  predecessor/current owner.
- pending_steer_command_id equals projection.steering.command_id iff steering.state is pending
  or blocked; otherwise null.
- current_root_epoch may be null before any epoch original is retained; non-null value is only a
  reference. admission_sha256 and authority_original_id require future actual retained-original
  joins.
- head_revision is a separate private storage CAS, not an alias for public
  projection_version/control_revision. Future history sequence/head equality follows unchanged
  selected Run owner store-return contract.
- No current time, actor, predecessor, history or current head is supplied to this pure
  selector; it cannot establish current authority, temporal safety or transition validity.

### RunLeaseHead

Maximum encoded outer bytes: 1,048,576.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `task_id` | `ID512` |
| `execution_epoch` | `POS` |
| `epoch_original_sha256` | `SHA256` |
| `lease_bytes` | `BYTES`; ByteRecord of public CoordinatorLease; decoded bytes1..1048576 |
| `renewal_revision` | `POS` |
| `controller_original_id` | `ID512` |
| `controller_fence` | `POS` |
| `last_history_id` | `ID512` |

- Lease.binding tenant/project/run/task/execution_epoch equal the outer fields exactly; validate
  public CoordinatorLease and nested Binding/CoordinatorIdentity unchanged.
- renewal_revision is private CAS, not CoordinatorIdentity.lease_revision. The latter remains
  the stable producer lease generation.
- controller_original_id/fence and epoch_original_sha256 are inert references. Original
  existence, registration scope/fence, expiration and history join are future owner checks.
- Public active/fenced/released lease states remain accepted structurally; no state proves
  current activity or release of reservations.

### RunOriginalHumanReference

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `principal_id` | `ID512` |
| `session_hash` | `SHA256` |
| `identity_provider_id` | `ID512` |
| `provider_revision` | `NONNEG` |
| `recovery_generation` | `ID512` |
| `original_session_expires_at` | `UTC6` |
| `identity_validated_at` | `UTC6` |
| `tenant_authorization_revision` | `NONNEG` |
| `project_authorization_revision` | `NONNEG` |
| `source_operation` | `OPERATION` |
| `canonical_target` | `TARGET` |
| `required_permissions` | `PermissionKeys` |

- identity_validated_at < original_session_expires_at; no freshness claim or caller clock is
  accepted.
- required_permissions is exactly the sorted core permission set for source_operation;
  additional selection/resource checks are not represented as fulfilled.
- This is detached inert reference data. Only the future actual Domain capture owner can
  establish original session provenance; this codec does not mint CurrentRunHumanEvidence or a
  HumanIdentityLease.
- Retain current original-session owner evidence separately; do not reinterpret existing
  InitiatingAuthority original timestamps or invent a principal authorization revision field.

### RunOwnerCustody

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `revision` | `NONNEG` |
| `originals_count` | `NONNEG`; maximum 4096 |
| `history_records` | `NONNEG`; maximum 4096 |
| `charged_bytes` | `NONNEG`; maximum 134217728 |
| `ordinary_records_limit` | `NONNEG`; constant 3840 |
| `ordinary_bytes_limit` | `NONNEG`; constant 117440512 |
| `closure_records_limit` | `NONNEG`; constant 256 |
| `closure_bytes_limit` | `NONNEG`; constant 16777216 |

- originals_count + history_records <= 4096; charged_bytes <= 134217728. Exact limit constants
  cannot be caller overrides. Revision may be0 for initialized empty custody.
- No inference from counter values establishes actual retained rows, admission headroom or
  authority. Stored-run count256 and ordinary/closure class usage need the future actual store
  layout and transaction.
- Actual charge is sum of retained bytea payload octet lengths for every stored copy. Encoded
  outer JSON includes base64 expansion; separately retained decoded originals are charged again.
  Equal hashes do not deduplicate storage charge.
- This is neither PostgreSQL page/TOAST/WAL/index sizing nor a physical memory reservation. No
  eviction, quota extension, automatic recycling, or reset is added.

### RunResumeClaim

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `authorization_block_revision` | `NONNEG` |
| `command_id` | `ID512` |
| `semantic_bytes` | `BYTES`; ByteRecord of closed ControlSemantic projection; decoded bytes1..65536 |
| `semantic_sha256` | `SHA256` |
| `source_operation` | `OPERATION`; only resume_project_run_authorization |
| `canonical_target` | `TARGET` |
| `state` | `ENUM`; pending, applied, rejected, expired, canceled |
| `outcome_history_id` | `ID512&#124;null` |
| `successor_epoch` | `POS&#124;null` |

- semantic_bytes decodes exactly the selected projection keys; kind == resume_authorization;
  scope/run equal outer scope/run; expected_authorization_revision ==
  authorization_block_revision. objective positive; authorization/cancellation nonnegative;
  epoch null.
- semantic_sha256 == SHA256(exact decoded semantic_bytes) == its ByteRecord.sha256. No
  transport/session/command/time values are inserted into that semantic preimage.
- pending: outcome_history_id and successor_epoch both null. applied: both non-null.
  rejected/expired/canceled: outcome_history_id non-null and successor_epoch null.
- Receipt origin source_operation/target/command_id stays exact retained data outside semantic
  identity. Same semantic key never permits reconstruction of a receipt from a newer
  caller/reference.
- One-way state changes, unique claim per Run/block, current original-human access and actual
  successor/history existence remain future transactional-owner checks.

### RunWorkflowBinding

Maximum encoded outer bytes: 65,536.

| Field | Type and intrinsic rule |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `workflow_binding_id` | `ID512` |
| `run_id` | `ID512` |
| `case_id` | `ID512&#124;null` |
| `generation` | `POS&#124;null` |
| `objective_revision` | `POS` |
| `admission_open` | `BOOL` |
| `next_sequence` | `POS` |
| `deadline` | `UTC6` |
| `controller_registration_original_id` | `ID512` |

- case_id and generation are jointly null or jointly non-null.
- controller_registration_original_id is an inert exact lookup ID, not a readiness token. Its
  actual producer and Temporal registration/namespace/build binding remain gated.
- No fields of the existing Case workflow binding are deleted/reinterpreted; the future Run
  storage owner must discriminate its private format before consuming shared rows.

## Refused record formats

The following three names have no successful decode or encode branch. Every field type/carrier
is documented to expose the remaining exact owner decisions, but a gated original/replay schema
is unavailable, not an opaque byte format. Do not silently implement a narrower human-only
admission path or manufacture an original from a public registration/projection.

### RunAdmissionOriginal

Refused selector. Future encoded ceiling: 16,777,216 bytes. No decode/encode selector until
service original, Case binding original and exact retained transport schema/producer branches
are selected; do not implement only a silently narrowed human-standalone variant.

| Field | Reserved type / explicit missing format |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `workflow_binding_id` | `ID512` |
| `command_id` | `ID512` |
| `request_bytes` | `BYTES`; ByteRecord of public RunCreate; decoded bytes1..1048576 |
| `request_sha256` | `SHA256`; actual Domain {operation,target,body} canonical digest; raw body SHA lives in ByteRecord |
| `transport_scope_bytes` | `BYTES`; ByteRecord of GATED: actual immutable transport-scope retention schema; decoded bytes1..1048576 |
| `source_operation` | `OPERATION`; only create_project_run |
| `canonical_target` | `TARGET` |
| `initiating_reference_bytes` | `BYTES&#124;null`; ByteRecord of RunOriginalHumanReference; decoded bytes1..65536 |
| `service_original_bytes` | `BYTES&#124;null`; ByteRecord of GATED: actual original per-Run service authority envelope; decoded bytes1..1048576 |
| `snapshot_bytes` | `BYTES`; ByteRecord of public RunExecutionSnapshot; decoded bytes1..1048576 |
| `dependency_originals` | `DependencyTuple` |
| `case_binding_bytes` | `BYTES&#124;null`; ByteRecord of GATED: actual Case-to-Run admission binding original; decoded bytes1..1048576 |
| `deadline` | `UTC6` |
| `created_at` | `UTC6` |

- Exactly one of initiating_reference_bytes/service_original_bytes is non-null, chosen by actual
  invocation owner; no opaque service success branch.
- RunCreate, snapshot, human reference when present, and every dependency
  scope/run/agent/revision/digest join must match actual retained originals; snapshot schema
  alone does not establish current selection.
- Standalone project_run has null case binding/support_case; support_agent requires genuine
  Case/generation/admission-command original, not just public SupportCaseReference as proof.
- created_at < deadline; actual authority/session/workflow ceilings must be joined by future
  producer/store.
- request_sha256 uses existing Domain operation+target+body preimage, not raw request bytes.
  Preserve original public body bytes; a strict canonical transport retention schema and exact
  retry tuple joins still need selection.

### RunEpochOriginal

Refused selector. Future encoded ceiling: 1,048,576 bytes. Mandatory controller original has no
selected actual immutable producer format; no opaque bytes/public registration substitute.

| Field | Reserved type / explicit missing format |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `task_id` | `ID512` |
| `execution_epoch` | `POS` |
| `binding_bytes` | `BYTES`; ByteRecord of public Binding; decoded bytes1..1048576 |
| `assignment_sha256` | `SHA256` |
| `graph_revision` | `POS` |
| `snapshot_id` | `ID512` |
| `coordinator_bytes` | `BYTES`; ByteRecord of public CoordinatorIdentity; decoded bytes1..1048576 |
| `controller_original_bytes` | `BYTES`; ByteRecord of GATED: actual immutable controller original envelope; decoded bytes1..1048576 |
| `resource_generation` | `POS` |
| `reservation_original_ids` | `OriginalIDs`; minimum 1 |
| `budget_envelope_ids` | `OriginalIDs`; minimum 1 |
| `issued_at` | `UTC6` |
| `initial_expires_at` | `UTC6` |
| `deadline` | `UTC6` |
| `predecessor_epoch` | `POS&#124;null` |
| `successor_command_id` | `ID512&#124;null` |

- Binding scope/run/task/execution_epoch equal outer fields;
  Case/objective/recovery/principal/audience/project-authorization join exact originals in
  future store.
- epoch1 has null predecessor and successor_command_id; later epoch has predecessor ==
  execution_epoch-1 and non-null successor command. Do not infer actual predecessor existence
  from integers.
- issued_at < initial_expires_at <= deadline; actual controller, identity, allocation, budget
  and task expiry ceilings remain current owner checks.
- Public CoordinatorIdentity or registration is not controller_original_bytes. Actual
  assignment/snapshot/resource/budget original references need their owner-authenticated lookup;
  no caller readiness flag.

### RunOwnerHistory

Refused selector. Future encoded ceiling: 65,536 bytes. Exact per-operation replay/reference
schemas and retention of mutable tuple preimages are unselected. Bare hashes/re-reading newer
heads cannot establish exact retry. No generic arbitrary JSON or opaque accepted history
payload.

| Field | Reserved type / explicit missing format |
| --- | --- |
| `schema_version` | `V1` |
| `tenant_id` | `ID512` |
| `application_project_id` | `ID512` |
| `run_id` | `ID512` |
| `history_id` | `ID512` |
| `sequence` | `POS` |
| `kind` | `ENUM`; admission_storage, epoch_storage, lease_renewal_storage, fence, cancel, resume_claim, resume_applied, resume_rejected, resume_expired, resume_canceled |
| `request_id` | `ID128` |
| `request_bytes` | `BYTES`; ByteRecord of GATED: per-owner-operation exact replay input/reference schema; decoded bytes1..65536 |
| `request_sha256` | `SHA256`; SHA256 exact decoded history request_bytes, not Domain/semantic/enclosing hash |
| `command_id` | `ID512&#124;null` |
| `task_id` | `ID512&#124;null` |
| `execution_epoch` | `POS&#124;null` |
| `before_head_sha256` | `SHA256&#124;null` |
| `after_head_sha256` | `SHA256` |
| `authority_original_ids` | `OriginalIDs` |
| `database_time` | `UTC6` |
| `outcome_bytes` | `BYTES`; ByteRecord of StoredRunReceipt wire; provenance factory excluded; decoded bytes1..65536 |

- sequence1/admission_storage has null before_head_sha256; all later history has non-null
  before-head hash. after-head hash is SHA256 actual encoded post-transition RunHead, not
  history envelope.
- task_id/execution_epoch are jointly null or jointly non-null; mandatory for epoch_storage and
  lease_renewal_storage. For fence they follow exact RunFenceOriginal.lease_target nullability.
  Other control kinds use null task/epoch; successor facts belong exact outcome original.
- command_id required for
  admission_storage,cancel,resume_claim,resume_applied,resume_rejected,resume_expired,resume_canceled;
  null for lease renewal/fence; epoch_storage follows its successor_command_id (null initially).
- History request hash is exact raw replay payload hash. StoredRunReceipt fields
  scope/run/request_id/request_sha256/history_id equal history; receipt.head_revision ==
  sequence and receipt.head_sha256 == after_head_sha256.
- No generic decoding constructs StoredRunReceipt: only future real store/replay factory may
  create the provenance object from actual retained history.
- Larger originals need immutable exact references, not 16MiB copies in 64KiB history. Initial
  head/lease-head/command tuple preimages used for retry must remain available even after shared
  mutable rows advance.
- Fences use distinct RunFenceOriginal/record_run_fence dispatch; never RunControlInput or a new
  public fence operation.

## Producer dispatch

Dispatch admits exactly the five kinds below. A schema-known payload is not an authenticated
current original. Where an inner payload lacks scope or revision, keep the declared owner
association and null own revision; never infer authorization or manufacture zero. ByteRecord SHA
and DependencyOriginal.sha256 both hash the exact decoded payload, while the DependencyOriginal
envelope has its own hash.

### Agent budget profile

Selector: `agent_budget_profile`.

- **schema:** AgentBudgetProfile
- **payload maximum bytes:** 1048576
- **original id:** payload.profile_id
- **scope:** no payload scope; outer owner association only
- **revision:** null; no own producer revision
- **sha256:** SHA256 exact canonical payload
- **owner:** selected configuration budget-profile format; real current Run selection producer
  gated
- **codec check:** registry AgentBudgetProfile; ID equality; revision null; raw hash equality;
  max_parallel_children <= max_children as the unchanged public profile description requires
- **authority gap:** profile is not actual budget envelope/allocation/reservation

### Agent settings revision

Selector: `agent_settings_revision`.

- **schema:** AgentSettings
- **payload maximum bytes:** 1048576
- **original id:** actual aep.agent_definitions.agent_definition_id from immutable selected row
- **scope:** outer tenant/project must equal protected source row; no inner scope fields
- **revision:** exact immutable row revision, positive safe integer; never null
- **sha256:** SHA256 canonical settings bytes; equals existing candidate_digest
- **owner:** agents.service save immutable revision row
- **codec check:** registry AgentSettings plus scalar/revision/hash checks; source-row
  ID/scope/revision/candidate_digest association is not authenticated by codec
- **authority gap:** saved settings is not active AgentDefinition or
  installation/capability/model activation proof

### Distributed execution policy

Selector: `distributed_execution_policy`.

- **schema:** DistributedExecutionPolicy
- **payload maximum bytes:** 4096
- **original id:** SHA256 exact payload, matching content-addressed original_policy_digest
  identity; no invented policy ID
- **scope:** no payload scope; association with actual graph context is future owner check
- **revision:** null; no own producer revision
- **sha256:** SHA256 exact canonical payload
- **owner:** actual SQL aep.task_graph_policy in task_graphs.transitions and immutable
  graph-context original_policy_digest; not a Python producer or current controller
- **codec check:** registry DistributedExecutionPolicy plus existing
  max_pending_runs_per_project <= max_pending_runs_per_tenant <= max_pending_runs_global
  ordering and all actual eight task_graph_policy ceilings; ID==sha256; revision null
- **authority gap:** valid policy bytes do not create an execution context

### Human identity lease

Selector: `human_identity_lease`.

- **schema:** HumanIdentityLease
- **payload maximum bytes:** 32768
- **original id:** payload.lease_id (selected producer exact32 lowercase hex)
- **scope:** outer tenant_id==payload.tenant_id; no payload project; outer project is Run
  association only
- **revision:** null; provider_revision/authorization_revision are distinct payload facts, not
  own revision
- **sha256:** SHA256 exact nine-field canonical original bytes
- **owner:** Accepted ai_support.human_lease_records._validate_original; the integration owner
  must serially integrate exact accepted human-parser helper before coding the new consumer. Actual
  identity.human_leases_and_revocations issuer/current SQL owner remains unfinished.
- **codec check:** Call accepted _validate_original(raw, registry=registry) directly after exact
  bytes/ByteRecord/registry admission; retain identical returned bytes. Parse only for outer
  tenant_id, original_id==lease_id, revision-null and raw SHA joins. Reuse this owner for
  nine-field/32768-byte/64-node/hex32/UTC6/safe-integer/3600-second checks; no duplicate parser
  or custody factory. Map its ValueError to fixed run_owner_input without chained details.
  Original token-expiry/current authority remains with actual custody owner because those inputs
  are absent.
- **authority gap:** no lease issuance, validation receipt/current revocation, principal/project
  permission or original-session provenance established

### Resource management policy

Selector: `resource_management_policy`.

- **schema:** ResourceManagementPolicy
- **payload maximum bytes:** 1048576
- **original id:** payload.policy_id
- **scope:** no payload scope; outer owner association only
- **revision:** null; no own producer revision
- **sha256:** SHA256 exact canonical payload
- **owner:** selected configuration resource-policy format, actual current Run selection
  producer not yet implemented
- **codec check:** registry ResourceManagementPolicy; ID equality; revision null; raw hash
  equality
- **authority gap:** no current policy acceptance or Runtime ResourceAuthority

Saved AgentSettings comes from immutable `aep.agent_definitions.agent_definition_id`, revision,
settings and candidate_digest through `agents.service`; mutable public AgentDefinition
validation state is not that original. Distributed policy uses the actual
`task_graphs.transitions` policy grammar, eight ceilings and pending project<=tenant<=global
ordering. Resource policy and budget profile formats do not issue actual resource/budget
allocations. No activation, workspace, controller, service or generic proof kind is admitted.

## Operation and digest domains

| Kind | Operation / exact public body | Expected fields |
| --- | --- | --- |
| cancel | cancel_project_run / RunCancel | objective equals body; authorization,cancellation,execution_epoch null. |
| resume_authorization | resume_project_run_authorization / RunResumeAuthorization | objective,authorization,cancellation equal body; execution_epoch null. |
| fence | Not a RunControlInput/public operation | Only existing private RunFenceOriginal/record_run_fence with distinct history kind. |

| Operation | Exact required permission tuple |
| --- | --- |
| cancel_project_run | project.runs.cancel |
| create_project_run | project.agents.read, project.models.use, project.runs.create |
| resume_project_run_authorization | project.agents.read, project.models.use, project.runs.create, project.runs.read |

The semantic canonical object contains exactly `schema_version`, `tenant_id`,
`application_project_id`, `run_id`, `kind`, `expected_objective_revision`,
`expected_cancellation_generation`, `expected_authorization_revision`,
`expected_execution_epoch`. All null fields are explicit. Its SHA is the semantic identity;
exclude command ID, source operation/target, authority reference, retry key, created_at and
deadline. Kind fixes the exact operation/body schema and schema-to-field equality. Full record
hashes still cover every excluded retained field. Semantic equality never grants receipt access
or current authority.

| Field/domain | Exact preimage and check boundary |
| --- | --- |
| DependencyOriginal.sha256 / ByteRecord.sha256 | exact decoded canonical_bytes payload. Actual immutable producer row/association ID, scope and own revision if present. |
| RunAdmissionOriginal.request_sha256 | existing canonical_json({operation:source_operation,target:canonical_target,body:decoded request_bytes}). Actual Domain receipt scope and original HTTP caller/route; not own original record SHA. |
| RunCommandTuple.Command.payload_digest | exact encoded retained RunAdmissionOriginal or RunControlInput, chosen by Command.kind. Actual immutable original lookup by payload_ref==command_id; same scope/run and exact byte association. |
| RunControlInput.semantic_sha256 / RunResumeClaim.semantic_sha256 | exact canonical selected control_semantic projection; claim retains those exact bytes. Unique Run/block semantic claim and original receipt access are store/authority work. |
| RunHead.admission_sha256 | exact encoded immutable RunAdmissionOriginal. Actual admission original scope/run matches head; never digest of only its request body. |
| RunLeaseHead.epoch_original_sha256 | exact encoded immutable RunEpochOriginal. Actual epoch original scope/run/task/epoch and lease Binding joins. |
| RunEpochOriginal.assignment_sha256 | actual TaskAssignment assignment_digest preimage from original task-assignment producer. Preserve actual producer digest contract; do not invent SHA of arbitrary public projection. This is one of the refused epoch record owner gates. |
| RunOwnerHistory.before_head_sha256 / after_head_sha256 | exact encoded predecessor/post-transition RunHead respectively. Actual retained predecessor CAS and committed post-transition head; initial before null. History/receipt are excluded from head digest to prevent recursion. |
| RunOwnerHistory.request_sha256 | exact decoded operation-specific retained replay request/reference bytes. Actual unchanged store operation args and immutable retained referenced preimages, not newer mutable rows. |
| RunOwnerHistory.outcome_bytes StoredRunReceipt.request_sha256/head_sha256 | history request hash / history after-head hash respectively. Same scope/run/request/history, receipt.head_revision==history.sequence; actual store/replay factory is sole object issuer. |
| RunLeaseRenewalOriginal and RunResumeOutcomeOriginal digest fields | unchanged published Run control exact contract. All current original/lease/controller/claim/successor joins remain exactly as already selected; this package does not reinterpret them. |

Domain.lookup_admission keeps its existing canonical `{operation,target,body}` request digest
and five-element receipt scope. Its advisory-lock input is the existing `json.dumps(scope)`
text, not a newly canonicalized retained array. No alternate transport digest or lock domain is
introduced. The refused admission selector still needs an exact retained transport schema.

Exact retry must retain or resolve the original initial head/lease-head/command-tuple bytes even
after mutable shared rows advance. Bare hashes or re-reading newer heads cannot reproduce the
original inputs. Operation-specific history replay/reference formats and their retained bytea
copies remain unresolved; the history selector is refused until the complete real owner contract
is selected.

## Target and current-authority boundary

Preserve exact actual Domain target text; compare identical retained text where both reference
and control carry it. No normalization/URL quoting/decoding/template substitution.

No source-backed canonical path encoding owner exists for the future Run route. Public IDs admit
characters for which raw substitution is ambiguous; target-to-route/scope/run producer
equivalence remains a prerequisite for actual admission, not an assertion by these codecs.

- outer scope vs nested reference/public payload scope
- outer run vs nested Run/Binding/semantic run when present
- kind/operation/body schema and field equalities
- outer target equals retained reference target where present

No canonical URL formatter, path substitution or scope inference is added. Control and human
reference target/source-operation equality is a comparison of supplied retained text only.
Actual authenticated ingress and original target-to-route/scope/run correspondence remain with
the future HTTP/Domain owner. Current identity, principal/project permissions, expiry after
locks and stored original access cannot be supplied by a caller flag or pure record.

## Custody accounting

sum(octet_length(retained_bytea_column)) for every physically retained bytea payload copy in the
selected store layout. Each retained encoded envelope includes its base64 expansion; a
separately retained decoded payload counts again. Two stored copies with the same digest both
count. Unretained hypothetical serializations and JSONB projections are not silently counted as
bytea.

| Limit | Selected value |
| --- | --- |
| admission bytes | 16777216 |
| automatic eviction | False |
| bytes per project | 134217728 |
| closure bytes | 16777216 |
| closure records | 256 |
| component bytes | 1048576 |
| control or history bytes | 65536 |
| dependency originals | 64 |
| integer maximum | 9007199254740991 |
| ordinary bytes | 117440512 |
| ordinary records | 3840 |
| records per project | 4096 |
| request id bytes | 128 |
| stored runs per project | 256 |

- No digest deduplication, eviction, extension or counter reset.
- Future exact SQL layout must inventory every charged bytea column and state ordinary/closure
  class, old/new replacement delta and retained preimages atomically under custody lock.
- Pure RunOwnerCustody validates the declared counters/bounds only; it does not prove physical
  retained rows or grant admission.
- This root-selected interpretation supersedes only earlier Run owner preparation wording that
  charged logical original bytes; all finite limits remain unchanged.

The later actual store must select every charged bytea column, counted row, ordinary/closure
class, replacement delta and immutable preimage, and apply accounting atomically under its
custody lock. A structurally valid RunOwnerCustody supplies no storage reservation or evidence
that those rows exist. No physical RAM/disk reservation, PostgreSQL page/TOAST/WAL/index
estimate, quota expansion, automatic eviction or digest deduplication is introduced.

## Meaningful tests

`tests/unit/test_run_owner_record_codecs.py` exercises the actual ordinary source
package and exact accepted dependencies. Pure fixtures are synthetic inert data.

After composition with the current Resource contract, one copied version-1
policy fixture was correctly rejected. The test now reads the canonical version-2
Resource fixture, and a new encoder/decoder control retains rejection of version 1.
The production decoder is unchanged. The retained first composition run has one
failure and 2,271 passes; six focused repaired controls pass, followed by the
2,288-test selection including 15 strict-JSON cases. Earlier 2,287-test evidence
retains its original candidate and overlaps this selection. This is a test-fixture
repair and combined pure-source proof, not a product or runtime fix.

The earlier selected run passed 2,287 tests: 377 codec tests and 1,910 unchanged
selected tests, without warnings. It includes independent complete wire/SHA
vectors for all ten selectors, hostile carriers and metaclasses, ByteRecord
corruption, duplicate members at every nested original object, field/nullability
and immutability controls, and purity tripwires with a fresh ContractRegistry.

One P2 defect was reproduced: an oversized exact-native decoder selector reached
dictionary hashing before a length gate. The retained negative control failed on
the original source; the repair bounds selector length using the ten trusted
names before lookup and passes the same control. Accepted names and fixed
diagnostics are unchanged. Ruff, formatting, AST and scoped source alignment pass.
Independent static review found zero remaining findings and reverified all 230
pins, including 219 preserved dependencies; it did not rerun tests.

Depth 32/33, node 100,000/100,001 and decoded 64 KiB/1 MiB controls exercise
parser/carrier seams, not schema-valid complete records at those exact caps.
All ten outer caps reject before parsing. A complete valid 1 MiB composite and
one byte over are independently exercised. These distinctions limit the capacity
claim; no SQL, current-authority, installed-package or runtime proof follows.
Earlier overlapping runs, the failing selector control, corrected fixture
deprecation and initial unused-import lint result remain retained.

### T01 Every selected selector

- One genuinely valid synthetic inert vector per selected record/branch; encode/decode exact
  equality and no authority flag.
- Independent expected canonical bytes and SHA vectors, not expectations calculated only through
  the codec under test.
- Exact frozen/slotted fields, native tuple immutability, byte-for-byte retention, mutation of
  caller lists/maps cannot affect decoded records because they are rejected or parser-owned.

### T02 Every field and representation

- Parameterize missing/extra keys, schema_version 0/2/bool/float, native subclass and wrong
  nullability/union, integer min/max+1, strings Unicode/codepoint/UTF8 byte edges, NUL and
  surrogate rejection.
- Unknown selector, old four-control selector in new API, all three refused selectors,
  StoredRunReceipt and CurrentRunHumanEvidence reject fixed run_owner_input.
- Hostile metaclass hash/equality, bytes/str/int/tuple subclasses, duck registry and registry
  subclass must reject before callback; track callback list remains empty.

### T03 Canonical parsing and ByteRecord

- Duplicate keys at every JSON object depth; trailing bytes, whitespace/key-order aliases,
  malformed UTF8, nonfinite numbers, private numeric aliases, node/depth/outer/decoded cap exact
  boundaries.
- Standard padded base64 positive with decoded zero/high bytes as carrier vector; structured
  payload still must be canonical JSON.
- Reject wrong hash, upperhex, URL alphabet, whitespace, omitted/extra padding and nonzero
  padding bits; canonical wrapper vs raw original hashes intentionally differ.
- Reject recursive DependencyOriginal and wrapper-as-payload; same valid decoded bytes in two
  containers retain exact bytes and separate envelope hashes.
- A decoded component within its cap whose encoded composite exceeds outer cap must fail, not
  expand limits.

### T04 DependencyOriginal closed dispatch

- Each of five known kind/schema/ID/revision mappings; swapped payload kinds and mismatched
  inner tenant/ID reject.
- Agent revision positive; null/zero/borrowed provider revision do not substitute. Public
  mutable AgentDefinition rejected as AgentSettings.
- Policy/profile/human revisions null; fake0 and borrowed authorization/provider revision
  reject.
- Distributed policy content ID equals exact payload SHA,4096 cap, each eight release ceiling
  and pending project<=tenant<=global.
- Human nine fields exact private UTC6/hex32/bounds; raw canonical public payload with alternate
  timestamp spelling is not silently rewritten into selected original format.
- Unknown activation/workspace/controller/service/budget-allocation original kind rejects; no
  public registration used as an original producer.

### T05 Operation and semantic matrix

- Cancel exact one-field body and resume exact three-field body; each mismatched
  field/operation/kind fails; absent expected epoch/cancel/auth remain null according to actual
  schema.
- Fence/ordinary resume/steer and extra public body field reject.
- Reference scope/operation/target mismatches fail. Exact unusual target text is preserved; no
  fabricated URL scope proof from accepted text.
- Changing command ID/reference session/created_at/deadline within intrinsic ceilings changes
  full record hash but not semantic hash. Changing a semantic expectation or scope/run changes
  semantic hash.
- Raw request SHA, Domain operation-target-body SHA, semantic SHA and enclosing record SHA are
  intentionally distinct; replacing one with another fails the matching check.
- Different Domain target changes Domain digest while unchanged semantic intent retains semantic
  digest; actual route target binding is not claimed.

### T06 Command and handoff originals

- Create/start, cancel/cancel and resume_authorization/resume_authorization original tuples; all
  shared command/binding/sequence/Case/run/scope fields mismatches fail independently.
- Only received/projection0/no reason receipt and pending handoff accepted; later legitimate
  states rejected as unsupported subset.
- start requires finite expiry strictly after received_at and <= both deadlines; other kinds
  require null expiry.
- next_sequence relation including integer maximum overflow; objective and payload_ref joins.
- Public timestamp offsets/fraction precision preserved byte-for-byte while comparisons remain
  exact; same instant alternate spelling not normalized.

### T07 Head, lease, human reference and claim

- Head cancellation null iff public generation0; pending/blocked steering command equality and
  applied/canceled/null projection clears pending ID.
- Lease scope/run/task/epoch cross joins; stable lease generation distinct from renewal
  revision; public active/fenced/released data roundtrips without current claim.
- Human exact operation core permission set, sorted/unique bounds and validated-before-expiry;
  no current clock input.
- Resume pending/applied/rejected/expired/canceled complete nullability matrix, semantic raw
  hash and block-revision join; invalid mixed outcomes fail.

### T08 Custody and charge boundaries

- Exact constant limits; safe revision; records sum and byte max boundary; no caller raised
  limits.
- Independent retained-copy arithmetic fixture counts outer base64 envelope length plus decoded
  separately stored copies, including two identical copies; excludes unretained serialization
  and physical overhead. This verifies proposed arithmetic only, not SQL storage.
- Codec accepts/rejects declared counters only; test names/output explicitly do not assert row
  inventory/admission.

### T09 Purity and existing control non-regression

- No network/DB/file/clock/UUID/deferred reads during APIs, using boundary tripwires scoped only
  to owned code; registry constructed before API scope.
- Preserve four original control classes and both API signatures and their focused existing
  tests after root admits current accepted source.
- Sanitized errors and fixed repr contain no supplied session/reference/byte data.

### T10 Future gated owner tests, not this pure unit

- Real Domain original-session/current authority and original producer/activation/controller
  validation, after final locks and clock checks.
- Actual HTTP target-to-route/scope/run binding for admitted IDs and canonical target source; no
  string-only substitute.
- Exact store retry after head/shared receipt/handoff mutation; retained initial tuple bytes and
  immutable reference resolution.
- Whole-state transactional original/head/history/receipt/custody joins, simultaneous winner
  orders, finite expiries, cancellation/fence domination, current principal RLS and unchanged
  quotas.
- Actual bytea column inventory/copy charging/ordinary-vs-closure reservation and no eviction;
  real SQL migration/owner registry and source+installed qualification after independent
  admission.

Additionally, prove the new consumer calls the accepted human original validator with the exact
supplied registry, retains its exact returned bytes and sanitizes its error without chaining.
The consumer may inspect validated payload fields for outer joins, but must not duplicate
nine-field/time/schema validation or construct custody/current-authority objects. Preserve the
existing four-control signatures/classes and their independent source evidence.

## Implementation and remaining gates

- FEAT-010 version 13 records the implemented pure component and its bounded
  source evidence. Exact original dependencies were composed before coding;
  public schemas and four-control APIs remain unchanged.
- The accepted human-original parser is reused directly. Its source acceptance
  remains distinct from consumer correspondence and original authority.
- Ten owner-record codecs have 378 focused passing controls in the composed
  2,288-test selection. Earlier independent source/test review reports zero
  findings; the composition fixture repair leaves production bytes unchanged.
- Original OIDC lease publication, durable custody and current SQL identity
  checks are implemented. Their composition into authenticated Run evidence,
  Run admission and runtime remains separately qualified.
- Service/controller/activation/workspace authority originals require selected actual producer
  formats; public schemas/registrations/projections are not substitutes.
- RunAdmissionOriginal, RunEpochOriginal and RunOwnerHistory remain refused until exact
  producer/replay format and immutable retry-preimage gates are selected.
- Exact target text only; actual HTTP target-to-route/scope/run encoding/binding remains gated
  without URL normalization/template substitution.
- Access/record/identity/lock/bounds are preparation architecture only; Exact registry
  allocation exact serial migration/catalog allocation remains open before SQL.
- Actual identity/agent activation/current selection/controller/graph/resource/budget/Case
  producers, final locks/current actor, retained bytea inventory, custody/receipt/dispatch
  authority and runtime require their owners and qualification.

The new owner module is final pure production preparation, not a temporary adapter. No
compatibility alias, broad generic envelope, dynamic schema registry, fallback authority or
placeholder SQL owner is selected. The integration owner publishes the complete canonical
design and aligned evidence after composing exact accepted dependencies and
isolated implementation/review/testing. SQL allocation and real original/runtime
qualification remain serial separate work.

FEAT-010 remains ready with unassessed full delivery. Requirements and public schema bytes
remain unchanged. This package supplies only the implemented pure-codec evidence
above. Installed-package, original Run admission, controller activation and
runtime results remain unproven.

## Selected authenticated human prerequisite

The integrated three-file contribution owns `runs/human_authority.py` and its unit and
backend integration tests. Its `run_human_context` owns the actual
`Domain.session_context` transaction, validates the matched `create_project_run`
operation and exact target, Origin/CSRF, contract identity and idempotency header,
and requires Run creation, model use and agent read permissions.

Read the exact retained browser original through the existing HumanLease owner
and parser. Join original principal/provider/revision/recovery/session and expiry
to current authority; a renewed session cannot extend original lifetime. Reuse
the accepted `RunOriginalHumanReference` codec. Private live evidence cannot be
constructed or serialized by callers; its fixed recheck uses the same connection
and actual database time, repeats authority after waits, observes cancellation
and invalidates on exit.

This synchronous API observes actual database query/transaction cancellation
and context unwinding. It refuses failed or aborted connections. Domain exposes
no request-disconnect or shutdown signal here; propagation of those signals is
a later HTTP-ingress prerequisite. Do not invent request attributes or supplied
events, or claim ASGI cancellation from these component checks.

This contribution creates no Run rows, receipts, outbox, migration or workflow,
and mounts no admission route. Genuine OIDC/session/lease publication with the
controlled issuer and ordinary M71 SQL supplies the positive fixture. Verify
expiry, revocation, cross-scope and original substitution, malformed inputs,
target ambiguity, cancellation, exit invalidation and exact-byte preservation.
The service-grant/credential/installation chain and all other Run admission
participants remain separate required owners.

Destination verification passes 801 unit and 40 actual OIDC/session/lease plus
local PostgreSQL controls, with 83 independent absence checks. Every observed
product import matches the frozen destination bytes. The declared project fixture
uses the existing Domain mutation and ProjectAccess owners; public project
admission still fails at its separate current-source enrollment boundary. No SQL
grant or seeded session/original supplies authority. Earlier failures remain
retained. This verifies the human prerequisite only; full Run delivery remains
unassessed.
