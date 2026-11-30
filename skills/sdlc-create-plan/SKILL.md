---
name: sdlc-create-plan
description: "Use only as part of the Agentic SDLC workflow; lock a dependency-safe plan for one admitted delivery slice, or append immutable corrective waves in plan vN+1 after a classified evaluation failure."
user-invocable: false
---

# Create Plan

## Help

For `$sdlc-create-plan --help` or `$sdlc-create-plan -h` (including native Claude forms), return concise help and stop before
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

## Parallel Work Readiness

Use the accepted run-wide worker ceiling as a capacity bound. During planning,
look ahead at a bounded set of dependency-ready future tasks and identify enough
independently testable work to use available slots when the task graph permits.
Define each task's objective, interfaces, exact write claims, semantic domains,
dependencies and complete acceptance mapping before dispatch. Prefer coherent
vertical boundaries; do not split tightly coupled edits just to reach a number.
Preserve started/frozen tasks and use the normal future-plan owner for revisions.

Bind each prerequisite to the task or acceptance boundary that consumes it.
When the frozen contract separates deterministic implementation from later
integration, missing later-stage artifacts, targets or trust inputs must not
block independent planning or initial TDD. Freeze sufficient interfaces, inputs
and oracles for each earlier task; missing inputs needed by that task still
block it. Retain every mandatory integration task, dependency and full-slice
acceptance check. Partial success does not complete the slice.

Read Worktree's software-factory reference. Candidate admission verifies full
plans and physical capacity; writer admission compares currently held task
claims across candidates. Later shared documentation keeps its own claims and
dependencies and serializes when selected. Singleton domains block peer writers
while held. Report the real blocker instead of removing a genuine dependency or
claim. Distinguish no ready work, planning needed and eligible work awaiting
scheduling. Planning helpers consume native resources and are reported separately
from implementation workers; they do not inflate implementation throughput.

## Agent Compatibility

Before workflow reads, load `../global-context-management/references/agent-hosts.md`
for the selected agent home, native identity and required runtime setup.

Use `$sdlc-create-plan` in Codex, `/sdlc-create-plan` in Claude Code, or
`/skills:sdlc-create-plan` in the Claude plugin. Dollar-prefixed skill examples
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

Create a local, locked execution plan for one admitted delivery slice, preserving its REQ/FEAT mappings.
Preserve vertical end-to-end feature slices while expressing implementation as
a dependency-safe task graph.

## When To Use

- A ready `FEAT-*` needs an execution plan.
- Design or context changed and the old plan must be superseded.
- After an admitted active-task design or test revision is sealed and current
  objective impact verified, retain started definitions and append fresh tasks.
  The execution owner preserves historical waves as a prefix; new tasks need
  neither artificial conflicts nor dependencies on superseded tasks.
  Preserve prior task-acceptance policies; new tasks need their own criteria and
  checks. Replanning after test revision must produce a fresh basis and repeat
  preparation/TDD evidence before worker dispatch; follow post-TEST replacement
  planning below rather than treating every replacement as a corrective task.
- The SDLC loop reaches the planning phase for the current feature.
- A proven post-evaluation implementation defect occurs after execution waves
  completed and requires corrective plan vN+1.

## When Not To Use

- Do not use for requirements or design authoring.
- Do not use to write tests or code.
- Do not use to create committed docs.

## Inputs

- One admitted `SLICE-*` execution, or a standalone `FEAT-*`, with its mapped features.
- Corresponding `REQ-*` blocks.
- Context pack.
- Current repo and feature state.
- For correction: `diagnosis-v3`, original regression oracle, failed criterion,
  current execution lifecycle, and completed task manifest.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- `../worktree/references/workflow-contract.md` for execution lifecycle operations.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- `docs/requirements.md`.
- `docs/design.md`.
- `context/FEAT-*.context.md`.
- Existing source, tests, and local plans for the feature.
- Active repair-control, diagnosis, execution coordinator, completed task
  records, and result digests when creating a correction.

## Writes

- `plans/<execution-id>.plan.vN.md` for the selected SLICE or FEAT.
- `plans/<execution-id>.plan.vN.md.lock` (append `.lock` to the complete plan filename).
- Plan fingerprint and state transition to `plan_locked`.
- `corrective-plan-validation-v1` from
  `scripts/corrective_plan.py` for a corrective version.

## Task Statistics

Follow `../worktree/references/statistics.md`. Supply readable task names, one
primary component reference and additional touched components. Preserve stable
identities across revisions; use explicit unknown metadata when unresolved.
Component grouping does not change vertical slices or serial dependency waves.
Report known tasks alongside undecomposed slices after each accepted plan.
Refresh resolved inventory gap statements through the statistics inventory owner
before publishing the plan's report. Task decomposition is no longer a pending
gap for a slice whose accepted tasks are now recorded; retain unresolved scope.

## Process

Before authoring a plan, run the private `workflow_transition.py planning-check`
with the exact `--run-dir` and `--execution`, plus the applicable `--plan` if present.
Missing or stale readiness returns to `sdlc-auto-steering` without a repair charge.
After locking a changed plan and its validation/acceptance sidecars, refresh steering
against those inputs before execution preparation. Serial waves remain mandatory;
group only proven independent tasks within a wave and refill freed slots promptly.

Plan enough independent ready work to use demonstrated capacity. Declare initial
test/fixture write claims using `../worktree/references/coordinator-authoring.md`
when a separate candidate can be prepared while workers run. A global migration
or database claim remains exclusive until an explicit, digest-bound isolation
review admits `resource:database:<runtime-id>` with its matching runtime claim;
follow `../worktree/references/resource-scopes.md`. Preserve started task
definitions, acceptance and validation checks. Never remove or rename a global
claim merely to increase occupancy. Normal replanning may revise only eligible
unallocated future work under the existing owner guards.

- Use `assets/templates/feature-plan.md.template` for plan shape.
- For document programs, apply `../worktree/references/phase-planning.md` to
  bound the selected slice. Preserve its admitted phase and source coverage;
  do not invent phases here or expand every future slice into detailed tasks.
- Confirm feature status is ready and dependencies are complete or explicitly allowed.
- Identify files to inspect, create, modify, and avoid.
- For serial multi-layer application features, plan one end-to-end slice around
  the feature's behavior and layer map. Group test-first, implementation,
  validation, and evaluation steps by behavior across layers rather than by
  isolated layers. Use foundation-only steps only when they are true blockers.
- Define test-first, implementation, validation, evaluation, rollback, and stop-condition steps.
- Replace flat implementation steps with stable `TASK-*` records. Each task
  must name requirements, dependencies, exact/prefix write claims, conflict
  domains, focused validation, done criteria, and rollback/stop conditions.
- Use canonical positive IDs in increasing numeric order. Initial plans start
  at `TASK-001` with contiguous numbering. Ordinary future replanning can leave
  gaps only when its owner verifies resource-free removal; preserve all started
  definitions and retained acceptance policies. Add real replacements above the
  prior maximum. Do not renumber history, fill gaps with dummy tasks or reuse a
  consumer identity to change its frozen producer requirement.
- Serialize tasks that share files, path prefixes, APIs, schemas, migrations,
  dependency manifests, shared abstractions, infrastructure identities,
  exclusive test resources, or external mutations. Mark uncertain ownership
  `unknown`; never infer parallel safety from missing data.
- Record planned dependency waves for human review. Treat them as informative:
  `sdlc-prepare-execution` recomputes and verifies the graph before mutation.
- Lock the plan with an adjacent regular marker file, for example
  `FEAT-001.plan.v1.md.lock` beside `FEAT-001.plan.v1.md`. Keep the `.md`
  suffix; execution preparation validates this exact marker path.
- For a post-evaluation correction, create only adjacent immutable plan vN+1.
  Set `Plan kind: corrective`; bind the exact superseded plan, diagnosis,
  original regression oracle, and completed task manifest digest.
- Preserve every existing task definition byte-for-byte and every completed
  task digest exactly. Append contiguous corrective `TASK-*` IDs and dependency
  waves; each corrective task must reference the diagnosis and regression
  oracle. Never reinterpret completed work under a new plan digest.
- Run `scripts/corrective_plan.py` before routing to execution. If append-only
  correction cannot preserve history safely, stop for human direction.
- For a pre-effect rejected candidate with duplicate new-task criterion IDs,
  retain that candidate and use the validator's private `--rejected-plan` input.
  Keep `--previous-plan` and the completed manifest bound to the admitted plan.
  The adjacent corrected version preserves all plan bytes except its heading
  and Supersedes reference; only duplicated criterion IDs on appended tasks may
  change. Revalidate the original append, unchanged admitted policies and frozen
  checks. This structural receipt grants no execution authority: require the
  actual typed failure, counted plan repair and normal `replan-future` admission.
  Never invent another task merely to correct a rejected candidate's metadata.
- For an integrated `PLAN_DEFECT`, use a proven `plan_defect` diagnosis and
  counted localized repair. Follow the shared worker-wave validation-plan
  review contract before `replan-future`. Preserve task definitions and append
  corrective tasks; execution schedules these before untouched future work.
  A command-only repair can use `verified_no_change` with independent checks.

## Post-TEST replacement planning

After `seal-test-revision`, use a new locked plan and the existing
`replan-future` owner for an ordinary fresh replacement graph. Preserve started
and superseded task definitions, historical candidates and their evidence.
Only eligible unallocated, resource-free future work may be replaced. Give
replacements fresh task and criterion IDs, retain the exact original check
definitions, and bind consumers to fresh producers rather than superseded tasks.

Ordinary replacement plans and tasks may use `Diagnosis: none` and
`Regression oracle: none`. A superseded wave alone does not require these
per-task bindings. Do not attach an incident-wide oracle to every replacement:
each bound task must prove the entire oracle at its own result HEAD. The counted
TEST repair and pending parent obligations remain with the existing
`workflow_test_obligations.py` continuation owner, which verifies original
checks against freshly accepted replacement work.

Reacquire preparation and TDD observations at the fresh basis without reopening
the initial `seal-tdd`. Require fresh task acceptance and every invalidated
downstream gate; historical acceptance never transfers. The separate
post-evaluation corrective route above still requires its exact diagnosis and
original regression oracle on every corrective task.

## Current-contract recovery planning

An admitted current-contract recovery generation uses Worktree's
`replan-future` and generation-bound plan review. Preserve every started or
superseded task and every original acceptance/validation definition. Append
fresh diagnosis-and-oracle-bound implementation tasks; ordinary future-plan
rules may update an unallocated documentation task's dependency to its fresh
producer. This route keeps the retained incident and counts under the same
issue. Its owner verifies both the immutable history and current authority;
use the strict append-only corrective-plan validator for the ordinary causal
correction route described above. See
`worktree/references/unresolved-recovery.md` for the internal contract.

## Idempotency

- If design and context fingerprints are unchanged, reuse the existing locked plan.
- If design or context changed, create a new plan version.
- Never modify an existing locked plan.
- If execution already exists, mark the old coordinator `REPLAN_REQUIRED` and
  create a new locked plan version. Preserve started assignments, results,
  commits, and worktrees until the coordinator can prove a safe reconciliation;
  never reset or silently reuse them against a new plan digest.
- Freeze dispatch while corrective replanning. Resource-owning waves remain
  immutable; only resource-free planned future waves may be replaced.

## Failure Handling

- If design is not implementable, route to `sdlc-create-design`.
- If context is missing, route to `sdlc-gather-context`.
- If project tooling is unknown, route to a relevant project skill.
- If completed definitions, digests, or plan lineage cannot be preserved, stop
  with `HUMAN_INPUT_REQUIRED`; do not synthesize a compatibility plan.

## Must Not

- Commit the plan.
- Edit locked plans.
- Implement code or write tests.
- Expand feature scope.
- Reopen sealed, promoted, or completed execution.

## Worker wave contract

Follow the shared worker wave and acceptance contract in the required sibling
`../worktree/references/worker-waves.md`.
Before preparation, freeze execution policy and the executable `<plan>.validation.json`
sidecar using `workflow/validation-plan-v3`, covering every task, common wave
checks and complete `final_checks`. Map source criteria to final-check IDs;
early component waves must not require unimplemented later behavior or claim
full acceptance. No-change results require independent
acceptance; all waves require a producer receipt before cleanup and dependency release.
Also follow the sibling `worktree/references/task-acceptance.md` contract: freeze
`<plan>.acceptance.json`, execute applicable checks before worker success, retain
explicit deferred obligations, and preserve requested meaningful-scope UAT.

## Completion Criteria

- Local plan exists and is locked.
- Plan contains test, implementation, validation, and evaluation steps.
- Every implementation unit has a stable, complete `TASK-*` assignment record.
- Dependencies are acyclic; tasks selected to write concurrently have disjoint
  write claims and conflict domains, including singleton-domain exclusions.
- Plan identifies the end-to-end slice or records why no vertical slice applies.
- Plan references exact feature and requirement IDs.
- A corrective plan passes the append-only validator and names the original
  evaluation oracle.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, reload the selected execution phase state and latest
  checkpoint through the shared phase accessor before changing phase or writing evidence.
- Use execution-keyed state for independent factory candidates under the shared
  run policy; retain one aggregate writer and each slice's frozen wave barriers.
- Classify every failure before retrying or routing backward.
- Use MCP servers for browser, GitHub, internal docs, Slack, Confluence, Jira, and other external systems when they are available and appropriate.
- Treat hooks as invariant guardrails only; do not make hooks orchestrate the workflow.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Output Contract

Return a concise result with:

- Scope handled and current `REQ-*` or `FEAT-*` IDs.
- Files or local state written.
- Evidence created or checked.
- Failure classification and next recommended skill when blocked.
- Confirmation that private SDLC state was kept out of committed project files.

## References

- Use `assets/templates/feature-plan.md.template` when creating the corresponding artifact.
- Use `scripts/corrective_plan.py` before locking or dispatching a corrective
  plan version.
