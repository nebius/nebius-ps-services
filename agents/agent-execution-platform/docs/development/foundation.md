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
If PostgreSQL denies the service permission to insert the required idempotency
receipt, the transaction rolls back and the API returns HTTP 503
(`dependency_unavailable`) without a success location or receipt expiry.
This handling applies only to the receipt insert. Existing authorization,
replay, conflict and expiry checks run first. Before returning a receipt
conflict (409) or expired retry (410), the shared session owner checks the
idle deadline and absolute expiry against database time after the lock wait.
An expired session receives 401 without the original Location or expiry.
Only a successful receipt lookup can enter this error path. Other failures
propagate directly so an aborted transaction receives no extra query.
Use the receipt insert's `RETURNING response` value for the first reply.
An insert that returns no row aborts the transaction with HTTP 503.
The shared response renderer sorts object keys recursively and keeps array
order. This makes the initial reply and replay agree when PostgreSQL changes
key order or represents a negative zero temperature as positive zero.
The request digest still uses the original canonical request.
The M71 refusal trial verifies
unchanged project, membership, assignment, authorization revision, receipt,
audit and outbox state. A separate trial replays a retained M66 receipt
after upgrade. Successful new project creation on M71 remains open.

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

Use the root and deployment `uv.lock` files and the frontend npm lock. The
frontend generator owns a separate TypeScript-compatible tool environment;
application TypeScript remains unchanged. The generated runtime subset retains
canonical schema definitions and records exact source digests. The primary
HTTPS fixture records loaded modules in its private validation directory.
Each additional process creates a private `<config-name>.observations`
directory there for its own module and installed-package records. Reusing
an observation path fails startup. Replicas share the original TLS inputs
and must load the same API module bytes.

The independent `tools/foundation-validation/check.py all` driver copies the
exact candidate into a private clean checkout and runs the frozen acceptance.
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

## Installed foundation component trial

`python tools/foundation-validation/check.py installed-foundation` captures the
current scoped candidate once and builds its application and deployment wheels
before starting any fixture service. It then creates a private consumer outside
the checkout, uses the frozen application lock for dependencies and test tooling,
and installs both wheels without dependency resolution or index lookup. Setup
uses an empty private HOME, explicit public package indexes, disabled UV user
configuration/keyring lookup and disabled pip configuration. Ambient credential
environment variables are excluded. The original HOME is restored only after
installation for existing Docker context and preprepared-image receipts. Deployment
requirements, markers and requested dependency extras must match the actual
installed versions. This action does not select the agent-runtime extra.

The consumer tree contains the original foundation and domain-storage oracle files,
their fixtures, configuration and contract data, including the exact
`docs/contracts/behavior/web-ui.md` input used for the API's UI contract identity.
Neither product source tree is copied. Complete package payloads and resources
must match the retained wheels;
imports, including already-loaded product modules, must resolve to those installed
packages. Checks run before allocation and after the trial. Each API child uses
the same interpreter with isolated mode and independently checks its installed
origins before serving. Missing bindings never fall back to checkout imports.
Ordinary source-mode tests and the existing driver actions retain their behavior.

The original case multiset, assertions and independent SQL, pool and S3 checks
remain the acceptance oracle for this component trial; skipped or missing cases
fail. Product code provisions roles/grants, migrates schemas, constructs pool and
object policies, and performs API admission. Fixture identity prerequisites do
not substitute for these transitions. The issuer remains the existing synthetic
fixture; this is not external identity-provider qualification.

Prepare the pinned PostgreSQL and domain-service images separately. The trial
neither builds nor pulls service images. It reuses the existing exact-resource
cleanup owners. Run native trials with cooperative supervision that allows those
owners to finish cleanup; a short process force-stop wrapper is unsuitable for
these external resources. Keep task-specific supervisors outside repository code.
`ProtocolFixture.close()` independently attempts client and listener cleanup, but
closes Secret custody only after the API child has stopped and its exact process
group is absent. A stop, wait or absence-check failure retains both the child and
custody handles for the existing owner's retry and reports the collected failures.
An elapsed shutdown timeout does not authorize tearing down a live dependency.

The driver prints a private evidence directory retaining wheel hashes, package
inventories, safe stage outcomes, original case identities and API origins.
Temporary build environments, caches, consumer and test tree are removed through
their owner after success or setup-only failure. Native-stage failure retains the
private runtime until independent resource reconciliation; do not delete its
protected files while an owner may still be live. Cancellation forwards to and
joins the test process before returning. UV/PIP/build caches are private; shared
environments are not modified.
Independently verify the recorded service identities are absent after cleanup.
A successful trial proves these installed local component handlers only. It does
not qualify Kubernetes phase handlers, charts, deployment/activation, SDK execution
or the whole W-01-C2/SLICE008 criterion.

The final frozen local trial passes all 50 original cases without skips in
358.119 seconds. Both product wheels build successfully; 30 API-child observations
confirm installed package origins, and preflight/postflight checks agree. The
missing UI contract input was first reproduced, then corrected by copying the
one required Markdown file into the test tree. Earlier failed trials remain
recorded; their suppressed errors are not all attributed to that missing file.

Independent verification confirms absence of the recorded nine containers, two
networks, two volumes, 50 processes, 38 fixture directories and successful runtime
tree. Both memory monitors joined normally. The source temporary directory has
owner-unwind evidence only; four inherited mypy findings remain outside this
repair. The current combined source passes 86 focused harness/driver cases.
The 50-case native result belongs to its frozen candidate, before subsequent
ASA/AEP contract changes, and does not certify that newer combined source.

## Selected bootstrap ownership successor

The foundation chart now renders four Namespaces and all five quotas/policies;
the existing profile control Namespace is reserved for installer ownership.
Its release namespace remains control. The ownership normalizer refuses even
unused explicit foundation grants for that control Namespace, while retaining
its namespaced quota/policy permissions. There is one fourteen-object path.

All 149 focused cases pass, including three retained causal failures against the
predecessor. The ordinary source/sdist/wheel/fresh-consumer smoke verifies twenty
packaged resources and actual fourteen-object Helm rendering. Worker chart,
compilers, dependency locks and quota/policy templates remain unchanged. Preserve
the earlier fifteen-object proof as historical evidence.

The chart does not create the installer lock/ledger. Fixed private coordination
is selected separately; actual bootstrap, foundation application, quota/CNI
enforcement and the rest of W-01-C2 cluster composition remain unqualified.
