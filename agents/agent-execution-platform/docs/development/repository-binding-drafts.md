# Repository binding drafts

The project-scoped repository routes create (`201`), revise (`200`), list and get
inert `RepositoryBinding` records. Writes require both current
`project.integrations.manage` and `project.credentials.manage`; reads independently
require `project.repositories.read`. A custom role can grant that read permission.
Integration or credential management alone does not imply repository reads.

## Configuration and connection scope

Create accepts exactly `connection_id`, nullable `provider_api_connection_id`,
`repository_resource_id` and `allowed_refs`. The server assigns repository identity,
revision 1, `state: draft` and null configuration-review evidence. The digest covers
only RFC 8785 canonical bytes of those four fields. Revision accepts the same
configuration plus an exact positive `expected_revision`, bounded by `2**53 - 1`.
A successor cannot advance beyond that limit. Input is not trimmed or coerced.

Environment comes from the existing transport connection and remains immutable.
Both connections must be project-owned, reserved and undisconnected in the current
tenant/project/environment. The transport target kind is `git`; an optional
provider connection has kind `provider_api`. Their definition IDs may differ.
Distinct connection rows lock in sorted identity order, followed by a fresh
statement checking disconnect fences. A completed disconnect prevents a new
attachment; existing immutable repository revisions survive it.

Connection proposals can contain unresolved profile, authentication and destination
references. Draft creation does not consult mutable native-profile heads or
allowlists. The repository resource and refs are bounded declarations, not proof
of provider existence, ref validity or source permission. Native profile closure,
credential enrollment, provider qualification, review applicability and activation
remain later checks.

## Atomic history and retries

Application migration 58 creates `repository_revisions` and `repository_heads`.
Scope foreign keys, forced tenant/project RLS and storage guards preserve exact
configuration bytes, digest, connection scope and draft projection. Only a head's
revision is mutable. Revisions advance by one within an immutable environment;
a deferred constraint rejects history without a corresponding committed head.
Runtime SQL cannot update or delete historical revisions or truncate either table.
Fresh-schema postconditions 8 verify the exact source-owned catalogs, including
constraints, trigger constraints, functions, indexes, policies and grants.

The existing Domain transaction checks current session and project authority,
Origin/CSRF, contract identity and strict idempotency before returning a receipt.
Authority is rechecked after lock waits and before commit. Exact authorized retries
return the original receipt before new connection or head checks, including after
connection disconnection. Changed-body retries conflict; expired receipts do not
execute again. A new revision key must win the current head comparison.

History, head, metadata-only audit/outbox and receipt commit together. Failure
rolls back all effects, and repository changes do not alter authorization epochs.
List accepts only limit/cursor, defaults to 50, caps at 100 and bounds response
bytes. Its opaque cursor is bound to current tenant/principal/project/authority.
There is no environment filter or public history endpoint.

## Historical review

The existing native review compiler reads exact repository revisions alongside
native profile revisions. `NativeResourceReviewDeclaration` discriminates the
configuration shape by resource kind. Repository configuration has four fields;
its environment is authenticated stored scope, not an extra Create field.
Identity includes resource kind, so a profile and repository may share an ID.

Compilation preserves the existing current management-grant checks, stable order,
100-entry and 1 MiB limits and unrelated project declarations. The signed reference
verifier and protected project-evidence owner retain those exact historical bytes.
Head advancement and connection disconnection do not rewrite them. A retained
review proves historical approval only, with no current applicability or execution
authority. [Artifact destination drafts](artifact-destination-drafts.md) use this
same compiler with a distinct five-field Create configuration.

## Verification boundary

The private [current repository correspondence reader](repository-review-correspondence.md)
also compares the current repository head and both selected connection roles with
one imported signed review. It uses original custody and current project authority;
historical compilation alone does not establish current correspondence. Its local
runtime qualification is tracked separately from these draft-route checks.

Unit cases cover closed commands, safe scalars, discriminated observations and
signed declaration retention. Local HTTPS/PostgreSQL tests exercise actual product
routes, concurrent retries and revisions, disconnection, authorization expiry,
atomic rollback, RLS and immutable storage. Separate migration and catalog-fault
trials check transactional installation and fail-closed postconditions. Fixture
identity/role setup is distinct from the product workflow under test.

No repository URL or credential is needed for these component checks. The routes
do not fetch source, resolve commits, enroll credentials, verify providers,
activate bindings, grant source access, build or publish. They implement the draft
and historical-review portion of GRA-01; full GRA-01 and SLICE016 qualification
remain open.
