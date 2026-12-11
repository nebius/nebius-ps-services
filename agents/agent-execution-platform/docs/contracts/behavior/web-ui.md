# Web UI and agent workspace

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Normative experience contract, edition 1.35. C-12 (`web`) owns presentation;
C-13 (`api`) and existing domain owners own all authority and durable state.
This is a selected design, not a delivered application. The
[research record](../research/web-ui-2026-11-13.md) distinguishes documented
library behavior from unmeasured product fitness. The
[visual study — excluded source artifact](../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) uses only synthetic examples.

## Contents

- [Outcome and scope](#outcome-and-scope)
  - [Capability and workload boundaries](#capability-and-workload-boundaries)
- [Information architecture](#information-architecture)
- [Visual language and layout](#visual-language-and-layout)
- [Primary journeys](#primary-journeys)
- [Run workspace](#run-workspace)
- [Approval and outcome review](#approval-and-outcome-review)
- [Frontend technology decision](#frontend-technology-decision)
- [State, API and streaming contract](#state-api-and-streaming-contract)
- [Accessibility and content safety](#accessibility-and-content-safety)
- [Performance and operations](#performance-and-operations)
- [Acceptance and implementation handoff](#acceptance-and-implementation-handoff)
  - [/plan handoff](#plan-handoff)
- [Agent creation and tool assignment — edition 1.38](#agent-creation-and-tool-assignment--edition-138)
- [Prompt caching beside model selection — edition 1.39](#prompt-caching-beside-model-selection--edition-139)
- [Built-in specialist journeys — edition 1.40](#built-in-specialist-journeys--edition-140)
- [Current authoring amendment — edition 1.41](#current-authoring-amendment--edition-141)
- [Current contract completion](#current-contract-completion)

## Outcome and scope

The interface helps a person understand what an agent is doing, supply missing
information, control its scope, review a consequential action, and assess the
result against evidence. Conversation is one part of this workspace; durable
work, decisions and artifacts remain directly navigable.

Primary users are agent operators, agent builders, independent approvers,
support investigators and project/tenant administrators. These are journey
personas, not new IAM roles. Actual entitlements come from the existing
[permission catalog](identity-and-access-management.md). A person may have
several personas without acquiring the union of their permissions implicitly.

Assumptions: authenticated business application; desktop is the primary authoring
surface; mobile must support triage, input, approvals and cancellation; English
is the first content locale; no public SEO, offline business writes or realtime
co-editing requirement. Team staffing and concurrent browser counts are unknown.
The 10,000 active-agent execution target is not a browser or active-user benchmark.

### Capability and workload boundaries

| Workload | Frozen behavior class | UI responsibility and acceptance |
| --- | --- | --- |
| Navigate, filter, configure, authenticate, authorize, approve, cancel, download | Deterministic code | Typed commands and authorized projections; no model decides privileges or button availability. |
| Existing extraction, classification and embedding jobs | Direct model call | Show bounded job status and provenance through their owners; no extra browser model client. |
| Admission, waits, review, verification, publication and recovery | Deterministic workflow containing explicit model calls where already specified | Display actual phase/receipts and unresolved outcomes; Temporal remains progression owner. |
| Research, investigation and repair with observation-dependent next steps | Bounded agent | Present goals, observable actions, evidence and controlled input; existing SDK coordinator remains execution owner. |

These classifications reuse the main design's frozen execution classes. This
amendment adds deterministic experience/API behavior, not a new autonomous
assistant, agent topology or model route. Existing budgets, source retention,
classification, tenant isolation, model pins and evaluation gates apply to each
workload. Browser delivery and accessibility are additional gates, never
substitutes for AI quality, containment or effect verification.

## Information architecture

The integrated AEP+ASA system keeps **AEP · Agent Execution** and **ASA · AI Support**
persistently reachable within one authenticated shell and selected tenant/project.
Neither section requires a product switch or another login. Agent Execution contains Workspaces,
Agents, Runs and Automations; AI Support Agent contains its case navigation.
Overview, Models, Tools & Connections, Knowledge, Activity and Settings remain
shared. The [workspace contract](cloud-workspaces-and-automation.md) owns the new
journeys and semantic interfaces. This changes the prior flat information
architecture; existing synthetic HTML previews retain that earlier study and
are not implementations of this amendment. No runtime route alias is introduced.
Tenant/project/environment context remains visible; platform administration
visibly leaves project scope.

The [ASA/AEP API boundary](asa-aep-api-boundary.md) gives each area its own
backend owner within this shared shell. Support calls the Case API; it never
calls agent authoring or provisions a Run itself. ASA users create tickets and
contribute information without an agent, team, model or preset selector. A
separately authorized user can navigate to AEP to author definitions and operate
Runs; do not duplicate that editor in Support or label a project-wide agent
catalog as Support-only. Shared navigation conveys no additional permission.

The shared foundation mounts one session owner with nested area routes.
`/execution` and `/support` are project-selection overviews with no project data.
Project areas use `/t/:tenantId/p/:projectId/execution` and
`/t/:tenantId/p/:projectId/support`; switching
areas preserves current scope, while foreign deep links require explicit project
selection. Logout clears both areas. Unavailable workflows show truthful pending
capability states without calling unimplemented APIs.

Support ticket intake and metadata detail:

Use a dedicated Support page for manual ticket intake and ticket metadata.
The project route is `/t/:tenantId/p/:projectId/support`; an authorized ticket
link uses `/t/:tenantId/p/:projectId/support/cases/:caseId`. Keep `/support` a
project-selection overview. Preserve a ticket locator only after fresh session
bootstrap confirms the exact selected tenant and project. A scope change drops
that locator; a deep link never silently changes project or supplies authority.
Support does not mount shared agent, model or native-integration editors.

Manual intake uses `chat.use` and sends only `message` and
`application_project_id` to `POST /v1/cases`. The backend retains its optional
source-binding input; the browser does not invent a source-discovery API or
selector. Accept admission only from a schema-valid `202 CommandReceipt` and
matching `/v1/commands/{command_id}` Location. Keep the original body, key and
server retry window for an explicitly requested retry. Maintain project-scoped
unconfirmed-creation metadata across navigation and access refresh; ambiguous
responses, expiry, denial and unrelated successful reads do not settle it.
A confirmed admission remains confirmed if subsequent detail loading fails.

Refresh a receipt only through an explicit authorized command read. Ticket
metadata uses `GET /v1/cases/{case_id}` with separate `case.read`, exact object
and project checks, response validation and stale-response fencing. Nullable
Run fields mean a ticket can exist without execution. The Case projection has
no message, title or conversation history: display its returned metadata without
presenting an input echo as a loaded transcript. No list endpoint is implied.
Unavailable backend routes remain visibly unavailable. Mocked frontend checks
prove client behavior only; real API and browser journeys remain separate gates.

The scoped Agent Execution area exposes release profile browsing and previews
through the existing `list_agent_profiles` API. It requires explicit matching
project selection and `project.agents.read`. The shared session client owns
requests; schema validation and teardown fencing prevent stale profiles after
scope changes, denial or logout. Selection retains the profile revision/digest
in memory only. Custom is blank General authoring, not a tenth release profile.
Durable agent save/check/activate remains pending.

Frontend routes use `/t/:tenantId/p/:projectId/...`; these are browser routes,
not API aliases. A deep link always checks the session and stored object scope.
An unavailable destination shows an access/unavailable page without hidden names
or counts. Do not silently switch a user's current project to follow a link.

| Area | Primary content and actions | Existing authoritative domain |
| --- | --- | --- |
| Overview | Create/select agent; Start work; Continue work; optional named workspace; onboarding checklist; Needs attention; authorized recent Runs; explicit connection/resource degradation | Run, agent, connection and attention projections; no browser-wide scan of all Runs |
| Workspaces | Private/shared files, Conversation, Specifications, Work, Results, Automations, Settings; upload or prompt entry; revision/acceptance and lifecycle controls | CloudWorkspace, immutable manifests/specifications and existing Run/artifact owners |
| Automations | Normalized schedule preview, grant/expiry, upcoming and missed occurrences, draft/send mode, pause versus stop-current controls | Automation/occurrence domain and Temporal |
| Agents | Searchable definitions; template, instructions, model inheritance, tools, knowledge/memory policy, budgets; draft → validate → revision activation | Configured agent revisions and execution snapshots |
| Runs | Paged Runs, state filters, objective/agent/model, updated time; detail workspace; task groups and dependencies | Run and distributed execution |
| Models | Qualified models, effective defaults, grants, provider health and lifecycle; link to separately authorized credential enrollment | Model administration; model settings do not confer credential custody |
| Tools | MCP, skills, hooks, bundles, Git and registries; provenance, capabilities, scope, qualification, inherited locks | Hosted extensions, native integrations, quarantine and admission |
| Knowledge | Sources, freshness, search and cited evidence; separate Memory tab for lineage, validity, correction and deletion receipts | Knowledge Service and Memory Service remain separate owners |
| AI Support Agent | Ticket intake, Cases, Investigations, Customer Environments, Resolutions; case timeline, nullable current investigation and retained Run history; no agent/team authoring | ASA API over shared platform services; ASA requests AEP execution on demand |
| Activity | Current project's attention queue and links to Run/action histories; entitled identity audit under Settings | Existing audit/receipt owners; no invented global audit export |
| Settings | Project settings; members/groups/roles, identity/federation, scoped grants, resource/budget profiles, installation/configuration status | Existing IAM, configuration and lifecycle owners |

Needs attention is a project-scoped server projection with independent per-item
authorization. It is not a notification delivery service or a new workflow owner.
An approver can discover and inspect an assigned action under `approval.decide`
without obtaining the enclosing conversation or case. Do not expose a hidden Run
objective through a queue title, badge count, tooltip or search suggestion.
User schedules and email use the materialized [workspace and schedule](workspace-lifecycle-and-schedules.md) and [SMTP](smtp-email.md) contracts. Their runtime qualification gates remain not-run. Saved cross-project searches, browser push and a visual agent-flow builder remain Deferred until their own contracts exist.

## Visual language and layout

Use a calm work console with a warm neutral background, white/light surfaces,
slate text and restrained indigo emphasis. Avoid decorative agent avatars,
animated graph backgrounds and pervasive gradients. Use density for structured
data and space for reading; labels and evidence matter more than decoration.

| Token | Initial design value | Rule |
| --- | --- | --- |
| Canvas / surface / primary text | `#F4F3EF` / `#FFFFFF` / `#233344` | Test both default and dark theme combinations before release. |
| Secondary text / accent | `#626E79` / `#4458D5` | Indigo means interaction/selection, not verified success. |
| Success / caution / danger | `#166534` / `#854D0E` / `#B91C1C` | Pair every state with text and an icon; never color alone. |
| Typography | Local system sans; 16px reading text; 14px tables/metadata; 24–32px page titles | Relative units, 1.5 reading line height; mono only for code/identifiers. |
| Spacing / radius | 4, 8, 12, 16, 24, 32, 48px; 8–12px radius | One shared token source, no page-local token forks. |
| Controls | 40px desktop height, 44px touch target design default | WCAG AA's 24px criterion and exceptions are the minimum, not the visual target. |

Desktop shell: 232px navigation, 56px context bar, fluid main content. The Run
workspace has a readable center column and an optional 320–400px inspector.
Use a 68–76 character reading measure for long answers. Dense lists may fill
the available width. The inspector must be dismissible, keyboard reachable and
resizable without requiring dragging as the only interaction.

```text
Tenant / Project     Environment        Current access     Account
┌─────────────┬───────────────────────────────────────────────────┐
│ Overview    │ Runs / Investigate deployment failure    [Cancel]│
│ Agents      │ Waiting for approval · updated 12 seconds ago    │
│ Runs        ├──────────────────────────────┬────────────────────┤
│ ...         │ Conversation / Work / Results│ Context / Evidence │
│             │ Goal and observable progress │ Agent + model pin  │
│             │ Evidence and action cards    │ Permissions/budget │
│             │ Typed review links           │ Sources/artifacts  │
│ Settings    │ [Provide additional input]   │ Selected item      │
└─────────────┴──────────────────────────────┴────────────────────┘
```

At 1024px the inspector becomes a drawer; below 768px navigation becomes a
labelled menu and the Run areas become stacked routes/sections. Preserve the
objective, state, scope and urgent action at the top. At 320px, prose and forms
reflow without page-level horizontal scrolling; complex tables/diffs may use a
labelled local scroll region and a stacked/text alternative. Mobile approvals
retain every execution-critical fact and an explicit review step.

Provide system/light/dark theme selection through semantic tokens. Only theme
and non-sensitive layout preferences may persist locally. Dark theme, high
contrast/forced colors, zoom and reduced motion are explicit release checks.
The visual study illustrates the light theme; it does not qualify other themes.

## Primary journeys

The [repository workspace journey](repository-workspaces.md#webui-journey)
adds project Repositories registration and explicit repository/ref selection in
an agent's New Run flow. Show private task worktrees/branches, exact combined
checks, conflicts and separate publication state. Reuse the existing resource
and Run APIs after their selected typed amendment is implemented; do not expose
unsupported fields or infer source rights from a pasted repository URL.

1. **First successful AEP Run:** sign in → resolve access → choose project → see an
   existing eligible agent or configure one → choose qualified model/tools →
   enter objective/upload inputs → use a new automatic private workspace or
   explicitly select an existing one → review effective agent revision, model, scope, limits and
   effect policy → admit one Run → observe meaningful progress → review result.
   Offer the next missing prerequisite rather than a blank dashboard.
2. **Build an AEP agent:** choose template → edit instructions and allowed capabilities
   → show inherited/locked settings and effective values → validate → review
   revision changes → activate. Testing creates an explicitly admitted Run with
   the same policy/budget checks; a preview never runs tools implicitly.
3. **Operate ongoing work:** open a Run → inspect evidence/work → supply missing
   input or explicitly update objective → see admission and later application
   receipts → review output. Browser closure never cancels durable work.
4. **Approve:** Needs attention → exact action preview → inspect source/diff and
   impact → approve or deny → see accepted decision → independently follow effect
   and verification. No automatic selection of an approval on page load.
5. **Support ticket and investigation:** submit a ticket → receive its `202`
   command receipt → inspect/contribute to the persisted Case. Intake and reopen
   create no Run or execution reservation, including when AEP execution is
   unavailable. ASA decides whether an authorized investigation is needed and
   selects approved definitions server-side. Show no request, pending admission
   with unknown Run binding, blocked admission and an admitted Run truthfully
   through the existing receipt and projections. Then show authorized evidence,
   independent verification and ASA's resolution decision. Run completion alone
   never resolves a ticket. General AEP Runs require no Case.
6. **Administer connections:** draft settings → separate credential entry → test
   exact revision → inspect scope → activate; surface expired/revoked/unqualified
   states and reconnect instructions. Never display or copy back a saved secret.

Before an investigation, show CaseWorkflow health with no agent readiness claim,
null execution authorization/steering and `not_requested` notification delivery.
Ticket reads never resolve an uncertain investigation POST; its existing command
receipt owns admission status. Keep pending/unknown/canceling/draining admission
visible without freeing its exclusive slot or automatically sending a new key.
Reopen preserves history and cumulative allowances but requires no execution
budget merely to persist the next ticket generation. Run links and evidence
remain subject to current object/source permissions; shared navigation cannot
grant a support-only user standalone AEP access.

Use explicit verbs: **Start Run**, **Send input**, **Update objective**,
**Review action**, **Approve this action**, **Deny**, **Cancel Run**. A single
button must not mean start, resume, retry and approve in different hidden states.
Active-Run Pause/Resume uses the explicit edition 1.37 ordered controls in
[workspace recovery](cloud-workspaces-and-automation.md#recovery-and-controls),
including dispatch fences and proven quiescence before paused state. It is
separate from reauthorization and cannot clear other blockers. Reauthentication does
not automatically resume an interrupted task. Repeating terminal work is a new
admission with a new budget and visible relation, never replay of old effects.

For `Run.authorization.state = authorization_required`, show the safe reason and
offer sign-in followed by the distinct **Resume authorized work** action to the
original initiator when currently eligible. Submit the Run-specific reauthorization
request with the displayed objective/block/cancellation revisions. Follow its
command receipt and refreshed projection; do not optimistically mark the Run active.
A stale revision refreshes the view and needs a new explicit decision, not an
automatic fresh-key retry. Case journeys retain their existing Case entry point.
`Run.steering` distinguishes an accepted pending objective from an applied one.
These controls never reset deadlines/budgets or clear unknown-effect cleanup.

## Run workspace

This heading refers to a Run detail view. The persistent CloudWorkspace is its
separate parent work area; it retains files/specifications across Runs. The new
workspace and automation UI requires the edition 1.37 API/permission contracts
and matched browser implementation before activation.

The header shows objective, agent/revision, effective model/provider, creation
and update times, lifecycle state, and current synchronization status. Model
inheritance and admitted pins are distinguishable. Do not show an invented
percentage or completion time for an unknown-length investigation.

The main areas are:

- **Conversation:** durable user input and published assistant messages, cited
  evidence, typed action references and concise observable progress. The composer
  sends additional input; changing the objective uses a separate review dialog.
- **Work:** task/group hierarchy, status, dependencies, owner/role, attempts and
  blocked reasons. Default to a list; an optional graph must have a text equivalent.
  Paginate/filter; never fetch every agent or render every token in the DOM.
- **Results:** immutable artifacts, structured findings, verification status,
  provenance, reviewed revision, unresolved questions and effect outcomes.
  A completed model response is not a verified result.
- **Context inspector:** selected evidence/source date, knowledge/memory provenance,
  effective permissions, budget policy, agent/model/extension pins and scoped
  task details. Show available contract fields; unavailable actual cost/usage is
  labelled unavailable, never computed from missing provider accounting.

Streaming does not move focus or scroll a reader who is inspecting earlier
content. Show a **New updates** control; follow the bottom only when the reader
has opted into that position. Announce coarse milestones through a polite live
region, not every token. Uncommitted partial output is visibly provisional and
can disappear after reconnect; retained messages and receipts reconstruct truth.
Expose tool purpose, safe input summary, duration, outcome and evidence, not raw
hidden reasoning, secrets, unrestricted logs or private model traces.

| Condition | Required presentation |
| --- | --- |
| Loading | Stable shell and bounded skeleton; no fictitious empty result |
| Empty / no matches | Explain first action or clear filters; distinguish no access |
| Waiting | Server-supplied reason and the user's available next action |
| Reconnecting / stale | Last confirmed timestamp; disable decisions until current review data is obtained |
| Blocked / dependency failure | Safe reason, owner-directed recovery and correlation; retain useful authorized state |
| Cancel accepted | Show cancellation fence and cleanup pending separately; warn that submitted effects may complete |
| Partial / failed | Preserve verified portions and explicit unresolved work; no automatic re-execution |
| Completed | Separate task completion, effect success and independent verification |
| Access revoked / session expired | Close streams, abort requests, clear protected state; request sign-in/access without rendering old data |

## Approval and outcome review

Use a dedicated route or full-height review sheet, not a transient toast.
Render the stored `ActionPreview` with the exact proposal/preview digest and
version. Show target and scope, intended change, preconditions, independent
acceptance criteria, impact, rollback limits, expiry and any base/head/integration
diff binding. An approver without Run/case read uses the action-bound review
artifact download, supplying the displayed proposal and preview digests. The API
checks exact preview membership, current pending-action eligibility and source
lineage; it grants no access to arbitrary artifacts. A source link is additional evidence, not a replacement for the
execution-critical preview. Fetch current detail on opening and before decision.

Missing, revoked or changed critical evidence disables approval and explains
why. An edited action requires a new proposal and review. There is no optimistic
approval, bulk approve or approve-all default. Keep `approval.decide` separate
from settings and credential duties. Approval authorizes only the precise action;
execution and verification remain separately visible, including unknown remote
outcome, reconciliation and cleanup after cancellation.

## Frontend technology decision

This is an authenticated SPA with a deliberately separate FastAPI backend.
The existing D-59 selection remains appropriate. React's framework-first advice
is considered; a second server rendering/backend layer has no current SEO or
server-rendering requirement to satisfy. Upstream feature evidence below is
**Officially documented**; AEP compatibility, usability and performance remain
**Assumed**, with bounded gates before release.

| Technology | Status | Requirement / owner | Acceptance gate and revisit trigger |
| --- | --- | --- | --- |
| React + strict TypeScript + Vite | Required | Multi-view interactive product; Experience | Generated-contract/type/build checks and browser matrix; revisit if public rendering/offline becomes required. |
| React Router, Data mode | Required | Nested routes, loaders, errors and navigation; Experience | Deep links, reload, scope switch and navigation races; no second router. |
| TanStack Query | Required | Server projection cache and request lifecycle; Experience/API | Scoped keys, cancellation, late-response rejection and bounded retries; loader delegates to same Query client. |
| Tailwind CSS + semantic CSS tokens | Required | Consistent responsive visual system; Experience | Contrast, forced colors, themes and reflow; replace only for measured maintenance gain. |
| shadcn/ui source-owned components using Base UI | Required | Accessible dialogs, menus, fields, tabs and common primitives; Experience | Pin source and dependencies, review changes and manually qualify composed journeys. One primitive family; do not mix Radix/Base variants accidentally. |
| Native forms + typed field adapters | Required | Settings and admission with authoritative server validation; Experience/API | Preserve server field errors and revision conflicts; complex form library Conditional on demonstrated nested-form needs. |
| Semantic tables with server pagination | Required | Runs and administration without unbounded loading; Experience/API | Keyboard access and scoped sorting/filtering; TanStack Table/virtualization Conditional on measured complexity or DOM cost. |
| Generated OpenAPI TypeScript client + runtime event validation | Required | One API contract, strict wire boundaries; API/Experience | Export/client/schema digest equality and malformed-stream rejection; generator choice/pins frozen in W-01. |
| Playwright + axe integration; focused component tests | Required | Journey, regression and accessibility checks; Experience/QA | Automated checks plus manual keyboard/screen-reader tests; automation alone never proves WCAG conformance. |
| AG-UI adapter | Conditional | Multiple independent clients/runtimes need interoperable events; API | Exact event/replay/cancel/interrupt mapping and auth conformance; never replaces domain approval or state. |
| assistant-ui ExternalStoreRuntime | Conditional | Repeated chat mechanics are materially cheaper to maintain through an adapter; Experience | Prototype message/input/approval/reload semantics against AEP; no hosted history authority. |
| MCP Apps / generated interactive UI | Deferred | No required inline external application experience | Requires separately reviewed origin/sandbox/CSP/bridge/fallback contract; model-authored arbitrary HTML is Rejected. |
| Next.js/server React layer; second JavaScript agent backend | Rejected | No present requirement outweighs another server boundary | Revisit for a concrete rendering requirement; no duplicate inference, state or credentials. |

Material UI is a viable alternative for a team prioritizing a complete Material
visual system. The selected source-owned primitives give better control of the
workspace and review surfaces but require ownership of component updates. A
server-rendered forms/table application is simpler for CRUD, yet transfers the
streaming workspace and race handling into bespoke client code. A chat-only
agent SDK frontend loses first-class operations, administration and review.
None is rejected for an unsupported performance claim.

Preserve OpenAI Agents SDK, the existing model gateway and Temporal. No provider
credential or browser-to-model request is introduced. All dependencies, licenses,
component source revisions, Node/package-manager version and build images must
be pinned as one release closure; `latest` and documentation feature floors are
not deployable version specifications. No packages are installed into the
future application by this design amendment.

## State, API and streaming contract

`openapi.json` and the domain schemas own the exact routes and fields. Here
`P` means `/v1/tenants/{tenant_id}/projects/{application_project_id}` and
`R` means `P/runs/{id}`; these abbreviations create no API aliases.

| User operation | Typed API | Durable owner / rule |
| --- | --- | --- |
| Open Run | `GET R`, then `GET R/messages` and `GET R/events` | Atomic Run snapshot/cursor; messages do not depend on event retention |
| Send additional input | `POST R/messages` → `RunInputReceipt`; `GET R/inputs` and `GET R/inputs/{input_id}` | Application admission/receipt/outbox; workflow applies at an authorized safe boundary |
| Change goal | `POST R/steer` | Existing expected-objective-revision check; no implicit effect/budget expansion |
| Stop new work | `POST R/cancel` | Existing fence; `Run.cleanup_pending` is independent of terminal state |
| Inspect work | `GET R/groups`, `GET R/groups/{group_id}/tasks`, `GET R/execution-snapshot` | Existing bounded task and immutable selection projections |
| Inspect action/artifact | `GET R/actions`, `GET R/resources`, existing action/resource/content detail routes | Existing effects/evidence owners and current lineage authorization |
| Find a required decision | `GET P/attention` | Authorized per-item projection; approver-only path need not read a Run |
| Read approval evidence without ambient Run access | `GET /v1/actions/{id}/review-artifacts/{artifact_id}/content` with exact digest query fields | Current approver + exact immutable preview artifact membership + source rights; no general download grant |
| Decide action | Existing `/v1/approvals/{id}/approve` or `/deny` | Exact digest/version, current role/source rights, CSRF and idempotency |

Run and Case streams are separate resource projections, not compatibility modes.
`RunEvent` has its own run-committed sequence and nullable case association.
The existing `Event` retains case-committed ordering. Case-linked work references
the same messages/actions/artifacts; no duplicate effect or fabricated Case.
Case pages may aggregate generations; a Run page filters the same retained
message identities to that Run. Its `sequence` remains the owning conversation's
stable order, so authorized/Run-filtered gaps are normal.

An additional input is immutable, contains text and an expected objective
revision, and is stored with its human message and outbox in one admission
transaction. `202` confirms acceptance only. `RunInputReceipt` distinguishes
accepted/applied/rejected/superseded, carries a stable status URL and safe reason,
and survives reload. The bounded `GET R/inputs` collection discovers receipts
by their retained `message_id` after a lost response or reload; no remembered
client key or previously returned input ID is required. Current receipt/message
visibility still applies; if content cannot be reconciled, show unresolved status
and require explicit human recovery rather than resubmit. Application after cancellation, closure, revision change or
revocation must be rejected/superseded by the owning workflow, never silently
rerouted to a new Run. Input cannot increase authority, overwrite the objective,
change the pinned model or reset budgets. Uploads/attachments are Deferred for
this composer until protected upload/admission contracts are supplied; existing
artifact/source selection does not imply arbitrary browser upload support.

Commit projection changes, sequence allocation and public invalidation event in
the same domain transaction. Serialize on the owning Run (and the established
case-before-Run order when both aggregate locks are needed). After snapshot,
connect EventSource with its opaque cursor; `Last-Event-ID` wins on reconnect.
Install `RunStreamReset.snapshot` on reset, clear affected pages, then reconnect.
Do not infer missing business events from numeric gaps in a filtered stream.
Reauthorize each event/page/chunk; stream cursor possession is never access.

Query keys include principal, tenant, project, object, representation, filters
and current authorization epoch. Router loaders prefetch through the same
Query client; no duplicate loader store or global Redux copy. URL state contains
only safe tab/filter values, never prompts, secrets or customer search text.
Draft text and uncertain mutation keys remain in memory; a reload with unknown
admission requires reconciliation from retained messages/receipts, never automatic
resubmission. Browser storage, service workers and crash/session replay tools
must not retain protected contents.

Use one bounded stream for the open Run/Case per tab. Overview/attention use
bounded visible-page reads and refetch after return from a decision. Query
retries exclude authorization, validation and stale-version failures. Mutations
default to no automatic retry; explicit same-key retry is allowed only inside
the advertised window. Mark uncertainty rather than generating a fresh key.
Drop responses whose scope epoch changed, queue invalidations during fetch,
and prevent an older projection overwriting a newer one. On 401/403/revocation,
clear protected state before rendering an access page. On transport failure,
show last-confirmed state with a stale label and disable consequential decisions.

## Accessibility and content safety

Target WCAG 2.2 AA across complete critical journeys, with keyboard-only and
screen-reader verification in addition to automated checks. Provide skip links,
landmarks, unique headings, visible unobscured focus, labelled fields, accessible
error summaries, dialog focus restoration and non-drag alternatives. Preserve
password-manager/paste support and the existing accessible authentication flow.
Do not rely on hover, color, animation or timing to communicate required state.

The implemented project access catalogs and shared group-member view move focus
to the page heading after explicit successful forward paging. Describe the
bounded page and continuation at that heading. Initial loading, failed reads,
scope changes and background refreshes do not move focus; preserve a reader's
move to another control during loading. Long access identifiers and permission
names wrap within the narrow panel. This local contribution does not qualify
the complete UI-08 screen-reader, zoom, theme or browser matrix.

Use escaped plain text by default. If Markdown is enabled, use a reviewed bounded
parser with raw HTML disabled, allowlisted URL schemes and no remote images or
active embeds. Render code/diffs as inert text. A typed tool card is selected by
an application-owned allowlist and schema, never by executing model-generated
component code. Artifact HTML/SVG/scripts download as attachments; do not mount
them into the application origin. Previews require a separately qualified
isolated renderer and current lineage authorization.

Keep same-origin HttpOnly/Secure session cookies, in-memory CSRF, origin checks,
no-store protected responses, strict production CSP, nosniff and frame protection.
Never place tokens in URLs or log prompt/credential fields. The frontend has no
database, Kubernetes, Temporal, provider-key or effect-writer credentials.
Hiding a control is usability only; the server rechecks every action. Toasts
confirm transient events; durable failures and approvals remain in-page.

## Performance and operations

Route-split the application; lazy-load diff/large-table tooling only where used.
Render bounded message windows with a keyboard/screen-reader-safe **Load earlier**
path, rather than requiring virtualization. Never retain an unbounded stream
array. Page sizes follow API limits (at most 100), with a 50-row initial design
default. Do not enable a new cache/service solely for UI progress.

Proposed W-06 lab budgets, **Assumed until measured**: initial shell JavaScript
at most 300 KiB gzip, cold usable workspace p75 at most 2.5 seconds excluding
interactive IdP time, local input/interaction p75 at most 200ms, layout shift at
most 0.1, and committed event-to-visible update p95 at most 1 second. Freeze the
reference browser, device, dataset, network and API-latency profile before trial;
report frontend and backend latency separately. Existing R-P7 still applies;
these targets neither assert a current SLA nor weaken other gates. Test 100
tasks per group and 10,000 historical messages through pagination; do not load
them all. Concurrent user/stream capacity is a separate I-15 input.

Observe route load/error, command acceptance versus completion, reconnect/reset,
stale duration, dropped old-scope responses and queue page latency. Use aggregate
metrics and safe correlation; no prompt text, credential values, source excerpts,
raw path identifiers or high-cardinality user/object labels in telemetry. Backend
event commit time is distinct from client observation time; clock skew must not
be mistaken for measured transport latency.

Serve immutable hashed assets from the existing frontend image/release, with a
no-store shell and safe SPA route fallback that never intercepts `/v1` or auth
errors. There is no Node production backend. Release identity binds frontend,
API and schema/client digests. Schema mismatch blocks mutations and requests a
reload; unsupported event types fail visibly without interpreting unknown data.
Roll back the matched application release through the existing qualified path;
never pair an arbitrary old frontend with new API contracts or reset durable
Runs to repair browser state. No compatibility shim is introduced.

## Acceptance and implementation handoff

UI-01–UI-12 and Q-WEB-UI specify unexecuted product gates. Existing X-01/X-11,
X-18/X-21, IAM-18, ADM-23, EX-05, GRA-15 and R-P7 remain applicable. Synthetic
wire fixtures and visual screenshots establish design consistency only.

### /plan handoff

1. **W-01 prerequisites:** freeze exact frontend/toolchain pins, generated API
   client and event validator; establish session/CSRF, scoped Query lifecycle,
   design tokens and test harness. Inspect the public application `frontend/`
   and API/domain modules after scaffolding; that root is currently empty.
2. **W-02/W-04 data prerequisites:** implement Run conversation/input receipts,
   per-Run event/snapshot/reset, current authorization and effect/resource
   projections using the existing application transactions and workflow owners.
   Extend migrations/outbox and independent API tests before claiming UI readiness.
3. **W-06 first vertical slice:** sign-in → project → admitted case-free Run →
   durable progress → additional input → reload/reconnect → result. Implement
   `frontend` app shell, `features/runs`, `lib/api`, `lib/stream` and shared `ui`
   modules as design-level boundaries, not an extra frontend service topology.
4. **W-06 controlled action slice:** attention → current action detail → exact
   decision → effect reconciliation → independent verification. Include an
   approver with no case/Run read entitlement and stale/revoked evidence.
5. **W-06 author/admin/support slices:** agent revisions and model/tool inheritance;
   knowledge versus memory; connection/credential duty separation; existing
   support and Git/publication flows through the same shared components.
6. **W-06/W-08 qualification:** browser matrix, accessibility, mobile, malicious
   content, concurrent edits, long history, bounded overload, schema/release
   mismatch, logout/revocation and restore/reconnect. Freeze I-15; retain exact
   candidate and independent database/effect oracles before passing any gate.

Deliver narrow browser journeys vertically, not all screens before their APIs.
The [whole-design handoff](qualification-and-delivery.md#cross-topic-prerequisites-and-closure)
binds these prerequisites to W-01-C1/I-01, W-02-C1 and W-04-C2; W-06-C-UI retains
the full UI exit. Early receipt/projection tests never substitute for observed
input application or complete browser qualification.
Keep unavailable capabilities visibly unavailable. Changes update the main
design, README, contracts and release notes when application delivery begins;
the application CHANGELOG records scoped delivery. W-01 has partial local
foundations; W-01–W-08 whole-package completion and live qualification remain pending.
No infrastructure sizing, provider selection, agent runtime replacement or live
deployment is part of this amendment. Unmeasured scale, usability and package
compatibility remain explicit qualification work rather than unresolved owners.

## Agent creation and tool assignment — edition 1.38

The [complete authoring interface](workspace-tools-and-sandboxes.md#agent-creation-and-first-run-interface)
owns Purpose → Capabilities → Review, manual/assisted edits of one candidate,
name/instructions, eligible model and supported reasoning effort, scoped tools,
source references, permission/usage summaries and Automatic execution environment.
Create agent composes save/validate/activate without starting work or a workspace.
Start work and Test agent are explicit bounded Runs; new independent work creates
its private workspace automatically. Schedule follows the separate Automations flow.
Workspace Tools & Connections reuses project installation with explicit narrower
agent assignment. Preserve source privacy, current connection eligibility, exact
revision tests, duplicate-click/partial-receipt recovery and all existing accessibility
criteria. Earlier HTML studies do not implement this journey. WT-01–WT-18 and
I-20 remain pending runtime/usability qualification.

## Prompt caching beside model selection — edition 1.39

Use the [model-selection experience](prompt-prefix-caching.md#model-selection-experience)
in model configuration, agent creation/editing and new Runs. Show the effective
default, permitted named alternatives and provider-managed/not-applicable/
unavailable states from the server's `cache_options` projection. Do not render a
universal Off switch or hardcode model-specific TTL values. Native fields and
digests stay out of the ordinary form. Advanced help explains write cost, reuse
lifetime versus retention, upstream isolation and absent usage.

Model changes invalidate incompatible explicit choices and require review.
Persist the reviewed model/choice pair, show its resolved value in Run review
and the context inspector, and preserve pins on resume. Use associated labels,
keyboard controls, mobile layout and accessible error/help text. PC-04 covers
the real API/browser journey; earlier synthetic HTML previews do not qualify it.

## Built-in specialist journeys — edition 1.40

[Specialist agents](builtin-specialist-agents.md#catalog-configuration-and-user-journeys)
adds Agents beside Skills/MCP/Hooks in Tools & Connections and the authoring
capability picker. Users can start Decision Advisor, Troubleshooter or Judge
directly, or attach an exact configured revision and assign it as a helper.
The same catalog and objects serve both views. Selection starts no compute.

Setup chooses a provider, discovers eligible models, shows per-purpose
recommendations and evidence, then lets authorized users select supported model
settings. Installation defaults remain overridable. Show provisional/unqualified
recommendations accurately; absent a dedicated scorer, offer a qualified reasoning
model. Parent and helper models may differ. Review shows each effective binding,
access, finite allowance and readiness before starting work.

Retain saved drafts, explicit test costs/inputs, actionable provider/setting/grant
errors, keyboard/mobile access and shared revision diffs. Judge completion and
verdict differ; diagnosis completion is not repair success. SA-11 and existing
UI/WT acceptance require actual frontend/API and representative user evidence.
Synthetic HTML previews remain unchanged and do not demonstrate these journeys.

## Current authoring amendment — edition 1.41

[Profiles, Safeguards and tool setup](workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
refines the agent journey into Purpose → Capabilities → Review. Capabilities has
Model, Tools & knowledge and Safeguards. Install/connect handoffs preserve the
exact draft and return to selection; after creation the same editor produces a
new revision. Save/check/create do not start work. Test and Start work are separate.
The existing interactive preview now demonstrates these paths; the workspace
visual study shows the same layout. All other preview areas retain their declared
historical scope. Backend durability, security and accessibility conformance need
production evidence under ACR-12 and UI-01–UI-12.

## Current contract completion

The [2026-11-25 completed contract](contract-consistency.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
