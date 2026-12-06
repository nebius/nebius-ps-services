# Workspace tools, agent assignments and execution environments

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Edition 1.41 · selected design and common typed contracts · delivery **not-started** · runtime
qualification **not-run**. This extends [cloud workspaces](cloud-workspaces-and-automation.md),
[hosted extensions](hosted-extensions.md) and [task containment](task-permissions-and-sandboxing.md).
[Research](../research/workspace-tools-and-boundaries-2026-11-20.md) explains the
evidence, including whether a workspace is worth retaining. The
[delivery review](../reviews/workspace-tools-and-boundaries-2026-11-20.md) identifies
the strict schemas/API/permissions still to materialize. No new runtime engine,
installation authority, secret store or infrastructure service is selected.

## Requirements

| ID | Required outcome | Acceptance |
| --- | --- | --- |
| REQ-WT-01 | Users create agents for different work and start them directly; retain a lightweight workspace without mandatory workspace setup. | WT-01, WT-04, WT-14 |
| REQ-WT-02 | Add existing, uploaded or connected capabilities from the workspace with clear access, test and readiness results. | WT-02, WT-06 |
| REQ-WT-03 | Assign selected capabilities to one or several agents without granting them every project tool. | WT-03, WT-04 |
| REQ-WT-04 | Keep package installation, connection consent, workspace membership and action authorization distinct. | WT-05, WT-11 |
| REQ-WT-05 | Resolve versioned capabilities and dependencies deterministically, with no silent expansion or unsupported component omission. | WT-03, WT-07 |
| REQ-WT-06 | Adapt skills and hooks to AEP's admitted execution and policy boundaries. | WT-06, WT-08 |
| REQ-WT-07 | Integrate sandbox execution with workspace files and environments while preserving their different lifecycles. | WT-09, WT-12 |
| REQ-WT-08 | Make updates, detachment, revocation, recovery and deletion safe for existing work. | WT-10, WT-12, WT-13 |
| REQ-WT-09 | Show provenance, effective access, blockers, cost and progress without exposing secrets or private workspace metadata. | WT-02, WT-05, WT-14 |
| REQ-WT-10 | Provide a complete, accessible agent-creation interface with clear save/enable/test/start distinctions and reusable configuration separated from task inputs. | WT-15–WT-18 |

## Why retain a workspace inside a project

**Yes: one application project can contain several cloud workspaces.** Retain
that relationship because AEP serves multiple continuing initiatives, each with
its own files, accepted specifications, agent assignments, environment and results.
It must not require users to create another project, reconnect accounts or
reconfigure project infrastructure for every initiative.

| Concept | Responsibility | Example |
| --- | --- | --- |
| Tenant | Organization identities, governance and aggregate ceilings | A company |
| Project | Team/access and operational boundary; connections, installations, policies, aggregate budgets and execution namespace | Platform engineering |
| Workspace | Durable, own/shared-object work context within that project | Implement service redesign; weekly reporting |
| Agent definition/revision | Reusable configured behavior and capability ceiling | Researcher; implementation agent |
| Workspace agent attachment | Which exact agent revision may work here, with narrower capabilities and bindings | Researcher can search; implementer can edit selected files |
| Run/task | One finite authorized attempt and its bounded units of work | Implement the accepted design revision |
| Sandbox / execution environment | Replaceable isolated process/filesystem boundary for a task or integration attempt | Python tests for one task epoch |

This is a logical resource hierarchy, not a chain of dedicated machines. Creating
a workspace creates metadata and bounded artifact storage only: no namespace,
VM, runtime Pod, model session, OAuth grant or running agent. The existing project
controller retains namespace ownership. Many Runs can belong to one workspace;
one Run can need zero, one or several independently admitted sandboxes. Agent
attachments are saved configuration, not resident agents or active compute.

The primary journey is **Create/select agent → Start work → prompt or upload →
Run**. Saving an agent creates a reusable definition only. Starting independent
work defaults to a fresh private workspace created as part of the same durable
start receipt; there is no separate workspace wizard. The composer lets users
explicitly reuse an eligible workspace. **Continue work** retains the existing
workspace and resumes its eligible Run or explicitly starts a new Run against
selected saved inputs. Retries and duplicate clicks rediscover the original
start receipt and workspace; they cannot create another workspace or Run.
Workspace creation and Run admission have separate visible receipt states:
if admission fails, preserve the user's workspace/draft and retry only admission.
Enforce normal object rights, count/storage quotas and lifecycle fences. Never
silently reuse another work session's context or revive an archived/deleted
workspace. Project selection remains explicit. Users may also create/name a
workspace first for document-led work or collaboration.

For automatic creation, the start preview resolves the chosen agent's explicit
optional installation roots and complete eligible dependency closure, then seeds
the workspace selection and its initial agent attachment with those exact IDs,
component/operation restrictions and revisions. Only existing currently usable
connections are bound for this principal; a template never supplies another
user's personal account. Persist selection, attachment and immutable binding
before Run admission. Show missing dependencies/access as a scoped readiness
blocker with a saved draft. Explicit reuse of an existing workspace requires
its current selection intersection; it cannot silently add the agent's tools.

The laptop analogy is: agent = configured Codex-like worker; Run/session =
starting that worker on a task in a terminal; workspace = its saved working
files/context; sandbox = the isolated machine/container used for code execution.
A terminal process alone does not provide a security boundary. Independent Runs
have isolated context and execution even when the user explicitly selects the
same durable workspace; only authorized pinned input versions are shared.

No nested workspaces, workspace-specific installation service, separate workspace
RBAC role catalog, new identity provider, billing account or quota replenishment
exists. Workspace membership and own/shared-object restrictions narrow existing
project rights. Limits may allocate a smaller share of project capacity, never
multiply it. Sharing one workspace exposes only authorized selected content;
it grants neither project administration nor the owner's connected accounts.
General project Run APIs remain usable without an explicit workspace selection:
their start receipt creates a fresh private workspace before admission and pins
the initial WorkspaceExecutionBinding. Case-led support may remain workspace-free;
requiring code execution alone does not force a user-visible cloud workspace.

Retain the object even for a project with one workspace, but hide unnecessary
selection steps. Validate that users can distinguish Project, Workspace and Run.
If the future product is deliberately reduced to one short-lived task per project
with no retained initiative context, reconsider the object before implementation.
That is not the current accepted multi-day/multi-purpose workload. Benefits are
design hypotheses to measure, not proof from another product's terminology.

## Easy onboarding and assignment

### Agent creation and first-run interface

The **Agents** page lists eligible definitions with purpose, active/draft revision,
model/default, capability count, readiness, last test and active Run count. Provide
**Create agent**, **Start work**, **Edit**, **Duplicate** and **Disable** where
authorized. A Running count describes Runs; it must not imply that a saved
definition is a continuously running process. Scope is the selected project.

Create has three short sections with saved progress and advanced details collapsed:

| Section | User-facing content | Required versus optional |
| --- | --- | --- |
| 1. Purpose | Name; “What should this agent help with?”; blank or qualified template; editable reusable instructions; example tasks | Name and bounded instructions required; a template or accepted suggestion may fill instructions. Description, examples and icon optional. Display project/configuration visibility. |
| 2. Capabilities | Tools & Connections; reusable reference sources; selected/default model; supported environment preset; action-policy summary; finite usage profile | Resolve required template/runtime/resource/budget/output references deterministically. Optional tools, sources, memory and delegation start empty unless explicitly included by the selected reviewed template. Inherited locked controls remain visible. |
| 3. Review | Plain-language behavior summary; exact selected version; tool/data/effect scope; eligible account bindings; environment and limits; configuration visibility; missing prerequisites and test evidence | Confirm resolved values before enabling. Save incomplete work as a draft with specific blockers. Do not describe configuration as tested when it has only been validated. |

Provide **Describe it** and **Configure manually** as two editors for the same
candidate, not separate configuration models. Assisted authoring can suggest
instructions, tools and a template, showing reviewable changes; it cannot select
secrets, accept permissions, enable schedules or run tests implicitly. Retain a
manual path if the model is unavailable. Model-assisted drafting is a separately
visible bounded inference action; its output is untrusted and non-authoritative.

Required runtime/profile IDs are resolved from approved catalogs behind friendly
presets. Do not ask ordinary users for Pod images, namespaces, schema IDs or
service-account settings. Show the actual model/provider and qualification state
when using a project default; pin its resolved revision at Run admission. An
unavailable/deprecated model produces a blocker, never automatic substitution.
Advanced options expose supported provider/model settings and policy-limited
budgets only; hide unsupported knobs and preserve inherited bounds.

The model picker lists only current eligible project models and explicitly
granted tenant models, with provider, capability/qualification state, context/
output constraints and available usage information. **Reasoning effort** appears
only when the exact model/adapter profile supports it. Populate choices and the
recommended default from the qualified profile; do not hardcode a universal
low/medium/high list or equate another provider's controls. Explain the latency/
usage tradeoff without promising better results. Persist the selected setting
in the agent revision and pin it in the Run's model-request configuration;
validate the final provider request. Model changes reset incompatible options
for explicit review. Changing effort on a saved agent creates a revision for
new Runs; it does not alter a running task or increase its budget. Unknown
support is unavailable, not silently ignored. Edition 1.41 materializes profile capability metadata, AgentSettings, model binding
references and synthetic negative fixtures. Native request enforcement remains
a W-04 runtime qualification gate.

Show **Permissions** as per-tool allowed operations and target/data scope, plus
an understandable summary such as read sources, edit selected work files,
propose external changes or perform currently authorized actions. These labels
summarize exact profiles; they are not alternative blanket permission modes.
Show what still needs account access, task authorization or exact action review.
An author cannot grant the agent more rights than current policy/user authority.

Show **Execution environment: Automatic** by default. Derive whether code
execution is needed from selected capabilities and task inputs. Pure conversation
and governed remote calls may need no C-33 instance; parsers, uploaded code,
shell, build and script operations still require their qualified isolated path.
Advanced users can choose an eligible environment preset. **No code execution**
is allowed only by removing/disabling capabilities requiring code, with a visible
capability diff and readiness check. It must never mean running code without
isolation. A sandbox is not an optional permission bypass or a default permanent
computer for every saved agent.

Keep **reusable reference knowledge** distinct from **files for this job**.
Reference selection uses existing source/artifact owners with provenance and
current per-user entitlement; referencing a source does not copy its access.
Task documents, customer inputs and acceptance criteria belong in the Start work
composer/private workspace. Authoring uploads default to a staged candidate
owned by the existing protected artifact intake; users choose whether the file
is an eligible reusable reference or a future task input. No workspace is needed
merely to save the agent. Unattached candidates expire under existing retention.
AgentSettings reference selections and minimum workspace bindings are typed in
edition 1.41; never embed private file content in shared instructions.

Agent definitions remain project-visible to authorized agent readers under the
existing contract. Say this before saving; do not offer a fictional private-agent
toggle. Private work content is workspace-scoped. Reuse/sharing/duplication of
configuration never shares files, personal accounts or existing Run transcripts.
Copied connection references needing consent show configuration-required. A
future private-definition mode needs its own explicit object-access contract.

The review page offers **Save draft** or **Create agent**. Create agent composes
the existing draft-create → validate → activate operations with durable
subreceipts and exact-revision checks; it does not start a Run or workspace.
Success says **Agent ready — no work started** and offers **Start work**.
If validation/activation fails, preserve the draft and show the specific failed
step; retry cannot create a duplicate definition. The API's individual lifecycle
operations remain canonical. Do not overload Create with a hidden first task.

The selected initial activation-admission increment rejects unavailable current
configuration/model/installation/capability authority with HTTP 409 and no state
change. Preserve the draft, active predecessor and existing validation receipt;
the rejected transaction creates no activation receipt or work. Authenticate and
authorize currently, validate the exact revision/digest and recheck after waits.
Saved diagnostics and manually validated rows cannot supply activation authority.
This increment has no positive activation producer; actual eligible activation,
successful durable subreceipts and Create-agent composition remain prerequisites
for the success journey above. No qualification boolean or new receipt model is
introduced to fill that gap.

**Check configuration** is deterministic and executes no model/tool/script.
**Test agent** starts a separately admitted Run against an exact enabled revision
in a fresh private test workspace. Before starting, show selected test inputs,
maximum usage and allowed destinations. Use draft-only behavior or explicitly
declared synthetic provider profiles by default, through the same authorization
and effect owners; label simulated outcomes. If actual tools are chosen,
identify them and obtain matching authority.
This is not a claim that a remote write can be dry-run safely. A test cannot send
email, publish or mutate production merely because its button says Test.
Retain visible results, tool calls, denied actions, costs and independent checks.
No test pass implies general safety or readiness for all future tasks. Draft edits
remain untested until a new exact revision is enabled and tested; the old active
revision stays intact if replacement activation fails. Testing an unavailable
capability stays blocked; do not fabricate a successful preview.

**Start work** opens a composer showing the agent/revision, task objective,
optional uploads, desired deliverable/success criteria, fresh-workspace default
or explicit existing-workspace choice, actual model/tools, limits and effect
policy. When inputs imply coding or document creation, show the relevant ready
environment preset. Show blocked fields beside actionable fixes; preserve input
across reconnect, upload/configuration handoff and CAS conflicts. Creation is
optional configuration work; starting always has finite execution authority.

**Run now** is the default. **Schedule** opens the existing Automations flow with
time zone, occurrence preview, offline authorization, expiry and spending/action
limits. Scheduling is not a boolean on AgentDefinition and saving/enabling the
agent never activates a schedule. Notifications use the existing attention and
delivery settings. External channel publication is a separate qualified action;
enabling an agent does not expose it publicly. Autonomous work stays within
existing scoped grants and action review; no “full access” or “skip approvals”
toggle is introduced.

Optional delegation uses existing bounded role/group settings and only qualified
roles; keep it out of the minimal creation path. The user can start several
independent Runs or explicitly attach several agents to a shared workspace.
No default role-play swarm, graph editor or separate workflow engine is required.

Use step titles/progress, persistent labels, keyboard navigation, sensible focus,
screen-reader status announcements and inline errors linked to an error summary.
Preserve entered data when navigating back. Provide single-column mobile layout,
non-drag-and-drop file input, explicit save state and conflict review. Returning
from OAuth resumes the exact setup draft after validating state and permissions.
Help explains Agent / Run / Workspace / Execution environment with concrete
examples. Changes to shared definitions require a visible diff; a new agent
revision applies to new Runs and never rewrites active Run pins.

WT-15–WT-18 cover complete creation, configuration/test/start separation, source
privacy, versions, accessibility and resumable setup. Existing UI performance and
WCAG targets apply; no usability claim is made before representative user trials.

### Add tools from the workspace or agent editor

Within **Workspace → Tools & Connections**, use one **Add** flow. Existing shared
project Tools remains the inventory and lifecycle owner; the workspace shows its
selected view. The **Agents** category has a companion **Add agent** flow using eligible templates
or existing definitions, then an explicit capability assignment preview.

1. **Choose source.** Pick an installed capability, connect an app/MCP endpoint,
   upload a skill/hook/plugin folder or ZIP, or import an exact repository commit.
   Native platform tools can be selected without pretending they are MCP servers.
2. **Inspect.** Detect supported types without execution; show name, source,
   pinned revision/digest, scripts, dependencies, claimed publisher, verified
   provenance, requested data/network/effect classes and environment requirements.
   Explain that new installation metadata belongs to this project and is visible
   to authorized tool administrators. Workspace private names, goals, bindings,
   files and connection-account details do not enter that inventory.
3. **Connect and scope.** Select existing eligible connections or use the protected
   account-connection flow. Show personal versus explicitly shared service identity,
   exact account/targets, allowed operations, data destinations and expiry. Secret
   values never belong in the upload, chat, URL, agent instructions or workspace.
4. **Test.** Validate without running uploaded code first. Discovery is not a
   business tool call. An executable test requires qualified isolation and a
   declared finite test scope; writes/sends use a clearly described separately
   authorized test destination. Preserve test receipts and actionable failures.
5. **Add and assign.** Show the exact installation, dependency closure, workspace
   selection and agents that will change. Activate through the existing installation
   owner if necessary, then commit the workspace selection/attachment transaction.
   Show **Ready for this agent** only after both and the current readiness checks.

An authorized user can complete routine installation directly; no new approval
queue or Git review is imposed. Missing rights produce a saved setup draft and a
specific owner/action, not a misleading success. Connection consent and privileged
effects retain their own existing checks. Reuse valid matching consent/authority.
Adding a tool never automatically calls it, runs its scripts, starts a scheduled
job or sends a message. An agent can propose an addition, but cannot install,
grant access or revise its own capability ceiling merely by requesting it.

The composed flow has a durable setup receipt with installation and selection
subreceipts. There is no distributed transaction across a provider OAuth flow,
build job and workspace commit. Lost acknowledgments rediscover original receipts;
retries cannot create duplicate installations/connections or attach a candidate
that never activated. If installation succeeds but attachment conflicts, report
**Installed in project; not attached here** and retry only the attachment after
refreshing the preview. Never uninstall a shared installation as compensation.

| User supplies | Required details | AEP supplies |
| --- | --- | --- |
| Existing/native capability | Eligible entry and intended agents/operations | Current access/readiness and binding preview |
| Remote MCP | HTTPS endpoint; auth profile/connection if protected | Scoped discovery, schema/catalog fingerprint, adapter and destination validation |
| Packaged MCP | Supported pinned package/server manifest, dependency lock and entrypoint | Isolated build/test, execution-profile and credential-boundary checks |
| Skill | SKILL.md and referenced scripts/assets, or exact source commit | Portable-format validation, dependency mapping and progressive loading |
| Hook | Supported AEP event/manifest plus script package | Typed input/output mapping, finite limits and isolated execution |
| Plugin | Manifest of supported components and required dependencies | One atomic package revision; no silently omitted required component |

CLI tools are environment dependencies or reviewed skill scripts under the same
execution rules, not a fifth unrestricted extension kind. Unsupported source-host
fields show a mapping report and a hard incompatibility reason. No arbitrary
`npx latest`, `curl | sh`, uploaded daemon, Docker socket or laptop configuration
is executed during import. Default bounds remain the existing extension catalog.

## Selection, dependencies and current authority

Keep the existing authority order **platform → mandatory tenant → project**.
Workspace selection is an object-level restriction/configuration, not another
positive authority tier. Agent definitions retain their existing selected
installation IDs. Do not union workspace selections into every agent.

For each admitted attachment and task role, resolve as follows:

1. Load current authorized project inventory and mandatory foundation at a
   consistent revision. Resolve stable installation IDs to exact eligible active
   revisions; installed-but-unavailable is not ready.
2. Load the workspace selection revision, exact agent definition revision and
   attachment revision. Optional roots must appear in **all three selections**.
   An attachment's “use selected tools” choice is materialized to explicit IDs,
   not a future wildcard. Subordinate tool/operation selectors only narrow them.
3. Resolve the immutable dependency graph. Every optional dependency must be
   eligible under the workspace, agent and attachment ceilings. Preview missing
   additions and require an explicit revised selection; never silently expand
   the intersection. Required plugin components are all validated/eligible even
   when only some are exposed as model-callable tools. Optional plugin components
   require an explicit manifest designation and resolved selection.
4. Include mandatory tenant components and their declared closure under the
   existing foundation rules. A workspace cannot suppress them. A mandatory
   dependency needing missing current access blocks the affected operation;
   mandatory status cannot grant credentials, data rights or business authority.
5. Resolve non-secret configuration and eligible connection/destination references
   per execution principal and role. Connection use is the intersection of
   current user/delegation, workspace object, project, agent, task, source,
   destination and provider rights. Installation eligibility is not permission
   to use every action a server advertises.
6. Produce one immutable resolved binding and EffectiveExtensionBundle, plus
   separate current readiness observations. Recheck denials before model context
   compilation and every dispatch. Missing mandatory closure blocks; optional
   failure is explicit coverage loss and cannot satisfy a task requirement.

Changing an attachment never edits a reusable shared AgentDefinition. If the
agent ceiling lacks a tool, the editor must show a separate authorized
create/revise-agent operation. Pin the chosen resulting revision explicitly;
other workspace attachments do not auto-switch. Multi-agent roles receive their
own narrowed binding, context, reservations and sandbox identities. Independent
reviewers never share an author's writable tree or credential authority.

Support agents continue to use their required domain policies. Attaching a
general agent to a workspace does not import the support bundle. Required
support governance cannot be removed through workspace selection.

## MCP connection and capability boundary

Preserve the selected **2026-07-28** MCP profile and exact qualified client/server
tuple. AEP's trusted integration/gateway owns the MCP client, not the model, a
workspace directory or arbitrary uploaded code. Current request metadata,
request-scoped JSON/SSE and multi-round-trip input semantics apply; no old
initialization/session-ID or SSE-resume fallback is added.

Discovery authenticates the intended connection and returns only authorized
catalog metadata. Bound page count, catalog bytes, schemas, descriptions, request
time and output before parsing; detect cursor loops and incomplete discovery.
Fingerprint tool identity, input/output schema and relevant semantics. Tool
descriptions and read-only/destructive annotations are untrusted declarations.
The registered adapter's operation/effect profile determines policy. Unknown
effect semantics can be inspected but not executed against a business target.

Catalog change notifications trigger bounded re-discovery and requalification;
they never expose new capabilities to existing tasks automatically. Qualify a
remote service's observed contract and identity; a matching metadata hash does
not prove unchanged vendor implementation. Cache keys include tenant/project,
connection/principal entitlement and installation revision. Do not share a
personal account's catalog or results with another workspace/member.

Use the existing protected connection flow: approved resource/issuer metadata,
PKCE/state/redirect controls, audience/resource validation and minimal scopes.
MCP and upstream vendor credentials are separate. No token passthrough or broad
OAuth-scope expansion follows a tool request. Unauthenticated public endpoints
use the explicit approved none-auth profile, never ambient cookies or headers.
Enforce destination policy on discovery, redirects, DNS/IP and actual dispatch.
Private services require an approved private route; “local” means AEP's cloud
environment, not the user's laptop. An endpoint paste cannot expose the laptop
or create a tunnel.

Sampling, elicitation, filesystem roots and scope escalation remain unadvertised
and denied unless separately qualified under the existing integration policy.
An InputRequiredResult does not authorize a second effect or a hidden model loop;
unsupported input requests return an actionable blocked result without automatic
replay. Future supported multi-round-trip flows must bind original intent,
request state, authority, budget and effect reconciliation before any resubmission.
Account connection remains the product-owned flow, not arbitrary external prompts.

A remote MCP server cannot read workspace files because a root URI was advertised.
The selected baseline advertises no roots. If a capability needs a file, the
trusted artifact facade checks source/audience/destination authority and sends
only the exact selected content with lineage and limits. The server's remote
network is outside C-33 containment; vendor data handling is part of connection
qualification. All business writes use registered effects and independent outcome
verification. Closing an MCP stream never proves remote cancellation.

## Skills, hooks and executable tools

Skills are versioned procedures: selected metadata for discovery, body on
activation, referenced resources on demand. Preserve explicit-only invocation
where declared. Show the active skill/version to the user. `allowed-tools` and
compatibility declarations are requests to map into AEP capabilities, never new
authorization. Missing required adapters/dependencies block the skill visibly.

Reading a skill body requires no sandbox. Executing its script requires C-33
admission with the exact package, environment and task binding. Bind reviewed
extension resources read-only at controller-owned paths outside the writable
user tree. Files named SKILL.md, AGENTS.md, hooks.json or local tool settings
inside uploaded workspace/repository content are untrusted input, not automatic
installation or override discovery. Explicit import creates a reviewed candidate.
Editing a managed package produces a new candidate; it cannot mutate active bytes.

Hooks preserve AEP's existing six events and ordering. Tenant blocking policy
remains mandatory; eligible project hooks are selected for the workspace/agent.
Run them in isolated attempts with redacted typed envelopes, bounded output,
timeout, idempotency, zero unbounded recursion and quiescence before retry.
They can deny, request the normal approval path or return bounded untrusted
context. They cannot grant access, rewrite canonical specs/checkpoints, hold up
cancellation/cleanup or perform business effects directly. Source-host hooks
with full desktop permissions or in-process callbacks are not equivalent.

| Execution class | Placement | Credentials and files |
| --- | --- | --- |
| Trusted agent reasoning | C-21 admitted runtime | Short-lived control/model/tool capabilities; no uploaded code |
| Task shell, skill scripts, hooks, parser/build work | C-33 qualified task/security-domain attempt | Selected file copy and read-only bundles; no reusable control/provider credentials |
| Tenant-uploaded stdio server | Separately admitted untrusted integration containment using the qualified C-33 profile | Minimal protocol channel, selected inputs, mediated network; no vendor secret environment |
| Reviewed first-party/vendor stdio adapter | Existing separately trusted integration workload | Only its own eligible vendor credential and scoped egress; never shares the code-worker boundary |
| Remote MCP service | External qualified endpoint behind AEP gateway | Exact disclosed inputs and destination-bound auth; no filesystem mount |

Do not convert tenant code into trusted integration code because it needs an API
key. A package requiring raw credentials or unrestricted upstream access is
unsupported until a separately reviewed broker adapter provides the required
operation. `stdio` does not itself establish trust. Test/install jobs and each
untrusted integration are charged to their existing finite resource owners.

## Workspace and sandbox integration

For Git engineering, use the [repository workspace contract](repository-workspaces.md).
Project repository resources are selected explicitly for a Run; uploaded files
and tools do not grant repository access. Each writing task gets a private Git
copy and task worktree/branch. Verification and integration have separate Git
custody and sandbox resources; linked worktrees alone provide no security
boundary. Missing checkout recovery never falls back to a user's baseline.

Retain **CloudWorkspace** and **C-33 sandbox** as different concepts. Product
screens say **Workspace** for saved work and **Execution environment** for the
current task's runtime status. Technical contracts keep `cloud_workspace_id`
separate from the existing sandbox `WorkspaceIdentity.workspace_id`, Pod UID,
containment generation and execution epoch. No alias or field rename is needed.

```mermaid
flowchart TD
    P[Project: policy, installations, connections, budgets] --> W[Workspace: durable files, specs, selections, agent attachments]
    W --> R[Run: frozen inputs and finite authority]
    R --> A[C-21: trusted agent runtime]
    A --> G[Governed tools and effect owners]
    A --> S[C-33: isolated execution when needed]
    W -->|authorized immutable input snapshot| S
    S -->|untrusted candidate artifacts| V[Trusted custody and independent verification]
    V -->|compare-and-swap accepted manifest| W
    G --> M[Qualified remote or isolated MCP integration]
```

The controller resolves the admitted EnvironmentManifest and capability binding,
reserves capacity, creates a fresh task/security-domain sandbox, materializes
authorized input versions and read-only extension bundles, then independently
checks readiness. Selected tools need not all be installed into a sandbox:
remote calls remain gateway operations; only qualified local dependencies are
materialized. Never mount the complete durable workspace or a shared mutable
home into all agents. The sandbox has a writable task copy/scratch area and no
direct write path to accepted workspace heads or specifications.

At a checkpoint, stop writers as required, bound and scan the candidate export,
verify the exact source epoch and custody/digests, record the immutable candidate,
then let the existing integration/spec owner commit eligible results. A partial
export or stale writer cannot update the head. The UI reports the last committed
checkpoint; uncommitted scratch may be lost. Killing/rebuilding a sandbox never
deletes saved workspace artifacts, accepts an unverified result or resets spend.

On wait/pause/cancel/loss, fence dispatch and reconcile in-flight tools/effects.
Release resources only after independent containment/quiescence and storage
cleanup evidence. Reconstruct a successor from committed state with current
denials and fresh identity; do not restore process memory or credentials as
authority. An idle workspace has no standing sandbox; cold-start time is visible.
Multi-agent work may use several sandboxes with disjoint write claims. Shared
storage access modes are not application locks or confidentiality boundaries.

gVisor remains the first qualification candidate, not an assurance already met.
Retain runtime/kernel/network/storage tuple testing, enforced shared-filesystem
quotas and the known task-node/database-filesystem exclusion gate. Neither a
logical workspace nor namespace resolves that exposure. No ordinary-container
fallback is introduced when isolation or package compatibility fails.

## Semantic records and commands

Edition 1.41 materializes common selection/attachment/binding types and the
minimum private-workspace start interfaces. Application transactions and
enforcement remain unimplemented. Wider workspace setup orchestration below
remains a composition of existing project owners, not a second installation API.

| Record | Owner and invariant |
| --- | --- |
| WorkspaceCapabilitySelection | C-13/application DB: immutable revision, workspace/project identity, explicit installation/component roots, non-secret configuration/connection references, dependency preview digest, desired/active heads and denial generation |
| WorkspaceAgentAttachment | C-13/application DB: stable attachment, exact agent revision, eligible role, selected subset and binding references, optional default designation, revision/lifecycle and denial generation |
| WorkspaceCapabilityBinding | C-13 resolver: immutable workspace selection, attachment/agent, activation/foundation/policy revisions, role/principal/delegation, dependency closure, configuration/connection authorization references and effective bundle digest |
| WorkspaceToolSetupReceipt | Existing API/workflow receipts: idempotency, actor/scope, safe source digest and installation/attachment subreceipt references; no secrets or upload content |
| Readiness projection | Existing EffectiveToolsView extended with workspace/attachment context, observation freshness, reasons and permitted next actions; observations do not rewrite the immutable bundle |

Extend WorkspaceExecutionBinding to reference the capability bindings for the
admitted objective revision. Initial RunExecutionSnapshot remains immutable.
TaskLaunch and each checkpoint bind the actual effective bundle/adoption record
used, including safe-point package updates. A running objective never derives
authority from the newest mutable workspace head alone.

The route map below is relative to the explicit project workspace collection;
all mutations use current authorization, expected revision and API idempotency:

| Interface | Meaning / required authority |
| --- | --- |
| GET `/{id}/agents`; existing project Tools inventory | Materialized attachment list and project inventory; current workspace object rights required. A separate workspace `/tools` alias is not selected in the minimum wire. |
| Workspace tool setup composition | Use existing project install/connect/test receipts then the materialized selection/attachment commands. A standalone `/tool-setups` orchestration route remains deferred. |
| PUT `/{id}/capability-selection` | Commit a complete reviewed desired selection with `project.workspaces.tools.configure` plus workspace edit/object rights |
| POST `/{id}/agents`, PUT `/{id}/agents/{attachment_id}` | Attach/revise exact agent selection with `project.workspaces.agents.configure`, workspace edit and eligible agent use |
| POST `/{id}/agents/{attachment_id}/detach` | Tombstone attachment and fence affected dispatch; no agent definition deletion or shared uninstall |
| GET `/{id}/effective-tools?attachment_id=…` | Current caller's eligible binding/readiness; no caller-supplied arbitrary principal or credential selector |

The workspace configure permission keys are materialized in edition 1.41 within
the existing role system. Existing `project.tools.install/manage`, agent revision
permissions, connection management/use and action approvals remain independent.
No generic workspace edit permission can install code or consent another account.
Use the existing non-disclosing not-found, conflict, denied, unsupported,
configuration-required, unavailable and quota-exceeded error conventions.

## Updates, removal and recovery

Adding a capability or switching an agent/configuration revision changes a
desired workspace head. Existing Runs do not acquire it implicitly. An agent
definition revision switch requires a **new Run**, preserving the existing
immutable agent/model/template/resource/budget pins. An in-Run capability or
non-secret connection/configuration change must stay within that same admitted
agent revision and all existing ceilings, and uses explicit reviewed steering,
checkpoint reconstruction and current authority. Expanded external access needs
matching new authorization; a binding update cannot increase the Run's budget
or substitute a different model/resource profile. This reviewed capability/
connection adoption uses `adopt_run_workspace_binding` and its atomic ordered
successor transaction. Text-only `RunSteer` cannot request it. Before enabling
the operation, qualify predecessor fencing/quiescence, current authority and
cancel-dominant ordering; old snapshots and consumed budgets remain unchanged.
The existing checkpoint/rebuild path may adopt an installed package update only
when its capability/data/effect ceiling is unchanged and qualification is current;
changed schema, dependencies or authority require an explicit revised binding.
Every adoption produces a new immutable record, never rewrites old evidence.

Removal, detach, connection revocation, project suspension and workspace deletion
immediately increment the relevant denial generation and fence affected new
dispatch, even for pinned historical bindings. Already admitted operations are
reconciled through their owners. Detach blocks affected tasks at a safe boundary
with an actionable reason; it does not automatically attach a replacement agent.
Independent cancellation, containment and cleanup authority continues. Removal
from one workspace does not disable a project installation used elsewhere.

Rollbacks create new eligible activation/selection revisions and revalidate
current rights. Account sharing, copying a workspace or using a template copies
only eligible references and non-secret structure; connections requiring new
consent remain configuration-required. Workspace export excludes secret values,
tokens and executable authority. Deletion fences bindings first, reconciles
owned work and follows artifact/backup retention; shared project installations
and other users' connections are not deleted. Restore replays denial tails
before reads/dispatch, never revives a removed attachment or old grant.

## Operations and acceptance

Show source/version, selected agents, effective operations, personal/service
identity label, execution location, current readiness and reason, last test,
last durable checkpoint, active/queued environments and finite usage. Provide
**Configure**, **Reconnect**, **Test**, **Review update**, **Detach**, **Pause**
or **Cancel** only where authorized. Avoid raw endpoint/header/token display in
logs, traces, errors or copied diagnostics. Audit immutable revisions and
receipts with sanitized correlations; private workspace names are not metrics.

Measure setup completion/abandonment, time to first successful authorized use,
extra mandatory user steps, wrong-agent exposure, wrong-workspace retrieval,
revocation fencing, duplicate effects, environment startup/recovery and install/
discovery/runtime/storage cost. Finite queue/catalog/fan-out/output/resource
limits and visible partial coverage precede optimization. Freeze representative
fixtures and thresholds at I-20 before claiming usability or performance.

WT-01–WT-18 in [acceptance](../acceptance.json) cover the hierarchy, composed
onboarding, resolver, connections, hostile imports, MCP, hooks/stdio, sandbox
recovery, current denial, disclosure, lifecycle and usability. Existing EX, CAP,
TP, RM, CW, IAM and support gates still apply. Passing static document/catalog
checks is not proof that any installed tool, sandbox or user journey works.

## Caching in agent authoring — edition 1.39

The Capabilities section places **Prompt caching** beside provider/model and
reasoning settings. [Caching choices](prompt-prefix-caching.md#model-selection-experience)
come from exact qualified capabilities and current project policy; inheritance,
verified Off, unavailable states and model-change review are explicit. These
caching shapes are materialized in the common schema; edition 1.41 also
materializes supported settings and minimum workspace dependencies. Saved settings affect new
Runs and never change a running request or expand a budget. PC-04/PC-05 extend
the authoring/pinning acceptance without claiming delivery from these documents.

## Built-in and ordinary helper agents — edition 1.40

The **Agents** category in Tools & Connections and the agent editor's capability
picker reuse the companion Add agent flow and the existing catalog.
[Built-in specialists](builtin-specialist-agents.md) defines Decision Advisor,
Troubleshooter and Judge, usable directly or through explicit helper assignments.
Definitions, attachments and helper bindings are distinct; selection never copies
an agent, installs its tools implicitly or starts compute. Existing workspace
selection and per-agent restrictions still intersect.

Provider-led setup recommends models and supported settings; installation defaults
can be overridden by authorized users selecting eligible project configurations.
Root, ordinary helpers and specialist helpers may use different models, each fixed
in its admitted execution binding. Show the actual model/settings and qualification
per helper in the review. A new private workspace seeds only the reviewed helper
closure; explicit workspace reuse cannot silently add missing attachments.
Common helper/model-binding wires are materialized in edition 1.41; native
provider dispatch, enforcement and quality qualification remain open.
SA-01/SA-05/SA-11 extend WT acceptance; configuration remains separate from tests.

## Agent profiles, Safeguards and tool setup — edition 1.41

This is the current authoring contract. Edition 1.41 materializes the common
profile, authoring, model-binding and minimum private-workspace start contracts
in the domain schema and OpenAPI. The project-scoped profile catalog API and AEP
previews, immutable draft persistence and private empty-workspace metadata have
local implementations. Setup, configuration checks, activation and execution
remain incomplete. ACR-01–ACR-12 and the inherited WT/CW/SA gates
remain **not-run**. Historical design
previews demonstrate selected interactions with synthetic in-memory state only.
[Research](../research/agent-authoring-and-safeguards-2026-11-23.md) and the
[alignment record](../reviews/agent-authoring-alignment-2026-11-23.md) explain the
basis and remaining qualification work.

### One creation flow

Draft resource and budget choices come from one bounded project-scoped
`GET /agent-authoring-options` under current `project.agents.read` permission.
The API accepts an explicit optional `DeploymentProfile` through its trusted
startup settings, validates and detaches it once, and requires its `public_origin`
to equal the API origin exactly. Missing input makes options unavailable after
authorization; malformed input rejects startup. No new catalog service, active
configuration store, generation, recommendation or default is inferred.

`AgentAuthoringOptions` returns exact tenant/project and release identity, source
`startup_configuration`, the declared configuration digest, computed full-profile
digest and a digest of the complete scoped projection excluding its own digest.
Resource choices contain only runtime profile IDs and request/limit quantities;
budget choices contain the existing finite ceilings. Both lists are sorted and
bounded by their source catalogs. Internal reserves, namespaces, endpoints,
bindings, SecretRefs and private paths are excluded. Integer ceilings remain
within the exact safe-integer range used by canonical JSON and browser clients.

One product-owned validator supplies the compiler and this projection, including
existing resource-policy ordering, memory reservation, watermark and reserve
invariants. The independent synthetic design predicate remains a test oracle.
Content hashes and the trusted startup input do not establish signed or currently
active configuration; `qualified_for_runtime` is false. Later configuration checks
and activation resolve that authority. Draft saving retains incomplete intent and
unresolved references without a new configuration token or projection CAS. The
new-draft UI requires explicit available choices rather than placeholder IDs and
shows the saved draft as not checked. Startup choices are not runtime readiness.

The initial editor offers **Conversation only** for all profiles and Custom;
profile capability recommendations remain visibly unconfigured. Resource and
budget IDs and the three positive safeguard requests are explicit user inputs.
Show the selected budget ceilings separately. Do not infer model calls from model
steps, round a subsecond budget into a duration request, clamp a valid zero-cost
budget, or invent defaults. An incomplete draft may retain incompatible requests;
the later configuration check owns compatibility and effective ceilings. The
editor says **Configuration not checked** and saves through the existing draft
operation without activation or work. Other safeguard presets remain subsequent
editor work.

Keep **Purpose → Capabilities → Review**. Purpose chooses a profile or **Custom**,
then edits name, reusable instructions and examples. Capabilities has three
panels: **Model**, **Tools & knowledge**, **Safeguards**. Review shows requested
and effective access, policy-locked controls, missing prerequisites, provider
and data destinations, costs/limits and exact-revision test status. Supported
settings are visible only for the selected qualified model/adapter profile;
unknown support is unavailable. Explicit settings carry the reviewed capability
digest; stale metadata blocks instead of ignoring the choice. Changing model requires explicit review of any
incompatible setting. Prompt-cache choices remain model-specific under the
existing caching owner; neither null nor an absent native control promises Off.

**Save draft** retains incomplete work. **Check configuration** is deterministic:
it executes no model, script, hook or tool. **Create agent** composes the existing
create/validate/activate lifecycle with durable subreceipts. Success is **Agent
ready — no work started**. Keep **Test agent** and **Start work** as distinct
subsequent actions. A changed revision is untested until that exact revision has
a recorded test. An older tested revision does not qualify the edit.

| Profile | Suitable work | Requested capability starting point |
| --- | --- | --- |
| General | Writing, planning, summaries, bounded coordination | No optional tool by default |
| Coding | Implement and verify accepted requirements | Selected work files and isolated code execution |
| Research | Compare sources and answer with citations | Governed public-web research |
| Knowledge | Answer from entitled organizational sources | Selected retrieval sources |
| Data Analyst | Analyze supplied datasets and produce reports | Selected files; isolated analysis when needed |
| Support | Linked customer cases and authorized investigations | Existing support bundle and case authority |
| Decision Advisor | Compare alternatives against explicit criteria | Existing decision specialist; optional tools |
| Troubleshooter | Falsifiable diagnosis before repair | Existing troubleshooting specialist; scoped evidence |
| Judge | Evaluate evidence against a versioned rubric | Existing judge specialist; no authority to approve effects |

The release-owned `agent-templates.json` is the single catalog. Profiles are
versioned starting content, not new runtimes or grants. Coding, Research,
Knowledge and Data Analyst reuse General. Custom is blank General authoring,
not a tenth template. Profile recommendations remain **not evaluated** until
representative exact-release trials pass; no profile is called safe or expert
merely because it is listed. A suggested tool must be selected and authorized.
One agent, separate independent Runs and bounded root/helper teams use the
existing execution contracts. Organization-authored publishing, marketplace
discovery, reusable team entities and arbitrary peer orchestration are future work.

### Safeguards

Use the section label **Safeguards**. Friendly presets are editable starting
values resolved into these independent controls, never blanket permission modes:

| Control | Choices and enforcement |
| --- | --- |
| Public-web research | Off / Governed web. Uses the existing web gateway and destination policy. Does not enable code networking or private connections. |
| Private connections | Explicit eligible connections, operations and target scopes. No ambient company network or account authority. |
| Work files | None / Read selected / Edit selected. Current workspace membership, source entitlement and manifest scope still apply. |
| Code execution | Off / Isolated. Qualified execution is mandatory for executable content. There is no “disable isolation” option. |
| Code internet access | None / Approved destinations. Separate from web research; deny private, metadata and unapproved destinations at the network owner. |
| External changes | None / Propose / Perform authorized actions. Exact high-impact approvals and current task/effect policy remain binding. |
| Optional helpers | Off by default; explicitly select exact revisions and narrower scope. Finite helper count, concurrency, depth, lifetime and aggregate budget. |
| Usage limits | Finite calls, cost and duration within the selected resource/budget profile and project/tenant/provider ceilings. Helpers and mandatory duties share the allocation. |
| Memory | Off / Project-scoped governed memory. Source rights, correction and deletion rules remain enforced. |
| Background eligibility | Off by default. Eligibility only; Start work must separately obtain a finite, expiring and revocable authorization. |

All presets start with memory, optional helpers and background off. **Conversation
only** has no optional web, connections, files, code or effects. **Research** adds
governed web. **Workspace coding** permits selected-file edits and isolated code,
with code egress off and external changes limited to proposals. **Connected
read-only** permits only selected read operations on named connections.
**Controlled actions** permits only selected authorized actions and preserves
exact approvals. Enabling a preset previews the diff; it never installs a tool,
connects an account, grants rights or starts work. Lower policy ceilings remain
locked and explained. Avoid “unlimited access anywhere” or “no network but
Internet”: show the independent boundaries explicitly. “No external tools” still
allows inference at the selected model destination, disclosed in Review.

The effective configuration is the intersection of requested controls, current
principal rights, deployment/tenant/project policy, workspace and attachment
ceilings, tool/connection scope and task authorization. These restrictions are
not interchangeable. Every model/tool/code/effect boundary enforces its own
part; prompt instructions or SDK input/output guardrails cannot replace them.

### Connecting tools during creation and afterward

Tool selection belongs in **Capabilities → Tools & knowledge**. Show **Selected
for this agent**, **Available in project**, and **Add capability**. The latter
opens the existing project **Tools & Connections** flow with a saved
`AgentToolSetupContext`: definition ID, draft revision, candidate digest,
optional exact installation version and return step. Saving this context requires no workspace.
Do not create a placeholder workspace to upload a skill or connect an MCP server.

Before leaving an unsaved editor, save the draft through the existing agent
create/revision operation. Then **PUT `/agents/{id}/tool-setup`** saves
`AgentToolSetupWrite` and returns `AgentToolSetupRecord`; **GET** on that path
recovers the initiating principal’s record. The storage key is tenant/project/
agent/principal. PUT requires `project.agents.manage`, exact draft revision and
candidate digest, plus `expected_setup_revision` (0 only when absent). GET requires
current `project.agents.read`; both recheck current ownership and never disclose
another principal’s context, including on receipt replay. The return step is a
closed enum, not a URL. A stale draft can be recovered for display but must be
refreshed before another save or selection. No installation or attachment runs
as a side effect of saving this record.

After the existing installer returns `ExtensionInstallation`, persist its exact
ID, revision and package digest in `context.installation`. The owner verifies
current `project.tools.read` and matching project inventory metadata; browser
claims cannot manufacture a successful installation. Lost callbacks leave the
item in inventory: recover the context, locate the exact installed version, then
review selection. The installation response is a version reference, not a new
receipt protocol. Context updates use setup CAS independently of final agent
selection CAS; installation never mutates the agent implicitly.

| Entry | Setup and readiness |
| --- | --- |
| Select installed | Choose an eligible active installation, required/optional components and allowed operations; preview dependency closure and actual readiness for this agent. |
| Upload skill | Folder/ZIP containing `SKILL.md`, scripts, references and assets, or an exact repository commit. Inspect without execution; scan and validate provenance, dependencies and requested access. Instructions can be read without code execution; scripts require qualified isolation. Explicit-only invocation remains explicit. |
| Connect remote MCP | Register an HTTPS endpoint and eligible protected connection. Governed discovery yields exact tool/schema selection. Private endpoints require an approved cloud route. “Local” never means access to the user's laptop. |
| Add packaged MCP | Pinned manifest, dependency lock and entrypoint. Build/test in the existing isolated pipeline; executable server code remains outside the trusted agent runtime. |
| Add hook | AEP event manifest, package and bounded typed input/output. Events are session-start, before-model, before-tool, after-tool, checkpoint and session-end. Hooks can deny, request normal approval or add bounded untrusted context; cannot grant rights, perform business effects directly or block cancellation. |
| Add plugin | One immutable package with explicit required/optional components. Unsupported required parts block the candidate; do not silently discard them. |
| Add reusable knowledge | Select an entitled source reference. Job uploads belong in Start work; neither source selection nor duplication copies access or private content. |

Use the canonical project operations: `/tools/uploads`, `/tools`, then
`/tools/{id}/validate`, `/test`, `/activate`; upgrades use `/revisions`.
These are existing installation owners, not a new installer in the agent editor.
First inspect source without execution. Clearly label **Test tool** when the
installation owner needs bounded code or endpoint execution. This is distinct
from **Check configuration** and **Test agent**. Credential/account enrollment
uses the existing protected connection flow and returns only an eligible
reference/status, never a secret. Validate callback origin, initiating principal,
project and exact draft revision; arbitrary return URLs are not accepted.

Users with `project.tools.install` may complete ordinary installation directly;
no new approval or Git queue is introduced. `project.tools.manage` controls
removal/revocation/rollback, while `project.agents.manage` controls agent revision
changes. Lacking installation rights does not prevent choosing an eligible
installed tool. Show the missing permission and responsible role, preserve the
draft, and offer retry after access changes. Do not send a request to another
person automatically.

After installation, return to **Review tool selection**, showing package version,
components/dependencies, requested operations, target/data destinations, execution
requirements, eligible account binding and currently effective access. User
selection updates the exact agent draft via compare-and-set. Activation of the
installation alone does not attach it. If installation succeeds but draft CAS
fails, show **Installed in project; not selected for this agent**. Refresh the
draft and retry only selection. Never uninstall a shared installation as rollback
for a failed attachment. Closing, canceling or losing the callback leaves the
installed item available in project inventory; the saved editor context remains
recoverable and existing installation operations retain their ordinary receipts.

After creation, **Edit agent → Tools & knowledge** provides the identical picker
and setup flow. Saving creates a new agent revision for future Runs; existing
Runs keep admitted references, while current disable/revocation fences use.
**Workspace → Tools & Connections** can narrow that workspace and its agent
attachments; it cannot silently modify the shared definition or grant every
attached agent all workspace tools. Missing tool dependencies block readiness.
A stale or unreachable MCP is **Installed but unavailable**, never Ready merely
because metadata exists. Test success records the exact revision and does not
promise future availability.

Optional roots must be present in agent, workspace selection and attachment.
Per-component, operation and target selections narrow this intersection. Reject
duplicate installation/component keys within each layer before resolution; row
order cannot select permissions. Resolve
complete eligible dependency closure and mandatory tenant foundation into the
immutable capability binding. Mandatory controls cannot be unchecked and still
confer no credentials. Selecting a personal connection does not lend its owner's
identity to another agent user: resolve current-user consent at use or require an
explicitly eligible project service binding. Files named `SKILL.md`, `AGENTS.md`,
`hooks.json` or local settings in job uploads or repository checkouts are untrusted
content until an explicit import creates a candidate installation.

### Start, test, bindings and recovery

`AgentStartRequest` produces an idempotent `AgentStartReceipt` with one new
private workspace, default attachment and explicitly reviewed helper dependency
closure, or checks an explicitly selected existing workspace. Input-required is
saved progress, not a running agent. Upload staging binds type, size, digest and
expiry; scan/extraction precedes selection into a CAS `WorkspaceRevision`.
Implementation work requires an accepted source-bound `SpecificationRevision`
and qualified environment revision. A file download rechecks workspace/source
rights and uses the existing bounded Artifact stream, never a public object URL.

The receipt's admit operation uses ordinary Run admission and atomically records
at most one Run ID. Same-key retries recover it; changed payload conflicts. All
start and upload receipts are scoped to project and initiating principal. A failed
step preserves preceding receipts and inputs; it does not duplicate resources or
compensate by deleting shared configuration. A test is a separate finite Run in a
fresh private workspace; real writes still need the existing exact effect authority.

`RunCreate.model_bindings` and `RunExecutionSnapshot.model_bindings` are the
single canonical bounded model collections. Each includes exactly one root,
reviewer and verifier plus at most six explicitly selected helper slots. Validate
unique slots, acyclic parents, exact agent revisions, purpose support and policy-
owned mandatory-duty choices. Resolve explicit Run choice → role's agent choice
→ project purpose default → parent's eligible resolved choice (nonroot only); an invalid
explicit choice blocks. Root has no parent. Distinct eligible models are allowed.
Optional-helper Off does not suppress independent review or verification.

Before the Run review, copy each saved `AgentHelperSelection.model_selection`
into that exact slot’s `RequestedModelBinding.selection`, checking slot ID, helper
definition and revision. The user can review/change this override or clear it to
null. The final reviewed collection is immutable start intent. This is the first
precedence tier, not a fifth fallback: a cleared choice uses the helper revision’s
own selection, then its purpose default, then eligible parent inheritance.
Required purposes come from the trusted stored profile/template and mandatory
assignment, as specified in [model admission](platform-and-agents.md). A request
label cannot choose a different policy default; reviewer is always `review` and
verifier always `verification`.

Every model binding pins configuration/provider/model/adapter/grant/credential,
settings capability, cache choice and release identity. TaskLaunch, ModelRequest,
PreparedModelInput, ModelDispatchEvidence, Checkpoint, TaskResult and ModelReceipt
carry the same binding ID/digest. Trusted task admission chooses the binding;
`PrepareModelInputRequest` cannot select it. Service inference remains a separate
owner and has a null Run-model binding in its receipt. Usage/audit ties requests
to their binding in authorized traces, not high-cardinality metric labels. Resume
preserves pins, reconciles effects, proves old writers quiescent and reapplies
current denials. A model, helper or settings change requires a new Run.

Background grants bind objective, capability digest, destinations, effect scope,
finite budget, expiry and revocation identity. They neither remove exact approvals
nor imply a schedule. Automations owns recurrence/email; authoring has no hidden
schedule. General multi-agent team editing, organization profile publication,
workspace sharing/export/lifecycle administration, automated specification
extraction, native provider/scorer adapters and broader automation/email wires
remain separately gated. The minimum private workspace records here do not claim
those wider amendments are implemented.

## Current contract completion

The [2026-11-25 completed contract](workspace-lifecycle-and-schedules.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
