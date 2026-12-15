# Private Automation admission proposals

The private [Automation admission kernel](../../../src/ai_support/automations/admission.py)
computes occurrence proposals from complete original records and explicitly
supplied scheduling, authority and accounting observations. It composes the
[Calendar kernel](../../../src/ai_support/automations/calendar.py) under
[FEAT-041](../../design.md) and the existing
[scheduled-work contract](workspace-lifecycle-and-schedules.md).

A proposal is not a durable occurrence, current occurrence head, reservation,
Run creation or permission to send email. The kernel authenticates none of its
supplied owners and performs no scheduler, database, network, provider or
filesystem operation. Every result has `qualified_for_runtime=False`.

The earlier [admission tests](../../../tests/unit/test_automation_admission.py)
and [Calendar tests](../../../tests/unit/test_automation_calendar.py) passed 207
focused source checks together. The retained negative control rejected the
then-current schema under the old pin. The same admission case passed after the
two schema constants were corrected. A same-length, valid-JSON formatting
change is rejected even though it parses to the identical schema document.
All 14 transitively consumed schema definitions are unchanged. Independent
source review reported no blocking findings. These source checks are separate
from the bounded installed-package evidence below; neither establishes
authenticated owners or runtime qualification.

## Private API

The entry point accepts complete immutable inputs and returns a frozen result.
The declarations below preserve the actual fields, defaults and signature;
constructor and call-boundary validation remain mandatory.

```python
Code = Literal[
    "existing",
    "admit",
    "buffer",
    "already_buffered",
    "scope_mismatch",
    "binding_mismatch",
    "identity_mismatch",
    "snapshot_unavailable",
    "receipt_denied",
    "receipt_unavailable",
    "revision_changed",
    "generation_changed",
    "state_blocked",
    "authority_denied",
    "authority_unavailable",
    "expired",
    "future_slot",
    "catchup_expired",
    "missed_skipped",
    "missed_unknown",
    "not_latest",
    "period_changed",
    "ledger_incoherent",
    "occurrence_limit",
    "cost_limit",
    "action_limit",
    "overlap_skipped",
    "buffer_full",
    "calendar_invalid_window",
    "calendar_timezone_unavailable",
    "calendar_timezone_mismatch",
    "calendar_noncanonical_slot",
    "calendar_no_eligible_slot",
    "calendar_search_budget_exceeded",
]

@dataclass(frozen=True, slots=True, repr=False)
class AutomationRecord:
    definition: str
    body: bytes
    sha256: str

@dataclass(frozen=True, slots=True, repr=False)
class DeliveryContext:
    clock_event_id: str
    candidate_sha256: str
    tenant_id: str
    application_project_id: str
    automation_id: str
    revision_sha256: str
    origin: Literal['scheduled', 'catchup', 'manual']
    selected_at: datetime
    selection_evidence_ref: str
    selection_evidence_sha256: str
    latest_due_slot: datetime | None
    latest_due_complete: bool

@dataclass(frozen=True, slots=True, repr=False)
class BufferedCandidate:
    nominal_slot_key: str
    delivery: DeliveryContext

@dataclass(frozen=True, slots=True, repr=False)
class UnsettledAutomationHold:
    reservation_id: str
    period_index: int
    cost_limit_microunits: int
    cost_charged_microunits: int
    actions_limit: int
    actions_charged: int
    state: Literal['held', 'unknown']

@dataclass(frozen=True, slots=True, repr=False)
class AutomationAdmissionSnapshot:
    snapshot_id: str
    snapshot_revision: int
    tenant_id: str
    application_project_id: str
    automation_id: str
    revision_sha256: str
    work_authorization_sha256: str
    authorization_state_sha256: str
    current_work_authorization_revision: int
    current_authorization_revision: int
    current_activation_generation: int
    evaluated_at: datetime
    owner_evidence_ref: str
    owner_evidence_sha256: str
    read_receipt: Literal['allowed', 'denied', 'unavailable']
    launch_authority: Literal['allowed', 'denied', 'unavailable']
    complete: bool
    prior_occurrence: AutomationRecord | None
    active_run_ids: tuple[str, ...]
    buffered: BufferedCandidate | None
    first_activation_period_anchor_at: datetime
    first_activation_period_seconds: int
    lifetime_admitted_runs: int
    current_period_index: int
    settled_current_cost_microunits: int
    settled_current_actions: int
    unsettled_holds: tuple[UnsettledAutomationHold, ...]
    root_envelope_digest: str
    root_cost_remaining_microunits: int
    proposed_run_cost_microunits: int
    root_deadline: datetime

@dataclass(frozen=True, slots=True, repr=False)
class AutomationAdmissionResult:
    code: Code
    action: Literal['existing', 'admit', 'buffer', 'none']
    nominal_slot_key: str | None
    period_index: int | None
    proposed_cost_microunits: int
    proposed_occurrence_increment: Literal[0, 1]
    proposed_action_increment: Literal[0]
    original_occurrence: AutomationRecord | None
    fingerprint: str
    qualified_for_runtime: bool = field(default=False, init=False)

def _plan_automation_occurrence(
    revision: AutomationRecord,
    candidate: AutomationRecord,
    work_authorization: AutomationRecord,
    authorization_state: AutomationRecord,
    compiled: CompiledTrigger,
    delivery: DeliveryContext,
    snapshot: AutomationAdmissionSnapshot,
    *,
    schema_bytes: bytes,
    now: datetime,
) -> AutomationAdmissionResult:
    ...
```

## Original inputs and exact schema

`AutomationRecord.definition` is one of five accepted public definitions:

| Argument or field | Required definition |
| --- | --- |
| `revision` | `AutomationRevision` |
| `candidate` | `AutomationOccurrenceCandidate` |
| `work_authorization` | `WorkAuthorization` |
| `authorization_state` | `WorkAuthorizationState` |
| `snapshot.prior_occurrence`, when present | `AutomationOccurrence` |

Each record contains its complete original canonical JSON bytes and exact
SHA256. The kernel checks the raw digest, strict JSON, the full definition and
`canonical_json(parsed) == body`. It rejects duplicate members, unknown fields,
integer-valued floats in integer fields, bool-as-int and digest strings with a
trailing newline. It neither drops inconvenient fields nor recanonicalizes an
incoming record. A record valid under one definition cannot stand in for another.

The caller supplies the exact [domain schema](../schemas/domain.schema.json):
1,493,392 bytes with SHA256
`97569db33cfbc8cefc1d783484de1c188b598aaff3e35c9c26fc9b29b1ac9b6b`.
Both size and hash must match before parsing. The accepted schema uses an empty
remote-reference registry; there is no former-schema fallback or schema fetch.
Its larger size is a separately pinned exception, not a larger record allowance.

Each original record body is at most 1 MiB, with strict JSON depth 32 and
100,000-node limits. The four direct bodies plus an optional original occurrence
also face a 16 MiB aggregate limit, excluding schema bytes. `active_run_ids` and
`unsettled_holds` are exact tuples of at most 4,096 rows each. Active Run IDs and
hold reservation IDs must be unique; both held and unknown rows remain visible.

Private scalar types are exact, without coercion. IDs are strict UTF-8 strings
of 1..512 Unicode codepoints; SHA values are exactly 64 lowercase hex characters.
Booleans must be actual booleans. Counters are nonnegative integers, except
signed period indexes. Current work/authorization revisions, the immutable
period length and proposed Run cost must be positive. Charged hold amounts
cannot exceed their limits.

Private datetimes, including explicit `now`, use exact `datetime` objects with
`tzinfo is UTC` and `fold == 0`. Public wire instants may use equivalent offsets;
the kernel resolves them without losing the original bytes in the fingerprint.
Sub-microsecond nonzero fractions are refused rather than rounded. Additional
zero fractional digits preserve the same instant.

Every supplied typed field and original body is validated before an ordinary
denial or replay, including unused snapshot fields and the complete imported
Calendar record. Malformed input raises the fixed
`ValueError("automation_admission_input")`, without caller content. Only the
Calendar owner's fixed input-validation error is translated at that boundary;
unrelated programming errors are not hidden.

## Calendar prerequisite

The caller supplies a `CompiledTrigger` from Calendar's `_compile_trigger` and
any required immutable timezone observation. The scheduling/timezone owner must
authenticate the `ZoneInfo` object and its name, version and content digest.
The admission kernel never loads host timezone data or reads a clock.

The kernel calls Calendar's `_match_slot` for the candidate and, when present,
the separately attested latest slot. It constructs the window from the
revision's start, end and expiration plus grant expiration. Calendar requires
`starts_at < ends_at <= expires_at <= work_authorization_expires_at` and
half-open slot membership. Numeric five-field cron, DOM/DOW conjunction,
gap skipping, first-fold selection, anchored interval phase and exact
microsecond interval/once identity remain Calendar-owned behavior.

The nominal-slot key uses the existing Calendar digest over tenant, application
project, automation and exact nominal UTC instant. Revision and activation
generation do not create a second identity for the same nominal slot.
The kernel performs no preview or latest-slot search. Calendar validation may
compute an ordinary outcome before the semantic stages below, but that outcome
is consumed only at its declared stage.

## Ordered proposal checks

1. **Original delivery.** Bind tenant, application project, automation, original
   revision digest, candidate digest, clock event and candidate revision.
   Selection cannot precede the nominal slot or occur after `now`; a supplied
   latest slot cannot be later than selection. Current launch pins do not
   replace these original event joins.

2. **Original receipt replay.** Require a complete snapshot evaluated at the
   supplied `now` and current receipt-read permission. A prior occurrence must
   match scope, automation, nominal instant and nominal-slot key. A mismatched
   receipt is an identity refusal, not an absent row. An exact match returns the
   original `AutomationRecord` object with zero increments, even if current
   launch revision, generation or authority has changed.

3. **Current conditions for new work.** Require the current revision and
   activation generation, active revision/grant, authorized state, exact grant
   and state digest bindings, grant scope/workspace/identity and current owning
   revisions. The compiled trigger must match the original revision and
   candidate digest. Current launch permission must be allowed. Grant, state
   lease, revision window/expiration and root deadline are half-open limits.
   Independent authorization-state owner fields are not equated to grant fields
   merely because their names appear related.

4. **Calendar match and finite age.** Consume the candidate's exact Calendar
   result. The supplied `now` cannot precede its nominal instant, and the exact
   age must be at most the immutable revision's `catchup_seconds`, for scheduled,
   catch-up and manual origins alike. An ordinary Calendar refusal is returned
   with its `calendar_` code prefix.

5. **Original catch-up policy.** Transport delay cannot change the declared
   origin into catch-up. Catch-up with a skip policy refuses. Latest-only catch-up
   needs a complete owner attestation and a supplied latest slot that itself
   matches Calendar; the candidate must equal it. Scheduled/manual delivery
   cannot carry latest-slot data or a completeness claim.

6. **Immutable period accounting.** Require the revision's period anchor and
   length to match the first-activation owner values. Derive the current period
   from `now`, not the candidate slot, and require it to equal the snapshot's
   period. Begin with settled current cost/actions. Current-period holds charge
   their full limits; historical held/unknown rows charge only their unspent
   remainder. Future-period holds refuse. A new period never resets lifetime
   occurrence usage.

7. **Independent limits.** Lifetime admitted Runs must be below the occurrence
   cap. Proposed positive maximum Run cost must fit the period cap, original
   root remaining amount and grant maximum independently. Period action
   accounting must fit the action cap. The proposal adds zero external
   actions; passing that cap purchases no effect or send permission.

8. **Overlap and the first buffer.** Active work with skip policy refuses. With
   buffering, the first empty buffer may receive a zero-reservation proposal.
   Keep the original delivery with the nominal key. Under `buffer_one`,
   the same key and exact delivery return `already_buffered` while the Run
   remains active. A different key or delivery returns `buffer_full`, even
   after the Run ends. Check the original candidate and revision digests,
   clock event, origin, selection time, evidence and latest-slot observation.
   Only that delivery can advance from the buffer after all current checks
   pass again. A change to skip policy cannot promote a buffered candidate.
   Receipt replay still precedes admission and cannot spend capacity.

## Results and fingerprints

| Action | Result meaning | Proposed cost / occurrences / external actions |
| --- | --- | --- |
| `existing` | Return the exact original occurrence under current receipt-read permission | `0 / 0 / 0` |
| `admit` | Propose the nominal key and current period | positive maximum Run cost / `1 / 0` |
| `buffer` | Propose the first buffered key and current period | `0 / 0 / 0` |
| `none` | Return an ordinary refusal code without a key, period or original occurrence | `0 / 0 / 0` |

All actions retain a deterministic observation fingerprint and false runtime
qualification. The fingerprint is SHA256 over canonical JSON with version 2,
kind `automation-admission-proposal-v2`, and the complete declared request and
result projection. It binds every original record's definition, raw hash and
length; all delivery, snapshot and hold fields; the compiled trigger and supplied
timezone pins; schema hash/length; explicit time; and the decision.

Private integers and signed epoch-microsecond timestamps use exact decimal
strings. Bytes use raw SHA256 and decimal length. Booleans and null remain their
JSON values. Only the fingerprint being computed is omitted. Active Run IDs
and hold rows are sorted by their declared private identities; original public
record bytes and their array order are never rewritten. Offset-equivalent wire
instants can yield the same nominal key while retaining distinct fingerprints.
The fingerprint describes correspondence and does not authenticate its inputs.

## Bounded package evidence

The following installed evidence predates the delivery-bound buffer and
version 2 fingerprint. The ordinary source distribution was built into a wheel and installed in a
fresh private environment using offline dependencies. Isolated Python ran
outside the checkout without importing test or fixture modules. Exact
source/sdist/wheel/installed parity checks covered 36 selected files,
including the Automation and Calendar owners, canonical-JSON dependency,
domain schema, runtime lock, three catalogs and 26 support instructions.
Product and selected dependency origins resolved inside the installed prefix.

Eight bounded pure probes passed with explicitly supplied fixture trust:

1. Calendar interval compilation and exact slot matching.
2. Deterministic positive admission with proposed cost 10, one occurrence
   and zero external actions.
3. Supplied current launch-authority denial.
4. Original root-deadline refusal.
5. Original root-cost refusal.
6. Buffering with no reservation and refusal of a different buffered key.
7. Exact original-receipt replay under current receipt-read permission
   despite changed generation and denied launch authority, with no increments.
8. Refusal of same-length schema bytes that parse to the identical document.

These probes retain `qualified_for_runtime=False`. They do not rerun the
207-case source selection or establish full product smoke, authentic
scheduling/authority/accounting originals, persistence or runtime behavior.

## Supplied owners and remaining gates

`DeliveryContext` is an explicit scheduling-owner attestation, and
`AutomationAdmissionSnapshot` is a complete current receipt/authority/accounting
attestation at the caller's supplied time. The evidence refs, hashes, positive
flags and root envelope digest cannot establish their own authenticity.
Request payloads or model output cannot substitute for the original protected
owner observations. Pure tests use explicit fixture trust to exercise these
semantic relationships.

Authentic scheduler/manual delivery, current finite work authorization,
complete original receipt and hold ledgers, atomic deduplication/persistence,
budget reservation/settlement and the original Run-creation owner remain
unfinished runtime obligations. Email authorization and send execution are
separate effects owners. No result creates an occurrence/current head, Run,
capacity reservation or external action.

The source and bounded installed-package evidence do not establish database
transitions, live providers, scheduler operation or full feature delivery.
Full-feature delivery remains unassessed, and exact-profile runtime
qualification remains not-run. Historical failures and receipts remain
retained; a source change cannot erase consumed budgets, unresolved holds
or earlier denials.
