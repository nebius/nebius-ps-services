# Ready queue and managed dispatch

Read this before Codex worker dispatch, queue refill, or queue recovery. The
authorized design supplies the coverage denominator and the accepted plan
supplies the execution contracts. This Python standard-library queue stores
bounded references and attempt history under the existing combined heartbeat
owner; it is not a service, agent framework or source of execution authority.
The native lead decomposes accepted work, observes workers, dispatches through
supported tools and accepts results. The hook never performs those actions.

## Delivery pause and release

A manually relocated queue keeps its revision and archive roots. The source
owner can observe the stopped generation from the new checkout and
[finalize the queue for a different session](milestone-delivery.md#recover-a-relocated-queue-for-takeover).
The first complete reconciliation establishes a new observation boundary.

During [milestone delivery](milestone-delivery.md), stop ordinary refill.
Limit new claims to [draft preparation](#delivery-preparation) until the
final freeze, then prohibit all new claims.
Settle started attempts and seal only after verifying quiescence. Reserve
`milestone/<delivery-digest>` for this seal. Ordinary adoption rejects it.
The protected commit owner binds the inactive queue and immutable history to
the release. Only its verified winner may restore the queue, including in the
same session. Preserve attempts, plans, counters and lineage. Drop stale roster
observations, reconcile again and apply normal resume checks before dispatch.
A conflicting receiver queue, changed history or active heartbeat blocks reuse.
A sealed queue can still carry unfinished work. Only accepted and retired tasks
are terminal. Outstanding planner submissions and decisions also prevent final
closure. A paused release preserves these obligations.

## What counts as ready

Target **ten ready queued coding tasks**, including prepared serial work. Derive
three distinct counts from current facts; never store or trust a ready flag:

| Count | Meaning |
| --- | --- |
| `planned_coding` | Queued coding references, including work waiting on unaccepted prerequisites. |
| `ready_coding` | Queued coding with accepted frozen inputs, interfaces and predecessors, a current base, no hold and remaining attempts. |
| `dispatchable_coding` | A deterministic compatible batch that can launch now under a fresh complete roster, resources, uncertainty checks and free managed slots. |

Temporary live resource conflicts or full capacity do not remove intrinsically
ready work from the buffer. Dependency-waiting plans never count as ready.
Planning, research, reviews, reserved/running work and proposed results do not
fill the coding target. Stale bases, holds and exhausted attempts prevent readiness.

Scan the remaining accepted backlog beyond the current slice. When fewer than
ten tasks can be made ready, name and perform or queue the specific missing-contract,
planning or unblocking action. Planning work stays outside the coding count.
A finite objective may have fewer than ten useful tasks; explain the real limit
without fabricating work, weakening dependencies or splitting trivial tasks.

Dependencies determine serial order. Isolated coding preparation may overlap
accepted slices when sufficient inputs and shared interfaces are frozen. An
unfinished interface remains a dependency even in separate worktrees. Integration,
acceptance, commits and baseline promotion stay serial through their existing
owners. After promotion, reconcile affected stale-base results and repeat required
checks before accepting them. Reviewers use frozen candidate inputs.

For coding work, include the behavior, risk, affected consumers, test selection
and required proof in the existing contract and its `verification_ref` when
planning. Follow [the testing loop](implementation-loop.md#testing-each-behavior)
within the assignment. An expected red test is evidence within the current
attempt, never a failed worker attempt or a reason to reset a budget. Preserve
actual worker failures and uncertain effects under normal settlement rules.

Conflict keys must cover the actual hierarchy: directories and descendants,
shared generated outputs, lockfiles and scarce runtime resources. Read/read
overlap is compatible; read/write and write/write overlap conflict. Separate
lanes do not remove semantic or external-resource dependencies. Queue metadata
does not create Git, cloud, publication or credential authority.

Prepare each ordinary resource key as a namespaced value such as
`checkout:owned-lane/src` or `contract:accepted/interfaces`, with no empty, `.` or
`..` path segment. A bare label is invalid. Keep keys within the declared bounded
list and grammar; `invalid_queue_list` does not relax those checks or identify
caller-controlled content in its diagnostic.

The reserved write key `dispatch:serial` explicitly declares whole-managed-pool
serial execution. Derive `execution_mode=serial` from that exact case-insensitive
key; otherwise derive `parallel`. Use no separate stored execution-mode field or
schema migration. The reserved namespace admits only that write declaration;
read-side, lane, malformed and duplicate-alias declarations reject. A serial claim
requires no active, reserved or unknown managed work, including observed unbound
workers and reviewers.
While it is held, every other claim is blocked. Ordinary resource keys still
serialize only their actual conflicts. Parallel permits overlap only when all
dependency, lane, resource and capacity checks allow it.

Ten independently prepared serial tasks can therefore be `10/10 ready` with one
dispatchable now. Ten independent parallel tasks can be `10/10 ready` and all ten
dispatchable when implementation, native and host capacity permit. A lower native
ceiling or higher-priority work can narrow that batch. A chain with unaccepted predecessors remains planned;
only its tasks with accepted prerequisites contribute to readiness.

## Delivery preparation

On explicit delivery suspend ordinary refill and new coding immediately.
For unfinished drafts with an active queue, use `prepare-delivery` with
`inventory_sha256` and `planners` (up to four fresh task IDs, possibly empty).
Pin `inputs_sha256` to this digest, set `kind` to `planning`, leave
`write_keys` empty and preserve the existing plan digest. Use normal cycles,
assignments, claim, bind, settlement and submission with the original unit
catalog. Skip areas without eligible units and have the lead review them.
Settle all attempts. Keep current proposals pending. To retire a stale delivery
planner, use `decide-plan` with `reject` or `correct` for its exact submission,
then retire it with evidence. Acceptance would enqueue coding work and is
disabled. After fresh quiescence use `freeze-delivery` with the verified
`drafts_sha256`.
The lead covers failed or cancelled reviews in the manifest, retaining
their attempts. Keep the manifest in the milestone request. If the candidate
changes, first prove the delivery unapplied through the commit owner.
For an active frozen queue, use `refresh-delivery` with `previous_sha256`,
`drafts_sha256`, `evidence_ref` and `evidence_sha256` to bind the updated
lead review. This never reopens dispatch. Otherwise allow only recovery and
milestone sealing once frozen. Only verified milestone restoration clears
this pause. On inactive queues the lead reviews the inventory without
restarting planning or dispatch.

If interrupted in `PREPARING_DELIVERY`, follow
[inactive recovery](#interruption-and-sealed-handoff) before branch movement.
After fresh quiescence and owner verification, include the reviewed
`drafts_sha256` alongside `handoff_ref` in the existing inactive milestone
`seal` request. This freezes the review and seals the queue together. Preserve
all unfinished planner work for reconciliation on continuation. Omit this
extra field on every other seal. Release checks the sealed review against
the archive bound at delivery.

## Capacity and native observation

The queue admits at most **four planning workers** and **sixteen implementation
workers**, for twenty managed workers plus one lead and a managed total of
twenty-one. Codex's managed setting permits thirty spawned threads excluding the
primary; retain the lower observed native limit until fresh activation. Immutable
task kind determines the pool: `planning`, or `coding` and
`review` for implementation. These are ceilings, not reserved shares. Respect
stricter observed native capacity and host limits without changing GCM policy.

Report active and charged separately. Active describes observed executing work;
charged includes held reservations, pending/unknown starts and owned jobs after
native-identity deduplication. Reviewers and descendants count. The lead has its
own count of one. Proven quiescent workers are not active, but remain native
open-slot occupants until closure is observed. Unassigned observed activity has
unknown pool membership and holds new admission.

Before each spawn or reactivation, the lead supplies a complete native roster
observed within sixty seconds for its managed worker tree and owned jobs, with
current generation, base and resource-admission evidence. Also record matching
complete native capacity: actual total ceiling including the lead and every open
identity in that ceiling's scope. Translate a native setting that excludes the
primary into this total convention; never assume a default from documentation.
Missing, stale or unknown capacity denies new claims. A newly observed lower
ceiling replaces the old one even when current occupancy already exceeds it.
For example, seventeen total native slots admit at most sixteen workers jointly,
not sixteen implementers plus four planners. Do not infer quiescence
from an idle/completed handle or a missing PID. Unknown jobs and partial descendant
visibility are not free capacity. Workers do not delegate or wake idle reviewers;
all managed starts and follow-ups pass through the sole lead.

Every new claim names its target: `worker_id: null` reserves a spawn, while a
named identity reserves one freshly observed quiescent open managed handle for
reactivation. Competing claims cannot reserve that same handle. Bind the actual
native identity afterward; a named reservation must bind that exact target.
Before selecting reuse, verify that the handle's actual role, tools and mode
permit the new assignment. Quiescence is not write permission; follow-up text
cannot remove a permanent read-only role. Use a compatible existing worker or
reserve a new explicit coding-worker role when coding needs write capability.
If a restriction is discovered after launch, preserve and settle that exact
attempt after verified quiescence, then reserve a capable worker. Do not override
the restriction or describe an actual refused start as unlaunched.
A null-spawn reservation must bind an identity absent from its claim-time native
inventory; it cannot silently become reuse of an already open handle.
Native charges count open identities plus unbound spawn reservations and held
identities absent from the inventory, conservatively deduplicated. An older
unresolved start without target evidence retains its charge until actual binding
or explicit settlement. A receipt never authorizes redispatch.

One priority/ID-ordered compatible batch spans every task kind and simulates
both pools, managed total, native slots and unique reusable handles. Coding and
pool views come from that same batch, so separate lists cannot spend the same
last slot. Every actual claim rechecks its target and all admission conditions.
The serial declaration excludes obligations in both pools; the lead is not a
competing worker. No configured ceiling establishes twenty-one-agent execution.

This is hard admission within the managed queue, **not global native-call
interception**. Python does not independently enumerate or prevent every native
agent call. An incomplete observation or unexpected unmanaged activity holds
new claims until reconciled. Separate leads cannot use their separate queues as
a global capacity service. Never bypass a lower runtime or host resource limit.

## Protected helper boundary

Use the exact installed heartbeat entry directly with Python from the original
workspace, preserving the selected native home and current primary identity.
Never invoke it from a worker, wrap it, simulate a hook event, hand-write its
state or redirect the home. The existing binding and direct-command guards apply.
These are private helper actions; the public Implement interface is unchanged.

For large responses, capture and summarize the execution tool's returned data.
Never add shell output redirection or pipelines to these protected commands.
See the heartbeat's [output handling](dispatch-heartbeat.md#private-lead-procedure)
procedure: separately persist authorized evidence if needed, and reconcile an
exact receipt before retrying an operation whose displayed output was truncated.
Orchestration acknowledgments omit their potentially large payload from CLI
stdout while preserving it in the canonical receipt. They expose status,
operation, revision, replay status and false dispatch permission. Successful
claims retain their reservation token and actual dispatch permission; replay
remains nonauthorizing.

```text
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> queue-status
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> queue-apply --generation <observed-stored-generation> --expected-revision <observed-numeric-revision> --request-file <protected-request-file>
```

Read status before a mutation and use its actual numeric revision. Revision
`0` means observed queue absence; the string `absent` is not accepted here.
Normal mutations require an active current generation. The existing inactive
queue permits only the recovery subset below and exact read-only receipt replay.
An unreadable file or ambiguous result is not absence. Prepare a bounded typed
request as an owner-only regular file with exactly mode `0600`, one link, and
basename `implement-queue-request-<32-lowercase-hex>.json` directly beside the
current native session's `current.md`. The helper rejects other paths and names.
Only task references, identifiers and digests belong in the request. No prompts, plan text, credentials, source content or raw logs belong in
queue state. Keep a reference in the checkpoint rather than a second queue copy.

The store is limited to 1,024 task references, 8,192 receipts and 4 MiB. These
independent ceilings need not fit simultaneously at maximum record width.
Decoded logical state has a separate 32-MiB ceiling. Preserve the 32-KiB reserve
in both byte budgets and the 64-receipt cleanup reserve. Each proposed claim reserves
16 KiB of conservative serialized growth and one receipt; the single compatible
batch spends that same budget across both pools. Status exposes canonical encoded
`bytes`, `logical_bytes`, both limits, receipts, reserves and remaining claim slots.
Storage pressure holds
launches with `queue_storage_headroom` or `batch_storage_headroom` while ready
coding stays in the buffer. Atomic size checks remain authoritative.
Exhaustion is an explicit hold, not eviction or permission to reset cumulative
history. A fixed storage refusal before publication returns a sanitized rejected
reason and no dispatch permission; ambiguous failures still require reconciliation.
No database service
or third-party Python queue package is needed. Invalid graphs, duplicate IDs,
missing predecessors and cycles reject the proposed revision while preserving
the prior valid state and independent running work.

The owner stores repeated cycle catalog, action and acceptance-unit rows with
bounded references to earlier literal rows in the same field. This preserves
every logical receipt and result; it never evicts history. References are private
storage syntax, not request inputs. The decoder rejects forward references,
chains, malformed targets and excessive expansion; returned dictionaries remain
independent. This row encoding remains internal to the current snapshot and
does not itself archive history. After row encoding, snapshots of at least 1 MiB
use one closed zlib/Base64 frame when smaller; otherwise they retain row JSON.
The decoder accepts only strict canonical Base64, one complete zlib stream and
canonical inner JSON. It rejects extra fields, trailing or concatenated streams,
recursive frames and malformed data. Decompression stops at the 32-MiB logical
bound before row expansion, which independently enforces that same bound. Small
and incompressible snapshots keep the same storage semantics and limits.

Status and exact request replay never normalize or rewrite an older literal
snapshot. Its canonical encoded byte count may be smaller than its current file;
the protected reader still enforces the actual 4-MiB file limit. The next
successful ordinary owner mutation writes the canonical encoding under existing
locks and revocation checks. Raw sealed-source hashes remain bound to the actual
source bytes. Install the compatible reader/writer before this transition; older
readers fail closed. Do not mix writers, manually rewrite state or discard
history to roll back. Reconcile any uncertain mutation through its exact receipt.

### Immutable history and bounded current projection

When cumulative history approaches the existing limits, the same private
`queue-apply` owner accepts `archive` with exactly `source_sha256`, `evidence_ref`
and `evidence_sha256`. Bind `source_sha256` to the actual current queue-file
bytes, refresh the complete roster, settle all held attempts and establish that
every observed worker is quiescent. Archival is maintenance, never permission
to dispatch. It preserves the global revision and all attempt/replan history.

One operation moves at most the next 512 receipt revisions and 64 eligible
accepted or retired tasks. Failed/cancelled tasks, unresolved planner owners,
and tasks needed by current execution receipts remain current. Dependencies
move before dependents; compact direct prerequisite witnesses give credit only
to accepted output. A retired prerequisite never becomes ready credit.
The current limit remains 8,192 merged receipts and 1,024 full tasks plus
dependency witnesses, with the same 4-MiB physical and 32-MiB logical limits.
If neither occupancy decreases, `archive_no_reclaim` is a fixed prepublication
refusal. Resolve real obligations; do not raise caps, discard history or reset
the queue.

The sole mutable head is still the session queue. Immutable segments live under
the same private workspace bucket at
`implement-queue-archives/<family-id>/segments/<segment-id>/`. They contain the
exact predecessor bytes, canonical original records, three digest-bound radix
indexes and a checkpoint descriptor. Objects are private regular files with no
links; larger records use bounded digest-bound chunks. Request/token membership
reads at most 66 index nodes; task membership reads at most 162. Insertion checks
the same inherited parent-edge prefixes and depth bounds before consuming an
existing node, including when splitting compressed paths. Missing or
corrupt nodes are unavailable evidence, never proof an identity is unused.
Ordinary operations neither enumerate segments nor walk checkpoint history.
Dependency verification reads the authenticated task and its exact predecessor
reference/hash, without reading every raw snapshot. Publication verifies its
new predecessor; explicit recovery/audit verifies each raw snapshot it consumes.
The per-operation raw-object cache is capped at 4 MiB and excludes predecessor
and chunk bytes. Required task records are processed one at a time. Corrupt or
missing task/index objects still refuse; snapshots remain retained.

The version-2 head contains `history`, `carry` and `dependencies`. Its merged
receipt accessor preserves required original receipts plus the contiguous
unarchived suffix: claim/native witnesses, retained planner deliveries and
decisions, every open cycle, recent close/ack pairs, current roster/catalog,
and every receipt since a current-generation open cycle. Every action starts
from the latest complete close map; only later submissions add blockers.
Resolved historical blockers must not reappear. No receipt or action field is
rewritten. Suffix task references keep their tasks current.

`history.checkpoint` references the new descriptor. Its `previous_checkpoint`
references the old descriptor. At publication, its projected digest hashes the
candidate with exactly `history.checkpoint` set to null. Later mutations retain
the checkpoint and roots without comparing evolved state to the cutover digest.
Files and directories are flushed before the owner rechecks generation,
revocation and the exact raw predecessor, then atomically replaces one head.
Before-replacement failure leaves the old head and inert staged objects.
After-replacement uncertainty requires exact receipt reconciliation; no automatic
rollback or empty-state repair is allowed. Filesystem interruption tests do not
establish physical power-loss durability.

Historical request replay occurs before new-operation and pending-token checks
and always denies dispatch. Changed replay is refused. Identical historical
task insertion is a no-op; changed identity, reused attempt tokens and plan
insertion collisions are refused. Sealed takeover binds exact predecessor bytes
and retains the shared family roots and budgets without copying or scanning
history. Old-session cleanup must retain those shared archive objects.

Mutations use a stable separate lock, bounded validation and revision checks,
with atomic replacement. Generation and queue lock acquisition share one
one-second monotonic wait window, allowing short observer snapshots to finish.
The window is not a command execution timeout or a guarantee against scheduling
delays. Persistent contention returns the existing prepublication `queue_busy`
refusal. Acquisition never skips current generation, revocation, revision or
admission checks. Other lock users remain nonblocking; native invalidation
remains independent of these locks. Never hold the lock across native tools, model calls,
waits or external operations. Lifecycle revocation remains independent of the
ordinary locks. A raced publication may be retained but unconfirmed; reread and
reconcile it rather than rolling back or assuming no dispatch occurred.
Observers release the queue lock after capturing their snapshot and calculate
the advisory summary outside that lock. A summary describes its captured
revision; it neither reserves work nor exempts a later mutation from checking
the current revision, generation and admission conditions.

## Request and status contract

Every request has exactly `request_id`, `operation` and `payload`.
`request_id` is a new 32-character lowercase hexadecimal ID for one logical
operation. Preserve it and the exact body when reconciling an uncertain reply.
The CLI supplies the expected numeric revision; it is not a request-body field.

| Operation | Exact payload fields | Effect and boundary |
| --- | --- | --- |
| `put` | `objective_sha256`, `plan_sha256`, `prior_queue`, `tasks`, optional `objective_contract_sha256` | Initialize or refill references. Freeze the objective scope binding on the first put. Existing task specs must match and omitted tasks remain. |
| `reconcile` | `observation_id`, `observed_at`, `complete`, `base_id`, `resources_ready`, `workers` | Record one complete current roster; use a new observation ID and fresh resource evidence. |
| `observe-native-capacity` | `roster_observation_id`, `observed_at`, `complete`, `limit_total`, `lead_id`, `open_ids`, `evidence_ref`, `evidence_sha256` | Record native capacity tied to the exact current roster, epoch and generation; incomplete evidence replaces prior capacity with unknown. |
| `claim` | `task_id`, `worker_id` | Atomically reserve the pool, native target and conflicts; planning requires an existing exact-task `assign-planner` receipt. Null means spawn, a named identity means reuse. Returns `token` and `target_worker_id`; actual worker stays unbound until `bind`. |
| `bind` | `task_id`, `token`, `worker_id` | Attach the actual native identity to that exact outstanding attempt. |
| `settle` | `task_id`, `token`, `outcome`, `evidence_ref`, `evidence_sha256`, `quiescence_ref`, `unlaunched` | Settle as `proposed`, `failed` or `cancelled` only after current quiescence evidence. |
| `accept` | `task_id`, `base_id`, `evidence_ref`, `evidence_sha256` | Accept a proposed result only against current base and pinned dependencies; the lead still verifies the evidence. |
| `retire` | `task_id`, `evidence_ref`, `evidence_sha256` | Retire a superseded proposed task of any valid kind, or queued task with zero attempts. Assigned proposed planners require actual submission and reject/correct decision first; any undecided submission prevents retirement. Require active current ownership, revision and a fresh complete roster; preserve history and output, with no acceptance or launch credit. |
| `retry` | `task_id`, `reason_ref` | Requeue a proposed, failed or cancelled task while preserving its spec, attempts and budget. Accepted and retired tasks are terminal. |
| `replan` | `task_id`, `reason_ref`, `spec` | Revise a queued, proposed, failed or cancelled task; preserve its ID, kind, contract and attempt limit. Retain earlier attempts and revision evidence; reject accepted or retired tasks. |
| `seal` | `handoff_ref` | Irreversibly seal after a fresh all-quiescent roster and no unresolved attempt. |
| `adopt` | `source_session`, `source_revision`, `source_sha256`, `ownership_ref` | Read an exact protected sealed predecessor into an absent destination after normal task transfer. |

Each task spec has exactly `id`, `kind`, `contract_ref`, `contract_sha256`,
`base_id`, `inputs_sha256`, `depends_on`, `read_keys`, `write_keys`, `lane`,
`priority`, `hold` and `attempt_limit`. Kind is `coding`, `review` or `planning`;
priority is an integer from 0 through 100. Hold is `null` or a short reason label.
Attempt limit is `null` when no original policy budget exists, otherwise that
existing positive limit; do not invent one. Base IDs are 40- or 64-character
lowercase hexadecimal identities; SHA-256 fields use 64 characters. References
are bounded identifiers or relative references, never arbitrary URLs or raw text.
The spec stays unchanged: `execution_mode` and readiness are derived summary
values, not new stored fields. Declare serial work through `write_keys` as above.

Dependency IDs are explicit. Read/write keys and lane use
`namespace:canonical/path`; resolve physical and symlink aliases before naming
keys. Matching is conservatively case-insensitive and hierarchical. Independent
readers still need distinct lane identities. A contract change needs a distinct
accepted task identity rather than silently rewriting old acceptance.

For planning, open the cycle with its frozen backlog, then assign the exact
task to an eligible area and units before `claim`. Missing assignment is reported
as `planner_assignment_required` in the launch projection and excludes the task
from dispatchable work. When other admission gates allow the claim, the CLI
rejects it before publication with the
fixed `task_not_ready` reason; no attempt, revision or receipt is added. A receipt
for another task cannot satisfy this prerequisite. Correct assignment still
requires all existing area exclusivity, resource, native capacity, conflict and
attempt-budget checks. Coding and review tasks do not require planner assignment.
An occupied area returns the fixed prepublication `planning_area_assigned`
rejection. A proposed plan or an accepted plan with missing delivery can still
own its area after its worker stops. Resolve that exact plan through submission,
acceptance and decision before assigning another planner. The refusal preserves
queue and request bytes, adds no receipt and grants no dispatch permission.
Unknown failures or the same error during or after publication remain
unconfirmed and require receipt/status reconciliation.
Preserve historical attempts and receipts. Reconcile and settle any old
unassigned attempt, use the existing retry/replan owner as appropriate, then
assign the queued task before its next claim; never reset history or budgets.
An exact replay of a historical claim remains read-only and nonauthorizing.

Use `retire` only for a genuinely superseded task of any valid kind in `proposed`
or in `queued` with zero attempts. A queued hold does not prevent retirement;
reserved or running work, queued retries and accepted tasks are ineligible.
An unassigned planning proposal may retire directly with pinned supersession
evidence. Do not invent assignment, submission or acceptance receipts. An assigned
proposed planner must first submit its actual result and receive `reject` or
`correct` through `decide-plan`; ordinary task acceptance is not required for
those decisions. Any undecided submission for that task, including an older
attempt, prevents retirement. Retired planners release their planning area.
Proposed retirement includes stale-base proposals and exhausted attempt budgets. A real
revalidation attempt remains available for base-only drift when its original
budget permits. Retirement sets the task state to `retired`; its task result has
exactly the decision's `evidence_ref`, `evidence_sha256` and the original proposed
`output_sha256`; for never-started queued work, `output_sha256` is null. Do not
invent an output digest or worker attempt. The full spec, attempts and their original results, replans and
prior receipts remain unchanged. The normal receipt journal records this decision;
exact replay remains read-only. Fresh roster evidence is required even though
retirement grants no dispatch permission. It may consume existing cleanup reserves
but never exceed the queue's hard storage bounds.
After recording retirement, keep readers and writers that support the selected
terminal shapes; rolling back to a reader that rejects them is unsupported.

A retired task cannot launch, retry, replan or satisfy a dependency. Retirement
does not accept output or complete product scope. Planning keeps its existing
`decide-plan` owner. Never invent a launch, accept obsolete output, park a held
replan as a terminal substitute, or use a new task identity to reset cumulative
policy budgets, hide failure or replace incomplete accepted scope. Replacement
work needs its own genuine contract and retains applicable cumulative issue
budgets. This private operation adds no general cancellation or graph rewrite.

A roster has `complete: true`, boolean `resources_ready`, and `workers` entries
with exactly `id` and `state`. State is `active`, `quiescent` or `unknown` and
covers each worker's descendants and owned jobs. `observation_id` is a fresh
32-character lowercase hexadecimal ID. Sample Python `time.monotonic()` on the
same execution host with the native observation for `observed_at`; it is not a
UTC timestamp. Do not use a fixed example number or a remote clock. Freshness
must be between zero and sixty elapsed seconds at admission. Observations cannot
regress or predate the current heartbeat start or recovery boundary. Before settlement, refresh the
roster after the worker and its jobs complete; a still-fresh observation from
before claim or first bind cannot prove that attempt quiescent. On generation
recovery, preserve original attempt clocks, reconcile its current-generation
boundary, then obtain a later observation before settlement. Inactive recovery
uses the current revocation epoch and its own fresh boundary without starting
the heartbeat; its initial reconciliation may need a second observation before
settlement or sealing. Preserve all original attempt clocks.

Native-capacity observation is a new receipt-journal operation, not a change to
stored task, attempt or roster shapes. `complete: true` requires a positive exact
integer `limit_total` at most 257 (a storage bound, not the configured pool limit),
a `lead_id`, and unique complete `open_ids`
including the lead and all occupants in the observed ceiling scope. An explicitly
incomplete observation uses `complete: false` and null `limit_total`, `lead_id`
and `open_ids`. Supply pinned evidence in either case. Both native and roster
observations must be within sixty seconds, after the current context boundary,
and tied to the same current roster ID, epoch and generation. Reject time
regression within that context. Refresh capacity after each new roster rather
than reusing evidence associated with the old observation.

An unbound reservation may settle only as failed/cancelled with `unlaunched:
true`, a fresh entirely quiescent roster and explicit reconciliation evidence.
For a bound worker, use `unlaunched: false` and prove that exact worker's full
quiescence. These fields are lead attestations, not independent observation by
Python. An ambiguous native start is never automatically assumed unlaunched.

A replayed request returns `replayed: true` and `dispatch_allowed: false` even
when the original operation was a successful claim. It preserves state; it is
not a second dispatch instruction. An existing inactive queue may also return
that exact recorded receipt, matching request ID, body and original expected
revision. This read-only replay performs no state write, creation, admission or
launch; it may recover a lost token but never permits a new non-recovery mutation.
Reconcile the original result and native
activity before any further call. Never substitute a new request ID to bypass
an unresolved reservation. After an uncertain publication, reread actual status
and reconcile the exact request and attempt rather than guessing a revision.
Validate the bounded request header and stored state before replay, then allow
an exact recorded historical receipt before validating today's payload shape.
This keeps old receipts readable without a legacy claim mode: every new claim
requires `worker_id`. Never reset the queue or discard history for this update.

Status is `absent`, `current`, `reconciliation_required`, `sealed` or
`unavailable`. A valid current summary includes `counts` for tasks, eligible work,
`planned_coding`, `ready_coding`, `dispatchable_coding` and target; `state_counts`;
buffer `ready_ids`, compatible coding-batch `dispatchable_ids` and all-kind
`eligible_ids`; `blocked_reasons`; `capacity_used`; `worker_limit`; and
`admission_ready`. Eligible IDs satisfy individual prerequisite/conflict checks
before global resource, uncertainty and capacity gates; they are not a launch
grant. A task outside the selected batch may still be individually
claimable; every atomic claim rechecks its actual conditions.

`dispatchable_all_ids` is the single all-kind compatible batch; `dispatchable_ids`
is its coding subset and `dispatchable_by_pool` groups that same membership.
`dispatchable_targets` supplies bounded `{task_id, worker_id}` pairs, with null
for spawn or an exact reusable handle. These are observations, not reservations.
`counts.dispatchable_total`, `counts.dispatchable_planning` and
`counts.dispatchable_implementation` retain the corresponding full counts.
The new bounded views retain `dispatchable_all_ids_truncated` and
`dispatchable_targets_truncated` alongside their full counts and existing flags.

`pools.planning` and `pools.implementation` expose `active`, `charged` and `limit`.
Summary totals include `lead_count: 1`, `total_limit: 21`, `total_active` and
`total_charged`. Existing `capacity_used` is managed charged work and `worker_limit`
is twenty; neither includes the lead. `native_capacity` exposes `limit_total`,
`open_count`, `charged`, `spawn_headroom`, `reusable_handles` (a count) and
`overcommitted`. Preserve unknown/null observations rather than guessing zero.
Native open-slot usage and charged managed obligations describe different facts.
A worker bound before its first roster observation can disappear from a complete
roster. Its unresolved attempt keeps its charge, makes active totals unknown and
holds new claims until the worker is accounted for.

Bounded ordered `tasks` details cover queued tasks and contain `id`, `kind`, `pool`,
`execution_mode`, `ready`, `dispatchable`, `target_worker_id`, `readiness_reason`, `launch_reason`,
`waiting_for` and `conflicting_tasks`. The last two list unaccepted predecessors
and conflicting held tasks. Each list is limited to 32 entries, with explicit
truncation; the outer task list uses `tasks_truncated`. ID views expose
`ready_ids_truncated`,
`eligible_ids_truncated`, `dispatchable_ids_truncated` and the existing aggregate
`ids_truncated`. Task details retain `waiting_for_count`/`waiting_for_truncated`
and `conflicting_tasks_count`/`conflicting_tasks_truncated` beside their bounded
lists. Counts remain exact. For every kind, `dispatchable` means membership in
the same selected compatible batch. It never authorizes a launch.
Return no contract references, prompts, tokens, input contents or arbitrary errors.
Summary derivation never mutates queue inputs or history. Readiness, dispatchability
and `shortfall` are unknown for stale, absent, sealed or unavailable state.
Use unknown in requested diagnostics. Current ready counts do not imply a free
worker slot or current host admission.
When the managed roster is fresh but native-capacity evidence is missing or
stale, intrinsic `ready_coding` and `shortfall` stay known while new launches are
blocked. Show those actual ready values and label native capacity unknown;
do not turn a launch-only uncertainty into a fabricated empty or unknown buffer.

In addition to the task/byte bounds, storage retains at most 8,192 operation
receipts, 64 attempts per task and 128 replan records. These are storage bounds,
not replenishable retry allowances. The owner reserves receipt/byte headroom for
settlement and handoff before admitting new work. Exhaustion never evicts history
or makes an uncertain task eligible again.

## Lead coordination cycle

1. Verify task ownership, the current heartbeat generation, queue revision and
   current accepted plan/base. Consult the checkpoint's prior queue reference
   before initialization; a new session's absent queue does not prove no prior
   work. Use the exact sealed handoff below when taking over.
2. Reconcile the complete fresh native roster and actual owned jobs. Preserve
   every unresolved reservation and cumulative attempt. Refresh GCM resource
   admission, then record matching native capacity and complete open identities;
   report incomplete observations rather than guessing capacity.
3. Scan remaining accepted work beyond the current slice and refill task references
   toward ten genuinely ready coding tasks, including prepared serial work.
   When short, name and do or queue the concrete planning, missing-contract or
   dependency-unblocking action; do not merely report the deficit. Record planned
   dependency chains without calling them ready. Preserve active and accepted
   identities, prior failures and attempts; never erase a real prerequisite.
4. Atomically reserve an eligible task, its pool slot, exact spawn/reuse target
   and conflict claims
   **before** native spawn or follow-up. Release the store lock, use the supported
   native tool, then bind the returned worker identity to that exact attempt.
   A named target must match that bind; reserve a reusable handle only once.
   A lost acknowledgment remains reserved; never immediately send again.
5. Inspect results and obtain a new complete roster after all owned jobs and
   descendants finish, strictly after the attempt's claim/bind or recovery
   boundary, before settling it. A proposed result can release its worker for unrelated
   work, but dependent tasks wait for separate lead acceptance at the current
   proof boundary. A completed turn alone establishes neither transition.
6. Reconcile base drift and serial integration through the existing workflow.
   Accept only current evidence. Retries, steering, cancellation and restart
   preserve attempts, failed results, holds and budgets; lease expiry never
   proves quiescence or authorizes redispatch.
7. Refill again at start/resume, steering, incoming results, completed review or
   integration, changed dependencies/resources and before waiting or lengthy
   lead work. Prefer useful work over an artificial batch barrier. When nothing
   fits, distinguish the ready buffer from launch blockers, take the concrete
   unblocking action that can proceed, or use a bounded wait; do not busy-poll.

Tool-event coordination notices supplement this loop between periodic reports.
They are advisory observations, not dispatch receipts. Refresh stale native and
resource evidence, settle returned work, decide existing plans and publish usable
contracts before repeating planning for that area or doing lengthy unrelated
lead work. A failed cycle remains recordable but does not clear current
coordination debt. Respect useful finite backlog and actual admission limits.

When the ready buffer is short, `unblock` notices keep queued coding holds,
retired prerequisites and eligible areas covered only by carried blockers
visible. These are lead revisit actions, distinct from planner assignments.
Active or undecided planning already covers its area. Inspect the actual missing
input and successor before resolving a blocker or retiring an obsolete contract;
the notice cannot clear a hold or grant dependency credit. The existing fresh
observation, bounded fair selection and deduplication rules still apply.

A carried `plan:<area>` blocker owned by `lead` must not permanently suppress
useful planning preparation. After uncovered unblocked areas, spare admitted
planning slots surface `prepare-unblock-plan` advice for uncovered lead-owned
areas. Assess a distinct publication draft, exact input/generator closure or
acceptance-evidence packet; do not repeat an already completed contract. If
useful, reserve and dispatch that bounded assignment through the ordinary queue.
Otherwise keep the actual external input or serial dependency explicit and take
the next authorized lead action. This advice changes no hold, dependency,
acceptance, queue state or authority. Active and undecided areas remain covered;
external-owner blockers remain revisit-only. Pool, native, resource, storage and
serial limits still govern preparation. The lead owns final canonical decisions.

The same thirty-minute heartbeat requests queue refill, dispatch review and one
eight-field progress report from current observations. Ordinary coordination
events need not wait for it. **Work this interval** leads with confirmed coding
starts and accepted coding results since the previous report. Use existing
binding and acceptance receipts across that interval, even if the buffer has
drained. Keep planned, prepared and dispatchable counts for internal decisions
and explicit queue diagnostics. See the [progress rules](implementation-loop.md#lightweight-progress).
Listed task IDs carry `[parallel]` or `[serial]`. Queue counts are not
completed product units and do not change their percentage meaning.
The hook's bounded summary is observational; it cannot infer acceptance or launch
workers. An unavailable summary must not become a fabricated zero.

## Release paused work

After verifying ownership, treat `continue`, `--continue` and a completed
`--continue --takeover` as the user's instruction to release the pause. Do not
ask again. Resume the whole accepted objective, including unfinished work
outside the current queue. Apply the same decisions when working without the
Codex helper.

1. **Release the pause.** Open the [resume cycle](#typed-orchestration-cycles)
   with `trigger=resume` after explicit continuation. A normal pause stops
   dispatch globally. Leave existing task reasons intact. Reserve the exact
   task hold `pause` for work waiting only for the user's continuation. The
   queue clears that label on queued tasks, records the previous spec digest
   and `resume/<request_id>` in replan history, and invalidates old capacity
   observations. A full replan history keeps that item held. Report the
   exhausted bound and continue other work. Starting a timer, opening another
   kind of cycle, reading status or replaying a receipt releases nothing.
2. **Reconcile and act.** Observe workers, jobs, capacity and resources again.
   Check the complete queue, including entries beyond a truncated status
   sample. Dispatch compatible ready work through normal claims. A resume
   receipt never authorizes a launch. Preserve attempts, budgets, uncertain
   effects, explicit prohibitions and scope.
3. **Resolve remaining holds individually.** In private task details, `hold`
   gives the recorded reason. `prerequisite_reason` shows the first independent
   base, budget or dependency check. A null value cannot verify the inputs
   or grant permission. Check each reason against current evidence even if
   the ready target is full. Never infer release from an approximate label.
   For a satisfied hold, verify the original contract and current inputs,
   then use `replan` with that task ID, the evidence reference as `reason_ref`
   and the same spec with `hold: null`. Check the receipt, refresh readiness
   and dispatch. Reconcile uncertain writes before retrying. Never revive a
   terminal result or remove a dependency to make a task appear ready.
4. **Work the missing step.** For lead-owned publication, input binding or
   acceptance, do the work now or delegate independent preparation. When a
   prerequisite was retired, locate its verified successor and check that
   it supplies the same contract before replanning. Split independently
   testable local work from installed, signed or live proof. Keep the latter
   open. For a genuine external blocker, record the missing input, owner,
   next action and revisit condition. Continue through other accepted areas
   before concluding there is no authorized work left.

## Interruption and sealed handoff

Pause, cancel or checkpoint stops new dispatch. While a generation remains active,
settle only attempts with verified complete quiescence before stopping the
heartbeat. An ordinary same-session checkpoint leaves the queue unsealed so that
authorized continuation can resume it. A new heartbeat generation retains all
obligations and requires fresh roster reconciliation.

If a later handoff finds the heartbeat already inactive, the same current native
primary may finalize its existing queue without rearming. Use the observed
stored generation and current revocation epoch with the same protected entry,
request and revision checks. Only `reconcile`, late-handle `bind`, `settle` and
`seal` may mutate state. Preserve generation-then-queue lock order and epoch
checks before and after publication. New `put`, `claim`, `retry`, `replan`,
`adopt` and `accept` mutations remain refused, as does absent-queue recovery.
An exact recorded-request receipt may replay read-only as described above.
This is cleanup authority, not continuation or native dispatch authority.

Reconcile first under the current revocation epoch, preserving every attempt and
budget. Obtain a complete fresh roster strictly after the recovery boundary and
relevant claim or first binding; the initial reconciliation may establish that
boundary and require a second observation. Prove all affected workers, descendants
and owned jobs quiescent before settlement or sealing. A new revocation makes the
observation stale and requires reconciliation again. Do not manufacture a roster
or infer quiescence from an idle source.

For explicit cross-session takeover, stop new dispatch, quiesce every worker and
owned job, settle all attempts, and obtain a fresh complete all-quiescent roster.
The original primary seals the queue irreversibly before stopping an active
heartbeat, or uses the inactive recovery path after an earlier checkpoint.
A sealed source rejects every later mutation. Record its source
session, revision and raw SHA-256 with the normal requester-bound release.

After the normal Implement ownership transfer, the new primary may adopt that
exact sealed snapshot through protected storage into an absent destination queue.
Preserve task, result, attempt, objective, plan and budget history plus source
lineage; bind the new owner and clear old roster observations. Require current
reconciliation before claiming. This does not supply global cross-session
discovery, uniqueness enforcement or forced takeover authority.

Native/user interruption remains immediate and never waits for queue locks or
sealing. An interrupted unsealed source or unresolved prior ownership holds new
managed admission pending its normal owner's reconciliation. Do not rearm merely
to finish bookkeeping, initialize an empty replacement, erase attempts or treat
elapsed time as release evidence.

## Failure and evidence boundaries

Malformed, unreadable, exhausted or unavailable queue state holds new managed
launches while ongoing safe work and communication continue. Preserve evidence;
do not create fallback state, silently evict records or bypass admission. Status
is read-only and creates nothing. Claude queue and heartbeat activation remain
unsupported; ordinary lead work can continue without queue-enforcement claims.

Keep source invariant tests, installed parity, native trust/loading, actual hook
delivery, queue admission, native dispatch, quiescent results and accepted product
success distinct. Observe a bounded real reserve/dispatch/bind/reconcile cycle
before claiming queue-managed native use. Neither fixtures nor that cycle prove
throughput improvement, unattended continuation or global native enforcement.

The selected implementation uses [Python graphlib](https://docs.python.org/3.12/library/graphlib.html)
for graph checks with explicit acceptance semantics, plus the existing protected
file owner. [File locking](https://docs.python.org/3.12/library/fcntl.html) and
[atomic replacement/fsync](https://docs.python.org/3.12/library/os.html#os.replace)
serve different purposes: replacement alone is not a transaction. SQLite is a
valid embedded alternative if the bounded state model later outgrows this owner,
but a second store or service is not part of this workflow.

## Typed orchestration cycles

Use the same `queue-apply` request envelope and journal. Each mutation has a
fresh request ID and exact expected revision; an exact duplicate returns its
old receipt without a new dispatch grant. Existing records remain intact.

1. `open-cycle`: provide `trigger` (`start`, `resume`, `result`, `dependency`,
   `resource`, `heartbeat`, or `before-wait`), `heartbeat_token` (only for a
   heartbeat), `backlog_ref`, `backlog_sha256`, `eligible_areas`, and
   `unit_catalog`. The catalog contains stable `{id, definition_sha256}` records
   for the complete accepted scope, including unassessed units. Preserve it
   across cycles; changed accepted scope needs a deliberate new queue/handoff
   through the existing owner, never silent denominator edits. Only one cycle
   may be open in the current generation. Keep abandoned old cycles as evidence.
   Supply `criterion_catalog` to map each reviewed criterion and definition
   digest to its frozen unit. Follow the
   [reviewed resume procedure](task-dispatch-loop.md#bind-criteria-and-dispatch)
   when definitions or source coverage change.
2. Reconcile the native roster, capacity and host resources after opening.
   Process completed work and necessary reviews before assigning more work.
   Native completion alone never accepts dependencies.
3. Put bounded planning task references, then `assign-planner` with `task_id`,
   `area_id`, `unit_ids`, `evidence_ref`, and `evidence_sha256`. Assign distinct
   eligible backlog areas, up to four actual planners. Frozen acceptance units
   must cover every assignment. Read the accepted backlog beyond the current
   slice. A short buffer prioritizes assigned planners in the compatible batch;
   actual claims cannot consume their needed last slot. Healthy work continues.
4. Reserve/dispatch/bind planning through normal admission. After fresh worker
   quiescence and settlement, `submit-plan` records `task_id`, the attempt
   `token`, `contracts`, and `blockers`. Supply one to three contracts, or at
   least one specific blocker. A contract contains the ordinary immutable
   `spec`, `acceptance_ref`, `verification_ref`, `frozen_inputs_ref`,
   `owned_paths`, and `unit_ids`. For a criterion-backed cycle include
   `criterion_ids` drawn from those units. The contract digest pins its reviewed content;
   the lead checks semantic completeness and conflict coverage. Mode derives
   from the existing serial declaration. Proposals never count as ready.
   Return every closed packet through `contracts`, including dependency-waiting
   coding work. A missing execution lane is lead preparation at dispatch, not an
   unresolved design choice. Preserve frozen input and ownership boundaries when
   preparing it. Reserve blocker-only proposals for actual missing decisions or
   inputs; do not repeatedly plan a packet that is already complete.
   Submit the proposal before ordinary acceptance of that planning attempt.
   New planning acceptance requires a submission for the exact latest attempt.
   If an earlier acceptance already exists without a submission, use the same
   `submit-plan` operation with that accepted task's latest proposed attempt.
   Its accepted output digest must equal the settled evidence digest; all
   assignment, token, contract and storage checks still apply. This records
   only the missing proposal and its receipt, preserving acceptance, attempts,
   assignments, budgets and earlier receipts. It grants no enqueue or dispatch
   authority. Missing submissions remain visible coordination debt and retain
   their planning area until delivered or explicitly disposed of.
5. At the next coordination opportunity, `decide-plan` names `proposal_id`,
   `decision` (`accept`, `reject`, or `correct`) and pinned evidence. Acceptance
   first requires explicit ordinary acceptance of the current planning attempt;
   the decision then queues the whole contract batch atomically, checking base,
   identities and dependencies. Rejection queues nothing. Correction remains a
   visible obligation and uses normal retry/replan with preserved budgets.
6. Dispatch compatible implementation work immediately; ten ready tasks is a
   refill target, not a prerequisite. Reserve, call the native tool, bind its
   returned identity, and reconcile before accepting completion. Repeat useful
   planning and dispatch on events without waiting for the timer.
7. `close-cycle` names the opening `cycle_id`, `report_ref`, `report_sha256`,
   `actions`, `resolved`, and `units`. The journal derives revision bounds,
   reconciliations, decisions, assignments, accepted task IDs and native
   reservation/binding joins. The report retains its timestamp and eight fields.
   Each unit contains its frozen `id` and `definition_sha256`, current `status`
   (`complete`, `partial`, `blocked`, `not-started`, `unassessed`), and pinned
   evidence. These are lead evidence attestations, not machine proof of product
   completion. Status provides distinct counts and changes since the prior
   report; task throughput remains separate. A criterion-backed assessment
   also supplies `criterion_coverage` for every catalog entry. Record externally
   held tasks through the [criterion dispositions](task-dispatch-loop.md#bind-criteria-and-dispatch).
8. For a heartbeat, pass the **close receipt request ID** to `review-ack
   --cycle-id`. It must match the pending token, current generation and current
   queue revision. Bare dispatched/none acknowledgments are rejected. Exact
   repeats are read-only; old historical acknowledgments remain readable.

Every action has `id`, `cause`, `owner`, `next_action_ref`, `revisit_ref`,
`evidence_ref`, and `evidence_sha256`. Allowed causes are `planning_underway`,
`dependency`, `capacity`, `resources`, `storage`, `backlog_exhausted`, `scope_review`, `criterion_work`,
`acceptance_overdue`, `unknown`, `orchestration_failure`, and
`correction_required`. IDs are bounded to 160 characters so prefixed task IDs
remain representable. Resolutions contain `id` plus pinned evidence.

Count both lists before submitting a cycle: at most **128 actions** and **128
resolutions** are allowed. Keep stable action IDs across reports. Resolve completed
obligations with evidence. Consolidate genuinely duplicate tracking only when
explicit old-ID resolutions pin the mapping to successor actions that retain every
unfinished requirement. The lead verifies that semantic correspondence; the helper
checks IDs and evidence structure. Never truncate the lists, silently drop debt,
reset history or increase the limits to fit a request. Genuine unresolved overflow
requires a separate design decision.

An oversized action list rejected by the pure transition returns the fixed reason
`action_limit_exceeded`, with `dispatch_allowed: false`. No queue publication,
revision change or receipt occurs, and the request remains unchanged. Preserve the
rejected request and construct any correction under a fresh request ID. Unknown
errors, or the same error during or after publication, remain unconfirmed: inspect
the exact receipt and current state before retrying. Exact replay grants no new
dispatch authority.

The fixed prepublication `cycle_reconciliation_missing` refusal means there is
no roster reconciliation receipt after `open-cycle`, or the current roster's
`observed_at` is earlier than the opening time. A later receipt carrying an old
observation still fails. Obtain fresh actual worker and resource observations
and reconcile them after opening the cycle; never rewrite an old observation's
timestamp to satisfy the guard. The refusal publishes no queue state, revision
or receipt, leaves the request unchanged, and grants no dispatch permission.
After satisfying the observation requirement, the unchanged close request may
be submitted with the current revision. Unknown or contaminated messages and
the same error during or after publication remain unconfirmed; reconcile the
exact receipt and current state before retrying those operations.

A short buffer requires `refill`. Planning underway requires a bound planner
observed active; queued, held or uncertain starts are not underway. Remaining
eligible areas must use available planning slots or have individual
`plan:<area-id>` actions with cause `dependency`, `acceptance_overdue`,
`correction_required`, `unknown` or `orchestration_failure`. Each action pins the
actual area's missing input or uncertainty, owner, next action and revisit
condition; a generic capacity claim or another area's planner is insufficient.
The lead verifies those semantic claims; the helper only checks their structure.
This coverage check applies whenever the coding buffer is short, including when
historical acceptance is overdue. It does not require filler or more than four
planners. Full planning/managed/native capacity, unavailable or uncertain native
observations, host-resource refusal, storage pressure and a held whole-pool serial
task preserve their existing admission limits. Reusable quiescent handles count
as available capacity even when no new native slot remains. An explicit `refill`
with `orchestration_failure` may close to retain honest failure evidence; it is
never successful qualification and grants no dispatch authority.

Other resource/dependency/capacity causes require matching observations. Full
exhaustion requires no eligible area and [whole-scope criterion coverage](task-dispatch-loop.md).
Use `scope_review` during initial inventory with no assessed areas. Use
`criterion_work` for a refill obligation backed by current task, plan or lead
dispositions. The orchestration summary reports the count in each disposition
under `criterion_coverage`. Remaining dispatchable work needs
`dispatch` with `orchestration_failure`; unexplained inactivity cannot close.
In particular, `refill` with `dependency` requires an actual queued task with an
unaccepted dependency. A general intention to do later work is insufficient;
the fixed refusal is `dependency_shortfall_unobserved`. Preserve a rejected
request, inspect the current queue and prepare a correction with a fresh request
ID. For an unconfirmed response, inspect the exact receipt and current status
before deciding whether any retry is needed; an uncertain reply is not rejection.
Proposed tasks need `accept:<task-id>` with `acceptance_overdue`; a rejected or
corrected current planning result is no longer pending acceptance. A retired
result no longer has undecided-result debt, but every previously carried
acceptance, proposal, correction or blocker action still needs explicit evidenced
resolution. Unrelated pending results remain visible. Coordination recommends
`review-retirement` for an unassigned proposed planner instead of the unavailable
`submit-plan`. This is an advisory review, not a new queue operation or permission
to retire useful work: the lead must establish genuine supersession first.
An accepted planning result missing its submission needs `submit:<task-id>`
with a concrete delivery blocker. Its cause cannot be `acceptance_overdue`:
the output is accepted, but the proposal remains undelivered.
This delivery obligation belongs to an existing `assign-planner` record.
Historical accepted work without that assignment does not acquire a proposal
obligation retroactively; it still cannot submit without a valid assignment.
Other pending results and actions remain obligations. Undecided
proposals need `proposal:<proposal-id>`, and correction decisions need
`correct:<proposal-id>`. Carry every prior action and planner blocker or resolve
it explicitly with evidence. A failed cycle is visible and is not a successful
qualification cycle. No acknowledgment changes those facts.

Pause prevents new cycles and preserves history. Stale or absent queue
observations show unknown ready counts. Storage remains bounded; exhaustion
retains the failed action and cleanup reserves, never evicts history or starts
another store. Frozen source, installation, native activation and sustained
qualification remain separate evidence boundaries.
