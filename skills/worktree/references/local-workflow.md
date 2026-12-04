# Historical local runner and app-session supervisor

This entire document is historical/migration reference material. Its commands,
state schemas, scheduling and notification descriptions record the previous
engine; they are not instructions or promises for new delivery. New Implement
and SDLC work follows the [lead workflow](../../implement/references/lead-workflow.md)
without requiring a new runtime, SQLite database or registered engine.
Do not execute the commands below as a fallback, reconnect old schedulers or
rewrite retained state. An explicitly authorized migration preserves candidate
bytes, failures, obligations and budgets after verified prior-writer quiescence.
Current session reporting is report-only, with no timer, idle-wakeup guarantee
or operating-system popup.

## Historical contract

Implement and SDLC are engineering profiles over one local Python runner.
`worktree/scripts/workflow_local.py` is the sole new execution entry.
`implement` uses a compact brownfield change contract; `sdlc` additionally maps
requirements, design and milestones to tasks and acceptance. One app-session
Python supervisor watches the accepted project backlog every 60 seconds and
invokes the existing finite project coordinator when eligible. The watcher
neither schedules tasks itself nor installs a permanent service.

## Responsibility boundaries

| Owner | Responsibility |
| --- | --- |
| UI/root agent | Interpret the user's goal, accept scope and criteria, maintain canonical specs, prepare initial input and decide escalated scope or policy changes. Report actual results. |
| App-session watcher | Observe current state every 60 seconds, including blocked projects; invoke at most one finite project coordinator and report advisory status/notifications. Honor app lifetime and explicit controls. |
| Project coordinator | Select eligible accepted batches fairly, request bounded planning and independent plan review, persist waits and honor pause/cancel. |
| Shared runner | Reserve ready tasks, enforce dependencies and claims, launch native workers, run independent checks/review, integrate and deliver verified changes. |
| Planner/reviewer | Return a bounded proposal or review result. Neither admits work or dispatches workers. |
| Implementation worker | Edit and check only its assigned task, then return its result or gap. It never calls execution owners or spawns peers. |
| Hooks | Supply bounded context and reconnect an already accepted objective. They never plan, schedule, check or accept work. |

There is no required separate conversational coordinator agent. Routine dispatch
and continuation belong to code and do not depend on UI polling. The root does
not manually replay worker launches or mutate workflow databases.

One project owner schedules eligible tasks across independent accepted batches
with a persistent round-robin cursor. The shared native ceiling is eight across
Codex and Claude, including planning, review and conflict resolution. It is a
ceiling, not a target or a fixed batch size. Batch dependencies open only after
delivery; conflicting batch scopes remain exclusive through delivery. A blocked
batch does not stop unrelated eligible work. Destination publication is serialized
while independent coding and checks can continue.

Scope changes and resolved declarative holds return to the root. `continue`
preserves scope; the separate `amend-recover` owner applies an exact authorized
stopped-task amendment. It retains task identity, candidates, original checks,
failure history and consumed attempts. Workers can propose gaps but cannot amend
scope. Editing SQLite or recreating work with a fresh budget is not recovery.

## Public experience

Users start with `$implement [request]` or `$sdlc-start [objective]`, continue
with `continue [project-folder]`, inspect with `status [project-folder]`, and
control accepted work with `pause` or `cancel` plus the same optional folder.
Use the native Claude invocation form when appropriate. The folder defaults to
the current project. The agent prepares the accepted backlog and private plans;
the user supplies neither private identifiers nor mandatory configuration.

Help is report-only. Status is read-only. Continue actually executes remaining
work; it is not another status command. Start once while the app session remains
open. Repeated start or continue attaches to the same project owner across hosts.

## Private command contract

The agent invokes the installed entry script with Python. Paths below are
placeholders, not commands for users to populate with private state.

```text
start --profile implement|sdlc --project-root <folder> --host codex|claude (--plan <private-json> | --backlog <private-json>) [--max-workers N]
status --project-root <folder> [--profile implement|sdlc] [--host codex|claude]
continue --project-root <folder> [--profile implement|sdlc] [--host codex|claude]
pause --project-root <folder> [--profile implement|sdlc] [--host codex|claude]
cancel --project-root <folder> [--profile implement|sdlc] [--host codex|claude]
amend-recover --project-root <folder> --request <private-json>
```

`start` validates and admits the accepted objective, then idempotently ensures its
app-session supervisor. `--plan` wraps a ready plan as a single accepted item;
`--backlog` supplies several accepted items. The entry skill does not follow start
with a separate `execute`. `continue` resolves the existing project and ensures
its supervisor with the same obligations and remaining budgets.
`amend-recover` publishes validated eligibility without launching workers;
its `runtime_only` mode preserves existing eligibility and blocked states. An
active watcher sees newly eligible work on its next check and invokes the ordinary coordinator;
explicit continuation reconnects the watcher when needed. The root prepares
the request from existing authority, so users need no private IDs or new flags.
An ambiguous selection requires project/objective clarification, not a guessed
run. `pause` and `cancel` handle an explicit user request through recorded
controls. The finite batch owner alone uses internal `execute` or `deliver`
with `--run-dir`; these are not project entry procedures. Its run-level pause
and cancellation remain internal Store APIs, not CLI alternatives.

The installed SessionStart adapter uses private `reconnect --project-root
<folder> --host codex|claude`. It discovers only the nearest registered project
ancestor, then asks its existing owner to ensure authorized continuation. It
cannot create an objective or batch. An absent, paused, cancelled or completed objective is
unchanged, and a different host attaches to the existing owning host instead of
creating another supervisor.

One-off retained-run intake additionally accepts `--migration-receipt <file>`
and repeatable `--task-budget TASK=BUDGET`. Every retained task maps to one
eligible original budget with its exact limit. A durable reservation prevents
reuse of that budget by another successor or native home; interrupted matching
intake reuses its run identity. See [migration](local-workflow-migration.md).

Pass the selected host explicitly when resolving status or continuation.
`--max-workers` accepts 1 through 8 and defaults to 8; it is an internal
accepted-plan setting, not a new public skill flag. Actual admission still
requires resource headroom and nonconflicting claims.

Do not invoke old intake, transition, wave or repair owners from these profiles.
Do not hide an unavailable selected host by switching adapters or providers.

## Stopped-task recovery

The root's `local-workflow/recovery-v1` request binds the current project, item,
run, task, consumed attempt, result, plan and runtime; an authenticated candidate
artifact; exact added files; coding or validation-only mode; and the reason and
evidence for the change. Checks, dependencies, IDs and attempt ceilings cannot
change. Added files must stay within the authorized objective and avoid protected
or unfinished peer claims. Clearing a recorded hold requires matching resolution
evidence, not a free-form claim that it is fixed.

The owner takes the ordinary project/run execution locks, proves recorded stages
quiescent, and journals the old and replacement views before publishing either
database or configuration. Pending journals fence execution. Exact replay
reconciles the same transaction; it never spends another attempt. Cancellation
before publication aborts with the old views intact. Once a view changes,
reconciliation finishes forward while preserving pause/cancel and preventing
dispatch. Runtime/schema upgrades occur only at this explicit stopped boundary;
installation does not replace a running project's pin.

A rejected or dirty candidate is preserved separately from its original failed
result, with byte/mode bindings against the original capture and amended claims.
Validation-only recovery skips coding and reruns the original checks and review
on that candidate. Historical output alone is not a reusable acceptance
certificate. Each later reservation consumes the original cumulative task budget;
amendment and transient capacity waits do not. Stage outcomes remain separate so
coding, checks, review and delivery failures can be diagnosed without losing
prior work.

Before upgrading an existing installation to the shared native pool, stop and
reconcile its prior supervisors and native stages on both hosts. Uncertain
occupancy blocks new admission. The new pool does not infer that old processes
stopped because its own database is empty. This is a one-off upgrade boundary,
not another runtime or a second accounting path.

## Accepted backlog and private batch plans

Acceptance fixes the objective, item scopes, dependencies, delivery criteria
and cumulative budgets. Existing checks remain exact. A new unplanned item may
provide explicit nonempty `acceptance` criteria instead of checks; its read-only
planner derives and freezes nonempty checks from that accepted design before
admission. Bounded planning may prepare missing batch plans
inside those limits; it cannot broaden scope, weaken checks or replenish
attempts. Planning consumes native concurrency. A blocked item remains visible
while independent eligible items continue. Project completion requires every
accepted item and its delivery criteria, not one delivered batch.

The root agent derives and validates a compact JSON plan from accepted intent
and current project evidence. It is private operational input, not a mandatory
repository config file.

A backlog uses this shape; an item may omit `plan` so the bounded read-only
planner prepares it later:

```json
{
  "schema": "local-workflow/backlog-v1",
  "profile": "implement",
  "objective": "Add pagination to the existing API with focused coverage.",
  "items": [
    {
      "id": "pagination",
      "goal": "Implement the accepted pagination interface and boundary tests.",
      "dependencies": [],
      "write_paths": ["src/api.py", "tests/test_api.py"],
      "requirements": [],
      "milestone": "implementation",
      "max_attempts": 3,
      "checks": [["python3", "-m", "unittest", "tests.test_api"]]
    }
  ]
}
```

An item's optional `plan` is the batch object below. Planning must preserve the
item's existing exact `checks`, stay inside its `write_paths`, retain lifecycle mappings
and respect its attempt ceiling. SDLC items need nonempty `requirements` and
their accepted `milestone`. Dependencies refer to other accepted item IDs. Optional `forbidden_write_paths` excludes owner-protected files from every task claim, including overlapping subtree claims. The planner must narrow its claims around those exclusions. Independently reviewed plans with any findings are not admitted.
Retained-work items additionally carry `migration_receipt` and exact
`task_budgets` mappings from task IDs to original budget IDs; they require an
explicit frozen plan rather than native replanning. These fields never imply
acceptance or budget renewal. Normal new objectives do not need them.
Only a new unplanned item with explicit nonempty `acceptance` may omit checks
or use an empty list; an existing plan or import cannot use that exception.
An optional `hold_reason` retains a known design or harness prerequisite. Held
items are not planned or automatically cleared. New work never inherits an
unrelated old issue's budget.

The private batch plan retains its existing schema:

```json
{
  "schema": "local-workflow/plan-v1",
  "profile": "implement",
  "objective": "Add pagination to the existing API with focused coverage.",
  "tasks": [
    {
      "id": "pagination",
      "goal": "Implement the accepted pagination interface and its boundary tests.",
      "procedures": ["sdlc-implement-plan"],
      "depends_on": [],
      "write_paths": ["src/api.py", "tests/test_api.py"],
      "checks": [["python3", "-m", "unittest", "tests.test_api"]],
      "timeout_seconds": 1800,
      "max_attempts": 3
    }
  ],
  "checks": [["python3", "-m", "unittest", "discover", "-s", "tests"]]
}
```

Choose actual project checks, not the illustrative commands above. Checks are
argv arrays, never shell command strings. Goals carry concrete interfaces,
constraints, required inputs and done criteria. Paths are bounded project
claims; include shared generated files and lockfiles when applicable. Dependencies
must reference defined task IDs and form an acyclic graph. Timeouts and attempt
limits must match the accepted contract. Attempt counts are cumulative;
`timeout_seconds` is an operation timeout, not a whole-run wall-time ceiling.
Defaults are eight workers, three attempts and a 900-second task operation
timeout. Independent review uses 600 seconds and whole-plan checks use 1800
seconds. Whole-plan `checks` must be nonempty; a procedure-only task may use an
empty task `checks` list.

Each task may set `procedures` to a nonempty list of unique supported stage
names. Omission defaults to `["sdlc-implement-plan"]`. Supported names are:

- `sdlc-gather-context`
- `sdlc-create-requirements`
- `sdlc-create-design`
- `sdlc-create-plan`
- `sdlc-tdd`
- `sdlc-implement-plan`
- `sdlc-validate-codes`
- `sdlc-unit-tests`
- `sdlc-evaluate`
- `sdlc-update-documents`

The runner pins each selected stage's `SKILL.md` once with the run release and
includes it as an engineering procedure in the task prompt. Selection does not
grant extra write paths, a second scheduler or canonical spec publication.
Task scope, frozen checks and remaining budget still govern every procedure;
the root remains the canonical requirements/design publication owner.

For SDLC, each task additionally requires a nonempty `requirements` list and
`milestone` string, for example `"requirements": ["REQ-001"]` and
`"milestone": "MILESTONE-001"`. Preserve these mappings in the root-owned
traceability record. Do not invent other JSON fields without schema support.
The root `maintain-project-specs` owner reconciles relevant canonical
pairs before code changes; workers report gaps and cannot publish those pairs.
Implement uses relevant existing specs without creating a formal pair for every
scoped change.

Plans, prompts and evidence must not contain credentials, private endpoints,
raw conversation archives or copied confidential material. Required sensitive
runtime inputs remain in their intended protected store.

## Execution and current state

Use standard-library Python and embedded SQLite current state with durable
operation events. A host-neutral project lock prevents duplicate supervisors
across Codex and Claude. The watcher invokes at most one existing finite project
coordinator for `active`, `interrupted` or `cancelling` work. That coordinator
reserves work,
performs slow operations outside transactions, then compares current authority
before atomic publication. Model calls, checks, Git operations and reporting
must not hold a database transaction open.

One integration checkout and isolated active task worktrees provide execution
isolation. Dependency and exclusive claim checks admit independent ready tasks
up to the accepted ceiling of eight, subject to actual resource headroom.
Planning and its sequential independent review hold one shared native reservation;
unknown termination keeps that reservation until exact reconciliation.
Refill does not wait for an unrelated task to finish. Frozen scope, permissions
and current claims remain binding.

Ready dispatch and refill occur immediately within the coordinator. The Python
watcher checks current state every 60 seconds even when the coordinator is busy
or the project is blocked. Blocked work stays watched without blind `continue`
calls, automatic retries, cleared holds or renewed budgets. Transient
resource/shared-slot waits retain their reason without consuming attempts or
becoming product failures. Existing CPU/memory, claim and dependency limits
remain authoritative. Authorized recovery must publish eligibility before the
watcher can dispatch through the coordinator on its next check.

Current status reports project and batch progress, ready/running/waiting/blocked
counts and last useful progress. The private `watcher.json` projection adds the
next check and intended action. It is advisory: a failed or unconfirmed watcher
observation must not stop product work or prove that its execution owner is absent.
No periodic model call or idle-chat wakeup is needed for these checks.

Every observation minute, `watcher.json.report` lists all current blocked/unknown
batches and tasks, declared holds, recovery fences and recorded resource waits,
even while independent work runs. It includes safe categories, affected IDs,
remaining attempts, unmet dependencies, next actions and per-run coverage.
Unreadable state is an issue with partial coverage, never a healthy-state claim.
Raw worker prose, command output and private endpoints stay in their original
evidence; reports use fixed advice and allowlisted codes.

While issues persist, macOS receives one fixed nonsensitive reminder per minute,
including unchanged issues. Durable interval identity prevents reconnect or
extra observations from repeating the same reminder. `submitted`, `failed`,
`unavailable` and `uncertain` outcomes remain visible; the next minute is a new
report, not replay of an uncertain submission. Resolution ends issue reminders.
Non-issue state changes retain semantic deduplication. Submission proves neither
user receipt nor an awake LLM, and notification failures cannot stop product work.

An explicit stopped `amend-recover` request may use `mode: runtime_only` with a
replacement runtime and no added paths or hold resolution. The same exact
predecessor/candidate, native quiescence and paired journal checks apply. This
mode preserves task, batch and project states, original results, holds, plans
and consumed budgets, including exhausted tasks. It never requeues work or runs
checks. Reconnect loads the updated reporter without retrying the blocked task.

Supervisor lifetime is bound to a verified native app-session process. App
closure checkpoints and safely stops exact owned groups. Paused, cancelled and
completed projects stop their watcher; cancellation may run its ordinary owner
until owned work is settled. Reopening reconnects only an already authorized
objective, and explicit pause/cancel always wins.
Restart reconciles exact prior invocations before another reservation; stale
heartbeat or a stopped CLI alone cannot establish quiescence. The hook skips
`LOCAL_WORKFLOW_CHILD=1` and Claude `agent_id` payloads, makes one bounded owner
call, and never plans, dispatches workers or runs product checks itself.

The timer checks both monotonic and wall-clock deadlines so it checks promptly
after wake without replaying missed minutes. Nothing executes during OS sleep.
The optional, explicitly invoked [nosleep4mac](../../nosleep4mac/README.md)
skill is a separate persistent per-user LaunchAgent that prevents system sleep
on AC power. It preserves display sleep, screen locking and battery sleep
behavior. Neither delivery profile installs or tears it down automatically.
It cannot wake an already-sleeping Mac or guarantee closed-lid execution.

Workers may edit, test and repair within their cumulative task budget.
Routine implementation feedback does not require an automatic fresh native
session. The runner independently executes required checks for the actual
candidate and requires independent read-only review of each successful proposal.
Reviews receive bounded, screened before/after text from the recorded task,
integration or delivery baseline, plus unchanged-input bindings. An incomplete,
unsafe or oversized packet blocks review without partial source disclosure.
Reviewers may read the selected installed engineering instructions; they do not
execute Git, tests, scripts or workflow owners.
A worker's success assertion, stale check or historical import cannot confer
acceptance.

Automatic repair after a failed check requires a completed, quiescent command
with a positive exit code. Supervisor setup, resource and timeout failures stay
blocked without spending another task attempt. A check command that reports its
own setup failure as an ordinary nonzero exit remains indistinguishable from a
failed assertion; its retained output must identify that boundary truthfully.

Keep observed running workers, useful progress, queued work and retained
unresolved work distinct. Current status and heartbeat query bounded current
state without recursive history verification. Immutable source and evidence
remain outside the database; validate the artifacts needed for an effect at
the point of use.

## Native host and resources

Use the selected Codex or Claude CLI with explicit cwd, structured events and
terminal reconciliation. Existing native authentication must already be
configured. Preserve native permissions, sandbox and approval controls. Missing
capabilities or authentication are reported, never repaired by silently copying
credentials or selecting a different provider.

Retain the Global Context Management host-memory supervisor and resource
admission policy. At or below 2 GiB available host memory, safely stop exactly
owned work and preserve progress. Above 2 GiB and at or below 4 GiB, warn and
continue; unavailable measurement pauses memory-heavy work. Resource readings
are sampled operational controls, not reserved RAM.

## Input and delivery

Capture current scoped working files privately and preserve the original Git
index separately. Git, dirty, detached, unborn and non-Git folders are valid
intake sources. Non-Git input gains history only in an owned import repository.
Exclude secrets, unrelated content and generated outputs; report required
missing inputs instead of pretending they were captured.

The destination may advance while work runs. Resolve its current named branch
and current working files at delivery, reconcile safe changes in an isolated
candidate and validate the exact combined result and bounded relevant inputs.
Changes to those inputs require renewed checks; unrelated changes must not be
overwritten.

Clean Git delivery applies reviewed history subject to default/protected-branch
safeguards. Dirty Git and non-Git delivery apply a journaled validated delta,
preserving unrelated files, HEAD and logical staging. Preimage checks and the
journal detect conflicting concurrent changes; they are not an OS-wide atomic
transaction against an uncooperative editor. Ambiguous conflicts block
delivery. Never commit user edits, overwrite concurrent changes or infer remote
publication authority from local completion.

## Restart, failure and migration

Pause drains current workers without admitting new ones. Cancellation signals
exact owned groups; unresolved work retains its claims. Launch, cancellation,
uncertain outcomes and restart retain durable identities.
Reconcile effects before replacement work. Duplicate results cannot publish
duplicate effects or renew budgets. The adapter observes and terminates its owned POSIX process group. Workers
must not detach processes or launch external workloads: escaped groups and
remote work are outside that observation and require separate reconciliation.
A stopped CLI alone does not prove its descendants or external work stopped. Unknown effects, security failures,
changed requirements and exhausted budgets require an honest incomplete result.

Pin a runner release per run. Upgrade only at a quiescent boundary after
reconciling owned work. The accepted project also pins its supervisor/planning
release. A changed pin requires a stopped supervisor replacement; the watcher
never hot-loads another release. No permanent workflow service, external database, cloud
fleet or general agent framework is part of this contract.

Previous-engine retained runs fail with `migration-required`. The explicit
one-off importer settles writer/launch authority and preserves delivered
ancestry, dirty candidate bytes and modes, failures, outstanding obligations
and remaining budgets. Imported budget evidence retains original consumption,
limits and eligibility separately. Old histories remain evidence; incomplete
imported candidates still require current acceptance. There is no permanent
legacy execution path.

## Installation and proof

Use the existing installer with the complete source skills catalog. Repeatable
`--skill NAME` selects a scoped installation while preserving unrelated installed
skills and hooks. A local-engine selection must include its complete declared
skill closure; the ordinary full installation remains the default. Recursive
skill installation includes `worktree/scripts/local_workflow/`, its entry
script and `global-context-management/scripts/host_memory.py`. Incomplete
sources fail closure preflight instead of loading stale installed dependencies.
The scoped local selection contains these 21 skills; repeat `--skill` for each:

- Entries and shared owners: `implement`, `implement-test`, `sdlc-start`,
  `worktree`, `global-context-management`, `maintain-project-specs`.
- Engineering procedures: `sdlc-gather-context`, `sdlc-create-requirements`,
  `sdlc-create-design`, `sdlc-create-plan`, `sdlc-tdd`, `sdlc-implement-plan`,
  `sdlc-validate-codes`, `sdlc-unit-tests`, `sdlc-evaluate`,
  `sdlc-update-documents`.
- Instruction dependencies used by those profiles: `align`, `code-review`,
  `apply-security`, `linter`.
- Verifier catalog and owned browser cleanup helper package:
  `sdlc-workflow-test`. Installing this dependency does not invoke its historical
  workflow owners or authorize a browser/native workload.

Selecting one of the reusable instruction dependencies alone does not select
the local workflow. Filtered installation retains the full catalog source
identity, skips stale-skill cleanup and discovers hooks only in selected skills.
Any selected hook bundle also requires `global-context-management` to be selected
for its shared support; unrelated hooks are not refreshed.

Both full and filtered local-profile installations require this complete source
closure. Unmanaged or other-source-owned destination dependencies also fail
preflight without overwrite, rather than being silently skipped beside new
profiles. This includes the engineering procedures and verifier helper package.
Python 3.11+ supplies the embedded `sqlite3` module. Before installing a local
profile, the installer checks that interpreter and an in-memory SQLite connection
for the Store's partial indexes, foreign keys and explicit transactions, and
rejects builds that omit WAL support. If this fails, select or rebuild Python
with SQLite support; no pip SQLite package or database server is installed.
The runner creates its private database file and schema, enables WAL and checks
its actual filesystem ownership/permissions when it starts. The in-memory
installation check does not establish those later filesystem properties.

The installer supplies the separate bounded SessionStart reconnect registration
with the code closure; ordinary start needs no additional service setup.
Shared-hook installation requires affected-consumer coordination. Do not install
hooks merely to start or continue a run, or change a live pinned runtime.
Source tests, installed payload parity, native execution, migration and complete
delivery are separate qualification boundaries. Report each observed result and
its limits; do not infer any from another.
