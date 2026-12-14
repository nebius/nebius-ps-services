# AEP + ASA web foundation

The React Router Data-mode application bootstraps current access through the
same-origin API. Project selection is explicit. Project creation displays a
pending receipt, without claiming an active execution environment. One mounted
foundation owns session and project state for persistent AEP and ASA navigation.
Project-selection overviews are `/execution` and `/support`; scoped destinations
are `/t/:tenantId/p/:projectId/execution` and `/t/:tenantId/p/:projectId/support`.
Foreign deep links do not select a project. Logout clears both areas. Users can
save agent drafts; activation, execution and support workflows remain pending.

The scoped Agent Execution area loads the release-owned profile catalog only with
current `project.agents.read` permission. Users can preview the nine profiles or
choose Custom as a blank General starting point. Responses are schema-validated;
scope changes, logout and shared client invalidation clear previews and reject late
results. Profile selection grants nothing and does not save or activate an agent.
See the [profile catalog guide](../docs/development/agent-profile-catalog.md).

Saved drafts can be listed, opened and revised through Purpose → Capabilities →
Review. The editor preserves existing capability settings and submits the exact
expected revision. It validates returned scope, settings and revision, rejects
older projections, and clears protected content when scope or access changes.
Both draft editors show an ordered current-step indicator and focus the new
step heading after forward/back navigation. Initial mount, asynchronous choices
and same-step edits preserve focus. The heading stays outside the Tab sequence.
The new-draft editor starts from a selected profile or Custom and follows Purpose
→ Capabilities → Review. Conversation-only drafts require explicit resource and
budget choices from scoped authoring options, plus user-entered safeguard requests.
Model, scorer, tools
and helper assignments remain unconfigured. Save validates the exact returned
settings, candidate digest, draft state, revision and Location before success.
Configuration checks and activation remain pending.

Support ticket metadata includes **Cancel ticket work** for current
`case.read` and `task.cancel` holders. It reviews the literal reason, generation
and objective revision before submitting the existing cancellation API. Chat and
contribution permissions are independent. Received or uncertain cancellation
blocks new messages for that ticket generation across SPA navigation and access
refresh. The session outcome registry retains only scoped operation metadata;
the mounted form alone retains the original reason and retry body.
Explicit retry needs the original server window and key. Page lifecycle or
access changes invalidate retry. A correlated command receipt GET never clears
the fence or proves cleanup. Full reload ends this local marker; PostgreSQL
remains authoritative. See [Case cancellation](../docs/development/case-cancellation.md).

The AEP project landing includes **Private workspaces**. Authorized users can
create an empty private workspace, refresh bounded pages and inspect its metadata.
Read and create permissions are checked independently; administrator status does
not expose another owner's workspace. Empty file and accepted-specification heads
are displayed explicitly. Files, sharing and Runs remain separate workflows.
See the [workspace guide](../docs/development/cloud-workspaces.md).

The project **Upload an extension ZIP** panel requires current
`project.tools.install`, independently of agent-read access. It sends raw ZIP
bytes through the shared session transport and displays a validated quarantine
receipt. The session client retains one bounded File across SPA navigation,
outside its metadata-only outcome registry and query cache. Access invalidation
discards the File while preserving uncertain upload metadata; restoring the
same principal and scope requires exact original-file reselection before retry.
There is no upload status GET or inferred retry window after a lost response.
Explicit retries reuse the original upload identity. Sign-out, client disposal
and full page reload end this volatile state. See the
[extension quarantine guide](../docs/development/extension-quarantine.md).

The [workspace suspension control](../docs/development/workspace-suspension.md)
reviews a private workspace's saved head and lifecycle revision. It needs
an explicit management grant and server verification that every upload, scan,
download and collection claim is settled. Files, specifications and charges
remain retained.
Unknown outcomes pause file/specification writes; exact retry keeps its original
deadline, and status refresh sends no command. Confirmed metadata remains
readable. Content operations require an active workspace; restore is unavailable.

Model connections have their own tenant/project owner selector and permission
checks. Users can create metadata drafts, inspect them, and save immutable
revisions using the expected revision. Tenant administration does not require
project membership; model access does not require agent access. Managed and
self-hosted provider metadata remain unverified draft intent. These forms do not
stage credentials, contact providers, or activate connections. See the
[model draft guide](../docs/development/model-connection-drafts.md).
Project authors can review and disable a saved never-active connection with current
model authority. Create, revision and disable uncertainty share one metadata
barrier, while credential custody and status retain their separate ownership.
Confirmed disablement rejects stale reads and clears unsent secret input; it does
not claim credential cleanup. See [disablement](../docs/development/model-connection-disablement.md).

Uncertain agent, model and workspace creation leave opaque operation markers in one
closed creation registry in the existing session client, preventing a fresh create after owner navigation or access
refresh. Validated late success clears only its own marker; a denial on a later
retry does not prove that the original request had no effect. The guard is
in-memory and ends at sign-out, client disposal or full page reload.

Tenant Settings edits existing federation candidates and stages a secret once.
The input is cleared before sending. An exact original-operation-key lookup can
recover safe metadata after a lost response; generic detail cannot resolve that
uncertainty. JSON mutation redirects are refused, while logout retains its separate
redirect contract. See the [federation guide](../docs/development/federation-drafts.md).

Uncertain saves retain their payload and retry key in memory. Explicit retry
requires a valid server-advertised window, checked against both elapsed clocks;
page lifecycle changes revoke retry permission. Missing or expired timing,
conflicts and uncertain outcomes require checking the latest revision. Validation
rejections leave input editable. No mutation is automatically replayed.

Session credentials remain in Secure HttpOnly cookies; CSRF exists only in
memory. Query keys include principal, tenant, project and authorization
revisions. Scope changes cancel requests through body consumption, dispose
registered streams and remove prior cache data. Late results cannot repopulate
that scope. No browser persistence or automatic mutation retries are enabled.

Logout sends the same current contract identity as other mutations, without
adding an idempotency key. A `409 contract_mismatch` response offers **Reload
current access**. Reload obtains a fresh session bootstrap and preserves safe
form text in memory; it never repeats the rejected action. The user must invoke
any subsequent mutation explicitly. Missing or malformed identity is a separate
`422 invalid_input` response, not a release-reload signal.

## Development

Use the exact Node/npm support interval and dependency pins in `package.json`.
Run `make sync` from the application root (or `npm ci` and
`npm --prefix tools/openapi ci` here), then `npm run dev`. `npm run build` checks TypeScript and builds
with Vite. The local development server does not provide a fake login.

`npm run generate:contracts` regenerates the canonical OpenAPI types and the
transitive runtime schema subset. The generator has its own lockfile and
TypeScript 5.9.3 under `tools/openapi`; application TypeScript remains 7.0.2.
Generated schema properties and source identities are preserved exactly.

The independent foundation oracle owns first acceptance. Focused body-lifetime
regressions are in `src/lib/session.body.test.ts`; guarded logout and explicit
reload cases are in `src/lib/contract-identity.test.tsx`. These supplement the
unchanged full foundation oracle after it passes. This is local foundation
coverage; full browser journeys, accessibility qualification and production
release gates remain open.

## Tenant role definitions

**Settings · Tenant roles** provides current tenant administrators with reviewed
custom-role creation, edits and deletion, independent of the selected project.
Builtin roles are immutable. Permission choices are generated from the canonical
scope-specific catalog. Unknown commands share a session barrier with tenant
membership and assignments; their request bodies never enter Web Storage.
Confirmed changes refresh authority before further editing, including during
concurrent shell work. See the [custom-role guide](../docs/development/custom-access-roles.md).

Identity provider Settings also supports [reviewed disablement](../docs/development/federation-disablement.md).
The server verifies alternate-provider administrator authority. Activation and
disablement share a session barrier; a denied retry or provider read cannot
resolve an unknown command, and retry replies cannot extend its original lifetime.

The model configuration panel supports [reviewed draft disablement](../docs/development/model-configuration-disablement.md).
It binds confirmation and status reads to the saved revision/digest, fences older
reads, and retains an opaque unresolved-change barrier across navigation.
The control applies only to configurations with no active predecessor.

Project Settings presents the combined Project roles catalog with built-in and
tenant-custom provenance, role identifiers and displayed definition revisions.
Grant and revocation review preserve exact role and assignment identities when
names repeat. Assignments follow current definitions; see the
[project access guide](../docs/development/project-access-ui.md).
