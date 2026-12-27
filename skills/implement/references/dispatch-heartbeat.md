# Combined progress and dispatch heartbeat

Read this for explicit Implement start/continue on Codex, a delivered dispatch
reminder, or stopping/checkpointing active work. The heartbeat prompts the sole
lead to review the remaining accepted backlog beyond the current slice, refill
the coding queue and report progress from the same observations. It may attach
bounded planned, ready and dispatchable-now counts and task details, but never
launches workers, infers product completion, changes authority
or substitutes for actual ownership and resource checks.

While [delivering a milestone](milestone-delivery.md), suppress ordinary dispatch
and refill even on a reminder. Only the lead may assign bounded draft review
during preparation. During final delivery suppress all new assignments.
While preparing or delivering, timer notices report status and safety checks
only. They advance the deadline without creating a review token, acknowledging
an earlier one or asking for a refill cycle. Seal the quiescent queue before
disarming. Only a cooperative transfer of an active
task with a sealed predecessor needs receiver startup for ordinary adoption.
Never arm a generation for a suggestion. After a verified milestone release,
acquire ownership and restore the queue
before ordinary continuation starts a fresh heartbeat.

## Activation and host boundary

The default interval is thirty minutes. Honor an explicit natural-language request
for an integer interval from 1–60 minutes for both progress reporting and dispatch
review and queue refill; reject an invalid selection without
silently rounding or clamping it. No public command or flag is added.

Explicit Implement start/continue and standing root-user approval cover the
lead's review of the exact required Implement heartbeat definitions and their
trust/enable actions through supported native controls. Reuse that approval:
perform covered actions without asking for confirmation again or routinely
asking the operator to inspect hook status. This authority covers the required
Implement heartbeat only, not unrelated hooks or broader permissions.

Use the existing scoped installer for the Implement hook bundle, satisfy the
host's reload requirements, and review/trust the exact definitions through
native `/hooks` or another supported native control available to the agent.
Preserve exact-hash review. Never bypass trust, spoof a review or receipt,
manually edit trust/runtime files, or circumvent an inaccessible or denying
native control. Do not assume hot reload or infer activation from installation,
enablement, approval or an active state record; require observed native delivery.

If the required native control is unavailable to the agent, report the factual
capability boundary and continue ordinary coordination-point dispatch reviews.
Do not turn that limitation into repeated operator handoffs or confirmation
requests for actions already covered by approval. Keep installation, trust,
loading and delivery evidence separate. Shared skill guidance remains usable on
Claude, but its heartbeat is unregistered and unsupported: the selected immediate
interruption boundary has not been established there.

One native asynchronous PostToolUse waiter holds the session's timer lock. After
it exits, supported context is delivered at a safe model/tool boundary during
active work. Long operations can delay delivery; an idle conversation is not
woken. The next PostToolUse event can claim the next wait. One waiter consumes
one native async-hook slot, separate from delegated-worker capacity. Do not
promise a hard thirty-minute deadline or unattended continuation. Continue ordinary
coordination-point dispatch between reminders; useful ready work need not wait.

## Private lead procedure

At voluntary Stop the shared Codex arbiter consults the current objective's
bounded queue projection. A stale observation requests reassessment. Repeated
identical unfinished work requests one causal diagnosis, then records the hold
if there is still no progress. Check the user's pause, cancellation, milestone
and actual external prerequisites before admitting new work. The hook reads
the recorded decision. Candidate checks run when the lead closes the cycle.

The existing PostToolUse entry also checks coordination debt before attempting
the periodic timer lock. A changed actionable observation produces one bounded
lead notice and returns promptly for native async delivery. It asks for fresh
reconciliation, result settlement/decisions, contract publication, useful
planning refill or compatible dispatch as appropriate. It never treats stale
observations as idle capacity. A protected identity/epoch/generation-bound
advisory record deduplicates unchanged notices; it grants no workflow authority.
Unsafe or unavailable advisory state cannot disable the reporting timer.
For both snapshot and publication, try the queue lock first. If it is busy,
skip that observation without taking the state lock from the queue holder.
Derive coordination debt without holding either lock between these steps.
Reacquire both locks before deduplication and
discard the observation if its queue snapshot, active epoch/generation, pending
report or deadline changed. Retained-history calculation must not consume the
writer's bounded lock-acquisition window. Claims still validate current state;
an advisory never becomes dispatch authority.
Returned-work debt uses the settlement owner's current-epoch/generation floor:
the quiescent observation must be strictly later than the attempt's dispatch.
Reusing a previously idle handle does not itself establish a returned result.

Notices name at most eight next actions, rotating settlement, decisions,
dispatch and planning. Recent returned work and older debt remain visible.
An unassigned planning proposal gets `review-retirement`, not the unavailable
`submit-plan`. This advisory asks the lead to establish genuine supersession;
it grants no retirement authority. The existing `retire` operation requires
pinned evidence. Assigned proposed planners must submit their actual result and
receive `reject` or `correct` through `decide-plan` before retirement; any
undecided submission prevents it. Never fabricate assignment or acceptance.
Retirement releases area occupancy and result debt without dependency or product
credit. Carried acceptance, proposal, correction and blocker actions still need
explicit evidenced resolution, and unrelated pending plans remain visible.
While the lead is already applying a direct queue transaction, its PostToolUse
event skips the redundant coordination notice and full queue scan. The periodic
timer still runs; the next ordinary tool event checks debt again. No obligation
is cleared by suppressing this redundant notice.

This event-driven check does not change the interval, next deadline, pending
report token, queue or attempts, and adds no separate clock or hook registration.
It never launches agents, accepts work, blocks tools or wakes an idle session.
Recheck current facts before acting on any notice. Process existing results and
publish usable contracts before lengthy unrelated lead work; four planners are
a useful-work target under the existing ceiling, not an unconditional quota.
An undersized buffer also exposes `unblock` debt for queued holds, retired
prerequisites and blocker-only planning areas. Revisit the actual prerequisite
or disposition; this is distinct from assigning another planner and grants no
permission to clear a hold or bypass dependency acceptance.
When admitted planning capacity is spare, uncovered lead-owned area blockers
also surface `prepare-unblock-plan`: assess useful publication, input-closure or
acceptance preparation for a bounded planner assignment. Do not repeat a closed
packet, promote blocked coding or treat the advice as a launch receipt. Preserve
the actual blocker until the lead completes its canonical decision. External
owners and active or undecided planning retain their existing boundaries.
Service planning, dispatch and reporting as independent responsibilities of the
same lead. Keep historical review work visible while allowing independent ready
work to progress; do not drain one category indefinitely before considering the
others. The reporting interval is unchanged by these event-driven reviews.

Resolve the selected native home, current primary-session identity and original
workspace through the existing GCM resolver. Never use a worker's identity or
relocate state to a candidate worktree. Use the exact installed
`implement/assets/hooks/implement_dispatch_heartbeat.py` inside the authenticated
native plugin directly with Python; do not wrap it in
another shell/script or write its state files manually. These are private helper
actions, not public Implement actions:

```text
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> status
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> start --expected-epoch <observed-epoch> --expected-generation <observed-generation> [--interval-minutes <integer>]
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> review-ack --generation <generation> --token <pending-token> --cycle-id <completed-cycle-receipt-id>
python3 -B <plugin-root>/implement/assets/hooks/implement_dispatch_heartbeat.py --origin-root <original-workspace> --session-id <native-session-id> stop --generation <generation>
```

For the read-only queue view use the [queue status reference](ready-queue.md).
`queue-status` takes the common identity options only. A denied tool call
does not change the heartbeat or queue. Diagnose a pause from the recorded
lifecycle reason, heartbeat state and worker reservations.
For usage questions, read the linked reference before invoking a private
helper. Transaction help requests pass through the same ownership check.
Repeating an unchanged denied call adds no evidence about scheduler health.

Substitute observed values and the actual installed path; omit bracketed optional
arguments when using the default. No-argument stdin mode belongs only to native
hook events: never invoke or simulate it through a tool. Native and helper gates
reject delegated, foreign-session, alternate-path and origin-mismatched callers.

Keep the command itself direct even when its output is large. Do not append
shell redirection (`>`, `>>`, `2>`, `2>&1` or `<`), a pipeline, command chaining,
substitution or a wrapper to capture/filter output. Capture the execution tool's
result instead, using its output controls and summarizing returned data outside
the shell command. If durable evidence is needed, use a separate authorized,
scope-checked data writer; canonical queue receipts already retain each applied
operation. Output truncation is not operation failure: inspect the exact receipt
and current revision before retrying. Do not replay a mutation just to obtain a
shorter result or redirect output into workflow authority files.

Orchestration operations return a compact CLI acknowledgment containing status,
operation, revision, replay status and false dispatch permission. Their complete
payload stays in the canonical receipt; the acknowledgment does not repeat action
or completion-unit ledgers. Claim responses still carry the actual reservation
and dispatch decision. Exact replay never grants another launch.

Keep preparation separate from owner execution. For source pinning, use the
bounded read-only command `/usr/bin/shasum -a 256 -- <literal-source-path>`
and capture its tool result. Use file-edit tools to prepare literal request data;
inspect any more complex preparation script and its effects before running it.
Inline Python mentioning the heartbeat filename remains ambiguous because that
string could feed execution. Do not embed heartbeat calls in preparation scripts,
hide helper names, disable a guard, or retry the same blocked shell form.
For Codex plugin maintenance, use the PID-only process lookup in the
`install-plugins` active-consumer assessment. Confirm ownership separately
before drawing conclusions about active work.

For protected source inspection, use a fixed system reader with literal inputs:
`/usr/bin/grep -n -E '<pattern>' <literal-source-path>` or
`/usr/bin/sed -n '1,150p' <literal-source-path>`. Capture the tool result directly.
PATH-resolved readers such as bare `rg`, `grep` and `cat`, reader execution
options and composed commands are outside this closed inspection grammar. Their
diagnostic identifies the supported read route; it does not imply that reading
the source attempted a heartbeat mutation. Do not hide protected filenames or
wrap a rejected reader to evade classification.

Fixed prepublication queue refusals return structured `rejected` reasons with
`dispatch_allowed: false`. Refresh the named stale observation or unavailable
admission input before retrying. `invalid_queue_list` covers a rejected bounded
list, including a resource key without its namespace. `dependency_shortfall_unobserved`
means a cycle claimed dependency waiting without a queued task whose dependency
is unaccepted. Correct the literal request against those predicates; retain the
failed request as evidence. `queue_busy` applies only when this queue operation
cannot acquire its generation or queue lock before publication. It does not
diagnose an earlier unexplained failure or change lifecycle lock behavior.
Unknown failures, revocation and publication errors remain unconfirmed, even
when their text resembles a known validation error. Inspect actual receipts and
status before an uncertain retry; never infer no effects from a missing reply.

Queue archival uses this same owner and timer. After current workers are
quiescent and held attempts settled, the private `archive` request can reclaim
bounded current metadata while preserving full immutable history. It grants no
dispatch permission and does not consume, reset or replace a reporting token.
Exact historical replay precedes a new pending-token check; acknowledgments and
coordination use the merged current/carry receipts. `archive_no_reclaim` means
no publication: retain the head and resolve the current obligation that prevents
reclamation. Missing archive evidence remains unavailable, not an empty queue.
See [immutable history](ready-queue.md#immutable-history-and-bounded-current-projection).

1. **Start:** after explicit start/continue and ownership reconciliation, read
   `status`. Start with that exact epoch and generation; use literal `absent`
   only for observed absence. A new generation gets a fresh monotonic deadline.
   Reconcile an ambiguous reply with status before retrying; stale comparison
   must not reset an existing interval or resurrect interrupted work.
2. **Review:** when context arrives, reread status. Require active state and the
   current epoch, generation and pending token; discard stale context. Review
   live agents/jobs, accepted prerequisites, conflicting assignments and GCM
   resource admission. Follow the [ready queue](ready-queue.md): retain accepted
   plan references, refresh the complete roster and scan accepted work beyond the
   current slice. Refill toward ten ready queued coding tasks, including prepared
   serial work; distinguish dependency-waiting plans from that buffer and from
   the compatible dispatchable-now batch. If short, name and do or queue the
   concrete missing-contract, planning or unblocking action. Claim before native
   dispatch. Use at most four planning and sixteen implementation reservations,
   with reviewers in implementation, plus one lead: managed total twenty-one.
   Require a matching fresh native-capacity/open-handle observation; lower native
   limits and GCM resource controls still bind. Reserve an exact reuse target or
   a null spawn target before each launch and bind the actual identity afterward.
   The queue does not globally intercept native agent calls. Report genuine
   shortfalls without fabricating work, trivial splits or weaker prerequisites.
   Use those same observations for one eight-field progress report with a fresh
   laptop timestamp, accepted completion-unit counts, current stage and next unmet
   condition. Reconcile any report or dispatch already performed for this token
   before retrying. Reuse a simultaneous progress report if its observations
   are still current. A manual `progress-report` leaves the token pending.
3. **Acknowledge:** only after that review, its dispatch decision and progress
   report, close the typed orchestration cycle and acknowledge the exact
   generation/token with its close-receipt request ID using `--cycle-id`.
   Bind current queue revisions, native launches and every remaining action.
   If a queue event makes closure stale before acknowledgment, retain it and
   complete a replacement cycle for the same still-pending token. Bare outcomes
   cannot satisfy this review.
   A token or acknowledgment proves no acceptance, resource reservation or actual
   worker launch. Reconcile an uncertain launch before considering another send.
4. **Stop:** stop new dispatch for pause, cancel, checkpoint or completion.
   Reconcile/settle proven quiescent queue attempts; seal only for an explicit
   cross-session handoff. Then read current status and stop its
   observed active generation. Native interruption remains immediate and must not
   wait for queue bookkeeping. Already inactive/absent state needs
   no start or fabricated selector. Recheck the result; unavailable or uncertain
   invalidation is not verified cleanup. Do not wait behind the interval, kill
   unrelated processes or restart work to clear the state.

After checkpoint invalidation, the same current primary may finalize an existing
inactive queue through the [ready-queue recovery procedure](ready-queue.md#interruption-and-sealed-handoff).
Only reconciliation, late-handle binding, settlement and sealing may mutate it,
bound to the observed stored generation and current revocation epoch. The first
reconciliation can establish a recovery boundary; obtain a later fresh complete
roster before settlement or sealing. Exact recorded-request receipt replay is
read-only and always denies dispatch permission, including a recovered claim.
No queue creation, new admission, acceptance or heartbeat start follows from
this path. It neither resumes implementation nor replaces normal owner release.

Keep one pending review. Missed periods coalesce; an unacknowledged token may be
notified again at most once per interval. Never acknowledge solely to silence a
reminder, dispatch twice for duplicate context or claim exactly-once delivery
across a crash. Acknowledgment does not accelerate the next notification.
Do not repeat a report for a consumed or revoked token. Reconcile a sent report
with a lost acknowledgment from existing conversation/checkpoint evidence;
do not add a report ledger. Changing an active interval requires stopping the
observed generation, actual timer-lock release and a fresh status-bound start.
Installing a changed default alone does not retime active state.
Status counters record attempted notifications and acknowledgments; they are
not independent evidence of native delivery or an actual lead review.

## Lifecycle and custody

The [task dispatch loop](task-dispatch-loop.md) handles voluntary Stop through
the shared arbiter and preserves the generation for a granted continuation.
The default private stop checks whole-scope evidence. For an actual lifecycle
boundary append `--reason user-stop|checkpoint|delivery|host-limit|interval-change`
using the one applicable value. The primary lead attests the actual user stop,
checkpoint, host limit or requested interval change. A delivery stop requires
the current frozen queue in `DELIVERING`. Native Codex Interrupt,
SessionEnd and SessionStart startup/resume replace the independent
revocation epoch without waiting for the ordinary state lock. They never save a
checkpoint, reject a user stop, decide shared Stop outcomes or reopen a turn.
Compaction leaves the existing generation and timer owner unchanged. Explicit
start/continue is required after startup/resume; stale files grant no activity.

Explicit starts and generation-bound stops share a nonblocking generation lock:
an old stop cannot revoke a newer generation between its check and publication.
If ordinary queue and timer writers are busy, a binding terminal Stop uses a
separate lock shared with generation starts. It rechecks the observed epoch
and generation before fencing. Native lifecycle
invalidation bypasses that lock and the state lock, preserving immediate
revocation even when a writer stalls.

State, epoch, queue and stable state/timer/generation/start/queue locks are protected
siblings of the session checkpoint. They contain bounded identities, timing,
review metadata and task/attempt references, not prompts, plan text, credentials
or authorization receipts. Queue mutations use their own revision checks and
stable lock; lifecycle invalidation remains independent. Revocation or a new
generation never erases unresolved reservations. The due-hook reads a bounded
queue summary after releasing the ordinary state lock, then rechecks the active
epoch/generation/token before emitting. Busy/unavailable queue state is reported
as unavailable without blocking native lifecycle invalidation. Do not
unlink live locks or infer timer death from elapsed time. A crashed waiter can
be reclaimed only after OS-lock release on a later native event. Clock changes,
suspend/resume and stalls produce at most one overdue review. Filesystem failure
or native timeout leaves invalidation unconfirmed; queued context still requires
the fresh status check above.

## Reporting and evidence

One current pending token requests one combined review and report. Keep the
eight-field format and fresh laptop/workstation timestamp, with no
competing procedural reporting clock while this heartbeat is active. Without
supported delivery, report about every 30 minutes at ordinary execution
opportunities. Milestone, on-request and handoff reports remain immediate; urgent
help and required host updates remain prompt. Field three shows planning
active/charged/4, implementation active/charged/16 including reviewers, lead 1 and
total active/charged/21, plus effective native total ceiling and open-slot usage.
Charge unresolved reservations and owned jobs after deduplication; do not equate
them with observed active turns. Idle handles can occupy native slots. Unknown
or stale observations remain unknown, and a lower native limit stays explicit.

Use these fields in order.
**Work this interval**, **Done**, **Number of active workers**, **Current issues**,
**Parked issues**, **Current Task**, **Next Task**, **Any help from you needed**.
Count confirmed coding starts and accepted coding results since the previous
report, including work that finished before this tick. Separate retries,
planning and review. The internal queue snapshot cannot establish these changes.
Show depth only for explicit queue diagnostics. Report a preparation gap only
when verified idle capacity is waiting for work to be prepared. Otherwise
identify any actual constraint and next action. Unknown evidence stays unknown.
Label listed task IDs `[parallel]` or `[serial]`. Accepted completion units in
Done remain separate from queue observations. See the
[report definitions](implementation-loop.md#lightweight-progress).

Distinguish source checks, installed parity, native trust/loading, timer expiry,
context delivery, actual lead review and dispatch/no-dispatch. Native qualification
requires a declared harmless isolated backlog, at least 10,800 elapsed seconds and
six real thirty-minute expirations with correlated delivery, combined review and report evidence,
plus interruption and exact owner cleanup. Accelerated or manually invoked hook
tests do not establish that result. Preserve failed trials and name the hosts
actually exercised; no Claude native qualification follows from shared docs.
Earlier ten-minute trials retain their original scope and do not qualify this default.
Queue source tests and installation also do not prove actual dispatch: separately
observe a bounded reserve/dispatch/bind/reconcile cycle through the native lead.
No test of this queue establishes global native enforcement or a throughput gain.

For a changed voluntary Stop policy, verify the installed hook definitions and
the package bytes used in a disposable native Codex session before broad
activation. Give the session an unfinished local criterion and let its lead
attempt to end the turn. Observe the shared Stop decision, the same active
generation and the lead's actual next action. Exercise a real Interrupt and
verify the generation is inactive and the unfinished work is recoverable.
Record which events the host delivered. Queue fixtures and direct evaluator
checks cover policy logic separately from this native trial. With Codex installed
and Python 3.11 or later, run the opt-in trial from the skills directory.

```sh
TEST_CODEX_DISPATCH_LOOP=1 python3 -B implement/scripts/test_native_dispatch_loop.py
```

It uses a disposable home and loopback model responses. Codex executes the
planner dispatch, continuation and interruption through its native interfaces.

The v26 pool/report change also needs a fresh two-hour observation window after
activation with four real thirty-minute combined reviews and actual lead
refill/dispatch evidence. Do not reuse a window from the earlier bundle. This
additional requested observation does not replace the formal three-hour,
six-expiration heartbeat qualification above; retain each proof boundary. A
lower-capacity host cannot prove execution at the managed twenty-one total.

Official [Codex hooks](https://learn.chatgpt.com/docs/hooks#run-hooks-in-the-background)
define asynchronous delivery and native lifecycle limits. Its
[trust controls](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)
remain required. [Claude hooks](https://code.claude.com/docs/en/hooks#stop)
document the interruption difference behind the current exclusion.
