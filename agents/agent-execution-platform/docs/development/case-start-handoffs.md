# Case start handoff persistence

`ai_support.outbox.case_starts` supplies an unmounted PostgreSQL storage seam
for the [published handoff protocol](../contracts/behavior/workflows-and-effects.md#ordered-commands-admission-and-temporal-handoff).
It does not implement a relay, Temporal client, Activity, worker authentication,
or Case application. There is no new route, CLI, service, migration, or grant.

## Transaction and identity boundaries

The caller supplies an existing connection in an active transaction with the
exact tenant and project RLS settings. `CaseStartHandoffs` checks that scope,
holds the tenant guard, and locks the Case fence before its binding and handoff.
Contended Case, binding, and handoff rows are skipped. Each operation uses fresh
database time after acquiring locks. The caller commits promptly, performs any
network operation outside the transaction, then uses a new scoped transaction
to persist its observation.

`claim(limit=..., lease_seconds=...)` requires explicit positive integer inputs,
at most 100 candidates, and a finite supported lease. It only discovers scoped
Case create commands with unfinished receipts. It rereads their receipts after
locks and validates the original command, binding, registration, and start
identity together. It never fetches `command_inputs`.

A frozen claim contains routing identifiers, the original command/input digest,
original start expiry, an opaque claim token, and the finite lease deadline.
It contains no command payload, original session reference, cookie, or credential.
The token is omitted from its representation. Treat the returned token as
private coordination state and do not publish it or place it in workflow history.

Claims do not authorize starting a workflow. `reconciliation_required` is true
for every reclaimed claim, an existing notified/blocked handoff, a closed or
replaced generation, or an expired original command/start window. False only
identifies a first pending storage attempt within that window; it is not an
authentication or current-authority result. A new lease never extends the
original start deadline or creates a new command, binding, generation, or start.

## Transport observations

The existing `command_handoffs.record` keeps its original six fields. A closed
`relay` object adds attempt number, claim token, claim times, latest observation,
and first acknowledgment time. Observations carry their attempt and database
timestamp. Reclaiming retains previous observation and acknowledgment evidence.

| Operation | Durable handoff state | Meaning |
| --- | --- | --- |
| First claim | `pending` | Coordination only; no network outcome. |
| `acknowledge(claim)` | `notified` | Caller reports exact transport acknowledgment. |
| `unresolved(claim)` | `blocked` | Caller reports an unknown outcome requiring reconciliation. |
| Reclaim | Existing state retained | New finite coordination lease for the same original identity. |

Completion compares the immutable identity, exact current token and lease,
whole predecessor JSON record, and fresh database time. An expired or replaced
token cannot complete. Repeating the same observation under the same live lease
is idempotent. An acknowledgment cannot be downgraded in the same attempt; a
later reconciliation attempt may record unknown while retaining the first
acknowledgment. A confirmed acknowledgment may resolve an earlier unknown.

Only the handoff record changes. `notified` is not delivered or applied business
work. Neither observation changes command receipts, Case projections, Events,
cursors, immutable inputs, or generation fences. A transaction rollback leaves
no durable claim or observation.

## Remaining caller responsibilities

The future caller must supply authenticated relay/worker identity, current C10
registration and release checks, original human and source/audience authority
where required, and final deadline/generation checks at the relevant effect
boundary. It must interpret actual transport evidence, including exact binding
and initial-input matching for AlreadyStarted. Use the registered identity with
Workflow ID conflict `FAIL` and reuse `REJECT_DUPLICATE`; an unknown result never
permits a fresh start identity. Recovery and first Case application remain
separate owners under the [ASA boundary](../contracts/behavior/asa-aep-api-boundary.md).

The unit tests exercise closed records, immutable joins, clock placement and
token transitions. The native PostgreSQL tests use product HTTP admission and
the runtime database role to exercise persistence, rollback, locks and RLS;
their explicit observation calls are fixture inputs, not evidence that a real
Temporal handoff succeeded. Native execution requires the separately allocated
local service slot. Neither test layer qualifies worker authentication, C10
runtime behavior, Temporal delivery, or first application.

The initial implementation passes 51 unit cases and three actual local
HTTPS/PostgreSQL criteria. The native trial covers runtime-role persistence,
rollback, scope isolation, concurrent claims and lease expiry after a lock wait.
Source/dependency checks and independent resource cleanup pass. These outcomes
do not qualify real transport acknowledgment or broaden the caller boundary above.
