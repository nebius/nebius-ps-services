# Local tenancy isolation

This guide describes the local W-01-C9 / TEN-01 boundary for
[REQ-034](../requirements.md#req-034-tenants-projects-and-execution-isolation)
and [FEAT-034](../design.md#feat-034-tenants-projects-and-execution-isolation).
It covers the existing application database, transaction pool and authenticated
API. It does not mark the complete requirement or feature delivered. The
[tenancy contract](../contracts/behavior/tenancy-and-projects.md) defines the wider
obligations; actual candidate outcomes belong to retained validation receipts.

## Local behavior

Project records carry explicit tenant and application-project ownership. Model
connections and provisioning receipts use composite foreign keys to their owning
project. Application project identifiers are distinct from cloud IAM project
identifiers; accepting a project request does not create a cloud resource.

The API uses the application-domain runtime login through `DomainPool`. Local
checks observe that this login is neither a table owner nor a superuser and has
no `BYPASSRLS` privilege. The checked project, model-connection and provisioning
receipt tables enable and force row-level security. For project content, absent
tenant/project context denies access; tenant-only governance context does not
grant model access.

`tenant_transaction` applies transaction-local tenant, principal and optional
project context. Each supplied identifier must be a nonempty string without
NUL characters. Only `None` selects tenant scope. The transaction rejects
invalid inputs before opening a database transaction or savepoint.
A nested transaction cannot change that authority. The local
oracle exercises rollback, retry in a fresh scoped transaction and subsequent
reuse through the transaction pool, including concurrent work in two tenants.
It checks that prior tenant/project settings do not survive reuse. See the
[domain storage guide](domain-storage.md) for credential custody, pool reset
and the limitations of the local pooler profile.

Authenticated requests resolve current authorization and check the requested
tenant/project against the session and stored records. A resource identifier
does not transfer its owner when placed under another project's URL. Wrong-scope
model and receipt identifiers return `404 not_found` in the tested authorized
routes. Cross-tenant project requests are also rejected without mutation effects.
Project creation allocates its own identifier; a caller-supplied
`application_project_id` is rejected.

Tenant governance can enumerate project metadata without inheriting project
content permissions. The local governance trial retains metadata access while
model listing, reads and revisions return `403`; independent database observations
confirm that denied revisions leave model records unchanged. Model access needs
an explicit project permission. Fixture grants do not prove an administration API.

Omit `application_project_id` from `GET /v1/session` for a tenant session.
If supplied, the selector must contain 1 to 512 ASCII letters, digits,
underscores or hyphens. An empty or malformed selector returns `400 invalid_input`.
A valid unknown project still returns `404 not_found` for an authenticated
caller. Neither case changes the selected scope.

## Supported routes in this boundary

The following routes are implemented in [the API](../../src/ai_support/api.py).
The authentication flow, mutation prerequisites and pagination limits are
described in the [foundation guide](foundation.md). Here, `{project}` denotes
the canonical `application_project_id` path parameter; `{tenant}` denotes
`tenant_id`. Selecting context grants no authority.

| Method | Route | Current behavior |
| --- | --- | --- |
| GET | `/v1/session` | Current session and permission projections; accepts optional `application_project_id`. |
| GET | `/v1/tenants/{tenant}/projects` | Authorized project metadata collection. |
| POST | `/v1/tenants/{tenant}/projects` | Atomic project request and durable pending receipt with scoped idempotency. |
| GET | `/v1/tenants/{tenant}/projects/{project}` | Authorized project metadata. |
| GET | `/v1/tenants/{tenant}/projects/{project}/provisioning/{id}` | Scoped receipt for its requester with current project-creation authority. |
| GET | `/v1/tenants/{tenant}/projects/{project}/model-connections` | Project model collection with `project.models.read`. |
| POST | `/v1/tenants/{tenant}/projects/{project}/model-connections` | Inactive model draft with `project.models.manage`. |
| GET | `/v1/tenants/{tenant}/projects/{project}/model-connections/{id}` | Scoped model record with `project.models.read`. |
| POST | `/v1/tenants/{tenant}/projects/{project}/model-connections/{id}/revisions` | Draft revision with `project.models.manage` and an expected revision. |

Project requests remain pending and model connections remain inactive drafts.
These routes do not perform namespace provisioning, project activation, model
activation or agent execution. The canonical OpenAPI contains planned operations
as well; its presence alone does not establish an implemented route.

## Conformance command and evidence

From the Git checkout root, with the development prerequisites described in the
[README](../../README.md#local-development) and a working local Docker runtime:

```bash
python3 agents/agent-execution-platform/tools/tenancy-validation/check.py all
```

The [driver](../../tools/tenancy-validation/check.py) snapshots the exact candidate
into a private checkout, installs frozen dependency locks and retains the full
foundation and domain-storage checks, including backend, frontend and deployment
checks. It requires all eight tests in the
[TEN-01 oracle](../../tests/integration/test_tenancy_oracle.py) to pass; skipped or
missing required tests cannot supply a passing result. The fixture profile is
pinned and checks runtime versions and image architecture; this command is not
a portable or production deployment procedure. Workflow workers acquire and
verify both declared local runtime leases before invoking it and release them
after teardown.

The TEN-01 trials cover:

- The actual non-owner runtime identity and forced RLS on the checked tables.
- Two tenants with two projects each: own-scope positive controls and foreign
  reads, updates, deletes and upserts denied at the SQL boundary.
- Missing project context, concurrent rollback/retry, nested authority rejection
  and connection reuse without retained tenant/project settings.
- Composite foreign keys rejecting a project owned by another tenant.
- Rejection of malformed session selectors and preservation of tenant scope
  when the caller explicitly omits the project.
- Authenticated collections, stored-owner resource routes, rejected foreign or
  forged project requests and an independently observed own-tenant creation.
- Governance metadata access without model-content access or mutation effects.

The positive SQL write control changes draft-head blocker metadata and verifies
its readback and rollback, including absence of the inserted head and revision.
Direct disablement without its immutable fence remains a separate denial control;
tenant ownership alone does not authorize a lifecycle transition.

Synthetic records, identities and role assignments are pre-trial fixtures.
Product migrations, RLS, transaction handling and the observed HTTP operations
remain the behavior under test. Separate read-only database observations check
stored owners and denied effects. Fixture setup is not proof of role-management
or provisioning lifecycle operations. The composed driver owns bounded local
resources and verifies fixture and candidate-snapshot cleanup; generic command
failure is not evidence that an authorization denial worked.

## Pending obligations

This local scope does not establish full TEN-01 coverage across future domains
or complete TEN-02 through TEN-09. Knowledge, memory, retrieval/graph, cache,
history, artifacts, background jobs and distributed Runs need their own scoped
runtime evidence. Project lifecycle activation, suspension and recovery,
namespace ownership/readiness, aggregate quotas, revocation after asynchronous
work and restore-tail enforcement remain separate obligations.

Live identity providers, Kubernetes/CNPG, workload confinement, HA, physical
restore and production qualification are not demonstrated by these local tests.
The broader W-01 milestone and subsequent phases in the
[implementation plan](../implementation-plan.md) remain incomplete. Documentation
and static contracts do not replace exact-candidate runtime acceptance.
