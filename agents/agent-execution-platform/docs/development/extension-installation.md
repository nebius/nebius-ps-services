# Inert extension installation

This increment connects quarantine uploads to the existing project Tools and
tenant Foundation installation resources. An installation retains one exact
uploaded object version and a separately supplied external manifest. Explicit
validation reads those bytes and records structural results. It does not activate
an extension, execute its contents, create an effective bundle or grant credentials.

Local source, ordinary installed-package and browser qualification have passed.
Provider and full-slice acceptance remain separate.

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

## Project Tools interface

The project Tools panel exposes explicit refresh, admission, validation and
lifecycle actions according to the current independent permissions. Upload a ZIP,
select its separate external JSON manifest, enter agent-role intent IDs and
review the candidate before admission. Refresh the candidate after validation
admission to observe its current structural result. Successful admission and
lifecycle receipts remain available without granting inventory read permission.

Read permission exposes the bounded inventory and candidate details. Install-only
or manage-only refresh uses the scope endpoint. Lifecycle actions require a known
candidate from a readable result or an available mutation receipt; the interface
does not ask users to supply internal revision numbers. Tenant Foundation APIs
are available, but their full management interface remains separate work.

Manifest parsing rejects invalid UTF-8, duplicate decoded keys, unsafe numbers,
unpaired surrogates and excessive size or nesting before contract validation.
Manifest content and request bodies stay in mounted editor memory. A bounded
session registry retains only command identity and digest metadata for an
uncertain outcome. It allows one unresolved Tools command per principal, tenant
and project. A verified receipt resolves only its own command; a matching GET
result does not. Navigation can discard the original body while preserving the
barrier. An expired retry window or denied retry does not clear prior uncertainty.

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

## Retention, removal and schema ownership

Migration 54 adds six scoped, forced-RLS relations for scope heads, candidate
heads, immutable revisions, references, validation claims and observations.
Candidate heads are not active extension heads. Historical migrations 1–53 remain
unchanged. Fresh-schema postconditions version 4 checks the new relations, narrow
grants, exact function definitions and enabled deferred guards.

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

Focused tests live in `test_extension_installation.py`,
`test_extension_installation_migration.py` and
`test_extension_inspection_custody.py`. Native trials use actual TLS HTTP,
PostgreSQL and versioned local S3 storage. Identity/catalog setup and controlled
failure injections are declared separately from product transitions.

The same 482 selected cases pass from source and ordinary sdist-built wheels, with
exact case identities, import origins, frozen input checks and independent resource
audits. The selection includes 392 component, 35 native installation, 20 upload and
35 schema cases. Separately, all 2,885 frontend tests and the frozen local Playwright
journey pass. The browser exercises upload, candidate admission, structural
validation, refresh, navigation/reload and inert disable/remove, with independent
state and resource-return observations. The SQL guard cases deliberately retaining
a claim prove their declared guards, not cleanup or recovery.

These checks retain separate bound inputs and results. Local S3 fixtures do not
establish Nebius qualification. Mandatory tenant inheritance, effective bundle
publication, trusted consumption, executable extension testing and activation
remain separate accepted work. This contribution alone does not close S015 or
advance the full 190-slice count.
