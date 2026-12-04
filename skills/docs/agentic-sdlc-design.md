# Agentic SDLC Design

> **Deprecated:** The `sdlc-*` skill catalog has been retired and archived
> outside this repository. This document is historical design evidence, not an
> active installation or execution guide. REQ-100 and FEAT-100 in the canonical
> requirements/design pair define retirement. Shared hooks remain maintained
> under Worktree for retained non-SDLC consumers.
>
> Historical engine design. New delivery follows the
> [lead workflow](../implement/references/lead-workflow.md) and REQ-095 through
> REQ-098. The machinery below is retained for old-run evidence and bounded
> handoff only; it must not restart alongside the lead.

Independent project objectives use automatic outers on eligible feature branches,
shared logical-scope admission and selected-home worker capacity. Original-folder
status/continuation resolves their durable ownership; users need not track generated
worktree names. See the [architecture presentation](parallel-project-workflow.html)
and [automatic project contract](../worktree/references/automatic-projects.md).

Prepared active-task design corrections use the shared Worktree revision owners:
prove existing classifier/dispatch authority, retain terminated unmerged work,
publish through `maintain-project-specs`, seal the exact pair, then refresh impact
and append fresh plan tasks. Pending revisions block dispatch and replanning;
immutable commit intent permits only exact parent/tree recovery. Original TDD,
failed evidence and started task definitions remain unchanged. See
[execution-plane recovery](../sdlc-prepare-execution/references/execution-plane.md#recovery).

The current document-program contract is defined in
[document delivery](../worktree/references/document-delivery.md). It adds portable
source snapshots and complete obligation coverage, immutable phase barriers and
SLICE identities, cross-feature task membership, configurable active and retained task
worktrees, bounded dependency indexes and exact qualification. Requirements are
extracted before reconciling supplied design; canonical publication remains with
`maintain-project-specs`. Plan obligations up front and detail upcoming slices.
Completed slice definitions cannot be rewritten; source changes require impact
analysis and corrective slices with fresh evidence. Old active state is preserved
for explicit recovery, never converted silently. Local deterministic validation
is distinct from fresh host activation, native parallel execution and remote merge
qualification.

The initial design adapter stages newly published canonical files only after a
repository-wide canonical-pair scope check; strict validation and objective-impact
settlement then admit planning without moving the preparation-owned commit.

The live harness resolves the active feature through the isolated host's validated
session/run binding, accepted objective revision and immutable execution basis.
Worker access to shared application resources requires the current assignment's
exclusive runtime lease. Before promotion, Compose and
execution-phase Git evidence use the exact registered integration worktree, with
matching project, run, feature, Git directory, branch and recorded HEAD. The target must be clean except while the root checkpoint explicitly records
active `sdlc-tdd`, `sdlc-update-documents` or `align`; those authoring phases may
run validation on uncommitted integration work before coordinator sealing.
Shipping and UAT always require a clean promoted checkout. Inner promotion uses
the automatic outer app folder after integration resource cleanup. Final automatic
delivery maps back to the original application folder and retains distinct inner
and aggregate commit identities. The verifier preserves inner UAT, proves unchanged
application content, rebuilds the final aggregate and repeats acceptance there. Caller-selected paths and unrecorded descendants are rejected.

Read-only phase observations have named private target purposes. Classification
may observe unsealed integration at its running checkpoint; TDD also admits its
`tests_red` and `tests_ready` outputs before sealing. These are `current_phase`
values with root `status: running`, mirrored in the immutable checkpoint; they
are not run statuses. Initial TDD remains uncommitted until the implementation
owner seals it. Pending design/test revisions use the existing Worktree revision
owner; pending test TDD requires its exact reviewed test-only scope and retained
quiescent writers. Typed reconciliation releases exact stopped scheduler slots;
after sealing and reviewed replanning, fresh wave preparation verifies private
candidate archives before retiring owned checkouts and releasing physical claims.
Promotion rechecks archive integrity. Original failed evidence remains immutable;
archives cannot supply unadmitted product code or acceptance proof. See the
[shared retirement contract](../worktree/references/revision-retirement.md).
Classification after native `wave-fail` may observe the clean
`repair_required` integration before replanning. The exact unresolved failed wave,
classified and counted authority, frozen validation binding and quiescent
workers, validators and runtime leases must all verify. A suspended parent is
observable only through the repair owner's read-only query: its exact pending
dispatch must link through the bounded immutable suspension chain to the current
counted child, with unchanged integration commit, carried obligations and budgets.
Missing, reordered, tampered, exhausted or terminal lineage is rejected. The
query never restores parent mutation authority or changes repair state. Corrective preparation
observes a clean `repair_required` boundary at the running preparation phase or
`execution_prepared` only after completed owner replan, active failed-wave
identity, corrective-first tasks and exact reviewed plan/spec proofs. Subsequent
TDD observation at `sdlc-tdd`, `tests_red` or `tests_ready` reuses those proofs while
execution remains `repair_required`. It requires the clean failed commit and
existing sealed tests; test changes still require the typed revision owner. Observation
never performs the correction or changes coordinator state. Exact worktree,
objective, basis, branch, HEAD, ownership and ancestry checks remain. These
purposes never reach Compose, inventory, build, browser or test execution;
explicit clean requests, worker rejection and promoted cleanliness remain intact.

Pre-commit runtime testing may select a worker only through the private helper's
`run-compose --worker-task TASK-NNN --assignment-digest DIGEST -- <action>`.
Both identifiers are required. The resolver admits only an assignment holding
the exclusive runtime lease in an active scheduler slot during
`sdlc-implement-plan`, or during `sdlc-validate-codes` for a current counted
same-assignment `VALIDATION_DEFECT` recovery. The latter requires the recovery
owner's read-only proof of the blocked receipt, active dispatch, exact fresh
worker and prior termination. Both paths require a registered worktree,
unchanged assignment base, and an `ACTIVE` result from the execution owner's
live scope guard. Uncommitted changes must stay inside its write claims. This
selection never changes phase evidence or UAT targeting; after integration, rerun
the original oracle using the normal integration target. The shared runtime must
not serve concurrent worker tests.

SDLC execution additionally freezes a mandatory task-acceptance policy, runs
applicable checks before worker success, and records explicit deferred criteria.
The [task acceptance contract](../worktree/references/task-acceptance.md) owns
schema, producer evidence, isolated container trials, dependency gates and final
debt reconciliation. Immutable dependency layers may be reused; writable trials
are fresh. Task checks retain combined-wave validation and final promoted and
aggregate UAT. Provider live tests remain a separately invoked optional workflow.
Physical-host memory monitoring belongs to the declared active caller or outer
owner, including for sandboxed workers without host visibility. The adapter owns
client process supervision and exact container cleanup; it distinguishes a
container that never started from a completed failing test.
Exported snapshot directories and inventory remain readable to the nonroot
container independently of the native private umask; the outer temporary
directory, logs and receipts remain private on the host.

## Table Of Contents

- [Purpose](#purpose)
- [Core Concepts](#core-concepts)
  - [Agent model](#agent-model)
  - [Agent-selected phases](#agent-selected-phases)
  - [Committed project truth](#committed-project-truth)
  - [Private local run state](#private-local-run-state)
  - [Feature execution plane](#feature-execution-plane)
  - [Hooks as guardrails](#hooks-as-guardrails)
  - [MCP servers and external capabilities](#mcp-servers-and-external-capabilities)
- [Requirements, Design, And Project Instructions](#requirements-design-and-project-instructions)
- [Workflow](#workflow)
- [Workflow Verification](#workflow-verification)
  - [Verification principles](#verification-principles)
  - [Quick preflight test](#quick-preflight-test)
  - [Full workflow test](#full-workflow-test)
  - [Real three-tier application test](#real-three-tier-application-test)
  - [Report interpretation](#report-interpretation)
  - [Fix and rerun policy](#fix-and-rerun-policy)
- [Skill Responsibilities](#skill-responsibilities)
  - [`sdlc-create-requirements`](#sdlc-create-requirements)
  - [`sdlc-start`](#sdlc-start)
  - [`sdlc-gather-context`](#sdlc-gather-context)
  - [`sdlc-create-design`](#sdlc-create-design)
  - [`project-agent-instructions`](#project-agent-instructions)
  - [`sdlc-auto-steering`](#sdlc-auto-steering)
  - [`sdlc-create-plan`](#sdlc-create-plan)
  - [`sdlc-prepare-execution`](#sdlc-prepare-execution)
  - [`sdlc-tdd`](#sdlc-tdd)
  - [`sdlc-implement-plan`](#sdlc-implement-plan)
  - [`sdlc-validate-codes`](#sdlc-validate-codes)
  - [`sdlc-unit-tests`](#sdlc-unit-tests)
  - [`sdlc-evaluate`](#sdlc-evaluate)
  - [`sdlc-update-documents`](#sdlc-update-documents)
  - [`sdlc-gui-test`](#sdlc-gui-test)
  - [`sdlc-tui-test`](#sdlc-tui-test)
  - [`sdlc-classify-failure`](#sdlc-classify-failure)
  - [Alignment](#alignment)
  - [`sdlc-commit`](#sdlc-commit)
  - [`sdlc-uat-tests`](#sdlc-uat-tests)
  - [`create-pr`](#create-pr)
  - [`review-pr`](#review-pr)
  - [`sdlc-merge-pr`](#sdlc-merge-pr)
- [Failure And Retry Model](#failure-and-retry-model)
- [Guarded Git Actions](#guarded-git-actions)
- [Resume And Idempotency](#resume-and-idempotency)
- [Boundaries](#boundaries)
  - [Successive repair obligations](#successive-repair-obligations)
- [Verifier Alignment And Evidence Boundaries](#verifier-alignment-and-evidence-boundaries)
- [Factual execution statistics](#factual-execution-statistics)

## Purpose

The Agentic SDLC workflow is a skill-driven state machine for turning a user
prompt into committed implementation, product-level UAT, pull request creation,
PR review, and conditionally authorized merge with result verification.

There is no workflow CLI. The agent chooses the next SDLC skill, committed
project documents hold product truth, private local state records execution,
MCP servers provide external capabilities when needed, and optional hooks
enforce only non-negotiable runtime guardrails.

## Core Concepts

### Agent model

The workflow uses the Codex agent as the runtime decision maker. Skills are
phase contracts, instructions, templates, and validation rules that the agent
loads at the right point in the lifecycle; they are not long-running services.

The parent agent is the feature coordinator: it owns phase decisions, shared
execution state, integration, combined validation, promotion, and the final
report. During implementation, every safe `TASK-*` uses one fresh task agent
with its own branch and private Git worktree. A task agent owns only its
immutable assignment, declared write claims, focused evidence, review, and
uncommitted implementation. The shared Worktree launch contract configures
fresh assignment-only workers for both Implement and SDLC. Its prompt includes
the assigned task's exact executable checks, timeouts, allowed environment keys
and Git-checkout-root working directory, read from the assignment's immutable
basis and digest-bound validation plan. Workers need not discover sidecar paths;
missing, changed or unsafe evidence rejects launch. Historical assignments use
their own basis, and independent coordinator acceptance remains required.
Coordinator-owned
`task-result` validates full native output and independent termination into an
immutable per-attempt receipt; `task-finish --receipt` creates the one direct-child
task commit from its implemented evidence. Task agents never select SDLC phases or mutate shared
coordinator state directly. MCP servers are tools an agent can call through the
selected phase skill.

### Agent-selected phases

The SDLC is advanced by Codex choosing skills, not by a standalone command
runner. `sdlc-start` is the coordinator skill. It reads the committed specs and
private local run state, selects one current feature, and returns exactly one
next recommended skill.

All `sdlc-*` skills set `allow_implicit_invocation: false` in
`agents/openai.yaml`. The external `sdlc-workflow-test` verifier is the sole
non-phase exception to the prefix convention. Operators and continuation
prompts enter the workflow explicitly through
`$sdlc-start <objective>`, and the coordinator records the next
recommended phase skill in local state. This keeps workflow phases from being
selected by ordinary prompt matching outside an active Agentic SDLC run.

Every phase skill owns a narrow responsibility. `maintain-project-specs` is the
single semantic, schema, template, validation, and receipt owner for
`docs/requirements.md` and `docs/design.md`. Inside Agentic SDLC,
`sdlc-create-requirements` and `sdlc-create-design` are routed authoring
adapters that may update their respective managed records, then return
validation to that shared owner. Project-spec lifecycle observations are
advisory and never become workflow phases or completion gates. A separately
invoked `project-agent-instructions` workflow owns any explicit selected-project
`AGENTS.md` mutation. `sdlc-create-plan` owns a locked private task graph, and
`sdlc-prepare-execution` owns the persistent integration resource.
`sdlc-implement-plan` owns task waves and ordered integration, while
`sdlc-commit` owns final sealing and exact local promotion after evidence passes.

### Committed project truth

The always-present committed SDLC truth inside a target project is:

- `<project>/docs/requirements.md`
- `<project>/docs/design.md`

The workflow may inspect shared-owner validation or project-instruction status
as advisory context, but missing, stale, contended, or invalid lifecycle
evidence never blocks an SDLC phase. Personal global instructions are conflict
context only and never change portable repository bytes. A separately
authorized project-instruction workflow may make committed project truth also
include:

- `<project>/AGENTS.md`

A missing file with no meaningful project-specific delta is a valid
`not-needed` outcome. Other SDLC artifacts, including spec validation,
effective-config, decision, ownership, and final-state receipts, are local
runtime state and must not be committed.

Ownership is strict:

- `maintain-project-specs` is the sole semantic, schema, template, validation,
  and receipt owner of both canonical specs.
- Inside Agentic SDLC, only the routed `sdlc-create-requirements` and
  `sdlc-create-design` authoring adapters write their respective managed
  records. They preserve stable IDs and return validation to the shared owner.
- Only `project-agent-instructions` may create, attach, refresh, explicitly
  adopt, or explicitly retire a v3-managed selected-project `AGENTS.md`;
  human-owned or edited instruction files are preserved.
- Other phase skills route spec changes through the matching authoring adapter
  instead of editing either canonical document directly.

### Private local run state

Direct intake supports `$sdlc-start`, `$sdlc-start <objective>`, and
`$sdlc-start continue [project-folder]`, plus help. Bare invocation consumes the
current unambiguous plan or the same native session's bound run; a new session
continues explicitly. Readable project/objective descriptions resolve ambiguity.
The coordinator never infers session ownership from a sole active run.

Private `workflow/run-v4`, `workflow/accepted-objective-v3` and
`workflow/session-binding-v1` records live under `<agent-home>/sdlc-runs/`.
The normalized objective contains outcome, scope, constraints, acceptance
criteria, clarifications, provenance digests and revision ancestry. Do not store
raw conversation turns or a prompt archive. A feature queue stays within this
accepted objective; unrelated objectives are never queued.

The coordinator owns active state, feature queue, checkpoints, locked plans,
assignments, evidence, fingerprints and steering. Context management owns task
continuity and delegation. `maintain-project-specs` owns requirement/design
interpretation and canonical publication, including execution-only and justified
no-effect outcomes. Global root-intent maintenance is independent of workflow
intake and does not treat every worker or message as a specification change.

Requirements readiness and design readiness remain separate. A requirements
adapter may publish a managed draft pair while preserving existing counterparts;
substantive design decisions stay with design. The objective-impact ledger maps
every accepted statement to requirement/design IDs, execution effects or a
justified no-effect disposition. Freeze the immutable execution basis only after
that owner-validated settlement and the locked plan are current.

Root-accepted material steering records a revision and fences dispatch and
promotion immediately. Quiesce affected native writers before changing
assignments, retain prior evidence, then settle impact and replan affected work.
Cancellation uses the same fence, reconciles outstanding effects and retains
owned resources requiring recovery; it never rolls back delivered commits.

Session-start observation can restore only a validated recorded binding after
compaction. Continuation checks native coordinator identity and immutable
checkpoints. A crash takeover requires exact native termination observations;
expired time or a result file alone does not prove quiescence. Unsupported old
prompt/workspace/state formats fail clearly and remain preserved. There are no
aliases, converters, capture hooks or automatic old-state deletion.

### Feature execution plane

Worktree owns the shared implementation and SDLC execution engine. One prepared
SDLC feature owns one integration checkout; every task receives a fresh worker
checkout and native worker identity. The immutable execution basis binds the
accepted objective revision, spec receipts, locked plan, base commit,
instruction/helper identities, ownership, assignments and validation requirements.
Dispatch, result admission, integration and promotion reject stale bases.

Plans use stable task IDs, dependencies, exact/prefix write claims, conflict
domains, focused validation, done criteria and stop conditions. Earliest-fit
waves contain independent tasks only. Within each frozen wave, a deterministic
ready queue fills configured worker slots (default four), capped by fresh native host capacity,
configured resource limits and ready tasks. Unknown native capacity uses one
isolated worker. Reports distinguish declared tasks from observed concurrency.
Overlapping paths, lockfiles, generated outputs, ports, databases and live targets
serialize; shared live runtime access requires an exclusive assignment-bound lease.

A free slot refills after the prior native writer terminates and its result passes
identity, assignment, ancestry, path, basis and evidence checks. Every worker in
the wave starts from the same frozen base. The complete wave integrates in stable
task order before combined validation; slot refill never creates partial-wave
integration. Preserve owner-executed immutable receipts and observed counters.
Git worktree locks prevent pruning/removal, while explicit workflow ownership
and synchronization coordinate writers.

Canonical specification publication belongs to the registered integration
checkout during prepared execution. The paired publication boundary verifies
coordinator identity, objective/basis digests, expected Git revision and expected
document bytes. Workers report gaps. After delivery, publication authority returns
to the delivered checkout. Post-promotion documentation assessment is read-only;
drift starts a corrective run.

SDLC retains its remote-default Git prerequisites and managed outer Worktree
lease policy. Final validated integration fast-forwards the exact unchanged clean
promotion checkout, then normal cleanup removes reachable internal resources.
Source drift retains evidence and blocks promotion. Outer integration remains an
explicit public Worktree action from its recorded primary checkout. See the
[shared workflow contract](../worktree/references/workflow-contract.md) and
[execution plane](../sdlc-prepare-execution/references/execution-plane.md).

### Hooks as guardrails

The optional Agentic SDLC hook source lives in:

```text
sdlc-start/assets/hooks/
```

The bundle contains:

- `pre_tool_use_sdlc_policy.py`
- `stop_sdlc_continue.py`
- `lib/__init__.py`
- `lib/sdlc_policy.py`
- `lib/sdlc_state.py`
- `tests/test_sdlc_hooks.py`

Hooks are guardrails, not the workflow engine. Phase selection remains owned by
`sdlc-start`.

The Stop hook can route an active run back through the explicit session-bound
`$sdlc-start continue [project-folder]` command. It stops instead of continuing when the
run is complete, paused, blocked, waiting on human input, over the iteration or
retry budget, or making no progress after repeated continuation attempts. It
can continue to the bound `$sdlc-start continue [project-folder]` command when local state recommends another phase,
steering needs to be refreshed by `sdlc-auto-steering`, or UAT failed with an
addressable classification. The coordinator selects slice UAT; feature-queue
status labels never override its selected phase. It continues into `sdlc-merge-pr` only when the accepted run
policy explicitly opts the current delivery slice into verified merging.
Default completion stops at a reviewed PR.

The PreToolUse hook does not deny filesystem targets by path. File reads,
writes, updates, deletes, and moves may target repository files, outside-repo
files, credential directories, Codex runtime files, global `AGENTS.md`, locked
SDLC plans, and private SDLC state when the operator needs that flexibility.
Because Codex matches a user-level PreToolUse registration by tool name before
the hook can inspect local run state, the hook immediately allows calls when no
active SDLC run covers the current working directory and its registration does
not display a static SDLC status message. During an active run, the hook can
still deny unsafe content or action shapes such as secret-bearing shell, patch,
or MCP payloads, destructive Bash commands, destructive Git commands,
protected-branch commit or push attempts, force pushes, force cleanup, and
guarded Git or GitHub actions without valid short-lived authorization.
Dangerous-shell pattern matching applies only to Bash tool payloads; source
patches containing Dockerfile or documentation command text remain governed by
patch target, secret, and spec checks. Registered
integration and worker worktrees remain inside the
active run even though they live outside the original checkout. For sensitive
Git operations the hook verifies their Git root/common directory, branch,
recorded HEAD, and action-scoped authorization. Ordinary outbound network
commands are not restricted by the hook unless they match those unsafe content
or action checks.

Ordinary outbound network commands remain allowed unless another guarded
content or action rule applies.

The hook and execution owner's staged-content and evidence scanners distinguish
literal credential assignments from bounded unquoted lookup/call expressions,
including CSRF cookie and DOM access. One trailing JavaScript semicolon is
accepted without evaluating code. Quoted literals, malformed expressions,
additional statements and provider-specific credential patterns remain
fail-closed. Placeholder text elsewhere on a line cannot exempt an assignment.

The hook bundle is source code in the skills repository. Installed copies under
`$CODEX_HOME/hooks` are runtime artifacts and can drift. Hook fixes should be
made in `sdlc-start/assets/hooks/`, validated locally, and then synced
deliberately with the installer.

### MCP servers and external capabilities

MCP servers are capability providers, not the state machine. Phase skills use
them when the feature requires external context or interaction:

- official docs and package documentation for version-sensitive behavior
- Computer Use, Browser, or Playwright for GUI evaluation according to the
  declared acceptance harness
- GitHub for PR creation, PR review, checks, and merge readiness
- Slack, Confluence, Jira, or internal knowledge sources for approved context
- `nebius-grafana-query` for narrowly scoped, read-only runtime facts when
  troubleshooting or evaluation has a decision-changing observability question
- other domain MCP servers when a feature needs that external system

The selected SDLC skill remains responsible for deciding what evidence is
needed, how to use the MCP result, and where to store the summary. Raw logs,
secrets, private tokens, and broad copied source material do not belong in
committed docs or durable state. When the optional hooks are installed, GitHub
PR or merge MCP writes require the matching short-lived authorization, while
other external write MCP calls are gated by active SDLC state plus secret and
write-target checks.

The observability provider performs one lazy datasource readiness check for an
evaluation run, then uses a cumulative six-query fast allowance and a
four-query decision-specific deep allowance. Each embedded provider invocation
attempts at most one pre-admitted query, then returns for a consumer ledger
update. Troubleshooting deep queries distinguish hypotheses; evaluation deep
queries may only distinguish named attribution, coverage, or dependency
interpretations of one predefined gate. The provider returns redacted
structured facts, data gaps, and query cost; it does not diagnose root cause or
grade acceptance. A failed readiness check disables the path for that run
without setup or repeated checks. Each response returns the connectivity state
and total, fast, and deep remaining budgets needed for the next call. Invalid
relevance, authority, selector, window, or budget is rejected before any
external call and is not classified as an environment outage.

## Requirements, Design, And Project Instructions

The two committed product-truth documents use rich Agentic authoring templates
whose schema and managed-region ownership remain controlled by
`maintain-project-specs`:

- `sdlc-create-requirements/assets/templates/requirements.md.template`
- `sdlc-create-design/assets/templates/design.md.template`

When routed, `sdlc-create-requirements` uses the requirements template to
author missing or changed managed requirement records. The template defines
the source prompt, problem, desired outcome, users, success definition,
constraints, environment, external systems, stable `REQ-*` blocks, acceptance
criteria, negative criteria, validation method, test method, evaluation
method, optional Live Experiment Environment details, open questions, decision
log, and change log. The Live Experiment Environment section records status,
non-production confirmation, safe access references, allowed and prohibited
agent actions, test data, reset instructions, approvals, and evidence limits
without storing secret values.

The requirements template also records:

- `created_by_skill: "maintain-project-specs"`
- `updated_by_skill: "maintain-project-specs"`
- a user edit policy that routes semantic ownership through
  `maintain-project-specs` and Agentic authoring through
  `sdlc-create-requirements`
- an ID policy that forbids renumbering existing requirement IDs

When routed, `sdlc-create-design` uses the design template to author missing or
changed managed feature records. The template defines the source requirements
link, design summary, technology choices,
architecture sections, stable `FEAT-*` feature blocks, requirements covered,
context evidence, end-to-end feature flow, layer map, implementation
boundaries, TDD success criteria, validation plan, test plan, evaluation plan,
done definition, UAT strategy, risks, open design questions, decision log, and
change log.

The design template also records:

- `created_by_skill: "maintain-project-specs"`
- `updated_by_skill: "maintain-project-specs"`
- `source_requirements: "docs/requirements.md"`
- a user edit policy that routes semantic ownership through
  `maintain-project-specs` and Agentic authoring through `sdlc-create-design`
- an execution plan policy stating that plans are local runtime artifacts and
  must not be committed
- an ID policy that forbids renumbering existing feature IDs

Project instructions intentionally have no fill-every-section template.
`maintain-project-specs` validates complete tracked canonical documents,
managed blocks, ready-feature completeness, marker/body agreement, and total
status-aware REQ-to-FEAT traceability before emitting the private v3
prerequisite receipt. The `sdlc-start/scripts/validate_project_specs.py`
adapter invokes that shared validator without defining a second spec schema or
receipt authority. The canonical result is required before spec-dependent
planning and dispatch; historical private lifecycle-phase evidence remains
advisory and never becomes an independent SDLC gate.
`project-agent-instructions/references/decision-contract.md` defines layered
discovery, structured evidence-backed rules, deterministic rendering, the 2 KiB
preferred and 4 KiB hard body budgets, provenance plus private ownership,
guarded adoption/retirement, recovery, and inspect/apply/verify behavior. A
project-file change requires a fresh Codex session before the workflow
continues.

## Workflow

The high-level workflow is:

![Agentic SDLC task-to-skill workflow: the numbered golden path maps every task
to its owning skill, followed by conditional failure classification,
troubleshooting, corrective planning, revalidation, design admission, and
precise stop branches.](images/agentic-sdlc-workflow.svg)

The SVG is the canonical diagram source. Use the
[generated PNG rendering](images/agentic-sdlc-workflow.png) where SVG rendering
is unavailable.

The implementation state schema uses this phase order:

1. requirements
2. context
3. design
4. sdlc-auto-steering
5. plan
6. execution preparation
7. sdlc-tdd in the integration worktree
8. implementation dependency waves
9. validation at the recorded integration HEAD
10. test at the recorded integration HEAD
11. evaluation at the recorded integration HEAD
12. sdlc-update-documents in the integration worktree
13. general `align` in the integration worktree
14. sdlc-commit final seal, ff-only promotion, and cleanup
15. uat from the promoted project checkout
16. create-pr
17. review-pr
18. sdlc-merge-pr, only within accepted run-level opt-in, followed by merged-result verification

`sdlc-auto-steering` also runs at the start of each feature loop, or whenever
`sdlc-start` sees new steering input, stale steering fingerprints, or
unresolved steering dispositions. `sdlc-update-documents` runs in feature scope
after evaluation. After UAT it may assess documentation read-only and record
no-op evidence. Required edits return `DOCUMENTATION_DRIFT` through classification
into a corrective run from the exact promoted commit, with fresh documentation,
alignment, promotion and UAT. The removed integration checkout is never reopened,
and the promoted checkout is never edited for a late documentation correction.

`sdlc-classify-failure` is the routing mechanism for failed phases rather than
a normal happy-path phase. Proven mechanical causes take the shortest route to
their owning phase. Ambiguous, persistent, intermittent, or cross-boundary
failures route conditionally to `troubleshoot`; its structured diagnosis always
returns through classification before a repair owner is selected.
`troubleshoot` is therefore required runtime support but is absent from the
golden phase sequence. Missing decisive evidence, competing hypotheses,
policy/permission/human decisions, and exhausted budgets stop instead of
guessing.

## Workflow Verification

`sdlc-workflow-test` is the external verification skill for this workflow. It is
not an SDLC phase despite its requested `sdlc-` prefix. Use it to verify the
workflow against this design, inspect required phase-skill discovery, check
hook configuration, run disposable PreToolUse and Stop hook fixture tests, and
write a verification report to `~/.codex/sdlc-verification/report.md`. Its
no-flag behavior remains the lightweight verifier. Explicit `--create-live-test`,
`--create-live-test --keep`, `--resume`, and `--destroy` select a separately owned real
three-tier profile; they do not change the public `$sdlc-start` workflow
interface.

### Verification principles

Deterministic fixtures preserve the seeded source package and restore temporary
owner mocks, including cleanup callbacks, before subsequent real-Git checks.

The design document is the workflow contract. The verifier must compare source
and installed SDLC skills, hook configuration and payload parity, disposable
run state, deterministic capability results, and validated private live
evidence back to this document instead of relying on conversation memory or
stale prior reports.

The verifier must remain safe and idempotent:

- use a disposable verification project only
- keep private verification state out of committed repositories
- avoid changing installed skills, hooks, hook trust, or agent configuration
- avoid pushing, opening real PRs, merging, publishing, or touching production
  resources
- route the disposable golden-path run through the normal SDLC phase skills
  instead of creating a workflow CLI
- for live three-tier cleanup, resolve targets from an exact private lifecycle
  inventory and two ownership labels, never from a name prefix

The verifier writes only verification-owned state under:

```text
~/.codex/sdlc-verification/
```

That root must be a dedicated non-symlinked directory outside the source
repository. The canonical root may be adopted in place; a custom root must be
new or already carry the verifier's private ownership marker. The verifier
must reject broad or unowned roots before chmod or writes. Its disposable Git
repository must carry the exact public fixture marker and exactly one
verifier-owned local bare `origin`, bound by a private ownership receipt;
obsolete flat fixtures are rejected and preserved without conversion.

### Quick preflight test

Use the quick preflight when the SDLC skills, hook source, hook configuration,
or this design document changed and you need a safe readiness check:

```text
$sdlc-workflow-test Verify the Agentic SDLC workflow against docs/agentic-sdlc-design.md and write a safe report.
```

The skill runs the deterministic helper from the skills repository:

```bash
python3 sdlc-workflow-test/scripts/verify_agentic_sdlc.py
```

The preflight must verify and record:

- global required phase-skill folders, `SKILL.md` front matter, and explicit-only
  `agents/openai.yaml` invocation policy
- `sdlc-auto-steering` and `sdlc-update-documents` discovery, metadata, and
  placement in the workflow contract
- `sdlc-prepare-execution` discovery, task-graph/state-schema contract, and
  deterministic scheduler plus real-Git lifecycle tests
- installed `align`, installed `worktree`, installed
  `nebius-grafana-query`, and conditional `troubleshoot` availability plus
  source-installed parity for every required SDLC skill, all four runtime
  support skills, and
  `sdlc-workflow-test`
- named regression capabilities for direct intake/objective revisions/explicit continuation/
  lifecycle, owner-issued full-spec validation receipts; execution
  scope, sessions, `task-recover`, resource-free
  `replan-future`, secret gates, and sequential fallback; Implement
  interoperability; and objective-bound steering continuation
- deterministic failure-event, diagnosis, repair-control, design-admission,
  corrective-plan, full task-definition digest, and Stop-hook route contracts
- the troubleshooting skill's link to its canonical workflow-handoff reference
  and the diagnostic authority rules in that reference
- a composed real-Git test that selects a nested folder in a managed outer
  worktree, runs the current execution-basis contract through promotion, proves the v5 outer
  lease blocks outer integration, releases after final evidence, integrates
  the child locally, and records exact source proof
- duplicate SDLC skill-name detection
- optional PreToolUse and Stop registration; absence is WARN/PARTIAL, while
  malformed configuration, a non-canonical configured entrypoint, source/
  payload mismatch, or unsafe behavior is FAIL
- preservation of non-SDLC hook boundaries such as `SessionStart` and
  global-context `UserPromptSubmit` behavior plus the capture-only,
  absence of retired prompt capture registrations
- PreToolUse allow and deny fixture cases
- registered integration/worker worktree detection, identity-drift denial, and
  exact action-scoped execution authorization
- Stop terminal cases: no active run, complete, paused, blocked, human input,
  max iteration, retry budget, no progress, and merge without explicit request
- Stop continuation cases through `sdlc-start`
- disposable-project creation and private-state staging checks
- private `verification-context.json` creation for the exact nested selected
  project and optional `agentic-sdlc/verification-live-results-v3` ingestion;
  the preserved context owns the baseline identity, and committed changes must
  remain inside the selected project without private SDLC state
- private `0700` verification-root permissions and ownership, a marked
  disposable Git root with one owned local bare origin, rejection of obsolete
  flat fixtures without conversion, fail-closed preservation of unknown content, and timeout-to-FAIL
  reporting
- report generation at `~/.codex/sdlc-verification/report.md`

A successful quick preflight may still return `PARTIAL` when the full
agent-driven golden path has not been completed. That status is expected until
the disposable workflow run, idempotency run, change-request run, failure-loop
run, and steering checks have evidence.

Dedicated deterministic capabilities require document obligation coverage,
exact portable source admission, phase/slice ordering, immutable delivered
slices, current completion evidence, 2,100-task graphs, indexed handoffs and
the configurable retained-worker-worktree budget. Missing tests fail; skipped tests remain
partial. Shared semantic and delivery owners participate in installed parity.
The [phase-planning contract](../worktree/references/phase-planning.md) preserves
supplied milestones or derives missing ones from outcomes and dependencies.
Source-bundle-v2 freezes reviewed provenance and exact phase definitions;
early null planning cannot admit a program. Supplied and derived multi-slice
fixtures reject drift, contradictions and missing future obligations. These
tests qualify deterministic admission, not autonomous planning quality.
Dispatch and task-wave suites run once, outside the execution aggregate.
Current live profiles do not qualify native multi-slice document delivery or
real remote merging; those boundaries remain explicit in every report.

The verifier may ingest an optional private manifest with
`--live-evidence PATH`, defaulting to
`~/.codex/sdlc-verification/live-results.json`. It validates the verification
identity, exact selected-project path, clean baseline/final Git ancestry, seven
named live lanes, lane-specific private evidence under `evidence/<lane>/`, a
real selected-scope golden-path commit, every committed path across the full
baseline-to-final history, and schema shape. It rejects symlink redirects,
invalid UTF-8, an unchanged synthetic golden path, transient private or
out-of-scope commits that disappear from the final tree, and report paths
outside the private verification root. It never reads evidence bodies into the
report and never turns missing live execution into synthetic PASS.
`--live-evidence` is the sole public evidence input. A three-tier profile uses
its source identity to resolve the owned active lifecycle and canonical result
under the verification root. That source must byte-match collected evidence
and pass the existing phase, layer, Git, GUI, correlation and restart checks.
Aggregate and lifecycle identities and Git histories are independent. Validate
before cleanup; a sanitized report cannot replace removed canonical evidence.
The retired `--create` and `--three-tier-results` flags have no aliases.

### Full workflow test

Use the full workflow test before treating the Agentic SDLC system as validated
end to end. It must run only in the disposable verification project created
under `~/.codex/sdlc-verification/disposable-project/`.

The golden-path feature is intentionally small:

```text
Create a Python validator for a Nebius-style resource name:
- lowercase letters, numbers, and hyphens only
- starts with a letter
- 3 to 32 characters
- structured validation errors
- tests and evaluation evidence
```

Run the normal SDLC phase skills through the disposable project. Do not add a
new workflow CLI and do not let hooks orchestrate phases.

Required happy-path evidence:

- `sdlc-start` creates or resumes private local run state and recommends one
  next skill. Accept the normalized objective through the public interface before
  invoking coordinator-only phases.
- `sdlc-create-requirements`, routed as the shared owner's requirements
  authoring adapter, creates committed requirements with stable `REQ-*` IDs.
- `sdlc-gather-context` records a compact context pack, including layer and
  boundary facts when the feature may span a vertical slice.
- `sdlc-create-design`, routed as the shared owner's design authoring adapter,
  creates committed design with stable `FEAT-*` IDs.
- `sdlc-auto-steering` records active-run steering, classifies mid-run prompts,
  and derives compact reminders without changing product-truth docs.
- `sdlc-create-plan` writes a private locked task graph with dependencies,
  write claims, conflict domains, validation, done, and stop conditions.
- `sdlc-prepare-execution` recomputes waves and prepares the persistent private
  integration branch/worktree from the exact clean project base.
- `sdlc-tdd` records test intent in the integration worktree before
  implementation, including planned
  slice contracts and cross-layer validation targets when present.
- `sdlc-implement-plan` uses one fresh agent, branch, and worktree per safe task,
  preserves coordinator-created task commits, creates ordered merge commits, runs combined
  evidence, and non-force-cleans worker resources.
- `sdlc-validate-codes`, `sdlc-unit-tests`, and `sdlc-evaluate` record passing
  evidence or route failures for classification, including slice boundary
  checks, slice coverage, and end-to-end slice observation when the locked plan
  defines one.
- `sdlc-update-documents` updates README, changelog, examples, or usage docs
  when implemented behavior requires it and records documentation evidence.
  Multi-layer behavior docs are backed by evaluated slice evidence.
- general `align` confirms requirements, design, plan, implementation,
  documentation, slice evidence, and other evidence agree.
- `sdlc-commit` seals final integration changes, verifies all evidence and the
  recorded remote-default identity, removes clean reachable worker resources,
  and fast-forwards the unchanged project promotion branch to the exact
  integration tip under the common-Git-directory lock. It then removes the
  clean integration worktree and deletes its ref at the exact promoted SHA.
- `sdlc-uat-tests` records product-level UAT evidence after the current slice is
  promoted, covering all its mandatory and inherited regression obligations.
- private SDLC state, plans, screenshots, transcripts, and evidence stay out
  of the disposable project Git index.

After the happy path, verify these recovery behaviors:

- rerun with no product change and confirm no duplicate requirements, design
  features, plans, tests, commits, or evidence
- continue the unchanged accepted objective and confirm the same run and
  revision resume; accept a new objective after completion and confirm a new run
  retains earlier evidence, while unchanged continuation returns `ALREADY_COMPLETE`
- apply the change request `Allow underscores when explicitly configured` and
  confirm stable IDs, a new plan version only when needed, scoped code and test
  changes, refreshed evidence, and a new local feature commit
- inject one controlled validation, test, bad-test, design, spec-gap, or
  environment failure at a time; prove known mechanical causes bypass
  troubleshooting, an ambiguous cause enters `troubleshoot` once and returns
  its diagnosis to classification, incomplete diagnosis and budgets stop, and
  a localized post-wave repair re-enters through corrective plan/waves before
  the original oracle and invalidated gates rerun
- add `Pause after the current feature. Do not create a PR.` as bound
  objective steering, explicitly continue, and confirm `sdlc-start` and Stop continuation honor it
- accept requirements, design, and docs changes as objective revisions in turn,
  then confirm `sdlc-auto-steering` records each immutable revision and routes product-truth
  changes to the owning skill before implementation treats them as true
- confirm clearing steering allows resume
- run GUI or TUI checks only against harmless local disposable targets; both
  are required when claiming the exact 20-skill verification matrix passed

The full workflow test must not call `create-pr`, `review-pr`, or
`sdlc-merge-pr` against a real remote. Merge remains outside verification
unless the user explicitly requests a separate merge exercise.

### Real three-tier application test

The real-life profile is opt-in and separate from the preceding lightweight
fixture:

```text
$sdlc-workflow-test --create-live-test
$sdlc-workflow-test --create-live-test --keep
$sdlc-workflow-test --resume
$sdlc-workflow-test --destroy
```

`--keep` is valid only with `--create-live-test`; create, resume, and destroy are mutually
exclusive. `--resume` revalidates and continues the one exactly owned retained
failed or partial run; it does not create or replace a lifecycle. There is one
active three-tier application per verification root.
Every create first destroys the previous active exactly owned environment and
then creates a fresh lifecycle. If project safety, resource ownership, or
cleanup cannot be proven, replacement stops without starting another stack.
Cleanup covers both recorded IDs and resources discovered through the exact
verification-ID and Compose-project labels, including an interrupted run that
created Docker resources before persisting its inventory.
Every subsequent private lifecycle mutation and every Docker Compose action
must carry the immutable verification ID returned by prepare. The helper holds
the lifecycle lock through each Compose action, fixes the Compose project and
project directory, and rejects stale generations before mutation.
Repeated standalone destroy returns `ALREADY_DESTROYED`.

The owned Compose action list is `build`, `exec`, `port`, `ps`, `restart`,
`start`, `stop`, and `up`. Worker teardown stops both services with `stop web db`
before lease release and retains the database volume. Final deletion belongs to
the lifecycle cleanup owner. Existing logs may be observed through exact-owned,
read-only Docker inspection with sensitive output screened; `run-compose logs`
and `run-compose down` are unsupported. Outer observers retain named predicates,
sanitized values and source locations before cleanup changes state. Missing
diagnostic evidence remains a blocked gap and grants no product repair or retry.

Create first runs the unchanged deterministic preflight. It then prepares one
owned project and uses only `$sdlc-start <rendered fixture objective>` to build a task-board
application through the normal phase skills. The logical tiers are a browser
GUI, Django/Gunicorn web/API server, and PostgreSQL database. Exactly two Docker
Compose containers run the web and database services. Docker assigns the web
host port and binds it to loopback only; PostgreSQL is never host-published.
Registration, deployment and restart share observed-binding validation for one
IPv4 or IPv6 loopback publication, without assuming the application's internal
port. Literal endpoint addresses must match the observed address family.
Build-time downloads are limited to the fixed public base images and pinned
public Python packages from PyPI and the pinned verifier Playwright packages
from npm, including transitive dependencies. Application
behavior depends only on the local runtime after the build.
The independent public Implement companion shares the isolated native home and
declares its launch choice before intake: use available native agent tools for
the single fresh assignment-only worker, consuming the same admitted envelope
and support directories. Sequential CLI dispatch is only a supported-host
fallback when native tools are unavailable; one ready task does not select it.
Neither path changes sandbox or approval controls, and a failed launch cannot
be retried without the owning workflow's recovery admission.
The lifecycle freezes a pinned independent Playwright Test oracle at preparation.
Its completion action clicks once and uses a bounded locator assertion for the
saved checked state, including asynchronous confirmation and DOM replacement.
The shared helper is part of the frozen payload; incomplete older bundles are
rejected. Independent API/database confirmation and filter checks remain required.
Four owned headless Chrome stages prove capability discovery, evaluation, UAT
before restart and UAT after restart. Each starts a fresh process/context and
records assertions, screenshot/trace hashes, actual browser version, exact
Git target, timestamps and cleanup. Native desktop capture, foreground windows,
monitor selection and screen unlock are not web acceptance prerequisites.
Optional headless isolated Playwright MCP exploration remains separate.
Owned clean Compose builds bind the checkout SHA to the immutable web image.
Browser stages recheck that the running container uses that image without web
mounts and that recorded endpoints resolve to its owned loopback binding.
Before direct intake, a deterministic renderer fills the verifier-owned objective
artifact without workflow identity or frontmatter. Fixed public base-image
pulls use an owned empty Docker CLI config only for those bounded pulls, never
for Compose. Runtime recording requires explicit web/database container roles
and verifies their canonical Compose service labels.

PASS requires semantic evidence for every phase, the clean promoted Git SHA,
unit/API/database/migration/vertical/GUI tests, all three layers, local
deployment, and headless Playwright Test GUI UAT. The frozen DOM/API/database
contract rejects blank input, creates a unique task, refreshes, completes and
filters it. The outer lifecycle owner independently correlates API and database
records at checkpoints; it alone restarts Compose, retains the original volume,
rediscovers the loopback port, and records the restart before a fresh browser
proves persistence of the same completed task. Fixture resets before evaluation
and UAT are separate from the product journey; no reset is allowed between UAT
stages. Product TDD tests never import or pre-satisfy the independent verifier.
The restart owner refreshes endpoints before checking deployment identity,
then publishes them with the restart receipt only after ownership, image and
port-isolation validation. Another attempt clears prior restart proof first.
Every owned startup explicitly uses
`up --force-recreate --detach --wait web db`, after a separate `build web`.
The helper requires each flag and both service names exactly once, permitting
order variation after `up`, and rejects other startup shapes before target
resolution or Docker dispatch. It never injects flags or uses combined
`up --build`. Both containers are recreated with the same named volume so
service aliases, Compose file and dependency labels match current source.
The UAT restart action retains its separate receipt and persistence boundary.
Conditional troubleshooting returns diagnosis evidence to the classifier;
it does not create a canonical `troubleshoot` phase receipt.

The verifier owns runtime discovery and immutable named diagnostics through
[the runtime inventory contract](../sdlc-workflow-test/references/runtime-inventory.md).
Worker observations consume assignment leases but never certify acceptance;
canonical inventory binds a clean target and matching build. Cleanup retains
safe predicate summaries and digests; earlier failures remain immutable.

Lifecycle state uses `agentic-sdlc/three-tier-lifecycle-v10`; semantic evidence
uses `agentic-sdlc/three-tier-results-v5` and phase receipts use
`agentic-sdlc/phase-result-v6` bound to the objective and execution basis.
Phased trials freeze supplied or unphased sources and require the native
coordinator to admit a complete program. Local-promoted slices retain the same
automatic outer until all slice completions and phase exits pass. Observations
are scoped to objective revision and execution, with startup observed once.
Historical checks of an unfinished slice retain the target owner's named
read-only classifier or TDD observation purpose at unsealed checkpoints.
The final program evidence independently verifies a quiescent native interruption,
public continuation and accepted refinement of remaining slices; every earlier
completed slice stays immutable. See
[native phased qualification](../sdlc-workflow-test/references/phased-live-qualification.md).
Phase input files live at `<run-root>/evidence/phases/<phase>.json`; only the
recorder creates immutable attempt archives. Its help and rejected-path errors
name this input boundary. Ordered digest-bound browser stage receipts
replace native readiness booleans. A failed attempt remains failed even after
recovery; earlier native failures are never migrated into passing evidence.
Canonical acceptance validation records also preserve any FAIL permanently;
an identical replay is idempotent, while a changed result or summary is rejected.
Pre-publication lint, expected TDD failures and worker development checks stay
in ordinary phase evidence and counted repair history. They are not canonical
acceptance records. An already recorded acceptance FAIL requires a fresh trial,
including when it was recorded by mistake.
Initial phase admission requires current identity. Failure receipts use the
authoritative checkpoint and actual preparation state: unprepared
classification uses the source checkout and no execution basis; prepared
classification uses the validated basis and integration checkout. Selecting a
feature or locking its plan does not establish preparation. Execution, basis or
worktree intent requires strict target validation, and missing previously observed
execution is rejected. Invalid or partial prepared identity never falls back to
an unprepared receipt.
An immutable classifier receipt admitted before the first successful execution
phase retains its original null basis after preparation. Historical validation
requires that later execution observation, current valid target, unchanged
objective and archive digest, and valid Git ancestry. Reordered or missing
history cannot authorize this case; new receipts retain current-basis checks.
Historical phase ingestion
preserves the admitted immutable basis across hash-linked owner specification
settlement only when every intervening effect is empty and the objective,
locked plan, execution identities and Git ancestry remain valid. Material or
unlinked changes cannot reuse those phase results.
Every stage closes its owned browser, including `--keep`. Keep retains the
application, database and evidence; resume starts a fresh browser. Default
cleanup removes only the exactly owned runtime and retains sanitized history.
PID/profile ambiguity fails closed before Docker deletion.

Laptops must remain awake with the agent and Docker running. Locked-screen
certification requires an independently observed lock interval and actual agent
launch of a new stage plus evidence collection before unlock. Headless browser
success alone does not establish agent continuation or MCP session behavior.

Standalone destroy validates the root, lifecycle, exact browser process/profile
identity, paths, verification ID, Compose project, and both labels on every
present Docker alias. It canonicalizes and deduplicates resource identities,
preserves cumulative retry results, and never removes Docker, shared/base
images, unrelated resources, or an existing browser instance.

### Report interpretation

The report status means:

- `PASS`: all required deterministic capabilities, the seven live lanes, and
  the exact 20-skill matrix passed. GUI and TUI evidence is required for an
  all-skill PASS; unavailable harnesses keep the result PARTIAL rather than
  creating synthetic `NOT APPLICABLE` success.
- `PARTIAL`: no required check failed, but optional hook registration or one or
  more live lanes are missing or partial.
- `FAIL`: any required deterministic check, configured hook safety/parity
  check, supplied live lane, or live-evidence integrity check failed.

For the opt-in three-tier profile, missing Docker/headless browser capacity
before a live attempt is PARTIAL, while any attempted required assertion
failure is FAIL. Three-tier PASS additionally requires semantic results and a
final lifecycle of `KEPT` by explicit request or fully `DESTROYED`.

`PARTIAL` is not a production-readiness result. It means the workflow is safe
enough to continue disposable verification, not that it is proven for real
project use.

### Fix and rerun policy

When verification finds a gap, fix the source of truth at the narrowest
responsible layer:

- update this design document when the contract is unclear, incomplete, or
  contradictory
- update the relevant `sdlc-*` skill when the phase contract is wrong
- update `sdlc-start/assets/hooks/` when the guardrail source is wrong
- sync installed hooks only through the approved hook installer flow after
  source fixes are reviewed
- rerun `$sdlc-workflow-test` after every fix

Do not update the report to hide a real failure. The report is evidence, not
the contract.

## Skill Responsibilities

### `sdlc-create-requirements`

Acts as the routed Agentic SDLC requirements-authoring adapter to
`maintain-project-specs`. It converts user intent, tickets, issues, Slack
threads, Confluence pages, GitHub context, or approved change requests into
durable managed requirement records in `docs/requirements.md`, preserves
stable `REQ-*` IDs, records acceptance
and negative criteria, records optional Live Experiment Environment details for
safe later evaluation, and marks unclear items as open questions instead of
guessing.

### `sdlc-start`

Owns direct objective acceptance and `$sdlc-start continue [project-folder]`.
Normalize root intent, bind the native session explicitly, and consume the current
unambiguous plan on bare entry. Read canonical specs, project-instruction decisions,
active state, feature queue, fingerprints, checkpoint, steering and evidence.
Intake registers the objective and binding without phase checkpoints. Before
checkpoint reads, observation or routing, the bound coordinator initializes a
verified fresh run at `sdlc-start`/`running` through the canonical checkpoint write
order. Existing or partial history follows reconciliation, preserving counters
and evidence. Intake helpers, hooks and verifier observers never perform that
phase transition; an active pointer alone is not initialized phase state.
First initialization admits intake-owned committed input declarations only after
validating their current manifest, immutable archive and captured source commit.
It preserves valid declaration history and rejects orphaned, changed or unsafe
records without publishing partial phase state.
Select the highest-priority incomplete feature whose dependencies are satisfied;
route material steering through `sdlc-auto-steering` and preserve its fence until
settlement. Return exactly one next recommended skill with a durable checkpoint.
Route `plan_locked` to preparation, all prepared phases to the integration
checkout, and UAT only after exact promotion. Retain existing Git prerequisites;
repository bootstrapping is outside this workflow.

### `sdlc-gather-context`

Builds a compact context pack for one `REQ-*` or `FEAT-*`. It gathers official
local project contracts and code/tests first, then bounded research of
unresolved official vendor facts. For serial multi-layer features, it also records layer owners, API or
command contracts, persistence expectations, fixtures, integration seams, and
gaps that affect the vertical slice. The context pack records sources,
constraints, unresolved risks, and design implications without dumping raw
pages, threads, or logs.

### `sdlc-create-design`

Acts as the routed Agentic SDLC design-authoring adapter to
`maintain-project-specs`. It converts requirements and gathered context into
managed feature records in `docs/design.md`, maps stable `REQ-*` blocks to
stable `FEAT-*` blocks, defines architecture,
boundaries, vertical end-to-end feature flow, layer map, data flow, control
flow, state, error handling, security, observability, validation, tests,
evaluation, rollback, and done criteria.

Before paired publication, the adapter writes descriptive Markdown source links
and runs the selected project's Markdown check on the complete design candidate.
Private candidate paths use the project's explicit settings; absent a configured
check, use the adapter's private Markdown checker. It runs `markdownlint` in
the project context with in-memory MD013 exceptions only for current-schema
machine markers, leaving candidate bytes, prose and citation checks unchanged.
Reports bind the candidate digest and original diagnostic lines, omitting source
excerpts. Preserve existing template exceptions without automatic fixes,
configuration fallback or ad hoc suppressions. Failed or unavailable checks return to normal
classification before publication or readiness; semantic pair validation and
counted repair authority remain unchanged.

Failure-driven redesign has an additional admission gate. The accepted
requirements and evaluator/environment must be valid, the failure must
reproduce at the recorded integration commit, and `proven` or
`high_confidence` evidence must name the violated design decision, boundary, or
invariant. It must also show why a localized implementation, test, evaluator,
environment, or plan repair cannot satisfy the requirement and identify the
affected `FEAT-*` closure, invalidations, estimated work, and rollback path.
Only architecture topology, component/service responsibility, public
API/CLI/config/integration contracts, data ownership/lifecycle, migration,
security/trust boundaries, or cross-component workflow changes qualify.
Difficult work inside one existing private boundary does not.

Internal reconsideration may proceed automatically only when requirements,
public contracts, data lifecycle, security, permissions, deployment scope, and
external behavior remain unchanged. Broader redesign requires durable human
approval. Reaffirming the design returns evidence to classification without a
new fingerprint or loop; an admitted design change preserves stable feature
IDs, records the decision/change log and new fingerprint, and requires plan
vN+1.

### `project-agent-instructions`

This is a separate, explicitly invoked mutation workflow, not an Agentic SDLC
phase or prerequisite. Agentic SDLC may read its already-effective output and
advisory status, but never waits for it, runs it automatically, or treats a
reload as a completion gate. When explicitly invoked, it inspects the exact
selected project, layered effective Codex
config, global conflict context, ancestor project instructions, active source,
ownership receipt, recovery artifacts, and relevant tracked evidence. A new
file is justified only by durable, project-specific, actionable rules.

Ignored target paths and untracked or ignored human project-instruction sources
fail discovery. For nonempty effective `project_root_markers`, the nearest
matching directory from the selected project through the enclosing Git root is
the instruction discovery root while the selected project remains the receipt,
evidence, and target scope. An empty marker list disables parent traversal at
the selected project directory.

Plain-language intent that existing users depend on safe future code or
interface changes is explicit compatibility intent without requiring a magic
keyword. Unless active same-directory project instructions already provide the
equivalent contract, render rules that protect supported public APIs/imports,
CLI behavior, configuration, persisted formats, and upgrade paths; breaking a
supported surface requires explicit approval, migration or deprecation
planning, and regression coverage while private internals retain one canonical
path. Personal global defaults are never copied or allowed to suppress the
project rule.

The deterministic helper renders structured rules and records a private v3
manifest, decision, ownership receipt, and final state. It creates exclusively,
attaches while preserving human prefix bytes, refreshes exact receipted bytes,
adopts or retires only with exact-digest approval, and treats v1 or v2 as a
manual-resolution blocker. Human-owned or edited files, same-directory
`AGENTS.override.md`, and configured fallbacks are never overwritten. A
surviving lock/backup blocks every transition. Created, attached, refreshed, or
retired output requires a fresh session and re-verification before the
coordinator continues.

### `sdlc-auto-steering`

Coordinator-owned readiness binds accepted objective, canonical specs, applicable
feature context, plan/sidecars and decision evidence before planning, preparation
and new dispatch. Its deterministic input projection excludes checkpoints,
timestamps and steering outputs. Missing/stale readiness returns pending owning
work without charging a repair. Hooks guard; the verifier only observes.
The readiness command's working directory comes from the authorized run's selected
project, preserving the same owned Git scope as the coordinator's invocation.
Immediate scalar clock fields on recognized owner JSON records and Markdown
frontmatter `created_at`/`updated_at` are excluded. Nested schema fields, examples,
unknown JSON records and substantive dates remain bound; a field name alone does
not make decision content volatile.

Refreshes private runtime steering for the active run. It records every accepted
accepted objective revision in `STEERING.md`, linked by objective ID, revision, digest,
and snapshot, with only a compact redacted summary and never raw prompt text,
keeps `steering/auto-steering.json` as the machine-readable disposition state,
and derives compact reminders from requirements, design, project instructions,
context, locked plan, fingerprints, steering, and recent evidence. It
classifies entries with exact disposition values such as `runtime-only`,
`requirements-change`, `design-change`,
`project-agent-instructions-change`, `docs-update`, `resolved`, `superseded`,
`rejected`, or `needs-human`. It does not choose the next phase directly and
does not edit committed project-truth docs.

### `sdlc-create-plan`

Each locked plan also has a mandatory `.acceptance.json` sidecar covering every
task's applicable checks, justified N/A criteria and deferred prerequisites.
The execution basis freezes that policy before dispatch. The shared task
acceptance owner records checks before worker success and verifies the tested
Git tree at task completion and admission.

Creates a private, locked execution plan for exactly one ready feature. Plans
live under the local run directory, not in the repository. The lock marker
appends `.lock` to the complete filename: `FEAT-001.plan.v1.md.lock` beside
`FEAT-001.plan.v1.md`. Existing locked
plans are never edited in place; changed design or context creates a new plan
version. For serial multi-layer features, the plan preserves the end-to-end
slice and expresses implementation as stable `TASK-*` records. Dependencies,
write claims, and conflict domains define which tasks can safely share a wave.
After completed waves, a proven localized defect creates only adjacent,
immutable corrective plan vN+1. It preserves every existing task definition
and completed-task digest, binds the exact diagnosis and original regression
oracle, and appends contiguous corrective tasks and dependency waves. If that
history cannot be preserved, the workflow stops for human direction.

Context and planning bind each prerequisite to its consuming task or acceptance
boundary. When the frozen contract separates deterministic work from later
integration, earlier tasks can proceed with complete pinned inputs, interfaces
and oracles while the later target or built artifacts remain unavailable.
Outputs that implementation must produce are distinct from its required inputs.
Every mandatory integration task and full-slice acceptance check remains gated;
partial task success does not complete the slice.

Final three-tier certification retains the original admitted TDD receipt after
clean promotion only when exact locked plan bytes, completed replan records,
unchanged completed task definitions and assignments, and the original TDD seal
prove appended corrective lineage. Objective and execution identity stay fixed;
specification succession must remain non-material. New phase submissions and
later acceptance evidence still require the current basis. Missing or ambiguous
lineage fails closed and never licenses rewriting historical receipts.

A proven active-task test defect uses the shared typed revision owner after
native writer termination, validator quiescence and runtime lease release. The
classifier's counted localized dispatch binds the exact specs, plan, basis and
integration tip. Preparation retains the unmerged failed wave and freezes exact
existing tracked test/fixture files; TDD reviews their corrected bytes against
unchanged acceptance criteria. Canonical specs, project instructions and frozen
independent acceptance harnesses are excluded. The execution owner rejects
unrelated dirt before root staging and journals the exact commit for safe replay.
Original TDD sealing remains immutable. Ordinary future replanning preserves
allocated task history and creates a fresh replacement graph and basis; repeat
preparation/TDD observations and every invalidated downstream gate before
acceptance. Do not reopen initial TDD sealing. These replacement tasks may leave
diagnosis and regression-oracle fields unset: their original scoped acceptance
checks remain mandatory, while counted repair owners retain the complete incident
oracle and downstream invalidations. A task with an explicit regression oracle
must prove that whole oracle at its own result commit; do not attach sibling or
final-gate obligations to an independent leaf. Strict post-evaluation corrective
contracts remain unchanged. This active unmerged-wave transition cannot rewrite
integrated or promoted history.

For a test-only revision with no helper adoption, quiescence is scoped to the
target execution when the existing inventory authenticates independent peer
work. Frozen write claims and conflict domains, distinct registered checkouts
and branches, current basis and ownership epoch, and assignment-bound evaluator
and runtime ownership must prove that separation. Preparation, authoring,
sealing and exact replay apply the same proof. Shared or ambiguous effects and
helper adoption retain the global barrier. A crash after target retirement may
reconcile only that target's exact proof-bound residual reservations; it cannot
discard a peer allocation or treat an unauthenticated absence as termination.

After a test revision is sealed and normally replanned against a fresh basis,
candidate archival and retirement use the same positive isolation proof. This
also covers completed helper adoption: no helper change occurs during archival.
Assigned or running independent peers retain their checkouts, refs and resources.
Partial replay recognizes an absent target only through its existing verified
archive evidence and retains its logical path/ref claims for overlap checks.
Unknown or shared ownership and non-test revisions retain global quiescence.

The same corrective route covers an integrated wave whose combined checks
failed before completion. Classifier lifecycle `integrated_wave` binds that
exact commit. After proven diagnosis and counted dispatch, `wave-fail` retires
clean reachable worker resources and retains permanent failed-wave evidence.
Only matching corrective tasks may cross an unresolved failed predecessor.
Successful combined revalidation records a separate resolution bound to the
original failure, immutable dispatch, task oracle proofs and integration
ancestry. Failure history remains visible; sealing rejects unresolved or
tampered resolution evidence. Complete the dispatch after wave completion,
then run the deterministic invalidated-gate sequence.

Integrated plan-command defects use the same retirement and correction owners
with a proven `plan_defect` diagnosis. Preserve the exact failed producer
receipt and original validation plan. A private, digest-bound review permits
only corrected combined-check argv while preserving check identities, bounds,
environment keys, prior task checks and accepted criteria. Recheck the review
at corrective dispatch and resolution. Append corrective tasks before untouched
future work; command-only repair may return independently validated no-change
without a cosmetic commit. Validation commands always start at the Git root,
so nested projects select their directory explicitly.

Terminal cancellation retains quiescent unresolved integration and its exact
wave bytes in the resource inventory. It does not change wave status or basis,
remove recovery resources, or certify failed validation. Nonterminal replanning
continues to reject unresolved integration journals.

### `sdlc-prepare-execution`

Runs after plan lock and before TDD. It requires a clean project checkout. A
named non-default branch is reused; a checkout on the verified symbolic
`origin` default is switched to a deterministic `feature/sdlc-*` promotion
branch in unmanaged mode. A managed child instead retains its exact local
branch and `HEAD` without fetching or resolving a remote default. It validates
the locked task graph and prepares or resumes the feature
integration branch/worktree at the exact project base SHA. The exact folder
selected at objective acceptance is enforced as the claim, worker-cwd, and
changed-path boundary even in a monorepo. It records current execution-basis private
execution state, supports confirmed interrupted-worker transfer and
confirmed-stopped prestart requeue by exact dispatch compare-and-swap,
resource-free future-wave replanning, and acquires an `agentic-sdlc` v5 lease
when nested in an ordinary managed outer worktree. An obsolete Implement
lane is rejected without state conversion or deletion.

`replan-future` serializes the transition, compares full canonical definitions
and definition digests for every resource-owning wave, and replaces only
resource-free planned future waves.

### `sdlc-tdd`

Defines success before implementation. It writes or maps tests from
requirements, feature design, the locked plan, and any planned end-to-end slice,
inside the registered integration worktree, then records expected red or
already-green evidence. When a slice is present,
tests cover the smallest useful layer contracts or cross-layer validation
target that would fail if planned behavior is missing. It does not implement
production behavior or weaken acceptance criteria.

### `sdlc-implement-plan`

Coordinates each indexed slice's dependency waves while independent slices
proceed under the shared run limits and conflict claims. It seals each TDD base,
creates immutable task assignments, and dispatches one fresh task agent per
safe task with its own branch and private worktree. In factory mode, observe
the fresh idle native session's identity, explicit command cwd support and
support-path permissions before arming its exact assignment. Deliver the
canonical launch envelope to that session; its claim precedes product effects.
A sequential CLI fallback cannot substitute for this factory identity binding.
The shared progress-aware policy binds assignment v4 and launch v4 to direct
30-second heartbeat targets. A 240-second observation gap, 300-second startup
review or 3600-second progress review triggers diagnosis without expiring healthy
work. Read-only duration and SDLC iteration/unchanged-state checkpoints likewise
never prove failure. Retain unknown-health ownership until reconciliation;
prestart mutation, scope violations, cancellation, confirmed native failure and
resource safety remain enforceable. Confirmed-failure repair budgets are unchanged.
Authenticated native-capacity observations use their own short serialization
boundary, so a long lifecycle admission cannot prevent a fresh observation.
Observations grant no launch authority; admission still checks current ownership,
claims, native capacity and host resources. Worker startup, recovery claims,
heartbeats and task acceptance wait only for lock acquisition, then revalidate
current authority under the acquired lock. Interrupted acceptance retains its
evidence through the same acquisition owner. Native process interruption remains
effective while waiting; workflow authority is revalidated after acquisition.
Errors after acquisition propagate without replaying the transition or its effects.
When both acceptance trial slots are occupied, a distinct request waits outside
the lifecycle lock and rechecks current worker, session and assignment authority
before reserving a slot. This preserves the two-trial limit and executes checks
once. A duplicate active request for the same assignment still requires recovery.
Shared helper adoption uses an exact stopped cohort, retaining every task,
candidate, blocked result and repair charge. Adoption grants no recovery itself.
An independently classified peer can reuse qualified helper success only through
explicit operation-specific coverage and its own fresh-worker recovery. A shared
cause never turns another worker's acceptance into a pass. The
[stopped-cohort contract](../worktree/references/stopped-helper-cohorts.md) owns
the qualification and replay boundaries.
Mechanical baseline correction can retain the same allocated tasks through a
separate counted validation transaction. It requires stopped allocations, clean
indexes and uncommitted, unadmitted candidates, then advances only reviewed
baseline files while preserving candidate edits, task and criterion identities,
and current and suspended repair history. Immutable assignment and handoff
lineage records the change; each task still requires classified recovery and
fresh original acceptance. The
[baseline revision contract](../worktree/references/validation-revision.md) owns
its commit, fast-forward and interrupted-publication checks.
The [shared health contract](../worktree/references/execution-health.md) defines
bounded streaming, independently admitted deadlines, target reservations and exact
verifier inventory/concurrency. Old assignment fields are rejected, not migrated.
The native output schema uses supported provider keywords. Authoritative local
validation separately requires empty spec gaps for implemented or blocked results, nonempty
gaps for replan results, and unique typed requirement/design IDs. Unsupported
`allOf`/conditional and `uniqueItems` keywords are omitted from transport only;
acceptance is unchanged. Native failures retain the nonzero exit code and a fixed
schema-rejection diagnostic when recognized, without echoing native stderr.
Rejected structured results retain a fixed reason for the failed shape,
identity, status, content or spec-gap guard. Unknown field names and rejected
values are never reflected or persisted. Malformed typed fields fail with the
same `WORKER_FAILED` code. Workers return `blocked` for incomplete work or
validation caused by a non-specification failure, with honest evidence and no
invented gaps. After complete validation, the dispatcher returns exit 2 with
`WORKER_BLOCKED` and the validated `worker_result`, stopping later assignments.
Blocked evidence never enters the normal success list or `task-finish`, admission
or integration. The coordinator observes termination and owns diagnosis and
authorized routing; no automatic retry or budget extension is implied.
For zero-exit workers still in `PENDING_START`, bounded screened blocked/replan
output may appear only as `prestart_result` on `WORKER_FAILED`. Input and canonical
output are each capped at 64 KiB. Invalid or implemented output produces a fixed
reason without a payload; nonzero exit and terminal liveness failures retain
precedence. This diagnostic never grants a result receipt, completion, recovery
or replanning authority.
The common core enforces the same result contract for direct native dispatch.
Current blocked or replan receipts fence prepare/refill, arm and first start;
already running peers may drain. Recovery uses the same launch builder and
immutable authorization per task, attempt and current coordinator, preserving
prior receipts. Exact ingestion replay remains idempotent after finish, while
changed replay conflicts. Native launch and termination observations remain
separate from transport validation and test claims.
Native adapters use the existing `task-arm` or `authorize-recovery` CLI admission
before spawning. It verifies the selected home, registered project/run, current
coordinator and canonical assignment, then applies existing arm/recovery checks
before preparing required support storage. The common `worker-launch-v3` envelope
declares the project-state directory and, for runtime tasks or recovery, the shared
runtime lease directory in `support_write_roots`. Adapters verify effective
coverage, including existing inherited grants, while preserving sandbox, approval
and launch-mode policy. Before arming, verify fresh-context support and explicit
command cwd control. A spawn-level cwd setter is unnecessary when the execution
tool establishes the actual command cwd checked by startup and heartbeat owners.
Recheck every returned support path after admission and before spawning.
Worker prompts name that assigned scope, keep frozen validation's Git-root cwd
separate, and require scoped absolute product edits and applicable project instructions.
Missing spawn setters alone do not require sequential fallback. A pure
launch builder is not native admission; unavailable host support blocks launch.
These directory grants include sibling run state and other leases, so the shared
helpers retain assignment, ownership and resource guards as the finer boundary.
The sequential fallback owns a dedicated process group per worker
and terminates that group on every post-spawn failure. After confirmed stop, a
never-started untouched assignment may be requeued only with the exact dispatch
timestamp. Each task validates and reviews inside declared ownership. The
coordinator screens staged content and evidence for obvious secrets/private
endpoints, persists a digest-bound assignment/base/tree/message/evidence finish
intent, then produces one direct-child commit with normal Git hooks. Retry
adopts only the matching clean direct-child commit and exact result across
either persistence crash window. The
coordinator verifies results, merges in stable order with explicit merge
commits, runs combined evidence, and performs non-force worker cleanup before
advancing. A corrective assignment carries its exact diagnosis and original
regression oracle. After the bounded repair it runs that oracle first, then the
counterfactual or affected-boundary check, normal validation and
unit/integration tests, and every failed or invalidated evaluation criterion at
the new integration commit. Plan or design defects return through
classification instead of widening scope.

Both coordinators use the shared stop-before-repair worker boundary. An
unexpected failed check or blocking review finding returns preserved evidence
and a blocked result before any repair or rerun. Only negative outcomes declared
in immutable assignment validation before execution are expected feedback.
Required safe teardown and lease release remain allowed. The owning coordinator
classifies and authorizes recovery or replanning; workers cannot relabel failures
or erase them with a later successful check.

### `sdlc-validate-codes`

Checks whether the implementation can build, parse, lint, type-check, import,
validate configuration, and stay inside the locked plan and End-To-End Slice.
After those mechanical and boundary checks pass, it uses `code-review` in
review-only mode against the current feature diff, changed files, tests, locked
plan, and design context. It records validation and review evidence in the
local run state and classifies failures instead of treating missing tooling,
broken tooling, slice drift, or blocking review findings as success. This is
not PR readiness; `review-pr` remains the PR review and merge-readiness phase
after PR creation.

### `sdlc-unit-tests`

Runs behavior tests for the current feature, including unit, integration,
component, contract, regression, and mock-based tests when applicable. When the
locked plan defines an end-to-end slice, it records the tests that prove the
slice's cross-layer validation target or classifies the gap. It records test
evidence and classifies failures as implementation, test, environment, or
design defects.

### `sdlc-evaluate`

Observes product behavior against acceptance and negative criteria after
validation and tests pass. It chooses the correct route for the product shape:
`sdlc-gui-test`, `sdlc-tui-test`, API/service checks, performance checks, or
manual review. When a locked plan defines an end-to-end slice, it observes the
feature through that user-visible or system-visible flow; layer-isolated checks
alone are insufficient unless the plan says no slice applies. When
`docs/requirements.md` provides a confirmed safe Live Experiment Environment,
it may use that environment within the recorded allowed actions; missing,
unsafe, or unconfirmed live access is classified instead of guessed around.
Passing tests alone are not treated as evaluation.

On failure, evaluation emits `failure-event-v2` with the criterion/test ID,
expected and observed behavior, reproduction oracle, evidence digests, exact
integration commit, environment identity, and requirements/design/plan
fingerprints. It distinguishes an already-proven mechanical owner from a
diagnosis-required symptom; it does not speculate about implementation or
design.

Observability is eligible only for a predefined runtime operational criterion
such as release/canary behavior, performance, reliability, resilience,
capacity, or efficiency. Before Grafana readiness, one criterion must define
one exact measurement and Grafana-backed signal with non-Grafana provenance,
explicit authority, candidate and baseline/control attribution and absolute
windows, required coverage, and exact pass, fail, and inconclusive conditions.
Each provider call admits at most one grade-changing query; another query
requires an updated criterion ledger, and query budgets are ceilings rather
than batch targets. Missing signal provenance or criterion fit makes a required
criterion inconclusive with `SPEC_GAP` and causes zero Grafana calls.
Passive read-only production telemetry may pass or fail only that operational
criterion when those requirements are complete; otherwise the result is
inconclusive. It never authorizes a production workload or substitutes for
functional, semantic, end-to-end, or agent-trace evaluation. Offline skill
regression evals use frozen or mocked sanitized telemetry.

### `sdlc-update-documents`

Updates project-facing documentation after feature evaluation, resolved
documentation steering, UAT, or final run evidence. It may update README,
changelog, usage docs, examples, docs indexes, or generated docs that describe
implemented behavior. When documentation describes a multi-layer feature flow,
it uses evaluated end-to-end slice evidence rather than implementation intent
alone. It records documentation evidence under the private run directory as
`evidence/FEAT-*/documents.md` or `evidence/uat/documents.md`. It does not edit
`docs/requirements.md` or `docs/design.md`; spec, design, or missing slice
evidence routes back to the responsible phase.

Post-promotion documentation assessment is read-only. Necessary edits return
`DOCUMENTATION_DRIFT` through classification for a corrective run from the exact
promoted commit; fresh core gates and an honest optional UAT disposition precede publication.

### `sdlc-gui-test`

Controls and observes browser UI behavior when the evaluation plan requires
GUI evidence. It uses Computer Use when desktop/browser state is part of the
acceptance contract, otherwise headless Playwright Test for required web acceptance with optional
headless isolated Playwright MCP exploration, captures
screenshots or accessibility snapshots, and records pass/fail results against
acceptance criteria.

### `sdlc-tui-test`

Controls terminal, CLI wizard, or TUI behavior with transcript and exit-code
evidence. It validates prompts, inputs, outputs, side effects, and acceptance
criteria without storing credentials in transcripts.

### `sdlc-classify-failure`

Classifies failed phases before the loop retries. The deterministic helper
validates and deduplicates `failure-event-v2`, optional `diagnosis-v3`, and the
stable blocker identity; owns taxonomy routing, design admission, budget
enforcement, invalidations, and crash-safe intent/commit transitions; and
derives the human-readable failure log.
Its record timestamps use whole-second UTC `YYYY-MM-DDTHH:MM:SSZ`; input help
and rejection diagnostics state that exact format without widening validation.

Proven test, local implementation, specification, evaluator, environment,
policy, or human causes bypass troubleshooting. An ambiguous or persistent
failure routes to `troubleshoot` exactly as a conditional diagnostic branch.
The diagnosis result returns here and is either routed to its proven owner or
stopped as missing evidence/unresolved. Failure to find an implementation bug
never proves design. Probable or incomplete diagnoses cannot authorize repair
or redesign.

The `validation_defect` diagnosis result returns to the existing validation
route after a failed direct repair. It requires structured causal proof, bounded
repair scope and the original regression check. Pre-execution diagnosis inspects
the phase-owned candidate and accepted context without inventing an integration
checkout. Dispatch counts and failed evidence remain unchanged. The sole active
diagnostic contract is v3; older active records fail closed without migration.

### Alignment

The general `align` skill checks that requirements, design, locked plans,
tests, implementation, documentation, end-to-end slice evidence, and other
evidence tell one consistent story. Drift is routed to the responsible SDLC
skill. Source-to-requirement-to-feature-to-slice-to-task-to-test traceability
is advisory work owned by `align`; `sdlc-align-specs` is retired without an alias.

### `sdlc-commit`

Seals at most one final integration commit after validation, tests, evaluation,
documentation, and alignment pass. It then verifies the original project
checkout is still clean at the recorded base, fast-forwards it to the exact
sealed integration SHA, and non-force-cleans the integration worktree/branch.
It records worker, merge, final, promoted, and cleanup evidence and never pushes.

### `sdlc-uat-tests`

Apply the shared [optional UAT contract](../worktree/references/optional-uat.md).
No UAT is requested by default. Requested UAT runs against the complete accepted
objective or an explicitly selected coherent milestone once its implementation,
dependencies, scenarios, access and runtime prerequisites are ready. A supplied
environment alone does not request a campaign. Container and Nebius testing
skills require explicit invocation; an existing target uses its project harness.

Mandatory implementation debt resolves before its consumer or delivery and
remains independent of UAT. Missing optional prerequisites produce `pending`,
retain a candidate-bound late-test handoff and allow implementation and otherwise
eligible PR/merge. Active campaigns, real assertion failures and unresolved
cleanup retain their obligations. Executed UAT uses exact candidate evidence;
not-requested or unavailable UAT never manufactures PASS, N/A or runtime hashes.
Phase and slice publication consume implementation admissions. Keep
merge-before-next-slice scheduling, and defer whole-objective UAT until the full
scope is ready. A later human test or explicit campaign does not reopen a
terminal implementation run.

For a managed outer worktree, final
alignment, an eligible optional UAT disposition, and documentation evidence plus a clean exact promoted head and
zero internal resources release the Agentic SDLC lease into
`outer-integration-pending`. The coordinator returns the recorded primary path
plus the exact `$worktree integrate` command and stops for a fresh explicit user
invocation from that primary checkout; after that separate local merge, the
workflow records exact source-integration proof. The child is never published.

### `create-pr`

Reuses the existing PR creation skill only for an unmanaged final source
branch. In that SDLC publication-only mode, core admission must pass. UAT is
not requested by default; requested but unavailable UAT remains pending and
does not block otherwise eligible publication. Observed assertion failures and
unresolved trial cleanup retain their owners and block affected publication.
Current clean `HEAD`, commit/execution evidence, the exact promoted
SHA, and any existing remote PR head must agree. It does not stage, edit,
commit, merge the base, resolve conflicts, repair checks, switch branches, or
publish another SHA. Any required branch change routes through
`sdlc-classify-failure` and `sdlc-start`, reruns every invalidated gate, and
produces a newly promoted exact SHA before publication is retried. It records PR
evidence when local run state is available.

### `review-pr`

Reuses the existing PR review skill for merge-readiness review. For SDLC PRs,
it uses findings-and-readiness-only mode. It requires the PR head to equal the
clean exact promoted SHA and checks requirements, design, local validation,
tests, evaluation, UAT, commit evidence, correctness, regressions, missing
tests, checks, reviews, and conflicts without checking out, editing, committing,
merging, rebasing, updating, resolving, or pushing the branch. Findings that
require a head change return through `sdlc-classify-failure` and the coordinator
before review resumes.

### `sdlc-merge-pr`

Owns conditional delivery through the shared protected broker. Default completion
stops at a reviewed PR. Run-level opt-in binds the objective revision, repository,
default branch, slice scope, live operations and merge-triggered effects. A test
cluster is not merge consent. The source-owned adapter independently verifies
promoted head, reviewed diff, all mandatory qualification criteria, artifact and
configuration, clean trial provenance, current base, CI, conversations, approvals
and objections. COMMENT attestations are not GitHub approvals.

Only compatible already-installed protected direct-merge workflows are admitted.
Merge queues, protection bypass, managed outer source checkouts, raw CLI/API merges
and label-only authorization are rejected. Journal before dispatch; ambiguous
submission resumes by exact broker intent without repeating the effect. Verify
merged-result CI before admitting the next slice. A merged result with failed
verification remains merged and blocks dependent delivery. Preserve initial branch
history; subsequent delivery branches start from the verified current default.
See [document delivery](../worktree/references/document-delivery.md).

## Failure And Retry Model

The loop does not retry blindly. A failing validation, test, evaluation, UAT,
policy, or PR step is routed through `sdlc-classify-failure` so the state
records the immutable failure, stable blocker, responsible phase, repair
history, invalidations, budgets, next skill, and any human blocker.

First honor only the canonical owner's bounded pre-effect structural feedback:
two correction submissions within 300 active seconds under one logical operation.
Preserve candidates and feedback; changed hashes, workers and restarts do not renew
it. Missing content, semantics, permissions, executed checks and uncertain effects
remain ordinary failures. Canonical syntax proof covers headings, unambiguous
missing record terminators and literal HTTP route code formatting. The current
checkpoint binds the active authoring phase or a completed phase's recorded next
owner. Classified failures retain their original accounting. Reserve an eligible
rejected pair through the publisher before editing; after a read-only candidate
check returns valid, run remaining Markdown checks before publication. See the
[input correction contract](../sdlc-classify-failure/references/input-correction.md).

Before execution preparation, a proven mechanical `VALIDATION_DEFECT` returns
to its exact requirements, context, design, steering, planning or preparation
phase with corrective mode `phase_artifact_repair`. Unsupported phase names
stop. The existing localized dispatch and original check govern the repair;
no locked plan, integration checkout or basis is invented. Candidate formatting
does not qualify as architectural `DESIGN_DEFECT`, and canonical publication
keeps its existing owner. Prepared validation routing is unchanged.

The normalized records are:

- `failure-event-v2`: the exact failed criterion, expected/observed behavior,
  reproduction, evidence digests, integration commit, environment identity,
  and requirements/design/plan fingerprints.
- `diagnosis-v3`: causal proof, confidence, remedy scale, regression oracle,
  evidence references, and proposed classification.
- `repair-control-v3`: the atomic active-blocker projection with route history,
  attempts, active time, feature dispatches, invalidations, and status.
- `repair-journal`: append-only intent/commit transitions used for crash-safe
  replay.

`event_id` is the hash of exact commit-bound content and evidence.
`blocker_key` is the stable
`component | operation | error class | source boundary` identity and excludes
timestamps, temporary IDs, line numbers, checkpoints, and commits.

If a responsible cause is already proven, classification routes directly to
the owner. Otherwise, ambiguous, persistent, intermittent, or cross-boundary
failure enters Agentic SDLC diagnostic mode in `troubleshoot`. That mode
preserves the exact failed commit and criteria, builds the failure contract and
causal model, finds the earliest divergence, and returns `diagnosis-v3`.
Prepared execution uses the private integration worktree. Before preparation,
diagnosis reads the phase-owned candidate and accepted context without creating
an integration checkout. Any instrumentation must be explicitly scoped,
reversible, uncommitted and removed before handoff. The diagnostic branch cannot
commit a product repair, change tests/specifications, call design, or select a
repair phase.

Typical routes are:

- spec gaps -> `sdlc-create-requirements`
- missing or conflicting context -> `sdlc-gather-context`
- design defects -> `sdlc-create-design`
- plan defects -> `sdlc-create-plan`
- preparation or scheduler defects -> `sdlc-prepare-execution` or
  `sdlc-create-plan`
- worktree identity drift -> the owning execution phase with resources retained
- undeclared task ownership or changed plan digest -> `REPLAN_REQUIRED`
- wrong or missing tests -> `sdlc-tdd`
- proven implementation defect in an active task -> that task's existing
  attempt contract in `sdlc-implement-plan`
- proven implementation defect after waves complete -> immutable corrective
  plan vN+1 and appended waves before `sdlc-implement-plan`
- ambiguous evaluation failure -> `troubleshoot`, then back to
  `sdlc-classify-failure`
- missing decisive evidence or competing hypotheses -> stop as
  `BLOCKED_MISSING_EVIDENCE` or `UNRESOLVED`, never design
- proven system-contract defect -> the design admission gate, then
  `sdlc-create-design`
- ordered merge conflicts -> `sdlc-implement-plan` without history rewrite
- unsafe worker/integration cleanup -> `CLEANUP_BLOCKED` without force removal
- moved project/integration state -> `PROMOTION_BLOCKED`
- any retired `agentic-sdlc/execution-coordinator-v1` through `v7` record ->
  `WORKFLOW_UPGRADE_REQUIRED`, including completed records
- validation defects -> `sdlc-validate-codes` after repair
- behavior or acceptance defects -> `sdlc-evaluate` or the correct evaluator
- documentation drift -> `sdlc-update-documents`, then `align`
- local/remote/promoted/reviewed PR head drift -> `PR_HEAD_DRIFT` and human
  ownership input without push, overwrite, or merge
- proven environment defects at active_task / sdlc-implement-plan -> counted
  existing task attempt through the shared worker recovery engine; other phases
  retain their environment setup or human-input stop
- policy blocks -> stop unless the required explicit authorization exists

Implementation or test changes invalidate validation, tests, evaluation,
documentation/alignment, and commit evidence at the old commit. Plan changes
invalidate execution preparation and downstream evidence; design changes
invalidate plan and downstream evidence for the affected feature closure;
requirements changes invalidate design and all downstream evidence.
After completed waves, environment-only correction reruns the failed gate at
the same commit. During active implementation, a proven environment failure
keeps its ENVIRONMENT_DEFECT classification and uses existing_task_attempt.
The coordinator establishes an authorized bounded remedy and new evidence,
consumes a localized dispatch, preserves the blocked result and independently
observes termination and runtime release. The shared engine transfers only the
unchanged assignment to a fresh identity. The worker reruns the original failed
operation and assigned checks; normal task completion precedes the repair
outcome. Complete an intervening repair before the original corrective wave,
then preserve its downstream revalidation. Policy/human blockers, unknown causes and
other active phases receive no new route. Known permission prerequisites use
supported native approvals before execution; neither approval requests nor
workflow recovery grant permissions. Implement follows the same shared handoff
under its own diagnosis and authorization policy.
Acceptance criteria cannot be weakened to make a repair pass.

For every blocked SDLC worker, the failure event binds
`evidence_digests.worker_result` to `sha256:` plus the canonical result receipt
digest. The shared `workflow/recovery-authorization-v2` carries the exact active
counted dispatch, classification, blocked receipt, integration commit and current
fingerprints. Authorization and ownership transfer both recheck this binding
before mutation. Same-assignment recovery permits implementation/environment
`existing_task_attempt` and validation repair routed to `sdlc-validate-codes`;
test, plan and design defects use their revision owners. Completed, superseded or
unclassified repairs cannot authorize transfer, and a new blocked attempt needs
its own failure classification. Runtime consumers recheck that same current
authority after transfer; ordinary validation and completed repairs grant no
worker runtime access. Redemption does not increment a dispatch twice.
Interrupted workers without results and ordinary Implement retain their existing
recovery contracts. Worker prompts discover existing project instruction files
before reading them, so absent optional files do not become required artifacts.

A successful remediation with invalidations enters
`revalidation_required`, not terminal `resolved`. The authoritative
`revalidation-cursor-v2` orders each invalidated surface and exact next skill.
Every gate advances it with immutable `revalidation-evidence-v2` whose source
is a structured phase-owned `passed` result. Its source digest, current
requirements/design/plan fingerprints, immutable classification, successful
dispatch, and cursor identity are bound to the active repair. Pre-commit gates
must match the live integration HEAD. The final commit gate is recorded only
after promotion and non-force cleanup complete; it must match the
coordinator's promoted SHA, the clean project checkout HEAD, and verified
presence on the recorded base branch plus absence of the integration worktree
and branch. The Stop hook rejects UAT, PR, and
publication routing until the cursor has cleared every invalidation, including
fresh commit evidence.

The alignment gate is owned by `align`. After a source repair changes gate
owner routes, the private `refresh-revalidation-routes` action requires the
exact pending cursor and an evidence reference. It verifies the original repair
authority and unchanged invalidated surfaces, archives the old cursor and
progress, and resets all gates to pending under the current policy. Immutable
evidence and repair budgets remain unchanged. A retry preserves any new gate
progress; this is not a general reset or an alias for retired skill names.

An externally recovered environment block after completed waves has a separate
private `record-environment-recovery` transition. It accepts only the active
environment event and classification, unchanged clean integrated Git identity
and fingerprints, and digest-bound passing evidence for the original gate.
It archives the sole resolved invalidation in immutable recovery evidence and
clears its pending projection; other pending invalidations reject recovery.
It resolves the environment projection without dispatching code repair or
changing budgets or failure history. A failed verifier trial
stays failed; recovery evidence never certifies its earlier failed attempt.

One stable blocker tranche permits at most two localized remediations, one
design-scale remediation, three total remediation attempts, and 60 active
minutes across diagnosis, repair, verification, and reporting. A feature
permits at most four repair dispatches across causally independent blockers.
Diagnostic experiments consume active time but not remediation attempts; three
low-information experiments require a rebuilt model, and diagnosis stops when
no new decision-changing experiment exists. Before every remediation retry,
new evidence and a genuinely new falsifiable hypothesis are mandatory. A first
direct repair that fails with the same blocker requires troubleshooting before
attempt two. The same blocker after design remediation, semantic A-to-B-to-A
cycling, or phase churn without new evidence stops immediately.

A counted pending repair interrupted by an independent blocker is retained in
immutable suspended context under `repair-control-v3`. Successful intervening
completion restores the most recently suspended dispatch only when its parent
gates cover all remaining invalidations. Preserve full attempt/time history,
feature totals, child completion and deferred cursor; never grant authority by
reading an old receipt. The coordinator refreshes checkpoint pointers from the
returned `resumed_dispatch_id` before the parent's phase continues. A corrective
wave still needs active authority, fresh combined proof and separate resolution.
Failed, changed, exhausted or broader obligations prevent restoration. Replayed
completion never rewinds later state. Old v2 controls are rejected without a shim.
If intervening completion reaches the time ceiling, persist its consumed time
and exhausted status before rejecting it. Keep both the pending child and
suspended parent; a retry cannot erase time or restore authority.
Keep the canonical completion journal unchanged. Recovery observers also consume
the owner's immutable completed-child context and bind its digest as evidence;
they cannot reactivate historical authority or advance a deferred cursor.

Exact duplicate events, classification replays, permission denials, and crash
recovery consume no attempt. A causally independent blocker receives a fresh
blocker budget but continues to consume the feature total. Only a new explicit
user instruction authorizes another tranche; counters never reset silently.

No sealed, promoted, or completed execution is reopened. A post-promotion UAT
defect starts a corrective run from the exact promoted commit. Every successful
repair reruns the original oracle, the counterfactual or affected-boundary
check, validation and unit/integration tests at the new integration commit, and
every failed or invalidated evaluation criterion before documentation,
alignment, or commit may continue.

## Guarded Git Actions

Git actions are intentionally split:

- Task agents produce scoped uncommitted changes, validation, review, and
  handoff evidence. Coordinator-owned `task-finish` checks liveness and claims,
  creates one scoped direct-child task commit on the worker branch, and the coordinator then
  creates ordered merge commits.
- `sdlc-commit` seals final integration changes, performs exact ff-only local
  promotion, and never pushes.
- In active Agentic SDLC mode, `create-pr` only publishes the clean exact
  promoted SHA after core admission and an eligible UAT disposition; it never changes that SHA.
- In active Agentic SDLC mode, `review-pr` is findings-and-readiness-only and
  never changes the PR head.
- `sdlc-merge-pr` merges only within explicit accepted run-level authority and
  while remote head, promotion, review, implementation admission and current base agree.

The optional PreToolUse hook can require short-lived local authorization files
under the active run's `permissions/` directory:

- `commit-authorization.json`
- `execution/<action-id>.json`
- `pr-authorization.json`

These files are written immediately before the guarded action, scoped to the
branch or PR, include an expiry, and are removed or allowed to expire after the
attempt. PR authorization additionally binds `phase: "create-pr"`, the exact
branch, `expected_head` equal to the clean promoted SHA, and
`uat_status: <owner-reported status>` and
`uat_policy_sha256: <frozen policy digest>`; it guards active-run Git pushes, `gh pr create`, and
GitHub PR-creation MCP calls without blocking GitHub PR reads. The guarded push
allows exactly `origin` plus one `HEAD:<authorized-branch>` refspec, and CLI/MCP
PR creation must name that same head branch. Sensitive shell actions use one
direct executable action; executable wrappers, absolute executable paths,
prepended commands, shell operators, redirections, and appended actions fail
closed. Raw execution authorization also binds action, canonical worktree, Git
common directory, branch, expected HEAD, and exact target/command. Normal
execution-plane mutations use the private helper, which revalidates the same
identity before and after each transition.
Merge admission is a producer-validated qualification receipt plus an authenticated
review attestation and protected broker intent. Supplied passing labels or a local
merge-authorization file cannot authorize CLI/API merging. The delivery owner
rechecks scope and evidence immediately before protected submission.

## Resume And Idempotency

Continuation uses `$sdlc-start continue [project-folder]`. The coordinator reads
its validated native session binding, normalized objective revision, current
checkpoint and immutable evidence before selecting a phase. A compaction observer
only restores an existing binding. Cross-session takeover requires quiescent
writers or exact native termination proof; it never infers ownership from one run.
Repeated unchanged requests do not duplicate revisions, commits or delivery.
Interrupted Git transitions recover only through their exact journal and observed
postconditions, preserving ambiguous resources for review.

Stable IDs are part of the design:

- `REQ-*` IDs are stable and are not renumbered.
- `FEAT-*` IDs are stable and are not renumbered.
- Locked plan files are immutable; new information creates a new plan version.
- Evidence is refreshed or appended rather than silently erased.
- Task assignments and results are immutable digest-bound records; one file per
  task prevents parallel agents from sharing mutable JSON.
- Intent is journaled before Git mutation, and recovery re-observes refs,
  worktree registration, branch, SHA, cleanliness, and ancestry before deciding
  whether to resume, retain, or block.
- Worker and merge commits are retained. No rebase, squash, amend, reset,
  cherry-pick, or force cleanup is used by the execution plane.
- Every retired `agentic-sdlc/execution-coordinator` schema fails closed with
  `WORKFLOW_UPGRADE_REQUIRED` without mutation, including completed records.
- Obsolete unbound state fails with `WORKFLOW_UPGRADE_REQUIRED`; history remains
  preserved without a reader, adoption shim, or converter.

## Boundaries

The workflow intentionally does not:

- create a public phase-orchestration workflow CLI; private shared helpers
  perform only deterministic objective, binding, execution and evidence transitions
- let hooks choose phases or implement workflow logic
- treat literal command classification as a shell sandbox or construct guarded
  Git/GitHub actions indirectly through variables, substitutions, interpreters,
  or generated programs
- treat worktree separation as an operating-system security boundary
- run two parallel tasks with overlapping write claims or conflict domains
- rewrite worker/merge history or force-clean unverified Git resources
- use conversation memory as authoritative run state
- commit local SDLC run state, screenshots, transcripts, or plans
- merge outside accepted run-level authority
- bypass validation, tests, evaluation, UAT, PR review, or failure
  classification

This keeps the SDLC loop agentic while preserving recoverability, auditability,
and a clear separation between product truth, private execution state, external
capabilities, and runtime guardrails.

### Successive repair obligations

A new failure or diagnosis archives the previous revalidation cursor and its
authorizing context before replacing the active projection. Routed
classifications carry immutable references to prior invalidations and the
canonical ordered union of earlier and newly required gates. A successful
counted repair restarts that entire sequence under its own dispatch, with no
reused gate receipts or commit binding. Earlier receipts remain historical;
exact replay preserves current progress and counters. The new blocker keeps
its own failure type, route and budget. Environment-only recovery still rejects
unrelated pending invalidations. The last allowed dispatch may finish its
revalidation; another dispatch and over-limit state remain blocked.

The classifier owns this policy; Implement and SDLC retain separate coordinators
over the same Worktree execution engine. No new worker or retry engine is added.

The shared [worker wave contract](../worktree/references/worker-waves.md)
freezes worker/wave/physical-worktree limits, admits independently verified
no-change results, and requires producer-owned combined-wave validation receipts.

## Verifier Alignment And Evidence Boundaries

The external verifier consumes the existing SDLC and Worktree owners. Shared
deterministic fixtures use current result contracts and explicit coordinator
identity. A private suite catalog owns commands, bounded execution and capability
dependencies; reports retain elapsed time, progress and prerequisite attribution.
Failed cases additionally retain bounded exception types and catalog-relative
file/line locations in the private observation. Messages, source text, local
values and external paths are excluded; diagnostic metadata never changes the
recorded outcome or acceptance decision. Composed fixtures execute their own
registered cleanups before later cases reuse shared runtime modules.

A private workspace owner admits both fixture classes and delegates live-resource
cleanup to the existing lifecycle. Aggregate destroy preserves sanitized reports
and exact cleanup records, rejects incomplete ownership, proves writer quiescence
and resumes only digest-bound admitted deletion. Source startup discovery is
separate from actual native hook activation; native receipts correlate the owned
session and naturally emitted hook events without copying message bodies.
Initial observation uses an explicit native coordinator selector, validates its
binding and invokes the source loader with that selector without changing outer
identity. Native correlation binds actual command execution items to their thread,
turn and hook event. Cleanup of incomplete startup independently validates product
ownership, writer quiescence and released leases; it creates no acceptance receipt.

After both fixture classes are removed, aggregate cleanup preserves the terminal
native process ledger in an immutable archive and retires its unchanged active
file. Fresh absence checks precede retirement; active or uncertain identities,
archive conflicts and changed paths remain blocked. Interrupted retirement
reuses the exact archive. The 64-invocation bound applies within each trial,
while historical identities remain available without consuming future capacity.

Validate existing fixture ownership before authoring. Changed source or design
preserves the previous verification context and requires aggregate cleanup before
fresh preflight. Failed static or fixture prerequisites skip regression launches.
An already replaced context can be restored only through the workspace owner with
original bytes matching the recorded hash, unchanged remaining scope and identity,
clean owned Git and no active native/live work, live manifest or cleanup checkpoint.
Retain immutable replacement evidence and support interrupted restoration without
adopting a new generation, weakening normal admission or creating passing results.

The live lifecycle pins the physical installed catalog and runtime closure during
preparation. Native launch, complete runtime operations and cleanup use that same
catalog in fresh processes. Source code with matching bytes cannot replace the
installed paths in an immutable execution basis. Aggregate source verification
delegates semantic admission to the configured installed owner's read-only helper,
then checks the canonical result digest; evidence never selects executable code.

Qualification uses a frozen source/install snapshot, deterministic gates, a fresh
Codex three-tier trial and independent cleanup verification. Seven-lane readiness
remains partial when its other required live profiles have not been exercised.

## Factual execution statistics

The shared [statistics owner](../worktree/references/statistics.md) projects
source-bound architecture, revision-bound task and attempt history, monotonic
intervals and explicit gaps before/during/after execution. Reports and status
never change scheduling, independent acceptance, readiness or repair allowance.
Known architecture remains visible before task decomposition; component grouping
does not split vertical delivery slices or remove serial wave barriers.
The private inventory/checkpoint entry point loads the canonical trusted runtime
itself; its correctness does not depend on earlier imports in another helper.
Canonical result receipts end observed worker intervals and expose submitted or
blocked work separately from acceptance and scheduler slot reservations. Current
and retired task summaries retain prior results without accepting replacement
tasks or double counting logical identities. Counted repair dispatches remain
visible before a worker recovery completes, without changing repair authority.
The snapshot includes the selected helper or baseline revision lineage before
resolving a task receipt. Missing or malformed selected lineage remains
unavailable. A blocked baseline-selected attempt, including one retained during
a pending baseline revision, stays blocked in the report without rewriting its
raw owner state, releasing its reservation or inventing a native-running count.
