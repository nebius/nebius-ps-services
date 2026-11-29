---
name: sdlc-gui-test
description: "Use only as part of the Agentic SDLC workflow; control, observe, screenshot, and evaluate browser GUI behavior through the declared harness, using headless Playwright Test for web acceptance and optional isolated Playwright MCP exploration."
user-invocable: false
---

# GUI Test

## Help

For `$sdlc-gui-test --help` or `$sdlc-gui-test -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-gui-test` in Codex, `/sdlc-gui-test` in Claude Code, or
`/skills:sdlc-gui-test` in the Claude plugin. Dollar-prefixed skill examples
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

Control, observe, and evaluate browser UI behavior with durable local evidence.

## When To Use

- A feature or UAT evaluation requires browser UI interaction.
- Screenshots, accessibility snapshots, console notes, or network notes are needed.
- The design evaluation route says `sdlc-gui-test`.

## When Not To Use

- Do not use for non-browser TUI or CLI flows; use `sdlc-tui-test`.
- Do not use production data unless explicitly allowed.
- Do not mark pass without observable evidence.

## Inputs

- GUI acceptance criteria.
- App URL or startup method.
- Test data or account instructions.
- Feature design.
- Required harness and browser identity when the evaluation plan constrains
  them. `computer-use` is not interchangeable with Browser or Playwright when
  the acceptance contract explicitly requires human-like application control.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- Read `../worktree/references/workflow-contract.md` before this phase performs
  execution planning, reconciliation or any execution lifecycle operation.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Evaluation plan.
- Acceptance criteria.
- Existing Playwright config if any.
- UI routes and startup docs.

## Writes

- GUI evaluation report.
- Screenshots or accessibility snapshots.
- Console or network notes when available.
- Pass/fail result.

## Process

- Default required web acceptance to headless Playwright Test. Use a fresh
  owned process and context for each evaluation/UAT stage; record the actual
  Chrome version, headless mode, assertions, screenshots, trace, timestamps,
  target revision and cleanup outcome. Do not require native desktop capture,
  a visible window, a selected monitor or an unlocked screen for web tests.
- Keep optional agent exploration in a separate headless isolated Playwright
  MCP session. It does not replace repeatable acceptance assertions. Refresh
  DOM/accessibility snapshots before selecting targets in agent exploration;
  scripted tests use locator resolution, auto-waiting and explicit assertions.
- Honor an explicitly declared native-desktop acceptance contract separately;
  classify its availability independently and never substitute web evidence.
- Start or access the declared app environment. Keep fixture setup/recovery
  separate from product-owned behavior. Freeze the independent acceptance
  oracle before implementation; never copy it into product TDD tests.
- Perform the user journey.
- Capture screenshots at meaningful checkpoints.
- For data-backed GUI flows, correlate the GUI observation with an independent
  API, database, or service oracle when the acceptance plan requires it.
- Compare result to acceptance criteria and record reproduction steps for failures.

## Idempotency

- Use disposable test data where possible.
- Clean up created records when safe.
- Use unique test names when cleanup is not possible.
- Avoid relying on previous browser state. Always close owned browsers, even
  when retaining the application. Resume with a fresh process/context.
- Record interrupted stages as failed or unverified; preserve original artifacts.
- A laptop may lock, but must remain awake with the agent and runtime running.
  Claim locked-agent continuity only after observing a real agent start a new
  stage and collect evidence during an independently established lock interval.

## Failure Handling

- Missing app server maps to `ENVIRONMENT_DEFECT`.
- UI mismatch maps to `EVALUATION_DEFECT`.
- Broken selector with correct UI behavior maps to `TEST_DEFECT`.
- Missing acceptance criteria maps to `SPEC_GAP`.

## Must Not

- Use screenshots as the only interaction source when DOM or accessibility snapshots are available.
- Substitute Browser/Playwright evidence for a required `computer-use` harness.
- Mark a data-backed GUI flow PASS from screenshots alone when the acceptance
  plan requires an API, database, or service correlation.
- Store secrets in screenshots or reports.
- Use production data without explicit permission.

## Completion Criteria

- Browser flow was executed.
- The recorded harness and browser match the evaluation plan.
- Evidence exists.
- Acceptance criteria are pass/fail.
- Screenshots or snapshots are stored locally.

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

- No skill-local references are required by default; use project files and current official documentation as needed.
