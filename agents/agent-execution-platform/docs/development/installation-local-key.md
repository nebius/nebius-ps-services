# Original local binding-key custody

`borrow_original_local_key` is a private prerequisite for original installation
enrollment. It verifies actual release/configuration signatures and repository
review, joins independently protected original authority and target identities,
and observes the existing reserved intent. It cannot initialize or repair state,
create a Secret, perform SQL, authorize enrollment or open authentication.

## Independent key identity

The current `DeploymentProfile` requires `human_access.local_binding_key_ref`,
independent of its removable bootstrap reference. The supported reference uses
`namespace_ref: control` and `consumer_id: local-authentication`. The credential
owner provisions an immutable Opaque Secret with exactly one selected data field
containing 32 random bytes. Values remain in that protected store and transient
memory; neither profiles nor authority metadata contain the value or its digest.

The protected `local-key-authority.json` has exactly `format`
(`aep.original-local-key-authority.v1`), `original_authority_sha256`,
`profile_sha256`, `secret_ref` and `secret_uid`. The first digest identifies
the independently retained original installation authority, and the second binds
the authenticated profile. The original authority owns the approved API origin,
CA and cluster/control Namespace identities. Names cannot substitute for UIDs.
The borrower requires canonical bytes and exact agreement across these inputs.

Bootstrap retirement does not retire this key. Preserve it and its independent
binding through ordinary operation. No routine rotation, replacement, per-recovery
rekey or same-name adoption is supported here. Existing enrollment, session and
failure-budget identities depend on its unchanged bytes and HMAC domain.
Cross-cluster recovery needs a separately selected succession procedure: keeping
key bytes alone does not authorize new Secret or Namespace UIDs.

## Borrowed lifetime and cleanup

The caller supplies one fixed future deadline of at most 420 seconds. Actual
target observations expire sooner; every HMAC use checks their current expiry,
the fixed deadline, cancellation, protected originals and handle lifetime.
The durable reservation has a creation time, not an invented expiry.

The redacted, nonserializable handle exposes scoped `bind(purpose, value)` and
explicit asynchronous `refresh()`. Its HMAC domain remains `aep.local.v1`,
deployment, environment, purpose and value; profile and recovery generation are
not added. Binding performs no network I/O. The handle exports no raw key bytes.

Refresh temporarily disables binding, observes original target identities,
reads the exact immutable Secret UID and single field, compares any previously
borrowed bytes in memory, then repeats target observation before enabling use.
It cannot extend the caller deadline. The owner permits at most 128 target
observations per context. Missing, mutable, deleting, malformed or replaced
objects fail closed. These reads detect drift; they are not an atomic revocation
fence around a later SQL commit or disclosure.

Failure and context exit invalidate material before cleanup. Concrete HTTP and
target cleanup owners remain retained if their cleanup is uncertain. Reservation
observation owns its own witness acquisition and release; key-context cleanup
never closes a witness acquired by another caller. Final local custody and
deadline checks occur after cleanup for successful consumers. An already failing
consumer retains its original exception and cleanup owner after key resources
close; expiry must not replace that pending-cleanup signal. Releasing references
does not prove memory zeroization.

## Integration and evidence limits

The [protected operator lifecycle](installation-local-operators.md) now makes
this custody mandatory for enrollment and its CLI. It refreshes before transactions,
actual factor requests and disclosure, and guards original SQL lineage inside
every transaction. No database lock spans remote I/O or Argon work. Private
`LocalAuthentication` now requires the original runtime and key context too.
It has no raw-key/pool constructor, reads only the fixed runtime credential and
uses a dedicated runtime child. Each transaction checks original schema, anchor
and journal pin under fresh schema postconditions version 3 and refuses mutations
after the [local source seal](installation-mutation-seal.md). The parent retains
the HMAC key and session token; a diagnostic predicate result alone supplies no
authority. Public login integration and whole-system qualification remain open.

Native tests declare custodian key provisioning as fixture setup and leave
reservation issuance, signature/review checks and key GETs to actual product
code. They compare protected bytes only in memory with `--assert=plain` and keep
source and installed-wheel proof separate. Local TLS peers and versioned storage
do not establish live Kubernetes, independent retention, custodian issuance,
runtime authentication, enrollment or recovery qualification.
Signed fixture payloads remain synthetic. The ordinary wheel is the borrower
implementation under test, not evidence of a qualified release payload.

The object continuity rules follow Kubernetes documentation on
[immutable Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)
and [object names and UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/).
