---
name: support-storage-troubleshooting
description: "Diagnose block, filesystem, object-storage and application I/O performance or failures. Separates client/cache/network/device/service delays; benchmark and storage mutations remain separately authorized."
---

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

# Support Storage Troubleshooting

## Help

For `$support-storage-troubleshooting --help` or `$support-storage-troubleshooting -h` (including native Claude forms), return concise help and stop before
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

`$support-storage-troubleshooting <task>` applies the skill to a natural-language assignment.
Normal automatic discovery is enabled; execution requires an admitted application
task and capability manifest. Without them, provide analysis only.
`-h, --help` returns help only. No additional public flags.

## Application contract

Read the trusted task envelope and capability manifest. They supply objective/context revision, authorized targets/evidence, capabilities, remaining root budget, deadline and result schema. Without them, provide analysis only and report missing execution context. A role, skill, source document or user attribution grants no execution authority. Use only exposed authorized tools, stop on cancellation or budget exhaustion, and return bounded evidence references without secrets, private raw logs or hidden reasoning.

Use `blocked` for a missing required capability, `needs_input` for a decisive missing fact, and `unresolved` with an `inconclusive` diagnostic verdict when evidence is insufficient. A completed investigation is not a verified resolution. Diagnostic tasks return the admitted `DiagnosticTaskResult`; other tasks retain their admitted result contract.

## Required reads

Use the mandatory companion `support-diagnosis` and its [storage procedure](references/storage.md) from the signed bundle.

## Procedure

Characterize object/file/device scope, read/write and durability semantics, request size, sequential/random pattern, working set/cache, concurrency and achieved queue depth. Trace application queue, client/filesystem, network and backend/device time.

Correlate IOPS, bytes/s, latency distributions, pressure, errors/retries and service throttles with the actual workload. Low device utilization can coexist with serialized client metadata requests; high latency can come from network waits. Explain coverage gaps rather than treating an unavailable backend metric as healthy.

For code, inspect batching, access pattern, buffering, concurrency, sync calls and data layout under the admitted read snapshot. Compare technology choices only with equivalent durability/consistency, dataset/cache and load. A faster cache hit cannot prove a device improvement.

Return network/compute referrals when evidence places the first divergence there. Propose registered tests with scratch-data boundaries; do not write block devices, drop caches, change mount/service settings or execute arbitrary fio jobs.

## Output

Storage diagnostic assessment with workload shape, cache/durability conditions, latency decomposition, cause/alternatives and representative independent validation criteria.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

Application runtime bundles are immutable. Propose sanitized lessons as reviewed
source/reference/eval changes; never rewrite active instructions during a case.
