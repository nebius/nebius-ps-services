# Case message SIGNAL handoff persistence

`ai_support.outbox.case_signals` is an unmounted PostgreSQL storage owner for
received Case-message wakeups. It follows the selected
[message continuation contract](../contracts/behavior/asa-aep-api-boundary.md#received-message-continuation-components)
and [ordered handoff protocol](../contracts/behavior/workflows-and-effects.md#ordered-commands-admission-and-temporal-handoff).
It adds no migration, queue, transport client, route, worker or application grant.
The existing START owner remains unchanged.

## Scope and transaction ownership

Construct `CaseSignalHandoffs(db, CaseSignalScope(tenant_id, application_project_id),
registry)` inside an existing caller-owned transaction with matching tenant and
project RLS settings. The owner checks that scope, holds the tenant guard and
locks the Case fence, binding and handoff in that order. Contended rows are
skipped. It validates the admitted message command, the `case_message` input
discriminator, registered routing/build/release pins and matching receipt.
Receipt identity is reread for claims and completion observations.

This owner handles the generation-one, null-Run Case messages admitted by
migration32. It cannot reinterpret approval, START, standalone Run or later
generation records. Existing binding objective and stream sequence must match
the admitted command. A closed or replaced current Case fence makes a claim
reconciliation-only; it never creates another generation or reopens admission.

Commit promptly after each call. Perform network work outside SQL transactions,
then record its result in a new scoped transaction. The caller still owns real
relay authentication, current registration and deployment authority, transport
evidence and recovery. A returned claim or boolean result establishes none of
those authorities.

## Finite claims and immutable wakeups

`claim(limit=..., lease_seconds=...)` accepts exact positive integers, at most
100 candidates, and a finite supported lease. It selects scoped SIGNAL/message
handoffs with received or reconciliation-required receipts, then checks their
current records after locks. A newly finalized receipt prevents a claim.
Wrong or missing receipt identity fails closed. A non-message input cannot be
claimed as a message wakeup.

The frozen claim contains only scope, Case/generation, binding, command,
sequence, input digest and registered namespace/Workflow ID/type/queue/build/
release identifiers. It carries no message text, original session reference,
credential or Run ID. Its private token is excluded from its representation.
The later transport sends only `commands_available` with binding ID and the
sequence as high watermark, against the existing Workflow ID. It must not pin
a Temporal Run ID or use Signal-with-Start.

Claims use fresh database time after locks. The original START expiry is neither
loaded into the claim nor used as a cutoff. An expired message/session or
generation deadline still requires ordered business resolution; this storage
owner does not discard its wakeup, decide its business outcome or extend any
original authority. Only the coordination lease is renewed.

## Observations and reconciliation

The existing five-field handoff gains a closed `relay` object containing attempt,
claim token, claim/expiry timestamps, the latest observation and the first
acknowledgment timestamp. Reclaim retains earlier observation evidence and uses
a new token for the same immutable command identity.

| Operation | Handoff state | Meaning |
| --- | --- | --- |
| First claim | `pending` | Coordination only. |
| `acknowledge(claim)` | `notified` | Caller reports exact transport acknowledgment. |
| `unresolved(claim)` | `blocked` | Unknown transport outcome requires reconciliation. |
| Reclaim | Prior state retained | A new finite lease for the same identity. |

Completion compares exact stored identity, current token/expiry and the whole
predecessor record. Fresh database time is checked after locks and in the final
SQL compare-and-set. A stale, expired, replaced or mismatched claim cannot
complete. Exact acknowledgment replay is idempotent within its live lease;
unknown cannot downgrade an acknowledgment in the same attempt. A later
reconciliation attempt may record unknown while retaining the first
acknowledgment. A confirmed acknowledgment can resolve an earlier unknown.

Only `command_handoffs` changes. Receipts, immutable inputs, Case/message records,
projection/Event history, cursors, generation fences and START records remain
unchanged. `notified` does not mean delivered business content or applied command.
A lost reply retries or reconciles the same wakeup; it never recreates a START.

## Verification boundary

Unit controls exercise immutable identity, closed metadata, token replacement,
observation replay, wrong scope/records, transaction requirements, lock order and
fresh-clock placement. They also establish that an expired original START or
message authority does not suppress the coordination claim. In-memory replies
are component evidence only.

Four prepared native PostgreSQL criteria use actual Case/message HTTP admission,
then the runtime database role for this storage owner. They cover claim/reclaim
and observations, rollback/RLS/concurrency, completion expiry across a real tenant
lock wait, and a message admitted after a short declared START window whose own
session subsequently expires. The last criterion declares its short START policy
before admission and uses fixture-owned current-session expiry; it never rewrites
the immutable admitted command. Independent row digests check unchanged business
surfaces and START identity. The existing fixture's no-custody guard remains in
place around every Case-only criterion.

Native execution is pending a separately authorized service slot. Explicit test
acknowledgments are fixture inputs, not evidence of actual Temporal delivery.
No worker authentication, positive C10 publication, message application,
conversation Event, full sealing/reopening or release qualification is claimed.
