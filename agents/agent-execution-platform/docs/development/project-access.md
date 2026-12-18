# Local project access administration

This guide describes the local TEN-02 project administration boundary for
[REQ-034](../requirements.md#req-034-tenants-projects-and-execution-isolation)
and [FEAT-034](../design.md#feat-034-tenants-projects-and-execution-isolation).
It builds on [tenant/project isolation](tenancy-isolation.md) and the
[authenticated foundation](foundation.md). The
[tenancy contract](../contracts/behavior/tenancy-and-projects.md) defines wider
obligations; this local scope does not complete the requirement, feature or W-01
milestone. Exact-candidate outcomes belong to validation receipts.

## Bootstrap and current authority

`POST /v1/tenants/{tenant}/projects` requires `tenant.projects.create`. One
transaction creates the project, its owned administrators group, creator
membership, separate `project-administrator` and `user` role assignments,
provisioning receipt, scoped retry identity, audit event and durable outbox entry.
The response is HTTP `202` with an accepted receipt containing both
`bootstrap_assignment_ids`. The project remains `provisioning`; this operation
does not activate a project or provision a cloud namespace.

Matching idempotent retries return the original response without reseeding grants
that were subsequently changed or removed. The retry identity binds tenant,
principal, operation, target and key; a changed body conflicts. Authentication,
current authorization, Origin/CSRF and contract identity checks precede replay.
A previously accepted command does not authorize a caller whose access has since
been revoked. The foundation guide describes the common mutation headers and
24-hour replay retention.

Access administration requires the current project's `project.access.manage`
permission on both reads and mutations. Tenant governance alone does not provide
that permission or project-content access. Administrator and User grants remain
separate; selecting a tenant or project in a URL or session grants no authority.

Mutations admit bounded request bodies before moving the whole synchronous
transaction into the existing thread pool. Tenant authorization writers retain
their required serialization, but a database lock wait no longer blocks unrelated
HTTP processing. A real HTTPS group-update regression holds an existing row
without changing it, observes the blocked product writer and requires an
independent anonymous session refusal before releasing the lock. The update
then commits through the API and independent SQL observes its new name/revision.
That regression and the original 16 project-access cases pass locally; broader
load and deployment qualification remain separate.

## Supported access routes

The implemented routes are registered in
[access/routes.py](../../src/ai_support/access/routes.py). In this table, the
prefix is `/v1/tenants/{tenant}/projects/{project}/access`, where `{tenant}` is
`tenant_id` and `{project}` is `application_project_id`. `{id}` selects an owned
group or role assignment as indicated. The
[domain schemas](../contracts/schemas/domain.schema.json) define strict request
bodies; unknown properties are rejected.

| Method | Suffix | Current behavior |
| --- | --- | --- |
| GET | `/groups` | List groups owned by the selected project. |
| POST | `/groups` | Create an owned group with `name`. |
| POST | `/groups/{id}` | Rename a group with `name` and `expected_revision`. |
| POST | `/groups/{id}/delete` | Delete an owned group with `expected_revision`, subject to the last-administrator guard. |
| GET | `/groups/{id}/members` | List an owned group's memberships. |
| POST | `/groups/{id}/members` | Set membership with `user_id`, Boolean `member` and `expected_revision`. |
| GET | `/role-assignments` | List project-scoped assignments on project-owned groups. |
| POST | `/role-assignments` | Assign `role_id` to `group_id` with an explicit matching project `scope`. |
| POST | `/role-assignments/{id}/revoke` | Revoke an owned assignment with `expected_revision`, subject to the last-administrator guard. |
| GET | `/roles` | List builtin and current-tenant custom roles assignable at project scope. |
| GET | `/member-candidates` | Search a minimal eligible same-tenant user projection using `query` and optional `limit`. |

Group creation/rename and role assignment creation return their records. Group
deletion, membership changes and assignment revocation return an
`AccessMutationReceipt` with resource, resource-revision and authorization-revision
fields. These access mutations return HTTP `200`; they use the foundation's
scoped idempotency and mutation prerequisites. A stale `expected_revision`
conflicts with HTTP `409`. Adding a currently absent membership uses revision
`0`; retained removal fences prevent remove/re-add cycles from reusing an old
membership revision.

Mutation `Location` headers quote each tenant, project and resource identifier as
a separate URI component. The frontend uses that same canonical representation
for requests and exact receipt checks, including Unicode and reserved punctuation;
structural `/members` separators remain unchanged. This prevents a valid command
from committing and then failing while producing its response header. The focused
repair retains two Python and one frontend pre-fix failures; 11 Python and 147
affected frontend checks pass. These checks do not establish database or browser
qualification for unusual identifiers.

The group, member, assignment and role collections use the foundation's bounded
`limit`/`cursor` pagination: default 50, maximum 100. Continuations bind the
principal, tenant, project, collection and current authorization. Membership
continuations also bind the group. An authorization change requires a fresh
traversal; a cursor cannot transfer access to another scope.

## Scope and last-administrator safeguards

Group ownership and role-assignment scope are distinct. These project routes can
mutate only groups owned by the selected project and assignments on those groups
for that same project. Tenant-owned groups and foreign-project groups cannot be
modified through them. Assignment creation requires an exact project scope and
a project-assignable builtin or current-tenant custom role; it cannot assign a tenant role or move a
group into another scope. Foreign resource identifiers do not transfer ownership
when substituted into a URL.

Membership removal, administrator-assignment revocation and group deletion must
leave a usable project administrator. The surviving principal must be active,
have an active identity provider and retain a valid `project-administrator`
assignment for the project. A suspended principal does not count. The mutation
checks this condition within the same transaction, using the tenant's
authorization guard to serialize competing changes. An attempt to remove the
last usable administrator returns HTTP `409` and rolls back its effects. Local
conformance exercises concurrent removals through all three mutation paths.

Successful access changes atomically advance authorization revisions and insert
an audit event and outbox entry; removals also retain a denial-history entry.
Affected active/pending users are reconciled against their remaining explicit
assignments. Outbox insertion failure rolls back the authorization change and
its journals. The local checks establish durable insertion and current-request
revocation behavior, not distributed outbox delivery or asynchronous-worker
revocation enforcement.

## Existing member display

Both project-owned and tenant-owned group membership lists return the current
`display_name` with `tenant_id`, `group_id`, `user_id` and `revision`. The closed
response requires a name of 1 through 512 Unicode characters. Readers join the
principal using both tenant and principal identity. Names are presentation
metadata: duplicate names stay distinct by `user_id`, and a name change does not
change membership revisions or the identity-based pagination order. Membership
commands continue to use the opaque user identity and expected revision.

Suspended members and members with disabled identity providers remain listed and
removable under current access-administration authority. They remain ineligible
for candidate search and addition. Listing neither grants access nor advances
authorization revisions or writes access journals. Invalid stored names are
rejected at response validation; they are never truncated. This projection adds
no email, provider metadata, account state, directory endpoint or membership UI.

The focused `tests/integration/test_membership_display.py` checks use actual
loopback HTTPS and PostgreSQL. They retain the pre-fix 121/512-character candidate
failure, then check exact long-name output, duplicate-name pagination, tenant
collisions, display renames without CAS changes, ineligible-member removal and
read-only authority/journal snapshots. Declared setup grants, disabled states and
invalid-storage inputs are fixture prerequisites, not lifecycle API proof.

## Member candidates and suspended state

`/member-candidates` requires a literal, case-insensitive display-name substring
of 3 through 120 characters. `limit` defaults to 10 and accepts 1 through 20.
The route accepts only these query parameters and returns only `user_id` and
`display_name` (1 through 512 Unicode characters) for eligible users in the caller's tenant. SQL wildcard characters
remain literal characters. The bounded projection is not unrestricted directory
access and exposes no email, provider subject or other identity details.

Eligible candidates have `active` or `awaiting_assignment` access state and an
active identity provider. A pending user has no permissions merely by appearing
in search results. Membership in a group with a valid explicit assignment can
make that user active; an unassigned group alone does not grant permissions.
Foreign-tenant and suspended principals cannot be added through these routes.
Membership administration never re-enables a suspended principal.

For an already suspended project, authorized metadata reads and project access
administration remain available. Model-content routes reject access, and this
does not grant access to unavailable case, Run or workspace surfaces. The local
trial establishes suspended state in fixture setup before exercising the API;
it does not demonstrate a suspension/resumption endpoint or lifecycle controller.
A suspended principal cannot continue administering access with an old session.
Existing [task-permission review and approval behavior](task-permissions.md)
remains unchanged and is covered by the composed regressions.

## Conformance command and evidence

From the Git checkout root, with the development prerequisites in the
[README](../../README.md#local-development) and a working local Docker runtime:

```bash
python3 -B agents/agent-execution-platform/tools/project-access-validation/check.py all
```

The [driver](../../tools/project-access-validation/check.py) snapshots the exact
candidate into a private checkout, uses frozen dependency locks and composes the
complete TEN-01, domain-storage and foundation gates, including backend,
frontend and deployment checks. Its pinned local fixture profile checks runtime
versions and image architecture. This is a local conformance procedure, not a
portable deployment procedure. Workflow workers acquire and verify both declared
local runtime leases before invoking it and release them after verified teardown.

All 16 required cases in the
[project access oracle](../../tests/integration/test_project_access_oracle.py)
must pass, including the three concurrent-removal variants. Missing or skipped
required cases cannot produce a passing result. Coverage includes:

- Atomic creator bootstrap, second-grant rollback and retries without reseeding.
- Owned group/membership/assignment changes and revision replay fences.
- Last-administrator protection under concurrent membership, assignment and
  group removal, including an unusable suspended administrator.
- Current authorization before committed replay, independent owner/role scopes
  and strict mutation prerequisites.
- Pending-user candidate projection, eligibility, actual search bounds and
  explicit assignment activation.
- Suspended-project metadata/administration separated from content access.
- Atomic audit/outbox/denial history, current revocation, outbox-failure rollback
  and real tenant isolation of journals.

These trials use authenticated HTTP and real PostgreSQL with independent stored
state observations. Identity population, selected grants and suspended state
declared by a trial are fixture preconditions, not proof of the corresponding
administration or lifecycle operation. The composed harness owns bounded local
resources and verifies fixture and candidate-snapshot cleanup.

## Qualification limits

Local project administration does not complete wider TEN-01 through TEN-09 or
the broader W-01 milestone. Project lifecycle activation, namespace readiness,
aggregate quotas, distributed revocation/outbox delivery, restore-tail
enforcement and isolation of future execution/data domains need separate proof.
Live external identity providers, Kubernetes/CNPG, durable agent execution, HA
recovery and production qualification remain open. Neither this guide nor a
passing local test replaces those independent obligations.
