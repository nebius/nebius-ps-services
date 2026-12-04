# Proven repair handoffs

Historical SDLC classifier and coordinator integrations are archived and cannot
be invoked. Preserve historical records and ownership; ordinary diagnosis does
not restart or modify those workflows.

A localized implementation handoff must record expected and observed behavior,
the stable blocker and exact regression oracle, earliest divergent component,
operation, and source boundary, violated invariant and causal chain, affected
files and bounded repair target, counterfactual, alternatives eliminated,
confidence, required regression test, evidence references, and constraints to
preserve. It defines the bug and repair boundary, not a speculative patch.

- Classify the proposed remedy before editing as either a localized
  invariant restoration or a design-scale change.
- A design-scale remedy changes at least one system contract: architecture
  topology; component or service responsibilities or boundaries; a public
  interface; data ownership or lifecycle; a migration; or a cross-component
  workflow. Implementation size, algorithmic complexity, concurrency
  difficulty, or a large rewrite inside one existing private boundary does
  not make a repair design-scale.
- Use `design` after causal proof
  and before implementation only for a design-scale remedy. Give `design`
  the proven causal chain, violated invariant, requirements, constraints,
  non-goals, fixed technologies, and regression oracle. `design` owns
  solution design and the `/plan` handoff; it must not reopen diagnosis or
  implement the change. Return the completed handoff to the appropriate
  implementation workflow, while `troubleshoot` retains verification and
  final causal reporting.
