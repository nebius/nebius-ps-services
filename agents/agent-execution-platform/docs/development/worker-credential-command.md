# Pod-local worker credential command

`ai_support.deployment_control.worker_credentials` implements the local half of
the [continuing worker enrollment contract](../contracts/behavior/asa-aep-api-boundary.md).
It prepares a P-256 CSR and installs an approved public certificate chain without
exporting its private key. It has no network, backend Settings or database dependency.
The shared `worker_credential_contract` module owns the closed JSON shapes, fixed
profile constants, finite byte limits and canonical semantic digests used by this
command and the Kubernetes exec transport.

The fixed entry points are:

```text
/opt/aep/venv/bin/python -I -B -m ai_support.deployment_control.worker_credentials prepare
/opt/aep/venv/bin/python -I -B -m ai_support.deployment_control.worker_credentials install
```

One bounded JSON request arrives on stdin; stdout contains only the closed success
response. Failure exits nonzero with a static diagnostic. No command accepts paths,
algorithms, issuer trust bytes, shell commands, key export, reset or renewal. A
five-second process alarm includes waiting for stdin EOF. Request expiry is also
checked against current UTC and the 24-hour ceiling, including immediately before
publication and on replay.

## Fixed custody profile

The future worker image must supply UID/GID 65532 and the executable above. The
selected container alone mounts `aep-worker-identity`, a memory-backed `emptyDir`
with a 1 MiB limit, at `/run/aep/worker-identity`. This module does not create or
qualify that Kubernetes profile. Its private directory is
`/run/aep/worker-identity/private` (0700); all contained files are 0600. The local
`AEP_POD_UID` downward-API value must match the protected request. Authenticated
operator observation independently establishes actual Pod ownership.

The independently approved public issuer bundle is a root-owned regular file at
`/run/aep/worker-trust/issuer.pem`, mounted read-only. The command rejects a symlink,
hard link or group/other-writable trust file and checks its canonical ordered DER
fingerprint digest against the request. The mount must expose a regular file, not
a projected-volume symlink. Neither request content nor command options can replace
this trust source.

An exclusive nonblocking `.lock` serializes local operations. The command retains
these two immutable directories:

| Directory | Files | Meaning |
| --- | --- | --- |
| `prepared` | `key.pem`, `csr.pem`, `request.json`, `response.json` | Original private key, signed CSR, exact intent and original response |
| `installed` | `chain.pem`, `request.json`, `response.json` | Public chain and installation receipt published together |

Prepare binds Pod UID, registration ID, complete enrollment-input digest, issuer
trust digest and expiry. Repeating that exact intent returns the original CSR and
response. Install verifies the current approved chain, leaf purpose and validity,
CSR signature, P-256 public key association, exact intent and expiry. Certificate
fingerprints use DER; chain and trust digests use ordered DER fingerprint arrays,
so harmless PEM whitespace does not change semantic identity. A different leaf or
intent cannot replace a published result.

Publication writes and fsyncs a protected temporary directory, validates mounted
trust, then samples fresh UTC and monotonic time to check request expiry, the full
verified certificate validity interval and the local deadline. The command checks
directory identity, renames the result atomically and fsyncs the parent. Replays
perform the same final trust-then-time checks before returning. The installed certificate and receipt are one result. Unknown or partial
custody fails closed; unfinished `.prepared` or `.installed` directories never
trigger silent key regeneration. A reply lost after completed publication can be
reconciled by an exact retry. There is no automatic repair or cleanup command.
Requests, chains, CSRs, responses and all retained/temporary file bytes are bounded
at 96 KiB, 64 KiB, 16 KiB, 32 KiB and 256 KiB respectively.

## Verification boundary

The focused tests use real P-256 keys, signed CSRs and controlled certificate
chains. They exercise trust and key mismatch, changed intent, expiry, permission
and link refusal, partial publication, lost-reply replay and concurrent-writer
refusal. Subprocess controls invoke the actual CLI and bound missing stdin EOF;
the successful subprocess substitutes host UID and private temporary paths inside
the test process. Those substitutions are not public command options.

These tests establish local component behavior. They do not qualify the packaged
worker image, actual Pod-only memory custody, externally approved issuer, WSS
delivery, registry enrollment, revocation, queue admission, current C10 authority
or Case application. Certificate files alone grant none of those authorities.
The worker's credential-pending startup and chart mounting remain separate owners.
