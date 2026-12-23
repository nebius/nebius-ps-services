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
   target isolates the whole repository. At start and continuation, follow
   [design intake and criterion mapping](task-dispatch-loop.md#read-the-assigned-design)
   for the assigned design and its existing evidence. Open the dispatch cycle
   against that review. Recheck affected tasks when a source changes.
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
   After opening the parent grant and before dispatch, bind its clean baseline
   through [the commit owner](milestone-delivery.md#publish-locally-and-retire)
   when the recorded destination is a non-default feature branch. Binding
   records identity only. It never authorizes delivery.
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
   ownership. Arm the current native primary session with the default thirty-minute
   interval, or the user's explicit integer selection from 1–60 minutes. Do not
   arm for status, progress-report, help, workers or unsupported hosts; report unavailable setup
   honestly and retain ordinary coordination-point reviews.

Native worktrees have separate HEADs and indexes but share Git objects and refs.
Do not alter shared Git configuration, hooks or another branch as an isolation
shortcut. Use unique branches; never force a branch already checked out elsewhere.
The separate managed `$worktree` API remains explicit-only and is not required.
See the [official Git worktree documentation](https://git-scm.com/docs/git-worktree).

When using the host's `mcp__codex_tui__create_worktree` tool, inspect its existing
attachments first and preserve frozen candidates. Supply `allowAsync: true` and
the full locally verified commit ID as `ref`; omitting it may select a remote
default rather than the accepted base. The local hook recognizes this exact
native operation for the current primary in a quiescent retained local context.
It does not authorize arbitrary MCP writes, worker-owned creation, ownership
transfer or later project writes. Poll the returned operation through the host's
status tool before using its path. Reconcile a denial at its causal owner; do not
change execution paths merely to evade it.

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

## Testing each behavior

Explicit delivery switches to [draft review](milestone-delivery.md#review-unfinished-contributions).
Pause development, verify retained variants and prepare the next actions.
Resume the normal loop only after authorized continuation.

Use this loop for lead and worker changes. Put the relevant checks in the
existing assignment, including any tests the worker can edit. No extra skill
invocation, phase, file or commit is required per iteration.

1. **Impact.** Before editing, map the acceptance criterion to an observable
   result, affected consumers, existing tests and missing cases. Trace callers,
   schemas, shared fixtures and configuration. Select the lowest layer that
   can prove each outcome. Include boundaries, errors, recovery, security and
   performance where the change risks them. For critical workflows require
   integration or end-to-end proof of the required decisions and effects.
2. **Red.** Write or select a focused test for new behavior or a regression
   test for a defect. Keep the test with the change. Run it against the
   unchanged implementation and verify the expected failure. A test already
   passing, a broken fixture or an unrelated failure cannot demonstrate the
   defect. Check the premise before proceeding.
   If failing first is unsafe or impractical, explain why, provide independent
   alternative proof and record the gap. Never invent a failure or waive a
   required check.
3. **Green.** Implement the smallest coherent change. Rerun the same test
   and retain the regression. Assert actual outputs, state or failure effects.
   Keep tests independently repeatable. Control time, randomness and mutable
   state, mock only boundaries and exercise real collaborators where needed.
   Never weaken assertions, skip failures or add retries to pass.
4. **Refactor.** Simplify while preserving the contract, then repeat affected
   checks. For behavior-preserving changes start with passing characterization
   tests. Check generators and their outputs together. For documentation-only
   work check affected examples and links without manufacturing software tests.

### Scale verification with impact

| Level | Owner and timing | Checks |
| --- | --- | --- |
| L1 | Author during each edit cycle | Exercise the focused behavior. |
| L2 | Author before returning a task | Run affected component, contract and direct consumer regressions. |
| L3 | Lead before slice acceptance | Verify the combined candidate, cross-component effects, required coverage, review and alignment. |
| L4 | Lead at the required qualification boundary | Run the full project-required selection and separately authorized environment checks. |

Keep earlier mandatory project checks at their required boundaries. Broaden
when shared code, dependencies, fixtures, concurrency or an uncertain impact
boundary could invalidate other results. Coordinate expensive checks centrally
under existing resource limits. Use existing project tools. Local testing never
authorizes external systems. Treat test distribution and elapsed time as
diagnostics. Use mutation analysis selectively for high-risk assertions and
`optimize-pytest` on demand for measured suite costs, outside the normal loop.
Route unexplained failures and flakiness to `troubleshoot`.

### Coverage decisions

Apply the following defaults to reliable, comparable project measurements at
the relevant gate. Preserve stricter project rules. Use the unrounded covered
and eligible counts for each metric separately.

| Scope | Target | Rule |
| --- | ---: | --- |
| Changed executable code | 90% | Direct |
| Changed critical code | 95% | Direct |
| Overall executable code | 80% | Baseline |
| Critical component | 95% | Baseline |
| Branches | 80% | Baseline |

- **Direct** applies to added or modified executable code since the accepted
  base. Check the critical subset independently so averages cannot hide it.
  Identify critical paths from project requirements and failure impact before
  coding. Review uncovered decisions even when the numbers pass.
- **Baseline** uses the lower of the target and the comparable accepted base
  for existing code. Raise the floor with each improved base up to the target.
  Use the target for new components. Always enforce higher established floors.
- Compare like source scopes, tools, configurations, exclusions and test
  selections. Use executable lines for line coverage. Keep a project's native
  statement metric separate from line and branch results. Never average
  percentages across reports. A focused run cannot establish overall coverage.
- A verified zero denominator is inapplicable. Unsupported or incomparable
  metrics are unknown. Recover missing measurements from project reports or
  equivalent runs where practical. If a baseline is unavailable, report the
  gap and still enforce any independently measurable floors. Optional unknowns
  do not prevent acceptance when all required proof is present.
- Hold affected acceptance for a missed applicable floor, missing mandatory
  evidence or an unproven required behavior. Continue independent work.
  Never change classifications or exclusions to improve a percentage.

## Resolve blocked work

Run this loop before parking an issue, on continuation, and when a dependency,
test environment, failure or evidence changes. It is part of ordinary implementation.
Use the current task state, evidence and queue. Preserve deadlines, repair budgets,
uncertain effects and the original acceptance criterion.

1. **Diagnose.** Record what was expected, what failed and the first divergence.
   Use `troubleshoot` for unexplained failures. Inspect the actual caller,
   owner, inputs, environment and prior attempts. Compare a passing control with
   a failing case. Separate a product refusal that protects a real invariant
   from a missing producer, a test setup error or unavailable external authority.
2. **Design the smallest repair.** Trace missing evidence back to whoever
   produces it. Check whether building, installing, generating or verifying
   it is already part of the accepted task. Use `design` when an interface,
   lifecycle or ownership decision is needed. Define invariants, the failure
   case, independent postconditions and the affected consumers. Make a short
   plan for this issue. Implement independent prerequisites in parallel when
   admitted and dependent changes in order.
3. **Implement and prove.** Fix the causal owner and add a regression test.
   For selected deployment checks use [container testing](#optional-container-testing)
   with `test-software-in-container`. Otherwise use the applicable authorized
   project checks. Run a fresh trial from before the failure. Check the actual
   installed entry point, state, rollback and cleanup as applicable. A simulated
   issuer, a fixture-created product result or a weaker test cannot supply
   missing approval. Keep local, installed and live evidence distinct.
4. **Reassess.** Retest the original acceptance criterion and affected consumers,
   review and align the combined candidate. If verified, record the proof, use
   the queue owner's normal replan and acceptance operations where applicable,
   refresh readiness and resume newly eligible work now. A failure routes back
   to diagnosis with the new evidence. Never repeat an uncertain operation or
   reset an exhausted budget. For a genuine external dependency, record the
   narrow remaining input, owner, next action and revisit condition. Continue
   independent work. Ask only when a specific unresolved decision requires it.

For example, an isolated child may fail because a package is absent. Install
the verified artifact in an authorized disposable environment and retest it.
If a later request fails before the child starts, investigate that earlier
boundary separately. Preserve an expected refusal for missing enrollment and
verify the enrolled path through its actual producer when available.

## Optional container testing

Use `--test-in-container` as the user's explicit selection of the sibling
`test-software-in-container` skill. Load its SKILL.md and required references.
Ordinary implementation, a mention in a document or an available engine never
selects it. Honor direct user selection of that skill and any narrower limits.
Reject this modifier with status, progress-report, pause, cancel or checkpoint before effects.
Help remains report-only. The normal ownership, takeover, review, testing and
approval rules still apply. The lead owns the result.

1. **Select a check.** Use the frozen project and its supported deployment
   path. For a package, select `--install` with the exact candidate artifact,
   independent installed origin and version checks, startup, smoke checks and
   applicable suites. For source-only work use `--test --test-target source`
   with the relevant declared suites. Keep these campaigns separate. Select
   upgrades, patches, migrations or preinstalled images only when specifically
   requested with their required inputs. Never infer an all-tests campaign.
2. **Prepare once.** Before execution, freeze the expected behavior, inputs,
   suite inventory, image and platform, artifact digest, time and resource
   limits. Use the sibling's preflight and `plan_matrix.py`. Reuse verified
   matching baselines and build once per platform. Run one representative
   case per setup before bounded parallel execution of independent cases.
   Each trial gets fresh writable state. Keep setup and observation separate
   from product actions. For routine dependency downloads, follow the
   [same rules on start and resume](checkpoint-handoff.md#scope-of-handoff-restrictions).
   Fetch and verify missing inputs before an offline test. If the product
   must fetch dependencies itself, test that step through the declared
   workflow and preserve its evidence. Honor explicit network limits. No implicit
   production access, remote deployment, host installs or privileged mounts.
3. **Verify and continue.** Require independent postconditions, exact suite
   accounting, terminal receipts and cleanup of owned resources. Use the
   sibling's `check_evidence.py` and retain private results with the tested
   input identities, case counts, timings and cleanup status. Report failures
   and INCOMPLETE checks separately. An unavailable skill, image, engine or
   required input leaves the affected proof open. Continue independent work.
   A container pass covers only the observed behavior on that platform.
   Preserve any required live, kernel, hardware and release checks.
4. **Resume safely.** Save the selection, scope, remaining checks and evidence
   references in existing task state. On continuation honor that selection
   unless changed by the user. Reconcile earlier effects and recheck identities.
   Reuse valid evidence, rerun affected checks after drift, and keep prior
   failures. Do not duplicate a completed campaign just because ownership moved.

## Implement and keep useful parallel work moving

Derive outstanding work from every authorized design criterion. Assess the
existing implementation before accepting slices for missing behavior. Refresh
the backlog after integration and whenever the queue empties. Independent coding preparation may overlap slices
in isolated owned lanes with sufficient accepted frozen inputs and interfaces.
Integration, acceptance and promotion remain serial; stale prepared bases need
reconciliation before acceptance.
Native workers are optional;
without available authorized workers, the lead implements at the routed destination.
Use the Codex queue ceilings of four planning and sixteen implementation workers
(including reviewers), plus one lead: twenty managed and twenty-one total.
Fresh native capacity and host resources may impose lower limits.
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

### Maintain three responsibilities under one lead

Planning, implementation dispatch and periodic reporting have independent
triggers, but share one lead and canonical queue. They are logical loops, not
three competing dispatchers or three timers.

| Responsibility | Trigger | Lead action | Completion for this turn |
| --- | --- | --- | --- |
| Planning and queue refill | Short ready buffer; uncovered useful area; returned plan; changed dependency | Decide returned plans, publish accepted contracts, assign useful independent planning up to four | Usable contracts queued, useful slots assigned, or specific blockers recorded |
| Implementation dispatch and results | Ready compatible task; free capacity; returned worker/review; accepted prerequisite | Settle quiescent attempts, review results, reserve and launch compatible work up to sixteen | Launch bound to its actual worker, or concrete admission/dependency hold recorded |
| Progress reporting | Scheduled heartbeat, explicit request or meaningful milestone | Report all eight fields from current observations. Only the scheduled heartbeat closes its cycle and acknowledges its token. | The manual report leaves the pending token and deadline intact. |

Service every actionable responsibility in a bounded coordination turn. Give
newly returned results prompt attention without requiring all historical review
debt to drain before independent dispatch or planning. Rotate among remaining
obligations before lengthy lead work; an old proposal or failed cycle does not
silence the other responsibilities. Do not repeat planning for an area whose
result awaits a decision. Use the existing queue journal and checkpoint for
continuation, not another workflow store.

Give each settled coding or review result an honest disposition. Accept it only
with current valid evidence; use replan followed by a genuine verification
attempt when its contract remains useful. For a rejected or superseded proposal,
use the queue owner's terminal retirement with pinned decision evidence.
The same operation may retire obsolete queued coding/review work that has never
had an attempt, including a task with a planning hold. Its output is null because
no worker produced one. Reserved/running work and queued retries are ineligible.
Retirement preserves all attempt history and budgets and satisfies no dependency
or product criterion. Resolve any carried historical action explicitly at cycle
closure; never manufacture an attempt or acceptance to clear the report.
Planning proposals retain their existing decision owner. Do not create a new
task identity to reset an applicable cumulative repair budget.

Ordinary coordination events and the existing tool-event advisory request this
review between reports. The reporting clock is a fallback review opportunity,
not the dispatch cadence. All actions still require fresh native observations,
current ownership and real resource, dependency and conflict admission. A
deduplicated notice is neither action completion nor proof of sustained
utilization. Hooks cannot wake an idle conversation or guarantee model compliance.

### Dispatch ready work

Follow the [ready queue](ready-queue.md) for the exact protected helper procedure.
The accepted plan authorizes execution slices. The queue stores task references,
dependencies, frozen inputs, conflicts and attempt bookkeeping. The checkpoint
links that queue and records concise handoff context. Neither grants scope,
commit authority or accepted product results. Derive `execution_mode` from the
reserved `dispatch:serial` write claim; no separate stored field or ready flag is
introduced. Whole-pool serial work requires all managed work quiescent and blocks
other claims while held. Parallel work still obeys actual dependencies, lanes,
resource conflicts and capacity; list position alone determines none of them.

Revisit dispatch at start/resume, steering, incoming task/review results,
integration, changed dependencies or resource availability, and before waiting
or lengthy lead work. A delivered [heartbeat](dispatch-heartbeat.md) requests the
same review plus one eight-field report; reject stale context and acknowledge
only after the review, decision and report. Do not wait for the interval when an
ordinary coordination event already makes work possible.

1. Reconcile the complete native worker tree and exact owned jobs. Include
   reviewers, researchers, descendants, job supervisors and uncertain starts.
   Derive planning from immutable kind `planning`, and implementation from
   `coding`/`review`; enforce four and sixteen charged reservations respectively.
   Keep the lead separate: twenty managed plus one lead, total twenty-one.
   Supply a complete roster and matching native-capacity/open-handle observation
   within sixty seconds, with current resource admission. Idle handles still use
   native slots; missing or stale evidence is not free capacity. Honor lower
   ceilings explicitly, including sixteen workers jointly under native total 17.
2. Scan the remaining accepted backlog beyond the current slice and refill toward
   ten **ready queued coding tasks**, including prepared serial work. Inputs,
   base, scope, interfaces and predecessors must be accepted and current, with
   no hold or exhausted attempt limit. Planned dependency-waiting tasks are not
   ready; temporary resource conflicts and capacity affect the dispatchable-now
   batch instead. Planning, review, running, reserved, proposed and stale tasks
   do not fill the target. When short, name and do or queue the specific missing
   contract, planning or unblocking action. Do not stop at reporting a deficit,
   create filler or trivial splits, or weaken prerequisites to reach ten.
3. Choose eligible work by user priority, dependency-unblocking value, necessary
   reviews and stable task order. Reject proposed queue updates with missing
   references or cycles while retaining the last valid queue and independent
   running work. A worker pass report does not accept a prerequisite.
4. Before every native spawn or follow-up, atomically claim the task's pool slot,
   native target and conflicts through the queue. Use null `worker_id` for a
   spawn or name the freshly quiescent open managed handle for reuse, then bind
   the actual identity; a named target must match. The single compatible batch
   spans every kind and simulates both pools and native capacity, so its views
   cannot spend the same last slot twice. Charged work includes pending/unknown
   reservations and observed active workers, deduplicating identities. Never hold a queue lock across
   native calls. Only the lead dispatches; workers cannot wake an idle reviewer
   or delegate independently. Direct native calls outside this workflow are not
   globally intercepted by the queue.
   Before reserving reuse, confirm that the actual role, tools and mode allow
   the assignment. A read-only planner cannot become a coder through follow-up
   text. If a real start reveals an incompatible role, retain and settle its
   exact attempt after quiescence, then select a compatible worker; never forge
   an unlaunched result or override the restriction.
5. On completion, verify all owned jobs and descendants are quiescent before
   settling the attempt. A proposed result may release its worker for unrelated
   work, but successors still await actual lead acceptance. Lost acknowledgments,
   lease expiry, cancellation and interrupted dispatch do not prove quiescence
   or authorize automatic replay. Preserve attempts, failed evidence and budgets.
   Decide returned plans and publish usable contracts at this opportunity before
   lengthy unrelated lead work. Dispatch the resulting coding preparation and
   then replenish useful independent planning; do not accumulate results while
   repeatedly reporting an empty ready queue.
   Ask planners for a ready-to-review publication delta and finite contract
   package, including exact unresolved choices and dependency pins. When returned
   plans outpace publication, spend lead time deciding and publishing them before
   increasing planner capacity. A low ready count alone does not demonstrate a
   planner shortage. Track result-to-decision and accepted-contract-to-dispatch
   delays; distinguish coordination overhead from execution time.
   Return closed plans as typed coding contracts, including explicit unaccepted
   prerequisites when work is planned but not ready. Accepting the proposal with
   `decide-plan` queues that contract batch atomically. Do not replace a complete
   packet with a generic lead blocker merely because its execution lane has not
   been created; the lead prepares that lane at dispatch while preserving frozen
   inputs, interfaces and ownership. Genuine unresolved choices remain blockers.
   Prepare independent bookkeeping together and execute owner calls sequentially,
   checking each actual revision and result before the next call. Keep protected
   commands direct; batching does not authorize shell composition or blind replay.
6. Serialize prerequisite edges, hierarchical read/write conflicts, shared
   generated outputs, lockfiles, runtime resources and lead integration. Read-only
   reviewers use frozen inputs. Independent accepted preparation may overlap
   logical slices; separate worktrees do not satisfy an unfinished interface.
   After baseline promotion, reconcile affected stale inputs and rerun required
   checks before accepting a prepared result.
7. Before waiting or lengthy lead work, rescan accepted work and refill rather
   than treating the current slice as the backlog boundary. Reuse quiescent handles
   through supported controls and close unneeded handles when available. Continue
   useful lead work or wait for a needed result/resource event with bounded
   foreground waits. Do not busy-poll or add a scheduler service. Keep GCM memory
   supervision, workload classification and exact owned cleanup in force.

The queue is a bounded standard-library Python module under the existing Codex
heartbeat owner, not a new agent runtime. Invalid/unavailable queue state holds
new managed launches; preserve ongoing safe work and do not use a fallback store.
Claude queue and heartbeat activation are unsupported; ordinary direct lead work
can continue with that limitation explicit. Help/status remain read-only. On-demand progress reports also start no work.
Pause/cancel/checkpoint stop new dispatch and preserve unresolved ownership.

For example, accept contract A before independent API B and UI C; their combined
check D waits for both accepted results. Independent documentation E can proceed
alongside A but does not count toward the coding-ready target. Integration is
serial even when independent preparation overlaps logical slices.

## Integrate into the lead and validate

Workers return exact changed paths, their delta from assignment inputs, observed
checks and owned-job status. Reconcile uncertain effects and quiesce a worker's
writers before accepting its final snapshot. Inspect actual files and results;
a self-report alone is not acceptance.

For each changed behavior, inspect the test and its assertions against the
criterion. Keep the selection, expected and observed failure or exception,
passing retest, affected regressions, coverage decision and gaps with existing
verification evidence. Bind results to actual inputs. Reuse a result only if
relevant code, tests, fixtures, dependencies, configuration, environment,
selection and instrumentation still match. Recheck affected results after
integration or repairs. Queue acceptance alone proves no application behavior.

Integrate selected-project deltas serially into the **lead worktree only**. Compare every returned change
against its assignment snapshot and the lead's current bytes. Preserve lead and
previously integrated changes; do not copy a whole worker tree or replay its
starting dirt. Check the complete delta for scope and conflicts before applying
it with no competing lead writer. For overlapping changes, resolve explicitly
and check the combined result. If inputs drift during application, stop and
reconcile; do not accept a partially applied result or overwrite new bytes.
Record accepted input/output identities so retrying a completed integration is a
no-op, not duplicate delivery. Uncommitted worker deltas need no worker commit.
Preserve existing committed branch history through an exact-parent three-way
merge in the candidate, owned by the commit transaction. Its scoped merge keeps
destination-HEAD files outside the accepted project and requires every changed
project file to fit the current exact manifest. Mixed historical commits cannot
replay outside-project changes into the slice. Use the owner's journaled merge,
resolve supported content conflicts there, and validate the actual combined
result before acceptance. Unsupported structural conflicts or uncertain partial
effects remain blocked at that owner. Never substitute raw index restoration,
widened grants or cherry-pick.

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

After combined validation, complete [slice closure](worktree-cleanup.md): one
selected-project local acceptance commit through the installed commit owner,
exact fast-forward promotion of the clean owned baseline, verified quiescence
and retirement of that slice's ephemeral lanes/refs. Persist interrupted
transitions in the checkpoint. Unrelated isolated preparation may continue;
never promote or accept its stale-base result without reconciliation.
When a recorded history merge has already frozen its manifest before a necessary
repair is discovered, follow the narrow [history-and-repair continuation](worktree-cleanup.md#frozen-history-merge-followed-by-a-necessary-repair).
Its preparatory commit and separately allocated repair remain inside the same
open logical slice; only the fully checked final candidate receives acceptance.
For an immutable stale ordinary registration with no merge parent, use the
separate [registered-contribution continuation](worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration)
only when an accepted contribution warrants history preservation and a finite
current-base follow-up is authorized. Preserve the original registration and
remainder, pass ordinary hooks, then integrate the preparatory commit in a
distinct current-base candidate through the existing scoped merge owner.
History preservation alone is not acceptance; all final product and generated
output checks remain required. Hook failure or unknown drift still holds.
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
spend. Use the eight-field report below for `progress-report` and scheduled
progress. An on-demand observation never consumes a pending heartbeat or advances
the reporting interval. Use the delivery report below for `status`.

On explicit continuation, [release paused work](ready-queue.md#release-paused-work).
Apply the [blocker resolution loop](#resolve-blocked-work) to outstanding dependencies.
Zero ready tasks is a signal to resolve holds and scan the accepted scope.
Do not stop for a missing live fixture when its local producer, tests or
another independent component can still be implemented.

`continue`/`--continue` use only the current native session's owned task context.
Do not list, inspect or message other native sessions on this path. If there is
no resumable owned task, tell the user to use `$implement --continue --takeover`.
That combination and explicit `--deliver --takeover` invoke the [takeover procedure](checkpoint-handoff.md)
to discover another owner, request release and verify the existing worktrees,
checkpoint and owned processes before canonical ownership transfer. Resume the first unfinished integration, validation, commit, promotion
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
stored or already-delivered reminder cannot authorize further work. At voluntary
Stop the shared Codex arbiter evaluates remaining criterion coverage and peer
workflow decisions before finalizing the turn. A continuation keeps the
current generation. Native Interrupt revokes the generation immediately.

For explicit `--deliver`, follow [milestone delivery](milestone-delivery.md).
It suspends backlog refill, keeps unfinished work open and uses the following
destination checks. At existing reporting opportunities, suggest it under
the [milestone guidance](milestone-delivery.md#when-to-suggest-delivery).

### Final local delivery

At final selected-project delivery, reuse the user's recorded authority to
reconcile only its isolated task delta into the recorded human checkout.
When the accepted request includes final delivery to its starting feature branch,
perform this step after full acceptance without requiring a milestone command.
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
staging to absorb unrelated projects. Retire the verified task resources through
the safe cleanup procedure. For a bound feature branch, use the commit owner's
[delivery, retirement and terminal release](milestone-delivery.md#publish-locally-and-retire)
under the recorded final-delivery request. Verify final acceptance and terminal
closure, then report the [PR handoff](#local-delivery-status).
Report source checks, installed parity, actual native behavior and live/release
proof separately. Historical SDLC records remain intact and inactive.

### Local delivery status

Resolve the project from the optional folder or invocation context. Read the
known task and checkpoint in this session, including a retained completed handoff.
Use current-owner discovery only if needed. Report missing or ambiguous ownership
without contacting another session. Both reporting actions leave the queue,
heartbeat, checkpoint, worktrees and Git state untouched.

- **Destination.** Show the project, the recorded worktree, branch and base commit,
  and the currently observed worktree, branch and HEAD. Use the parent commit
  owner's read-only `implement-status` destination. Resolve the invocation worktree
  and read its branch and HEAD. When the recorded worktree differs, report both
  locations and inspect the recorded one separately. Pass its root to the owner's
  `--origin-root` when reading the known task. An unavailable checkout is a hold. Identify
  a previously delivered milestone separately from a verified successor. An
  interrupted transfer is a hold. A new commit on the same branch calls for
  reconciliation. A changed branch or checkout requires the owner's existing
  verified procedure.
- **Authorization.** State whether the accepted request covers final delivery,
  including applicable local branch movement, and list current read-only,
  no-commit or frozen-destination limits. Location and ownership records alone
  grant no permission. Mark unavailable evidence unknown.
- **Result and blockers.** Separate accepted internal work, a verified local
  milestone with work remaining, and verified final delivery. Recheck the
  delivered result in the actual destination against recorded acceptance and
  closure evidence. A pending journal, closed allowance, clean worker or
  matching branch name alone cannot establish completion. Identify overlapping
  edits, incomplete verification or cleanup holds and give the supported next step.
- **PR handoff.** At completion and on status, report the destination branch,
  verified commit and working directory. Compare the full proposed branch diff
  and pending staged, unstaged and untracked files against the intended PR scope.
  From the recorded worktree root, compare HEAD with the intended PR base using
  a three-dot diff. Run `git --no-optional-locks status --porcelain=v1 --untracked-files=all`
  there without a project path filter. Create PR stages from the repository root.
  If the base or the full candidate cannot be verified, report that hold.
  List intended shared files still awaiting commit. If unrelated files or commits
  would enter the PR, identify them and hold the recommendation. When the
  verified result can proceed, say “Run `$skills:create-pr` from `<worktree>`.”
  Use the native invocation on Claude. An empty change needs no PR. Opening a PR
  is a separate user action.

## Lightweight progress

During active Codex Implement work, use one combined heartbeat review for periodic
dispatch and reporting: thirty minutes by default, or the explicitly selected
shared interval. Keep no competing procedural reporting clock. Without supported
heartbeat delivery, report about every 30 minutes at ordinary execution
opportunities. Also report at meaningful milestones (a complete lead-accepted slice or substantial verified
chunk), on request and at handoff. Coalesce related small completions; individual
tests, tool calls and worker messages are not milestones. Promptly surface a
blocker that needs human help. Required host updates remain separate and brief.

For each current pending heartbeat token, review progress, prerequisites, live
workers/jobs and resource admission once, make the dispatch decision and issue
one eight-field report before acknowledgment. The scheduled review may reuse a
simultaneous report covering the same observations. The manual reporting action
leaves the token pending. Only the scheduled review closes the cycle and acknowledges it.
Discard consumed/revoked tokens and reconcile uncertain report/dispatch effects
from existing context before retrying; no separate ledger or exactly-once claim.
Ordinary dispatch reviews continue at coordination points between reminders.

Start each report with **Report time:** followed by the user's laptop/workstation
local date, time, time-zone name and UTC offset, measured immediately before the
report. Read the local clock through an available read-only tool; do not reuse
the previous report's timestamp or infer the current zone from a profile. If the
execution host is remote, do not present its clock as the user's laptop clock.
Label unavailable laptop time or zone explicitly and report known progress
without guessing or blocking useful work. Help remains tool-free after SKILL.md
loads; this report rule does not apply to help.

Then use exactly these eight fields. Report the authorized objective's criterion
inventory, including unplanned work. Use the accepted inline checks for bounded
maintenance. Keep delivery-unit counts as a separate execution measure.

> Report time: 2026-12-06 18:00:00 PST (UTC−08:00), laptop local time.
>
> Work this interval: 4 coding tasks started, 3 results accepted, 1 awaiting review.
> Done: 20 checks, 4 complete (+1), 8 partial, 2 blocked, 6 unassessed. 10 known unfinished. Percentage unavailable.
> Number of active workers: Active/charged/limit for planning 0/0/4, implementation 0/0/16, lead 1, total 1/1/21. Native handles 6/17.
> Current issues: Interrupted uploads fail on retry.
> Parked issues: 1 retention policy choice.
> Current Task: upload-recovery [parallel] — validate the retry fix.
> Next Task: upload-integration [serial] — waiting for API and WebUI acceptance.
> Any help from you needed: None.

- **Work this interval:** Lead with confirmed coding starts and accepted coding
  results since the previous report, or since work began for the first report.
  Use existing receipts and checkpoint evidence across all intervening cycles.
  Count each bound coding attempt once, identify retries separately and count
  each accepted result once, even if its start predates the interval. Exclude
  reservations, uncertain starts and duplicate receipts. Separate planning,
  review and outstanding results. Label missing evidence unknown. For lead-only
  work, summarize what advanced. A drained queue or idle workers at report time
  cannot establish that no work happened.
- **Done:** Name the progress unit, total and current complete, partial, blocked,
  not-started and unassessed counts when known; omit zero categories when clearer.
  Show known unfinished work (partial + blocked + not-started) separately from
  unassessed work. Use these mutually exclusive states:
  - Complete: every applicable condition is accepted at the declared proof boundary.
  - Partial: direct implementation or verification evidence exists, but conditions
    remain unmet and no known dependency prevents further completion.
  - Blocked: a known dependency prevents completion; count here rather than also
    counting partial work, and name the dependency in the issue/current-task field.
  - Not started: affirmative evidence establishes work has not begun.
  - Unassessed: evidence is missing, stale or unresolved; never translate this into
    no implementation, not started or a completed unit.
  Reuse each unit's ID, definition and evidence basis in the existing checkpoint,
  including candidate/profile where relevant. Count each unit once across
  packages or contributions. Test counts, commits and worker reports are evidence,
  not completion units. A component can advance multiple checks without closing
  any of them. Keep historical rollups and runtime qualification separate; never
  divide component counts by a slice total or reuse old acceptance for a new basis.
  Include the change since the previous report and the latest meaningful work,
  distinguishing implementation, review and delivery. Explain scope changes or
  reopened acceptance and do not silently replace the denominator. Reporting-unit
  selection changes neither acceptance criteria nor execution authority.
  Show `100 * accepted / total`, rounded to one decimal place, only for a current,
  fully assessed finite scope with a positive total. Label it as completion of
  units, never effort, elapsed time or an ETA. Otherwise show known counts and
  `percentage unavailable`. Assessment coverage, if useful, is explicitly separate
  from completion. Never copy example counts or infer an untouched remainder.
- **Number of active workers:** Show planning active/charged/4, implementation
  active/charged/16 including reviewers, lead 1 and total active/charged/21.
  Derive pools from immutable task kind, not a label or role change. Active counts
  current executing work; charged retains reservations, unknown starts and owned
  jobs after identity deduplication. Proven quiescent workers are not active, but open
  handles still consume native slots. Show the effective native total ceiling
  and open-slot usage; explicitly explain a lower ceiling or overcommit without
  inferring free capacity. Stale observations are unknown, not zero. Briefly name
  a material launch dependency or work being dispatched during continuation;
  the progress report itself launches none. Keep queue readiness and accepted product units
  separate from activity, charged capacity and configured upper bounds.
- **Current issues:** Name the actual constraint, its effect and the next action,
  or `None`. Flag a preparation gap only when fresh evidence shows available
  workers waiting because eligible work still needs preparation. Full capacity,
  shared locks, dependencies, serial execution and exhausted scope do not by
  themselves establish a preparation gap. Keep refill and dispatch decisions
  in the coordination record regardless of the report.
  Only for explicit queue diagnostics, add planned, prepared (including serial)
  and dispatchable-now counts here. Show stale, absent, sealed or unavailable
  readiness as unknown. Dependency-waiting tasks stay planned.
  Never pad the buffer or count planning as coding-ready.
- **Parked issues:** Give a concise count and
  description of deliberately deferred issues for later human review, or `None`.
  Keep unresolved acceptance obligations visible; parking does not waive them.
- **Current Task:** Name the current deliverable, its stage (coding, validation,
  review, integration or delivery), and the next unmet condition. Label work
  waiting on a dependency as waiting, not running. Listed task IDs carry
  `[parallel]` or `[serial]` from their execution declaration.
- **Next Task:** Name the next ready implementation task or its unmet dependency.
  Label listed task IDs `[parallel]` or `[serial]`; do not confuse a prepared
  serial task with a task that can launch concurrently now.
- **Any help from you needed:** State the exact human input, review or action
  needed and what it blocks; otherwise say `None`. Do not repeat a resolved
  question or request permission already granted. An urgent blocked decision
  belongs here rather than only in parked issues.

Omit extra sections, tables, commit hashes, paths, test inventories and unrelated resource
figures from routine reports unless the user requests them or a specific blocker
needs that detail. Keep the report time to one line and the eight fields concise.
Use existing timing, checkpoint and evidence context; add no reporting ledger,
script, timer, hook, background process or polling loop. Missing reporting data
does not block useful work. Status remains read-only and starts no workers;
help stops after loading SKILL.md. A final delivery or checkpoint may add its
required result or handoff link without turning routine progress into a long audit.
