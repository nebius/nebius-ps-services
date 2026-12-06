# Workspace specification review in the Web UI

The Specification drafts panel appears within Files on the existing project
Agent Execution workspace view. Workspace discovery and source selection use
`project.workspaces.read`; listing separately requires
`project.specifications.read`, and proposal creation separately requires
`project.specifications.write`. Workspace write permission is not required to
propose a specification over already saved files. Private membership and current
session authority remain server-owned.

Choose New specification draft after loading a committed Files revision. Select
requirements and design from its complete manifest and enter ordered acceptance
IDs. Named aliases refer to one artifact choice; both documents may use the same
artifact. No document type or purpose filter is introduced. Review the exact
source and declarations, then save. Uploaded or scan-ready files are unavailable
until published in a saved revision.

A draft stays pinned when the Files head changes. Starting a new draft explicitly
selects the newly observed source; an unresolved submission blocks that action.
The proposal editor has no historical-revision picker and never infers latest.
Creating a proposal does not move either workspace head. Current list projections
show draft, ready, accepted or superseded independently of historical creation
receipts.

Only an HTTP 201 receipt can confirm creation. It is checked against the exact
scope, original source and selected
trusted document hashes, ordered acceptance IDs and canonical semantic digest.
Its Location must identify the exact specifications collection, not a detail
route. List summaries show only fields actually returned by the current API;
original artifact/file references cannot be reconstructed from matching hashes.

One existing session creation marker conservatively pauses new specification
commands across the current principal/tenant/project when a save is uncertain.
Only the mounted editor retains the original request body/key and advertised
retry window. Retry same specification save sends that exact intent explicitly.
No automatic resend, invented deadline, replacement key or remount reconstruction
is allowed. Similar or missing list results, newer file heads and denied retries
do not resolve prior uncertainty. Navigation and access refresh preserve the safe
marker; logout/disposal clears it. Teardown removes protected fields and pages and
aborts pending work. The session transport remains the only fetch/epoch owner.

Select a proposal to read its immutable final assessment, if one exists. A missing
assessment does not resolve an uncertain command. Load exact readiness preview is
an explicit read, pinned to that proposal's revision and digest. It displays
server-extracted identities and excerpts, without parsing links or evaluating
semantic completeness in the browser. Both downloads resolve the exact historical
source revision and match file, artifact and digest; the current Files head never
substitutes for it. Downloads use the existing bounded verified transport, with
object URLs revoked after the click or on teardown.

The human chooses every requirement disposition and supplies required rationales,
replacement requirements, questions, answers, external normative dependencies and
review statement. None is preselected or auto-attested. Reference controls offer
only named server facts bound to their document and exact byte span, including
distinct occurrences of duplicate IDs. No raw offsets or JSON editor is exposed.
The command preserves entered text and order and checks Unicode, count, text,
anchor and 64 KiB limits. Without a named source anchor, final submission is
disabled and source correction requires a new proposal.

Submitting requires explicit confirmation that the final assessment is immutable.
A blocked or mistaken assessment cannot be edited or resubmitted; correction opens
the existing new-proposal editor without issuing a command. Stored assessments
are read-only. Assessment acknowledgement requires HTTP 201, the canonical
assessment-detail Location, exact proposal/preview/reviewer identities, canonical
digest and the original submitted review with its bound anchors.

Accept specification is a separate explicit decision requiring
`project.specifications.accept`, independently of specification write permission.
It uses the exact clear assessment and a fresh metadata read for the nullable
accepted-head CAS. A newly rejected conflict refreshes state without rebasing or
resending. An uncertain command retries only its original body, key and server
window; subsequent denials and reads never clear it. Acceptance acknowledgement
requires HTTP 201 and the exact historical accepted record at the specifications
collection Location. Dedicated metadata and list refreshes then show current
heads and projections. File publication callbacks are not reused. Acceptance
grants no Run, activation, execution or implementation-completion authority.
If the follow-up metadata read fails after acknowledgement, the settled command
stays settled. Explicit Refresh specification drafts reloads parent metadata
before the first list page, recovering the displayed accepted head without
another acceptance command.

The panel owns all requests, permissions, receipts and uncertainty. The local
`WorkspaceSpecificationReview` components render the bounded human editor and
read-only assessment using explicit typed props. They own no network or session
state. Forms remain mounted-only and are cleared on selection, navigation and
authority teardown; no browser storage is used.

Focused component and adapter tests use synthetic transport with an independently
constructed semantic digest. They cover exact scope/source/receipt and Location,
Unicode/bounds/order, aliases, independent permissions, unknown outcomes, exact
retry, head changes, teardown and pagination. Files/metadata integration tests
retain existing behaviors and exercise committed-source and permission wiring.
Runtime roots and session CreationKind come from the separately reviewed shared
producer. The original proposal-only delivery had 135 focused cases and separate
type, generation, lint, formatting and Markdown proof. The readiness increment
adds synthetic preview, immutable review, independent acceptance, exact retry,
pinned-source download and metadata-refresh checks. Its current test results are
reported with the source-bound handoff. The separately verified migration-17
backend includes upload/scanner-to-proposal proof; these component tests do not
qualify the readiness backend, a combined browser workflow or execution readiness.
