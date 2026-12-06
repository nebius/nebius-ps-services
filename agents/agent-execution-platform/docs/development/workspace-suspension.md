# Empty private workspace suspension

`POST /v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/lifecycle`
accepts the canonical `WorkspaceLifecycleCommand`. Initial support is limited to
`suspend` and `reject_if_active`, the current private owner, an active workspace
at lifecycle revision zero, and matching saved file head and lifecycle revision.
The owner needs an explicit custom-role grant of `project.workspaces.manage`;
project administration alone does not grant this permission.

The server verifies the initial owner membership and empty capability selection,
including its canonical digest, and rejects any quota, upload, attempt, file
revision, specification, assessment or acceptance history. Even a zeroed quota
row is outside this initial subset. A null visible head or expired upload does
not establish quiescence. There is no remote I/O or execution cancellation.

Migration 44 serializes suspension and all workspace child writes through the
workspace row lock. Existing services acquire tenant authority, workspace,
quota, upload, attempt and shared capacity locks in that order. An initial
membership insert uses a deferred check because membership makes its workspace
visible under row-level security. Direct SQL lock inversions can abort through
deadlock detection; they cannot bypass the lifecycle fence. Shared capacity is
not changed or required to be globally empty.

Suspension atomically stores an immutable scoped operation/fence, exact
audit/outbox records, the admission receipt, and retained metadata with state
`suspended` and lifecycle revision one. Deferred constraints reject incomplete
fences and journals. The head cannot be reset, deleted or created already
suspended. Existing active file/specification head updates remain supported.
Migration checks all predecessor lifecycle states and rolls back on unknown
states or partial DDL failure.

The HTTP 202 body is a terminal `WorkOperation` with kind `workspace_lifecycle`,
originating operation `change_workspace_lifecycle`, the exact workspace target,
original principal and canonical project work-operation Location. The status
GET requires current management permission and private ownership. Original
authority is rechecked after waits and on replay. Metadata, owner membership
and capability-selection reads remain available after suspension.

The browser reviews the saved head and revision, then sends one explicit
command. Its in-memory per-workspace marker prevents file and specification
mutations while the result is unknown, including post-await upload and save
continuations. Existing file custody and specification uncertainty are retained.
An unknown lifecycle command conservatively blocks project-wide specification
commands; definite settlement releases that cross-workspace uncertainty barrier.
Exact retry retains the original deadline, key and mounted request. A denied
retry or metadata read cannot resolve an unknown command. Exact late
acknowledgements settle only their own marker, and a confirmed suspension remains
a writer fence across navigation and access refresh. Browser storage is unused.

The UI requires the exact succeeded receipt and fresh suspended metadata before
reporting completion. Read epochs and remembered state/revisions prevent an old
active response from reopening writers. Status refresh does not resend the
command. Restore is not yet available in this subset.

Native tests cover HTTPS admission/replay/status, stale commands, current
authority, expiry after lock waits, rollback, competing writers, SQL fences and
migration rollback. Frontend tests exercise explicit review, unknown outcomes,
retries, late acknowledgements, canonical Locations, permission loss and stale
metadata. These are local source checks; full SLICE-141/W-07 acceptance, populated
workspace suspension, Run/lease quiescence, cancel-and-drain, archive, restore,
deletion and deployment qualification remain open.

The frozen local browser trial binds 1,524 source/build files. Ordinary login,
explicit review and confirmation produced one HTTP 202 operation. Independent
SQL verified the suspended head, exact audit/outbox/receipt and unchanged child
history; status read and a refused fresh duplicate changed no state. At 390
pixels the UI had no overflow, WebStorage values or page errors. The exact
browser/API/database resources were independently verified closed. The final
source checks pass 75 focused native cases, 43 existing metadata cases, 45
historical migration cases and all 2,626 frontend tests. Initial failing trials
remain distinct from the corrected results.
