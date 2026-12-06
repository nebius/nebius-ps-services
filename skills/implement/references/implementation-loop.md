# Implement procedure

One active lead owns scope, decisions, verification and serial integration.
Use native Git worktrees and existing project tools. No shared SDLC loop,
formal increment contract, engine, database or background scheduler is needed.

## Start and isolate

1. Read the accepted request, applicable instructions, relevant source and any
   private checkpoint. Clarify only material ambiguity. A small change needs
   no new procedure artifact as an admission requirement. Reuse existing
   delegation and implementation authority; never invent a default retry budget.
2. Identify the human checkout, selected project, repository and exact starting
   commit. Before **any repository write**, create an owned baseline worktree at a
   unique path outside the human checkout with a unique branch, for example
   `git worktree add -b <task-branch> <absolute-task-path> <starting-commit>`.
   Reuse an existing owned worktree only after verifying its identity, inputs,
   writers and remaining work. Worktree creation needs no commit. If Git cannot
   provide isolation, stop affected writes and report the concrete prerequisite;
   do not fall back to editing the human checkout or initialize/commit it silently.
3. Keep that baseline clean and create a separate ephemeral integration candidate
   for the current slice. Read instructions at the destination, including project-specific files.
   Record the human and lead locations, branch, starting commit, scoped input
   identity and ownership in the existing private checkpoint. Keep task state
   outside the repository. All edits, spec publication, generated outputs,
   fixes and skill repairs belong in the candidate or assigned worker worktrees,
   never the persistent baseline. Give commands an explicit
   cwd; an inherited tool cwd may still point at the human checkout.

Native worktrees have separate HEADs and indexes but share Git objects and refs.
Do not alter shared Git configuration, hooks or another branch as an isolation
shortcut. Use unique branches; never force a branch already checked out elsewhere.
The separate managed `$worktree` API remains explicit-only and is not required.
See the [official Git worktree documentation](https://git-scm.com/docs/git-worktree).

## Capture current inputs without freezing the human checkout

A dirty checkout is allowed. Inspect which current changes are authorized task
inputs; a request to implement does not include unrelated dirt. If necessary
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

For an existing in-place task, first quiesce its owned writers, record and capture
its current authorized changes into the new worktree, then redirect all workers
and commands. Leave existing human-checkout changes intact and explain that they
remain there. Isolation is not a restoration of the original baseline.

## Implement and keep useful parallel work moving

For multi-task work, use the accepted plan as the dependency-aware backlog.
Group cohesive acceptance criteria into a slice. Dispatch only within the open
slice; all ephemeral lanes must retire after baseline promotion before the next
slice opens. Preserve the original plan's units and denominator when grouping.
Native workers are optional;
without available authorized workers, the lead implements in its own worktree.
Use a soft ceiling of eight active workers and stricter actual host/task limits.
Follow global-context-management for memory and CPU admission; resource waits do
not prevent independent lightweight work. Before classifying a workload, read the
CPU Load Admission section of `references/host-memory.md` from the selected
global-context-management skill. That owner defines comparable workload evidence
and admission for unmeasured or newly combined work.

Each writing worker receives a **separate owned worktree**, exact goal, allowed
paths, interfaces, recorded starting inputs, required checks and stop conditions.
Seed it from the lead's recorded candidate, including necessary uncommitted
inputs, without making a commit. Retain that assignment snapshot: its full diff
from HEAD includes starting dirt and is not the worker's contribution. Read-only
reviewers may inspect an agreed candidate without their own writing worktree.

Tell workers they are not alone, must preserve others' changes, and must not edit
another checkout, expand scope, commit, deliver to the human checkout or start
or resume workers, including reviewers. Workers request dispatch from the lead;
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
lead work. These are active-session coordination points, not a polling timer.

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
remain read-only; pause/cancel/checkpoint stop new dispatch. No hook, background scheduler,
idle wakeup or additional resource ledger is introduced.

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

Integrate serially into the **lead worktree only**. Compare every returned change
against its assignment snapshot and the lead's current bytes. Preserve lead and
previously integrated changes; do not copy a whole worker tree or replay its
starting dirt. Check the complete delta for scope and conflicts before applying
it with no competing lead writer. For overlapping changes, resolve explicitly
and check the combined result. If inputs drift during application, stop and
reconcile; do not accept a partially applied result or overwrite new bytes.
Record accepted input/output identities so retrying a completed integration is a
no-op, not duplicate delivery. Uncommitted worker deltas need no worker commit.
Preserve existing committed branch history through a normal, exact-parent merge
in the candidate, owned by the commit transaction. Never default to cherry-pick.

Run appropriate development checks, `code-review` and `align`. Repair confirmed
findings and rerun affected checks. Use `maintain-project-specs` in the lead
worktree when accepted intent or proven delivery changes an existing canonical
pair. Workers return spec gaps to the lead; no new pair is required merely to
use Implement.

Long checks that require stable source run on a **separate frozen candidate**
captured once from owned work. Bind results to exact inputs and preserve that
candidate for the check's duration. Keep required end-of-check stability guards
on that candidate, not the human checkout or mutable lead. Other worktrees may
continue independently. Later edits require affected revalidation on a new
candidate; never relabel older results as covering them. Reuse sufficient current
evidence rather than repeating broad checks without a reason.

After combined validation, complete the [slice closure barrier](worktree-cleanup.md):
one scoped local acceptance commit through the installed commit owner, exact
fast-forward promotion of the clean owned baseline, verified quiescence and
retirement of every ephemeral lane/ref. Persist interrupted transitions in the
existing checkpoint. No next-slice dispatch until that barrier is complete.
An explicit no-commit limit holds promotion; do not silently weaken it.

## Repair encountered skill defects and continue

When a skill, hook or helper used by the task fails or omits a necessary step,
use `troubleshoot` to establish the causal owner and correction. Reuse already
demonstrated causes without repeating experiments. Distinguish defects from
legitimate denials and optional improvements; never rewrite a guard to make an
operation pass. Discover the named skill on demand; report unavailable guidance
without inventing a replacement repair workflow.

Read and follow `references/skill-repair.md` from the selected
global-context-management skill's source or installed directory.
Checkpoint affected work, repair canonical source in the owned isolated worktree,
use `align-skill` for changed skills and run the original regression plus affected
checks. Inspect installer effects, coordinate affected consumers, then use the
existing scoped installer. Verify source/installed bytes and modes, re-read
instructions or invoke the corrected helper, and observe the original path before
claiming recovery. Reload/trust requirements stay with the native setup owner.
Continue independent authorized work while an affected path is paused. Reuse task
authority without repeated permission; preserve failed trials, active mode,
acceptance criteria, issue budgets and checkpoint compatibility. This adds no
repair service, hook, installer or second ledger.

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

At final delivery, reuse the user's recorded authority to reconcile the complete
task-owned delta into the recorded human checkout. Until then, keep all repository
writes in owned worktrees. If delivery was not authorized, retain the local result
and report that boundary; do not ask again when existing authority covers it.

1. Quiesce task writers and identify the accepted result and original captured
   inputs. Inspect the destination's current branch, HEAD, index and affected
   paths now, not throughout development. New commits on the same destination
   branch are normal; resolve a changed target branch before writing to it.
2. Compare captured inputs, the accepted lead result and current destination.
   Deliver only task changes, including additions, deletions and modes; exclude
   unchanged captured dirt and unrelated worker inputs. Treat already-delivered
   changes as no-ops. Prepare overlapping merges in an isolated candidate,
    preserve concurrent edits and validate the resulting combination. An unresolved
   content conflict needs a specific decision, not another blanket approval.
3. Preflight the complete proposed delta before any baseline write. Recheck exact
   destination preimages immediately before applying, preserving branch and index.
   If inputs drift, stop and reconcile without overwriting new work or blindly
   rolling back another writer. Do not claim partial application as delivery.
4. Verify the delivered paths and preservation of unrelated branch/index state, then report the
   actual destination and checks. Keep isolated results and evidence until every
   requested change has a verified destination. If reconciliation changes skill
   bytes already installed, align, validate and reinstall the reconciled version
   through its owner before claiming installed parity.

Use the owned local acceptance commit for exact fast-forward delivery when the
destination permits it. Recheck destination HEAD, affected source/index preimages
and unrelated remainder immediately before and after; disable autostash and
ignored-file overwrite. Divergence is reconciled and validated in isolation first.
No switch, reset, stash, push, PR or deployment is implied. Any authorized scoped
human-input capture uses the same commit owner; never repurpose whole-repository
staging to absorb unrelated projects. After verified delivery retire the task's
persistent baseline through the safe cleanup procedure.
Report source checks, installed parity, actual native behavior and live/release
proof separately. Historical SDLC records remain intact and inactive.

## Lightweight progress

At start/resume, every complete lead-accepted slice, other meaningful acceptance,
blocker or scope changes, on request and at handoff, report what is known. During
sustained active work, also report about
every 30 minutes since the last full report, using normal execution opportunities.
This is not an exact schedule, idle wakeup or new polling loop. Reuse available
timing and checkpoint context; do not add polling or writes solely to track the
interval. Shorter host-required updates remain separate. Report actionable
blockers promptly rather than waiting for the half-hour interval. Normally use
five short lines after the time; compress a tiny task to one sentence. For example:

> Time: 4:22 AM PST (UTC−08:00)
> Done: 3/12 planned slices accepted locally; deployment unverified.
> Workers: 4 active / 8 soft limit (3 implementing, 1 reviewing); lead excluded.
> Active: login checks running; settings changes awaiting lead review.
> Blockers: upload work awaits its API; other tasks can continue.
> Next: integrate settings, then start the independent profile-list task.

- Prefix every progress/status report, including brief host-required updates,
  pause/cancel and completion/handoff reports, with the execution host's current
  local clock time and zone. Read the host clock at report time using an
  available tool; one fresh sample per report suffices. Include the numeric UTC
  offset and the host-provided zone label when available; the offset alone is
  sufficient when no label is exposed. Never infer an IANA zone from an
  abbreviation, substitute the user's location or reuse a prior report's time.
  Reflect zone/offset changes from the fresh reading. If the time or zone is
  unavailable, say so for that field and continue. Add no clock helper or
  persistent timestamp solely for reporting. Help still calls no tools.
- Use the accepted plan's units and name the scope basis and proof boundary when
  first established or changed. Count distinct units only after lead acceptance
  of their complete criteria. Partial implementation, test totals and worker
  self-reports do not add completions; no new receipt is required just to report.
- Reuse existing checkpoint IDs, evidence references and next steps at normal
  checkpoints. Establish a missing baseline once through bounded reads when
  useful, then apply accepted changes without recounting history. Do not create
  a second ledger, report file, schema, script, hook, timer or process.
- Preserve the denominator until scope changes; explain additions, removals or
  reopened acceptance. If later edits invalidate a completed unit, reopen it or
  explicitly label the older evidence basis. If the total is unknown, say
  "3 slices accepted; total not established." Do not infer the not-started count
  from the remainder or require a percentage or ETA.
- Active describes observed running, reviewing or integrating work. Label queued,
  resource-waiting and stale activity honestly. Report material blockers and the
  next useful action; missing reporting data is not an execution blocker.
- Include `Workers: N active / 8 soft limit` in full progress and status reports,
  using the current configured ceiling and the dispatch loop's counting rule.
  Take one available worker-status snapshot at report time; count each executing
  delegated agent once, including reviewers, descendants and workers supervising
  owned jobs. Exclude the lead and idle/completed handles. A role breakdown is
  optional when useful and supported; its categories must not double-count.
  Distinguish queued work and lower native/resource limits from the soft ceiling;
  the unused portion is not a promise of immediately available capacity. Report
  zero when verified; if observation is unavailable or incomplete, label the
  count unknown or partial. A reused older observation must say last observed,
  with its age or time. Never infer activity from allocated handles or the plan.
  Missing visibility adds no execution gate or polling loop; brief host-required
  updates may omit an unchanged count. Help still performs no worker inspection.
- Status uses the same report without writes, launches or a mandatory historical
  audit. Do not delay useful authorized work for reporting or weaken acceptance
  to improve the count. Help still stops before project inspection.
