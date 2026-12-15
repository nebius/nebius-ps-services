# Instruction-only extension installation

This increment connects quarantine uploads to the existing project Tools and
tenant Foundation installation resources. An installation retains one exact
uploaded object version and a separately supplied external manifest. Explicit
validation reads those bytes and records structural results. A separate test
qualifies the retained content and publishes historical evidence. Neither step
activates an extension, executes its contents, creates an effective bundle or
grants credentials.

Structural installation and the instruction-only content-test path pass local
source, ordinary installed-package and browser checks. Provider, activation,
runtime consumption and full-slice acceptance remain separate.

## API and permissions

The project base is
`/v1/tenants/{tenant_id}/projects/{application_project_id}/tools`.
The tenant base is `/v1/tenants/{tenant_id}/foundation`.

| Operation | Result | Project permission |
| --- | --- | --- |
| `GET /scope` | `200 ExtensionScopeView` | Any of read, install or manage below |
| `GET` | `200 ExtensionInstallationPage` | `project.tools.read` |
| `GET /{id}` | `200 ExtensionInstallation` | `project.tools.read` |
| `POST` | `201 ExtensionInstallation` | `project.tools.install` |
| `POST /{id}/validate` | Original `202` validating receipt | `project.tools.install` |
| `POST /{id}/test` | Original `202` testing receipt | `project.tools.install` |
| `GET /{id}/evidence/{evidence_id}` | `200 ExtensionQualificationEvidence` | `project.tools.read` |
| `POST /{id}/disable` | `202` disabled revision | `project.tools.manage` |
| `POST /{id}/remove` | `202` removed tombstone | `project.tools.manage` |

Every Foundation operation requires `tenant.tools.manage`. Foundation identity
does not include project content or project credential authority. Project read,
install and management permissions remain independent. The scope endpoint exposes
only tenant/project identity and the current scope revision, so an installer can
obtain the admission predecessor without reading the inventory.

Mutations require current session, CSRF, contract identity and the original scoped
idempotency key. Installation supplies `expected_scope_revision`; lifecycle
commands supply `expected_revision`. Revisions are bounded safe integers. List
pagination binds the observed scope revision and current reader authority; a
scope change invalidates the old cursor instead of producing mixed pages.

The configured quarantine pool and its protected object-store binding remain the
capacity and custody owners. Missing configuration refuses mutations after current
authorization. Metadata reads do not inspect object contents.

## Project Tools and Tenant Foundation interfaces

Project Tools and Tenant Foundation show installers five steps. **Source**
starts with a quarantined ZIP. In **Inspect**, select its separate external
JSON manifest and check the unverified name and version. For **Access**,
enter agent-role intent IDs and select **Review candidate**. Focus moves to
the review heading. Check the tenant, project when applicable, artifact,
kind, version, skill count and roles. No credentials or destinations are
attached. **Edit candidate** returns focus to the review control and keeps
the inputs. A different upload needs a fresh review. **Admit candidate**
submits the reviewed command. For **Test**, request structural validation,
refresh the candidate, test the instruction-only content and refresh again.
Current read access is required to view the results and historical evidence.
**Install** explains why activation is unavailable. No active tools change.
The guide omits the current step during an uncertain command. The panel
explains missing project permissions separately. Admission and lifecycle
receipts remain available without granting inventory read permission.

Read permission exposes the bounded inventory and candidate details. Install-only
or manage-only refresh uses the scope endpoint. Lifecycle actions require a known
candidate from a readable result or an available mutation receipt; the interface
does not ask users to supply internal revision numbers. The Tenant Foundation
interface is available at `/t/:tenantId/settings/foundation`, through
**Settings · Tenant Foundation**. Every Foundation action requires current
`tenant.tools.manage` for the route's tenant. The page works without a selected
project or project permissions; tenant access management and administrator labels
do not grant Foundation access.

The Foundation page provides the same explicit upload, admission, validation,
test, refresh, evidence, disable and remove workflow. Its separate manifest uses
the `tenant/{tenant_id}` namespace. Tenant candidates have a null project identity
and mandatory metadata, while project candidates retain their exact project
identity and non-mandatory metadata. Each response and receipt must match the
selected kind and scope. Mandatory metadata describes the candidate; it does not
establish active inheritance, an effective bundle or runtime authority.

Manifest parsing rejects invalid UTF-8, duplicate decoded keys, unsafe numbers,
unpaired surrogates and excessive size or nesting before contract validation.
Manifest content and request bodies stay in mounted editor memory. A bounded
session registry retains only command identity and digest metadata for an
uncertain outcome. It allows one unresolved command per explicit tenant or project
scope, with one shared limit of 32 unresolved commands across both kinds. A
verified receipt resolves only its own command; a matching GET
result does not. Navigation can discard the original body while preserving the
barrier. An expired retry window or denied retry does not clear prior uncertainty.
Upload metadata likewise shares a 64-scope bound and one physical selected-file
owner. Selecting a file for another scope requires reselection before retrying
the earlier upload; it never reuses another scope's bytes. Authority refresh
discards volatile payloads and fences late UI updates while retaining unresolved
operation metadata. Explicit retries retain the original path, body and key.

## Separate manifest and uploaded bytes

First use the [quarantine upload](extension-quarantine.md) and retain its receipt.
An install request supplies `external_manifest: ExtensionPackage` alongside the
existing source, kind, access and expected scope revision. Upload sources require
this manifest; other source kinds prohibit it and remain unsupported here.

The selected profile accepts an instruction-only skill, or a plugin containing
only instruction-only skills. The manifest source reference and raw carrier
digest must match the upload receipt and each component. Its namespace is exactly
`project/{application_project_id}` or `tenant/{tenant_id}`. Repository commits,
execution profiles on components and required tool profiles are unavailable.

The requested access profile is `instruction-only-v1`, with empty credential and
destination bindings. `eligible_role_ids` records unverified agent-role intent.
These IDs are not human IAM roles and do not establish current runtime eligibility.
A future activation owner must resolve them against its authoritative agent catalog.

Limits are explicit:

- Quarantine upload: 50 MiB, unchanged from the upload owner.
- Installation request: 2 MiB of strict JSON; canonical external manifest: 1 MiB.
- Structural inspection: 8 MiB carrier, 16 MiB expanded content, 1 MiB per file
  and 500 files, subject to the existing parser's additional bounds.
- Live installation references: at most 32 per uploaded artifact.
- Concurrent transfer ownership: the existing shared pool limit and one active
  transfer per artifact.

Decoded request metadata passes the existing secret-marker rules before storage.
Actual content is checked by the existing bounded package parser. Rejection uses
fixed codes; raw uploaded strings, contents and credentials are not diagnostics.
Name, version and provenance labels remain uploader claims.

## Validation and retry outcomes

The initial candidate is `uploaded`, with null package and bundle digests. A
validation admission appends `validating`, creates an exact durable worker claim
and returns a historical `202` receipt. The API then performs bounded inspection
outside every SQL transaction. `GET /{id}` observes its current result.

The parent passes an exact read-only manifest spool descriptor to the existing
finite SDK child owner. That child gets the retained object version, verifies
metadata, media type, length and raw SHA-256, and runs structural inspection
without extracting or executing files. Its output contains bounded digests,
counts and the fixed structural profile; it does not return file contents.

Success is `validated`, with `reason_code=instruction_only_structure` and the
canonical manifest digest as `package_digest`. The raw ZIP digest remains in
`source.digest`. The bundle digest stays null, evidence IDs stay empty and no
runtime qualification is asserted. Policy revision 1 identifies this fixed
structural profile, not a future execution-policy decision.

Invalid content becomes `validation_failed`. Storage or process uncertainty
becomes `deployment_failed`, not an accusation that the ZIP is invalid. Current
installer authority is checked again before success publication. Authority loss
can publish only an exact-claim `policy_denied` result through the narrow failure
settlement path.

Retry with the original path, body and idempotency key. A retry returns the
original receipt; it never starts a second validation owner or replaces the
original deadline. A changed body with the same key conflicts. Reading a matching
current state does not attribute an uncertain command to that key.

An uncertain admission COMMIT permits independent observation of the same
worker's committed claim before any object I/O. An uncertain terminal COMMIT
permits observation only before transfer release. Cancellation joins owned work,
attempts bounded settlement and cleanup, then propagates. Elapsed time is never
proof that a worker has stopped.

## Instruction-only content qualification

Testing requires a current `validated` candidate and an
`ExtensionRevisionCommand` containing its exact revision, canonical package digest
and server-owned policy revision. Admission atomically records `testing`, its
original worker and a shared transfer claim. The maximum deadline is 300 seconds;
it never enables another worker to take ownership or release a running transfer.

The retained immutable ZIP is the content bundle for this no-transform profile.
The finite storage child re-reads its exact version and verifies metadata, media
type, length, raw SHA-256, complete inventory, instruction text, entrypoints and
dependency order. No extraction, executable build, repacking, additional object,
quota reservation or collector is introduced. The parent reconstructs the full
inventory from the sealed manifest and bounded size vector and checks the
independent child digests before accepting it. Full private reports are limited
to 2 MiB; the compact child result is limited to 16 KiB.

Success appends `ready_to_activate` with reason `instruction_only_qualified`,
the canonical manifest digest as `package_digest`, the reobserved raw ZIP SHA-256
as `bundle_digest`, and exactly one server-owned evidence ID. This state records
instruction-only content qualification. Activation, effective configuration and
trusted runtime consumption remain unavailable. Different manifests over the
same ZIP have different qualification identities even when their bundle digests
match. The original validated and testing receipts remain immutable.

Evidence binds the exact tenant/project, installation, validated/testing/qualified
revisions, manifest/carrier/inventory/order digests, counts, policy and profile.
It reports the six performed checks and explicitly lists MCP discovery, script
execution and hook events as not applicable. `qualified_for_runtime` remains
false. Public evidence excludes provider locations and versions, raw content,
original worker/principal and the full private inventory. Its scoped GET accepts
no query parameters, requires current read authority and returns `no-store`.

Content failures become `validation_failed`, current authority loss becomes
`policy_denied`, and custody or operational failures become `deployment_failed`.
Failed current revisions have null bundle digests and empty evidence IDs; private
failure observations remain immutable. Revalidation is the predecessor for a new
test attempt. Exact same-key retries return the original historical `202 testing`
receipt without new I/O, worker ownership or deadline extension.

Success requires current authority, original-claim identity, an unexpired
deadline, exact retained-reference/upload/transfer joins and actual child
quiescence. Transfer release additionally requires spool cleanup. Unknown
physical or COMMIT outcomes retain the existing owners and holds. Disabling
preserves evidence and the retained reference; removal waits for quiescence and
releases only its own reference. Historical evidence may remain readable after
removal and does not assert that the artifact is still retained.

## Retention, removal and schema ownership

Migration 54 adds six scoped, forced-RLS relations for scope heads, candidate
heads, immutable revisions, references, validation claims and observations.
Candidate heads are not active extension heads. Forward migration 55 adds
immutable qualification claims and observations, with exact scope and custody
joins. Historical migrations 1–54 remain unchanged. Fresh-schema postconditions
version 5 check the relations, narrow grants, exact function definitions and
enabled deferred guards, including qualification consistency on transfer attempts.

Initial admission requires an unexpired retained upload. Once an exact candidate
reference is committed, validation may consume that retained version after the
original upload expiry. Retention does not reset the expiry or permit another
candidate to consume an expired upload.

The database derives the upload's `referenced` flag from live scoped installation
references. Runtime code cannot write that flag directly. Deferred checks reject
orphan revisions, missing references and validating heads without their claim.
Resource locks follow current authority, then pool, upload and scope/candidate.
The internal failure path obtains the tenant foreign-key lock before resource
locks as well.

Disabling preserves the reference. Removal appends a tombstone and releases only
that installation's reference after actual transfer quiescence. Other candidates
retain their holds. The quarantine collector remains the only object-deletion
owner and releases charges only after exact-version absence is proven.

Unknown child or spool cleanup retains its physical owner and compact claim
identity. Clean database uncertainty remains in durable SQL rather than retaining
manifest buffers in memory. A lost release reply may be reconciled only against
that original attempt. No timeout-based takeover or generic recovery endpoint is
introduced.

## Verification boundaries

Focused structural tests live in `test_extension_installation.py`,
`test_extension_installation_migration.py` and
`test_extension_inspection_custody.py`. Native trials use actual TLS HTTP,
PostgreSQL and versioned local S3 storage. Identity/catalog setup and controlled
failure injections are declared separately from product transitions.

For the earlier structural contribution, the same 482 selected cases passed from
source and ordinary sdist-built wheels, with
exact case identities, import origins, frozen input checks and independent resource
audits. The selection includes 392 component, 35 native installation, 20 upload and
35 schema cases. Separately, all 2,885 frontend tests and the frozen local Playwright
journey pass. The browser exercises upload, candidate admission, structural
validation, refresh, navigation/reload and inert disable/remove, with independent
state and resource-return observations. The SQL guard cases deliberately retaining
a claim prove their declared guards, not cleanup or recovery.

The content-qualification contribution passes the same 830 selected cases from
source and ordinary sdist-built wheels: 639 component, 35 native installation,
20 upload, 69 schema and 67 native qualification cases. Exact case identities,
input/import parity and independent resource audits pass in both modes. The
frontend suite passes 2,918 tests. A separately frozen browser journey exercises
all six UI mutations and seven installation revisions, including instruction
testing, current-result refresh and bounded evidence reads before and after reload
and removal. Independent observations verify exact retained bytes, manifest,
inventory, dependency order, policy and original-worker identity, reference
accounting and physical resource return while the API is alive.

The browser uses the actual TLS API and PostgreSQL with a versioned local S3
fixture. Its exact ZIP bytes enter the file input through Playwright's buffered
fixture carrier; prior disk-backed inspector-cache and selector failures remain
preserved separately. No response interception, mutation retry or cache-policy
change supplies the passing result. Python wire validation installs JSON Schema's
`format-nongpl` extra so declared date-time formats are actually checked; these
fresh source and ordinary installed trials include that dependency change.

The subsequent Tenant Foundation UI contribution passes all 2,961 frontend tests,
type checks, lint, formatting, contract generation checks and the production build.
Exact backend/package/fixture applicability permits reuse of the unchanged 830-case
qualification evidence; those backend cases were not newly executed for this UI
contribution. The original frontend generator timeout and the passing unchanged-input
run with two workers remain separate evidence.

A fresh clean tenant-only browser journey uses exactly `tenant.tools.manage`, a
null project and zero project rows. Six UI commands produce seven installation
revisions. Three independent observations while the API is alive verify original
receipts, stored bytes, scoped evidence and physical resource return, including
evidence after navigation, reload, disable and removal. No project requests or page
errors occur.

Two separate fresh fault trials preserve their declared interventions. Four
candidate and five evidence substitutions are rejected. A lost disable body permits
one explicit identical retry with one database effect. A lost remove body retains
its metadata barrier across navigation, GETs and current-access refresh after its
volatile body is discarded. That case's synthetic denial is delivery evidence only.
The other case revokes one actual scoped fixture assignment, observes an actual
backend 403 and refreshes the actual session to confirm permission loss. Product
navigation cancels the held older read; this does not prove delivered-late rejection.
Both cases retain seven installation revisions and pass their final command,
scope and independent cleanup checks.

All three browser trials use the local TLS API and PostgreSQL with versioned
loopback HTTP object storage; storage TLS and cloud qualification are not claimed.
Failed setup and denial-body observation trials remain preserved. The latter was
repaired in the harness by observing the original 403 status without requiring its
cancelled body; product code and the permission-loss assertions were unchanged.

These checks retain separate bound inputs and results. Local S3 fixtures do not
establish Nebius qualification. Mandatory tenant inheritance, effective bundle
publication, trusted consumption, executable extension testing and activation
remain separate accepted work. This contribution alone does not close S015 or
advance the full 190-slice count.
