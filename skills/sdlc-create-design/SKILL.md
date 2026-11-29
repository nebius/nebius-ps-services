---
name: sdlc-create-design
description: "Use only as part of the Agentic SDLC workflow; adapt requirements and evidence into canonical FEAT records in docs/design.md through maintain-project-specs, preserving stable IDs and shared-owner validation."
user-invocable: false
---

# Create Design

## Help

For `$sdlc-create-design --help` or `$sdlc-create-design -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-create-design` in Codex, `/sdlc-create-design` in Claude Code, or
`/skills:sdlc-create-design` in the Claude plugin. Dollar-prefixed skill examples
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

Convert requirements and gathered context into evidence-backed architecture
and feature designs in `docs/design.md`.

## When To Use

- Requirements exist but design is missing.
- Approved requirements or context changed and design must be updated.
- A failure classification with a validated design-admission record routes a
  proven `DESIGN_DEFECT` here.
- A proven unprepared `VALIDATION_DEFECT` routes a mechanical design-candidate
  repair here with corrective mode `phase_artifact_repair`.
- A typed pending-source `VALIDATION_DEFECT` routes private draft line wrapping
  here with corrective mode `revision_draft_repair`.

## When Not To Use

- Do not use to create local execution plans.
- Do not use to implement code or modify tests.
- Do not use to rewrite requirements.
- Do not use for non-SDLC design docs, ADRs, or `/plan` handoffs; use
  `design` for those.

## Inputs

- `docs/requirements.md`.
- Feature context packs.
- Existing `docs/design.md` when present.
- Current codebase shape.
- Technology, vendor, security, operational, and testing constraints.
- For failure-driven reconsideration, the immutable failure event, validated
  diagnosis and design-admission record, affected `FEAT-*` closure,
  invalidation scope, estimated work, rollback path, and durable approval when
  required.

## Required Reads

- Follow the shared continuation policy owned by `sdlc-start`: ten repair attempts per distinct issue within a feature; queue unresolved issues and continue independent work.

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Requirements.
- Context packs.
- Existing design.
- Project README, architecture docs, tests, configs, and relevant source files.
- Active SDLC run state and latest checkpoint when a run exists.

## Writes

- The design managed region through the `maintain-project-specs` paired
  publisher. The exact requirements bytes participate in validation and
  compare-and-set even when this adapter does not change them.
- Feature blocks using `FEAT-*`.
- Design decisions, design change log, and local design fingerprint.
- Initial pre-execution Git admission of the canonical pair, under the exact
  staged-scope guard below. The preparation phase retains commit ownership.

## Architecture Statistics

After accepted design publication, refresh the source-bound declared inventory
and preserve existing-code observations through
`../worktree/references/statistics.md`. Reuse component IDs and report
disagreements; this observational refresh grants no execution authority.

## Process

For document programs, follow `../worktree/references/phase-planning.md` before
finalizing the design. Preserve supplied milestones or derive missing ones from
outcomes, prerequisite edges and risk. Supply the reviewed phase definitions,
source references and rationale to the root for the manifest's planning record;
the root accepts its changed digest before program admission. This adapter does
not start another coordinator or claim automatic semantic extraction.

Check unpublished candidates through the canonical `project_specs.py check-candidates`
helper. The bounded input-correction contract supplied by `sdlc-classify-failure`
precedes failure classification only for owner-proven structural rejection without
effects. Existing classified trials and their counted repairs remain unchanged.
If feedback identifies an eligible correction, submit that unchanged pair through
the paired publisher before editing. Its `correction_pending` response preserves
the candidate and reserves the shared two-submission/five-active-minute allowance.
Correct only the named syntax, then resubmit through that owner. Read-only checks
alone never grant correction attempts. The coordinator checkpoint must name this
active phase or this next owning phase after completed context gathering.

- Reconcile the supplied design against extracted requirements; preserve accepted
  decisions. Invoke `design` in advisory mode with the frozen source manifest,
  selected REQ/FEAT scope and unresolved questions. It returns decisions/conflicts;
  this adapter retains SDLC planning responsibility and publishes the canonical
  pair exclusively through `maintain-project-specs`.

- Use `assets/templates/design.md.template` when creating the file.
- Write source citations as descriptive Markdown links. A URL in ordinary
  parentheses is still a bare URL and can fail the project's Markdown checks.
- After the read-only candidate check returns `valid` and before paired publication, run
  the project's configured Markdown check in
  check-only mode on the complete design candidate. If none is configured, use
  the private `scripts/check_design_markdown.py --candidate <candidate.md>
  --project-root <selected-project>` helper. It runs available `markdownlint`
  in the project's context and exempts only current-schema machine-marker lines
  from MD013 in memory. It preserves the candidate bytes, prose and citation
  checks, and reports the candidate digest plus original line/rule diagnostics.
  Apply project settings explicitly for other checkers when the candidate is
  private; do not discover configuration from its temporary directory. Preserve
  existing template exceptions without adding ad hoc suppressions, automatic
  fixes or fallback configuration. Keep the result with phase evidence.
  Literal HTTP route parameters such as `PATCH /api/tasks/<id>` belong in inline
  code; the candidate owner checks that narrow syntax before this lint gate.
  Any remaining failed or unavailable check
  returns to the coordinator for normal classification before publication or
  readiness; it grants no uncounted retry or direct canonical-file edit.
- A shared-owner draft-pair bootstrap may already supply inert mapped draft
  records. This adapter owns substantive architecture, alternatives, boundaries
  and validation decisions and the transition to ready; bootstrap is not
  completed design or authority to plan.
- For `phase_artifact_repair`, verify the immutable classifier route names this
  phase, the event is a proven unprepared validation failure, and the ordinary
  localized dispatch is active. Correct only the evidenced candidate formatting
  or schema defect while preserving requirements and design decisions. Rerun
  the original owner validation/publication, retain failed evidence, and record
  dispatch completion before advancing normally. This is not architectural
  reconsideration and requires no invented integration checkout. If repair
  needs semantic or architectural changes, return to classification; this mode
  does not grant design-admission authority.
- For `revision_draft_repair`, verify the active counted localized dispatch and
  its immutable `pending_source` draft-format proof. This initial capability
  covers only MD013 in an unpublished private design candidate while the source
  revision remains clean at its prepared parent. Preserve the rejected draft and
  check; write a separate corrected candidate with the same prose and decisions.
  Rerun the original Markdown check and canonical pair check, then complete only
  this formatting cause. Publication and source sealing require the restored
  original SPEC dispatch; the child grants neither authority. Unrelated lint,
  semantic changes, altered source or unreviewed helpers remain outside this route.
- For failure-driven reconsideration, first verify that requirements and
  acceptance criteria are stable, the evaluator and environment are valid,
  the failure reproduces at the recorded integration commit, and the diagnosis
  is `proven` or `high_confidence`.
- Require a named violated design decision, boundary, or invariant and evidence
  that a localized implementation, test, evaluator, environment, or plan
  repair cannot satisfy the accepted requirement. The admitted change must
  affect architecture topology, component/service responsibility, a public
  API/CLI/config/integration contract, data ownership/lifecycle, migration
  behavior, a security/trust boundary, or a cross-component workflow.
- Reconsider an internal design automatically only when requirements, public
  contracts, data lifecycle, security, permissions, deployment scope, and
  external behavior stay unchanged. Otherwise require durable human approval
  bound to the admission record before editing design.
- Understand requirements first: summarize product behavior, non-goals,
  acceptance criteria, priorities, constraints, and open questions.
- Understand the existing system before designing: inspect current components,
  owners, public interfaces, data flow, tests, deployment/configuration, and
  nearby patterns.
- Use gathered context as the source of technology and vendor truth. If
  version-sensitive, vendor, internal, codebase, or test context is missing or
  unverifiable, route to `sdlc-gather-context` instead of guessing.
- Map `REQ-*` blocks to stable `FEAT-*` blocks. Preserve existing feature IDs
  and append new IDs instead of renumbering.
- Define architecture, component boundaries, APIs or commands, data flow,
  control flow, state, error, security, observability, operations, rollout,
  rollback, and ownership models.
- For serial multi-layer application features, define the vertical end-to-end
  feature flow and layer map, such as UI -> API -> service -> database. Record
  each layer's responsibility, boundary contract, persistence expectations,
  and cross-layer validation path. Use foundation-only design boundaries only
  for true prerequisites such as schema contracts, auth, migrations, shared
  harnesses, or safety preflights.
- For non-trivial or hard-to-reverse decisions, compare the baseline/current
  approach, the selected design, and one simpler or more conservative
  alternative when meaningful. Record the selected option, rejected
  alternatives, trade-offs, reversibility, and revisit trigger.
- Define implementation boundaries, validation, test, evaluation, TDD success
  criteria, rollback, and done definition per ready feature.
- Mark features as ready, draft, blocked, or stale and update the decision log,
  change log, and design fingerprint.
- Before implementation, use delivery `not-started` for ready features. After
  implementation, the root SDLC coordinator reconciles separate implementation
  and verification evidence through the same paired publisher; verified
  delivery is required before mapped requirements become satisfied.
- If reconsideration reaffirms the current design, do not create a new design
  loop or fingerprint. Return the reaffirmation evidence through
  `sdlc-classify-failure` so it can route to the proven localized owner.
- If design changes, preserve stable feature IDs, record the admitted contract
  change and decision, create a new design fingerprint, identify the affected
  feature closure and invalidations, and require immutable plan vN+1.

## Initial Canonical Pair Admission

After publishing the ready design and before strict pair validation or prompt
impact settlement, admit newly created canonical files to Git tracking. This
applies only before execution preparation; subsequent changes follow the current
integration/replan owner.

1. Inspect the complete repository's staged, unstaged and untracked paths with
   rename folding disabled. Only the selected project's canonical pair and the exact source paths
   returned by private `admit-inputs` may be dirty. This helper validates the
   accepted manifest and stages only after the complete repository scope check. Reject unrelated changes, deletion,
   symlinks, ignored canonical files or paths outside the selected project.
2. If either canonical file is untracked, run `git add -A` from the repository
   root only after that guard passes. If both are already tracked, no admission
   staging is needed.
3. After admission staging, recheck that the staged set contains only those
   admitted canonical and source paths, both are tracked, their index bytes equal the published
   files, and HEAD is unchanged. When both files were already tracked, preserve
   their existing staged/unstaged state; preparation owns later staging.
   Stop on any mismatch; do not commit, reset, stash or absorb unrelated work.
4. Run strict pair validation and return the ready design to the coordinator
   for full objective-impact verification before planning. The later
   `sdlc-prepare-execution` phase still owns the canonical contract commit.

## Idempotency

- Same requirements and context must not duplicate features.
- Requirement changes update affected feature blocks only.
- Existing feature IDs remain stable.
- When execution is already prepared, update design only in the registered
  integration worktree. Material changes supersede the old locked plan through
  coordinator routing; delivery-only evidence uses fresh refinement/impact
  verification and unchanged-plan settlement before sealing. Preserve started
  assignments, commits and resources. Never reset active execution history.
- Replaying the same design admission and approval against the same fingerprint
  does not duplicate decision/change-log entries.
- For a classified active-task design defect, follow the failure-driven design
  revision sequence in `../sdlc-prepare-execution/references/execution-plane.md`.
  Retire the terminated unmerged wave through `prepare-design-revision` before
  paired publication, then seal its exact operation with `seal-design-revision`.
  These transitions require the existing counted design dispatch and approval;
  they do not reopen TDD or substitute steering for failure authority.

## Failure Handling

- If requirements are ambiguous or contradictory, return `SPEC_GAP` to
  `sdlc-classify-failure`; only `sdlc-create-requirements` may resolve it.
- If design admission lacks positive system-contract proof, valid
  evaluator/environment evidence, reproducibility, confidence, scope,
  rollback, or required approval, stop with `DESIGN_ADMISSION_DENIED`.
- If context is missing, route to `sdlc-gather-context`.
- If requirements are contradictory, route to `sdlc-create-requirements`.
- If a feature is not implementable without a risky or irreversible choice,
  keep it draft or blocked and record the decision needed before planning.

## Must Not

- Create local execution plans.
- Implement code.
- Modify tests.
- Change the requirements managed region. Passing its exact existing bytes to
  the paired publisher is required and is not a requirements edit.
- Delete feature blocks without explicit requirement removal.
- Ignore acceptance criteria.
- Treat implementation size or difficulty inside one existing private boundary
  as a design defect.
- Turn missing implementation evidence, probable causation, or “no
  implementation bug found” into redesign.

## Completion Criteria

- `docs/design.md` exists and both canonical files are tracked. Newly created
  files passed the initial admission guard without an early commit.
- The published design bytes passed the selected Markdown check before paired
  publication; source citations use descriptive links. Shared-owner semantic
  validation and strict pair admission remain separate required checks.
- Every P0 requirement maps to at least one feature.
- Every ready feature has selected and rejected options, implementation
  boundaries, vertical flow or layer map when applicable, validation, test,
  evaluation, rollout, rollback, and done criteria.
- Open design questions are explicit.
- Before planning, return the ready canonical pair to `sdlc-start` for complete
  statement-impact settlement through `settle-objective`. Requirements-only
  readiness cannot replace this receipt. A blocked or draft design remains
  ineligible for planning.
- Failure-driven redesign records admission evidence, approval mode, affected
  feature closure, invalidations, rollback, decision/change log, and new design
  fingerprint; reaffirmation returns without changing the fingerprint.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` owns both canonical documents and their paired
  transaction. This skill may change design only while routed as its Agentic
  SDLC authoring adapter;
  `sdlc-create-requirements` has the corresponding requirements boundary.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, select the exact execution through the phase owner and reload its latest
  checkpoint before changing phase or writing evidence; never swap global selection.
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

- Use `assets/templates/design.md.template` when creating the corresponding artifact.
