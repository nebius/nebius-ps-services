---
name: implement
description: "Use only when explicitly invoked to implement an accepted request or plan in the current checkout with focused checks, review and alignment. Optional authorized workers; no formal SDLC or runtime required. Not remote publication."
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
and completion. Implement is ordinary coding in the current checkout. The SDLC catalog is archived; preserve historical evidence without invoking
its former phases or treating them as Implement prerequisites.

## Public Interface

```text
$implement
$implement <implementation request>
$implement --continue [project-folder]
$implement status [project-folder]
$implement pause [project-folder]
$implement cancel [project-folder]
$implement -h
$implement --help
```

- Bare invocation uses the current unambiguous plan. Resolve a missing or
  materially ambiguous objective before dependent work.
- An inline request supplies the scoped objective in the current project.
- `--continue` resumes the full remaining accepted objective after checking
  current files, available checkpoints and owned processes. Preserve explicit
  limits and start the next ready authorized work in this session.
- `status` reports observed progress and blockers without starting work or
  changing state.
- `pause` stops new launches and safely checkpoints owned work. `cancel` stops
  exact owned work through its normal controls and preserves candidates/evidence.
- The optional folder defaults to the current project. No private run ID or
  user-authored configuration is required.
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

When task-related linked worktrees exist or cleanup is requested, read
[safe worktree cleanup](references/worktree-cleanup.md). Check cleanup after
verified integration, on resumption and before overall completion. Retain active,
unintegrated, dirty or uncertain candidates; cleanup never narrows the accepted
objective or prevents independent ready work from continuing.

## Delivery

Work directly in the current authorized checkout using existing project tools.
Inspect the relevant code, make focused changes, run appropriate checks, review
the diff and align affected documentation and interfaces. Continue until the
accepted request is complete or the completion check below establishes a real
stop boundary. No separate integration branch, registered engine, database or
worktree is required.

Native workers are optional. Reuse existing delegation authority; do not ask
again when it covers the assignment. Use a default soft ceiling of eight
active workers, subject to stricter host, scope and resource limits. The lead
owns shared decisions and serial integration. Skills supply on-demand
engineering guidance; they are not scheduling services.

## Continuation and completion

Recover the full accepted objective before choosing a bounded work unit. A
project handoff saying "select one bounded feature" describes how to divide work;
it does not narrow the user's scope. Only an explicit user limit makes that unit
the whole request.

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

## Boundaries

- Preserve unrelated files, Git history, staging, failed evidence and
  explicit limits. Do not reset, stash, switch or absorb unrelated work.
- Reconcile uncertain prior effects and active writers before replacing them.
  A new session or renamed issue does not replenish an explicit budget. Do not
  invent retry counts, time limits or repair budgets when none were specified.
- Retained engine records remain historical evidence. Do not rewrite databases,
  resume old schedulers or treat imported work as accepted. Transition only at
  an authorized, verified quiescent boundary.
- Manual `$worktree` actions remain explicit-only; ordinary implementation does
  not invoke their public add/integrate/remove API implicitly. The conditional
  cleanup procedure preserves lifecycle ownership and existing authorization;
  it never grants blanket removal or branch/evidence deletion authority.
- Local integration does not authorize commits, push, PRs, merge, release,
  deployment or cloud changes beyond existing task authority.
- Required development checks remain mandatory. Optional unrequested UAT is
  not an added gate; requested live or release proof remains separate.
- Progress hooks are report-only and may show bounded status at actual session events.
  They do not reconnect work, launch workers, schedule timers or promise idle wakeups or
  operating-system popups. Existing authentication and security guards remain enforced.

## Validation and Output

Use `code-review` and `align` for the changed scope. Report what changed, actual
checks and outcomes, and any remaining work or limitation. Distinguish worker
activity from queued work and local verification from installed/native proof.
A worker report alone is not acceptance; inspect its actual changes and results.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
