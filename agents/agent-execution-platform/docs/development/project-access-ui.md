# Project-owned groups and roles

Select a project, then open **Settings · Groups and roles**. The route requires
the selected tenant/project and current project.access.manage. A deep link
never selects another project implicitly. The panel discovers project-owned
groups, builtin and tenant-owned custom project roles and their assignments through the existing access
APIs. It can create or rename groups, grant or revoke a discovered role, and
add or remove a discovered person from a selected project-owned group.
Permissions are shown before an explicit grant or revoke.

These lists do not describe inherited or effective access. Group deletion,
tenant administration and role-definition editing are outside this panel. Group and role
names can repeat; read-only identifiers appear in details beside discovered
names for disambiguation. The Project roles catalog distinguishes built-in roles
from tenant custom roles. Discovery, grant review and assignment/revocation
details show role type, exact role ID, project scope and displayed definition
revision. Assignment ID/revision remain separate. Assignments follow the current
role definition; the displayed role revision is not a command precondition or
revision pin. Custom definition editing stays in tenant Settings. There is no raw-ID input or ID-only selection.

## Current access and bounded discovery

Each catalog requests 50 items per page. Next-page navigation remains available
through the server's final page; only the current page and at most 200 recently
discovered names per group/role catalog are retained. Selected review records are
also bounded. An assignment whose group or role name is unavailable cannot be
revoked from that row until its names are discovered. Partial discovery is
labelled explicitly and does not imply a complete access inventory.

After an explicit successful next-page request, focus moves to that catalog's
heading before the new results. The heading describes the current page count
and whether more results remain. The same behavior applies to member paging.
Initial loading, refreshes, failed reads and scope changes do not move focus;
if the reader moves to another control while loading, that control keeps focus.
Long identifiers and permission names wrap within the panel on narrow screens.

Every response is validated against the generated canonical schema and checked
for exact tenant/project ownership, current-tenant project role scope, opaque identity,
safe integer revision, distinct page identities and cursor progress. The adapter
checks the exact requested name, group/role identities, initial revision or CAS
successor and receipt Location. Location is acknowledgement metadata, not an
invented group-detail or assignment-status GET endpoint.

A confirmed mutation refreshes the session, clears the selection and restarts
all catalog cursors. Select a freshly discovered group again to read its current
members; the prior receipt does not automatically reselect a group.
The original receipt confirms its command; it does not establish current
membership or permission. Loss of authority clears protected views and the
existing session epoch rejects late responses. The backend protects the final
usable administrator, but its generic conflict response does not identify that
particular cause.

## Members of the selected group

Select a named project-owned group to load its existing members, with at most
50 rows per page and forward continuation. Members retain their current names
and read-only identity details, including suspended people and people whose
identity provider is disabled. The client does not infer eligibility from that
list or filter existing members by candidate rules. Duplicate names remain
separate opaque identities; name changes do not change membership CAS revisions.

Candidate discovery requires an explicit literal name search of 3 through 120
Unicode characters, with at most 20 results. Whitespace and wildcard characters
are preserved literally. Results are currently eligible tenant identities,
not a complete directory or proof that a person is absent from a partial member
page. There is no raw-ID entry or account/provider lifecycle control.

Review a named candidate before **Add member**, or a named current row before
**Remove member**. Both use the same parent command/retry owner as group and role
changes. Add sends `member: true` and `expected_revision: 0`; an existing member
outside the current page may conflict. Remove sends `member: false` and the exact
selected membership revision. The receipt names the group and its exact members
Location. A re-add may return revision 3 or higher because tombstones retain
history; removal must return the exact safe successor. User identity and intent
are correlated through the retained command, not invented receipt fields.

The selected group, literal query/cursor and current session bind each read.
Group, catalog and authority changes clear member/search views and selections;
query edits clear candidate results and selection. Owned reads are aborted and
late results discarded. Read-only discovery never clears an uncertain command.
After a confirmed change, fresh access/catalogs and manual group re-selection
establish the current member page; there are no optimistic permission updates.

## Unconfirmed commands

All six mutations share the existing session creation registry's closed
project-access barrier. Original nonsecret body, key and observed retry window
remain only in the mounted editor. An explicit retry preserves the exact body
and key, checks both elapsed clocks, and requires a valid advertised window.
Missing, expired or lifecycle-invalidated windows disable retry. There is no
automatic resend, browser persistence or new operation-discovery endpoint.

Unknown, malformed, conflicting and server-error responses keep the barrier.
An exact validated success resolves it. A definite first-request rejection can
resolve a command that has never become uncertain; a later retry denial cannot
erase an earlier unknown send. In particular, current authorization is checked
before backend receipt lookup.

Navigation and access refresh discard the editor body/key but retain the
session-owned barrier, allowing current reads while blocking new commands.
Matching names or refreshed assignment lists never resolve the original command.
Explicit logout/disposal ends the local session registry; a full reload does not
prove the prior outcome and does not offer automatic recovery.

## Validation boundary

Focused tests use the actual session client with HTTP doubles and cover all six
commands, exact receipts, scope/permission denial, current access refresh,
duplicate names, paging beyond the name-cache bound, unresolved joins, CAS
conflicts, original-key retries, expiry, navigation, logout and late responses.
The additive validator closure preserves all 123 previous runtime definitions,
adds only the three membership roots and two transitive definitions (128 total),
and retains the original prompt-cache and specialist inventories. Membership
checks cover long Unicode names, duplicate names, bounded pages, tombstone
re-adds, malformed/foreign responses, exact retries across group/query changes,
current-authority teardown and self-removal.

Run the focused UI checks from frontend:

    npm run test -- src/ProjectAccess.test.tsx src/lib/project-access.test.ts \
      src/lib/session.mutation.test.ts --maxWorkers=1
    npm run typecheck
    npm run build

These tests and generated assets establish local client behavior. They do not
establish actual API/PostgreSQL browser integration, deployment qualification,
complete IAM delivery or a recovered outcome for an earlier unknown command.

A separate frozen production build passes the actual local HTTPS/API/PostgreSQL
browser sequence: create/rename group, grant role, add/remove/re-add member and
revoke role. Seven commands, ten same-cookie teammate reads and eight independent
SQL snapshots verify exact membership revisions, authority changes and journals.
Reload, 390px layout and empty browser storage checks pass. Independent review
binds 1,027 historical source files, 84 build inputs and three served assets;
this is not a claim about every later source revision.

Four allocation admission checks pass. Exact recorded API, Node, PostgreSQL,
volume, fixture-directory and cookie resources are absent. The launch Docker
endpoint was not recorded; unchanged local context supports attribution.
Successful bound Playwright closes establish browser closure without a separate
Chromium PID-absence claim. The fixture covers one project with an administrator;
minimum permissions, complete IAM and deployed qualification remain separate.

The mixed-role discovery and review contribution additionally passes 192 focused
UI/adapter/session checks and 42 native project/custom-role checks. A frozen
production build used the actual local HTTPS API and PostgreSQL to distinguish
a built-in and custom role with the same name, grant the exact custom identity,
and revoke that exact assignment. The UI showed custom definition revision 2
separately from assignment revision 1. Independent SQL observed two matching
project audit/outbox/receipt transitions and unchanged custom definitions,
tenant journals, groups and memberships. At 390 pixels there was no overflow,
Web Storage state or page error. The synthetic administrator and empty target
group were fixture setup; effective permissions and complete IAM qualification
are not inferred from this display trial. All fixture resources were independently
confirmed closed.
