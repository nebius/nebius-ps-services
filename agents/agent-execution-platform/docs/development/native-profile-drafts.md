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

## Review compilation and signed declarations

The [current native review compiler](current-native-review.md) derives its base
from the original installation's locked desired head and retained import. Its
fixed private interface accepts no caller payload or environment. The complete
candidate stays in the trusted operator workflow; there is no project payload route.

`compile_native_review_candidate` is an internal read-only owner accepting the
actual Domain, authenticated Request, explicit tenant/project/environment, complete
target configuration payload and authoring CapabilitySelection. It resolves only
`native_resource_revisions`; other selection families remain uncompiled. There is
no new HTTP route or caller-supplied admission proof. Both
`project.integrations.manage` and `project.credentials.manage` are required, even
for an empty native selection. Session activity is not refreshed.
This caller-payload operation establishes exact historical revision integrity;
it does not establish that its supplied base is the installation's current desired
configuration.

The owner reads each selected immutable revision directly, compares the full
scope/ID/revision/digest tuple and checks its canonical configuration against the
stored original draft record. It rechecks current authority after reads and
compilation and returns only after the actual session context exits successfully.
Current heads and disabled projections are not substituted for historical bytes.
A historical revision can form a read-only candidate after head advancement or
disablement; current applicability remains a later decision.

The compiler writes closed `NativeResourceReviewDeclaration` entries into optional
`DeploymentProfile.spec.native_resource_reviews`. Each native-profile entry contains its exact
NativeResourceReviewBinding and complete ten-field NativeIntegrationProfileCreate
configuration. The configuration digest is SHA-256 of canonical configuration
bytes, excluding the public record and lifecycle fields. The same compiler accepts
[repository binding drafts](repository-binding-drafts.md) through a closed
kind discriminator and their four-field Create configuration. Their environment
comes from immutable stored scope. [Artifact destination drafts](artifact-destination-drafts.md)
use the same compiler with their five-field Create configuration and stored scope;
explicit visibility/conflict intent supplies no qualification or publication proof.

Compilation replaces only the selected tenant/project/environment scope and
preserves other project declarations and profile content. Omitted or empty native
selection removes the selected scope; an empty final collection omits the carrier.
Entries sort by tenant, project, environment, resource kind and resource ID, with
duplicate or conflicting identities rejected. Limits apply to the final merged
output: 100 declarations, 1 MiB of complete payload, depth 32 and 100,000 JSON
nodes. Revisions are exact safe integers and configuration scalars remain bounded.

The pure compiler and parser produce immutable records whose runtime qualification
flag is fixed false. Constructing private observations does not establish database
ownership. Shared configuration validation checks declaration shape, ordering,
scope and digest. The original-input reference verifier retains declarations only
through its existing configuration/release authentication and earlier reference
checks, using the captured schema without new I/O. Cancellation prevents return.

The compiler itself grants no approval, retention, publication, credential
enrollment, provider operation or activation. The separate
[project evidence owner](project-configuration-evidence.md) composes this signed
representation with current authorization, immutable native history and independent
review. Its direct-Git path does not depend on the still-missing ConfigurationChange
service. Signed declarations alone do not prove project approval.

Unit tests distinguish constructed observations from current admission and cover
scope replacement, empty selections, duplicate identities, canonical bytes,
configuration digests, aggregate limits and context-exit denial. Independently
signed original-input tests cover retained declarations, tampering, prior-check
precedence, pure projection and cancellation. Native tests use actual project
sessions, product-created revisions and PostgreSQL observations to check exact
history, current grants, authority changes while waiting and session expiry.
Full-row hashes include session/activity and credential state without exposing
private row values. These checks do not establish provider qualification.

## Verification boundary

The [private current correspondence owner](native-connection-review-correspondence.md)
joins the enabled current profile revision, one inert reservation and protected
signed review. It retains native-head and reservation locks through the original
transaction and checks fresh disablement/disconnection fences. Unlike historical
revision compilation, this observation refuses a changed or disabled current
head. Signed authentication/destination declarations and captured identity
integrity remain distinct from provider qualification. Matched local source and
ordinary-installed checks pass. Native original scenarios exercise Git over HTTPS
with controlled providers; other native target kinds and SSH have pure coverage.
These checks grant no enrollment, provider/core-role or whole-slice qualification.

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
