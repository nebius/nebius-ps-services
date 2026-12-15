# Context working-state source foundation

The `ai_support.task_context` package implements bounded proposal parsing and an
owner-only SQL storage component for the
[task state and authority contract](agent-execution-and-skills.md#state-and-authority).
It retains immutable claims, complete input closure, admission receipts and atomic
refresh intents. Current reads remain blocked: this component constructs no ready
brief or manifest and grants no model dispatch or runtime authority.

## Public proposals and private scope

`TaskWorkingStateProposal` contains only schema version, expected revision,
unverified claims and supersession IDs. It accepts no tenant, principal, task,
epoch, budget, approval, cancellation or input-manifest authority fields. Claim
kinds are observation, hypothesis, negative finding, contradiction, question and
next work; admission never promotes them to verified progress.

The private store requires an explicit immutable `WorkingStateScope`, defined in
[records.py](../../../src/ai_support/task_context/records.py):

```python
@dataclass(frozen=True, slots=True, repr=False)
class WorkingStateScope:
    tenant_id: str
    application_project_id: str
    run_id: str
    task_id: str
    principal_id: str
    execution_epoch: int
    recovery_generation: str
```

All seven fields are mandatory. They select owner-held records and must match
their retained scope; constructing this value authenticates no caller. Current
Run admission, TaskLaunch, task head, epoch and delivered-input collector records
must eventually come from their genuine owners. Fixture-generated originals
establish correspondence and transaction behavior only.

Private idempotency keys and input-receipt IDs accept **1–128 ASCII characters**
matching `[A-Za-z0-9_-]+`, with no coercion or whitespace. The future authenticated
public `TaskWorkingStateToolInput` adapter has a separate **16–128** character
idempotency-key schema. It must enforce that public minimum and derive the task
from authentication; the private function is not a replacement public adapter.

## Parsing and atomic admission

[inputs.py](../../../src/ai_support/task_context/inputs.py) exposes the parser:

```python
def parse_proposal(proposal_bytes: bytes) -> ParsedWorkingState:
    ...
```

It preserves the exact original bytes alongside canonical bytes and their SHA-256,
expected revision, immutable claims and supersession IDs. Duplicate JSON keys,
unsupported fields, malformed UTF-8, non-integer revisions and out-of-bound input
are rejected. Equivalent noncanonical JSON may parse to the same canonical
proposal, but the first admitted original remains retained.

[store.py](../../../src/ai_support/task_context/store.py) provides the private
append operation:

```python
def append_working_state(
    connection, *, scope, input_receipt_id, idempotency_key, proposal_bytes
):
    ...
```

The caller must already hold the outer transaction as the restricted database
and `aep` schema owner. The helper participates through a savepoint and never
commits that outer transaction. It validates tenant/project/principal settings,
locks the scoped head, checks exact epoch/recovery, rejects a closed head and
checks the original launch deadline after acquiring the lock.

Current access checks precede replay disclosure. An identical scoped key and
canonical proposal returns the original receipt before new-work revision CAS;
conflicting reuse fails. New work must match `expected_revision`. The SQL owner
rechecks the protected snapshot and input closure, then atomically stores the
admission, new claims, refresh intent and head revision. Failure leaves no partial
admission, and the caller retains responsibility for outer commit or rollback.

`WorkingStateAdmission` contains immutable `receipt_bytes`, `receipt_sha256`,
`canonical_proposal_sha256` and `revision`. The original accepted receipt reports
`context_status="blocked_required_state"` with null brief and context-manifest
IDs. Exact replay does not advance revision, charge storage again or refresh that
admission-time receipt into current authority.

Claim identities cannot be reused within the task's retained lifetime. Ordinary
supersession can replace an active claim while preserving its original record;
the component refuses supersession of protected `negative_finding`,
`contradiction` and `next_work` claims. Complete dependency closure covers uncited
and inherited inputs as well as citations. It checks original bytes/digests,
binding and manifest correspondence, reachable acyclic membership, inherited
receipt identities and exact stored indexes. It refuses missing or oversized
closure instead of truncating it. A citation alone cannot establish provenance
or current foreign-source permission.

## Guarded blocked snapshots

[snapshot.py](../../../src/ai_support/task_context/snapshot.py) exposes:

```python
def read_blocked_context(connection, *, scope):
    ...
```

This uses the same owner, scope, retained-head and deadline checks, without taking
the append row lock. It returns immutable canonical bytes for this value:

```json
{
  "outcome": "blocked_required_state",
  "brief": null,
  "manifest": null,
  "reason_code": "context_compiler_unavailable",
  "resource_view": null
}
```

It does not synthesize ready context from notes, nor provide an unguarded constant
read to unauthorized callers. The snapshot is not a substitute for the public
authenticated `get_task_context` integration.

## Bounds and diagnostics

The effective bounds for new work are the minimum of retained original bounds,
current bounds and fixed source ceilings. Current limits cannot enlarge the
original admission. Lower limits constrain new work without rewriting an
existing receipt.

| Bound | Fixed ceiling |
| --- | --- |
| Original and canonical proposal | 1 MiB each |
| Each retained head byte field | 1 MiB |
| Claims per proposal / active claims | 40 / 40 |
| Supersessions per proposal | 40 |
| Claim text / evidence references per claim | 2,000 characters / 20 |
| Accepted admissions over the retained lifetime | 1,024 |
| Closure members / dependencies / edges / citation bindings | 10,000 each |
| Inherited levels / JSON depth | 32 / 32 |
| JSON nodes | 100,000 |
| Closure metadata | 16 MiB |
| Immutable metadata over the retained lifetime | 256 MiB |
| Receipt bytes | 16,384 |

Stored original byte fields and metadata projections are charged, including
repeated stored copies; memoized parsing does not erase storage charges. Integer
fields use exact native integers within the supported safe range, excluding
booleans and floats. `WorkingStateError` has closed, input-free diagnostics such
as `task_context:revision_conflict`, `task_context:input_closure_unavailable` and
`task_context:bounded_profile_exceeded`; unrelated operational errors stay separate.

## Owner-only SQL preparation

[migration.py](../../../src/ai_support/task_context/migration.py) exposes two
preparation functions:

```python
def install_foundation_schema(connection):
    ...

def verify_foundation_schema(connection):
    ...
```

Installation is create-only in an existing owner transaction. It adds six tables:
`task_context_heads`, `task_context_input_receipts`, `task_context_input_members`,
`task_working_state_admissions`, `task_working_claim_versions` and
`task_context_refresh_intents`. It enables and forces row-level security, revokes
non-owner table/function grants and verifies the resulting catalog against fixed
source definitions. It assigns no migration number or migration-ledger entry.

Verification checks exact columns, constraints, backing indexes, foreign-key
triggers, policies, function bodies and privileges. The immutable-row
`task_context_no_change` trigger uses mask **27** for `BEFORE UPDATE OR DELETE`
on each row; catalog verification requires that exact mask. Deferred completeness
checks prevent committing partial receipt/index or admission/refresh sets.

The [SQL transitions](../../../src/ai_support/task_context/transitions.py) retain
corrected scoped comparisons: JSONB scope extraction is parenthesized before
field subtraction; the current binding matches all seven scope fields, while the
original launch binding retains the five stable identity fields. Head updates
compare immutable originals and the permitted payload changes explicitly, and
the append update qualifies its existing payload through `changed_head.payload`.
SQL checks byte custody and expected projections; it does not independently prove
JSON canonicalization or authentic producer authority.

## Evidence and remaining integration

Current focused verification passes **183 cases**: **127 pure** cases in
[input parsing](../../../tests/unit/test_task_context_inputs.py) and
[admission assembly](../../../tests/unit/test_task_context_admission.py), plus
**56 owner-only SQL** cases in
[schema verification](../../../tests/integration/backend/test_task_context_migration.py)
and [transactions](../../../tests/integration/backend/test_task_context_transactions.py).
Coverage includes replay/CAS, complete closure, protected supersession, concurrent
lock orders, deadlines crossed while waiting, rollback, catalog faults, runtime-role
denial and permanently blocked reads. All **18 exact fixture resource sets** were
independently confirmed absent after the runs. Independent review reported no
material findings; earlier failures and catalog repairs remain retained evidence.

### Ordinary package and installed pure probes

An ordinary source-distribution build followed by a wheel build and fresh isolated
offline installation preserves **ten selected files**: all eight Context modules,
the contract loader and the domain schema. Their bytes match current source,
source distribution, wheel and installed files. All **12 imported package modules**
resolve inside that isolated environment and match their wheel bytes. Existing
archive checks also verify source inventory, the runtime lock, three catalogs and
26 support-instruction files; corresponding installed-resource checks pass.

Four installed pure probe groups verify:

- Exact original proposal preservation with independently computed canonical
  bytes and digest.
- Immutable parsed proposals and claims, including detached JSON mutation.
- Independently framed receipt bytes retaining `blocked_required_state` and null
  brief/manifest fields.
- An immutable inert admission record.

These probes run outside the checkout under isolated Python. Ordinary package
initialization imports storage modules and constructs inert SQL text; observation
records no storage/migration operations or network attempts. The probes execute
**no SQL**, register no migration and do not rerun the **56 fixture SQL cases**.
Encoding an accepted receipt or constructing its record does not durably admit
work or authenticate a producer.

Earlier private verifier failures remain retained: generated SCM commit metadata
changes during the ordinary source-distribution-to-wheel build, and import-time
module/generator checks initially rejected inert SQL construction. Corrected
checks preserve the ordinary build/import path and bound the generated metadata
exception; the ten selected files have exact byte parity. This evidence does not
include the full installed application smoke suite.

### Remaining integration

The source/fixture cases and installed pure probes are separate local evidence.
Genuine Run admission, TaskLaunch/head/epoch and delivered-input producers,
numbered migration registration and authenticated Context ingress remain
unfinished. The context compiler, token accounting, verified progress, ready
context, model dispatch and runtime qualification remain separate work.
Full-feature delivery remains unassessed.

## Shared model-call policy consumption

Original `TaskLaunch` validation requires an explicit `budget.max_model_calls`
from 1 through 10,000 under the shared schema. Missing, boolean, fractional,
string and out-of-range values are rejected at the existing original-record
boundary. This ceiling does not supply a producer, allocation ledger, current
execution grant or numbered Context migration. Installed pure checks exercise
the packaged schema independently of owner-only SQL fixture evidence.
