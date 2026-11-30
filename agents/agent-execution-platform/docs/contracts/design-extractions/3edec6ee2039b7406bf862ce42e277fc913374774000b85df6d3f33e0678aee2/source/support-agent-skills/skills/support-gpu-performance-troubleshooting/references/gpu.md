# GPU performance investigation

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Bind workload/shape/dtype/layout, batch/concurrency, precision tolerance, GPU/CPU/topology, framework/library/driver versions and ranks. Start with user-visible timing and an application timeline: input/CPU waits, launches/allocations/synchronization, transfers, kernels and collectives. A low sampled utilization does not establish kernel inefficiency.

When the incident suggests a device-imposed limit, correlate existing GPU error/ECC/Xid evidence, power/thermal limits, clock-event reasons and negotiated PCIe/NVLink state with the same workload interval and a comparable healthy peer. Distinguish cumulative counters from interval events and supported fields from unavailable ones; a power cap or idle clock alone is not a fault. Keep this a bounded passive screen. Resets, clock/power changes, stress tests and active diagnostics require separate effect admission.

Only after localization inspect actual kernel/algorithm selection, relevant arithmetic intensity and hardware ceilings, traffic/reuse, occupancy and stalls. High occupancy is not a goal by itself. GEMM alternatives may include supported algorithm/layout choices, grouped/batched execution or specialization; benchmark actual shapes and accuracy requirements. A library may already use tiling, and sharding adds communication.

For distributed workloads compare per-rank arrival/work and overlap with collective timing and actual transport/topology. A long collective can reflect a late rank. Ask network, storage or compute specialists a bounded evidence question; do not force fabric remediation.

Read existing profiles passively. New profile/benchmark collection requires a registered action. Record replay, serialization, cache/clock and instrumentation effects; do not use instrumented wall time as uninstrumented end-to-end performance. Control warmup/compilation, timing/synchronization, cache, load and precision; report variability, correctness and end-to-end effect.

Sources: [GPU health/clock-event semantics](https://docs.nvidia.com/deploy/nvidia-smi/index.html), [Nsight triage](https://docs.nvidia.com/nsight-compute/ComputeTriage/), [profiling effects](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html), [cuBLAS](https://docs.nvidia.com/cuda/cublas/index.html), [CUTLASS](https://docs.nvidia.com/cutlass/latest/overview.html), [PyTorch profiler](https://docs.pytorch.org/docs/stable/profiler.html), [NCCL](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/troubleshooting.html). Check the actual installed versions; these links are not pinned deployment recommendations.
