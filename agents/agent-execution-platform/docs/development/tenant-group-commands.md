# Tenant group creation and rename

The existing tenant access owner implements:

```text
POST /v1/tenants/{tenant_id}/access/groups
POST /v1/tenants/{tenant_id}/access/groups/{id}
```

Both require current `tenant.access.manage`, matching session and route tenant,
Origin, CSRF, contract identity and an idempotency key. Creation consumes
`AccessGroupCreate`; rename consumes `AccessGroupUpdate`. Names contain 1–512
Unicode characters, must encode as UTF-8 and cannot contain NUL. Whitespace and
duplicate names are preserved. Rename accepts only an exact safe integer revision
whose successor is safe; integral floating-point values are rejected before
receipt lookup. The strict JSON reader separately rejects malformed Unicode and
unsafe JSON numbers.

Creation assigns the group ID, revision one and a null project owner. Rename
requires current tenant ownership before replay and compares the current group
revision before updating. Neither operation changes membership, role assignments,
principal/project revisions or content access. Tenant catalog authorization
advances once for each successful new command. Exact authorized replay returns
the original group and retry expiry without repeating any transition. Conflicting
keys, stale revisions and lost current authority cannot bypass admission.

Each response is HTTP 200 with an exact `AccessGroup` and tenant group `Location`.
Each tenant/group component is percent-encoded with only ASCII letters, digits,
`-._~` left literal. The group URL identifies the admitted group; no group-detail
GET is added. Use paged group discovery for current state. The existing tenant
membership response uses the same encoding plus `/members`, preventing a Unicode
header failure after a successful transaction. Its membership behavior is unchanged.

The existing tenant guard covers authorization, CAS, group persistence, tenant
epoch, audit, outbox and receipt. An expired session after a lock wait rolls the
transaction back. No external I/O occurs in this transaction. Catalog events use
SQL `user_id=NULL`, explicit JSON `affected_user_id=null`, no changed permissions,
and `authority_scope=tenant_catalog`. Existing membership events retain their
nonnull user and `tenant_and_project_projections` metadata and fencing.

Migration 16 extends the same append-only audit/outbox tables. Complete closed
event/metadata checks use `IS TRUE`, so missing fields and SQL NULL cannot evade a
branch. A nonnullable tenant/event/group foreign key retains catalog parent
identity; the original membership-user foreign key remains. An insertion trigger
requires the outbox record to equal its exact audit record plus metadata.

The migration locks audit then outbox, checks table ownership and RLS flags, and
temporarily removes FORCE only for the migration owner while leaving RLS enabled.
It inspects historical rows across all tenants, rejecting missing parents,
metadata overlap or divergent delivery payloads. It restores FORCE and verifies
the new constraints before recording version 16. The existing outer transaction
rolls back DDL, flags and ledger on failure. Runtime grants, policies, denial
records and membership tombstones remain unchanged. These controls follow
[PostgreSQL constraints](https://www.postgresql.org/docs/18/ddl-constraints.html)
and [row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html).

Run the focused local checks with the locked private environment and the existing
cached PostgreSQL fixture image:

```sh
PYTHONPATH=src uv run --locked --no-sync python -B -m pytest -q \
  tests/integration/test_tenant_group_commands.py \
  tests/integration/test_tenant_catalog_migration.py \
  tests/integration/test_tenant_access_migration.py \
  tests/unit/project_access/test_tenant_location.py
```

The tests keep prerequisite identities/grants, historical corruption and failure
injection separate from product-owned commands. Independent read-only SQL observes
commits, rollback and unchanged grants. Restricted runtime SQL exercises invalid
journal records. Populated pre-16 history covers two tenants, hidden rows, rollback
and repeat migration. This is local HTTPS/PostgreSQL proof, not browser, deployment,
bootstrap, deletion, role administration or whole-IAM qualification.
