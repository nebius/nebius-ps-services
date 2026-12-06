# Tenant-owned group role assignments

Current `tenant.access.manage` authorizes four existing tenant access routes:

```text
GET  /v1/tenants/{tenant_id}/access/roles
GET  /v1/tenants/{tenant_id}/access/role-assignments
POST /v1/tenants/{tenant_id}/access/role-assignments
POST /v1/tenants/{tenant_id}/access/role-assignments/{id}/revoke
```

The role catalog exposes the 17 release-defined built-ins assignable to tenants
or projects. Platform roles and custom-role CRUD are excluded. Assignment pages
include tenant-owned groups only. Both lists use the existing bounded, signed
pagination owner, with current authority on every page. A changed authorization
revision invalidates old cursors; restart discovery.

Grant takes `AccessRoleAssignmentCreate`: group ID, role ID and an explicit
`AccessScope`. Tenant scope includes `application_project_id: null`; project scope
names an existing project in the same tenant. Role scope and assignability must
match. A tenant access administrator may explicitly delegate a project role
without already holding that project's content permissions. The assignment does
not override suspension, approval or source-entitlement checks. Project-owned and
foreign groups are unavailable through these routes.

Grant returns HTTP 200 with the full assignment, a server-generated ID and
revision one. Duplicate group/role/scope grants conflict, including null project
scope. Revoke takes a strict integer `expected_revision` with a safe successor;
it returns `AccessMutationReceipt` for the original assignment ID. Both return
component-quoted assignment `Location` and the original idempotency expiry.
The URI identifies the assignment; it does not add a detail GET route.

Writes require current tenant authority, Origin, CSRF, contract identity and
exactly one idempotency key containing 16–128 ASCII letters, digits, underscores
or hyphens. Inputs reject malformed UTF-8, NUL and noncanonical revision values.
An exact authorized retry returns its original receipt. Revoke checks its live
assignment only during first execution, so a committed revoke can replay after
that row is gone. Regrant creates a different assignment ID; replaying an old
receipt cannot revoke or reinstate the new grant.

One exclusive tenant transaction pins the assignment's original group, role,
project-or-null scope and revision before deletion. It reconciles group members
with a database set operation, increments their principal revisions once and
preserves suspension. Revocation checks that an active principal with an active
provider still holds tenant administration and, for a project assignment,
administration of that pinned project. It does not rediscover affected projects
from assignments that remain after deletion.

Each successful new command advances tenant authority once and the selected
project authority once when project-scoped. Other project revisions, memberships
and group revisions remain unchanged. One bounded tenant audit/outbox record binds
the assignment, group, role, exact scope and tenant/project predecessor/successor
revisions. SQL `user_id` and JSON `affected_user_id` are null for these group-wide
commands. A revoke adds one identical assignment-wide denial; a grant adds none.
No unbounded affected-user array is stored in event metadata.

Migration 19 extends the existing tenant audit/outbox/denial tables. Closed SQL
branches distinguish membership, catalog and assignment events, with `IS TRUE`
checks, nonnull parent linkage and exact delivery equality. Existing membership
and catalog behavior remains intact. The checked migration owner locks audit,
outbox and denials in that order, temporarily removes FORCE while keeping RLS
enabled, validates all historical rows, restores FORCE, verifies constraints and
records version 19 in the same outer transaction. Failures roll back DDL, flags
and ledger. Runtime grants, policies and membership tombstones remain unchanged.
See PostgreSQL's [constraints](https://www.postgresql.org/docs/18/ddl-constraints.html)
and [row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html).

Focused local qualification uses the locked private environment and existing
cached PostgreSQL fixture:

```sh
PYTHONPATH=src uv run --locked --no-sync python -B -m pytest -q --assert=plain --tb=short \
  tests/integration/test_tenant_role_assignments.py \
  tests/integration/test_tenant_assignment_migration.py
```

Fixture identities, initial grants, deliberately corrupt history and injected
failures are setup, separate from the product-owned commands. Independent SQL
checks authority, replay, rollback and journal state. Historical tests retain
schema-16 membership/catalog events and denials across multiple tenants.
These checks do not establish browser, distributed delivery, restore replay,
deployment or whole-IAM qualification. Group deletion and custom-role management
remain separate work.
