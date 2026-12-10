---
name: implement
description: "Use only when explicitly invoked to implement an accepted request or plan with its selected project isolated in Git worktrees and authorized outside-project edits in the human checkout. Focused checks, review, alignment and manual checkpoint/resume. Optional authorized workers; no SDLC runtime or remote publication."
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

Use only on explicit invocation for accepted coding work or its checkpoint/resume.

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
Maintain one clean owned baseline worktree for the selected project. Each slice uses an
ephemeral integration candidate and any authorized worker worktrees. Accept,
commit, promote and retire that slice before opening the next slice. Local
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
$implement --checkpoint [project-folder]
$implement status [project-folder]
$implement pause [project-folder]
$implement cancel [project-folder]
$implement -h
$implement --help
```

- Bare invocation uses the current unambiguous plan. Resolve a missing or
  materially ambiguous objective before dependent work.
- An inline request supplies the scoped objective in the current project.
- `continue` and `--continue` resume remaining accepted work after checking current files,
  available checkpoints and owned processes. Preserve any explicit limits.
- `--checkpoint` stops new dispatch, reconciles owned work and atomically saves a
  durable private handoff for a new session. It does not exit the CLI or resume
  implementation; report safe to exit only after verified quiescence and storage.
- `status` reports observed progress and blockers without starting work or
  changing state.
- `pause` stops new launches and safely checkpoints owned work. `cancel` stops
  exact owned work through its normal controls and preserves candidates/evidence.
- The optional folder selects the project; a new task defaults to its invocation
  working directory. Continuation preserves the recorded project boundary.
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
The lead uses `maintain-project-specs` when accepted intent or proven delivery
changes an existing canonical pair. Do not create a new specification pair just
to implement a small change. Workers return gaps to the lead.

For checkpoint, continuation or preparing to exit an active Implement task, read
[checkpoint and handoff](references/checkpoint-handoff.md). Request checkpoint
before exiting; preserve the observed native session ID as context, not authority.
Before slice closure, final delivery or recovery of accumulated worktrees, read
[safe worktree cleanup](references/worktree-cleanup.md). The baseline stays for
the task; all ephemeral lanes are empty at each completed slice boundary.

## Writes

Route each authorized write by the frozen selected-project boundary: inside to
an owned candidate/worker worktree, outside directly to the human checkout.
Resolve canonical containment and preserve human content, branch and index;
outside edits do not stage, commit, move HEAD or wait for selected-project closure.
Explicit checkpoint exports use private Implement handoff storage outside Git;
ordinary rolling state uses the injected current-session file. Never write
another session's task state.

## Process

Follow the implementation procedure; checkpoint/continue also load their focused
handoff reference. The lead reconciles ownership before dispatch or transfer.
On Codex, explicit start/continue arms the native dispatch heartbeat: ten minutes
by default, or an explicitly requested integer interval of 1–60 minutes in normal
language. Read [dispatch heartbeat](references/dispatch-heartbeat.md) for the
private start, review acknowledgment and stop procedure. Explicit start/continue
and standing root-user approval cover reviewing the exact required Implement
heartbeat definitions and trusting/enabling them through supported native
controls. Carry out covered actions without repeated operator confirmation or
default operator status-check requests. If those controls are unavailable,
report the capability boundary and continue ordinary dispatch reviews; preserve
native hash review, trust requirements and evidence of actual delivery.
This adds no public action or flag. Delivery waits for a safe boundary during
active work; it never wakes an idle conversation. Claude heartbeat activation is
unsupported.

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

Before ending, establish one of these boundaries:

- The full accepted objective and its required verification are complete.
- The user explicitly stops, pauses, cancels or limits the work.
- A binding host control, safety boundary or explicit task limit requires a stop.
- Concrete blockers leave no remaining authorized work able to proceed.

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
the architecture to native Git, the active lead and a concise private checkpoint;
no registered engine, database or background scheduler is required.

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
again when it covers the assignment. Use a default soft ceiling of eight
executing delegated workers, subject to stricter host, scope and resource limits.
Count reviewers and workers supervising owned jobs; the lead is outside this
worker count but still consumes native and host capacity. Recheck the existing
task queue at coordination points and before waiting or lengthy lead work;
promptly fill available capacity with useful independent tasks. Do not wait for
an entire batch or let a blocked queue entry delay unrelated ready work. Serialize
only actual dependencies, conflicting writes/resources and lead integration.
Follow the procedure's [dispatch loop](references/implementation-loop.md#dispatch-ready-work).
Reuse quiescent workers. The heartbeat prompts a review, never a worker launch;
add no separate scheduler, busy polling or unnecessary tasks.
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
  candidate. Deliver its task delta at authorized final delivery, preserving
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
- Progress hooks are report-only. The separate Codex heartbeat asks the lead to
  review dispatch; only the lead may launch work after current ownership and
  resource checks. Recheck active epoch, generation and pending token before
  acting; acknowledge only after the actual review. Pause, cancel, checkpoint
  and completion disarm it. Native lifecycle invalidation preserves user stops;
  compaction does not rearm it. No idle wakeups or operating-system popups are
  promised. Existing authentication and security guards remain enforced.

## Validation and Output

Use `code-review` and `align` for the changed scope. Report what changed, actual
checks and outcomes, and any remaining work or limitation. Distinguish worker
activity from queued work and local verification from installed/native proof.
A worker report alone is not acceptance; inspect its actual changes and results.

Report about every 30 minutes of active work and at meaningful milestones,
including a complete lead-accepted slice or substantial verified chunk. Also
report on request and at handoff; promptly surface help needed to unblock work.
Prefix each report with **Report time:** and a fresh reading of the user's
laptop/workstation date, local time, time zone and UTC offset. If that clock is
unavailable, say so; never label a remote execution clock as the laptop clock.
Then use exactly seven short fields: **Done**, **Number of active workers**,
**Issues at the moment that is being resolved**, **Issues have been parked for
your review later**, **Current Task**, **Next Task**, **Any help from you needed**.
Done gives cumulative accepted slices and progress since the last report,
distinguishing partial implementation from full acceptance. Count agents actually
implementing, including the lead when implementing; exclude read-only helpers.
Keep routine reports concise, with no extra tables, proof inventories or soft-limit
figures unless requested. Do not repeat them after minor checks or
worker messages. Required host updates remain separate. Follow the
[progress rules](references/implementation-loop.md#lightweight-progress).
Reporting adds no runtime or execution gate; `status` remains read-only.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
