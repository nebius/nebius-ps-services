# Workload diagnostic focus

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Align workload configuration, software revision, input shape/batch, concurrency, placement and measurement interval. For training, distinguish input starvation, compute, synchronization, checkpointing and imbalance. For inference, distinguish queue delay, scheduling, prefill, decode, memory pressure and client behavior. For Slurm, separate allocation/scheduling state from job/rank failure. Compare equivalent trials; warmup, caching and changed inputs can invalidate performance claims. Return a bounded experiment proposal rather than starting a load generator or scheduler job.
