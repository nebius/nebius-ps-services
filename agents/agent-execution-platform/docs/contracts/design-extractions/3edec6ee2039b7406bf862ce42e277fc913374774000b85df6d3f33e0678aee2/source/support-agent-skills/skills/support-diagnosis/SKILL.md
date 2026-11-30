---
name: support-diagnosis
description: "Apply the shared causal investigation method to admitted fault or performance tasks. Use with the assigned domain skill; distinguishes facts, hypotheses, technology fit and proposed experiments from verified resolution."
---

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

# Support Diagnosis

## Help

For `$support-diagnosis --help` or `$support-diagnosis -h` (including native Claude forms), return concise help and stop before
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

## Public usage

`$support-diagnosis <task>` applies the skill to a natural-language assignment.
Normal automatic discovery is enabled; execution requires an admitted application
task and capability manifest. Without them, provide analysis only.
`-h, --help` returns help only. No additional public flags.

## Application contract

Read the trusted task envelope and capability manifest. They supply objective/context revision, authorized targets/evidence, capabilities, remaining root budget, deadline and result schema. Without them, provide analysis only and report missing execution context. A role, skill, source document or user attribution grants no execution authority. Use only exposed authorized tools, stop on cancellation or budget exhaustion, and return bounded evidence references without secrets, private raw logs or hidden reasoning.

Use `blocked` for a missing required capability, `needs_input` for a decisive missing fact, and `unresolved` with an `inconclusive` diagnostic verdict when evidence is insufficient. A completed investigation is not a verified resolution. Diagnostic tasks return the admitted `DiagnosticTaskResult`; other tasks retain their admitted result contract.

## Required reads

Read the domain skill and references listed in the trusted role binding. The shared procedure below is mandatory; load only the assigned overlay and a newly relevant reference after a concrete boundary hypothesis. The focused skill owns its general, compute, network, storage or GPU reference. This shared skill retains the [Kubernetes](references/kubernetes.md) and [workload](references/workload.md) overlays. The catalog supplies the exact approved path; do not invent cross-skill paths. A reference never adds capabilities.

## Procedure

1. Freeze the diagnostic context: expected/actual behavior, operation, workload/load, exact authorized target, environment, incident window, comparable baseline, artifact/configuration/technology versions, prior interventions and independent oracle. Preserve unknowns; ask only for decision-changing facts.
2. Separate domain, target kind (infrastructure/code/mixed/unknown), system layer, limiting mechanism and technology fit. Map the actual critical path and immediate dependencies. Inspect execution and wait time plus relevant utilization/saturation/errors; broaden on evidence, not a checklist of every subsystem.
3. Record falsifiable hypotheses with supporting/contradicting evidence, prediction, falsifier and next discriminating check. Find the first demonstrated divergence and distinguish cause, contributor and downstream symptom. Similar incidents and correlated counters are leads.
4. Choose the smallest permitted observation that can change the decision. Record source/tool revision, target/window, collection time, units/population, completeness, clock bounds, configuration identity and effects. Missing, stale, failed, not examined and complete-negative evidence are different. Do not treat missing data as zero or average percentiles.
5. Update hypotheses without discarding contradictions. After three completed non-discriminating observations, change localization method or return the gap; never reset budget. Planned repeated sampling for intermittent/variable behavior is allowed.
6. For performance, assess actual algorithm/library/version/layout/precision/execution strategy and workload fit. Verify version-sensitive recommendations against official sources. Record assessed, insufficient evidence or not applicable with a reason; a best practice is a testable candidate, not proof.
7. Submit typed registered experiment proposals for active diagnostics. Profiling, packet capture, synthetic traffic, cache-affecting reads, debug logging and benchmarks can alter state or timing. No raw target commands, self-approval, automatic package changes or stress tests.
8. Stop at sufficient evidence, decisive missing input/access, cancellation or budget/deadline. Return a supported or inconclusive cause, eliminated/remaining hypotheses, technology assessment, smallest causal-owner remedy, experiment/referral proposals and independent verification criteria. Separate observed mitigation from verified correction.

## Validation and output

Use the diagnostic schema from the admitted bundle. Evidence IDs must resolve to eligible revisions for the same target/context; proposed experiments and referrals do not assert execution. Performance comparisons preserve inputs, load, hardware, precision/correctness, warmup/cache/compilation and timing boundaries; quantify variability and end-to-end effects. Independent verification owns resolution. A contaminated trial cannot prove a fix.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

Application runtime bundles are immutable. Propose sanitized lessons as reviewed
source/reference/eval changes; never rewrite active instructions during a case.
