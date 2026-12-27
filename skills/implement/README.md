# Implement

## Using this skill

Give Implement a design or a bounded change request. For an accepted design,
the lead checks all authorized features and acceptance criteria, including
features omitted from an earlier plan. It verifies existing behavior before
scheduling new code. A small formatting fix can use its own acceptance checks.
A stale feature goes back to design review. A requirement can proceed when
another ready feature covers it. Rewrapping an ordinary criterion bullet
preserves its acceptance evidence.

1. Run `$skills:create-branch` and open the project folder inside the printed
   worktree, for example `<printed-worktree>/services/vpngw`.
2. Enter `$skills:implement` with “Implement the accepted plan and deliver the
   completed changes to this feature branch.” Check the destination in the
   startup report. Implement verifies final delivery there after acceptance.
3. Once Implement confirms the branch, commit and PR handoff, run
   `$skills:create-pr` from the same worktree.

Use `$skills:implement progress-report` for the timestamped development report.
If a manually paused owner finds its original checkout on the wrong feature,
use `$skills:implement --restore-delivery-branch <preservation-checkout>` after
verifying the sibling copy. See [restoring the recorded branch](references/milestone-delivery.md#restore-the-recorded-branch).
Use `$skills:implement status` for the recorded and current destination,
authorization, delivery blockers and next PR step. Use `$skills:implement --deliver`
to pause at an intermediate milestone. To move a manually checkpointed task or a paused milestone to another
checkout in the same repository, use `$skills:implement --relocate-delivery <new-checkout>`
in the owning session and follow the [branch handoff](references/milestone-delivery.md#relocate-a-paused-milestone). Resume existing work from its recorded
project and branch with `--continue`, or use `--continue --takeover` to transfer ownership.
After a manual move, the original owner can [seal the stopped queue for takeover](references/milestone-delivery.md#recover-a-relocated-queue-for-takeover) from that sibling.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

Implement is an explicit coding skill for the active Codex or Claude session.
One lead implements the accepted request or plan with the selected project in a
clean persistent owned baseline and ephemeral candidate/worker worktrees, with
focused checks, code review and alignment. Authorized outside-project changes go
directly to the human checkout, which remains available for concurrent edits and commits. Native
Git supplies isolation; no formal SDLC loop, engine or database is required.

Long-running queues retain immutable history through the existing private
owner's bounded archive transition. Current receipts, planner debt and direct
dependencies stay bounded without resetting revisions or attempt budgets.
Archival requires quiescence and grants no dispatch credit; missing archive
evidence fails closed. See [queue history](references/ready-queue.md#immutable-history-and-bounded-current-projection).

```text
$implement
$implement Add pagination and test it.
$implement continue [project-folder]
$implement --continue [project-folder]
$implement --continue --takeover [project-folder]
$implement --test-in-container [implementation request]
$implement continue --test-in-container [project-folder]
$implement --continue --test-in-container [project-folder]
$implement --continue --takeover --test-in-container [project-folder]
$implement --deliver [project-folder]
$implement --deliver --takeover [project-folder]
$implement --relocate-delivery <new-checkout>
$implement --restore-delivery-branch <preservation-checkout>
$implement --checkpoint [project-folder]
$implement progress-report [project-folder]
$implement status [project-folder]
$implement pause [project-folder]
$implement cancel [project-folder]
$implement -h
$implement --help
```

Bare invocation uses the current unambiguous accepted plan. Freeze the selected
project from the explicit target folder, otherwise the invocation working
directory; continuation preserves this canonical repository-relative boundary.
Changing cwd, entering a sibling or repairing a skill does not retarget it.
A repository-root target isolates everything; an explicit wider-isolation
instruction still applies. Claude uses `/implement` or `/skills:implement`.
At each start or continuation, review the assigned design under the selected
project's `docs/` directory, including nested sources. Reuse existing
requirements and slices, and derive missing requirements from the reviewed
design. A criterion describes what to verify. A plan groups tasks that
deliver those criteria. Each task gives a worker a bounded change and an
acceptance check. Reconcile retained work against the current review before
dispatch. See the [task dispatch loop](references/task-dispatch-loop.md).
Ordinary `continue` and `--continue` resume only a task already owned by this
native session. They never list or contact other sessions. When no owned task
is available, use `$implement --continue --takeover` explicitly. Both flags
find the current owner for this project automatically; no session ID is needed.
The lead requests a safe checkpoint/release, verifies quiescence, transfers the
existing task and continues here. Ambiguous identities need selection; unavailable
native controls or unknown writers block transfer. There is no force mode.
After a restart, run the same takeover command from the original checkout.
The receiver accepts forward commits on the recorded branch and verifies each
isolated worktree independently. It leaves your branch, index and files in place.
See [restart and human commits](references/checkpoint-handoff.md#restart-and-human-commits).

Implement [works through blockers](references/implementation-loop.md#resolve-blocked-work)
as part of normal execution. It checks the failing step, traces missing inputs
to their producer, designs and tests a repair, then rechecks the original
requirement. A verified repair releases dependent work. A real external limit
keeps only affected work pending, with an owner and a concrete next check.

For [faster container checks](references/implementation-loop.md#optional-container-testing),
use `$skills:implement --test-in-container Build the package and verify startup`.
To add them while taking over an existing task, use
`$skills:implement --continue --takeover --test-in-container`.
The option selects `test-software-in-container` for a disposable install and
smoke test, or focused source tests for source-only work. It reuses verified
baselines, builds each candidate once per platform and reports the artifact,
tested environment, checks, elapsed time, failures and cleanup. A missing image
leaves that check open. Existing deployment requirements still apply. No live
rollout, host installation or publication is requested by this option.

Use `$implement --continue` once to resume paused work. After ownership checks,
the lead releases pauses, checks every remaining hold against current evidence
and starts eligible work. For example, a completed prerequisite can release
its dependent task. Missing signed records still block the steps that require
them. The lead continues independent implementation and tests. See
[how holds are resolved](references/ready-queue.md#release-paused-work).

With a current durable handoff and sealed queue, the stopped source can send a
nonmutating receiver-bound release within its communication permissions. Its
read-only mode does not become the receiver's mode; necessary source writes and
canonical transfer retain their own restrictions. See the
[effect-specific handoff rules](references/checkpoint-handoff.md#release-communication-and-session-modes).

These actions are instructions, not a runtime CLI. Both reports are read-only; help
stops before project inspection. Pause and cancel preserve changes and evidence
while using only exact owned controls.

## Deliver a milestone

Run `$implement --deliver` from the selected project when you want the verified
work on your checked-out feature branch. Use `$implement --deliver --takeover`
in a different session to acquire the task and deliver without opening more work.
In Claude use `/skills:implement --deliver`. No push, PR or remote merge occurs.

When unfinished drafts exist, up to four read-only planners can review them
before delivery. The lead reviews any remaining drafts, including on an
inactive queue. You get a private, restorable copy of each variant and a
reviewed implementation plan or a concrete way to unblock it. Continuation
checks affected inputs and reuses current plans. After an interruption, the
lead can finish the review and seal a quiescent queue without restarting
workers. No additional flag is needed.

Delivery finishes work already underway, checks the combined result and
advances the recorded non-default branch locally. It preserves your staging
and unrelated changes. If an unfinished contribution cannot be reconciled,
delivery stops before updating the branch. Cleanup removes only eligible
task-owned worktrees and branches. A new ignored file or a changed branch tip
stops cleanup and leaves delivery intact. Check the report for holds and exit safety.
On macOS the owner verifies earlier numeric worktree records against the
original grants and pins the current directory identity before cleanup.

If you replaced the feature branch before the first baseline binding, the
task must already have a closed scoped merge joining the old history to the
recorded new branch. Delivery verifies the merge again before advancing it.

After `DELIVERED_PAUSED`, you can close the session. Continue on that branch
or merge separately and check out a fresh feature branch in the same checkout.
Run `$implement --continue` here or `$implement --continue --takeover` in a
new session. The lead verifies the delivered changes, including changes already
on the branch before delivery and deletions carried through a squash, then
creates fresh isolation with the same remaining plan and budgets.
Continuation stops before taking ownership if Git index flags could hide local
edits. The release stays available after you reconcile the checkout.
Unfinished tasks and pending planner decisions keep the milestone resumable.
A local milestone still needs a separate push for a remote copy.

Use [milestone delivery](references/milestone-delivery.md) for recovery and
[ordinary checkpointing](#checkpoint-before-exit-or-upgrade) to retain isolation.

## How changes are tested

Implement includes [test-driven development and impact analysis](references/implementation-loop.md#testing-each-behavior).
No separate testing command is needed. For example, to fix an extra retry,
first demonstrate the unexpected attempt with a controlled clock. Check the
attempt count and terminal error after the fix. Exercise the callers that rely
on the limit, then verify the combined change. A passing success-only test
would miss this defect.

Each author runs focused tests and affected regressions. The lead checks the
combined candidate and coordinates broader project checks. A checkpoint keeps
the outstanding proof with the work, so a resumed task can tell which tests
still apply. Repeating a full suite on every edit adds no evidence when the
relevant inputs and required checks are unchanged.

The [coverage rules](references/implementation-loop.md#coverage-decisions)
apply to comparable project reports. For example, an existing component at
63% must preserve at least that baseline while its changed executable lines
must reach 90%. Critical changes have their own higher floor. Missing required
reports hold acceptance. Unsupported metrics stay unknown. Implement uses
existing project tooling without installing coverage tools or rewriting CI
policy by default.

Use the test mix as a diagnostic. A starting range of 70–80% unit, 15–20%
integration and 5–10% end-to-end tests by count can vary with the project.
Prioritize meaningful coverage of critical workflows over matching ratios.
Use `optimize-pytest` separately for measured pytest performance work.

## Coordination during development

Protected heartbeat commands use a direct invocation and the execution tool's
output capture. Source inspection uses the fixed system readers documented in
[heartbeat command handling](references/dispatch-heartbeat.md); a PATH reader's
syntax refusal is separate from an attempted heartbeat mutation.

Follow the [implementation procedure](references/implementation-loop.md).
The lead may use authorized independent workers when useful. The Codex queue
admits up to four planning and sixteen implementation reservations, including
reviewers in implementation: twenty managed workers plus one lead, configured
total twenty-one. These ceilings remain subject to lower observed native capacity
and host limits. Workers are optional;
each selected-project writing worker has its own worktree and recorded starting
inputs. Outside-project workers may own exact disjoint human-checkout paths;
serialize overlapping edits. The lead inspects actual changes and check results,
integrates selected-project deltas serially into the lead worktree,
and promptly reuses available capacity for useful ready work. Derive pools from
immutable task kind: `planning` versus `coding`/`review`. Charged counts retain
reservations, unknown starts and owned-job supervisors after identity deduplication;
observed active counts describe current work. Recheck the
existing queue at results, dependency/resource changes, and before waiting or
lengthy lead work. Skip blocked entries and use useful planning across distinct
areas when the coding buffer is short.
Fill available planning slots, or retain each uncovered area's concrete blocker,
evidence and next action; one active planner does not explain unused capacity.
Do not invent work or override native, resource, storage or serial constraints.
Refill independent coding preparation
across accepted slices when its inputs and shared interfaces are frozen.
Serialize actual dependencies and conflicting steps; independent consumers of an
accepted interface may overlap. Idle handles still occupy native slots and are
reusable only when their actual role, mode and tools permit the assignment.
A read-only planner remains read-only after a follow-up. See the
[dispatch loop](references/implementation-loop.md#dispatch-ready-work).

Planning, implementation dispatch and reporting are three independently triggered
responsibilities of the same lead and queue. Planning and dispatch react to work
and capacity changes; reporting retains the existing thirty-minute clock. Each
coordination turn services actionable responsibilities without allowing historical
acceptance debt to starve independent work. See the
[three responsibilities](references/implementation-loop.md#maintain-three-responsibilities-under-one-lead).

The existing tool-event hook also checks coordination between periodic reports.
It surfaces stale observations, returned results waiting for lead action, useful
unused planning capacity and dispatchable work through bounded deduplicated
notices. The lead prioritizes result decisions and contract publication before
lengthy unrelated work, then dispatches coding and replenishes planning. This
does not add another timer, launch agents, block tools or guarantee continuous
four-planner activity when useful independent work is unavailable.
When the buffer is short, bounded `unblock` notices also expose queued holds,
retired prerequisites and planning areas covered only by carried blockers.
The lead revisits these obligations; notices never clear holds or launch work.
With spare planning capacity, a lead-owned area blocker also produces
`prepare-unblock-plan` advice. Assess a distinct publication draft, input or
generator closure, or acceptance-evidence assignment before lengthy lead work.
Do not duplicate a completed plan. External-owner blockers remain revisit
obligations; active or undecided plans still own their areas. Final publication,
acceptance and hold removal stay with the lead. Preparation is not coding-ready
work, and no advisory guarantees sustained utilization or throughput.
Returned-work notices require quiescence observed after the current dispatch;
an idle observation used to reserve a handle cannot establish its later completion.
Notices include bounded actionable task IDs. Direct queue transactions suppress
their own redundant coordination scan while retaining the reporting timer and
the next ordinary tool-event review. Each immutable observation calculates storage
accounting once; mutation validation and physical/logical limits remain enforced.
Snapshot capture retains the queue lock, but both reporting summaries and
coordination-debt calculation run after releasing it. Coordination also releases
the heartbeat state lock during derivation, then reacquires the locks and discards
the result if execution or the queue snapshot changed. Deduplication remains
serialized. Advisory computation must not block dispatch or publish revoked debt.
Queue mutations share a single one-second monotonic acquisition window across the
generation and queue locks, so a short observer snapshot can finish before a
mutation refuses. Other lock users remain nonblocking. Persistent contention
still returns a prepublication refusal; revocation and revision checks run
after acquisition, and native interruption does not wait for these locks.
Every actual mutation still checks the current revision and admission rules.
Known prepublication refusals are structured rejections; uncertain publication
still requires reconciliation. The queue owner reports invalid bounded lists,
unobserved dependency-shortfall claims, occupied planning areas and its two prepublication lock refusals
with fixed sanitized reasons and no dispatch permission. Resource keys must be
namespaced and cycle causes must match current queue observations. Preserve
failed requests; inspect receipts and status before retrying an uncertain reply.
These diagnostics do not classify lifecycle lock failures or prove the cause of
an earlier transient. Measure plan-decision and dispatch delays before
raising planner capacity: increasing inventory does not resolve a lead bottleneck.

`planning_area_assigned` means an existing assignment still owns that area,
including a returned plan awaiting submission or decision. Reconcile that plan
through the existing submission, acceptance and decision operations before
assigning another planner. Keep its original contracts, attempts and evidence;
the rejection changes no queue state and grants no launch permission.

`cycle_reconciliation_missing` means the closing cycle lacks a later roster
reconciliation receipt or its observation predates the cycle's opening. Obtain
fresh actual worker and resource observations, then reconcile after opening the
cycle; `observed_at` must be at least the opening time. Re-recording old evidence
does not make it fresh. The fixed prepublication refusal leaves the queue,
revision, request and receipts unchanged. Preserve the request and retry only
after the missing observation is satisfied, using the current revision. Unknown
errors and the same message during or after publication remain unconfirmed.

Orchestration CLI acknowledgments carry only status, operation, revision, replay
status and false dispatch permission. The complete action and completion-unit
ledgers remain in canonical receipts. This bounds routine tool output without
changing stored evidence, claim tokens, dispatch decisions or replay protection.

Closed planner packets use typed coding contracts. The existing `decide-plan`
acceptance queues them atomically, including explicitly dependency-waiting work.
Before claiming a planning task, record its `assign-planner` receipt against
the frozen backlog's area and units. Unassigned planners are not dispatchable;
otherwise admissible claims reject before publication with `task_not_ready`. An assignment for
another task does not suffice. Assignment preserves all resource, area, native
capacity and budget checks; it does not itself authorize a launch.
Settle, submit the proposal, accept the planning result, then decide the proposal.
The queue refuses new planning acceptance without an exact-attempt submission.
An already accepted result with a missing submission remains visible and keeps
its planning area. The canonical submission operation can deliver that proposal
when its settled evidence matches the accepted output, preserving all prior
history. Delivery alone never queues contracts or permits a worker launch.
Submission reminders apply to assigned planners; historical accepted tasks
without an assignment do not acquire a proposal obligation retroactively.
The lead prepares an execution lane at dispatch without changing frozen inputs;
lane preparation alone is not a reason to repeat planning. Batch independent
prepared bookkeeping through sequential checked owner calls. Retire superseded
tasks of any valid kind when proposed, or queued with zero attempts. Preserve
all history and the original proposed output digest (null for never-started work).
An unassigned proposed planner can retire against pinned supersession evidence;
the coordination notice asks for `review-retirement`, not impossible submission.
Assigned proposed planners must submit the actual result and receive reject or
correct through `decide-plan` first. Any undecided submission blocks retirement;
accepted tasks remain ineligible. Retirement releases the planning area without
dependency or product credit or replenishing budgets. Carried acceptance,
proposal, correction and blocker actions still need evidenced resolution.

The accepted plan remains the backlog. A small Python standard-library JSON queue
stores task references, dependencies, frozen inputs, conflict claims and attempt
history under the existing heartbeat owner. It targets ten ready queued coding
tasks, including prepared serial work. Planned dependency-waiting tasks are not
ready; the compatible dispatchable-now batch also obeys resources and free slots.
Planning, reviews, running work and proposed results do not fill the target.
Current metadata is bounded to 1,024 task references, 8,192 merged receipts and 4 MiB, with
separate cleanup reserves and a 32-MiB decoded-state limit. The existing owner
deduplicates repeated cycle rows and compresses snapshots of at least 1 MiB when
smaller, without losing logical receipts or results. Decoding is bounded;
status and exact replay remain nonmutating. Storage-aware admission limits the shared launch batch
without removing intrinsically ready coding from the buffer. The private queue status reports
storage usage and a specific hold; immutable history and attempt budgets are never pruned.
Scan the remaining accepted backlog beyond the current slice. For a shortage,
name and perform or queue the missing-contract or unblocking action; do not stop
at reporting a deficit or pad the queue with trivial splits. See the
[ready-queue procedure](references/ready-queue.md).

The reserved `dispatch:serial` write claim declares whole-managed-pool serial
execution; `execution_mode` is derived from that claim, never stored separately.
Serial work waits for all managed work to be quiescent and excludes other claims
while held. Parallel work still obeys actual dependencies, lanes and resources.

The lead supplies a fresh complete native roster and matching native-capacity
observation. It reserves a null target for a new spawn or the exact quiescent
open managed handle for reactivation, then binds the actual returned identity.
That bind must match a reserved named target. Native open-slot usage includes
quiescent handles and unresolved starts; never infer closure from completion.
Unknown or stale native capacity holds new claims. A lower total ceiling of
seventeen, including the lead, admits at most sixteen workers jointly even if
both configured pools have room. Unknown outcomes
retain slots and conflict claims until quiescence is established. Results await
separate lead acceptance. This limits queue-managed admission; it does not
intercept all native agent calls. There is no queue service, new model provider
or agent framework.

In Codex, explicit start or continue arms one combined progress and dispatch
review every thirty minutes by default. To select another interval, say, for
example, “Review progress and dispatch every five minutes” with the Implement
request; only integer minutes from 1 to 60 are supported, and the selected interval
controls both obligations. This is not a new command or flag. The native reminder reaches a safe
boundary during active work and cannot wake an idle conversation. The lead checks
actual work and capacity, scans the accepted backlog and refills coding preparation
toward ten, takes a concrete unblocking action when short, dispatches eligible
tasks or explains why none can launch, and issues one eight-field progress
report using the same observations before acknowledgment. The hook includes only
a bounded queue summary; it never dispatches workers or infers product progress.
Ordinary coordination-point dispatch continues between reminders.

Before closing a progress cycle, count its actions and resolutions: each list is
limited to 128. Reuse stable action IDs, resolve completions with evidence, and
consolidate duplicate tracking only with evidenced old-ID resolutions and pinned
successors preserving every unfinished requirement. Never truncate obligations or
reset history to fit. The fixed prepublication `action_limit_exceeded` rejection
changes no queue state; uncertain publication still requires reconciliation. See
[cycle reporting and action bounds](references/ready-queue.md#typed-orchestration-cycles).

Explicit start/continue and standing root-user approval cover reviewing the
exact required Implement heartbeat definitions and trusting/enabling them through
supported native controls. The lead performs covered actions without repeated
operator confirmation or default status-check handoffs. Exact-hash review and
native trust controls remain required; unrelated hooks receive no authority.
If a required control is unavailable, report that capability boundary and
continue ordinary dispatch reviews without circumventing it or repeatedly
handing the same action back to the operator.

Pause, cancel, checkpoint and completion disarm the heartbeat. Native interruption
and session lifecycle events invalidate stale state; compaction preserves the
existing owner. Resuming the same native identity needs explicit continue;
continuing in a different native session needs `--continue --takeover`. Claude
heartbeat and queue activation are unsupported; ordinary lead work remains
available without queue enforcement claims. Installation, native hook trust and observed
delivery are separate checks; copying skill files is insufficient. See
[dispatch heartbeat](references/dispatch-heartbeat.md).

At voluntary Stop, the shared Codex arbiter considers actionable criteria,
owned workers and undecided results. When continuation is required, the
lead takes the recorded next action in the same generation. A repeated
continuation without material progress ends with an unfinished-work report.
The queue can establish exhaustion only with current coverage for the full
reviewed design and evidence for each remaining external prerequisite.
After refreshing the roster and native capacity, assess the current cycle.
Review settled results, eligible assignments and unplanned criteria before
closing it. A fresh observation after a close requires a new cycle. If only
external prerequisites remain, Stop reports an outstanding criterion, its
owner and the event that warrants another look. The queue retains the full list.

Heartbeat start and generation-bound stop are serialized, so an old stop cannot
disable a newer generation. Native lifecycle interruption remains independent
of those transition locks. Continuation preserves an already active generation.

Capture authorized selected-project dirty inputs once without staging or changing
the human checkout. Keep its long checks on a separate frozen candidate so
independent preparation can continue in other owned lanes. Validate outside-project changes
against actual human-checkout bytes and recheck affected preimages before edits.
Report which inputs each result covers. After
combined review and validation, make one scoped local acceptance commit through
the existing commit owner, promote the owned baseline, then quiesce and retire
that slice's ephemeral lanes. Reconcile prepared results against the current
accepted base before integration and rerun affected checks after drift. Unrelated
isolated preparation need not stop at this boundary. Local slice commits and
exact task-owned cleanup are included; explicit no-commit/read-only limits win.
Keep the commit-owner task active until promotion and retirement finish, so a
necessary in-scope cleanup repair can receive its own finite allowance.
It remains active for any further accepted work; finishing one logical slice
does not close a parent that still owns the rest of the task.
If a recorded history merge froze its manifest before a necessary repair was
found, complete that exact preparatory owner operation and allocate the repair
separately within the same open logical slice. Preserve and prove the full
unselected remainder and final candidate. The intermediate commit is not product
acceptance; final checks, promotion and retirement remain required.
See [slice closure and safe cleanup](references/worktree-cleanup.md).

Encountered skill, hook or helper defects use `troubleshoot` and the existing
global-context-management repair procedure: fix canonical source using the frozen
project boundary, align skills with `align-skill`, validate, reinstall from that
reviewed source through the scoped owner,
verify the corrected path and resume. Shared installation coordinates affected
consumers; legitimate guards and failed evidence remain intact.

Standing user permission for same-repository skill maintenance covers fixes,
behavior changes, scoped reinstallation and any separately covered local commits
without repeated confirmation. Edit authorized outside-project skills directly
in the human checkout without staging, committing or moving HEAD; they do not
wait for project completion or its finite commit allowance. Bind covered commits
through their existing owner; a spent allowance is never reused or forged.
Explicit limits and authority for other repositories, application changes and
external actions remain separate. See
[standing skill maintenance authority](references/implementation-loop.md#standing-skill-maintenance-authority).

At authorized final delivery, reconcile only the selected-project task delta into the
recorded human checkout. Compare original inputs, accepted work and current
destination, prepare conflicting merges privately, and preserve concurrent edits,
branch and staging. Reuse delivery authority already given; verify the complete
result before calling it delivered. Then retire the persistent task baseline.
Reconcile older owned outside-project worktree deltas into the human checkout
promptly against their actual task inputs; exclude these already-delivered files
from selected-project commits and later delivery. This routing grants no
unrelated or cross-repository authority. Unrelated staged/unstaged changes,
branches and remote refs are preserved.

Preserve unrelated work, existing safety boundaries and explicit limits. Do not
invent retry budgets. The separate managed `$worktree` API remains explicit-only;
Implement uses native Git directly. SDLC skills are archived;
Implement neither invokes them nor modifies historical runtime records. Its
native scoped local-commit allowance does not authorize publication or deployment.

When reconciling committed history, use the commit owner's exact-parent scoped
merge. It computes the three-way project result while preserving the destination
files outside that project, and fences incomplete application before acceptance.
Review conflicts and validate the combined tree; never restore an unrelated index
manually or widen the file allowance to accommodate mixed history.
The unrelated session issue-reporting hook remains report-only. The combined
Implement heartbeat promises no reconnects, idle wakeups or OS popups.

Each progress report starts with **Report time:** using a fresh laptop/workstation
date, local time, time zone and UTC offset. Do not reuse an old timestamp or label
a remote host's clock as the user's laptop clock; label unavailable data plainly.
The eight fields follow in this order.
**Work this interval**, **Done**, **Number of active workers**, **Current issues**,
**Parked issues**, **Current Task**, **Next Task**, **Any help from you needed**.
For example, **Work this interval** might read “4 coding tasks started, 3 results
accepted, 1 awaiting review.” Count confirmed activity since the previous report,
even if the workers have stopped. Separate retries, planning and review. Mark
unverified counts unknown. Describe any bottleneck and the next action.
Done names the accepted plan's completion unit (such as checks, deliverables or
slices), total, current status counts and change since the last report. Complete
means all applicable conditions accepted; partial, blocked, not-started and
unassessed are separate states. Show known unfinished work separately from
unassessed work, which is not evidence of no implementation. A numeric percentage
requires a current, fully assessed finite scope and measures units, not effort or
an ETA. Otherwise say `percentage unavailable`; simple tasks need no invented
unit inventory. Components, historical counts and runtime qualification retain
separate proof boundaries. Current Task names the stage and next unmet condition.
Field three shows planning active/charged/4, implementation active/charged/16
including reviewers, lead 1 and total active/charged/21, plus effective native
total ceiling and open-slot usage. Active excludes proven quiescent workers; charged
retains unresolved reservations and jobs. If a bound worker disappears before
its first roster observation, active counts are unknown and new claims wait for
reconciliation. Stale observations are unknown. Explain
lower native limits and material dependencies without claiming spare capacity.
Keep the preparation target internal. Report a preparation gap only when
available workers are demonstrably waiting for eligible work to be prepared.
For explicit queue diagnostics, give planned, prepared (including serial) and
dispatchable counts separately. Label stale or unavailable readiness unknown.
Dependency-waiting plans are not ready, and ready work is not necessarily able to
launch now. Listed task IDs carry `[parallel]` or `[serial]`. Queue counts never
change product completion counts or their percentage meaning.
Use `None` for empty issue/help fields and label stale or unknown observations.

Use the combined heartbeat for periodic reports: thirty minutes by default, or
the explicitly selected shared interval. Without supported delivery, report about
every 30 minutes at ordinary execution opportunities. Also report at meaningful milestones,
including completed slices and substantial verified chunks, plus on request and
at handoff. Raise blocking requests for human help promptly. Do not repeat the
full report after minor checks or worker messages. Routine reports omit extra
tables, evidence inventories and unrelated resource thresholds unless requested.
There is one existing heartbeat timer, with no competing procedural reporting
clock or reporting process. The queue owns dispatch metadata, while product
completion continues to use existing accepted evidence. The scheduled review
may reuse a simultaneous progress report that covers the same observations.
Running `progress-report` leaves the token and its deadline intact.
Discard consumed or revoked tokens; reconcile an already-sent report or uncertain
dispatch before retrying. Required host updates remain separate. See the
[progress rules](references/implementation-loop.md#lightweight-progress).

The default verifier in `implement-test/scripts/verify_implement.py` checks the
physical Implement instruction closure using disposable tests. It can compare
an explicitly supplied installed copy; it does not run SDLC/runtime suites,
launch native workers or issue native-trial preflight authority. Source checks,
installed parity and actual native behavior are separate evidence boundaries.
Read [SKILL.md](SKILL.md) for the full interface and safeguards.

A stale ordinary registration may preserve its exact contribution with a
normal-hook preparatory commit, followed by a distinct current-base integration
allocation. Keep the old registration immutable and qualify the combined result
before product acceptance. See the [stale-contribution procedure](references/worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration).

## Checkpoint before exit or upgrade

A checkpoint pauses work without adding future restrictions. Record the reason,
scope and duration of each continuing limit. On either resume path,
[check the original instructions](references/checkpoint-handoff.md#scope-of-handoff-restrictions)
before carrying a limit forward. If an old test environment disappeared, an
already authorized disposable rebuild can supply fresh evidence. Preserve the
original trial, explicit limits and any unresolved effects.

Routine dependency downloads can proceed on start, continuation and takeover.
For example, if a package is missing from a local cache, fetch it from the
project's approved source and verify it against the lockfile. A previous
offline run describes that run. When a test must run offline, prepare its
inputs separately. Keep any explicit network limits in effect for their scope.

While the agent session is still available, request `$implement --checkpoint`.
Wait for the verified safe-to-exit report, then exit/upgrade. In a new session
opened in the same project, use `$implement --continue --takeover [project-folder]`.
In the same native session, `continue` and `--continue` resume its existing task. Checkpoints retain observed native session identity,
worktree ownership, pending deltas, budgets and queue references without committing
or resuming work. For cross-session queue carry-forward, the source seals only
after complete quiescence. If checkpointing already disarmed its heartbeat, the
same primary can reconcile, bind late handles, settle and seal its existing queue
without rearming or admitting work. An exact recorded-request receipt can be
read again but never authorizes dispatch. The new owner adopts that exact protected
snapshot after normal takeover and refreshes its roster. An empty new-session queue does
not erase prior ownership. See [handoff and discovery](references/checkpoint-handoff.md) for
private durable storage, ambiguity and missing-evidence rules. Helper support is
POSIX/Python 3.11+; copying skill files alone does not install sibling guidance.

`--continue` resumes the existing objective, including pending integration,
validation, commit, promotion and cleanup. It keeps working after reporting
status; neither a clean candidate nor a completed checkpoint ends the task.
Finish only when the full accepted objective and checks are complete, the user
stops or limits work, a binding control requires a stop, or concrete blockers
leave no authorized work able to proceed. A bounded slice divides the work;
it does not reduce the accepted objective.

### Accountable planning loop

The existing queue receipt journal now records backlog-area assignments,
bounded planner proposals, lead acceptance/correction, and coordination cycles.
A cycle links native dispatch bindings and queue revisions to a report and
persistent action obligations. The heartbeat consumes its token only with that
cycle receipt. See [ready queue](references/ready-queue.md) for exact payloads.
The managed Codex default permits 30 spawned threads, excluding the primary;
Implement caps its own workers at four planning and sixteen implementation.
A lower observed native limit continues to apply until fresh activation.
