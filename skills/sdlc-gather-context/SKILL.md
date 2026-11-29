---
name: sdlc-gather-context
description: "Use only as part of the Agentic SDLC workflow; gather technical, product, vendor, internal, codebase, layer, and test evidence into a compact feature-specific context pack before design or implementation."
user-invocable: false
---

# Gather Context

## Help

For `$sdlc-gather-context --help` or `$sdlc-gather-context -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-gather-context` in Codex, `/sdlc-gather-context` in Claude Code, or
`/skills:sdlc-gather-context` in the Claude plugin. Dollar-prefixed skill examples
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

Gather only the context needed for one feature and produce a compact context pack for design and planning.

## When To Use

- A `REQ-*` or `FEAT-*` needs technical context before design.
- Vendor, internal, codebase, or test facts may affect implementation.
- A design or plan is blocked by missing context.

## When Not To Use

- Do not use to make design decisions without evidence.
- Do not use to implement code.
- Do not use to dump raw webpages, Slack threads, or logs.

## Inputs

- One `REQ-*` or `FEAT-*`.
- Relevant requirement or feature block.
- User-provided links or references.
- Existing design block when present.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- `docs/requirements.md`.
- `docs/design.md` if present.
- Relevant source files, tests, README, architecture docs, and layer boundary
  contracts when the feature spans serial application layers.
- Local source, contracts and tests first; official vendor docs resolve external facts.
- Internal Confluence, Slack, Jira, GitHub, or MCP resources when available.

## Writes

- `context/FEAT-*.context.md`.
- Context fingerprint, source list, and open context questions.

## Architecture Statistics

Refresh the source-bound architecture inventory through the private owner in
`../worktree/references/statistics.md`. Preserve declared and observed facts,
stable component IDs, source digests and explicit disagreements/gaps. Known
architecture does not depend on completed task planning.

## Process

- For a document program, inventory supplied implementation phases, package
  dependencies and exit/qualification gates under
  `../worktree/references/phase-planning.md`. Distinguish installer stages and
  external prerequisites. If implementation phases are absent, report that
  fact and the outcome/dependency evidence needed by the design adapter.

- Record missing prerequisites with their consuming task or boundary. Distinguish
  inputs needed to implement and test behavior from outputs that implementation
  must produce and prerequisites for later integration. Preserve required early
  feasibility checks and uncertainty; absent built artifacts do not themselves
  block the work responsible for building them.

- Use `assets/templates/context-pack.md.template` when creating a context pack.
- Identify technologies and vendors used by the feature.
- Read local code, contracts and tests first. Use connected organizational context
  only for unresolved organizational questions; invoke `research` for bounded
  external facts with primary documentation. Return evidence to this adapter;
  research never writes the SDLC context pack or starts another coordinator.
- Summarize only facts that affect design or implementation.
- For serial multi-layer features, gather the facts needed to design one
  vertical slice: existing layer owners, API or command contracts, data or
  persistence contracts, boundary contracts, fixtures, integration seams, and
  observed gaps between layers.
- Record exact versions, APIs, constraints, unresolved risks, and design implications.

## Idempotency

- If context sources and feature requirements are unchanged, reuse the context pack.
- If sources changed, update the context pack and mark affected design blocks stale.

## Failure Handling

- If official docs are unavailable, state that the behavior could not be verified.
- If internal docs conflict with vendor docs, record the conflict and prefer official docs unless internal platform behavior overrides it.
- If context is insufficient, mark `CONTEXT_GAP`.

## Must Not

- Implement code.
- Create design decisions without evidence.
- Store secrets or private tokens in context packs.
- Use unofficial sources when official docs are available.

## Completion Criteria

- Context pack exists.
- Important facts have source traceability.
- Layer and boundary facts are recorded when the feature likely spans a
  vertical slice.
- Design implications and open blockers are explicit.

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

- Use `assets/templates/context-pack.md.template` when creating the corresponding artifact.
