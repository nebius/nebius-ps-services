---
name: support-network-troubleshooting
description: "Diagnose connection, DNS, transport, NIC, RDMA and fabric performance or failures for infrastructure and networked code. Separates client/server wait from network behavior; does not perform network changes or unapproved traffic tests."
---

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

# Support Network Troubleshooting

## Help

For `$support-network-troubleshooting --help` or `$support-network-troubleshooting -h` (including native Claude forms), return concise help and stop before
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

`$support-network-troubleshooting <task>` applies the skill to a natural-language assignment.
Normal automatic discovery is enabled; execution requires an admitted application
task and capability manifest. Without them, provide analysis only.
`-h, --help` returns help only. No additional public flags.

## Application contract

Read the trusted task envelope and capability manifest. They supply objective/context revision, authorized targets/evidence, capabilities, remaining root budget, deadline and result schema. Without them, provide analysis only and report missing execution context. A role, skill, source document or user attribution grants no execution authority. Use only exposed authorized tools, stop on cancellation or budget exhaustion, and return bounded evidence references without secrets, private raw logs or hidden reasoning.

Use `blocked` for a missing required capability, `needs_input` for a decisive missing fact, and `unresolved` with an `inconclusive` diagnostic verdict when evidence is insufficient. A completed investigation is not a verified resolution. Diagnostic tasks return the admitted `DiagnosticTaskResult`; other tasks retain their admitted result contract.

## Required reads

Use the mandatory companion `support-diagnosis` and its [network procedure](references/network.md) from the signed bundle.

## Procedure

Identify endpoint pair, namespace, direction, path/transport, load/concurrency, message size and measurement phase. Split code, infrastructure or mixed scope. A prompt naming networking chooses an initial investigation scope, not the final cause.

For code, locate DNS/pool/connect/TLS/server/transfer/serialization/retry and CPU waits on the critical path; do not sum overlapping spans. For infrastructure, compare endpoint/host/NIC/path/fabric signals with a healthy peer under comparable load. Match goodput, RTT and reset-aware error rates by time and direction.

Interpret link rate versus useful bytes/s, queues, retransmits, ECN/PFC and RDMA counters with their actual units, semantics and denominator. Missing switch metrics are unknown; ICMP success does not prove application health. For collectives, coordinate rank-arrival and GPU–NIC path evidence before declaring a fabric cause.

If the boundary is client code, storage or CPU scheduling, return that evidence and a focused referral; do not force a network fix. Verify actual transport/version documentation before suggesting settings. Packet capture, active traffic and debug changes require effect-based admission.

## Output

Diagnostic assessment with path/phase, evidence and coverage, competing explanations, causal-owner boundary, technology fit and one discriminating next step. Do not recommend buffer/MTU/ECN/PFC changes from a single graph.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

Application runtime bundles are immutable. Propose sanitized lessons as reviewed
source/reference/eval changes; never rewrite active instructions during a case.
