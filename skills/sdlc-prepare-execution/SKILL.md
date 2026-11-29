---
name: sdlc-prepare-execution
description: "Use only as part of the Agentic SDLC workflow; after a feature plan is locked and before sdlc-tdd, create or resume its private integration branch/worktree, deterministic task waves, and recoverable execution state."
user-invocable: false
---

# Prepare SDLC Execution

## Help

For `$sdlc-prepare-execution --help` or `$sdlc-prepare-execution -h` (including native Claude forms), return concise help and stop before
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

Before workflow reads, load `../global-context-management/references/agent-hosts.md`
for the selected agent home, native identity and required runtime setup.

Use `$sdlc-prepare-execution` in Codex, `/sdlc-prepare-execution` in Claude Code, or
`/skills:sdlc-prepare-execution` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Coordinator Invocation Boundary

This skill requires verified workflow context from the active Agentic SDLC
coordinator. Before acting, verify the selected project, active run, phase and
coordinator ownership through the workflow's existing state helpers. Without
that evidence, return without mutation; a skill mention or automatic selection
is not workflow authorization. In Claude Code this skill is hidden from the
public command menu but remains available to the verified coordinator.

## Purpose

Read `../worktree/references/optional-uat.md` for the shared acceptance policy.
No UAT by default; requested UAT runs at a meaningful ready objective/release
scope (or explicitly selected coherent milestone). Missing optional prerequisites
remain pending without blocking implementation or otherwise eligible PR/merge.
Keep required development checks and correctness dependencies mandatory. Use
container/Nebius testing skills only when explicitly requested; an existing
environment uses its own project harness directly.

Prepare one locked delivery slice for isolated TDD and bounded dependency-wave implementation.

## When To Use

- The active feature has a locked plan with stable `TASK-*` records.
- `sdlc-start` selects the execution-preparation phase before TDD.
- An interrupted preparation needs exact-state recovery.
- A validated corrective plan vN+1 must append resource-free future waves
  without changing active or completed task history.

## When Not To Use

- Do not use before the feature plan is locked.
- Do not implement production code, write tests, validate, commit the final
  feature, push, open a PR, or merge a PR.
- Do not use the general `worktree` or `implement` public workflows for
  internal SDLC task resources.

## Inputs

- Active run directory, current SLICE or FEAT execution identity, and locked plan.
- Canonical project checkout, named promotion branch, exact `HEAD`, and Git
  common directory, plus the exact initialized project folder and repo-relative
  scope. Unmanaged mode also requires a verified `origin` default identity;
  managed-child mode binds the exact local worktree identity instead.
- Current requirements, design, project-instruction decision, context,
  steering, and checkpoint state.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- `../worktree/references/workflow-contract.md` for execution lifecycle operations.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Reload the explicit execution phase, checkpoint and fingerprints through
  `workflow_phase`; never substitute the run-wide coordinator checkpoint. Read
  `../worktree/references/software-factory.md` for shared epochs and admission.
- Read the locked plan and the state-schema reference owned by `sdlc-start`.
- Read `references/execution-plane.md` before preparing or recovering resources.
- Inspect Git branch, status, `HEAD`, worktree registry, and plan fingerprint.

## Writes

- Private execution state under
  `<agent-home>/sdlc-runs/<project-id>/<run-id>/execution/<execution-id>/`.
- A persistent feature integration branch/worktree under the private run root.
- A scoped contract commit on the named project branch only when requirements
  and design plus the exact admitted contract snapshot are the complete
  repo-root staged diff.
- State transition to `execution_prepared` and checkpoint evidence.

## Process

Preparation requires a current coordinator steering receipt covering the exact
locked plan and sidecars. `STEERING_PENDING` is pending `sdlc-auto-steering` work,
not an execution failure or repair dispatch. Preserve the serial wave barrier.

1. Require the accepted named source checkout or an exact completed workflow
   checkpoint. Only the selected canonical pair and, for document programs,
   the validated portable manifest/snapshot may be dirty. Reject unrelated
   repository changes and private state inside the repository.
2. Invoke the private execution helper `prepare`. Before freezing the base it
   validates current objective impact, the locked plan, paired-publication
   provenance and every admitted path. It stages from the repository root with
   `git add -A` and journals one contract commit bound to the exact parent,
   branch, common directory, objective, plan, published file hashes and tree.
   Never make a partial mixed commit or perform a separate raw Git commit.
   Recovery accepts only the exact clean direct child of that journal. An
   already-clean source must match an accepted or completed workflow checkpoint.
   Read the effective instruction chain; do not create or refresh project
   instructions here. Historical instruction status remains advisory.
3. The same helper requires the resulting clean checkout, verifies the unmanaged
   remote default or exact managed-local identity, parses stable `TASK-*`
   records, validates dependencies/claims/domains, builds logical waves and
   creates integration from the exact contract `HEAD`. Claims and worker cwd
   remain inside the initialized folder. Managed SDLC intake acquires its v5
   lease while clean, before canonical authoring; preparation verifies that
   existing lease, records the contract head, and reuses ownership. A dirty
   unleased child cannot acquire ownership. Register integration/worker resource
   intent before creation and retain each full task-definition digest.
4. Re-observe branch, `HEAD`, Git common directory, worktree registration,
   cleanliness, plan digest, and private state before recording completion.
5. Return `integration_worktree / project_scope` as the authoring cwd and route
   `sdlc-tdd` there. Keep the raw integration root for Git registration and identity.

## Idempotency

- Repeated preparation returns the same verified integration identity.
- Never recreate a recorded branch, worktree, wave, task, or contract commit.
- Foreign collisions, moved refs, malformed state, or changed locked plans fail
  closed. Every execution coordinator obsolete Agentic schemas v1 through v7 record returns
  `WORKFLOW_UPGRADE_REQUIRED`, including completed records.
- `replan-future` holds the execution transition lock, compares every active or
  completed task's full canonical definition and recorded definition digest,
  preserves started waves as a frozen prefix, and changes only resource-free
  future waves. Exact repeat replans are no-ops. A pending admitted design
  revision must be sealed through the execution-plane recovery sequence before
  replanning; ordinary preparation and TDD sealing cannot perform that commit.

## Failure Handling

- Use `PLAN_INVALID` for malformed tasks, unknown dependencies, or cycles.
- Use `WORKTREE_CONFLICT` for dirty, moved, foreign, or colliding Git resources.
- Reject obsolete persistent-lane state before mutation; preserve its history
  and resources. Start from a source checkout or ordinary Worktree child.
- Use `UNSUPPORTED_SUBMODULE_SCOPE` and `UNSUPPORTED_SYMLINK_SCOPE` when plan
  claims cross indexed gitlinks or tracked symlinks; inspect only and never
  initialize submodules.
- Use `REPLAN_REQUIRED` when the locked plan changes after preparation.
- Use private `task-arm` only when a real worker slot is available. Require
  `task-start` before editing, direct `task-heartbeat` calls at least every 30
  seconds, and coordinator `task-watch` polling at the same interval. Never run
  a background heartbeat loop. Classify moved `HEAD`, out-of-claim changes,
  indexed gitlinks, and tracked symlinks as `WORKER_SCOPE_VIOLATION` even before
  `task-start`; reserve `WORKER_PRESTART_MUTATION` for allowed in-claim dirt.
- If an armed worker never starts, stop its whole process group first, then use
  private `task-requeue --confirmed-stopped --expected-dispatched-at <time>`.
  Requeue is permitted only before any session claim or attempt and only when
  the exact assignment, dispatch timestamp, branch, common Git directory,
  clean base `HEAD`, and empty write set still match.
- Use private `task-recover --confirmed-stopped --expected-attempt <n>` only
  with a fresh worker session and an exactly re-observed clean or claimed-dirty
  worktree. Reject worker-created commits; coordinator `task-finish` with native termination evidence is the
  sole task-commit owner. Ingest the complete native result through `task-result`
  and supply its successful receipt to `task-finish --receipt`. A no-change proposal
  first needs independent task acceptance at its exact clean base; no commit is created. The expected attempt makes ownership transfer
  compare-and-swap safe. Use `replan-future` only for resource-free planned waves.
- `task-finish` persists a digest-protected `workflow/task-finish-intent-v3` before the
  Git commit. Retry may adopt only the exact clean direct-child commit whose
  parent, tree, message, assignment, result-receipt digest and structured evidence match that intent;
  it also validates and reuses an exact result written before a task-state
  crash. Any unjournaled or mismatched moved `HEAD` is a scope violation.
- Reject corrective replan when any active/completed task definition or digest
  changes, any future wave owns a branch/worktree/assignment/result/journal, or
  execution is sealed, promoted, or done.
- Use deterministic ready slots within each frozen wave. `wave-prepare`
  creates only assignments with available capacity; `task-admit` requires exact
  native termination plus current-basis result validation, and `wave-refill`
  reuses only released slots. No batch indexes exist. Keep the full-wave barrier.
  Workers inherit objective/spec receipts, report typed `spec_gaps`, and never
  publish canonical specs. Shared runtimes require assignment-bound exclusive
  leases in addition to scheduling conflict domains.
- Retain every observed partial resource in recovery state; never force-delete it.
- For managed-outer promotion, persist the Git fast-forward, exact lease CAS,
  local interop, and coordinator state in that order. Resume must reconcile the
  lease and clean live outer head; stale or missing proof fails closed.

## Must Not

- Do not create workers, edit code/tests, promote, push, publish, or clean
  unverified resources.
- Do not use force flags, reset, rebase, squash, cherry-pick, prune, or gc.
- Do not copy ignored files, credentials, dotenv files, caches, hooks, or local
  tool state into worktrees.
- Do not treat agent/worktree separation as an operating-system security boundary.

## Worker wave contract

Follow the shared worker wave and acceptance contract in the required sibling
`../worktree/references/worker-waves.md`.
Before preparation, freeze execution policy and the executable `<plan>.validation.json`
sidecar covering every task and combined checks. No-change results require independent
acceptance; all waves require a producer receipt before cleanup and dependency release.
Also follow the sibling `worktree/references/task-acceptance.md` contract: freeze
`<plan>.acceptance.json`, execute applicable checks before worker success, retain
explicit deferred obligations, and preserve requested meaningful-scope UAT.

## Completion Criteria

- The integration worktree is clean, locked, registered, and bound to the exact
  plan digest and project base.
- Every task belongs to one deterministic logical wave.
- Every task record binds its full canonical definition digest; corrective
  replanning preserves those bindings for all active and completed waves.
- Every corrective worker result binds a passed, digest-protected copy of the
  assignment's exact regression oracle to its diagnosis and the
  coordinator-created task commit.
- Current state and checkpoint point to the integration cwd and
  `sdlc-tdd` as the next skill.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, paired-publication,
  and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under
  `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- Reload the selected execution phase state and latest checkpoint through the shared phase accessor before changing phase
  state or writing evidence.
- Classify every failure before retrying or routing backward.
- Treat hooks as invariant guardrails only; do not make hooks orchestrate the
  workflow.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Output Contract

Return the feature, plan digest, project base, integration branch/cwd, logical
wave summary, private state written, recovery inventory, and next skill. Do not
print private prompt content, secrets, or raw journals.

## References

- Read `references/execution-plane.md` for task schemas, resource ownership,
  state transitions, and recovery rules.
