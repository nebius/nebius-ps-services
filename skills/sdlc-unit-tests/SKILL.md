---
name: sdlc-unit-tests
description: "Use only as part of the Agentic SDLC workflow; after validation, run applicable unit, integration, component, contract, regression, and mock behavior tests for the feature and planned end-to-end slice."
user-invocable: false
---

# Unit Tests

## Help

For `$sdlc-unit-tests --help` or `$sdlc-unit-tests -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-unit-tests` in Codex, `/sdlc-unit-tests` in Claude Code, or
`/skills:sdlc-unit-tests` in the Claude plugin. Dollar-prefixed skill examples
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

Answer whether the code behaves correctly against the feature tests and acceptance criteria.

## When To Use

- Validation has passed and feature tests need to run.
- Regression or integration tests are required by design.
- A test failure needs classification and evidence.

## When Not To Use

- Do not use to approve real-world behavior; use `sdlc-evaluate` after tests.
- Do not use to delete or weaken tests.
- Do not use to modify requirements or design.

## Inputs

- Current feature ID.
- Test files created or selected by `sdlc-tdd`.
- Locked plan.
- Project test tooling.
- Active execution coordinator and exact integration HEAD.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Test configuration.
- Test files.
- Feature design.
- Locked plan and its End-To-End Slice when present.
- Acceptance criteria.
- Existing test conventions.

## Writes

- `evidence/<execution-id>/tests.md`.
- Coverage notes if available.
- Failure classification.

## Process

- Use `assets/templates/tests.md.template` for evidence.
- Run from the registered integration worktree after verifying its branch, Git
  common directory, exact recorded HEAD, and cleanliness. Record that SHA in
  evidence and reject stale results from worker or project checkouts.
- Run focused feature tests first.
- Run nearby regression tests.
- Run integration or component tests required by design.
- When the locked plan defines an end-to-end slice, run or record the tests that
  prove the slice's cross-layer validation target and layer contracts. If the
  available suite cannot prove the slice, classify the gap instead of marking
  the feature tested.
- Run broader suite only when feasible.
- Record commands and outcomes.

## Idempotency

- Rerunning tests updates evidence.
- Do not duplicate tests.
- Do not skip failed tests without classification.

## Failure Handling

- Production behavior failure maps to `IMPLEMENTATION_DEFECT`.
- Incorrect test expectation maps to `TEST_DEFECT`.
- Missing service or dependency maps to `ENVIRONMENT_DEFECT`.
- Design mismatch maps to `DESIGN_DEFECT`.

## Must Not

- Delete or weaken tests to pass.
- Treat flaky tests as pass without evidence.
- Overwrite evaluation results.

## Completion Criteria

- Required tests pass.
- Planned slice coverage passes or the blocker is classified.
- Evidence file exists.
- Failures are classified if not passing.
- State moves to `tested`.
- Evidence is bound to the current coordinator integration SHA.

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

- Use `assets/templates/tests.md.template` when creating the corresponding artifact.
