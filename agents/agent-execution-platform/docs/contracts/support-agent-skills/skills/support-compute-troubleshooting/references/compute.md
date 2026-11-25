# Compute investigation

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Use for CPU, host memory, runtime and scheduler hypotheses. Bind process/container/cgroup/VM/host identity and versions. Establish execution time versus runnable delay and blocked time. Compare per-core/thread load, quota/throttle intervals, queue length and pressure with the workload; host averages may conceal local limits.

Inspect capacity/reclaim/page faults separately from memory bandwidth/locality. A large resident set is not proof of a leak. NUMA placement, CPU affinity, PCIe locality, virtualization steal and frequency/thermal effects are hypotheses only when observed and relevant. Identify software locks, serialization, allocation and algorithmic work through admitted code/profile evidence.

Return the first demonstrated boundary and a falsifier. Refer network/storage wait rather than guessing a CPU fix. New profiling, stress, affinity/quota/clock or kernel changes require admission. [Linux PSI](https://docs.kernel.org/accounting/psi.html) helps characterize CPU/memory/I/O stalls; availability and cgroup semantics depend on the target kernel.
