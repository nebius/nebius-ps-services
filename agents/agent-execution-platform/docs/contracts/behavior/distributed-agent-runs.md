# Distributed agent Runs

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

## Purpose and ownership

Agent Execution Platform hosts project-configured agents. The first-party **support
agent** subsystem troubleshoots customer environments and owns support cases.
A standalone project Run never creates a synthetic case or requires Jira/Slack.
The Run owns its objective, task graph, cancellation generation, budgets, admitted
execution snapshot and aggregate result. A support ticket starts without a Run
and retains immutable history across later investigations and generations.
Its current Run reference is nullable; at most one nonquiescent investigation,
including an admission with an unknown Run binding, may occupy its slot.
Case aggregate limits survive replacement Runs. The
[ASA/AEP boundary](asa-aep-api-boundary.md) owns the separate ticket and execution
APIs and their reliable handoff. See the
[platform contract](platform-and-agents.md) for agent definitions, model selection
and dedicated runtime Pod ownership.

OpenAI Agents SDK executes bounded agents inside C-21. Temporal and C-20 own durable
progression, PostgreSQL owns records and authorization, and Kubernetes places
workloads. No new workflow engine or broker is introduced. SDK handoffs and nested
Runner calls cannot dispatch distributed work. The existing application-managed
delegation tool proposes work to the durable owner. Direct Temporal SDK integration
remains deferred until retry, credential, history and effect contracts are qualified.

The public Run routes in [OpenAPI](../openapi.json), strict records in the
[domain schema](../schemas/domain.schema.json), RUN and REPOSITORY-INTEGRATION
[protocols](../protocols.json), and [execution policy](../distributed-execution.json)
form one contract. Field validity never proves authorization or graph validity.

## Admission and scheduling

1. Authenticate the current browser or registered ASA workload and validate the
   stored invocation authority. Current access precedes receipt replay; resolve
   idempotency before new-objective preconditions. Browser project intake creates
   a Run with null Case correlation. ASA ticket intake and reopen create only
   their CaseWorkflow command/start intent and return `202`, even when AEP
   execution is unavailable. A later typed `investigate` command reserves the
   exclusive Case slot and outbox before ASA calls the AEP API outside the
   transaction. AEP deduplicates its immutable admission command and atomically
   creates one linked Run, snapshot, reservations and start intent. Its `201`
   resource receipt may describe queued work, never runtime readiness.
2. A planning agent proposes bounded assignments and dependencies. Deterministic
   code validates the DAG, repository identities, write claims, acceptance checks,
   capability closure and budgets, then freezes the graph revision. Workers cannot
   add descendants, permissions or spending authority themselves.
3. Partition into groups of at most 100 tasks. Cross-group dependency edges remain
   explicit and cycle-checked. Groups progress independently when prerequisites are
   verified. Unknown or overlapping write claims and shared conflict domains serialize.
4. Reserve disjoint portions of the parent allowance for groups. Admission atomically
   checks fleet, tenant, project, Run, case (when linked), provider and workload-class
   limits. Group reservations must sum to no more than the parent remainder; reclaim
   only after reconciliation. Replanning never resets spent or uncertain amounts.
5. C-20 grants a fenced task lease with execution epoch, immutable assignment digest,
   effective extension bundle and result contract. C-21 creates isolated per-task SDK
   objects. Code, scripts and hooks use separately admitted execution workspaces;
   a model wait retains its dedicated C-21 Pod and residency reservation. It does not allocate C-33 unless workspace execution is needed. Releasing C-21 requires a durable checkpoint, fenced epoch and proven quiescence; recovery admits a new Pod/epoch.
6. Temporal owns dependency-ready progression and bounded retries. Large evidence and
   results reside in protected artifact storage. Histories contain opaque references,
   digests and sanitized outcomes. Continue-As-New occurs only after pending commands,
   children and effects have durable ownership and cursors; callbacks carry a stable
   application Run ID rather than assuming the Temporal execution ID is unchanged.

Group size alone is not a total-work bound. The release-owned
[graph limits](../distributed-execution.json) cap each Run at 10,000 lifetime tasks,
100 groups, 40,000 dependency edges, depth 32 and 100 graph revisions; a project
may queue at most 1,000 pending Runs. These are initial hard safety ceilings,
not measured supported throughput. Required
`DeploymentProfile.spec.distributed_execution` supplies a strict
`DistributedExecutionPolicy` with explicit limits no higher than those ceilings,
plus positive tenant and global pending-Run limits. No default or untyped override
is accepted. Pending limits must satisfy project <= tenant <= global; durable
admission counters include admitted queued work atomically at all three scopes.
The Run snapshot pins the policy digest. Admission and replanning enforce both
its original ceilings and current tighter policy without rewriting history. Count
completed/canceled/superseded tasks and revisions so replanning cannot recycle
allowances. Reject cycles, unknown dependencies and a proposed graph exceeding
any bound before persistence or Pod creation; traverse iteratively with bounded
memory. Tenant/fleet queued totals and admission rate also fit finite signed
allocation and API limits, and cannot grow by creating projects. Durable fair
queues rotate eligible tenants/projects, limit each dispatch burst and reserve
recovery capacity; a busy or provider-throttled Run cannot hold global head-of-line
progress. DW-01/DW-02/DW-05 qualify rejection, fairness and bounded database work.

Deterministic code owns RBAC, admission, leases, installation and Git promotion.
Bounded classification and synthesis may be direct model calls. Investigation,
dynamic decomposition and repair use agents. Model proposals never bypass admission.

ASA selects approved support definitions and mandatory duty bindings from signed
project/service configuration; model-purpose defaults alone are insufficient.
Its backend must use the same AEP admission owner as the execution WebUI, never
write Run/task tables or invoke the scheduler, workflows or Pod creation directly.
Lost replies retain the same investigation identity; cancellation before binding
fences admission and reconciles a possibly committed Run. Unknown or draining
work retains its slot and reservations across generations. No Provision ledger
or independent retry scheduler is introduced.

## Fleet and recovery

The required qualification target is **10,000 concurrently active mixed-workload
agents** in one initial Kubernetes cluster. This is not measured capacity. Configure
code-workspace capacity separately. Measure coordinator concurrency, CPU, RAM,
scratch storage, PIDs, provider throughput, database contention and Pod churn before
choosing node counts or Pods per node. The previous 12-task profile is a small
development example, not a fleet ceiling. Small diagnostic delegation defaults may
remain per-task limits; distributed graph expansion belongs to the Run planner.

Track active agents, outstanding model requests, reserved/live workspaces, draining
resources and uncertain outcomes independently. Reserve capacity for cancellation,
reconciliation and recovery. A cleanup timeout retains the applicable reservation.
Node loss fences the old epoch; reconciliation establishes tool/effect/spend outcomes
before replay from a committed checkpoint. Reject stale results and acknowledgments.
An authorization loss blocks new dispatch, including after a hook or checkpoint;
cancellation and cleanup continue through trusted control paths.

Run steering atomically commits a pending-steer fence against the current objective;
it does not advance the applied objective revision at admission. The fence immediately
denies old-revision dispatch, results and approvals. The existing workflow advances
the objective exactly once after reconciliation and control of old writers, using
the [steering protocol](workflows-and-effects.md#approvals-steering-and-cancellation).
Cancel commits its fence before acknowledging the command and dominates a pending
steer. Neither transition assumes an already-dispatched effect disappeared. Results retain evidence,
missing coverage and partial work; successful orchestration does not establish a
correct investigation. All case effects continue to use the existing effects owner;
standalone Run effects use the same owner with the Run binding and project rights.

For a linked Run, Case and Run controls are two entry points into one aggregate
transition. Resolve the immutable Case generation and current Run binding from
stored ownership; reject an old/replaced Run. Lock Case before Run, commit the
command/receipt/outbox and both projections' control fence in one transaction, and
advance their shared applied objective revision only after controlled transition.
Case cancellation fences every descendant, including retained replacement work;
both views refer to that canonical cancellation fact. Entry-point permissions
remain explicit. Cross-route transport keys never create a second semantic steer,
cancel or resume; preserve the original receipt's authorization. Authorization
resume follows [the shared human-access owner](human-access-and-federation.md#explicit-work-reauthorization).

## Repository transaction

The [repository workspace amendment](repository-workspaces.md) makes this
transaction the default for agent engineering Runs. It defines explicit Run
repository inputs, attempt-bound checkout/results, separate verification and
integration repositories, UI states and the schema-first implementation gate.
Independent work uses existing dependency-ready dispatch; no queue service or
new scheduler is introduced. Tests that can mutate files/resources are writers.

Freeze each repository's identity, exact base commit, target, write claims, conflict
domains and acceptance commands. Each writing task receives a private repository copy
and a task-local linked worktree. Shared caches may supply verified immutable objects,
never writable refs, configuration, hooks, alternates with mutable contents, or locks.
Git worktrees separate checkout state; they are neither a security boundary nor a
cross-host repository service. Apply the qualified execution boundary independently.

A worker returns a bounded RepositoryTaskResult: exact base, proposed commit and tree,
changed paths, immutable artifact digest and validation evidence, or an explicit
verified_no_change result. Reject oversized histories, unexpected objects/paths,
submodule or LFS expansion without explicit policy, and untrusted Git configuration,
hooks, filters and credential helpers. Import artifacts in isolated verification;
never execute repository-defined checks in a trusted coordinator.

Independent verification checks assignment and result identity, base ancestry, path
claims, artifact closure and acceptance evidence. It confirms the writer is quiescent
before integration. One fenced owner per tenant/project/repository/target integrates
accepted histories in deterministic dependency order into an isolated integration
worktree, preserving history through merges. Combined-tree checks run before an
expected-old-head compare-and-swap advances the accepted integration reference.
External branch/PR publication requires the existing authorized effects path. Workers
hold no publication credentials. Conflicts or moved bases create new repair/replanning
assignments; retain earlier commits, evidence and spending. Never silently overwrite,
reset or force-push a target.

A multi-repository Run maintains a manifest of base, accepted head and status per
repository. Publish partial integration explicitly; no atomic cross-repository Git
transaction is promised. Cancellation after one repository succeeds reports that
result and reconciles remaining operations.

## Delivery and proof

Foundations precede a two-node distributed slice, coordinator-loss recovery, isolated
repository integration, self-service extension execution, then fleet qualification at
100, 1,000 and 10,000 active agents. [Acceptance](../acceptance.json) and W-01–W-08
[packages](../implementation.json) own the gates. Synthetic load qualifies only the
orchestration tested; live provider throughput and representative troubleshooting
quality require separate evidence against a single-agent baseline. Application
implementation and all runtime qualification remain not-started/not-run.

## Human Run permissions

Browser Run creation requires `project.runs.create`, `project.models.use` and `project.agents.read`; steering and cancellation require `project.runs.steer` and `project.runs.cancel` respectively; reads require `project.runs.read`. All retain own/shared-object, source and audience checks. Case-linked reads additionally require `case.read`; steering/admission requires `chat.use`, `task.start` and `case.contribute`; cancellation requires `task.cancel` and the corresponding case policy. ASA workload admission uses its narrowly registered service grant and stored Case investigation authority, preserving the initiating human lease and current Case/source permissions. It is not a browser origin selected by a payload field. Pure ticket creation, contribution and reopen require their ticket permissions, not execution admission. See [IAM](identity-and-access-management.md#permission-and-role-catalog).

## Native repository and build bindings

Repository IDs resolve [project-owned native bindings](git-repositories-and-artifact-registries.md).
Existing task copies, expected-head integration and source rights remain mandatory.
Final release builds bind the actual accepted/merged commit; a changed result
invalidates prior build proof. AEP executes the skill and build. BuildResult and
publication receipts reuse Run/task/resource/effect owners and never imply an
atomic multi-repository or multi-registry transaction.

## Web workspace integration — edition 1.35

The [Web UI contract](web-ui.md) owns common navigation, visual/accessible behavior
and complete Run journeys. Standalone Runs use their own conversation/input receipt,
SSE/reset and action/resource projections; no support Case is fabricated. Additional
input does not change the objective or authority. Current snapshots expose cleanup
and waiting reason separately. The project attention projection preserves independent
approver access without granting surrounding Run/case content. Exact wire shapes
and routes remain in the domain schema and OpenAPI; UI-01–UI-12 remain not-run.

## Per-agent model choices and specialist helpers — edition 1.40

[Independent model bindings](builtin-specialist-agents.md#independent-model-bindings)
replace the earlier cross-agent equality rule. All admitted root/child/duty
bindings may differ in model/provider/settings subject to current purpose, grant
and data-policy qualification. C-20 freezes the declared set and dependency edges
with the Run; dynamic tasks choose only from that set. Adding or changing a model
binding requires a new Run, not a recovery-time read of mutable defaults.

Built-in helpers reuse child-task admission within the existing Run, not another
Run type. Model and optional scorer usage retain per-binding attribution and
aggregate provider reservations. Cancellation fences new work and late result
adoption; unresolved requests/effects retain reservations until reconciliation.
Helper authority/context remain narrowed, mandatory duty independence remains
enforced, and no SDK convenience path bypasses C-20. The binding collection
and TaskLaunch/request/checkpoint references are materialized in the active domain
schema; exact runtime binding and recovery behavior remain qualification gates.
