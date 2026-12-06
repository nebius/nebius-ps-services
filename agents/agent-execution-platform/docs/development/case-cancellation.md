# Case cancellation admission

`POST /v1/cases/{id}/cancel` accepts the canonical `CaseControl` with the
current generation, objective revision and a bounded reason. Current
`task.cancel`, Case membership and source/audience rights are required. A
shared member may cancel with those rights; only the canceling actor may read
or replay that command's receipt. Neither `chat.use` nor `case.contribute` is
required for this control.

The received-only implementation supports the current first-generation
Case-owned workflow binding without an admitted Run. In one PostgreSQL
transaction it appends the immutable command/input, received command receipt,
pending cancellation handoff and retry response, records cancellation evidence,
and closes the Case and binding admission flags. Cancellation and effect
admission generations advance from zero to one. A different cancellation
request then returns conflict; the original key and body return the exact
original result under current authorization.

The public `CancellationReceipt` contains the command receipt, committed fence,
generation, `cleanup_pending=true` and `admitted_effects_may_complete=true`.
Its `Location` resolves to `GET /v1/commands/{id}`, which returns the nested
`CommandReceipt`. Reads do not submit commands or advance workflow state.
Case phase, objective revision, projections, Events and Run linkage are retained.

The control can use reserved command capacity and does not require a current
registration publication or unexpired generation deadline. It retains the
original registration identity and requires current human and source leases.
The Case fence is locked before the binding; authorization is checked after
waits and before commit. PostgreSQL holds these row locks until transaction
end and returns the updated row after a conflicting writer finishes. See the
[PostgreSQL 18 locking contract](https://www.postgresql.org/docs/18/explicit-locking.html).

Migration 45 extends only Case-intake-owned predecessor fences and rejects
unknown shapes transactionally. Generic approval fences keep their existing
owner. Forced row-level security, immutable cancellation evidence and deferred
completeness checks retain the fence and require one exact cancel command,
input, receipt, handoff and transport retry record. Commands resolve Case
ownership through their relational workflow binding. A canceled Case cannot
admit another command, reopen its binding or write a new application head.

Existing pending start and message claims become reconciliation-only. Already
claimed, unknown or acknowledged handoffs keep their evidence and may still be
reconciled; cancellation does not prove that transport or external effects
stopped. Pending original-human authority readers deny new application after
the cancellation fence. Historical message/create receipts remain readable
under their own current authorization and never reopen admission.

Native tests use ordinary HTTPS API operations and PostgreSQL, with declared
fixture-owned registration/source prerequisites. They exercise exact replay,
concurrent admission, both message/cancel lock winner orders, reserved capacity,
source/identity denials, SQL forgery/reset rejection, rollback and migration
ownership. These prerequisites are not deployment qualification. Cancellation
relay, authenticated workflow drain, terminal cancellation, investigation
cleanup, later generations, steering and full SLICE-165/W-07 remain open.
