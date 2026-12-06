# Native integration profile drafts

The four existing project-scoped native-profile routes store inert declarations:
create (`201`), revise (`200`), list and get. Reads require current
`project.integrations.manage`; both writes additionally require current
`project.credentials.manage`. The revision operation retains its existing ID,
`revise_nativeintegrationprofile`. No route, public schema or generated client
changes at this boundary.

Create assigns a server profile ID and revision 1. Create/revision receipts derive
`state: draft` and null qualification/configuration-review evidence. Current reads
overlay `disabled` after the separate [draft disablement](native-profile-disablement.md)
owner commits its immutable fence; stored configuration history remains unchanged. The
configuration digest is lowercase SHA-256 of RFC 8785 canonical bytes of the
complete ten-field Create configuration. Revision expectations and server result
fields are excluded. Numeric settings and expected revisions are exact integers;
revisions are bounded by `2**53 - 1`, and a successor at that limit is rejected.
Input is never trimmed or coerced. The existing schemas own closed objects,
target variants, unique arrays and bounds; the service also rejects NUL and
unpaired surrogates.

## Connection attachment

A null connection permits unresolved target and authentication-profile references
as unqualified draft intent. The ordinary sequence is to create that draft,
reserve a connection through the existing connection API using its returned
profile ID, and revise the profile to attach the reserved connection.

The stored connection must match tenant, project, environment, target,
authentication-profile ID, destination-binding ID and profile ID. Only a reserved
project-owned connection can attach. SSH-key connections require SSH transport
and host-key fingerprints; the existing schema also restricts SSH transport to
Git with declared host keys. This does not qualify a key, endpoint or adapter.
The service never changes or rebinds a connection. A profile's environment is
immutable across revisions.

## Transactions and reads

Migration 24 creates immutable `native_profile_revisions` and mutable
`native_profile_heads`. Scoped keys, foreign keys and storage guards bind
configuration bytes/digest, public projection, environment, connection ownership
and head identity. Head transitions advance by one; deferred checks reject an
uncommitted revision without its head. Runtime SQL can insert/read revisions and
update only a head's revision. Both tables force tenant/project RLS.

Current session/project authorization, Origin/CSRF, contract identity and the
single ASCII Idempotency-Key are checked before receipt lookup. Exact authorized
replay returns the original response before new CAS or connection checks. A new
key executes the current head CAS; changed-body key reuse conflicts. The existing
receipt expiry and canonical GET location remain in force. Session expiry is
rechecked after receipt/head waits and before transaction commit.

Revision, head, metadata-only audit/outbox and receipt commit together. A failure
rolls back all effects. Authorization epochs do not change. List accepts only
limit/cursor, defaults to 50, caps at 100, and bounds response bytes. Its opaque
cursor is tied to the current tenant/principal/project/authorization scope.
There is no environment filter or history endpoint.

## Verification boundary

Focused unit tests cover declaration and digest semantics, independent connection
joins, strict numeric/string input and expiry after a head wait. Native tests use
the existing owned HTTPS/PostgreSQL fixture for product create/reserve/revise,
history/head/receipt observations, concurrency, rollback, RLS and pagination.
Ordinary login setup is fixture preparation; profile operations must leave
credential custody and provider activity unchanged.

These drafts grant no resource access, capacity or effect authority. There is no
Secret access, enrollment, provider verification, activation, source authorization,
build, publication or execution. Authentication-profile allowlists, adapter
ceilings, repository/resource joins and provider qualification remain later
verification/activation obligations. This is the native-profile draft portion of
W-01/GRA-01, not full GRA-01 or SLICE016 acceptance.
