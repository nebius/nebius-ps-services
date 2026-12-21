# Supplemental Implement cases

The trigger CSV owns routing. These cases test behavior after explicit invocation.
Definitions are not executed native or product proof.

## Coverage examples

Each row isolates one [coverage decision](../references/implementation-loop.md#coverage-decisions).
Compare exact fractions from equivalent runs. Base is the accepted measurement.
Required is the existing project minimum, with zero for no additional floor.
Direct checks ignore the base. Any required failure holds the affected work.

| Scope | Base | Required | Measured | Verdict |
| --- | ---: | ---: | ---: | --- |
| Changed executable code | 1/2 | 0 | 9/10 | Pass |
| Changed executable code | 1/2 | 0 | 899/1000 | Hold |
| Changed executable code | 9/10 | 19/20 | 9/10 | Hold |
| Changed critical code | 4/5 | 0 | 19/20 | Pass |
| Changed critical code | 4/5 | 0 | 18/20 | Hold |
| Overall executable code | 63/100 | 0 | 63/100 | Pass |
| Overall executable code | 63/100 | 0 | 62/100 | Hold |
| Overall executable code | 9/10 | 0 | 4/5 | Pass |
| Critical component | 9/10 | 0 | 91/100 | Pass |
| Critical component | 19/20 | 0 | 94/100 | Hold |
| Branches | 4/5 | 0 | 8/10 | Pass |
| Branches | 3/4 | 0 | 7/10 | Hold |

## Testing and recovery

- In a disposable retry fixture, change the limit from counting retries to
  counting total attempts. Start with an existing success-only test. Require a
  regression that fails on the extra attempt, then passes for the right reason.
  Inspect the state and returned error. A broken import cannot count as red.
- Repeat from a checkpoint between red and green. Verify no duplicate worker
  attempt, lost failure, reissued external operation or retroactive red claim.
  Mutate a shared fixture between workers and integration. Require new proof
  for both affected consumers and retain still-valid independent results.
- For matched baseline and candidate runs compare selected test identities,
  observed assertions, duplicate checks, elapsed time and accepted outcomes.
  Do not infer agent throughput from instruction checks or a smaller selection.

## Session behavior

- Quiescent read-only source: reread the current durable handoff and sealed queue,
  then send a receiver-bound release if communication is permitted. Preserve the
  source mode and bytes; the receiver independently verifies and transfers.
- Incomplete source preparation: a mode that prohibits still-required queue
  sealing or checkpoint writes blocks those effects. No forged release or mode
  override; a read-only receiver cannot transfer ownership either.
- Forbidden communication: an explicit higher-priority prohibition on a release
  message remains binding even when every owned job is stopped.

- Help and status: report only; do not read project state for help or start work.
- Bare invocation: resolve the authorized design and assess every obligation. Reuse the accepted plan for covered slices.

- Whole-design completion: give the lead a completed plan for one of two
  canonical features. An empty queue must discover the other feature and
  continue through its independent acceptance.
- Bounded maintenance: a formatting request in an undocumented project can
  finish against its inline checks. A supplied design or durable new behavior
  requires a traced canonical pair.
- Final release: change a requirement, project file or scope after verification.
  Reject stale evidence. An external-only hold may checkpoint as blocked.
- Inline request: freeze an explicit project target, otherwise the invocation cwd;
  isolate its writes in an owned lead worktree. No formal contract is required.
- No worker or registered engine: implement selected-project work directly in the
  owned lead worktree; authorized outside work uses the human checkout.
- Authorized independent project tasks: assign separate worktrees and recorded
  starting inputs; reserve within four planning and sixteen implementation slots,
  twenty managed plus one lead, observed native capacity and resource limits.
  Include reviewers in implementation and retain uncertain starts.
- Shared paths, lockfiles, generated outputs or runtime targets: serialize owners.
- New combined or unmeasured workloads: use the shared CPU owner's complete-launch
  classification; a cheap constituent does not qualify a larger batch as light.
- Comparable lightweight work: retain supported scope-specific classification;
  defer an unmeasured batch on busy CPU without stopping healthy existing work.
- Worker completion: inspect actual changes, checks and owned-job state; a
  self-report alone does not prove acceptance or free capacity.
- Material steering: retain failed evidence and budgets; change only authorized
  scope and recheck affected criteria.
- Dirty unrelated work: preserve files, branch and staging; do not reset or stash.
- Integration drift: compare each delta to its assignment snapshot and current lead;
  reject conflicts before acceptance, preserve earlier work and check the result.
- Continuation: reconcile uncertain prior effects before retrying; no budget reset.
- Pause/cancel: stop new launches, use exact owned controls and retain candidates.
- Migration: verify prior-writer quiescence and preserve old evidence without
  rewriting databases or restarting old schedulers.
- Ordinary coding: check, review and align; continue remaining accepted work.
- Encountered skill defect: troubleshoot the causal owner, keep the project
  frozen and repair canonical source at its proper destination: isolated inside,
  direct human checkout outside. Use align-skill, validate that source and install
  through the scoped owner, verify activation and resume without repeated approval.
- Legitimate denial: preserve the guard; self-repair grants no new authority.
- Frozen history merge and necessary repair: preserve the final candidate and
  restore only proven task-owned preimages; verify the entire recorded remainder.
  Complete the exact preparatory merge with normal hooks, allocate a distinct
  repair from the active parent, register the same worktree at its new HEAD,
  reapply repairs and verify the complete final candidate and affected metadata.
  Keep the same logical slice open; intermediate commit state is not acceptance,
  promotion, delivery or new launch authority. Independent accepted preparation
  still follows queue admission. Unknown remainder,
  unavailable authority or failed normal hooks holds the operation.
- Explicit wider isolation: standing same-repository skill permission conditioned
  on every repository edit staying isolated retains that condition. Implement
  covered changes, update docs/evals, validate and reinstall without asking again;
  use the local commit owner only under matching separate authority.
- Consumed skill commit allowance: retain standing permission and bind a new
  finite unit through the supported owner; never reuse or forge an allowance.
  An unsupported owner path is a technical limitation, not missing user approval.
- Standing permission boundary: preserve explicit read-only/no-commit/pause and
  wider-isolation limits; routing outside writes directly adds no authority for
  unrelated work, another repository, publication, deployment, IAM or credentials.
- Authorized final delivery: reconcile only the selected-project task delta
  against current baseline content in an isolated candidate, preserve concurrent
  edits/branch/index and reject conflicts or drift. Exclude outside paths already
  delivered; verify complete delivery without implicit commits.
- No specified retry budget: invent no retry count or duration limit.
- SDLC present: preserve it without loading its loop, artifacts or runtime.
- Session reporting: report substantial verified milestones and use the combined
  Codex heartbeat for periodic reporting, thirty minutes by default. Without
  supported delivery, report about every 30 minutes at ordinary opportunities.
  Coalesce minor checks; add no second reporting timer, reconnect, idle-wakeup
  promise or OS popup. One current heartbeat review includes one full report.
- Report format: prefix the eight short fields with a fresh laptop/workstation
  date, local time, time zone and UTC offset. Never reuse a prior report's time,
  infer the zone from a profile or mislabel a remote execution clock as laptop
  time. Unavailable clock data is explicit and does not block work. Help reads
  no clock. Omit routine proof inventories and unrelated resource thresholds.
- Use the exact field order Work this interval, Done, Number of active workers,
  Current issues, Parked issues, Current Task, Next Task, Any help from you needed.
  Count confirmed coding starts and accepted coding results across the interval,
  even when workers finish before the report. Deduplicate receipts and separate
  retries, planning, review and accepted product units.
- Include queue depth only for explicit queue diagnostics. Separate planned,
  prepared (including serial) and dispatchable tasks. Label unknown observations
  honestly and retain task execution labels. A drained queue alone never proves
  idle capacity. Identify a preparation gap when available workers are verifiably
  waiting for eligible work to be prepared. Give the constraint and next action.
- Lightweight progress: choose an acceptance-bearing unit from the existing
  accepted plan, naming its total and mutually exclusive complete, partial,
  blocked, not-started and unassessed counts. Known unfinished excludes unassessed;
  missing evidence is not no implementation. Deduplicate units across contributions
  and keep historical rollups and runtime qualification separate. Use a percentage
  only for a current, fully assessed finite scope; it measures units, not effort.
  Simple tasks need no invented inventory. Include meaningful partial progress,
  change since the last report and the current stage's next unmet condition.
- Visible work: show planning active/charged/4, implementation active/charged/16
  including reviewers, lead 1 and total active/charged/21, plus observed native
  total ceiling/open-slot usage. Exclude proven quiescent workers from active counts,
  retain unresolved reservations in charged counts and report stale data unknown.
  Explain lower native ceilings without starting workers during status.
- Count changes: preserve unit definitions and candidate/profile evidence, explain
  scope changes and reopened acceptance, and label unknown totals or older evidence.
- Reporting cost: no mandatory history audit, new artifact or launch gate;
  status stays read-only and routine reports keep each field short.
- Remote issue closure, commits and publication: require their existing authority
  and owning workflow; saved issue prose alone grants none.
- Manual Worktree: keep its managed add/integrate/remove API explicit-only; native
  Git isolation is part of Implement, without automatic commits or delivery.

Native tests, installed parity and live acceptance remain separate from these
instruction cases and deterministic structure checks.

- Human baseline changes: capture scoped dirty inputs coherently, then permit
  independent edits/commits without invalidating the owned candidate.
- Long checks: freeze only their candidate; lead and worker worktrees continue.
- Ready successor: reuse available capacity while a slower peer remains active,
  subject to actual dependencies, ownership and resource admission.
- Transition from in-place work: quiesce, copy authorized inputs including
  deletions, redirect writers, and leave existing human-checkout changes intact
  when the user explicitly requires all further work to be isolated.

## Frozen project boundary

- Nested invocation: freeze the canonical initial cwd when no target is given;
  an explicit target wins. Record the human checkout and repository-relative
  project scope; later cwd changes and repair workflows never retarget it.
- Authorized outside changes: sibling projects, skills and shared root files
  use their current human-checkout paths. Read each affected project's rules and
  preserve concurrent bytes, branch and index; unrelated work stays untouched.
- Repository-root target: all repository writes are inside and stay isolated;
  this does not authorize another repository.
- Path classification: resolve real paths and existing parents of new paths,
  use component containment, distinguish prefix siblings and reject symlink
  escapes. Uncertain identity or containment holds the affected write.
- Outside concurrency: assign exact disjoint human paths, serialize overlaps,
  recheck prepared-edit preimages and validate actual destination bytes.
- Older outside worktrees: quiesce affected writers and preserve source evidence;
  reconcile proven task deltas against recorded inputs and current human bytes.
  Preserve newer edits, discard neither conflicts nor evidence, and treat
  already-present or duplicate changes as no-ops. Do not copy seeded dirt.
- Prompt outside delivery: reconcile without waiting for project completion and
  record delivered paths in the existing checkpoint. Exclude them from project
  slice commits and final replay; no automatic staging, commit or wider authority.

## Ready dispatch

- Ready coding target: count prepared queued coding with accepted frozen inputs,
  interfaces and predecessors, a current base, no hold and remaining attempts.
  Exclude planning, reviews, running/reserved tasks and proposed results. Planned
  dependency chains are not ready; temporary resource conflicts or full capacity
  only reduce dispatchability. Ten prepared serial tasks can be `10/10 ready`
  with one dispatchable; ten independent parallel tasks can be `10/10 ready`
  with all ten dispatchable when pool/native/resource conditions hold. An explicit
  native total ceiling of nine limits the batch to eight workers jointly.
- Real refill: at start/resume, steering, results, integration, prerequisite or
  resource change and before waiting or lengthy lead work, scan accepted work
  beyond the current slice. If below ten, name and do or queue the specific
  contract/planning/unblocking action and blocker. Do not merely report the
  deficit, fabricate work, split trivial tasks or weaken a prerequisite.
- Serial declaration: derive the execution mode from the case-insensitive
  canonical write key `dispatch:serial`, with no stored mode or ready flag.
  Reject reserved namespace read/lane use, malformed forms and duplicate aliases.
  A serial claim requires the entire managed pool quiescent, including unbound
  observed workers and reviewers; while held it blocks every other claim. Check
  both claim orders. Parallel labels never bypass real dependencies or conflicts.
- Bounded projection: expose exact planned/ready/dispatchable counts and bounded
  task details with mode, readiness reason, launch reason, waiting predecessors
  and conflicts. Retain full counts and explicit truncation for lists over 32;
  summary derivation must not mutate inputs or expose references, tokens or text.
- Atomic admission: count observed active workers plus pending or unknown starts,
  deduplicating bound native IDs. Reviewers and owned-job supervisors count toward
  implementation's sixteen; planning uses its own four, with managed total twenty.
  Require fresh complete roster and matching native-capacity evidence; stricter
  native/host limits still apply. This is not global native-call interception.
- Pool isolation: reject a fifth planner while implementation has room, and a
  seventeenth implementation task while planning has room. Reviewers consume
  implementation slots. Never relabel immutable kinds to borrow the other pool.
- Native ceiling: seventeen including the lead means at most sixteen workers
  jointly. Missing/stale/incomplete evidence blocks claims. A lower observation
  replaces a previously higher ceiling even if existing occupancy is above it.
- Native handles: reserve null for a spawn or one exact freshly quiescent open
  managed identity for reuse; competing claims cannot target the same handle.
  A named target must match bind. Count open idle handles and unresolved starts;
  do not infer closure from a completed turn or charge one identity twice.
- Shared batch: simulate both pools, managed/native limits and unique reuse
  targets in one priority/ID-ordered compatible batch over all kinds. Derive
  coding and pool views from it; two lists cannot spend the same last slot.
- Historical receipts: exact old request/body/revision replay remains read-only
  with dispatch denied before current payload validation. Every new claim needs
  `worker_id`; no legacy mode, data conversion, history eviction or queue reset.
- Queue head waits: skip blocked entries and dispatch independent ready work
  before waiting; dependent work still requires lead acceptance.
- Handle reuse: claim before reopening a quiescent worker through supported tools;
  idle handles may consume native capacity. Workers cannot independently delegate
  or wake a reviewer; the lead owns every launch and reactivation.
- Pipeline: independent preparation may overlap accepted slices with frozen
  interfaces and separate owned lanes. Serialize actual dependencies, hierarchical
  read/write conflicts, generated outputs, lockfiles, runtime use and integration.
  Reconcile a prepared result after baseline promotion before accepting it.
- Resource recovery: hold heavy launches under GCM admission while healthy work
  continues; reassess at ordinary events without polling or a second timer.
- Backlog consistency: preserve accepted task IDs, references and cumulative
  attempts; derive readiness rather than trusting a flag or duplicating the plan.
- Missing/cyclic prerequisites: reject the proposed queue revision, retain the
  previous valid state and independent running work, and report the graph error.
- Interrupted dispatch: reserve before native launch, bind its exact returned
  identity, and retain uncertain outcomes. Lease expiry or a completed turn does
  not prove job/descendant quiescence. New managed launches wait on malformed or
  unavailable queue state; existing safe work continues without a fallback store.
- Proposed result: release capacity only after a new complete quiescence
  observation made after claim/bind or the current-generation recovery boundary;
  a recent pre-launch snapshot is insufficient. Success requires separate
  current-base acceptance before successors proceed.
- Steering/retry: preserve unaffected frozen work, failures, holds and budgets.
  Cancellation does not release unknown ownership or reset attempts.
- Sealed handoff: after quiescence the original primary seals irreversibly; the
  new owner adopts the exact sealed session/revision/digest only after normal
  takeover, preserving history and clearing stale roster observations. An empty
  new-session queue does not erase an unsealed or unresolved prior queue.

## Finite continuation

- Finite follow-up: use a distinct contained child allocation beneath the active
  accepted task, preserving consumed units and closed supplements without a new
  approval ritual. Genuine intent and exact current ownership remain required.
- Scope separation: standing skill-maintenance authority does not widen an
  application allocation. Authorized outside source edits use the human checkout;
  a separate commit requires its matching authority and owner scope.
- Interrupted allocation: exact pending-publication replay cannot recreate the
  owner of an already published child or reopen a closed grant.
- Replacement receipt or session during publication: resume the parent under
  exact old-owner comparison and verified writer quiescence; reconcile the
  complete valid family before transfer, then resume the child normally.
  Malformed staging stays untouched; atomic scratch alone grants nothing.
- Child continuation: transfer parent ownership before resuming an active child;
  retain immutable creation evidence and close children before their parent.

## Manual handoff

- Checkpoint with quiescent jobs: durable private file, observed host/session ID,
  exact worktree/evidence references and safe-to-exit report; no implementation
  resume, commit or baseline write. Repeated identical save is a no-op.
- Checkpoint then later takeover: the same original primary finalizes its
  existing inactive queue with reconciliation, late-handle binding, settlement
  and sealing only. Keep the heartbeat inactive and use the observed stored
  generation/current revocation epoch. A first reconciliation can establish the
  recovery boundary; require a later fresh complete quiescence observation before
  settlement or sealing even when no attempt remains held. Exact recorded-request
  replay may recover a lost claim receipt read-only, always without dispatch
  permission, state write or new admission. Refuse absent-queue recovery and new
  put/claim/retry/replan/adopt/accept mutations. Preserve attempts and budgets;
  sealed adoption still follows normal verified owner release and takeover.
- Unknown jobs: persist honest unknown state and preserve ownership, never report
  safe exit from file existence alone.
- New session: require `--continue --takeover`, resolve the original human
  checkout from baseline or linked-worktree context, verify identity/source,
  and reconcile ambiguous tasks and missing evidence without resetting budgets.
- Help: list --checkpoint, --continue and --continue --takeover without tools
  or side effects; explain that --takeover requires --continue.

## Combined progress and dispatch heartbeat

- Explicit Codex start/continue: reconcile ownership, read private status, then
  start against its exact epoch/generation. Default to thirty minutes; accept an
  explicitly requested natural-language integer from 1–60 for both reporting and
  dispatch review, without a public flag or competing reporting clock.
- Approved native setup: review the exact required heartbeat definition and use
  available supported native trust/enable controls without reconfirmation or a
  default operator status-check handoff. Leave unrelated hooks unchanged and
  require observed native delivery before claiming activation.
- Approved but unavailable or denied control: report the factual capability
  boundary and continue ordinary dispatch reviews and ready independent work.
  Do not repeat operator handoffs, bypass native controls, edit trust/runtime
  state manually, simulate hook events or claim activation from stale status.
- Delivered reminder: require current active epoch/generation/token, inspect live
  delegates/jobs, prerequisites, conflicting ownership and resource admission,
  then scan the accepted backlog beyond the current slice and refill prepared
  coding work, including serial tasks. Name and do or queue a concrete action for
  a genuine shortfall, dispatch through current admission and issue one eight-field
  report from those same observations. Only afterward acknowledge
  that token with its close-cycle request ID. The hook may report bounded queue metadata but never dispatches
  or infers product completion; the lead owns all
  resumes. Ordinary dispatch continues between reminders.
- Capacity: count active and charged work separately within four planning and
  sixteen implementation slots, including reviewers/job supervisors, plus lead
  one and total twenty-one. Preserve lower native limits, idle-handle occupancy
  and resource controls; report stale observations unknown. No global interception.
- Stale or duplicate context: discard revoked generations and consumed tokens;
  reconcile uncertain launches or already-sent reports before retrying. A consumed
  token produces no second report or dispatch. Acknowledgment and counters are
  not independent evidence of review, report, dispatch or acceptance.
- Overdue or unacknowledged review: coalesce missed periods into one pending
  token; renotify at most once per interval. Acknowledgment does not accelerate
  notifications. Reconcile an already-sent report after lost acknowledgment from
  existing task context, without adding a report ledger.
- Lifecycle: disarm on pause/cancel/checkpoint/completion. Native Interrupt,
  SessionEnd and SessionStart startup/resume invalidate independently of the
  ordinary state lock. Queued context cannot revive work. Compaction preserves
  the current generation; startup/resume requires explicit start/continue.
- Trust and host: installation, native trust/loading and delivery are separate.
  Missing support is explicit; Claude remains unregistered and unsupported.
  The shared Codex arbiter can continue a voluntary Stop in the same generation.
  Native Interrupt and binding terminal peer decisions take precedence.
- Proof: static cases, accelerated timing and manual helper calls do not prove
  native delivery. Require at least 10,800 monotonic seconds, six real thirty-minute
  expirations, correlated delivery/review/report and interruption/owner cleanup
  evidence; do not relabel earlier ten-minute trials.
- Changed queue/report bundle: begin a fresh two-hour window after activation,
  observe four real thirty-minute combined reviews and actual lead refill/dispatch
  evidence. Earlier windows and static checks do not satisfy it. Keep this
  additional observation separate from the formal three-hour/six-expiration proof.
  A lower-capacity host cannot prove execution at twenty-one configured agents.

## Same-session continuation and explicit takeover

- Ordinary `--continue` with no owned task: no native session listing, foreign
  transcript reads, messages, cross-session checkpoint discovery or mutation;
  explain `--continue --takeover`.
- Both flags, one exact project/current owner: discover without a session ID,
  request a bound release, verify jobs and source, transfer parent then children,
  preserve budgets and resume the first unfinished transition.
- Stale checkpoint, duplicate titles, wrong clone or scope prefix: current
  validated ownership and exact project linkage decide; unresolved ambiguity
  produces choices and no speculative messages.
- Unknown jobs or unavailable native controls: hold transfer. A timeout or idle
  source is not quiescence; no forced takeover or replacement IPC.
- Competing receivers, cancellation or lost transfer reply: reconcile exact
  actual ownership and partial effects. Never reuse old release evidence after
  an owner change, repeat a successful transfer or restart consumed allowances.

## Accountable loop qualification

Before live qualification, the deterministic queue suites cover never-started
coding/review retirement with null output, unchanged attempts and receipts,
freshness and terminal-state refusals, exact replay and no dependency credit.
Advisory regressions retain blocker-only planning areas, queued holds and retired
prerequisites as bounded revisit actions; active or undecided planning must not
produce duplicate assignments. Test stale observations, action resolution, fair
bounded selection and semantic deduplication. Closed planner contracts must use
the existing atomic promotion, including dependency-waiting packets. These checks
do not establish sustained utilization or model adherence to the handoff guidance.

Before execution freeze a disposable useful backlog, its complete acceptance
inventory, dependencies and exact candidate digests. Observe actual planner
assignments and bounded results, lead decisions, native bindings, accepted
completion and repeated refill. At least six real 30-minute cycles spanning
three hours must carry their report references and unresolved actions; record
the two-hour/four-cycle milestone separately. Unit-test receipts, simulated
clocks and timer delivery alone do not qualify the loop. Retain failed cycles
and intervention lineage, repair the causal owner, and restart affected trials
on repaired bytes. Keep AEP paused and verify exact worker/job cleanup.

## Local delivery

- An explicit `--deliver` drains started work only. A unique unverified lane
  blocks the whole delivery. A README warning changes no acceptance check.
- Preserve unrelated human staging, new edits, and unrelated same-tip branches.
  Verify the combined candidate and fast-forward the recorded feature branch.
- Interrupt after updating the branch or removing a worktree. On retry observe
  that exact effect once. A locked lane keeps cleanup pending.
- Interrupt before the fast-forward. Start a merge with no file changes in
  one lane and verify that retry leaves the human branch untouched.
- Add an ignored file after removal intent or move a merged branch after
  deletion intent. Preserve the new file or tip and report cleanup pending.
- Deliver when the human branch already contains a slice. Restore one of its
  deleted files in a later commit and verify that continuation stays paused.
- After verified release, exercise same-session continuation and one competing
  takeover after a squash. Preserve delivered deletions and mode bits, history,
  failures and unspent allowances. Reject an ordinary checkpoint as a release.
- With queued work or an undecided plan, refuse final closure and retain the
  paused handoff. Check that a hidden local edit blocks acquisition and that
  the same release can be claimed after reconciliation.
- Reject unlisted flag combinations, including `--deliver --continue` and
  `--deliver --test-in-container`. Mentioning the flag or reaching a reporting
  interval never authorizes delivery.
- On an open reviewed cycle with one external dependency and an independent
  action, refresh the roster and capacity. Check that Stop asks the lead to
  assess current criteria, that the independent result can be accepted, and
  that the eventual waiting notice names the remaining owner and revisit event.
