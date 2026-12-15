# Saved agent tool-setup context

The existing project agent API now implements `GET` and `PUT` on
`/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{id}/tool-setup`.
This stores the initiating user's place in an already saved agent draft. It does
not install tools, select capabilities, create a workspace or start execution.

PUT accepts the canonical `AgentToolSetupWrite`. It requires current
`project.agents.manage`, the exact saved draft revision and candidate digest,
and an independent `expected_setup_revision`. Use zero only when no saved context
exists. A successful write increments that user's setup revision and returns
`AgentToolSetupRecord`. The return step is always `tools_and_knowledge`.
GET requires current `project.agents.read` and returns only the initiating user's
record. A missing private record is 404. Advancing the draft does not hide the
old context: it remains readable for display, but another save must use the
current draft and setup revisions.

The shared mutation owner enforces origin, CSRF, contract identity and retry key.
Current permission is checked before receipt lookup and after lock waits. An
exact retry returns its original immutable response, including after later draft
or context writes; a changed request under that key conflicts. Exact integer
validation precedes retry lookup, so JSON floats cannot alias integer receipts.
The shared strict JSON parser rejects integers beyond its safe range with 400;
schema and exact-type violations return 422. Stale revisions or digests return
409. No context write or receipt survives a failed transaction.

Only `installation: null` is currently supported. A non-null installation first
requires current `project.tools.read`, then returns 503 because the genuine
installed inventory owner is not implemented. Neither a browser assertion nor a
quarantined upload supplies that authority. This boundary must be replaced at the
inventory owner before installed-version recovery can be qualified.

Migration 50 adds an initially empty table with tenant, project and principal
row-level security, forced for the table owner as well. Foreign keys retain the
actual immutable draft and principal. Runtime grants permit selection, insertion
and updates to revision/content fields; they permit neither deletion nor identity
rewrites. The migration does not reconstruct context from historical receipts.

Writers hold the agent head with `FOR SHARE`, read the immutable revision in a
new statement after any wait, then lock the private context for setup CAS. A
concurrent first insertion uses a uniqueness conflict to choose one winner.
These choices follow PostgreSQL's documented [row lock semantics](https://www.postgresql.org/docs/18/explicit-locking.html#LOCKING-ROWS)
and [row-security rules](https://www.postgresql.org/docs/18/ddl-rowsecurity.html).

The native HTTPS/PostgreSQL tests exercise original saves and recovery, immutable
retry, independent draft/setup conflicts, concurrent first and subsequent saves,
permission loss during waits, principal privacy, forced RLS, narrow grants and
transaction rollback. A timing-only gate holds an actual draft revision before
commit; setup must reject the stale draft or accept the newly committed one.
Migration tests start at version 49 and exercise late DDL failure, unchanged
history, empty context storage and idempotent upgrade. The historical checks
use the draft and setup SQL writers in a fixture project. The current login
requires human identity leases introduced at M62. A separate HTTPS check
creates a project and saves a draft and setup at M66, then verifies the
same stored row and full GET response after the ordinary M71 upgrade.
It makes no claim about creating a new project on M71.
Identity and roles are fixture setup. These tests do not qualify external identity
providers, installation, selection or Run execution.

## Browser handoff and recovery

In a saved agent's Capabilities step, **Save tool setup** first observes the
actor's private context, then saves the exact draft revision/digest with the
observed setup revision. A matching saved context needs no new mutation.
Unsaved edits and unresolved draft/check operations block the handoff; pending
setup locks the editor. Navigation requires a final 200 with a matching
record. The write response must advance the setup revision by exactly one.
The project tools page also checks for final 200 responses to both reads.

If the result is uncertain, **Check saved tool setup** reads the private
record without writing. A missing record, failed read, nonfinal response
or unchanged revision leaves the save unresolved. A newer revision rules
out another commit with the earlier expected revision. It can come from a
different editor. Compare the draft revision and candidate digest before
opening project tools. Review a different draft before saving again.

**Retry original tool setup** is available only in the original editor.
It sends the same body and key within the server's advertised window.
Later responses can shorten the deadline. A failed read cannot grant a
retry. A rejected retry still leaves the original save unconfirmed.
Hiding or leaving the page invalidates retry eligibility.

Navigation keeps only an operation marker and expected revision in the
session client, keyed by principal, tenant, project and agent. Refreshing
access to that scope restores the check. It cannot recover the request
body or key. Logout and client disposal clear this memory. After a full
reload, use the server record to recover the saved context.

**Open project tools** uses the project-scoped route
`/t/{tenant}/p/{project}/execution/agents/{agent}/tool-setup`.
It reuses the existing quarantine upload, identity-intent and connection
reservation components with their existing permissions. A browser reload asks
for explicit project selection and preserves the route only for the matching
authorized project. The route recovers both context and current draft from the
API; it never treats a browser URL as authorization or writes on load.

**Return to agent tools & knowledge** opens the exact saved agent at Capabilities.
Route headings receive focus on entry so keyboard navigation does not retain
the prior page's scroll position. Stale context is visible for recovery, but
setup controls stay hidden until the user reviews the latest draft and explicitly
saves a new context. Read-only access can recover context without setup controls;
access invalidation clears protected content and fences late responses.

The browser consumes the two canonical write/record schemas and their four-schema
reference closure. It rejects foreign tenant/project/principal/agent bindings,
unsafe revisions and unqualified non-null installation references. Shared session
transport supplies PUT with the same CSRF, contract, redirect and retry controls
as existing mutations. No browser credential or setup payload is stored in local
storage.

The local validation covers focused components, existing session/editor/project
regressions and a production Chromium/HTTPS/PostgreSQL journey at four viewport
widths. Fixture identity, grants, inert starting drafts and SPA static serving
are declared setup. Independent SQL checks exact context/draft revisions and
unchanged commands, workspaces and connections. The initial browser trial exposed
a route-focus defect during screenshot inspection; a focused regression and
fresh fixture replay validate the repair. This does not qualify deployed web
server routing, full authoring usability, installed-version selection or runtime
execution.

An additional offline Chromium trial simulates an uncertain PUT, a missing
record, recovery of an advanced revision and a round trip to project tools
at 320, 390, 1024 and 1440 pixels. Returning reloads the draft list before
opening the exact agent. The trial checks the single setup write, keyboard
focus, horizontal overflow and browser storage with synthetic API replies.

These are the saved-context subsets of S039/W-02-C141 and S104/W-06-C-WT.
Full authoring, installed tool recovery and program acceptance remain open.
