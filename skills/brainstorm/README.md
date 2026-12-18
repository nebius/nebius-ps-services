# Brainstorm

## Using this skill

From the project or design folder, run `$brainstorm` with the decision you need to make.
Compare the alternatives and carry the selected approach into `$design`.

`brainstorm` is an implicit, chat-only skill for exploring ideas before
implementation. It gathers only source-ranked context that is relevant to the
topic, question, or problem statement, challenges assumptions, and keeps facts,
hypotheses, tradeoffs, and open questions separated. For major design or
architecture decisions, it consults `design` and `system-design-rules` as
advisory context when those skills are installed and accessible. If gathered
sources conflict on a recommendation-changing point and source priority cannot
settle it, `brainstorm` uses bounded `research` for that exact conflict, then
returns to chat unless the user asks to switch workflows.

The skill is intentionally read-only during the brainstorming conversation. If
the user decides to implement, document, ticket, message, commit, or publish
something, the agent should first summarize the brainstorm and then switch to
the appropriate workflow skill.

## Files

- `SKILL.md`: runtime contract, source priority, guardrails, and output shape.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/source-priority.md`: detailed source-gathering rubric.
- `evals/trigger-prompts.csv`: canonical should-trigger and should-not-trigger examples.
- `evals/process-cases.md`: supplemental workflow and runtime-check cases.

## Boundaries

- `brainstorm` does not write context packs or SDLC state.
- `design` owns concrete design synthesis and `/plan` handoffs.
- `system-design-rules` owns formal checklist review of design proposals,
  ADRs, and architecture options.
- `global-context-management` owns complex implementation context hygiene after
  the user switches from discussion to execution.
