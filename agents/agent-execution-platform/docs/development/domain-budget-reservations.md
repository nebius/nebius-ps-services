# Domain-local spending reservations

The private `domain_budgets` participant retains worst-case token, tool-call and
USD cost reservations in application, knowledge and memory databases. It supplies
accounting mechanics inside an existing owner transaction. It does not import an
authentic allocation, admit a Run/job, claim dispatch or authorize spending.
All protected allocation and envelope tables start empty.

## Allocation and ownership

Application migration 57 and knowledge/memory migration 2 install the same kernel
through the existing database migration owners. The actual database fixes domain
identity. Only application has authenticated migration provenance and fresh-schema
postconditions, now version 7. Three-domain installation tests do not extend that
provenance claim to knowledge or memory.

One immutable allocation per tenant/domain binds policy digest, fixed window and
recovery identity. Project limits partition that allocation. A root owner envelope
partitions its project limit; a child partitions only its parent's unused capacity.
Semantic owner uniqueness prevents another envelope ID from duplicating the same
owner. Application owners are cases, Runs or jobs; knowledge and memory owners
are jobs. Tenant/project, parent/root, owner, revision and window lineage cannot
be changed. Hierarchies have at most 32 levels, and child deadlines cannot exceed
parent or window deadlines.

The independent dimensions are `tokens`, `tool_calls` and `cost_microunits`, where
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
| `amounts` | All three exact integer dimensions; at least one is nonzero |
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

## Verification boundary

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
