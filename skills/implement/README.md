# Implement

Implement is an explicit coding skill for the active Codex or Claude session.
One lead implements the accepted request or plan with the selected project in a
clean persistent owned baseline and ephemeral candidate/worker worktrees, with
focused checks, code review and alignment. Authorized outside-project changes go
directly to the human checkout, which remains available for concurrent edits and commits. Native
Git supplies isolation; no formal SDLC loop, engine or database is required.

```text
$implement
$implement Add pagination and test it.
$implement continue [project-folder]
$implement --continue [project-folder]
$implement --checkpoint [project-folder]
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
These actions are instructions, not a runtime CLI. Status is read-only; help
stops before project inspection. Pause and cancel preserve changes and evidence
while using only exact owned controls.

Follow the [implementation procedure](references/implementation-loop.md).
The lead may use authorized independent workers when useful, with a default soft
ceiling of eight and stricter actual host/task limits. Workers are optional;
each selected-project writing worker has its own worktree and recorded starting
inputs. Outside-project workers may own exact disjoint human-checkout paths;
serialize overlapping edits. The lead inspects actual changes and check results,
integrates selected-project deltas serially into the lead worktree,
and promptly reuses available capacity for useful ready work. The eight-worker
count includes executing reviewers and agents supervising jobs, excluding the
lead; native slots and host resources can impose a lower limit. Recheck the
existing queue at results, dependency/resource changes, and before waiting or
lengthy lead work. Skip blocked entries and refill within the open slice.
Serialize actual conflicting steps; independent consumers of an agreed interface
may overlap. Idle handles are reusable, though they can still occupy native
slots. See the [dispatch loop](references/implementation-loop.md#dispatch-ready-work).

The accepted plan is the backlog; a concise view in the existing checkpoint holds
task prerequisites, status and ownership. Dependencies determine serial order,
and independent ready tasks run in parallel. The lead reconciles interrupted
assignments and changed prerequisites before redispatch; no queue service or
duplicate plan ledger is needed.

In Codex, explicit start or continue arms a dispatch review every ten minutes by
default. To select another interval, say, for example, “Review dispatch every
five minutes” with the Implement request; only integer minutes from 1 to 60 are
supported. This is not a new command or flag. The native reminder reaches a safe
boundary during active work and cannot wake an idle conversation. The lead checks
actual work and capacity, dispatches eligible tasks or identifies why none fit,
then acknowledges the review. The hook never dispatches workers.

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
existing owner. A new or resumed session needs explicit start/continue. Claude
heartbeat activation is unsupported. Installation, native hook trust and observed
delivery are separate checks; copying skill files is insufficient. See
[dispatch heartbeat](references/dispatch-heartbeat.md).

Capture authorized selected-project dirty inputs once without staging or changing
the human checkout. Keep its long checks on a separate frozen candidate so
implementation can continue within the slice. Validate outside-project changes
against actual human-checkout bytes and recheck affected preimages before edits.
Report which inputs each result covers. After
combined review and validation, make one scoped local acceptance commit through
the existing commit owner, promote the owned baseline, then quiesce and retire
all ephemeral lanes before starting the next slice. Local slice commits and
exact task-owned cleanup are included; explicit no-commit/read-only limits win.
Keep the commit-owner task active until promotion and retirement finish, so a
necessary in-scope cleanup repair can receive its own finite allowance.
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
Session reporting remains separate from the dispatch heartbeat and promises no
reconnects, idle wakeups or OS popups.

Each progress report starts with **Report time:** using a fresh laptop/workstation
date, local time, time zone and UTC offset. Do not reuse an old timestamp or label
a remote host's clock as the user's laptop clock; label unavailable data plainly.
The report then uses seven short fields: **Done**, **Number of active workers**,
**Issues at the moment that is being resolved**, **Issues have been parked for
your review later**, **Current Task**, **Next Task**, **Any help from you needed**.
Done includes cumulative accepted slices and the change since the last report;
substantial partial work is named without inflating acceptance. The worker count
includes agents actually implementing, including the lead when implementing,
whether serially or in parallel. Review-only, idle and completed agents are
excluded; the dispatch capacity rules still count all executing delegated agents.
Use `None` for empty issue/help fields and label stale or unknown counts.

Report about every 30 minutes of active work and at meaningful milestones,
including completed slices and substantial verified chunks, plus on request and
at handoff. Raise blocking requests for human help promptly. Do not repeat the
full report after minor checks or worker messages. Routine reports omit extra
tables, evidence inventories and soft limits unless requested.
There is no exact reporting timer, new tracker or reporting process. Required host updates
remain separate. See the
[progress rules](references/implementation-loop.md#lightweight-progress).

The default verifier in `implement-test/scripts/verify_implement.py` checks the
physical Implement instruction closure using disposable tests. It can compare
an explicitly supplied installed copy; it does not run SDLC/runtime suites,
launch native workers or issue native-trial preflight authority. Source checks,
installed parity and actual native behavior are separate evidence boundaries.
Read [SKILL.md](SKILL.md) for the full interface and safeguards.

## Checkpoint before exit or upgrade

While the agent session is still available, request `$implement --checkpoint`.
Wait for the verified safe-to-exit report, then exit/upgrade. In a new session
opened in the same project, use `$implement --continue [project-folder]`; existing
`continue` remains supported. Checkpoints retain observed native session identity,
worktree ownership, pending deltas, budgets and evidence without committing or
resuming work. See [handoff and discovery](references/checkpoint-handoff.md) for
private durable storage, ambiguity and missing-evidence rules. Helper support is
POSIX/Python 3.11+; copying skill files alone does not install sibling guidance.

`--continue` resumes the existing objective, including pending integration,
validation, commit, promotion and cleanup. It keeps working after reporting
status; neither a clean candidate nor a completed checkpoint ends the task.
Finish only when the full accepted objective and checks are complete, the user
stops or limits work, a binding control requires a stop, or concrete blockers
leave no authorized work able to proceed. A bounded slice divides the work;
it does not reduce the accepted objective.
