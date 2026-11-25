# Kubernetes node-group placement research

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

**Architecture alignment — 29 October 2026:** The selected runtime separates trusted C-21 SDK coordinators on core nodes from optional C-33 workspaces on task nodes. Provider research below retains its original date; the placement wording is reconciled with the current [runtime contract](../behavior/sdk-runtime-integration.md). No live capacity or scheduling evidence was refreshed.

Reviewed: **26 October 2026**. Scope: plan the initial Nebius MK8s deployment of
the AI Support Agent before cluster creation. No cloud inspection, infrastructure
creation, cluster mutation, policy installation or live scheduling test occurred.

## Executive Summary

Select two worker groups: `core-services` and `task-runners`. Require a pool
`nodeSelector` on every product Pod and a matching exact toleration for the
task group's `NoSchedule` taint. Core remains untainted for managed add-on
bootstrap. C-16 Temporal workers and C-20 session controller remain core;
C-21 trusted SDK coordinator Pods remain on core nodes. Optional C-33 isolated
execution workspaces run on task nodes; roles do not imply a resident workspace.

Use release-owned templates and qualified admission/RBAC to prevent caller
overrides. Node placement does not provide complete security or SFS isolation.
For this Dev/Test sizing, raise task CPU requests to 4 cores, retaining the
4-core limit, to make a fourth task unschedulable on a 16-vCPU node with less
than 16 CPU allocatable. Keep the ten-node resource bill unchanged and revise
request headroom in the capacity report. This is a planned reservation, not a
measurement of actual task consumption.

The solution is integrated into [the main design](../../Agent-Execution-Platform-Design.md#node-groups-and-workload-placement)
and the [normative operating contract](../behavior/operations-ha-and-recovery.md#node-groups-and-workload-placement).
This register supplies evidence and trade-offs, not a competing deployment plan.

## Source Coverage and Provenance

| Evidence class | Coverage and interpretation |
| --- | --- |
| Project truth | Current system design, component/packaging/acceptance catalogs, controller startup, installation ownership and Dev/Test capacity report. These define product decisions; no application/chart implementation exists here. |
| Nebius official documentation | Retrieved through the available Nebius documentation MCP: node-group management and v1 provider schema, supported versions and multi-filesystem CSI. Documentation proves the published contract, not selected-tenant configuration. |
| Kubernetes official documentation | Retrieved directly from Kubernetes pages through Tavily Extract because no Kubernetes documentation connector is available. Primary documentation governs scheduler, admission and security semantics. |
| Internal Slack/Confluence | Skipped: local design supplies the organization-specific constraints and no unresolved internal policy question requires connector searches. |
| Community or generated synthesis | Not used as decisive evidence. No opaque Research job or third-party blog was needed. |
| Runtime evidence | Not collected. Exact cluster version, API/admission availability, add-on behavior, rendered charts and storage/runtime isolation remain deployment qualification gates. |

Upstream ordinary labels/selectors, required node affinity and taints/tolerations
are mature features. `ValidatingAdmissionPolicy` is stable since Kubernetes 1.30;
topology `nodeAffinityPolicy`/`nodeTaintsPolicy` graduated in 1.33. Nebius's current
version page lists 1.36 as recommended and 1.35/1.34 as supported; that is not a
pin for this project. Freeze control-plane/node versions and API compatibility
before deployment. [Admission](https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/),
[topology fields](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/),
[Nebius versions](https://docs.nebius.com/kubernetes/versions)

## Core Concepts

| Mechanism | What it does | What it does not do |
| --- | --- | --- |
| Node-group name | Identifies a provider-managed set of similar workers | Place Pods by itself or create an availability zone. |
| Node label + `nodeSelector` | Requires every specified label value on a schedulable node | Reserve that node from other workloads. |
| Required node affinity | Expresses hard node selection, including richer AND/OR predicates | A preferred rule is not an equivalent isolation constraint. |
| Taint + toleration | Rejects Pods without a matching permission to schedule on a tainted node | Matching tolerations do not attract or force a Pod there. |
| Namespace | Scopes identities, policy and objects | Select a worker node automatically. |
| Pod anti-affinity / topology spread | Separates replicas or balances eligible topology domains | Prove per-node concurrency, capacity, fault tolerance or security alone. |
| Resource request | Charges schedulable capacity | A higher limit does not reserve that capacity. |
| Admission + RBAC | Constrains who may submit which Pod/template and mutate placement controls | Replace runtime, network, credential or storage isolation. |

See [node selection](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/),
[taints](https://kubernetes.io/docs/concepts/scheduling-eviction/taint-and-toleration/)
and [resources](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/).

## Architecture

The platform owner supplies the labeled/tainted workers, CNI, CSI and add-ons.
The release/compiler owns fixed workload placement fragments. The trusted C-20
controller on core nodes admits C-21 coordinator sessions and creates optional
C-33 workspace Pods from their admitted release template.
Admission validates the final request; the default scheduler assigns a fitting
task node. Agents have no Kubernetes placement authority. Temporal owns business
recovery and execution epochs when nodes fail; the scheduler does not retry a
business action or establish writer fencing.

## Internal Mechanics

1. Provider node templates create ordinary Kubernetes Node labels and task
   taints. Nebius's label field is `template.metadata.labels`; instance/resource
   metadata is a different surface.
2. A release chart or controller emits an exact pool selector. Tasks also carry
   the exact `Equal`, `task-runners`, `NoSchedule` toleration.
3. Admission rejects forbidden placement/identity/resource fields. Kubernetes
   scheduler filtering requires node-label fit, toleration fit, allocatable
   requests, volume and any topology constraints together.
4. Scheduler scoring chooses among eligible nodes. With no eligible fit, work
   waits; there is no permitted core/task fallback.
5. Bound Pods remain subject to runtime/resource/security rules. Changing a
   label or adding `NoSchedule` does not evict an existing Pod. Unauthorized
   `nodeName`/binding is prohibited because it bypasses normal scheduling.

This research verifies public contracts, not a particular scheduler plugin build
or managed control-plane configuration. [Scheduler constraints](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/),
[Nebius node template](https://docs.nebius.com/terraform-provider/reference/resources/mk8s_v1_node_group)

## Design Principles

Use required placement for trust separation; use preferences only for acceptable
alternatives. Keep business scheduling, Kubernetes scheduling and access control
separate. Prefer the native scheduler and fixed resource requests over a custom
scheduler or a new distributed per-node slot ledger. Account for infrastructure
Pods and every generated workload; qualify shared services with their owner.
Treat failure to place as an explicit queued/degraded outcome, not permission to
relax security. The surrounding application/AI stack is fixed; placement is
deterministic infrastructure behavior and adds no model, agent framework or
reasoning authority.

## Use Cases

This pattern fits trusted API/data/orchestration services plus code-executing,
bursty task Pods within one cluster. It gives tasks separately sized boot disks
and controlled node scaling/replacement. It is not sufficient for hostile
multi-tenancy, independent-cluster disaster survival or a promise that shared
host-attached storage is inaccessible after container escape.

## Advantages

- Explicit placement survives workload replica changes and, when configured in
  the provider template, node replacement.
- Core capacity and task scratch consumption are separated.
- Native selectors/taints and resource requests avoid another scheduler service.
- Group-specific failures have a defined admission and recovery consequence.

## Disadvantages

- Spare capacity is not freely shared between groups; a task may wait while core
  CPU is idle. This is the intended boundary.
- Tainted tasks require compatible CNI/CSI/collection-agent coverage.
- Larger task requests reduce schedulable overcommit and require revised margins.
- Pod-template coverage, policy matching and node metadata require ongoing
  validation; a namespace or an ordinary label is not an identity proof.

## Operational Considerations

Plan labels/taints in the initial node-group definition. Nebius currently documents
that updating these template fields neither changes existing nodes nor triggers
rollout. Verify actual Nodes after initial creation and replacement. The provider
also ignores template label keys containing `kubernetes.io` or `k8s.io`; do not
claim that this mechanism can set NodeRestriction-protected labels.

For stronger node identity, separately qualify Node authorizer/NodeRestriction
and an administrator-owned lifecycle that labels authoritative Node/group
bindings. Otherwise disclose ordinary scheduling isolation. [Nebius metadata and
taints](https://docs.nebius.com/terraform-provider/reference/resources/mk8s_v1_node_group),
[protected labels](https://kubernetes.io/docs/concepts/scheduling-eviction/assign-pod-node/#node-isolationrestriction)

Inventory node agents on both pools. Built-in DaemonSet tolerations cover named
node-condition taints, not arbitrary custom ones. Check add-on selectors as well
as tolerations and do not silently patch platform-owned releases. [DaemonSets](https://kubernetes.io/docs/concepts/workloads/controllers/daemonset/)

Keep capacity separate from spread. At 15.5 CPU allocatable, three 4-core task
requests plus 0.75 CPU of node-agent requests fit; four tasks alone need 16 CPU
and do not fit. Actual allocatable/resources must confirm this precondition.
The prior 2-core request did not enforce three tasks even though its limit was
4 cores. On one task-node loss, the remaining three nodes support nine under
this contract, not twelve. Count terminating and recovery overlap, and do not
raise admitted concurrency just because a temporary replacement exists.

Use qualified voluntary drains, PDBs and per-pool surge sequencing. PDBs do not
prevent physical node failure. Existing required database replica separation
still applies inside core. Do not use unverified zone labels or minimum-domain
settings that prevent the intended degraded operation. [Disruptions](https://kubernetes.io/docs/concepts/workloads/pods/disruptions/),
[topology spread](https://kubernetes.io/docs/concepts/scheduling-eviction/topology-spread-constraints/)

## Limitations

The selected single SFS CSI installation requires all its filesystems on every
driver node. Consequently the current design's task hosts also have domain and
Temporal SFS mounts. Task PVC admission limits containers, not a compromised
host. Stronger separation requires a qualified runtime and storage design;
do not assume an untested second CSI installation or selective mount arrangement
works. [Nebius SFS](https://docs.nebius.com/kubernetes/storage/filesystem-over-csi#how-to-use-several-shared-filesystems),
[multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/)

Exact admission policies, renderer/operator mappings, platform agent exceptions,
resource pressure behavior and workload performance remain unimplemented and
unqualified. Static examples and arithmetic are planning evidence only.

## Alternatives

| Alternative | Benefit | Reason not selected / revisit condition |
| --- | --- | --- |
| One shared group | Simplest operations and most flexible capacity | Does not provide the selected core/task node separation or distinct scratch sizing. |
| Labels/selectors only | Pins correctly written Pods | Other Pods can still enter task nodes; lacks reservation by taint. |
| Taints/tolerations only | Excludes ordinary Pods from tasks | Task Pods can still use untainted core without a required selector. |
| Selected two groups, task taint and hard selectors | Clear native placement with core add-on bootstrap | Requires template/admission/add-on qualification and accepts shared-cluster/storage limits. |
| Taint both groups | More restrictive default placement | Adds core add-on/bootstrap requirements; use only with an explicitly qualified platform profile. |
| Protected labels, stronger runtime, separate storage or clusters | Better containment for a stronger threat model | Additional infrastructure and lifecycle work; required if ordinary same-cluster isolation is insufficient. |

## Recommendations

Integrate the fixed two-pool contract into the initial infrastructure plan,
release-owned charts, C-20 Pod template and P-12 negative acceptance cases.
Retain six core/four task nodes and existing disk/SFS quotas. Revise the task CPU
request and all dependent request totals now; freeze actual cluster compatibility
and validate rendered/final Pods before activation. No cluster, policy or quota
change is performed by this documentation update.

## References

All decisive external sources above are official Kubernetes or Nebius
documentation, retrieved on the review date. Primary local owners are:

- [System design](../../Agent-Execution-Platform-Design.md#deployment-releases-and-recovery).
- [Operating contract](../behavior/operations-ha-and-recovery.md#node-groups-and-workload-placement).
- [Task execution](../behavior/agent-execution-and-skills.md#kubernetes-execution-and-startup-sequence).
- [Installation ownership](../behavior/installation-and-upgrades.md#typed-configuration-and-compiled-plan).
- [Capacity and scenarios](../../docs/nebius-capacity-planning.md#aep-dedicated-runtime-amendment--edition-130).
- [Acceptance catalog](../acceptance.json): P-12 remains not-run until the target trial.
