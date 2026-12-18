# System Design Rules

## Using this skill

From the folder containing the architecture or ADR, run `$system-design-rules` with the
decision under review. Record accepted improvements and the evidence needed to verify
them.

`system-design-rules` is an implicit design-phase skill for evaluating system
designs, architecture proposals, ADRs, platform choices, API contracts, data
models, reliability plans, security posture, observability, cost, and ownership
before implementation.

It applies a refined 100-rule checklist selectively, based on risk and context,
so design review stays practical rather than ceremonial.

## Files

- `SKILL.md`: runtime contract, workflow, guardrails, and output shape.
- `agents/openai.yaml`: UI metadata and implicit invocation policy.
- `references/design-principles.md`: refined 100-rule system design checklist
  and decision worksheet.
- `evals/trigger-prompts.csv`: canonical should-trigger and should-not-trigger examples.
- `evals/process-cases.md`: supplemental workflow and runtime-check cases.

## Boundaries

- Use this skill for design decisions and architecture review before
  implementation.
- Use `brainstorm` for early open-ended ideation when the user wants discussion
  before a design review.
- Use `align` for project-wide changed-scope implementation alignment.
- Use `design` to author or revise a design; this skill reviews its architecture.
