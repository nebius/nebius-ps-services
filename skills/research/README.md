# Research

## Using this skill

From the relevant project or design context, run `$research` with a specific question
and constraints. Use the cited primary sources and unresolved evidence when making the
decision.

`research` is an implicit, read-only skill for senior-engineer technical due
diligence on one focal subject or disputed claim. It investigates technologies,
protocols, RFCs, APIs, frameworks, products, architecture patterns, and feature
requirements. It inspects relevant repository evidence, then searches internal
connectors only for unresolved organizational context. It verifies technical
claims against authoritative external sources, compares alternatives and
produces actionable recommendations for design decisions.

Research effort uses adaptive checkpoints: start with the named evidence gaps,
retrieve a small relevant batch, reuse results, and expand only when uncertainty
could change the answer. Stop early when supported; respect explicit hard
limits and state uncertainty when further retrieval cannot resolve it.

For substantial public synthesis, the skill can use Tavily Research with a
sanitized brief and explicit supported model. It retains ownership of source
ranking and recommendations, verifies decisive original sources, and prevents
duplicate jobs after ambiguous completion. One job cannot guarantee internal
query/page counts or spending limits. Narrow questions retain direct
documentation/Search/Extract routing. See the
[methodology](references/research-methodology.md) for examples and failure handling.

The skill is intentionally not a generic Q&A helper. A useful research pass
continues from "what is this?" to "why does it exist?", "how does it work?",
"when should we use it?", "when should we avoid it?", and "what tradeoffs
matter?".

## Files

- `SKILL.md`: runtime contract, source priority, workflow, guardrails, and
  output contract.
- `agents/openai.yaml`: UI metadata with matching local and conditional internal
  source intake, and implicit invocation policy.
- `references/research-methodology.md`: detailed source-ranking and research
  workflow guidance.
- `evals/trigger-prompts.csv`: canonical should-trigger and should-not-trigger examples.
- `evals/process-cases.md`: supplemental workflow and runtime-check cases.

## Boundaries

- `research` does not implement code, create plans, write docs, open tickets,
  commit, publish, or mutate external systems.
- Internal Slack, Confluence, MCP, and app-tool access is read-only source
  retrieval for research. Missing internal access must be reported as a source
  gap, not filled with assumptions.
- Internal sources own organization-specific guidance; vendor docs and primary
  sources own upstream technical behavior unless there is a documented local
  fork, wrapper, configuration override, or tested environment-specific result.
- `brainstorm` owns open-ended chat-first ideation before deep research.
- `design` owns solution design and `/plan` handoff after research findings are
  available.
- `app-stack` owns technology selection for application layers, and `ai-stack`
  owns technology selection for AI layers. `research` provides scoped due
  diligence on one focal technology or recommendation-changing claim to either
  workflow.
- `system-design-rules` owns checklist-style review of an existing proposal.
- `maintain-project-specs` owns canonical requirements and design publication.

## Design evidence coverage

Design calls research for every requirement and design item, including small
source-free designs, at proportional depth. Related items share evidence.
Return item-level provenance, version/date applicability, contradictions and
uncertainty; local intent is distinct from vendor behavior. During unattended
extraction, return unresolved questions as findings to design instead of asking
the user. Design owns decisions, canonical handoff and progress reporting.
