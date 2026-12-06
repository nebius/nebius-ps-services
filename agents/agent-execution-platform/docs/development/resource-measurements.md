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
The separate child-process owner below supplies deadline and cleanup custody;
trusted workload identity still belongs to a future protected observer.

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

## Fixed child-process custody

Construct and retain `resource_measurement_process.CgroupMeasurementProcess`
before calling its one-shot `capture`. The constructor takes the same directory,
expected device/inode tuple and 1–1000 ms read budget. The default capture timeout
is 1000 ms, with an exact integer range of 1–5000 ms. Cancellation accepts a
`threading.Event`. This synchronous owner belongs in the caller's appropriate
execution thread; it does not add a periodic sampler or application route.

The owner launches only the fixed installed private module using the current
interpreter with `-I -B`, an empty environment, closed inherited descriptors and a
new process session. It accepts no command, module, callback or environment
override. The closed JSON request is at most 8 KiB. Nonblocking pipes cap combined
stdout and discarded stderr at 256 KiB. Duplicate/unknown keys, invalid types,
inconsistent settings/tables, identity mismatches and invalid monotonic capture
bounds are unavailable. The parent sets partial/unqualified flags itself.
Lifecycle calls use a nonblocking ownership lock: concurrent captures reject, and
`stop` returns false while another lifecycle call owns the process. They cannot
overwrite its handle or close descriptors used by an active call.

A capture returns only after validation, direct-child reaping and observed
process-group absence. Timeout or cancellation stops accepting results and starts
bounded TERM/KILL cleanup. The default cleanup budget is 500 ms; `stop` accepts
1–1000 ms per attempt. Cleanup may outlive capture authority. A signal delivery
or direct-child exit is insufficient proof of termination of the whole group.
Capture rechecks deadline and cancellation after cleanup before returning data.

If cleanup remains unconfirmed, `MeasurementCleanupPending.owner` retains the
exact process owner and its remaining descriptors. Keep it and retry `stop`;
that method cannot launch another measurement. No healthy fallback or resource
reservation release follows from uncertainty. Process creation and
uninterruptible kernel IO can exceed intended deadlines, so this is no physical
hard-termination guarantee. A confirmed stopped child also does not qualify the
measured workload's containment or cleanup.

Actual local process tests exercise the fixed installed-module command and
separate controlled fault children for blocked IO, cancellation, output bounds,
child failure, descendants and retained cleanup. Fault children are test setup,
not a production callback interface. The wheel smoke executes the fixed child
against bounded file fixtures from an isolated installed environment. These
remain file/process evidence, not genuine cgroup or runtime qualification.

Interface semantics follow the
[Linux cgroup-v2 documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html).
Process and clock limits follow Python's
[subprocess](https://docs.python.org/3.13/library/subprocess.html) and
[monotonic time](https://docs.python.org/3.13/library/time.html#time.monotonic)
contracts.
