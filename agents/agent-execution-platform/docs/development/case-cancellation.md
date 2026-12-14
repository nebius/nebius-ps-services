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

## Support UI

The ticket metadata page offers cancellation independently of chat and message
contribution. It requires current `case.read` and `task.cancel` and supports
the first-generation Case without a Run. The user reviews a reason of 1–16000
Unicode characters together with the loaded generation and objective revision.
Editing the reason or changing the objective invalidates that review.

Before sending, the session client records an opaque operation marker scoped to
the principal, tenant, project, Case and generation. New message submissions,
including uncertain-message retries, remain blocked while cancellation is
unconfirmed or received. An already-dispatched message can settle its own
receipt without changing the cancellation fence.

The UI validates the closed cancellation receipt and same-origin command
Location. Only an exact supported 202 confirms admission; malformed, unrelated
or uncertain responses retain the marker. A definite first refusal can release
its own marker, but a refused retry cannot erase an earlier unknown outcome.
The mounted form retains the original reason/body and idempotency key for
explicit retry within the original server deadline. Later retry metadata cannot
extend it. Page lifecycle and access changes invalidate retry.

Navigation and access refresh retain only scoped operation metadata, never
the reason or request body. An exact response still delivered after navigation
may settle its original marker; access invalidation aborts transport and keeps
an unconfirmed marker. Sign-out, client disposal and full reload end local
continuity. Server admission remains authoritative, including after reload.

Receipt refresh performs only a correlated command GET. It never clears
the admission fence or treats an applied command as proof of completed cleanup.
The existing Case projection may still show its earlier phase and cleanup
metadata; cancellation evidence is displayed separately.

A production-build Playwright trial exercised actual HTTPS Case creation and
cancellation, reason review, receipt read, navigation and access refresh against
PostgreSQL. Independent SQL matched the received receipt to the command/input
and pending handoff, confirmed the Case admission fence, and observed one Case,
one creation command and one cancellation command with no Run or projection
advance. Source/build inputs stayed frozen and fixture owners completed cleanup.
Synthetic identity, registration/source prerequisites, loopback TLS and static
asset serving were declared fixtures. This does not qualify deployment,
workflow drain, terminal cancellation or the broader SLICE-081/W-06 scope.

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
