# Private resource measurements

`ai_support.resource_measurements.read_cgroup_measurements` reads one explicitly
selected directory and expected device/inode tuple. It is a file-measurement
primitive for a future protected node observer. It does not locate a workload,
authenticate an input pin, establish cgroup filesystem provenance or create a
trusted `ResourceObservation`. There is no CLI, HTTP endpoint or sampling loop.

The reader opens every directory component and fixed file without following
symlinks, accepts only regular measurement files, and closes its descriptors on
all exits. It requires a domain cgroup, bounds paths to 64 components and 4096
characters, and reads at most 16 KiB per file. A capture reads a fixed 12 files
and rechecks the five enforcement/type settings. The default deadline is 250 ms,
with an exact integer maximum of 1000 ms. Deadline and cancellation checks are
cooperative between operations; synchronous filesystem IO can still block.
A later trusted execution owner must provide stronger custody where needed.

The result retains charged memory, local finite/unlimited memory and PID limits,
CPU quota/period, effective CPU ranges, gauges and raw tables. It is immutable,
hidden from its default representation, always `completeness="partial"`, and
always `qualified_for_runtime=False`. Zero populated processes does not prove
complete containment or permit storage cleanup or reservation release. Sequential
file reads do not form an atomic kernel snapshot, and rechecking a setting does
not prove it never changed temporarily during the capture.

`compare_cgroup_counters` requires matching directory identity/settings,
non-overlapping monotonic capture intervals and matching counter-table keys.
It compares only documented cumulative CPU, memory-event and PID-event counters.
Unknown fields remain raw. `memory.stat` mixes gauges and counters and stays raw;
current memory/PID usage and populated/frozen state are not cumulative counters.
A known counter decreasing is unavailable, without a reset-to-zero fallback.
The result contains raw deltas and capture timing, with the same partial,
unqualified status. It does not derive a CPU throttling ratio or pressure state.
Event-counter subtree coverage depends on mount settings such as
`memory_localevents` and `pids_localevents`, which this reader does not inspect.

The caller must still establish source incarnation, node/Pod/CRI identity,
resource generation and current registration. Complete ancestor visibility,
effective limits/headroom, node capacity, filesystem byte/inode allocations,
deleted-open files, gVisor containment and independent termination remain open.
This primitive neither sums overlapping scopes nor evaluates resource policy.

Focused temporary-directory tests exercise the actual reader and comparison,
including changing inputs, malformed content, symlinks, special files,
cancellation and descriptor cleanup. They prove file handling only. They do not
prove Linux resource enforcement, genuine cgroup membership or RM-05/RM-06.

Interface semantics follow the
[Linux cgroup-v2 documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html).
