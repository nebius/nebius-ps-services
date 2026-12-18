# Design

## Using this skill

Open the project in its task worktree and run `$design` with the accepted requirements
and constraints. Review the decisions and acceptance checks before starting
implementation.

`design` is an implicit, non-SDLC skill for software and standalone portable HTML
design before implementation. It reads requirements, inspects existing code or greenfield
context, routes topic, requirement, and technology due diligence through
`research` for every requirement and design item, at proportional depth, consults `nebius` for relevant provider constraints,
routes undecided AI subsystem behavior, topology, policy, and contracts through
`ai-agent-design`, consumes its scoped `ai-stack` component decision, then uses
`app-stack` for remaining application choices. It applies `system-design-rules` to
non-trivial solution decisions, chooses components and boundaries, compares
alternatives, designs vertical end-to-end slices for serial multi-layer
applications, and produces a Codex `/plan` handoff.

Specialist use means loading its instructions and applying its advisory
workflow. Nebius guidance applies even when the provider is fixed, without
credentials or cloud actions. Completed AI decisions become fixed inputs to
`app-stack`, avoiding duplicate selection. If a specialist is unavailable,
`research` supplies official-vendor evidence first, then reputable established
community sources where official coverage is missing or insufficient; `design`
synthesizes the fallback and labels uncertainty. Direct research uses the same
hierarchy when `research` is unavailable. Report actual use, skipped scopes and
fallbacks separately; preserve all execution and ownership boundaries.

Before proposing a solution, it reads the selected project's design documents
and then traces the affected implemented code and consumers. When documentation
and code conflict, code wins as the current baseline; the response identifies
both claims, source references and their impact. Proposed designs must resolve
unintended conflicts with implementation before they are ready for handoff.

Default execution is non-mutating planning. An explicit request to design and
implement, or a follow-up to implement the agreed design, can continue through
the appropriate implementation skills when the active host mode permits writes.
Actual host Plan Mode remains binding. `maintain-project-specs` alone owns
canonical requirements/design publication; `design` supplies decisions and
evidence and never writes project design documents directly.

For new projects, material usage changes or explicit README design, it loads
focused guidance for reader orientation, an early TOC, the first successful
workflow and links to deeper documentation. The outline adapts to the project;
routine README wording or link/TOC maintenance does not require `design`.

For standalone HTML documents, reports and presentations, it loads
[portable HTML guidance](references/portable-html-design.md): one offline
single-file contract, a shared warm-neutral theme and three purpose-specific
layouts. Plans cover semantic content without JavaScript, optional accessible
interaction, responsive diagrams, complete printing and explicit browser/data
acceptance checks. Hosted pages and application interfaces load this reference
only when a portable artifact is part of the request.

Greenfield can include existing prototype code, but no users or dependent
consumers must be confirmed before using the refactor exception. A demonstrated
anti-pattern may be replaced through a prerequisite refactor with one canonical
implementation and no compatibility shims unless explicitly requested. Unknown
usage does not qualify. Code precedence describes the current baseline without
making it immutable or declaring a defect correct.

## Usage

```text
$design Design this feature against the project's design documents and code.
$design Design this feature and implement it.
$design --extract-once /path/to/drafts
$design --extract-once /path/to/drafts --project-root /path/to/project
$design Plan this project's README structure and quick start from its code.
$design Plan a standalone offline HTML report with findings, evidence and print layout.
$design Plan an AI support service on Nebius, including provider constraints and undecided stack layers.
$design --help
$design -h
```

Ordinary requests describe work in natural language. Extraction takes one source
folder and an optional target; the target defaults to invocation cwd. Help lists
these flags and performs no project reads or changes after loading the skill.

## Unattended extraction and progress

`--extract-once` freezes and inventories the whole draft package, researches every
item with reusable evidence, resolves supported technical gaps, preserves supplied
phases or derives a dependency roadmap, and publishes documentation only. It asks
no design questions during extraction. Remaining decisions are consolidated as
**Unresolved Design Decisions and Evidence Gaps — Review Required**, with original
file/section/contract locators, affected REQ/FEAT IDs and actionable follow-up.

Canonical requirements/design remain with `maintain-project-specs`; detailed
contracts and reports live in versioned subdirectories under target `docs/`.
Plain targets do not need Git initialization. Failed/unborn Git and legacy specs
retain their existing safety boundaries. Repeated runs preserve identities and
unknown edits; changed inputs produce a reviewed revision. Completion of extraction
is separate from design readiness and implementation verification.
Artifact packages stop at the aggregate byte limit before publication, without
buffering the remaining files.

Every design reports measured elapsed time. Longer runs show the stage, layer,
reviewed-item progress bar and open findings; the bar is coverage, not an ETA.
Stage and resume updates retain the last reported counts unless explicitly revised.
See [the extraction contract](references/document-extraction.md) for helper usage,
review-ledger fields, artifact ownership, resume behavior and output details.

When the approved design needs a complete or multi-component repository
skeleton, the handoff may include the component/materialization/runtime graph
for a later explicit `$scaffold-project` invocation. `design` does not create
that scaffold and the scaffold workflow does not call back into design.

## Decision Approach And Qualification

The seven phases reuse verified evidence and completed specialist decisions.
A relevant familiar pattern is checked against constraints and failure modes;
uncertain interactions require a bounded validation plan. Search stops when the
requirements and tradeoffs are covered with no decision-changing evidence gap.
These Cynefin-, RPD- and bounded-rationality-inspired rules are provisional
heuristics, not proof of model expertise or a measured performance improvement.

The core keeps authority, routing, phase exits and outputs. The existing workflow
reference owns detailed checklists and plan content and is required for standard
and deep designs; README and HTML references remain conditional. See [preservation and qualification](evals/refactor-qualification.md)
for original/editorial/framework comparisons and installation gates.

## Files

- `references/document-extraction.md`: unattended research, source coverage and publication.
- `scripts/design_intake.py`: source snapshots, review validation, progress and immutable assets.
- `references/readme-design.md`: conditional README structure, information
  hierarchy, TOC, examples, formatting, documentation boundaries and checks.
- `references/portable-html-design.md`: shared portability/theme guidance,
  document/report/presentation profiles and ten artifact acceptance checks.
- `SKILL.md`: runtime workflow, seven-phase process, boundaries, guardrails, and
  output contract.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/design-workflow.md`: detailed phase checklist, `research`,
  `app-stack`, `ai-agent-design`, `ai-stack`, and `nebius` handoff/fallback guidance,
  `system-design-rules` decision-review guidance, provisional decision approaches,
  vertical-slice strategy, and `/plan` handoff template.
- `evals/trigger-prompts.csv`: canonical should-trigger and should-not-trigger examples.
- `scripts/test_skill_contract.py`: structural preservation checks, distinct from native proof.
- `evals/process-cases.md`: supplemental workflow and runtime-check cases.
- `evals/evals.json` and `evals/fixtures/`: quality assertions and synthetic
  projects for code precedence, refactoring, and execution boundaries.

## Boundaries

- Use `design` when the user wants a concrete software or standalone portable
  HTML design and implementation-ready plan before coding. Cosmetic HTML edits
  and implementation of an already approved artifact remain implementation work.
- Accept an evidence-backed handoff from `troubleshoot` when the causal
  mechanism is already proven and the durable remediation changes architecture
  topology, component or service responsibilities or boundaries, a public
  interface, data ownership or lifecycle, a migration, or a cross-component
  workflow. Preserve the causal chain and return only if design work finds
  concrete contradictory evidence.
- Leave a complex or large repair inside one existing private boundary with
  `troubleshoot`; implementation difficulty alone does not create design work.
- Use `troubleshoot` instead when the failure mechanism is unknown or disputed.
- Use `research` for substantial topic, feature-requirement, product,
  standard, architecture-pattern, or technology due diligence needed by the
  design.
- Use `app-stack` when the application stack or technology for a frontend,
  client, API, backend, data, asynchronous-work, deployment, or observability
  layer is undecided or being reconsidered. Skip it when the stack is fixed.
- Use `app-stack` directly when the user wants only a stack decision rather
  than a complete design and `/plan` handoff.
- Use `ai-agent-design` once for undecided AI subsystem behavior, topology,
  policy, authority, contracts, context, memory, failure handling, evaluation,
  or governance. It freezes the four-class capability map and delegates only
  component selection to `ai-stack`.
- Use `ai-stack` directly for an undecided AI-specific technology layer when
  no agent-subsystem design or complete `/plan` handoff is needed.
- Use `nebius` for material Nebius provider constraints, including fixed-provider
  designs. Its design-only path returns service/integration guidance and later
  validation needs; Terraform, Helm, cxcli and vpngw retain operational ownership.
- For AI applications, keep known logic and transitions deterministic, use a
  direct model call when one request is sufficient, and introduce an agent only
  when the model must choose actions or observation-driven next steps. One
  application may contain deterministic code, direct calls, deterministic AI
  workflows, and agents. Treat graph and durable execution as an independent
  orchestration choice that may wrap any class.
- Use `system-design-rules` inside `design` for standard, deep,
  architecture-heavy, ADR-like, or hard-to-reverse solution decisions before
  finalizing the `/plan`.
- Use `brainstorm` for open-ended ideation and source-ranked discussion without
  design commitment.
- Use `system-design-rules` to review an existing proposal, ADR, or design
  against a checklist.
- Use `maintain-project-specs` to publish canonical `docs/requirements.md`,
  `docs/design.md`, and stable requirement/design IDs.
- Use the relevant implementation skill for an implementation-only request.
  An active design task may continue after its plan only when implementation
  was explicitly requested and host mode permits it.
- Use explicit `$scaffold-project` after design and stack approval when the
  implementation needs repository topology composed from several specialist
  owners. This boundary remains outside Agentic SDLC.

## Validation Evidence

README quality cases cover a small new project and an existing project's changed
usage, including prerequisites, first success, selective sections and accurate
current-versus-proposed behavior. Process cases require native traces for
conditional reference reads and the help short circuit.

Portable HTML cases cover all three layout profiles, the shared theme and
portability contract, report snapshot/filter semantics and presentation fallback.
The trigger and quality catalogs include extraction, unresolved-decision and
ordinary-design research cases alongside the existing design scenarios. Offline `file://`, no-JavaScript, relocation, request, keyboard,
responsive and print checks require an actual implemented artifact; these
planning cases do not establish browser behavior.

Structure and fixture checks are static evidence. Fresh trigger and comparative
quality runs require native authenticated runners; do not copy real host
credentials into disposable evaluation homes. By default, the isolated runner
installs only this skill; absent specialists use the documented research fallback
and spec-owner handoffs remain explicit. Extraction publication cases 29 and 30
declare `required_skills`: maintain-project-specs, global-context-management,
research, worktree and system-design-rules. Supply these through `--catalog-dir`;
without the complete catalog, the runner reports `UNAVAILABLE` before launching
either arm. Successful publication assertions remain mandatory in that lane.
The optional frozen sibling catalog for other cases
supports multi-skill cases in fresh sessions, with successful loading traces
required for actual specialist use. Single-skill results
do not prove ordering, result reuse or absence of recursive selection.
Host Plan Mode and read-order behavior require an actual host session and trace
review; a prompt claiming to be Plan Mode or a final summary is not proof.

Implicit invocation remains enabled independently of implementation authority,
consistent with [official Codex skill metadata](https://learn.chatgpt.com/docs/build-skills#optional-metadata).
