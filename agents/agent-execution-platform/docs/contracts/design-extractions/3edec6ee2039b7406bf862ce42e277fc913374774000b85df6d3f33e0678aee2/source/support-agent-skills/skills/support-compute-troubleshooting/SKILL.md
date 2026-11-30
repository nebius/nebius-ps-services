---
name: support-compute-troubleshooting
description: "Diagnose CPU, host memory, scheduling, quotas, NUMA and process execution or wait bottlenecks in code or infrastructure. Use for compute evidence; GPU kernels, storage services and fabric diagnosis have separate specialists."
---

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

# Support Compute Troubleshooting

## Help

For `$support-compute-troubleshooting --help` or `$support-compute-troubleshooting -h` (including native Claude forms), return concise help and stop before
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

`$support-compute-troubleshooting <task>` applies the skill to a natural-language assignment.
Normal automatic discovery is enabled; execution requires an admitted application
task and capability manifest. Without them, provide analysis only.
`-h, --help` returns help only. No additional public flags.

## Application contract

Read the trusted task envelope and capability manifest. They supply objective/context revision, authorized targets/evidence, capabilities, remaining root budget, deadline and result schema. Without them, provide analysis only and report missing execution context. A role, skill, source document or user attribution grants no execution authority. Use only exposed authorized tools, stop on cancellation or budget exhaustion, and return bounded evidence references without secrets, private raw logs or hidden reasoning.

Use `blocked` for a missing required capability, `needs_input` for a decisive missing fact, and `unresolved` with an `inconclusive` diagnostic verdict when evidence is insufficient. A completed investigation is not a verified resolution. Diagnostic tasks return the admitted `DiagnosticTaskResult`; other tasks retain their admitted result contract.

## Required reads

Use the mandatory companion `support-diagnosis` and its [compute procedure](references/compute.md) from the signed bundle.

## Procedure

Bind the process/container/host and interval. Separate on-CPU work, runnable delay and blocked time. Compare per-core/thread behavior with quota, throttle, pressure and workload signals; host-average utilization can hide a single busy thread or constrained container.

Use scoped evidence for memory capacity/reclaim/faults, bandwidth/locality and NUMA placement, virtualization and scheduler limits. Relate the first divergence to an application stack, runtime/allocator, cgroup/scheduler or physical path. Do not equate memory usage with a leak or a CPU percentage with causal saturation.

For code, inspect an authorized immutable snapshot and relevant CPU/off-CPU evidence; propose a bounded profile when necessary. Assess algorithm complexity, concurrency/locks, allocation, layout and vectorization only where supported. Refer storage/network wait questions with evidence and preserve unresolved alternatives.

## Output

Compute diagnostic assessment with execution-versus-wait decomposition, target/container limits, scope/units, causal-owner hypothesis, technology assessment and independent before/after oracle. Tuning affinity, quotas, clocks or runtime settings is a proposal through action policy.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

Application runtime bundles are immutable. Propose sanitized lessons as reviewed
source/reference/eval changes; never rewrite active instructions during a case.
