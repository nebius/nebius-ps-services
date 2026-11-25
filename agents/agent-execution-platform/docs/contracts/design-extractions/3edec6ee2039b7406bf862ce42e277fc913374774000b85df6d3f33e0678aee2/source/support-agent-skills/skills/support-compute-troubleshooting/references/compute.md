# Compute investigation

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Use for CPU, host memory, runtime and scheduler hypotheses. Bind process/container/cgroup/VM/host identity and versions. Establish execution time versus runnable delay and blocked time. Compare per-core/thread load, quota/throttle intervals, queue length and pressure with the workload; host averages may conceal local limits.

Inspect capacity/reclaim/page faults separately from memory bandwidth/locality. A large resident set is not proof of a leak. NUMA placement, CPU affinity, PCIe locality, virtualization steal and frequency/thermal effects are hypotheses only when observed and relevant. Identify software locks, serialization, allocation and algorithmic work through admitted code/profile evidence.

Return the first demonstrated boundary and a falsifier. Refer network/storage wait rather than guessing a CPU fix. New profiling, stress, affinity/quota/clock or kernel changes require admission. [Linux PSI](https://docs.kernel.org/accounting/psi.html) helps characterize CPU/memory/I/O stalls; availability and cgroup semantics depend on the target kernel.
