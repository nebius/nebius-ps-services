---
name: support-gpu-performance-troubleshooting
description: "Diagnose GPU workload, kernel, memory-transfer and collective performance using timeline and profiler evidence. Covers code and infrastructure; low utilization alone is insufficient and profiling or tuning requires separate admission."
---

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

# Support Gpu Performance Troubleshooting

## Help

For `$support-gpu-performance-troubleshooting --help` or `$support-gpu-performance-troubleshooting -h` (including native Claude forms), return concise help and stop before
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

`$support-gpu-performance-troubleshooting <task>` applies the skill to a natural-language assignment.
Normal automatic discovery is enabled; execution requires an admitted application
task and capability manifest. Without them, provide analysis only.
`-h, --help` returns help only. No additional public flags.

## Application contract

Read the trusted task envelope and capability manifest. They supply objective/context revision, authorized targets/evidence, capabilities, remaining root budget, deadline and result schema. Without them, provide analysis only and report missing execution context. A role, skill, source document or user attribution grants no execution authority. Use only exposed authorized tools, stop on cancellation or budget exhaustion, and return bounded evidence references without secrets, private raw logs or hidden reasoning.

Use `blocked` for a missing required capability, `needs_input` for a decisive missing fact, and `unresolved` with an `inconclusive` diagnostic verdict when evidence is insufficient. A completed investigation is not a verified resolution. Diagnostic tasks return the admitted `DiagnosticTaskResult`; other tasks retain their admitted result contract.

## Required reads

Use the mandatory companion `support-diagnosis` and its [GPU procedure](references/gpu.md) from the signed bundle.

## Procedure

Bind workload shapes/dtypes/layout, batch/concurrency, GPU/topology, framework/library/driver versions, rank count and precision tolerance. Compare user-visible latency/throughput with an equivalent baseline.

Read an application/framework timeline first: input/CPU starvation, launch/allocation/synchronization, host-device copies, kernels, collectives and rank arrival. Request detailed kernel profiling only for a localized hypothesis. A low GPU percentage, long collective or hot kernel does not alone identify the cause.

For kernel work, inspect actual selected implementation and relevant memory/compute ceilings, traffic/reuse, occupancy and stalls. Assess library/algorithm selection, batching/fusion/tiling/layout or distribution as candidates. Check numerical correctness and end-to-end effects; higher occupancy, lower precision, sharding and custom kernels are not universal improvements.

For distributed work distinguish rank imbalance, overlap, message shape and transport/topology. Refer a focused network, storage or compute question while retaining the workload oracle. Existing profile artifacts can be read; collecting profiles or benchmarks is effectful and must use the registered proposal path. Profiler replay/clock/cache/serialization effects cannot be used as uninstrumented baseline timing.

When the incident suggests a device-imposed limit, correlate existing GPU error/ECC/Xid evidence, power/thermal limits, clock-event reasons and negotiated PCIe/NVLink state with the same workload interval and a comparable healthy peer. Distinguish cumulative counters from interval events and supported fields from unavailable ones; a power cap or idle clock alone is not a fault. Keep this a bounded passive screen. Resets, clock/power changes, stress tests and active diagnostics require separate effect admission.

## Output

GPU diagnostic assessment with critical-path evidence, localized mechanism and uncertainty, technology comparison, exact missing measurement and independent performance/correctness oracle. Distinguish a microbenchmark gain from a workload resolution.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

Application runtime bundles are immutable. Propose sanitized lessons as reviewed
source/reference/eval changes; never rewrite active instructions during a case.
