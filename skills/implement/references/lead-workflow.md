# Retained lead delivery workflow

Start a new session from the project inside its task worktree. That exact Git
checkout receives accepted delivery and explicitly authorized shared edits.
An existing session keeps its recorded delivery directory and branch. Use
`$implement --continue` from its recorded context.

Retained workflow callers use this procedure. Ordinary Implement follows its
[standalone procedure](implementation-loop.md), including selected-project
isolation and direct human-checkout edits outside that project.
One lead agent works in the active
Codex or Claude session and owns scope, decisions, verification and integration.
Use existing native tools and project tooling. No new runner, SQLite database,
registered execution engine, background scheduler or mandatory worker is needed.

## The bounded increment loop

1. **Choose and checkpoint.** Read current instructions, accepted scope, relevant
   files and prior evidence. Select one useful increment with explicit done
   criteria, allowed paths, dependencies and checks. Carry forward explicit
   time/attempt limits and consumed spend; never invent an allowance. Keep a concise
   checkpoint in the advertised private task-state location; do not invent a
   repository-local ledger. Include candidate location, completed work, known
   failures, remaining budget, owned jobs and the next action.
2. **Implement directly or assign independent work.** Prefer direct work for
   small or tightly coupled changes. When authorized and useful, use native
   workers for independent tasks with exact ownership. Stay within a default
   soft ceiling of eight active workers and any stricter runtime/resource limit;
   eight is not a target. Do not exceed it without user authorization. Check
   host headroom before concurrent heavy work. Do not launch overlapping writers
   or delegate the lead's final scope and acceptance decisions.
3. **Inspect and check.** Read the actual changed files and diff, including
   relevant untracked files. Run the original required checks and meaningful
   nearby regressions against that candidate. Retain failures and separate
   setup, code, test and environment causes when evidence allows. Correct
   in-scope findings within the remaining budget; do not weaken criteria to
   obtain a pass. Reuse sufficient current evidence instead of repeating broad
   checks without a reason.
4. **Review, align and integrate.** Use `code-review` and `align` for the changed
   scope. An independent reviewer is useful when risk warrants and authorized
   native capacity is available; a worker's self-report alone is insufficient.
   Resolve confirmed findings, update relevant docs/specs through their owners,
   and inspect the combined result. Integrate serially into the user's intended
   working branch or destination, preserving unrelated edits and staging. Run
   affected combined checks when integration changes the tested inputs. Commit
   or publish only under existing authorization and the owning workflow.
5. **Continue.** Update the checkpoint with observed outcomes and remaining
   obligations, report useful progress, and begin the next accepted increment.
   Continue independent authorized work around a blocker when safe. Stop the
   affected operation for missing authority, unknown effects, exhausted limits
   or a material decision requiring the user. Do not end at a plan when useful
   authorized implementation remains. Completion requires the whole accepted
   objective, not merely one task or increment.

## Native worker assignments

Give each worker the exact cwd/candidate, goal, inputs and interfaces, allowed
paths, checks, stop conditions, remaining budget and expected result. Supply
only relevant context and verify the host actually supports the needed access.
Record the real native handle and ownership; a reserved or delivered message is
not proof that implementation started. Tell workers they are not alone, must
preserve others' edits, and must not expand scope or spawn their own workers.
The lead chooses on-demand skills for each task; their selection grants no
additional authority.

Workers return actual changed paths, checks and outcomes, unresolved issues and
owned-job status. The lead inspects the result and checks it before integration.
Track each worker until terminal; close handles when supported and report any
remaining owned work. Use available read-only review help where useful. If
native workers are unavailable, continue directly within the same boundaries.

## Continuation, interruption and retained evidence

On `continue`, read the checkpoint and verify current files, accepted scope,
remaining budget and actual owned-process state. Reconcile uncertain effects
before retrying a launch or integration. Preserve existing hold reasons until
their actual condition is resolved. A stale heartbeat, closed CLI or worker
assertion alone does not prove all descendants or external effects stopped.

For a user pause or cancellation, stop new launches, use only exact owned
resource controls, retain partial candidates and record the safe next action.
After interruption, resume through the same lead procedure. Do not promise
execution while the agent is idle, the app is closed or the laptop sleeps.

Old runner databases, journals, candidate bytes, failed checks, accepted work
and budgets remain historical records. A migration requires explicit authority,
quiescent prior writers and reconciliation of uncertain effects. Carry their
remaining obligations into the lead checkpoint without rewriting old state,
resetting spend, repeating completed effects or manufacturing acceptance.
Retained scripts are not a fallback delivery path or a prerequisite for new
lead work. Manual `worktree` actions retain their explicit-only API.

## Reporting and evidence

Report at meaningful work boundaries and when a blocker changes: completed
work, checks, actual worker activity, remaining work and the next action. Keep
source checks, installed parity, native behavior and deployment/release proof
separate. Unknown or unexecuted criteria remain incomplete.

Session status hooks surface bounded observations on actual host events.
The [combined heartbeat](dispatch-heartbeat.md) requests a progress report
and dispatch review. At voluntary Stop, the shared Codex arbiter evaluates
the active [task dispatch loop](task-dispatch-loop.md) and any peer obligations.
The lead owns worker dispatch, hold resolution and independent acceptance.
Idle wakeup and desktop notification are outside the heartbeat contract.
