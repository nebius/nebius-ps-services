# Candidate-bound federation testing

The existing tenant federation test operation exercises an approved generic OIDC
candidate using its staged client-secret generation. It does not activate a
provider, promote credential metadata, enroll an identity, rotate a session, or
change grants. Unsupported provider profiles fail closed before external work.

The initiating administrator needs current `tenant.federation.manage` and a
current sensitive-authentication proof. A single ASCII idempotency key and an
exact integer revision enter the existing command-receipt owner. Its optional
post-lock validator checks current request authority before every receipt
outcome, including replay, conflict and expiry. New-only discovery runs outside
database guards; admission then rechecks the key and all captured bindings.
Receipt locations quote each tenant and provider path component before storage,
so original replies and replays retain an ASCII URI for Unicode or reserved IDs.

Before any test attempt, journal or receipt is written, the producer validates
the complete authorization URL, including all generated parameters. It retains
the approved endpoint's original bytes, requires ASCII URI serialization, and
permits only absolute HTTPS without
userinfo, fragments, raw control characters, spaces or backslashes, and bounds
the complete value to 32,768 UTF-8 bytes. Endpoint query names are decoded once
with strict UTF-8 and case-sensitive comparison. The reserved names are
`response_type`, `client_id`, `redirect_uri`, `scope`, `state`, `nonce`,
`code_challenge`, `code_challenge_method`, `max_age`, `request`, `request_uri`,
and `response_mode`. Any collision is rejected; unrelated approved query bytes
are preserved. Unicode content must already be percent-encoded in the approved
URI; raw Unicode is rejected before persistence rather than normalized. This
adds no provider hostname allowlist or profile qualification.

The session producer supplies required `tenant_slug` from the same current
tenant row as the tenant identity. Tenant users receive a nonempty slug; the
schema's local-operator branch requires null. The tenant-only implementation
does not claim local-operator runtime support. Sensitive reauthentication uses
that authoritative slug and the session's current `identity_provider_id`, never
the draft provider. The existing sensitive-login callback still returns `/`.

Migration 20 stores one immutable test binding and a provider's current-test
pointer. Test rows have forced tenant RLS, tenant-qualified identity/session and
candidate FKs, and only pending-to-exchanging-to-passed-or-failed transitions.
Start and completion journal records commit atomically with their product state.
Failed tests have no public receipt containing invented verified fields.

The separate secure, host-only test cookie is emitted after commit. Encrypted
recovery material permits an eligible retry by the original session to recover
the same cookie until its original absolute deadline. A currently authorized
same-principal historical retry can return the original receipt after session
rotation, supersession or expiry, but cannot recover browser authority. Callback
responses never set or delete cookies.
Successful test callbacks return only to
`/t/{quoted tenant_id}/settings/identity-providers`; no caller-supplied return
destination is accepted. The shared client tracks `federation-test` uncertainty
at tenant scope, including when no project is selected. Only the separately
implemented UI consumes that state; these shared contracts alone do not prove
the browser workflow.

Callbacks dispatch from authenticated encrypted transaction purpose. They require
the exact current request session, original proof and authority, current candidate,
approved profile, staged credential location/MAC, custody binding, current-test
pointer and deadline. The existing staging custody observer reads that exact
immutable Secret; ordinary login's verified-credential borrow rule is unchanged.
Network operations run outside guards and are followed by full revalidation.
JWT/JWKS checks share the existing login cryptographic verifier.

Any current authorized federation reader can see an eligible tested projection.
The original initiator's current authority still governs eligibility. Projection
resolves that original session before candidate reads and takes no provider or
credential row lock, avoiding an inversion with sensitive session rotation.
It changes no history and exposes only the existing public receipt identity.

## Focused verification

Use the locked Python environment and the repository's local-network test policy:

```sh
uv run pytest tests/unit/test_admission_freshness.py \
  tests/unit/test_federation_testing.py tests/unit/test_federation_test_migration.py
uv run pytest tests/integration/backend/test_federation_testing.py
```

The integration owner uses the existing bounded PostgreSQL and HTTPS API/custody
fixtures. Identity and explicit administrator grants are setup; the product
performs ordinary login, sensitive reauthentication, candidate creation,
credential staging, test admission and callback finalization. Independent SQL
checks verify immutable history, receipts, journals and unchanged authority.
Negative tests explicitly declare their lock, authority and failure injections.

Its fixture-only HTTPX transport maps the approved synthetic issuer to a local
HTTPS listener with the fixture CA. Discovery, token and JWKS requests traverse
TLS and the real product cryptographic validator. This follows HTTPX's documented
[custom transport wrapper interface](https://www.python-httpx.org/advanced/transports/).
It proves neither production DNS destination pinning, real-provider behavior,
Linux profile qualification, Kubernetes RBAC, nor recovery installation.

The custody fixture's federation staging mode is explicit and separate from model
staging. Defaults retain ordinary read-only custody behavior; each staging mode
accepts only its own object-name and data-key pair. Secrets remain in protected
runtime files, and existing fixture cleanup owns processes, containers and files.
