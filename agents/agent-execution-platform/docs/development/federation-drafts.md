# Federation drafts and credential staging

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
administration or activation. The separately frozen full login lane passes all
82 stages, including 51 login runtime cases; it predates the credential increment
below and does not qualify that increment or an external provider.

## Credential staging and reconciliation

Migration 9 adds a tenant-scoped metadata-only credential journal and a candidate
attempt pointer. For the approved generic OIDC profile with a non-null client ID,
`POST /{id}/credentials` accepts a bounded `client_secret` submission and explicit
future expiry. It does not test or activate the connection. Raw secret material
is transient and never stored in database receipts, audit, outbox or logs.

Authorization and known-key/outstanding-operation checks precede body admission.
A known key or outstanding attempt returns `409` with a metadata reconciliation
`Location`; it never requests a secret replay. Admission pins the original actor,
session, authorization revisions, candidate revision, provider profile and custody
configuration. One committed dispatch transition authorizes one immutable Secret
POST. Ambiguous outcomes never authorize another POST. Network IO occurs outside
database locks; short transactions recheck authority and expiry after lock waits.

`POST /{id}/credentials/{credential_generation}/reconcile` accepts only an
`AccessRevisionCommand` with the current candidate revision. The original ingestion
revision remains a separate fence. Reconciliation observes the exact Secret and
checks recovered bytes against an operation-bound HMAC before binding custody.
A post-dispatch `404` does not prove the writer quiescent and remains uncertain.
Reconciliation of an admitted but undispatched attempt fences its delayed writer.
There is no retry, takeover, automatic recreation or deletion of Secret material.

Current administrators can reconcile an older operation, but cannot replace its
original authority context. Confirmed custody whose original context is stale is
retained as an inactive orphan. Staged credentials remain valid after the original
browser session ends. Candidate edits clear the candidate pointer; metadata reads
never substitute unrelated active credentials. List/detail reads use database
metadata only; detail supplies an unresolved generation's reconciliation location.
Audit/outbox transitions and safe receipts commit atomically with journal state.

```sh
PYTHONPATH=src uv run --locked --no-sync pytest \
  tests/integration/backend/test_federation_credentials.py \
  tests/integration/backend/test_federation_drafts.py \
  tests/unit/test_federation_credential_custody.py
```

Fifty focused HTTPS/PostgreSQL cases and 612 adjacent unit/auth cases pass.
They cover body admission, concurrent dispatch/reconciliation, ambiguous commits,
lost responses, recovered-byte integrity, delayed writers, revocation, expiry,
database isolation and rollback after audit/outbox/receipt failures. Secret custody
uses a local HTTP transport double. Live cluster/provider qualification,
certificates, platform recovery, connection testing and activation remain pending.

## Lost-response recovery and Settings

`GET /{id}/credentials/operations/{operation_key}` looks up the original upload
key for the current tenant, principal and provider under current federation
authority. It returns safe `FederationCredentialMetadata` and the matching
generation's reconciliation `Location`, including terminal or older operations.
The decoded key contains 16–128 ASCII letters, digits, underscores or hyphens.
The lookup performs no Secret IO or writes. `404` means not observed by this
caller; it never proves absence, quiescence or permission to submit again.

Tenant Settings lists and edits existing candidates. It clears secret inputs
before sending and retains only an opaque operation marker if completion is
unknown. Navigating away and back cannot permit another submission. A validated
response or exact original-key lookup correlates that marker; generic detail
metadata cannot. Terminal correlated metadata resolves the marker, then refreshed
detail supplies the current candidate. Older-generation reconciliation results
never replace a newer candidate projection. JSON mutations refuse redirects;
the separate logout request retains its contracted `303` behavior.

Fourteen focused HTTPS/PostgreSQL cases pass for lookup and adjacent recovery,
including committed staging with a lost response and expiry after a lock wait.
The frontend/client scope passes 191 cases and both independent generated closure
checks; type/build/lint checks and review pass. A synthetic API Playwright trial
verifies save, one interrupted upload, navigation, exact-key recovery, cleared
input, keyboard order, a 390px layout and sign-out. This browser trial is distinct
from actual database/custody proof and full accessibility qualification.
