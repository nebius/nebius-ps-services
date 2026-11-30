# Task permissions and sandboxing

> Active design revision 2026-11-25. Runtime qualification remains not-run.

This contract owns task-scoped target access, permission assessment, temporary
access and execution isolation. The [catalog](../task-permissions.json),
[domain schemas](../schemas/domain.schema.json), [API](../openapi.json),
[protocols](../protocols.json) and [research](../research/task-permissions-evidence.md)
are its implementation package. They describe an unimplemented application;
synthetic validation is not live IAM, authorization or sandbox evidence.

## Contents

- [Authority and the shared cluster](#authority-and-the-shared-cluster)
- [Before target access](#before-target-access)
- [Permission review and independent decisions](#permission-review-and-independent-decisions)
- [Operation policy](#operation-policy)
- [Nebius and Kubernetes access provisioning](#nebius-and-kubernetes-access-provisioning)
- [Dispatch, expiry and independent cleanup](#dispatch-expiry-and-independent-cleanup)
- [Resource containment](#resource-containment)
- [Execution containment and qualification](#execution-containment-and-qualification)
- [Delivery and operations](#delivery-and-operations)
- [Application project boundary](#application-project-boundary)
- [Cloud workspace versus execution environment — edition 1.38](#cloud-workspace-versus-execution-environment--edition-138)
- [Authoring controls — edition 1.41](#authoring-controls--edition-141)
- [Native builder profile boundary](#native-builder-profile-boundary)

## Authority and the shared cluster

Keep the existing shared Kubernetes cluster, Agents SDK runtime, Temporal scheduler,
PostgreSQL authority and trusted gateways. The agent proposes work; deterministic
services authenticate, normalize, authorize, execute, verify and revoke it.
Existing upstream write access never supplies task authorization. A confirmed
task grant never expands the upstream executor's rights or the requester's
source/audience entitlements. Effective access is their intersection with current
policy, resource scope, tool contract, task/agent/epoch and finite budgets.

The API owns admission and views, effects owns permission normalization and IAM
effect admission, workers own durable waits/reconciliation, the controller owns
task capability issuance/denial, and site executors enforce local target limits.
The IAM executor is a separately permissioned workload in the existing effects
deployment family. It never shares its credential with a runner or another
ordinary effect worker. No additional reasoning engine or approval ledger exists.

## Before target access

A control-only task can reason over user inputs and already-authorized metadata,
prepare local artifacts and call its own permission-proposal facade. It cannot
read protected targets, obtain upstream credentials or execute effects. This
breaks the bootstrap dependency without creating a target-access exception.

The agent proposes registered operation-profile IDs and target-scope IDs, never
an arbitrary IAM role, credential selector, command prefix or destination. The
trusted normalizer builds an immutable TaskPermissionManifest: complete Binding,
agent instance, objective and criteria, trusted target/environment identities,
read/data boundaries, operation and constraint digests, authority-changing field
constraints, workspace/egress/resource profiles, deadline, cleanup and recovery.
Task identity precedes allocation. Coordinator instance/incarnation and lease bind activation; optional workspace ID, sandbox Pod UID and containment generation bind execution separately. C-33 holds no control/model/MCP credentials.

PermissionAssessment evaluates the designated executor's current memberships,
permits, resource ancestry and verified role definitions. Outcomes are sufficient,
missing, excessive or unknown. Incomplete/denied visibility is unknown, never
absence. Observations have a finite freshness limit and immutable evidence
references; enumeration is not a transactional permission snapshot. Do not use a
mutating request to probe permissions. Excess rights are disclosed; execution is
blocked until a narrower route or an explicitly accepted brokered route resolves
the assessment. No raw upstream token may enter the sandbox on that route.

An initial task approval covers finite read-operation families and exact target
and data scope; it need not predict every diagnostic command. Consequential
changes bind exact ActionProposal IDs/digests and normalized parameters before
approval. Scope growth uses a new manifest revision, reassessment and approval
only for the delta. Existing matching authority is reused without prompting;
the revision chain records unchanged inherited decisions and invalidates affected
approvals after drift. A read-only task can propose remediation but cannot execute
it without a newly approved write scope.

## Permission review and independent decisions

GET task permissions returns the server-selected TaskPermissionReview projection.
`view=full` includes the immutable manifest, assessment, lease status and
TaskPermissionApprovalChallenge entries only after current case/task/source/audience
authorization permits every disclosed field. `view=approval_only` contains only
review_id, version and one or more currently eligible exact approval challenges;
manifest, assessment, lease, task state and unrelated objective fields are absent
and structurally forbidden. It never returns a redacted or fabricated immutable
manifest. Full-authorized readers may see zero pending challenges and continue to
inspect assessment, lease and cleanup state. When full disclosure is unauthorized,
return approval_only only if at least one currently eligible challenge remains;
otherwise return 404. The client cannot select a broader view. Internal permission-proposal
responses use the full projection under their existing task binding.

Each eligible TaskPermissionApprovalChallenge is checked independently. Each challenge supplies its
own approval ID, server-selected purpose, proposal_digest, expected_version,
expiry, current decision eligibility and deterministic review_text. That text
resolves the exact targets, operation constraints, grant delta and excess rights,
lifetime and cleanup scope; it is bound into the immutable proposal digest.
Duplicate purposes are rejected. A review version is never substituted for an
individual approval version. Existing authenticated Web approval POSTs decide
those challenges with CSRF, version/digest checks and API-IDEMPOTENCY. A stale
challenge conflicts and requires a refreshed review; eligibility is rechecked
server-side even when the preview marked it eligible. Opening a
link, free-form chat, a model answer or an IAM role never constitutes approval.
The stored approval record identifies one of task authorization, access
provisioning or evidence entitlement. The client cannot choose or replace that
purpose. One screen can collect all decisions, but each is validated separately.

The approval.decide portal permission is necessary for an approval route; it
does not establish cloud administration, source entitlement or audience rights.
The requesting user may approve only within their verified delegation ceiling.
Another administrator's cloud grant does not authorize the requester to receive
new data. Evidence approval records an independently valid source-owner
delegation; it cannot override a source deny. Approver-only previews reveal only
the minimum eligible proposal information and never unrelated case evidence.

Each recorded decision binds principal/authentication evidence, current authority,
separation-of-duties result, purpose, tenant, manifest/assessment/preview digests,
exact approved operation IDs, scope, decision time, expiry and use allowance.
Recheck current authority at use. Revoked or expired approvers do not leave live
authority behind. Public views contain references and sanitized metadata only.
Provisioning requires the same current task deadline, uncanceled task, exact
approved action and one-use effect checks as target execution. Its separate
bootstrap authority bypasses only the missing target lease. A fresh, complete
assessment may say missing; unknown or stale evidence never admits a grant.

## Operation policy

| Operation | Required authority |
| --- | --- |
| Local reasoning/files/tests | Approved workspace, runtime and resource budgets; no implicit target access. |
| Scoped passive production reads | Confirmed task scope plus current source/data entitlement and query limits. |
| Sensitive reads | Explicit data/source authority; exclude Secret payloads from ordinary read profiles. |
| Production exec, profiling, debug Pods, benchmarks or load tests | Exact approved active diagnostic with duration, load, abort and cleanup limits. |
| Production or unknown-environment mutation | Exact confirmed action or bounded immutable change plan. |
| IAM, destructive changes, public exposure or publication | Corresponding explicit authority in every environment. |
| Nonproduction mutation | Confirmed task write scope and exact authorized effect; no unbounded write role. |
| New target/effect/authority-changing field | Reassess and approve the missing delta. |

ActionTemplate and ActionProposal use effect_class and approval_requirement
separately. Target environment comes from trusted target resolution, agrees with
the preview, and is never inferred from model text. Unknown is production-like
for mutations/active diagnostics. Existing active public-web reads remain governed
by their finite preauthorization profile and complete input-lineage policy.

Normalize the complete request, including nested fields. Service accounts,
Secret/host mounts, privilege, startup scripts, SSH keys, networking and credential
bindings can change authority through an otherwise ordinary update. Their exact
field digest and effect require corresponding approval. Wildcard command grants,
shell-prefix rules and an LLM risk classifier cannot authorize these operations.

Unfamiliar work may produce an immutable reviewed runbook/script artifact in the
sandbox. Target execution uses a registered adapter, exact artifact digest,
constraints and approved effects. Static script analysis is not proof of a
read-only effect. Missing adapters block target execution, not local preparation.

## Nebius and Kubernetes access provisioning

Use Nebius service account → group membership → access permit(role, resource).
Inspect inherited tenant/project grants; creation-project placement alone does
not isolate a service account. Choose the narrowest supported role/resource
scope; resource-level permits are not documented for every cloud resource type.
viewer includes data access. A VM power-operator role includes start and stop;
the task gateway can permit only the approved start on the exact VM.

Reuse appropriate existing executor grants without modifying them. Additional
temporary grants use task-exclusive principals/group bindings with no concurrent
lease reuse. Serialize provisioning, verify the exact membership set before and
after permits, retain every owned provider ID/operation receipt and reconcile
partial or unknown outcomes. Missing evidence never causes create-again retries.
Unexpected members or foreign edits suspend provisioning and require reconciliation.

Access provisioning is an explicit ActionProposal with
authority_kind=access_provisioning, an approved manifest and independent
administrator/bootstrap authority. It does not require the missing target lease,
cannot approve itself and cannot expand the IAM executor's own ceiling. Ordinary
target actions use authority_kind=task and a currently active task lease.

Automatic IAM provisioning remains disabled until the executor's exact minimal
authority and recovery behavior are qualified. The operator-assisted path applies
the same approved delta and supplies provider receipts for independent read-back;
the agent cannot accept a human assertion as proof of provisioning. Never attach
agents to tenant-wide admin/editor groups to make progress. IAM authority is
separate from Kubernetes RBAC: use scoped target service accounts and constrain
namespaces, resource names, verbs, subresources and permission-changing fields.

Credentials stay in the intended protected backend and trusted executors. No
token-export API, kubeconfig or reusable provider key is available to runners.
The selected Nebius IAM path is [Python SDK workload identity](nebius-workload-identity.md):
eligible external OIDC federation or attached identity for a native Nebius VM.
This supersedes authorized-key-first renewal; there is no automatic key/profile/CLI
fallback. Exact issuer/subject/audience, provider eligibility, effective grants,
rotation, lifetime and revocation must pass qualification before activation.
A source token or trust expiry does not prove issued IAM tokens are invalid.

## Dispatch, expiry and independent cleanup

TaskAccessLease is bound to tenant/task/agent/epoch, manifest, assessment,
decisions, executor identity and exact owned provider additions. It becomes active
only after approval, fresh assessment, verified provisioning and capability
binding. Its expiry is no later than the task deadline or any authority expiry.
Renewal beyond the approved window requires approval. A child gets its own
narrowed manifest and lease; it cannot use the parent's identity or token.

EFFECT locks current task/lease/manifest/approval/budget authority in the existing
dispatch transaction, checks fresh database time after locking, consumes the
exact one-use action grant and persists intent before network I/O. Recheck source
and audience rights. Expiry or cancellation denies new admission; already admitted
operations may finish and must be reconciled. No token TTL or Pod termination is
proof that a remote writer stopped. Unknown outcomes are never blindly retried.

Completion/cancellation/expiry/revocation first denies ordinary dispatch. Track
dispatch_denied, remote_work_quiescent and provider_grants_removed independently.
Cleanup has its own bounded TaskAccessCleanupIntent and the existing service
effect path's explicit task_access_cleanup owner/operation. It survives human,
task and Temporal process failure through independent recovery admission and
current protected service authority. It can stop owned work and remove exact
task-owned grants/credentials; it cannot add access, perform remediation, renew
the task or revoke pre-existing grants. Compensation is a separately authorized
effect, even if preapproved in the reviewed plan.

Removal is authorized with initial grant creation. Verify remote quiescence and
provider removal separately; deletion permission is exercised only for immutable
owned IDs after ownership checks. Uncertain provisioning first reconciles IDs;
cleanup does not guess what to delete. Retain cleanup_pending or
reconciliation_required, alert an operator and deny new ordinary work when
cleanup fails. Report verified task outcome and incomplete cleanup separately;
never report clean completion. Backups/resume preserve denial facts and cannot
resurrect old leases. Restored tasks revalidate current authority and get a new
epoch; historical checkpoints are not permission grants.

## Resource containment

The [resource-management contract](agent-resource-management.md) applies CPU,
memory, storage, PID/output and response-reserve bounds to every admitted
workspace and descendant, with independent C-20 verification. A sandbox's own
healthy/terminated claim cannot release capacity. No host access or Kubernetes
administrator grant is added for monitoring. Shared task-home capacity must be
actually enforced; directory/UID isolation, PVC requested size and ephemeral
storage limits alone do not prove a shared-filesystem write cap. Keep that
profile disabled until qualified. Current resource fences apply alongside all
existing permissions and cannot broaden them.

## Execution containment and qualification

One task/security domain per sandbox, unique workspace/home and internal task
identity. No ambient Kubernetes token, host namespace/mount/socket, privileged
container or reusable target credential. For ordinary C-33 execution, enforce non-root, read-only image root,
dropped capabilities, no privilege escalation, resource/PID/time/output quotas
and default-deny ingress/egress at admission and the network boundary. Allow only
declared gateways; block metadata, arbitrary private services and direct vendor
APIs. Artifact export remains authorized, scanned and audience constrained.

gVisor is the first RuntimeClass qualification candidate, not a production-ready
claim. Pin runtime/kernel/image/executor/network/admission versions and test the real
composition. Reject unqualified runtime selection or ordinary-container fallback.
Kata is deferred pending a demonstrated VM-boundary requirement and supported
virtualization. Separate sandbox orchestrators, policy services and secret
platforms remain deferred; use the existing controller and owners.

Retain core/task node groups in the same cluster. Qualify exclusion of database
filesystems from task hosts: the selected portable RBD profile excludes core
database storage and requires independently verified attachment/credential
boundaries and old-writer fencing. A shared storage-cluster failure domain remains
explicit; runtime isolation and per-Pod mounts alone do not prove this boundary.

## Delivery and operations

Deliver a read-only slice, then one exact production action with missing-access
provisioning and cleanup, then bounded diagnostics/runbooks. All runtime TP
acceptance cases remain not-run until independent live evidence exists. Observe
denials, approval reuse/deltas, stale evidence, task success, unknown effects,
cleanup delay/failure and scope violations without logging secrets or raw context.
Disable new write admission on rollback; retain verification, denial and cleanup.
Existing supportability, source entitlement, recovery and release gates remain.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Cloud workspace versus execution environment — edition 1.38

A CloudWorkspace is a durable user work context inside an application project.
This contract's sandbox/WorkspaceIdentity remains an isolated task/security-domain
execution attempt, with a different identity and lifetime. The [integration design](workspace-tools-and-sandboxes.md#workspace-and-sandbox-integration)
materializes only authorized pinned files and read-only tool bundles, and commits
bounded verified exports through the existing owners. Workspace or agent creation
allocates no sandbox. Pure reasoning/remote calls may need none; shell/scripts,
uploaded code and parsing require qualified isolation. The UI cannot disable
isolation while retaining code capabilities. Existing gVisor, resource and
host-mounted database-filesystem qualification gates remain mandatory.

## Authoring controls — edition 1.41

Safeguards is a user projection of existing enforcement boundaries. Public-web
research, private connections and code egress are independent. No-code disables
executable capabilities; it never bypasses qualified isolation. Agent/workspace/
attachment selections and per-component operation/target choices only narrow
current principal authority. Optional helpers receive bounded child allocations;
mandatory independent review and verification remain. The [authoring contract](workspace-tools-and-sandboxes.md#safeguards)
is normative for controls; current target/effect leases remain normative for use.

## Native builder profile boundary

Ordinary application and C-33 controls remain the default. Native image builds use the separately admitted [BuildExecutionProfile](portable-execution-profiles.md), allowing only approved sandbox-local root/capabilities/escalation inside qualified gVisor. Host isolation, credential exclusion, offline network policy, resource limits and independent termination remain mandatory.
