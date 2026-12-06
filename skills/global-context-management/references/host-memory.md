# Host Memory Headroom

Use the memory available on the current execution host, in binary GiB
(1 GiB = 1,073,741,824 bytes). Check before workloads, monitor throughout owned
work and after cancellation, and close the monitor at task end.

| Available headroom | Required response |
| --- | --- |
| More than 4 GiB | Continue normally. |
| At most 4 GiB, more than 2 GiB | Warn the user; continue the task and launches. |
| At most 2 GiB | Stop owned work safely, preserve progress and report the shortage. |
| Unknown/unreliable | Report unavailable measurement; pause heavy work. |

At the stop floor, say: "The host is running out of memory; I stopped my work
to protect the remaining headroom." Only lightweight communication, diagnosis
and safe cleanup continue until headroom exceeds 2 GiB. Resume from preserved
state; warn while headroom is at or below 4 GiB. Do not reset workflow evidence
or repair budgets. Native pressure is advisory; it does not impose a second
stop threshold above 2 GiB.

## Commands

Run these helpers from the reviewed source or installed skill directory using
Python 3.11 or later. No package installation or external service is required.
These are helper commands, not additional public skill invocation flags.

```bash
python3 -B scripts/host_memory.py snapshot
python3 -B scripts/host_memory.py watch --seconds 300
python3 -B scripts/host_memory.py run -- python3 -B path/to/test_suite.py
python3 -B scripts/host_memory.py check-policy --instructions /absolute/AGENTS.md
```

- `snapshot`: one bounded observation; warning exits 0, critical/unknown 75.
- `watch --seconds N`: read-only monitoring for 0 < N <= 43200 seconds;
  reports status transitions to stderr. Warning continues; critical/unknown
  exits 75. The caller must observe the result and stop owned external work.
  An unobserved background watcher does not enforce anything.
- `run -- COMMAND...`: check before launch and about once a second while the
  foreground command runs. Warning admits and continues work. Critical/unknown
  stops the exact owned process group and returns 75. Normal completion retains
  the command's exit code; launch failure returns 127, supervisor/cleanup failure
  70, cancellation 130. Child exit codes can overlap these codes; inspect the
  bounded status messages as well. Command output remains the caller's output.
- `check-policy --instructions PATH`: read-only focused policy check, including
  partially configured native homes. Requires a regular owned file without
  symlink components, multiple hard links or group/world write permission.
  Reports `STATIC_PASS`/0 or `NOT_ALIGNED`/1; never certifies runtime loading.
- `-h, --help`: helper usage; no observation or mutation.

Supervision starts a private session anchor and keeps its identity pinned until
cleanup. It sends TERM, allows a brief grace period, then KILL to its exact
group and reaps the anchor. Do not wrap operations that cannot tolerate bounded
interruption without first selecting their supported checkpoint/cancellation
path. No broad process-name matching, unrelated process termination, OS tuning,
sudo, credentials, raw environment dumps or memory stress tests are needed.

## Resource Owners And Limits

Inspect a tool call's output and exit status before retaining its optional
session handle. A monitor can exit immediately, including with status 75 when
measurement is unavailable; a completed call has no running session to poll or
stop. Store a handle only when the tool actually returned one. With batched
calls, distinguish rejected calls from fulfilled results before reading fields.
Never let a missing handle discard the original measurement or exit status.

An outer coordinator or verifier with physical-host visibility may own the
monitor for its sandboxed children. Declare that owner and a fresh successful
host observation before launch, retain active monitoring throughout the child
work, and route critical or unknown observations to exact owned cancellation.
Repeat this setup context in worker assignments. A child may rely on that
declared active owner without duplicating an unavailable sandbox probe; it must
not claim to have measured the host itself. Without that actual owner and
visibility, unknown measurement still pauses memory-heavy work.

For a multi-step task, keep a bounded watcher active and consume its results
between steps; prefer `run` for supervised foreground builds/tests. On critical
or unknown status, dispatch cleanup through the already-authorized resource
owner and verify completion before claiming the workload stopped. A finite
watcher must be renewed while work continues. Track its exact process/session
and close it in the task's normal and interrupted cleanup paths.

Docker daemon allocations, detached/escaped process groups, browser MCP server
lifetimes, remote workloads and the agent application's own heap are outside
the foreground supervisor's containment. Use exact container/session/resource
identities and the existing owner's stop/close operation. Record process ownership
when launching; PID, start time and command matching alone do not prove which
task owns a process. Confirm its recorded workspace or lifecycle as well before
stopping it. Never kill user apps or OS services such as directory services.
If cleanup cannot be verified,
report it explicitly. Do not claim that killing a CLI stopped a daemon job.

Sampling cannot prevent a sudden allocation between observations or changes by
unrelated applications. The policy is an operational stop rule; it does not
reserve physical RAM. A task-bound helper is explicitly invoked and does not
install a daemon or hook. Global instructions direct agent behavior; their
presence alone does not prove that every future session follows them.

## Measurement

On macOS, use the page size reported by `vm_stat` and sum its printed free,
inactive and speculative pages, bounded by `hw.memsize`. This is an estimated
reclaimable amount, not Activity Monitor's pressure graph or raw free memory.
The Apple implementation subtracts speculative pages from printed free, so
adding printed speculative once is intentional. Purgeable pages are not added
again, nor are compressed pages or swap counted as spare RAM.

On Linux, use `MemAvailable`, not `MemFree`. Visible container markers report
unknown. Non-root cgroup membership, including normal systemd user sessions,
requires `systemd-detect-virt --container` to return exactly `none` with exit
status 1 and no error output. A detected container or unavailable detector
reports unknown; never represent container `/proc` counters as an outer-host
reserve. Other operating systems are
currently unsupported and report unknown. Fixed native probes have timeouts
and bounded accepted output; failures expose only a fixed diagnostic reason.

## Policy Ownership And Validation

`config-codex/assets/AGENTS.md.template` and
`config-claude/assets/CLAUDE.md.template` contain the same compact policy as
the helper's `POLICY`. Setup owners patch just that section when requested,
preserving other instructions and partial-home configurations. Full setup
checkers retain their broader contracts. Fresh native session loading must
be observed independently from policy checks and source/installed parity.

Tests use synthetic thresholds and tiny subprocesses to cover warning
continuation, the stop floor, observation loss, cancellation, cleanup scope,
parser failures and policy drift. Never exhaust actual host memory to test
this policy. Native platform qualification is separate from parser tests.

## Sources

- [Apple vm_stat implementation](https://raw.githubusercontent.com/apple-oss-distributions/system_cmds/main/vm_stat/vm_stat.c)
  defines printed free versus speculative pages.
- [Apple Activity Monitor memory](https://support.apple.com/guide/activity-monitor/view-memory-usage-actmntr1004/mac)
  explains pressure and memory categories.
- [Linux proc documentation](https://docs.kernel.org/filesystems/proc.html)
- [systemd container detection](https://www.freedesktop.org/software/systemd/man/latest/systemd-detect-virt.html)
  defines `MemAvailable`.
- [Codex global instructions](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
  and [Claude personal instructions](https://code.claude.com/docs/en/memory)
  define their native loading paths.

## CPU Load Admission

Use `python3 -B scripts/host_load.py snapshot` before a new heavy launch. The
helper reuses the memory owner's verified physical-host visibility and measures
actual CPU utilization. At or below 80 percent utilization, at least 20 percent
of observed CPU capacity is idle. This is a conservative operational target,
not a fixed OS requirement, reserved cores or a guarantee against unrelated load.
Runnable load average is a different signal and no longer controls admission.

On macOS, take two native `top` samples with one second between them; use the
second interval's CPU totals, with process and memory-map output disabled. On
Linux, difference two aggregate `/proc/stat` readings over one second. Count
idle plus iowait as available, include steal as unavailable, and do not add guest
counters a second time. Linux iowait accounting can decrease or be imprecise;
any counter decrease makes the measurement unknown rather than being clamped.
Unsupported platforms, untrusted host visibility, Python CPU-count overrides,
malformed probes and invalid numbers fail closed. Native probes have bounded
output and timeouts; diagnostics never include raw output or exception text.

Apple's native formatter emits the fractional field as an integer number of
hundredths without zero-padding. Decode that field accordingly: `16.8` represents
16.08 percent in this output. Treating it as an ordinary decimal can falsely
reject a valid interval or misreport idle capacity. Keep the selected interval's
shape, numeric bounds and total-consistency checks; do not compensate by scaling
values or widening an arbitrary tolerance.

### Short spikes and sustained pressure

- First complete reading at or below 80 percent: admit immediately.
- First reading above 80 percent: defer this launch and observe consecutive
  short intervals until one fixed monotonic deadline 60 seconds later.
- Two consecutive complete readings at or below 80 percent recover within that
  deadline. A temporary dip never resets or extends the deadline.
- At the deadline, return busy. Finish only an already-running bounded probe
  and cleanup; that can delay return, but cannot permit admission after expiry.
- Refresh memory between observations. Unknown visibility or the 2 GiB floor
  ends waiting immediately; the independent memory supervisor keeps its existing
  protective response. The 4 GiB warning still permits otherwise valid admission.

A fresh invocation can wait again, but it never admits while CPU remains high.
No cross-process history, background service, hook or separate resource ledger
is needed. The 60-second default tolerates bursts before returning busy; it does
not assert that every instant between samples was observed or that 60 seconds
is a universal industry threshold.

`sample(memory)` may now wait during pressure. Keep cancellation and the existing
memory owner active; never hold a resource lock that prevents owner cleanup while
waiting. Recheck time-sensitive evidence and admission at the actual launch
boundary after waiting. `admits(observation)` remains pure and nonblocking: it
revalidates the method, physical-host visibility, values and final timestamps.
Samples older than 60 seconds, future timestamps and prior load-method records
are rejected. Snapshot exits 0 only for valid normal headroom and 75 otherwise.
Frozen consumers adopt the new method explicitly at quiescence and keep previous
trial evidence. Do not replace pinned helpers or silently relabel old observations.

Classify the complete proposed launch, including combined selectors, startup/build
work and worker concurrency. A lightweight classification requires comparable
observed evidence for that scope; measurements of a smaller constituent do not
establish the cost of a larger batch. When comparable evidence is unavailable,
obtain fresh admission through this shared guard before launching. Retain
observed cost in existing task context; add no separate ledger or workload-duration
threshold. Observe CPU again after bounded foreground waits when launches remain
blocked, rather than busy-polling.

Healthy work already running may finish. This admission helper neither monitors
nor kills running jobs for CPU usage. Reduce future concurrency through existing
owners; do not introduce abrupt CPU-only cancellation. Memory supervision and the
immediate 2 GiB emergency rule remain active independently throughout owned work.
Neither sampled CPU nor memory controls provide a physical resource reservation.

Sources:

- [Apple Activity Monitor CPU](https://support.apple.com/guide/activity-monitor/view-cpu-activity-actmntr43452/mac)
  distinguishes system, user and idle capacity.
- [Apple top manual](https://raw.githubusercontent.com/apple-oss-distributions/top/main/top.1)
  and [implementation](https://raw.githubusercontent.com/apple-oss-distributions/top/main/libtop.c)
  define native sampling and CPU counters.
- [Apple CPU percentage formatting](https://raw.githubusercontent.com/apple-oss-distributions/top/1e3b6cace1cbca04536cf325da9adc7389a27e8f/globalstats.c)
  defines the integer-hundredths fields consumed by the macOS parser.
- [Linux proc documentation](https://docs.kernel.org/filesystems/proc.html)
  defines CPU accounting and iowait limitations.
- [Google SRE overload handling](https://sre.google/sre-book/handling-overload/)
  smooths bursts before rejecting sustained excess work.
- [Prometheus pending duration](https://prometheus.io/docs/prometheus/latest/configuration/alerting_rules/)
  requires persistence before action; it does not prescribe the selected defaults.
