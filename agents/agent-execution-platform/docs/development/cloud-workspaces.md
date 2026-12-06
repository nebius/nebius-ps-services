# Private workspaces

The application API can create, list and retrieve empty private cloud workspaces.
Creation saves metadata only. Files, uploads, specifications, Runs, sandboxes,
sharing and lifecycle commands remain separate implementation boundaries.

## Routes and authority

All routes use `/v1/tenants/{tenant_id}/projects/{application_project_id}`:

| Method and suffix | Input | Result |
| --- | --- | --- |
| `POST /workspaces` | `CloudWorkspaceCreate` with `name` | `201 CloudWorkspace` |
| `GET /workspaces` | Optional `limit` and `cursor` | `CloudWorkspacePage` |
| `GET /workspaces/{workspace_id}` | No query parameters | `CloudWorkspace` |
| `GET /workspaces/{workspace_id}/members` | No query parameters | `WorkspaceMembership` |
| `GET /workspaces/{workspace_id}/capability-selection` | No query parameters | `WorkspaceCapabilitySelection` |

Creation requires current `project.workspaces.create`, Origin/CSRF, the current
contract identity and one `Idempotency-Key`. Names contain 1–120 characters,
include non-whitespace text and exclude NUL. Server-owned identity, visibility,
state and authority fields cannot be supplied by the caller.

Reads require current `project.workspaces.read` and stored private-object owner
membership. Project membership and tenant/project administrator roles do not
grant access to another principal's workspace. Unknown and inaccessible objects
return `404`; lists omit them. Workspace ownership grants no project, source,
credential or execution permission.

The metadata GETs return the stored membership and the immutable capability
selection named by the workspace's `capability_selection_revision`. A newer
unselected revision does not change the response. Neither route accepts a caller
principal or revision selector. Both use the same current session, project and
private-object checks as workspace detail, including session expiry before
publication. Responses carry `no-store` and a server-issued request ID. After
contract validation, the shared JSON response helper generates a fresh 32-digit
hexadecimal `X-Request-ID`; it does not reflect a caller-supplied header.

The membership route retains its declared ASCII identifier pattern; capability
selection uses the workspace detail identifier bounds. Missing private objects
return `404`; missing required metadata for a visible workspace fails closed
rather than synthesizing an empty record. These reads create no receipts,
journals, revisions, grants or authorization-epoch changes. Membership remains
owner-only under migration 10; these endpoints do not implement sharing,
selection mutation or effective runtime capability admission.

Exact retries return the original creation receipt. Changed input under the same
principal, operation, target and key returns `409`. Current session, project
permissions and object ownership still apply before returning a receipt. Expired
retry windows return `410`; preserve the same input and key only within the
published retry lifetime. Creation uses the existing tenant authorization guard
through commit, including time spent waiting for the retry lock.

## Atomic initial state

Application migration 10 adds `cloud_workspaces`, `workspace_memberships` and
`workspace_capability_selections`. Creation atomically stores:

- A private, active workspace with lifecycle revision 0 and null file and
  accepted-specification heads.
- Membership revision 0 containing only the creator as owner.
- Capability selection revision 1 with empty installation/tool selections
  and denial generation 0. Its digest is SHA-256 of the existing canonical JSON
  encoding of the complete typed selection, excluding its own `digest` member.
- A metadata-only event in the existing audit/outbox and an idempotency receipt.

The operation does not advance tenant or project authorization epochs. Failure
in any insert rolls back the initial state and receipt. Composite foreign keys
prevent incomplete initialization and cross-workspace ownership or selection
bindings. Principal-aware forced row security applies to all three tables.
Membership's row policy is self-contained, avoiding recursive workspace-policy
lookups. Migration 10 grants runtime credentials only reads and inserts.
Migration 13 adds owner-scoped updates of the workspace record and file-head
column for file publication. Migration 23 also permits the independent accepted
specification head. The effective guard preserves every other metadata field,
including the capability-selection revision. An unchanged record update is
permitted, while a name change is rejected.
Membership deletion remains ungranted. Shared membership and other lifecycle
transitions require their owning migration and API; no peer grant exists here.

The selected-head read fixture constructs a synthetic saved state with head 1
or 2 and revisions 1–3, using one scoped owner transaction and only inserts.
Forced row security and deferred ownership/selection foreign keys remain active.
An independent observer verifies the committed records before the GET-only
window and checks that the reads change no stored state. This is a stored-state
read test, not proof of product creation at head 2 or a selection transition.
Actual product creation remains a separate native criterion.

Peer fixtures keep category permission and private ownership separate. An
ordinary user first receives `403` with unchanged stored rows. Outside that
denial window, fixture setup adds the existing `run-operator` role to the same
peer's project group, then exercises a scoped session refresh. A new independent
baseline precedes the permission-eligible nonowner `404`/empty-list checks.
These are separate windows; the complete criterion includes an explicit fixture
authority change and does not establish minimum-role permissions. Specification
and readiness peer cases use the same boundary for read, write and accept.

List requests accept 1–100 records, defaulting to 50. Continuations bind the
current tenant, project, principal and authorization context. The database cursor
fetches one document at a time and retains at most one lookahead record. Pages
stay below 1 MiB; follow `next_cursor` until null. Responses use `no-store` and
the existing request-ID boundary.

## Focused metadata API proof — 2026-12-04

The corrected frozen candidate passes all fourteen workspace metadata criteria,
including selected-head GETs, generated correlation headers and unchanged SQL
read windows. A separate trial passes six specification/readiness permission
criteria. Independent cleanup passes 105 and 57 checks respectively; earlier
failed trials remain retained. The response-helper regression also passes 107
focused checks. These proofs do not qualify the newer combined migration wiring,
the metadata UI browser journey, sharing or runtime capability admission.

## Verification

The AEP project landing includes an inline **Private workspaces** panel. It uses
the existing session client, validates exact tenant/project/owner metadata and
separately gates reads and creation. Unknown create outcomes retain an opaque
session-owned marker across navigation and access refresh; payloads stay local to
the editor. Only explicit same-input/key retries within the advertised window are
allowed. A validated late success resolves only its own marker. Sign-out or full
client disposal ends this in-memory state; no browser storage is used.

The frontend increment passes 600 cases and 177 independent schema-parity cases;
41 workspace cases and a type/build check also pass after final test-fixture
typing corrections. Review found no confirmed finding. A frozen production
frontend subsequently passed a real local HTTPS/API/PostgreSQL browser trial:
explicit project selection, one create, refresh, detail, reload and project
reselection. Independent read-only SQL confirmed exactly one initial workspace,
membership, capability selection, receipt, audit and outbox, with unchanged
authorization epochs and no execution commands. The 390px viewport has no
horizontal overflow and browser storage remains empty. Earlier harness failures
are retained; owned browser and fixture cleanup was verified. Static assets were
served by the test harness at the actual API origin, so this does not qualify a
deployed frontend/ingress, external identity provider or complete accessibility.

```sh
uv run --locked pytest tests/integration/backend/test_cloud_workspaces.py
```

The focused trials use the actual HTTPS API, disposable local PostgreSQL, a
controlled signed issuer and independent SQL observations. Peer grants,
suspension/revocation changes, failure triggers and temporary lock holds are
explicit fixture setup or controlled interleavings. They exercise local metadata
transactions and authorization; they do not qualify cloud storage, sharing,
file custody or execution.

## Upload and revision public contract

The following contract extends the same workspace namespace. Its schema and
generated clients define the wire format; the workspace API and custody owner
provide separate runtime acceptance evidence.

| Method and suffix | Input | Result |
| --- | --- | --- |
| `POST /workspaces/{workspace_id}/uploads` | `UploadAdmissionCreate` | `201 UploadAdmission` |
| `GET /workspaces/{workspace_id}/uploads/{id}` | No query parameters | `UploadAdmission` |
| `PUT /workspaces/{workspace_id}/uploads/{id}/content` | Admitted binary bytes | `201 UploadAdmission` |
| `POST /workspaces/{workspace_id}/uploads/{id}/complete` | `UploadComplete` | `201 UploadAdmission` |
| `POST /workspaces/{workspace_id}/revisions` | `WorkspaceRevisionCreate` | `201 WorkspaceRevision` |
| `GET /workspaces/{workspace_id}/revisions/{revision_id}` | No query parameters | `WorkspaceRevision` |
| `GET /workspaces/{workspace_id}/files` | Optional `limit` and `cursor` only | `WorkspaceFilePage` |
| `GET /workspaces/{workspace_id}/files/{id}/content` | No query parameters | Bounded immutable bytes |

Every admission includes `ready_artifact` and `file_id`. Both are null until
`state` is `ready`, when both must be non-null. The existing `Artifact` shape
retains the staging identity. The API must bind it to the exact returned file and
the server's scope, digest, size, type, classification and lineage records.
`object_version` is an opaque application identity backed by a private immutable
storage-version mapping; clients never receive a storage VersionId or locator.

Manifest bytes and their digest are retained in PostgreSQL in the same transaction
as the revision, references, head CAS, quota charge and receipt/audit/outbox.
`manifest_artifact_id` is an opaque database manifest identity, not an `Artifact`
reference. Failed CAS creates no manifest or manifest charge. Historical file and
manifest references retain their quota charges; expiry blocks first publication,
not reads or reuse of previously committed files.

Reads are observation only and recheck current read permission, private ownership
and source entitlement. Revision reads deny the complete response if any entry is
inaccessible. Writes retain Origin/CSRF, contract identity and transport
idempotency checks, plus current workspace write permission and source authority.
The initial scope is same-owner original private text uploads in the same
workspace. Full lifecycle, sharing, extraction, execution and production scanner
qualification remain separate.

## Workspace access and saved selections

Explicitly selecting a workspace detail loads its saved membership and capability
selection through the existing GET routes. Current `project.workspaces.read` is
required independently of creation or write permissions. The view validates the
exact tenant, project, workspace and selected capability revision. It labels only
the current principal **You**; other members retain their recorded principal IDs
and roles, without directory lookups or invented display names.

Empty saved members, installation requests and tool requests are distinct from
loading or unavailable data. Each read can fail independently; current access loss
clears both. Workspace, project, principal, session or authorization changes abort
pending reads and prevent late responses from restoring stale details. Creation
alone does not open this view. The existing members route's ASCII identity
restriction is preserved; unsupported membership paths remain unavailable while
an independently valid capability-selection read can succeed.

Saved installation, component, operation, scope and connection references describe
requests, not runtime availability, grants or a compiled effective bundle. This
panel has no sharing, selection editing, installation, testing, activation or
execution actions. Focused frontend checks use synthetic HTTP responses; native
API and browser qualification remain separate.

## Workspace Files interface

Opening an active private workspace shows its Files panel on the existing project
page. Current `project.workspaces.read` permits browsing; both read and write
permissions are required to upload or save a revision. The existing session owner
binds every action to the exact tenant, project, principal and workspace. Access
refresh or navigation aborts pending local work and clears selected files and
protected views. Sign-out or client disposal also clears outcome metadata.

The panel supports non-empty UTF-8 text and Markdown up to 100 MiB, one pending
file at a time. It hashes the original bytes incrementally before requesting
admission, sends the admitted content once, and requires an explicit file check.
A ready upload still needs a separate review and **Save file revision** action.
The successor manifest comes from the complete immutable current revision,
preserves every existing entry, and appends the ready file under a unique relative
path. It never reconstructs a manifest from a paginated file list. A rejected head
comparison requires a fresh current revision and a new review. This interface
does not remove files, accept specifications, share workspaces or start Runs.

Unconfirmed operations remain explicit:

- Admission retries use the exact original body and key, only while the server's
  advertised retry window remains valid. An admission lost before its ID and
  retry window is known remains paused; a list response cannot resolve it.
- Binary content is never resent automatically or offered for replay after an
  uncertain dispatch. A fresh status read may establish an uploaded or scanning
  state. Only an explicit **Check uploaded file** action can then use a fresh
  completion key with the same upload identity, byte count and digest. The API's
  durable scan intent owns scanner deduplication; old completion receipts remain
  historical. The client retains only the current and one previous completion key.
- A lost revision response blocks another save. A matching current head does not
  resolve it. An exact body/key retry is possible only within the advertised
  window while the original editor remains available. Navigation preserves the
  safe uncertainty marker but discards retry payloads; it does not invent a new
  recovery endpoint or deadline. A confirmed receipt settles only its own save;
  a fresh authorized workspace head and complete immutable revision establish
  the current editor view. A historical receipt never becomes the current head.
  If that read fails, the save stays confirmed while further editing requires a
  successful refresh.
- A validated expired or blocked unpublished upload can be dismissed. Readiness
  alone does not publish a file, and expiry does not imply a successful save.

File objects and binary bytes stay in the transient selection/one request, never
the session outcome registry or browser storage. The registry stores bounded
opaque identities, keys, digests and phases. It survives navigation and access
refresh, remains inaccessible to a different scope, and clears on sign-out.

Downloads use the existing session transport and the exact selected revision
entry. The response must be a bounded attachment with `nosniff`; exact length and
SHA-256 are verified before a Blob URL is created. The download name is bounded
and ends in `.txt` or `.md`; there is no inline preview. Streams, local waits and
Blob URLs have bounded lifetimes and are released on completion or teardown.

Focused interface tests use declared synthetic HTTP responses to cover the
upload/check/review/save separation, concurrent head rejection, complete manifest
preservation, uncertainty across remount, expiry and verified-download cleanup.
Adapter and session tests cover malformed contracts, scope and digest mismatches,
input limits and cancellation. These checks establish frontend behavior; actual
API/PostgreSQL/custody integration and deployed browser delivery require their own
source-bound trials. The earlier metadata browser evidence above does not qualify
this Files increment.

## Metadata browser recheck

The latest frozen local metadata journey passes 23 request/response pairs,
including exact metadata views, an explicit unavailable Files response and
ordinary sign-out. The logout redirect reaches its terminal before cleanup;
protected workspace views clear. Independent checks across 48 SQL tables confirm
exact session revocation and unchanged non-session state. All 37 independent
cleanup checks pass; source, runtime and assets remain unchanged. Earlier failed
trials remain retained; the repair changes only the private browser wait.

This harness-served frontend and controlled issuer prove the declared local
metadata journey. They do not qualify file upload, sharing, runtime access,
deployed ingress or complete accessibility.
