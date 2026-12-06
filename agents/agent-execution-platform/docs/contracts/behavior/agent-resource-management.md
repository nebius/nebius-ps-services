# Agent resource management and self-monitoring

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative design edition 1.33. Application delivery is **not-started** and runtime
qualification is **not-run**. This contract extends
[within-task context management](agent-execution-and-skills.md#within-task-context-management),
[SDK integration](sdk-runtime-integration.md) and
[operations/recovery](operations-ha-and-recovery.md). The
[research register](../research/agent-resource-safety-2026-11-06.md) separates
documented platform behavior from the policy selected here.

## Contents

- [Objective, requirements and scope](#objective-requirements-and-scope)
- [Ownership and control flow](#ownership-and-control-flow)
- [Admission, Kubernetes resources and OS headroom](#admission-kubernetes-resources-and-os-headroom)
  - [Resource reservations and placement](#resource-reservations-and-placement)
  - [Namespace, platform and storage controls](#namespace-platform-and-storage-controls)
- [Measurement and trust contract](#measurement-and-trust-contract)
- [Pressure states and deterministic actions](#pressure-states-and-deterministic-actions)
  - [Is 100 MiB of Pod headroom enough?](#is-100-mib-of-pod-headroom-enough)
- [Context, buffers and storage lifecycle](#context-buffers-and-storage-lifecycle)
- [Checkpoint, cancellation and recovery](#checkpoint-cancellation-and-recovery)
- [Typed design contracts and implementation prerequisites](#typed-design-contracts-and-implementation-prerequisites)
  - [Wire admission and decision semantics](#wire-admission-and-decision-semantics)
- [Observability and operations](#observability-and-operations)
- [Alternatives and design review](#alternatives-and-design-review)
- [Acceptance and /plan handoff](#acceptance-and-plan-handoff)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Workspace and automation capacity amendment](#workspace-and-automation-capacity-amendment)
- [Current contract completion](#current-contract-completion)

## Objective, requirements and scope

Protect agent progress and, first, the Kubernetes worker node OS and essential
control services from CPU, RAM, local-storage, persistent-storage and process
exhaustion. A controlled delay, partial result or resource interruption is
preferable to exhausting the node. The platform must remain able to observe,
cancel, reconcile and recover while ordinary investigation is constrained.

This is resource-aware context engineering with deterministic enforcement, not
a new supervisor agent. Token budgets and physical memory are separate. The
model receives a compact status projection and may propose smaller work; it
cannot change resource policy, quotas, node settings, priorities or authority.
The existing AI/runtime/database/observability stack remains fixed.

| Requirement | Required outcome / proof |
| --- | --- |
| Bound every execution boundary | Finite CPU, memory, storage, PID, output, queue, time and concurrency envelopes cover all containers and descendants. RM-01–RM-06. |
| Protect the host OS | Qualified reservations and placement leave measured OS/control/recovery headroom on every eligible node, including failure and rollout scenarios. RM-01, RM-12. |
| Act before predictable exhaustion | Trusted fresh sensors, conservative admission and bounded pressure actions work without a model call or remote dashboard. RM-02–RM-04, RM-07. |
| Preserve continuity and uncertainty | Fence first, use bounded canonical checkpoints, retain unknown effects/reservations and recover with current authority. RM-08–RM-10. |
| Contain the monitor itself | Bounded memory/CPU/storage/queues and scoped authority; failure never reports healthy capacity. RM-07, RM-11. |

The host is the Kubernetes worker VM/node OS. A Pod cannot attest to the cloud
hypervisor's physical RAM or to the user's laptop. Remote site executors need
equivalent qualified local controls; central Pod telemetry cannot certify them.
Local GPU inference is outside the selected remote-model profile.

## Ownership and control flow

```mermaid
flowchart TD
  P[Platform: OS reserves, cgroups, storage containment] --> N[Trusted node observations]
  R[Local bounded resource guard] --> C[C-20 admission and containment]
  N --> C
  C --> A[C-21 dedicated runtime: bounded context and buffers]
  C --> W[C-33 workspace: bounded descendants]
  C --> S[Canonical reservations, pressure decisions and checkpoints]
  S --> T[Temporal recovery and reconciliation]
  C --> V[Compact task resource view]
  V --> M[Context compiler and model]
  C --> O[C-26 metrics and operational alerts]
```

| Owner | Responsibility and boundary |
| --- | --- |
| C-01 platform / operator | Kubelet/OS reservations, cgroup/CRI/CSI profile, scheduler capacity, node pressure and filesystem/PID limits. Only this owner changes managed-node settings. |
| C-02 foundation | Render mandatory Pod resources, LimitRange/admission constraints, namespace quota and platform prerequisites. Tenant/project allocation remains in its existing owner. |
| C-20 controller / model gateway | Atomic task/root/project/tenant/global reservations; pressure decisions; dispatch fences; exact workspace termination and reconciliation. Final model/tool dispatch rechecks the resource decision. |
| C-21 trusted coordinator | Bounded local guard, SDK/history/stream/queue limits, one admitted Run/task per Pod, cooperative checkpoint inputs and safe drainage. No repository code or shell runs here. |
| C-33 workspace | Finite admitted processes, scratch and output. Local readings are advisory to C-20; untrusted code cannot attest that its own execution stopped. |
| Existing workflow / context owners | Temporal owns durable progression; the application owns checkpoints and projections. Resource observations cannot overwrite effects, approvals or verified progress. |
| C-26 observability | Reuse qualified node/Pod collection, bounded export, dashboards and alerts. A local authenticated observation path supplies C-20 without a Grafana/cloud round trip. |

The local guard is a bounded deterministic runtime function, not a model, new
service, scheduler or authority store. Run observation/control independently
of the model callback/event loop. C-20 and the qualified node observer detect
coordinator stalls/loss from outside its process. A sidecar or thread sharing a
resource boundary is not guaranteed to survive that boundary's OOM. Kernel and
platform containment remain independent of all cooperative guards.

C-20 cleanup workers have reserved CPU, memory, connection and work-queue
capacity. They do not share the ordinary investigation semaphore. Platform
reservation and kubelet containment still apply if C-20 itself is unavailable.
No privileged agent Pod, host mount, host PID access, Docker socket or broad
Kubernetes credential is added for self-monitoring. Platform node collection
uses a reviewed narrow adapter and exposes only authenticated scoped results.

C-26's local observation obligation is mandatory even when remote metric/log/trace
export is unavailable. Missing mandatory observations trigger the unknown/containment
rules; successful export cannot substitute for fresh authenticated local health.
An export outage alone uses bounded buffering/loss and does not block healthy
execution. Component acceptance links retain both obligations under their existing
owners. Raw node/ancestor/volume observations remain operator-only; the task view
must preserve the decision ID, revision, state and permitted work classes, with
only an authorized subset of its reason codes. It must not manufacture a healthy
state or more permission. Reserved diagnosis work means deterministic control
checks, never a model/tool bypass of suspended or unknown admission gates.

## Admission, Kubernetes resources and OS headroom

### Resource reservations and placement

Admit a resource vector, not only an agent count: coordinator residency and
active steps, optional workspace CPU/RAM/scratch/PIDs, model/tool streams,
artifact writes, and required cleanup/checkpoint capacity. Reservations bind
the existing tenant/project/root/task/epoch and release/profile digest.
Waiting parents, starting children, draining work and unknown termination
retain the quantities they still occupy. Freeing a model-call slot does not
free a coordinator session or workspace.

Use the existing durable application ledger and transaction/lease fences;
Redis and observed free-memory metrics cannot grant or release hard capacity.
Reserve before Pod creation or dispatch. Record durable creation intent; after
a timeout, reconcile the exact Pod UID/creation identity before retrying.
Only a proven not-created outcome releases that reservation. Parent/child
reservation transfer is atomic, without double charging the same allocation
or granting both parent and child the same remaining budget. Count uncertain
external work separately even after local memory is reclaimed.

Admission limits come from measured runtime profiles and finite global, tenant,
project and Run budgets. One C-21 Pod serves one Run root or independently admitted
task; there is no per-replica session multiplexing. The historical twelve-session
profile is not a platform ceiling. Count starting, active, draining and unknown
Pods until reconciliation. Only workspace-bearing tasks use C-33 slots. C-33 stays
on task nodes; C-21 stays on the trusted core pool in project execution namespaces.
Full task nodes never cause fallback placement on core nodes.

Use the existing Kubernetes scheduler. The baseline protected profile sets
**memory requests equal to finite approved memory limits** for C-21, C-33 and
product-owned co-located workloads; CPU requests and finite limits are tuned
separately. Enforce this in rendered templates and admission, including sidecars
and init phases. This changes memory scheduling, not automatically QoS to
Guaranteed: CPU equality and all applicable container criteria also matter.
Do not select CPU equality solely to obtain a QoS label.

Platform-owned DaemonSets and other co-located workloads must either use the
same memory reservation rule or have their maximum difference explicitly
reserved through a qualified platform mechanism. An inventory check without
ongoing admission enforcement is insufficient. An unbounded/unaccounted
co-tenant fails the protected-node profile; a namespace quota is not the fix.

For each eligible node and declared lifecycle/failure scenario, prove:

```text
sum(effective Pod memory reservations including all concurrent containers)
  + unrepresented co-tenant limit deltas + additional response reserve
  <= observed Node Allocatable memory

dedicated runtime base + one admitted task envelope + stream/cache envelopes
  + checkpoint/guard reserve <= coordinator memory limit
```

Compute effective init/sidecar stages and RuntimeClass overhead using the pinned
platform rules; count them once. Node Allocatable already excludes configured
system/kubelet/eviction reservations. Do not subtract them again. Additional
response reserve is only margin not already covered there. Requests describe
schedulable reservations, not memory consumed; runtime pressure checks still
apply. CPU placement must preserve measured cancellation/control latency under
contention even where finite CPU limits sum above physical cores.

### Namespace, platform and storage controls

Every product Pod explicitly declares CPU, memory and ephemeral-storage requests
and limits, including init and injected sidecars; every scratch `emptyDir` has
a finite `sizeLimit`. Admission rejects missing/zero/unbounded values and
unqualified privilege/runtime/volume profiles. LimitRange may enforce ranges
and memory limit/request ratio 1; explicit resources remain required.
ResourceQuota covers sums of requests/limits, Pod/Job counts, PVC count and
requested storage. Namespace creation cannot multiply tenant/global allowances:
the existing durable tenant/project allocations remain authoritative.

The static namespace compiler requires five explicit allocations under
`DeploymentProfile.spec.namespace_quotas`: `control`, `integrations`, `data`,
`temporal` and `observability`. Each requires CPU millicores, memory bytes and
ephemeral bytes in both `requests` and `limits`, plus `nonterminal_pods`,
`job_objects`, `persistent_volume_claims` and `requested_storage_bytes`.
Use exact integers from zero through 9007199254740991 and request ceilings no
higher than the corresponding limits. Zero explicitly denies admission; it is
not a resource default. Production allocations are supplied by the deployment
policy owner; illustrative test values grant no capacity approval.

The pure foundation compiler renders five unfiltered core `v1` ResourceQuota
objects, named `aep-foundation-quota` in the exact profile-bound namespaces.
CPU uses decimal millicores; byte and count values use decimal integer strings.
`pods` counts nonterminal Pods, while `count/jobs.batch` counts Job objects,
including retained completed Jobs. Quotas do not evict preexisting resources.
See [Kubernetes quota semantics](https://kubernetes.io/docs/concepts/policy/resource-quotas/).
The [canonical compiler contract](../../design.md#static-namespace-quota-compiler--c-02-component-boundary)
defines the closed input, hard keys, namespace validation and acceptance checks.
Rendered declarations stay `qualified_for_runtime=false`; applying quotas,
LimitRange, physical capacity, rollout headroom and dynamic project namespace
allocation require their separate owners and verification.

The platform records actual `kubeReserved`, `systemReserved`, eviction thresholds
and enforcement settings, kernel/CRI/cgroup mode, PID budget, log rotation,
image cleanup, nodefs/imagefs/containerfs layout and pressure signals. Reserve
for OS/kernel, kubelet/runtime and operational recovery as distinct needs.
Do not aggressively cap OS daemons with unmeasured system-cgroup limits. If
managed settings cannot be established or the node-observation path is absent,
the protected execution profile cannot activate.

Autoscaling is not an emergency remedy. Retain the current fixed-node baseline.
Any future autoscaling profile needs finite maxima, quota/capacity/surge proof
and an independent owner; C-20 queues or declines new work until actual nodes
and reservations are ready. Agents never raise limits, buy nodes or preempt
unrelated workloads. PodDisruptionBudgets do not guarantee protection from
node-pressure eviction or OOM.

## Measurement and trust contract

| Boundary | Signals / required interpretation |
| --- | --- |
| Container and effective ancestor cgroups | `memory.current`, effective finite `memory.max`, `memory.events` deltas, `memory.stat` breakdown; `cpu.stat`, quota/cpuset capacity, pressure where available; `pids.current`/effective limit. Include every descendant and charged cache/tmpfs memory. |
| Dedicated C-21 Pod | Aggregate cgroup limit/usage for the one admitted Run/task, decoded input, SDK history, active streams, event-loop delay and queue depth. Include sidecars and ancestor limits; a Pod is not a node or hard host-security boundary. |
| Node OS | Trusted node-level Linux `MemAvailable` and total RAM, kubelet eviction-signal measurements, CPU/I/O pressure, node conditions, allocatable resources, filesystem free bytes/inodes and agent freshness. Never infer node health from container-visible `/proc` alone. |
| Local storage | Container writable layers/logs, disk-backed scratch, node/runtime filesystem free bytes/inodes, image/log growth and deleted-open-file coverage. Include collection lag and unsupported layouts as uncertainty. |
| Persistent storage | Actual mounted-volume/backend free capacity/inodes and enforceable task/project allocation; object upload reservations, retained versions/multipart objects and artifact retention. PVC requested size is not proof of usage enforcement. |

Bind every observation to source identity, node/Pod UID, container identity,
coordinator incarnation or workspace containment generation, timestamp/sequence,
sample interval, unit, scope, metric semantics and profile digest. Consumer
freshness uses trusted receive time and bounded clock skew; replayed older
sequences, identity changes, NaN/negative/impossible values, missing counters,
counter resets and conflicting limits are unknown until reconciled.

Use cgroup charged usage for proximity to a cgroup hard limit. RSS and working
set are diagnostic views, not substitutes. For each visible enforcement scope
compute `limit - charged usage`; use the tightest relevant ancestor headroom
without summing overlapping scopes. Node OS headroom is evaluated separately.
Do not add swap, compressed pages, cache estimates or the same reclaimable
memory twice. Missing ancestor visibility requires the trusted platform adapter.
Memory growth/time-to-exhaustion is an early warning, never guaranteed capacity.
An OOM may kill a descendant while the container main process remains alive.
Inspect cgroup event counters and operation outcomes; absence of a Pod-level
OOMKilled status does not certify that no work was lost.

Local cgroup sampling starts at 1 second; trusted node snapshots at 5 seconds.
Candidate stale bounds are 3 seconds local and 15 seconds node. These are
qualification inputs, not a guaranteed response time. Use event notifications
when supported, but always retain a bounded polling/watchdog fallback. Do not
put remote telemetry queries in the safety path. Optional PSI absence is
recorded; missing mandatory usage/limit/node/storage visibility closes affected
admission. Scope the failure to the affected node/volume/replica where known.

## Pressure states and deterministic actions

Pressure state is separate from TaskResult/business status. C-20 is its durable
decision owner; the local guard may immediately narrow execution while that
decision is being persisted. More restrictive applicable state wins. Enter an
emergency state immediately; do not debounce a critical crossing.

| State | Trigger and permitted response |
| --- | --- |
| `normal` | Fresh required signals, valid reservations and sufficient margins. Admit only within all existing limits. |
| `warning` | Early watermark/growth or sustained contention. Expose status, trim only disposable caches, keep compliant existing work and launches within reserved headroom. Warning alone is not a stop rule. |
| `shedding` | Reserve is narrowing or sustained CPU/I/O pressure violates the qualified service budget. Stop new model/tool/task dispatch and ingestion; drain existing bounded operations. Reduce active concurrency; retain mandatory context and canonical evidence. |
| `draining` | Critical bytes/inodes/PIDs, pressure, reserve breach or predicted exhaustion inside the safe-stop horizon. Fence new model/tool/effect dispatch, checkpoint within reserve, cancel owned work and enforce bounded termination. |
| `suspended` | Owned execution is proven quiescent or explicitly unresolved; no new execution. Durable workflow retains the last valid checkpoint and uncertainty. |
| `unknown` | Required observation/limit/identity is stale, absent or untrusted. Block new resource-consuming work; allow bounded cleanup/diagnosis. In-flight work may finish only within its existing envelope and the finite visibility-loss deadline; otherwise drain. |

### Is 100 MiB of Pod headroom enough?

The warn-and-continue, then stop-and-preserve pattern is selected. The numerical
headroom is specific to the execution boundary. **100 MiB is a candidate minimum,
not a generally safe operating target and not a node OS reserve.** A small
worker may qualify it only when the complete allocation/detection/checkpoint/
termination reserve fits inside it; a trusted runtime or parser may not.
Measure remaining headroom against the effective cgroup limit, including
ancestors and all charged descendants, rather than host free RAM.

Kubernetes documents a default Linux node `memory.available` hard-eviction
threshold of 100 MiB. That is a different metric and a last-resort node response,
not evidence that an agent can safely checkpoint with 100 MiB remaining. The
platform's actual eviction settings must be independently observed.
[Kubernetes eviction thresholds](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/).

Candidate cgroup watermarks are warning at 70%, shedding at 80%, draining at
90% of the effective limit. The compiled stop reserve is at least the greater
of 100 MiB and the calculated response reserve below; the percentage rule may
stop earlier. **Byte reserves override percentages earlier**:

```text
response_reserve_bytes >= peak_allocation_rate *
  (worst_observation_age + permitted_visibility_loss_grace
   + decision_latency + bounded_stop_latency)
  + maximum_uninterruptible_allocation + checkpoint_and_guard_working_set
```

Compile warning/shedding thresholds earlier than the resulting stop boundary;
reject inverted thresholds or a policy whose safe operating range disappears.
Admission rejects a workload whose bound cannot fit. For a 16 GiB sandbox,
90% leaves only 1.6 GiB: that is insufficient if an admitted operation can
allocate 2 GiB before the next check. Bound that operation or drain earlier;
do not assume the percentage makes it safe. Apply equivalent write-burst and
inode reserves for storage. Treat a rising OOM counter as a failure requiring
reconciliation, not an early-warning success.

For an illustrative 64 GiB node, 8/6/4 GiB of **node MemAvailable** can be initial
warning/shedding/draining candidates. They are neither applied kubelet settings
nor portable constants. Derive actual per-node thresholds from measured system
needs, allocation/write bursts, response delay and the separately measured
kubelet eviction signal. Memory-pressure conditions can demand earlier shedding.
CPU thresholds use sustained throttling/PSI plus event-loop/heartbeat or
cancellation latency; 100% utilization alone is not failure.

Recovery requires all applicable signals fresh and below their recovery
watermarks for a candidate 60-second stability window, restored reservations,
proven old-writer fencing and current task authorization. A cgroup candidate
recovery watermark is below 65%; node/filesystem recovery uses configured
hysteresis above the draining/shedding floors. Freeze exact values before
trials. After ordinary shedding, only work that never lost its execution lease
can continue under the same epoch. Suspended work requires the existing fresh
initiating-user resume command and newly admitted reconstruction; never auto-resume
after resource recovery or let hysteresis renew authority.

Visibility loss starts a local monotonic deadline, initially 15 seconds after
required data becomes stale; it is additionally bounded by the admitted
operation deadline and qualified exhaustion horizon. If safe remaining headroom
cannot cover that interval, drain immediately. Restarting the observer does
not reset the deadline or make stale samples fresh. A dead/unreachable node
remains an unknown containment outcome.

## Context, buffers and storage lifecycle

Apply the resource check at admission, before context assembly, before final
model/tool dispatch, before spawning processes/children, after results, and at
checkpoint reconstruction. Continue the independent sampling loop during long
tool calls, streaming and approval waits. A check only between model turns
misses the most dangerous period.

Bound compressed and decompressed bytes, parser allocations, recursion, rows,
files, stream chunks, queue depth and producer concurrency **before** expensive
materialization. A 16 KiB final response limit does not make a 10 GiB temporary
parse safe. Stream/spool under reserved byte limits with backpressure; cap
decompression expansion and cancel producers when consumption stops. Bound
SDK history, pending function-call batches and tracing/export buffers. Rebuild
eligible context from canonical records rather than retaining all raw results.

Under pressure, reduce optional retrieval pages, parallel tools and child fan-out;
offload only through the existing protected artifact owner with reserved storage.
Offloading can consume RAM, CPU and disk, so it is not a free emergency action.
Never invoke a model summarizer as the emergency response. Existing summary/
compaction deferrals, 1,500/3,000-token brief/recall limits and 2,000-token/16 KiB
artifact envelope remain unchanged. Mandatory restrictions, unresolved effects,
negative findings, protocol groups and complete lineage cannot be discarded to
reduce resource use. If they cannot be processed safely, return an explicit
blocked/interrupted result through the existing outcome contract.

Bound logs and diagnostic output at producers; keep canonical audit/effect
receipts in their existing store and retention policy. Never delete evidence,
checkpoints, unknown-effect records or another task's files as pressure relief.
Only the resource owner removes registered disposable caches/temp files after
confirming ownership and writer quiescence. Failed cleanup remains charged.

Memory-backed `emptyDir` is charged inside the memory limit and has its own size
cap. Disk-backed scratch, logs and writable layers use ephemeral limits; these
are not synchronous filesystem write barriers. Require a measured safety margin
and, for untrusted bulk writers, an enforceable per-task filesystem/volume cap.
Storage scan blind spots and deleted-open files must not defeat node protection.

The existing shared runtime-filesystem plan is **conditional on proving hard
per-task capacity enforcement**. UID/subdirectory isolation or a PVC capacity
declaration is insufficient. Until a qualified CSI/backend quota boundary exists,
do not enable direct arbitrary code writes to that shared home. A separately
bounded task-volume profile requires an explicit storage/packaging contract
update and qualification; it is not a silent fallback. Protected artifact uploads
use durable byte reservations and bounded streaming; retained versions and
unfinished multipart uploads stay accounted for until owner-confirmed removal.

## Checkpoint, cancellation and recovery

1. Locally stop new allocations/dispatch; C-20 atomically fences the current
   task/replica resource generation and publishes a bounded interruption intent.
   Task/model/tool gateways recheck the fence and fail closed on unavailable
   current authority. No live measurement is made inside Temporal replay.
2. Use pre-reserved resources to commit canonical progress, unresolved operation
   IDs and existing protected artifact references. Candidate checkpoint deadline
   is 5 seconds within a 15-second total local stop budget. Do not serialize
   the entire heap, transcript or workspace. If persistence fails, retain the
   prior durable checkpoint and mark recent progress unconfirmed.
3. Cancel through each existing operation owner. Terminate exact owned process
   groups/containers by Pod UID and containment generation, then use bounded
   escalation. C-33 is not automatically restarted. A replacement C-21 Pod
   receives a newly admitted epoch; it never revives old SDK authority.
4. Independently verify containment and reconcile model/tool/external outcomes.
   An accepted deletion, timeout, closed client or canceled coroutine is not
   proof of termination. Force-deleting an unreachable Pod is not proof either.
   Keep uncertain execution, spend and storage reservations until their own
   authoritative evidence permits settlement.
5. On authorized resume, revalidate current tenant/project/user rights, limits,
   deadline, scope, storage and node health. Acquire a new epoch/lease and rebuild
   from the last valid checkpoint. Do not reset cumulative budgets or retry an
   ambiguous paid/effectful operation. Deadline expiry can end the task while
   service-owned reconciliation continues independently.

Each dedicated C-21 runtime contains only its admitted Run/task context. Critical
pressure fences that runtime, checkpoints within its reserve and drains it through
C-20; descendants retain their separate leases and containment obligations. Shared
control services retain aggregate admission/OS reserves. Preserve unrelated Pods.
Node failure may prevent graceful steps; retain uncertain capacity until reconciled.
The 5/15-second candidates must be replaced when platform/API termination cannot
meet them; unresolved termination blocks new replacement authority rather than
being counted as recovered capacity.

## Typed design contracts and implementation prerequisites

These are strict accepted design records in [the domain schema](../schemas/domain.schema.json), with [RESOURCE-CONTROL](../protocols.json), [data ownership](../data-model.json), and [positive/negative examples](../fixtures/resources.json). They specify the implementation; they are not running enforcement. `DeploymentProfile.spec.resource_management` is required. `TaskLaunch` binds the policy digest and reservation IDs, and a ready `TaskContextResult` includes a server-derived `resource_view`. There is one canonical contract and no legacy alias or implicit healthy default.

| Record | Owner, required contents and invariants |
| --- | --- |
| Resource policy | Signed deployment profile: version/digest, workload class, container/ancestor/node/volume limits, memory/CPU/PID/byte/inode thresholds, sample/stale/stop/recovery durations, bounded concurrency, checkpoint/guard reserves and qualified platform tuple. Reject inconsistent ordering, negative/nonfinite limits or insufficient response reserve. |
| Resource reservation | Existing application ledger: reservation ID, task/root/project/tenant/epoch, coordinator instance or workspace binding, profile digest, quantities by resource scope, lifecycle and creation/termination receipts. Atomic idempotent acquisition; unknown ownership is held, not expired into free capacity. |
| Resource observation | Trusted source identity, exact execution/node/volume binding, sample sequence/time/interval, metric unit/semantics, usage/limit/available values, completeness and expiry. No authority to modify reservations. Raw node details stay operator-only. |
| Resource decision | C-20: decision ID/revision, current execution/resource generation, policy digest, input observation references, pressure state/reasons, allowed work class, expiry, stop deadline and reconciliation disposition. CAS/idempotency and current fences at dispatch. |
| Task resource view | Context owner: current task-bound decision revision, pressure state, limiting scope/reason code, observation age/unknown marker, permitted work classes and required next control action. Target <=128 tokens and hard <=1 KiB, also inside the existing 3,000-token envelope. No node hostname, neighbor workload, secret or raw metric dump. |

Implement these records under the current application owner and context/control
listeners. C-21 reads a server-derived projection through the existing task-context
flow; it does not supply its own healthy status. Observation adapters use workload
authentication. Agents never get write access to policy, cgroups or quotas. The
existing outcome enums remain authoritative: map resource suspension to the
appropriate blocked/interrupted outcome with a structured reason, preserving
nonterminal reconciliation where needed.

### Wire admission and decision semantics

The private `POST /internal/v1/resource-observations` operation accepts at most
64 normalized samples. C-26 adapters authenticate their assigned node/ancestor/
volume scopes; a C-21 guard can attest only its currently bound container.
C-33 reports remain advisory and cannot make a decision healthy. Platform
observations stay operator-scoped; only the task-bound projection reaches a
project or model. mTLS authentication alone does not authorize a scope.

C-20 resolves the resource binding, source incarnation and policy digest from
trusted registration, stamps receive time, and verifies monotonically increasing
source sequences. Exact duplicate batch/sequence and content returns the prior
receipt; reused identity with different content conflicts. A new old sequence,
wrong UID/generation, missing mandatory scope, impossible counter, excessive age
or clock skew produces unknown health. Restart establishes a new authenticated
incarnation; it cannot reset freshness or the first visibility-loss deadline.
An accepted receipt attests ingestion only, not healthy capacity. Raw sample
buffers and batch retention are bounded; durable decisions retain their compact
input evidence and digest so pruning does not erase the reason for containment.

Normalize every metric to the schema unit. Memory/storage/PID counters carry
usage, an effective finite limit and available capacity; CPU throttling is basis
points of the declared interval and control latency is milliseconds. A metric
without applicable counters supplies null and cannot satisfy that mandatory
measurement. Cgroup available memory is limit minus charged usage; node available
memory uses the qualified OS signal, not that subtraction. Node, ancestor and
volume coverage comes from the registered platform profile, never the sample's
self-declaration. Clock timestamps are audit data; local deadlines and sample age
use monotonic timers plus server receive time, conservatively accounting for
transport lag. A process restart cannot make an old timestamp fresh.

Validate finite positive required limits, request <= limit, memory request =
limit, strictly ordered watermarks, sample <= stale bounds and unique profile
IDs. For each profile reserve at least growth-rate × (worst stale window + permitted visibility-loss
grace + decision latency + stop latency) + maximum noninterruptible allocation
plus checkpoint/guard memory. Trigger drainage at the earlier of its percentage
threshold and limit minus response reserve. The measured platform must enforce
the assumed allocation bound; an observation of average growth is insufficient.
These arithmetic predicates are necessary, not evidence that the bound holds.

`RunResourceReservation` remains the sole allocation ledger. Extend its current
transaction to bind full authority, resource generation, creation intent,
profile/policy, resource class/scope/binding and runtime identity. `scratch_bytes` accounts ephemeral bytes; persistent bytes, inodes and output are separate dimensions. Release requires zero uncertainty and a
non-null owner receipt proving not-created or quiescent; TTL, Pod deletion
acceptance and lease expiry never substitute. Resource IDs in `TaskLaunch`
resolve to the same live reservation set, including every admitted dimension.
No unrelated task or older epoch may borrow those rows.

C-20 commits `ResourceDecision` with an increasing revision, exact binding,
policy/profile, live reservations, bounded observation references and expiry.
Model/tool/task dispatch rechecks the current revision and fences in the same
owner-controlled authorization boundary. Shedding admits no new model/tool/task
work; draining permits only reserved checkpoint/cleanup/diagnosis. Unknown
admits no new work, permits only a previously bounded operation until the
original visibility-loss deadline (carried in `stop_deadline`), and then drains. Suspended grants no task
execution; independent cleanup/reconciliation retains its service authority.
Do not repeatedly extend deadlines by republishing unknown decisions. Resumption
requires the existing current-authority/recovery protocol and a new epoch.

The context owner projects a matching decision ID/revision/state/work-class set,
clips observation age to unknown when outside its representable range, and
selects at most four reasons in descending containment severity, and checks the serialized 1 KiB ceiling and context budget. The view never becomes
a dispatch token. A model proposing work despite its view still encounters the
independent gateway fence. Unsupported policy or missing resource state fails
closed; schema validity alone is not sufficient for admission.

## Observability and operations

Export bounded-cardinality aggregate usage/limits/headroom, throttle/PSI trends,
free bytes/inodes, sample age/coverage, guard health, held reservations, pending
admission, pressure transitions, checkpoint/termination latency, OOM/evictions
and recovery outcomes. Use workload class/pool/reason labels; task/session/Pod
identities belong in access-controlled bounded event records, not unbounded
metric labels. Apply existing telemetry retention/custody contracts.

Alert immediately on draining/unknown, failed containment, OOM/system pressure
or lost required collection; warning alerts use a qualified sustained window.
The operator distinguishes container OOM, node eviction, CPU starvation,
ephemeral ENOSPC/inodes, persistent-volume exhaustion and telemetry failure.
Do not automatically increase limits, enable swap, flush host caches, alter OS
settings or restart every service. Preserve evidence and use the owning recovery
workflow. Existing external watchdog coverage detects cluster/control failure;
external observability cannot execute the fast local stop path.

The guard/observer itself has explicit CPU/memory/queue limits and is included
in capacity. Keep a fixed-size recent-sample buffer; persist transitions and
required receipts, not every per-second sample in application_db. Export loss
drops only policy-permitted diagnostic telemetry, never authoritative effect
records; it must not build an unbounded retry queue or block local containment.

## Alternatives and design review

| Option | Decision / trade-off / revisit condition |
| --- | --- |
| Limits, quota and existing context budgets only | Baseline comparison. Lower implementation cost, but reactive kills and ungoverned shared/node pressure remain. |
| Deterministic guard plus existing owners and platform controls | Selected. Adds sensor/policy qualification and reduces packing efficiency; preserves stack, authority and recovery ownership. |
| One dedicated C-21 Pod per admitted Run/task epoch | Selected by the platform contract. Clearer attribution and smaller failure scope at the cost of Pod lifecycle and capacity overhead. No unrelated Run multiplexing. |
| Shared C-21 process hosting unrelated Runs | Rejected for this release. It contradicts the selected isolation and reservation model. |
| Model-based supervisor, emergency compaction, automatic resource escalation | Rejected as safety authorities. Unbounded/delayed reasoning, extra resource use, cost or authority changes conflict with deterministic containment. |

The `ai-agent-design` capability classification is deterministic code for all
new sensing/admission/pressure actions, and deterministic workflow for recovery.
No new direct model call, model-containing workflow or agent is introduced;
existing bounded investigators remain unchanged. `ai-stack` and `app-stack`
selection are skipped because this change needs no new AI/application stack.
Nebius consultation limits reservation/CSI assumptions; it is not live inventory.

The `system-design-rules` review specifically addresses dedicated-runtime and node blast radius,
sensor failure, unknown termination, cross-project quota races, shutdown resource
starvation, persistent-storage escape and monitor-induced load. Remaining
platform sizing/enforcement unknowns are explicit activation gates, not claims
that monitoring guarantees zero OOMs.

## Acceptance and /plan handoff

[RM-01–RM-12](../acceptance.json) and
[Q-RESOURCE-SAFETY](../compatibility.json) own runtime proof. Every scenario is
not-run. Synthetic schemas, arithmetic and static link checks do not close them.
Freeze workload, maximum bursts, platform tuple, thresholds, expected workflow,
fixture setup and independent verifier before each trial. Use bounded isolated
test nodes/containers; never exhaust a developer host or production node.

1. **W-01 — foundations.** Implement the accepted strict resource-policy/observation/reservation/
   decision/view schemas, protocol transitions, database constraints and fixtures;
   wire signed profile/configuration validation, protected Pod templates,
   namespace quota and platform prerequisite checks. Preserve existing tenancy
   and context authority. Gate RM-01/RM-07 security and identity basics first.
2. **W-02 — durable control slice.** Implement reservation CAS, scoped pressure
   decisions, outbox/Temporal progression and reserved cancellation/reconciliation
   capacity. Prove concurrent roots/children and lost creation acknowledgments
   cannot duplicate capacity or release unknown work. Own RM-03/RM-08 foundations.
3. **W-04 — investigation and containment foundation.** Add bounded coordinator sampling,
   dedicated-runtime/stream limits, independent watchdog path, fresh dispatch
   checks and compact context projection. Increase admitted Pod counts only
   after measured proof. Exercise RM-02/RM-04/RM-09/RM-10/RM-11.
4. **W-04 containment before execution; W-06 integration.** W-04 implements C-33
   process containment and qualified volume/scratch limits, proving CPU starvation,
   subprocess growth, disk/inodes, tmpfs, deleted-open files and persistent-volume
   exhaustion under RM-05/RM-06. Complete this foundation before TP-14/WI-05/EX-03
   execute untrusted work. W-06 consumes it for installation, user experience and
   controlled effects; it cannot postpone the safety boundary until those flows.
5. **W-08 — exact-platform qualification.** Calibrate node reserves and stop
   latency; test saturated sibling Pods, dedicated-runtime death, node-wide loss, sensor/control
   outage, N−1, rollout overlap and stable resume. RM-12 and all inherited
   obligations must pass for Q-RESOURCE-SAFETY and the existing release gate.

Expected application areas are the planned `src/ai_support/agent_runtime`,
`src/ai_support/agent_runtime/controller`,
`src/ai_support/agent_runtime/sandbox`, context/model gateways, existing domain
migrations and foundation/core/worker chart families. These are target ownership
areas, not implemented files in this workspace. Required design inputs include
the main design, this contract, acceptance/compatibility/implementation catalogs,
SDK/context behavior, operations, observability and the capacity amendment.
Update the implementation README and Unreleased changelog when those exist.

Rollout qualifies infrastructure enforcement first, then observes synthetic
read-only work, then enables application pressure actions in a bounded canary.
Observation-only collection is not a qualified safety feature. Baseline memory
limits and OS protections stay enforced throughout. Rollback fences/drains
affected work to a qualified complete release/profile, preserves denials and
held effects, and never raises limits or restores stale authority automatically.

Unresolved activation inputs: actual node reservation/settings support,
effective ancestor metrics, node collector access/latency, enforced task-volume
quotas, bounded peaks/checkpoint cost, all-Pod placement and CPU control latency.
The architecture is selected; numeric deployment readiness remains conditional
on these measurements. No cloud changes or runtime implementation accompany
this document update.

## Distributed Run and extension alignment

Run and task-group reservations partition finite budgets without copying allowances. Fleet target is 10,000 active mixed agents; code workspace limits remain separate. Keep recovery reservations and unknown/draining capacity charged until controller proof.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Workspace and automation capacity amendment

[Workspace operations](cloud-workspaces-and-automation.md#operations-and-acceptance) add durable file/version/upload/retention and schedule/occurrence/message quotas. Count retained workspaces and waiting schedules separately from active C-21/C-33 resources. Grant/Run/automation period limits preserve spent, held and uncertain amounts across retries. I-16/I-19 must freeze actual limits and measured workload; this amendment neither expands existing limits nor qualifies capacity.

## Current contract completion

The [2026-11-25 completed contract](portable-execution-profiles.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
