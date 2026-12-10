# Implement procedure

One active lead owns scope, decisions, verification and serial integration.
Use native Git worktrees and existing project tools. No shared SDLC loop,
formal increment contract, engine, database or background scheduler is needed.

## Freeze the project and route writes

1. Read the accepted request, applicable instructions, relevant source and any
   private checkpoint. Clarify only material ambiguity. A small change needs
   no new procedure artifact as an admission requirement. Reuse existing
   delegation and implementation authority; never invent a default retry budget.
2. Freeze the selected project from the explicit target folder, otherwise the
   invocation working directory. Record the canonical repository-relative scope,
   repository identity, human outer checkout, current branch and exact starting
   commit in the existing private checkpoint. Changing cwd, entering a sibling project or invoking a
   repair skill does not retarget the task. Continuation preserves this boundary;
   an explicit wider-isolation instruction takes precedence. A repository-root
   target isolates the whole repository.
3. Route each authorized path using canonical, component-aware containment,
   not a textual prefix. Resolve existing paths and parents for new paths; inspect
   links and reject symlink escapes or a different repository. Inside the frozen
   project, use owned isolated candidates. Outside it, edit the corresponding
   path directly in the current human checkout, including sibling projects,
   shared files, documentation, generated outputs and skill/hook repairs. Read
   every affected project's instructions. This selects a destination, not new
   authority. Preserve current human edits, branch, HEAD and index; do not stage,
   commit or switch branches as a side effect. Recheck affected preimages before
   prepared edits and serialize overlapping writes. Outside-project work does
   not wait for selected-project completion, commits or worktree creation.
4. Before **selected-project writes**, create an owned baseline worktree at a
   unique path outside the human checkout with a unique branch, for example
   `git worktree add -b <task-branch> <absolute-task-path> <starting-commit>`.
   Reuse an existing owned worktree only after verifying its identity, inputs,
   writers and remaining work. Worktree creation needs no commit. If Git cannot
   provide isolation, stop affected writes and report the concrete prerequisite;
   do not fall back to editing the human checkout or initialize/commit it silently.
5. Keep that baseline clean and create a separate ephemeral integration candidate
   for the current slice. Read instructions at the destination, including project-specific files.
   Record the human and lead locations, branch, starting commit, scoped input
   identity and ownership in the existing private checkpoint. Keep task state
   outside the repository. Selected-project edits, spec publication, generated
   outputs and repairs belong in the candidate or assigned worker worktrees,
   never the persistent baseline. Outside-project files copied into a worktree
   are not writable maintenance targets. Use the current human checkout as source
   for outside-project repairs and installs, never its stale worktree copies.
   Give commands an explicit
   cwd; an inherited tool cwd may still point at the human checkout.
6. On explicit Codex start/continue, follow the
   [dispatch heartbeat](dispatch-heartbeat.md) procedure after reconciling task
   ownership. Arm the current native primary session with the default ten-minute
   interval, or the user's explicit integer selection from 1–60 minutes. Do not
   arm for status/help, workers or unsupported hosts; report unavailable setup
   honestly and retain ordinary coordination-point reviews.

Native worktrees have separate HEADs and indexes but share Git objects and refs.
Do not alter shared Git configuration, hooks or another branch as an isolation
shortcut. Use unique branches; never force a branch already checked out elsewhere.
The separate managed `$worktree` API remains explicit-only and is not required.
See the [official Git worktree documentation](https://git-scm.com/docs/git-worktree).

## Capture current inputs without freezing the human checkout

A dirty checkout is allowed. Capture only authorized selected-project changes;
outside-project changes stay in the human checkout. A request to implement does
not include unrelated dirt. If necessary
inputs cannot be distinguished, resolve that ambiguity before copying them.

- Start from the recorded commit, then transfer only the authorized working
  delta. Include scoped additions, modifications, deletions, renames, file modes
  and link targets; capture reviewed untracked source explicitly. Do not copy
  `.git`, secrets, unrelated files, caches or mutable environments. Treat ignored
  inputs as excluded unless they are explicitly identified as necessary source.
- Use a short capture window with before/after agreement over the source commit,
  scoped path set, types, modes and bytes. Verify the destination exactly matches
  that captured scope, including absence of deleted files. Preserve the input
  snapshot separately from subsequent edits. If relevant inputs change during
  capture, reject the mixed capture and retry from a coherent basis; do not ask
  the human to keep the whole checkout unchanged for the ensuing work.
- Preserve the human branch, files and index. Do not stage, stash, reset, switch,
  clean, commit or lock the human checkout under ordinary input capture. An
  explicitly authorized recovery may use the commit owner's exact human-capture
  allowance, preserving every unselected file/index entry. Read Git state without optional index
  refresh, such as with `GIT_OPTIONAL_LOCKS=0`, when byte preservation matters.
- After successful capture, work from that frozen input. Later human edits and
  commits are independent: do not repeatedly compare the human checkout or
  recapture it implicitly. Explicit new scope or necessary upstream changes
  require a deliberate new input snapshot with prior evidence retained.

For an existing in-place task, first quiesce its owned selected-project writers,
record and capture their authorized changes into the new worktree, then redirect
those workers and commands. Leave existing human-checkout changes intact.
Outside-project writers keep their authorized human-checkout destinations.
Isolation is not a restoration of the original baseline.

For older owned worktrees created under repository-wide isolation, preserve and
reconcile their authorized outside-project deltas promptly into the current human
checkout. Compare the actual recorded task/assignment inputs, changed result and
current destination, including uncommitted or captured inputs; HEAD alone is not
necessarily the task base. Resolve overlaps and validate before applying with
fresh destination preimages. Already-present results are no-ops. Record delivered
paths in the existing checkpoint and exclude them from selected-project slice
commits and later final delivery. Do not copy a whole tree, replay seeded dirt,
move human HEAD or wait for selected-project closure. Unknown attribution holds
only the affected delta. Retained registered workflows keep their explicit
owners and controls; this rule does not rewrite their records or allowances.

## Implement and keep useful parallel work moving

For multi-task work, use the accepted plan as the dependency-aware backlog.
Group cohesive acceptance criteria into a slice. Dispatch only within the open
slice; all ephemeral lanes must retire after baseline promotion before the next
slice opens. Preserve the original plan's units and denominator when grouping.
Native workers are optional;
without available authorized workers, the lead implements at the routed destination.
Use a soft ceiling of eight active workers and stricter actual host/task limits.
Follow global-context-management for memory and CPU admission; resource waits do
not prevent independent lightweight work. Before classifying a workload, read the
CPU Load Admission section of `references/host-memory.md` from the selected
global-context-management skill. That owner defines comparable workload evidence
and admission for unmeasured or newly combined work.

Each selected-project writing worker receives a **separate owned worktree**, exact goal, allowed
paths, interfaces, recorded starting inputs, required checks and stop conditions.
Seed it from the lead's recorded candidate, including necessary uncommitted
inputs, without making a commit. Retain that assignment snapshot: its full diff
from HEAD includes starting dirt and is not the worker's contribution. Read-only
reviewers may inspect an agreed candidate without their own writing worktree.

An authorized outside-project worker instead receives exact disjoint paths in
the human checkout, current preimages, required checks and stop conditions. Keep
inside-project writers in separate worktrees; split mixed assignments by their
write destinations. Serialize overlaps with other workers or human edits and
verify the actual human-checkout result, without an extra integration copy.

Tell workers they are not alone, must preserve others' changes, and must not edit
outside their assigned destination, expand scope, commit, move HEAD or start or
resume workers, including reviewers. Isolated workers must not deliver to the
human checkout. Workers request dispatch from the lead;
they may message an already-running assigned peer without waking an idle one.
Assign shared interfaces, lockfiles and generated outputs to
one owner. Use private dependency/build directories and distinct runtime resources
when tools would otherwise share writable state across worktrees.

### Dispatch ready work

Use the accepted plan as the complete backlog at its existing granularity; retain
its task IDs and links instead of copying every task into another ledger. Keep a
concise dispatch view in the existing checkpoint: task ID/title, prerequisites,
observed state and owner, plus a scarce resource or waiting reason when relevant.
If durable task state is unavailable, use existing conversation/tool state and
report the limitation; add no fallback queue file or launch gate.

Dependencies determine serial order; independent ready tasks within the current
slice run in parallel. The slice closure barrier bounds this dispatch loop;
capacity refill never opens the next slice before promotion and cleanup finish.
Derive readiness from current prerequisite acceptance, absence of conflicting
active assignments and current resource admission. A queued task may have an
intended owner; a saved "ready" label grants no launch authority. Do not add a
separate serial/parallel flag. Queue tasks are not automatically accepted slices
for progress reporting.

The lead owns every launch and follow-up/resume, including an existing reviewer;
reusing a handle consumes executing-worker capacity when it wakes. Record the
task assignment before launch and attach
the returned worker/job identity afterward. Reconcile ambiguous launches before
repeating them. On steering or resume, update affected dependencies and acceptance
assumptions, preserving earlier evidence and unaffected work. Missing, cyclic or
invalidated prerequisites hold only affected tasks and their successors; continue
unrelated ready work. Cancelled or superseded assignments keep resource ownership
until their jobs are demonstrably quiescent.

Revisit it at start/resume, steering, incoming task/review results, integration,
changed dependencies or resource availability, and before waiting or lengthy
lead work, and on a delivered native heartbeat. Follow
[dispatch heartbeat](dispatch-heartbeat.md) to reject stale context before this
review and acknowledge the exact pending token only after the review finishes.

1. Reconcile actual worker and owned-job state. Count executing delegated agents,
   including reviewers, researchers, descendants and workers supervising jobs,
   against the default soft ceiling of eight. The lead is outside that worker
   count but uses native and host capacity. Idle/completed handles are not
   executing workers, yet may consume native slots. Unknown jobs are not free
   capacity. Do not raise the soft ceiling without explicit user direction.
2. Find ready work: accepted prerequisites, clear ownership and available
   resources. Skip blocked entries. Prefer user priorities, work that unblocks
   dependencies and necessary reviews; use waiting age for otherwise comparable
   tasks. A dependency awaits lead acceptance, not merely a worker's pass report.
3. Dispatch useful independent tasks until no ready work fits the available
   worker, native and resource capacity. Reuse a quiescent handle through the
   supported follow-up/resume operation, or spawn within existing authority.
   Close handles no longer needed when controls exist. Do not wait for peers or
   a whole batch. A quiescent worker may take unrelated work while its previous
   result awaits review/integration; that result remains pending acceptance.
4. Serialize only the conflicting step: prerequisite edges, overlapping writes,
   lead integration or shared runtime resources. Sharing a feature or interface
   alone is not a serial dependency; freeze an agreed interface for independent
   consumers when useful. Keep resource-heavy launches queued while eligible
   light work follows GCM's existing classification and admission policy.
5. Before waiting, check once more for useful ready work. If none fits, continue
   useful lead work or wait for the needed result/resource event with bounded
   foreground waits. Reassess on return; do not busy-poll. Preserve owned-job
   cleanup and monitoring, and report the specific dependency or capacity limit.

Fill eligible capacity, not a quota: do not invent tasks or split cohesive work
solely to reach eight. Missing delegation means direct lead work. Help and status
remain read-only; pause/cancel/checkpoint stop new dispatch and disarm the
heartbeat. The native timer emits context only; this lead procedure owns every
launch. Add no separate scheduler, idle wakeup or additional resource ledger.

For example, contract A precedes API B and UI C; B and C both precede combined
check D. Independent documentation E can run alongside A. After A is accepted,
B and C can overlap; D waits for both. Task-list order alone creates no dependency.

This uses the ready/predecessor distinction illustrated by
[Python graphlib](https://docs.python.org/3/library/graphlib.html) and the bounded
capacity/refill principle illustrated by
[Airflow pools](https://airflow.apache.org/docs/apache-airflow/stable/administration-and-deployment/pools.html).
These are pattern references, not runtime dependencies or a new queue service.

## Integrate into the lead and validate

Workers return exact changed paths, their delta from assignment inputs, observed
checks and owned-job status. Reconcile uncertain effects and quiesce a worker's
writers before accepting its final snapshot. Inspect actual files and results;
a self-report alone is not acceptance.

Integrate selected-project deltas serially into the **lead worktree only**. Compare every returned change
against its assignment snapshot and the lead's current bytes. Preserve lead and
previously integrated changes; do not copy a whole worker tree or replay its
starting dirt. Check the complete delta for scope and conflicts before applying
it with no competing lead writer. For overlapping changes, resolve explicitly
and check the combined result. If inputs drift during application, stop and
reconcile; do not accept a partially applied result or overwrite new bytes.
Record accepted input/output identities so retrying a completed integration is a
no-op, not duplicate delivery. Uncommitted worker deltas need no worker commit.
Preserve existing committed branch history through a normal, exact-parent merge
in the candidate, owned by the commit transaction, only when its complete delta
fits the selected project and current allowance. Mixed historical commits cannot
replay outside-project changes into the slice. Preserve their history for the
proper reconciliation owner. Never default to cherry-pick.

Outside-project worker results already reside in the human checkout. Review
their exact delta and current bytes there, preserve concurrent changes and
record acceptance without copying them back from an isolated tree.

Run appropriate development checks, `code-review` and `align`. Repair confirmed
findings and rerun affected checks. Use `maintain-project-specs` at the routed
source location when accepted intent or proven delivery changes an existing canonical
pair. Workers return spec gaps to the lead; no new pair is required merely to
use Implement.

Long selected-project checks that require stable source run on a **separate frozen candidate**
captured once from owned work. Bind results to exact inputs and preserve that
candidate for the check's duration. Keep required end-of-check stability guards
on that candidate, not the human checkout or mutable lead. Other worktrees may
continue independently. Later edits require affected revalidation on a new
candidate; never relabel older results as covering them. Reuse sufficient current
evidence rather than repeating broad checks without a reason.

For outside-project work, validate the actual human-checkout bytes. A read-only
snapshot can bind a long check, but it is not a new edit destination or proof
that later human bytes passed. Recheck affected identities before claiming
coverage or installing; rerun affected checks after relevant drift. Do not freeze
the entire human checkout or unrelated implementation.

After combined validation, complete the [slice closure barrier](worktree-cleanup.md):
one selected-project local acceptance commit through the installed commit owner, exact
fast-forward promotion of the clean owned baseline, verified quiescence and
retirement of every ephemeral lane/ref. Persist interrupted transitions in the
existing checkpoint. No next-slice dispatch until that barrier is complete.
An explicit no-commit limit holds promotion; do not silently weaken it.
Outside-project changes are excluded from that commit and barrier; their direct
source edits and scoped validation need not wait for a finite slice allowance.

## Repair encountered skill defects and continue

When a skill, hook or helper used by the task fails or omits a necessary step,
use `troubleshoot` to establish the causal owner and correction. Reuse already
demonstrated causes without repeating experiments. Distinguish defects from
legitimate denials and optional improvements; never rewrite a guard to make an
operation pass. Discover the named skill on demand; report unavailable guidance
without inventing a replacement repair workflow.

Read and follow `references/skill-repair.md` from the selected
global-context-management skill's source or installed directory.
Checkpoint affected work and route canonical source by the frozen project
boundary: inside to an owned candidate, outside directly to the human checkout.
Entering the skill directory does not change that boundary. Then
use `align-skill` for changed skills and run the original regression plus affected
checks. Inspect installer effects, coordinate affected consumers, then use the
existing scoped installer. Verify source/installed bytes and modes, re-read
instructions or invoke the corrected helper, and observe the original path before
claiming recovery. Reload/trust requirements stay with the native setup owner.
Continue independent authorized work while an affected path is paused. Reuse task
authority without repeated permission; preserve failed trials, active mode,
acceptance criteria, issue budgets and checkpoint compatibility. This adds no
repair service, hook, installer or second ledger.

### Standing skill maintenance authority

When the user authorizes ongoing fixes and behavior changes to skills in the
same repository, reuse that permission for Implement and every other skill owned
by that repository. Verify the canonical source repository identity; an installed
copy or a similarly named folder does not establish ownership. Keep source,
documentation, eval and test edits at the destination selected by the frozen
project boundary. Outside-project skill changes are immediately visible in the
human checkout and do not wait for project completion or commit allocation.
Validate and reinstall changed skills from that reviewed source through the
existing scoped installer, coordinate shared
consumers, verify installed bytes and modes, and observe the changed guidance.
Do not ask again for each covered fix, behavior change, local acceptance commit
or reinstallation. A behavior change expressly covered by standing permission
does not need to be mislabeled as a defect to proceed.

Standing task authorization and finite commit allowances are separate. Use the
existing commit owner for any covered local commit, binding the maintenance unit to genuine
recorded root intent, exact paths and a finite allowance. A completed unit does
not revoke the standing permission; do not treat needing another allowance as
a reason by itself to request repeated user approval. Never reuse a consumed
allowance, enlarge an existing grant, fabricate receipts or bypass a denial.
For an authorized follow-up within an active task's scope, use the commit owner's
finite continuation allocation with the exact parent and current owner digests,
genuine current receipt, distinct accepted plan and new finite unit IDs. Retain
the returned immutable child path; register and accept its exact files through
the same owner. This is a new bounded allocation, not reuse of the completed
unit. It cannot widen project scope, capture the human checkout or reopen a
closed parent. Resume parent ownership before any active child, and close child
allocations before closing the parent.
If the supported owner cannot represent already-authorized work, report that
specific control limitation and preserve the candidate while independent work
continues; do not claim that the user has withheld permission.

Explicit read-only, no-commit, pause and scope limits still apply. This permission
does not expand application/backend scope, cover skills in another repository,
or grant remote publication, deployment, IAM or credential changes. Authorized
outside-project source edits in the human checkout require no new permission;
staging, commits and HEAD movement keep their separate authority owners.

## Continue, report and deliver

Continue until the whole accepted objective is complete or a concrete blocker
needs user input. Do not stop at one completed increment when eligible accepted
work remains. Preserve failures and explicit limits; a new session does not reset
spend. Use the lightweight report below for progress and status.

`continue`/`--continue` follow the [cross-session handoff](checkpoint-handoff.md)
procedure and verify the existing worktrees, checkpoint and owned processes before
resuming. Resume the first unfinished integration, validation, commit, promotion
or cleanup step and keep working; discovering a checkpoint or reporting status
alone does not satisfy `--continue`. `status` is read-only and starts no work or worktree. Help stops after
reading SKILL.md, before project inspection. Pause stops new launches and safely
checkpoints owned work; cancel uses exact owned cleanup controls and preserves
changes and evidence. Neither implies rollback, deletion or authority over other
sessions. Preserve dirty worktrees until their changes and evidence have a
verified destination; removal requires the existing cleanup authority and exact
owned scope.

`--checkpoint` follows that same handoff owner, stops new dispatch and preserves
verified quiescence, durable evidence and originating session identity. It ends
with a handoff report, never automatic continuation or CLI exit.
Disarm the heartbeat before pause, cancel, checkpoint or task completion; a
stored or already-delivered reminder cannot authorize further work. Native Stop
invalidation does not change the shared Stop decision or complete the objective.

At final selected-project delivery, reuse the user's recorded authority to
reconcile only its isolated task delta into the recorded human checkout.
Authorized outside-project changes are already delivered there; do not include
them in this delta or wait until this boundary to recover older owned changes.
If selected-project delivery was not authorized, retain its local result and
report that boundary; do not ask again when existing authority covers it.

1. Quiesce task writers and identify the accepted result and original captured
   inputs. Inspect the destination's current branch, HEAD, index and affected
   paths now, not throughout development. New commits on the same destination
   branch are normal; resolve a changed target branch before writing to it.
2. Compare captured inputs, the accepted lead result and current destination.
   Deliver only selected-project task changes, including additions, deletions and
   modes; exclude outside-project files, unchanged captured dirt and unrelated
   worker inputs. Treat already-delivered
   changes as no-ops. Prepare overlapping merges in an isolated candidate,
    preserve concurrent edits and validate the resulting combination. An unresolved
   content conflict needs a specific decision, not another blanket approval.
3. Preflight the complete proposed delta before any baseline write. Recheck exact
   destination preimages immediately before applying, preserving branch and index.
   If inputs drift, stop and reconcile without overwriting new work or blindly
   rolling back another writer. Do not claim partial application as delivery.
4. Verify the delivered paths and preservation of unrelated branch/index state, then report the
   actual destination and checks. Keep isolated results and evidence until every
   requested selected-project change has a verified destination. If reconciliation
   changes skill bytes already installed, align, validate and reinstall the
   reconciled version through its owner before claiming installed parity.

Use the owned local acceptance commit for exact fast-forward delivery only when
existing delivery authority covers HEAD movement, its complete delta is confined
to the selected project and the destination permits it. Recheck destination HEAD, affected source/index preimages
and unrelated remainder immediately before and after; disable autostash and
ignored-file overwrite. Divergence is reconciled and validated in isolation first.
No switch, reset, stash, push, PR or deployment is implied. Any authorized scoped
human-input capture uses the same commit owner; never repurpose whole-repository
staging to absorb unrelated projects. After verified delivery retire the task's
persistent baseline through the safe cleanup procedure.
Report source checks, installed parity, actual native behavior and live/release
proof separately. Historical SDLC records remain intact and inactive.

## Lightweight progress

Report about every 30 minutes of active work since the last full report, at
meaningful milestones (a complete lead-accepted slice or substantial verified
chunk), on request and at handoff. Coalesce related small completions; individual
tests, tool calls and worker messages are not milestones. Promptly surface a
blocker that needs human help. Required host updates remain separate and brief.

Start each report with **Report time:** followed by the user's laptop/workstation
local date, time, time-zone name and UTC offset, measured immediately before the
report. Read the local clock through an available read-only tool; do not reuse
the previous report's timestamp or infer the current zone from a profile. If the
execution host is remote, do not present its clock as the user's laptop clock.
Label unavailable laptop time or zone explicitly and report known progress
without guessing or blocking useful work. Help remains tool-free after SKILL.md
loads; this report rule does not apply to help.

Then use exactly these seven fields, normally one short line each. Example:

> Report time: 2026-12-06 18:00:00 PST (UTC−08:00), laptop local time.
>
> Done: 3/12 slices accepted locally; +1 since last report. Upload API implemented; full slice verification pending.
> Number of active workers: 3 (lead + 2 parallel implementers).
> Issues at the moment that is being resolved: Upload retry failure.
> Issues have been parked for your review later: 1 — retention policy choice.
> Current Task: Verify upload recovery.
> Next Task: Connect the upload WebUI.
> Any help from you needed: None; the policy decision can wait until review.

- **Done:** Give cumulative accepted slices and the change since the previous
  report, plus one short description of the latest meaningful work. Separate
  implemented or partially verified work from complete acceptance; do not omit
  substantial progress merely because no full slice closed. Count distinct
  accepted plan units once and preserve the denominator. Explain changed scope
  or reopened acceptance briefly. If a count or prior-report basis is missing,
  label it unknown or historical; do not invent a percentage or infer how many
  units are untouched. Include a proof limitation only when it changes the claim.
- **Number of active workers:** Count agents currently implementing or verifying
  their assigned implementation, once each, including the lead when doing that
  work. Count serial and parallel implementers; an optional short breakdown may
  clarify lead versus delegated work. Exclude review-only/research helpers,
  queued, idle and completed agents. Use a fresh available observation; label
  unavailable or stale counts. The dispatch ceiling still counts all executing
  delegated agents, including reviewers, and excludes the lead; this reporting
  field does not change launch limits or imply spare capacity.
- **Issues at the moment that is being resolved:** Name the issue actively under
  investigation or repair and its effect, or `None`.
- **Issues have been parked for your review later:** Give a concise count and
  description of deliberately deferred issues for later human review, or `None`.
  Keep unresolved acceptance obligations visible; parking does not waive them.
- **Current Task:** State what is being implemented or verified now. Label work
  waiting on a dependency as waiting, not running.
- **Next Task:** Name the next ready implementation task, or its unmet dependency.
- **Any help from you needed:** State the exact human input, review or action
  needed and what it blocks; otherwise say `None`. Do not repeat a resolved
  question or request permission already granted. An urgent blocked decision
  belongs here rather than only in parked issues.

Omit extra sections, tables, commit hashes, paths, test inventories and soft-limit
figures from routine reports unless the user requests them or a specific blocker
needs that detail. Keep the report time to one line and the seven fields concise.
Use existing timing, checkpoint and evidence context; add no reporting ledger,
script, timer, hook, background process or polling loop. Missing reporting data
does not block useful work. Status remains read-only and starts no workers;
help stops after loading SKILL.md. A final delivery or checkpoint may add its
required result or handoff link without turning routine progress into a long audit.
