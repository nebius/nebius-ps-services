# Application migration payload preparation

The private lifecycle preparation owner authenticates one ordinary application
wheel and its migration sidecar, captures their exact first-party package bytes,
and describes the application migration inventory in a fresh child. Its result
is an observation. It grants no SQL dispatch, schema creation, original anchor,
enrollment, activation or runtime admission.

## One application sequence

`ai_support/data/application-migrations.json` declares versions 1–59 in execution
order. The database-owned application runner consumes that same inventory.
The three-domain development orchestrator retains connection preflight, checked
roles, advisory locking, schema/ledger preparation and transaction ownership.
Knowledge and memory retain their historical version-one records and install
the shared private spending kernel as local migration 2. Their schema provenance
is not authenticated by the application manifest. Application migration 57 adds
the same empty kernel; historical application migrations remain unchanged.

Migration callables have one private signature: connection, ledger, runtime role.
Historical fixtures patch the defining module resolved from the inventory;
there are no dispatcher compatibility aliases. The inventory is included in
ordinary wheels and source distributions without importing migration code during
the build. Fresh schema execution uses this same database owner.

## Artifact production and authentication

After building the ordinary application wheel, the private
`produce_migration_artifact(wheel_bytes, wheel_artifact_id)` producer returns
canonical RFC8785 bytes. Identical input bytes and artifact ID produce identical
sidecars. This does not promise independently reproducible wheel builds.

The `aep.application-migrations.v1` sidecar binds the application database,
absent predecessor, target version, fixed runner and postcondition versions,
exact wheel artifact ID/digest, generated runtime-lock digest, complete package
file records and ordered migration units. Each unit checksum binds its declared
source records; the complete authenticated package closure separately covers
all first-party helpers and data.

Publish the sidecar as a distinct `schema:aep-schema` artifact instance with its
own ID and coordinates. It depends on the exact wheel instance. Both must be in
the selected product release's artifact dependency closure. Preserve existing
configuration-schema instances. A matching catalog family alone is insufficient.
No publication is performed by this preparation API.

`MigrationChildOwner.run` accepts original inputs, the existing product selection,
explicit migration/wheel artifact IDs, the existing trusted Cosign tool, a
monotonic deadline and cancellation. It invokes actual original-input signature,
configuration, compatibility and release verification on every call. It does not
accept a constructed verified record as authorization. The caller retains trusted
Cosign custody and any verifier cleanup-pending exception.

Bounded payload reads authenticate and capture each selected blob. Validation
rejects ambiguous paths, duplicates and case collisions, traversal, links,
nonregular entries, encrypted entries, bytecode, native extensions and unsupported
wheel installation layouts. RECORD must cover the archive with exact digests and
sizes. Only the supported pure-Python root layout is accepted.

Explicit ceilings are 32 MiB compressed, 64 MiB expanded, 8 MiB per member,
4,096 members and 2 MiB for the sidecar. An initial ordinary-wheel measurement was
approximately 1 MiB compressed and 4.5 MiB expanded; the ceilings are limits,
not measured usage or a host-memory reservation.

## Packaged instruction resources

The complete wheel includes non-executable support Markdown under exactly
`ai_support/data/support-agent-skills/skills/`. Migration artifact inspection
uses the existing support-instruction path grammar: a skill directory and safe
ASCII components, lowercase `.md`, no hidden or trailing-dot components. Members
must be regular and non-executable. The same instruction limits apply: 1 MiB per
file, 64 files and 8 MiB in total. Other Markdown locations and prefix lookalikes
remain unsupported.

Instruction bytes participate in complete RECORD checks and deterministic sidecar
file records like the rest of the package. This fixes the mismatch between shipped
application resources and migration preparation; it does not admit a skill or
validate catalog membership, instruction content or runtime authority. Those
decisions remain with the existing support-instruction owners. Synthetic tests
cover rejection cases; ordinary sdist-built wheels verify actual package closure.

## Captured description and custody

The fixed child uses `-I -B -S`, bypasses site startup and `.pth` processing, and
receives one protected request descriptor. The concrete owner supplies the
trusted interpreter's dependency directories; no caller command, loader or
environment is accepted. The child receives no database credentials and performs
no SQL, pip installation or subprocess creation.

Before first-party imports it verifies every captured file and rejects additional,
missing or changed content. It imports the captured inventory and reports exact
description digests and observed first-party module origins. The full locked
third-party environment, interpreter, standard library and native dependencies
remain separately trusted prerequisites. This is exclusive trusted-host custody,
not protection against malicious same-UID or privileged writers.

The shared narrow custody owner serializes attempts, bounds replies, joins the
exact direct child and retains its workspace when cleanup cannot be confirmed.
Another attempt is refused until retained cleanup completes. Cancellation or
expiry during cleanup cannot admit a successful description. The database
transport retains its fixed command, environment, protected descriptors and
1,024-byte reply limit; migration descriptions use a separate 16-KiB limit.

## Verification boundaries

Unit controls use explicitly synthetic archives or verification doubles. Native
composition tests use real ordinary wheel bytes and genuine signed originals;
the remaining images and compatibility evidence in the preview fixture remain
synthetic and unqualified. Source trials explicitly project build-generated
resources. Ordinary installed-package trials must use actual package resources.

The focused tests cover archive/sidecar tampering, exact artifact selection,
actual captured imports, ambient package shadowing, captured drift, cancellation,
spawn failures, malformed/oversized replies and retained cleanup. Historical
migration regressions and ordinary wheel smoke remain required checks.

The separate [schema operation](installation-schema-initialization.md) requires
fresh-only authority, exact provenance and postcondition checks, one acknowledged
dispatch permission and fresh readback after an ambiguous commit. No automatic
resend follows a dispatched observation. The original anchor verifies completed
schema authority and fresh SQL state.
FEAT-017, S024 and combined installation acceptance remain open.

Application migration 58 adds immutable repository drafts and revision-only heads.
Its source inventory is included in the same complete wheel/checksum manifest.
Fresh-schema postconditions 8 verify the repository catalogs independently; no
repository fetch, credential enrollment or provider action is part of migration.

Application migration 59 adds immutable artifact-destination drafts and revision-only
heads. Fresh-schema postconditions 9 retain all predecessor checks and verify the
exact destination catalogs. Migration performs no provider verification or publication.
