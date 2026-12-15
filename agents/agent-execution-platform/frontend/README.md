# AEP + ASA web foundation

The React Router Data-mode application bootstraps current access through the
same-origin API. Project selection is explicit. Project creation displays a
pending receipt, without claiming an active execution environment. One mounted
foundation owns session and project state for persistent AEP and ASA navigation.
Project-selection overviews are `/execution` and `/support`; scoped destinations
are `/t/:tenantId/p/:projectId/execution` and `/t/:tenantId/p/:projectId/support`.
Foreign deep links do not select a project. Logout clears both areas. Users can
save agent drafts. Activation and execution remain pending.

## Inspect Runs

In an active project's Agent Execution area, **Load runs** requires both
`project.view` and `project.runs.read`. Case-linked Runs also require
`case.read`. Select **Groups**, then **Tasks**, then **Versions** for one
task to inspect its exact component versions, artifact SHA-256 values and
task bundle digest. The page shows cleanup separately from verification.
**Stop loading** interrupts the read without canceling a Run.

Each selection requests up to ten records. The next page replaces the
previous one. Returning to groups requests their first page again.
The client discards the page on access changes or when hidden. An
unavailable or inconsistent response clears the view. Local tests use
simulated responses. The Run service must still enforce object and
audience permissions before this journey can qualify.

## Project and tenant workflows

The scoped Agent Execution area loads the release-owned profile catalog only with
current `project.agents.read` permission. Users can preview the nine profiles or
choose Custom as a blank General starting point. Responses are schema-validated;
scope changes, logout and shared client invalidation clear previews and reject late
results. Profile selection grants nothing and does not save or activate an agent.
See the [profile catalog guide](../docs/development/agent-profile-catalog.md).

After editing a new draft, changing profiles or catalog pages asks whether
to keep editing or discard the draft. An unconfirmed save keeps the current
profile in place. Decision Advisor, Troubleshooter and Judge show their
requirements and role limits under **Specialist setup**. Expand **Release
profile details** to check the exact starting content and output contract.

Saved drafts can be listed, opened and revised through Purpose → Capabilities →
Review. Authors with model read access can also review prompt caching on an
already selected active model. A changed choice requires a fresh match to
the reviewed model and its permitted options. The editor preserves the
other settings and submits the exact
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
The saved draft supports a separate configuration check. Activation remains pending.

Both draft editors show an **Access and readiness** summary during Review.
It compares the request with the selected declared budget. A slow budget
response can finish on this step without moving keyboard focus. Saving
preserves the request, including values that exceed declared limits.
See the [agent draft guide](../docs/development/agent-drafts.md#review-access-and-limits).

When a saved draft revision or disable request is unconfirmed, use **Check
latest revision**. Reopening the same agent in the current session keeps
editing paused until a verified successor or matching disabled record arrives.
A rejected retry cannot clear the earlier uncertainty. See
[saved draft recovery](../docs/development/agent-drafts.md#saved-draft-webui).

From Capabilities, **Save tool setup** records where to return after visiting
project tools. If the outcome is unknown, **Check saved tool setup** reads the
current private record. The original editor can offer an explicit retry while
the server window remains open. After navigating away and back, only the check
is available. See [tool setup recovery](../docs/development/agent-tool-setup.md#browser-handoff-and-recovery).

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

Project Tools and Tenant Foundation share the
[candidate review](../docs/development/extension-installation.md#project-tools-and-tenant-foundation-interfaces).
The five steps describe the path from upload to the installation hold.
Review the target, unverified package and requested access before admission.
Keyboard focus moves to the review heading. **Edit candidate** returns to the
review control and preserves the form. A changed upload needs a fresh review.
Inventory refresh cannot settle an uncertain command.

Changing workspaces resets the file controls and any unsent suspension
review together. The [workspace suspension control](../docs/development/workspace-suspension.md)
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
The separate [credential panel](../docs/development/model-credential-ui.md)
checks the connection binding and sends a masked value once. Credential
and catalog admission require HTTP 202. Recovery checks use HTTP 200 and
preserve the original operation and staged generation. A changed listing
pauses edits and staging until the current revision is loaded.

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
The browser includes 208 foundation definitions, 29 additional controls
and six Run, group and task definitions. The 60 deployment-only definitions
are checked against the packaged server schema. Private approval and
deployment references fail
browser generation.
The recursive Case Jira JSON union uses a named TypeScript alias. The generator
retains the schema-derived union and replaces only its two self references;
an unexpected shape fails generation. This avoids recursive indexed-access
errors without weakening the generated type.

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
The [model editor](../docs/development/project-model-configuration-ui.md)
checks the active predecessor and credential generation on revision saves.
Refresh current detail after a changed list entry. An outstanding validation
still refers to the revision originally submitted. Each retry must stay
within the earliest advertised window.

Project Settings presents the combined Project roles catalog with built-in and
tenant-custom provenance, role identifiers and displayed definition revisions.
Grant and revocation review preserve exact role and assignment identities when
names repeat. Assignments follow current definitions; see the
[project access guide](../docs/development/project-access-ui.md).
