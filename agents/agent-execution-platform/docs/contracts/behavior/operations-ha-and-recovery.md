# Operations ha and recovery

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

The [five-boundary contract](information-boundaries.md) keeps Terraform state/plans, runtime logs, backups and recovery keys outside Git. Environment bindings include independent state, object, backup and Secret destinations; Dev/Prod folder names alone are not an access boundary.

## Contents

- [What pod replicas do and do not provide](#what-pod-replicas-do-and-do-not-provide)
- [Component HA matrix](#component-ha-matrix)
- [PostgreSQL durability and failover](#postgresql-durability-and-failover)
- [Agent and connector recovery](#agent-and-connector-recovery)
- [Agent resource safety](#agent-resource-safety)
- [Kubernetes operating contract](#kubernetes-operating-contract)
  - [Node groups and workload placement](#node-groups-and-workload-placement)
    - [Group and workload contract](#group-and-workload-contract)
    - [Rendered PodSpec requirements](#rendered-podspec-requirements)
    - [Initial Nebius configuration and label provenance](#initial-nebius-configuration-and-label-provenance)
    - [Admission, RBAC and platform exceptions](#admission-rbac-and-platform-exceptions)
    - [Pre-deployment capacity, failure and storage plan](#pre-deployment-capacity-failure-and-storage-plan)
    - [Delivery and qualification checklist](#delivery-and-qualification-checklist)
- [Self-hosted Temporal persistence and deployment contract](#self-hosted-temporal-persistence-and-deployment-contract)
- [Worker release, replay and server upgrade policy](#worker-release-replay-and-server-upgrade-policy)
- [Temporal security, payloads and retention](#temporal-security-payloads-and-retention)
- [13. Public implementation and private deployment repositories](#13-public-implementation-and-private-deployment-repositories)
- [Proposed objectives and owners](#proposed-objectives-and-owners)
- [Observability](#observability)
- [Failure behavior](#failure-behavior)
- [Backups and disaster recovery](#backups-and-disaster-recovery)
- [Technical failure, Reset and multi-store recovery](#technical-failure-reset-and-multi-store-recovery)
  - [Nebius object protection and disaster-recovery boundary](#nebius-object-protection-and-disaster-recovery-boundary)
- [Required compatibility and release record](#required-compatibility-and-release-record)
  - [Supported release selection](#supported-release-selection)
- [Packaging and authorization qualification](#packaging-and-authorization-qualification)
- [Domain recovery and memory admission](#domain-recovery-and-memory-admission)
- [Human identity recovery barrier](#human-identity-recovery-barrier)
- [Task access recovery](#task-access-recovery)
- [Application project boundary](#application-project-boundary)
- [Workload identity recovery](#workload-identity-recovery)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)

## What pod replicas do and do not provide

Multiple replicas provide interchangeable capacity only when request handling is stateless or shared state has a defined owner. Stateful replication, exclusive controllers, live sockets and session workspaces require additional protocols. Resource requests, spare node capacity, topology spread, readiness, disruption controls and rollout sequencing are part of the application contract.

Use node separation as a minimum; zone separation is valid only with real independent topology. Kubernetes topology constraints guide placement, and PDBs constrain voluntary disruption, but neither guarantees survival of a hardware, network or storage failure. [Topology spread](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/), [Disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/)

## Component HA matrix

Replica counts below are starting production profiles, subject to load and failure testing. “2+” means two as a minimum, not sufficient capacity evidence.

| Component | Starting form | HA mechanism beyond replicas | Failure behavior |
| --- | --- | --- | --- |
| Web frontend and API | 2+ replicas each | External session state, bounded pools, no local authoritative state | Reconnect/retry; writes use idempotency keys. |
| Slack gateway | 2+ | Shared durable inbox and uniqueness, health independent of Redis | Slack retries unaccepted events; accepted work survives pod loss. |
| Outbox relay | 2+ | PostgreSQL claims, stable IDs, duplicate-safe Temporal handoff | Another replica recovers expired claims. |
| Retrieval/ingestion modules | 2+ processes for enabled work | Temporal task partitioning, source cursors and revision-idempotent writes | Resume bounded work; expose stale sources. |
| Policy/action/Jira gateways | 2+ | Durable action intent, current authorization, fencing and remote reconciliation | No blind replay after timeout. |
| Notification Activity workers | 2+ | Temporal delivery ownership, durable intent/receipts and per-destination send gate | Pending delivery survives restart. |
| SSE/API connections | Across API replicas | Durable cursor, Redis hint resubscription and polling | Connection is replaceable; progress is recoverable. |
| Temporal frontend | 3 proposed | Service load balancing, service authentication and capacity limits | Clients reconnect to surviving frontend. |
| Temporal history | 3 proposed | Temporal shard ownership/membership and durable persistence | Recover ownership and replay from durable history. |
| Temporal matching | 3 proposed | Temporal task-queue ownership/membership | Worker polls reconnect; queue delay may increase. |
| Temporal internal worker service | 2+ | Server-managed internal work semantics | Internal work recovers through service mechanisms. |
| Application Temporal workers | 2+ per critical task queue for each active pinned build | Worker Deployment Version routing, retained old builds and idempotent Activities | Replay/reschedule on the correct build; capacity includes N−1 and overlapping releases. |
| Temporal Web UI, if enabled | 2+ | Stateless UI with authenticated access | Admin UI loss must not stop workflows. |
| Agent session controller | 2+ | Kubernetes Lease election for reconciliation plus PostgreSQL task epochs | New leader reconciles pods; stale actors cannot authorize effects. |
| Agent sessions | One active writer per task/security role | Replacement from retained state, owner fencing and action reconciliation | Interrupted task safely resumes/restarts; no active-active execution of one session. |
| Knowledge API and retrieval MCP | 2+ | knowledge_db and current owner ACL/lineage checks | Replaceable reads; independent Knowledge authority. |
| Memory API, retrieval MCP and submission MCP | 2+ per enabled service/profile | memory_db; separate service/adaptor identities, audiences, quotas and local receipt ledger | Reads degrade explicitly; accepted submissions survive process replacement. |
| Source ingestion and memory Activity workers | 2+ per configured queue | Temporal work ownership, source epochs and idempotent publication | Resume from durable IDs; stale derivatives rejected. |
| Shared diagnostic MCP/tool services | 2+ when remotely deployed | Typed auth, bounded requests and canonical effect boundary | Bounded retry of safe operations. |
| Credential/model access boundary | 2+ if deployed as a shared service | Shared current policy, credential renewal through approved Secret bindings, task-bound grants and budgets | Deny new protected work if authority cannot be checked. |
| Site gateway | 2+ | Reconnectable connections and authoritative site/action routing | Connector reconnects; commands reconcile by action ID. |
| Site Connector, per site | 2 where the site permits | Active-owner lease/fence, shared receipts, bounded diagnostic ownership | Replacement cannot duplicate target mutation. |
| Application PostgreSQL | 1 primary + 2 standbys | CloudNativePG failover, synchronous durability policy, independent PVCs | Transaction reconnect/retry after qualified failover. |
| Application PgBouncer | 2+ | Stable writable DB endpoint, tested pool/tenant-context semantics | Clients reconnect; bound aggregate DB connections. |
| Temporal PostgreSQL | Separate 1 primary + 2 standbys; persistence and visibility databases | Independent failover, durable replication, backups and separately managed schemas | Work pauses safely on persistence loss; visibility lag is separately observable. |
| Redis data and Sentinel | 3 data + 3 Sentinel processes | Redis replication, Sentinel quorum, discovered primary | Cache/hint loss; bounded fallback. |
| Product telemetry collectors | Node agents, redundant export gateways and one active cluster-wide owner | External metrics/logs/traces destinations by default; bounded persistent export queues | Visible bounded loss and independent watchdog; no automatic backend installation. |
| Selected Nebius telemetry storage | Provider-operated external dependency | Platform operations qualifies project isolation, query mappings, service commitments and actual retention; trace retention remains unresolved | Provider outage leaves bounded local buffering and explicit history gaps; no implied backup, failover service or local backend. |
| External Grafana and alert delivery | Separately operated outside the application-cluster failure domain | Platform operations owns qualified availability, private configuration and current credential mediation; metadata/backups contain no reusable credentials | Preserve authorized historical visibility and alert delivery through application-cluster loss; provider outage may still prevent queries. |
| Independent telemetry watchdog | Outside the monitored application/Grafana failure domain | Operations owns synthetic freshness checks and independently accessible notification identity | Detect missing ingestion, Grafana/evaluator failure and notification-path degradation without depending on the failed cluster. |
| Optional observability storage | Explicit HA VM/Loki/Tempo/Kafka/Grafana selection | [Bundle placement, persistence and dependency contract](observability.md#optional-self-hosted-ha-bundle) | Qualify N−1 capacity, restore and upgrade; diagnostic-source authority remains separate. |
| Object storage | Infrastructure-provided HA interface | Storage-specific replication/erasure coding and access/backup controls | Gate artifact-dependent actions when unavailable. |
| CNPG/Barman and certificate dependencies | Explicit separately owned bootstrap or compatible shared reuse | Qualified operator/CRD/certificate lifecycle; platform ownership | App upgrades cannot take over shared operators; follow [Installation stages and readiness contract](packaging-configuration-and-deployment.md#installation-stages-and-readiness-contract). |
| Ingress, DNS, cluster identity and storage/network foundations | Supplied infrastructure/platform contract | Supported controller election and resilient service configuration | Application installation checks prerequisite health; cluster provisioning is out of scope. |

Temporal's frontend, history, matching and internal worker are distinct server services. Application workflow/Activity workers are a different component. Pod count does not replicate history; backing persistence and Temporal's ownership mechanisms do. [Temporal Server](https://docs.temporal.io/temporal-service/temporal-server)

Product telemetry uses the [external-default observability profile](observability.md). Operators configure independent metrics/logs/traces ingestion and query endpoints; unavailable destinations never trigger local installation. The explicit self-hosted bundle retains VictoriaMetrics with matched replication/deduplication and authenticated tenancy, and adds Loki, Tempo/Kafka and Grafana HA. Its replica counts are qualification starting points, not guarantees. Source completeness must be established separately before telemetry can validate remediation.

The optional [Nebius profile](observability-nebius.md) adds external storage and separately operated Grafana/watchdog dependencies to the operational roster. Initial provider qualification is distinct from an outage of an already qualified configuration: missing IAM, retention, query-isolation or credential-custody evidence prevents activation; a later outage triggers bounded degradation and the qualified recovery runbook. Application replicas do not supply availability for these dependencies.

## PostgreSQL durability and failover

For acknowledged inbox events, approvals, effect receipts, eligible publication receipts and workflow history, the selected production safety profile requires synchronous replication to at least one qualified standby and a failover policy that cannot knowingly promote behind acknowledged commits. Pin a CloudNativePG release that supports required synchronous durability and quorum-based failover; select `method: any`, `number: 1`, `dataDurability: required` and `failoverQuorum: true` in its qualified schema. Verify promotion eligibility and transaction settings end to end. These values are a proposed safety profile, not proof of RPO in the target environment. Synchronous replication alone is not a substitute for choosing a safe failover candidate. Keep operator primary-isolation protections enabled and verify fencing under network partitions; independent PVCs do not prevent two writers by themselves. [CloudNativePG failover](https://cloudnative-pg.io/docs/1.28/failover)

When no eligible synchronous standby is available, the safety profile blocks durable writes rather than silently degrading their protection. That trades availability for the declared no-loss target for acknowledged critical records. An asynchronous policy is a different deployment choice with an explicit nonzero RPO and reconciliation consequences; it must not retain the same durability claim.

Use the operator's writable endpoint and application transaction-retry policy. For Temporal, start with direct connections through its supported persistence driver and HA writable endpoint; do not insert transaction-mode PgBouncer without testing Temporal's connection/session requirements. Application and Temporal schemas migrate through separate controlled release Jobs, never from every starting replica. Keep backup/WAL continuity, extension binaries and migration records in the release qualification. Test long-running vector queries, index maintenance and ingestion during failover; automatic promotion is not evidence that every acknowledged application operation survived.

## Agent and connector recovery

C-20 creates one trusted C-21 runtime Pod per Run root epoch and separate Pods for
concurrent child/reviewer/verifier tasks. Both C-21 and optional C-33 Pods use
restartPolicy Never and independently fenced identity/lease records. Pod loss
requires durable checkpoint reconstruction under a new admitted epoch; a restarted
process is never proof of business-effect failure. See [SDK integration](sdk-runtime-integration.md)
and [AEP runtime ownership](platform-and-agents.md#hosted-runtime-and-execution-isolation).

Retain verified checkpoint and workspace artifact references; stop or fence the old owner before granting a new epoch. Reconstruct currently authorized context only after effect/spend reconciliation. Partitioned nodes remain blocked when stale external writes cannot be fenced. Native snapshots and open process restoration are not supported.

Site connections are process-local sockets. Store durable site identity and action routing state outside Redis; a lost gateway connection triggers authenticated reconnect and outstanding-action reconciliation. Do not replay a command merely because a new socket exists.

## Agent resource safety

[Agent resource management](agent-resource-management.md) owns deterministic
admission/pressure states, OS reserves, cgroup/node/storage observation and
bounded checkpoint/containment. Each C-21 Run/task runtime has its own admitted
Pod and finite reservations on core nodes; C-33-only limits are insufficient. The protected
profile reserves approved memory limits, counts all co-located Pod/ancestor
constraints, and keeps cancellation/reconciliation capacity independent of
investigation queues. Fresh node observations and verified storage enforcement
are prerequisites, not optional dashboard features. Unknown execution retains
reservations; hysteresis alone never resumes a suspended task. RM-01–RM-12 and
Q-RESOURCE-SAFETY supplement existing HA/recovery gates.

## Kubernetes operating contract

Use separate namespaces for control services, untrusted agent workloads, integrations, data, Temporal and observability. Apply default-deny network policies, per-service identities, resource requests/limits, global, per-tenant, per-project and per-task quotas, admission controls and hardened containers. Namespace separation alone is insufficient.

Ordinary stateless API/gateway deployments use readiness-aware rolling updates and spare capacity. Application Temporal workers use the pinned deployment strategy in [Worker release, replay and server upgrade policy](operations-ha-and-recovery.md#worker-release-replay-and-server-upgrade-policy); do not replace a build in place. Drain SSE/HTTP connections and worker polling/Activities gracefully within explicit shutdown budgets. A liveness probe checks process health; it must not restart all services because Redis or a model provider is unavailable. Readiness reflects whether that service can perform its essential contract: for example, a gateway unable to durably admit an event must not claim intake readiness.

Do not allow cache pressure, model concurrency or profiler jobs to exhaust the control plane's resource budget. Place C-33 execution workspace Pods on the task group under the placement contract below; C-16 trusted Workflow/Activity workers remain on core. Infrastructure must also supply the runtime/host isolation required by the threat model.

### Node groups and workload placement

This is a **pre-deployment requirement** for the supplied cluster, not a migration
of an existing cluster. The platform owner creates the two groups with their
labels and taints before AEP installation. Product charts and the trusted session
controller then render the matching Pod constraints. Node provisioning remains
outside the AEP installer. D-116 records this decision; [research and source
boundaries](../research/kubernetes-node-placement-2026-10-26.md) explain the
alternatives and provider-specific limitations.

#### Group and workload contract

Use the fixed Kubernetes label key `scheduling.agent-execution-platform.io/pool` and
values `core` and `task-runners`. It is a label identifier, not a service endpoint.
Names identify groups to operators; Kubernetes schedules by labels and PodSpec
constraints, not by a group's display name or a namespace name.

| Group | Required node label | Custom taint at creation | Intended workloads |
| --- | --- | --- | --- |
| `core-services` | `scheduling.agent-execution-platform.io/pool=core` | None in the selected baseline | Trusted application services, databases, Temporal, application Workflow/Activity workers, gateways, controller, operators and cluster-scoped collectors/controllers. |
| `task-runners` | `scheduling.agent-execution-platform.io/pool=task-runners` | `scheduling.agent-execution-platform.io/pool=task-runners:NoSchedule` | C-33 controller-created execution workspace Pods and individually qualified node-agent exceptions. |

The core group is a group of **worker nodes**, not the Nebius-managed Kubernetes
control plane. `system` would be a display-name alternative, but `core-services`
avoids conflating application services with managed control-plane components.
All agent roles use leased C-21 sessions on core; only workspace roles allocate C-33 Pods. Do not allocate a permanent Deployment per role. C-16 Temporal application workers and C-20
session-controller and C-21 runtime Pods stay on core nodes even though their names contain
"worker" or "agent". Remote Site Connectors retain their independently qualified
target-site placement; local trusted connectors use the core group.

Every product-owned core Pod requires the `core` node selector. Every C-33 workspace
requires the `task-runners` selector **and** the exact task-group toleration.
Do not use preferred affinity for this boundary. A toleration permits a tainted
node; it does not force a Pod onto it. A selector alone does not keep other Pods
off the selected nodes. Their combination supplies both directions of ordinary
scheduling separation. [Kubernetes node selection](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/),
[taints and tolerations](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/)

Core nodes are deliberately untainted so platform-managed components without
custom tolerations can bootstrap there. Product selectors and task admission
still prevent task fallback to core. Tainting core nodes is a different platform
profile that requires explicit add-on/bootstrap qualification; it is not needed
for the selected two-group design.

#### Rendered PodSpec requirements

The following are **PodSpec fragments**, not complete deployable manifests or new
`DeploymentProfile`/`InstallationSettings` fields. Place them in a controller's
`.spec.template.spec`, a CronJob's nested Job template, or a directly created
task Pod's `.spec`, as appropriate. Render operator-managed Pods through the
operator's supported custom-resource settings and inspect the resulting Pods;
placing the operator itself does not place its databases or backup Jobs.

Core workload fragment:

```yaml
nodeSelector:
  scheduling.agent-execution-platform.io/pool: core
```

C-33 workspace fragment:

```yaml
nodeSelector:
  scheduling.agent-execution-platform.io/pool: task-runners
tolerations:
  - key: scheduling.agent-execution-platform.io/pool
    operator: Equal
    value: task-runners
    effect: NoSchedule
```

Keep the existing task security context, identity, volume restrictions,
`restartPolicy: Never`, deadlines and resource budgets. Required node affinity
is an equivalent implementation only when its Boolean constraints preserve this
exact pool requirement; additional OR terms must not open another pool. If both
selector and affinity exist, both must match. Review init containers, sidecars,
hooks, migrations, backup/restore Jobs, retained worker builds, optional services
and operator-generated workloads; no chart family gets an implicit exception.

The default scheduler first filters eligible nodes using placement, taints,
resource requests and volume constraints, then selects a fitting node. If the
task pool is missing, exhausted or incompatible, the Pod stays Pending or the
controller queues it before creation. It must not run on core nodes. Conversely,
core service Pods cannot spill into the task pool. Native role selection does
not choose a Kubernetes node, and model output cannot override these fields.

#### Initial Nebius configuration and label provenance

For Nebius MK8s, the infrastructure definition supplies Kubernetes Node labels
through `template.metadata.labels` and task taints through `template.taints`.
The provider API/Terraform effect is `NO_SCHEDULE`; Kubernetes manifests use
`NoSchedule`. Outer resource metadata labels and `template.instance_metadata`
are not substitutes for Kubernetes Node labels. Inspect the actual Node objects
after creation. [Nebius node-group schema](https://docs.nebius.com/terraform-provider/reference/resources/mk8s_v1_node_group)

Documented template label/taint changes currently affect newly created nodes
only and do not trigger rollout. Set them correctly in the initial definition;
for future changes, reconcile existing nodes through the platform's approved
maintenance process and verify replacement nodes inherit the intended values.
Do not use ad-hoc labels on current nodes as the sole source of desired state.
`NoSchedule` and required affinity do not evict already-running misplaced Pods;
future drift requires detection, fencing where necessary, and controlled
rescheduling. Do not introduce `NoExecute` as an automatic repair.

Ordinary pool labels provide a scheduling boundary, not proof against a
compromised node. Kubernetes protected labels such as
`aep.node-restriction.kubernetes.io/pool` require the Node authorizer and
`NodeRestriction` admission plugin. Nebius's documented template label field
ignores keys containing `kubernetes.io` or `k8s.io`, so that protected label must
not be assumed to work through the template. A stronger deployment must first
qualify these controls and an administrator-owned, replacement-safe labeling
process bound to authoritative node-group membership, then require the protected
label in addition to the ordinary pool label. Do not infer identity from a
self-reported ordinary label. If this stronger threat boundary is required and
unavailable, block that profile rather than silently claim equivalent isolation.

#### Admission, RBAC and platform exceptions

The release owns the allowed Pod templates. C-20 realizes only admitted C-33
templates; task principals have no Pod creation, binding, exec, node mutation,
deployment, namespace mutation or policy-administration permissions. Namespace
membership and workload labels do not themselves authenticate a caller.

The qualified admission policy must inspect final Pods, including those made
by operators/controllers, and their allowed updates. It must:

1. Require the correct pool selector and exact allowed task toleration; reject
   task-selected core placement, missing selectors, extra affinity OR paths and
   wildcard tolerations that bypass the intended boundary.
   Standard Kubernetes node-condition tolerations have a separate reviewed
   allowlist; they do not replace the exact custom pool-taint toleration.
2. Reject caller-supplied `nodeName` at product Pod creation, unauthorized Pod binding
   and nonapproved scheduler names. `nodeName` bypasses normal scheduler checks.
   Permit the default scheduler's legitimate binding and subsequent authorized
   updates of already-bound Pods; do not blanket-reject its assigned `nodeName`.
3. Preserve the placement/resource invariants on allowed updates and resize
   subresources. Check generated templates before deployment and final Pods
   after admission mutation. Deny policy/namespace-label changes by task users.
4. Retain existing restrictions on service accounts, Secret/PVC references,
   hostPath/host namespaces, privilege, capabilities and ephemeral debugging
   containers. Pod Security and NetworkPolicy complement placement; neither
   replaces it. No task may mount domain/Temporal data claims.
5. Allow only explicitly inventoried platform services to cross pools. Do not
   exempt all `kube-system` callers, all service accounts or every DaemonSet.

Prefer the built-in `ValidatingAdmissionPolicy` plus binding with `Deny` and
`failurePolicy: Fail` where the selected cluster exposes the qualified API
(upstream stable since 1.30). Validate the concrete expressions, matching scope
and denied-request tests before workload activation. An existing qualified
admission engine can enforce the same contract; no extra policy service is
selected by this document. Policy errors and unavailable required enforcement
block task activation. [Admission policy](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/)

Node-local CNI, required CSI plugins and node log/metrics agents need coverage on
both pools. Their real selectors/affinity and tolerations must permit the task
nodes. DaemonSets automatically tolerate selected Kubernetes node-condition
taints, **not every arbitrary custom taint**. Explicitly qualify the task taint;
inspect broad vendor tolerations and limit exceptions to named trusted releases.
Cluster-scoped DNS/controller/export-gateway Pods normally remain on core nodes.
Shared platform components are validated through their owner, not silently
patched by an AEP chart. [DaemonSet scheduling](https://kubernetes.io/docs/concepts/workloads/controllers/daemonset/)

#### Pre-deployment capacity, failure and storage plan

The former six-core/four-task-node estimate and two-coordinator concurrency are
historical. Current AEP capacity reserves each dedicated runtime and executable
workspace separately, with memory requests equal to finite approved limits.
Illustrative twelve-root arithmetic is recalculated in the
[capacity plan](../provider-profiles/nebius-capacity-planning.md#aep-dedicated-runtime-amendment--edition-130).
No fixed node total or twelve-session fleet ceiling is selected by this update.

Configure independent runtime-Pod, workspace, waiting-Run and model-call ceilings
from measured profiles. Starting/draining/unknown owners retain reservations;
release only after fencing, quiescence, cleanup and effect reconciliation. No
workspace falls back to core. Qualify per-node normal/N−1/rollout placement and
100/1,000/10,000-agent profiles before assigning deployment capacity.

Spread independent replicas across `kubernetes.io/hostname`; use required
per-cluster anti-affinity for three-member databases/quorums where specified.
Task topology spread can improve distribution but is not the three-Pod ceiling.
For hard topology rules, qualify eligible-domain counting, taints, node loss and
rollout on the pinned version; do not hard-code four minimum domains if the
design must operate on three surviving task hosts. Do not invent availability
zones from group names. PDBs address supported voluntary evictions, not node
failure or all workload-controller deletions. Upgrade one pool at a time using
the existing one-replacement-node envelope; coordinate task fencing/recovery
before drain. [Topology spread](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/),
[disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/)

The selected storage boundary is [portable execution profiles](portable-execution-profiles.md#real-filesystem-boundaries): operator-provided Rook/Ceph RBD is the OSS reference.
Core database storage is excluded from task hosts. Boot disks hold OS, images,
logs and bounded temporary files; exact sizes belong to the qualified deployment
profile. Historical Nebius SFS and 128/256-GiB boot-disk estimates are not baseline
requirements. The Nebius filesystem CSI driver's all-filesystems-on-driver-nodes
mount behavior cannot satisfy the core-data exclusion when deployed across both
pools; that topology is not an eligible alternative for this profile.

Qualify actual bytes/inodes, quotas, attachment identity and single-writer
fencing before reattachment. Unknown old-node state quarantines the volume.
Separate pools and credentials do not erase a shared Ceph failure domain or
establish hostile-tenant isolation by themselves. See [Nebius multi-filesystem CSI](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi#how-to-use-several-shared-filesystems)
and [Rook node-loss guidance](https://rook.io/docs/rook/v1.20/Storage-Configuration/Block-Storage-RBD/block-storage/).

#### Delivery and qualification checklist

| Stage / owner | Required planned result | Evidence before advancing |
| --- | --- | --- |
| Before cluster deployment / platform owner | Two group definitions; ordinary labels; task `NoSchedule` taint; exact CPU/RAM/disks, network and qualified core/task storage mappings; add-on coverage | Reviewed infrastructure plan, capacity arithmetic and explicit identity/storage limitations. No resource is created by this document. |
| After cluster creation, I-00 / platform and release owners | Every existing/replacement node has the intended label/taint and qualified version/allocatable/storage; managed agents healthy on both pools | Actual Node and add-on census, supported admission API and no unclassified pool. |
| Before application activation / release owner | Render all Pod-producing paths with fixed placement and resource rules; install or bind qualified admission under explicit ownership | Positive core/task/platform cases and negative foreign-selector, wildcard-toleration, `nodeName`, custom-scheduler, resize and foreign-volume cases under P-12. |
| Before task admission / runtime owner | Qualified per-host CPU/memory/storage/runtime ceilings hold; no fallback to core | Controlled scheduling trial plus measured startup/ephemeral/storage budgets; not just aggregate CPU sums. |
| Failure/upgrade / platform and runtime owners | Measured N−1 capacity, bounded Pending queues, epoch fencing, one-pool replacement and label/taint continuity | Qualified node-loss/drain/replacement trials; no duplicate effects or loss of required node agents. |

Alert on desired-versus-observed pool metadata, forbidden placement, excessive
Pending duration, FailedScheduling reasons, node readiness, per-pool allocatable
resources, disk pressure and queue latency. A label change does not move an
existing Pod: detect drift and use the owned maintenance/recovery path. These
are implementation and runtime acceptance obligations; document checks do not
establish that any policy, chart or cluster is installed.

## Self-hosted Temporal persistence and deployment contract

The retained deployment is one self-hosted Temporal cluster with distinct frontend, history, matching and internal-worker services ([Component HA matrix](operations-ha-and-recovery.md#component-ha-matrix)), separate from application workers. Use a qualified upstream server assembly with the required ClaimMapper/Authorizer and official chart combination; development/auto-setup convenience configurations do not establish a production installation. Temporal documents chart/image compatibility changes for Server 1.30+, so chart, server, admin-tools, configuration renderer and schema versions must be pinned and tested together. [Deployment guidance](https://docs.temporal.io/self-hosted-guide/deployment)

**Selected storage:** one dedicated Temporal PostgreSQL HA cluster containing separate `temporal` persistence and `temporal_visibility` databases with separate credentials, schemas, migration jobs and connection budgets. Use supported PostgreSQL advanced visibility; no Elasticsearch/OpenSearch service is introduced. Visibility supports operator search and listings, not effect authority or a reliable command-order source. Exact bound executions are reconciled through supported Temporal APIs; list/search lag cannot establish absence. [PostgreSQL visibility](https://docs.temporal.io/self-hosted-guide/visibility/postgresql)

Before first production initialization, the platform owner records history-shard count, expected concurrent/open executions, tasks/events per second, timer population, visibility volume, storage/WAL growth, connection/IOPS budgets and N−1 headroom. History shards are an initialization decision that cannot be treated as a later pod-count change. Select their count from a representative benchmark and the pinned server's supported limits; no invented workload justifies a numeric count here. Worker autoscaling cannot fix persistence saturation or an unsuitable shard layout. [Production checklist](https://docs.temporal.io/self-hosted-guide/production-checklist)

Deployment order: verify or explicitly bootstrap separately owned CNPG/Barman/certificate prerequisites ([Installation stages and readiness contract](packaging-configuration-and-deployment.md#installation-stages-and-readiness-contract)); establish dedicated PostgreSQL HA and backups; run controlled persistence/visibility schema initialization; start secured server services; create the application namespace, retention and minimal Search Attributes; deploy every queue for a pinned worker version; test a synthetic authorized start/Signal/Activity/close flow; then enable ingress and Schedules. A single schema owner performs migrations, never each service replica. Readiness includes pollers on all registered queues, current deployment routing, authenticated DB connectivity and recoverable backup evidence.

Use one application Temporal namespace per environment/trust domain initially; `temporal-system` remains service-owned. Do not assume a namespace per application tenant is required or that a shared namespace provides tenant RBAC. Tenants use the authenticated application API only. Separate Temporal clusters or additional namespaces require a concrete isolation/operability requirement and capacity review.

For Nebius deployments, retain qualified network-backed storage for irreplaceable persistence and prove its actual attachment/failure behavior. An S3-compatible endpoint does not imply every AWS S3 retention, notification or replication feature. Backup tooling and optional archival must be tested against the supplied endpoint and actual retained object versions. Provider credentials, quota discovery and provisioning were not part of this design review; topology, capacity and restore support remain operator qualifications. [Nebius storage volumes](https://docs.nebius.com/compute/storage/types), [S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)

## Worker release, replay and server upgrade policy

**Selected:** Worker Deployment Versioning with explicitly `PINNED` workflow types and multiple immutable builds running concurrently until their work drains. Each deployment version is identified by a deployment name and build ID bound to the release digest. This avoids adding legacy branches inside workflow code. Current Temporal documentation lists minimums of Python SDK 1.11, Server 1.29.1, CLI 1.4.1 and UI 2.38.0 for this feature. These are capability floors, not the selected production release or sufficient qualification for every upgrade feature below. [Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning)

Release contract:

1. Build one immutable application worker release with the complete workflow/Activity registry, schemas, data converter and queue topology. Run deterministic tests and replay a sanitized corpus of representative histories using the build that owns them; proposed moves also replay against the candidate build. Model calls are mocked at Activity boundaries during replay.
2. Before changing shared schemas, APIs, configuration or codecs, prove compatibility with every retained worker/task build ([Upgrade classes and compatible active releases](packaging-configuration-and-deployment.md#upgrade-classes-and-compatible-active-releases)); pinned routing alone does not isolate those dependencies. Bring up the new build on **all** its enabled queues and prove authorized polling and capacity before ramping new executions. Keep old builds available for their pinned executions and pending Activities. Queue or activity-name changes are explicit release contracts, never silently registered aliases.
3. All [Task Queues, fairness and overload](workflows-and-effects.md#task-queues-fairness-and-overload) queues belong to the same Worker Deployment Version for a release, though worker identities/processes differ. Temporal can otherwise treat an Activity on another queue/deployment as independently routed. Test actual routing across every queue and retry boundary, not only the case workflow queue. [Activity version behavior](https://docs.temporal.io/worker-versioning#activity-behavior-across-versions)
4. Disable eager Workflow Start for the baseline; the documented optimization can bypass version-routing expectations. Do not enable eager execution optimizations without dedicated routing evidence. [Worker performance](https://docs.temporal.io/develop/worker-performance)
5. Existing pinned generations remain on their exact build through same-build Continue-As-New and finite closure. Route new generations to the approved new build, and retain the old build until every routed execution, Activity and child has drained. Cross-version Continue-As-New is a disabled experimental profile: it requires an explicit architecture amendment, supported exact SDK/server APIs, state compatibility and recovery tests before use. [Temporal preview status](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning/upgrade-on-continue-as-new)
6. If the next build cannot read the existing handoff schema, keep those executions on their build until finite closure, or perform an explicitly designed state migration under recovery controls. Do not force a move, insert an unrequested compatibility shim or reinterpret old inputs. Agent task/runtime releases remain fixed until their own explicit recovery boundary.
7. Retire a build only after verified drained status, no pending routed Activities/children or approved recovery dependence, a conservative observation interval, and preserved image/config/codec artifacts for the recovery horizon. Application reads use PostgreSQL projections, so availability of queries against closed executions is not a product requirement. Planned shutdown stops polling, permits bounded Activity completion and leaves ambiguous work to reconciliation.
8. Rollback changes routing for new work but does not automatically move already pinned bad executions. Quarantine affected effects; repair on the owning build or invoke the controlled recovery procedure. Never assume changing the current version undoes external writes.

**Server upgrades are a separate operation.** Follow the exact release notes, upgrade through supported sequential minor versions and apply required persistence and visibility schema migrations before the corresponding server binary. Test the sequence with load and simulated failover in staging, including every retained worker/codec release. Do not equate an image rollback with a database downgrade; use a tested forward fix or isolated restore/reconciliation if the prior binary/schema pair is incompatible. [Server upgrades](https://docs.temporal.io/self-hosted-guide/upgrade-server)

## Temporal security, payloads and retention

Temporal frontend, persistence and admin/UI endpoints are private. Use TLS/mTLS for service connections and server-to-server traffic, authenticated workload identities, and an explicitly configured authorization policy. The self-hosted default authorizer permits requests; networking or UI login alone is insufficient. Configure and test the chosen ClaimMapper/Authorizer path, including failed identity, wrong namespace and denied admin actions. [Temporal security](https://docs.temporal.io/self-hosted-guide/security)

Separate roles: relay may start/signal registered workflow types; workflow/Activity workers poll and complete their assigned operations; observer reads authorized operational metadata; release operator manages routing/Schedules; break-glass operator alone may terminate/reset/recover. Enforce the available API/namespace controls and application gateway checks, and test the actual granularity of the pinned authorizer. Do not claim built-in task-queue or application-tenant RBAC. agent Pods, browsers, Slack callers and untrusted repository code receive no Temporal credentials. Audit privileged API operations through the owned access layer; self-hosting does not automatically supply the application's audit trail.

Payloads, headers, memo fields, heartbeat details, errors and Search Attributes are all reviewed as possible disclosure surfaces. Use opaque IDs and immutable protected references. Apply a tested client-side payload codec with keys delivered by workload identity where sensitive decision metadata remains; sanitize exception messages and failure details. Search Attributes and identifying metadata must contain no sensitive content even when payload encryption is enabled. Decoder services/UI access are authenticated and least privilege; keys never appear in workflow input or history. [Codecs and encryption](https://docs.temporal.io/production-deployment/data-encryption)

Initial closed-history retention is 30 days, subject to approved privacy and recovery policy. Retention starts after closure and does not bound an open run; enforce finite business lifetimes. Keep command idempotency receipts, generation tombstones and effect identities through the maximum of source redelivery, allowed recovery/reset, backup restore and external deduplication windows, with a proposed minimum of 90 days. If content must be deleted earlier, retain only legally permitted opaque tombstones and deny re-execution of retired identities. Align artifact, codec-key and old-build retention with the same approved recovery horizon. Keep indispensable codec/signing/backup-decryption keys in encrypted off-cluster recovery custody independent of the failed cluster; a Secret that exists only in the lost cluster is not recoverable key custody ([Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle)/[Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery)).

Archival is **disabled in the initial profile** unless a separately approved longer-history requirement justifies it. If enabled, qualify storage, encryption, access and deletion policy; archived history is not a restorable live Temporal cluster. Application and Temporal base/WAL backups remain mandatory ([Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery)). A security deletion does not selectively rewrite a running workflow history: minimize recorded content, close/quarantine affected work as policy requires and apply the approved history/backup/key lifecycle. [Temporal archival](https://docs.temporal.io/self-hosted-guide/archival)

## 13. Public implementation and private deployment repositories

specification fixes the distribution and installation contract: one public product repository, one private deployment repository per customer, immutable release artifacts, and Kubernetes Secrets as the default credential backend. The same product release serves community and internal installations. A customer does not need a private product fork, private implementation package or access to internal organization systems to build the public application and run synthetic tests.

## Proposed objectives and owners

Set an explicit service-level objective sheet before production. The following are design targets to test, not delivered SLAs:

| Path or property | Proposed qualification target | Owner |
| --- | --- | --- |
| Slack acknowledgment | p95 <1 second; successful admission always within Slack's 3-second deadline | Ingress/application team. |
| Critical acknowledged records | No loss in the declared single-node failover tests under the synchronous durability policy | Data and workflow operators. |
| Redis failover | p95 client rediscovery/recovery ≤30 seconds during single-node tests | Cache/platform operator. |
| Redis total loss | Business correctness unchanged; bounded uncached capacity or explicit backpressure | API/data owners. |
| Live UI update / catch-up | Healthy hint path p95 ≤1 second; dropped-hint catch-up ≤20 seconds at declared load ([Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance)) | API/UI owner. |
| Redis performance benefit | Proposed ≥20% lower full retrieval p95 and ≥25% less expensive PostgreSQL query work; all applicable R-P gates pass ([Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance)) | Retrieval/data owners. |
| Database/Temporal recovery and whole-cluster DR | Operator-approved numeric RPO/RTO, measured through restore drills | Platform/data owners before production. |
| Agent outcome | Agreed validated-resolution, false-completion, safety, cost and latency thresholds on representative cases | Product/model/evaluation owners. |

No fixed cache size or session capacity is justified yet. Measure entry-size distribution, hot-set cardinality, read/write mix, vector/graph cost, Pub/Sub fan-out, concurrent SSE connections, source sync rates, session CPU/memory and peak diagnostic load. Each Redis replica holds the full dataset; three data instances (one primary and two replicas) do not triple usable cache capacity. Size from [Persistence and memory](cache-and-redis.md#persistence-and-memory) and freeze the workload/uncached capacity envelope in [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance).

Before production freeze user-journey indicators for durable admission, time to
first useful result, successful/partial/failed terminal outcomes, cancellation
fence latency and recovery. Declare denominator, measurement window, expected
load, exclusions, target, burn threshold and accountable responder. Report
provider-induced failures separately without hiding their user impact. A 202
response or healthy Pod is not successful investigation completion. Protect
safety/reconciliation during error-budget exhaustion and pause risky rollout or
load increases according to the frozen policy. OBS-15 and the release gate test
these indicators and responders. [SLO guidance](https://sre.google/workbook/implementing-slos/).

## Observability

The [normative observability contract](observability.md), [component/dashboard catalog](../observability.json) and [runbooks](observability-runbooks.md) own this collection and presentation layer. The following domain measures remain required; no-data is unknown, and sanitized logs/error counters remain available independently of trace sampling.

Correlate source event, case, workflow/run, Activity, task, application session/model step, owner epoch, action, notification, artifact and release/configuration IDs. Use OpenTelemetry-compatible traces and bounded structured logs without private content by default.

Monitor:

- Admission latency/failures, duplicate events, outbox age and workflow handoff lag.
- Temporal queue/poller health per pinned build, schedule-to-start latency, worker slots, Activity retries/timeouts, history size/count, rollover failures, nondeterminism/Workflow Task failure loops, stuck gates and persistence/visibility health.
- Command received-to-applied lag, unresolved start acknowledgments, oldest unreceipted sequence, closure-seal conflicts, cancel-to-fence/cleanup latency, rejected stale completions, child orphans, Schedule lag, unknown effects and old builds awaiting drainage.
- Agent startup, interruption/recovery, model/tool errors, budgets, false completion and outcome quality.
- PostgreSQL contention/latency, pool saturation, replication durability, backup freshness and restore results.
- Redis eligible/usable-hit/bypass rates by class, epoch churn, invalid/expired hits, lookup/pool wait and fill/drop/waiter metrics ([How performance benefit is established](cache-and-redis.md#how-performance-benefit-is-established)); no raw key/query labels.
- Redis memory/RSS/non-eviction buffers, CPU throttling, AOF/fsync/rewrite/full-sync, eviction/refill, replica lag, Sentinel health, recovery duration and reconnect/probe rate; protect diagnostic outputs that can contain command arguments.
- Database fallback concurrency, rejected optional requests and cache-warming impact.
- SSE reconnects/catch-up age, hint loss experiments, cursor resets and slow-consumer disconnects.
- Slack/Jira delivery lag, rate limits, revoked installations, unknown outcomes and unresolved remote creates.
- Source freshness/ACL propagation, capture-fence rejection, inventory/absence confidence, parser/child-object coverage, cross-tenant denials, action-policy violations and artifact/metrics completeness.
- Search outcome/route and stage latency, source-parent diversity, no-answer/partial rates, citation defects, source quota/cooldown and bootstrap backlog; protected drill-down only. Watch event catch-up separately from complete inventory and effective-ACL freshness.
- Extraction/index lag by readiness type, stale publication rejection, memory correction/deletion backlog, independent recovery-journal lag/completeness, context-pack size, filtered retrieval recall, graph-template fan-out/truncation, temporal conflicts and memory usefulness.
- Embedding-space/generation coverage, invalid index builds, exact-fallback rate, per-pool admission/wait time, backfill interference, database bloat/vacuum progress and actual storage/WAL growth.
- MCP protocol/schema changes, authorization failures, token refresh failures and rejected write bypasses; no token bodies in telemetry.

Keep operational metrics separate from immutable action/approval audit. Avoid unbounded high-cardinality labels containing customer identifiers; use authorized drill-down through correlated records.

## Failure behavior

| Failure | Required outcome |
| --- | --- |
| Redis primary killed | Sentinel promotes a qualified replica; clients rediscover; temporary misses/hint loss do not affect workflow truth. |
| All Redis data lost | Rebuild gradually; API enforces fallback limits; no missing cases, approvals or notification intents. |
| Redis partition / old primary still writable | Treat returned data within its allowed freshness; authoritative checks prevent old state from granting access or executing effects. |
| Sentinel majority unavailable | Alert; automatic promotion may stop; use cache fallback without inventing a second failover authority. |
| Missed/duplicate/reordered Pub/Sub hint | SSE rereads by durable cursor and converges without duplication or omission. |
| API/gateway dies after DB commit | Retry finds existing accepted command; no second case/Jira create. |
| Temporal temporarily unavailable | Accepted commands remain in outbox; dispatch waits; API reports delayed processing. |
| Application PostgreSQL unavailable | No false admission/approval/effect success; fail closed for critical operations. Existing workflow can retain its wait. |
| Temporal PostgreSQL unavailable | Workflow execution pauses safely; replicated worker pods cannot compensate for missing persistence. |
| Jira create/Slack send/GitHub merge times out | Reconcile authoritative external outcome; do not claim blanket exactly-once behavior. |
| Worker/controller loses ownership | Fence stale operations; reconcile previous effects before replacement. |
| Model provider fails | Bounded retry/pause; any fallback starts a recorded qualified task transition. |
| Metrics/artifact store unavailable | Show incomplete evidence; do not validate a diagnosis/remediation without required data. |
| Source permission revoked | Stop protected reads/sends/actions; invalidate derived memories and contaminated context, not just cache entries. |
| Embedding or extraction provider unavailable | Preserve captured source/task evidence; expose index lag; use authorized lexical retrieval or explicit deferral. |
| Delete races with a delayed extraction worker | Source/deletion epoch compare rejects publication; no memory resurrection. |
| Checkpoint/workspace missing or incompatible | Reject reconstruction; recover only verified compatible artifacts and currently authorized mandatory state. Never restore native snapshots or replay an open command. |
| MCP protocol/tool/auth changes | Disable incompatible adapter; no silent downgrade, scope expansion or write bypass. |
| Whole cluster lost | Restore from protected backups and configuration; single-cluster replicas provide no continuous service through this event. |

## Backups and disaster recovery

Back up the domain PostgreSQL cluster and Temporal persistence independently using qualified WAL/base-backup tooling and test point-in-time restores. Use the current supported CloudNativePG backup integration, including the Barman Cloud Plugin where selected. Back up the actual data; workflow archival or an application projection is not a substitute for Temporal service persistence recovery. [CloudNativePG backup](https://cloudnative-pg.io/docs/current/backup/)

Protect object evidence, private configuration/bundles and required credentials/keys through their owning systems. Kubernetes Secrets are the default live credential store, but indispensable codec/signing/backup-decryption keys require encrypted off-cluster recovery custody and independently accessible recovery credentials. Avoid a circular recovery chain where the missing key or failed cluster is required to unlock its own backup. Redis cache AOF is optional recovery convenience and is never sufficient disaster-recovery evidence. Replicas are not backups.

For external Grafana, retain its owned dashboard/rule/data-source configuration and permitted control metadata under the observability owner's recovery policy. Re-establish query and notification identities from independent protected custody under current grants; reusable credentials, including encrypted data-source/contact credentials, must not enter metadata PostgreSQL or its backups. Qualify the actual credential-mediated plugin composition before activation. Test configuration restoration, alert delivery and watchdog detection while the application cluster is unavailable, preserving unrelated Grafana resources and rejecting restored revoked access. Provider history remains limited by actual Nebius retention and availability; retained case evidence has separate custody and is not a telemetry-backend backup.

Application, Knowledge, Memory and Temporal have no shared distributed transaction. The three domain databases may share a physical cluster-scoped backup/PITR stream; their separate logical ownership does not supply independent physical restore points. A restore runbook must therefore:

1. Establish independently recoverable key/access custody and backup positions; verify required key versions before decrypting history/backups. Restore into an isolated target with outbound mutations and notifications disabled. Reissue replaceable credentials under current policy rather than blindly reactivating restored revoked credentials.
2. Restore compatible Application, Knowledge, Memory and Temporal schemas and domain migration ledgers and exact release/configuration identities.
3. Reconcile workflows, inbox/outbox, approvals, task epochs, notifications and external effects across domain and Temporal restored timelines, including producer outbox/inbox receipts and exact cross-domain evidence references.
4. Recheck current external revocations and approval validity; invalidate stale grants and prevent historical actions from automatically replaying.
5. Allocate and activate a new cache recovery generation while serving remains fenced; do not reuse restored counters as a cache namespace. Verify exact evidence/object versions and digests, key availability and source cursors; establish and replay the independent denial-journal barrier in [Deletion, object lifecycle and restore barriers](knowledge-retrieval-and-memory.md#deletion-object-lifecycle-and-restore-barriers), then reconcile current source deletion/revocation before rebuilding indexes, any graph projection, context packs or Redis. Quarantine scopes whose journal tail, private deletion history, source rights or artifacts cannot be established. A PostgreSQL PITR does not restore object bytes, configuration or provider credentials; coordinate their owners explicitly. Restored old data cannot become searchable merely because a backup predates a deletion. [PostgreSQL PITR](https://www.postgresql.org/docs/18/continuous-archiving.html)
6. Prove old writers are quiescent or fenced, then selectively enable read-only service and finally approved effect processing.
7. Measure observed loss and recovery duration against the agreed RPO/RTO; record unresolved cases explicitly.

Off-cluster backup placement is necessary for whole-cluster recovery even though application services run in one cluster. Infrastructure provisioning and backup-service implementation remain outside scope, but their interfaces and restoration tests are deployment prerequisites.

## Technical failure, Reset and multi-store recovery

The workflow registry is the enumeration source for recovery; Temporal's supported Describe/history APIs establish each execution's lifecycle. Visibility search is a discovery aid, not proof that a known workflow is absent. The scheduled reconciler records `execution_health` independently of the last business projection. If a workflow is failed, timed out, terminated or repeatedly failing Workflow Tasks, show `recovery_required` with the last verified business state, block new effects and create an operator incident. Do not silently label the case canceled or resolved, or restart it with original input.

**Normal recovery uses the existing history and pinned build.** Fix missing pollers/configuration or restore the exact worker artifact when safe. Replay reconstructs prior decisions; completed external effects remain protected by their semantic IDs and current gateway authority. Retrying an Activity response does not recreate its business intent.

**Reset is exceptional and privileged.** It rewinds Temporal history but does not rewind application PostgreSQL, SaaS systems, object storage, approvals or money spent. Before Reset, forced version movement, workflow replacement or restore:

1. Freeze effect admission and raise a durable recovery fence for the case and descendants. Pause affected Schedules/starts and stop old relays/controllers or otherwise prove they cannot emit old-authority work. Fence at the gateways/executors, not merely by scaling a deployment to zero.
2. Record the exact known workflow chain/run, recovery point, code/data-converter/schema identities, command/transition cursors and original action/task IDs. Inventory all submitted/unknown effects and live descendants; keep grants disabled while outcomes are unknown.
3. Reconcile each external effect through authoritative state/receipts and preserve all spent/reserved budget. Reauthorize only future operations. The recovery plan specifies Signal/Update reapplication behavior and command replay boundaries for the pinned Temporal release; never accept a console default without inspection.
4. Prefer a supported resume on the existing history. If Reset is unavoidable, use the original deterministic release or a specifically replay-tested replacement, preserve semantic effect IDs and increment the application recovery epoch. A reset branch that proposes different bytes for an existing transition/action is rejected and escalated; it cannot overwrite the committed projection.
5. An intentionally different business path starts an explicit new case generation or recovery workflow with a reviewed checkpoint, supersession record and inherited effect/budget links. It does not pretend that prior writes did not happen. Old receipts remain immutable and old execution authority remains revoked.
6. Verify command outcomes, task quiescence, receipts, object references and source revocations independently before selectively re-enabling work. Retain audit evidence of who authorized recovery, exact scope and unresolved outcomes.

For mismatched application/Temporal point-in-time restores ([Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery)), neither store's timestamp is a global transaction boundary. Reconcile two asymmetric cases: application ahead of history (reuse immutable receipts; do not dispatch again), and history ahead of application (reconstruct facts only from verified history/artifacts and external receipts; deny effects while authority is missing). A generic reconciler must not infer an authorization or invent a new transition from a later projection. Use supported APIs, never edit Temporal internal tables.

A restored database may contain a smaller owner epoch than a still-running pre-disaster writer. Therefore establish a **new deployment recovery generation** from an independently protected recovery authority, install it in every effect/model/site gateway and require it in all capabilities before enabling restored workers. Reject all prior deployment generations, revoke old authority, and prove old writers cannot bypass those gates. If an external writer cannot be fenced, require verified quiescence. A restored local counter alone cannot prove monotonic fencing across disaster recovery.

Deletion/revocation replay and quarantines in [Deletion, object lifecycle and restore barriers](knowledge-retrieval-and-memory.md#deletion-object-lifecycle-and-restore-barriers) remain mandatory. Domain-cluster backups (Application, Knowledge and Memory), Temporal persistence/visibility, object versions, codec keys and deployment artifacts are restored through their respective owners. Credential/key recovery follows [Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle)/[Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery) and must work after complete loss of the original cluster and its Secrets. Measure loss/recovery against approved numeric RPO/RTO; a successful database restore is not evidence of safe effect resumption.

### Nebius object protection and disaster-recovery boundary

Nebius documents no S3 Object Lock/Legal Hold, native bucket replication rules or
S3 event notifications in its compatibility profile. Versioning is not WORM and
S3 compatibility is not an AWS feature guarantee. Keep backup/denial-journal
writers separate from deletion/retention administrators; protect verified copies
in an independently administered failure domain using explicit copy-and-verify
jobs, manifests and version digests. Do not claim this supplies legal immutability.
If the required protection cannot survive the declared administrator/region-loss
scenario, that profile fails Q-HA/Q-RELEASE and remains inactive. The recovery
journal's no-gap watermark and authoritative tombstones must be verified before
serving restored data, even when a database restore itself succeeds.
[Provider feature matrix](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility).

Physical PITR recovers the entire PostgreSQL cluster, including its logical
databases. Rehearse application/knowledge/memory together against their owner
barriers and external effects, while Temporal's separately managed persistence
has its own coordinated recovery point. A per-database export/import is a
different explicitly qualified logical recovery procedure; it is not independent
physical PITR. Freeze RPO/RTO and artifact/journal retention with the release
profile and prove them through restore drills, not backup-existence checks.
[PostgreSQL continuous archiving](https://www.postgresql.org/docs/18/continuous-archiving.html).

## Required compatibility and release record

Evidence labels are **Officially documented**, **Design decision**, and **Unverified on target**. None of the runtime integration edges below is marked measured.

| Edge / gate | Official basis and design requirement | Required deployment evidence / owner |
| --- | --- | --- |
| Agents SDK ↔ OpenAI Python SDK ↔ Responses gateway | Native API documented; exact execution remains unqualified | Client/serializer/event schema, request binding, current authority, cancellation/usage and checkpoint reconstruction tests; runtime owner. |
| Runtime ↔ model profile | Responses-compatible profile is a retained application constraint, not proof of equivalent tool/streaming semantics | Exact provider/model/endpoint/region, sandbox, usage, tool, long-context and quality tests; model owner. |
| Owned runtime ↔ governed adapters ↔ vendor MCP | Independently qualified internal and upstream edges; official vendor servers preferred | Exact protocol/transport/client/server/tool profile, credential mode, permission/resource manifest, hosted drift record and M-01–M-18; integration/security owners. |
| Source identity ↔ retrieval audience | Vendor identities and source-specific access differ | Scope inventory, child-object permissions, revocation freshness and output-audience tests; security/connector owners. |
| PostgreSQL ↔ pgvector / pooling | Documented vector/filter, RLS and pooling constraints | Pin a supported PostgreSQL major/minor, pgvector release, vector type/dimension/operator class, driver, PgBouncer mode and operator/image digest; transaction/savepoint isolation, filtered recall and restore tests; data owner. |
| Canonical SQL ↔ temporal graph/memory | Independently owned knowledge_db and memory_db bitemporal/predicate/identity/publication contracts | Deterministic expected graph fixtures, current-authorization historical queries, race/curation/deletion tests and approved template budgets; Knowledge/Memory/security owners. |
| Optional graph library/engine ↔ canonical assertions | No automatic PostgreSQL/AGE Graphiti driver or shared authorization guarantee | Only if selected: pin library/backend/edition/license, constrain proposals, prove deterministic verified projection and lag/restore behavior; knowledge/data owners. |
| Source/memory ↔ embeddings | Vectors are derived data with model-specific dimensions/metric | Data-handling approval, model revision, dimensions, generation migration/deletion and relevance tests; retrieval owner. |
| Temporal ↔ persistence / worker code | [Workflow contracts](workflows-and-effects.md) and the worker release policy select ordered commands, pinned builds, separate visibility and explicit security | Exact server/SDK/CLI/UI/chart/admin-tools/database/schema/codec matrix, all-queue routing, authorizer, history capacity and T-01–T-25; workflow/platform/security owners. |
| CloudNativePG ↔ critical record durability | Synchronous commits alone do not prove safe failover selection | Required durability/quorum settings, transaction policy, promotion and outage tests; data/platform owners. |
| Redis ↔ client / Kubernetes | Sentinel discovery and lossy async replication documented; selective acceleration and primary checks required | Exact Redis/async-client/chart versions, TLS/auth/address/retry/cancel matrix, writable Sentinel state, R-01–R-12 and R-P1–R-P8 including resource/cost; cache/data/API owners. |
| Product ingestion/query profiles / diagnostic MCP ↔ verifier | Independent authorities; OTLP ingestion does not prove query compatibility | Q-OBSERVABILITY and OBS-01–OBS-16: exact mappings, limits, partial results, privacy, ownership and conditional HA trials. |
| Snapshot/object store ↔ restoration | Storage endpoint is an infrastructure prerequisite | Consistent artifacts, independent key/credential recovery, retention, denial reconciliation and fresh-cluster restore; platform/security owners. |
| Product manifest ↔ public/private artifacts | [main specification](../system-design.md) selects immutable release/configuration identities and classification | Exact signed digests, dependency/license inventory, no private source/build input and P-01–P-06/P-23/P-24; release/security owners. |
| Installer ↔ operators/charts/Secrets | [main specification](../system-design.md) selects separately owned releases and explicit phases | Pinned toolchain/CRDs, safe Secret bindings, ownership, interruption/concurrency and I-00–I-10 evidence; platform/deployment owners. |
| Retained active builds ↔ shared contracts | Worker routing alone does not isolate shared schemas/APIs/config/codecs | Candidate migration tests for all active builds, supported upgrade edges and drain/restore plan; data/workflow owners. |

The public release manifest pins generic application/chart/image, database/operator/extensions, Temporal/SDK, owned-runtime/OpenAI-client, prompt/role/skill implementations, tool schemas, MCP/profile schemas, policy/source-ACL logic and parser/extractor/index software. Its evaluation evidence contains only reviewed public or synthetic material. Actual model endpoints/profile selections, customer policies/source mappings, runtime index generations and confidential dataset/acceptance references remain in private deployment selections or their PostgreSQL domain owner, with payloads in protected stores. These identities jointly bind qualification; private bindings never become public manifest fields. A rolling documentation URL is evidence of a capability, not a substitute for a versioned release manifest.

### Supported release selection

A feature-introduction version is not a production pin. CNPG 1.28 introduced stable quorum failover but is end-of-life; select a supported exact patch at release qualification. The reviewed support line is 1.30 and its 1.30.1 patch includes relevant primary-lease/failover repairs. Recheck the supported Kubernetes/PostgreSQL/operator/chart/plugin matrix before release. [Support policy](https://cloudnative-pg.io/docs/1.30/supported_releases/), [patch notes](https://cloudnative-pg.io/releases/cloudnative-pg-1-30.1-released/).

## Packaging and authorization qualification

The [packaging catalog](../packaging.json) retains predecessor component mappings until coherent materialization of the [combined product chart](product-installation.md). Exact artifact and evidence closure belongs to the signed release. Preserve retained worker image/chart/tool/codec/evidence closure through recovery, independent upstream/data owners and explicit finite lifecycle Jobs. Neither chart reconciliation nor failure compensation may remove required builds, database/operator resources, original installation inventory or recovery evidence. Protected Git inventory locates independently retained original lineage; it does not replace backups, denial recovery, old-writer exclusion or qualified successor-generation handoff.

The custom Temporal server assembly uses the pinned upstream engine with registered certificate ClaimMapper and explicit RPC/namespace Authorizer. Qualification must cover mapped relay/worker/observer/release/recovery identities, internal server/bootstrap calls, unknown/new RPC denial, certificate/namespace mismatch and forbidden reset/terminate. A server upgrade requires a permission-surface diff before activation. P-38 and Q-TEMPORAL-AUTH remain not-run; static packaging checks are not authorization evidence.

## Domain recovery and memory admission

C-05 may host application_db, knowledge_db and memory_db in one HA cluster. Separate pool/role limits protect admission capacity but do not isolate CPU, I/O, WAL, maintenance or primary failure. Report physical cluster pressure separately from logical domain workload. Physical restore is cluster-scoped; any logical export/import requires its own proven completeness, identity and denial-replay procedure.

Fence serving and old writers before restore. Replay each domain’s independently protected denial/revocation journal, reconcile exact foreign evidence and current owner authority, then rebuild eligible projections under new recovery generations. A restored Memory receipt cannot overrule a newer Knowledge revocation. Memory-private deletions cannot be reconstructed solely from Knowledge source ACLs. Unknown journal tails or dependencies keep affected scopes quarantined; independent scope availability requires proven isolation. Consumer manifests invalidated by denial require quiescence and clean context resumption.

Memory ingestion/admission is independent of application case lifetime and owns its job quotas, reservations and receipt ledger. New submission overload returns a bounded retryable admission error without implying acceptance. Already accepted work survives adapter replacement through its committed inbox/outbox; unknown model dispatch retains reservations until reconciliation.

## Human identity recovery barrier

Include tenant/user suspensions, removed human role/group grants, retired federation connections, revoked credentials and disabled local operators in the existing independently recoverable denial journal/high-water protocol. Backup age cannot restore their authority. Replay the complete required tail and validate custody before admitting affected tenants; incomplete evidence quarantines those scopes. Rotate recovery generation and invalidate every pre-recovery browser session, identity lease, local bootstrap/login transaction and federation test receipt. PostgreSQL owns provider active heads; deployment/Git rollback cannot restore a global OIDC binding or overwrite live tenant identity configuration. Qualify recovery without Entra using protected enrolled local operators and independently available MFA custody. [Human access recovery](human-access-and-federation.md#recovery-audit-and-qualification).

## Task access recovery

Preserve TASK-ACCESS denial and owned-grant journals during backup/restore. New
workers revalidate current manifest, agent/epoch, upstream rights and decisions;
no checkpoint renews an expired lease. Independently admitted cleanup survives
task/human expiry and retries only after provider outcome reconciliation. Track
dispatch denial, remote quiescence and provider removal separately. Alert on
unresolved removal and block clean closure; rollback disables new writes while
preserving verification/cleanup. See [task permission lifecycle](task-permissions-and-sandboxing.md#dispatch-expiry-and-independent-cleanup).

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Workload identity recovery

Apply [workload identity recovery and qualification](nebius-workload-identity.md#acceptance-rollout-and-recovery)
alongside existing recovery generations and the independent denial tail. Restore
nonsecret trust/grant ownership and connection metadata through the declared owner;
never restore cached workload tokens. A replacement cluster/issuer or restored
ServiceAccount name requires identity verification and requalification. Preserve
revoked binding fences before opening admission, and keep recovery authority
independent of the failed workload identity. Discovery/STS outage cannot trigger
key/profile fallback, grant widening or unbounded refresh/restart loops.

## Distributed Run and extension alignment

Run/group history rollover retains command cursors, pending child ownership and effect references. Extension activation/revocation heads and effective-bundle digests are recovery-critical application records. Restore denial overlays before dispatch and never restore a revoked bundle through rollback.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.
