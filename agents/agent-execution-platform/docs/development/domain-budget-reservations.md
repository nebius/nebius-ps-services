# Domain-local spending reservations

The retained historical `domain_budgets` participant retains worst-case token, tool-call and
USD cost reservations in application, knowledge and memory databases. It supplies
accounting mechanics inside an existing owner transaction. It does not import an
authentic allocation, admit a Run/job, claim dispatch or authorize spending.
All protected allocation and envelope tables start empty.

The reviewed forward amount source component adds model_calls to the current
strict request shape, which contains exactly four amounts without a three-amount
compatibility path. The original three-amount M57/application-v7 evidence remains
historical and does not qualify the successor. Ordinary registration and genuine
current admission remain separate.

## Allocation and ownership

Application migration 57 and Knowledge/Memory migration 2 installed the original kernel through
their existing database migration owners. The retained genuine original trial proves Application
M57/postconditions 7 only; the three-domain checks cover the individual components.
The fresh
registry now targets Application 72/22 and Knowledge/Memory 3/2. The conditional
successor sequence below remains separate.

One immutable allocation per tenant/domain binds policy digest, fixed window and
recovery identity. Project limits partition that allocation. A root owner envelope
partitions its project limit; a child partitions only its parent's unused capacity.
Semantic owner uniqueness prevents another envelope ID from duplicating the same
owner. Application owners are cases, Runs or jobs; knowledge and memory owners
are jobs. Tenant/project, parent/root, owner, revision and window lineage cannot
be changed. Hierarchies have at most 32 levels, and child deadlines cannot exceed
parent or window deadlines.

The retained historical kernel's independent dimensions are `tokens`, `tool_calls` and `cost_microunits`, where
one cost unit is one millionth of a US dollar. Each amount is an exact integer
between zero and 2^53-1. Direct held usage plus capacity assigned to children must
fit each envelope. Root allocations charge project capacity once; descendant
spending does not charge the root again. No initial counter can be preloaded.

The initial participant supports no replacement, window rollover, balance reset,
transfer, settlement or release. Existing C10 history and physical resource
reservations retain their own owners and are not converted into these new tables.
Empty tables are not evidence that other accounting owners have no liabilities.

## Private transaction participant

`domain_budgets.store.reserve(connection, request)` requires an already-open
scoped transaction. The future admission owner must authenticate current policy,
recovery, lifecycle and request authority before using it. Transaction scope
settings filter rows; a supplied connection or scope value is not authentication.
There is no HTTP route, CLI command or automatic caller.

The request has exactly these fields:

| Field | Meaning |
| --- | --- |
| `operation_id` | Transport retry identity, 1–128 characters |
| `envelope_id` | Existing protected owner envelope |
| `expected_envelope_revision` | Exact positive immutable envelope revision |
| `expected_fence` | Exact positive allocation fence generation |
| `request_id` | Semantic request identity within tenant/project |
| `request_digest` | Lowercase SHA-256 of the future owner's immutable request |
| `amounts` | Exactly tokens, tool_calls, model_calls and cost_microunits; exact integers, at least one nonzero |
| `deadline` | Valid UTC calendar timestamp ending in `Z`, up to six fractional digits |

The database repeats the input checks for direct SQL callers. It derives domain,
tenant/project, root, policy/window/recovery and receipt identity from protected
rows. Runtime may read scoped accounting and execute the fixed reservation
function. It cannot insert allocations/envelopes, change counters or limits,
issue a fence, delete history, truncate tables or invoke internal functions.
Every table forces row-level security. Definer functions have qualified objects,
a fixed `pg_catalog,pg_temp` search path and explicit non-PUBLIC execution grants.

Allocation, project, root and ancestors are locked in that order, with ancestors
visited root to leaf. New reservations require an open allocation, matching fence
and revision, and live window/envelope/request deadlines. Locks persist through
the caller's outer transaction. Reserving commits no transaction itself.

The request journal stores immutable semantic content and its historical receipt.
The same transaction creates an inert reservation intent and charges the envelope.
An outer rollback removes every effect. The returned private receipt is provisional
until commit and always reports `qualified_for_runtime=false`. Its representation
redacts content; obtaining or copying it confers no authority.

## Retries, fencing and retained uncertainty

Operation and semantic request identities have separate uniqueness constraints.
Exact retries return the original receipt. A new operation ID for the same exact
semantic request adds an alias, with at most 16 aliases, and returns that same
receipt without another charge or intent. Conflicting content under either identity
refuses. A full alias set does not prevent replay of an already recorded operation.

Historical replay remains available after expiry or fencing. It cannot renew a
deadline, reopen a fence or dispatch anything. The protected one-way tenant fence
serializes against reservations, increments its generation and retains every hold.
Only a future authenticated owner may expose that primitive; runtime cannot call it.
The participant has no reopening operation.

Cancellation, execution failure, timeout and unknown outcome do not prove zero
charge. Every existing hold remains. No caller-supplied usage or no-charge flag
can settle or release it. Partial and above-reservation settlement remain unsupported.
The inert intent has no dispatchable status and is not `ModelDispatchEvidence`.
A future dispatcher needs authentic admission, current fences, exact request and
lineage binding, and a unique claim. Current C10 issuance and activation stay closed.

## Selected forward model-call amount

Retain store.reserve(connection, request) as a participant in its authenticated owner’s existing
transaction. Current successor amounts contain exactly tokens, tool_calls, model_calls and
cost_microunits. Reject missing/extra dimensions, coercion, booleans, fractions, negatives,
overflow and an all-zero vector. Domain amounts retain the 0–2^53−1 bound; the separate signed
per-grant max_model_calls ceiling remains 1–10000.

The corrected contribution owns exactly:

```text
src/ai_support/domain_budgets/inputs.py
src/ai_support/domain_budgets/model_call_transitions.py
src/ai_support/domain_budgets/model_call_migration.py
src/ai_support/domain_budgets/model_call_schema.py
tests/unit/test_domain_budgets.py
tests/integration/backend/test_domain_budgets.py
tests/integration/backend/test_domain_model_calls.py
tests/integration/backend/test_domain_model_call_migration.py
```

Preserve the original seven-path selection as history; the existing backend reservation suite is
the explicit eighth owner. Correct its current Vec4 fixtures and verifier expectations without
weakening historical oracles.

Add nullable, no-default model_calls_limit/partitioned columns to allocations and projects, and
model_calls_limit/held/children to envelopes. Each group is entirely unavailable or entirely
present, bounded and conserved. Existing rows remain NULL. New reservations and child allocations
refuse unavailable lineage; fresh rows require explicit values. Zero provides no model-call
allowance. Historical receipts and other dimensions remain unchanged.

The forward migration owner exposes migrate_application_model_calls, migrate_knowledge_model_calls
and migrate_memory_model_calls. Application 73/23 follows accepted Archive 72/22; Knowledge/Memory
4/3 follow 3/2. Ordinary registration remains a separate sixteen-path contribution. It must
correct the custody fixture’s stale 2/1 current expectation and rebind Archive-overlapping
preimages after acceptance.

Authenticate the exact predecessor, ledger prefix and binding before DDL. Verify the complete
successor before ledger append. Application verification reverses only the exact Domain and
Archive deltas in a comparison copy, then authenticates the fixed M71 catalog. M72’s installed
verifier cannot qualify M73. Knowledge/Memory use fixed source-derived M3 expectations. Reject
unknown catalog objects and altered columns, constraints, functions, triggers, roles, ACLs or RLS.
Preserve historical source closures; do not freeze mutable current profiles or inventory parsers
into them.

Installed verification additionally authenticates packaged source checksums, exact new origins and
checksum ranges 1–73/1–4. Replay verifies without DDL. Fresh installation qualification does not
authorize mutation of an existing installation’s immutable origin.

Required controls cover strict Vec4 boundaries, populated-predecessor preservation and NULL
refusal, parent/sibling conservation, concurrent final-unit admission, exact/conflicting replay,
fencing and expiry after waits, malformed direct SQL, rollback before ledger append, complete
catalog drift and historical checksum equality. Ordinary package and genuine installed proof
remain separate.

Original-backed submission/settlement transitions, confirmed spending once, authoritative no-send
release once, uncertainty retained across restart/epoch, funded C10/Run/task ancestry and
single-counted inventory remain separate obligations. This amount contribution supplies no
current-policy opening or consumer authority.

## Forward amount component evidence

The reviewed eight-path source component implements strict four-amount requests
through the existing Domain transaction participant, forward model-call
conservation and seven nullable, no-default fields. Historical missing capacity
remains NULL and unavailable. No three-amount compatibility path is supplied.
Existing replay, fencing, expiry, rollback and retained holds remain preserved.

Retained component evidence passes 339 cases: 88 unit, 67 migration/catalog,
133 historical-kernel and 51 model-kernel cases. A separate one-case independent
M3 source-reference check is not included. The composed destination passes all
251 backend cases in one guarded cohort, including the final formatting-only
test bytes. All setup/call/teardown phases pass; 168 module origins and all 2,504
source files match. Six containers, six volumes, six fixture directories and the
test process are independently confirmed absent. The 88 unit cases also pass
within the separate 860-distinct-case combined unit evidence; overlapping
component and destination cohorts are not added together.

Knowledge/Memory exercise actual local M3-to-M4 source catalog transitions,
populated preservation, unavailable NULL capacity, rollback and replay. These
source entrypoints are not ordinary inventory registration. Reservation positives
compose synthetic M57/M2 kernels with the amount delta and a declared guard seam.
The current-owner refusal remains unchanged. These are separate proof boundaries.

These component checks used Application 71/21 and Knowledge/Memory 3/2.
The fresh Application registry has since advanced to 72/22.
Application 73/23 is conditional on accepted Archive 72/22; the M71 prerequisite
refusal does not prove a genuine Application73 migration. Ordinary registration,
signed installed/current originals, genuine funding, C10/Run ancestry,
original-backed submission/settlement and release remain open. Independent review
found no remaining scoped findings. Preserve the original red controls and failed
native trials; no current-policy or runtime authority follows.

## Selected joint custody prerequisite

The [joint allocation custody contract](budget-allocation-owner.md#selected-joint-allocation-current-custody)
requires approved originals, bounded bootstrap metadata before enrollment and
application denial before local closure. Each local binding has one immutable
completion seal in its already reserved slot. These metadata allowances remain
separate from financial balances, ordinary operations and retained terminal-close
reserves. Forward enforcement, owner integration and ordinary registration are
selected work; the existing current-policy refusal stays closed.

## Verification boundary

The following 384-case source/installed evidence belongs to the retained
historical three-amount kernel and original M57/application-v7 trial. It does not
extend the forward amount component's qualification.

Tests seed explicitly synthetic protected allocations and owner envelopes, then
exercise the actual private participant and independent database observation.
They cover replay/conflicts, direct-SQL input and privilege denial, independent
dimensions, root/child partitioning, concurrent exhaustion, actual observed lock
waits, fencing, lost-response replay and atomic rollback. Migration trials inject
a final-ledger failure, verify no partial tables/functions remain, then verify empty
installation and unchanged replay. Domains commit separately.

Fresh application schema checks compare exact source-owned columns/defaults,
constraints/indexes, forced policies, grants, function bodies/security attributes
and enabled triggers. Declared catalog faults must refuse original-anchor preflight.
The same 384 selected cases pass from source and ordinary installed wheels,
including one genuine original M57/application-v7 fresh installation and exact replay.
Frozen inputs, dependencies, ordered outcomes and complete package bytes match.
Owned fixture resources are independently checked absent. Fixture enrollment does
not establish authentic import, cross-store uniqueness, current admission,
settlement or end-to-end spending.
TEN-08 and original whole-slice acceptance remain open.
