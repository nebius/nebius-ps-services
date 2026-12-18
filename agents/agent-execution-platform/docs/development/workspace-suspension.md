# Private workspace suspension with retained content

`POST /v1/tenants/{tenant_id}/projects/{application_project_id}/workspaces/{workspace_id}/lifecycle`
accepts the canonical `WorkspaceLifecycleCommand`. Current support is limited to
`suspend` and `reject_if_active`, the current private owner, an active workspace
at lifecycle revision zero, and matching saved file head and lifecycle revision.
The owner needs an explicit custom-role grant of `project.workspaces.manage`;
project administration alone does not grant this permission.

The server verifies the initial owner membership and empty capability selection,
including its canonical digest. Retained file revisions, specification drafts,
assessments and accepted heads are supported. The current subset permits these
upload states only:

<!-- markdownlint-disable MD013 -->

| Upload history | Required durable evidence |
| --- | --- |
| Retained original | Verified object custody, quiescent writer, cleaned scan, positive scanner quiescence, existing reserved or retained charge |
| Collected original | Deleted state and released charge, no committed file/reference, settled scan or never-started scan, plus the collector's never-sent proof or settled exact deletion attempt |
| Every attempt | Released with positive worker quiescence and spool cleanup, including recovery, download and collection |

<!-- markdownlint-enable MD013 -->

An empty quota row is harmless. A null head, expired admission, zero quota total,
terminal scan result or elapsed attempt deadline does not establish quiescence.
Unsent admissions must be settled by their existing collector before suspension;
unknown writers, incomplete cleanup and retiring collection refuse the command.
There is no remote I/O, refund or execution cancellation during suspension.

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
Migration 44 checked predecessor lifecycle states and initially admitted only
empty workspaces. Forward migration 48 replaces that admission predicate and
the deferred empty-head condition, while preserving exact previous-head guards,
forced RLS, narrow function permissions and every child-write fence. It preserves
all prior rows and rolls back on partial DDL failure.

The transition changes only lifecycle state/revision. Every file/specification
head, immutable revision, custody record, quota counter and completed attempt
remains unchanged. Unreferenced completed originals stay retained and charged.
Metadata, membership and capability reads remain available; content reads and
writes require an active workspace. Restore is not implemented in this subset,
so suspension is not a way to release storage. General Run/lease quiescence,
shared workspaces, cancellation/drain, archive and deletion remain separate work.

The fresh-snapshot predicate follows PostgreSQL's
[VOLATILE function visibility](https://www.postgresql.org/docs/18/xfunc-volatility.html)
after the shared
[row lock](https://www.postgresql.org/docs/18/explicit-locking.html).

The HTTP 202 body is a terminal `WorkOperation` with kind `workspace_lifecycle`,
originating operation `change_workspace_lifecycle`, the exact workspace target,
original principal and canonical project work-operation Location. The status
GET requires current management permission and private ownership. Original
authority is rechecked after waits and on replay. Metadata, owner membership
and capability-selection reads remain available after suspension.

The browser keys the details panel by workspace. A change of selection
resets file controls and any unsent review together. The suspension
control reviews the saved head and revision, then sends one explicit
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

## Retained-content verification

Three native HTTPS/PostgreSQL/versioned-object-store trials use the real
source-bound scanner. They create and accept a specification with retained
originals, and independently exercise both never-sent and exact-version
collection before suspension. SQL and passive provider observations confirm
unchanged child rows, file/specification heads, object versions and charges.
The collection trials use a scoped eligibility-clock fixture; they do not prove
naturally elapsed retention time.

Thirty-five focused database cases cover unresolved claims, all attempt purposes,
positive cleanup, no-send collection, uncertain deletion and lock ordering.
Two M48 cases prove populated upgrade, rollback and idempotency; three M44 cases
retain the historical boundary. All 21 existing lifecycle cases and ten focused
browser-consumer tests pass. The browser retains the reviewed file head for
populated workspaces. General Run/lease quiescence, archive, restore, deletion,
shared workspaces, full workspace acceptance and deployment qualification remain
open.

## Historical empty-workspace verification

The original M44 native tests covered HTTPS admission/replay/status, stale
commands, current
authority, expiry after lock waits, rollback, competing writers, SQL fences and
migration rollback. Frontend tests exercise explicit review, unknown outcomes,
retries, late acknowledgements, canonical Locations, permission loss and stale
metadata. Those results qualified only the empty private subset. The retained
content extension and its evidence are described above; the broader qualification
limits remain in force.

The frozen local browser trial binds 1,524 source/build files. Ordinary login,
explicit review and confirmation produced one HTTP 202 operation. Independent
SQL verified the suspended head, exact audit/outbox/receipt and unchanged child
history; status read and a refused fresh duplicate changed no state. At 390
pixels the UI had no overflow, WebStorage values or page errors. The exact
browser/API/database resources were independently verified closed. The final
source checks pass 75 focused native cases, 43 existing metadata cases, 45
historical migration cases and all 2,626 frontend tests. Initial failing trials
remain distinct from the corrected results.
