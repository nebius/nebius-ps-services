# Custom access roles

Tenant administrators with current `tenant.access.manage` can create, edit and
delete tenant-owned role definitions through the existing access API:

```text
GET  /v1/tenants/{tenant_id}/access/roles
POST /v1/tenants/{tenant_id}/access/roles
POST /v1/tenants/{tenant_id}/access/roles/{id}
POST /v1/tenants/{tenant_id}/access/roles/{id}/delete
```

Create accepts `AccessRoleCreate`; update accepts `AccessRoleUpdate`, including
the exact `expected_revision`; delete accepts `AccessRevisionCommand`. Create
and update return HTTP 200 with `AccessRole`; deletion returns HTTP 200 with
`AccessMutationReceipt`. Commands require the ordinary session, same-origin and
CSRF checks, contract identity and idempotency key. Matching authorized retries
return the original response without repeating effects. A new request for a
deleted role returns 404; its retained tombstone preserves historical replay.

Custom roles use either tenant or project scope. Permissions must be marked
`custom_assignable` in the current permission catalog and match that scope.
The command limit remains 44 unique permissions. Builtin identities and their
reserved administrative permissions cannot be modified or shadowed. Creating a
role does not grant it to the administrator or anyone else.

Both project-owned groups and tenant-owned groups can receive project custom
roles through their respective assignment APIs. A tenant custom role requires a
tenant assignment. An empty role is valid but supplies no effective grant,
project visibility or transition from awaiting assignment to active. Suspended
users stay suspended. Project metadata discovery and reads require `project.view`
or the existing tenant project-management permission, even when another project
permission such as `case.read` is present.

Delete and scope changes return 409 while any assignment references the role.
Explicitly revoke those assignments first. Other edits advance the role revision,
the tenant authorization revision and each affected principal and project revision
exactly once. Permission removal also writes a denial event. Current permission
resolution reads only assigned or requested custom-role IDs under the tenant
guard; it does not maintain a process-local custom-role cache. The case-audience
publisher resolves current role definitions independently in each guarded phase.

Migration 39 adds a tenant-qualified table with forced row security, validated
role records, bounded monotonic revisions and non-resurrecting tombstones. Runtime
privileges permit insertion and updates to mutable columns, with no deletion.
Role events extend the existing append-only tenant journals with null group/user
columns and explicit role metadata. The migration preserves earlier group,
assignment and session-revocation history, retaining exact audit/outbox/denial
parent checks. Definitions, assignment effects, epochs, events and retry receipts
commit or roll back together, including session expiry before commit.

The project and tenant Settings assignment selectors accept current tenant-owned
custom roles. **Settings · Tenant roles** opens `/t/:tenantId/settings/roles`
when the current tenant session has `tenant.access.manage`. It does not depend on
a selected project. Builtin roles are visible but immutable.

The editor pages the current catalog, selects a custom role or creates one, and
requires explicit review of the name, scope, permissions and expected revision.
Its permission choices are generated from the canonical scope-specific
`custom_assignable` catalog; choosing a write permission does not add a read
permission. An empty role grants nothing. Scope changes clear the prior permission
selection and require explicit choices for the new scope. Assigned roles must be
unassigned through the existing membership Settings before scope changes or
deletion. A 409 refusal requires fresh access and another review.

Successful commands require a matching record or deletion receipt and canonical
relative Location. The shell then clears old authority, aborts outstanding reads
and refreshes tenant access, including when an unrelated project command is in
flight. A failed refresh leaves authority unavailable across navigation.

An unconfirmed command pauses new tenant role, membership and assignment changes
within that principal/tenant session. Only operation metadata lives in the session
registry; the request body stays in the mounted editor, never Web Storage. Explicit
retry resends that exact body and key only inside a server-provided live window.
A denied retry cannot prove the original command failed. Page lifecycle changes
invalidate retry permission, including a late response. Navigating away loses the
body but retains uncertainty; reloading the list cannot confirm the command.

Focused local verification uses actual HTTPS and PostgreSQL:

```sh
uv run --locked --no-sync pytest -q \
  tests/integration/test_custom_access_roles.py \
  tests/integration/test_custom_role_migration.py
```

These checks cover local source behavior, not production deployment, distributed
authorization propagation or complete IAM acceptance.
