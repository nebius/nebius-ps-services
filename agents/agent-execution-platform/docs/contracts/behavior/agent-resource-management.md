# Agent resource management and self-monitoring

> Active design revision 2026-12-12. Runtime qualification remains not-run.

Normative design edition 1.33. Full feature delivery remains **unassessed** and
runtime qualification is **not-run**. This contract extends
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
- [Explicit policy and continuous recovery](#explicit-policy-and-continuous-recovery)
  - [One arithmetic owner and explicit qualified values](#one-arithmetic-owner-and-explicit-qualified-values)
  - [Signed recovery rules](#signed-recovery-rules)
  - [Inline platform qualification declaration](#inline-platform-qualification-declaration)
  - [Registration admission and immutable receipt](#registration-admission-and-immutable-receipt)
  - [One canonical observation envelope](#one-canonical-observation-envelope)
  - [Clock correlation and original receipt custody](#clock-correlation-and-original-receipt-custody)
  - [Pure coverage correspondence interface](#pure-coverage-correspondence-interface)
    - [Original ingestion partitions and replay custody](#original-ingestion-partitions-and-replay-custody)
    - [Bounded inputs and complete fingerprint](#bounded-inputs-and-complete-fingerprint)
  - [Pure recovery correspondence API](#pure-recovery-correspondence-api)
    - [Exact entry point and records](#exact-entry-point-and-records)
    - [Exact C4 field, nullability and limit tables](#exact-c4-field-nullability-and-limit-tables)
      - [RecoveryAuthority](#recoveryauthority)
      - [RecoveryCandidate](#recoverycandidate)
      - [RecoveryContainment](#recoverycontainment)
      - [RecoveryEvidence](#recoveryevidence)
      - [RecoveryNow](#recoverynow)
      - [RecoveryState](#recoverystate)
      - [RecoveryStop](#recoverystop)
      - [RecoveryWindow](#recoverywindow)
      - [C4 nullability](#c4-nullability)
      - [C4 closed enums](#c4-closed-enums)
      - [C4 finite bounds](#c4-finite-bounds)
      - [C4 reason and owner-action order](#c4-reason-and-owner-action-order)
      - [C4 fixed diagnostics](#c4-fixed-diagnostics)
    - [Native cancellation representation and scan bound](#native-cancellation-representation-and-scan-bound)
    - [Validation, original owners and fingerprints](#validation-original-owners-and-fingerprints)
    - [Registration, evidence and owner joins](#registration-evidence-and-owner-joins)
    - [Interval validation and monotonic reduction](#interval-validation-and-monotonic-reduction)
    - [State, stop and eligibility table](#state-stop-and-eligibility-table)
    - [Fixed error contract](#fixed-error-contract)
    - [Meaningful focused verification after admission](#meaningful-focused-verification-after-admission)
    - [Pure recovery source evidence](#pure-recovery-source-evidence)
    - [C4 publication and original-owner boundaries](#c4-publication-and-original-owner-boundaries)
  - [C-20 retained state, CAS and stop deadlines](#c-20-retained-state-cas-and-stop-deadlines)
    - [Scope of existing authority](#scope-of-existing-authority)
    - [Pure record codec preparation before SQL](#pure-record-codec-preparation-before-sql)
    - [Exact transaction participant API](#exact-transaction-participant-api)
    - [Closed C5 records](#closed-c5-records)
      - [ControllerFence](#controllerfence)
      - [CurrentRecoveryFences](#currentrecoveryfences)
      - [DurableIngestionReceipt](#durableingestionreceipt)
      - [DurableRecoveryReceipt](#durablerecoveryreceipt)
      - [ExpectedRecoveryHead](#expectedrecoveryhead)
      - [OwnerClockPin](#ownerclockpin)
      - [RegistrationReceipt](#registrationreceipt)
      - [RegistrationStatusReceipt](#registrationstatusreceipt)
      - [SourceAssignment](#sourceassignment)
      - [SourceHeadRevision](#sourceheadrevision)
      - [StoreScope](#storescope)
      - [StoreSnapshot](#storesnapshot)
    - [Canonical request envelopes and byte custody](#canonical-request-envelopes-and-byte-custody)
      - [Common envelope](#common-envelope)
      - [EvidenceBlob](#evidenceblob)
      - [Fence payload](#fence-payload)
      - [Registration payload](#registration-payload)
      - [Revocation payload](#revocation-payload)
      - [Ingestion payload](#ingestion-payload)
      - [Recovery payload](#recovery-payload)
    - [Original replay and reducer recomputation](#original-replay-and-reducer-recomputation)
    - [Ten-table storage and constraints](#ten-table-storage-and-constraints)
      - [Resource control budgets](#resource-control-budgets)
      - [Resource control roots](#resource-control-roots)
      - [Resource control requests](#resource-control-requests)
      - [Resource control registrations](#resource-control-registrations)
      - [Resource control registration status](#resource-control-registration-status)
      - [Resource control sources](#resource-control-sources)
      - [Resource control ingestions](#resource-control-ingestions)
      - [Resource control sequences](#resource-control-sequences)
      - [Resource control recovery history](#resource-control-recovery-history)
      - [Resource control outbox](#resource-control-outbox)
    - [Shared lock order and current fences](#shared-lock-order-and-current-fences)
    - [Finite custody budgets and closure reserve](#finite-custody-budgets-and-closure-reserve)
    - [C5 fixed diagnostics and verification](#c5-fixed-diagnostics-and-verification)
    - [C5 implementation and clock boundary](#c5-implementation-and-clock-boundary)
    - [Deadline identity and translation](#deadline-identity-and-translation)
  - [Required tests and proof levels](#required-tests-and-proof-levels)
  - [Preparation and remaining owner boundaries](#preparation-and-remaining-owner-boundaries)
  - [Compiler/configuration source evidence](#compilerconfiguration-source-evidence)
- [Current durable resource source adoption](#current-durable-resource-source-adoption)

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
headroom is specific to the execution boundary. **100 MiB is only an explicitly supplied illustrative trial value,
not a universal minimum, default, safe target or node OS reserve.** A small
worker may qualify it only when the complete allocation/detection/checkpoint/
termination reserve fits inside it; a trusted runtime or parser may not.
Measure remaining headroom against the effective cgroup limit, including
ancestors and all charged descendants, rather than host free RAM.

Kubernetes documents a default Linux node `memory.available` hard-eviction
threshold of 100 MiB. That is a different metric and a last-resort node response,
not evidence that an agent can safely checkpoint with 100 MiB remaining. The
platform's actual eviction settings must be independently observed.
[Kubernetes eviction thresholds](https://kubernetes.io/docs/concepts/scheduling-eviction/node-pressure-eviction/).

Illustrative cgroup watermarks are warning at 70%, shedding at 80%, draining at
90% of the effective limit; every actual value is explicitly supplied and
independently qualified. The declared stop reserve must cover the calculated
response reserve below and fit below the effective limit. There is no universal
100-MiB floor. Percentage boundaries use ceiling; reserve clipping can require an
earlier stop. **Byte reserves override percentages earlier**:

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

## Explicit policy and continuous recovery

This selected contract replaces the earlier universal byte minimum and specifies
continuous recovery evidence. Source preparation is ready; delivery remains
unassessed and runtime qualification is not-run. It introduces no model, daemon,
new allocation ledger, automatic resume or reservation-release authority.

The current ResourceManagementPolicy has schema_version exactly 2. Version 1 and
omitted required fields fail the current contract; historical signed bytes and
their original validation evidence remain immutable. PlatformQualification.version
is exactly 1 for the new inline declaration. The exact current domain schema is
`docs/contracts/schemas/domain.schema.json`, 1,327,879 bytes, SHA-256
`d7cab37278e3eb29d0d5f6d0ca341c741c367336f4f6610f652b94181ce52473`.

### One arithmetic owner and explicit qualified values

For memory limit L, declared response reserve R, maximum allocation rate A,
maximum uninterruptible allocation U and checkpoint/guard memory G:

```text
T = max(local_stale_ms, node_stale_ms) + visibility_loss_ms
    + decision_latency_ms + stop_latency_ms
required_reserve = ceil(A * T / 1000) + U + G
required_reserve <= R < L
usage_boundary(percent) = ceil(L * percent / 100)
drain = min(usage_boundary(draining_percent), L - R)
0 < recovery_boundary < warning_boundary < shedding_boundary < drain
memory_recovery = 100 * usage < L * recovery_percent
```

Use exact arbitrary-precision intermediates and exact safe-integer final values
at most 9007199254740991. Retain dimensional, timing and request/limit constraints.
Every reserve and threshold is supplied explicitly and independently qualified;
no prose number supplies a default or proof. Percentage pressure begins at its
ceiling boundary; equality at a recovery threshold is unsafe. This changes the
older floor percentage onset by at most one byte and removes the previous
universal 100-MiB floor; requalify exact platform profiles before activation.
The original reserve-product inequality already equalled ceiling reserve arithmetic.

Integrate one `_compile_validated_resource_policy(*, policy, cancel_event)`
semantic reducer into the product. Its input is already schema-valid from the
existing configuration owner or the canonical-byte compiler prologue; it checks
exact scalar classes, all semantic references and arithmetic, detaches complete
fields and returns no schema/authentication claim. `cancel_event` is an actual
Event from the byte owner or explicit null from the existing bounded
noncancellable configuration path. Do not reserialize a schema dictionary and
pretend it is the original pinned byte artifact, add per-profile file reads, or
duplicate arithmetic. Preserve `configuration.agent_configuration_profile_policy`
resource/budget indexing and validation of unselected profiles. Original signed
assembly/source owners retain their authentication and schema responsibilities.
The design predicate remains independently implemented and never imports product
logic as its oracle.

### Signed recovery rules

Require **one `recovery` object in each ResourceWorkloadProfile**, inside the
existing signed `DeploymentProfile.spec.resource_management`. Keep policy identity,
platform digest, profile ID and the original timing/reserve fields. No separate
policy service, unsigned override, implicit profile or legacy claim is added.

The object has exactly:

```text
recovery = {
  metric_rules: [RecoveryMetricRule, ...],
  required_pressure_conditions: [condition_id, ...]
}

RecoveryMetricRule = {
  rule_id: nonempty bounded ID,
  signal_slot: nonempty bounded qualified-platform slot ID,
  scope: container | ancestor | node | volume,
  metric: one of the six existing ResourceObservation metrics,
  predicate: memory_recovery | available_above | usage_below,
  threshold: exact positive safe integer | null
}
```

All fields are required and objects closed. Both arrays are unique by semantic
identity, not just JSON equality. `metric_rules` has 1–64 entries; condition IDs
have 0–64 entries. IDs use the existing bounded 1–128 character identity envelope,
reject invalid UTF-8/NUL and do not carry paths, hostnames, selectors or executable
expressions. `rule_id` and `(signal_slot,scope,metric)` are independently unique.
The platform qualification owns slot/condition meanings and exact applicability;
the signed profile pins that platform identity through the existing digest.
An empty condition list is valid only when the authenticated platform manifest
explicitly proves that no additional pressure conditions apply.

Rules are a closed comparison table, not a general policy language:

| Applicable signal | Required predicate | Exact safe-side condition |
| --- | --- | --- |
| Container/ancestor `memory_bytes` | `memory_recovery`, `threshold=null` | `usage * 100 < effective_limit * memory_watermarks.recovery_percent`; use exact integer arithmetic. Also preserve the independently compiled response-reserve boundary. |
| Node `memory_bytes` | `available_above`, explicit threshold | OS-qualified available bytes strictly exceed the declared floor; floor strictly exceeds the existing node warning floor. Node available is not inferred as limit minus usage. |
| `storage_bytes` / `storage_inodes` / `pids` in a qualified scope | `available_above`, explicit threshold | Available capacity strictly exceeds the supplied floor. Floor exceeds the applicable stop reserve and any stronger qualified platform recovery requirement, and leaves a nonempty operating range below the actual finite capacity. |
| `cpu_throttled_basis_points` | `usage_below`, explicit threshold | Qualified worst applicable interval value is strictly below threshold; threshold is 1–10000 and strictly below the existing shedding threshold. |
| `control_latency_ms` | `usage_below`, explicit threshold | Qualified worst interval latency is strictly below threshold, which is strictly below the existing draining latency threshold. |

Other metric/predicate/scope combinations refuse. In particular,
`memory_bytes` with `scope=volume` is unsupported even when the broad wire
schema accepts that pair: C3 refuses `resource_coverage_identity`, before any
qualification-gap result. A valid volume storage signal uses `storage_bytes`;
its condition controls must not use a volume memory signal as a surrogate.
Memory rules cannot duplicate the memory recovery percentage in `threshold`.
No warning or stop threshold is silently reused as recovery. The capacity
relation must use the actual registered
scope: nodefs/imagefs/containerfs, persistent volumes and effective ancestors may
have different slot IDs and different supplied floors. A single omitted/global
filesystem number is not a substitute for complete required coverage.

The qualified platform manifest must bind every applicable metric key and
pressure condition to exactly one required rule/condition. It must include all
ancestors, node and volume identities, actual enforced limits, event/pressure
vetoes, and the measured interval-bound method. OOM/kill events, node pressure,
PID exhaustion, CPU/I/O service-budget pressure or failed containment cannot be
waived by an otherwise safe numeric sample. These additional conditions are
upstream typed facts, not executable predicates supplied to this pure function.
Unknown condition meaning, absent qualification or an unsupported required signal
means incomplete recovery qualification, never an empty successful set.

The complete signed representation consists of exact DeploymentProfile bytes,
ResourceManagementPolicy version 2, every workload profile including recovery,
and the inline PlatformQualification version 1. platform_profile_digest is the
SHA-256 of the complete canonical inline declaration. Its authenticated evidence
producer remains an implementation/qualification dependency; a digest or caller
assertion alone cannot authenticate it or qualify arbitrary condition IDs.

### Inline platform qualification declaration

Closed required fields and bounds are:

| Record | Exact fields |
| --- | --- |
| `PlatformQualification` | `version`, `platform_tuple`, `metric_slots`, `pressure_conditions`, `bound_methods`, `evidence_refs` |
| `PlatformTuple` | `kernel_release`, `runtime_release`, `orchestrator_release`, `node_image_sha256`, `observer_image_sha256` |
| `MetricSlot` | `slot_id`, `scope`, `metric`, `unit`, `coverage_role`, `bound_method_id` |
| `PressureCondition` | `condition_id`, `scope`, `coverage_role`, `semantics_sha256`, `bound_method_id` |
| `BoundMethod` | `method_id`, `kind`, `maximum_change_per_second`, `maximum_burst`, `measurement_error`, `maximum_clock_error_ms`, `maximum_transport_lag_ms`, `evidence_ids` |
| `QualificationEvidenceRef` | `evidence_id`, `artifact_id`, `sha256`, `bytes` |

`version` is 1 for this closed inline type; the enclosing ResourceManagementPolicy
accepts only schema_version 2. Digests are lowercase 64-hex, counters exact safe integers,
IDs bounded 1–128 UTF-8 characters without NUL, release strings bounded 1–256.
Scopes/metrics/units use the original canonical enums. There are 1–64 metric
slots, 0–64 conditions, 1–64 methods and 1–64 evidence references; the complete
policy remains within the existing 1-MiB/32-workload-profile bound. A new bound
is a representation limit, not a production pressure value.

`coverage_role` is exactly `bound_container`, `all_effective_ancestors`,
`bound_node` or `all_bound_volumes`, matching scope; no selectors or expression
language. Registration expands each role into the current exact UID set and
must independently prove completeness. Each recovery rule references `slot_id` as its
`signal_slot`; one ancestor/volume rule can apply to several fully enumerated
current UIDs. This corrects the possible inference that one abstract slot means
only one actual ancestor/volume. No omitted scope can be silently optional.

`kind` is `complete_extrema`, `qualified_growth_bound` or
`complete_condition_history`. Growth requires explicit nonnegative change/burst
bounds; other kinds require those two fields null. Measurement/clock/transport
error values are explicit nonnegative integers for every method. Metric slots
select extrema or growth; pressure conditions select complete condition history.
CPU throttling and latency require complete extrema over their defined metric
intervals, not an average masquerading as a peak. Growth methods for memory or
available-capacity decline must cover every contender affecting the scope.
The declaration's method evidence must prove that property. No current adapter
has been shown to do so.

All slot/rule/condition/method references resolve exactly, with no unreferenced
mandatory conditions and no unknown conditions treated as clear. An empty
pressure-condition set needs explicit qualification evidence that the selected
platform has no additional vetoes; the schema's empty array is not that proof.
The compiler validates shape and references but always returns unqualified.
Qualification evidence IDs resolve through original protected artifact custody;
no URI retrieval or caller-selected code is part of the pure kernel.

### Registration admission and immutable receipt

The future C-20 integration privately exposes:

```text
admit_resource_registration(connection, *, request_id,
    expected_registration_revision, authenticated_peer, verified_assembly,
    qualification_receipts, observed_topology, binding, runtime_binding_id,
    resource_generation, source_incarnations, clock_correlations,
    cancel_event) -> RegistrationReceipt
```

`authenticated_peer`, verified assembly, qualification receipts and topology are
results from their original service/configuration/platform owners, not accepted
wire dataclasses or body-controlled authority. Current service authorization
precedes lookup/replay; the allowed caller/audience and exact source assignment
come from the current workload identity/registration owner. Human project
permissions do not substitute for that service identity. The owner compares the
full Binding, original signed policy/profile/platform hashes, actual topology,
source images, incarnation and complete slot expansion. Container guards can
claim only their bound container; only qualified C-26 sources cover node,
ancestors/volumes. Workspace advisory inputs never make recovery eligible.

`RegistrationReceipt` has exactly `registration_id`, `revision`,
`request_sha256`, `registration_sha256`, `binding_sha256`, `policy_sha256`,
`profile_sha256`, `platform_profile_digest`, `topology_sha256`,
`qualification_receipt_ids`, `source_assignments`, `receive_clock_id`,
`controller_fence`, `accepted_at`, `dispatch_allowed=false`.
Each source assignment contains `source_id`, `source_incarnation`,
`authenticated_subject_sha256`, `source_kind`, `scope`, `scope_uid`,
`allowed_metric_keys`, `allowed_condition_keys`, `clock_correlation_id`.
The stored canonical request includes every original evidence digest and full
expanded topology. Receipt fields are a projection of that durable request.
Registration renewal uses CAS and a new immutable receipt, never in-place scope
expansion. Revocation fences new ingestion/recovery; replay cannot evade it.

### One canonical observation envelope

Extend the existing closed `ResourceObservationBatch` with required
`metric_coverage` and `condition_coverage` arrays, each bounded 0–64. Empty arrays
mean ingestion-only point observations, never continuous recovery proof. This is
one new canonical envelope; old omitted fields fail schema validation, with no
legacy mode. Preserve the existing receipt schema: it attests ingestion only.
The internal immutable custody record additionally retains the complete batch
bytes/digest, original first-receive pins, registration revision and proof bytes.

Each `MetricCoverage` has exactly `observation_id`, `method_id`,
`clock_correlation_id`, `source_clock_id`, `source_start_ms`, `source_end_ms`,
`coverage_complete`, `max_usage`, `min_available`, `effective_limit`,
`initial_value`, `terminal_value`, `evidence_sha256`. Each `ConditionCoverage`
has exactly `observation_id`, `condition_id`, `method_id`,
`clock_correlation_id`, `source_clock_id`, `source_start_ms`, `source_end_ms`,
`coverage_complete`, `status`, `initial_counter`, `terminal_counter`,
`evidence_sha256`. Every proof joins an original observation in the same batch
and its source/incarnation/sequence/scope UID; it cannot attest a different scope.
Multiple condition proofs per observation are unique by condition ID. Metric
proofs are unique by observation ID. The evidence hash names original source
evidence retained under the admitted source owner, not another fetched URL.

Proof times are exact nonnegative source-clock milliseconds, start strictly below
end. Completeness is an actual boolean. Metric value nullability follows the recovery interval contract below;
growth proofs require an initial exact value, while complete-extrema proofs may
use null initial/terminal values. Condition status is `clear|present|unknown`.
Clear requires a qualified complete event/state history: both counters must be
present, ordered and unchanged, with no reset/wrap/missing interval, and the
method must prove its events cover that entire veto condition. Equal counters
alone are insufficient. A clear claim without complete proof and present,
ordered, unchanged counters refuses; it is not rewritten to unknown. A
persistent already-present condition remains present even if its counter does
not increment. `terminal_value` is optional only by
explicit null; it never substitutes for a bound over the interval.

For growth, use the declared maximum change and burst plus measurement error to
derive a conservative bound over the entire source interval; never accept a
source's less conservative claimed extremum. An upper usage bound is
`initial + error + ceil(rate * duration_ms/1000) + burst`; an available-capacity
lower bound is at most `initial - error - ceil(rate * duration_ms/1000) - burst`.
A negative computed lower capacity is contradictory to any nonnegative claimed
lower bound and refuses; never clip it to zero or convert it into a harmless
gap. The supplied claim must be at least the computed bound for usage, or at
most the computed bound for available capacity. Preserve a supplied stronger
conservative bound. Complete-extrema claims are already qualified conservative
bounds; do not apply measurement_error a second time. Any present initial or
terminal value must respect the claimed upper/lower bound and applicable
finite limit. Contradictory endpoints refuse, and endpoints alone never prove
continuous coverage. If the method cannot cover other writers or maximum jumps,
qualification is unavailable. Continuous extrema must be measured by a
qualified method, not computed from ordinary endpoints.

### Clock correlation and original receipt custody

`ClockCorrelation` has exactly `correlation_id`, `source_id`,
`source_incarnation`, `source_clock_id`, `receive_clock_id`,
`offset_lower_ms`, `offset_upper_ms`, `valid_from_ms`, `valid_until_ms`,
`maximum_transport_lag_ms`, `method_id`, `evidence_sha256`.
Offsets are exact signed safe integers, lower no greater than upper; the
qualification method proves they enclose drift/error throughout the validity
interval. valid_from_ms/valid_until_ms are controller RECEIVE-clock coordinates,
with valid_from_ms strictly below valid_until_ms. Other times/counters are
nonnegative safe integers. Method and lag
cannot exceed the signed declaration. C-20 creates/adopts this correlation only
from a qualified clock owner; the source's own wall-clock claim is insufficient.

For `controller_time = source_time + offset`, guaranteed interval coverage is
the intersection of
`[source_start + offset_upper, source_end + offset_lower]`, the correlation's
validity and times no later than ORIGINAL first receive. Refuse empty/inverted,
overflowing or future results. This narrows uncertainty; it never widens coverage.
Original observation UTC is audit data, not the conversion method.

The new pure `_classify_recovery_coverage(*, batch_json, registration,
observation_candidate, correlations, qualification, received_pins, schema_bytes,
cancel_event)` returns RecoveryCoverageCandidate containing only immutable
RecoveryInterval and RecoveryConditionInterval records and their complete input
fingerprint, `qualified_for_runtime=false`. It verifies all exact custody joins;
it cannot authenticate its arguments. The original C-20 operation stamps receive
times and invokes the observation classifier and coverage classifier within its
owned transaction. That owner atomically retains the actual first accepted new
observation candidate with its envelope, allocated receipt and receive pins.
Exact batch replay preserves the batch receipt; the retained first candidate
separately preserves each observation's original receipt/pins/proofs, including
older observations inside a mixed batch. Changed proof bytes under the same batch
or sequence conflict. Missing old custody means unknown, never a fresh receipt.

Registration/profile/source/clock changes clear tentative recovery windows and
invalidate cached candidates. They cannot delete retained unknown reservations,
stop obligations, failed evidence or predecessor authority. Bounds remain the
selected recovery finite envelopes plus at most 64 total registered metric keys and 64
condition keys; a slot expansion exceeding those limits refuses registration.

### Pure coverage correspondence interface

The selected pure correspondence entrypoint is:

```text
_classify_recovery_coverage(
    *, batch_json: bytes,
    registration: CoverageRegistration,
    observation_candidate: ObservationBatchCandidate,
    correlations: tuple[ClockCorrelation, ...],
    qualification: CoverageQualification,
    received_pins: CoverageReceiveCustody,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RecoveryCoverageCandidate
```

Every input record is its exact named class, frozen/slotted/repr=False and
keyword-only. Collections are exact tuples and canonical bytes. Required fields
have no omitted-field path or supplied default. IDs and SHA256 in the table are
exact strings under the bounded identity/digest rules above; they are not bearer
grants. Refuse arbitrary mappings, duck-typed subclasses and callbacks. The
result's qualified_for_runtime is fixed False and is not a caller-controlled
field. No I/O, clock read, receipt issue, registration, storage or dispatch occurs.

Reuse ObservationRegistration, ObservationReceivePins, ObservationBatchCandidate,
ObservationReplayReceipt and RetainedObservationSequence from the frozen original
observation owner. Define the already selected RecoveryMetricKey,
RecoveryConditionKey, RecoveryRegistration, RecoveryInterval and
RecoveryConditionInterval in the shared pure resource_coverage.py module, and
let resource_recovery.py import those exact classes. This avoids duplicate types and a coverage/recovery import
cycle. No new public wire schema is needed for these private frozen inputs.

Required additional records and exact entrypoint argument types:

| Record or argument | Exact fields/type |
| --- | --- |
| CoverageRegistration | observation: ObservationRegistration; recovery: RecoveryRegistration |
| CoverageMethodReceipt | method_id: ID; receipt_id: ID; receipt_sha256: SHA256 |
| CoverageQualification | declaration_json: canonical bytes; qualification_receipt_id: ID; qualification_receipt_sha256: SHA256; method_receipts: tuple[CoverageMethodReceipt, ...] |
| CoverageIngestionInput | original_batch_json: canonical bytes; receipt_id: ID; first_receive: ObservationReceivePins; first_ingestion_candidate: ObservationBatchCandidate or None |
| CoverageReceiveCustody | current: CoverageIngestionInput or None; retained: tuple[CoverageIngestionInput, ...] |
| RecoveryCoverageCandidate | intervals: tuple[RecoveryInterval, ...]; condition_intervals: tuple[RecoveryConditionInterval, ...]; input_fingerprint: SHA256; qualified_for_runtime: fixed False |
| registration | exact CoverageRegistration |
| observation_candidate | exact original ObservationBatchCandidate |
| correlations | tuple[ClockCorrelation, ...] using its exact selected fields |
| qualification | exact CoverageQualification |
| received_pins | exact CoverageReceiveCustody; when current is present, current.first_receive equals observation_candidate.received_time_pins |
| batch_json / schema_bytes / cancel_event | exact immutable bytes / original pinned schema bytes / threading.Event |

The two nullable fields remain required and have no default or omitted-field
path. The current receipt ID is allocated by the original ingestion transaction
and is provisional until that transaction atomically retains the exact bytes,
actual first accepted new candidate and receive pins, then commits. Authentication,
first acceptance and durable retention are original-owner obligations. A pure
result cannot prove them. A reconstructed candidate or later replay result cannot
replace the retained first candidate. These records are private inputs, not a new
public wire representation or an observation-classifier compatibility path.

#### Original ingestion partitions and replay custody

A present first_ingestion_candidate has disposition new, empty reason_codes,
null prior_receipt_id and fixed false qualified_for_runtime. Its full batch SHA,
ordered validated observation bytes/IDs and receive pins match its owning entry's
exact original envelope and first_receive. The original replay observations and
proposed-new delta observation IDs partition that envelope exactly once. Match
each observation's ID, source, incarnation, sequence and canonical bytes; a digest
alone does not identify it. No observation may be omitted, duplicated or reassigned.
Keep the original replay groups' unique batch/receipt identities and the deltas'
unique source/incarnation identities. A first new result includes at least one
proposed-new observation; an all-old partition cannot claim first new acceptance.

Each delta names one exact source/incarnation and its ordered newly ingested
observations. Their sequences strictly advance from expected_last_sequence and
proposed_last_sequence equals the final sequence. Preserve the original
classifier's allowance for sequence gaps; do not invent a consecutive-sequence
requirement or rederive an unavailable prior head. Embedded delta and replay
qualification fields remain fixed false. Every retained first candidate receives
these checks, including when another required custody entry is unavailable.

The supplied current observation_candidate binds batch_json by its own full batch
SHA and ordered observation bytes/IDs. A present current custody entry binds
those exact complete envelope bytes and its first_receive equals the current
candidate's received_time_pins. For a current new disposition, the present first
candidate is that same complete candidate. For exact whole-envelope replay, the
current replay receipt matches the current original envelope's batch ID, receipt
and every receive pin. ObservationReplayReceipt has no full-envelope digest;
compare envelope SHA only against actual current/first candidate batch_sha256
fields. A sequence's canonical_sha256 covers its observation, not the envelope.

Derive a new observation's original association from its owning entry's first
candidate delta plus that entry's receipt and receive pins. Derive an old
observation's association from that first candidate's original replay receipts.
Resolve each old association to exactly one retained original envelope and compare
batch ID, receipt, every receive pin, exact observation bytes/identity and the
complete ordered metric/condition proof subset for that observation. Its own
first candidate must identify that observation as newly ingested there. A supplied
origin chain claiming a further old origin is contradictory and refuses; no
recursive inference, alias receipt or refreshed receive time is permitted.

For example, A(obs1,100), then B(old obs1,new obs2,200), then exact B replay must
preserve obs1 at A/100 and obs2 at B/200, even after observation sequence-identity
retention has ended. The current batch-level replay group B need not equal B's
original per-observation origin groups. Retained A is consumed through B's actual
first candidate. C3 preserves those associations without changing the original
observation classifier's historical replay disposition or advancing its heads.

Do not duplicate current in retained. Every retained entry must be referenced by
the original associations required by the current envelope. Duplicate batch or
receipt identities, conflicting original bytes or proof subsets, and extraneous
entries refuse. For an all-old rewrapped envelope without a real original envelope
receipt, current is None; never attach an old receipt to different envelope bytes.

When current is None or its first candidate is absent, the current candidate's
available replay_receipts may identify retained entries only for available-evidence
validation. Compare all available receipt/pin/identity/observation/proof-subset
joins and validate each supplied first candidate. This fallback cannot supply the
missing original partition, grant coverage or refresh custody: the entire result
remains empty. An entry without a reference from an available first-candidate
original association or these fallback replay groups is extraneous and refuses.
Exact current-envelope replay may use current itself for its own batch-level
receipt validation, without adding a duplicate retained entry. A fallback
batch receipt never supplies an older observation's original receive or lag
clock. Only an available original entry whose first candidate identifies that
observation as new can supply its actual first_receive. If that provenance is
absent, validate all available clock/custody evidence without manufacturing a
receive timestamp; the well-formed gap still returns wholly empty coverage.

#### Bounded inputs and complete fingerprint

Retain at most 64 original batches, 1-MiB individual canonical envelopes and a
4-MiB aggregate of caller proof/custody byte content. Count every canonical byte
occurrence, including repeated validated observation bytes in the current and
retained first candidates. The exact pinned schema retains its separate bound.
Before traversing a candidate, bound its tuple cardinalities by its bounded
parsed envelope and original record limits. Its validated bytes/IDs match the
envelope cardinality; replay observations and delta IDs cannot exceed or escape
the corresponding envelope. Reject unbounded iterables and arbitrary recursive
object traversal. These representation limits are not platform capacity values.

Use the existing canonical_json and strict_json owners for the closed fingerprint
projection:

```text
{kind: "resource-coverage-candidate-v1", version: 1, value: {
  batch_json, registration, observation_candidate, correlations,
  qualification, received_pins, schema_sha256
}}
```

Each named record projects every declared field under its exact field name,
including fixed false fields, first_ingestion_candidate and explicit None values.
Tuples become ordered arrays preserving every input element. Each canonical byte
field becomes the closed object {json: its strict parsed canonical value,
sha256: SHA256 of its exact original bytes}. Include batch_json, all nested byte
fields, custody entries, correlations, method receipts and candidate fingerprints.
The separately trusted schema contributes its exact pinned SHA256. The
cancellation Event and mutable Event state are control input and are excluded.
Hash the canonical UTF-8 encoding with SHA256 after bounded shape and canonical
validation. Do not rederive candidate fingerprints from unavailable original
registration/replay snapshots or treat those fingerprints as provenance authority.
Well-formed gaps retain this same complete projection and input fingerprint.

Canonical key order is ascending lexicographic UTF-8 canonical_json bytes of
the complete named field projection of RecoveryMetricKey or
RecoveryConditionKey. Dataclass field declaration order does not change that
projection. Registration tuples must already use this order and contain no
duplicate semantic keys. Output intervals sort by that full key, then by the
original source sequence as an integer: sequence 2 precedes 10. Original
uniqueness checks reject ties; never deduplicate observations or intervals.
Fingerprints preserve supplied tuple order without rewriting original input.

The qualification declaration hash must equal the signed recovery registration's
platform_profile_digest. Its qualification receipt ID/hash must match the
RecoveryRegistration fields. Method receipts cover exactly the distinct methods
referenced by all registered recovery metric and condition keys through the
signed declaration, including methods with no proof in this batch. Missing,
extra or duplicate method receipts refuse; every receipt is fingerprinted.
Empty proof arrays cannot narrow the required qualification set. Receipts
refer to the original qualification owner's retained evidence.

Compare both registration views' binding, generation and receive-clock fields.
Recovery metric keys must equal the complete registered_sources expansion of
source ID, incarnation, source kind, scope, scope UID and every allowed metric.
Do not substitute ObservationRegistration.required_keys: that subset retains
its original point-observation completeness meaning. Each recovery key's
signal slot matches its declared scope, metric and unit. No view can extend
the original observation source's allowed scope.

Every signed metric slot and method is fully validated and fingerprinted even
when no registered key uses it. Every mandatory pressure condition must cover
exactly the registered UID set for its scope and coverage role. A condition key
must bind an actual registered source row with that scope/UID and semantics.
Multiple metric sources at one UID do not require a condition assignment from
each source. One or more distinct valid source assignments per required UID
are allowed; preserve every supplied assignment as required evidence and
reject duplicate complete keys. The original topology owner must prove the
roster complete. These checks establish correspondence only; original owners
still authenticate assembly, topology, method evidence and source identity.

ClockCorrelation.valid_from_ms/valid_until_ms are controller RECEIVE-clock
coordinates, with valid_from_ms < valid_until_ms. The conservative guaranteed
coverage is [max(source_start+offset_upper, valid_from_ms),
min(source_end+offset_lower, valid_until_ms, ORIGINAL first_receive_ms)]. Refuse
empty/future/overflowed intervals. Correlation source/incarnation/clock and method
joins remain exact. Offsets are signed safe integers; other times are nonnegative
safe integers. The real clock owner must supply authenticated bounds valid over
that receive interval; this correspondence contract does not create such an owner.
Correlation IDs are unique, at most 256 matching the original bounded source roster; all inputs
are included in the fingerprint and unused or contradictory correlations refuse.

For each consumed correlation, method_id matches the selected proof and signed
method. Its maximum_transport_lag_ms is no greater than that method's signed
maximum, and offset_upper_ms - offset_lower_ms is no greater than twice the
method's maximum_clock_error_ms. Use exact integer comparisons without inferring
a clock center, correction or authenticated clock source.

After resolving the observation's original receipt, require the conservative lag
first_received_monotonic_ms - (source_end_ms + offset_lower_ms) to be nonnegative
and no greater than the correlation's maximum_transport_lag_ms. This bounds the
oldest possible translated endpoint. Compute coverage with that same original
receive time; a later batch's receipt cannot refresh an older observation. All
derived timestamp coordinates remain nonnegative safe integers, even before
interval clipping. Exact comparison intermediates are not themselves timestamps.
Equality at declared clock-error and transport-lag maxima is allowed. Refuse
violations with the fixed clock/overflow diagnostics and require a nonempty
guaranteed interval. Arithmetic correspondence cannot qualify unsupported methods
or authenticate the original clock and method evidence.

The pure result includes only validated intervals and their fingerprint. Empty
proof arrays return empty interval tuples and remain ingestion-only. Incomplete
coverage remains incomplete; the original recovery evaluator decides eligibility.
A well-formed missing current custody, missing required first candidate,
unavailable required original entry or unsupported qualification returns wholly
empty metric and condition interval tuples with the complete input fingerprint.
Structurally valid but unusable method/source combinations include growth for
CPU/latency, condition-history for a metric, a non-condition-history method for
a condition, and workspace-advisory recovery coverage. They are qualification
gaps only after complete input and correspondence validation; this does not
widen signed policy or registration qualification requirements. Unknown or
mismatched identities, scope, units or semantics, missing method receipts,
malformed declarations and later proof contradictions still refuse first.
The schema-valid memory_bytes/volume pair is an unsupported metric/scope
identity and refuses, not a valid-method qualification gap.
A well-formed current unknown disposition likewise supplies no accepted-ingestion
coverage. Do not return partial successful intervals or manufacture complete=False
evidence to fill a gap. Validate every present input's bounded shape/canonical
bytes and all available correspondence before returning empty. Missing evidence
cannot conceal contradictory bytes, receipts, pins, partitions, proof subsets,
unused entries or cancellation. The downstream recovery owner classifies missing
evidence and clears tentative continuity. Malformed shapes, conflicting
identities or proof bytes refuse with fixed sanitized ValueError
resource_coverage_{bytes,json,canonical,schema,identity,shape,duplicate,sequence,
clock,overflow}; cancellation propagates RuntimeError resource_coverage_cancelled.

Focused controls must cover exact replay of an originally mixed batch with
preserved per-observation age, sequence-pruning replay, rewrapped one/multiple
receipt envelopes with current=None and real original entries, missing first
candidates/originals, wrong first dispositions/partitions/deltas, conflicting
proof subsets and duplicate/extraneous custody. Include every-field/null
fingerprint changes, canonical byte projections, byte/tuple bounds and malformed
or cancelled gap paths. Exercise zero/nonzero clock-error bounds, signed offsets,
equality and one-unit excess at error/transport bounds, empty intersections,
timestamp overflow and exact comparison intermediates. Preserve all 132 original
observation behaviors under the mandatory proof arrays. These controls prove
only pure correspondence; they do not qualify a producer or durable store.

Also exercise full allowed-metric expansion versus required_keys subsets,
method receipts with missing batch proofs, fully validated unreferenced signed
slots/methods, omitted ancestor/volume conditions and multiple sources at one
UID. Cover extrema without double error adjustment, stronger growth bounds,
negative lower bounds, contradictory endpoints/clear counters, unsupported
methods followed by malformed evidence, and explicit memory_bytes/volume
refusal. Check named-field order independence, numeric sequence 2 versus 10,
duplicate rejection, and fallback batch-receipt attempts to replace original
observation clocks. Direct key-projection and key-order controls must reject
foreign metaclasses without equality callbacks.

Pure records, conservative conversion and deterministic joins can be authored
without a live adapter. Real qualification receipts, topology completeness,
clock correlations, registered service identity and durable receive stamps require
actual original owner contracts and later qualification.

### Pure recovery correspondence API

The pure C4 evaluator and focused test pair are implemented in
`src/ai_support/resource_recovery.py` and
`tests/unit/test_resource_recovery.py`. Their retained pure source evidence and
final independent review are recorded below; runtime qualification remains open.
The C1 compiler/configuration and C3 coverage source components retain their
separate local acceptance. No C1/C3 type, public schema, service, adapter or
compatibility path is added.

Import the actual `CompiledResourcePolicy`, `CompiledResourceProfile`,
`CompiledRecovery`, `CompiledRecoveryRule` and `_compile_resource_policy` from
`ai_support.resource_policy`; import the actual `RecoveryRegistration`,
`RecoveryMetricKey`, `RecoveryConditionKey`, `RecoveryInterval` and
`RecoveryConditionInterval` from `ai_support.resource_coverage`. Their ownership
and import direction remain unchanged. Reuse `canonical_json` and `strict_json`
from `ai_support.contracts`, and the existing `_instant` and `_counter_state`
from `ai_support.resource_observation_candidates`. Use the existing locked
`jsonschema.Draft202012Validator` and `referencing.Registry`; no dependency
change or file-reading registry construction is selected.

#### Exact entry point and records

```text
_evaluate_resource_recovery(
    *, policy: CompiledResourcePolicy,
    registration: RecoveryRegistration,
    prior: RecoveryState | None,
    evidence: RecoveryEvidence,
    now: RecoveryNow,
    schema_bytes: bytes,
    cancel_event: Event,
) -> RecoveryCandidate
```

The exact tables below give every new field and its annotation. New
records use frozen=True, slots=True, repr=False, kw_only=True. All fields are
explicit; only the three result flags are init=False constant False.
Collections are exact tuples, wire records exact immutable canonical bytes,
identifiers exact strings, counters exact integers excluding bool, booleans
actual bool, and optional values exactly None. No mappings, subclasses,
iterators, coercion, implicit IDs, missing-owner sentinels or caller callbacks.
Private IDs use1–128 Unicode characters with valid UTF-8 and no NUL; digests
are exactly64 lowercase hexadecimal characters. Stop origin decision IDs use
the wire maximum64. Published wire Binding identities retain their maximum512;
the reused C3 registration IDs keep their actual narrower128 boundary.

RecoveryWindow metadata last_sequence, last_evidence_sha256,
last_ingestion_receipt_id and first_received_monotonic_ms are either all null
before any accepted interval or all present. A reset clears only safe_start_ms
and covered_end_ms, retaining last identity and effective_limit. Safe times are
jointly null or ordered; a present suffix requires present last metadata.
Condition windows require effective_limit=None. Metric windows retain the
scope-specific nullable/finite limit, including after a gap or unsafe result.

RecoveryState schema_version remains the new private integer 1; no old persisted
implementation exists to migrate. revision is positive, an absent prior has
expected_prior_revision=0, and a proposed state has revision=prior+1 (or 1).
Exhaustion refuses. No next state means no proposed history append or CAS
action; the original owner must reconcile that boundary.

All fixed reason/action enums and their order are declared in the closed tables
below. The two eligible reasons are mutually exclusive. eligible_mode is
nonnull exactly for disposition=eligible. No candidate is a ResourceDecision,
TaskLaunch, lease, reservation release or initiating-user resume.

#### Exact C4 field, nullability and limit tables

These tables are closed. All listed fields are required; nullable fields
must be supplied explicitly. The three candidate grant/qualification flags are
fixed false fields with `init=False`. Only these new C4 records use the stated
keyword-only constructors; imported C1/C3 record definitions remain unchanged.

##### RecoveryAuthority

| Field | Exact annotation |
| --- | --- |
| `authorization_revision` | `int` |
| `binding_sha256` | `str` |
| `current_status` | `str` |
| `lease_continuity` | `str` |
| `lease_epoch` | `int` |
| `lease_expires_monotonic_ms` | `int` |
| `lease_id` | `str` |
| `receipt_id` | `str` |
| `receipt_sha256` | `str` |

##### RecoveryCandidate

| Field | Exact annotation |
| --- | --- |
| `dispatch_allowed` | `bool = field(default=False, init=False)` |
| `disposition` | `str` |
| `eligible_mode` | `str \| None` |
| `evidence_end_ms` | `int \| None` |
| `evidence_start_ms` | `int \| None` |
| `expected_prior_revision` | `int` |
| `input_fingerprint` | `str` |
| `next_state` | `RecoveryState \| None` |
| `preserved_stop` | `RecoveryStop \| None` |
| `qualified_for_runtime` | `bool = field(default=False, init=False)` |
| `reason_codes` | `tuple[str, ...]` |
| `release_reservations` | `bool = field(default=False, init=False)` |
| `required_owner_actions` | `tuple[str, ...]` |

##### RecoveryContainment

| Field | Exact annotation |
| --- | --- |
| `predecessor_fence_status` | `str` |
| `receipt_id` | `str` |
| `receipt_sha256` | `str` |
| `resource_generation` | `int` |
| `runtime_binding_id` | `str` |
| `state` | `str` |

##### RecoveryEvidence

| Field | Exact annotation |
| --- | --- |
| `authority` | `RecoveryAuthority` |
| `condition_intervals` | `tuple[RecoveryConditionInterval, ...]` |
| `containment` | `RecoveryContainment` |
| `decision_json` | `bytes` |
| `evaluation_id` | `str` |
| `intervals` | `tuple[RecoveryInterval, ...]` |
| `owner_receipt_id` | `str` |
| `owner_receipt_sha256` | `str` |
| `reservation_records` | `tuple[bytes, ...]` |
| `reservation_snapshot_complete` | `bool` |
| `stop` | `RecoveryStop \| None` |

##### RecoveryNow

| Field | Exact annotation |
| --- | --- |
| `monotonic_ms` | `int` |
| `receive_clock_id` | `str` |
| `utc` | `str` |

##### RecoveryState

| Field | Exact annotation |
| --- | --- |
| `binding_sha256` | `str` |
| `condition_windows` | `tuple[RecoveryWindow, ...]` |
| `history_sha256` | `str` |
| `last_evaluated_monotonic_ms` | `int` |
| `last_evaluation_id` | `str` |
| `last_input_fingerprint` | `str` |
| `lease_ever_lost` | `bool` |
| `metric_windows` | `tuple[RecoveryWindow, ...]` |
| `origin_restriction` | `str` |
| `policy_sha256` | `str` |
| `profile_sha256` | `str` |
| `receive_clock_id` | `str` |
| `registration_sha256` | `str` |
| `resource_generation` | `int` |
| `revision` | `int` |
| `same_epoch_disqualified` | `bool` |
| `schema_version` | `int` |
| `stop` | `RecoveryStop \| None` |

##### RecoveryStop

| Field | Exact annotation |
| --- | --- |
| `deadline_monotonic_ms` | `int \| None` |
| `deadline_utc` | `str` |
| `origin_decision_id` | `str` |
| `origin_revision` | `int` |
| `receive_clock_id` | `str` |
| `translation_receipt_id` | `str \| None` |
| `translation_receipt_sha256` | `str \| None` |

##### RecoveryWindow

| Field | Exact annotation |
| --- | --- |
| `covered_end_ms` | `int \| None` |
| `effective_limit` | `int \| None` |
| `first_received_monotonic_ms` | `int \| None` |
| `key` | `RecoveryMetricKey \| RecoveryConditionKey` |
| `last_evidence_sha256` | `str \| None` |
| `last_ingestion_receipt_id` | `str \| None` |
| `last_sequence` | `int \| None` |
| `safe_start_ms` | `int \| None` |

##### C4 nullability

| Surface | Exact rule |
| --- | --- |
| `candidate_next_state` | None only for no-prior normal or prior identity/receive-clock mismatch; no proposed CAS/history append in those cases. |
| `stop` | None only when no original obligation exists; prior stop never erased. |
| `translation_fields` | Receipt ID/hash are jointly null or present. Monotonic deadline None requires both null. Original same-clock stops may have a monotonic deadline and no translation receipt. |
| `window_effective_limit` | Always null for condition/unseen windows; for observed metric follows exact scope/metric finite/null rule and persists after reset. |
| `window_last_metadata` | All four last sequence/evidence/receipt/first-receive fields null only before any accepted evidence; otherwise all present even after suffix reset. |
| `window_safe_times` | Both null or both ordered; present suffix requires present last metadata. |

The candidate's `evidence_start_ms` and `evidence_end_ms` are jointly null
when no common safe interval exists; otherwise both are exact integers with
start less than or equal to end. A zero-duration intersection cannot satisfy
positive stable duration. Counters are exact nonnegative safe integers;
source sequences, lease epochs, resource generations and positive owner
revisions start at one. Audit timestamps retain their existing validator.

##### C4 closed enums

| Field or role | Allowed values only |
| --- | --- |
| `bound_method` | `complete_extrema`, `qualified_growth_bound` |
| `condition_status` | `clear`, `present`, `unknown` |
| `containment_state` | `running`, `stopping`, `quiescent`, `unknown` |
| `current_status` | `current`, `expired`, `unknown` |
| `disposition` | `unknown`, `unsafe`, `collecting`, `eligible` |
| `eligible_mode` | `None`, `same_epoch_owner_recheck`, `new_epoch_owner_recheck` |
| `lease_continuity` | `continuous`, `lost`, `unknown` |
| `origin_restriction` | `warning`, `shedding`, `unknown`, `draining`, `suspended` |
| `predecessor_fence_status` | `proven`, `unproven`, `unknown` |

##### C4 finite bounds

| Bound | Exact value |
| --- | --- |
| `aggregate_bytes` | `4194304` |
| `cancel_event_native_state_entries` | `2` |
| `cancel_event_native_state_sizeof_bytes_max` | `1024` |
| `canonical_wire_identity_characters_max` | `512` |
| `condition_intervals` | `64` |
| `condition_keys` | `64` |
| `envelope_bytes` | `1048576` |
| `max_caller_nodes` | `100000` |
| `max_depth` | `32` |
| `metric_intervals` | `64` |
| `metric_keys` | `64` |
| `origin_decision_id_characters_max` | `64` |
| `output_candidate_bytes` | `1048576` |
| `private_id_characters_max` | `128` |
| `private_id_characters_min` | `1` |
| `reservations` | `64` |
| `safe_integer_max` | `9007199254740991` |
| `schemas_excluded_from_input_envelopes` | `true` |
| `window_per_registered_key` | `1` |

##### C4 reason and owner-action order

Each tuple is unique, contains only applicable entries, and follows its
listed order. Eligible reasons are mutually exclusive; these actions are
unperformed original-owner obligations.

| Position | Reason code | Owner action |
| --- | --- | --- |
| 1 | `not_recovery_state` | `preserve_stop_deadline` |
| 2 | `identity_changed` | `stop_or_reconcile_original_runtime` |
| 3 | `qualification_unknown` | `refresh_current_authority_and_lease` |
| 4 | `evidence_missing` | `verify_reservation_snapshot` |
| 5 | `evidence_stale` | `prove_predecessor_fenced_and_quiescent` |
| 6 | `evidence_incomplete` | `obtain_initiating_user_resume` |
| 7 | `sequence_unresolved` | `admit_new_execution_epoch` |
| 8 | `clock_unresolved` | `reconstruct_under_new_epoch` |
| 9 | `coverage_gap` | `persist_candidate_cas` |
| 10 | `metric_unsafe` | `recheck_before_dispatch` |
| 11 | `pressure_present` |  |
| 12 | `reservation_unresolved` |  |
| 13 | `authority_unknown` |  |
| 14 | `authority_expired` |  |
| 15 | `lease_lost` |  |
| 16 | `lease_unknown` |  |
| 17 | `containment_unresolved` |  |
| 18 | `deadline_untranslated` |  |
| 19 | `deadline_expired` |  |
| 20 | `stable_window_pending` |  |
| 21 | `same_epoch_eligible` |  |
| 22 | `new_epoch_eligible` |  |

##### C4 fixed diagnostics

Malformed input uses exactly these `ValueError` messages; the detailed
mapping appears in the fixed error contract below.

- `resource_recovery_bytes`
- `resource_recovery_json`
- `resource_recovery_canonical`
- `resource_recovery_schema`
- `resource_recovery_identity`
- `resource_recovery_shape`
- `resource_recovery_duplicate`
- `resource_recovery_sequence`
- `resource_recovery_clock`
- `resource_recovery_overflow`

Cancellation uses `RuntimeError("resource_recovery_cancelled")`; arbitrary
exceptions are not normalized into these diagnostics or an ordinary decision.

#### Native cancellation representation and scan bound

For the selected CPython 3.12 native `threading.Event` layout, require exact
`type(event) is Event`, then its exact native `dict` state with exactly two
live entries. Immediately after those type/length checks, require the built-in
`dict.__sizeof__(state) <= 1024` before any iteration, membership lookup or
call to `Event.is_set`. Invoke `dict.__sizeof__` directly, not a caller
method or callback-dispatching size helper.

Only after that physical-storage check may the evaluator scan the two keys,
requiring each key's exact type to be `str`, and require the exact key set
`_cond` and `_flag`. The `_flag` value and the result of the original
`Event.is_set(event)` must each be exact `bool`. Malformed state raises
`ValueError("resource_recovery_shape")`; a valid set flag raises
`RuntimeError("resource_recovery_cancelled")`. A valid clear flag continues.

The evaluator does not inspect the `_cond` value, acquire it or call its
methods. It invokes no supplied key equality/hash/size callback, instance
`is_set` override or native-subclass hook. Preserve ordinary original Event
set/clear behavior and pass that same Event to the actual C1 compiler; never
replace the cancellation object.

A plain dictionary can retain a large backing table after deleting most keys.
Two live entries alone therefore do not bound its scan. The 1024-byte native
representation check rejects that sparse retained storage before scanning, even
when the remaining keys are `_cond` and `_flag`. This is a private
cancellation-input representation and checkpoint-scan bound, not a RAM quota,
total object-graph size, allocator accounting or physical resource guarantee.
It does not change the package's supported Python range or claim cross-version
qualification from the selected CPython 3.12 evidence.

#### Validation, original owners and fingerprints

Validate every supplied argument before any ordinary denial, including evidence
after an already detected gap, all nested prior data, unused source intervals,
all reservations and every original canonical byte field. Check cancellation
before work, in bounded loops, before the C1 call and before returning.

Only exact known record classes are admitted, checked with identity comparisons
before attribute reads, reflection, equality, hashing or sorting. Do not put
an untrusted class into membership/equality operations. Reject foreign
metaclasses, str/int/tuple/bytes subclasses and hostile conversion/iteration
hooks without invoking them. The exact native cancellation representation and
scan bound above applies at every checkpoint, preserving the same Event through
the existing compiler and refusing instance overrides before lookup.

Use existing strict_json and canonical_json, not ad hoc JSON or a file-reading
ContractRegistry constructor. Validate the exact supplied schema length
1,327,879 and SHA256
`d7cab37278e3eb29d0d5f6d0ca341c741c367336f4f6610f652b94181ce52473`
before using it. Construct bounded
local validators for Binding, ResourceDecision, RunResourceReservation and
ResourceObservation with an empty referencing Registry; no resolver/network.
Validate exact numeric/null shapes in addition to JSON Schema. Reuse the
original observation _instant for UTC audit timestamps; it accepts its exact
existing Z/+00:00 spelling and at most six fractional digits. It reads no clock.

Before invoking C1, validate all compiled-record fields and nested tuple members
without caller hooks. Call the existing _compile_resource_policy on the exact
policy.policy_json, registration.platform_profile_digest, pinned schema and
original Event. Compare every field in the recomputed and supplied projections,
including all profile bytes, derived thresholds, qualification bytes, tuples,
input_fingerprint and fixed false flags. A changed supplied derived field is an
identity refusal; invalid original policy bytes retain the mapped fixed reason.
This is revalidation through the single arithmetic owner, not a second compiler.

The original policy's profile_id must select exactly one profile, whose raw
bytes/digest match registration. Policy, platform and profile digests join
exactly. The registration self-digest is SHA256(canonical_json(full named-field
registration projection excluding only registration_sha256)). Project canonical
byte fields as an object with exactly json (strict decoded original document)
and sha256 (raw-byte digest); never re-read, stringify, replace or omit bytes.
Tuples project to arrays in supplied order. All record fields, including false
qualification flags and explicit nulls, participate.

The input fingerprint is SHA256 of the canonical object:

```text
{
  "kind": "resource-recovery-candidate-v1",
  "version": 1,
  "value": {
    "policy": <complete projection>,
    "registration": <complete projection>,
    "prior": <complete projection or null>,
    "evidence": <complete projection>,
    "now": <complete projection>,
    "schema_sha256": <exact schema digest>
  }
}
```

Only cancellation control state is excluded. Record declaration order is not
hashing order. Keep raw canonical bytes represented as above; do not introduce
a second renderer digest or a lossy policy summary.

For a proposed next state, set last_input_fingerprint to this input fingerprint.
Compute `history_sha256` using exactly the canonical object
`{kind: "resource-recovery-history-v1", prior_history_sha256,
input_fingerprint, next_state}`. `prior_history_sha256` is null only without
prior; the full `next_state` projection omits only its `history_sha256` field. Existing prior history is an original-owner custody input; its digest is
not self-authentication and the kernel cannot reconstruct missing predecessor
history. Do not claim otherwise.

Preflight the whole exact-object tree with depth32 and a total 100000-node cap
before large projections. Each policy/registration/prior/evidence envelope is
at most 1 MiB in its canonical projection; absent prior is null. Their aggregate
plus now is at most 4 MiB. Count repeated byte occurrences even with a parse
cache, and bound each raw byte document before parsing. The schema has its
separate frozen bound. At most64 metric keys,64 condition keys,64 intervals of
each kind and64 reservation records; exactly one window per registered key in
a state with matching identity. Keep the returned candidate at most1 MiB.
Reject excess; never evict evidence, truncate arrays or silently narrow a set.

#### Registration, evidence and owner joins

The Binding comparison uses all twelve canonical fields, including nullable
case/generation and exact Run/task/objective/epoch/recovery/authorization fields.
Compare full canonical bindings, never only IDs. Registration resource binding,
runtime binding and generation must join all corresponding evidence records.

Each metric key must match one selected profile recovery rule by rule_id,
signal_slot, scope, metric and unit and the signed qualification slot/role.
Each condition key must match a required condition and its exact signed scope,
role and semantics digest. Require every selected rule/slot and required
condition to have an applicable registered expansion. Enforce canonical full
named-key UTF-8 byte order, duplicate semantic-key refusal and existing source
scope constraints; memory_bytes/volume is identity refusal. Workspace advisory
keys cannot qualify recovery. Every supplied key and interval is checked.

The complete physical topology and allowed-metric/source expansion are original
registration/C3-owner obligations; RecoveryRegistration alone contains no
independent physical topology roster. Do not invent one or claim the kernel
authenticates it. The composed original owner must use the same exact registration
for C3 and C4 and retain the registration/qualification receipt bytes outside the
kernel. C3-produced interval tuples are the intended inputs; C4 never fabricates
their bound/ingestion receipts or reruns a different qualification calculation.
The interval records do not retain all original proof counters, clock correlations
or qualification inputs. C4 checks their available fields and exact joins; it
cannot independently re-prove those omitted C3 inputs. In particular, clear
condition status is usable only as the original C3 owner's complete-history
correspondence output, never as a caller's self-authenticating clearance.

The current observation classifier admits max_age_ms_per_scope as supplied
registration data. C4 has no copy of that mapping. Composition must explicitly
bind it to policy.node_stale_ms for node and policy.local_stale_ms for every
other registered scope, with the policy's max_clock_skew_ms. Composition
tests must construct and check that equality. C4 then uses the selected policy
bounds for original-receive and covered-endpoint age; it cannot prove the omitted
registration mapping itself. This is the selected original-owner prerequisite,
not another timeout or a fabricated adapter.

ResourceDecision must match full Binding, resource_generation, policy_digest,
profile_id and runtime_binding_id. Its canonical dates and allowed_work_classes
are validated but none become permissions. expiry<=now.utc is current authority
unavailable/expired; never infer freshness from an observation's wall clock.
Decision containment_state must equal the supplied containment state; mismatches
refuse identity. Its reservation_ids must be a unique exact set match to snapshot
IDs for an eligibility-capable complete snapshot. No observation ID list is
treated as a substitute for the complete interval evidence.

Every reservation is the existing RunResourceReservation wire record. Validate
its full Binding, Run, profile/policy/runtime/generation and old lease epoch,
unique reservation ID, creation intent, resource class/scope and bounded numeric
fields. Require consumed+uncertain<=reserved. Foreign bindings/identities and
impossible arithmetic refuse identity/schema. Missing/extra records, incomplete
snapshot, nonzero uncertainty, reserved/unknown/released state or null runtime
block candidacy with reservation_unresolved. Only active/draining records with
matching non-null runtime and valid creation intent count as resolved.
No pure record establishes that a creation intent actually completed; the
original owner supplies and authenticates this snapshot. Do not import, mutate,
refund or replace the actual reservation store.

Authority binding_sha256 and authorization_revision join the complete Binding.
lease_epoch joins its execution epoch and every reservation; lease ID and receipt
fields are required original owner inputs. current_status unknown/expired blocks
both modes. A current decision/authority does not repair a lost lease.
lease_continuity=lost or lease_expires_monotonic_ms<=now sets factual
lease_ever_lost; unknown continuity sets same_epoch_disqualified but does not
assert a factual loss. Both facts are sticky as described below.
Containment runtime/generation joins exactly. A new epoch requires quiescent
and predecessor_fence_status=proven, independently of healthy resource metrics.

Absent authority/containment/qualification records cannot be supplied as None
or invented placeholders: required-record omission is malformed shape. A
well-formed owner snapshot may explicitly report unknown using the closed enums
while retaining its genuine original identities. Dataclasses and receipt hashes
are comparison inputs only, never authentication or current-owner proof.

#### Interval validation and monotonic reduction

1. Parse and schema-check every metric observation_json. Verify raw SHA256,
   exact key/source/incarnation/kind/scope/UID/metric/unit, resource binding and
   generation. Reuse the original observation `_counter_state` after exact schema
   and scalar validation: invalid counters refuse schema; incomplete counters or
   a non-complete observation supply evidence_incomplete, never usable coverage.
   Sequence comes from that original observation. Condition sequence is its
   explicit original sequence; source_evidence_sha256 is required.
2. Check 0<=covered_start<covered_end<=first_received_monotonic_ms<=now.
   All receive-clock IDs match current registration, except the separately denied
   original-stop translation case. Validate original UTC receive timestamps
   without deriving monotonic time from them. Future/regressing owner time is
   a clock refusal.
3. Validate exact extrema nullability by predicate. Container/ancestor memory
   uses max_usage and a positive effective_limit; node available memory uses
   min_available and effective_limit=None. Finite storage/inode/PID capacity
   uses min_available and positive effective_limit. CPU/latency use max_usage
   and no effective limit. Other extrema are null; CPU is0..10000 and finite
   values cannot exceed their limit. For a finite bounded metric, effective_limit
   must equal the original observation's limit. Require actual bool complete and
   the closed bound methods; endpoints/averages cannot replace continuous proof.
4. For the selected container memory rule, effective_limit equals the compiled
   container memory limit. An ancestor or other physical scope uses its supplied
   originally qualified finite limit, never an inferred container denominator.
   Compare it to the retained window limit on later sequences. A changed limit
   under unchanged identity/generation refuses identity and requires re-registration.
   C4 does not independently prove real non-container capacity.
5. Tuple order is canonical full key bytes then numeric original sequence.
   Registration/windows have unique keys. Evidence may repeat a key at increasing
   sequences, as the actual C3 output permits; duplicate (key,sequence) refuses.
   Validate all later entries even after a known unsafe/gap.
6. Replay identity is SHA256(canonical_json(complete interval projection)), not
   only observation_sha256 or condition source_evidence_sha256. Thus changed
   coverage, method receipt, first-receive pins or extrema conflict. Equal to
   retained last_sequence requires identical full interval identity, ingestion
   receipt and original receive pin. It gives no new coverage, endpoint or age.
   Lower unrecognized sequence supplies no history: sequence_unresolved, clear
   that key's suffix and preserve its newer retained head. C20 keeps older replay
   receipts; C4's bounded one-head state does not pretend to recover them.
7. New sequences cannot regress the last accepted first-receive pin or covered
   endpoint within a still-active safe suffix. An unresolved lower sequence in
   a call makes that key unusable for the whole call even if a later entry is
   otherwise safe; it cannot erase the unresolved evidence.
8. Freshness requires both now-first_received and now-covered_end <= the exact
   local/node bound. Equality is fresh. Stale original receipt or endpoint,
   incomplete metric proof, unknown condition, missing required interval or
   unsupported qualification clears that key's tentative suffix. Preserve last
   accepted identity and its limit; missing data never manufactures a new head.
9. For fresh complete metrics, compare exact integers:
   container/ancestor memory:100*max_usage < effective_limit*recovery_percent
   and effective_limit-max_usage > response_reserve_bytes;
   node memory/storage bytes/inodes/PIDs:min_available > the selected threshold;
   CPU/latency:max_usage < the selected threshold.
   Equality fails. Signed compiler rules already enforce threshold/reserve
   ordering. Never double-adjust C3's conservative bound or infer a platform floor.
   A condition contributes only a complete qualified clear interval; present
   is unsafe, unknown is unavailable.
10. A fresh unsafe bound or present condition clears that key immediately.
    Within a call, a later genuinely safe interval starts no earlier than the
    preceding unsafe/present interval's covered_end. All unsafe periods remain
    in the input fingerprint. Mere overlap never counts twice.
11. A qualifying interval extends an existing safe suffix only when its start
    is <=the suffix end, otherwise a gap clears continuity and the new interval
    starts a new window. For a previously cleared window, apply the selected
    reset cutoff prior.last_evaluated_monotonic_ms: start=max(interval.start,
    cutoff). Do not emit zero/inverted windows. With no prior history, a
    qualified interval can establish its entire independently covered period.
12. A retained exact replay may preserve only an already established suffix and
    only while its original pins/end remain fresh. It cannot reconstruct a
    previously cleared suffix, move the end to now or earn elapsed duration.
    An evaluation with no required interval clears continuity even if wall time
    passes. A later safe interval may start a genuinely new suffix.
13. The common window is[max(all safe starts),min(all safe ends)] over every
    registered metric and condition. Missing/inverted intersection is no
    coverage. Keep the actual covered endpoint, not now. A zero-duration common
    intersection cannot satisfy positive recovery_stable_ms. Exact duration
    equality qualifies; one millisecond short is collecting.

Re-evaluating identical complete inputs against the same original prior is
deterministic. Reusing prior.last_evaluation_id after that state was persisted
refuses sequence; original C-20 exact-request replay returns its retained original
receipt without constructing a new prior or another allowance. This avoids a
self-referential fingerprint comparison that the stored state cannot reconstruct.

#### State, stop and eligibility table

Validate prior independently before comparing current identities. A changed
registration digest, full Binding digest, generation, policy/profile digest or
receive-clock ID cannot inherit windows. Return unknown/identity_changed,
next_state=None, expected_prior_revision=prior.revision and the retained prior
stop. A clock mismatch also reports clock_unresolved and owner stopping or
reconciliation. Do not rewrite old windows under current keys or use None as
an invented predecessor. All current supplied data still receives validation.

A normal current decision produces unknown/not_recovery_state. With no prior,
next_state is null; with prior, preserve its original restriction/stop/sticky
facts, clear windows and propose the next revision. No normal decision erases
earlier severe lineage. For a new non-normal lineage, origin_restriction is the
current warning/shedding/unknown/draining/suspended state and never changes.

same_epoch_disqualified is the OR of its prior value, original/current
draining/suspended state, lost/unknown/expired lease, and expired/untranslated
stop. lease_ever_lost is the OR of its prior value and actual lost/expired lease.
Unknown authorization alone does not fabricate a lost lease, but blocks eligibility.
Current stronger restrictions still apply regardless of healthy physical data.

Stop handling never computes now+visibility_loss. With no prior stop, a supplied
stop origin must identify the current restriction decision/revision and match
its explicit UTC stop_deadline. If the decision names a stop deadline but no
original stop is supplied, refuse identity rather than inventing a clock.
With a prior stop, absent evidence.stop or null current decision.stop_deadline
cannot remove it. An incoming stop must retain the exact original origin
decision/revision. Same-clock records must have UTC and monotonic ordering in
the same direction; choose the earlier complete record, retain prior on exact
equality, and refuse incomparable orderings as clock. A later proposed deadline
is ignored, never substituted. Do not synthesize a hybrid receipt/deadline.

Translation receipt ID/hash are jointly null or jointly present. An original
same-clock stop may have a monotonic deadline and no translation receipt.
An incoming null monotonic deadline has null translation receipt fields and
means translation unavailable. A supplied record in a different clock is also
untranslated; preserve the original obligation and return unknown with
deadline_untranslated. A nonnull translation receipt pair is retained as
original-owner metadata only when its current clock/pins already match. C4
cannot compute or qualify the missing DeadlineTranslation evidence. Changing
the prior clock still takes the no-state reconciliation path.

A same-clock stop with deadline<=now is expired. It forbids same-epoch work.
After independently proven predecessor fencing/quiescence it may coexist with
new-epoch candidacy and mandatory original stop reconciliation. Untranslated
stop remains unknown even with quiescence until its original owner reconciles
the clock/stop obligation. No UTC rollback increases a monotonic deadline.

After full validation:

- Identity/clock-lineage no-state and normal decisions are unknown.
- Otherwise a fresh complete unsafe latest effective metric/condition is unsafe,
  even if another key is missing; retain all applicable unresolved reasons.
  A later safe suffix in the same call cannot include an unsafe/present period.
- Otherwise missing/stale/incomplete/unqualified/sequence/clock/reservation/
  current-authority/containment/stop uncertainty is unknown.
- Otherwise a complete safe common window shorter than the signed duration is
  collecting/stable_window_pending.
- Otherwise eligibility follows the mode table below.

Same-epoch mode requires original warning/shedding/unknown and a current
ordinary warning/shedding decision, same_epoch_disqualified=False, a continuous unexpired lease, current unexpired
authority/decision, complete resolved reservations, containment running and
predecessor fence proven. It lists current-authority/lease, reservation, CAS and
dispatch rechecks as unperformed duties.

An original unknown state can become same-epoch eligible only after a current
ordinary warning/shedding decision establishes the applicable current gate and
no unknown/lost lease or severe restriction ever disqualified that lineage.
If the current decision remains unknown, return unknown with authority_unknown;
do not use healthy samples to override the controller's current decision.

New-epoch mode requires disqualification or original/current draining/suspended,
a safe complete stable common window, current authority/decision, resolved
held reservations, and independently proven predecessor fencing and quiescence.
Lost/unknown/expired old lease does not become a renewed lease. Always list fresh
initiating-user resume, new-epoch admission and reconstruction as unperformed
actions. Old resource records remain held; C4 never grants a new lease or refunds.

Reason codes are applicable final-state facts in the fixed declared order. An old
lost lease may accompany new_epoch_eligible; it is not a denial of future fresh
admission. authority_expired applies to expired current status/decision, while
old lease expiry yields lease_lost. Missing required evidence uses evidence_missing;
stale uses evidence_stale; incomplete/unknown condition uses evidence_incomplete;
no intersection/hole uses coverage_gap. qualification_unknown covers unsupported
registered recovery source qualification. Malformed declarations refuse instead.

Always list preserve_stop_deadline when preserved_stop is present; list
stop_or_reconcile_original_runtime for a disqualified/untranslated/expired
lineage or unusable identity. Always request current authority/lease and complete
reservation verification before any future execution. A new-epoch route requests
predecessor fencing/quiescence, resume, admission and reconstruction. Include
persist_candidate_cas only for a proposed next state; include recheck_before_dispatch
only for eligibility. These lists describe obligations, not completed actions.

#### Fixed error contract

Use only the selected resource_recovery_* ValueError reasons:
bytes for exact byte/envelope/aggregate bounds; json for strict JSON/UTF-8 failure;
canonical for canonical mismatch; schema for wire/signed-policy shape or impossible
quantities; identity for exact record/digest/limit joins; shape for private native
type/field/nullability/bounds; duplicate for repeated semantic IDs/keys; sequence
for conflicting replay/evaluation ID; clock for future/regressing/incomparable
coordinates; overflow for revision or final-safe-integer exhaustion.

Map known C1 bytes/json/canonical/duplicate/overflow suffixes to the matching
recovery reason; C1 digest to identity; other documented compiler semantic
denials to schema. Map only the exact original cancellation literal to
resource_recovery_cancelled. Do not catch arbitrary RuntimeError or unknown
ValueError as ordinary denial, interpolate caller data, or hide programming
faults behind unknown/success. The same policy applies when reusing _instant:
its known date validation denial becomes clock; unrelated faults propagate.

#### Meaningful focused verification after admission

The focused test owner is `tests/unit/test_resource_recovery.py`. Expected
arithmetic/state transitions must be independently enumerated, not calculated
by calling the implementation under test. Use explicit synthetic values, genuine original compiler calls and
at least one real C3 composition path with all six metric types and required
condition coverage. Synthetic authority/receipt inputs remain explicitly
unqualified comparison fixtures.

Required test groups:

1. Exact signatures/classes/fields/false flags, no source I/O/clock/process
   behavior, immutable results and full source inputs unchanged.
2. Actual C1+C3 import/class identity and six-metric composition using the pinned
   schema; explicit local/node original registration freshness mapping.
3. Full-key/rule/slot/condition and Binding joins, same-UID multiple sources,
   missing node/ancestor/volume/condition, unsupported source and memory/volume.
4. Independent strict threshold equality/one safe unit, nondivisible percentages,
   finite reserve equality, all metric extrema/null/limit ranges and safe-int edges.
5. Stable-duration equality/one-ms short, all-key staggered intersection,
   adjacent/overlapping intervals, one-ms holes, unsafe-to-safe reset cutoff and
   no pre-reset or elapsed-time credit.
6. Freshness exact boundary/+1ms, stale original receive versus endpoint, future
   pins, skew mapping, missing/partial condition and pressure-present veto.
7. Full interval replay identity including modified bound receipts/coverage/pins,
   numeric sequence2 before10, duplicate pairs, old unknown head, retained reset
   metadata, same evaluation ID and deterministic original-prior replay.
8. Changed limits across new sequences, original restriction retention and sticky
   same-epoch disqualification after draining/suspended/unknown lease, without
   falsely turning unknown continuity into factual lease loss.
9. No-prior normal and mismatched prior identity/clock no-state outcomes, complete
   validation after known denial, prior revision overflow and fingerprint/history
   sensitivity to every meaningful field and supplied tuple order.
10. Same-clock earliest-stop preservation across unknown/retry/window reset,
    later ignored proposal, earlier shortening, incomparable UTC/monotonic order,
    null/mismatched clock, wall rollback and no fabricated translation.
11. Same/new-epoch table, expired authority/decision versus old lease, running/
    stopping/quiescent/unknown containment, unproven fence and all owner actions.
12. Existing RunResourceReservation states, exact ID set, full foreign binding,
    uncertainty, null runtime/creation, conservation, no reservation mutation.
13. Hostile metaclasses and exact-native subclasses rejected without equality,
    hashing, iteration, conversion, repr or cancellation callbacks; invalid UTF-8,
    NUL, duplicate/unknown fields, oversized/deep/node-heavy/repeated-byte input;
    fixed errors and cancellation before/within/after each bounded phase.

First run static AST/Ruff --no-cache/format checks. Under fresh host
resource admission and foreground memory supervision, run the new focused unit
file, then its four-file composition selector (new recovery test plus existing
resource_policy, resource_coverage and resource_observation_candidates tests).
Preserve the project's pytest-socket settings and disable pytest bytecode/cache
residue through the owning task's admitted environment. The C1 test's independent
oracle import requires the exact frozen design-validation source closure.
No signing, PostgreSQL, native assembly, measurement, container or network test
is part of this pure selector. Do not collect the nine native assembly cases.
A repeated broad matrix is unnecessary unless changed behavior or a failure
justifies it. The integration owner retains review and acceptance.

#### Pure recovery source evidence

The C4 evaluator and focused test owner are implemented. The retained final
four-file pure selector passed **640 cases in 14.14 seconds** across
`test_resource_recovery.py`, `test_resource_policy.py`,
`test_resource_coverage.py` and
`test_resource_observation_candidates.py`. It preserves all 626 prior cases
and adds 14 physical-storage controls; the earlier and final runs overlap and
must not be added together.

The retained corrected original-source controls produced eight failures and six
passes before the product repair. Initial fixture-compaction errors are retained
and were corrected before changing product source. After the direct built-in
storage guard, all 14 controls pass. They exercise large sparse plain dictionaries
with two remaining entries, clear/set flags, same-size hostile keys, absence of
key callbacks and within-bound native behavior through both the direct checkpoint
and evaluator entrypoint.

The final independent static rereview reported zero material findings. It
confirmed the storage check precedes iteration/lookups, the 14 controls are
meaningful, prior tests remain an exact prefix and the source repair is confined
to the cancellation guard. It ran no tests and does not create a second
640-case result. Retained AST/Ruff/format and scoped review/alignment evidence
belongs to the source task; this documentation update runs no product validators.

Selected suffix/reset cutoffs, sticky restriction/lease history, future-time
refusals, full fingerprints and UTC/monotonic stop preservation remain unchanged.
The evaluator calls the one actual C1 compiler and consumes the actual C3
records. All grant, reservation-release and runtime-qualification flags remain
false. Pure supplied authority/receipt/condition records do not authenticate
their original producers or qualify a platform.

This evidence establishes a tested pure source implementation. It does not
establish a current owner, physical sampling/containment, durable checkpoint or
CAS, recovery clearance, initiating-user resume, runtime grant, REQ-004,
RM-01–RM-12, W-04 or full-feature delivery. Root retains canonical publication
and component acceptance; feature delivery remains unassessed. C5 successor
planning is composed separately by its owner and is not promoted here.

#### C4 publication and original-owner boundaries

The private records, replay/reset rule, retained limit, sticky lineage, stop
comparison, exact snapshot, owner joins and reduction order above are implemented
within the tested pure source boundary. C1 and C3 local source acceptance remains
separate. The retained C4 four-suite run and final independent review bind the
exact composed source/schema/fixture closure; future changes require fresh
admission and validation. Root retains canonical publication and component
acceptance. No original-owner or physical runtime qualification is inferred.

Before product integration, the original C-20 owner must authenticate complete
registration/topology, receipt custody, current Run/authorization/lease/fence/
cancellation facts and reservation snapshots under its locks. It persists the
candidate by expected revision and immutable history, rejects stale candidates
after newer observations, and rechecks current authority before dispatch.
M47 remains the original reservation owner; no pure fingerprint replaces it.

The durable custody store (C5) remains unimplemented. Its record shapes and
original-byte carrier and standalone codec bounds are selected below. Actual
producers, migration allocation and bootstrap/lock integration remain gates.
The existing human/project authority resolver is not a task execution lease.
Existing cgroup capture is partial and unqualified, not a continuous qualified
platform source. No placeholder adapter, permission registry, fake producer,
duplicate allocation ledger or deadline-translation claim closes these gaps.

All C4 grant, release and runtime flags stay false. Publication, producer
authentication, authority, lease, resume, deadline translation, CAS and runtime
dispatch remain unimplemented or unqualified at their original owners.
Design readiness and local pure source acceptance do not close full feature
delivery or runtime qualification.

### C-20 retained state, CAS and stop deadlines

#### Scope of existing authority

`Domain.current_project_authority` reuses current human session/project guards;
it does not establish a task execution lease or fresh initiating-user resume.
`resource_reservations.store` explicitly requires an owned outer transaction and
leaves current Run/auth/profile/source checks to future C-20. M47 already owns
physical conservation, reservation history/outbox and release evidence. Reuse it;
do not create a recovery allocation ledger, refund uncertainty or infer release
from lease expiry. The accepted source does not supply the needed Run resource
decision/lease controller. Its integration remains a real prerequisite.

The selected C5 component is an owner-only application-database transaction
participant for registration custody, observation ingestion, fencing and recovery
CAS. Its storage algorithms below remain a preparation contract. The pure
record/request codecs are implemented with the source evidence below; the
transaction participant and database store are not implemented. The exact C4 source component and current
documentation are accepted locally, with the retained pure evidence above.
Existing C1/C3 acceptance likewise does not supply persistence, an original
producer or runtime evidence.

Before SQL or replay, validate exact input shapes, bounds and scope. Require
an already active `INTRANS` transaction and verify actual `current_user` equals
the existing application table owner established by the checked migration owner.
The tenant/project/principal transaction settings must equal the complete
`Binding`; those settings alone are not authentication. The store never changes
them to fit a request. No runtime or PUBLIC grants, new roles, API, CLI,
background worker or scheduler are introduced. Human project authority is not
service, Run or controller authority.

A participant savepoint may roll back its failed operation while preserving
earlier caller work. The store never commits, changes isolation, reads a clock,
performs network or signature validation, issues a lease, dispatches work or
mutates M47 reservations. Supplied original-owner evidence and time remain
comparison inputs until their actual owning integration authenticates them.

#### Pure record codec preparation before SQL

The implemented pure component is `src/ai_support/resource_control_records.py`,
with focused tests in `tests/unit/test_resource_control_records.py`. It defines
the twelve closed records below, five operation envelopes and four codecs. The
actual C1 compiler, observation classifier, C3 coverage records and accepted C4
records remain their original owners; import their exact immutable types instead
of creating parallel classes or reducers. C4 source acceptance is complete
within its local pure boundary. Its retained 640-case evidence and independent
zero-finding review above remain unchanged.

Pure records and codecs were selected and implemented before allocating the
SQL migration number. This lifted only the numbering-before-pure-codec gate.
SQL implementation still
requires current predecessor reconciliation, root allocation and the existing
registry, dispatcher and installation closure. All eight selected C5 choices,
seven transaction APIs, ten tables, original producer/current-authority joins,
locks, full-candidate comparisons and runtime gates remain in force.

The exact private codec entrypoints are:

```text
_decode_resource_control_request(raw: bytes, *, schema_bytes: bytes, cancel_event: Event) -> ResourceControlRequest
_encode_resource_control_request(value: ResourceControlRequest, *, schema_bytes: bytes, cancel_event: Event) -> bytes
_decode_resource_control_record(kind: str, raw: bytes, *, schema_bytes: bytes, cancel_event: Event) -> object
_encode_resource_control_record(value: object, *, schema_bytes: bytes, cancel_event: Event) -> bytes
```

The record decoder accepts only the twelve exact names below; its encoder accepts
only the corresponding exact native classes. Standalone record wire bytes are
the canonical closed field projection, with no new format, type or kind field.
Every existing field, explicit null and false flag remains present. Decode into
the original C1/C2/C3/C4 classes wherever those types are used. No dynamic import,
caller annotation discovery or arbitrary dataclass serializer is permitted.

The original value closure contains **34 dataclass types**, using the exact
imported classes and complete field layouts from these owners:

| Owner | Count | Original value types |
| --- | --- | --- |
| `resource_policy` | 4 | `CompiledRecovery`, `CompiledRecoveryRule`, `CompiledResourcePolicy`, `CompiledResourceProfile` |
| `resource_observation_candidates` | 10 | `ObservationBatchCandidate`, `ObservationReceivePins`, `ObservationRegistration`, `ObservationReplayReceipt`, `ObservationReplaySnapshot`, `ObservationSequenceDelta`, `ObservationSequenceHead`, `ObservationSource`, `PriorObservationBatch`, `RetainedObservationSequence` |
| `resource_coverage` | 12 | `ClockCorrelation`, `CoverageIngestionInput`, `CoverageMethodReceipt`, `CoverageQualification`, `CoverageReceiveCustody`, `CoverageRegistration`, `RecoveryConditionInterval`, `RecoveryConditionKey`, `RecoveryCoverageCandidate`, `RecoveryInterval`, `RecoveryMetricKey`, `RecoveryRegistration` |
| `resource_recovery` | 8 | `RecoveryAuthority`, `RecoveryCandidate`, `RecoveryContainment`, `RecoveryEvidence`, `RecoveryNow`, `RecoveryState`, `RecoveryStop`, `RecoveryWindow` |

`contracts.ContractRegistry` is a dependency recorded with that closure, not a
dataclass value or a serialized 35th record. The twelve new records and the
`ResourceControlRequest`/`EvidenceBlob` carriers are separate from the 34
original values. No original class, field, schema or owner is replaced.

`ResourceControlRequest` is a private frozen, slotted, keyword-only,
`repr=False` wrapper of the seven exact common-envelope fields plus
`canonical_bytes`. The latter retains the original complete request bytes and is
not a wire field. Its payload is an exact immutable tuple of `(field_name, value)`
pairs in ascending field-name order, with the exact operation-specific keys and
typed values below. It is not an arbitrary mapping. Evidence is an exact tuple
of private immutable `EvidenceBlob` values in unique ascending `evidence_id`
order; each has only `evidence_id`, `media_type` and original byte `content`.
Encode requires the complete projection to equal retained `canonical_bytes`.
These carriers confer no receipt issuance or current authority. Retained
canonical_bytes is checked against the complete 16 MiB request envelope; it is
not another ByteRecord, a 1 MiB structured component or a repeated wire field.

Every projected native byte field uses the same `ByteRecord`, including
`DurableIngestionReceipt.observation_receipt`. That field is exact canonical
public `ResourceObservationReceipt` bytes, not an invented imported class,
dictionary or second receipt issuer. Validate its unchanged four fields and
require `accepted_at` to equal the original
`first_received_pins.received_at`. Retain the original ordered `observation_ids`;
do not sort or rewrite them. The store later joins original batch, receipt and
observation identity and authenticates custody.

All four entrypoints require the exact accepted packaged schema bytes and digest.
The packaged schema is 1,327,879 bytes and is excluded from the 1 MiB original
component ceiling. Its original bytes are pinned, not canonicalized or replaced.
The unchanged Binding schema has **twelve** required fields, including the
existing nullable `case_id`/`generation` conditional. Earlier C5 preparation
counted thirteen; that count is corrected without changing any schema field.

Bound native traversal before projection or base64 expansion: exact built-in
types, maximum depth 32 and 100,000 nodes, counting every occurrence rather than
discounting repeated references. Preserve the original owners' field bounds.
In particular, `ID128` counts Unicode characters, not UTF-8 bytes; Binding keeps
its 512-character identifiers. Clock-correlation offsets retain their signed
safe-integer range. Exact UTF-8 byte limits independently bound serialized
components and requests. Do not apply a blanket 64-item limit to an original
field whose accepted bound differs.

Native cancellation reuses the accepted C4 representation guard: exact Event,
plain two-entry dict with built-in physical size at most 1024 before scanning,
exact `_cond`/`_flag` string keys and boolean flag, then direct `Event.is_set`.
Keep the same Event and inspect no condition object or instance override.
Check cancellation during bounded traversal and before returning.

Pure codecs validate closed shapes, explicit scalar/nullability rules, canonical
bytes and self-contained identity/custody/clock joins. They perform no reduction,
database access, filesystem/network operation, clock read, receipt minting or
current-authority check. Candidate fingerprints remain unchanged and
unauthenticated. The later store must call the actual observation, C3, C1 and C4
owners under its locked originals and compare their complete results.

Only `resource_control_shape`, `resource_control_bounds`,
`resource_control_identity`, `resource_control_custody`,
`resource_control_clock` and `resource_control_candidate` are codec ValueErrors.
Cancellation is `RuntimeError("resource_control_cancelled")`. Store-only owner,
scope, transaction, storage, fence, registration and conflict diagnostics cannot
be fabricated by a pure codec. Reject hostile carriers before callbacks and keep
diagnostics free of payloads and credentials.

The complete request ceiling remains 16 MiB. Standalone records have separate
selected ceilings: 134,217,728 decoded raw-byte occurrences (128 MiB) and
268,435,456 encoded bytes (256 MiB). Final wire depth is at most 32 with
100,000 value/container nodes, including ByteRecord expansion. Count every raw
occurrence, not merely unique byte values. Existing structured-component and
field bounds remain; the actual C3/C4 4 MiB per-invocation budgets are unchanged.

A complete StoreSnapshot can span several requests. Its byte-bearing paths are
scope.binding_json and current/retained original_batch_json plus each first
candidate's validated_observation_bytes. Preserve every original byte and the
full candidate. Existing custody uniqueness rejects repeated batch/receipt
entries; the future store must prove that every projected raw occurrence
corresponds to one charged original copy and never duplicates a selected row
through origin traversal. Repeated Binding digests/fence metadata still count
as separate scalar nodes. The 128 MiB physical payload ceiling belongs to the
whole project; a snapshot selects a subset, not a new accounting ledger.

The representational calculation allows base64 padding per occurrence, at most
128 characters per non-byte scalar and fixed field names below 64 characters.
With the node bound, its conservative upper estimate is 263,123,638 bytes,
within 256 MiB. Binding's 512-character fields stay inside original binding_json
bytes. This ceiling is not measured RAM, database readability or runtime
qualification. No partial snapshot, truncation or new error is introduced;
overflow uses resource_control_bounds. Future actual-store tests must prove the
complete one-copy correspondence and untruncated round trip independently.

The retained focused source run passes **243 tests: 228 codec cases plus 15
unchanged strict-JSON cases**. It covers all twelve records and five complete
requests, every original dataclass identity, exact fields/bytes, nullable
branches, signed offsets, multibyte character bounds, ordered public receipt
IDs, the twelve-field Binding conditional, canonical/base64/hash failures,
hostile native carriers and fixed false flags. Cancellation is checked at
entry, during traversal and before return with the original Event. Real
C1/C2/C3/C4 functions and existing fixture constructors establish pure
interoperability outside the codec; no reducer copy or stub supplies it.

A complete standalone snapshot larger than 16 MiB was encoded and decoded
without truncation. It was built from 40 original ingestion requests and
retained 2,560 observations through exact original batch/candidate fields. An exact
16 MiB request passed and one byte over refused. The 128 MiB raw-occurrence
and 256 MiB encoded standalone ceilings were checked through bounded
arithmetic preflight controls, not full-size allocations. Those controls
also account for repeated raw occurrences and ByteRecord node/depth expansion.
They do not prove measured memory capacity, database readability, physical
retention accounting or runtime qualification. Future store tests must still
prove the complete projected-copy/charged-original correspondence.

Earlier source runs and failures remain retained: two diagnostic controls
exposed float/integer error mapping, and seven controls exposed missing
timestamp, replay/hash, sequence and fixed-value checks. Separate fixture
construction errors were corrected at the fixture owner. Later passing runs
overlap and are not additive coverage. Scoped AST, Ruff, formatting and
alignment checks passed for the earlier candidate. Independent review identified
three source defects: request operation/payload-key strings were hashed before
length admission; RecoveryRegistration omitted the original nonempty metric-key
invariant; and RecoveryInterval omitted original limit equality, finite-counter
bounds and the CPU ceiling. All three are repaired. Four new controls failed
before the first repairs. The 21-case interval matrix produced 13 failures and
eight passes before repair; those failing controls reached the encoder first.
The repaired matrix checks both encoding and decoding against the actual C4
evaluator, including exact-limit, overflow and mismatched-limit cases for all
seven metric/scope slots. The final selection passes 243 tests, with Ruff and
formatting checks passing and zero remaining findings in independent re-review.
The reviewer performed static inspection with all 58 pins unchanged and ran no
tests. Original failures, the prior 218-test author run and later overlapping
runs remain retained and are not additive coverage. This supports local pure
component acceptance; store, SQL and runtime acceptance remain separate.

The passing cases include a RegistrationReceipt and full registration request
with one trusted node adapter source/incarnation assigned to two ancestor
UIDs, and cases spanning distinct supported scopes. Both full assignment keys
remain ordered while source heads keep their pair identity. Actual
Observation/C3 registration checks establish the supplied source-kind
combination. Duplicate full keys, changed-payload duplicates and reversed
same-source scope/UID rows refuse with `resource_control_identity` in both
codec directions. Duplicate or unsorted source-head pairs and unsupported
runtime-guard assignments also refuse. Existing source limits are unchanged.

#### Exact transaction participant API

These are the selected private signatures. Every store participant requires the
explicit accepted `schema_bytes` and the same original cancellation `Event` used
by the actual pure owners. There is one canonical path, with no legacy signature
or compatibility wrapper.

```text
acquire_controller_fence(connection, *, request_bytes: bytes, expected_fence: ControllerFence | None, schema_bytes: bytes, cancel_event: Event) -> ControllerFence
```

```text
record_registration(connection, *, request_bytes: bytes, expected_registration_revision: int, controller_fence: ControllerFence, schema_bytes: bytes, cancel_event: Event) -> RegistrationReceipt
```

```text
revoke_registration(connection, *, request_bytes: bytes, expected_registration_revision: int, expected_status_revision: int, controller_fence: ControllerFence, schema_bytes: bytes, cancel_event: Event) -> RegistrationStatusReceipt
```

```text
read_store_snapshot(connection, *, scope: StoreScope, registration_revision: int, batch_ids: tuple[str, ...], controller_fence: ControllerFence, schema_bytes: bytes, cancel_event: Event) -> StoreSnapshot
```

```text
append_ingestion(connection, *, request_bytes: bytes, expected_source_heads: tuple[SourceHeadRevision, ...], registration_receipt: RegistrationReceipt, batch_candidate: ObservationBatchCandidate, coverage_candidate: RecoveryCoverageCandidate, first_received_pins: ObservationReceivePins, controller_fence: ControllerFence, schema_bytes: bytes, cancel_event: Event) -> DurableIngestionReceipt
```

```text
commit_recovery_candidate(connection, *, request_id: str, request_sha256: str, expected_head: ExpectedRecoveryHead, current_fences: CurrentRecoveryFences, candidate: RecoveryCandidate, evidence_bytes: bytes, controller_fence: ControllerFence, schema_bytes: bytes, cancel_event: Event) -> DurableRecoveryReceipt
```

```text
migrate_resource_control(connection, ledger: str, runtime: str) -> None
```

`acquire_controller_fence` checks the exact request ledger after current
role/scope checks. A new acquisition locks the project budget and binding root,
compares the complete expected predecessor fence/hash and advances the epoch
exactly once, starting at 1. Retain full custody evidence. The initial receive
clock cannot be replaced after that root has registration or recovery
obligations. A DB fence excludes stale DB mutations; it neither proves external
descendant quiescence nor authorizes a replacement controller.

`record_registration` persists supplied original registration evidence. It is
not the separate `admit_resource_registration` authority operation. Require
complete fixed records and joins, an active current fence, exact envelope,
C4's selected registration-digest rule and source assignments equal to the
complete C3 expansion. Append the immutable revision/receipt, status/head and
new source rows atomically. Renewal advances registration revision without
resetting existing source/incarnation heads, recovery state or earlier stop.
A new incarnation requires a newly qualified assignment; old rows remain.

`revoke_registration` is a CAS transition from active to revoked with immutable
status history. A revoked revision never reactivates; a new registration revision
must be explicitly recorded. Revocation fences new ingestion/recovery and replay
of old active registration issuance. Its own exact revocation retry remains
historical. It releases no reservations.

`read_store_snapshot` reads bounded original rows, never caller-supplied heads
or completeness flags. Read all registered source heads and exactly the selected
batches plus their recorded originating custody entries. Require current fence
and active registration and the common lock order below. Return full original
bytes, first candidates, receipts and retained state without silently truncating
or presenting a paginated fragment as complete. The snapshot is not a capability.

`append_ingestion` and `commit_recovery_candidate` follow the original-byte,
recomputation and CAS rules below. A returned receipt is provisional until the
outer transaction commits and remains historical afterward. Neither API can
make its supplied current authority/Run/lease/cancellation facts authentic.

`migrate_resource_control` uses the existing application migration transaction,
checked owner and packaged inventory. It creates empty tables, forces RLS and
revokes PUBLIC access without granting runtime access or committing. The
migration owner allocates the exact next version only after current predecessor
integration; no assumed number, sentinel version, feature flag or alternate
registry is selected here. Migration allocation remains the numbered-migration
coding gate. Isolated store/schema/test source preparation follows the published
interfaces and explicit sequencing below.

#### Closed C5 records

All fields below are required, including explicitly nullable fields. Records
are exact accepted frozen, slotted, keyword-only classes with `repr=False`;
tuples and byte values are detached and fixed false flags use `init=False`.
No subclass callbacks, arbitrary Mapping/Sequence coercion, `getattr`/`asdict`
serialization, pickle, alias or fallback may validate or encode them.

`ID128` is a strict UTF-8 string of 1–128 characters without NUL. Existing
`Binding` identifiers retain their 512-character schema limits and all twelve
required fields. Integers are exact native integers bounded by 2^53−1; bool
and float are never counters. SHA256 is lowercase 64-character hexadecimal.
Tuple fields are exact. Identity collections are duplicate-free and sorted by
complete canonical source/key identity. SourceHeadRevision uses the unchanged
`(source_id, source_incarnation)` pair. SourceAssignment uses the complete
`(source_id, source_incarnation, scope, scope_uid)` tuple, compared
lexicographically by exact string values in that field order. Duplicate full
keys or wrong full-key order refuse with `resource_control_identity`; never
sort, merge or deduplicate caller values to repair them. Source-head SQL keys,
lock ordering and all source-count limits are unchanged. Existing owner tuples retain their
specified order; original public observation IDs are never sorted by this codec. Strict UTC values retain their original owner meaning and precision;
the store does not create a receive timestamp during replay.

The existing `RegistrationReceipt` and `DurableRecoveryReceipt` field sets are
unchanged. `DurableIngestionReceipt` wraps the unchanged public
`ResourceObservationReceipt`, whose exact fields remain `batch_id`, `receipt_id`,
`accepted_at`, `observation_ids`. Its accepted time is the original first receive
UTC, never retry time. Defining a record does not create its original issuer.

##### ControllerFence

| Field | Exact type or constraint |
| --- | --- |
| `acquisition_request_id` | ID128 |
| `binding_sha256` | SHA256 |
| `controller_id` | ID128 |
| `custody_evidence_sha256` | SHA256 |
| `epoch` | positive integer |
| `predecessor_fence_sha256` | SHA256\|null for epoch1 only |
| `receive_clock_id` | ID128 |
| `resource_generation` | positive integer |

##### CurrentRecoveryFences

| Field | Exact type or constraint |
| --- | --- |
| `authority_revision` | nonnegative integer |
| `binding_sha256` | SHA256 |
| `cancellation_revision` | nonnegative integer |
| `containment_receipt_sha256` | SHA256 |
| `decision_revision` | nonnegative integer |
| `lease_epoch` | positive integer |
| `lease_id` | ID128 |
| `owner_clock_pin` | OwnerClockPin |
| `recovery_revision` | nonnegative integer; 0 means absent |
| `registration_revision` | positive integer |
| `reservation_snapshot_sha256` | SHA256 |
| `resource_generation` | positive integer |
| `source_head_revisions` | canonical tuple[SourceHeadRevision], <=64 |
| `stop_sha256` | SHA256\|null only if actual prior state absent/stop absent |

##### DurableIngestionReceipt

| Field | Exact type or constraint |
| --- | --- |
| `batch_candidate_sha256` | SHA256 of exact complete candidate projection |
| `batch_sha256` | SHA256 of original canonical batch bytes |
| `binding_sha256` | SHA256 |
| `controller_fence` | ControllerFence |
| `coverage_candidate_sha256` | SHA256 of exact complete coverage projection |
| `custody_sha256` | SHA256 of complete stored evidence envelope |
| `dispatch_allowed` | literal false |
| `first_received_pins` | exact ObservationReceivePins |
| `observation_receipt` | exact canonical unchanged ResourceObservationReceipt bytes via ByteRecord |
| `prior_source_heads` | canonical tuple[SourceHeadRevision], <=64 |
| `qualified_for_runtime` | literal false |
| `registration_id` | ID128 |
| `registration_revision` | positive integer |
| `registration_sha256` | SHA256 |
| `release_reservations` | literal false |
| `request_id` | ID128 |
| `request_sha256` | SHA256 |
| `resource_generation` | positive integer |
| `source_heads` | canonical tuple[SourceHeadRevision], <=64 |

##### DurableRecoveryReceipt

| Field | Exact type or constraint |
| --- | --- |
| `candidate_sha256` | SHA256 |
| `controller_fence` | ControllerFence |
| `dispatch_allowed` | literal false |
| `evidence_sha256` | SHA256 |
| `history_sha256` | SHA256 |
| `preserved_stop_sha256` | SHA256\|null if C4 explicitly permits absent stop |
| `prior_recovery_revision` | nonnegative integer |
| `recovery_revision` | positive integer |
| `release_reservations` | literal false |
| `request_id` | ID128 |
| `request_sha256` | SHA256 |

##### ExpectedRecoveryHead

| Field | Exact type or constraint |
| --- | --- |
| `authority_revision` | nonnegative integer |
| `binding_sha256` | SHA256 |
| `decision_revision` | nonnegative integer |
| `lease_epoch` | positive integer |
| `lease_id` | ID128 |
| `recovery_revision` | nonnegative integer; 0 means absent |
| `registration_revision` | positive integer |
| `resource_generation` | positive integer |
| `source_head_revisions` | canonical tuple[SourceHeadRevision], <=64 |
| `stop_sha256` | SHA256\|null only if actual prior state absent/stop absent |

##### OwnerClockPin

| Field | Exact type or constraint |
| --- | --- |
| `evidence_sha256` | SHA256 |
| `observation_id` | ID128 |
| `observed_at` | strict UTC string |
| `observed_monotonic_ms` | nonnegative exact safe integer |
| `receive_clock_id` | ID128 |

##### RegistrationReceipt

| Field | Exact type or constraint |
| --- | --- |
| `accepted_at` | strict UTC; original supplied owner pin |
| `binding_sha256` | SHA256 |
| `controller_fence` | ControllerFence |
| `dispatch_allowed` | literal false |
| `platform_profile_digest` | SHA256 |
| `policy_sha256` | SHA256 |
| `profile_sha256` | SHA256 |
| `qualification_receipt_ids` | unique canonical tuple[ID128], <=64 |
| `receive_clock_id` | ID128 |
| `registration_id` | ID128 |
| `registration_sha256` | SHA256 |
| `request_sha256` | SHA256 |
| `revision` | positive integer |
| `source_assignments` | unique canonical tuple[SourceAssignment], <=64; full (source_id,source_incarnation,scope,scope_uid) identity/order |
| `topology_sha256` | SHA256 |

##### RegistrationStatusReceipt

| Field | Exact type or constraint |
| --- | --- |
| `controller_fence` | ControllerFence |
| `dispatch_allowed` | literal false |
| `evidence_sha256` | SHA256 |
| `prior_status_revision` | nonnegative integer |
| `registration_id` | ID128 |
| `request_id` | ID128 |
| `request_sha256` | SHA256 |
| `status` | active\|revoked |
| `status_revision` | positive integer |

##### SourceAssignment

Uniqueness and canonical order use all four fields
`(source_id, source_incarnation, scope, scope_uid)`. Distinct scope/UID rows may
share a source/incarnation; all actual Observation/C3 source-kind, incarnation
and registration joins remain required. Non-key fields cannot distinguish
duplicate assignment keys or create an additional sequence head.

| Field | Exact type or constraint |
| --- | --- |
| `allowed_condition_keys` | tuple[RecoveryConditionKey], canonical order; <=64 |
| `allowed_metric_keys` | tuple[RecoveryMetricKey], canonical order; <=64 |
| `authenticated_subject_sha256` | SHA256 |
| `clock_correlation_id` | ID128 |
| `scope` | one existing ObservationSource scope |
| `scope_uid` | ID128 |
| `source_id` | ID128 |
| `source_incarnation` | ID128 |
| `source_kind` | one existing ObservationSource kind |

##### SourceHeadRevision

Uniqueness and canonical order retain the complete
`(source_id, source_incarnation)` pair, independently of assignment scope/UID.
Multiple supported assignments for that pair share its source head; different
revision or sequence values cannot distinguish duplicate head keys.

| Field | Exact type or constraint |
| --- | --- |
| `last_sequence` | nonnegative exact safe integer; 0 means absent |
| `revision` | nonnegative exact safe integer; 0 means absent |
| `source_id` | ID128 |
| `source_incarnation` | ID128 |

##### StoreScope

| Field | Exact type or constraint |
| --- | --- |
| `binding_json` | exact canonical Binding bytes; all twelve required fields retained |
| `binding_sha256` | SHA256(binding_json) |
| `resource_generation` | positive exact safe integer |

##### StoreSnapshot

| Field | Exact type or constraint |
| --- | --- |
| `controller_fence` | ControllerFence |
| `dispatch_allowed` | literal false |
| `qualified_for_runtime` | literal false |
| `receive_custody` | exact CoverageReceiveCustody with original full bytes/candidates |
| `recovery_revision` | nonnegative integer |
| `recovery_state` | exact accepted C4 RecoveryState\|null |
| `registration_receipt` | RegistrationReceipt |
| `registration_status` | active\|revoked |
| `registration_status_revision` | positive integer |
| `replay_snapshot` | exact ObservationReplaySnapshot |
| `retained_request_ids` | canonical tuple of actual original request IDs owning the selected retained batch receipts; DB-derived, not caller supplied |
| `scope` | StoreScope |
| `source_heads` | canonical tuple[SourceHeadRevision] |

#### Canonical request envelopes and byte custody

Every request is exact canonical UTF-8 JSON. Reject duplicate keys, nonfinite
values, floats, bool-as-counter, unknown fields, invalid UTF-8 and invalid base64
before SQL or replay. Byte values use the closed record
`ByteRecord {encoding: "base64", sha256: SHA256, data: strict-standard-base64}`.
Retain the decoded original bytes verbatim and verify their hash; structured
JSON components must themselves be strict and canonical. Opaque evidence stays
opaque bytes and does not become authenticated authority. No paths, URLs, lazy
references or digest-only substitutes are accepted. Storage projection hashes
remain distinct from C1/C3/C4 semantic fingerprints, which are unchanged.

The common envelope is closed, as are every operation payload and evidence blob:

##### Common envelope

| Field | Exact type or constraint |
| --- | --- |
| `evidence` | tuple[EvidenceBlob] |
| `format` | literal aep.resource-control-store-request.v1 |
| `operation` | fence\|registration\|revocation\|ingestion\|recovery |
| `original_controller_fence` | ControllerFence\|null only first fence |
| `payload` | closed operation-specific object |
| `request_id` | ID128 |
| `scope` | StoreScope projection; binding_json encoded ByteRecord |

##### EvidenceBlob

| Field | Exact type or constraint |
| --- | --- |
| `content` | ByteRecord |
| `evidence_id` | ID128 unique |
| `media_type` | application/json\|application/octet-stream |

##### Fence payload

| Field | Exact type or constraint |
| --- | --- |
| `controller_id` | ID128 |
| `custody_evidence_id` | ID128 referencing evidence |
| `expected_fence` | ControllerFence\|null |
| `receive_clock_id` | ID128 |

##### Registration payload

| Field | Exact type or constraint |
| --- | --- |
| `accepted_pin` | OwnerClockPin |
| `assembly_evidence_id` | ID128 |
| `clock_evidence_ids` | sorted unique correlation_id values; <=256; each evidence blob SHA matches correlation.evidence_sha256 |
| `correlations` | tuple[ClockCorrelation] |
| `coverage_registration` | exact C3 CoverageRegistration projection |
| `expected_registration_revision` | nonnegative integer |
| `qualification` | exact CoverageQualification projection |
| `qualification_evidence_ids` | sorted unique qualification receipt_id plus method receipt_id values; <=65; each referenced digest matches the evidence blob |
| `registration_id` | ID128 |
| `service_peer_evidence_id` | ID128 |
| `source_assignments` | unique canonical tuple[SourceAssignment], <=64; full (source_id,source_incarnation,scope,scope_uid) identity/order |
| `topology_evidence_id` | ID128 |
| `topology_json` | ByteRecord |

The clock list projects exactly each supplied correlation's `correlation_id`,
with its original `evidence_sha256`. The qualification list is the sorted
unique union of `qualification.qualification_receipt_id` and every
`method_receipt.receipt_id`, bound respectively to
`qualification_receipt_sha256` and `receipt_sha256`. Original C3 uniqueness
applies to `method_id`, not to receipt IDs across methods. A shared evidence
ID is permitted only when all referenced digests agree; conflicting digests
refuse. Every referenced evidence blob must have the matching content hash.
Up to 64 methods plus the qualification receipt can yield 65 distinct IDs;
up to 256 correlations retain their original bound. Do not impose a blanket
64-item cap on these derived lists. The separate
`RegistrationReceipt.qualification_receipt_ids` bound remains 64. These
content joins neither authenticate an issuer nor qualify a method.

##### Revocation payload

| Field | Exact type or constraint |
| --- | --- |
| `expected_registration_revision` | positive integer |
| `expected_status_revision` | positive integer |
| `registration_id` | ID128 |
| `revocation_evidence_id` | ID128 |

##### Ingestion payload

| Field | Exact type or constraint |
| --- | --- |
| `batch_candidate` | exact complete ObservationBatchCandidate projection |
| `batch_json` | ByteRecord |
| `correlations` | tuple[ClockCorrelation] |
| `coverage_candidate` | exact complete RecoveryCoverageCandidate projection |
| `expected_source_heads` | tuple[SourceHeadRevision] |
| `first_received_pins` | ObservationReceivePins |
| `originating_batch_ids` | canonical unique tuple[ID128] |
| `qualification` | CoverageQualification |
| `receipt_id` | ID128 allocated by original ingestion owner, unique in scope |
| `receive_clock_evidence_id` | ID128 |
| `registration_receipt` | RegistrationReceipt |
| `schema_sha256` | exact accepted schema digest |
| `source_peer_evidence_id` | ID128 |

##### Recovery payload

| Field | Exact type or constraint |
| --- | --- |
| `candidate` | exact complete accepted C4 RecoveryCandidate projection |
| `compiler_policy` | complete exact CompiledResourcePolicy projection; recomputed via original C1 |
| `current_fences` | CurrentRecoveryFences |
| `expected_head` | ExpectedRecoveryHead |
| `ingestion_receipt_ids` | canonical unique tuple[ID128] |
| `now` | exact accepted C4 RecoveryNow projection |
| `owner_evidence_ids` | canonical unique tuple[ID128] for actual decision/auth/containment/reservation/cancellation/clock snapshots |
| `policy_json` | ByteRecord retaining original canonical policy |
| `prior_state_sha256` | SHA256\|null iff no prior state |
| `recovery_evidence` | exact accepted C4 RecoveryEvidence projection |
| `registration` | exact accepted RecoveryRegistration projection |
| `schema_sha256` | exact accepted schema digest |

Evidence IDs resolve to complete retained `EvidenceBlob` originals. Keep full
batch proof arrays, correlations, qualification and topology originals, first
C3 candidates and their replay partitions. A current batch receipt cannot supply
an older observation's first receive clock. The packaged schema is separately
pinned code input, not a repeated external evidence blob in each operation.

**Recovery owner-custody projection.** Before historical recovery lookup,
validate the following exact bounded correspondence. It records originals from
the outer owner; it cannot authenticate caller-supplied authority or create a
current Run/cancellation producer.

`reservation_snapshot_sha256` is SHA256 of original canonical JSON for exactly
these fields: `kind` = `resource-reservation-snapshot-v1`, `version` = 1,
`binding_sha256` and `resource_generation` from `StoreScope`,
`reservation_snapshot_complete` from `RecoveryEvidence`, and
`reservation_records`, an array of the existing strict `ByteRecord` projections
of every original reservation in its existing tuple order. Preserve exact bytes
and order; do not sort, normalize, omit inactive rows or hash IDs alone. Retain
these canonical snapshot bytes as an `application/json` `EvidenceBlob` whose
hash equals the fence digest. C4 still validates every original reservation,
duplicates, complete binding/generation and reservation-set correspondence.

`RecoveryEvidence.owner_receipt_id` names a retained `application/json` manifest
whose original byte hash equals `owner_receipt_sha256`. Its closed top-level
fields are exactly `format`, `scope`, `authority`, `containment`,
`owner_clock_pin` and `originals`. Fix `format` to
`aep.resource-recovery-owner-snapshot.v1`; the next four values are the complete
accepted projections of `StoreScope`, `RecoveryAuthority`,
`RecoveryContainment` and `OwnerClockPin`. `originals` is a closed object with
exactly six keys: `decision`, `authority`, `containment`, `reservations`,
`cancellation` and `clock`. Each value has exactly `evidence_id` and `sha256`,
using the existing ID128 and SHA256 constraints. Each reference resolves to a
complete retained original with that exact hash. The manifest has no own-hash
field and does not embed the containing `RecoveryEvidence`; no recursive digest
construction is permitted.

`owner_evidence_ids` is the sorted unique exact set of the manifest ID and its
six referenced IDs. Shared IDs require identical hashes and all role-specific
checks. Reject missing/extra IDs, changed originals or inconsistent projections.
The manifest and every original remain within existing per-component, request,
closure and evidence-count bounds; this adds no separate unbounded allowance.

| Role or comparison | Required exact correspondence |
| --- | --- |
| Decision | Original bytes equal `RecoveryEvidence.decision_json`; validated `ResourceDecision.revision` equals `decision_revision`. |
| Authority | Manifest projection equals supplied `RecoveryAuthority`; reference ID/hash equal its receipt ID/hash; authorization revision, lease epoch and lease ID equal the current fences. |
| Containment | Manifest projection equals supplied `RecoveryContainment`; reference ID/hash equal its receipt ID/hash and the current containment digest. |
| Reservations | Original bytes equal the reconstructed snapshot above and its hash equals `reservation_snapshot_sha256`. |
| Cancellation | Original is a complete canonical schema-valid `Run`; `cancellation_generation` equals `cancellation_revision`, including a genuine observed zero. |
| Clock | Manifest pin equals the supplied current pin; reference ID/hash equal its observation ID/evidence hash. Pin UTC, monotonic milliseconds and clock ID equal the corresponding `RecoveryNow` values exactly. |

The Run original must match the Binding's `tenant_id`,
`application_project_id`, `run_id`, `case_id` and `objective_revision` exactly;
Run `case_generation` must equal Binding `generation`. Require the
original complete Run even for generation zero. An Event, Case cancellation
receipt, decision revision, lease epoch or default zero is not a substitute.
The clock has no separate inferred age rule. Authority, containment and clock
receipt bytes retain their existing owning producer's format; do not define them
as a projection containing their own receipt hash. C5 checks retained bytes,
hashes and the manifest's exact typed correspondence, not those producers'
authentication or current external state.

The original outer Run/recovery owner obtains and rechecks these originals under
authorization, Case, Run/lease and M47 locks, constructs the snapshot/manifest
and invokes C5. The actual locked Run/cancellation producer remains an explicit
integration dependency. Source-preparation tests may declare synthetic originals
but obtain no current-authority, dispatch, runtime or release credit. C5 retains
its current checked SQL owner/scope/fence/registration checks before replay,
full actual C1/C4 recomputation and atomic history/receipt/outbox publication.
Implement these custody checks in the owned store participant without changing
C4 fingerprints, reducers or the existing 34 record value shapes.

Test independent snapshot byte/hash calculation, reordered or changed originals,
completeness changes, missing/extra/duplicate references, wrong hashes, Run scope
or generation mismatch, Case-receipt substitution, guessed-zero cancellation,
clock mismatch and recursive/self-hash attempts. Native SQL acceptance must
independently observe exact retained bytes and no partial publication on any
rejection. Real cancellation qualification additionally observes the original
Run owner change and recheck its generation.

#### Original replay and reducer recomputation

For new ingestion, acquire budget/root/source locks, check active registration
and the complete current fence, and compare every expected source revision.
Reconstruct the prior replay and receive-custody snapshot from the store's actual
rows. Follow each first candidate's recorded originating batch IDs, with the
bounded closure below and no partial success. Run the actual observation
classifier and then C3 coverage classifier with the original full batch bytes,
first receive pins, per-observation custody, accepted schema and same `Event`.
Require complete candidate projection equality, not digest-only agreement.
Only a genuine new accepted disposition issues a receipt and CAS source deltas;
unknown/refusal issues no receipt and advances no head. Mixed new/old batches
retain original per-observation origin partitions and age.

For ingestion/recovery replay, current owner/scope/fence and active registration
checks precede historical lookup; fence acquisition, new registration and
revocation retain their operation-specific predecessor checks above. The durable
request identity includes tenant, project, full Binding
digest and resource generation. A reused request ID must preserve its operation,
complete original request bytes and original expected predecessor bytes. An
exact retry after later revisions returns the immutable original receipt without
writing head, quota, history or outbox. Changed expected bytes conflict. The
same exact existing batch under a different request ID returns its original
receipt without an alias ledger row; the owning caller can retry by batch key.
Reusing a batch, receipt or sequence identity with changed bytes conflicts.
Revoked registration cannot turn historical issuance or ingestion replay into
acceptance; exact revocation replay is only historical.

The separately supplied current `controller_fence` is checked against the stored
current fence. An old request retains its original envelope fence and its old
receipt, even when replay is admitted under a newer current owner. It never
reactivates that old fence. A new mutation requires envelope, supplied and
stored fences to agree. This distinction is not a retry path around current
registration status, role or scope checks.

For recovery, `evidence_bytes` is the complete recovery request envelope; its
SHA must equal `request_sha256`, and its request ID and expected head must equal
the explicit arguments. Load the locked original prior state/history and all
referenced original ingestion/evidence rows. Recompile retained canonical policy
through actual C1 `_compile_resource_policy`, compare the complete immutable
`CompiledResourcePolicy`, then invoke actual accepted C4
`_evaluate_resource_recovery` with the locked prior state, original bounded
inputs, schema, same `Event` and explicit original-owner `RecoveryNow`.
Require complete returned candidate equality. No reducer copy, stub or supplied
candidate bit substitutes for either owner.

Every expected head/fence field must equal the supplied current comparison
inputs and stored original joins before a new commit. Require non-null
`next_state` with exact prior+1 revision; a null/mismatched result creates no
state/history. Preserve C4's existing history hash semantics, full source and
registration identity, original state/stop and all false grant flags. Current
Run, authority, lease, cancellation, containment, reservation and clock inputs
are not self-authenticating: the original outer owner must obtain and recheck
them under its locks after waiting.

Atomically update recovery root, complete history/evidence, immutable
request/receipt and one `candidate_changed` outbox row. The outbox observes a
candidate change, carries no execution command and has no delivery worker in
this component. A failed CAS or participant cancellation publishes nothing;
a caller rollback removes all provisional effects and custody charges. A fresh
original-owner snapshot is required after conflict; a retry cannot reset a
window or deadline.

#### Ten-table storage and constraints

Every table includes tenant and project. Every binding-scoped key and foreign
key includes the complete Binding digest and resource generation, never a
cross-tenant digest-only join. Scalar projections, numeric/text bounds, closed
JSON records and digest comparisons must agree with retained original bytea.
Use fixed SQL/schema/table identifiers and parameterized values. Do not accept
caller role names, SQL, lock clauses or counter deltas.

##### Resource control budgets

Table: `resource_control_budgets`.

- Key: `(tenant_id,application_project_id)`.
- Stored columns: `charged_payload_bytes bigint, request_count bigint, binding_count bigint`.
- Invariants: nonnegative exact capped counters, serialized project row; update only by fixed store transaction; no exposed caller delta; count octet_length of every retained bytea copy, so duplicate physical copies are charged.

##### Resource control roots

Table: `resource_control_roots`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation)`.
- Stored columns: `binding_bytes bytea, fence_epoch bigint, fence_bytes bytea, registration_revision bigint, registration_status_revision bigint, registration_status text, recovery_revision bigint, recovery_state_bytes bytea nullable, stop_bytes bytea nullable, history_sha256 text nullable`.
- Invariants: full Binding bytes immutable; positive generation; root fence/head update only by exact CAS; stored stop survives registration/fence/recovery changes and cannot be replaced with later/incomparable deadline.

##### Resource control requests

Table: `resource_control_requests`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,request_id)`.
- Stored columns: `operation text, request_bytes bytea, request_sha256 text, expected_bytes bytea, receipt_bytes bytea, receipt_sha256 text`.
- Invariants: immutable exact request/expected-predecessor replay ledger for every mutation; changed request/operation/expected bytes conflicts; old receipt exact replay never writes.

##### Resource control registrations

Table: `resource_control_registrations`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,revision)`.
- Stored columns: `registration_id text, registration_bytes bytea, receipt_bytes bytea, request_id text`.
- Invariants: immutable canonical complete C3 registration plus source assignments/evidence request; same-scope registration_id unique; exact C3 joins and accepted C4 digest rule.

##### Resource control registration status

Table: `resource_control_registration_status`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,status_revision)`.
- Stored columns: `registration_revision bigint, status text, request_id text, receipt_bytes bytea`.
- Invariants: append-only active/revoked history; active on new registration only; old revoked revision never reactivated.

##### Resource control sources

Table: `resource_control_sources`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,source_id,source_incarnation)`.
- Stored columns: `revision bigint,last_sequence bigint`.
- Invariants: empty0/0 or positive accepted revision/sequence; unique source identity; preserve old incarnation rows; increment revision once per new accepted delta, not every observation.

##### Resource control ingestions

Table: `resource_control_ingestions`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,batch_id)`.
- Stored columns: `receipt_id text, batch_bytes bytea, batch_sha256 text, candidate_bytes bytea, coverage_bytes bytea, custody_bytes bytea, receipt_bytes bytea, request_id text`.
- Invariants: receipt_id unique within full scope; preserve first receive, full proof arrays, first candidate and original per-observation origin partitions forever; replay never inserts.

##### Resource control sequences

Table: `resource_control_sequences`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,source_id,source_incarnation,sequence)`.
- Stored columns: `observation_id text, observation_bytes bytea, observation_sha256 text, originating_batch_id text`.
- Invariants: observation_id unique in scope; composite FK to original ingestion and source; immutable exact bytes; proof remains in original full batch.

##### Resource control recovery history

Table: `resource_control_recovery_history`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,recovery_revision)`.
- Stored columns: `prior_revision bigint, candidate_bytes bytea, evidence_bytes bytea, state_bytes bytea, stop_bytes bytea nullable, receipt_bytes bytea, history_sha256 text, request_id text`.
- Invariants: prior+1 exact, complete originals; FK request receipt and referenced ingestion receipts; no state/history on null next_state or failed CAS.

##### Resource control outbox

Table: `resource_control_outbox`.

- Key: `(tenant_id,application_project_id,binding_sha256,resource_generation,recovery_revision)`.
- Stored columns: `event text constrained candidate_changed, record_bytes bytea`.
- Invariants: immutable one per recovery-history revision, same transaction, dispatch_allowed/release_reservations false; no execution command or delivery worker in scope.

Original request, registration, status history, ingestion, sequence, recovery
history and outbox rows are immutable where specified; updates/deletes cannot
silently replace proof custody. Mutable root/source projections use their exact
CAS and are validated by database constraints as well as the participant.
No pruning of live replay, first-receive or stop evidence is supported.

Enable and FORCE row-level security with exact tenant/project policies on all
ten tables. Revoke PUBLIC access, including function execution, and give the
application runtime role no C5 access. The checked application table owner is
trusted; this is not a claim against a DBA/superuser or an owner deliberately
disabling its own constraints. No SECURITY DEFINER helper is needed for this
owner-only participant. A fixed trigger, if used, pins
`search_path=pg_catalog,pg_temp` and revokes PUBLIC EXECUTE. Existing Domain human
access and M47 grants remain unchanged.

#### Shared lock order and current fences

The selected order refines the earlier source-only ingestion description.
Every C5 mutation takes the project custody-budget row, then the full
Binding/resource-generation root, then all required source heads in canonical
`(source_id, source_incarnation)` order, then immutable receipt keys. The root
serializes fence, registration, revocation, ingestion and recovery publication.
Read snapshots use the same order with appropriate shared root/source locks
inside an outer transaction. Ingestion cannot validate a fence or quota from an
unlocked predecessor and later publish behind a concurrent revocation.

The complete integration order begins with the existing enclosing authorization
and Case locks, then actual Run/lease locks, then M47 physical pool, tenant
allocation, project allocation, vector and reservation locks when needed,
followed by the C5 budget/root/source order. Registration mutations use that same
C5 order. No callback or participant acquires an earlier-ranked lock afterward.
The actual Run owner must supply missing outer locks; C5 cannot invent them.
This serializes custody mutations within a project and makes no throughput claim.

Recheck exact CAS after blocking acquisition. Before runtime publication, the
original outer owner freshly checks authority, time, cancellation, registry
revision and every source version. The store itself reads no clock. Current
Run and lease snapshots are not fabricated from matching IDs or the human
project resolver. Current source changes invalidate older candidates until
reevaluation; unsafe evidence cannot be hidden by delayed decision processing.

Registration renewal never zeros existing incarnation heads, clears recovery
state, replaces an earlier stop or transfers physical capacity. A changed
registration digest may cause C4 to produce no next state; retain the prior
state/stop and require original-owner reconciliation or a properly fenced new
generation. A new generation does not erase predecessor obligations.

A later dispatch owner rechecks current decision, source versions, profile and
registration, authority, lease, cancellation, resource generation and
containment inside its real dispatch transaction. Same-epoch eligibility is
only for uninterrupted permitted ordinary work. Suspended/draining/lost-lease
work still requires genuine fresh resume, old-writer reconciliation and a newly
admitted epoch. Local containment remains independently restrictive.

#### Finite custody budgets and closure reserve

| Selected preparation bound | Limit |
| --- | --- |
| Complete encoded request, including all evidence | 16 MiB |
| Each original structured JSON component | 1 MiB |
| Existing C3/C4 semantic aggregate | Their unchanged 4 MiB bounds |
| Registered sources / selected replay batches | 64 each |
| Selected retained sequence entries per snapshot | 256 |
| Binding roots per project | 256 |
| Durable mutation request receipts per project | 4096 |
| Charged retained bytea payload copies per project | 128 MiB |
| Ordinary receipt / payload cutoff | 3840 / 112 MiB |
| Reserved closure receipt / payload allowance | 256 / 16 MiB |

Charge `octet_length` of every actually retained bytea copy, including request,
receipt, history and outbox copies. A digest does not remove a physical copy's
charge. Serialize the budget check and actual insertions in the same transaction;
no exposed caller delta can change counters. Historical exact replay is read-only
and adds no charge, including at the ceiling. Snapshot closure beyond its bounds
refuses instead of returning incomplete evidence as complete. The narrower C5
snapshot bound does not change the original classifier's bounds.

Ordinary new binding, registration and ingestion stop at the ordinary cutoff.
The closure reserve supports revocation, same-root fence and recovery obligation
records only. A fence using reserve must name the exact existing unresolved
root; it cannot create another binding. A recovery proposal cannot spend reserve
to admit new resource work. There is no deletion, TTL, eviction, automatic quota
increase or reset on fence/generation change.

Finite reserves cannot promise unlimited cleanup history. Closure exhaustion
returns a fixed refusal with prior state and stop/reconciliation duties intact;
the actual owner still must perform those duties. These are deterministic store
preparation ceilings, not measured production sizing, retention policy, signed
resource allowance or a second physical accounting ledger.

#### C5 fixed diagnostics and verification

Closed input failures use fixed `ValueError` codes only:

```text
resource_control_shape
resource_control_bounds
resource_control_identity
resource_control_custody
resource_control_conflict
resource_control_fence
resource_control_registration
resource_control_clock
resource_control_scope
resource_control_transaction
resource_control_owner
resource_control_storage
resource_control_candidate
```

Cancellation raises `RuntimeError("resource_control_cancelled")`. Preserve
actual psycopg transaction/SQLSTATE categories without wrapping arbitrary SQL
failures as authorization errors. Only a named owned constraint may map to its
corresponding fixed code; unrelated SQL failures propagate. Never echo payloads
or credentials in diagnostics.

The meaningful focused families below are planned, not executed evidence. Use
the existing original PostgreSQL fixture, product foundation/migration owners,
distinct owner/runtime connections and independent read-only observation. Real
SQL effects do not turn synthetic capacity, Run, controller, release or source
facts into authenticated original producers.

| Family | Required independent oracle |
| --- | --- |
| `RC-SHAPE` | Exact classes/native scalar checks; all bool-as-int,float,subclass/metaclass,duplicate JSON keys,unknown keys,invalid UTF8/base64/hash,mismatch original canonical bytes and oversized input refuse with no SQL. Positive full nested receipts retain all fields. |
| `RC-OWNER` | No transaction refuses; runtime role and wrong actual owner refuse before replay; cross tenant/project/principal scope rejects; FORCE RLS with normal owner and runtime has no direct SELECT/INSERT/UPDATE/DELETE/TRUNCATE or callable function grants. No claims against superuser/DBA. |
| `RC-MIGRATION` | Actual db.migrate + registry executes empty C5 migration once; injected ledger-write fault rolls back all C5 DDL and ledger, earlier tables/rows and M47 counters unchanged; retry applies once; second migration byte/row stable. Fixture predecessor skips only C5 at actual registry owner, not hardcoded priorrelease. |
| `RC-FENCE` | Two real connections race same expected fence; one new epoch wins and loser has zero effects. Lost result exact replay no new epoch. Old fence cannot mutate after winner; changed request conflicts. Initial clock and earlier stop never reset. |
| `RC-REGISTRATION` | Exact registration evidence/complete source expansion; renewal CAS, revocation, blocked old active-issuance replay; another source's subject/scope/metric/condition/topology digest invalid. No synthetic fixture input called authenticated registration. |
| `RC-INGEST` | Real original C3 classifiers execute on exact DB predecessor snapshot. Genuine new, exact batch replay, mixed new+old and missing old custody cases. Per-observation firstreceipt/pins preserved across mixed replay. Changed proof-only bytes/batchID/receiptID or sequence collision refuse, unknown creates no receipt/no head advance. Snapshot closure overflow refuses without partial success. |
| `RC-CAS` | Two connections contend on source revision and recovery revision; single winning head/history/receipt/outbox; loser rollback has no quota charge or partial rows. Retry same original expected after later successful revisions returns historical immutable receipt, not current grant. New request with stale expected refuses. |
| `RC-RECOVERY` | Invoke actual accepted C4 for synthetic positive and unsafe/unknown cases, then original storeparticipant. Verify complete input/candidate/next state/history hash/source/registration joins; altered retained proof or missing evidence refuses. Null next state does not commit. Reservation rows and M47 charged counters unchanged; all false flags preserved. |
| `RC-STOP` | First restriction stop persists across same clock fence takeover, registration renewal, unknown samples and eligible candidate. Earlier constraint accepted only as complete C4record; later/incomparable or new clock rejected. No now+visibility_loss or translation by UTC. |
| `RC-ROLLBACK` | Actual outer transaction abort after store returns removes every head/request/history/outbox/quota effect; inner failure preserves outer user's earlier unrelated work through savepoint. Product does not commit. Cancellation before publication leaves zero effects. |
| `RC-EXHAUSTION` | Exact bytes/receipts/bindings limits and one-over using actual charged payload copies; ordinary cutoff preserves reserved closure allowance. Closure exhaustion denies additional write retaining prior obligations; no pruning or ttl. Historical replay remains read-only even at the limit. |
| `RC-INDEPENDENCE` | Independent DatabaseFixture.observe SELECT validates rows/constraints/privileges; never read through store result alone. Race barriers and declared fault wrappers are fixture control, not runtime qualification. PostgreSQL/container execution requires separate admission. |

Faults, predecessor setup and race barriers are declared fixture operations.
Observe actual reducers and store participants; preserve M47 counters/history
and independently inspect complete rows, constraints and privileges. Never
infer one-winner CAS, exact replay, mixed original custody, cancellation rollback
or cleanup from the returned receipt alone. Database fixture execution needs
its own admission; none is implied by this selected design.

#### C5 implementation and clock boundary

The selected C5 records, seven transaction APIs, ten tables, recomputation,
finite custody and lock order close the storage preparation design. The pure
record/request codecs are implemented with the retained source evidence above;
all three confirmed review findings are repaired, with 243 passing tests and
zero remaining findings in independent re-review. Store
implementation, original PostgreSQL validation and runtime qualification
remain pending. Exact C4 source/type acceptance is complete within its local
pure boundary. The codec step precedes SQL numbering. Current predecessor
reconciliation and serial application migration allocation/registry integration
remain required before ordinary-path acceptance.

The accepted current predecessor includes M61, the Resource C1/C3/C4 owners and
all four C5 codecs. HumanIdentityLease owns the next allocation, M62; C5 does not
consume it. With the required schema dependency published, one isolated lane may
prepare resource_control_store.py, resource_control_schema.py and focused store
tests against these exact interfaces. This preparation owns neither the numeric
migration module nor shared registry/catalog files. It creates no tables, runs no
native database workflow and supplies no storage or runtime acceptance.

Root assigns the C5 forward migration only after the actual M62 predecessor is
integrated, then integrates its numbered migration and the complete ordinary
catalog/installation path serially. Original PostgreSQL acceptance waits for that
combined path. No guessed number, sentinel, alternate registry, stub migration,
implicit schema loader or compatibility signature is permitted.

Initially one independently identified receive clock is supported per full
Binding/resource generation. Preserve original UTC and monotonic pins and the
earliest complete stop. Different-clock ingestion or recovery refuses; fence
changes and registration renewal do not reset clocks/windows. C5 implements
no `DeadlineTranslation` and invents no clock or translation issuer. The
original-owner requirement below remains the boundary for any future qualified
translation.

Service-peer registration, current Run/lease/fence/cancel/resume authority,
qualified topology/source images/method receipts, original receive-clock and
correlation custody, external descendant quiescence and original deadline
translation remain separate unfinished owners. Human authority, pure
fingerprints and database fencing do not substitute. All stored candidacy
flags remain false for dispatch, release and runtime qualification wherever
those fields are present.

#### Deadline identity and translation

Persist the original `RecoveryStop` at first restriction, including origin
decision/revision, original clock ID, monotonic deadline and audit UTC deadline.
Unknown samples, polling, retry, controller restart and publication do not compute
another `now + visibility_loss`. Later constraints may shorten that deadline only.

A controller process restart on the same independently identified boot/monotonic
clock can retain the original deadline, after fencing the prior controller and
resolving custody. A different receive clock cannot compare old monotonic numbers.
It needs a **qualified** `DeadlineTranslation` with exactly `translation_id`,
`original_stop_sha256`, `old_clock_id`, `new_clock_id`,
`old_anchor_monotonic_ms`, `new_anchor_monotonic_ms`,
`elapsed_lower_bound_ms`, `elapsed_upper_bound_ms`, `evidence_sha256`,
`authority_receipt_id`. The trusted elapsed interval must cover downtime and
clock uncertainty. Bound the new deadline using maximum possible elapsed time:

```text
remaining = old_deadline - old_anchor_monotonic - elapsed_upper_bound
new_deadline = new_anchor_monotonic + max(0, remaining)
```

All arithmetic is exact; remaining <= 0 means already due. Compare and preserve
any earlier operation/exhaustion deadline too. The new anchor is independently
observed at the translation instant; stale translations are not renewed. Without
such a clock owner/evidence, mark translation unavailable, deny same-epoch work
and require the existing owner to stop/reconcile. UTC wall-clock subtraction,
NTP claims, a process start time or a newly chosen grace period are not substitutes.
No qualified translation producer is currently demonstrated. This fail-closed
path allows source preparation without inventing one.

### Required tests and proof levels

Use explicit synthetic profile values supplied by fixtures; do not turn them
into application defaults. The meaningful pure tests are:

1. Every allowed metric/predicate/scope combination; complete required slot and
   condition inventories; omitted ancestor/node/volume/condition, extra keys,
   duplicate IDs, advisory source and unknown qualification all deny eligibility.
2. Explicit node recovery floor above warning; storage/inode/PID recovery above
   reserve; CPU/latency recovery below pressure thresholds; invalid inversions,
   impossible finite limits and memory threshold duplication refuse.
3. Exact integer memory comparisons including nondivisible percentages,
   safe-int extremes and no float rounding; strict threshold equality fails,
   one safe unit succeeds, stable-duration equality succeeds and one-ms short
   remains collecting. Arithmetic intermediates cannot overflow silently.
4. All-six-metric common-window intersection, staggered sources, adjacent and
   overlapping coverage, one-ms holes, contradiction inside an otherwise safe
   interval, missing final interval and no elapsed credit from idle evaluations.
5. Safe endpoints/CPU average without interval-bound proof remain unknown;
   complete extrema and qualified conservative growth bounds can prove only
   their supplied covered period. Clock uncertainty narrows rather than extends.
6. Exact batch/sequence replay keeps original receive pins and safe endpoint;
   conflicting replay refuses; missing originating metadata, old unknown
   sequence, source reincarnation, receive-clock restart and time regression
   cannot acquire freshness or inherited duration.
7. Full Binding substitutions, policy/profile/platform/schema drift, resource
   generation changes, replaced runtime/UID/limit and stale registration preserve
   predecessor evidence and deny continuation under mixed identities.
8. Repeated unknown decisions and tentative-window resets preserve the earliest
   stop deadline; later deadline proposals cannot replace it. Clock restart
   without conservative translation, expiry and wall-clock rollback require
   owner stopping/reconciliation. Original future deadline may only shorten.
9. Ordinary shedding with continuous lease/current authority versus lost lease,
   draining/suspended and unknown authority; predecessor still running/unknown
   blocks new-epoch candidacy. Even eligible output always has dispatch/release
   false and lists required owner resume/reconstruction checks.
10. Missing/extra/foreign reservations, nonzero uncertainty, ambiguous creation,
    stale containment or unproven old-writer fencing deny; preserve every original
    reservation, cumulative budget and retained input record byte-for-byte.
11. Complete input fingerprint sensitivity for every meaningful argument, deep
    immutability, bounded output, duplicate/unknown fields, invalid UTF-8/NUL,
    oversized/deep/node-heavy inputs, sanitized errors and cancellation.
12. Parent-owned persistence/CAS and real adapter trials separately prove source
    registration, scope authorization, interval evidence, replay custody, restart
    deadlines, current permission/lease checks, independent containment and actual
    dispatch fences. Pure tests alone establish none of those authorities.

Additional arithmetic, custody and coverage controls:

- Arithmetic: below-100-MiB explicit synthetic acceptance versus insufficient
  measured reserve; formula equality/one-byte shortfall; fraction/exact threshold
  boundaries; all rounded boundaries strictly ordered; byte stop clips percent;
  independent predicate and every original consumer agree without sharing the
  product implementation as their expected-value oracle.
- Qualification/registration: signed declaration but missing proof; wrong image/
  platform/topology; omitted ancestor or volume; unauthorized source scope;
  advisory source; revoked registration on exact replay; absent required pressure
  veto; empty condition list without complete qualification all deny eligibility.
- Coverage: safe endpoints/averages fail; hostile claimed extrema fail recomputed
  bound; qualified all-contender bound succeeds only over its actual interval;
  counter reset/overflow/persistent condition cannot become clear; clock-offset
  uncertainty narrows the window; old proofs retain original age; changed proof
  under an old sample identity conflicts; total expanded key bounds are enforced.
- Store: two real connections race the same expected head, one immutable result;
  exact retry after lost reply has no second write; changed request/expected CAS
  conflicts; transaction rollback leaves every head/history/receipt unchanged;
  revocation, unsafe sample, cancellation or controller-fence change during a
  blocking lock acquisition prevents publication; no unowned reservation changes.
- Deadline: repeated unknown/retry/restart never extends stop; same boot preserves
  original monotonic value; qualified maximum elapsed conversion cannot extend
  remaining allowance; missing clock proof is overdue/unknown stop-required;
  physical safety alone cannot renew a lost lease or manufacture user resume.

### Preparation and remaining owner boundaries

The C1 policy compiler/configuration component and the C3 coverage component
are accepted locally with their aligned source evidence. The independent
design predicate remains separate source proof. C4 recovery evaluation now has
the pure source and independent-review evidence recorded above.
Current fields, fixtures, packaged schemas
and generated identities must move together in the composed source lane.
Local source acceptance is not admission to a target platform.

The selected pure coverage interface above closes its argument/result, original
receive-custody and controller receive-clock coordinate contract. C3 has a
source implementation using the exact original observation classes and shared
recovery key/registration/interval classes. It does not duplicate validators or
treat those classes as authority. Local source acceptance retains aligned
canonical evidence, exact observation pins and completed independent review.
Pure correspondence cannot create a qualified adapter, authenticated clock,
registration or durable receipt. Those real owner contracts remain open.

The first combined coverage/observation selection passed 265 tests. Independent
review found one P2 defect in the shared private key projection: tuple-membership
type comparison could invoke foreign metaclass equality, also through key order.
The current C3 entrypoint already checked exact key classes with `is` before
calling these helpers; the finding did not establish a bypass of that path.
Two added direct comparator controls each reproduced two equality callbacks
against the retained original. Replacing the shared comparison with exact `is`
disjunction restored callback-free rejection, and the current combined selection
passed 267 tests with zero callbacks in those controls. Earlier passing results,
the finding and failing controls remain attributed to their original source;
265 and 267 are overlapping runs, not additive coverage.

The repaired candidate passed scoped source checks. Independent static rereview
reported zero remaining findings with all 44 review pins unchanged; it ran no
tests. The exact C3 source component and current documentation are accepted
locally after alignment.
This C3 evidence supplies no C1 compiler/configuration acceptance, C4 recovery
evaluation, persistence or actual C-20 owner proof. No installation, platform
producer, current authority, durable
custody, pressure-response or runtime qualification follows.

The selected C5 contract closes DurableIngestionReceipt, nested source-head,
controller-fence and owner-clock-pin shapes, request envelopes, all seven APIs,
ten tables and original-byte/CAS/lock/budget rules. RegistrationReceipt and
DurableRecoveryReceipt keep their existing fields. The implemented pure record
codec preserves unchanged public observation-receipt bytes and all 34 original
dataclass value types before SQL migration numbering. Its repaired selection
passes 228 codec cases and 15 unchanged strict-JSON cases, with zero remaining
findings in independent re-review. This establishes local pure source evidence.
C4 source
acceptance is complete locally. C5 store
implementation, SQL validation, serial
migration/registry integration, original producers and runtime remain pending;
closed shapes grant no authority.

Recovery evaluation follows accepted compiler and coverage interfaces. The later
C-20 registration/ingestion/recovery/dispatch integration requires actual current
Run/lease/fence/resume and service identity owners. The C-26 producer requires an
exact platform/topology/method and independently retained coverage/clock evidence.
Existing cgroup capture is partial and unqualified. No qualified adapter or
new-clock deadline-translation producer is asserted by this contract.

Only original-owner runtime trials may prove actual pressure response, continuous
coverage, unchanged stop deadlines, current authorization and independent
containment. Pure fixtures, schema checks, installed parity and prepared source
are distinct evidence levels. Missing producer/authority evidence keeps the
corresponding operation unavailable while restrictive cleanup/reconciliation
remains with its original owner.

### Compiler/configuration source evidence

The current C1 source implements the version-2 compiler and shared configuration
reducer described above. Complete immutable policy/profile/qualification/recovery
data and their digests are retained; existing resource/budget indexes, original
schema/authentication prologues and fixed unqualified results are preserved.
The retained focused run passed 448 pure cases across the compiler and its
configuration, startup-authoring and source-processing consumers. Accepted
independent source/security review found no confirmed material findings.

The accepted independent C2 predicate supplies separate source proof, including
all 15 policy-changing differential cases. Nine current signed-assembly cases
are authored and statically checked but have not been collected or executed.
The exact C1 source component and its current schema/protocol/fixture
documentation composition are accepted locally. C3 coverage source has separate
local acceptance. The nine cases, installed/native configuration composition
and durable/runtime integration remain pending gates. C4 pure source evidence
is recorded separately above. No pure
pass, signed declaration, content digest or review establishes authentic producer
custody, current controller authority, platform capacity or runtime qualification.

## Current durable resource source adoption

The corrected C5 store/schema is now integrated with the current source and
schema pin. Six owner-only transaction participants retain original custody,
finite quotas, cancellation and savepoint behavior without inner commits. A revoked
R1 ingestion cannot become a new alias through renewed registration R2; original
receipt identity, revision, digest and current state remain mandatory.

Independent four-path review found zero scoped findings. The product store and
schema are byte-identical to their corrected retained source; two test files now
use the actual migration owner and refuse missing or nonfinal C5 registration
before launching resources. The worker passed 997 unique offline cases, and the
integrated store passed 107 focused unit cases. The 21 native cases were collected
but remain unrun until numbered ordinary migration/catalog registration. Synthetic
custody does not authenticate Run/source/controller originals or establish installed
or runtime qualification. Original failed evidence remains retained.
