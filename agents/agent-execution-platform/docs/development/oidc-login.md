# Local OIDC login integration

OIDC-01 composes the connection, identity, credential and freshness owners through
the existing API. The implementation is local; full integration/runtime
qualification is pending. An external provider, Kubernetes deployment and
production readiness require separate evidence.

## API and identity binding

- `GET /auth/tenant-connections?tenant=...` returns sanitized active connection
  options without credential locations or material.
- `GET /auth/login` accepts the tenant, exact `connection_id` and `purpose`.
  Supported purposes are `login` and `sensitive_reauthentication`.
- `GET /auth/callback/{connection_id}` consumes the single-use browser transaction
  and checks its tenant, connection, client, callback, state and purpose bindings.
- `POST /auth/logout` revokes the session and clears its sensitive proof after
  the existing origin, CSRF and contract checks, then returns `303` to `/`.

Identity is the exact tenant/provider/issuer/subject binding. Email similarity
does not link accounts or supply permissions. Provider configuration is rechecked
at the callback; a stale or mismatched transaction cannot authorize a session.
Ordinary sessions resolve current grants on each request. A role change does not
rewrite their immutable creation metadata or itself force a new login. Sensitive
transactions and proofs still require the exact current authorization revision.

Login preparation/persistence and callback consumption, predecessor checks and
finalization run complete synchronous database stages through the existing
thread pool. Connections are acquired and released within those stages. Discovery,
credential borrowing, exchange and JWKS IO remain asynchronous outside them.
Final currentness, post-lock freshness, predecessor revocation and successor/proof
insertion retain one atomic transaction.

The [federation draft API](federation-drafts.md) now supports inert reservation and
revision through an explicit `Settings.human_access` approved-profile catalog.
That startup input governs candidate writes; it does not reload live policy or
replace active-connection trust qualification.

## Protected runtime inputs

Application settings require `kubernetes_runtime` and
`recovery_generation_file` in addition to the existing database and session
configuration. The application constructs its credential resolver internally and
loads the recovery generation once at startup. Protected deployment inputs must
be supplied through their existing owners; request parameters cannot replace
the resolver or recovery generation.

The supported profile resolves a verified, unexpired `client_secret` from the
exact declared Secret location and `credential_generation`. Material is kept in
a redacted, nonserializable handle for the exchange and released afterward.
Credential values are not database metadata, seed-file inputs, public connection
options or log fields. Certificate assertions and external-provider activation
remain outside this local implementation.

## Sensitive reauthentication and migration

Sensitive reauthentication requires the current predecessor session and the same
identity. It binds authorization, provider, credential and recovery generations
and validates signed OIDC `auth_time` evidence. A successful callback stores the
new session and sensitive proof and revokes the predecessor in one transaction.
Rejected evidence cannot perform that successful rotation.

Migration v4 remains unchanged. Migration v5 appends nullable private
`authentication_metadata` to session storage. Existing sessions are not
retroactively given creation authority or a fresh sensitive proof; a newly
verified login is required to establish current metadata.

## Validation

From the repository root, the original implementation check is:

```bash
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned/cosign \
python3.12 -B agents/agent-execution-platform/tests/fixtures/oidc_login/check.py implementation
```

Full implementation and `all` checks require the exact local Cosign executable
from [manifest verification](release-manifest-verification.md) and the frontend's
pinned npm version. The inherited driver validates the executable's immutable
digest and copies it into private trial storage before providing that owned copy
to backend tests. Other caller AEP configuration remains excluded. Missing native
signing proof fails acceptance; skipped tests never become a passing gate.

It runs the four component groups, every inherited foundation/profile gate and
the local runtime oracle in an immutable source snapshot, with owned resource
cleanup and sanitized diagnostics. The `all` mode additionally checks the
documentation. Leaf-only success, case collection and setup success cannot
replace the full check.

The refreshed foundation-driver binding retains the existing locked generator
dependency setup and all 669 case identities. Historical producer bytes and
failed attempts remain unchanged. A frozen candidate passes the component and
profile/cache gates, 2,851 backend, 22 frontend and 66 deployment tests, plus all
33 inherited real-network cases. The corrected new-identity runtime cases pass;
the next failure exposed the missing federation reservation route. That product
path is now implemented and has focused HTTP/SQL evidence, with explicit approved
policy supplied as pre-trial platform setup in the runtime fixture. No acceptance
criterion or case identity was removed.

Migration 8 exposed two incomplete identity prerequisites: a current helper with
empty snapshots and a retained sparse historical producer. The historical and
current federation schemas are identical, so that prior setup was already invalid
under its own contract. The positive upgrade now declares complete records before
calling unchanged retained migration/seeding code in an isolated process. The
original sparse producer remains intact and is also tested for atomic rejection.
All original 57 identity cases and two new guards pass; original assertion trees,
case mappings and historical product bytes remain unchanged.

Newer authentication source passes 368 regression cases and four actual HTTPS
lock-wait trials, including independently observed sensitive session rotation.
These checks preserve provider-kind no-effects assertions while allowing normal
coroutine scheduling. They do not substitute for the complete runtime lane,
whose latest frozen candidate includes the newer authentication and federation
source and passes all four components and both inherited profile/cache groups.
The complete local runtime result is recorded below; these focused checks remain
separate from deployment qualification.

A resumed inherited backend check passed 3,208 tests and correctly rejected nine
skipped native signing cases. The driver now supplies a verified private Cosign
copy through the same canonical snapshot path used by prompt-cache acceptance.
Caller environment isolation and every original case identity remain intact.
Focused driver checks pass 16 cases and 104 subtests; the compatibility suite
passes all 43 cases with the pinned native tool. These prerequisite repairs do
not replace the complete frozen login check.

The next frozen candidate passed 3,220 backend tests with no native skips, the
22 frontend foundation tests, 66 deployment tests, all 33 inherited OIDC network
cases and all 51 login runtime cases, including both real transaction-expiry
boundaries. Runtime image cleanup passed. Its final documentation gate rejected
a stale Node executable binding and a package inventory recorded in a different
order from the verifier's canonical path sort. The binding now records the
installed Node 26.14.0 executable and canonical ordering of the same 1,403 package
entries; every package file, checksum and documentation criterion is unchanged.
The final frozen `all` rerun passes all 85 stages: component/profile/cache checks,
3,220 backend tests with no native skips, 22 frontend foundation tests, 66
deployment tests, all 33 inherited network cases, all 51 login cases, Markdown
lint, documentation links/topics, source stability and exact owned cleanup.
Both five-minute expiry cases use real elapsed time. The successful source
snapshot was removed through its owner; earlier failed snapshots and diagnostics
remain retained. This is local fixture acceptance, not federation activation,
browser login or production qualification.
