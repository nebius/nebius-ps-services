# Current artifact-destination review correspondence

The current source includes the comparator, immutable result and original-owner
observer described here. Focused unit and owner-wiring regressions pass after
integration, including the existing allocation observer. Fresh native and ordinary
installed qualification remain pending; historical trials do not establish them.

The private configuration-database owner checks one inert artifact destination
against its current enabled native profile, reserved connection, original-owned
desired import and protected signed project review. It returns bounded metadata
from one coherent transaction. This observation changes no stored configuration
and grants no enrollment, provider access, qualification or publication authority.

## Exact inputs and admission

`observe_current_artifact_destination_review` takes the genuine Domain and Request,
tenant/project IDs, destination ID, complete canonical artifact Create bytes,
integration-profile ID, native Create bytes and connection-enrollment bytes. It
derives the connection ID from the artifact Create. Callers cannot supply a
database handle, admission callback, detached observation or environment override.

The artifact Create retains exactly `connection_id`, `repository_resource_id`,
`artifact_kind`, `visibility` and `conflict_control`. The stored environment remains
part of resource scope. No defaults, coercion or new client fields are introduced.

| Artifact kind | Required native target kind |
| --- | --- |
| `oci_image` | `oci_registry` |
| `oci_chart` | `oci_registry` |
| `helm_chart` | `helm_repository` |
| `release_asset` | `provider_api` |

The provider repository/namespace ID is distinct from the native destination
binding and the installation configuration repository. This operation does not
join a product RepositoryBinding or infer provider capabilities from a kind match.

Current project visibility and both `project.integrations.manage` and
`project.credentials.manage` are required, with no session-activity refresh.
This exact-input management observer does not add `project.artifacts.read`.
Public destination list/get independently retain that read permission: a
management-only caller may observe this correspondence while public reads deny;
an artifact-reader-only caller cannot invoke the observer. Current session,
principal, scope and authority checks remain in force throughout the operation.

## Pure comparison and stored declarations

`_artifact_destination_review_commands` validates the three canonical commands,
closed schemas and target mapping before database locks. It returns the parsed
artifact configuration and enrollment command without I/O.
`_compare_current_artifact_destination_review` joins the exact stored
`_ArtifactDestinationRevision` and one closed connection-input bundle with the
same original/import/review inputs used by the accepted native comparator.

The bundle contains exactly ten native-specific inputs: enrollment and native
Create bytes; native-profile and connection IDs; native revision; reservation
request bytes and digest; reservation record; identity pins; and captured identity
bytes. Ten shared original/review inputs are supplied separately. The native
comparator runs once; missing or extra keys and detached results are refused.

Exactly one signed artifact declaration must match the selected scope, identity,
safe positive revision, digest, all five fields, stored environment, draft state
and three null evidence references. Strict revision/projection validation rejects
forged shapes, bool/float revisions, substitutions, duplicate declarations and
noncanonical or oversized documents. Unrelated signed declarations retain their
identity and contents.

## Original transaction and current fences

The inherited database isolation must be Read Committed. Within one original-owned
transaction, acquire locks in this order:

1. Desired head for update, then exact generation, import and recovery checks.
2. Artifact-destination head for share.
3. Native-profile head for share.
4. Connection reservation for share.

Read immutable revisions under their held heads. Bound configuration and JSON
record bytes in SQL before transferring them. The artifact adapter also owns a
bounded reservation projection with the existing seven-column scoped lock shape;
the shared native reservation reader is unchanged. Reject bound failures and a
reservation configuration revision other than one.

Recheck authority and original custody after reads and waits. Use fresh statements
for native disablement and connection disconnection after the relevant waits.
Captured identity and protected review evidence belong to this same transaction.
Recheck after tenant-context exit, before outer completion, and after successful
outer exit. Release a result only after equivalent fresh, bounded admission and
final original-custody checks. Cancellation retains the existing joined worker
and cleanup owner. The observation is not continuously current after locks release.

## Result and failures

`_CurrentArtifactDestinationReviewObservation` is frozen, slotted, redacted and
nonserializable. Its canonical metadata is bounded to 32 KiB; document access
returns a fresh copy. Construction and replacement validate every closed nested
shape and require the literal `qualified_for_runtime=false` value.

Metadata contains exact scope, destination revision/digest and artifact kind;
desired/import/configuration/repository/release/review pins; and the existing
bounded native connection metadata. It contains no raw commands, provider
repository name, endpoint, credentials, visibility/conflict-control content,
provider response or signed payload. The artifact kind describes the checked
correspondence without granting a runtime capability.

Pure comparison failures use the fixed artifact-review binding error and become
the existing `ConfigurationDatabaseError` without raw values. Missing scoped
records retain 404 behavior after current admission; disablement/disconnection
retain 409 and missing management grants retain 403. Domain scope hiding,
publication consistency, cancellation, custody and cleanup failures stay with
their existing owners. No retry wrapper or new public route is added.

## Verification boundary

The required proof covers all four kinds, exact field/declaration joins, result
bounds, permission separation, ordered locks and bounded reads, both winner orders
for concurrent destination/native changes and lifecycle fences, authority loss
after waits, original expiry and joined cancellation. Original-owned integration
trials must product-create drafts and reservations, compile and retain signed
review, import, and observe on the same database.

Declare controlled signing, role and timing faults as fixtures. Independently
compare complete durable/effect state and resource cleanup. Source and ordinary
installed runs must use matching collected cases and pinned product/dependency
inputs. Preparation in isolated lanes does not establish integrated or runtime
acceptance; verification evidence is recorded after those trials.

Public routes, schema migrations, provider calls, enrollment, source fetches,
builds, uploads, activation and publication remain outside this addition. Full
REQ-012 and GRA-01/SLICE016 acceptance remain open.
