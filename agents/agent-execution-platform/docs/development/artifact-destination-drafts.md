# Artifact destination drafts

Project artifact-destination routes create (`201`), revise (`200`), list and get
inert `ArtifactDestination` records. Writes require both current
`project.integrations.manage` and `project.credentials.manage`. Reads independently
require `project.artifacts.read`, which a custom project role may grant.
Management permissions do not imply read or publication permissions.

## Configuration and connection scope

Create requires exactly `connection_id`, `repository_resource_id`, `artifact_kind`,
`visibility` and `conflict_control`. There are no defaults. The server assigns
identity, revision 1, immutable environment and draft state. The three references
`conflict_evidence_ref`, `publisher_ownership_evidence_ref` and
`configuration_review_evidence_ref` are null. The digest covers RFC 8785 canonical
bytes of the five Create fields. Revisions submit a complete configuration and an
exact positive `expected_revision`, bounded by `2**53 - 1`; no successor may exceed
that limit. Input is neither trimmed nor coerced.

The connection must be project-owned, reserved and undisconnected within the
current authenticated tenant and project. Its stored environment becomes the
destination environment and cannot change in later revisions.

| Artifact kind | Required connection target kind |
| --- | --- |
| `oci_image` | `oci_registry` |
| `oci_chart` | `oci_registry` |
| `helm_chart` | `helm_repository` |
| `release_asset` | `provider_api` |

A connection row lock and a fresh disconnect-fence check serialize admission with
disconnection. Matching the target kind does not establish any provider capability.
Connection reservations may contain unresolved profile, authentication and
destination metadata. Draft admission does not consult mutable profile heads or
resource allowlists, join a local RepositoryBinding, or require equality with the
connection's declared destination binding. `repository_resource_id` is a declared
provider repository or namespace, not verified provider state.

Visibility must explicitly be `private` or `public`. Conflict control must be
`unqualified`, `server_immutable` or `conditional_create`. These are requested
settings: public intent does not authorize disclosure, and named conflict control
does not prove immutability, publisher ownership or conditional-write support.
Even those stronger requested settings leave all evidence references null.

## Atomic history and retries

Application migration 59 creates `artifact_destination_revisions` and
`artifact_destination_heads`. Forced tenant/project RLS, scope foreign keys and
storage guards protect canonical configuration bytes, connection scope, digest and
draft projection. Only a head's revision can change. A successor increments by one
in its original environment. Deferred constraints reject unheaded revisions.
Runtime SQL cannot update/delete history, change head scope or truncate either table.
Fresh-schema postconditions 9 check exact source-owned catalogs, including trigger
constraints, function bodies, grants, policies, indexes and enabled triggers.

The existing Domain transaction enforces current session/project authority,
Origin/CSRF, contract identity and strict idempotency. It rechecks authority after
lock waits and before commit. Authorized exact retries return historical receipts
before current connection/head admission, including after disconnection. A changed
body conflicts; an expired receipt cannot execute again. New revisions compare the
current head. Revision, head, metadata-only audit/outbox and receipt commit together;
failures roll back all effects. Draft changes do not advance authorization epochs.

List accepts limit/cursor, defaults to 50, caps at 100 and bounds response bytes.
The opaque cursor binds current tenant, principal, project and authority. There is
no environment filter or public revision-history route.

## Historical review

The existing native compiler reads exact immutable destination revisions alongside
native profiles and repository bindings. The closed declaration discriminator
selects `ArtifactDestinationCreate`; the destination environment belongs to stored
scope, not the five-field client configuration. Identities include resource kind,
so different kinds can share the same ID without substitution.

Current management authorization, stable ordering, 100-entry/1 MiB bounds and
unrelated project declarations remain protected. Original signatures and the
existing project review-evidence owner retain exact historical configuration.
Revision advancement or connection disconnection does not rewrite an earlier
review. That review proves historical approval, not current applicability or
publication authority. No separate compiler or approval service is introduced.

The separate private [current correspondence observer](artifact-destination-review-correspondence.md)
joins an exact current destination revision and enabled native profile/reservation
to that protected review and current import on the original database. It uses
current management admission; public list/get still independently require
`project.artifacts.read`. Its bounded unqualified result changes no draft, evidence
or provider state and does not replace publication qualification.

## Verification boundary

Tests exercise all four artifact kinds, closed commands, current permissions,
immutable environment, replay/CAS, disconnect and session-expiry races, rollback,
RLS, canonical storage, fresh migration/catalog checks and mixed historical review.
Identity and role fixtures are separate from product calls; fault injections are
separate negative trials. No provider repository or credentials are needed.

Verify, activate, disable, revoke and publish remain unavailable. This component
performs no provider call, enrollment, source fetch, build, upload, visibility change,
repository creation or deletion. Provider qualification, current applicability,
publication and full GRA-01/SLICE016 acceptance remain separate work.
