---
name: implement
description: "Use only when explicitly invoked to implement an accepted request or plan with its selected project isolated in Git worktrees and authorized outside-project edits in the human checkout. Focused checks, review, alignment and manual checkpoint, local milestone delivery and resume. Optional authorized workers; no SDLC runtime or remote publication."
disable-model-invocation: true
---

# Implement

## Help

For `$implement --help` or `$implement -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization.

## Purpose

Implement accepted work with project-scoped isolation and a verifiable handoff across sessions.

## When To Use

Use only on explicit invocation for accepted coding work, checkpoint, local milestone delivery or resume.

## When Not To Use

Do not use for unrelated discussion, automatic shutdown, or remote publication.

## Inputs

Use the accepted request/plan, selected project, existing task state and owned worktrees.

## Agent Compatibility

Use `$implement` in Codex, `/implement` in Claude Code, or
`/skills:implement` in the Claude plugin. Use the current host's available tools,
authentication and permissions. This is an engineering procedure for an active
agent session; it requires no new runtime, SQLite database, registered engine
or background scheduler. Missing optional worker capability means the lead
works directly. Missing required access blocks only the affected work.

## Delivery checkout

A new session records the exact checkout where it starts. When invoked inside
an independent task worktree, that worktree is the session's human delivery
checkout. Write explicitly authorized shared-file changes there, outside the
selected-project worker commits. Deliver selected-project changes there through
the native milestone owner. On continuation use the recorded destination.
Discovering a checkpoint from a sibling worktree does not transfer its ownership.

At start, identify the project, feature branch and exact checkout, and say whether
the accepted request covers final local delivery. Record that decision with the task.
On resume compare the recorded destination with the current branch and checkout.
Report a changed destination or a read-only limit before promising delivery.

## Invocation Policy

Explicit invocation is required; keep `allow_implicit_invocation: false`.
One lead agent owns the accepted request, implementation decisions, verification
and completion. Freeze the selected project from the explicit target folder,
otherwise the invocation working directory, using its canonical repository-relative
scope. Writes inside it use owned isolated Git worktrees; authorized writes outside
it go directly to the corresponding paths in the current human checkout. This
includes source, documentation, generated files and skill repairs. Changing cwd,
entering a sibling project or invoking a repair skill does not retarget the task.
A repository-root target isolates the whole repository. Honor an explicit user
instruction for wider isolation; this routing rule expands no task authority.
The human checkout remains available for independent edits and commits.
Maintain one clean owned baseline worktree for the selected project. Independent
coding preparation may overlap accepted slices in isolated lanes with frozen
inputs and interfaces. Integrate, accept, commit and promote serially; reconcile
stale bases before acceptance and retire each slice's quiescent resources. Local
slice commits and exact task-owned cleanup are part of this procedure; a
read-only or explicit no-commit constraint still takes precedence.
The SDLC catalog is archived; preserve historical evidence without invoking
its former phases or treating them as Implement prerequisites.

## Public Interface

```text
$implement
$implement <implementation request>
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

- Bare invocation uses the current unambiguous plan. Resolve a missing or
  materially ambiguous objective before dependent work.
- An inline request supplies the scoped objective in the current project. Match
  the named actions before interpreting an inline request. Both reporting actions
  are observations, including when no task is found. Reject incompatible flags.
- `--test-in-container` explicitly selects `test-software-in-container` for
  [disposable deployment checks](references/implementation-loop.md#optional-container-testing).
  Default to installation and smoke checks for a package. Use source tests
  for a source-only change. Honor a narrower request. No live deployment.
  Use once in the positions shown above. Only start and continuation accept
  it. Help stays tool-free. Reject incompatible combinations before acting.
- `continue` and `--continue` resume only a task owned by the current native
  session, checking its recorded files, checkpoint and jobs. Do not discover or
  contact other sessions. If no resumable same-session task is established,
  tell the user to use `$implement --continue --takeover`; do not escalate.
- On either continuation path, [release paused work](references/ready-queue.md#release-paused-work)
  after verifying ownership. Treat the request as permission to resume.
  [Reassess handoff limits](references/checkpoint-handoff.md#scope-of-handoff-restrictions)
  against current instructions. A checkpoint creates no future prohibitions. Clear
  resolved holds, implement missing prerequisites and dispatch ready work now.
  Routine dependency downloads are in scope for authorized builds and tests.
  Keep an offline requirement limited to the actions it actually covers.
- `--continue --takeover` automatically discovers the other session for the
  current project's recorded task, requests its checkpoint/release, verifies
  quiescence and transfers ownership before continuing here. No session ID is
  required. `--takeover` requires `--continue` or `--deliver`. Help, reporting actions and quoted
  examples never authorize takeover. Resolve genuinely ambiguous tasks instead
  of choosing by title or recency. Preserve all explicit limits.
  Distinguish source release communication from source-state writes and receiver
  transfer; a read-only source mode alone does not prohibit permitted coordination.
  After an in-place restart or intervening human commits, verify directory
  continuity and the released branch and commit before each owner transfer.
  Preserve forward commits, staging and edits. Follow the
  [restart checks](references/checkpoint-handoff.md#restart-and-human-commits).
- `--deliver` pauses new development, finishes started work, validates and
  delivers one milestone to the recorded local feature branch, then retires
  verified task resources and saves a resumable handoff. Only the owning
  session acts unless `--deliver --takeover` explicitly acquires the task.
  Follow [milestone delivery](references/milestone-delivery.md) before acting.
  Reject all other combinations. Never infer delivery from examples or timing.
- `--restore-delivery-branch <preservation-checkout>` restores a manually
  paused task's recorded feature branch in its original checkout before
  delivery. Require a resumed milestone, the current owner's explicit
  authorization and a verified preservation sibling. Follow
  [branch recovery](references/milestone-delivery.md#restore-the-recorded-branch).
- `--relocate-delivery <new-checkout>` moves the current owner's delivery checkout
  to a sibling after a verified manual checkpoint or a paused milestone. Use the
  [relocation procedure](references/milestone-delivery.md#relocate-a-paused-milestone).
  Keep isolated work and the queue paused. Reject other flags.
- After verified delivery, both continuation paths use the
  [one-use release](references/milestone-delivery.md#continue-after-delivery)
  before creating fresh isolation. Ordinary checkpoint rules stay unchanged.
- `--checkpoint` stops new dispatch, reconciles owned work and atomically saves a
  durable private handoff for a new session. Separate temporary stop instructions
  from continuing limits and missing evidence. It does not exit the CLI or resume
  implementation; report safe to exit only after verified quiescence and storage.
- `progress-report` returns the workstation timestamp and the existing eight
  progress fields on demand. Read current evidence without dispatch, heartbeat
  acknowledgment or a change to the reporting interval.
- `status` returns [local delivery status](references/implementation-loop.md#local-delivery-status):
  recorded and observed destinations, final-delivery authority, verified result,
  blockers and the PR handoff. Both reports are read-only.
- `pause` stops new launches and safely checkpoints owned work. `cancel` stops
  exact owned work through its normal controls and preserves candidates/evidence.
- The optional folder selects the project; a new task defaults to its invocation
  working directory. Same-session continuation and takeover preserve the recorded
  project boundary. A folder is not a session selector.
  No private run ID or user-authored configuration is required.
- These actions are instructions for the current agent, not commands for an
  engine or background service. There are no runner or workspace aliases.

## Required Reads

Read applicable instructions, the accepted request or plan, and relevant code,
tests and project documentation. Follow the self-contained
[implementation procedure](references/implementation-loop.md). Do not require
a formal increment contract, SDLC phase artifacts or a new plan document before
ordinary coding. Use a short plan only when it helps the actual task.

Use `global-context-management` for concise checkpoints and host resources.
For a supplied design or durable product behavior, the lead uses `maintain-project-specs`
to establish or update the canonical pair. A bounded formatting or maintenance fix can
use its accepted inline checks. Workers return gaps and evidence to the lead.

For checkpoint, continuation or preparing to exit an active Implement task, read
[checkpoint and handoff](references/checkpoint-handoff.md). Request checkpoint
before exiting; preserve the observed native session ID as context, not authority.
Before slice closure, final delivery or recovery of accumulated worktrees, read
[safe worktree cleanup](references/worktree-cleanup.md). Between deliveries the baseline stays for
the task; retire the completed slice's ephemeral lanes without disturbing
unrelated isolated preparation.

## Writes

Route each authorized write by the frozen selected-project boundary: inside to
an owned candidate/worker worktree, outside directly to the human checkout.
Resolve canonical containment and preserve human content, branch and index;
outside edits do not stage, commit, move HEAD or wait for selected-project closure.
Explicit checkpoint exports use private Implement handoff storage outside Git;
ordinary rolling state uses the injected current-session file. Never write
another session's task state.

## Process

Run the [blocker resolution loop](references/implementation-loop.md#resolve-blocked-work)
whenever a prerequisite, test or evidence check stalls, including on resume.
Trace the cause, design the repair, implement it and verify the original goal
before parking or releasing work. Continue independent tasks throughout.

For the lead and each coding worker, follow [testing each behavior](references/implementation-loop.md#testing-each-behavior)
before changing code. Identify affected tests, demonstrate the missing behavior,
implement it and retest. Verify regressions and applicable coverage on the combined
candidate before acceptance. Keep this loop inside Implement.

Follow the implementation procedure; checkpoint/continue also load their focused
handoff reference. The lead reconciles ownership before dispatch or transfer.
On Codex, use the [ready queue](references/ready-queue.md) to reserve managed
launches and preserve attempts; the same heartbeat requests refill and reporting.
Target ten genuinely ready coding tasks, including prepared serial work. Keep
planned, ready and dispatchable-now counts distinct. Scan accepted work beyond
the current slice; when short, do or queue the specific missing-contract or
unblocking action. Queue counts are separate from product completion.
On Codex, explicit start/continue arms one native progress and dispatch heartbeat:
thirty minutes by default, or an explicitly requested integer interval of 1–60
minutes in normal language for both obligations. Read
[combined heartbeat](references/dispatch-heartbeat.md) for the
private start, review acknowledgment and stop procedure. Explicit start/continue
and standing root-user approval cover reviewing the exact required Implement
heartbeat definitions and trusting/enabling them through supported native
controls. Carry out covered actions without repeated operator confirmation or
default operator status-check requests. If those controls are unavailable,
report the capability boundary and continue ordinary dispatch reviews; preserve
native hash review, trust requirements and evidence of actual delivery.
This adds no public action or flag. Delivery waits for a safe boundary during
active work; it never wakes an idle conversation. Claude heartbeat activation is
unsupported. The queue helper is Codex-only too; on unsupported hosts, continue
ordinary lead work without claiming queue admission or native enforcement.

## Idempotency

Reconcile prior effects before retry. Handoff saves compare the prior digest;
identical retries complete durability without replacing the recorded snapshot.

## Failure Handling

Preserve work and budgets. Report unknown jobs or uncertain publication honestly;
reread and reconcile rather than overwriting, relaunching or claiming safe exit.

## Must Not

Do not treat handoff metadata as current authorization, acceptance or job status.
Do not exit/upgrade the host, auto-resume, commit or delete work to checkpoint.

## Completion Criteria

Implementation finishes only when the full accepted objective reaches its required proof boundary. Selecting a bounded slice divides work; it does not reduce accepted scope. Checkpoint finishes with
a reread durable handoff and an honest quiescence report; it is not task completion.

After each unit's implementation, checks, review and alignment, reassess the
remaining accepted scope and execute the next ready authorized unit in the same
active session. A passing test, completed feature or checkpoint is not a reason
to send a final response or require another `--continue` prompt. If one item is
blocked, continue independent authorized work that can proceed.

An explicit milestone delivery limits this turn to started work and delivery.
It suspends queue refill and continuous dispatch. In PREPARING_DELIVERY
use only authorized read-only planners for existing drafts, or lead review.
Preserve reviewed plans and every variant before cleanup. DELIVERING
suspends every new assignment. Stop after its verified
handoff or a reported hold. Report completion only when the full objective
has passed final acceptance and the owner has verified terminal closure.

Before ending, establish one of these boundaries:

- The full accepted objective and its required verification are complete.
- The user explicitly stops, pauses, cancels or limits the work.
- A binding host control, safety boundary or explicit task limit requires a stop.
- Concrete blockers leave no remaining authorized work able to proceed.
  An empty ready queue alone cannot establish this. Check the remaining
  accepted scope and separate local implementation from external qualification.

Otherwise return to the implementation procedure. Keep the broader objective,
completed work, remaining work and actual blockers in the durable checkpoint.
Use the host's continuation or compaction mechanism when needed; do not invent
a one-feature, one-turn or context-size budget. An actual interruption preserves
unfinished status and never implies completion or unattended background work.
At a real stop, report its exact reason and remaining work; do not claim success
for a partial objective.

## Output Contract

Use the concise progress rules below; checkpoint also returns the handoff path,
observed session identity when available, exit readiness and resume instruction.

## Delivery

Before selected-project writes, create or verify an owned lead worktree using
native Git. Record its exact starting inputs and use a separate worktree for
each selected-project writing worker. Authorized outside-project workers may
edit exact disjoint paths in the human checkout; serialize overlaps. Follow the
procedure for scoped input capture, integration and validation of the actual
destination bytes. A dirty human checkout is allowed; never require it to stay
unchanged during implementation or long checks.

Use existing project tools, make focused changes, run appropriate checks,
review the diff and align affected documentation and interfaces. Continue until
the accepted request is complete or a concrete blocker needs user input. Keep
the architecture to native Git, the active lead, a concise checkpoint and the
bounded Python queue; no database service or background scheduler is required.

When cumulative queue history reaches storage pressure, use the same private
owner's bounded archival transition after verified worker quiescence and
settlement. Preserve immutable history, carry current obligations and retain
shared family roots through takeover; never reset budgets or increase caps.
`archive_no_reclaim` requires resolving the actual retained obligation. Follow
[immutable history](references/ready-queue.md#immutable-history-and-bounded-current-projection);
archival grants no dispatch or reporting credit.

For encountered skill, hook or helper defects or missing required steps, use
`troubleshoot` for causal diagnosis and global-context-management's existing
source-first repair procedure. Route canonical source repairs by the frozen
project boundary, use `align-skill` for skill changes, validate, install from the
reviewed source through the scoped installer and verify the
corrected path before resuming. Preserve legitimate guards, evidence and budgets;
reuse existing authority and coordinate consumers of shared installed code.

Reuse standing user authorization for fixes and behavior changes to Implement
and other skills owned by the same repository, including scoped reinstallation
and any separately covered local commits. Outside-project source edits proceed
directly in the human checkout without waiting for a selected-project commit
allowance. Do not ask again for a skill change or commit already covered by
that authorization. Follow the procedure's
[skill maintenance rules](references/implementation-loop.md#standing-skill-maintenance-authority)
to bind exact scope through the existing commit owner and preserve explicit limits.

Native workers are optional. Reuse existing delegation authority; do not ask
again when it covers the assignment. The Codex queue admits up to four planning
and sixteen implementation reservations (coding and review), plus one lead:
twenty managed workers and twenty-one managed total. Fresh complete rosters,
native open-handle capacity and resource checks may impose stricter limits.
Charge owned jobs and uncertain starts; reserve exact handles before reuse. It does
not intercept native calls outside this workflow. The lead owns every spawn or
reactivation; workers do not delegate. Reserve before native dispatch and retain
unknown outcomes until proven quiescent. Follow the [dispatch loop](references/implementation-loop.md#dispatch-ready-work)
and [queue procedure](references/ready-queue.md). Refill real coding preparation
at coordination points and before waiting; scan the remaining accepted backlog
beyond the current slice. Name and perform or queue the concrete action behind
a shortfall, without inventing tasks or trivial splits to reach ten.
Reuse quiescent workers only when their actual role, mode and tools permit the
new assignment. A follow-up cannot turn a read-only planner into a coding worker.
Serialize actual dependencies/conflicts and integration,
and preserve proposed results until lead acceptance. The heartbeat prompts this
review; it never launches workers or creates unattended continuation.
Skills supply on-demand guidance.

## Boundaries

- Preserve unrelated files, Git history, staging, failed evidence and
  explicit limits. Do not reset, stash, switch or absorb unrelated work.
- Reconcile uncertain prior effects and active writers before replacing them.
  A new session or renamed issue does not replenish an explicit budget. Do not
  invent retry counts, time limits or repair budgets when none were specified.
- Retained engine records remain historical evidence. Do not rewrite databases,
  resume old schedulers or treat imported work as accepted. Transition only at
  an authorized, verified quiescent boundary.
- Native Git worktree creation for isolation is part of Implement. Manual
  `$worktree` actions remain explicit-only; do not invoke their separate managed
  add/integrate/remove API or archived execution machinery implicitly.
- Integrate selected-project worker changes only into the owned integration
  candidate. Deliver its task delta at authorized milestone or final delivery, preserving
  concurrent destination content and staging. Authorized outside-project edits
  are already in the human checkout; reconcile older owned outside-project
  worktree changes there promptly against their actual task inputs, then exclude
  them from selected-project commits and later delivery. Local commits use the
  existing commit owner with finite allowances and exact scope, never a fabricated
  root grant. Outside edits grant no automatic staging, commit or HEAD movement.
- Local acceptance and history-preserving integration do not authorize push,
  PRs, remote merge, release, deployment or cloud changes.
- Required development checks remain mandatory. Optional unrequested UAT is
  not an added gate; requested live or release proof remains separate.
- Progress hooks are report-only. At voluntary Stop the synchronous Codex
  arbiter also checks whether the lead has a concrete coordination action.
  The combined Codex heartbeat asks the lead to
  review queue refill and dispatch and issue one eight-field progress report from
  the same observations; only the lead may launch work after current ownership and
  resource checks. Recheck active epoch, generation and pending token before
  acting; acknowledge only after the actual review, dispatch decision and report.
  Discard consumed tokens and reconcile uncertain effects before retrying.
  Pause, cancel, checkpoint
  and completion disarm it. Native lifecycle invalidation preserves user stops;
  compaction does not rearm it. No idle wakeups or operating-system popups are
  promised. Existing authentication and security guards remain enforced.

## Validation and Output

Use `code-review` and `align` for the changed scope. Report what changed, actual
checks and outcomes, and any remaining work or limitation. Distinguish worker
activity from queued work and local verification from installed/native proof.
A worker report alone is not acceptance; inspect its actual changes and results.

Use the combined heartbeat for periodic reporting during active Codex work:
30 minutes by default, with any explicitly selected interval applying to both
reporting and dispatch review. Keep no competing reporting clock. Without
supported heartbeat delivery, report about every 30 minutes at ordinary execution
opportunities. Also report at meaningful milestones,
including a complete lead-accepted slice or substantial verified chunk. Use this
format on `progress-report` and for progress at handoff. Delivery-only `status`
uses its own short report. Promptly surface help needed to unblock work.
Prefix each report with **Report time:** and a fresh reading of the user's
laptop/workstation date, local time, time zone and UTC offset. If that clock is
unavailable, say so; never label a remote execution clock as the laptop clock.
Then use exactly eight short fields in order.
**Work this interval**, **Done**, **Number of active workers**, **Current issues**,
**Parked issues**, **Current Task**, **Next Task**, **Any help from you needed**.
Lead with confirmed coding starts and accepted coding results since the last
report, even when all workers have finished. Distinguish retries, planning and
review. Use unknown for missing evidence. Show queue depth only for explicit
queue diagnostics. Flag a preparation gap only when verified idle capacity is
waiting for work to be prepared. Name the actual constraint and next action.
Done names the authorized design criteria or bounded request checks, current
complete/partial/blocked/not-started/unassessed counts, known unfinished work and
change since the last report. Unassessed means unknown evidence, not no work.
Use a completion percentage only for a current, fully assessed finite scope;
it measures units, never effort or time. Otherwise say `percentage unavailable`.
Keep components, historical rollups and runtime qualification separate. Current
Task names the delivery stage and next unmet condition. Field three shows planning
active/charged/4, implementation active/charged/16 including reviewers, lead 1,
total active/charged/21 and effective native ceiling/open-slot usage. Active
excludes proven quiescent workers; charged retains unresolved reservations and jobs.
Report stale observations as unknown and lower native limits explicitly.
Listed task IDs carry `[parallel]` or `[serial]`. Never count queue tasks as accepted
product units. Reporting changes no acceptance or
launch authority and requires no new inventory for a simple task.
Keep routine reports concise, with no extra tables, proof inventories or unrelated resource
figures unless requested. Do not repeat them after minor checks or
worker messages. Required host updates remain separate. Follow the
[progress rules](references/implementation-loop.md#lightweight-progress).
Reporting adds no runtime or execution gate; `status` remains read-only.

## Continuous coordination

Follow the [task dispatch loop](references/task-dispatch-loop.md) on each
implementation start or continuation. Review the selected project's nested
docs, trace accepted criteria to source and verification, and bind the full
reviewed catalog to the queue. Reuse current assessment on unchanged inputs.
The Codex Stop arbiter checks the same criterion coverage before voluntary
disarm and asks the lead to continue actionable work in the active turn.

During ordinary development, at start/resume, results, dependency/resource changes, heartbeat delivery and
before waiting or lengthy lead work, use the typed cycle procedure in
`references/ready-queue.md`. Plan across distinct accepted backlog areas with
up to four planners returning one to three contracts or specific blockers.
When the coding buffer is short, fill available planning slots with useful
independent areas before lengthy lead work, or record each uncovered area's
specific blocker and next action. One active planner does not explain spare
slots. Respect actual native, resource, storage and serial limits; never invent
work to fill a pool. Follow the coverage rules in `references/ready-queue.md`.
Treat lead-owned publication, input binding and acceptance preparation as work
to assess for delegation, not as a reason to leave planners idle indefinitely.
Use spare planners for distinct publication drafts, exact source/generator
closure or acceptance evidence preparation. The lead retains final decisions
and canonical writes. Do not replan a closed packet: prepare its actual missing
prerequisite, then publish, decide and dispatch it at the next opportunity.
When no independent preparation is possible, retain the specific external input
or serial dependency and perform the next authorized lead action.
Process each result at the next opportunity, queue accepted contracts immediately,
and dispatch compatible work while replenishing toward ten. Ten is a target,
not a launch prerequisite. Carry every unresolved action into the next cycle.
Existing tool events also surface coordination debt between periodic reports:
stale observations, returned results, useful uncovered planning capacity and
dispatchable work. Reconcile the current facts before acting. Prioritize settling
and deciding returned plans, publishing usable contracts and dispatching coding
before lengthy unrelated lead work; repeated planning is not a substitute.
These bounded, deduplicated notices add no timer, launch authority or tool gate.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
