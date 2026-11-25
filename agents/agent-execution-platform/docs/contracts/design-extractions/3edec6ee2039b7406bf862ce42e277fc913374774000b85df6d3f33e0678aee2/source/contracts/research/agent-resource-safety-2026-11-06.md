# Agent resource safety — research, 6 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Executive summary

The concern is correct: long-running or concurrent agents can exhaust container
memory, shared coordinator memory, node memory, CPU service capacity, or storage.
A container memory limit can cause an OOM kill; node pressure can cause eviction
or a system OOM even when a particular container remains below its limit. CPU
limits normally throttle execution. Namespace quotas reject excess admission;
they do not reserve OS headroom. These are different failure mechanisms with
different controls. [Kubernetes resources](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/),
[node pressure](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/),
[quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/).

Use deterministic supervision, resource admission and platform containment
together. Agent-visible resource status improves planning, but the model must
not be the safety controller. The selected [resource-management contract](../behavior/agent-resource-management.md)
extends context engineering while keeping physical resource enforcement outside
the model and outside context hooks.

## Source coverage and provenance

**Local design evidence:** edition 1.26 system design; execution/context,
SDK integration, permissions/sandboxing, operations/recovery, feature roadmap,
context policy, component and delivery catalogs, and the historical capacity
plan. The design workspace contains specifications, fixtures and validators,
not the application runtime. The separate deployment repository's README and
source inventory describe private deployment configuration, not a second agent
implementation. No deployed Pod, kubelet, cgroup or workload was inspected.

**Organization guidance:** local documents resolve the relevant ownership and
architecture. Slack/Confluence were not searched because no unresolved
organization-specific decision required them. No incident cause or actual
production capacity is inferred from this investigation.

**Vendor evidence:** public Kubernetes documentation, Linux kernel documentation,
the Kubernetes Metrics Server repository and Nebius documentation retrieved on
6 November 2026. Nebius-specific evidence used its documentation MCP; other
sources used focused Tavily Search/Extract. One obsolete node-metrics URL returned
404; the official resource-metrics-pipeline page supplied the needed evidence.
No community anecdote or generated research report is used as decisive evidence.

**Version boundary:** Nebius currently documents Kubernetes 1.36 as recommended.
Upstream rolling pages already describe some 1.37 features. This design requires
no 1.37 feature, in-place resource resize, MemoryQoS, custom `memory.high`, or
Pod-level resource API. Pin and qualify the actual Kubernetes, kernel, cgroup,
CRI, CSI and node-image tuple before activation. cgroup v2 is the selected
measurement profile; an unsupported target remains unqualified, without a
silent v1 adapter. [Nebius versions](https://docs.nebius.com/kubernetes/versions).

## Core concepts

| Concept | Meaning and design consequence |
| --- | --- |
| Prompt/context budget | Bounds model input/output. It does not bound Python objects, SDK history, buffered streams, child processes, page cache or scratch files. |
| Memory request | A scheduling input; requesting less than the limit permits memory overcommit. It is not a process heap cap. |
| Memory limit | Kernel containment boundary. Exceeding it can terminate a process without a usable application checkpoint. |
| CPU request / limit | Scheduling share versus maximum CPU time. Throttling can delay heartbeats, cancellation and progress without causing a memory OOM itself. |
| ResourceQuota / LimitRange | Namespace admission ceilings/defaults/constraints. They are not node placement or a tenant-wide cross-namespace ledger. |
| Node Allocatable | Capacity available to Pods after configured platform reservations. Count DaemonSets and Pod overhead against it; do not deduct the same reservation twice. |
| Local ephemeral / persistent storage | Local writable layers, logs and disk-backed scratch differ from PVC/shared storage and object storage. Each needs its own accounting and failure handling. |

These distinctions follow [resource management](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/),
[system reservations](https://kubernetes.io/docs/tasks/administer-cluster/reserve-compute-resources/)
and [resource quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/).

## Architecture and internal mechanics

The existing design shares C-21 trusted coordinator processes among up to six
sessions per replica. Optional C-33 workspace Pods run shell/code separately.
Therefore a per-workspace cap cannot protect the coordinator. A shared process
has one heap and failure boundary; per-session accounting cannot turn it into
six independently enforced memory cgroups. Protect its aggregate and recover
all affected sessions after process loss. Stronger per-session process isolation
would be a separate topology decision if measurements justify it.

Linux cgroup v2 supplies charged memory, limit and event counters. `memory.high`
causes reclaim/throttling; it is not a hard kill boundary. `memory.max` provides
containment when reclaim cannot satisfy allocation. Hierarchical limits matter:
a container can encounter a tighter ancestor boundary, and a namespaced cgroup
view may not expose that ancestor. The trusted platform observer must supply
the missing scope; process RSS alone is insufficient. [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html).

For the node OS, Linux `MemAvailable` estimates memory available without
swapping. It includes reclaimability estimates; it is neither raw free pages
nor swap capacity. Kubernetes' Linux eviction `memory.available` uses a
different cgroup-derived calculation and discounts inactive file-backed pages.
Keep the metric identity and thresholds separate rather than comparing the
two as if they were identical. [Linux proc](https://docs.kernel.org/filesystems/proc.html),
[eviction signals](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/).

PSI measures time tasks stall on CPU, memory or I/O. It can reveal contention
before exhaustion, but is neither a capacity reservation nor a universal
threshold. Qualify its availability and workload-specific windows. Kubernetes
Metrics API memory is a working-set estimate; Metrics Server is designed for
autoscaling and documents a typical 15-second collection interval. Neither
`kubectl top` nor a remote dashboard is a sufficient fast safety loop.
[PSI](https://docs.kernel.org/accounting/psi.html),
[Metrics API](https://kubernetes.io/docs/tasks/debug/debug-cluster/resource-metrics-pipeline/),
[Metrics Server](https://github.com/kubernetes-sigs/metrics-server).

## Design principles and use cases

The selected contract applies to long investigations, parallel child bursts,
large retrieval/tool results, repository parsing/tests, ingestion and model
streams. It also covers quiet but resident approval waits and lost work whose
termination has not been proven. Count residency separately from active model
calls. Remote inference does not allocate model weights in these CPU agent
Pods; a future local-model/GPU profile needs its own VRAM and host-memory proof.

The following are **project design decisions**, derived from the evidence rather
than guarantees supplied by Kubernetes:

- Keep model-facing context small and preserve authority/uncertainty, while
  independently bounding decoded bytes, buffers, queues, processes and storage.
- Admit worst-case resource envelopes before starts and fan-out; monitor actual
  pressure during execution; retain kernel/platform limits as the final boundary.
- Preserve a separately budgeted cancellation/checkpoint/reconciliation path.
- Treat missing, stale or untrusted telemetry as unknown, never as spare capacity.
- Prefer stopping new work and bounded recovery to automatically raising limits,
  retrying failed work, changing models or provisioning more nodes.

## Operational considerations

### Node OS and Kubernetes control components

`kubeReserved` accounts for Kubernetes system daemons; `systemReserved` accounts
for OS daemons and kernel needs. Daemons running as Pods are accounted separately.
Their enforcement settings require care: imposing an inadequately sized system
cgroup can itself starve or kill important services. Node Allocatable,
eviction thresholds, actual co-located Pods and recovery capacity must be
qualified together. Hard eviction and sudden OOM do not promise graceful
checkpointing. [Reservation contract](https://kubernetes.io/docs/tasks/administer-cluster/reserve-compute-resources/),
[eviction behavior](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/).

Nebius documents non-GPU defaults of 100m CPU, 512 MiB memory and 1 GiB local
ephemeral storage for `kubeReserved`; GPU nodes use a different memory formula.
These values alone do not prove an adequate OS reserve for this workload. The
reviewed node-group documentation did not establish a supported arbitrary
kubelet-settings interface. Confirm the supported platform path and actual
settings; do not mutate managed node files or invent provider configuration
fields. [Nebius reservations](https://docs.nebius.com/kubernetes/node-groups/kube-reserved),
[node groups](https://docs.nebius.com/kubernetes/node-groups/manage).

### Storage and process growth

Disk-backed `emptyDir`, writable layers and logs consume local ephemeral
storage. Memory-backed `emptyDir` consumes memory. Local storage limit handling
depends on supported filesystem layout and measurement. Periodic scans can miss
deleted-but-open files; Kubernetes filesystem project-quota monitoring improves
measurement but does not itself enforce limits. Disk space and inodes can each
run out. Runtime log rotation, image collection and process/PID bounds therefore
belong in the platform profile. [Local ephemeral storage](https://kubernetes.io/docs/concepts/storage/ephemeral-storage/).

PVC requested capacity and namespace storage quotas do not prove that writes
inside a shared filesystem directory are capped. Nebius's CSI instructions size
the filesystem for all Pods and its storage specification includes capacity
and inode limits. The reviewed evidence does not establish a hard per-directory
quota. An unrestricted shell on a shared writable task home could exhaust
other tasks' storage even with correct Pod ephemeral limits. Require a proven
enforced task-volume boundary or leave that workspace profile disabled.
[Nebius CSI](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi),
[filesystem specifications](https://docs.nebius.com/compute/storage/types).

### Scaling and priority

Namespace quota can exceed physical capacity; it does not guarantee scheduling.
Autoscaling, when separately enabled, still waits for nodes, quota, capacity and
readiness. It cannot rescue an instantaneous heap spike. A higher QoS class can
improve eviction preference, but is not immunity from all resource failure.
Keep fixed, bounded admission as the safety baseline; tune throughput later.
[Quotas](https://kubernetes.io/docs/concepts/policy/resource-quotas/),
[QoS](https://kubernetes.io/docs/concepts/workloads/pods/pod-qos/).

## Advantages, disadvantages and alternatives

| Option | Advantage | Disadvantage / decision |
| --- | --- | --- |
| Prompt instructs agent to check resources | Cheap, helps plan smaller work | Cannot execute while stalled/killed; model can overlook it. Supplement only. |
| Limits/quotas plus dashboards | Reuses platform tools; bounds admission and damage | Mostly reactive; may lose work and miss shared/node pressure. Minimum infrastructure, insufficient continuity. |
| Deterministic guard, durable admission and node protection | Covers long runs, concurrency, host safety and recovery without another model | More policy, sensor, failure and capacity qualification work. Selected. |
| One session per coordinator process/Pod | Stronger attribution and smaller crash scope | More replicas/overhead and lifecycle changes. Revisit if shared-process isolation or fairness fails. |
| Autoscaling or automatic vertical growth | Can improve sustained throughput | Delayed capacity, extra cost, placement changes and possible disruptions. Not the emergency safety mechanism. |

Memory requests equal to approved limits reduce overcommit risk but sacrifice
packing efficiency. CPU requests need not equal CPU limits; workloads may retain
qualified finite CPU burst room. A conservative profile may reduce concurrency
before buying additional capacity. No evidence here establishes the throughput
or price of the revised resource profile.

## Recommendations and remaining uncertainty

Implement the selected contract through W-01/W-02/W-04/W-06/W-08. Preserve the
existing twelve-session ceiling as an upper bound, subject to measured lower
limits. Validate the core pool as rigorously as the task pool. Establish the
node/volume profile before enabling execution; frozen thresholds must cover
observer delay, maximum allocation/write bursts and bounded shutdown work.

Confidence is high in the failure distinctions and layered-control rationale.
Actual safe session counts, peak allocations, sampling/stop latency, filesystem
enforcement, effective node reservations and N−1 placement remain unmeasured.
No sampled monitor can promise zero OOMs for arbitrary allocation spikes,
uncontrolled neighbors, kernel faults or lost node visibility. Acceptance must
state a declared workload envelope and separately demonstrate safe recovery
when that envelope is exceeded.

## References

The linked primary sources above own vendor behavior. The
[behavior contract](../behavior/agent-resource-management.md) owns project policy,
threshold candidates, typed design contracts, implementation order and acceptance.
The [historical capacity plan](../../docs/nebius-capacity-planning.md#resource-safety-amendment--edition-127)
records which sizing assumptions must be replaced before deployment. Research
does not prove implementation, platform configuration or live qualification.
