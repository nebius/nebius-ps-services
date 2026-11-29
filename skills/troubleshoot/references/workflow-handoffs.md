# Workflow Handoffs

## Agentic SDLC Diagnostic Mode

The coordinator invokes this skill for triage of each distinct issue. Triage
can confirm a sufficiently evidenced mechanical route without entering the
full diagnostic branch or fabricating `diagnosis-v3`. The existing classifier
ledger remains the only nested repair budget; diagnostic observations do not
become repair attempts. Consult the current remediation contract before retries.

When `sdlc-classify-failure` routes an active Agentic SDLC failure here:

- Operate as a conditional diagnostic branch, not a mandatory workflow phase.
- Preserve the failed evaluation, exact integration commit, environment
  identity, accepted criteria, fingerprints, stable blocker key, and repair
  budget.
- For prepared execution, use the registered private integration worktree.
  Before preparation, inspect only the event's phase-owned candidate evidence
  and read-only accepted project context; do not fabricate an integration
  checkout, plan or basis. Temporary diagnostic instrumentation must be
  explicitly scoped, reversible, uncommitted, removed before handoff, and absent
  from the final diff.
- Do not commit product fixes, change tests or specifications, weaken
  acceptance, invoke general `design`, or call an SDLC design, plan, or
  implementation phase directly.
- Return one `diagnosis-v3` to `sdlc-classify-failure`. The classifier remains
  authoritative for diagnosis validation, taxonomy, budget accounting,
  invalidation, and the next owner.
- The result must be exactly one of: localized implementation defect, plan defect, test
  defect, validation defect, evaluator defect, environment defect, specification gap, proven
  system-contract defect, missing decisive evidence, unresolved competing
  hypotheses, policy block, or human input.
- "No implementation bug found" is missing or unresolved evidence. It never
  becomes a design defect without positive causal proof.

For a blocked result, give the coordinator the
[operator handoff](report-delivery.md#blocked-handoff) alongside the existing
`diagnosis-v3`, using its retained evidence and owning budget. The coordinator
delivers the user-facing handoff with current scheduling and observed worker
state; the diagnostic agent does not infer those from stale task allocations.
This reporting requirement changes no diagnostic schema or recovery authority.

Use `validation_defect` for a proven mechanical artifact/check failure, including
after the first counted validation repair fails. Supply the complete causal
handoff below, bounded repair target, affected files and original regression
check. Return to classification without repairing the candidate here. The same
owner route and existing counters apply. `diagnosis-v3` is the sole active
contract; older records require a fresh supported run, not conversion.

Use `plan_defect` when the frozen executable plan command is the causal owner.
Preserve the failed producer receipt and prove the command correction against
unchanged product bytes and acceptance. Supply the complete causal diagnosis,
bounded plan target and original oracle; the classifier and plan owner control
counted repair and reviewed replacement. Never relabel it an implementation bug.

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
- Outside an active Agentic SDLC workflow, use `design` after causal proof
  and before implementation only for a design-scale remedy. Give `design`
  the proven causal chain, violated invariant, requirements, constraints,
  non-goals, fixed technologies, and regression oracle. `design` owns
  solution design and the `/plan` handoff; it must not reopen diagnosis or
  implement the change. Return the completed handoff to the appropriate
  implementation workflow, while `troubleshoot` retains verification and
  final causal reporting.
- Inside an active Agentic SDLC workflow, send the proven causal handoff to
  `sdlc-classify-failure` instead of calling general `design` or a design
  phase directly. The classifier must reload current state, record the
  failure class and retry accounting, and set `next_recommended_skill`;
  the SDLC coordinator then routes to the recorded design, plan, or other
  owning phase.
- In Agentic SDLC diagnostic mode, stop at the causal handoff. Emit
  `diagnosis-v3`, remove temporary instrumentation, and return to
  classification without entering `REMEDIATED`.

For SDLC, request admission through the existing shared transition helper's private
`diagnostic-admit --run-dir PATH --event PATH --questions PATH`. The questions
file contains a `questions` list of distinct `question` strings and scoped private
`evidence` paths. The current CLI adapter returns serial fallback because it
cannot verify effective per-child tool restrictions. Never substitute a role
name, local agent TOML or caller-authored capability JSON for native enforcement.
A host adapter with a live restriction observer may use the shared diagnostic
owner: normally two, maximum three assignments, at most 300 seconds or remaining
shared budget, no worktrees and the same native capacity pool as implementations.
It journals identities before capacity claims, reconciles exact terminal handles,
retains contradictions and charges the interval union once before diagnosis.
No helper classifies failure or spends a repair dispatch. The coordinator returns
one `diagnosis-v3`; unconfirmed termination or incomplete accounting blocks it.
