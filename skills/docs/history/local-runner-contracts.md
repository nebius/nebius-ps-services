# Historical local runner contracts

Exact predecessor blocks preserve prior contracts, proposals and evidence.
They are historical, not current entry instructions. New delivery uses
REQ-095 through REQ-098 in the canonical pair.

<!-- markdownlint-disable MD001 MD024 MD013 -->

<!-- REQUIREMENT: REQ-095 status=satisfied priority=P0 type=feature -->
### REQ-095: Deliver software locally through one simple execution engine

#### User Story

A laptop user runs Implement for brownfield changes or SDLC for lifecycle
increments using Codex or Claude. Delivery speed is the first priority,
installation and usage simplicity second, and code quality third. Required
correctness checks, privacy and preservation of unrelated work remain mandatory.

#### Acceptance Criteria

- AC-001: Both profiles share one foreground Python runner, transactional local
  SQLite state, dependency scheduling and native CLI adapters. No daemon,
  external database, cloud service or general agent framework is required.
- AC-002: The runner owns transitions and schedules independent ready tasks up
  to the accepted ceiling of eight, subject to resources and conflicting claims.
  Model calls, checks, Git operations and reporting run outside transactions.
- AC-003: Current status and heartbeat use bounded current-state queries, not
  recursive historical verification. Required artifacts are checked on use.
- AC-004: Intake accepts current scoped files from Git, dirty, detached, unborn
  and non-Git folders without changing the source index or files. Non-Git input
  gains history only in an owned import repository. Secrets and generated or
  unrelated content are excluded and necessary missing inputs are reported.
- AC-005: Delivery follows the current named destination branch and reconciles
  advances and safe conflicts in an isolated candidate. Dirty Git or non-Git
  delivery applies only verified task deltas, preserving unrelated files, HEAD
  and logical staging. Ambiguous conflicts remain blocked; no user edits are
  implicitly committed. Default/protected-branch safeguards remain.
- AC-006: Workers may edit, test and fix within frozen scope and cumulative
  budgets. Required acceptance cannot be weakened. Unknown effects, changed
  requirements, security failures and exhausted budgets escalate honestly.
- AC-007: Launch, cancellation, uncertain effects and restart have durable
  identities. A stopped CLI alone does not prove all descendants stopped.
  Duplicate results cannot create duplicate effects or reset budgets.
- AC-008: SDLC retains lifecycle traceability; Implement uses a compact change
  contract and relevant existing checks/docs. Keep start, continue and status
  simple, with no user-supplied private IDs and no mandatory project config.
- AC-009: One explicit quiescent migration preserves delivered ancestry, dirty
  candidates, modes, failures, outstanding obligations and remaining budgets.
  Incomplete imports remain incomplete. Old histories remain evidence only.
- AC-010: Installation includes the dependency closure and native capability
  diagnostics. Runtime upgrades occur at safe boundaries. Reports distinguish
  actual workers, useful progress, verification and retained unresolved work.

#### Negative Criteria

- NC-001: Do not add a cloud fleet, permanent service, hidden provider fallback,
  copied-conversation authority or permanent legacy execution path.
- NC-002: Never accept stale checks, overwrite concurrent user changes, publish
  secrets, release uncertain writers, or replay completed effects blindly.

#### Validation Method

Validate schemas, state transactions, native envelopes, exact candidate/check
bindings, preserved source/index state and journaled delivery outcomes.

#### Test Method

Exercise Git and filesystem intake/delivery, concurrent workers, conflicts,
branch switching, dirty staging, crash cuts, duplicate events and migration.

#### Evaluation Method

Observe native Codex and Claude delivery and real worker overlap. Measure model,
check and orchestration time separately; target status and heartbeat below one
second on the reference laptop with substantial retained history.

<!-- /REQUIREMENT: REQ-095 -->

<!-- FEATURE: FEAT-095 reqs=REQ-095 status=ready delivery=verified priority=P0 version=2 -->
### FEAT-095: Shared foreground local delivery runner

#### Requirements Covered

- REQ-095: Fast, simple laptop delivery for Implement and SDLC.

#### Context Evidence

The prior profiles shared Worktree execution. Recovery and statistics performed
long work under broad locks, while conversation invoked each stage. Native CLI
admission also depended on the prior workflow identity model. REQ-094 is superseded for new
execution; historical records retain their original meaning.

#### Design Details

Use a standard-library Python runner and SQLite current state plus append-only
operation events. Use Python standard-library sqlite3; no database server, service,
credentials or manual configuration. The installer checks Python/SQLite capability
before effects; the runner creates its private database and schema on first use.
One controller writes; native workers return structured results.
Reserve, execute unlocked, then compare current authority and publish atomically.
Retain immutable source/evidence outside the database. Tasks use a dependency DAG,
exclusive path claims, host-resource admission and immediate refill. Skills
describe engineering procedures; the runner owns scheduling and continuation.

Use Codex and Claude CLI adapters with explicit cwd, selected permissions,
structured events and terminal reconciliation. Retain host resource supervision.
One integration checkout and active task worktrees replace nested control planes.
Pin an immutable runner release per run. Later installations affect new runs;
existing runs continue through their pinned release.

Capture working-copy inputs privately and preserve original Git index separately.
Non-Git folders use an owned Git repository. Reconcile against the current named
branch and current working files. Validate the exact combined candidate and bounded
validation inputs before and after delivery. Clean Git receives reviewed history;
dirty Git and non-Git receive a journaled delta without committing user edits.
Only conflicting or changed relevant inputs require renewed validation.

A one-off importer fences the old run after fresh writer/job quiescence, preserves
original work and obligations, and imports incomplete candidates without
acceptance credit.
Archive maintenance and reports do not block unrelated ready work.

#### Selected Option

One local Python engine, embedded SQLite and two native CLI adapters; two thin
public profiles retain their distinct engineering scope.

#### Alternatives Considered

Further extending distributed-style owner journals retains excessive control
cost. A new cloud workflow service or general agent SDK adds operating burden.
A single conversational scheduler lacks independent deterministic continuation.

#### Implementation Boundaries

Shared Worktree runner/store/workspace/native adapter modules, Implement and SDLC
entry procedures, installer closure, focused verifiers and a one-off migration.
AEP application requirements and remote publication remain outside this change.

#### Test-First Success Criteria

- TDD-001: Independent task execution overlaps while conflicting claims wait.
- TDD-002: Dirty/non-Git intake and reconciled delivery preserve unrelated data.
- TDD-003: Crash/restart never duplicates writers, effects or acceptance.
- TDD-004: Current status cost does not depend on retained artifact byte volume.

#### Validation Plan

Run focused standard-library tests and scoped syntax/lint checks, then native
Codex/Claude fixture delivery with memory supervision and installer verification.

#### Test Plan

Test state races, dependency cycles, lost responses, cancellation, stale checks,
Git/folder snapshots, branch movement, staged changes, conflicts and import replay.

#### Evaluation Plan

Compare accepted task delivery and overhead on small representative workloads.
Native execution and migration evidence remain separate from fixture checks.

#### Rollout And Rollback

Implement in isolated source, qualify both profiles, install through the existing
installer, then perform the authorized quiescent migration. Preserve old evidence
and candidate backups until successor verification; never rewind user effects.

#### Done Definition

Both native profiles deliver verified work with bounded control latency; existing
work is preserved and resumes through the shared canonical engine.

#### Implementation Evidence

Implemented the shared store, dependency scheduler, native host adapters, isolated
workspace and reconciled delivery modules under `worktree/scripts/local_workflow`.
Implement and SDLC use thin entry profiles and pinned engineering procedures.
The installer preflights Python/SQLite and the complete dependency closure.
The Implement verifier observes the same local registry and delivery receipts.
Supervisor setup, resource and timeout failures remain distinct from retryable
completed check failures. The one-off importer preserves old history and budgets.

#### Verification Evidence

The local regression suite passed 231 tests. Focused follow-up regressions passed
for complete installation closure, check-outcome classification and retry controls.
Independent review found no remaining blocking issue in those fixes. Scoped code,
security, syntax, formatting, documentation and installation parity checks passed.

Native installed trials delivered two overlapping Codex tasks in about 87 seconds
and a Claude SDLC task in about 26 seconds. Sampled status calls stayed below
0.11 seconds on the reference laptop. Native process groups ended quiescent.

An authorized retained application run was fenced and migrated with its accepted
ancestry, unfinished files and original accounting preserved. A resumed task
delivered a scoped typing repair in about 278 seconds on one additional attempt,
passing its original 106 functional cases, lint, format, typing and independent
review. Its declared verification-input adapter retained the original oracle
without replacing newer delivered tooling. This verifies that migration and
resumption path; it does not claim completion of the application backlog, live
cloud behavior or the separate browser/application qualification lane.

<!-- /FEATURE: FEAT-095 -->

<!-- REQUIREMENT: REQ-096 status=active priority=P0 type=feature -->
### REQ-096: Continue the accepted local backlog without an idle-chat dependency

#### User Story

A user starts Implement or SDLC once and receives continuing software delivery
through the accepted backlog while the native app session remains open.
Speed remains first, simple installation and use second, and code quality third.

#### Acceptance Criteria

- AC-001: Both entry profiles idempotently ensure one shared project supervisor.
  The installer supplies code and hook registration; no OS service or extra setup.
- AC-002: Ready independent tasks dispatch immediately up to eight concurrent
  native calls, subject to existing resources, dependencies, claims and budgets.
  Completion refills capacity immediately; transient waits recheck every 60 seconds
  without consuming attempts or becoming product failures.
- AC-003: A durable accepted backlog distinguishes batch delivery from project
  completion. Bounded planning prepares and validates the next eligible batch;
  independent work continues around genuine blocked items without changing scope,
  weakening checks or replenishing attempts.
- AC-004: One cross-host project owner prevents duplicate supervisors and workers.
  Pause and cancellation override automatic continuation. Restart reconciles exact
  owned invocations before another reservation; stale heartbeat is not quiescence.
- AC-005: A verified native runtime process owns supervisor lifetime. App closure
  checkpoints and safely stops owned work; session-start reconnection resumes only
  an already authorized objective, never an explicitly paused or cancelled one.
- AC-006: Current status shows project and batch progress, ready/running/waiting/
  blocked counts, last useful progress and next observation. UI model wake is not
  required; unresolved issues are reported every observation minute, even when
  unchanged or other independent work is active.
- AC-007: One-off adoption of retained work preserves delivered ancestry, dirty
  candidates, frozen verification and cumulative budgets. The old engine stays
  fenced and completed work is not replayed.
- AC-008: While the verified app session remains open and the host is awake,
  the same supervisor
  observes unfinished blocked work every 60 seconds, subject to OS scheduling. It invokes the
  existing coordinator when accepted work becomes eligible, including after a
  completed authorized recovery, without requiring another user prompt.
- AC-009: The coordinator derives serial order from accepted dependency edges
  and admits independent tasks together, up to the shared eight-worker limit.
  The watcher never guesses new dependencies, clears holds, resets attempts or
  retries an unchanged blocked task. Pause, cancellation and app exit still win.
- AC-010: Publish current watcher observation, next observation, coordinator
  activity and a complete private report of current blockers, declared holds,
  unknown effects, recovery fences and resource waits. Include safe reason codes,
  affected batch/task identifiers, remaining attempts and next actions. Refresh
  the report every 60 seconds while issues persist, including unchanged issues
  during independent work. Deliver bounded messages inside the owning Codex or
  Claude session on supported session/tool events, deduplicated per session and
  interval. Never issue macOS desktop notifications or use them as a fallback.
  Report unavailable session delivery without disabling scheduling or claiming
  user receipt; an idle session with no hook event is not guaranteed a message.
- AC-011: System sleep suspends execution. After wake, promptly perform one
  current-state recheck without replaying missed ticks or duplicating workers.
  Optional explicit `nosleep4mac` usage remains separate AC-only host policy;
  workflow entry never changes power settings or promises wake/closed-lid support.

#### Negative Criteria

- NC-001: Do not install a permanent daemon, second scheduler or cloud fleet.
- NC-002: Hooks never plan, check products or dispatch workers directly.

#### Validation Method

Check durable queue transitions, project ownership and bounded current-state reads.

#### Test Method

Exercise duplicate starts, transient waits, dependent and independent tasks,
paused/cancelled/restarted sessions, stale identities and consecutive batches.
Cover blocked observation, authorized recovery wakeup, dependency chains,
parallel groups, notification failures and installed hook-to-supervisor startup.

#### Evaluation Method

Observe native Codex and Claude worker overlap, idle-chat continuation, safe
restart and real delivery; report scheduling latency separately from task time.

<!-- /REQUIREMENT: REQ-096 -->

<!-- FEATURE: FEAT-096 reqs=REQ-096 status=ready delivery=not-started priority=P0 version=4 -->
### FEAT-096: App-session supervisor and accepted-backlog continuation

#### Requirements Covered

- REQ-096: Continuous, idempotent local delivery while the native session is open.

#### Context Evidence

Before the supervisor changes, the runner exited as blocked when transient admission left no local
futures. It delivers an admitted plan but has no project-backlog continuation.
Its native process reconciliation and immediate active-worker refill are retained.

#### Design Details

Extend the existing Python/SQLite engine with project objectives and backlog items
mapped to immutable batch plans. An app-bound supervisor invokes that same finite execution
owner and bounded read-only native planning for missing batches. Validate returned
plans against accepted item scope, dependencies, frozen checks and cumulative
budgets before admission. Planning counts toward native concurrency. Keep blocked
items and continue eligible independent batches; completion requires the entire
accepted backlog and its delivery criteria, not merely one model result.

Use one host-neutral project ownership lock and verified native process identity.
Repeated entry returns the existing supervisor. Session-start reconnects only
previously authorized work; hooks remain bounded launch/reconnection adapters and
never dispatch tasks or run checks. Explicit pause/cancel always takes precedence.
App-session loss checkpoints and quiesces owned process groups; recovery uses
existing exact invocation reconciliation rather than heartbeat expiry.

Dispatch and refill immediately on state transitions. Persist resource/shared-slot
wait reasons and recheck at 60 seconds with interruptible waits. Observe existing
CPU/memory policy. Status reads current projections and reports useful progress
separately from process liveness. No historical archive scans or periodic model
calls are needed. No UI wake API is assumed.

The supervisor remains alive when the finite coordinator reports genuine blocks.
It samples bounded current-state projections every 60 seconds, records next
observation and invokes the same coordinator when a fully published recovery
restores active authority. It releases the execution lock during blocked waits;
no blanket continue, requeue or history traversal runs on a timer. Paired journal
completion and the executing runtime pin remain required. Runtime replacement
requires a stopped supervisor and explicit adoption, never hot-loaded code.

The deterministic Python timer checks monotonic and wall-clock deadlines so
resume from system sleep triggers one current-state check, not catch-up dispatch.
No process can run during OS sleep. The separately and explicitly invoked
`nosleep4mac` user agent may prevent sleep on AC while preserving display locking
and battery policy; workflow startup neither installs nor owns that service.
It cannot wake an already sleeping machine or guarantee closed-lid operation.

A single coordinator owns serial dependency order, independent ready sets and
resource/exclusive-claim admission. It refills on completion rather than waiting
for the next observation tick. The watcher owns observation and wakeup only;
there is no second scheduling loop or conversational coordination requirement.

Each minute the bounded private watcher projection contains the full current issue
report, including blocked and unknown batches/tasks during other active work,
declared holds, current resource waits, pending recovery and reporting failures.
Read current projections from each exact bound run, never event or archive history;
report partial coverage rather than treating an unreadable run as healthy. Use
allowlisted reason codes and fixed action text; do not publish raw worker prose,
command output, credentials or private endpoints in reports or desktop messages.

Version 4 removes desktop notification execution. The deterministic watcher
continues its 60-second private report and coordinator wakeup. The installed
session hook renders bounded advisory messages through native systemMessage and
supported model context on SessionStart, UserPromptSubmit and PreToolUse events.
Only SessionStart reconnects; other events read the nearest registered project's
current report and do not call execution owners, scan history or launch a model.
Deduplicate per native session and report interval in hook-private state. Validate
all projected report fields independently; emit only safe identifiers, allowlisted
categories and fixed actions, with age/partial-coverage limits. Never emit arbitrary
worker text, commands, paths or secrets. Hook failures remain nonblocking.

Session output is event-driven. No event means no guaranteed visible message;
never inject a new user prompt, write into a terminal device, or claim model wake,
user receipt or background chat delivery. There is no desktop fallback. Sleep/wake
performs one current report, never a backlog of missed messages.

Keep host reporting separate from pinned product execution. On stopped replacement,
the installed supervisor may capture a trusted immutable host-reporting entry in
its existing launch directory and bind its exact digest to the launch record.
A fresh child verifies that entry and the selected product release before product
imports, then runs the same pinned watcher/coordinator with the existing explicit
notification callback set to projection-only. Preserve project/run pins, databases,
budgets, accepted items and candidates. A projection-only callback reports direct
delivery unavailable, never submitted. Retain the same supervisor ownership lock,
application lifetime, pause/cancel and exact process-group draining. Do not mix
installed product modules with pinned imports or introduce a second scheduler.

For activation on a stopped blocked project, the existing journaled amendment
owner also accepts an explicit runtime-only update. It verifies the same exact
predecessors, candidate and native quiescence, changes only runtime bindings, and
preserves task/item/project state, holds, plans, results and consumed budgets.
It cannot authorize scope expansion, clear a hold, requeue a task or run checks.
Paired journals and explicit restart remain required; no hot-loading or raw
SQLite edits are allowed.
Blocked recovery still belongs to its authorized root owner and does not become
permission to alter scope, tests, holds or budgets. Notifications do not wake a
model or invoke arbitrary commands supplied by project content.

#### Selected Option

One app-bound local supervisor around the shared runner for both entry profiles.

#### Alternatives Considered

A one-minute conversational prompt does not own backlog progression. A permanent
OS service or external workflow platform adds unnecessary operating complexity.

#### Implementation Boundaries

Shared local runner/store/native ownership, project backlog, entry/continue/status
controls, scoped installer/session hooks and their tests. Reconcile reusable skill
contracts through this pair; AEP continuation imports only accepted existing work.

#### Test-First Success Criteria

- TDD-001: Initial resource refusal later admits without another prompt or spend.
- TDD-002: Concurrent entry and cross-host reconnect retain one executing owner.
- TDD-003: Batch completion advances independent accepted work automatically.
- TDD-004: Pause, app exit and uncertain writers cannot trigger duplicate effects.
- TDD-005: A blocked project is observed twice without spending an attempt;
  authorized recovery then causes the same supervisor to dispatch without a prompt.
- TDD-006: A dependency chain stays serial while three independent tasks overlap;
  no ninth managed native call is admitted.
- TDD-007: Unchanged issues produce reminders on consecutive minute intervals,
  including blocked peers during active work. Reconnect and same-interval state
  changes cannot duplicate reminders. Resolution stops reminders; failed or
  uncertain delivery remains visible and later intervals are independent.
  Installed hook replay reuses one supervisor and preserves budgets.
- TDD-008: Suspend/resume and wall-clock corrections trigger one fresh check;
  advisory storage failure cannot halt product work or submit an unrecorded notice.
- TDD-009: Interrupted paired recovery remains ineligible until run completion;
  executing-pin validation under the project lock precedes any planning or dispatch.
- TDD-010: Runtime-only adoption preserves blocked/exhausted task state, holds,
  results and counters; scope/requeue requests are rejected and partial journals
  remain fenced until paired completion.

#### Validation Plan

Run focused store, scheduler, process, hook and installer tests plus explicit align.

#### Test Plan

Cover fault cuts, PID reuse, blocked dependencies, source changes, attempt carry,
missing planning inputs and no-op repeated installation/reconnection.

#### Evaluation Plan

Run bounded native trials for both hosts, then observe resumed AEP workers and
actual delivery. Do not equate installed parity or fixtures with whole AEP delivery.

#### Rollout And Rollback

Publish the contract, implement and review source, install selected closure,
import the remaining accepted backlog once and launch the new supervisor.
Retain pinned completed runs and migration evidence; preserve unrelated edits.

#### Done Definition

Both profiles continue accepted work autonomously with truthful current status,
verified native ownership and no repeated setup or worker-creation approvals.

#### Implementation Evidence

Version 4 session-only reporting is ready for implementation and qualification.
Earlier desktop-reminder evidence below describes historical versions only.
New qualification must prove no desktop invocation, safe session output and
deduplication, unchanged pinned product imports/state, and stopped replacement
with actual timer and installed hook observations separately for each host.

Prior version implemented shared project/backlog state, app-session supervision, immediate
task dispatch and refill, interruptible 60-second resource waits, bounded native
planning and independent plan review, exact process reconciliation and cumulative
attempt preservation. Entry and SessionStart adapters reuse one owner. Planning
reservations share task capacity; unresolved native effects retain their slots.
The default implementation procedure now describes worker engineering only.
The UI owns accepted intent, specification publication and escalated decisions;
it does not run the dispatch loop. No separate conversational coordinator,
database server or permanent OS service is required.

#### Verification Evidence

The earlier local regression suite passed 324 tests and the verifier suite
passed 81. Focused follow-up validation covered shared task/planning reservation
races and unknown-effect retention (53 tests), project/CLI continuation and
pre-claim fault cuts (31), and both entry contracts (25). Source review, scoped
lint, syntax and documentation checks passed.

A native Claude trial observed concurrent authenticated worker processes and
delivered two dependent batches comprising three tasks after the initiating
chat turn ended, in about 70 seconds. Independent final checks and exact owned
process cleanup passed. A separate native Codex application continuation
observed two concurrent workers with retained budgets; one proposal passed its
288 original functional cases plus lint/type checks, but independent review
stopped on a large-file inspection restriction. No delivery was inferred.
A restricted Codex qualification fixture could not observe Darwin boot identity;
its permissions were preserved and the fixture was cleaned up. Installation and
the successful selected-host startup do not qualify that restricted configuration.

Version 3 recurring issue reporting is implemented. The shared runtime suite
passed 456 tests, and nine reconnect-hook tests passed. The final
wait-category correction passed 21 focused watcher tests. Reports include
blocked peers during active work, declared holds, current task budgets, unknown
effects, recovery fences and partial observation coverage. Cadence tests cover
unchanged issues, slow initial observations, reconnect, resolution and failed or
uncertain notification submission. An existing permission-fault fixture was
corrected to make an actual change under ordinary and restrictive umasks; the
production candidate-preservation rule was unchanged.

Scoped installation verified 686 source-equal files on each host. The installed
Codex hook was invoked twice and reused one supervisor. Two actual reminders for
the same unresolved issue were 60.14 seconds apart, with distinct
notification identities and no task attempts or native model calls. Ordinary
pause stopped the exact fixture process.

A retained blocked application then adopted the installed reporter through the
existing stopped runtime-only amendment. Every task, result, completed check,
declared hold and cumulative attempt remained unchanged, including a failed
task at five of ten attempts. The original candidate was independently checked.
The reconnected watcher reported 28 current issue entries twice,
60.06 seconds apart, without retrying the failed setup check or launching
coding workers. Its known environment failure remains unresolved; these reports
provide no application delivery credit. Notification submission does not prove
the user saw it. Claude source parity and local tests remain separate from native
Claude timer qualification, and no manual OS sleep/wake trial was added.

The following evidence belongs to version 2, not the new reminder behavior.
Version 2 is implemented. The final shared runtime suite passed 447 tests and
nine reconnect-hook tests passed. Reproduced recovery-publication, executing-pin,
advisory-persistence/shape and cancellation races were repaired at their owners.
Tests cover two blocked observations followed by authorized recovery, three
parallel tasks followed by serial dependencies, the shared eight-call ceiling,
sleep/clock jumps, notification deduplication, and pause/cancel behavior.

Scoped installation verified 685 source-equal files on each host. The actual
installed Codex hook and registered wrapper reused one supervisor in an isolated
blocked trial. Observations were 60.14 seconds apart; pause stopped the exact
process with no task attempts or native model calls. A retained application then
resumed through the same installed hook after authorized validation-only recovery,
with its original cumulative budget and successful peer preserved. The live
check passed adapter admission, then failed the original Python 3.12 environment
assertion. Its candidate and consumed attempt were retained; the watcher continued
observing the blocked project without automatic retry. No new application delivery
is claimed.

Notifications were submitted through the platform mechanism; user receipt was
not inferred. Claude has the same installed source and local contract coverage,
but this change has no new native Claude timer trial. Sleep/wake behavior is
covered by clock-control tests, not a manual system-sleep, lock or power-transition
trial. Optional AC-only keep-awake service health is independent of workflow proof.
The general structure validator retains the same pre-existing entry-skill findings
as the prior installation; the changed scope introduces none.

The prior single-batch and missing-amendment limitations are addressed by FEAT-097
and FEAT-098. Existing pinned runs still require an explicit stopped upgrade;
installation alone never changes their execution code. Restricted-host capability
and unfinished application delivery remain explicit; status is implemented rather
than fully verified across all host configurations.

<!-- /FEATURE: FEAT-096 -->

<!-- REQUIREMENT: REQ-097 status=active priority=P0 type=feature -->
### REQ-097: Recover accepted work without discarding its history

#### User Story

A user continues blocked local delivery after a narrow authorized correction
without losing candidates, completed evidence or cumulative attempt budgets.

#### Acceptance Criteria

- AC-001: One root-owned amendment operation binds the exact failed task,
  predecessor revision, authorized scope change and recovery stage. Workers
  propose gaps but cannot expand their own scope. Existing authorization is
  reused without repeated routine confirmation.
- AC-002: Preserve task identities, original failures, candidates, criteria,
  checks and attempt ceilings. Repeated amendments are idempotent; the next
  reservation uses the existing cumulative budget.
- AC-003: Preserve stage evidence separately. Reuse a pass only when its
  candidate and relevant validation inputs remain exact; otherwise rerun it.
  Validation-only recovery may skip coding without skipping required checks.
- AC-004: Reconcile unknown effects and require affected native work quiescent.
  Journal project/run revisions so interruption never exposes mixed authority.
  Pause/cancel override recovery. Holds need bound resolution evidence.
- AC-005: Upgrade pinned runtime and private schema only through an explicit
  stopped transition; retain originals and provide a one-off migration for
  current blocked work. No candidate or installed-code overwrite implies proof.
- AC-006: Recover a stopped blocked planning item before a task run exists.
  Bind its exact accepted item, consumed planning attempt, original native
  outcomes and root-supplied resolution evidence. Preserve accepted scope,
  checks, dependencies and limits; retain old proposals and findings. The next
  normal planning claim consumes the original remaining allowance and requires
  independent review. No supplied context or proposal grants acceptance.

#### Negative Criteria

- NC-001: Never reset budgets, erase failures, weaken acceptance, silently
  broaden paths, adopt unknown candidate changes or blindly replay delivery.

#### Validation Method

Validate exact before/after bindings, journals, stage evidence and budget carry.

#### Test Method

Exercise duplicates, stale inputs, each crash cut, rejected candidates, unknown
processes, cancelled work and unchanged-candidate validation-only recovery.

#### Evaluation Method

Observe retained application tasks resume through original checks and actual
delivery on supported native hosts, separately from source/install proof.

<!-- /REQUIREMENT: REQ-097 -->

<!-- FEATURE: FEAT-097 reqs=REQ-097 status=ready delivery=not-started priority=P0 version=3 -->
### FEAT-097: Journaled amendment and stage recovery

#### Requirements Covered

- REQ-097: Preserve accepted work through authorized recovery.

#### Context Evidence

Current project/run bindings are immutable after start. Ordinary task retry
retains counters but cannot amend scope or recover a tooling-blocked review.
Check artifacts survive, but no complete reusable validation certificate exists.

#### Design Details

Add one explicit amendment owner with exact predecessor checks and a replayable
project/run journal. Retain immutable previous revisions and original results.
Validate narrowly added claims against the accepted objective; retain all task
IDs, dependencies, frozen check commands and budget limits. Reconcile effects
and stop affected writers before publication. Keep execution fenced until both
state owners agree. The operation itself does not consume a task attempt;
subsequent reservation does.

Retain candidate bytes using checked private artifacts, including a distinct
salvage record for a stopped rejected checkout. Never reinterpret its old
failure as success. Add validation-only task execution that retains the coding
candidate and runs checks/review normally. Persist each stage result separately.
Existing uncertified passes remain history and require current checks. An
explicit stopped runtime/schema upgrade retains the old pins and journals.

Version 3 adds a planning-specific request to the same `amend-recover` entry.
It handles only stopped blocked items with no bound run or admitted plan and
remaining planning allowance. Bind the exact item/configuration, planning
attempt and original invocation/outcome files. Authenticate quiescence and
shared capacity before publishing; an unverified old native outcome remains
unverified even when its process group is stopped.

Keep accepted item specifications and backlog identity unchanged. Store bounded
root resolution context and optional proposed-plan bytes as immutable recovery
artifacts, including hash-bound prerequisite evidence. Supply the same context
to planner and reviewer. Context is evidence to assess, not permission to widen
scope, relax tests or declare missing work accepted. Validate a supplied proposal
against the frozen item and require ordinary independent review before admission.

Use the existing project execution lock and journal fence. The transaction
changes only planning eligibility and its authenticated context; it does not
spend or reset a planning/task attempt and cannot clear declared holds. Normal
planning consumes the next original attempt. Exact replay reconciles the same
journal; stale or changed inputs fail. Preserve pause/cancel and fence partial
publication. A stopped project-only runtime upgrade uses the verified release
owner and journaled project configuration, leaving delivered run pins, results
and all application candidates unchanged. The existing watcher reconnects to
the adopted pin and invokes the ordinary coordinator; recovery launches nothing.

#### Selected Option

Extend the existing local owners with one amendment/recovery transaction.

#### Alternatives Considered

Manual database changes or recreated tasks lose trustworthy history and budgets.
Reimplementing all candidate work wastes completed coding and is unnecessary.

#### Implementation Boundaries

Local recovery, project/store, runner/workspace, CLI, tests, both entry skills,
continuation documentation and the existing scoped installer. Root owns specs.

#### Test-First Success Criteria

- TDD-001: Unchanged candidate resumes validation without another coding call.
- TDD-002: Narrow scope addition preserves counters and rejects extra edits.
- TDD-003: Duplicate and interrupted publication never admits mixed revisions.
- TDD-004: Both missing-prerequisite planning and rejected-plan recovery retain
  old artifacts and consumed claims, deliver identical bound context to planner
  and reviewer, and admit only after independent review. Reject evidence drift,
  scope/check/budget changes, active or unknown effects, exhausted claims,
  already-bound items and cancellation. Exercise crash cuts and project-only
  runtime adoption without changing delivered runs.

#### Validation Plan

Run focused state/recovery tests, security/code review and explicit align.

#### Test Plan

Cover candidate drift, evidence invalidation, unknown processes, cancellation,
runtime migration and all journal cuts.

#### Evaluation Plan

Qualify both hosts and recover retained application tasks using original checks.

#### Rollout And Rollback

Release recovery first. Migrate stopped work once, preserving original files and
evidence. Before new effects, restore only exact owned preimages on failure;
after new effects, reconcile forward without erasing consumed attempts.

#### Done Definition

Authorized corrections resume retained work through verified delivery without
manual database edits, budget reset or repeated setup.

#### Implementation Evidence

Version 3 planning recovery is ready for implementation and qualification.
The following evidence belongs to the existing stopped-task recovery in version 2.

Implemented the root-owned `amend-recover` boundary in the shared local runtime.
Exact predecessor checks, private candidate salvage, project/run journals,
stopped schema and runtime upgrades, and validation-only stages preserve IDs,
failure history, original checks and cumulative budgets. Both entry skills use
the same owner. The global hook authenticates current schema and amendment
state using bounded identity projections rather than loading recovery carriers.

#### Verification Evidence

The complete local runtime regression suite passed 432 tests. Final hook
qualification passed 52 scope/routing tests and 9 reconnect tests, including
current-schema recovery, unfinished amendments, large retained metadata and
malformed identity negatives. Scoped code/security review, lint, syntax and
alignment passed. Both installed host catalogs match the selected source.

The one-off stopped migration preserved original ledger records. Two retained
application tasks were amended without increasing their consumed attempts or
limits; normal continuation then reserved their next cumulative attempts.
Validation-only recovery skipped coding and passed the original checks against
the retained candidate. The second task resumed coding with only the two
explicitly added paths. Application review, full acceptance and final delivery
remain in progress; these observations do not claim complete application delivery.

Two actual hook integration failures were retained and repaired at source:
schema-version mismatch and an inappropriate whole-metadata size cutoff.
The corrected reader authenticated the actual retained record in about five
milliseconds without importing or executing application code.

<!-- /FEATURE: FEAT-097 -->

<!-- REQUIREMENT: REQ-098 status=active priority=P0 type=feature -->
### REQ-098: Dispatch independent batches through one local coordinator

#### User Story

Ready work from independent batches uses available laptop capacity while a
different batch is running or blocked, with fair immediate refill.

#### Acceptance Criteria

- AC-001: One project dispatcher fairly assesses ready work across accepted
  batches. Dependencies and conflicting scopes remain enforced.
- AC-002: A host-neutral pool bounds managed native calls to eight across
  Codex and Claude, including planning, reviews and delivery resolution.
  Unknown effects retain occupancy; no task-backed stage is double-counted.
- AC-003: Keep batch scopes reserved through delivery or explicit quiescent
  disposition. Isolated candidates retain their original input bases.
- AC-004: Serialize destination preparation, combined verification and publish
  by actual worktree root or overlapping non-Git roots. Current destination
  changes invalidate stale preparation; unrelated edits remain unchanged.
- AC-005: Completion triggers immediate fair refill. Transient resource waits
  use the existing 60-second policy without attempt spend. Pause, cancellation
  and app loss apply across all active batches.
- AC-006: Status distinguishes concurrent batches, native capacity, conflicts,
  blocked dependencies and integration waits. A feature candidate is not a
  delivered result and does not satisfy downstream delivery dependencies.

#### Negative Criteria

- NC-001: No new service, external workflow infrastructure, second scheduler,
  user configuration requirement or compatibility execution path.

#### Validation Method

Validate shared leases, batch scope exclusion, integration journals and current
destination bindings using short state transactions.

#### Test Method

Exercise cross-host races, fair refill, blocked and dependent batches, crash
recovery, unknown writers, overlapping scopes and concurrent user edits.

#### Evaluation Method

Observe actual independent native batches overlap on Codex and Claude and
deliver a combined verified result. Measure dispatch overhead separately.

<!-- /REQUIREMENT: REQ-098 -->

<!-- FEATURE: FEAT-098 reqs=REQ-098 status=ready delivery=implemented priority=P0 version=2 -->
### FEAT-098: Fair cross-batch scheduling and serialized destination delivery

#### Requirements Covered

- REQ-098: Parallel independent batches within one local owner and capacity pool.

#### Context Evidence

The project currently waits for an entire Controller.execute call. Admission
rejects running siblings, task claims end before batch delivery, and capacity is
host-home scoped with some taskless delivery calls outside its count.

#### Design Details

Split finite execution into retained ownership, nonblocking assessment, reserve,
submit/collect and delivery-ready operations. One project dispatcher holds a
shared futures map and rotates eligible batches with a durable fairness cursor.
Reuse the current task pipeline and exact reconciliation; do not run competing
greedy batch schedulers. Model/check work stays outside state transactions.

Add one host-neutral native lease authority linked to existing task ledgers.
Journal reservation cuts and retain uncertain occupancy. All native call roles
share eight slots; sequential stages of a task reuse its slot. Keep whole-batch
write claims through delivery or explicit quiescent disposition.

Use isolated immutable bases and one destination delivery lane keyed by actual
Git worktree root, or overlapping non-Git roots. Prepare against current files,
verify the combined candidate, compare branch/HEAD/index/config/input bindings,
then apply through existing journals. Conflicts and protected feature-candidate
results remain explicit; independent execution can continue while delivery waits.

#### Selected Option

One fair project dispatcher, one shared capacity authority and serialized delivery.

#### Alternatives Considered

Concurrent unchanged execute loops are unfair and retain unsafe admission and
delivery assumptions. Flattening all batches loses useful dependency boundaries.

#### Implementation Boundaries

Project/store/runner/workspace/supervisor, host-neutral lease helper, CLI status,
focused tests and shared workflow/entry documentation.

#### Test-First Success Criteria

- TDD-001: Independent batches overlap; dependent or conflicting batches do not.
- TDD-002: Every native role across both hosts respects the shared ceiling.
- TDD-003: Serial delivery preserves both batch deltas and newer user edits.

#### Validation Plan

Run concurrency, fault-cut, destination race and pause/cancel tests plus align.

#### Test Plan

Cover fairness, immediate refill, blocked batches, unknown leases, sibling
project roots, branch/index changes and protected destination boundaries.

#### Evaluation Plan

Measure real cross-batch overlap, scheduling latency and combined delivery on
Codex and Claude; installation alone supplies no native qualification.

#### Rollout And Rollback

Develop independently of the recovery rollout where file ownership permits.
Adopt at a stopped admission boundary; preserve old records and no alternate
legacy executor. Failed qualification leaves prior candidates recoverable.

#### Done Definition

Eligible independent batches progress without UI dispatch and integrate safely
within the shared laptop resource and authority limits.

#### Implementation Evidence

Implemented one shared project dispatcher with durable fair rotation, immediate
refill and retained per-batch ownership. All managed native roles across Codex
and Claude use the same eight-slot authority; unknown occupancy retains its
lease. Whole-batch claims survive through delivery, and destination preparation,
combined verification and publication use the existing serialized delivery lane.
No external service or additional user configuration was introduced.

#### Verification Evidence

The 432-test local runtime suite includes independent/conflicting batches,
shared-capacity races, unknown effects, pause/cancel cuts, fairness and destination
publication. Code/security review and changed-scope alignment passed.

A real installed Claude trial observed three distinct independent batch workers
running concurrently. All four batches, including the dependent combined check,
delivered on their first attempts in about 74 seconds. All eight native
invocations and eight check commands were independently observed terminal and
quiescent; a separate combined check passed. No fixture leases or pending
operations remained. Two unrelated application leases were preserved.
The earlier trial's hook denials, results and exhausted fixture budgets remain
unchanged and supply concurrency observation only, not delivery credit.

The shared registry also observed five simultaneous reservations across the
Claude trial and two recovered Codex application tasks. The Codex tasks later
entered running state. This does not independently qualify Codex cross-batch
publication, every sandbox configuration or complete application delivery.
The native trial covers installed Claude dispatch and non-Git destination
serialization; Git delivery and interruption boundaries have local test evidence.

<!-- /FEATURE: FEAT-098 -->
