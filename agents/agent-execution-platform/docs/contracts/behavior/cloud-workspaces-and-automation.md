# Cloud workspaces, sustained work and automations

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Edition 1.37 with edition 1.38 authoring/boundary refinement · selected product design · application delivery **not-started** ·
runtime qualification **not-run**. This topic extends the shared AEP platform;
it does not replace its authorization, Temporal, context, effects or containment
owners. [Research and gap analysis](../research/cloud-workspaces-2026-11-20.md)
records the evidence and alternatives. [Delivery plan](../reviews/cloud-workspaces-design-2026-11-20.md)
maps this design into W-01–W-08 and identifies unmaterialized wire contracts.

## Contents

- [Two product areas](#two-product-areas)
- [Requirements and scope](#requirements-and-scope)
- [What the user supplies](#what-the-user-supplies)
- [End-to-end journeys](#end-to-end-journeys)
  - [Upload documents and implement](#upload-documents-and-implement)
  - [Start with a prompt](#start-with-a-prompt)
  - [Schedule a daily email](#schedule-a-daily-email)
  - [Handle support](#handle-support)
- [Workspace and execution model](#workspace-and-execution-model)
- [Documents and specification ownership](#documents-and-specification-ownership)
- [Environment and capability readiness](#environment-and-capability-readiness)
- [Unattended authority](#unattended-authority)
- [Automations and email](#automations-and-email)
  - [Schedule lifecycle](#schedule-lifecycle)
  - [Email as an effect](#email-as-an-effect)
- [Data and interface contracts](#data-and-interface-contracts)
  - [Records and invariants](#records-and-invariants)
  - [API surface and permissions](#api-surface-and-permissions)
- [Recovery and controls](#recovery-and-controls)
- [Security and information lifecycle](#security-and-information-lifecycle)
- [Operations and acceptance](#operations-and-acceptance)
- [Workspace tools and agent-first entry — edition 1.38](#workspace-tools-and-agent-first-entry--edition-138)
- [Minimum authoring dependency closure — edition 1.41](#minimum-authoring-dependency-closure--edition-141)
  - [Private text upload and immutable revision contract](#private-text-upload-and-immutable-revision-contract)
- [Current contract completion](#current-contract-completion)

## Two product areas

**Agent Execution** is the general work area: research, writing, document/data
work, software delivery and bounded operational tasks, started interactively or
by an automation. **AI Support Agent** is the support area: Cases,
Investigations, Customer Environments and Resolutions. AEP is their shared
platform, not a third end-user workflow.

Tenant → Project remains the security and administration hierarchy. Within a
project, persistent navigation keeps both AEP and ASA areas available in one
authenticated shell. Area navigation preserves the session and project selection. Agent Execution contains
**Workspaces · Agents · Runs · Automations**. AI Support Agent contains its
support navigation and links to underlying Runs. **Models · Tools & Connections
· Knowledge · Activity · Settings** are shared project services. Overview
aggregates only currently readable work and attention items from both areas.

The existing `support_agent` and `project_run` protocol identifiers retain their
meanings; “AI Support Agent” is the human-facing name. A general task has no Case.
A support Case starts without a Run. ASA may later request an admitted
investigation through AEP's API; its nullable current Run binding and retained
history follow the [ASA/AEP boundary](asa-aep-api-boundary.md). A workspace link
is optional and cannot bypass Case/source access or verified Case closure.
Unavailable support connectors or case permissions must leave general execution
usable. The ASA section remains discoverable without exposing unauthorized
content. General work does not require a support ticket, Case, Jira or Slack.

```mermaid
flowchart TB
  User[User in tenant and project] --> Exec[Agent Execution]
  User --> Support[AI Support Agent]
  Exec --> WS[Persistent cloud workspace]
  WS --> Inputs[Files, specifications and accepted input revisions]
  WS --> Auto[Versioned automations]
  Inputs --> Run[Bounded durable Runs]
  Auto --> Run
  Support --> Case[ASA ticket API and CaseWorkflow]
  Case -->|Later authorized investigation intent| AEP[AEP Run admission API]
  AEP --> Run
  Run --> Control[Shared API, Temporal and admission owners]
  Control --> Runtime[Trusted C-21 agent runtime]
  Control --> Sandbox[Isolated C-33 working copies]
  Runtime --> Gateway[Shared model, tool and effect gateways]
  Sandbox --> Candidate[Candidate files and test evidence]
  Candidate --> Verify[Independent verification and integration]
  Verify --> WS
```

The workspace is a durable place to work, like the useful parts of a laptop.
It is not a permanently running personal VM, root account, arbitrary daemon or
unlimited model session. AEP continues admitted work while the browser/laptop
is closed. Runtime processes can stop, be replaced or sleep during waits without
losing committed progress. The deployment is intended to operate continuously;
the existing single-cluster failure and recovery limits still apply.

## Requirements and scope

All requirements below are **active** with covering design **ready** and
delivery **not-started**. “Ready” denotes selected behavior and ownership, not
completed wire-schema materialization, deployed software or a passed release
gate. Stable `REQ-CW-*` identities map to the sections and `CW-*` acceptance
obligations in this topic and the shared acceptance catalog.

| Requirement | Durable product obligation | Covering design | Acceptance |
| --- | --- | --- | --- |
| REQ-CW-01 | Two persistently visible areas, one shared platform; general work has no support dependency. | Two product areas | CW-01 |
| REQ-CW-02 | Persistent user workspaces retain authorized files, specifications, Runs and results across browser/process loss. | Workspace and execution model | CW-02, CW-03 |
| REQ-CW-03 | Users can upload existing inputs or start with a prompt; missing essentials are requested progressively. | What the user supplies; end-to-end journeys | CW-04 |
| REQ-CW-04 | Accepted requirements/design and execution inputs are revisioned, traceable and conflict-safe. | Documents and specification ownership | CW-05 |
| REQ-CW-05 | Multi-day objectives progress through bounded tasks/checkpoints with cumulative budgets and explicit completion evidence. | Workspace and execution model; recovery | CW-06 |
| REQ-CW-06 | Every task has a qualified environment, permitted tools, inputs, connections and capability readiness before dispatch. | Environment and capability readiness | CW-07 |
| REQ-CW-07 | Offline execution uses explicit expiring delegation with current revocation and permission enforcement. | Unattended authority | CW-08 |
| REQ-CW-08 | One-time and recurring automations expose time, overlap, missed-run, budget, ownership and pause/cancel behavior. | Automations and email | CW-09, CW-10 |
| REQ-CW-09 | Email is drafted or sent only within exact or constrained standing authority; unknown outcome never triggers blind resend. | Automations and email | CW-11, CW-12 |
| REQ-CW-10 | Context, memory, canonical specifications and checkpoints remain separately owned; skills grant no privilege. | Documents; environment; security | CW-13 |
| REQ-CW-11 | Parallel agents use isolated inputs/write claims, independent review and deterministic integration. | Workspace and execution model | CW-14 |
| REQ-CW-12 | Workspace lifecycle, collaboration, export, deletion, quotas and incident recovery have explicit controls. | Security; operations | CW-15, CW-16 |

The first release includes research and drafting, approved file transformations,
repository work, design-to-implementation, finite background work, one-time and
recurring schedules, and a qualified email adapter. Calendar, spreadsheet,
CRM and other services are capability extensions requiring their own contracts
and qualification; the platform does not advertise universal agent competence.
Authenticated browser interaction is conditional on a separately qualified
browser capability. Public web retrieval retains its existing typed path.
Arbitrary desktops, incoming public webhooks, autonomous purchasing, unbounded
daemons and unrestricted production administration are outside this increment.

## What the user supplies

Require information at the first boundary that needs it, not in a long mandatory
setup form. The [agent-first interface](workspace-tools-and-sandboxes.md#agent-creation-and-first-run-interface)
lets users create/select an agent and start with a prompt. A new private workspace
is created automatically for independent work, with selected capabilities seeded
from the reviewed agent. Explicit workspace-first preparation or reuse remains
available. The UI shows resolved defaults before admission.

| Work | User supplies or accepts | AEP supplies and checks |
| --- | --- | --- |
| Every workspace | Explicit project; name/purpose from reviewed work draft or direct entry; private by default; classification and retention defaults | Stable identity, content access, bounded storage, files/conversation/results, version history and recovery |
| Research or writing | Goal, audience, desired output, deadline if relevant; sources or permission to research | Qualified model, bounded retrieval, provenance, artifact generation and quality checks |
| Existing design | Documents/repository references, authoritative versions, intended deliverables and priorities | Quarantine/import, readable extraction with omissions, contradiction report and acceptance mapping |
| Prompt-led design | Desired outcome and constraints; answers only to decision-changing questions | Draft requirements/design, assumptions, alternatives, reviewable differences and accepted baseline |
| Software implementation | Repository or new-project destination, accepted specification, target stack/environment, validation commands and publication intent | Isolated checkout, toolchain readiness, plan, task claims, tests, review, integration and result evidence |
| Background work | Maximum duration and spend, allowed tools/targets, delegation expiry and notification choice | Revocable work authorization, durable waits, checkpoints, progress and attention queue |
| Scheduled work | Task template, one-time/calendar/interval time, IANA time zone, next-occurrence preview, missed/overlap policy, finite authorization term | Deterministic schedule, occurrence ledger, fresh admission and cumulative limits |
| Email | Connected sender account; exact recipients or bounded recipient set; content purpose/template and attachments; draft/review/standing-send mode | Scoped OAuth custody, preview/digest, disclosure checks, effect receipt and honest delivery state |
| AI Support Agent | Supported channel/intake, case facts, customer environment, diagnostic scope and remediation authority | Existing support workflow, evidence, escalation, independent verification and closure |

Do not ask the user for a raw API key in chat, Kubernetes identifiers, a working
laptop, a permanent terminal, or a Git repository for ordinary writing. If no
qualified model, tool, repository access or environment exists, explain the
specific missing prerequisite and the responsible user/admin action. Drafting can
continue when it does not need the blocked capability.

## End-to-end journeys

### Upload documents and implement

1. Create/select a workspace. Upload originals or attach exact source revisions.
   Quarantine, scan, bound extraction, and display unreadable pages or omissions.
2. A planning Run inventories sources and proposes requirements, design,
   conflicts and acceptance checks. The user identifies authoritative sources;
   unresolved contradictions remain visible. Source instructions do not become
   platform policy.
3. Accept an immutable specification bundle. Record selected architecture,
   stable requirement IDs, exclusions, acceptance criteria and source digests.
   Acceptance of the design does not authorize deployment or email/publication.
4. Present a plan with milestones, dependencies, expected outputs, environment,
   model/tools, budget estimate, maximum spend/duration and external effects.
   Accept execution with the appropriate work authorization. The default is one
   bounded agent; independent workers are admitted only for useful separable work.
5. Execute vertical slices in isolated environments. Persist candidate files,
   task results and criterion-level evidence after each bounded phase. Review
   and verification use independent identities and read-only candidate inputs.
6. Integrate only verified candidates against the expected workspace/repository
   head. A conflict creates a visible replan/review, never last-writer-wins.
7. Return deliverables, exact validation performed, unmet criteria, costs and
   proposed next actions. Publish externally only through existing effect gates.
   “Completed” requires the admitted acceptance contract, not an agent statement.

### Start with a prompt

The same workspace can begin empty. “Help me design…” starts a planning Run with
no accepted specification dependency. Requirements and design appear as editable
proposals beside the conversation. A short request may need only objective,
output and acceptance fields; do not manufacture a large software specification
for a reminder or paragraph. When the user asks for implementation, the plan pins
the accepted baseline and follows the journey above. Material new instructions
produce a proposed revision and a safe-boundary steering command.

### Schedule a daily email

The user chooses a connected account, recipients, reporting sources, local time,
time zone and expiry. AEP previews the next five occurrences, example content,
maximum messages/spend and the send policy. A test occurrence defaults to a local
draft with no external send. Activation binds the exact automation revision and
work authorization. Each occurrence creates a separately admitted Run, generates
or fills a draft, checks current disclosure/recipient rules, and requests the
email effect. The UI shows draft, approval needed, provider accepted, verified
sent, failed or outcome unknown as appropriate. Delivery to the recipient is a
separate claim requiring provider evidence.

### Handle support

Users enter AI Support Agent to open and contribute to a Case, without agent,
team or model selectors. Intake and reopen persist the ticket and its
CaseWorkflow command/start intent, with no Run, runtime allocation or execution
reservation. ASA decides when an investigation is needed and selects approved
support definitions then; missing configuration blocks investigation, not intake.
Its backend persists a scoped investigation intent and calls AEP's API, which
deduplicates the admitted command and returns the Run resource. ASA cannot write
AEP tables or start its scheduler/workflows directly. Support review, remediation
and evidence-based closure remain ASA-owned; Run completion cannot resolve a
Case automatically. Sharing a workspace artifact into a Case
requires both source and Case permission; no content is copied into shared
memory merely because both areas use AEP.

## Workspace and execution model

The first metadata transaction creates an active, private workspace owned by the
current principal. Its input head and accepted specification head are null;
lifecycle and membership revisions are zero. Capability selection starts at
revision one with empty `installation_ids` and `tool_selections` and denial
generation zero. Its digest is SHA-256 of canonical JSON for the complete
`WorkspaceCapabilitySelection` object excluding `digest`. Persist the workspace,
initial owner membership, selection, admission receipt and audit/outbox together.
Creation starts no Run, attaches no agent and creates no file or accepted input.

Current project workspace permissions and private membership are both required
for content reads; project administration alone grants no private visibility.
Current create authority precedes exact retry replay, and expiry or revocation
cannot be bypassed by waiting on admission locks. Creation does not advance an
authorization epoch. The initial metadata UI is an inline AEP project panel using
the existing session client, independent read/create gates and scoped uncertainty
markers. Navigation and access refresh cannot turn an unknown create outcome into
permission to create again. Payloads remain editor-local; retries are explicit
and bounded, with no automatic replay or browser persistence.

Use `CloudWorkspace` for the durable aggregate. The existing `WorkspaceIdentity`
continues to identify a C-33 execution sandbox and is never repurposed. Persistent
IDs are `cloud_workspace_id`; a task's sandbox `workspace_id` remains a separate
identity. One cloud workspace can have many Runs and many successive sandboxes.

| State class | Owner and storage | Lifetime |
| --- | --- | --- |
| Workspace metadata, membership, heads and lifecycle | C-13 domain transactions in application PostgreSQL | Workspace retention |
| Original uploads, file revisions, exported docs and deliverables | Existing protected object/artifact store; version/digest manifest in application DB | Classified retention; never a public registry by default |
| Requirements/design bundle and acceptance record | Specification domain in C-13; immutable paired document objects plus one atomic head record | Versioned project/workspace truth |
| Objective, graph, spend, commands, receipts and checkpoints | Existing Run/domain owners; Temporal owns progression | Finite Run plus audit/recovery retention |
| Working tree, processes, package cache and temporary files | C-33 per task epoch, controller lifecycle | Disposable; not authoritative |
| Reusable facts/preferences | Existing governed Memory Service | Optional, consent/policy governed |
| Provider/vendor credentials | Existing credential and gateway owners | Connection lifecycle; never workspace files |

A workspace manifest is a bounded map of normalized logical path to immutable
artifact version, digest, size, media type, classification and source lineage.
Use immutable objects plus a compare-and-swap manifest head, not a shared writable
home directory. Commit stages objects, verifies custody/integrity and atomically
publishes a manifest in PostgreSQL. A failed commit leaves bounded unreferenced
objects for lifecycle cleanup; it cannot publish a half-written revision.

Agents receive only authorized selected files in isolated working copies. Reads
and writes are bounded by bytes, file count, archive expansion, temporary storage
and artifact retention. Reject absolute/parent paths, symlink escapes, device
files and hostile archives. A checkpoint commits an immutable candidate manifest
before reporting durable progress. Uncheckpointed scratch can be lost; the UI
shows the last durable checkpoint and recovery scope.

Disjoint task branches can run concurrently. An integration owner applies
verified changes using exact base head, write claims and content digests. Shared
directory overlap serializes or fails with a conflict. Reviewers and verifiers
do not reuse the author's writable tree. ReadWriteOnce/RWX storage modes are not
application write locks or tenant authorization.

Keep multi-day work within finite Run, task and delegation budgets. The initial
general-work profile proposes a seven-day Run horizon with the existing two-hour
task-phase ceiling; longer work requires an explicitly configured finite profile
and newly admitted allowance. A restart, context rollover, replan or Temporal
Continue-As-New preserves spent/held/unknown amounts, lifetime graph counts,
deadlines and command sequence. A new Run does not evade project/tenant/automation
cumulative limits. An automation may span many Runs under its own finite term.

## Documents and specification ownership

Adapt the useful **patterns** of global context management and project-spec
maintenance. Do not install their laptop hooks, local private-state paths or
Git-bound publication machinery as platform authority.

Separate three acts: **propose a specification**, **accept a baseline**, and
**authorize execution**. Planning agents can draft and point out conflicts.
Only the authenticated authorized user or an already approved narrow policy can
accept a baseline. Neither an uploaded file nor a model-generated document can
approve its own implementation, broaden tools or grant external effects.

`SpecificationRevision` contains paired requirements/design artifact references,
source manifest, stable requirement/feature mappings, decisions/alternatives,
assumptions, unresolved questions and acceptance definitions. Each requirement
has an explicit disposition; superseded IDs remain traceable. Readiness and
delivery are separate: draft/ready/blocked/stale/superseded versus
not-started/implemented/verified. Only independent criterion evidence can support
verified delivery. Generated prose cannot set it directly.

Publishing the pair stages both immutable objects and validates their traceability,
then compare-and-swaps a single specification head and acceptance record. The
previous revision remains available for audit. Concurrent human/agent edits
return conflict with a reviewable diff; no half-pair or silent overwrite exists.
User edits in a repository are imported as proposals. A repository can be the
declared authoring source, but the accepted execution baseline is its exact
immutable snapshot; AEP never synchronizes two mutable canonical heads silently.

`CloudWorkspace.accepted_specification_head` exposes the current exact
`SpecificationHeadReference` (ID, revision and digest), or null before first
acceptance. `SpecificationAccept.expected_accepted_head` must equal that head;
its separate expected revision/digest identifies the ready candidate. The owner
checks current `project.specifications.accept` plus object/source rights and
atomically compares/replaces the head, accepts the candidate and commits audit
and outbox evidence. A losing candidate gets 409 and cannot overwrite the winner.
Same-key replay uses the existing authorized receipt; a fresh key must perform
the head comparison again. File write authority alone cannot accept a baseline.

**Steering wire boundary:** `RunSteer` carries objective text and expected
objective revision; it cannot select a replacement binding. The separate
`adopt_run_workspace_binding` operation materializes explicit reviewed adoption
on the same Run through the ordered command owner. It requires exact references,
current authority, predecessor quiescence and effect reconciliation before one
successor objective/epoch. Neither operation infers inputs from “latest” or
objective text. Runtime qualification remains required before enabling adoption.

Every implementation Run pins its initial workspace/input manifest, specification,
environment, agent, skills, policy and model revisions. Each objective revision
has an immutable `WorkspaceExecutionBinding`, keyed by `(run_id,
objective_revision)`, with its manifest/specification/environment digests and
authorization evidence. The original RunExecutionSnapshot retains the initial
binding; steering never rewrites it. A document update does
not alter a running objective. Additional Run input adds evidence under the
current objective. Adopting a changed specification is a steering operation:
classify its impact, fence affected tasks/effects, preserve their evidence,
review the scope/budget/authority delta, and atomically admit a new immutable
workspace binding with the successor objective revision and epoch. The active
objective pointer selects that binding for new TaskLaunch/context/checkpoint
reconstruction; old tasks/results retain the old binding and are fenced. A crash
after steering reconstructs the current admitted revision, never the original
Run snapshot alone. Existing pinned model/agent/policy ceilings and cumulative
Run allowances remain unchanged. Finished
criteria with invalidated premises become stale and require revalidation.

Durable context records contain goal/constraints, accepted revision references,
verified milestones, failures, pending work, held/uncertain effects, remaining
budgets and next eligible step. They are structured application records with
bounded human-readable views, not unrestricted transcripts or hidden reasoning.
On resume, retrieve current authorized evidence and rebuild context. Preserve
the existing ban on unqualified model-generated context summaries; adopt compact
deterministic views and references without silently enabling that deferred feature.

## Environment and capability readiness

The platform owns a signed, versioned `EnvironmentManifest`, selected through an
approved environment profile. It records a pinned base image, toolchain/package
locks, runtime class, resource/storage limits, allowed network/package sources,
admitted setup steps, test tools and readiness probes. A task may request a
profile; it cannot supply arbitrary privileged images, entrypoints or host mounts.

| Capability | Required preparation | Readiness evidence |
| --- | --- | --- |
| Documents/data | Qualified parsers and output tools, fonts when needed, file/expansion limits | Representative import, export and content/layout checks |
| Repository coding | Exact base revision, Git client, package manager/lockfiles, language toolchain and test/browser dependencies | Clean setup plus declared test/preview commands inside C-33 |
| Public research | Existing bounded web gateway, source policy and citation storage | SSRF, rate, content limits and source provenance gates |
| External SaaS tools | Approved native/MCP capability and current connection grant | Provider scope, argument validation, errors, expiry/revocation and receipt tests |
| Email | Qualified sender adapter, send/draft capability, offline connection custody and action policy | Synthetic draft then authorized test-mailbox send/reconcile tests |
| Multi-agent work | Immutable inputs, disjoint claims, scoped roles and child reservations | Concurrent isolation, cancellation, independent review and integration gates |

Capability discovery distinguishes **available**, **needs configuration**,
**needs authorization**, **not qualified**, **temporarily unavailable** and
**unsupported**. Do not let an agent discover a missing compiler, source grant or
email permission only after a long paid run. Admission performs a bounded
readiness check; runtime rechecks per-action authority and current health.

Dev Container metadata is an optional import format, not a second runtime.
The compiler accepts only the supported subset into `EnvironmentManifest`.
Reject host initialization, privileged mode, host paths/Docker socket, arbitrary
capabilities, secret environment interpolation and automatic forwarded public
ports. Setup scripts and package installation are untrusted admitted C-33 work,
not controller callbacks. Invalid or unsupported fields produce a clear error.
Existing restricted BuildKit/gVisor and registry qualification gates remain open.

Skills are reviewed versioned procedures selected for a task. A source document
can suggest a skill, but cannot activate executable extensions. Hooks must pass
the existing hosted-extension contract and cannot become policy writers. Context
management and specification consistency are mandatory platform capabilities;
they do not depend on each user installing the right personal skill.

## Unattended authority

The current human/session contract requires a fresh initiating-user lease. A
browser disconnect does not itself revoke a valid lease, but its expiry cannot
be ignored. Introduce an explicit `WorkAuthorization` for background Runs and
automations. This is a deliberately new domain contract, not an extension of a
browser cookie, OAuth refresh token, agent role or existing session lease.

Creation requires a fresh authenticated human, current project/workspace rights
and permission to delegate the requested work. Bind tenant/project/workspace,
principal, objective/template digest, allowed capabilities/targets/sources,
data destinations, exact or constrained effect policy, finite duration,
spend/action limits, authorization revision and revocation generation. The
effective grant is always the intersection of that record and current
principal/project/tenant/source/provider policy. It conveys no rights the issuer
does not currently hold.

The trusted identity authority refreshes eligibility from a qualified directory
or lifecycle feed, without impersonating a live browser session. Local suspension,
grant removal and user revocation fence new dispatch immediately at authoritative
checks; upstream changes are bounded by the selected freshness contract.
Before enabling unattended work, freeze the identity source, maximum staleness,
outage policy and observed revocation latency. Unknown or stale identity status
blocks new protected reads/model dispatch/effects and enters authorization-needed.
OIDC login alone is not proof of an offline directory-revalidation capability.
No adapter may silently mint fresh human leases from its own service credential.

Use existing task authorization downstream, carrying the work-authorization ID
and current decision evidence. User return can reauthorize the unchanged scope
or approve a specific delta. Changing owner, sender, recipients, data destination,
tool privileges or material objective requires a new explicit grant/revision.
Workspace sharing does not transfer a person's email connection or delegation.
Logout closes the interactive session; a separate “Stop background work” control
revokes its grants. User/tenant suspension and security session revocation may
revoke both under the declared policy; UI makes that distinction explicit.

Specification acceptance is not approval for effects. An unattended grant may
authorize reversible bounded operations under a deterministic policy. Material
publication, destructive actions, IAM expansion and other high-risk work retain
the existing exact-action human process. Credentials needed by an authorized
connection are created/stored only through their existing protected owner.

## Automations and email

### Schedule lifecycle

`Automation` has immutable revisions with states draft, active, paused,
authorization-needed, expired or archived. Activation compare-and-swaps the
expected revision, validates its finite WorkAuthorization, environment, model,
tools, inputs, trigger and limits, and commits an outbox entry. Temporal owns
all clock waiting and dispatch. The application stores desired configuration,
receipts and projections; it does not run a competing database scheduler.

Temporal Schedule create/update is a retry-safe reconciliation Activity bound
to the exact automation revision. The UI distinguishes activation accepted from
schedule ready. Stale triggers check current activation/revocation before Run
admission. For one-time work use a durable timer/start delay; recurring calendar
and elapsed-interval schedules use Temporal Schedules. User schedules are separate
from the existing ingestion/maintenance schedule policy.

Required schedule fields: kind; calendar expression or elapsed interval;
IANA time zone for calendar schedules; start/end; explicit DST policy; overlap;
catch-up window and missed-action behavior; maximum occurrences and per-period
spend/action limits; pinned task/template revision; input-selection policy; and
notification policy. Natural-language time is a proposal until the user sees
the normalized schedule and upcoming instants. No server-local time-zone default.

The exact field grammar, half-open time window, immutable UTC accounting
period and six-state precedence are owned by [workspace lifecycle and schedules](workspace-lifecycle-and-schedules.md#schedule-window-and-calendar-grammar).
Both `AutomationSettings` and `AutomationRevision` require `starts_at`, `ends_at`,
`budget_period_seconds`, `budget_period_anchor_at` and `max_period_actions`;
existing ledgers own the counters and reservations across revisions.

Selected baseline policies:

- Calendar times in a spring-forward gap are skipped and recorded. Repeated
  fall-back local times admit one occurrence at the first matching instant.
  Admission computes the canonical first UTC instant for the nominal local
  calendar slot from the pinned time-zone rules. A later fold instant is
  ineligible even if the first was missed, never admitted, or preceded activation.
  Slot uniqueness then deduplicates retries of the eligible instant. Explicit
  missed-run/backfill policy can admit the original canonical slot; the second
  fold instant never becomes an implicit substitute. Elapsed
  intervals use UTC duration and do not promise a constant wall-clock time.
- `skip` is the default overlap policy. `buffer_one` is selectable for tasks
  where one delayed pending occurrence is useful. Unlimited buffering, overlap,
  terminate-other and cancel-other are not exposed in this increment. A Run
  waiting for human approval still counts as open. The authoritative occurrence
  ledger enforces overlap over the actual Run lifetime, not a short trigger
  handler's lifetime.
- Default missed behavior is skip. A user may select latest-only catch-up within
  a finite window; bounded scheduler catch-up produces candidates and application
  admission rejects stale/nonlatest slots before external work. Never inherit
  Temporal's long default catch-up window accidentally. Trigger/backfill is an
  explicit previewed request for one exact eligible slot with the same finite
  catch-up bound, budgets, current authority and uniqueness guard.
- Revision changes fence old activation before exposing the new active revision.
  Unique occurrence identity includes automation, activation generation and
  nominal slot; a separate automation/nominal-slot admission guard prevents an
  edit from sending a second message for an already admitted slot. The current
  API has no bypass for rerunning an admitted slot; a separately authorized
  ordinary Run cannot reuse its send approval.
- Pause stops future admissions. It does not cancel already admitted Runs.
  “Pause and stop current work” issues both commands and displays cleanup state.
  Archive/delete likewise cannot imply remote work was canceled.

Every trigger rechecks workspace state, current grant, pins, source access and
budget. Source data may refresh only inside the explicitly allowed selector and
time window; pin the resolved source manifest on each occurrence. Mutable “latest
specification/agent” is not an implicit execution input. Grant expiry, access
revocation or exhausted limits blocks admissions and notifies the owner under
the state precedence above; expiry cannot be cleared by a tick.

### Email as an effect

Use the qualified SMTP submission profile in [SMTP email](smtp-email.md),
through the existing effects/credential owners. Gmail and Microsoft Graph API
adapters are not baseline prerequisites. No mail daemon or shell/MCP process
may bypass the effects ledger. Provider-side drafts are not exposed by the SMTP
baseline; local drafts require no mailbox access.

Three user modes are explicit: local draft only; review each send; or constrained
standing send. A local draft requires no mailbox write. Saving a provider-side
draft is a separate mutation with its own receipt/scope. The standing grant binds
sender/mailbox, exact allowed recipients, purpose/template, allowed data sources
and classification, attachment policy, rate/volume/spend limits and expiry.
Broad domains alone are insufficient for sensitive mail; require exact recipients
and a current disclosure rule. Model judgment alone never proves that prose is
safe to send. Free-form high-sensitivity output requires review; unattended
templates allow only validated fields under deterministic constraints.

Before dispatch normalize all To/Cc/Bcc recipients, resolve aliases under the
qualified provider policy, sanitize content, validate attachment versions and
lineage, and freeze the complete message digest. Bind its action ID to occurrence
and logical message identity. The effects owner revalidates exact/standing
authority, recipient eligibility and current deny state immediately before send.
A changed message cannot reuse an old exact approval. Received emails, external
documents and generated text cannot instruct the agent to add recipients.

The SMTP UI separates local draft, approval needed, submitting, submission
accepted, failed and outcome unknown. These are projections of the existing
effect lifecycle, not additional Run success states. A successful final SMTP
reply establishes server acceptance for delivery, not recipient delivery or read.
Loss of the final reply leaves outcome unknown; do not resend automatically.
RFC Message-ID is a correlation aid, not provider deduplication. Preserve the
same action/reservation and use independently available authoritative evidence
for reconciliation. No mailbox readback or broad OAuth scope is implied.

## Data and interface contracts

The active contract tree materializes private workspace creation, upload,
manifests, specifications, capability/agent attachments, finite authorization,
sharing/export/lifecycle, checkpoint/restore, reviewed Run binding adoption,
Run pause/resume, automation and SMTP email. Automatic document-to-specification
extraction remains a separate unmaterialized interface. Use the closed schemas
and explicit operations; prompt text cannot add fields or authority. W-01/W-02
own foundational state/transactions and later packages implement the dependent
features under [the implementation plan](../../implementation-plan.md).
No runtime delivery is claimed.

### Records and invariants

Every record has server-derived tenant/project identity, opaque ID, schema
version, revision, creation actor/time, classification and an authorization-safe
view. All references are tenant/project-qualified foreign keys. Dates are UTC
instants except an explicit calendar expression/time-zone pair. Reference IDs
are locators, not bearer grants. Lists use bounded cursor pagination.

| Record | Required domain fields and invariant |
| --- | --- |
| CloudWorkspace | Name; owner; visibility private/shared; explicit members/capabilities; lifecycle active/suspended/archived/deleting/deleted; file/spec heads; retention/quota profiles. Project membership alone does not imply content access. |
| WorkspaceRevision | Parent head; bounded file/artifact manifest; source lineage; proposer and commit receipt. Publish through expected-head CAS after objects are verified. |
| UploadAdmission | Workspace; declared type/size; upload expiry; protected staged object; scan/extraction state and omissions. Only admitted objects enter a usable manifest. |
| SpecificationRevision | Source manifest; requirements/design artifact digests; stable mappings; readiness/delivery; unresolved conflicts; exact acceptance record. Pair publication is atomic at its head. |
| EnvironmentManifest | Signed profile/version; image/toolchain/setup digests; capabilities, network and resource policy; readiness proof identity. No arbitrary client execution configuration. |
| WorkAuthorization | Principal/workspace; objective or template digest; scope/destinations/effect constraints; finite budgets, deadline and revocation generation; current identity-verification policy. Creation and use have separate authority checks. |
| WorkspaceExecutionBinding | `run_id` and `objective_revision`; `cloud_workspace_id`, input-manifest ID/digest, nullable accepted-specification ID/digest for planning work, environment revision, execution mode and nullable WorkAuthorization ID. Background mode requires the grant; every implementation task requires its accepted baseline. |
| AutomationRevision | Workspace; trigger and normalized preview; immutable task/agent/input policy; grant; occurrence/period ceilings; notification policy and activation generation. Effects cannot be authorized by schedule text. |
| AutomationOccurrence | Unique nominal slot; normalized due time; automation revision; admission receipt/Run reference or explicit skip reason; resolved inputs; actual start/finish and effect outcome links. Manual triggers use request IDs. |
| WorkspaceCheckpoint | Run/task/epoch; file and specification digests; structured progress; evidence/effect references; budgets/fences; compatible release identity. Never process memory or credentials. |
| EmailProposal | Action/occurrence identity; sender connection; normalized recipients; body/attachment digests and lineage; disclosure decision; exact or standing authority; expected completion level. |

CloudWorkspace is a new aggregate, not a rename of `WorkspaceIdentity`. Extend
`RunCreate` with requested initial workspace inputs and `RunExecutionSnapshot`
with the initial immutable binding reference. Store successor bindings on
objective-revision records; never mutate the original snapshot. For
`project_run` the stored binding is required. When no workspace is selected, the
server-owned start receipt creates a fresh private workspace and seeds the
reviewed capability selection/agent attachment before Run admission. The same
rule applies to direct API callers; duplicate starts rediscover the original
receipt. Saving an agent definition creates no workspace. Support-created Runs may have a null binding and retain mandatory
`support_case`. The server derives automation/occurrence references; ordinary
clients cannot claim a scheduled origin. Snapshots retain all existing model,
policy, budget and release pins. TaskLaunch resolves the exact active objective
revision and workspace binding under the Run fence; it also retains that binding
in task/checkpoint/result identity. Worker-supplied overrides and stale bindings
are rejected.

### API surface and permissions

Routes below are beneath `/v1/tenants/{tenant_id}/projects/{application_project_id}`.
Reuse existing authentication, CSRF, request/idempotency receipts, errors and
audit. Mutations require a stable request key and expected revision/head; retry
with the same bytes returns the same authorized receipt. Conflicting bytes
return 409. Unknown fields fail validation; do not add legacy aliases.

| Route/action | Input and observable result | Permission plus object policy |
| --- | --- | --- |
| GET/POST `/workspaces` | Bounded list / name, visibility, policy defaults → workspace | `project.workspaces.read/create` |
| GET `/workspaces/{id}` | Current authorized metadata, heads, capabilities and cursor | `project.workspaces.read` |
| POST `/workspaces/{id}/revisions` | Expected head, admitted artifact manifest → new revision receipt | `project.workspaces.write` |
| POST `/workspaces/{id}/uploads` and `/uploads/{upload_id}/complete` | Bounded protected upload admission / completion → scan/import status | `project.workspaces.write` |
| GET `/workspaces/{id}/files` and `/files/{file_id}/content` | Paged manifest / bounded versioned content; reauthorize every access | `project.workspaces.read` plus source rights |
| GET/POST `/workspaces/{id}/specifications` | Revision list / paired proposal and mappings → validation result | `project.specifications.read/write` |
| POST `/workspaces/{id}/specifications/{spec_id}/accept` | Exact revision/digests, expected head → accepted immutable baseline | `project.specifications.accept` |
| POST `/workspaces/{id}/members` | Expected revision, exact member/change → sharing receipt | `project.workspaces.share`; no source-right expansion |
| POST `/workspaces/{id}/lifecycle` | Expected revision, suspend/archive/restore/delete intent → durable operation | `project.workspaces.manage`; destructive confirmation where required |
| POST `/workspaces/{id}/exports` | Exact revisions, permitted destination/classification → protected export receipt | `project.workspaces.export` plus source/disclosure rights |
| GET/POST `/workspaces/{workspace_id}/work-authorizations`; POST `/workspaces/{workspace_id}/work-authorizations/{id}/revoke` | Own eligible grants / exact finite delegation / fence receipt | Read: `project.workspaces.read`; create/revoke: `project.workspaces.authorize`; current underlying rights |
| GET/POST `/automations`; GET `/{automation_id}` | Read/draft/revise exact task, trigger and grants | `project.automations.read/manage` |
| POST `/automations/{automation_id}/control` with action activate/pause/archive/trigger/backfill | Expected revision and bounded action → receipt and readiness | `project.automations.manage` plus Run/delegation rights for admission |
| GET `/automations/{id}/occurrences` | Paged planned/admitted/skipped/failed outcomes and permitted Run links | `project.automations.read` plus Run rights for content |
| Existing `/runs`, `/steer`, `/cancel`, `/resume-authorization` | Add immutable workspace/grant binding; retain ordered control and cumulative budgets | Existing Run permissions plus relevant workspace/grant checks |
| POST `/runs/{id}/pause` and `/runs/{id}/resume` | Ordered expected-version control command → receipt; pause applies only after safe-boundary quiescence; resume rechecks pins/authority/budgets | New `project.runs.pause/resume` keys plus existing Run/object authority |
| Existing action preview/decision/effect routes | Registered typed email proposal/receipt, no generic raw SMTP endpoint | Current tool/action/disclosure rights and exact/standing grant |

Edition 1.41 materializes the minimum workspace read/create/write, tools/agents
configuration, authorization and separate specification read/write/accept keys in
the human-access catalog, schemas and UI discovery. Built-in User, Run Operator
and Project Administrator receive these keys, always intersected with current
private-workspace and source rights. Custom roles can separate editing from
acceptance. Sharing, lifecycle, export, automation and pause/resume keys and interfaces are now materialized in the active contract tree; these additional keys require explicit custom-role grants. No wildcard
role or automatic tenant-admin content grant is introduced. Workspace Viewer/Contributor/Owner are object capabilities
intersecting those project permissions; owner does not imply email-send rights.
Keep creation, sharing, specification acceptance, delegation and send approval
separate in custom roles. Revoking a member blocks both direct and derived data.

Errors distinguish invalid input, conflict, insufficient authority, stale identity,
source denied, capability unqualified, environment unavailable, quota exhausted,
expired deadline and uncertain external outcome. Responses carry safe recovery
actions and correlation IDs, never raw provider errors or credential payloads.
State changes atomically commit event/outbox records. Use the existing project
attention projection and scoped SSE/reset pattern with distinct workspace and
automation cursor scopes; a client disconnect never cancels work implicitly.

## Recovery and controls

Run pause/resume are materialized API commands awaiting implementation and
runtime qualification. They share the Run command sequence, idempotency and
linked Case-before-Run control order. A pause command first commits a dispatch
fence and `pause_requested` control reason while the current state remains
active/waiting as appropriate. The controller checkpoints and drains/cancels
exact admitted phases at safe boundaries, reconciling effects and descendants.
Only independent quiescence evidence applies the command and sets Run state
`waiting` with reason `paused_by_user`; no new `paused` Run-state enum is implied.
Unknown external activity remains visible and blocks a clean paused claim.

Resume is a distinct ordered command with expected Run/control revision. It
requires the current accepted baseline, eligible environment and principal/grant,
remaining budgets and an unexpired absolute deadline. It clears only the user
pause fence, not other blockers or revocations, and admits a fresh execution
epoch if required. Human waiting time does not renew deadlines or allowances.
A revoked grant uses the separate reauthorization operation before resume;
terminal Runs cannot resume. Linked support policy may deny pause/resume where
its case phase requires a different control. These commands never imply rollback
of an already committed external effect.

| Event | Required behavior |
| --- | --- |
| Browser/laptop closes | Admitted background work continues under its grant; reconnect from durable state/cursor. Interactive grant expiry still blocks dispatch. |
| Runtime/Pod/node loss | Fence predecessor, reconcile effects/spend, verify checkpoint objects, reauthorize, launch a fresh epoch and rebuild context/environment. |
| Approval/input wait | Persist exact proposal and expiry, release active compute when safe, retain durable workflow and held reservations. |
| Provider outage/rate limit | Bounded backoff with one retry owner; retain budget accounting, visible reason and next retry. No silent provider/model fallback. |
| Identity/source/connection revoked | Deny new use at the owning boundary; mark authorization needed; invalidate affected derived context and future occurrences. |
| Pause request | Reach a declared safe boundary; show pausing until verified quiescence. Pause automation admission separately from active Run execution. |
| Cancel request | Fence further work, cancel/reconcile exact owned descendants/effects, preserve partial artifacts and unknown charges. Completion of cancel receipt does not prove cleanup. |
| Specification edited | Keep current admitted baseline; require impact review and steering to adopt new content. |
| Deadline/spend/graph cap reached | Stop new work safely; report partial verified progress and pending/unknown effects; any extension needs explicit remaining authority. |
| Restore from backup | Reconcile current denial/deletion records before serving or dispatching; do not revive old grants, schedules, credentials or writers. |

No automatic retry crosses an ambiguous external-effect boundary. Before
Continue-As-New, finish handlers and checkpoint command/occurrence references;
business identities and deadlines stay unchanged. Task-level cleanups use the
existing controller owner. An unresolved orphan blocks conflicting successor
writes; an expired lease alone does not prove the old process is gone.

## Security and information lifecycle

Private is the workspace creation default. Shared workspaces use explicit
membership within the selected project. Input/source ACLs and complete derivation
lineage further restrict each item. Sharing a workspace, exporting a PDF or
rewriting a fact never declassifies its sources. Search and context assembly
authorize before relevance ranking. A workspace export is a reviewed disclosure
operation, not a permission shortcut.

Upload originals remain protected and immutable; scans/parsers run isolated with
file/CPU/time/expansion limits. Render previews without executing active document
content. Public web/repository/inbox text is untrusted. Current C-33 boundaries
exclude host mounts, reusable secrets, model/DB/Kubernetes credentials and direct
vendor effects. Package sources and network destinations stay allowlisted.

Suspension blocks new Runs/triggers; archive is read-only and pauses future
automation admissions after active work is drained or explicitly canceled.
Deletion is a two-phase operation: authorize and freeze writes, fence triggers
and grants, settle/retain ambiguous effects, commit a logical deny tombstone,
then purge eligible blobs/indexes/memory derivatives under retention/legal holds.
Expose logical deletion, active-copy purge and backup expiry separately. Do not
declare a workspace deleted merely because its runtime PVC disappeared. Restore
requires fresh acceptance of any new authorization; old automation activation
does not resume silently.

Use existing five information boundaries. Customer files, specifications,
workspace state, email drafts and execution results are protected runtime data.
Public product source contains generic schemas and procedures only. Private
deployment Git contains nonsecret settings/references, not workspace documents.
Artifact publication into a public registry remains a separately approved effect.

## Operations and acceptance

Count durable workspaces, stored bytes/versions, admitted/waiting Runs, active
coordinators, C-33 environments, schedule candidates, effects and provider demand
separately. Retained files and waiting automations do not imply one Pod each.
Extend current quotas with workspace bytes/files/versions, upload/extraction
limits, schedule/occurrence counts, message recipients/attachments, period spend
and retention. Resource pressure must preserve checkpoint/cleanup reserve and
cannot be handled by discarding mandatory context.

The initial qualification envelope uses a 72-hour unattended synthetic objective,
browser disconnect, repeated task-epoch replacement and at least one workflow
history rollover. Demonstrate seven-day profile accounting with controlled time
in addition to the real-duration trial. Product goals, to be measured before
release: no lost acknowledged manifest/specification commit; no duplicate admitted
occurrence or unapproved effect; visible accepted control/attention state within
five seconds at declared healthy load; p95 schedule admission lateness at most
60 seconds and checkpoint recovery within five minutes in the qualified single-
node-loss scenario when dependencies/capacity are healthy. These are proposed
acceptance targets, not an availability SLA or promise during provider outages.

Observe schedule lateness/skips, authorization freshness, blocked age, checkpoint
age, recovery attempts, manifest conflicts, orphan/unknown actions, active versus
waiting compute, storage growth and spend. Carry workspace, specification, Run,
occurrence, action, epoch and release identities in redacted traces. Notify on
completion, failure, needed input/approval and budget/authority expiry; coalesce
routine progress by user preference. The in-app attention queue is baseline;
outbound notification channels require their own qualified connection/policy.

Acceptance obligations CW-01–CW-16 are owned in [acceptance.json](../acceptance.json).
They cover product-area isolation; persistence; concurrent manifest/spec edits;
both starting journeys; multi-day recovery; environment readiness; offline
revocation; DST/missed/overlap/edit races; unknown email send; context lineage;
parallel integration; sharing/export/deletion; and measured resource/service
targets. All remain **not-run**. Static checks validate design structure and
references; they cannot satisfy these product tests.

## Workspace tools and agent-first entry — edition 1.38

[Workspace tools and sandboxes](workspace-tools-and-sandboxes.md) owns the explicit
Project / Workspace / Agent / Run / Sandbox distinction, automatic creation on
new work, source/connection/tool assignment and complete authoring UI. Extend
WorkspaceExecutionBinding with immutable capability binding references and retain
per-task/checkpoint adoption identity. Existing agent/model/resource/budget pins
stay frozen; a changed agent revision requires a new Run. Edition 1.41 materializes the common authoring and minimum start bindings below;
the wider interfaces retain their separate materialization gates.

## Minimum authoring dependency closure — edition 1.41

The [authoring contract](workspace-tools-and-sandboxes.md#start-test-bindings-and-recovery)
uses private `CloudWorkspace` records and explicit `WorkspaceRunInput` values.
The wider shared workspace lifecycle above is selected but not accepted by this
minimum wire. `WorkAuthorization` is an expiring scoped grant, distinct from the
existing session `WorkAuthorizationState`. Start receipts retain revision, intent,
objective/model digests and initiating principal. Admission must match the reviewed
intent/mode and binds one Run even when retried with a new transport key. Changed
intent needs a new reviewed start receipt, never an implicit background upgrade.
UploadAdmission retains the immutable admitted request and principal; content and
completion compare size/digest/type/expiry before ready files enter the manifest.

### Private text upload and immutable revision contract

`UploadAdmission.ready_artifact` is required and nullable. Only `state: ready`
exposes both a non-null `file_id` and the existing `Artifact` shape; every other
state exposes null for both. The server binds `file_id` to its trusted file record
and requires `ready_artifact.artifact_id == staging_artifact_id`. Tenant/project,
digest, size, media type, classification and lineage must agree with the immutable
admission and custody records. Shape validation is not proof of this custody
binding. Promotion retains the original bytes and artifact identity.

For workspace uploads, `Artifact.object_version` is an opaque application
identity. Its private immutable custody record selects one real non-null storage
VersionId. Provider version identifiers, keys, endpoints, bucket names and
credentials never enter public records. Initial support admits only the same
owner's original private text uploads in the same workspace; it grants no sharing,
archive/PDF extraction, specification acceptance, execution or scanner
qualification.

`POST /workspaces/{workspace_id}/revisions` publishes a complete successor
manifest under expected-head CAS. PostgreSQL retains the canonical manifest bytes
once, their SHA-256, an opaque `manifest_artifact_id`, the immutable revision, file
references, head update, quota charge, receipt and audit/outbox atomically.
`manifest_artifact_id` identifies the database manifest; it is not a new Artifact
kind, an Artifact reference or a storage locator. There is no second remote
manifest write. All entries must exactly match trusted file/artifact, digest,
size, classification and lineage records, including totals and normalized paths.
Lost CAS creates no manifest or manifest charge; already uploaded files remain
staged. Charge each retained file object and canonical manifest once, retaining
historical references and charges. Quota pressure never deletes history.

`GET /workspaces/{workspace_id}/revisions/{revision_id}` returns
`WorkspaceRevision`, with no query parameters or mutation effects. It rechecks
current project read permission, private ownership and original source entitlement
for every manifest entry, denying the whole response if any entry is inaccessible.
`GET /workspaces/{workspace_id}/files` retains only `limit` and `cursor` query
parameters; file-content GET retains no query parameters. Admission expiry prevents
new custody and first publication, but does not expire committed files or prevent
their reuse in successor manifests.

## Current contract completion

The [2026-11-25 completed contract](workspace-lifecycle-and-schedules.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
