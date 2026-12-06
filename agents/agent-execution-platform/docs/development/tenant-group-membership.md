# Tenant group membership

The tenant discovery and member routes use the access owner:

```text
GET  /v1/tenants/{tenant_id}/access/groups
GET  /v1/tenants/{tenant_id}/access/member-candidates
GET  /v1/tenants/{tenant_id}/access/groups/{id}/members
POST /v1/tenants/{tenant_id}/access/groups/{id}/members
```

All require current `tenant.access.manage`; member routes require a tenant-owned group. The
caller/session tenant must match the path; project-owned and foreign groups are
unavailable. Memberships reference existing principals only. This increment does
not create groups, identities, role assignments, federation or recovery authority.

Group discovery returns `AccessGroupPage`, excludes project-owned groups and
includes the exact owner scope `{kind: "tenant", application_project_id: null}`.
It defaults to 50 rows and accepts limits from 1 through 100. Forward cursors bind
the caller, tenant, current authorization state and the distinct tenant group
collection. A stale cursor requires restarting discovery.

Candidate discovery requires an explicit literal name query of 3 through 120
Unicode characters. Its result limit defaults to 20 and accepts 1 through 20.
The existing project candidate route keeps its independent project permission
and default limit of 10. Both use the same eligible-principal query: active or
awaiting-assignment principals with an active identity provider, ordered by name
and principal ID. Percent and underscore are literal search characters. Duplicate
names retain distinct IDs. The existing `ProjectMemberCandidatePage` contains
only `user_id` and `display_name`; its name does not imply project authority.
No selected project or project permission is needed for tenant discovery.

These bounded reads do not enumerate a complete directory, prove membership
absence, or mutate memberships, authorization epochs or journals. Ineligible
people remain visible in existing membership lists where applicable. Neither
discovery route exposes provider metadata, email, last-login time or account
lifecycle fields. Duplicate and unknown query parameters are rejected. NUL characters are rejected
before candidate queries reach PostgreSQL.

GET returns the existing `AccessMembershipPage`. Its bounded cursor binds the
tenant, caller, group and current authorization state. POST consumes the existing
`AccessMembershipCommand` and returns `AccessMutationReceipt` with HTTP 200.
Use the normal origin, CSRF, contract-identity and idempotency headers. The expected
revision must be an exact safe integer: integral floating-point representations
are rejected before receipt lookup, and the existing strict JSON reader rejects
unsafe numbers before route admission.

An absent membership expects revision zero; removing an absence fails. A retained
revision tombstone makes remove/re-add monotonic. An exact authorized retry returns
the original receipt without repeating the membership, journal or epoch update.
Current session/permission/group checks apply even when replaying an old receipt.

The existing tenant write guard covers the whole transaction. Every accepted
command increments the affected principal revision and tenant authorization
revision once. Explicit project assignments on the changed group also advance
their project epochs in one set-based update. Tenant roles confer no implicit
project-content access. Pending users become active only through a supported
explicit assignment; suspended users remain suspended, including when their
membership is removed. Adding a member requires an eligible principal and active
identity provider.

Removal must leave a usable tenant administrator and a usable administrator in
every affected project, including indirect tenant-group project grants. The
checks use active principals/providers and exact administrator roles under the
same guard. They do not count an unqualified recovery path. No provider or other
network operation occurs inside this membership transaction.

Migration 12 adds `tenant_access_audit`, `tenant_access_outbox`,
`tenant_access_denials` and `tenant_access_membership_revisions`. The first three
are append-only for the runtime role. The tombstone permits only a bounded
single-step revision update. All four use tenant-qualified foreign keys and
forced tenant row security; the existing project journals retain their non-null
project constraints. PostgreSQL documents the independent
[row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) and
[column privilege](https://www.postgresql.org/docs/18/sql-grant.html) controls.

Each command writes one exact public `AccessAuditEvent` with separate bounded
tenant/user/group metadata and one outbox event. Removal also writes a denial
fence identifying that user's tenant and project authority scope. There is no
per-member or per-project journal expansion and no need to reconstruct old grants
from later state. Membership, tombstone, principal state, epochs, journals and
receipt commit or roll back together.

Run the focused HTTP/PostgreSQL checks with the repository's existing dependency
environment and cached pinned fixture image:

```sh
PYTHONPATH=src uv run --locked --no-sync python -B -m pytest -q \
  tests/integration/test_tenant_group_membership.py \
  tests/integration/test_tenant_access_discovery.py \
  tests/integration/test_tenant_access_migration.py \
  tests/integration/test_project_access_oracle.py
```

The tests declare prerequisite groups, provider configuration and administrators
before each trial. Product HTTP performs the tested membership transitions;
independent read-only SQL observes their postconditions. Fault injection tests
declare their database failure or lock before the transaction under test. Local
HTTP/PostgreSQL evidence does not qualify tenant bootstrap, local MFA, federation
activation, provider integrations or whole-IAM deployment.
