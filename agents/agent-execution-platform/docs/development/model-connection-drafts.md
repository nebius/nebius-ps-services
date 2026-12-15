# Model connection drafts

Tenant administrators and project authors can save model connection metadata
without configuring credentials, qualifying a provider or making model requests.
Both ownership scopes use one immutable revision store and current scoped heads.
New connections are `draft`, with `provider_not_qualified`, no active revision
and no credential generation. This does not create grants or model readiness.

## Routes and permissions

The tenant base is `/v1/tenants/{tenant_id}/model-connections`; the project base
adds `/projects/{application_project_id}` before `/model-connections`.

| Operation | Tenant authority | Project authority |
| --- | --- | --- |
| List/get | `tenant.models.manage` | `project.models.read` |
| Create | `tenant.models.manage` | `project.models.manage` |
| Revise | Model and credential management | Model and credential management |
| Disable never-active draft | Unavailable | `project.models.manage` |

Revisions require both permissions in the selected scope. A tenant role supplies
no project content permission. Tenant metadata administration needs no project
membership. All mutations retain Origin/CSRF, current contract identity and
idempotency checks. Current authority is checked before retry receipt replay;
project suspension continues to deny project content operations.

`POST` to the base accepts `ModelConnectionCreate`; `POST /{id}/revisions`
accepts `ModelConnectionRevision` with a positive integer `expected_revision`.
Integral floating-point values such as `1.0` return `422` before receipt lookup
or writes, including when a valid integer request already used the same key.
Current model and credential permissions are checked before that type check.
Conflicting revisions return `409`. Exact same-key retries return the original result even
after a later revision; changed payloads cannot reuse that key. The same request
and key are reusable only during the published retry window.

Settings contain the provider profile and tagged provider metadata references.
Unknown profile references remain unavailable draft intent. There is no secret
value field. NUL text, empty names and malformed path identifiers reject before
model storage or retry admission. Saving does not contact providers or create
credential material, active grants, configuration readiness or agent execution.

## Storage and migration

Application migration 7 creates `model_connection_revisions` and converts
`model_connections` into scoped current heads. Revisions are insert-only for the
runtime identity; both tables force row-level security. Tenant scope has a null
project, and project scope requires the exact project context. Current and active
pointers reference revisions with matching tenant, owner and connection identity.
Direct tenant/project foreign keys also preserve ownership integrity.

The migration exclusively locks the former table and validates every stored
record before conversion. It preserves the existing revision, settings, credential
reference/generation, active pointer, state and blockers. Historical revisions
already overwritten by the former layout are not invented. If an active pointer
refers to an unavailable predecessor, migration fails atomically and requires
authoritative recovery of that history; it never clears the pointer or substitutes
current settings. Replaying a completed migration does not rewrite records.

New revision writes atomically append settings, advance the current head and
persist a retry receipt. They preserve an existing active predecessor and
credential generation while leaving the new candidate unqualified. No API in
this increment establishes an active predecessor.

Writers lock the scoped head before checking its revision, then read the exact
immutable revision in a fresh statement. A writer waiting for a concurrent commit
therefore checks the committed head and returns a CAS conflict or its exact retry
receipt.

After bounded asynchronous body admission, the existing thread pool owns the
complete synchronous transaction and connection lifetime. A blocked model-head
writer leaves unrelated session requests responsive. The controlled HTTPS
regression observes the database lock wait, then verifies the product's commit
after releasing only the fixture lock.

Lists accept 1–100 items and opaque scope/authority-bound continuations. Responses
stay below 1 MiB, and a server-side cursor fetches one row at a time with one
document of lookahead. A short page with a cursor is not the end of the collection.

## WebUI

The shared AEP/ASA workspace exposes model drafts independently of agent access.
An explicit owner selector separates tenant administration from the selected
project. Authors can enter managed-service metadata or self-hosted locality and
budget references, then inspect and revise the saved metadata. These references
remain unverified draft intent. The form never accepts secret material or claims
provider readiness.

Creation requires model management; revision also requires credential management.
List and detail require HTTP 200. The editor verifies the scoped identity,
revision and SHA-256 of the canonical settings. Revision receipts preserve
the credential connection identity, active predecessor and promoted generation.
An invalid page cannot advance an individual connection. If the list changes
the selected head, a detail refresh fails or a revision conflicts, load the
latest revision before editing or staging a key. Switching scope clears
protected content and suppresses stale responses. Unsafe path components
are rejected before constructing a request.

An uncertain create or revision blocks fresh metadata commands for its principal, tenant and owner
scope in the existing session client. The client retains only an opaque operation
marker across navigation and access refresh. The exact payload and retry key stay
in the editor's memory. Explicit retry requires a valid server-advertised window.
Each response may shorten this window. Missing or expired deadlines stop retries.
A fully validated late success resolves only its own marker without displaying
old-scope content. A later retry denial cannot establish that the original request
had no effect, so it does not remove the guard. Matching list rows are not admission
proof. Sign-out, client disposal or a full page reload ends this in-memory guard;
there is no durable browser state or receipt-status lookup.

Project authors can [disable a saved never-active connection](model-connection-disablement.md).
Disablement shares the metadata uncertainty barrier with creation and revision.
A newer detail read does not resolve an unknown save; a validated historical
receipt settles it while retaining the newer head. Disabled heads stay readable
and preserve earlier credential status, but new metadata and credential admission
are unavailable. The tenant workflow has no disable action.

## Local verification

Focused trials use disposable PostgreSQL and the real HTTPS API with a controlled
signed issuer. Fixture grants, synthetic prior activation, injected database
failure and large diagnostic arrays are explicit setup or fault injection; they
do not qualify the corresponding administration or provider workflows.

```sh
PYTHONPATH=src uv run --locked --no-sync pytest \
  tests/integration/backend/test_model_connection_drafts.py \
  tests/integration/backend/test_pagination.py tests/integration/test_tenancy_oracle.py
```

Checks cover independent tenant administration, both revision permissions,
exact integer admission before fresh writes or receipt replay in both scopes,
current-authority retries, concurrent CAS, immutable history, active predecessor
preservation, scope isolation, bounded pages, rollback without partial receipts
and migration replay/failure. A controlled database lock waiter proves both the
distinct-key conflict and same-key receipt outcomes with real product writes;
fixture timing delays the first commit without performing a product transition.
Focused UI checks cover owner changes, access-refresh remounts, canceled delivery,
late responses and retry denials. A Playwright trial with declared synthetic API
responses exercises tenant creation/revision/reload, project creation, required
headers, narrow layout, keyboard order, area navigation and logout. It sends no
provider or credential operations. This is frontend behavior proof, separate
from the actual HTTP/PostgreSQL integration trials above; it is not an end-to-end
browser-to-database or complete accessibility qualification.
Complete grant, credential, provider qualification,
gateway configuration and activation workflows remain pending.
