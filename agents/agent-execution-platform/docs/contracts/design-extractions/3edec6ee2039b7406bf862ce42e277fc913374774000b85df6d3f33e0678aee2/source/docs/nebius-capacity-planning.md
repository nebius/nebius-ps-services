# Agent Execution Platform — capacity planning

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Edition 1.32 adds strict [resource-policy and reservation contracts](../contracts/behavior/agent-resource-management.md) and [readiness inputs](../contracts/design-readiness.json). Recompute this report from the selected measured profile before deployment; the historical prices, quotas and fleet estimates below were not refreshed by the final design review.

## AEP dedicated runtime amendment — edition 1.30

Current contract: one C-21 trusted runtime Pod per active Run epoch, with separate
Pods for concurrent children and independent reviewer/verifier duties. C-33
executable workspaces are separate allocations. Count each admitted agent once.
The 10,000-active-agent target remains unqualified; no node, quota, cost or
provisioning recommendation is established by this design update.

The protected memory policy requires requests equal to finite approved limits.
For an **illustrative 12-active-root workload** without children, retain the old
unqualified per-Pod CPU request/limit of 0.5/2 vCPU and the 4 GiB memory limit,
while applying the current 4/4 GiB memory request/limit:

| C-21 allocation | Pods | Requested vCPU | CPU limits | Requested GiB | Memory limits GiB |
| --- | --- | --- | --- | --- | --- |
| Historical pooled topology with protected memory | 2 | 1 | 4 | 8 | 8 |
| Dedicated 12-root example with protected memory | 12 | 6 | 24 | 48 | 48 |
| Topology change at identical protected settings | +10 | +5 | +20 | +40 | +40 |

Relative to the original unprotected 2 GiB aggregate C-21 request, the current
example adds **46 GiB**. Twelve C-33 workspaces at the unchanged illustrative
16 GiB limit now request **192 GiB**, adding **96 GiB** over their historical
96 GiB request. Together these two changes add **142 GiB** to the historical
238 GiB request: a **380 GiB lower bound**, or 381 GiB including its former
1 GiB lifecycle allowance, before correcting every other protected workload,
Pod overhead, init/sidecar stages and measured observer/shutdown reserves.
CPU request increases by 5 vCPU for the C-21 topology change alone.

These figures are arithmetic sensitivity inputs, not measured runtime minima or
approved node sizing. Each additional concurrent child/reviewer/verifier adds a
runtime reservation; at these illustrative settings that is 0.5 vCPU and 4 GiB.
An active-agent total that already includes those duties must not add them again.
A retained build has only its still-owned Run/task Pods; it does not create a
fixed coordinator replica pair. Rollout and unresolved ownership stay charged.

Reserve starting + active + draining + unknown root/child/duty Pods; add C-33,
MCP/extension workloads, shared services, rollout overlap, node agents and OS/
eviction headroom. Waiting Runs release compute only after committed checkpoint,
proven quiescence, fencing and confirmed cleanup. Durable-session and unresolved
effect accounting persists. Model-call concurrency, provider quota and spend are
separate from Pod concurrency. Remote inference does not allocate runtime GPUs.

Measure startup and Pod churn, image/bundle pulls, API-server and database load,
per-node Pod/IP density, tenant fairness, provider throughput, cancellation,
failed-node recovery, normal/N−1/rollout placement and memory pressure. Recheck
actual Node Allocatable and do not subtract OS reservations twice. Derive the
100 / 1,000 / 10,000-agent trial envelopes from measured profiles, not extrapolated
pooled-worker concurrency. AEP-12 and Q-AEP-PLATFORM remain not-run.

The [resource contract](../contracts/behavior/agent-resource-management.md) and
[platform contract](../contracts/behavior/platform-and-agents.md#hosted-runtime-and-execution-isolation)
own current behavior. Everything below is dated historical evidence, retained
for provenance; its node counts, fixed coordinator pools and model choices are
not the current AEP deployment prescription.

## Resource safety amendment — edition 1.27

The dated tables below are preserved historical sizing evidence, **not the
current protected resource profile**. [Agent resource management](../contracts/behavior/agent-resource-management.md)
now requires memory requests equal to approved limits for product-owned workloads
on protected nodes and explicit reservation of any platform co-tenant limit
deltas. Re-render/recalculate the full inventory, namespace quotas, init/sidecar
stages, Pod overhead and per-node normal/N−1/rollout placement before provisioning
or claiming safe capacity. CPU request/limit tuning is separate; no node count
or price increase is authorized by this amendment.

At unchanged illustrative limits, C-21 changes from 1/4 GiB to **4/4 GiB** memory
request/limit and C-33 from 8/16 GiB to **16/16 GiB**. Those two rows alone add
**102 GiB** of requests at two coordinators and twelve workspaces: 6 + 96 GiB.
Thus the old aggregate 238 GiB request becomes **at least 340 GiB** (341 GiB with
the old 1 GiB lifecycle request), before other protected workloads' request
increases, observer/shutdown reserves and actual overhead. These are lower-bound
deltas, not a finished replacement plan. A retained coordinator pair adds another
6 GiB request delta over its historical allowance.

Three workspaces per task node now reserve 48 GiB memory, plus actual node-agent
reservations and separately justified response margin. The existing 4-CPU request
still constrains packing to three under the provisional allocatable assumption.
Core placement must reserve the limits of data/control/worker/sidecar workloads
as well; aggregate free RAM cannot prove any particular node is safe. Effective
concurrency may be below twelve sessions or six per coordinator after measurement.

The previous 4 GiB/node planning deduction was never an applied OS reservation.
Verify actual kubelet/OS settings, Node Allocatable, node MemAvailable/eviction
signals, per-container cgroup limits, observation delay and stop/checkpoint peaks.
Do not subtract reservations already reflected in Allocatable twice. A proposed
100 MiB Pod margin is a qualification candidate, not node headroom or a universal
safe checkpoint reserve.

The shared runtime-filesystem task-home plan requires an enforced per-task byte
boundary; a directory, UID and PVC capacity declaration are insufficient. Keep
arbitrary shared-home writers disabled until that profile qualifies. Actual
volume/PID/ephemeral/inode protection, all-Pod memory reservation and recovery
must pass RM-01–RM-12/Q-RESOURCE-SAFETY. Earlier provider observations, price,
quota requests and acceptance evidence remain historical and unchanged.

## Historical assessment excluded

Historical environment inventory, quotas, request ledgers, account observations,
node counts and cost totals are not current sizing requirements and are omitted.
The original source digest is recorded in the extraction manifest. Use the two
current amendments above, the component resource contracts and measured profile
qualification. Model concurrency, dedicated runtime Pods, executable workspaces,
startup/draining occupancy and cleanup reserves must be sized independently.

## Required implementation evidence

Freeze exact versions, runtime limits, storage enforcement and normal/N−1/rollout
envelopes. Qualify 100, 1,000 and 10,000 active-agent scenarios as targets; no density,
quota, availability or price is established by this documentation extraction.
