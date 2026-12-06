# Tenant membership settings

`/t/:tenantId/settings/members` is available through **Settings · Tenant members**
for an active session with `tenant.access.manage`. The route must match the
current tenant. No project selection or project permission is required.

The panel creates and renames tenant-owned groups, manages their builtin and tenant-owned custom role
assignments, lists current member pages,
and finds eligible people matching an explicit literal name search. Group and member
pages request 50 entries; searches accept 3–120 Unicode characters and request
at most 20 results. Names are primary, with read-only identifiers to distinguish
duplicates. A page or candidate search does not establish absence or effective
rights. Tenant groups must have a tenant owner and a null project identifier.

The shared member view moves focus to its heading after successful **Next
members**, with the current page summary available as its description. Failed
reads, changed groups and readers who moved elsewhere retain their focus.
Member names and identity details wrap on narrow screens. This behavior does
not change tenant catalog navigation or membership authorization.

Create and rename require an explicit review. Names contain 1–512 Unicode
characters without NUL; spaces are preserved without trimming or normalization.
The browser input allows up to 1,024 UTF-16 units so every valid 512-scalar name
fits; the adapter enforces the scalar limit before review. Create sends `{name}`
and requires a tenant group at revision one. Rename sends
`{name, expected_revision}` from the selected group and requires the same group
at exactly its next safe revision. Returned names and ownership must match the
reviewed intent. Both responses require the exact canonical tenant group
`Location`, with each identifier independently percent-encoded. Historical
replies settle only their original command; a fresh catalog establishes the
current name and requires a new selection.

The backend producer must supply the canonical quoted `Location` for create,
rename **and existing membership** responses before combined API/browser
acceptance. Older raw membership Locations are not accepted through a separate
compatibility path. The backend owner supplies the corresponding public-header
and generated-consumer handoff.

Adding a selected candidate submits `expected_revision: 0`; the confirmation
may report a later positive revision when a removed person is re-added. Removing
a listed member uses that exact membership revision and requires the receipt to
advance it by one. Both commands validate the receipt's group and exact tenant
member-resource `Location`. A receipt confirms the original command, including
historical retries; it does not describe current membership or current access.

After confirmation, Foundation refreshes the existing session client with
`bootstrap(null)`, clears the selected project, publishes current tenant
authority, and lets the panel reload current groups. Project discovery is an
independent optional read. A failed tenant refresh leaves changes paused and
propagates the failure to the panel. Project access keeps its existing refresh
behavior.

All six actions share one closed command union, pending intent, and send/retry
owner. An unknown create, rename, add, remove, grant or revoke blocks every new action.
The session owner's distinct `tenant-access` outcome marker is scoped to the
principal and tenant, independent of project selection. Original command bytes,
idempotency key, and the server-observed retry window remain only in the mounted
editor. A retry sends the exact original command and key. Navigation, refresh,
visibility changes and session teardown invalidate that retry opportunity; no
automatic replay or browser storage is used. An unconfirmed command continues
to block new changes after remount. Reads, conflicts and denied retries do not
resolve it. Signing out or disposing the session clears its local state; a full
reload does not claim durable outcome discovery.

`GroupMembersView` is a stateless presentation shared with project access. Each
controller owns its scope, reads, commands and uncertain outcome. The existing
session client remains the sole transport and epoch/abort owner. The tenant
adapter validates bounded DTOs and scope before rendering or command submission.

## Tenant group roles

Select a tenant-owned group, then load the role and assignment pages explicitly.
Roles come from `GET /v1/tenants/{tenant_id}/access/roles`; assignments come from
the existing tenant-wide `/access/role-assignments` catalog. The assignment view
shows only the selected group's entries on that page. It does not claim that
an empty page means the group has no assignments. Unknown, foreign-tenant and platform
roles cannot be selected, and project-owned groups remain outside this panel.

A tenant role uses an explicit tenant scope with a null project. A project role
needs a named same-tenant target selected inside this panel from the paged
`GET /v1/tenants/{tenant_id}/projects` response. The existing API exposes all
projects under `tenant.projects.manage` and otherwise only visible projects.
`tenant.access.manage` alone does not widen that discovery. No raw project ID
input or new project-read permission is introduced, and this target selection
does not change Foundation's content project. Empty or unavailable project
choices leave tenant role selection usable. A project assignment whose name
cannot currently be resolved cannot be granted or revoked here. Returned project
status is displayed; no deployment-readiness or active-only rule is invented.

Each catalog requests at most 50 entries. Forward paging is explicit, with no
automatic full traversal. The selected group supplies its current name; role and
project maps retain at most 200 recently discovered records each. An evicted or
unresolved name disables its action until a relevant page is loaded again.
Selecting a different group or refreshing authority clears the role/project
maps, pages, cursors and reviews. Late or aborted reads cannot restore them.
Failed role/project continuations also discard the affected retained names;
a rejected cursor cannot leave a revocation enabled from an older page.

Grant review shows the named group, role permissions and explicit target scope.
The response must match the exact group, role, tenant and scope, carry a valid
server-generated assignment identity and revision one, and supply the exact
component-quoted assignment `Location`. Revoke review pins the original named
assignment and its revision; the response must identify that same assignment at
exactly the next safe revision. Its `Location` is the assignment resource without
the `/revoke` suffix. No assignment detail endpoint is assumed.

The server owns current authorization, duplicate checks and administrator
protections. A generic conflict does not establish which check failed.
Historical command replies settle only the original intent. They do not replace
a later regrant's new identity or describe current access. Confirmation refreshes
`bootstrap(null)` and current groups; a fresh group selection and catalog reads
establish the current view. Refresh failure leaves editing paused. The role view
is stateless; the existing tenant controller and session transport own all reads,
commands, retries and unknown outcomes.

Focused tests cover permission and tenant isolation, paging, duplicate names,
Unicode names and searches, cancellation, exact create/rename/add/remove
responses, historical replay followed by newer current names, cross-action
uncertainty, original-key retries, remounts, current-authority refresh and
selected-project clearing. Existing
project membership tests remain unchanged and exercise the shared view. These
are component/transport tests with synthetic API responses, not proof of a live
backend, external identity provider or effective-rights calculation.

Role tests also cover restricted named project discovery without a content
project switch, explicit tenant/project scopes, exact receipt and Location
bindings, invalid catalogs, bounded name eviction, late responses, authority
refresh, historical revoke followed by new-ID regrant, and the shared six-action
uncertainty barrier. The existing membership/group cases remain intact.

Tenant group deletion, role-definition editing, user-directory management and account
status are outside this increment.

## Local browser qualification

A separately frozen membership candidate passes the actual browser, HTTPS API
and PostgreSQL add/remove/re-add workflow against an existing tenant-owned group.
Three original commands return revisions one, two and three. Four same-cookie
teammate session checks observe pending, active, pending and active access.
Four independent database snapshots verify the tenant and affected principal
increments, unchanged project revision, three receipts and audit/outbox pairs,
and one denial. Independent review verifies 48 artifacts, 1,044 source files,
89 frontend inputs, three assets and exact owned-resource cleanup.

All four allocation checks admitted that trial. Earlier selector failure and
resource denials remain separate evidence. Its administrator fixture has broader
rights, and its source predates group editing and later contract changes. This
does not qualify minimum-role sufficiency, group editing, role controls, corporate
SSO, deployment or complete IAM. The combined editor has the separate qualification
below; the older trial is not relabeled as covering its later source.

A subsequent frozen production build and combined trial pass nine actual browser
commands: create and rename a group, grant a tenant role, add/remove/re-add a
member, revoke the tenant role, grant a project role and revoke that project role.
Nineteen same-cookie teammate reads observe the corresponding current access.
Ten independent SQL snapshots cover 56 tables and verify tenant epoch 2 to 11,
selected-project epoch 1 to 3, six affected-principal increments, group revision
two, membership/tombstone revision three, nine original receipts and audit/outbox
pairs, and three denials. No fixture operation performs these product steps.

Independent review verifies 45 artifacts, all 1,060 source files, 90 frontend
inputs, three assets and the exact assets served to the browser. All four actual
allocation checks admitted the trial. Browser/process/container/volume and
protected fixture cleanup is independently confirmed without product-state
intervention. The existing build-size warning and earlier trial evidence remain.
This is local single-project proof with a broad administrator, not minimum-role,
second-project isolation, last-administrator, suspension, corporate SSO,
deployment or complete IAM qualification.

Role definitions are managed separately in [Tenant roles Settings](custom-access-roles.md).
An unresolved role-definition command shares this panel's tenant-access barrier:
membership and assignment changes remain paused until its outcome is confirmed.
A list refresh does not resolve an earlier command.
