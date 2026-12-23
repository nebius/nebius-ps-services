# Pure Calendar, Lineage and Temporal kernels

This guide describes three implemented private, effect-free kernels: calendar
evaluation, complete evidence lineage and temporal evidence selection. It
refines [FEAT-019 and FEAT-041](../../design.md) under the active
[requirements](../../requirements.md). The
[knowledge and memory behavior](knowledge-retrieval-and-memory.md),
[scheduled-work behavior](workspace-lifecycle-and-schedules.md), public domain
schema and owning protocols remain authoritative.

| Contract | Source and test pair |
| --- | --- |
| AUTO-CALENDAR | `src/ai_support/automations/calendar.py`; `tests/unit/test_automation_calendar.py` |
| EVIDENCE-LINEAGE-CLOSURE | `src/ai_support/knowledge/lineage_closure.py`; `tests/unit/test_evidence_lineage_closure.py` |
| TEMPORAL-EVIDENCE-SELECTION | `src/ai_support/knowledge/temporal_evidence.py`; `tests/unit/test_temporal_evidence.py` |

Earlier source preparation passed 270 focused checks across 73 Calendar,
110 Lineage and 87 Temporal cases. The retained schema-adoption evidence includes a
real rejection of the current schema under the old lineage pin, followed by
success after correcting the pin. Raw integer-valued JSON floats are rejected
in both external request and decision bodies. Independent source review
reported no blocking correctness or security findings.

These focused tests establish local pure source behavior. Separate ordinary
package checks are recorded below. Neither proof qualifies database transitions,
authenticated producers, current owner authority or runtime execution. Full feature delivery remains
unassessed. Every result retains false runtime qualification.

## Kernel contracts

The three kernels use their existing private types, shared contract helpers
and locked dependencies. Package initializers add no exports, registration
or side effects. Their source preparation changes no public API, schema,
migration or dependency contract.

All records below are immutable frozen/slotted dataclasses with suppressed
repr. Type annotations show the actual interface; the following validation
rules remain mandatory. Exact Python scalar types reject bool-as-int and
coercions. IDs are strict UTF-8 strings of 1..512 codepoints; digest strings
must match all 64 lowercase hexadecimal characters, including no trailing
newline. Datetimes are exact UTC datetime instances, fold zero, with no
rounding. Supplied observations and evidence remain owner attestations.
No prerequisite reads a clock, timezone file, environment, database or network.

### Calendar evaluation

The actual calendar declarations and entry points are:

```python
Code = Literal[
    'ok', 'invalid_window', 'timezone_unavailable', 'timezone_mismatch',
    'noncanonical_slot', 'no_eligible_slot', 'search_budget_exceeded',
]

@dataclass(frozen=True, slots=True, repr=False)
class AutomationScope:
    tenant_id: str
    application_project_id: str

@dataclass(frozen=True, slots=True, repr=False)
class CalendarTrigger:
    expression: str
    timezone: str
    tzdata_version: str
    dst_policy: str = 'skip-gap-first-fold'

@dataclass(frozen=True, slots=True, repr=False)
class IntervalTrigger:
    every_seconds: int
    anchor_at: datetime

@dataclass(frozen=True, slots=True, repr=False)
class OnceTrigger:
    at: datetime

Trigger = CalendarTrigger | IntervalTrigger | OnceTrigger

@dataclass(frozen=True, slots=True, repr=False)
class ZoneSnapshot:
    name: str
    version: str
    content_sha256: str
    zone: ZoneInfo

@dataclass(frozen=True, slots=True, repr=False)
class CompiledTrigger:
    trigger: Trigger
    canonical_trigger: bytes
    trigger_digest: str
    zone: ZoneSnapshot | None

@dataclass(frozen=True, slots=True, repr=False)
class SlotWindow:
    starts_at: datetime
    ends_at: datetime
    expires_at: datetime
    work_authorization_expires_at: datetime

@dataclass(frozen=True, slots=True, repr=False)
class CalendarResult:
    code: Code
    compiled: CompiledTrigger | None = None
    slots: tuple[datetime, ...] = ()
    examined: int = 0
    window_exhausted: bool = False
    qualified_for_runtime: bool = field(default=False, init=False)

def _compile_trigger(trigger: Trigger, *, zone: ZoneSnapshot | None) -> CalendarResult:
    ...

def _preview_slots(compiled: CompiledTrigger, window: SlotWindow, *, limit: int=32) -> CalendarResult:
    ...

def _match_slot(compiled: CompiledTrigger, window: SlotWindow, *, nominal_at: datetime) -> CalendarResult:
    ...

def _nominal_slot_key(scope: AutomationScope, automation_id: str, nominal_at: datetime) -> str:
    ...
```

The calendar accepts exactly numeric five-field cron, anchored intervals and
one-time instants. Cron fields are minute, hour, day-of-month, month and
day-of-week (Sunday zero); day-of-month and day-of-week both constrain a match.
Numeric lists, ascending ranges and bounded steps normalize to sorted unique
values; a complete field normalizes to `*`. Unsupported syntax is malformed.
Intervals use exact seconds in 60..31,536,000, with their supplied anchor as a
phase origin; negative interval indexes are allowed.

A calendar trigger requires a caller-supplied `ZoneSnapshot` whose name,
version, content digest and concrete `ZoneInfo` object are retained. The
timezone owner authenticates that object/content relationship; the kernel
does not load host tzdata or prove it from a hash. The only DST policy is
`skip-gap-first-fold`: gaps supply no slot and only the first fold is eligible.
A missing zone returns timezone_unavailable; mismatched names/version return
timezone_mismatch. Non-calendar triggers require zone None.

Windows require `starts_at < ends_at <= expires_at <=
work_authorization_expires_at`; slot membership is half-open starts_at..ends_at.
A once instant outside its declared window is invalid_window. Preview returns
the earliest bounded prefix: limit defaults to 32, must be 1..100, and calendar
search examines at most 100,000 local candidate minutes. Search exhaustion
returns no partial success. `window_exhausted` distinguishes a complete window
from a prefix stopped at the result limit; preview never proves latest-due
completeness. A preview with exactly the requested number of eligible slots
is complete when no further distinct eligible instant exists. Local dates
examined only to account for timezone offsets do not count as extra slots.
Exact-slot matching is independent of preview limits and retains
microseconds for interval/once identity.

Trigger digest is SHA256 of canonical JSON of the exact normalized public
trigger projection. Nominal-slot digest is SHA256 of canonical JSON with
version 1, kind `automation-nominal-slot-v1`, and value containing tenant_id,
application_project_id, automation_id and nominal_at. Timestamp encoding is
UTC ISO format with six fractional digits and Z. Revision and activation
generation are excluded deliberately, so they cannot purchase the same slot
again. Existing digest domains are unchanged.

Malformed input raises only `ValueError("automation_calendar_input")`.
Ordinary codes are ok, invalid_window, timezone_unavailable, timezone_mismatch,
noncanonical_slot, no_eligible_slot and search_budget_exceeded. Results
retain false qualification. The original scheduler, finite work authorization,
deduplication transaction, overlap handling and Run creation remain separate
owners; calendar success performs none of those steps.

Required source checks cover canonical grammar, unsupported forms, bounded
preview and complete-window distinction, exact interval/once matching, DST
gap/fold behavior using explicitly supplied timezone fixtures, invalid windows,
negative interval index, microsecond identity and unchanged nominal key across
revisions. No timezone provenance or real scheduler qualification follows.

### Complete evidence lineage

The actual corrected lineage declarations and entry point are:

```python
@dataclass(frozen=True, slots=True, repr=False)
class EvidenceRef:
    issuer_id: str
    domain: str
    tenant_id: str
    object_id: str
    revision_id: str
    content_digest: str
    authorization_dependency_id: str
    authorization_epoch: int
    recorded_from_seq: int
    recovery_generation: str
    application_project_id: str

@dataclass(frozen=True, slots=True, repr=False)
class LineageNode:
    ref: EvidenceRef
    parents: tuple[EvidenceRef, ...]
    manifest_digest: str
    manifest_state: str
    current_state: str

@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str

@dataclass(frozen=True, slots=True, repr=False)
class Context:
    scope: Scope
    domain: str
    principal: str
    scope_binding: str
    purpose: str
    audience: str
    recovery_generation: str
    authorization_epoch: int
    request_id: str

@dataclass(frozen=True, slots=True, repr=False)
class ExternalCheck:
    request_id: str
    request_bytes: bytes
    decision_bytes: bytes

@dataclass(frozen=True, slots=True, repr=False)
class ClosureResult:
    code: str
    digest: str | None
    refs: tuple[EvidenceRef, ...]
    node_count: int
    edge_count: int
    qualified_for_runtime: bool = field(default=False, init=False)

def _validate_lineage_closure(
    roots: tuple[EvidenceRef, ...],
    nodes: tuple[LineageNode, ...],
    external_checks: tuple[ExternalCheck, ...],
    context: Context,
    *, schema_bytes: bytes,
) -> ClosureResult:
    ...
```

`EvidenceRef.domain` is application, knowledge or memory. Receiving
`Context.domain` is knowledge or memory. References preserve all eleven fields;
their immutable identity is issuer/domain/tenant/application_project/object/
revision, while digest, authority dependency, epoch, recorded sequence and
recovery generation remain checked values. A matching object/revision alone
is insufficient.

Manifest state is complete, source_leaf or unavailable; current state is
eligible, denied, deleted or unavailable. Complete means all producing parents,
including intermediate and uncited inputs; source_leaf has none. The supplied
manifest digest is an owner pin whose authentication is an external
obligation; the kernel does not infer it from the parent tuple. Missing data never becomes deletion or an authorized source leaf.

Every supplied typed field and external wire body is validated before an
ordinary denial. Canonical full request/decision bytes use the pinned domain
schema [specified below](#original-wire-and-owner-boundaries), strict JSON
duplicate-member refusal, depth 32 and
100,000 nodes, each at most 1 MiB, with raw canonical equality and exact integer
validation. An integer-valued JSON float is not an integer field; reusable
must be the actual boolean false. No schema fetch or host ContractRegistry
construction occurs. Malformed input raises the fixed
`ValueError("Invalid evidence lineage input")`.

Bounds are 4,096 supplied roots, nodes and external checks, 16,384 parent
edges and 100 parents per node. Valid shaped inputs beyond graph limits return
budget_exceeded. Identical references, nodes and complete external observations
deduplicate; conflicting immutable values deny. The corrected shared registry
includes all external request references, including additional batch references
outside the selected reachable graph, before reference_conflict is decided.
Same identity with different pins cannot bypass this registry through a
foreign request. Valid unrelated denied node states do not deny the selected
closure, but malformed supplied fields cannot hide behind irrelevance.

Traversal covers the complete selected producing closure, refuses cycles,
requires exact scope, and uses current local generation/epoch and node states
for local evidence. Foreign-domain evidence requires exactly one current,
request-bound owner decision covering its full reference. Wrapper request_id
matches current context; it is not an invented public request field. Exact
request digest, issuer, principal, scope binding, purpose, audience and
references must agree. Foreign owner epochs/generations are evaluated in that
owner's domain, never compared to independent receiving-domain counters.
A prior positive decision or digest is not a reusable authorization cache.

Closed result codes are complete, budget_exceeded, reference_conflict, cycle,
scope_mismatch, external_check_missing, external_check_mismatch,
external_check_denied, external_check_unavailable, recovery_changed,
dependency_unavailable, missing_node, dependency_denied, dependency_deleted
and manifest_unavailable. Denials return no digest or partial authorized refs.
The existing `evidence-closure-v1` digest binds context, all roots, visited full
refs, used local node snapshots and used complete external request/decision
bytes in canonical order. It is an observation fingerprint, never authority.

Required checks cover full producing closure, uncited dependencies, malformed
unreachable input, harmless valid unreachable denials, cycles, exact duplicate
handling, conflicting node/parent/root/external-request identities, denied or
unavailable owners, canonical integer/boolean wires, independent foreign
counters, current request correlation and non-reuse after revocation.
Authentication of the supplied decisions and complete original manifests,
current-owner publication and serving remain unqualified.

### Temporal evidence selection

The actual temporal declarations and entry points are:

```python
IntervalCode = Literal['exact', 'uncertain', 'outside_cut', 'outside_valid', 'unavailable']

PathCode = Literal[
    'compatible', 'unavailable', 'uncertain', 'cut_mismatch', 'context_mismatch',
    'time_mismatch', 'event_order_mismatch', 'unsupported_policy',
]

@dataclass(frozen=True, slots=True, repr=False)
class Scope:
    tenant_id: str
    application_project_id: str

@dataclass(frozen=True, slots=True, repr=False)
class TemporalQuery:
    mode: str
    valid_at: datetime | None = None
    known_cut_id: str | None = None
    known_at: datetime | None = None

@dataclass(frozen=True, slots=True, repr=False)
class SealedCut:
    domain: str
    tenant_id: str
    cut_id: str
    publication_sequence: int
    authorization_epoch: int
    recovery_generation: str
    observed_at: datetime
    manifest_sha256: str

@dataclass(frozen=True, slots=True, repr=False)
class CutIndex:
    scope: Scope
    domain: str
    recovery_generation: str
    current_cut: SealedCut | None
    cuts: tuple[SealedCut, ...]
    complete_through: datetime | None

@dataclass(frozen=True, slots=True, repr=False)
class ResolvedTemporal:
    scope: Scope
    domain: str
    recovery_generation: str
    mode: str
    valid_at: datetime
    cut: SealedCut | None
    requested_known_at: datetime | None
    gap_ms: int | None
    resolution: str
    qualified_for_runtime: bool = False

@dataclass(frozen=True, slots=True, repr=False)
class Interval:
    revision: str
    recorded_from: int
    recorded_to: int | None
    precision: str
    valid_from: datetime | None
    valid_to: datetime | None

@dataclass(frozen=True, slots=True, repr=False)
class PathFact:
    interval: Interval
    context_digest: str
    role: str
    event_at: datetime | None

@dataclass(frozen=True, slots=True, repr=False)
class TemporalPathPolicy:
    template_id: str
    policy_digest: str
    semantics: str
    ordered_roles: tuple[str, ...]

@dataclass(frozen=True, slots=True, repr=False)
class IntervalResult:
    code: IntervalCode
    qualified_for_runtime: bool = False

@dataclass(frozen=True, slots=True, repr=False)
class PathResult:
    code: PathCode
    qualified_for_runtime: bool = False

def _resolve_temporal(query: TemporalQuery, index: CutIndex, *, now: datetime) -> ResolvedTemporal:
    ...

def _classify_interval(interval: Interval, resolved: ResolvedTemporal) -> IntervalResult:
    ...

def _check_temporal_path(
    facts: tuple[PathFact, ...],
    resolved: ResolvedTemporal,
    policy: TemporalPathPolicy,
) -> PathResult:
    ...
```

The receiving domain is exactly knowledge or memory. Queries are one of four
exact shapes: current with no selectors; state_at_time with valid_at only;
or as_known_then with valid_at and exactly one of known_cut_id/known_at.
All selectors, even unused malformed ones, are validated before selection.
The caller supplies explicit now; current resolves valid_at to now.

The owner supplies an explicit current_cut pointer and a complete bounded
cut index. CutIndex.cuts contains at most 4,096 tuple entries before
deduplication. There are also at most 4,096 unique cuts after adding the current
pointer. Identical duplicates may coalesce within these bounds, but changed
values for a cut ID are malformed. Exceeding either bound raises the fixed
temporal_evidence_input diagnostic.
Cuts sort by observed_at, publication_sequence, then UTF-8 cut_id; publication
sequences cannot regress in that order. A foreign scope/domain/generation,
future observation/completeness time, or current pointer below the indexed
sequence yields unavailable, never an inferred replacement pointer.

Current and state_at_time use the explicit current_cut. An explicit historical
cut ID selects that exact supplied cut. known_at requires owner completeness
through that time and selects the latest checkpoint at or before it, using
the deterministic ordering above. The result preserves requested_known_at,
with gap_ms rounded upward from the exact microsecond difference. It never
synthesizes an exact historical snapshot from a checkpoint. Resolution is
current_cut, explicit_cut, conservative_checkpoint or unavailable.

Recorded membership uses half-open recorded_from..recorded_to against the
selected publication sequence, with positive sequences and an optional open
end. Exact valid time has a supplied lower bound and optional open upper bound,
also half-open. Partial or unknown precision is uncertain; unknown has no
bounds and partial has at least one. Interval codes are exact, uncertain,
outside_cut, outside_valid and unavailable. Historical applicability does not
waive current authorization or deletion; those remain explicit owner gates.

Path input contains 1..300 facts and a policy with 1..300 unique ordered roles.
Templates are incident_resolution_evidence, resource_state_at_time,
change_impact_evidence or source_claim_lineage. The policy explicitly selects
lineage, contemporaneous or event_order; template names do not imply semantics.
Every fact must fit the same cut and context and match exactly one required
role. Exact precision is required. Contemporaneous checks every interval at
resolved.valid_at. Event order checks each event_at in its own interval and
nondecreasing times in declared role order; it does not invent an additional
event_at <= valid_at rule. Lineage checks recorded cut/context/precision without
claiming simultaneous validity or inferred ordering.

Malformed input raises `ValueError("temporal_evidence_input")`. Path codes are
compatible, unavailable, uncertain, cut_mismatch, context_mismatch,
time_mismatch, event_order_mismatch and unsupported_policy. Returned
qualification is false; supplied resolved results must preserve false
qualification. These supplied records authenticate no sealed cut or policy.

Required checks cover exact query shapes, explicit current pointer, unavailable
and incoherent indexes, duplicate/mismatched cuts, time/sequence ties, bounded
cut/fact/role counts, conservative checkpoint gaps, half-open recorded/valid
boundaries, partial/unknown precision, complete roles, context mismatch and
all three explicit path semantics. Producing sealed cuts, historical retention,
current authority and runtime temporal query ownership remain unqualified.

## Original wire and owner boundaries

The lineage kernel accepts explicit `schema_bytes` for the complete original
`EvidenceAuthorizationRequest` and `EvidenceAuthorizationDecision` bodies.
The exact accepted [domain schema](../schemas/domain.schema.json) is 1,493,392
bytes with SHA256
`97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b`.
Its three consumed definitions, including `ExternalEvidenceReference`, are
unchanged by the schema adoption. A size or digest mismatch is malformed input;
there is no fallback schema selection or remote retrieval.

Each request and decision body is immutable bytes and at most 1 MiB. The
existing strict JSON parser rejects duplicate members and enforces depth 32
and 100,000 nodes. Complete schema validation, exact integer types and
`canonical_json(parsed) == body` remain required. Unknown fields and changed
original encodings cannot be discarded or silently recanonicalized. The
separately pinned schema size does not raise the caller-record limit.
Calendar and Temporal consume typed supplied records rather than these wire
bodies; their own bounds and duplicate rules are stated above.

Supplied snapshots, manifest digests, timezone objects, sealed cuts and
positive owner decisions are trusted caller inputs whose authentication and
completeness remain external obligations. A Python record, evidence reference,
hash or allowed decision cannot authenticate itself. The eventual adapter
must obtain each value from its original protected owner and preserve its
scope, identity, generation, epoch and request binding. Tests supply explicit
fixtures to exercise semantic checks; fixtures establish no producer authority.

The existing trigger, nominal-slot and evidence-closure digest domains remain
unchanged. They bind their declared normalized projections or complete original
request/decision bytes. Private lineage counters use exact decimal strings
without changing public record encodings or process-wide integer settings.
A deterministic fingerprint records correspondence; it cannot grant current
authorization, reserve capacity or publish evidence.

Malformed input produces the fixed kernel-specific diagnostics stated above,
with no caller content in the error. Bounded ordinary denials produce no
partial authorized lineage or successful partial calendar preview. Every
supplied field remains subject to its owner's validation, including unused
selectors, unreachable lineage inputs and imported compiled records.

## Integration and runtime gates

The ordinary build creates a source distribution and then builds its wheel.
The three kernel modules, two package initializers and current domain schema
match source bytes in both artifacts and in a fresh isolated installation.
Existing archive checks also verify the packaged runtime lock, catalogs and
support instructions. An isolated Python consumer verifies all three module
origins under that installation and exercises Calendar compilation/exact-slot
matching, a local Lineage source-leaf closure and Temporal current-cut selection.
All three probes pass with false runtime qualification. These are bounded
package-content and pure-behavior checks; the full installed application smoke,
authenticated producer paths and runtime qualification remain separate.

Calendar activation requires an authenticated clock and timezone producer,
current scheduling and finite work authority, and the original deduplication,
overlap and Run-creation owners. Lineage use requires complete original
producing manifests, current request-bound evidence-owner decisions and the
original serving or publication transaction. Temporal use requires authentic
sealed-cut production, retained history, current authorization and deletion
checks, and the original query/policy owner. These external owners are not
implemented or qualified by this pure scope.

A compatible result supplies no database, scheduler, model, serving,
publication, deployment or execution authority. Runtime publication must
retain its original locks or compare-and-swap, generation fences, audit/outbox
and index-readiness checks. Source rollback cannot erase historical denials,
receipts, consumed budgets or unresolved holds. Full feature delivery remains
unassessed until its owning workflow records evidence for each claimed scope.

## Combined shared-policy preparation

Calendar, Lineage and Temporal are composed once with Knowledge, Retrieval,
Memory, Automation, Email and Context. The complete consumed definition closures
for Lineage (three definitions) and Automation (14 definitions) are unchanged by
the shared policy update. Their whole-schema size/hash gates now select the exact
schema documented above; same-length byte mutation and strict wire negatives
remain required. There is no former-schema fallback.

Knowledge `DeploymentProfile` selection and Context `TaskLaunch` validation consume
explicit `max_model_calls` in the public 1–10,000 range. Private Retrieval budgets
have no public model-call adapter; Memory extraction keeps its independent
1–1,000 ceiling. Combined ordinary application/deployment packages and isolated
pure probes preserve these boundaries. The separate component counts above are
historical overlapping evidence, not a combined total. Source/installed parity
and owner-only fixture SQL do not qualify authenticated producers, Context
migration registration, Domain accounting, defaults storage or full runtime.
