---
name: sdlc-validate-codes
description: "Use only as part of the Agentic SDLC workflow; after implementation or before sdlc-commit, run build, parse, lint, type, import, dependency, config, and locked-slice checks, then a report-only code-review gate."
user-invocable: false
---

# Validate Codes

## Help

For `$sdlc-validate-codes --help` or `$sdlc-validate-codes -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-validate-codes` in Codex, `/sdlc-validate-codes` in Claude Code, or
`/skills:sdlc-validate-codes` in the Claude plugin. Dollar-prefixed skill examples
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

Answer whether the implemented feature can be built or run correctly and has
passed a review-only implementation-quality gate before deeper behavior tests.

## When To Use

- Implementation completed and syntax, lint, type, import, config, or build checks must run.
- Mechanical validation passed and changed implementation needs `code-review`
  before the feature can move to behavior tests.
- A classified validation defect needs repair evidence.
- The SDLC loop reaches validation for the current feature.

## When Not To Use

- Do not use as a substitute for behavior tests or evaluation.
- Do not use to fix code; classify blockers and route repairs to the
  responsible SDLC phase.
- Do not treat missing configured tooling as success.
- Do not use `code-review` for GitHub PR readiness; use `review-pr` after PR
  creation.
- Do not let this phase edit implementation for review findings; route repair
  to `sdlc-implement-plan`, `sdlc-tdd`, `sdlc-create-design`, or the
  responsible owner.

## Inputs

- Current feature ID.
- Locked plan.
- Changed files.
- Project tooling.
- Existing tests and design context needed for implementation review.
- Active execution coordinator and exact integration HEAD.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Project config, package manager files, build files, linter and type checker config.
- Changed source files.
- Locked plan, relevant feature design, and test files for the current feature.
- `code-review/SKILL.md` when available, and its quality rubric for meaningful
  implementation review.

## Writes

- `evidence/<execution-id>/validate.md`.
- Code review summary and decision in validation evidence.
- Validation status.
- Failure classification if needed.

## Process

- Use `code-review` in report-only mode and lint in check-only mode
  (`--no-fix --no-config-fallback`). Return findings and affected gates to the
  root; validation does not become a separate implementation or repair owner.

- Use `assets/templates/validate.md.template` for evidence.
- Run from the registered integration worktree after verifying its Git common
  directory, branch, exact recorded HEAD, and cleanliness. Bind all commands,
  review scope, and evidence to that SHA; do not validate the stale project
  checkout.
- For whole-feature checks, use the private `validate-candidate` producer with
  `--run-dir` and `--execution`; it runs the frozen combined checks on the current
  clean candidate. `validate-target --wave` remains tied to that original wave.
  Under an active factory, required evidence-only canonical reconciliation uses
  the coordinator's completed-candidate cohort owner; read
  `../worktree/references/factory-evidence.md` for its shared contract.
  Publish only at the aggregate through its existing paired owner, preserve all
  original receipts and rerun this phase after fresh impact/basis settlement.
  Other shared changes retain their existing source/material-revision owners.
  Outside an active factory, if a reviewed nonmaterial paired publication left canonical docs dirty after
  all waves completed, settle objective impact and the execution basis first.
  Complete its counted remediation, then call private `checkpoint-authoring`
  with the exact publication `--operation-id` and a concise `--message`, before
  the first revalidation gate. Follow its returned command and working directory.
  It commits only the canonical pair and leaves execution unsealed. Unrelated
  dirt, material changes and already-started revalidation require their owners;
  do not manually commit, rewrite wave receipts or reuse an old passing gate.
- Preserve executable invocation paths, including virtualenv interpreter
  symlinks. The validation producer separately hashes executable bytes.
- Detect the project stack and reuse configured project commands.
- Run the smallest reliable validation set first.
- Include syntax, linting, type checking when configured, Python import checks when relevant, config validation, and feasible build checks.
- Compare changed files, configuration, generated artifacts, and entry points
  against the locked plan and its End-To-End Slice. Record whether the
  implementation stayed inside the planned layers and boundary contracts.
- Record exact commands and outcomes.
- After mechanical checks pass, use `code-review` in review-only mode on the
  current feature diff, changed files, nearby tests, locked plan, and design
  context. Do not let `code-review` edit files from this phase.
- If `code-review` cannot be loaded or its review cannot run, classify the
  blocker instead of silently waiving the review gate.
- Record the `code-review` decision, findings, residual risks, and owner-review
  needs in validation evidence.
- Mark validation as passing only when mechanical checks pass and `code-review`
  finds no blocking issue in the reviewed scope.

## Idempotency

- Rerunning validation updates evidence.
- Passing validation with unchanged inputs should remain passing.
- New failures replace stale evidence.

## Failure Handling

- Syntax, lint, type, import, build, or config failure maps to `VALIDATION_DEFECT`.
- Changed files outside the locked slice map to `IMPLEMENTATION_DEFECT` unless
  the plan was incomplete, in which case route to `sdlc-create-plan`.
- Missing tooling maps to `ENVIRONMENT_DEFECT` unless intentionally absent.
- Missing or unavailable `code-review` maps to `ENVIRONMENT_DEFECT` unless
  local SDLC policy explicitly waives the review gate.
- Design flaw discovered by validation routes to `sdlc-create-design`.
- Blocking `code-review` findings route to the earliest responsible phase:
  implementation defects to `sdlc-implement-plan`, missing or wrong tests to
  `sdlc-tdd`, design defects to `sdlc-create-design`, and owner-only decisions
  to human input.

## Must Not

- Change requirements or design.
- Skip configured validation.
- Treat missing tooling as success.
- Mark validation passed when `code-review` requested changes, owner review, or
  more context.
- Use `code-review` to mutate source code during this phase.
- Overwrite test or evaluation evidence.

## Completion Criteria

- Validation evidence exists.
- Required checks pass or blocker is classified.
- Slice boundary validation passes or the responsible blocker is classified.
- `code-review` decision is recorded.
- State moves to `validated` only when mechanical validation passes and
  `code-review` does not request changes or owner review.
- Evidence records the integration SHA and coordinator identity used.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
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

- Use `assets/templates/validate.md.template` when creating the corresponding artifact.
