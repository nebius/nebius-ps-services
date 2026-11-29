---
name: sdlc-auto-steering
description: "Use only as part of the Agentic SDLC workflow; refresh private STEERING.md for an active objective-bound run from accepted revisions, specs, context, locked plans, fingerprints, or evidence before phase selection."
user-invocable: false
---

# SDLC Auto Steering

## Help

For `$sdlc-auto-steering --help` or `$sdlc-auto-steering -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-auto-steering` in Codex, `/sdlc-auto-steering` in Claude Code, or
`/skills:sdlc-auto-steering` in the Claude plugin. Dollar-prefixed skill examples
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

Refresh private runtime steering for an active Agentic SDLC run without
changing committed product-truth documents directly.

## When To Use

- `sdlc-start` accepts a changed revision of the run's bound accepted objective.
- `STEERING.md` has pending, stale, or conflicting entries.
- Requirements, design, project instructions, context, locked plan,
  fingerprints, or evidence changed and the active feature needs compact
  reminders before the next phase.
- The feature loop is about to enter planning, implementation, validation,
  tests, evaluation, document update, UAT, PR creation, or review.

## When Not To Use

- Do not use outside an active Agentic SDLC run.
- Do not use to author initial requirements or design.
- Do not use to decide the next SDLC phase directly; `sdlc-start` owns routing.
- Do not use as a cron job, daemon, workflow CLI, or hook orchestrator.
- Do not use to update committed README, changelog, or project docs; use
  `sdlc-update-documents`.

## Inputs

- Accepted objective ID, revision, digest, and immutable snapshot from
  `sdlc-start` intake.
- `docs/requirements.md`.
- `docs/design.md` when present.
- The active selected-project instruction file and latest verified
  `project-agent-instructions` state when present.
- Active run state under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- Existing `STEERING.md`.
- Current feature context pack, locked plan, fingerprints, checkpoint, and
  recent evidence.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- `docs/requirements.md`.
- `docs/design.md` when present.
- The active selected-project instruction file and latest verified
  `project-agent-instructions` state when present.
- `run.json`, `current-state.json`, `feature-queue.json`, `fingerprints.json`,
  `checkpoints/latest.json`, and the latest checkpoint.
- `objective.json` and the exact accepted immutable objective snapshot.
- `STEERING.md`.
- Current feature context pack and locked plan when present.
- Recent validation, test, evaluation, document-update, UAT, PR, review, or
  failure evidence relevant to the current feature.
- `assets/templates/STEERING.md.template` when creating or repairing steering.
- `assets/templates/auto-steering.json.template` when creating or repairing
  machine-readable steering state.

## Writes

- `STEERING.md` in the active private run directory.
- `steering/auto-steering.json` in the active private run directory.
- Steering fingerprint or summary fields in `fingerprints.json` when needed.
- A checkpoint or history note only through the coordinator handoff expected by
  `sdlc-start`; this skill does not bypass checkpoint ownership.

## Process

Use private `workflow_transition.py steering-inputs --run-dir PATH --execution ID`
with `--plan PATH` when applicable. Review the returned bounded input inventory,
resolve the ledger and execute its complete `ready_command` argv. Only the bound
coordinator may issue the receipt. Use the returned `working_directory`, which
is the selected project from the authorized run and remains inside its owned Git
scope. Planning, preparation and new worker admission
require its current immutable copy. Objective/spec/context/plan/decision evidence
changes invalidate readiness; timestamps, checkpoints and steering outputs are
excluded from input freshness. Resolved historical dispositions remain preserved.
Clock exclusion applies only to immediate scalar metadata of recognized owner
records and steering entries, plus leading Markdown metadata. Nested fields,
schema definitions, examples and unknown JSON records remain decision evidence,
even when named `updated_at` or `timestamp`.
Before first preparation or a replacement plan, supply that exact `--plan`; the
issued immutable receipt also owns the selected plan pointer used by hooks and
checks that omit it. Reissue after planning and validation sidecars are complete.

- Reload active state and existing steering before classifying anything.
- Append each pending accepted objective revision to the steering inbox exactly
  once. Link its objective ID, revision, digest, and snapshot pointer; store only a
  compact redacted summary, never raw prompt text, and redact secrets,
  credentials, private endpoints, customer data, raw logs, or other unsafe
  material.
- Consume normalized accepted objective revisions from the current non-terminal run.
  A distinct objective after completion starts a fresh run against current
  product truth. Completed execution is never reopened.
- Use Maintain Project Specs' statement-level interpretation, shared with every
  direct root-user prompt, to route each unresolved steering entry as one of:
  `runtime-only`, `requirements-change`, `design-change`,
  `project-agent-instructions-change`, `docs-update`, `resolved`,
  `superseded`, `rejected`, or `needs-human`.
- Treat `requirements-change` and `design-change` as routing requests for
  `sdlc-start`; do not let them become implementation truth until the owning
  product-truth document has been reconciled by Maintain Project Specs through
  its `sdlc-create-requirements` or `sdlc-create-design` adapter. Execution-only
  instructions and status/questions do not create specification changes.
- Treat `project-agent-instructions-change` as advisory unless the current user
  explicitly requested the separate mutation workflow. Only in that explicit
  case may `sdlc-start` route to `project-agent-instructions`; otherwise keep
  the recommendation nonblocking and continue under already-effective
  instructions. Never edit a project instruction file here.
- If execution is prepared or running, include its plan digest, integration
  identity, active wave, started assignments, and cleanup blockers in routing
  reminders. A product-truth or plan change must request `REPLAN_REQUIRED` and
  preserve existing resources; steering must never reset them.
- Derive compact active reminders from requirements, design, current feature,
  locked plan, context, evidence, and unresolved steering entries.
- Keep `STEERING.md` human-readable and keep `steering/auto-steering.json`
  machine-readable with the same pending disposition state.
- After both ledgers are durably updated, reconcile affected native writers
  and retire affected waves through the shared execution owner. Settle the
  objective's current canonical impact, prepare the distinct plan where material,
  and call private `resume-replanned` only when every basis is current. A justified
  no-effect revision may retain plan bytes; it still receives a fresh basis.
  Blocked steering keeps dispatch and promotion fenced.
- Return the requested routing signal for `sdlc-start` instead of invoking the
  next SDLC phase directly.

## Idempotency

- Rerunning with an unchanged accepted revision, specs, fingerprints, evidence, and steering
  must not duplicate inbox entries or reminders.
- Preserve append-only revision history unless an entry is redacted, superseded,
  or explicitly marked resolved.
- Replace compact active reminders with the newest derived set for the current
  feature instead of accumulating stale reminders.
- Keep resolved or superseded entries available as history, but do not inject
  them into the active reminder set.

## Failure Handling

- Missing active run state maps to `HUMAN_INPUT_REQUIRED` and routes to
  `sdlc-start`.
- Conflicting steering that cannot be resolved from product-truth docs maps to
  `needs-human`.
- Unsafe prompt content is redacted and classified with a safe summary; raw
  secrets or customer data must not be persisted.
- Product-truth drift routes to `sdlc-create-requirements` or
  `sdlc-create-design`. Project-instruction recommendations stay advisory
  unless the current user explicitly requested the separate mutation workflow.
- Documentation-only drift routes to `sdlc-update-documents`.

## Must Not

- Commit `STEERING.md` or private steering state.
- Edit `docs/requirements.md` or `docs/design.md`.
- Edit `AGENTS.md`, `AGENTS.override.md`, or a configured instruction fallback.
- Edit implementation code, tests, project README, changelog, or PR text.
- Use OS cron, background daemons, or hooks as the authoritative steering
  engine.
- Store secrets, tokens, private endpoints, customer data, or raw noisy logs in
  steering state.
- Inject the entire steering inbox into the parent context; inject only compact
  active reminders and unresolved routing decisions.

## Completion Criteria

- New accepted objective revisions are linked or safely summarized in `STEERING.md`.
- Every unresolved steering entry has a disposition.
- Active reminders are compact, current, and tied to the active feature.
- Machine-readable steering state agrees with `STEERING.md`.
- `sdlc-start` has enough information to choose exactly one next skill.

## SDLC Invariants

- Treat `docs/requirements.md`, `docs/design.md`, and any
  ownership-receipted v3 selected-project `AGENTS.md` as committed project
  truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner. Only
  `project-agent-instructions` creates, attaches, refreshes, adopts, or retires
  its v3-managed selected-project `AGENTS.md` tail.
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

- Active run and feature handled.
- Steering entries appended, redacted, resolved, superseded, or left pending.
- Active reminders created or refreshed.
- Routing request for `sdlc-start`, if any.
- Failure classification and next action when blocked.
- Confirmation that private steering state was kept out of committed project
  files.

## References

- Use `assets/templates/STEERING.md.template` when creating or repairing the
  human-readable steering ledger.
- Use `assets/templates/auto-steering.json.template` when creating or repairing
  machine-readable steering state.
