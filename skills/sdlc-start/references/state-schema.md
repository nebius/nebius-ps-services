# Agentic SDLC State Schema

Private state belongs to `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
The shared schemas and mutation helpers are defined in
`../../worktree/references/workflow-contract.md`.

## Objective and Execution Layout

```text
sdlc-runs/
  bindings/<native-session-sha256>.json
  <project-id>/
    project.json
    active-run.json
    active.lock
    <run-id>/
      run.json
      objective.json
      objectives/r0001.json
      clarifications.json
      requirements-refinement.json
      objective-impact-claim.json
      objective-impact/attempt-0001.json
      objective-impact/ledger.json
      objective-impact/execution/FEAT-001.json
      bases/FEAT-001/<sha256>.json
      current-state.json
      feature-queue.json
      fingerprints.json
      STEERING.md
      steering/auto-steering.json
      checkpoints/checkpoint-0001.json
      checkpoints/latest.json
      continuation/current.json
      continuation/claims/<nonce>.json
      continuation/verifiers/<sha256>.json
      continuation/author/<sha256>.json
      continuation/producers/<original-helper>
      continuation/completed/<nonce>.json
      continuation/replaced/<nonce>.json
      continuation/retired-launches/<nonce>.json
      context/FEAT-001.context.md
      plans/FEAT-001.plan.v1.md
      plans/FEAT-001.plan.v1.md.lock
      execution/FEAT-001/
        base.json
        coordinator.json
        waves/WAVE-001.json
        tasks/WAVE-001/TASK-001.json
        assignments/WAVE-001/TASK-001.json
        incoming-handoffs/WAVE-001/TASK-001.json
        results/WAVE-001/TASK-001.json
        terminations/TASK-001.json
        admissions/TASK-001.json
        reconciliations/WAVE-001-TASK-001.json
        sessions/<session-sha256>.json
        journals/coordinator.jsonl
      worktrees/FEAT-001/integration/
      worktrees/FEAT-001/waves/WAVE-001/TASK-001/
      repairs/FEAT-001/
        repair-control.json
        repair-journal.jsonl
        events/<event-id>.json
        diagnoses/<diagnosis-id>.json
        approvals/<approval-id>.json
        classifications/<classification-id>.json
        dispatches/<dispatch-id>.json
        revalidations/<revalidation-id>.json
      evidence/FEAT-001/
      evidence/uat/
      permissions/
      history/iteration-0001.md
```

No prompt workspace, raw-turn archive or unrelated-objective queue exists.
`objective.json` selects ordered immutable normalized revisions and ancestry.
`run.json` uses `workflow/run-v4`; phase fields live in `current-state.json`.
The active pointer selects only a project run. It grants no session ownership.
`active.lock` uses `workflow/coordinator-ownership-v1` and must agree with the
run, project, native coordinator hash and `workflow/session-binding-v1` record.
Public start and `continue [project-folder]` bind HQ; the folder defaults to the
current project. A separate native coordinator claims through the private owner.
HQ and coordinator generations are independent. A healthy coordinator and its
workers retain their grants when HQ changes. The
private index retains provider-tagged native routing handles for both roles and
retired HQ generations, checked against their identity hashes. Private role
status exposes routing; public status omits it. The
[continuation owner](../../worktree/references/session-renewal.md) records observed
incapacity, a single launch reservation, target binding and exact claim before
replacement. Recovery-only authority reconciles original effects before ordinary
execution. An observed failed, bound child with no claim journal may be retired
through an immutable launch receipt; it never becomes a historical coordinator
or an authorized worker observer. Unknown launches and partial claims remain
pending. Claim receipts alone do not establish
publication: the run, active lock and native binding must agree. History, source
identities, budgets and later pause/cancel requests remain binding.
Initial phase admission authenticates the initial runtime version, owned workspace
and completed fresh-start role ancestry, including pre-phase replacement and
unclaimed launch retirement. It rejects unrelated author, verifier and adoption
records instead of treating a new directory name as sufficient authority.

Execution coordinators use `workflow/execution-coordinator-v3`, state version 1.
Waves use ready, active and admitted task IDs with one frozen base and a full-wave
integration barrier. Assignments and results bind immutable basis and plan
identities. Termination permits slot reuse only after independent coordinator
observation and result admission; a result file alone is insufficient.

## Initial Phase State

Public objective intake registers `run.json`, objective revisions, the active
pointer and HQ metadata. The separate coordinator claim publishes its native
ownership binding. It does not create SDLC phase state. The bound
coordinator distinguishes first initialization from resume before reading a
checkpoint or dispatching any phase:

- For a fresh accepted run, verify its current project/session ownership and
  absence of prior phase checkpoints or downstream phase, plan and execution
  evidence. Invoke private `scripts/initialize_phase.py --project-root
  <selected-project>` from the bound native coordinator. Initialize
  `current_phase: sdlc-start`, `status: running`, zero retry
  counters and no completed-phase evidence. Preserve accepted objective provenance.
  Use the actual registered project/run identities and the normal state schema.
  Follow the checkpoint write order below before observation or first dispatch.
- An active pointer is registration, not proof of initialized phase state.
  During live verification, the coordinator exposes this initial state for the
  independent startup receipt before routing to requirements.
- If phase history exists, reconcile the newest complete checkpoint and current
  state. Missing or inconsistent state is recovery evidence, never permission to
  reset counters or recreate a fresh run. Complete interrupted first initialization
  only after rechecking ownership and absence of later work; preserve partial
  artifacts and select a new checkpoint rather than overwriting earlier evidence.

Intake helpers, hooks and verifier observers do not initialize or advance phases.

The private initializer obtains identity from the selected native runtime; it
accepts no session or run override. Under the project transition lock it checks
the accepted run, project registration, session binding, active pointer and
ownership lock. Managed intake must also retain its exact active outer lease;
`execution/interop.json` alone is not proof of that lease. Initialization does
not acquire missing ownership or advance a later phase.

Accepted intake may already contain `input-dependencies.json` and
`input-declarations/`. These are input provenance, not downstream phase evidence.
Initialization validates the current declaration against the captured source
commit and its immutable digest-named archive through the input owner. Retained
declaration history must also have valid digests, schemas and the same source
commit. Preserve those bytes on initialization and replay. Missing, orphaned,
altered, unrecognized or unsafe input records block publication without writes.

Preserve `history/hook-events.jsonl` and `history/continuation-state.json` as
audit telemetry. They may precede phase initialization and never certify phase
completion. Unknown history or downstream artifacts require reconciliation.
The initial checkpoint has no execution, fingerprints or completed evidence.
Its `initialization` member uses `agentic-sdlc/initial-phase-v1`, binding the
accepted objective, source revision and native coordinator. `latest.json` uses
the pointer shape below, not a second state snapshot.

Exact repeated initialization returns `ALREADY_INITIALIZED` without writes.
Interrupted publication can return `RECOVERED` only when retained snapshots
match this initial contract and no later work exists. Preserve all prior
snapshots, including a history record containing only a prefix of its expected
initial entry, and publish a new checkpoint. Malformed snapshots, unsupported
initialization records, unsafe files and non-initial content remain blocked;
never convert them or overwrite their evidence. `BLOCKED` may follow partial
writes, so inspect retained artifacts before any retry.

## Minimum current-state.json

```json
{
  "state_version": 2,
  "project_id": "<project-id>",
  "run_id": "<run-id>",
  "iteration": 7,
  "checkpoint_id": "checkpoint-0007",
  "current_execution": "FEAT-001",
  "current_phase": "plan_locked",
  "status": "running",
  "blocked_reason": null,
  "needs_human": false,
  "iteration_count": 7,
  "checkpoint_interval_iterations": 200,
  "retry_counts": {
    "requirements": 0,
    "context": 0,
    "design": 0,
    "sdlc-auto-steering": 0,
    "plan": 0,
    "execution_preparation": 0,
    "sdlc-tdd": 0,
    "implementation": 0,
    "validation": 0,
    "test": 0,
    "evaluation": 0,
    "failure_classification": 0,
    "troubleshoot": 0,
    "sdlc-update-documents": 0,
    "align": 0,
    "sdlc-commit": 0,
    "uat": 0,
    "create-pr": 0,
    "review-pr": 0,
    "sdlc-merge-pr": 0
  },
  "last_successful_phase": "sdlc-create-plan",
  "next_recommended_skill": "sdlc-prepare-execution",
  "project_spec_observation": {
    "status": "current|pending|invalid|migration-required",
    "observed_at": "<RFC3339 timestamp>",
    "message": "<sanitized advisory>"
  },
  "repair": null,
  "execution": {
    "schema": "workflow/execution-coordinator-v3",
    "execution_id": "FEAT-001",
    "status": "not_prepared",
    "coordinator": "execution/FEAT-001/coordinator.json",
    "git_root": "/absolute/git/root",
    "default_remote": "origin",
    "default_branch": "trunk",
    "default_ref": "origin/trunk",
    "default_head": "<sha>",
    "base_branch": "feature/sdlc-<run-hash>",
    "project_scope": "services/example",
    "integration_worktree": null,
    "integration_branch": null,
    "integration_head": null,
    "active_wave": null
  },
  "updated_at": "2026-06-16T00:00:00Z"
}
```

`current_phase` identifies the active skill or its output checkpoint. The root
`status` describes the run's lifecycle, separately from the execution
coordinator's nested `execution.status`. A phase output does not complete the
run. For example, `plan_locked`, `execution_prepared`, `tests_red` and
`tests_ready` belong in `current_phase`, while the active run remains
`status: running`.

Unpublished specification correction uses this coordinator checkpoint, including
`next_recommended_skill` when `current_phase` is the completed output checkpoint
or initialized startup. The current state and latest checkpoint must agree on
run, execution, lifecycle, phase and repair pointers. A changed candidate or an
active-phase checkpoint for the same operation does not renew the allowance.
Classified repairs keep their original accounting and cannot enter this lane.

During TDD authoring, record `current_phase: sdlc-tdd` and `status: running`.
For initial TDD, publish expected-red output as `current_phase: tests_red`, or
already-green output as `current_phase: tests_ready`, retaining `status: running`
and routing
to `sdlc-implement-plan`. Record identical fields in `current-state.json` and
the new immutable checkpoint referenced by `checkpoints/latest.json`. Leave
initial test files uncommitted for the implementation owner's TDD seal. A
checkpoint observation never grants permission to seal or alter tests merely
to satisfy an observer.
Classified late test revision follows its typed repair and replanning route;
these initial-output instructions do not bypass that owner.

When a repair cycle is active, `repair` is a pointer projection rather than a
second mutable budget:

```json
{
  "schema": "agentic-sdlc/repair-state-pointer-v1",
  "failure_event": "repairs/FEAT-001/events/<event-id>.json",
  "diagnosis": "repairs/FEAT-001/diagnoses/<diagnosis-id>.json",
  "control": "repairs/FEAT-001/repair-control.json"
}
```

`diagnosis` is `null` until causal diagnosis exists. The immutable
`failure-event-v2`, optional immutable `diagnosis-v3`, optional immutable
`design-approval-v1`, deterministic classification, append-only repair
journal, and process-locked atomic `repair-control-v3` projection are
authoritative. A broader-design approval also binds the digest and exact
approval excerpt of its private user-input snapshot. `event_id` identifies exact commit-bound
evidence; `blocker_key` identifies recurrence across commits and excludes
timestamps, temporary IDs, line numbers, checkpoints, and commits. The
human-readable `evidence/FEAT-*/failure-log.md` is derived and never
authoritative.

The v3 projection also requires `suspended_repairs` (digest references) and
`resumptions` (completed dispatch to immutable receipt digest). A counted pending
repair is suspended before an independent blocker takes ownership. Successful
intervening completion restores its exact context only when the parent's gates
cover all carried invalidations. Preserve child completion/cursor, counters and
all failure history; refresh checkpoint event/classification/diagnosis pointers
from the returned control. Historical completion replay cannot rewind the owner.
An intervening completion that reaches its time limit persists consumed time and
exhausted status, retaining the pending child and suspended parent. A retry cannot
restore authority or reduce that time.
Do not convert obsolete v2 controls into active state.

Without a suspended parent, any non-empty invalidation set after successful remediation creates an
`agentic-sdlc/revalidation-cursor-v2`. It names the ordered surfaces and exact
next skill. Each phase advances it with immutable, digest-verified
`revalidation-evidence-v2` bound to current requirements/design/plan
fingerprints. Pre-commit evidence follows the live integration HEAD; final
commit evidence follows the promoted project HEAD on the recorded base branch
only after worktree and branch cleanup. The evidence source is a structured
phase-owned `passed` result; the cursor is content-identified and bound to the
immutable classification plus a completed successful dispatch. `resolved` is
valid only when the cursor is complete; the Stop hook rejects UAT, PR, or
publication routing while any invalidated gate remains.

An environment-only block after completed waves uses the failure owner's
`record-environment-recovery` transition instead of a code-remediation cursor.
Its `environment_recovery_id` binds the immutable original event, classification,
unchanged clean integrated commit and fingerprints, and passing original gate
evidence. The sole resolved invalidation remains in that immutable receipt,
while the pending projection becomes empty. Other pending invalidations reject
recovery. It preserves budgets. This exception cannot
clear a code-repair cursor, a policy/human block, or a failed verifier trial.

Shared `workflow/execution-coordinator-v3` binds the selected folder through
`git_root`, `selected_project_root`, `project_scope` and `scope_cwd`.
`workflow/execution-wave-v3` owns ordered ready, active and admitted task IDs;
there is no batch cursor. Shared task v3, assignment v2 and result v4 records carry the
immutable basis digest, native session history, attempt, direct heartbeat,
claims, structured evidence and specification gaps. The coordinator records
exact termination before result admission or slot reuse. Recovery needs an
immutable coordinator authorization for the fresh native session and exact attempt.

`execution/<feature>/sessions/<hash>.json` prevents concurrent identity reuse.
Private transition locks and assignment-bound runtime leases synchronize writers.
`execution/interop.json` uses `workflow/worktree-interop-v1` for an ordinary managed
outer lease and source-integration handoff. Every retired coordinator or lane
format fails with `WORKFLOW_UPGRADE_REQUIRED`, preserving history and resources.

## Minimum checkpoint

Each checkpoint is an append-only JSON snapshot that lets `sdlc-start` resume
without conversation history.

```json
{
  "state_version": 2,
  "checkpoint_id": "checkpoint-0007",
  "project_id": "<project-id>",
  "run_id": "<run-id>",
  "iteration": 7,
  "created_at": "2026-06-16T00:00:00Z",
  "current_execution": "FEAT-001",
  "current_phase": "plan_locked",
  "status": "running",
  "blocked_reason": null,
  "retry_counts": {
    "requirements": 0,
    "context": 0,
    "design": 0,
    "sdlc-auto-steering": 0,
    "plan": 0,
    "execution_preparation": 0,
    "sdlc-tdd": 0,
    "implementation": 0,
    "validation": 0,
    "test": 0,
    "evaluation": 0,
    "failure_classification": 0,
    "troubleshoot": 0,
    "sdlc-update-documents": 0,
    "align": 0,
    "sdlc-commit": 0,
    "uat": 0,
    "create-pr": 0,
    "review-pr": 0,
    "sdlc-merge-pr": 0
  },
  "last_successful_phase": "sdlc-create-plan",
  "next_recommended_skill": "sdlc-prepare-execution",
  "project_spec_observation": {
    "status": "current|pending|invalid|migration-required",
    "observed_at": "<RFC3339 timestamp>",
    "message": "<sanitized advisory>"
  },
  "repair": null,
  "fingerprint_ids": [
    "requirements:sha256:<digest>",
    "design:sha256:<digest>"
  ],
  "evidence": {
    "context": "context/FEAT-001.context.md",
    "plan": "plans/FEAT-001.plan.v1.md",
    "execution": "execution/FEAT-001/coordinator.json",
    "validation": null,
    "tests": null,
    "evaluation": null,
    "documents": null,
    "uat": null,
    "pr": null,
    "review": null,
    "merge": null
  }
}
```

The `execution` member above is an informational checkpoint projection. The
execution owner's authoritative state is `execution/<execution-id>/coordinator.json`
for the selected SLICE or FEAT,
using `workflow/execution-coordinator-v3` with `state_version: 1`. Retired
`agentic-sdlc/execution-coordinator-v1` through
`agentic-sdlc/execution-coordinator-v7` records stop with
`WORKFLOW_UPGRADE_REQUIRED`; do not create a compatibility path or mutate their
resources. This applies to completed records; there is no legacy read path.

`checkpoints/latest.json` points to the newest complete checkpoint:

```json
{
  "checkpoint_id": "checkpoint-0007",
  "path": "checkpoints/checkpoint-0007.json",
  "created_at": "2026-06-16T00:00:00Z"
}
```

## Resume Rules

1. Public `continue [project-folder]` discovers the active run and binds HQ.
   Reconnect the healthy coordinator or claim one observed replacement through
   the continuation owner; the user supplies no session identifier.
2. Validate accepted objective ancestry, the current checkpoint, exact source and
   registered execution resources. Read phase state only from that selected run.
3. Reconcile current state, checkpoint, feature queue and evidence; preserve
   repair budgets and prior attempts. Resume the newest complete checkpoint whose
   evidence identities still match. Private `coordinator-resume` publishes an
   accepted paused global checkpoint as running only after ordinary continuation
   succeeds. Its `continuation/resumes/` journal retains the immutable predecessor,
   latest pointer and exact target; replay completes interrupted checkpoint,
   pointer, current-state and history writes without resetting counters. Later
   pause/cancel, changed predecessors and unresolved human gates remain binding.
4. Material steering first fences progress. Observe termination and reconcile
   affected writers, then publish current spec impact and a distinct plan where
   required. Resume only after every active execution basis is current.
5. After promotion, use the delivered checkout. Documentation drift starts a
   fresh corrective run; do not reopen completed execution.
6. Old or foreign state remains untouched and fails `WORKFLOW_UPGRADE_REQUIRED`.
   Missing native session binding does not authorize scanning for a sole run.

## Hook Authorization Files

Short-lived authorization files live under `permissions/` in the active run
directory. They are local runtime state only and must not be committed.

- `commit-authorization.json`: written immediately before `sdlc-commit` runs
  `git commit`, after validation, tests, and evaluation evidence passes.
- `pr-authorization.json`: written immediately before `create-pr` publishes a
  branch or opens/reuses a PR, after required implementation evidence passes for the clean exact
  SHA promoted by `sdlc-commit`; optional UAT may remain not_requested or pending. It must include `phase: "create-pr"`, the
  exact branch, `expected_head` equal to the recorded promoted HEAD,
  `base_branch` and `base_head` equal to the recorded remote-default identity,
  `uat_status: <owner-reported status>`, `uat_policy_sha256` matching the frozen
  objective, and a short expiry. Missing optional UAT is not synthetic PASS. A guarded Git push may contain
  only `origin` and one exact `HEAD:<branch>` refspec; CLI or MCP PR creation
  must name the same head branch. Shell execution must use one direct action
  without executable wrappers, absolute executable paths, prepended commands,
  shell operators, or redirections.
- Protected delivery uses `delivery/<SLICE-ID>/review.json`, `submission.json`
  and `completion.json`, with producer-validated implementation admission references and
  the accepted run completion policy. Supplied status-label files grant no
  merge authority. Raw CLI/API merge, approval and dispatch are denied; only
  the source-owned delivery adapter may invoke the compatible protected broker.
- `execution/<action-id>.json`: optional, single-action authorization for an
  operator-visible raw Git command inside a registered integration/worker
  worktree. It must scope the action (`worker-commit`, `integration-merge`,
  `resource-cleanup`, or `feature-promotion`), canonical worktree, branch, Git
  common directory, expected HEAD, expiry, and exact target when applicable.
  The private execution helper performs these transitions directly and does not
  require a standing broad authorization.

Each file must include `allowed: true`, an `expires_at` timestamp, and the
branch or PR scope it authorizes. Sensitive actions should remove or expire the
file after use. The PreToolUse hook treats missing, expired, corrupt,
wrong-scope, wrong-phase, or wrong-HEAD authorization as a policy block.

## Checkpoint Write Order

1. Build the next state in memory from specs, state, evidence, steering, and
   fingerprints.
2. Write the new `checkpoints/checkpoint-*.json` file completely.
3. Update `checkpoints/latest.json`.
4. Update `current-state.json`.
5. Append `history/iteration-*.md` only when the state changed.

Use atomic replace semantics where the local environment supports them. If a
write is interrupted, resume by selecting the newest complete checkpoint.

## Phase Order

1. requirements
2. context
3. design
4. sdlc-auto-steering
5. plan
6. execution preparation
7. sdlc-tdd, in the integration worktree
8. implementation dependency waves, in worker and integration worktrees
9. validation, at the recorded integration HEAD
10. test, at the recorded integration HEAD
11. evaluation, at the recorded integration HEAD
12. sdlc-update-documents, in the integration worktree
13. general align quality gate, in the integration worktree
14. sdlc-commit: final seal, ff-only promotion, and integration cleanup
15. uat, from the promoted project checkout
16. externally managed child only: outer-integration-pending, then return the recorded
    primary path and await a fresh explicit user invocation of
    `$worktree integrate` from that primary checkout
17. create-pr, from the final unmanaged source branch only
18. review-pr
19. sdlc-merge-pr, only within accepted run-level conditional merge authority

`troubleshoot` is a conditional diagnostic branch, not an additional
golden-path phase. A proven cause routes directly from
`sdlc-classify-failure` to its owning phase. An ambiguous, persistent,
intermittent, or cross-boundary failure routes once to `troubleshoot`, whose
`diagnosis-v3` must return to `sdlc-classify-failure` before any repair owner is
selected. The [shared continuation policy](continuation-policy.md) owns failure disposition.
Missing decisive evidence or an unresolved diagnosis enters the private queue;
ambiguous causes require automatic reassessment. Authority and safety controls
stop the affected operation without implying unrelated work must stop.

Repair control uses `repair-policy/issue-v1`: ten attempts per stable issue within
a feature, no feature-wide ceiling, and no implicit diagnostic deadline. Localized,
design and nested Troubleshoot repairs share the allowance. Immutable dispatches
preserve spend across recurrence and fresh sessions. The tenth unsuccessful repair
is queued; a successful tenth repair proceeds through normal revalidation.
Diagnostic observations preserve time without consuming attempts. Three
low-information experiments require a rebuilt causal model. Exact replay,
permission denials and crash recovery do not consume attempts or renew limits.

Quiescent execution may become `deferred`, with immutable queue/control evidence
and a retained candidate fingerprint. It remains incomplete and cannot accept
product writes. Independent slices may proceed; actual dependency and phase
barriers remain. Final completion refuses unresolved issues. Existing four-cap
controls require explicit coordinator policy adoption preserving history.

`plan_locked` routes to `sdlc-prepare-execution`; `execution_prepared` routes to
`sdlc-tdd`. From preparation through final seal, the persistent integration
worktree is the canonical feature checkout. The original project branch must
remain clean and at `base_head` until `sdlc-commit` promotes the exact sealed
integration tip under the common-Git-directory lock with
`git merge --ff-only`.

After UAT, `sdlc-update-documents` may assess the promoted checkout read-only
and record no-op evidence. Required edits return `DOCUMENTATION_DRIFT` through
classification into a corrective run from the exact promoted commit; completed
execution never reopens. Fresh gates and UAT precede handoff. In an explicitly supplied manual child, lease release enters
`outer-integration-pending`; `sdlc-start` returns the recorded primary path plus
the exact `$worktree integrate <generated-name>` command and stops. Only a fresh
explicit user invocation from that primary checkout may run it. After that
separate action, the exact source merge proof must be recorded before the run is
complete. The child is never
published. In an unmanaged source checkout, `create-pr` is publication-only
for the clean exact promoted SHA and `review-pr` is
findings-and-readiness-only; branch-changing findings return through
`sdlc-classify-failure` and `sdlc-start`. `sdlc-merge-pr` then requires the
current PR head to remain that exact promoted and reviewed SHA.

## Steering

`STEERING.md` is temporary runtime steering, not a second requirements file.
It is the active-run inbox and ledger for accepted objective revisions,
including runtime instructions, requirements-related notes,
design-related notes, project-instruction updates, documentation updates,
blockers, priority overrides,
pause instructions, and UAT rerun requests.

Steering state version 2 uses `objective_id`, `objective_revision`,
`objective_sha256`, `objective_snapshot` (`objectives/rNNNN.json`) and
`current_execution` (FEAT or SLICE identity). It never references a raw prompt
archive. Unsupported earlier active state remains preserved for explicit recovery.

Each inbox entry links the accepted objective ID, revision, SHA-256 digest, and
snapshot pointer, but includes only a compact safe summary rather than the full
prompt body. `sdlc-auto-steering` owns refreshing `STEERING.md` and
`steering/auto-steering.json`. Each unresolved entry must have one disposition:
`runtime-only`, `requirements-change`, `design-change`,
`project-agent-instructions-change`, `docs-update`, `resolved`, `superseded`,
`rejected`, or `needs-human`. Raw secrets,
credentials, private endpoints, customer data, and noisy logs must be redacted
before they are persisted.

Only compact active reminders and unresolved routing decisions should be
injected into the agent loop. Durable product changes still route through
`sdlc-create-requirements` and `sdlc-create-design`; documentation-only changes
route through `sdlc-update-documents`; durable changes to generated project
instructions route through `project-agent-instructions` only when the current
user explicitly requested the separate mutation workflow. Otherwise the entry
is recorded as advisory and does not block SDLC progress.

## Hook Boundary

A Stop hook may continue a run by injecting a continuation prompt. A PreToolUse
hook may deny unsafe actions. Hooks enforce invariants only; `sdlc-start` owns
workflow decisions.

Optional Agentic SDLC hook source lives under
`sdlc-start/assets/hooks/`. Installed copies under `$CODEX_HOME/hooks` are
runtime artifacts and can drift, so maintainers should patch the source bundle
first, run its hook tests, and then sync it intentionally with
`install-skills.sh --install-all-hooks --register-hooks
--refresh-hook-registrations`, or with
`install-skills.sh --install-hooks sdlc-start/assets/hooks --register-hooks
--refresh-hook-registrations` when only the SDLC hook bundle should be
refreshed. The refresh option replaces only a differing same-event,
same-script registration with the same handlers, allowing only `statusMessage`
metadata to differ while preserving unrelated entries in
`$CODEX_HOME/hooks.json`.

The Stop hook continues only its already bound coordinator and emits canonical
`sdlc-*` skill names. It never invokes public HQ intake recursively. A recovering
or retired coordinator receives no ordinary phase continuation. The hook does
not select a run without a valid native-session/objective binding; explicit intake
rejects unsupported state. It may normalize short
phase values when reading local state, but those aliases must not appear as
emitted next-skill names. Steering text that pauses work or controls PR
creation, including `Pause after the current feature. Do not create a PR.`,
must be treated as coordinator input rather than ignored. Broader steering
classification belongs to `sdlc-auto-steering`, not the hook.

The PreToolUse hook does not block filesystem targets by path. Repository
files, outside-repo files, credential directories, Codex runtime files, global
`AGENTS.md`, locked SDLC plans, and private SDLC state are path-allowed for
operator flexibility. A user-level registration matches by tool name before
active-run discovery, so the hook immediately allows calls outside an active
SDLC run and its registration omits a static SDLC status message. During an
active run it must still block secret-bearing payloads, dangerous shell
patterns, and guarded Git or GitHub actions without valid short-lived
authorization. Use the explicit hook installer option for deliberate runtime
sync instead of editing installed hook artifacts directly.

The shared [worker wave contract](../../worktree/references/worker-waves.md)
freezes worker/wave/physical-worktree limits, admits independently verified
no-change results, and requires producer-owned combined-wave validation receipts.

## Automatic objective ownership

Eligible feature-branch intake records a stable logical project and one automatic
outer in the common Git directory. The run retains its original folder alongside
its execution mapping. After inner final gates, the coordinator enters
`aggregation-ready`, validates the latest aggregate candidate, promotes, records
immutable proof, releases and removes owned resources. Public continuation and
status use the original folder after cleanup. Automatic outers never enter the
manual `$worktree integrate` handoff. See the shared
[automatic project contract](../../worktree/references/automatic-projects.md).

## Observational Statistics

The coordinator calls the private statistics checkpoint helper after publishing
the complete checkpoint, latest pointer and current state. See
`../../worktree/references/statistics.md` for initial architecture, immutable
history, automatic summaries and read-only status. Statistics failure does not
change phase outcome or readiness. Keep these files outside `evidence/`.

Optional UAT policy and campaign states follow
[the shared contract](../../worktree/references/optional-uat.md). Continuation
preserves opt-in; pending optional infrastructure does not create a Stop retry loop.
