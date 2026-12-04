# Inert federation connection drafts

Tenant federation administrators can reserve a callback and revise connection
metadata through the canonical API. A reservation with `client_id: null` remains
inactive and has no credentials. Saving never contacts the provider, creates an
identity or session, grants access, tests a connection or activates login.

## Explicit platform approval

`Settings.human_access` accepts the existing `HumanAccessDeploymentPolicy` from
trusted runtime configuration. Startup validates the complete canonical shape,
checks `permission_catalog_digest` against the installed permission catalog and
builds a detached immutable index of `approved_provider_profiles`. Duplicate
profile IDs reject startup. An absent policy leaves new federation writes
unavailable (`503`); an unknown profile is invalid input (`422`). Existing
connection snapshots never substitute for this approval input.

This increment enforces the permission digest and approved profile catalog for
candidate writes. It does not implement live policy distribution, active-provider
trust fencing, identity lease policy changes or bootstrap-secret lifecycle.
Existing qualified active snapshots retain their authentication owner. Only the
implemented generic OIDC profile is accepted; Entra remains unavailable pending
its separate identity and credential qualification.

## Routes and transaction boundary

All routes are below `/v1/tenants/{tenant_id}/access/identity-providers` and require
current `tenant.federation.manage` authority:

| Method and suffix | Input | Result |
| --- | --- | --- |
| `GET` | Bounded `limit` and `cursor` | `FederationConnectionPage` |
| `GET /{id}` | No query parameters | `FederationConnection` |
| `POST` | `FederationCreate` | `200 FederationConnection` |
| `POST /{id}/draft` | `FederationDraftCommand` | `200 FederationConnection` |

Writes require the shared Origin/CSRF, contract identity and idempotency checks.
Current authorization and approved-profile membership precede receipt replay.
The body is bounded before a worker acquires the database connection. One
transaction owns candidate CAS, immutable history, retry receipt, audit event and
outbox insertion. Stale revisions and conflicting key reuse reject without
partial persistence. Exact admitted retries return the original result.

Creation derives the exact callback from the trusted HTTPS origin and generated
connection ID. It returns `draft`, a null active revision and first-activation
time, and absent credentials at generation zero. Draft edits preserve connection
identity; after first activation the client ID cannot change. Candidate edits
invalidate candidate test evidence while preserving the active login snapshot.
Incomplete reservations remain hidden from public connection selection and
cannot log in or consume credentials.

## Storage and proof

Application migration 8 adds a candidate pointer to the existing identity-provider
row and immutable tenant-scoped `federation_revisions`. The existing connection,
profile, revision, state and credential-location columns remain the active runtime
snapshot. Draft revision changes only the candidate pointer and its append-only
history. Initial insertion captures the supplied first revision for product
creation and protected fixture seeding. Migration captures existing snapshots;
malformed history fails atomically. Reads never invent missing history.

Tenant federation audit/outbox tables use the existing audit event shape and
forced tenant row-level security. Inert changes carry no changed permissions and
do not advance authorization revisions. Failed journal insertion rolls back the
candidate, pointer and receipt. Project authorization journals retain their
separate project/fence semantics. Lists use a byte-bounded server cursor; an
individually oversized stored record fails rather than exceeding the page bound.

```sh
PYTHONPATH=src uv run --locked --no-sync pytest \
  tests/integration/backend/test_federation_drafts.py
```

Thirteen focused cases pass using real HTTPS, disposable PostgreSQL and independent
SQL observations, including policy refusal, current-authority retries, concurrency,
immutability, active-snapshot preservation, scoped isolation, journal rollback and
fresh/populated migration. A combined 221-case run also passes the existing
connection predicates and foundation oracle. Initial approved profiles, active
snapshots and identity grants are declared fixture setup, not proof of their
administration or activation. Full login runtime acceptance, credential staging,
connection testing and activation remain separate obligations.
