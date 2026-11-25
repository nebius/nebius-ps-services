# Workload diagnostic focus

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Align workload configuration, software revision, input shape/batch, concurrency, placement and measurement interval. For training, distinguish input starvation, compute, synchronization, checkpointing and imbalance. For inference, distinguish queue delay, scheduling, prefill, decode, memory pressure and client behavior. For Slurm, separate allocation/scheduling state from job/rank failure. Compare equivalent trials; warmup, caching and changed inputs can invalidate performance claims. Return a bounded experiment proposal rather than starting a load generator or scheduler job.
