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
  the existing origin, CSRF and contract checks.

Identity is the exact tenant/provider/issuer/subject binding. Email similarity
does not link accounts or supply permissions. Provider configuration is rechecked
at the callback; a stale or mismatched transaction cannot authorize a session.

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
python3.12 -B agents/agent-execution-platform/tests/fixtures/oidc_login/check.py implementation
```

It runs the four component groups, every inherited foundation/profile gate and
the local runtime oracle in an immutable source snapshot, with owned resource
cleanup and sanitized diagnostics. The `all` mode additionally checks the
documentation. Leaf-only success, case collection and setup success cannot
replace the full check.

The refreshed foundation-driver binding retains the existing locked generator
dependency setup. Actual collection preserved all 669 case identities. The
initial preflight refusal remains in the private validation history; it is not
product-test evidence. The latest full invocation passed the connection,
identity, credential, freshness, profile and cache component gates before
stopping at inherited fixture import-order checks. The two affected wrappers
have been corrected with unchanged non-import AST, formatting-preserved
constants, historical product bytes and case mappings. A full rerun is pending;
component results do not establish complete integration/runtime acceptance.
