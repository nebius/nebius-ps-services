# Workspace tools and boundaries: design review and delivery plan

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

20 November 2026 · edition 1.38. Scope includes the user's follow-up questions:
whether workspaces belong inside projects, whether they are worth retaining, and
how creating/running an agent relates to a terminal session, and the complete
agent-creation interface, including model, reasoning, permissions and environment.
Delivery remains
not-started; runtime and usability qualification remain not-run.

## Selected decision and ownership

Keep **Project → Workspace → Runs**, with sandboxes allocated only for admitted
execution. Make **Create/select agent → Start work** the primary journey. New
independent work can automatically create a private workspace; explicit reuse
or continuation retains selected files/context. Agent definitions are reusable;
an agent attachment is neither a live agent process nor a security principal.

The [normative behavior](../behavior/workspace-tools-and-sandboxes.md) owns
REQ-WT-01–REQ-WT-10. [Research](../research/workspace-tools-and-boundaries-2026-11-20.md)
records original sources and alternative analysis. Existing installation,
credential, Run, effects, artifact and containment owners remain canonical.
Workspace selection narrows capability use; it is not a fourth authority tier.

The root user's requests supply durable intent for easy tool upload/connection,
per-agent use, session isolation and direct agent creation/start. A logical
workspace, automatic fresh-work creation, exact intersection and gradual UI
disclosure are selected design decisions. Their usability requires later proof.

This standalone directory has no Git root or tracked canonical spec pair. The
existing design layout remains the requested destination, as in edition 1.37;
no shadow docs pair or Git-bound paired publication receipt is claimed. The
spec-maintenance method supplies stable IDs, traceability and separate delivery
status within that layout. No application implementation or live change occurs.

## Architecture and security review

| Category | Finding | Disposition |
| --- | --- | --- |
| Product/value | Workspace-first onboarding adds a noun before users can run an agent. | Agent-first path, automatic fresh private work context; named/reused workspaces are explicit choices. WT-01/WT-14. |
| Domain | Project, workspace, terminal session and sandbox can appear interchangeable. | Distinct ownership/lifetime table and execution diagram; no workspace VM/namespace. WT-01/WT-09. |
| Authorization | Unioning workspace and agent tools would expand capability. | Explicit intersection, dependency closure preview and current dispatch checks. WT-03. |
| Privacy | Sharing a workspace could expose private connection accounts or catalog results. | Execution-principal eligibility, scoped projections/cache keys, current data/destination checks. WT-05/WT-11. |
| Trust | Uploaded stdio server could be mistaken for reviewed vendor code. | Distinct execution classes; uploaded code receives no raw upstream/control credential. WT-08. |
| Supply chain | Importing scripts/hooks or local settings could activate code implicitly. | Quarantine/validation, explicit import, read-only exact bundles and isolated tests. WT-06/WT-08. |
| Reliability | Composed install + connect + assign could report success after only one step. | Durable subreceipts, explicit partial state, idempotent retry and CAS attachment. WT-02. |
| Recovery | Frozen Run pins might conflict with revocation/update or workspace deletion. | Denial generations fence immediately; additions require explicit adoption; retain uncertain effects. WT-10/WT-13. |
| Scale/cost | One permanent machine per workspace would consume idle capacity. | No compute at creation; bounded per-task allocation and separate retained storage accounting. WT-09/WT-14. |
| Authoring | A short form can hide model restrictions, shared configuration, test effects or automatic execution. | Purpose → Capabilities → Review; qualified model/effort controls; configuration check, test, create, start and schedule remain explicit operations. WT-15–WT-18. |

The system-design checklist covered domain/data/API ownership, reliability,
authorization, privacy, operability, cost and delivery. Fixed React/TypeScript/Vite,
FastAPI/Pydantic, PostgreSQL, Temporal, OpenAI Agents SDK and C-33 architecture
remain selected. No app-stack or AI-stack reselection was needed. Agent-specific
review retains deterministic control and least-privilege tool use; optional
explanations, fixed model workflows and dynamic task agents remain separate
behavior classes. Nebius consultation confirms storage primitives only, not
runtime or mounted-filesystem isolation. All 33 component identities remain.

## Formal materialization boundary

The existing edition 1.36 strict wires still do not represent edition 1.37/1.38
workspace additions. Before exposing any new endpoint, W-01/W-02 must deliver a
matched candidate that includes:

1. Workspace creation/start receipt semantics, selection, attachment, setup
   receipt, resolved binding and scoped readiness schemas; finite bounds,
   immutable references, permission vocabulary and lifecycle/error branches.
2. Workspace/agent/input selection in Run creation and immutable initial snapshot,
   per-objective binding and per-task/checkpoint adoption records. EffectiveToolsView
   and EffectiveExtensionBundle must bind their workspace/attachment context.
3. Strict OpenAPI operations and operation-to-permission registration, object
   access and non-disclosing errors. Do not add workspace to installation scope
   or tenant/project authority order.
4. Composite ownership/FKs, dependency closure/selection constraints, one default
   attachment if selected, idempotent start/setup receipts, expected-head CAS,
   denial generations and atomic outbox behavior. Lock ordering follows the
   existing tenant/project → workspace → Run/task control discipline.
5. Positive/negative schema fixtures and executable resolver/lifecycle cases,
   client generation and end-to-end owner tests. New acceptance entries are
   obligations, not implementations of these tests.
6. Agent authoring/reference selections, exact model/adapter reasoning capability
   profiles, AgentSettings revision/Run/request pins, validation errors and client
   forms. W-04 must prove supported settings reach the provider unchanged and
   unsupported settings fail before dispatch; no silent fallback is allowed.

Catalog metadata and prose in this amendment cannot certify those missing wires.
No live clients or consumers were inspected; no destructive migration assumption
is made. No legacy aliases, silent protocol downgrade or dual behavior path is
planned. Existing project/support paths remain selected intentional behavior.

## /plan handoff

**Objective:** deliver easy per-workspace/per-agent capabilities and clear durable
work versus disposable execution using the existing application owners. Inspect
the planned public application root before implementation; it was empty during
this review. No new repository topology or scaffold is created by this task.

**Selected alternative:** logical workspaces with agent-first automatic creation,
project-owned installs/connections, deterministic narrowed bindings and isolated
execution. Rejected baseline: workspace = permanent VM, a new install authority
per workspace, blanket tool unions, or workspace as a presentation-only folder.
Project + Runs only remains a possible smaller product if retained independent
initiatives are explicitly removed from requirements.

| Step | Vertical outcome / planned modules | Proof before advancing |
| --- | --- | --- |
| W-01 | `api`, `app-db`, `web` foundations: formal materialization; create agent/start draft/private work context; authoring/model profiles, upload and selection/attachment object rules | WT-01/WT-03/WT-04/WT-06/WT-16 scoped schema, authorization, idempotency and CAS cases; no fake executable readiness |
| W-02 | `api`, `workers`, existing controller/effect foundations: durable setup and Run bindings, denial/adoption records, partial receipts | WT-02/WT-05/WT-10/WT-13 transaction and replay clauses; preserve existing offline authority qualification |
| W-03 | `knowledge`, artifact/context owners: current source lineage through selected inputs and tool outputs | WT-11 entitlement and hostile output clauses; no cross-workspace catalog/context leak |
| W-04 | `controller`, `sandbox`, integrations, trusted runtime: qualified task copies and uploaded integration containment; exact MCP/skill/hook invocation and model/effort dispatch | WT-07/WT-08/WT-09/WT-12/WT-16; existing I-03/I-16 and TP/RM/EX containment gates before uploaded execution |
| W-05 | `memory` applies existing governed retention/lineage to selected workspace context | WT-11/WT-13 source revocation and no authority through memories |
| W-06 | `web`, `api`, integrations: complete agent-first and Add/Test/Assign journeys, updates/detachment and privacy controls | All applicable WT user journeys; freeze I-20 supported examples and representative user tasks; never send test effects implicitly |
| W-07 | Cache owners: auth-scoped catalog/readiness caches only when useful | WT-05/WT-07/WT-13 with stale/denied/unknown observations and restore barriers |
| W-08 | Full release operations, resilience, security and usability | WT-01–WT-18 exact-release evidence plus every inherited support, containment, workspace and provider gate |

**Acceptance:** empty and multi-workspace projects; repeated Create/Start after
lost acknowledgments; distinct agent roles; missing/deleted dependencies;
personal account sharing/revocation; hostile archives/settings/scripts; MCP
schema/catalog drift and unsupported input requests; duplicate effects; stale
writers; node loss and checkpoint reconstruction; removal during execution;
retention/restore; supported/unsupported model reasoning settings; deterministic
configuration checks versus effectful tests; draft/live revision preservation;
source privacy; keyboard/mobile setup and hierarchy comprehension. Freeze
fixtures, measurable criteria and intervention boundaries before live trials.

**Rollout:** deliver agent creation and workspace context first, then existing
qualified read capabilities, then uploaded execution after containment, followed
by qualified hooks/stdio and effectful integrations. Use feature gates for
unfinished slices, never to waive release obligations. No additional service
control plane or infinite default resource allocation is introduced.

**Rollback:** stop new affected admissions; fence selection/attachment/connection
dispatch; reconcile and drain exact owned work; keep artifacts, receipts and
denial state. Restore a qualified complete release/selection only with current
authority. Do not delete user work, uninstall a shared package, resurrect grants
or run an older writer against incompatible newer records.

**Documentation and checks:** update README, main design, owning behaviors,
extension/data/protocol/component/acceptance/delivery/readiness catalogs and
validation evidence. No CHANGELOG exists here. Run the native contract validator
and changed-scope Markdown checks; independent review and security analysis are
design evidence. Application/browser/runtime tests await implementation. Existing
HTML previews remain earlier studies and must not imply the new journeys exist.

## Open qualification and evidence

I-20 freezes the supported import/profile and model/reasoning matrices, complete
hosted skill/hook mapping, untrusted stdio broker compatibility, full agent
authoring and setup usability, and bounded
discovery/startup load. It does not replace I-03 containment, I-16 environments,
I-17 offline authority or I-18 email-provider proof. Unsupported credential or
runtime requirements remain visible blockers for the affected capability while
independent drafting/qualified work can continue.

Research/design confidence is high for separating data, execution and authority;
value and operational feasibility are hypotheses until representative user and
runtime trials pass. Alignment results are recorded in the
[main validation report](../../Agent-Execution-Platform-Design-Validation.md).

## Independent review corrections

The initial bounded review identified three inconsistencies, corrected in the
normative behavior and acceptance obligations before final alignment:

- An agent revision change could alter frozen model/resource/budget ceilings.
  Changing those pins now requires a new Run; in-Run adoption stays within the
  existing frozen revision and authority ceilings.
- A fresh automatic workspace lacked a defined initial tool selection. Its start
  receipt now seeds the reviewed eligible agent dependency closure and initial
  attachment before admission; partial failures preserve recoverable draft state.
- An optional user workspace selector appeared to permit a stored project Run
  without a workspace. Omission now means automatic creation; case-led support
  retains its explicit workspace-optional path.

These are design corrections, not evidence of an implemented runtime repair.
