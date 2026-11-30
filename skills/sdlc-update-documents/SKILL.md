---
name: sdlc-update-documents
description: "Use only as part of the Agentic SDLC workflow; update evaluated feature documentation before promotion, assess later documentation read-only, and route required corrections without editing requirements/design."
user-invocable: false
---

# SDLC Update Documents

## Help

For `$sdlc-update-documents --help` or `$sdlc-update-documents -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-update-documents` in Codex, `/sdlc-update-documents` in Claude Code, or
`/skills:sdlc-update-documents` in the Claude plugin. Dollar-prefixed skill examples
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

Update project-facing documentation from implemented behavior and SDLC evidence
after feature evaluation or UAT.

## When To Use

- A feature passed validation, tests, and evaluation and user-facing docs may
  need to match the implemented behavior.
- `sdlc-auto-steering` classified an entry as `docs-update`.
- UAT or final run review found README, changelog, examples, or usage docs that
  must be refreshed before final source integration or PR creation.
- `sdlc-start` routes a documentation phase before `align`.

## When Not To Use

- Do not use to write `docs/requirements.md`; route to
  `sdlc-create-requirements`.
- Do not use to write `docs/design.md`; route to `sdlc-create-design`.
- Do not use before implementation evidence exists for the behavior being
  documented.
- Do not use for generic documentation cleanup unrelated to the active SDLC
  feature or run.

## Inputs

- Active run state under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- `docs/requirements.md` and `docs/design.md`.
- Current feature locked plan, implementation diff, validation evidence, test
  evidence, evaluation evidence, and resolved steering entries.
- UAT evidence for run-level documentation updates.
- Existing README, changelog, usage docs, examples, generated docs, and docs
  index files in the target project when present.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- `docs/requirements.md`.
- `docs/design.md`.
- `STEERING.md` and `steering/auto-steering.json` when present.
- `current-state.json`, latest checkpoint, feature queue, and fingerprints.
- Current SLICE or FEAT execution plan and evidence under `evidence/<execution-id>`.
- UAT evidence under `evidence/uat/` for run-level documentation updates.
- Existing target documentation files that mention the changed behavior.
- `assets/templates/documents.md.template` when writing documentation evidence.

## Writes

- Project-facing documentation files that are in scope for the active feature,
  such as `README.md`, user docs, examples, docs indexes, or generated docs.
- The `[Unreleased]` section of `CHANGELOG.md` when the project has one and the
  behavior change is user-facing.
- `evidence/<execution-id>/documents.md` for execution-level documentation updates.
- `evidence/uat/documents.md` for run-level or UAT-driven documentation
  updates.
- Steering disposition updates marking document entries resolved, superseded,
  or blocked.

## Process

- Reload execution status first: post-promotion documentation assessment is
  read-only. Inspect the clean promoted checkout and record no-op evidence when
  documentation is accurate. If edits are needed, return `DOCUMENTATION_DRIFT`
  through `sdlc-classify-failure` to `sdlc-start` for a fresh corrective execution
  before automatic release, or a fresh objective after terminal release.
  Preserve completed execution. Never recreate the removed integration worktree
  or edit the promoted checkout; require fresh documentation, alignment,
  promotion and UAT for the correction.
- Before promotion, resolve and verify the registered integration worktree
  before editing project documentation. Keep the original project checkout
  unchanged until promotion and record the integration HEAD in evidence.
- Reload active run state and evidence before editing any documentation.
- Determine whether the scope is `feature` or `run`: feature scope runs after
  evaluation; run scope runs after UAT or before final handoff.
- Compare implemented behavior and evidence against existing docs. Update only
  documentation that describes the active feature, run-level product behavior,
  commands, configuration, examples, or usage that actually changed.
- When docs describe a multi-layer feature flow, base the wording on evaluated
  end-to-end slice evidence instead of implementation intent alone. If the
  planned slice was not evaluated, route the gap back to `sdlc-evaluate`.
- Record documentation evidence with files changed, source evidence, steering
  entries consumed, and any docs intentionally left unchanged.
- Mark consumed `docs-update` steering entries resolved only after the relevant
  documentation has been updated or a clear no-op reason is recorded.
- Route requirements or design drift back to `sdlc-create-requirements` or
  `sdlc-create-design` instead of editing product-truth docs here.
- Return to `sdlc-start` so the coordinator can continue to
  `align`, UAT, managed source integration, or unmanaged PR handoff.

## Idempotency

- Rerunning with unchanged implementation evidence and documentation must
  produce a no-op evidence update, not duplicate prose or changelog bullets.
- Preserve existing changelog grouping and add only one clear `[Unreleased]`
  entry for the changed behavior.
- Do not rewrite broad documentation for style when a narrow update is enough.
- If documentation is already accurate, record the no-op with evidence and
  leave files unchanged.

## Failure Handling

- Missing implementation, validation, test, or evaluation evidence routes back
  to the responsible phase.
- Missing evaluated slice evidence for docs that describe multi-layer behavior
  routes back to `sdlc-evaluate`.
- Requirements drift routes to `sdlc-create-requirements`.
- Design drift routes to `sdlc-create-design`.
- Ambiguous user-facing wording or unresolved product decision maps to
  `HUMAN_INPUT_REQUIRED`.
- Documentation conflicts that cannot be resolved from evidence map to
  `DOCUMENTATION_DRIFT`.
- Any required post-promotion edit maps to `DOCUMENTATION_DRIFT`, even when its
  wording is clear. Return the corrective-run handoff without project writes.

## Must Not

- Edit `docs/requirements.md` or `docs/design.md`.
- Document behavior that has not been implemented and evaluated.
- Hide failed validation, tests, evaluation, or UAT by updating docs as if the
  feature passed.
- Commit, push, create PRs, review PRs, or merge.
- Store secrets, private endpoints, customer data, raw logs, or local-only run
  paths in project documentation.
- Absorb unrelated documentation cleanup into the active SDLC feature.

## Completion Criteria

- In-scope user-facing docs match implemented and evaluated behavior.
- Multi-layer behavior docs are backed by evaluated end-to-end slice evidence
  when applicable.
- Changelog is updated when a user-facing behavior, command, workflow, or
  documentation contract changed and a changelog exists.
- Documentation evidence is written under the active private run directory.
- Consumed steering entries are resolved or left with a clear blocker.
- `sdlc-start` can route to `align`, UAT, or PR handoff.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under
  `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, select the exact execution through the phase owner and reload its latest
  checkpoint before changing phase or writing evidence; never swap global selection.
- Keep eligible independent delivery candidates progressing by execution ID
  within shared run limits and current claim checks. Preserve each slice's frozen
  dependencies, phase barriers and serial waves; tasks may span features within
  their frozen slice. Keep aggregate publication under its single writer.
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

Return a concise result with:

- Scope handled and current `REQ-*` or `FEAT-*` IDs.
- Documentation files updated or confirmed no-op.
- Changelog update status.
- Documentation evidence path.
- Steering entries resolved or blocked.
- Failure classification and next recommended skill when blocked.
- Confirmation that requirements and design product-truth docs were not edited.

## References

- Use `assets/templates/documents.md.template` when creating documentation
  evidence.
