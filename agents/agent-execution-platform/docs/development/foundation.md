# Authenticated foundation

The first vertical foundation exposes the canonical session, project creation,
project metadata, provisioning receipt and model-connection draft routes.
An accepted project request is pending. No Temporal workflow, model activation,
agent runtime, cloud deployment, Kubernetes readiness or HA result is implied.
The source OpenAPI remains authoritative; the application marks implemented
operations separately in its exported schema.

## Authority and storage

JSON mutation bodies have a 1 MiB limit and a ten-second total receive deadline.
Approval input is fully read and validated before borrowing a database connection
or acquiring transaction locks. Timeout/disconnect returns sanitized invalid input;
external cancellation propagates. Current authority is checked in the subsequent
mutation transaction, including revocation while the body was arriving.

Project creation, access administration, approval decisions and agent/model
draft saves run their complete synchronous transaction in Starlette's existing
bounded thread pool after asynchronous body admission. Each worker acquires and
releases its own connection; no transaction crosses an asynchronous wait.
Database contention therefore does not block unrelated HTTP processing on the
event loop. Required authorization locks still serialize conflicting authority
operations. This is request responsiveness, not throughput qualification.

The API holds only its application-domain runtime credential and one bounded
`DomainPool`. Knowledge and memory have separate runtime pools and credentials;
their credentials are rejected by application settings. Dedicated migration
logins explicitly assume non-login owners to create tenant-qualified tables,
composite project foreign keys, separate migration ledgers and forced RLS.
Transaction-local tenant, principal and project settings fail closed when absent
and cannot change through a nested savepoint. API authority uses current stored
group membership and the canonical role catalog; UI projections grant nothing.

OIDC uses a single-use browser-bound transaction, S256 PKCE, guarded public HTTPS,
configured discovery endpoints and real RS256 verification. Email does not link
identities. Session bearer values are encrypted opaque envelopes, with only a
hash persisted; CSRF is derived and held in browser memory. Verified identity
expiry is never renewed by session activity. Disabled providers and revoked
roles are checked on each protected request, including idempotent replay.

This foundation supports only the exact `oidc` provider kind. Login and callback
both reject Entra, missing and unknown kinds before issuer requests or credential
use. Callback still consumes its browser-bound transaction before rejecting an
unsupported stored provider, preventing replay. This is a fail-closed boundary;
Entra identity semantics remain outside this foundation's supported flow.

Issuer requests share one monotonic three-second deadline across DNS admission,
resolution, connect/TLS and response streaming. Both production and injected
HTTP clients reject redirects and late results, including results that finish
synchronous parsing after the deadline. Responses are capped at 256 KiB before
accumulation; JWKS must contain 1 through 32 object keys before signer selection.
Every request revalidates public addresses. Production connects to a vetted IP
while retaining the original Host and TLS SNI and certificate verification;
environment proxies are disabled.

Each application owns four DNS worker slots with immediate saturation denial.
A cancelled or timed-out caller retains its slot until the underlying resolver
future actually finishes. Application shutdown stops new submissions, cancels
queued work and reports any running jobs without waiting for them. Python cannot
kill a running resolver thread: residual DNS concurrency is bounded, but DNS
thread lifetime and process-exit latency are not. A noncooperative injected
transport can also delay the event loop; its late result is rejected, not claimed
to have been preempted. The three-second caller deadline relies on cooperative
HTTP I/O and offloaded DNS. Controlled test blockers are explicitly released and
their completion checked; cancellation alone is never evidence of quiescence.

Project creation commits project, owned group, creator membership, separate
administrator/User grants, receipt and scoped retry identity atomically.
Canonical JSON digests bind operation, target and body. Matching retries return
the same receipt; changed content conflicts. Model drafts require their own
explicit category permission and never activate provider credentials.

Every implemented mutation declaring the contract identity header, including
logout, checks one lowercase 64-character SHA-256 digest after authentication,
current authorization and required Origin/CSRF checks. Missing, duplicate or
malformed identity returns HTTP 422 `invalid_input`; a valid but stale digest
returns HTTP 409 `contract_mismatch`. The shared problem handler preserves that
code without exposing arbitrary exception details. Identity supplies no access.
Rejection precedes database effects and cookie clearing. Logout does not require
an idempotency key; a current identity follows normal session revocation.

The client sends the identity on logout and mutations. A contract mismatch
invalidates local access and offers an explicit reload action that obtains a
fresh session bootstrap. Safe form text remains in component memory. Reload
never repeats the rejected mutation, invents a retry key or bypasses current
authorization. Existing body cancellation and stale-scope fencing remain active.

The project picker exposes each authorized page while keeping the selected
project available. Shared 401/403 responses clear identity and project displays.
An unconfirmed project creation retains its original request identity and blocks
a new submission. An explicit retry uses the same key and body only while the
server-advertised retry window remains valid; access and page-lifecycle changes
revoke that retry window.

Project and model-connection lists accept one `limit` from 1 through 100
(default 50) and one opaque `cursor` of at most 512 characters. Current
authorization filters the SQL query before bounded retrieval.
No totals or names from hidden projects enter the response. Tenant project
administrators can enumerate project metadata; model categories still require
their explicit project permission.

Continuation envelopes authenticate the tenant, principal, collection, project,
current authorization revisions and resolved grants. Changing those grants
invalidates an old continuation; clients must begin a fresh traversal. Stable
keyset ordering uses the SHA-256 digest of each immutable identifier so even
512-character identifiers fit the cursor contract. Traversal is not a snapshot
across concurrent insertions or deletions. Project pages fetch at most 101
authorized records. Model pages use a server cursor and a 1 MiB response bound,
retaining at most one document beyond the returned page. Neither uses offsets
or process-local cursor storage. The database may scan and sort the authorized candidates; this slice
does not claim indexed large-catalog performance qualification.

## Development and proof

Session resolution evaluates expiry against the database's current clock after
tenant lock waits and before projecting current access. Transaction-start time
does not extend session authority while a request waits for a lock.

Use the root and deployment `uv.lock` files and the frontend npm lock. The
frontend generator owns a separate TypeScript-compatible tool environment;
application TypeScript remains unchanged. The generated runtime subset retains
canonical schema definitions and records exact source digests.

The independent `tools/foundation-validation/check.py all` driver copies the
exact candidate into a private clean checkout and runs the frozen acceptance.
Each Python component uses its own snapshot-local `.venv`; caller environment
and pytest selection overrides do not control its dependency sync or proof.
Deselected required tests fail acceptance. The declared `slow`, `e2e` and
`external` lanes remain excluded from the default lane.
Its PostgreSQL fixture creates only labelled, bounded loopback resources and
protected runtime credential files; it verifies cleanup. The deployment seed
adapter uses a scoped migration login and writes only declared identity
preconditions. It cannot create sessions,
projects, transactions, receipts or retry rows. Test setup and product behavior
remain separate evidence.

The complete domain-storage driver composes that unchanged foundation oracle
with the SQL, PgBouncer and S3 checks described in the
[domain storage guide](domain-storage.md). Its internal-only service network is
reached through credential-free TCP relays with loopback publication. Those
relays provide transport only. S3 negative checks decode the pinned client's
structured `AccessDenied` or exact `PathInsufficientPermission` translation;
an arbitrary command, transport or parsing failure is not authorization proof.

Focused resolver and response-body ownership tests supplement full acceptance.
Contract-identity regressions add real database no-effect observations for
logout and project mutations, security precedence and explicit current-identity
logout. New browser-client and reload UI cases run after the unchanged full
foundation oracle, whose frontend selector remains fixed. These tests establish
local behavior only; this foundation does not implement a live SSE endpoint.
Pagination regressions add real PostgreSQL and authenticated API trials for
mixed project grants, complete traversal, query bounds, foreign/tampered
continuations and current revocations. Their seeded grants and catalog rows are
fixture preconditions, not evidence for administration mutation APIs.
Provider-kind regressions independently exercise login and callback denial,
absence of credential and identity effects, transaction consumption and the
supported generic OIDC flow. Their owner-side configuration changes are declared
fixture setup, not configuration-management qualification.
Issuer resource regressions cover DNS saturation and cancellation, one deadline
across DNS and streaming, slow trickles, exact response and key-count boundaries,
late synchronous results, and injected/production redirect and pinning controls.
Their fake DNS and HTTP peers do not establish live provider qualification.
Real HTTPS lock-wait regressions now observe blocked PostgreSQL writers and
require independent requests to complete before releasing the fixture lock.
The product then performs the original mutation; independent SQL verifies its
result. The focused API suite passes 39 cases covering responsiveness, bounded
bodies, current-authority replay and atomic rollback. Draft and access
responsiveness checks are described in their guides. Existing authentication
runtime acceptance remains separate from these route-level regressions.
All inherited release, provider, CNPG, Kubernetes and full web qualification
obligations remain open until their own declared checks run. The workflow owner
records actual outcomes; this document is not a passing receipt.

## Library contracts checked during implementation

- [Starlette 1.10.0 thread-pool adapter](https://github.com/Kludex/starlette/blob/1.10.0/starlette/concurrency.py)
- [Psycopg transaction contexts](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
- [Psycopg bound query parameters](https://www.psycopg.org/psycopg3/docs/basic/params.html)
- [PostgreSQL 18 binary digests](https://www.postgresql.org/docs/18/functions-binarystring.html)
- [HTTPX transport ownership](https://www.python-httpx.org/advanced/transports/)
- [HTTPX timeout categories](https://www.python-httpx.org/advanced/timeouts/)
- [Python 3.12 async deadlines](https://docs.python.org/3.12/library/asyncio-task.html)
- [Python 3.12 executor shutdown](https://docs.python.org/3.12/library/concurrent.futures.html)
- [PyJWT verification](https://pyjwt.readthedocs.io/en/stable/usage.html)
- [TanStack Query cancellation](https://tanstack.com/query/latest/docs/framework/react/guides/query-cancellation)
- [OpenAPI TypeScript generation](https://openapi-ts.dev/node)
- [Ajv JSON Schema support](https://ajv.js.org/json-schema.html)
