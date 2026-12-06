# Registered lifecycle identity

This prerequisite supplies an application database registry, a local operator
command, verified private TLS peer evidence, and a bounded registered transaction.
It does not mount an identity or activation API. Registration grants neither
Kubernetes Job/Lease ownership nor a database activation fence. The fixture-only
ASGI consumer demonstrates this component; it is not a production activation
workflow or qualification of a production issuer.

## Operator authority

Apply the existing application migration workflow. Migration 15 follows model
credential migration 14. The two registry tables belong to the application owner;
the runtime receives SELECT only. These deployment/environment records are not
tenant records. No runtime credential can register, revoke or assume the owner.

Use `python -m ai_support.deployment_control register` or `revoke`. Both require
`--binding-file`, `--database-file` and `--command-file`; registration additionally
requires `--certificate-file` containing one PEM client leaf. Every input is an
operator-owned regular file with no group/other access, not a symlink. Connection
credentials and certificate values must never be command-line values. Supply the
existing application migration connection through its protected runtime file.
The CLI emits only a bounded nonsecret receipt or a fixed rejection message.

The register JSON has exactly these fields:

```json
{
  "command_id": "register-example-1",
  "registration_id": "registration-example-1",
  "expected_revision": 0,
  "deployment_id": "deployment-example",
  "environment_id": "staging",
  "service_role": "lifecycle-jobs",
  "instance_id": "job-instance-example",
  "expires_at": "2030-01-01T01:00:00Z"
}
```

Choose an actual approved future expiry; the illustrative date grants nothing.
Revoke has exactly `command_id`, `registration_id`, `expected_revision`,
`deployment_id`, and `environment_id`. Its expected revision is a positive exact
integer; the initial registered revision is 1 and the terminal revoked revision
is 2. Identities are 1–128 ASCII characters: an initial letter/digit followed by
letters, digits, `_`, `.`, `:`, or `-`. Times use UTC `YYYY-MM-DDTHH:MM:SSZ`.
Unknown fields, duplicate JSON keys, non-scalar text, floats/booleans as revisions,
commands above 4096 bytes, and certificates above 65536 bytes are rejected.

The parsed leaf must explicitly be non-CA, allow digital signatures, disallow
certificate signing and carry client-auth extended key usage. Validity comes
from that leaf. Registration expires no later than its notAfter and at most
24 hours after current database time. There is no renewal or tombstone deletion.
Rotate by registering a distinct certificate. A DER SHA-256 fingerprint has one
immutable registration/scope/role/instance binding throughout this registry,
including revoked rows. Operator registration is an explicit approval, not
certificate issuance or chain qualification; the listener independently checks
the chain against the selected CA bundle.

Each command identity binds the canonical request digest and original transition
in an atomic immutable receipt. Exact retries return that original receipt even
after expiry or revocation. They do not refresh authority. Changed intent under
the same command identity, stale CAS and identity reassignment fail closed.
No certificate bytes, keys or connection credentials enter database rows.

## Private transport and transaction

`private_config` accepts protected server certificate/key and explicit CA files.
Its Uvicorn **0.54.0** H11 adapter uses the existing parser and obtains the actual
post-handshake peer DER from the SSL transport. Parsing is transient; each
protocol instance wraps its own application reference with immutable minimal
fingerprint/validity evidence. Ordinary caller-created scope values and identity
headers cannot create this evidence. Shared loaded application state is not
modified. This is not the complete standard ASGI TLS extension.

The listener requires client certificates, TLS 1.2 or newer, the explicit trust
bundle, H11 and ASGI3. It disables proxy headers, WebSockets, access logs, TRACE
ASGI logging and plaintext fallback. Requalify the adapter before changing the
locked Uvicorn version. It is a separately configured private listener component,
not a new route on the public application.

`RegisteredLifecycle(pool, deployment_id, environment_id).run(scope, local_sql)`
owns the runtime connection and transaction. `local_sql` is trusted local server
code, never request-supplied SQL or a plugin: it must do bounded SQL only, not
network I/O, role changes or transaction management. A successful TLS handshake
does not itself authorize the callback. The boundary requires current matching
registration on every operation, including every request on a keep-alive socket.

Operator changes and runtime admissions share one deployment/environment
transaction advisory guard. Admission checks registration with fresh
`clock_timestamp()` after waiting and again after local work immediately before
commit. Revocation serializes against admitted transactions. Fixed budgets are
2 seconds for lock waits, 5 seconds for statements and idle transactions, and
10 seconds for total transaction lifetime, backed by a monotonic owner check.
These keep SQL work within the existing database pool's 10-second acquisition
budget. Unsupported PostgreSQL timeout settings fail closed; PostgreSQL 18 is
the existing qualified fixture. No network work follows the final check inside
the transaction. Failures roll back local SQL and operator changes with receipts.

A later activation owner must compose its own server-owned fence in this same
transaction. This identity boundary does not create that fence, import desired
configuration, observe Git/reviews, perform activation or infer external writer
quiescence.

## Verification boundary

Run the focused unit module and, with the existing local fixture prerequisites,
`tests/integration/backend/test_deployment_identity.py`. The latter uses actual
TLS, the restricted PostgreSQL roles and an explicitly synthetic local issuer.
Its isolated ASGI consumer exercises registration, keep-alive revocation,
concurrent identities, permanent fingerprint binding, replay/CAS, expiry after
lock waits, final validity checks, rollback and role denial. It performs no
production activation. Preserve original failed evidence when repairing the
component; a passing local test does not qualify production credentials or
deployment ownership.

The adapter follows the exact [Uvicorn H11 source](https://github.com/Kludex/uvicorn/blob/0.54.0/uvicorn/protocols/http/h11_impl.py)
and [Python SSL contract](https://docs.python.org/3.12/library/ssl.html).
The SQL budgets use [PostgreSQL 18 transaction and statement timeouts](https://www.postgresql.org/docs/18/runtime-config-client.html).
