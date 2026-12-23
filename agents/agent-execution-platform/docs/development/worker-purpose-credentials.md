# Case worker purpose credentials

The credential preparation owner recognizes six profiles. The original five are defined
by the [workload-purpose contract](../contracts/behavior/workflows-and-effects.md#distinct-workload-purposes).
Every enrollment expectation must supply the complete role, audience and operation
triple. Unknown, missing or crossed values reject before preparation.

| Service role | Audience | Operation | Directory below `/run/aep/worker-identity` |
| --- | --- | --- | --- |
| `asa-case-worker` | `asa-case-application` | `commit_initial_create` | `private` |
| `asa-case-worker` | `asa-case-application` | `prepare_case_jira_create` | `private-prepare-case-jira-create` |
| `asa-case-worker` | `effect-control` | `case_jira_create` | `private-case-jira-create` |
| `asa-case-worker` | `asa-case-application` | `commit_case_message` | `private-commit-case-message` |
| `asa-case-worker` | `asa-case-application` | `load_case_commands` | `private-load-case-commands` |
| `asa-case-worker` | `asa-case-application` | `seal_case_generation` | `private-seal-case-generation` |

The current registrar admits initial creation, Case messages, command loading
and generation sealing to the credential observation step. It must reject both
Jira profiles before requesting a CSR. The historical enrollment parser and
transaction-local current reader still accept only initial creation. Neither
parsing a profile nor reaching observation supplies a registration or grants
a Case operation.

## Canonical protocol

The existing enrollment serializer retains all deployment, environment, tenant,
project, build, Pod, release, configuration and recovery pins. Original enrollment
and credential-request/response bytes retain their existing canonical shape.
The five additional credential variants require `credential_purpose` equal to
their exact operation name. They retain the existing `prepare` or `install`
command operation separately. The original exact wire variant has no
`credential_purpose` field; explicitly adding its name is rejected. There is no
arbitrary purpose, caller-selected directory or fallback normalization.

The discriminator participates in request digests, stored preparation and install
records, response echoes and exact replay checks. The enrollment digest includes
the complete profile. Removing or swapping a discriminator cannot replay another
profile's stored request or consume its response. Role, audience and operation
remain enrollment bindings; CSR subjects and certificates carry no invented
purpose extension.

## Pod-local custody

The fixed command selects the directory from the closed profile. Each purpose has
its own protected key, CSR, request, response and installed chain. A shared
`.credential-purposes.lock` serializes the bounded sibling audit and publication;
the existing per-directory lock and atomic no-replacement publication remain.
An available sibling's registration, public key or leaf cannot be reused.
Unknown, corrupted or partial sibling custody fails closed. Expiry does not free
the original registration for another purpose. This is a same-Pod custody check;
it does not establish global registration or fingerprint uniqueness.

Private directories use mode `0700`, regular files use `0600`, and reads reject
symlinks, hard links, wrong owners and changed file identities. Each purpose keeps
the existing 256 KiB custody limit and five-second command deadline. Under the
shared lock, the owner checks a 768 KiB aggregate serialized-byte bound across
retained siblings, selected custody and proposed staging before creating a stage.
The memory volume remains 1 MiB. This admission bound does not reserve filesystem
overhead; write and space failures still refuse and retain uncertain custody. Interrupted
publication remains protected and blocks silent key regeneration or replacement.
Owners must reconcile uncertain commands; closing a transport does not prove that
a remote command stopped.

## Verification boundary

Local installation retains the existing P-256 CSR proof, approved trust digest,
client-chain verification, exact SPKI, Pod and expiry checks. The transport
correspondence check consumes the real verified TLS peer from the unchanged
private transport adapter and compares it with the exact expected installation
receipt. Forwarded certificate or purpose headers supply no evidence. A match
returns no current registration or application authority.

Focused checks exercise actual local keys, signatures, files, subprocesses and
loopback mutual TLS with disposable fixture issuers. Test fixture paths and host
UIDs substitute for the fixed Pod mount and UID; these are not Kubernetes or
production issuer qualifications. Existing original-profile ownership, exec and
registrar consumers remain separate regression checks. No ordinary installed
package, Kubernetes issuer, new-purpose enrollment or complete runtime claim is
made by this source contribution.

The implementation uses the locked cryptography client verifier and the existing
mandatory-client-certificate transport. See the
[cryptography verification API](https://cryptography.io/en/50.0.0/x509/verification/)
and [Python TLS peer certificate API](https://docs.python.org/3.12/library/ssl.html#ssl.SSLSocket.getpeercert).

The separate [service database binding](application-service-database-binding.md)
prepares SQL identities; it does not turn a credential expectation or verified TLS
peer into current authority. The [Case effect contract](../contracts/behavior/workflows-and-effects.md#current-authority-and-sql-ownership)
owns the remaining authenticated readers, fixed service functions and dispatch.

## Historical inputs and current preparation

The original five-profile trial used the M66 registrar cohort. It recorded
685 integration unit cases and 761 unique local worker cases, with the
100-, 104- and 108-file migration checks intact. The current-tip replay and
installed compatibility were outside that evidence.

The [current purpose checks](../../tests/unit/test_worker_purposes.py) stop at
the first CSR request for each admitted profile. They check both Jira denials
without external calls. The separate [record checks](../../tests/unit/test_current_worker_registration_records.py)
cover enrollment, evidence and receipts. Live enrollment and subsequent
authorization require their own evidence.
