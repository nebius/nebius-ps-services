# Identity and access management

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Normative edition 1.29 architecture. [Human access catalog](../human-access.json)
owns permission names, built-in roles and route mappings; [domain schemas](../schemas/domain.schema.json),
[OpenAPI](../openapi.json), [protocols](../protocols.json) and [data model](../data-model.json)
own their interfaces. [Research](../research/iam-rbac-2026-11-07.md) separates
Nebius behavior from application decisions. This package specifies an unimplemented
application: static fixtures are not deployed authorization or live qualification.

## Contents

- [Hierarchy and identities](#hierarchy-and-identities)
- [Groups, roles and delegation](#groups-roles-and-delegation)
- [Permission and role catalog](#permission-and-role-catalog)
- [Authorization flow](#authorization-flow)
- [Administration and credential separation](#administration-and-credential-separation)
- [Project model administration](#project-model-administration)
  - [Initial model-configuration draft boundary](#initial-model-configuration-draft-boundary)
- [Durable revocation and recovery](#durable-revocation-and-recovery)
- [Nebius and workload mapping](#nebius-and-workload-mapping)
- [Experience and operational ownership](#experience-and-operational-ownership)
- [Alternatives and qualification](#alternatives-and-qualification)
- [Platform agent and model permissions — edition 1.30](#platform-agent-and-model-permissions--edition-130)
- [Native engineering permissions — edition 1.34](#native-engineering-permissions--edition-134)
- [Workspace and unattended authorization amendment](#workspace-and-unattended-authorization-amendment)
- [Workspace tool configuration — edition 1.38](#workspace-tool-configuration--edition-138)

## Hierarchy and identities

```mermaid
flowchart TD
    Platform[Platform: deployment trust and independent recovery] --> Tenant[Tenant: identities, governance and aggregate quotas]
    Tenant --> Project[Project: explicit group-role assignments]
    Project --> Resource[Cases, Runs, models, integrations, tools and artifacts]
    Tenant --> TG[Flat tenant groups]
    Project --> PG[Flat project groups]
    TG --> Assignment[Explicit role plus project assignment]
    PG --> Assignment
    Assignment --> Project
```

This is a resource hierarchy, not a role-inheritance tree. Tenant suspension,
mandatory policy and budget ceilings apply to descendants. Positive content
permissions require an explicit assignment to each project, including newly
created projects. Mandatory tenant extensions inherit definitions and requirements,
not credentials, data rights or permission to execute a tool.

Keep application tenant and project IDs independent of Nebius tenant/project IDs.
A project may have reviewed bindings to multiple cloud targets; neither equal names
nor shared infrastructure establish a binding. Creating an application project
creates no cloud IAM entity. Objects retain immutable tenant/project ownership;
resource-ID routes resolve it before authorization and never trust a selector.

| Identity | Authentication | Authorization boundary |
| --- | --- | --- |
| Tenant human | Existing tenant/connection-qualified OIDC and server session | Current groups and scoped assignments; source/object rights remain independent. |
| Platform operator | Separately enrolled local password/MFA and protected recovery | Explicit platform operations; no automatic customer content access. |
| Slack human | Verified Slack mapping to an existing tenant human with fresh identity lease | Same application permissions and explicit project choice as Web. |
| Internal workload | Existing authenticated workload listener/caller contract | Service purpose and current immutable task/project binding; no human-role impersonation. |
| Nebius executor | Eligible SDK federation or native VM identity | Independent cloud group membership and resource permits. |
| Agent persona | Signed role/skill binding, not a human login | Task-limited capabilities enforced by deterministic gateways. |

[Human access](human-access-and-federation.md) continues to own OIDC validation,
JIT pending users, session freshness, pairing, recent authentication and local
recovery. Email, IdP groups/roles, model output and cloud administrator status
never establish an application grant. Login alone grants nothing and never resumes work.

## Groups, roles and delegation

Use separate records for user membership and `AccessRoleAssignment(group, role,
explicit scope)`. Groups are flat and tenant-owned or project-owned. A tenant group
may receive explicit assignments to several projects; a project group may receive
only roles for its own project. Users, groups, custom roles and scopes must have the
same tenant. A tenant role cannot be assigned at project scope or vice versa.

Role permission sets combine additively within the selected scope. No role
inheritance, nested groups, wildcard keys, negative role expressions, arbitrary
policy language or ordinary direct user-role assignments exist. Suspend/deny
fences are mandatory policy checks, not negative roles. Custom roles use only
catalog permissions marked `custom_assignable`, at one declared scope; their
definitions are tenant-owned. Built-ins are immutable product definitions.

Tenant access administrators own tenant users/groups/custom roles and explicit
assignments. Project administrators manage only project-owned groups and allowed
project assignments, not tenant group memberships or role definitions. Assignment
eligibility and administrative delegation authority are checked independently
from the administrator's own content permissions. An access administrator can
intentionally grant an allowed sensitive/content role, including to their own
eligible group; this is explicit audited delegation, not implicit inheritance.
No such grant can override an independent approval or source entitlement rule.

Retain atomic last-administrator protection and separately qualified platform
recovery. Serialize membership, role-definition, assignment and suspension changes
against authorization guards; audit and denial/outbox records commit with the
revision fence. Custom-role edits invalidate every affected assignment scope.
Project creation retains exactly the existing Project Administrator and User
bootstrap assignments once; retry cannot restore a grant removed afterward.

## Permission and role catalog

All keys are exact; brace notation and wildcards are not accepted by the API.
Read and manage are independent grants. Administrators constructing custom roles
must explicitly include any metadata read permissions required by their user flow.

| Permission | Scope | Custom-role eligible |
| --- | --- | --- |
| `platform.tenants.manage` | platform | Reserved built-in |
| `platform.recovery.manage` | platform | Reserved built-in |
| `platform.environment.manage` | platform | Reserved built-in |
| `tenant.access.manage` | tenant | Reserved built-in |
| `tenant.federation.manage` | tenant | Reserved built-in |
| `tenant.agent.manage` | tenant | Yes |
| `tenant.audit.read` | tenant | Yes |
| `chat.use` | project | Yes |
| `task.start` | project | Yes |
| `case.read` | project | Yes |
| `case.contribute` | project | Yes |
| `task.cancel` | project | Yes |
| `approval.decide` | project | Yes |
| `tenant.projects.create` | tenant | Reserved built-in |
| `tenant.projects.manage` | tenant | Reserved built-in |
| `project.access.manage` | project | Reserved built-in |
| `project.lifecycle.manage` | project | Reserved built-in |
| `project.agents.read` | project | Yes |
| `project.agents.manage` | project | Yes |
| `project.models.read` | project | Yes |
| `project.models.manage` | project | Yes |
| `project.integrations.read` | project | Yes |
| `project.integrations.manage` | project | Yes |
| `project.credentials.manage` | project | Yes |
| `project.audit.read` | project | Yes |
| `project.view` | project | Yes |
| `project.tools.install` | project | Yes |
| `project.tools.manage` | project | Yes |
| `tenant.tools.manage` | tenant | Yes |
| `project.runs.read` | project | Yes |
| `project.runs.create` | project | Yes |
| `project.runs.steer` | project | Yes |
| `project.runs.cancel` | project | Yes |
| `project.tools.read` | project | Yes |
| `project.models.use` | project | Yes |
| `tenant.models.manage` | tenant | Yes |
| `tenant.credentials.manage` | tenant | Yes |
| `project.repositories.read` | project | Yes |
| `project.repositories.write` | project | Yes |
| `project.repositories.merge` | project | Yes |
| `project.builds.execute` | project | Yes |
| `project.artifacts.read` | project | Yes |
| `project.artifacts.publish` | project | Yes |
| `project.releases.publish` | project | Yes |

| Built-in role | Scope | Exact permissions |
| --- | --- | --- |
| Platform Administrator | platform | `platform.tenants.manage`, `platform.recovery.manage`, `platform.environment.manage` |
| Tenant Administrator | tenant | `tenant.access.manage`, `tenant.federation.manage`, `tenant.audit.read`, `tenant.projects.create`, `tenant.projects.manage`, `tenant.tools.manage` |
| Agent Administrator | tenant | `tenant.agent.manage` |
| User | project | `chat.use`, `task.start`, `case.read`, `case.contribute`, `task.cancel`, `project.view` |
| Approver | project | `approval.decide`, `project.view` |
| Auditor | tenant | `tenant.audit.read` |
| Project Creator | tenant | `tenant.projects.create` |
| Project Administrator | project | `project.view`, `project.access.manage`, `project.lifecycle.manage`, `project.audit.read`, `project.tools.install`, `project.tools.manage`, `project.tools.read` |
| Project Viewer | project | `project.view`, `case.read`, `project.runs.read` |
| Run Operator | project | `project.view`, `project.runs.read`, `project.runs.create`, `project.runs.steer`, `project.runs.cancel`, `project.agents.read`, `project.models.read`, `project.models.use` |
| Project Agent Administrator | project | `project.view`, `project.agents.read`, `project.agents.manage` |
| Model Administrator | project | `project.view`, `project.models.read`, `project.models.manage` |
| Integration Administrator | project | `project.view`, `project.integrations.read`, `project.integrations.manage` |
| Credential Administrator | project | `project.view`, `project.credentials.manage`, `project.models.read`, `project.integrations.read` |
| Tool Administrator | project | `project.view`, `project.tools.read`, `project.tools.install`, `project.tools.manage` |
| Project Auditor | project | `project.view`, `project.audit.read` |
| Tenant Model Administrator | tenant | `tenant.models.manage` |
| Tenant Credential Administrator | tenant | `tenant.credentials.manage` |

A Project Viewer or User can read only owned or explicitly shared objects for which
source/audience policy permits disclosure. An Approver can view only eligible exact
proposals unless separately granted content access. Auditors see sanitized
administrative/security metadata, never conversations, evidence bodies or credentials.
Run Operator is a standalone Run role: case-linked Run reads additionally need
`case.read`; steering/admission needs `chat.use`, `task.start` and `case.contribute`;
cancellation needs `task.cancel`, all under the corresponding case/object policy.
ASA workload Run creation follows its stored investigation authority and scoped
service grant rather than requiring the human's standalone AEP Run grant. It
retains the initiating user's current lease, Case/source permissions and
`task.start`. Public Run routes cannot bypass that authority or accept
`support_agent` merely because a browser supplies the corresponding JSON.

The [ASA/AEP boundary](asa-aep-api-boundary.md) keeps the User role limited to
support capabilities. Run Operator and Project Agent Administrator remain
separately assignable for AEP; a person explicitly granted both areas may use
both. Ticket creation, ordinary contribution and reopen require their current
ticket permissions without `task.start` merely to persist ticket state. Only
investigation admission exercises execution authority. An ASA service certificate
and ingestion/notification authority cannot replace that grant; autonomous work
requires the separately qualified finite WorkAuthorization path. Neither ASA
registration nor its ordinary investigation grant permits agent authoring.

## Authorization flow

```mermaid
flowchart LR
    Request[Web, Slack or workload request] --> Identity[Authenticate and resolve current principal]
    Identity --> Owner[Resolve immutable tenant/project/object owner]
    Owner --> Grants[Evaluate current scoped group grants]
    Grants --> Boundaries[Object, source, audience and policy checks]
    Boundaries --> Task[Task lease, approvals and budgets when applicable]
    Task --> Commit[Atomic admission and revision fence]
    Commit --> Dispatch[Trusted gateway: current authority and upstream rights]
    Dispatch --> Publish[Reauthorize result delivery]
```

Every missing gate denies. Static OpenAPI permissions are necessary admission
checks; a matching role never replaces dynamic object, field, source, approval or
origin checks. Validate at each request, page/cursor, stream delivery, download,
async dispatch and publication. Return the same non-disclosing result for unknown
and wrong-scope resources. Session projections are UI hints, never bearer authority.

Use existing deterministic identity/policy owners in FastAPI and `application_db`,
with tenant/project composite keys, non-owner/no-BYPASSRLS roles and correctly reset
transaction-local context. The trusted gateway rechecks current authority before
using upstream credentials. Temporal owns progression, not a cached copy of grants.
Redis may accelerate qualified reads but cannot authorize work or resurrect revoked access.

## Administration and credential separation

`IAM-ADMINISTRATION` is the shared protocol for the existing project administration
facade. The server compares the typed candidate with its stored predecessor:

| Changed surface | Required management permission |
| --- | --- |
| Agent RoleBinding, agent settings or agent availability | `project.agents.manage` |
| IntegrationProfile, integration ServiceBinding, integration identity or connection metadata | `project.integrations.manage` |
| Credential ingress, verification, renewal, disconnect, OAuth or enrollment | `project.credentials.manage` |
| Credential-bearing destination, provider identity/scopes or connection rebinding | Corresponding configuration permission **and** `project.credentials.manage` |
| Approved project model settings | `project.models.manage`, with credential authority additionally required for a credential-bearing binding change |
| Hosted upload/test/activation/upgrade | `project.tools.install`; no grant of credential or target authority |
| Hosted disable/remove/revoke/rollback | `project.tools.manage`; rollback still revalidates eligible bindings |

Require the union for all changed categories; unchanged sections require no new
management permission. Unknown fields or unclassifiable operations fail closed.
The client cannot submit a trusted category or permission list. An endpoint's
static `any` admission is not sufficient to authorize a mixed change.

Lists filter rows before pagination; mixed detail requires every relevant read
grant. Probes require current category management plus an approved exact binding,
query/data/cost limits and current credential authority. Operation receipts remain
available only to the originating actor with current originating-operation and
field-level authority; they do not require unrelated case access. Generic receipt
endpoints never expose values or bypass a revoked originating grant.

There is no credential-read permission. Protected custody resolves values only
inside the intended trusted consumer and exact destination. Metadata screens expose
status, owner, generations and safe blockers. A successful key check does not prove
billing ownership, model availability, approval, source rights or production readiness.
Platform infrastructure operators remain part of the infrastructure trust boundary;
application RBAC does not claim isolation from a compromised host/control plane.

## Project model administration

The separate project facade is
`/v1/tenants/{tenant_id}/projects/{application_project_id}/model-configurations`.
`ProjectModelSettings` selects platform-approved provider/model profile IDs,
provider revision, purpose and bounded cost/output/deadline settings. It accepts
no arbitrary URL, service account, raw Secret reference, custom wire protocol,
platform policy or another project's connection. Profiles resolve and pin the
actual destination server-side and must be compatible with purpose and agent roles.

| Operation | Interface and permission |
| --- | --- |
| List/detail | GET collection or `/{id}`; `project.models.read`. |
| Reserve draft | POST collection; `project.models.manage`; returns an inert scoped configuration. |
| Revise | POST `/{id}/revisions`; `project.models.manage`, expected revision; binding-changing fields additionally require credential authority. |
| Stage/rotate credential | POST `/{id}/credentials`; `project.credentials.manage`, exact candidate digest/revision and expected credential generation. |
| Validate/probe | POST `/{id}/validate` or `/probe`; `project.models.manage`; exact approved credential binding, bounded probe and current authorization. |
| Submit review | POST `/{id}/submit-review`; `project.models.manage`; existing independent project configuration review. |
| Activate | POST `/{id}/activate`; `project.models.manage`; current exact validation, probe, review and credential-authorization evidence. |
| Disable availability | POST `/{id}/disable`; `project.models.manage`, exact revision/digest; retain credentials and reconcile admitted work. |
| Disconnect credential | POST `/{id}/disconnect`; `project.credentials.manage`, revision/digest and exact credential generation; revoke this binding before cleanup. |
| Operation status | GET `/operations/{id}`; originating actor and current originating-operation authority. |

Credential bytes go directly to protected Secret custody; metadata-only idempotency
receipts never echo or retain the request payload. A credential receipt binds this
configuration/candidate, immutable destination/provider identity and generation.
A changed provider/profile binding invalidates it; a model administrator cannot
reuse another candidate's credential approval. At activation recheck the credential
authorizer's current grant as well as the model administrator's authority.

Validation, probe, review submission, credential ingress, activation, disable and disconnect return
202 with a durable `ProjectModelOperation` and same-surface status `Location`.
Draft/revision responses describe committed metadata, not deployed settings.
Uncertain secret ingress or billable probe results are reconciled before retry.
No network call occurs under database locks.

A revision preserves the active predecessor. `PROJECT-MODEL-CONFIGURATION` binds
validation/probe/review to the candidate digest, provider profile revision,
credential generation and authorization/recovery revisions. Activation compares
expected candidate and active head, then uses the existing reviewed project-slice
publisher/compiler. The gateway must acknowledge the matching signed deployment
activation before the candidate becomes active. Failures leave the eligible active
predecessor; revocation never falls back to revoked credentials or stale grants.
The platform retains provider/destination trust and shared infrastructure controls.
Native Anthropic support and other unqualified adapters remain separately gated.

### Initial model-configuration draft boundary

The first implementation slice covers only the existing collection/detail reads
and synchronous create/revision writes. An explicit immutable operator approval
map binds exact tenant/project/environment/provider/model/purpose tuples to the
complete startup deployment-profile digest. Missing input makes new writes
unavailable after authorization; malformed input rejects startup. Existing drafts
remain readable under current permissions. The map grants no runtime readiness.

Initially admit the eight agent purposes with a declared Responses or Messages
model profile and nonempty runtime-role eligibility. Require exact provider
revision, a model-kind service binding, declared output/cost/deadline bounds and
an owned same-project connection revision with matching environment/provider.
Tenant connection grants and service/memory/scoring purposes remain later work.
Pin the approved service-binding digest separately from connection metadata;
their actual endpoint/credential relationship still needs credential admission.

The candidate digest binds canonical tenant, project, environment, settings and
server-owned source pins: approval-policy digest, full deployment-profile digest,
connection revision and effective-binding digest. The effective-binding digest
includes connection/credential identity, provider metadata and complete approved
service-binding digest, excluding display name and connection revision. A changed
binding requires credential-management permission on revision. Preserve this
original transition classification and recheck it with current authority before
returning an idempotent receipt, including after later revisions; a save-only
check is insufficient. Reuse the existing transaction and receipt owner.

New candidates remain drafts with unchecked configuration and no candidate
credential generation, while preserving any separate active predecessor.
Capability views remain unavailable with unknown values represented explicitly
as null. A configured ceiling or digest is not evidence of provider support.

## Durable revocation and recovery

Changing a role, group membership, assignment, principal/tenant/project status,
credential binding or provider trust increments the appropriate authorization
revision and commits denial history before acknowledgment. Pending probes,
activation, extension adoption, queued Runs and model/tool dispatch recheck those
revisions. Role-definition changes cannot wait for a user to log in again.

Reauthorize every SSE/page/download and result publication. Do not claim that
revocation retracts downloaded data or stops an already admitted remote effect.
Independent cleanup, cancellation and reconciliation continue with their own
narrow control authority; they cannot resume ordinary investigation.

Restore replays the complete denial tail and rotates recovery generations before
serving affected scopes. Missing denial evidence quarantines them. Rolling back
software or selecting an earlier model configuration never restores revoked grants,
secret generations or consumed approvals. Expired identity requires the existing
explicit resume-authorization workflow; login alone is insufficient.

## Nebius and workload mapping

Nebius uses tenant/project/resource ancestry and group permits. A cloud permit on
a parent covers documented descendant resources; an application tenant role does
not thereby become a project-content grant. Scope each cloud executor through
reviewed service-account → group-membership → access-permit(role, resource)
bindings and inspect effective inherited permits. Service-account placement in a
cloud project alone does not isolate its rights. Resource-level permits are not
available for every resource type. [Groups and scopes](https://docs.nebius.com/iam/authorization/groups/index)

Cloud `viewer` can read data. `security-auditor` provides configuration inspection
with documented limitations; it is not a blanket evidence-access grant.
`mysterybox.payload-viewer` is a separate secret-payload privilege, only relevant
when a qualified integration actually uses SecretStash. Application Auditors remain
metadata-only, and Kubernetes Secrets remain the selected custody backend.
[Nebius roles](https://docs.nebius.com/iam/authorization/roles)

Reuse the [workload identity contract](nebius-workload-identity.md), separating
read/effect/bootstrap/publishing/recovery principals and protecting issuer, subject,
audience, Pod/TokenRequest/exec and metadata access. No cloud token enters an agent
workspace. Cloud tokens cannot authenticate a human or authorize an application
operation; cloud grants never replace exact task/effect approval. Provider revocation
and already-issued-token expiry remain separately qualified behaviors.

## Experience and operational ownership

The portal makes tenant/project scope visible, groups the assignable roles by
purpose, and shows separate governance/project permission projections. Users with
no grants see their own awaiting-assignment status. Tool installers do not see
credential input; Model Administrators see credential status and can request the
Credential Administrator step without receiving its secret values. Separate assignments
may be held by one authorized person; this design does not add a new two-person
approval queue to ordinary installation. Existing independent effect/configuration
review requirements remain in force.

C-02 and C-13 own deterministic access and administration; C-12 owns presentation.
C-20 and effects gateways enforce execution authority; credential owners control
secret staging and lifecycle. Audit actor, effective scope, operation, changed
permission keys, before/after revisions and outcome. Monitor denials, stale revisions,
blocked dispatch and failed activation/recovery without credential or content labels.

## Alternatives and qualification

Broad tenant-wide positive inheritance is simpler but increases current/future
project exposure; it was rejected. Adding role presets without splitting omnibus
permissions cannot separate model/integration/credential duties; it was rejected.
An external authorization engine or identity broker adds a new operational authority
without a demonstrated requirement; retain the existing deterministic owners.

Implement W-01 identities/catalog/schema/RLS foundations, W-02 scoped admission and
receipts, then W-06 administrative/model vertical slices; W-08 retains recovery and
release qualification. IAM-21–IAM-26 cover hierarchy, separation, model lifecycle,
revocation, contract conformance and case-linked Runs. Prove two tenants with two
projects each, custom-role and project-group ceilings, conflicting concurrent edits,
last-admin preservation, forbidden credential redirection, unknown fields, delayed
work, partial publication and complete denial replay. Static fixtures prove contract
consistency only. Real OIDC/RLS/concurrency/browser/provider/cloud trials remain
`not-run`; no service or capability becomes delivered through this document update.

## Platform agent and model permissions — edition 1.30

`project.agents.read/manage` covers configured AgentDefinition metadata and lifecycle.
User and Run Operator additionally have `project.agents.read`, `project.models.read`
and `project.models.use`; they gain no model-setting or credential administration.
Run admission requires `project.runs.create` and `project.models.use`, current access
to the selected definition/configuration and current source/target rights.

Tenant Model Administrator has `tenant.models.manage`; Tenant Credential
Administrator has `tenant.credentials.manage`. These separate roles do not inherit
project content or project-default editing. Tenant Administrator does not acquire
them implicitly. Grant creation/revocation uses model authority; secret ingress and
credential-bearing changes require credential authority independently. The
[platform contract](platform-and-agents.md#model-connections-grants-and-selection)
defines the model-only tenant custody exception and exact project acceptance.

## Native engineering permissions — edition 1.34

The [native delivery contract](git-repositories-and-artifact-registries.md) adds
project.repositories.read/write/merge, project.builds.execute,
project.artifacts.read/publish and project.releases.publish to the signed permission
catalog. Assign them through explicit project group roles; existing administrator
roles do not silently gain publication rights. Integration/credential administration
remains separate. Public disclosure, source/audience checks and current action
approval remain required even when a user holds publish permission. Release assets
require both artifact and release publication grants; native tool dispatch intersects
human authority with the admitted execution-role/task manifest.

## Workspace and unattended authorization amendment

The [workspace amendment](cloud-workspaces-and-automation.md#data-and-interface-contracts) specifies new workspace/specification/delegation/automation permissions, object-level membership and finite WorkAuthorization. These are selected semantic additions, pending the W-01/W-02 catalog/schema/API materialization gate. Existing human-access.json remains the current wire permission vocabulary; no wildcard or implicit grant admits the new capabilities. Tenant administration alone still grants no workspace content or mailbox access.

## Workspace tool configuration — edition 1.38

[Workspace selection/attachment commands](workspace-tools-and-sandboxes.md#semantic-records-and-commands)
propose `project.workspaces.tools.configure` and `project.workspaces.agents.configure`
under the existing project role vocabulary and workspace object checks. These keys
are pending formal registration with schemas/API/role/action fixtures. They grant
no installation, credential administration, agent revision or external-effect
rights. Own/shared workspace access and each execution principal's connection/
source entitlement remain independently required; no workspace role catalog is added.
