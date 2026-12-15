# Tenants, projects and execution isolation

> Active design revision 2026-11-25. Runtime qualification remains not-run.

This is the edition 1.24 application boundary. [Tenancy catalog](../tenancy.json), [domain schema](../schemas/domain.schema.json), [API](../openapi.json), [data model](../data-model.json) and [protocols](../protocols.json) define its machine-readable contracts. These are specifications, not deployed services.

## Hierarchy and authority

```mermaid
flowchart TD
    T[Tenant: identities, governance and aggregate quotas] --> P[Application projects]
    T --> I[Approved OIDC connections and flat tenant groups]
    P --> G[Project groups and explicit role assignments]
    P --> A[Versioned agent bindings and project-local integrations]
    P --> D[Cases, knowledge, memory and protected artifacts]
    D --> R[Trusted OpenAI Agents SDK coordinator]
    R --> S[Isolated task execution session when required]
    R --> H[Durable events, observations and checkpoints]
```

An agent definition is immutable software describing behavior. A sandbox is an isolated execution environment for an admitted task. Sharing an agent definition grants no shared data, credentials or state. Tenant governance owns identities, federation, ceilings and suspension; projects own content and execution. Application tenant/project IDs are independent of Nebius IAM IDs. `application_project_id` is never substituted with a cloud target `project_id`. Creating an application project creates no cloud IAM resource. An existing reviewed integration binding must explicitly authorize each cloud target.

Groups are flat. Tenant groups may receive explicit project assignments through tenant governance; project administrators can mutate only groups owned by their own project. Every assignment checks tenant, group owner, role scope and assignment scope independently. Tenant policies and suspension apply downward; positive project grants have no implicit inheritance. Tenant administrators receive no automatic project content. ProjectAdministrator and User are separate grants; User still requires own/shared-object and source policy. Human administration never replaces independent approval, execution capability ceilings or evidence rights.

## Atomic creation and durable provisioning

POST to the tenant projects collection requires ProjectCreator and a scoped idempotency key. In one application_db transaction lock tenant authorization and aggregate quota, recheck actor and revisions, allocate one immutable project, create its administrator group and creator membership, and record exactly two distinct bootstrap assignments (ProjectAdministrator and User), audit/outbox and ProjectProvisioningReceipt. Reject a different body under the same key. A committed retry returns the original receipt after current authorization; it cannot allocate another project or recreate a removed membership/grant.

Project states are provisioning, active, suspended and provisioning_failed. Creation returns a durable receipt while provisioning proceeds. C-02 owns the deterministic project-lifecycle controller, packaged as a separate authority in aep-core after application schema readiness. Installation owns the five static shared-service namespaces. The project controller alone creates project execution namespaces, baseline policy and quotas. C-20 admits and manages task resources only inside a ready ProjectExecutionBinding; it never creates namespaces. Runtime-content installation registers signed images/tool content in control; it creates no sandbox Pod there.

Generate namespace names deterministically from immutable deployment, tenant and application-project identity using a bounded hash suffix and Kubernetes name limits. Persist namespace UID and ownership digest. On collision reject foreign ownership; never adopt by label/name alone. No caller-supplied namespace or template is accepted. Activation requires current policy version, verified UID/ownership, workload identity, network restrictions, quotas and resource readiness. Readiness observations bind expected project and authorization revisions; activation CAS rechecks them, the receipt initiator’s current operation authority and desired state. Concurrent suspension, denial or upgrade fences late activation.

Each receipt records operation (create, enable, retry_provisioning or suspend) and its initiating principal. Initial creation rechecks creation authority; enable/retry checks that operation initiator’s lifecycle authority, independently of the original creator. Revocation before activation fences that operation.

Provisioning failure preserves receipts and owned resource inventory for reconciliation. Retry and enable require current authorization and revision checks; enable re-enters provisioning and performs all readiness checks. They never reseed bootstrap grants or automatically resume tasks. A policy upgrade fences stale bindings until reconciled. Namespace removal, project deletion and transferring projects between tenants are outside this initial API. Orphan cleanup requires proven ownership and no unresolved work; no automatic deletion on a failed receipt.

Namespaces supplement workload confinement, network policy, workload identity, credential mediation, filesystem limits and process isolation. They do not protect against a compromised shared node or control plane; higher-assurance tenants require separately qualified infrastructure. A namespace is not an agent identity.

## Data, retrieval and revocation

Require tenant and application project on every project-owned object or its immutable Binding: commands, workflows, approvals, effects, model requests, observations, artifacts, memory, checkpoints, cache and recovery. Tenant identity/federation records remain tenant-scoped. No default project or compatibility path exists. Resource-ID routes load stored ownership before authorization. Create/list routes require explicit project context, independently cross-checked with request body/path/session where present.

Within each database use composite `(tenant_id, application_project_id, id)` ownership and foreign keys. Use non-owner/no-BYPASSRLS application roles, FORCE RLS where appropriate, and transaction-local tenant/project context that is reset and reapplied for pooled connections/retries. Cross-database references have no fictional SQL foreign key: validate signed domain receipts plus current lineage authorization at the owning facade. DomainPublicationCut stays a tenant/domain committed prefix; referenced records and traversal remain project-filtered. Missing context denies project operations even for service jobs; tenant governance uses separately typed queries.

Reauthorize before search candidate generation and graph traversal, before delivery/publication, on each history/page/cursor, and after async work. Include project in uniqueness/idempotency indexes, cache keys, cursor seals, object-storage ownership metadata and background jobs. Unknown IDs and wrong-scope IDs return the same non-disclosing result. Project authorization revision and tenant revision are independent fences. Removed grants, suspension and connection retirement produce durable denial records; restores replay the complete tail before serving affected data. Unresolved effects and reservations remain held through reconciliation.

No cross-project knowledge, memory, artifact or case sharing is included. Project-owned credentials remain exclusive. The explicit model-only exception is a tenant-owned connection with a current same-tenant project/environment grant; its raw key is never shared with project consumers. Explicit shared-object access stays inside the owning project. Administrative metadata access cannot traverse into content. Tenant aggregate quotas cap the sum across projects; global, tenant, project and task admission/budgets all apply. Project creation cannot multiply allowance.

## User and channel experience

The portal selects tenant and project explicitly and displays context on creation, lists and permissions. A resource route resolves its stored owner and checks access; switching a selector cannot move a resource. Users awaiting assignment see only their status. Project administrators see only project-owned groups and a read-only catalog of assignable project roles. Tenant governance has separate screens and permission projections.

Slack installations remain tenant-bound. Approved channel-to-project mappings are reviewed configuration; case threads retain their immutable project. Direct messages require an authenticated, explicit project choice before admitting work. A channel mapping, email address or cloud project name never grants access. Suspension immediately fences new dispatch/publication; independently authorized containment and reconciliation continue. Login and re-enablement never resume tasks automatically.

## Qualification and delivery

W-01 establishes identities, scopes, API/schema/RLS foundations, provider profiles and namespace ownership. W-02 delivers durable creation/provisioning and project-bound intake. W-03 isolates knowledge. W-04 qualifies ready project execution namespaces, task confinement and observation history before SandboxAgent use. W-05 isolates memory. W-06 completes administrative UX and controlled effects; W-07 qualifies caches; W-08 proves restoration, aggregate isolation and production support.

TEN-01–TEN-09, OIDC-01–OIDC-05 and HIST-01–HIST-03 retain not-run status. Run two tenants with two projects each, real PostgreSQL/RLS and pools, scoped graph/search/cache/history, concurrent bootstrap/revocation/suspension, namespace collision/policy drift, and independent restore. Synthetic fixtures establish contract consistency only. No application package is marked started or complete by this document.

## Lifecycle and administration integration

Suspension commits the project fence, authorization revision, denial journal and audit/outbox before returning the durable receipt. ProjectProvisioningReceipt records operation=suspend and terminal state=suspended; it never schedules readiness activation. Failed or stale commands return failed/fenced outcomes without falsely reporting suspension. The receipt polling route covers creation, enable, retry and suspension consistently.

A suspended project still permits explicitly authorized lifecycle, membership administration and sanitized status/audit metadata operations. Project content, configuration probing, models, tools and effects remain fenced. Tenant/user suspension and current grant removal still override administrative access. Re-enable uses the current operation initiator, not the original creator, and waits for all readiness checks before becoming active.

Project administrators discover assignment candidates through the project access/member-candidates route: a required bounded search string, at most twenty enabled same-tenant users eligible for membership, and only internal user ID plus display name. It exposes no email, provider linkage, tenant role or foreign-tenant identity. Looking up a user grants nothing; membership creation rechecks group ownership, candidate eligibility, revisions and current project administration. This permits onboarding an awaiting-assignment teammate without tenant-administrator privileges.

## Finite aggregate capacity and budget allocation

TenantBudgetPolicy is reviewed signed configuration, referenced by the compiled ProjectExecutionPolicy. GlobalBudgetCapacityPolicy supplies the seven finite global ceilings as private signed configuration selected by ProjectExecutionPolicy.global_budget_policy_digest. Its authority/window claims and independent revision do not establish uniqueness or current allocation; both policies must join deployment/window and each selected tenant limit must fit its global ceiling. A new window never resets held or unknown physical occupancy. Each tenant/window has exactly one finite allocation per dimension (tokens, tool calls, model calls, cost in USD microunits, execution CPU millicores, memory bytes and pods). Global allocation authority in application_db reserves tenant ceilings without exceeding the global ceiling. Each tenant ceiling is partitioned into disjoint application_db, knowledge_db and memory_db allocations whose sum cannot exceed it. Execution namespace resource allocations belong only to application_db. Unknown or missing limits fail admission; no domain receives a copy of the full tenant allowance.

Every global, tenant and domain model-call quantity is an explicit exact integer
from zero through 9007199254740991. Zero denies positive admission. Missing or
duplicate dimensions, booleans, fractional values and overflow refuse; model calls
never alias tool calls or model steps. The pure policy compiler and supplied-state
projection include this dimension in conservation and full-content digests. They
grant no current capacity or spending. Existing Domain persistence and deployment
accounting require a separately composed forward migration and inventory update;
historical receipts cannot initialize the new dimension.

Each domain atomically locks its tenant aggregate, project aggregate and case/job ledger, checks settled spend + held reservations + proposed reservation against every applicable ceiling, and commits reservation with its dispatch outbox. Concurrent projects share that domain's same tenant row. A reservation is charged to exactly one owning domain; cross-domain jobs obtain a distinct reservation from the receiving domain before dispatch. Parent task/delegation budgets remain additional caps. Missing or ambiguous usage stays held, including failed provisioning and uncertain external effects. Namespace quota sums remain inside the application domain's tenant resource ceiling.

Policy publication imports an exact signed, revisioned allocation into each domain. A revision cannot reset spend, duplicate an allocation or reinterpret outstanding reservations. Transfer first fences donor admission, reconciles settled/held/unknown amounts, commits a reduction with a durable acknowledgment, then permits a unique recipient increase; timeout retains unavailable capacity. The application policy owner records each transfer and acknowledgments, and rejects an indeterminate balance. No distributed database transaction or new budget service is introduced. Restore replays the allocation/revocation tail and fences old revisions before admission. Window transitions preserve the accounting identity and reconciliation of prior reservations; a policy edit is never a new window.

Provisioning, active, suspended and provisioning_failed projects all consume the project-count quota. There is no deletion API in this edition, so retry, suspension and enablement never release a project slot, namespace reservation or spending allowance. Project creation consumes the shared quota and never replenishes domain allocations. Unresolved resource ownership retains its reservation until verified reconciliation.

## Distributed Run and extension alignment

Runs, task groups, repository integration records, hosted installation metadata and artifacts are tenant/project scoped. Foundations are tenant definitions; effective bindings and credentials are project-local. Foundation administration exposes rollout counts without project content access.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## IAM hierarchy alignment

Edition 1.29 [IAM](identity-and-access-management.md) makes the resource hierarchy explicit while retaining positive project grants, flat groups and independent role scope. Access administrators can deliberately grant permitted roles, including sensitive/content roles; this audited delegation is distinct from automatic inheritance. Custom-role edits fence every assigned project. Model metadata, revisions, operation receipts and credential bindings obey the same immutable project ownership and denial rules.

## Lightweight workspaces inside projects — edition 1.38

The [workspace hierarchy decision](workspace-tools-and-sandboxes.md#why-retain-a-workspace-inside-a-project)
retains multiple logical workspaces per project for independent files/specifications,
agent assignments and results. Users create/select agents and Start work; a fresh
private workspace can be created automatically. No new namespace, cloud IAM
resource, installation authority, role catalog or independent billing allowance
is created. Workspace membership narrows project/source rights; it cannot share
personal credentials. A general project Run always binds a workspace, even when
its caller omits explicit selection; case-led support can remain workspace-free.
