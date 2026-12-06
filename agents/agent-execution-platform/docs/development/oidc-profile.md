# Local approved OIDC profiles

This guide describes the implemented OIDC-02 boundary in the
[authenticated foundation](foundation.md). The
[human access and federation contract](../contracts/behavior/human-access-and-federation.md)
defines the wider design. This local implementation validates an already
approved profile and uses it during login; it does not implement provider
onboarding, draft testing or activation. Exact-candidate validation receipts
record outcomes; this guide is not a passing receipt or production qualification.

## Supported profile

The foundation accepts only the exact provider kind `oidc`. Entra, missing and
unknown provider kinds are rejected before issuer requests or credential use.
The [OIDCProfile](../../src/ai_support/oidc_profile.py) constructor and
`from_mapping(value)` both validate the complete
[`OIDCProviderProfile` schema](../contracts/schemas/domain.schema.json).
All twelve fields are required and additional properties are rejected:

| Field | Implemented value or constraint |
| --- | --- |
| `profile_id` | Nonempty string, at most 512 characters. |
| `issuer` | Exact public HTTPS issuer URL, at most 2048 characters, without query or fragment. |
| `authorization_endpoint` | Exact public HTTPS authorization endpoint, at most 2048 characters. |
| `token_endpoint` | Exact public HTTPS token endpoint, at most 2048 characters. |
| `jwks_uri` | Exact public HTTPS signing-key endpoint, at most 2048 characters. |
| `client_auth_method` | `client_secret_basic`. |
| `client_assertion_algorithm` | `null`; no outbound client assertion is supported. |
| `id_token_algorithms` | Exactly `["RS256"]`. |
| `authorization_response_iss_supported` | `true`. |
| `pkce_s256` | `true`. |
| `auth_time_max_age` | `true`. |
| `metadata_digest` | Lowercase 64-character SHA-256 digest of the complete canonical discovery document. |

The schema describes more capabilities than this implementation qualifies.
`private_key_jwt`, `client_secret_post`, outbound assertion algorithms, inbound
PS256/ES256 and distinct-callback protection without an authorization-response
issuer are refused even when schema-valid. Inbound RS256 verification does not
enable outbound RS256 client assertions. IdP signing keys and application client
credentials have separate purposes and rotation lifecycles.

Construction detaches the input, freezes the mapping and algorithm sequence,
and computes `digest` from the complete canonical profile document. Mutating the
original input cannot change the approved object or choose its digest.
Construction performs no DNS, network request, activation or provider test.

## Endpoint and metadata binding

`endpoint(purpose)` accepts only `discovery`, `authorization`, `token` and `jwks`.
Discovery uses `issuer.rstrip("/") + "/.well-known/openid-configuration"`;
the other purposes return their exact approved URL. `require_endpoint(purpose,
url)` compares the full string without normalizing host case, default ports,
paths, escapes or queries. Unknown purposes and URL substitutions fail closed.
URL validation rejects plaintext HTTP, user information, fragments, controls,
invalid hosts and literal nonpublic destinations. Server-side requests also
validate fresh DNS results; syntactic approval alone does not prove reachability.

`verify_metadata(document)` requires an object whose complete canonical digest
matches `metadata_digest`. Issuer, authorization, token and JWKS relationships
must equal the approved strings. Metadata must advertise `code` responses,
`query` response mode, `authorization_code`, `client_secret_basic`, RS256, S256
and Boolean `authorization_response_iss_parameter_supported: true`. If the
optional `claims_supported` catalog is present, it must include `auth_time`.
There is no invented discovery flag for `max_age`; login enforces that behavior.
A matching digest cannot authorize missing or unsupported capabilities.

Both login and callback re-read and verify discovery. Login creates its
browser-bound transaction only after profile and metadata validation. Callback
consumes that single-use transaction, requires the same active provider revision
and exact response `iss`, then verifies discovery before unsealing the client
credential and exchanging the code. Rejected callbacks cannot reuse the
consumed transaction. Endpoint or metadata changes require a newly approved and
retested configuration under the wider federation workflow; this slice supplies
no administration endpoint that performs that workflow.

## Transport and token limits

The [issuer transport](../../src/ai_support/security.py) accepts an approved
profile and purpose, not a caller-selected URL. Discovery and JWKS require GET;
token exchange requires POST and accepts only form data and authentication
options. Caller-supplied redirect, timeout, header or transport controls are
rejected before DNS.

| Boundary | Limit or refusal |
| --- | --- |
| Issuer request | One monotonic 3-second deadline across DNS admission/resolution, connect/TLS, streaming and parsing. |
| Response body | At most 256 KiB (262144 bytes), checked before accumulation; response must be an object and HTTP 200. |
| DNS answer set | 1 through 64 addresses; every address must be public. |
| Resolver concurrency | Four owned worker slots per application; immediate refusal when saturated. |
| Redirects | Refused for discovery, token and JWKS, including injected HTTP clients. |
| ID token | String of at most 32768 characters; only RS256, with an exact valid `kid` and no nonempty `crit`. |
| JWKS document | 1 through 32 object keys, each with a unique nonempty `kid` of at most 512 characters. |

Each server-side request revalidates public destinations and rejects private,
link-local, reserved, multicast, unspecified and IPv4-mapped addresses. The
production transport connects to the first vetted address, retains the original
Host and TLS SNI with certificate verification, disables environment proxies and
does not follow redirects. The browser authorization redirect is a separate
step; it is not a server-side issuer fetch.

[Token verification](../../src/ai_support/auth.py) selects exactly one matching
RSA signing key and checks signature, issuer, client audience, nonce and required
claims. Login requests `max_age=3600`; callback requires integer `auth_time`,
`iat` and `exp`, rejects authentication older than 3600 seconds or more than
60 seconds in the future, and checks the authorized party when required.
Profile acceptance or a cache hit never substitutes for token verification.

HTTPX exposes separate phase timeouts; the application adds the overall
deadline using Python's async deadline API. Cooperative I/O and offloaded DNS
allow the caller to time out. A running resolver thread cannot be killed;
cancellation retains its slot until it finishes, and application shutdown
reports remaining DNS jobs. Noncooperative synchronous work can delay the event
loop; late results are rejected without claiming preemption. See the official
[HTTPX timeout documentation](https://www.python-httpx.org/advanced/timeouts/)
and [Python 3.12 async task documentation](https://docs.python.org/3.12/library/asyncio-task.html).

## Signing-key cache and rotation

Each authentication instance owns one
[JWKSCache](../../src/ai_support/oidc_jwks.py), bound to one asyncio event loop.
Its keyword-only `get(profile_digest, endpoint, kid, fetch)` interface uses the
complete approved profile digest and exact JWKS endpoint as cache identity.
The callback owns transport; the cache itself opens no network connection and
does not qualify signatures or algorithms.

- At most 64 records cover pending fetches, retained documents and negative
  results together. Pending records and unexpired cooldown records cannot be
  evicted. If no safe eviction exists, a new identity is refused.
- Successful documents remain fresh for 300 seconds from fetch completion.
  A known key returns a detached copy without another fetch. At expiry the
  caller must obtain fresh evidence; stale keys are not served.
- Every completed attempt, including a failure, starts a 30-second refresh and
  eviction cooldown. An unknown key during that interval is refused. After
  cooldown it can trigger one refresh; concurrent callers for the same identity
  share that fetch rather than producing an unknown-key request burst.
- Refresh invalidates the previous document before fetching. A failed refresh
  retains a negative cooldown record and cannot fall back to old keys. A missing
  requested key, malformed key set or ambiguous key identity also fails closed.
- Cancelling a waiter does not cancel the shared fetch or release its slot.
  `close()` rejects new lookups, cancels owned fetches and awaits their actual
  completion before clearing records. A callback that defers cancellation can
  delay shutdown. Application lifespan awaits cache closure before closing the
  resolver and database pool.

Routine signing-key rotation can publish a new unique key ID at the same pinned
JWKS endpoint without changing discovery or the approved profile. Requests for
that key can refresh after cooldown, and normal expiry refreshes known keys.
Removal of a previously cached key is not immediate revocation: a still-fresh
cached copy can remain usable until refresh or expiry. Discovery/endpoint changes
are a different operation and must not be smuggled in as key rotation. No client
credential or certificate rotation workflow is implemented here.

## Executable checks and evidence boundaries

From the Git checkout root, using the [development prerequisites](../../README.md#local-development):

```bash
python3 -B agents/agent-execution-platform/tools/oidc-profile-validation/check.py profile
python3 -B agents/agent-execution-platform/tools/oidc-profile-validation/check.py cache
python3 -B agents/agent-execution-platform/tools/oidc-profile-validation/check.py components
AEP_COSIGN_EXECUTABLE=/absolute/path/to/pinned/cosign \
python3 -B agents/agent-execution-platform/tools/oidc-profile-validation/check.py all
```

`profile` and `cache` run their respective mandatory component inventories plus
focused lint, format and type checks. `components` composes both. `all` is the
complete local conformance command: it also runs the inherited foundation,
domain-storage, tenancy and project-access acceptance, frontend and deployment
checks, and all 33 cases in the
[real-network oracle](../../tests/integration/test_oidc_profile_oracle.py).
Component success alone does not establish runtime integration.

The controlled issuer maps accepted hosts to declared case constants before
constructing fixture paths. Authorization codes retain their strict 32-digit
lowercase hexadecimal check and use a bounded integer formatter for filenames
at both issuance and lookup. Offline regression checks cover rejected hosts and
token filenames without starting a server. This reviewed fixture hardening
preserves the original 33 runtime cases and refreshes the inherited OIDC login
source pins, including the reviewed foundation driver fixes for required-test
selection and component environment isolation. Earlier runtime evidence does
not qualify the revised bytes.

The [driver](../../tools/oidc-profile-validation/check.py) snapshots exact tracked
and untracked nonignored candidate files, uses frozen locks and verifies source
stability. Full conformance requires a working local Docker daemon reached by a
Unix socket, the pinned local Linux ARM64 base and fixture images, and the
driver's dependency-download/build prerequisites. It verifies image identity
and architecture and builds a candidate-specific runtime image; this is a
local fixture profile, not a portable deployment recipe. Workflow workers
acquire and verify their declared OIDC, foundation and domain-storage runtime
leases, invoke canonical task acceptance once, and release leases after verified
teardown. They do not separately replay the full command outside that owner.

Runtime cases use real DNS, TCP and TLS with the production resolver and HTTP
path in isolated local containers, plus independent protocol counters and SQL
observations. They cover approved login, public-address pinning and rebinding,
private/reserved destinations, TLS identity, redirects, whole-request deadlines,
body and key-count boundaries, key bursts and rotation, endpoint/metadata drift,
unsupported algorithms/authentication methods and shutdown ordering. Seeded
active providers, test certificates and trust mounts are fixture preconditions;
they do not prove product-owned provider activation or external IdP acceptance.

Missing, skipped or xfailed mandatory cases, unexpected exceptions, prerequisite
failures and unverified teardown cannot produce passing conformance. The driver
retains bounded redacted diagnostics with stage identities, source/lock hashes,
counts and safe source frames. Owned container/network/image and snapshot
cleanup is part of validation; cancellation may require controller-owned cleanup
before resource absence is established.

Live external IdPs, Entra directory semantics, certificate client assertions,
private-provider connectivity, draft/test/activate administration, client-secret
custody and rotation qualification, Kubernetes deployment, HA and production
readiness remain separate obligations. The broader W-01 milestone remains open.
