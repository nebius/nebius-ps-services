# Agent Execution Platform — System Design

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

**Status:** selected implementation specification with bounded implemented components; full-feature delivery remains unassessed and runtime qualification remains not-run.

**Scope:** a public, reusable platform hosting configured agents in one existing Kubernetes cluster, with a first-party **support agent** subsystem.

**Contract edition:** 1.41. Document editions, wire versions and delivery evidence are independent.

**Current authoring scope.** This package contains selected architecture,
typed contracts, synthetic fixtures and bounded implementation evidence.
Historical UI previews and validators remain excluded historical artifacts.
Current offline checks are provided by the
[project-owned validator](../../tools/design-validation/README.md). The
[canonical design](../design.md) records current component acceptance;
whole-application, deployment and live qualification remain unfinished.

The [agent creation and tools design](behavior/workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
uses **Purpose → Capabilities → Review**. Choose one of nine curated profiles or
Custom; configure **Model**, **Tools & knowledge**, and **Safeguards**. Tool setup
can happen during creation or later editing: save the draft, use the existing
project installation/connection flow, then explicitly select the ready capability.
Creating an agent starts no work; Test agent and Start work are separate actions.

Edition 1.41 materializes the common profile/Safeguards/authoring contracts,
independent model-binding collection, and minimum private-workspace start,
upload, specification and finite authorization dependencies. The single-model
Run fields are removed, with no compatibility aliases. Tool-setup recovery is
principal-scoped, model purpose is checked against the trusted assignment, and
specification acceptance has separate permission and accepted-head conflict
checks. The active `adopt_run_workspace_binding` operation separately
materializes reviewed baseline/capability adoption on the same Run; text-only
steering preserves the admitted binding. Both await runtime qualification. The [research](research/agent-authoring-and-safeguards-2026-11-23.md)
and [alignment record](reviews/agent-authoring-alignment-2026-11-23.md)
record historical decisions, checks and evidence limits. Wider workspace
sharing/export, automation/SMTP email and native/scorer contracts are now
materialized with separate runtime gates. Organization profile publishing
remains separately gated. Static validation does not qualify runtime behavior.

**Implementation readiness:** begin with W-01 and freeze its required inputs.
The existing W-01–W-08 delivery sequence, fixed architecture and production
qualification gates remain unchanged. The [current materialization map](README.md#current-materialization-and-qualification-boundaries)
distinguishes available contracts from outstanding implementation and proof.

The [16 November implementation-readiness review](reviews/implementation-readiness-2026-11-16.md)
remains the prior Run-control amendment: standalone Run reauthorization, shared Case/Run control
ordering, explicit budget-profile agreement and aligned lifecycle states. The
selected architecture and W-01–W-08 sequence remain unchanged. Begin the scoped
foundation work with frozen inputs; builder/provider feasibility and production
qualification remain open. [Current research](research/implementation-readiness-2026-11-16.md)
records the evidence and limits.

The [Web UI amendment](reviews/web-ui-alignment-2026-11-13.md) covers edition 1.35. The [prior design review](reviews/final-design-review-2026-11-08.md) and [native delivery amendment](reviews/git-build-publication-alignment-2026-11-09.md) cover the selected behavior scopes. Use the [current whole-design phase handoff](behavior/qualification-and-delivery.md#whole-design-phase-alignment--edition-135), [implementation-entry contract](behavior/qualification-and-delivery.md#final-implementation-entry--edition-133), [native delivery entry](behavior/qualification-and-delivery.md#native-delivery-implementation-entry--edition-134) and [owned readiness inputs](design-readiness.json) before each delivery boundary. Selected contracts can guide implementation; live qualification remains not-run.

The [contract index](README.md#authority-and-reading-order) identifies the
owning schemas, APIs, protocols, data constraints and qualification gates.
[Platform and agents](behavior/platform-and-agents.md) defines the core
product contract. Stable component and acceptance identities remain in use.

## Bounded implementation evidence

The current source includes seven accepted components: [Semantic](behavior/semantic-admission-kernels.md),
[Knowledge](behavior/knowledge-retrieval-and-memory.md#retained-markdown-sourceprofile-selection),
[Retrieval](behavior/retrieval-planning-kernel.md), [Memory](behavior/memory-admission-kernel.md),
[Automation](behavior/automation-admission-kernel.md), [Email](behavior/email-submission-kernels.md)
and [Context](behavior/context-working-state-kernel.md). These remain bounded
components with separate producer, persistence, authority and runtime obligations.

| Frozen scope | Retained evidence | Proof boundary |
| --- | --- | --- |
| Seven-component composition before defaults integration | 1,586 unit cases and 56 owner-only Context SQL cases; 24 new composition controls; ordinary source-distribution/wheel and isolated installed proof over 497 packaged files and seven component-specific pure probes | Earlier component counts overlap and are not additive. No authentic producer, numbered Context migration, current accounting or full runtime qualification. |
| Authored project-purpose defaults | 407 focused cases: 358 unit and 49 local SQL/HTTP cases; complete verification of 17 CHECK constraints and 2,114 canonical-record comparisons | Signed-login/PostgreSQL and populated M62 predecessors are declared fixtures; no installed release, provider, activation or Run qualification. |
| Subsequent combined source integration | 568 focused unit checks across defaults, migration inventory/artifacts, installation postconditions, configuration references and component composition | Combined package/installed qualification requires fresh evidence for this changed source; earlier package proof cannot qualify it. |

The [defaults contract](behavior/model-provider-administration.md#authored-project-purpose-defaults)
stores authored intent through current authorization, exact immutable bytes,
original-result retries and atomic CAS. Ordinary migration 63 and installation
postconditions 13 preserve migration sources 1–62. Saving defaults starts no
provider, AgentActivation or Run. Shared model-call limits are explicit contract
inputs; they do not establish allocation accounting or execution authority.

Current installation and Case preparation also retain bounded evidence:

| Current owner | Accepted boundary | Remaining boundary |
| --- | --- | --- |
| [Domain installation custody](../development/domain-installation-custody.md) | Fixed Knowledge/Memory original-custody preparation; application M66/postconditions 16, Knowledge/Memory M1-M2/postconditions 1 | Enrollment, allocation publication, current spending and full installation/runtime qualification. |
| [Application service database binding](../development/application-service-database-binding.md) | Two protected, inert application-only SQL identities with finite pools; the combined source selection passed 1,443 focused checks | Fixed owner functions/grants, listeners, signed publication and effect dispatch. |
| [Worker purpose credentials](../development/worker-purpose-credentials.md) | Closed purpose tuples and distinct Pod-local key/CSR/chain custody; the combined source selection passed 314 focused checks | New-purpose registration/current readers, Kubernetes issuer and runtime activation. |
| [Mandatory-duty policy and assignment](behavior/builtin-specialist-agents.md#authored-duty-assignments) | Current authenticated reads/writes and immutable originals; ordinary M66 with fixed catalog replay; the combined source selection passed 639 focused checks | Specialist execution, activation and full-feature/runtime qualification. |
| [Installed-domain enrollment](../development/domain-enrollment.md) | Selected owner, finite close reservations and required writer-guard coverage | Kernel implementation and its first original-custody qualification; no implementation credit. |

These focused selections overlap other retained evidence; their counts are not
additive and do not qualify a fresh combined installed package. The separately
selected initial Case historical reader is still unfinished. Current permission
mapping requires `project.agents.read` for mandatory-duty policy GET, and both
`tenant.agent.manage` and `project.agents.read` for policy and assignment POST.
ContractIdentity fixtures retain the required policy digest and independent
extra-authority, missing-digest and malformed-digest rejection controls.

This current amendment preserves the extraction provenance and historical
contributions. Source, fixture and installed-component evidence do not grant new
full-slice credit, and full-feature/runtime qualification for these scopes remains open.

## Contents

- [Bounded implementation evidence](#bounded-implementation-evidence)
- [1. Product structure](#1-product-structure)
  - [Purpose, scope and terminology](#purpose-scope-and-terminology)
    - [Product outcome](#product-outcome)
    - [Boundaries and dispositions](#boundaries-and-dispositions)
    - [Vocabulary](#vocabulary)
  - [Cloud workspaces and sustained work](#cloud-workspaces-and-sustained-work)
  - [Web UI and user experience](#web-ui-and-user-experience)
- [2. Platform core](#2-platform-core)
  - [Architecture, trust and authority](#architecture-trust-and-authority)
    - [System map](#system-map)
    - [One owner for each kind of truth](#one-owner-for-each-kind-of-truth)
    - [Execution classes](#execution-classes)
    - [Trust boundaries](#trust-boundaries)
  - [Layers and selected technologies](#layers-and-selected-technologies)
  - [Task-scoped target permissions](#task-scoped-target-permissions)
  - [Component contracts](#component-contracts)
  - [Data, knowledge, retrieval and memory](#data-knowledge-retrieval-and-memory)
    - [Storage and authority](#storage-and-authority)
    - [Hybrid retrieval and temporal graph](#hybrid-retrieval-and-temporal-graph)
    - [Memory and context](#memory-and-context)
    - [Within-task continuity](#within-task-continuity)
    - [Agent feature implementation roadmap](#agent-feature-implementation-roadmap)
    - [Deletion and restore safety](#deletion-and-restore-safety)
  - [Identity and access management](#identity-and-access-management)
    - [Hierarchical scope and explicit grants](#hierarchical-scope-and-explicit-grants)
    - [Separate duties and deterministic enforcement](#separate-duties-and-deterministic-enforcement)
    - [Project model administration and delivery](#project-model-administration-and-delivery)
  - [APIs, events, tasks and configuration](#apis-events-tasks-and-configuration)
    - [Canonical interface ownership](#canonical-interface-ownership)
    - [Browser session](#browser-session)
    - [Human access, organization tenants and federation](#human-access-organization-tenants-and-federation)
    - [Typed configuration](#typed-configuration)
    - [Capability registration and administration](#capability-registration-and-administration)
    - [Administrator Skills, tools and connections](#administrator-skills-tools-and-connections)
  - [Project isolation and human federation](#project-isolation-and-human-federation)
- [3. Hosted execution](#3-hosted-execution)
- [4. Providers and models](#4-providers-and-models)
  - [Prompt-prefix caching](#prompt-prefix-caching)
  - [Provider and model administration](#provider-and-model-administration)
  - [Token Factory connectivity](#token-factory-connectivity)
- [5. Tools and extensions](#5-tools-and-extensions)
  - [Built-in specialists and helper agents](#built-in-specialists-and-helper-agents)
  - [Git repositories, builds, and artifact publication](#git-repositories-builds-and-artifact-publication)
  - [Integrations, identity and effects](#integrations-identity-and-effects)
    - [Public-web research](#public-web-research)
- [6. AI Support Agent subsystem](#6-ai-support-agent-subsystem)
  - [End-to-end workflows](#end-to-end-workflows)
    - [Case lifecycle](#case-lifecycle)
    - [Intake and durable delivery](#intake-and-durable-delivery)
    - [Investigation and delegation](#investigation-and-delegation)
    - [Approval, effects and cancellation](#approval-effects-and-cancellation)
    - [Retrieval and publication](#retrieval-and-publication)
    - [Recovery and upgrades](#recovery-and-upgrades)
- [7. Operations, security and deployment](#7-operations-security-and-deployment)
  - [Deployment, releases and recovery](#deployment-releases-and-recovery)
    - [Packaging and ownership](#packaging-and-ownership)
    - [Node groups and workload placement](#node-groups-and-workload-placement)
    - [Installation and activation](#installation-and-activation)
    - [Database and worker lifecycle](#database-and-worker-lifecycle)
    - [Recovery contract](#recovery-contract)
  - [Security, observability and capacity](#security-observability-and-capacity)
    - [Observability architecture](#observability-architecture)
    - [Security invariants](#security-invariants)
    - [Cache behavior](#cache-behavior)
    - [Agent resource safety and context engineering](#agent-resource-safety-and-context-engineering)
    - [Operational signals and capacity](#operational-signals-and-capacity)
  - [Nebius workload identity](#nebius-workload-identity)
- [8. Delivery and qualification](#8-delivery-and-qualification)
  - [Acceptance and qualification](#acceptance-and-qualification)
    - [Evidence levels](#evidence-levels)
    - [Hard gates](#hard-gates)
  - [Implementation sequence and decisions](#implementation-sequence-and-decisions)
    - [Phased implementation and learning gates](#phased-implementation-and-learning-gates)
      - [Implementation priority phases](#implementation-priority-phases)
      - [Prerequisites that must start early](#prerequisites-that-must-start-early)
      - [Evidence and phase advancement](#evidence-and-phase-advancement)
    - [Primary technical references](#primary-technical-references)

## 1. Product structure

Within explicit tenant/project context, persistent navigation exposes both
**AEP · Agent Execution** and **ASA · AI Support** under one login. Area changes
retain the shared session and project context; no product switch is required. Agent Execution contains Workspaces, Agents, Runs and
Automations. AI Support Agent contains Cases, Investigations, Customer
Environments and Resolutions. Overview, Models, Tools & Connections, Knowledge,
Activity and Settings remain shared platform services. AEP onboarding starts with
creating/selecting an agent, then Start work with a prompt or uploaded inputs.
A private workspace is created automatically for new independent work; explicit
workspace reuse or workspace-first preparation remains available. Model, tools
and execution prerequisites are resolved progressively. General work never requires a Case.

### Purpose, scope and terminology

#### Product outcome

Agent Execution Platform (AEP) hosts and executes user-configured agents in the
cloud. Users select a tenant and project, choose an authorized provider/model,
supply a prompt or documents, and start bounded
durable Runs with approved instructions, environments and extensions. General Runs do
not require a ticket, Jira, Slack or the support role bundle.

**AI Support Agent (ASA)** owns the support ticket API, customer investigation
decisions and verified Case closure. It uses the shared model gateway, knowledge,
memory, authorization and effects infrastructure, requesting execution on demand
through AEP's API. Ticket intake and reopen create no Run or runtime resources;
ASA users do not select or author agents/teams. The
[ASA/AEP boundary](behavior/asa-aep-api-boundary.md) keeps separate backend API
ownership within one deployment and WebUI, with no second control plane.

Platform requirements include configured agent definitions, explicit project and
connection grants, provider/model selection, bounded hosted execution, self-service
MCP/skill/hook attachment, durable results and current-authority enforcement.
Support requirements include Slack/Web/ticket intake, diagnostics across AI/cloud
stacks, independently reviewed repository fixes and permitted target remediation.

#### Boundaries and dispositions

The [five-boundary information contract](behavior/information-boundaries.md) and [classification inventory](information-boundaries.json) assign every information category to public product, protected infrastructure/runtime storage, private deployment Git, logical PostgreSQL ownership or public OCI registry distribution. Draft configuration and unadmitted uploads retain explicit protected custody; optional Grafana metadata has its own PostgreSQL owner. The release operator-selected capability-qualified OCI registry is the fifth boundary: built images use `images/`, packaged Helm charts use `charts/`, publishing requires authentication and pulls are anonymous. Actual tenant/project/registry identifiers and publisher credentials remain private; only approved public artifact locators cross the boundary. Dev/Test uses synthetic data by policy, without a classifier that guesses whether customer-shaped content is real.

The public application root is `agents/agent-execution-platform/` in
`nebius-ps-services`; it is intentionally empty until implementation begins. The
internal Nebius installation keeps the private `ai-support-agent` configuration
repository on GitLab inside the Nebius network. The
[repository bindings](behavior/information-boundaries.md#repository-bindings)
record the selected local checkouts. All five boundary names and ownership rules,
other module/folder names, and `clusters/dev/` and `clusters/prod/` remain unchanged.

All first-party product source, scripts, agent-development code, skills, schemas, charts and tooling are public Apache-2.0. Third-party components retain their own licenses. Customer repositories contain typed nonsecret settings and references. Secrets, tickets, evidence, approvals and execution state stay in their intended protected stores.

The existing platform supplies Kubernetes, nodes, CNI enforcement, storage, ingress, DNS/TLS and an HA object-storage interface. Provisioning that platform, model hosting infrastructure and external SaaS is outside product installation. Site Connectors do not create a second application control plane.

The selected agent framework is **OpenAI Agents SDK**, with Pydantic for application contracts and the official OpenAI Python SDK for native Responses transport. C-21 is a trusted SDK coordinator; C-33 is a separate isolated execution workspace. The application retains context policy, authorization, budgets and checkpoint truth; Temporal retains business workflow and recovery. Codex, PydanticAI and a handwritten agent loop are outside the selected composition. Runtime qualification is not-run; delivery is not-started.

The design supports qualified pod/node failure within one cluster. It makes no continuous-availability promise for complete cluster or region loss. Recovery requires independently available backups, keys, denial records and recovery authority.

#### Vocabulary

| Term | Meaning |
| --- | --- |
| Cloud workspace | Durable files, accepted specifications, capability selections, agent attachments and results within a project; no standing machine. |
| Run | Finite authorized agent work session; new independent work may create a private workspace automatically. |
| Sandbox / execution environment | Isolated replaceable task/security-domain process/filesystem boundary; existing WorkspaceIdentity remains technical containment identity. |
| Case | Stable business identity, independent of a Slack thread, Jira issue or runtime session. |
| Generation | A finite CaseWorkflow generation; explicit reopening creates a successor ticket generation without admitting an AEP Run. |
| Command | An immutable accepted request with an ordered sequence and durable receipt. |
| Task / execution epoch | An admitted bounded agent assignment / the currently authorized attempt to execute it. |
| Agent role | Versioned purpose, skills, tools, scope and output contract; not a permanent service or a human access role. |
| Human access role | Product-defined or tenant-custom permission set assigned explicitly to flat groups at a named scope; distinct from agent roles, source rights and workload identity. |
| Application tenant | Organization partition containing users, groups, access roles and approved OIDC connections and isolated application projects; not an Entra directory ID. |
| Runtime session / model step | Application-bound execution context / one prepared native Responses request and response. |
| Effect | A precisely identified external mutation with immutable intent, authority, reservation and receipt. |
| Evidence | A governed observation or source revision with provenance and current access requirements. |
| Memory | A selected derived claim whose lineage, validity, status and retention remain governed. |
| Recovery generation | An independently established deployment identity that invalidates pre-recovery writers. |

### Cloud workspaces and sustained work

The [cloud workspace contract](behavior/cloud-workspaces-and-automation.md)
owns the general-work journey and requirements REQ-CW-01–REQ-CW-12. A workspace
retains versioned inputs, accepted requirements/design, progress and results;
replaceable isolated environments execute tasks. It is available independently
of the user's laptop without requiring an immortal VM or unlimited agent loop.

Users may upload a design or begin by prompting. Planning proposes a traceable
specification; accepting that baseline and authorizing execution are separate
acts. Multi-day Runs pin the baseline and advance through finite tasks,
checkpoints and independent verification. Files/specifications use immutable
revisions and conflict-safe integration; concurrent agents never share an
uncontrolled writable home.

Background work uses explicit expiring WorkAuthorization with current-principal
revalidation, not an indefinitely renewed browser session. User automations
reuse Temporal with explicit time-zone/DST, missed-run, overlap, budget and
pause/cancel semantics. Email is a separately qualified effect with draft,
per-send review or constrained standing authority; an uncertain send cannot be
retried blindly. These workflows and their CW-01–CW-16 acceptance obligations
remain unimplemented/unrun. I-16–I-19 freeze their environment, identity, provider
and operational inputs before activation.

### Web UI and user experience

The Web UI is a project-scoped work console for operating, configuring and
reviewing agents. Its complete owning topic is [Web UI and agent workspace](behavior/web-ui.md),
with [dated research and alternatives](research/web-ui-2026-11-13.md)
and an [offline visual study — excluded source artifact](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md).

Keep persistent tenant/project/environment context and the two product areas.
Overview prioritizes **Create agent**, **Start work**, **Continue work**, **Needs attention**
and current work. Cloud workspaces expose Conversation, Files, Specifications,
Work, Results, Automations and Settings. Run detail retains Conversation, Work
and Results plus its evidence inspector; it is a view within the durable workspace. Agent/model/tool setup, knowledge and memory, support workflows and
administration use the same components and permission vocabulary. A general Run
never requires a fabricated support Case.

Use a warm neutral canvas, white surfaces, slate text and restrained indigo
interaction cues; semantic status colors always carry text. Desktop has a narrow
navigation rail, readable center and optional inspector. On mobile these become
stacked sections/drawers, with complete approval details and cancellation still
available. The detailed topic specifies tokens, spacing, themes, responsive
breakpoints, empty/error/stale states, keyboard operation and WCAG 2.2 AA gates.

The selected experience stack is **React + strict TypeScript + Vite**, **React
Router Data mode**, **TanStack Query**, **Tailwind CSS** and source-owned
**shadcn/ui components using Base UI**. FastAPI remains the sole application
backend. Router loaders use the same Query cache; backend transactions and
Temporal retain authority. AG-UI and assistant-ui are conditional adapters only
when a concrete interoperability or maintenance requirement justifies them.
OpenAI Agents SDK and the model gateway remain unchanged.

Run snapshots and durable conversation, per-Run SSE/reset, additional-input
receipts, action/resource discovery and a permission-safe project attention queue
complete the case-free experience. Additional input is distinct from changing
the objective. An accepted command, completed model response, successful remote
effect, finished cleanup and independently verified result are separate states.
The UI never optimistically approves, executes model-generated code, silently
retries an uncertain mutation with a fresh identity, or promotes a preview to
runtime evidence.

UI-01–UI-12, Q-WEB-UI and I-15 bind the experience to W-06 with earlier API/data
prerequisites and final W-08 qualification. Exact library/toolchain pins, browser
matrix, usability, accessibility and performance remain unqualified. This
edition completes design contracts; application delivery remains not-started.

## 2. Platform core

Identity, configured agents, model/tool access, Runs, knowledge, memory, artifacts,
approvals and audit are shared platform capabilities. AEP retains the selected
application stack and SDK; support adds domain workflows without duplicating owners.

### Architecture, trust and authority

#### System map

<a id="diagram-1"></a>

```mermaid
flowchart TB
  U[Slack and Web users] --> A[Authenticated ASA and AEP API owners]
  subgraph K[Existing Kubernetes cluster]
    A --> P[(application_db)]
    P --> O[Transactional outbox relay]
    O --> T[Temporal and application workers]
    T --> TP[(Separate Temporal PostgreSQL)]
    T -->|Admitted AEP Run only| C[Trusted session controller]
    C --> R[Dedicated trusted runtime Pods C-21]
    C --> W[Isolated execution workspaces C-33]
    R -->|Admitted workspace phases| C
    T --> G[Trusted domain gateways]
    R --> G
    SG[Trusted Site gateway]
    G --> KS[Knowledge Service]
    G --> MS[Memory Service]
    KS --> KDB[(knowledge_db)]
    MS --> MDB[(memory_db)]
    KS -. optional acceleration .-> RC[Redis and Sentinel]
    MS -. optional acceleration .-> RC
  end
  G --> M[Approved model providers]
  G --> V[External SaaS sources and targets]
  G --> SG
  SG --> SC[Site Connectors]
  SC --> D[Authorized diagnostic targets]
```

The map groups trusted gateways for readability; model access, knowledge reads and effect writers remain separately permissioned workloads. PostgreSQL owns the SQL search/graph records. The interaction matrix contains the complete component edges, including storage, delivery, recovery and observability.

ASA's CaseWorkflow uses the existing journal/outbox to request AEP admission;
ticket creation itself cannot reach the runtime controller. Shared infrastructure
does not permit ASA to write AEP Run/task records or invoke its scheduler directly.

#### One owner for each kind of truth

| State or decision | Authoritative owner | Other components may do |
| --- | --- | --- |
| Workflow progression, waits and dispatch | Temporal workflow history and registered workers | Render projections; signal that durable commands exist. |
| Case commands, identities, grants, effects and budgets | Application PostgreSQL through domain transactions | Submit proposals and consume validated receipts. |
| Source content and source permissions | External source, captured as governed revisions and entitlement evidence | Cache/index only within freshness and current authorization rules. |
| Knowledge assertions | Knowledge Service and `knowledge_db` revisions, permissions and lineage | Retrieve eligible knowledge evidence. |
| Cross-agent memory | Memory Service and `memory_db` revisions, independent model jobs and lifecycle | Retrieve eligible memory; authorized contributors submit candidates. |
| External mutation outcome | Remote authoritative state plus reconciled effect receipts | Report uncertainty until readback or receipt resolves it. |
| Agent findings | Untrusted task result until validated and independently checked | Supply evidence and request verification. |
| Cache and refresh hints | No durable authority | Avoid qualified work; prompt durable event reads. |
| Deployment configuration | Signed active configuration digest and activation ledger | Deliver compiled settings to matching consumers. |

The split between Temporal and PostgreSQL is intentional. Temporal owns business progression; deterministic Activities commit domain facts with immutable transition identities. Replays return an existing receipt rather than repeat the business effect. No distributed transaction between the two stores is assumed.

#### Execution classes

| Class | Responsibilities |
| --- | --- |
| Deterministic code | Identity, admission, authorization, approvals, reservations, effect execution/reconciliation, retrieval eligibility, publication and outcome checks. |
| Direct model operations | Bounded classification, extraction and embeddings; model-generated context summaries disabled; typed input/output, no autonomous tool loop. |
| Deterministic AI workflows | Temporal-controlled case phases, ingestion, memory promotion, approvals, recovery and delivery, with explicit model steps. |
| Bounded agents | Investigation and code repair where observations determine the next tool or action proposal. |

One investigator is the baseline. Children are justified by independently scoped questions, separate authority/context, or measured quality benefit. Mandatory review and verification are independent workflow duties; a parent cannot waive them.

#### Trust boundaries

Browsers, Slack payloads, retrieved documents, repository files, model responses and tool output are untrusted inputs. Source text can provide evidence but cannot redefine policy. Trusted gateways resolve identity and scope from authenticated bindings, never from model-supplied tenant or privilege claims.

Code-capable task Pods cannot access reusable provider credentials, vendor writer credentials, application database credentials or general Kubernetes/Temporal authority. A separate trusted model gateway holds provider credentials and applies current task or admitted case/job identity, revocation, data classification, deadline and budget checks. Pre-launch classification and background extraction/embedding use its private workload-only operation route; native Responses inference retains its task-bound route. Vendor integration workloads hold their own narrow credentials. Network enforcement prevents direct bypass.

A reviewer runs in a separate task, Pod and read-only checkout with exact candidate/base/integration binding. Verification has its own criteria and evidence. Neither model confidence nor a completed model response establishes business success.

### Layers and selected technologies

| Layer | Selected implementation | Boundary |
| --- | --- | --- |
| Experience | React + TypeScript + Vite, React Router Data mode, TanStack Query, Tailwind, shadcn/ui with Base UI | Client SPA and shared design system; backend owns permissions and truth. |
| API | FastAPI + Pydantic | Public API/SSE, isolated Slack ingress, workload-authenticated internal routes. |
| Persistence access | SQLAlchemy 2 Core + psycopg 3; Alembic | Explicit transactions; controlled migration jobs; no implicit ORM session authority. |
| Orchestration | Self-hosted Temporal, official Python SDK | Ordered commands, bounded Activities, pinned workers, finite workflow lifetimes. |
| Agent runtime | OpenAI Agents SDK; OpenAI Python SDK transport; Pydantic contracts; official MCP client | Trusted C-21 coordinator uses standard Runner.run_streamed, public Model wrapper and application-managed history; C-33 executes admitted filesystem/shell phases. |
| Knowledge | PostgreSQL exact/full-text, pgvector, typed temporal SQL graph | Separate Knowledge and Memory authorities and logical databases; typed SQL graphs in each. |
| Data availability | Separate application and Temporal CNPG clusters | Required synchronous policy; explicit storage/failure-domain qualification. |
| Pooling | CNPG PgBouncer for application transactions | Transaction-local identity; automatic prepared statements disabled on pooled path. |
| Acceleration | Redis Sentinel | One primary/two replicas/three voters, quorum two; entirely disposable authority. |
| Integrations | Governed vendor MCP reads and Atlassian writes, domain effects gateways, background API acquisition, Site Connectors | Distinct acquisition, requester entitlement and effect authority; one principal per service with native identity exceptions. |
| Deployment | One ASA/AEP product chart; exclusive Helm or Flux owner; finite product lifecycle Jobs | Preserve migration ordering, observed installation identity and guarded activation; cxcli is optional later configuration UX. |
| Credentials | Kubernetes Secrets; separate independently recoverable key custody | No usable secret in Git, chart values/history, agent workspaces or public artifacts. |
| Observability | Upstream OpenTelemetry SDKs/Collectors; external metrics, logs and traces by default | Explicit optional VM/Loki/Tempo/Kafka/Grafana HA bundle; independent diagnostic-source access. |

Exact release pins are mandatory manifest data, selected and qualified together before release. A documented feature floor is not a supported release recommendation. For example, current CNPG support and patch fixes must be checked rather than pinning the first version that introduced quorum failover.

The [component inventory](components.json) defines all 33 component entries and their deployment units. Multiple logical components may share a backend image; distinct trust, lifecycle or scaling requirements still produce separate workloads.

### Task-scoped target permissions

Before protected target access, a control-only agent proposes registered operations
and target scopes. The trusted effects owner normalizes a versioned permission
manifest and assesses existing access. Confirmed task authority, upstream access
provisioning and source/audience entitlement remain independent. Matching current
approvals are reused; only scope deltas require new approval. Production and
unknown-environment changes require exact approved effects even when the executor
already holds broad cloud rights. Read-only tasks never silently gain write scope.

The [task permission contract](behavior/task-permissions-and-sandboxing.md)
and [catalog](task-permissions.json) define TaskPermissionManifest,
PermissionAssessment and TaskAccessLease, including Nebius task-exclusive grants,
trusted credential custody and independently authorized cleanup. Dispatch denial,
remote quiescence and provider-grant removal are separate facts. Preserve the same
shared cluster and existing runtime/Temporal/gateway owners. Qualify gVisor first;
no ordinary-container fallback. Shared host-storage exposure remains explicit
until the platform proves database mounts are absent from task nodes.

[Research](research/task-permissions-evidence.md) records upstream and
Nebius constraints. TP-01–TP-16 and Q-TASK-ACCESS require live evidence; static
schemas and synthetic checks do not certify runtime security. The local
[permission review preview — excluded source artifact](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) illustrates the
user flow with synthetic state only.

### Component contracts

| ID | Component | Layer | Owner / deployment unit |
| --- | --- | --- | --- |
| C-01 | Existing Kubernetes foundations | platform | Platform owner; External binding. |
| C-02 | Namespaces, RBAC, network policy and quotas | platform | Platform/security; Foundation release. |
| C-03 | CloudNativePG operator | data | Data/platform; Dependency release. |
| C-04 | Backup plugin and certificate prerequisites | data | Data/platform; Dependency release. |
| C-05 | Domain PostgreSQL HA cluster | data | Data/platform; three separate logical domain databases. |
| C-06 | Domain PgBouncer pools | data | Data/platform; isolated database identities and pool quotas. |
| C-07 | Temporal PostgreSQL | data | Workflow/data; Separate stateful release. |
| C-08 | Temporal services | orchestration | Workflow/platform; Dependency release. |
| C-09 | Temporal UI and codec support | operations | Workflow/security; Conditional authenticated workload. |
| C-10 | Namespace, Search Attributes and Schedules | orchestration | Workflow/release; Controlled bootstrap job. |
| C-11 | Redis and Sentinel | cache | Cache/platform; Stateful release. |
| C-12 | Web frontend | experience | Experience; Stateless deployment. |
| C-13 | API/SSE and Slack ingress | experience | Application/security; Separate stateless deployments. |
| C-14 | Outbox relay | orchestration | Workflow; Stateless deployment. |
| C-15 | Policy, action, Jira/GitHub writers and notifier | integrations | Domain/security; Separately permissioned deployments. |
| C-16 | Application Temporal workers | orchestration | Workflow/domain; One deployment per active build. |
| C-17 | Knowledge API and retrieval adapter | knowledge | Knowledge/security; distinct `knowledge-api` and `knowledge-read-mcp` workloads, one `knowledge_db` owner. |
| C-18 | Capture, parsing, embedding, indexing and curation | knowledge | Knowledge; Activity worker entrypoints. |
| C-19 | Temporal knowledge graph | knowledge | Knowledge/data; SQL schema and templates in `knowledge_db`. |
| C-20 | Session controller and model gateway | agents | Agent/security; Separate trusted deployments. |
| C-21 | Trusted SDK coordinator | agents | Dedicated trusted Pod per Run root epoch and separately admitted concurrent child/reviewer/verifier; SDK orchestration and context adapters. C-20 owns admission and lifecycle. |
| C-22 | Trusted GitHub stdio MCP | integrations | Integration/security; Trusted integration workload. |
| C-23 | Skills and role catalog | agents | Agent/release; Signed content artifact. |
| C-24 | Other governed MCP adapters | integrations | Integration/security; Adapter/server workloads. |
| C-25 | Site gateway and Site Connectors | integrations | Site/security; Gateway plus per-site connector. |
| C-26 | Application observability | operations | Operations; Dependency and collector releases. |
| C-27 | Migrations, configuration import and verification | deployment | Release/data/security; Controlled jobs. |
| C-28 | Backup/WAL and restore procedures | operations | Data/security; Controlled jobs and runbooks. |
| C-29 | External service bindings | external | Deployment owners; Supplied external services. |
| C-30 | Memory Service and typed memory graph | memory | Memory/data; owns memory_db and its model jobs. |
| C-31 | Memory retrieval MCP | memory-read-mcp | Read identity/audience; calls Memory Service. |
| C-32 | Memory submission MCP | memory-submit-mcp | Explicit contributor identity/audience; calls Memory Service. |
| C-33 | Isolated execution workspace | agents | Controller-created task-runners Pod; admitted filesystem/shell phases without agent or gateway credentials. |

Each inventory record supplies one Required/Conditional status, an explicit integration-evidence state, its owner, responsibility, technology, module, deployment unit, dependencies, configuration, failure behavior, observability and acceptance IDs. Required means required by this selected design; it does not certify runtime fitness. All application-integration evidence remains Assumed until the named gates pass. The [interaction matrix](interactions.json) supplies the producer/consumer interface, identity, protocol, retry owner, deadlines, cancellation, backpressure and compatibility rules. The following detailed contracts own behavioral semantics:

| Contract | Responsibility |
| --- | --- |
| [Workflows and effects](behavior/workflows-and-effects.md) | Admission, command closure, grants, retries, Temporal histories and scheduling. |
| [Channels and API](behavior/channels-and-public-api.md) | Slack/Jira lifecycle, SSE replay, notification pacing and user-visible outcomes. |
| [Troubleshooting](behavior/troubleshooting-method.md) | Workload/metric contract, routing, role instructions, causal method, domain procedures, technology fit and experiments. |
| [Agent execution](behavior/agent-execution-and-skills.md) | Task lifecycle, role scope, delegation, skill loading, interruption and cleanup. |
| [Knowledge and memory](behavior/knowledge-retrieval-and-memory.md) | Source capture, authorization, temporal semantics, search, lineage and deletion. |
| [Integrations](behavior/integrations-and-credentials.md) | Vendor-specific identity, tool permissions, credential lifecycle and conformance. |
| [Cache](behavior/cache-and-redis.md) | Key identity, admission, races, deadlines, Sentinel and benefit criteria. |
| [Observability](behavior/observability.md) | External-default metrics/logs/traces, component dashboards, optional HA storage and separate MCP query authority. |
| [Security](behavior/security-and-governance.md) | Trust boundaries, input handling, review identity and output audiences. |
| [Packaging](behavior/packaging-configuration-and-deployment.md) | Public/private boundaries, configuration, installation and release ownership. |
| [Installation and upgrades](behavior/installation-and-upgrades.md) | Bootstrap dependencies, staged verification, first activation, upgrade and retirement. |
| [Capability administration](behavior/capability-registration-and-configuration.md) | Admitted skills/tools, reviewed desired configuration, activation and current denial overlays. |
| [Operations and recovery](behavior/operations-ha-and-recovery.md) | HA, worker lifecycle, backup, quarantine and safe restoration. |
| [Qualification](behavior/qualification-and-delivery.md) | Complete acceptance catalogs and measurement procedures. |

These documents group behavioral contracts. Knowledge and Memory are distinct services; memory retrieval and submission adapters share one Memory policy implementation with separate runtime identities. The owned agent runtime and Temporal retain distinct reasoning and workflow ownership.

### Data, knowledge, retrieval and memory

#### Storage and authority

<a id="diagram-5"></a>

```mermaid
flowchart TB
  S[Source connectors] --> K[Knowledge Service]
  E[Committed milestones and authorized contributors] --> M[Memory Service]
  MR[Memory retrieval MCP] --> M
  MW[Memory submission MCP] --> M
  KR[Knowledge retrieval MCP] --> K
  subgraph HA[Shared PostgreSQL HA]
    ADB[(application_db)]
    KDB[(knowledge_db)]
    MDB[(memory_db)]
  end
  K -->|Knowledge-only pool and roles| KDB
  M -->|Memory-only pool and roles| MDB
  A[Application API and workers] --> ADB
  A -. immutable evidence and outbox events .-> M
  M -. current owner checks .-> K
  K --> B[One bounded context assembler]
  M --> B
  B --> X[Trusted compiled task context]
  K --> KO[(Knowledge object location)]
  M --> MO[(Memory object location)]
  T[Temporal workflows] --> TP[(Separate Temporal persistence)]
```

The [data model](data-model.json) assigns each relation family to one database. `application_db` owns cases, conversations, tasks, approvals, effects, verification receipts and application budgets. `knowledge_db` owns captured sources, permissions, chunks, knowledge assertions and indexes. `memory_db` owns selected episodes, preferences, decisions, observations, lessons, memory assertions, complete lineage, lifecycle, receipts and indexes. Relational revisions are authoritative; vectors accelerate similarity and typed SQL graph records support bounded traversal. Temporal retains separate workflow persistence; Redis owns none of these records.

The three domain databases may share the existing HA cluster, with separate owners, runtime/migration credentials, grants, connection pools, ledgers and object policies. Compute, I/O, WAL, maintenance, failure and physical recovery remain shared. Logical separation does not promise independent availability or PITR. Cross-domain consistency uses versioned owner references and local outbox/inbox reconciliation, never shared writable tables, foreign keys, locks or a cross-database transaction.

Use tenant-aware keys and foreign keys, non-null provenance digests, immutable revisions and explicitly mutable serving heads. A current head points to an eligible canonical revision; reindexing cannot silently change provenance. Local cross-type evidence resolves through checked registries; external references carry issuer/domain/tenant/object/revision/digest and authorization dependencies checked against the current owner.

Every domain database transaction sets trusted tenant, application project for project data, principal, purpose and tenant/project authorization revisions before protected SQL. Runtime roles are non-owner, nonsuperuser and lack BYPASSRLS. RLS complements domain source-permission checks. Failed or canceled transactions roll back before pool return; retries initialize context again. Savepoints cannot restore an earlier context-free state. The pooled psycopg path uses `prepare_threshold=None`; migrations use a separate direct connection and identity.

#### Hybrid retrieval and temporal graph

<a id="diagram-6"></a>

```mermaid
flowchart LR
  New[New incident] -->|SIMILAR_TO| Old[Prior incident]
  Old -->|HAS_SYMPTOM| Sym[Collective timeout]
  Old -->|CAUSED_BY: verified| Cause[Historical fabric mismatch]
  Old -->|RESOLVED_BY| Fix[Configuration correction]
  Fix -->|IMPLEMENTED_BY| PR[PR and commit]
  Fix -->|VERIFIED_BY| Test[Before and after evidence]
  Old -->|DOCUMENTED_IN| Doc[Runbook revision]
  New -. current applicability must be tested .-> Cause
```

Each retrieval service resolves scope and intent before retrieval. Exact identifiers use dedicated indexes. Natural language uses lexical and dense candidates, versioned rank fusion and bounded source-balanced grouping. Approved SQL graph templates expand only useful eligible seeds. Generic agent-supplied SQL/Cypher is prohibited.

Every source child, graph edge, intermediate node, alias and derivative dependency must be authorized. Historical time/cut selection never grants historical access. Temporal paths must be valid under their domain cut and requested context; independently true edges at incompatible times do not form a valid explanation.

Each embedding space fixes model revision, dimensions, representation, preprocessing and distance metric. Incompatible spaces cannot share one physical index profile. Exact eligible search is the recall oracle. ANN iterative scan settings are approximate tuning controls; statement timeout, admission and result limits enforce resource bounds.

Evidence packs use schema version 4 and retrieval policy `hybrid-domain-aware-v4`, with domain-specific cuts and exact external dependencies. Outcomes distinguish `ok`, `partial`, `no_match` and `unavailable`. Coverage and truncation are explicit. A no-match result does not prove global absence. Search and graph requests explicitly select current, state-at-time or as-known-then semantics; wall-clock knowledge requests return their conservative sealed-cut mapping or unavailable status. Shared validity intervals retain exact, partial or unknown effective time without invented timestamps. Query manifests retain the exact evidence revisions and selection identities needed for qualified replay, still subject to current rights and deletion.

The selected storage dependencies are PostgreSQL and pgvector under the permissive PostgreSQL License, with no software license fee for commercial use. Memory/graph behavior is specified for the existing application service boundaries; no commercial graph database or memory framework is required. Future dependencies must pass exact-version license/NOTICE review for the product’s open-source distribution, customer self-hosting and optional service integrations. Infrastructure and model costs remain separate. See [license evidence](research/knowledge-memory-evidence.md#license-review).

#### Memory and context

Protected model-protocol artifacts, application checkpoints, durable evidence and cross-task memory have separate purposes and custody. The trusted gateway persists approved canonical request plans and separate exact received/upstream request bytes and admitted continuation payloads under the protected artifact retention, access and revocation policy. Audit logs and evidence stores contain bounded receipts and selected evidence, never unrestricted prompts or opaque reasoning. Protocol artifacts are application-owned continuation material, not a provider session or another business-state authority; opaque reasoning remains provider-scoped and cannot become Memory or audit reasoning.

Memory may contain episodic outcomes, semantic facts, approved procedures and negative findings. Model extraction stages candidates. Trusted curation/publication establishes lifecycle eligibility separately from verification status; quarantine or expiry blocks recall even when a historical claim was verified. A worker cannot mark its own resolution verified. New tasks retrieve authorized memory through the Memory Service and label historical applicability explicitly.

Complete model-input lineage includes conversation inputs, parent/title context, intermediate summaries and all evidence exposed to generation. Model-generated citations are insufficient lineage. If an input is revoked during a turn, stop further exposure/publication and rebuild a clean context. Redacting the final answer does not declassify a contaminated derivation.

The default recall path uses exact lookup, independent lexical/dense search, RRF k=60 and one-hop graph expansion, with two hops maximum through approved templates. Combined knowledge/memory assembly has one 3-second deadline and one 1,500-token default allowance (3,000 hard maximum). Ordinary recall uses no generative planner/synthesis; optional rewrite/rerank remain off. Missing optional memory does not block an otherwise safe task.

Automatic memory ingestion originates from committed producer outboxes. External contributors use separate retrieval/submission MCP identities and quotas. Receipt, eligibility, independent verification and index readiness remain distinct. Agent roles do not receive submission authority. The SDK coordinator consumes governed memory as lower-trust evidence; it does not create a second memory store.

#### Within-task continuity

The application owns strict `TaskWorkingStateProposal`, deterministic `TaskBrief` and complete `TaskContextManifest` records. Proposals contain unverified claims only; trusted components construct checkpoints from canonical effects, approvals, budgets and current authority. Every derived note inherits complete producing-input lineage, including uncited dependencies. Missing lineage excludes reuse and clean recovery. These application records are distinct from optional Knowledge/Memory context and memory ingestion manifests.

Supply a bounded authorized brief and progressively retrieve evidence. Adapters offload large outputs before delivery and return immutable references, bounded excerpts and omissions; persistence failure returns a bounded error. Keep brief target/max at 1,500/3,000 tokens and artifact responses at 2,000 tokens/16 KiB. Separately budget the entire final model request, including instructions, tools, history, reasoning and reserved output. Mandatory overflow blocks dispatch.

The trusted existing context owner compiles a canonical request plan before every SDK model call. A public Model wrapper delegates approved input to stock OpenAIResponsesModel; the gateway compares the actual serialized request with the prepared plan, claims its reservation and records exact upstream bytes/digest. Only JSON syntax differences are allowed. SDK capability instructions and tool schemas bind the platform release plus the immutable effective extension bundle. Deterministic coherent-group projection and artifact offloading are selected; model-generated summaries and SDK default compaction remain disabled. See [SDK integration](behavior/sdk-runtime-integration.md), [context policy](context-policy.json) and [pinned source register](research/openai-agents-sdk-2026-10-28.md).

#### Agent feature implementation roadmap

The [44-capability roadmap](behavior/agent-feature-roadmap.md) is the implementation index for agent behavior and context engineering. Each feature records SDK-native, extension, provider-dependent or application support; its required, conditional, deferred or rejected disposition; the owning component; and existing delivery/acceptance links. The [research report](research/agent-features-sdk-2026-10-28.md) distinguishes verified Python SDK v0.24.0 behavior from cookbook patterns and unqualified provider capabilities.

The selected baseline includes typed working state, explicit history, coherent trimming, bounded evidence offloading/retrieval, governed cross-task memory, finite tool concurrency, application-admitted children, exact approval interruptions, recovery and outcome evaluation. SDK sessions, local context, sandbox Memory and provider compaction solve different problems; their existence does not transfer application authority. SDK notebook memory, automatic skill discovery, direct nested agents/handoffs and provider compaction remain disabled. Model-written summaries are a deferred, separately evaluated candidate.

The roadmap separates three meanings of bursting: bounded parallel child work, fair admission under workload spikes, and possible temporary context-budget expansion. The first two use existing task/controller budgets. Context-budget expansion is deferred and cannot enlarge a model window, override the bound policy or switch models automatically. All features remain subject to exact provider, dependency, isolation and quality qualification; this inventory is not runtime delivery evidence.

#### Deletion and restore safety

Deletion immediately creates a denial/tombstone barrier, advances the relevant epoch and prevents late publication. Purge of chunks, vectors, graph assertions, memories, summaries and reusable contexts follows reverse lineage asynchronously. Retention and legal-hold outcomes are explicit. Recovery-safe acknowledgment requires durable independent denial-journal coverage.

During restore, apply denial records before reopening retrieval. If the journal tail, object version or lineage cannot be proven complete, quarantine the affected scope. A successful database restore alone is not safe restoration of knowledge or execution authority.

Cross-domain manifests carry each domain’s own cut and exact supporting revisions; they never claim an atomic historical snapshot. Current protected dependency checks override historical visibility. After effective revocation, new authority decisions deny affected derivatives; in-flight or already delivered context requires consumer invalidation, quiescence and a clean safe-resume checkpoint. Restore remains quarantined until protected denial journals and external dependencies reconcile.

### Identity and access management

The [IAM architecture](behavior/identity-and-access-management.md) unifies
human identity, group-based grants, project isolation, administrative permissions,
workload identities and task authority. [Dated research](research/iam-rbac-2026-11-07.md)
explains the Nebius adaptation and its evidence limits. The [permission catalog](human-access.json)
is the sole vocabulary and built-in human-role definition; agent personas remain separate.

#### Hierarchical scope and explicit grants

```mermaid
flowchart TD
    Platform[Platform trust and recovery] --> Tenant[Tenant identity and governance]
    Tenant --> Project[Project with explicit group-role grants]
    Project --> Resource[Cases, Runs, models, integrations, tools and artifacts]
    Human[Authenticated tenant user] --> Group[Flat tenant or project group]
    Group --> Grant[Role assignment at exact scope]
    Grant --> Project
```

Tenant suspension, policy and budget ceilings constrain descendants. Tenant roles
do not automatically grant project content, including future projects. Users gain
permissions through group membership plus explicit role assignments. Project groups
cannot cross project boundaries; tenant groups need an explicit assignment for each
project. No direct user grants, nested groups, wildcard keys or role inheritance exist.
Cloud tenant/project IDs are independent; approved integration mappings authorize
cloud targets, and creating an application project creates no cloud IAM resource.

#### Separate duties and deterministic enforcement

The eight existing roles are retained alongside Project Viewer, Run Operator,
Project Agent Administrator, Model Administrator, Integration Administrator,
Credential Administrator, Tool Administrator and Project Auditor. The full
[role and permission matrix](behavior/identity-and-access-management.md#permission-and-role-catalog)
defines their exact grants. Read and manage are independent; credential values
are write-only. Access administrators can deliberately delegate permitted roles
through audited assignments; administration itself confers no content permission.

Current role grants intersect object/source/audience rights, policy, task leases,
approvals, budgets and upstream executor rights. Deterministic services enforce
these boundaries on requests, dispatch and publication; neither model output nor
session UI projections confer authority. Case-linked Runs retain case permissions.
Revocation commits a durable fence; already-admitted effects reconcile under
independent authority and restored grants never resume work automatically.

#### Project model administration and delivery

Project Model Administrators configure platform-approved profiles and bounded
settings through a separate typed model-configuration facade. Credential
Administrators stage and rotate keys under exact candidate/binding/generation checks.
Validation, bounded probes, independent project review and signed configuration
activation remain mandatory. Changing a credential-bearing provider or destination
requires credential authority; arbitrary URLs and Secret references are forbidden.
Platform operators retain shared infrastructure and provider trust controls.

The existing FastAPI/PostgreSQL/Temporal/gateway owners remain; IAM is deterministic
and introduces no broker or authorization service. IAM-21–IAM-26 extend contract,
isolation, lifecycle and recovery proof. Edition 1.30 defines the contracts in place;
application delivery and real identity/cloud/RLS/browser qualification remain pending.

### APIs, events, tasks and configuration

#### Canonical interface ownership

The controller issues an opaque, task/coordinator-instance/incarnation/lease/epoch-bound model token with a finite deadline. The existing trusted gateway terminates TLS, resolves current authority from the token hash and holds the real provider key; there is no separate worker egress proxy. Cancellation or replacement invalidates the token at that gateway. Each model profile binds immutable request/event schema artifacts through `ModelWireContract`.

The runner uses the gateway’s `/internal/v1/model/responses` native Responses streaming route. The gateway validates the exact provider-owned wire schema and a signed ModelExecutionPolicy, atomically claims the trusted preparation reservation, forwards correlated tool and terminal events, and exposes accounting receipts and cancellation. SDK/transport/gateway automatic retries are disabled. Stable preparation/request IDs bind one reserved attempt; ambiguous dispatch is reconciled, never automatically resent. Only exact admitted client-executed tool declarations are allowed. Provider-hosted tools, remote MCP/connectors, arbitrary fetch/file references and provider conversation handles are denied before upstream dispatch. Baseline history is application-supplied, with storage/background disabled; provider retention and exact runtime compatibility still need qualification. The [model policy](behavior/agent-execution-and-skills.md#model-wire-execution-and-context-policy) defines this boundary.

The [OpenAPI contract](openapi.json) defines public case, command, task, knowledge, memory, approval and SSE routes, Slack ingress, browser authentication, and workload-authenticated internal task/action/configuration/model routes. The [domain schemas](schemas/domain.schema.json) own exact fields and enums. The [protocol catalog](protocols.json) owns transaction and state-transition semantics.

No request body can confer tenant, principal or approval authority. Public request schemas contain user intent and expected versions; trusted envelopes add server-resolved identity. Internal identity-bearing requests must match authenticated workload claims and durable task records.

The selected API stack remains FastAPI/Pydantic with thin transport adapters and shared deterministic domain owners. Public, Slack and private task/effect/model/deployment listeners mount only their OpenAPI `x-surface` operations and enforce `x-allowed-callers` plus current domain authority. A valid workload certificate alone grants no operation. No new gateway product, broker or alternate protocol is introduced. The detailed [API contract](behavior/channels-and-public-api.md#api-architecture-and-transport) owns these boundaries and their alternatives.

Mutation requests use one `Idempotency-Key` header, scoped to authenticated tenant/principal, operation and canonical target, plus an immutable canonical JSON digest. There is no body retry-ID alias. Concurrent duplicate admission commits one receipt/outbox; a matching committed retry is reauthorized and resolved before new-command preconditions. Retention, retry expiry and unknown-commit reconciliation are explicit. `202` requires durable admission and a usable same-surface status `Location`; transport acceptance never means business success. Independent memory governance has its own receipt/workflow and polling route. Cancellation receipts expose the committed fence and in-flight/cleanup limits.

All application errors use RFC 9457 `application/problem+json` with status/code mapping, safe correlation and redacted diagnostics. Protected successes and errors are no-store. `DeploymentProfile.spec.api_limits` binds finite body/depth/deadline/SSE/download/retry caps. Search is read-only despite POST and still requires session/CSRF. OpenAPI/domain schemas drive frontend types and a required runtime export/conformance gate; framework defaults cannot silently alter validation or errors.

SSE uses opaque resource-scoped cursors and atomic Case or Run snapshot/watermarks; their streams have separate committed sequences. The [Web UI contract](behavior/web-ui.md#state-api-and-streaming-contract) defines standalone Run reads, additional-input receipts and permission-safe attention discovery. A bootstrap query cursor supports native EventSource; Last-Event-ID takes precedence on reconnect. Separate snapshot/reset controls establish current state after retention or visibility changes; they are not durable business events. Each event/page is reauthorized, buffers are bounded and Redis remains an expendable hint. Resource lists use bounded snapshot keyset cursors; typed detail and protected download routes complete their read flow. The frontend distinguishes reported results, verified outcomes, delayed delivery, incomplete evidence and pending cleanup.

The existing task-context and evidence-artifacts MCP profiles retain their strict scopes. Only controller/workers commit checkpoints. The private `prepare_model_input` operation accepts expected revisions and selects canonical registered continuation records, never caller-supplied instructions or lineage. It returns an approved canonical request plan; the model-data route requires stable preparation/request IDs and validates the server-owned record before dispatch. `DeploymentProfile.spec.task_context` binds mandatory immutable context policy.

#### Browser session

Use tenant-bound backend-managed OIDC Authorization Code with S256 PKCE under the human-access contract below; local operator password/MFA login uses the same server session boundary. Bind a short-lived single-use login transaction to the initiating browser; handle code or provider-denial callbacks explicitly. Store verifier, state and nonce server-side; validate issuer, audience, signature, nonce, state and exact redirect binding. Rotate an opaque server session on login. Use a Secure, HttpOnly, SameSite=Lax `__Host-aep-session` cookie at `/`, without Domain. Keep provider tokens out of browser storage.

The same-origin `GET /v1/session` bootstrap supplies a session-bound CSRF token with `Cache-Control: no-store`; the frontend holds it only in memory. Mutating browser routes require an origin check and that token. Logout revokes the server session and closes its streams. Revalidate current session and scope during SSE delivery. Render source text as escaped content; raw retrieved HTML is not trusted UI.

#### Human access, organization tenants and federation

Company-neutral OIDC connects each organization directly to its corporate IdP.
Nebius is an initial deployment example, not a human authentication dependency;
cloud grants and application access remain independent. The
[administrator guide](behavior/federation-onboarding.md) separates
platform bootstrap/trust ownership, company registration/admission/MFA duties
and tenant connection/access management. Qualify the selected generic OIDC reference profile and local emergency recovery; Entra-specific directory/object semantics qualify independently only when Entra is selected.

[Human access and federation](behavior/human-access-and-federation.md) and the [permission catalog](human-access.json) define organization-scoped portal authorization. Approved OIDC providers authenticate ordinary users; application_db owns tenant-local JIT users, immutable connection/issuer/subject links, flat groups, custom roles and current grants. Successful first sign-in creates an awaiting-assignment user, never automatic chat/task privileges. Email is display data, not an identity key. Human access roles are separate from the existing agent role-to-skill catalog.

Local Platform Administrators complete protected password/MFA enrollment to create tenants, perform bootstrap and recover without Entra. Tenant Administrators manage their organization's access, SSO and mandatory tool foundations without project-content access. Agent Administrators use a tenant-owned capability facade under the same signed review/permission ceilings; existing environment administration remains operator-only. User, Approver and Auditor grants are additive and do not grant source access, shared infrastructure rights or permission to bypass approvals. Custom roles cannot acquire protected identity/platform administration.

Each application tenant/environment can have multiple approved OIDC connections, each with one active revision. The portal owns its draft/test/activate lifecycle in PostgreSQL; deployment configuration owns issuer-host/egress ceilings and public origin. Remove the global OIDC service binding. Exact test evidence binds administrator/session, tenant, draft digest, credential generation and recovery generation, and grants no ordinary login or role. Secrets retain existing protected custody. Failed activation leaves the working head intact; issuer/client identity replacement cannot inherit old users' memberships.

Reserve a callback through the existing creation route with a null client ID,
then complete the registration through the existing draft route. Incomplete
reservations are inert. First activation records a permanent identity lock;
disablement or restore cannot reopen client/issuer reassignment. Credential
submissions are strict certificate/key or client-secret variants, never a generic
blob. Derive certificate validity/fingerprint, label secret expiry as
administrator-declared and keep outbound client-assertion algorithms separate
from inbound token-signing algorithms. Same-identity profile edits require a new
test. Missing email and admitted directory guests do not acquire implicit roles.

Require fresh upstream identity validation within 3600 seconds or earlier token expiry. Local suspension immediately fences subsequent API/stream/task/effect boundaries; Upstream-provider detection remains subject to upstream propagation and bounded application revalidation. Paused work exposes authorization state and requires an explicit fresh initiating-user resume command; budgets, deadlines and cancellation remain binding. Service-owned reconciliation/cleanup is independent. Slack human admission resolves the same verified tenant user and cannot bypass access/freshness checks. Denial-aware restore prevents old backups from resurrecting users, roles or providers.

The [research register](research/human-access-evidence.md), IAM-01–IAM-20 and Q-HUMAN-ACCESS distinguish static design validation from future provider/runtime qualification. Entra group synchronization, SCIM, SAML, ordinary local accounts, shared multitenant Microsoft registration and an identity broker are deferred.

#### Typed configuration

`DeploymentProfile` uses the application format `agent-execution-platform/v1`; it is not a Kubernetes CRD or a claimed public domain. Unknown fields fail validation. Lists replace rather than implicitly merge; the compiler resolves documented defaults, environment overrides and secret references deterministically, then signs the resulting nonsecret configuration digest.

Required operator inputs include service bindings, actual identities, approved model routes, namespace mappings, policy/catalog digests, finite concurrency and connection limits, retention, source freshness, budget and deadline policies, residency, and numeric availability/RPO/RTO targets. Invalid or missing values fail preflight. Examples are synthetic shape fixtures, not deployable customer settings.

The strict resource, `agent_budget_profiles` and `distributed_execution` inputs
resolve agent settings without defaults or ambiguous IDs. A Run snapshot retains
the exact resource, budget and graph-policy digests; current policy may tighten
dispatch but cannot enlarge admitted limits or reset aggregate accounting.
[Profile resolution](behavior/platform-and-agents.md#agent-definitions-and-templates)
and [queue bounds](behavior/distributed-agent-runs.md#admission-and-scheduling)
define the compiler, admission and recovery obligations. The
[whole-package alignment review](reviews/whole-package-alignment-2026-11-08.md)
records the final static consistency findings and remaining qualification gates.

Exact profiles also bind role eligibility, tool schemas, provider capabilities, source allowlists and data handling. Private deployment configuration cannot inject code into trusted components. Tenant/project executable extensions instead use the application-managed upload, build, test and activation boundary in the hosted-extension contract. Secrets are references resolved only at the intended runtime consumer.

#### Capability registration and administration

Extend the signed registry with typed skill, MCP server, tool and tool-profile definitions. Product maintainers release trusted code, adapters and first-party content through product Git/CI. Private Git governs deployment configuration. Tenant/project MCP, skills, hooks and bundles use self-service application-managed installation with current RBAC, immutable artifacts and activation receipts; no Git review is required for this path. Agents cannot register or install capabilities or access administration APIs.

The [capability contract](behavior/capability-registration-and-configuration.md) owns admission, dependency closure, connection probes, publisher reconciliation, ordered activation, task pinning and immediate revocation. The [source inventory](capabilities.json) extends release metadata while [the support catalog](support-agent-skills/catalog.json) remains the sole support role map; [platform templates](agent-templates.json) own general agent roles. The first-party skill bundle contains instructions; hosted skills may include isolated executable resources; Skills over MCP is conditional on exact-host qualification. [Research evidence](research/capability-registration-evidence.md) distinguishes standards from application responsibilities.

Environment admin APIs live under `/v1/admin/` with current explicitly authorized operator sessions; the separate tenant Agent Administrator facade under `/v1/tenants/{tenant_id}/agent-administration/` admits only tenant-owned resources. Identity/access management has separate platform and tenant routes. All use current scoped permissions, CSRF, idempotency and revision checks. Secret values stay in protected stores. Probe authorization precedes secret resolution and binds definition, destination, credential generation, tenant and environment. Reviewed commit/configuration digests plus ordered desired generations prevent delayed CI from overwriting newer intent. Current denials fence loaded contexts, calls and result acceptance and survive rollback. No additional registry service, database or agent framework is introduced.

#### Administrator Skills, tools and connections

The [interactive design preview — excluded source artifact](../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) demonstrates the layout with synthetic data. [Administrator capabilities and connections](behavior/administration-and-connections.md) defines the four UI areas: Skills; MCP servers/tools; Connections; Activity/reviews. All catalogued items remain visible, including disabled, pending, unavailable and revoked entries. Unknown provider inventory is explicitly incomplete. Details expose reviewed schemas, risk, resources, roles and dependencies; descriptions are inert content.

Environment administrators can immediately disable individual Skills, servers and tools, or re-enable unchanged approved capabilities after current checks. A durable stable-ID availability record narrows signed permissions and survives upgrade/restore. Expected-generation checks reject stale enable; parent disables, emergency denials, missing roles and invalid connections remain blockers. Already dispatched writes reconcile; re-enable never resurrects invalid continuations.

Connection onboarding supports only the admitted service profile's methods: browser OAuth/Entra redirect where supported, write-only API key/token, protected SSH key with verified hosts, provider-native app/workload identity, or explicit anonymous public reads. Kubernetes Secrets hold credentials; PostgreSQL holds identity/connection metadata, references, generations and status. Staged credential promotion, wrong-account verification, single-use OAuth state and quiescent renewal takeover protect races. Skills declare dependencies and have no login credentials. Hosted Skill/MCP submissions stay private through automated validation/build/test and self-service activation. Curated first-party product changes retain maintainer review.

### Project isolation and human federation

[Tenants and projects](behavior/tenancy-and-projects.md) adds application-owned project boundaries beneath tenants. Tenant governance, flat group ownership and explicit scoped role assignments are distinct from project-content access. C-02 provisions project execution namespaces; C-20 admits task resources only after readiness. Project-owned immutable agent revisions use scoped tools, state and credential usage bindings. OpenAI Agents SDK remains the trusted coordinator, with Temporal progression and PostgreSQL/protected artifact authority.

[Human access](behavior/human-access-and-federation.md) supports multiple tested OIDC connections with code/S256 PKCE, exact issuer/subject identity, connection-specific callbacks and current local revocation. Corporate users independently authenticate the application and Nebius through their IdP; direct Nebius-native third-party login is not qualified. [Observation history](behavior/agent-execution-and-skills.md#governed-observation-history) exposes bounded committed evidence with snapshot cursors and current authorization. These changes implement the approved design/contracts only. W-01–W-08 remain not-started and live gates not-run.

## 3. Hosted execution

[Cloud workspaces](behavior/cloud-workspaces-and-automation.md#workspace-and-execution-model)
add durable user state above these execution resources. `CloudWorkspace` and
`cloud_workspace_id` are distinct from the existing sandbox `WorkspaceIdentity`
and `workspace_id`. Persist verified manifests/checkpoints; reconstruct fresh
C-21/C-33 epochs after loss. Do not restore process memory, open shells or secrets.

Agent definitions are versioned project configurations on AEP's managed runtime,
not uploaded agent applications or containers. They select instructions, a model,
extensions, output expectations and bounded resource/budget profiles. The
[platform template catalog](agent-templates.json) separates the general
managed agent from the optional support bundle.

C-20 admits a dedicated root C-21 runtime Pod for each Run epoch. Concurrent
children and independent reviewers/verifiers have separate runtime Pods and leases.
C-33 remains a separate executable workspace; uploaded scripts/hooks and repository
code never run in trusted C-21. Durable state remains outside Pods. Waiting Pods
can be released after checkpointing, quiescence and fencing; resumption reauthorizes
and admits a successor. Model inference stays at the selected remote provider.

<a id="diagram-11"></a>

```mermaid
flowchart LR
  UI["Tenant / Project / Agent / Run"] --> API["AEP API and admission"]
  SUPPORT["support agent / optional Case"] --> API
  API --> STATE["Temporal / PostgreSQL / artifacts"]
  API --> CTRL["C-20 runtime controller"]
  CTRL --> RUN["Dedicated C-21 runtime Pod"]
  RUN --> MODEL["Model gateway / selected provider + model"]
  RUN --> TOOLS["Governed tools / MCP"]
  RUN --> WORK["Separate C-33 executable workspace"]
```

[Runtime and selection](behavior/platform-and-agents.md#hosted-runtime-and-execution-isolation)
provide the exact ownership contract. The 10,000-agent target remains unmeasured;
[capacity planning](provider-profiles/nebius-capacity-planning.md#aep-dedicated-runtime-amendment--edition-130)
replaces the pooled-runtime assumption with explicit Pod accounting.

## 4. Providers and models

### Prompt-prefix caching

Use the [prompt-caching contract](behavior/prompt-prefix-caching.md) for
provider-aware automatic caching, applicable user options/defaults, immutable
model/option pins, exact native serialization and usage accounting. Current
authorization, trust channels and context limits take precedence over hits.
The common schema/API references are materialized in edition 1.39; PC-01–PC-12,
Q-PROMPT-CACHE and I-21 require exact implementation/provider/browser evidence.
Native Anthropic/Gemini routes remain conditional; no universal caching switch,
provider session, explicit cache-resource service or Redis transcript cache is added.

### Provider and model administration

Use **Models** to choose project-owned connections or explicitly granted tenant
connections, then select qualified model configurations. The platform supports
OpenAI and Token Factory through the selected Responses adapters; other adapters
retain their exact qualification gates. There is no mandatory platform-wide model,
provider-side project, dedicated endpoint or credential owner.

Resolve each execution binding **explicit binding override → configured agent
selection → purpose-specific project default → eligible parent inheritance for
non-root bindings only**. An invalid explicit choice fails admission. Parent,
ordinary helper, specialist, reviewer and verifier models may differ. Pin each
effective model, settings, provider, region, configuration, connection/grant and
credential evidence in the Run snapshot; show the actual choice during execution.
Default edits affect new Runs; revocation fences new calls. Embedding and memory
profiles remain separate. The [independent-binding contract](behavior/builtin-specialist-agents.md#independent-model-bindings)
supersedes cross-agent equality. Edition 1.41 materializes the common binding
collection and references; provider/runtime dispatch qualification remains open.

The [model administration contract](behavior/model-provider-administration.md)
retains credential staging, verification, activation and rotation ownership.
[Platform model grants](behavior/platform-and-agents.md#model-connections-grants-and-selection)
define tenant-owned custody and project usage without copying keys or granting
project content. Project and tenant/provider aggregate budgets all apply.

### Token Factory connectivity

Token Factory is an available inference provider, independent of the Kubernetes
provider hosting AEP. Serverless connections use exact model IDs; dedicated
connections use a separate registered routing key and regional endpoint. AEP Pods
run the agent runtime and call inference remotely; they do not serve the model.

An optional deployment example may use separate DEV/PROD Token Factory projects
and dedicated endpoints. Such bindings, service identities, region and model are
operator choices verified before activation, not reusable product requirements or
claims that resources exist. A model listing is not proof of identity ownership,
API feature compatibility, quota, quality or retention.

GLM-5 is an illustrative selection, not a default. Its serverless deprecation and
the supported routing model are documented in the
[dated research](research/aep-platform-2026-11-07.md). The Models UI shows
availability, access, deprecation and qualification blockers without silent
substitution. Provider keys remain in gateway-only Secret custody and never enter
agent Pods, uploaded code, prompts, logs or ordinary configuration.

## 5. Tools and extensions

Tools owns self-service MCP, skills, hooks and bundles, and exposes Agents as a
discovery view over the existing agent catalog; Models owns inference.
The [workspace tools interface](behavior/workspace-tools-and-sandboxes.md)
composes project installation, account connection, workspace selection and agent
assignment. Effective optional capabilities intersect workspace, attachment and
agent selections; mandatory tenant foundations remain enforced. Agent creation
shows purpose/instructions, eligible model and supported reasoning effort, tools,
source scope, finite limits and automatic execution-environment requirements.
A sandbox is required for admitted code; users cannot disable isolation while
retaining code execution. Installation never grants credentials or target
authority. Imported executable content stays in isolated workloads and updates
are adopted through the existing checkpoint/revocation protocol.

The support agent subsystem covers code, training, inference, GPUs,
networking, storage, Kubernetes and Slurm; AEP also hosts general agents. [Runs](behavior/distributed-agent-runs.md)
provide case-linked and standalone project entry points. A Run owns frozen assignments,
dependencies, budgets and cancellation; groups contain at most 100 tasks. Temporal/controller
scheduling owns remote dispatch; OpenAI Agents SDK owns each bounded agent runtime.

The required qualification target is 10,000 concurrently active mixed-workload agents.
Code workspaces have separate measured capacity. Private repositories and task-local worktrees
isolate writers; independently verified results pass combined checks before a fenced integration
owner advances an exact expected head. Multi-repository partial completion is explicit.

[Hosted extensions](behavior/hosted-extensions.md) combine platform controls,
mandatory tenant foundations and project additions. Install tools is a project permission;
installation does not grant credentials or effect authority. Upload/validate/build/test/activate
uses private artifacts and database receipts. Executable skills/hooks run outside coordinators;
tenant updates apply at checkpoints and revocation fences dispatch immediately. No human
installation queue or mandatory Git review is introduced. New schemas, routes, permissions,
protocols and acceptance gates are [indexed here](README.md).

### Built-in specialists and helper agents

[Decision Advisor, Troubleshooter and Judge](behavior/builtin-specialist-agents.md)
are optional versioned core templates. Users configure a provider/model and
supported settings, then run them directly or assign them as workspace-bound
helpers. Installation supplies overridable defaults, not shared credentials or
automatic execution. Dedicated typed scorers are optional; suitable reasoning
models support decision analysis when a provider has no dedicated scorer.

Cynefin guides investigation strategy, RPD suggests falsifiable hypotheses and
bounded rationality sets stopping limits. A bounded ReAct loop supports dynamic
troubleshooting; Reflexion is optional and branching search remains deferred.
Judge results are rubric-based evidence with abstention, never action authority
or a replacement for independent verification. Diagnostics/proposed repairs are
the default; applying repairs needs applicable explicit task authority. Existing
child admission, narrowed context, per-binding model pins and aggregate budgets
remain in force. SA-01–SA-12 and Q-SPECIALIST-AGENTS are not-run.

### Git repositories, builds, and artifact publication

AEP agents use installed skills to work with public/private Git repositories,
build images and Helm charts inside AEP, and request authorized publication to
public/private destinations. The [native delivery contract](behavior/git-repositories-and-artifact-registries.md)
defines one path: agent → skill → isolated repository workspace → build/test →
existing effects owner → verified artifact. Agents in GitHub Actions are entirely
outside the AEP design and roadmap.

Typed connections distinguish Git HTTPS/SSH, provider APIs, OCI registries, classic
Helm repositories, MCP and model providers. Credentials remain with trusted owners;
neither skill installation nor connection success grants write or disclosure rights.
Git hosting APIs and registry authentication are qualified separately. Existing
publish-image, publish-helm and publish-release skills need hosted tool/dependency
adaptations; their desktop scripts are not claimed compatible unchanged.

Protected customer builds may consume authorized private source and staged inputs.
Public AEP product builds retain their separate restrictions. BuildKit OCI export
and Helm packaging run only under qualified isolation and finite resource profiles.
I-13 blocks image-build activation until the exact restricted gVisor composition
works; no privileged or external-execution fallback. Publication binds final source,
verified bytes, destination/version/visibility and existing action authority, with
server-enforced conflict protection and per-artifact partial/unknown reconciliation.
The [research](research/git-and-registry-integrations-2026-11-09.md),
[native catalog](native-integrations.json), GRA-01–GRA-16 and existing
W-01–W-08 delivery owners define evidence; runtime remains not-run.

### Integrations, identity and effects

<a id="diagram-8"></a>

```mermaid
sequenceDiagram
  participant W as Trusted SDK coordinator C-21
  participant M as Governed tool service
  participant P as Policy / task authority
  participant B as Credential broker
  participant V as Source API or vendor MCP
  W->>M: Audience-bound task capability and typed request
  M->>P: Check principal, task epoch, scope, revocation
  P-->>M: Narrow authorization or deny
  M->>B: Resolve configured upstream identity
  B-->>M: Scoped upstream credential binding
  M->>V: Authorized read request
  V-->>M: Source result / receipt
  M-->>W: Filtered, bounded, cited result
```

C-33 is a separate execution workspace behind the C-20 controller. It receives
only admitted filesystem/shell operations and has no model/MCP capability or
coordinator credential. The C-21 caller above never executes repository code or
local shell; trusted tool access and isolated execution retain separate routes.

Use vendor-maintained MCP for qualified live reads, while scoped acquisition adapters retain responsibility for complete inventory, ACLs, changes and deletion. Tool search is not a complete corpus inventory. Agent-facing Jira and Confluence reads and writes use qualified MCP behind the existing effects gateway; API acquisition/ACL synchronization retains the same service identity. Unsupported MCP operations stay disabled.

| Integration | Selected identity and scope |
| --- | --- |
| Slack intake/notifier | Dedicated installed app; original-byte request verification; separate bot delivery authority. |
| Slack live MCP | Qualified delegated profile only where vendor consent and app eligibility permit it; never assumed equivalent to the bot. |
| Rovo reads | service-principal-placeholder, shared with Jira/Confluence writes; qualified provider-specific API token or browser OAuth, current source rights and read-only route. |
| Jira and Confluence writes | Same Atlassian principal; qualified MCP effects adapter, exact intent/arguments, audience, current state and Confluence version checks. |
| GitHub reads | Pinned vendor stdio MCP in a trusted integration workload with a GitHub App identity outside code Pods. |
| GitHub mutations | Separate writer/merge gateway with exact candidate and repository-rule enforcement. |
| Grafana / native telemetry sources | Official Grafana MCP is the default route for enabled authorized Grafana sources; direct VictoriaMetrics and qualified vendor MCP remain registered alternatives. Export credentials grant no query authority. |
| Tavily public research | Administrator-configured Tavily API key for the intended account/team and billing context at the trusted MCP gateway; no separate service account; Search/Extract/Map/Crawl are billable passive reads, Research is a separately preauthorized active read. |
| Site execution | Authenticated site identity, registered command template, target allowlist, epoch and deadline. |
| Token Factory inference | Qualified project-selected serverless or dedicated routes, separate DEV/PROD connections and gateway credential custody; see [Token Factory connectivity](#token-factory-connectivity). |

An acquisition service’s broad read access does not prove the requester or output audience may see the result. Record the actual provider identity or key-owning account/team per service/environment, including one Atlassian principal for both products; purpose-scoped credentials may share an identity without sharing custody across projects. Native app/bot/workload exceptions and no silent identity substitution are explicit in the [identity register contract](behavior/administration-and-connections.md#identity-inventory-and-authority).

Governed adapters validate tool discovery against approved schemas and method allowlists. Hosted catalog drift blocks the affected route until requalified. Cancellation, token expiry, refresh ambiguity and source permission uncertainty have explicit fail-closed behavior.

Code publication and remediation use the same effect protocol. Review binds exact base, head, patch and integration candidate. Branch movement invalidates stale approval. Autonomous merge stays disabled unless the repository provides server-enforced protection/queue semantics matching the verified candidate; the gateway never bypasses rules.

#### Public-web research

[Public-web research](behavior/public-web-research.md) defines relevant authorized local evidence first, internal sources only when needed, vendor documentation MCP priority, then Tavily for material public-source gaps. Search discovers sources, Extract reads known URLs, Map discovers site structure, Crawl reads bounded related pages, and Research supplies substantial generated synthesis with explicit mini/pro selection. No built-in/provider-hosted web fallback or mandatory five-tool sequence is introduced.

C-24 mediates the remote MCP using the selected protected API-key or service-owned-user OAuth connection and typed PublicWebPolicy. The knowledge-researcher role may select public-web and public-web-research; knowledge-only tasks remain valid without either. Research uses existing policy-issued single-use grants, effects/receipts and root budgets, with one initial job per scope, conservative qualified reservations and no resubmission after ambiguous dispatch. Current MCP exposes no Research polling/cancel or hard internal-work controls. Cancellation fences AEP authority without claiming upstream termination or a refund. Reports require original-source verification; no automatic memory promotion follows.

The [official evidence](research/public-web-evidence.md), PW-01–PW-16 acceptance scenarios and separate Q-PUBLIC-WEB/Q-PUBLIC-WEB-RESEARCH gates distinguish design from deployment qualification. Deliver Search/Extract, then Map/Crawl, then Research through existing implementation packages. All new runtime gates remain not-run.

<a id="6-support-agent-subsystem"></a>

## 6. AI Support Agent subsystem

**ASA** is the first-party support domain with its own backend API. It owns
Case/ticket semantics, investigation decisions and resolution communication. The following
case workflows apply within this subsystem; general AEP Runs have their own
objective/result contract and no fabricated support case. Code and infrastructure
changes retain deterministic authorization and independent verification.

### End-to-end workflows

#### Case lifecycle

<a id="diagram-2"></a>

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> REJECTED: Invalid or unauthorized
  RECEIVED --> NEEDS_INFO: Required fields absent
  RECEIVED --> INVESTIGATING: Authorized investigation admitted by AEP
  NEEDS_INFO --> INVESTIGATING: Authorized investigation admitted by AEP
  INVESTIGATING --> NEEDS_INFO: Clarification required
  INVESTIGATING --> ACTION_PROPOSED: Evidence supports action
  INVESTIGATING --> VERIFYING: Evidence-only answer or diagnosis ready
  ACTION_PROPOSED --> WAITING_APPROVAL: Policy requires decision
  ACTION_PROPOSED --> EXECUTING: Valid bounded policy grant
  WAITING_APPROVAL --> EXECUTING: Fresh approval and preconditions
  WAITING_APPROVAL --> BLOCKED: Denied or expired
  EXECUTING --> VERIFYING
  VERIFYING --> RESOLVED: Acceptance criteria pass
  VERIFYING --> INVESTIGATING: More evidence within budget
  VERIFYING --> BLOCKED: Failed action or unsafe continuation
  INVESTIGATING --> UNRESOLVED: Evidence or budget exhausted
  ACTION_PROPOSED --> BLOCKED: Outside authority
  INVESTIGATING --> CANCELING: Authorized cancel
  EXECUTING --> CANCELING: Authorized cancel
  WAITING_APPROVAL --> CANCELING: Authorized cancel
  CANCELING --> CANCELED: Cleanup and effects reconciled
  CANCELING --> BLOCKED: Reconciliation required
  RESOLVED --> [*]
  UNRESOLVED --> [*]
  BLOCKED --> [*]
  CANCELED --> [*]
  REJECTED --> [*]
```

The state diagram represents business phase, not automatic agent allocation.
An ordinary message cannot start investigation or enlarge authority. A Case may
remain usable without a Run; the existing investigation receipt distinguishes
no request from pending admission with an unknown Run binding. Its nullable
current Run reference preserves separate historical Runs, with at most one
nonquiescent investigation per ticket. `execution_health` describes CaseWorkflow;
execution authorization/steering are null before admitted work and delivery is
`not_requested` before a notification intent. A failed worker cannot silently
resolve or cancel a ticket, and Run completion alone is not verified resolution.

An explicit reopen admits exactly one successor to a safely sealed generation;
it never unseals the old command stream. The [reopening contract](behavior/workflows-and-effects.md#explicit-reopening-across-generations)
binds predecessor checks, atomic admission/start/receipt, fresh human authority,
unchanged case aggregate accounting and historical effect/delivery fencing.
Case identity and objective remain stable; current rights are checked again.
Reopening cannot bypass unresolved effects or recovery. It admits no Run and
needs no execution budget merely to reopen; later investigation still draws
from unchanged cumulative spent, held and unknown Case allowances.

#### Intake and durable delivery

<a id="diagram-3"></a>

```mermaid
sequenceDiagram
  actor U as Slack user
  participant G as ASA ingress/API
  participant P as Application PostgreSQL
  participant R as Outbox relay
  participant T as CaseWorkflow / Temporal
  participant A as AEP API and Run owner
  participant J as Jira writer
  participant C as agent worker
  participant N as Notification Activity
  U->>G: Signed mention or DM event
  G->>P: Commit ticket, inbox, command/receipt, binding and start outbox
  G-->>U: Slack delivery acknowledgment
  R->>T: Start registered generation / signal command watermark
  T->>P: Activity loads ordered durable commands
  T->>J: Create or reconcile one linked issue
  J->>P: Save external issue receipt
  opt Later investigation is needed and currently authorized
  T->>P: Persist investigate intent, exclusive slot and outbox
  R->>A: Scoped workload API request with original command identity
  A->>P: Deduplicate; atomically admit Run, pins, reservations and start intent
  A-->>R: 201 Run resource, possibly queued
  R->>P: Bind returned Run by expected generation and intent
  A->>C: Admitted Run controller dispatches scoped task
  C->>C: Investigate with approved tools
  C->>A: Report authenticated task result
  A->>P: Validate and commit result plus command
  P->>R: Durable result wakeup intent
  R->>T: Signal command watermark
  T->>P: Activity loads and validates result reference
  end
  T->>P: Commit projection, event and notification intent
  P->>R: Notification start intent
  R->>T: Start independent delivery workflow
  T->>N: Schedule delivery Activity
  N-->>U: Authorized, redacted thread update
  Note over T,C: Action authorization and independent verification precede closure
```

The ingress verifies identity/signature, resolves installation and source scope, and commits the inbox/command/receipt/outbox before acknowledging. Retries with the same semantic identity and bytes return the same receipt; different bytes conflict. The relay starts or signals the registered workflow. Signals are wakeups, not the durable command transport. The workflow drains committed commands in order and records applied, rejected or expired outcomes.

Jira creation has its own immutable intent and correlation. An uncertain create is reconciled before retry; absence of a response does not mean absence of an issue. Notifications run as independently started top-level workflows, so case closure cannot discard required final delivery. A notifier rechecks audience access and installation validity for every send.

#### Investigation and delegation

When ASA admits an investigation, bounded routing distinguishes diagnostic,
knowledge and proven code-repair workloads through RoutingResult. This is not a
prerequisite to persisting a ticket. Documentation investigations use the
existing knowledge-researcher role and TaskResult without inventing a diagnostic
incident. Direct repair requires a current proven-failure and frozen-acceptance
basis; diagnosis retains the domain-specific DiagnosticTaskResult.

Troubleshooting follows the [method and routing contract](behavior/troubleshooting-method.md): characterize the user-visible problem, classify domain and target kind separately, localize the critical path, test falsifiable hypotheses, assess technology fit, and verify outcomes independently. Ambiguous slowness starts with general troubleshooting; a scoped network, compute, storage or GPU question routes directly to that specialist. A network specialist can diagnose code-level pool/serialization waits as well as infrastructure paths. A domain label is an initial scope, not a root-cause verdict.

The [role catalog](support-agent-skills/catalog.json) contains the sole domain-to-role binding and signed role mission/scope. At spawn, the launcher combines that profile with the exact context, skills, evidence, capability limits and result schema, recording the rendered instruction digest. The bundle adds focused general, compute, storage, network and GPU-performance skills around one causal method. See [research and videos](research/troubleshooting-evidence.md) for the rationale and source limits.

Diagnostic narrowing is logically nested; agent execution stays at depth one. Roots may request bounded children; leaves return evidence-preserving referrals for the root to admit as siblings. There is no recursive specialist chain or budget reset. Technology-specific recommendations require actual version/workload applicability and controlled comparison. Profiling and benchmarks use registered action admission; mitigation, supported cause and verified resolution remain distinct.

<a id="diagram-4"></a>

```mermaid
sequenceDiagram
  participant P as Parent task
  participant G as Agent control facade
  participant D as Domain database
  participant T as Case workflow
  participant C as Controller
  participant S as Child SDK session
  P->>G: Propose bounded child with stable ID
  G->>D: Validate and commit proposal plus outbox
  D-->>G: Commit confirmed
  G-->>P: Proposal receipt
  P->>C: Yield with pending receipt observations
  C->>D: Construct and commit waiting_children checkpoint
  D->>T: Ordered command wakeup
  T->>D: Admit child and reserve root budget
  T->>C: ensure_agent_task(child task, epoch, role)
  C->>S: Lease SDK session and optional admitted workspace
  S->>G: Report authenticated child result
  G->>D: Validate and commit result plus command
  D->>T: Durable child-result command
  T->>C: One admitted parent continuation input
  C->>P: Continue with authorized child result
```

Temporal admits a task and reserves shared resources. C-20 grants one coordinator instance/incarnation an exclusive task-epoch lease. C-21 starts Agent for investigation or SandboxAgent for admitted workspace roles through Runner.run_streamed. C-20 creates a credential-free C-33 workspace only when required, and supplies its bound live session adapter. The trusted compiler includes the exact signed role and SDK capability instruction/tool closure. Task/lease/epoch/recovery bindings protect every gateway call; workspace identity additionally fences local operations.

A child proposal contains one bounded question, success criteria, evidence references, denied scope and requested budget. Admission narrows the parent grant. Application depth is one, maximum concurrent children is three, and maximum total children is six per root, with one aggregate budget ledger. A repeated delegation ID cannot allocate extra children.

Result ingress validates identity, schema, objective revision and execution epoch, then commits result, command and outbox together. Findings remain untrusted until verification. Parent completion accounts for all descendants and their cleanup.

#### Approval, effects and cancellation

An action proposal binds target, parameters, preconditions, policy, immutable candidate and acceptance criteria. Approval consumes no authority until the effect gateway admits the exact action.

The public action listing and `GET /v1/actions/{id}` expose the exact proposal, approval ID, parameters, digest, version and expiry for the approval UI. An immutable preview supplies resolved targets, preconditions, acceptance criteria, applicable review/experiment details and impact; its digest is covered by the proposal. A separate public outcome distinguishes external execution, reconciliation, cleanup and independent verification. Approve/deny payloads are constrained to their matching route. Slack approval requests use ordinary text links to the authenticated Web preview; opening a link never approves.

Task proposals use the task-bound ActionProposal. Routine Jira lifecycle, notification delivery and configuration-review publication use ServiceEffectIntent, constructed from admitted domain records by the trusted effects owner. They share the effect ledger and reconciliation rules; a service intent cannot execute investigation or remediation and the runner cannot submit one.

The gateway locks the deployment/case fence, task authority (or the admitted service-owner row), action, grant and budget records in canonical order. After acquiring locks, it evaluates a fresh database clock and current permissions, expiry, cancellation and recovery generation. It consumes the grant and records `submitted` with the reservation in one transaction. Network dispatch follows commit.

Explicit `POST /v1/cases/{id}/steer` commits a typed replacement objective and fences the old objective’s task/effect authority atomically. `Case.steering` and `steering_changed` preserve pending/blocked/applied/canceled progress and the command reference across reloads or lost POST responses. Ordinary messages provide information; they cannot silently steer. Temporal reconciles old work before advancing the objective revision, retaining the original case budget.

Cancellation that commits first prevents admission. Admission that commits first is reported as in flight and must be reconciled. An unknown remote outcome retains its effect identity and reservation. Neither a retry nor a recovery workflow may manufacture a new action ID to repeat it.

#### Retrieval and publication

<a id="diagram-7"></a>

```mermaid
flowchart TB
  E[Authenticated event or scheduled scan] --> I[Commit owner-local inbox and outbox]
  I --> T[Temporal work item]
  T --> F[Fetch and capture source revision]
  F --> D[Stage chunks, proposed facts and embeddings]
  D --> L[Lock authorization and source guards]
  L --> V[Check current revisions and denial epochs]
  V --> P[Publish owner-local eligible revision and outbox]
  P --> R[Reconcile coverage and invalidate caches]
```

Source capture and memory derivation stage immutable inputs, record complete lineage, and publish through guarded local domain transactions. Foreign evidence uses authenticated immutable references, outboxes/inboxes and reconciliation, with no cross-database locks or atomic commit. Publication, denial and curation acquire scope, source-object and derivative guards before the final tenant visibility guard, using the strongest scope-lock mode from the outset. A stale derivative cannot become visible after deletion, correction or permission change.

#### Recovery and upgrades

Recovery first freezes new authority and fences old writers. A restored local epoch cannot invalidate a surviving pre-disaster process; establish a new recovery generation through independently protected authority and enforce it at every gateway and Site Connector.

Restore application and Temporal databases through their separate owners. Reconcile cases where either store is ahead, using immutable receipts and authoritative remote state. Replay denial records before retrieval. Missing journal coverage or keys keeps affected scopes quarantined.

Worker upgrades retain exact pinned builds through finite workflow closure and verified drainage. Same-build Continue-As-New bounds history. Cross-version Continue-As-New is disabled in the baseline because the documented facility remains a preview profile requiring separate qualification.

## 7. Operations, security and deployment

### Deployment, releases and recovery

#### Packaging and ownership

Publish immutable product images, Python distributions, OCI charts, skills and a signed release manifest. Build public artifacts without customer configuration or credentials. Compile private settings into a separately signed configuration bundle. Verify both identities and their compatibility before installation.

The [packaging catalog](packaging.json) maps component image/chart artifacts, workloads, release instances and runtime contracts. Its separate first-party chart IDs are predecessor implementation awaiting the coordinated W-01 amendment. The selected [product installation](behavior/product-installation.md) uses one public `aep` chart, retaining existing image/workload permission boundaries, independently owned upstream releases and closed remote-connector/finite-operation profiles. No new agent/fleet operator is introduced. Earlier component tests do not prove the combined chart.

First releases support Linux amd64. Public first-party images/charts/evidence allow anonymous downloads and authenticated scoped publication. Image and chart locations remain independently configurable; the publication target is a capability-qualified OCI destination chosen by the release operator, with `<public-prefix>/images` and `<public-prefix>/charts`. Anonymous access is a required property supplied by the project owner; actual clean-client qualification remains not-run. Protected-key detached signatures use independently trusted public keys. Direct upstream downloads are the default; approved mirrors preserve bytes/digests. Exact pins belong only to the signed release manifest; application settings cannot override them.

Native Helm or Flux exclusively owns delivery of a release; the bundled finite product lifecycle runner preserves validation, I-00–I-10 ordering, observed receipts and guarded activation. Under Flux it observes rather than applying competing Helm changes. The [deployment catalog](deployment.json) and [compiled plan schema](schemas/deployment-plan.schema.json) require coordinated materialization of this selected successor. [Installation and upgrades](behavior/installation-and-upgrades.md) retains upgrade, retirement and recovery postconditions. Customer private Git holds desired configuration and separate protected inventory; independent original-lineage and recovery evidence remain mandatory. Nebius MK8s/Flux infrastructure bootstrap is external, Soperator is excluded, and the cxcli adapter follows the existing 190-slice program.

#### Node groups and workload placement

Keep the selected `core-services` and `task-runners` pools and admitted placement
controls. C-20 runs as a shared service; controller-created trusted C-21 Pods run
on the core pool within project execution namespaces. C-33 executable workspaces
run only on the isolated task pool. Namespace placement never replaces service
identity, network policy, resource reservations or qualified sandbox isolation.

Dedicated root/child/duty Pods replace pooled coordinator replicas. Memory
requests equal finite approved limits under the existing protected profile.
[Current capacity arithmetic](provider-profiles/nebius-capacity-planning.md#aep-dedicated-runtime-amendment--edition-130)
recalculates illustrative twelve-root demand and identifies the measurement gates.
Historical node counts and per-replica session limits are not deployment sizing.
No new resources or quota changes are authorized or created by this package.

The [operating contract](behavior/operations-ha-and-recovery.md#node-groups-and-workload-placement)
owns trusted templates, identities, selectors, taints/tolerations and placement
qualification. Actual normal/N−1/rollout fit, Pod/IP density and failure recovery
must be tested before selecting a deployment envelope.

#### Installation and activation

The packaging contract defines the ordered phases: validate prerequisites and signatures; establish namespaces/identities; install or bind owned operators; establish data services and backups; initialize application/Temporal schemas; bootstrap namespaces and typed attributes; install control-plane services; load approved source/model/policy/skill bindings; run synthetic readiness; activate permitted workflows; enable qualified effects and cache classes.

InstallationSettings explicitly selects operator install/reuse ownership and optional workloads; self-hosted telemetry requires its complete release bundle. Remote telemetry outage is reported as degraded and does not block ordinary case work; required configuration and release/profile qualification still apply. ReleaseUpgradeEdge names exact allowed predecessors, data transitions, retained-build compatibility and rollback policy. An empty edge list permits fresh installation only.

A lease loss stops activation. A replacement installer proves prior controlled jobs are stopped or fenced before resuming. Migration checksums and receipts distinguish applied from uncertain work. No replica runs its own schema migration on startup.

#### Database and worker lifecycle

The shared domain PostgreSQL cluster and Temporal PostgreSQL have separate capacity, identities, schema ownership, backups and recovery timelines. Inside the domain cluster, application_db, knowledge_db and memory_db have separate credentials/pools/migration ledgers but share WAL, I/O, maintenance, failure and physical PITR. The required synchronous profile trades write availability for acknowledged-critical-record durability. Operator settings, storage behavior, primary fencing and partition behavior must pass actual fault tests.

Each retained worker build remains compatible with shared application schemas, APIs, configuration and codec keys. If that cannot be established, drain before cutover; do not add hidden compatibility shims. Same-build Continue-As-New bounds history. A new deployment version routes new work but does not move existing pinned runs.

Upgrade server/persistence schemas in the supported order. Database/schema downgrade is not implied by image rollback. Preserve exact old artifacts and decrypt keys through the recovery horizon. Uninstall preserves durable stores, backups and recovery keys unless an independently authorized destructive lifecycle explicitly removes them.

#### Recovery contract

Restore begins with frozen starts/effects and proven old-writer fencing. Recover the separate databases, object versions, release/configuration artifacts, keys and denial journal. Establish a new external recovery generation. Reconcile effects and budgets against remote receipts before granting future authority. Missing evidence remains visible as quarantine or reconciliation-required status.

Reset and forced workflow replacement are exceptional recovery operations. They rewind workflow decisions without undoing external writes. A different business path starts an explicit new generation with inherited immutable effect/budget links, not a duplicate execution under fresh identities.

### Security, observability and capacity

#### Observability architecture

The [observability contract](behavior/observability.md) owns collection, export, query compatibility, dashboards, retention, failure behavior and optional storage. Upstream OpenTelemetry SDKs and Collectors collect product metrics, logs and traces; OTLP/HTTP binary Protobuf over TLS is the default. Independently configured remote endpoints are required in the default external mode. Endpoint failure degrades telemetry and never installs a backend or blocks ordinary case work; audit and protected evidence durability remain separate requirements.

The [portable baseline](behavior/provider-neutral-platform.md) uses the existing OSS telemetry bundle or a qualified external backend. The optional Nebius deployment profile prefers managed storage and externally operated Grafana only in that profile. Dataset-specific retention, least-privilege reads, trace support and production readiness remain exact-profile qualification inputs. No backend is silently substituted.

An explicit `self_hosted` selection adds the qualified production HA VictoriaMetrics/Loki/Tempo/Kafka/Grafana bundle, including separate Grafana PostgreSQL metadata and supplied HA object storage. Grafana queries configured data sources; provisioning it does not imply storage installation. The [catalog](observability.json) specifies all component coverage and eleven dashboards, with [runbooks](behavior/observability-runbooks.md) and [research](research/observability-evidence.md). Exact backend mappings, release pins, capacity and runtime gates remain unqualified.

Troubleshooting follows Agent → trusted integration gateway → qualified Grafana/vendor MCP → authorized target source. It uses a separate read identity and source/query limits. Deployment jobs provision only explicitly owned Grafana resources with a separate credential. The exact Grafana/plugin composition must also prove that reusable credentials do not persist in its metadata database or backups; a noncompliant profile remains disabled and unqualified ([custody qualification](behavior/observability.md#five-boundary-custody)). No agent topology, model selection, Temporal workflow or effect authority changes.

Target telemetry access intersects upstream rights, configured connection scope, current requester/case entitlement, task authority and output-audience rights. Existing collected telemetry does not require a target kubeconfig or Kubernetes administrator access. Reauthorize each bounded query and evidence reuse; dashboard visibility never grants data access. Resolve Nebius read-role inconsistencies, enforceable project/resource isolation, actual query/scan limits, trace retention and preview/support commitments before activation. Failed qualification leaves the affected capability disabled, without editor escalation, credential substitution or automatic backend fallback.

#### Security invariants

[Nebius workload identity](behavior/nebius-workload-identity.md) owns
SDK-based external OIDC trust, native VM identity and independent IAM authorization.
It applies to trusted executors; no cloud identity is mounted into task sandboxes.

The security contract applies least privilege at actual process, network and API boundaries. Prompts and role labels are not security controls. Task Pods have restricted templates, bounded resources, no general service credentials, scoped egress and no host mounts. Required runtime isolation must be supplied and qualified by the platform.

Temporal mTLS identities map through an explicitly configured ClaimMapper/Authorizer to allowed API/namespace operations. Its default permissive or coarse JWT writer authorization is not acceptable. The selected `aep-temporal-server` assembly registers the required mapper/authorizer while retaining the upstream engine/chart; unknown RPCs, unmapped certificates and wrong namespaces fail closed. Relay, workers, observers, release operators and recovery operators have distinct authority. Temporal access never substitutes for an application effect grant.

All source authorization occurs before model exposure and again at publication/delivery. Parameterized domain queries, non-owner RLS roles, source entitlements and audience lineage work together. Public build pipelines cannot consume private configuration or execute contributor code with release authority.

#### Cache behavior

<a id="diagram-9"></a>

```mermaid
flowchart TD
  Request[Authenticated request and deterministic query plan] --> Meta[Domain primary scope and generation metadata]
  Meta --> Lookup[Bounded Redis candidate lookup]
  Lookup -->|Eligible hit| Candidates[Ordered candidate IDs and provenance]
  Lookup -->|Miss or bypass| Emb[Exact query embedding cache if eligible]
  Emb --> Search[Authorized exact, lexical and vector queries]
  Search --> Graph[Bounded graph expansion and fusion]
  Graph --> Candidates
  Candidates --> Check[Fresh domain and external-authority revision checks]
  Check --> Materialize[Eligible content and context assembly]
  Materialize --> Response[Evidence response with coverage and freshness]
  Graph -. opportunistic fill .-> Fill[Bounded disposable fill queue]
  Fill -. versioned value with original expiry .-> Lookup
```

A cache key includes owning domain, deployment/recovery generation, tenant, class, authorization scope, input/profile identity, content/publication revisions and temporal eligibility. Values retain original age and coverage. Cached candidate IDs are reauthorized and materialized from the primary; final answers and authority decisions are not cached.

One aggregate foreground Redis wait budget covers pool wait, connect/TLS, socket and nested cache operations. Baseline cap is 15 ms; bounded uncached work follows a miss or failure. Fill queues, waiters and cold-cache fallback have independent limits. Hard quotas and budgets never depend on Redis counters.

#### Agent resource safety and context engineering

[Agent resource management](behavior/agent-resource-management.md) adds
independent deterministic supervision for dedicated C-21 runtime Pods, optional
C-33 workspaces and their worker nodes. Context/token limits do not bound RAM,
CPU or storage. C-20 admits finite resource envelopes, enforces pressure fences
at dispatch, and owns bounded containment/reconciliation; the model only sees a
small current resource-status projection.

The protected profile reserves memory through requests equal to finite limits,
accounts for all co-located Pods and preserves qualified OS/control/recovery
headroom. Warning permits compliant work and launches; shedding reduces heavy
work; critical or unobservable conditions fence, checkpoint and drain owned
execution. A 100 MiB Pod reserve is only a qualified candidate minimum: allocation
bursts, detection and shutdown can require earlier stopping. Node OS headroom is
separate. Quotas alone cannot protect it.

CPU throttling, cgroup OOM, node eviction, ephemeral storage and persistent-volume
exhaustion have distinct signals and responses. Unknown termination never frees
reservations. Shared-filesystem task homes require actual capacity enforcement;
a PVC size or isolated directory does not prove it. See the [research](research/agent-resource-safety-2026-11-06.md)
and [capacity amendment](provider-profiles/nebius-capacity-planning.md#resource-safety-amendment--edition-127).
RM-01–RM-12 and Q-RESOURCE-SAFETY are not-run; strict resource wire contracts,
platform qualification and application delivery remain implementation work.

#### Operational signals and capacity

Measure admission latency, command age, outbox lag, workflow health, task lease/progress age, cancellation/cleanup latency, unknown effects, reserved usage, source/ACL freshness, retrieval coverage, publication/purge backlog, cache benefit, connection saturation, backup age and recovery status. Use opaque correlation IDs and bounded labels. Protect detailed evidence separately; do not place secrets or customer text in public telemetry.

Capacity profiles reserve connections and worker slots for admission, cancellation, reconciliation and recovery. Retrieval, ingestion, indexing, model calls and diagnostic experiments have separate bounded budgets. Load shedding cannot report a false successful empty result. Readiness reflects essential capability; a Redis outage must not restart the control plane.

Performance and quality targets are proposed acceptance thresholds until measured under a frozen workload. Compare cache-enabled and disabled paths at equal offered load, include misses/failures, and preserve authorization and result quality. Report cost per accepted case, false completion and separate investigation/code-repair quality slices.

### Nebius workload identity

[The workload identity contract](behavior/nebius-workload-identity.md)
selects exact external OIDC-to-Nebius-service-account trust through the Python SDK,
with renewable projected tokens for trusted Kubernetes workloads, including MK8s.
Native Nebius VMs use attached service-account metadata identity. Custom external
issuers require verified provider eligibility or an explicitly operated JWKS mode;
the provider marks federation public preview. Unsupported sources remain disabled.

Authentication, Nebius group/resource permits, application project/task authority
and human SSO remain separate. C-33 receives no cloud credentials; provider-specific
S3, Token Factory, SaaS and telemetry authentication is preserved. Typed private
workload bindings, connection verification and compiler checks connect the flow to
deployment, read/effect executors, publishing and recovery. D-132, WI-01–WI-10 and
Q-WORKLOAD-IDENTITY map to W-01/W-04/W-06/W-08. All eight packages remain
not-started and all live acceptance/compatibility gates remain not-run.

## 8. Delivery and qualification

### Acceptance and qualification

Troubleshooting adds DG-01–DG-18: direct/ambiguous/misleading routing, code versus infrastructure, domain measurement validity, role instruction binding, flat referrals, effectful tests, controlled comparisons, recovery and independent proof. They are specifications in [acceptance.json](acceptance.json), not executed runtime tests. Qualification includes comparison with the prior bundle and a single general investigator; exact quality thresholds are frozen by domain owners before trials.

The [acceptance catalog](acceptance.json) preserves all existing T, R, M, A and P identifiers, assigns stable G identifiers to general scenarios, and adds X scenarios for cross-component gaps, including bound command streams, service model operations and historical memory. OBS-01–OBS-16 cover the external-default telemetry and optional self-hosted contracts. Every entry states the scenario, required evidence, owner and current `not-run` status. The [compatibility register](compatibility.json) defines production gates and required release pins.

#### Evidence levels

| Level | Required evidence |
| --- | --- |
| Design complete | Components, interfaces, ownership, states, errors, failure rules, inputs and acceptance criteria are coherent and traceable. |
| Integration qualified | Exact components pass contract, replay, concurrency, isolation, fault, load and representative quality tests in a declared target. |
| Production enabled | Integration evidence, supported dependencies, actual deployment inputs, recovery drills, operations ownership and policy approvals are complete. |

Document checks and cross-contract review support design-level evidence; structural checks alone do not prove semantic coherence. It does not establish live permissions, provider support, performance, HA, successful restoration or safe effects.

#### Hard gates

- **Agent and node resource safety:** Q-RESOURCE-SAFETY requires enforced resource
  envelopes, measured OS headroom, bounded sensing and stop latency, storage/PID
  containment, stale-telemetry behavior, context preservation, concurrent
  reservations and safe recovery. The declared workload, N−1 and rollout trials
  must pass; neither a quota nor a static sizing table closes this gate.

- **OpenAI Agents SDK runtime:** Q-AGENT-RUNTIME requires selected SDK integration and upgrade conformance: native Responses event/serialization fidelity, public Model wrapper and prepared-plan binding, finite turns/budgets, coordinator leases, SDK interruptions, checkpoint reconstruction and controller-backed workspace containment. Qualify the exact SDK extension and dependency closure before promotion; no fallback is enabled.
- **Workflow/effects:** replay, immutable receipts, fencing, approval/cancel races, ambiguous writes, finite histories and pinned-build drainage.
- **Knowledge/memory:** source-child ACLs, complete lineage, temporal SQL semantics, exact-versus-ANN recall, deletion/publication races and restore quarantine.
- **Data/HA:** required synchronous durability, operator/pool/extension/storage compatibility, N−1 capacity and measured RPO/RTO.
- **Integrations:** exact transport/auth/tool capabilities, denied writes, token lifecycle, entitlement freshness and hosted drift.
- **Observability:** qualified ingestion and actual dashboard/alert queries for all signals, privacy/attribution, bounded-loss recovery, scoped MCP access, provisioning ownership and conditional self-hosted HA trials.
- **Cache:** Sentinel recovery/conformance and measured per-class benefit with safe cold/outage behavior.
- **Release:** signed build/configuration boundaries, licenses, install/upgrade/rollback and independent key/journal recovery. CAP-01–CAP-18 and Q-CAPABILITIES add skill/MCP closure, both Git publishers, ordered activation and revocation proof.
- **Quality:** representative noncoding investigation and code repair, calibrated semantic grading, deterministic safety, false completion and cost limits.

An unknown that affects a core contract must be resolved before dependent implementation. A runtime result that can only exist after implementation is an explicit qualification gate. Failure blocks the affected capability and requires a reviewed amendment; it never selects another engine, identity or authorization path silently.

CTX-01–CTX-11 and Q-CONTEXT qualify exact SDK/model/MCP/skill/schema combinations and paired context-policy quality and cost. Include startup/reconstruction, repeated deterministic projection, artifact offloading, missing MCP, compiler failure, interruption, coordinator loss, lineage revocation, prompt injection and mandatory overflow. Prove model summaries and default SDK compaction remain disabled; later summarization requires separate qualification. Static validation is not runtime evidence. No token savings or compatibility has yet been measured.

### Implementation sequence and decisions

The [edition 1.37 handoff](reviews/cloud-workspaces-design-2026-11-20.md#plan-handoff)
integrates workspace/specification contracts into W-01, offline admission and
automations into W-02, document grounding into W-03, sustained isolated execution
into W-04, governed memory into W-05, full UI/email/lifecycle into W-06, cache
regression into W-07 and complete recovery/long-duration qualification into W-08.
The acceptance/delivery/readiness catalogs carry CW-01–CW-16 and I-16–I-19. Edition 1.41 materializes minimum authoring/private-workspace dependencies;
the current active revision completes sharing/export/automation/email interfaces with explicit ownership and acceptance plans. Application
implementation and runtime qualification remain open.

The [implementation catalog](implementation.json) defines eight dependency-ordered packages with owners, contracts, components and evidence. Catalog version 2 assigns every acceptance scenario one first implementation/test owner through `conformance_obligations`. Each package exits through its explicit `completion_checks`; a scoped component test does not pass the full referenced runtime acceptance scenario. Later packages inherit unfinished obligations, and W-08 requires complete evidence for every applicable acceptance entry, including those first owned elsewhere. Build minimal required platform/data/lifecycle prerequisites within the earliest package that needs them; operations and security are not postponed until the last package.

Use the [agent feature roadmap and /plan handoff](behavior/agent-feature-roadmap.md#plan-handoff) to translate SDK capabilities into these existing packages. Required features remain implementation obligations; conditional and deferred rows do not authorize enabling unqualified behavior.

#### Phased implementation and learning gates

Build the system through working capability slices in Dev, with explicit evidence and lessons before advancing. Phases 1–7 map directly to W-01–W-07; W-08 has an interim source-complete milestone (8A) followed by production qualification and launch (8B). Within each phase, integrate and test small changes continuously rather than waiting for the phase-end demonstration. This applies [DORA's guidance on small batches and rapid feedback](https://dora.dev/capabilities/working-in-small-batches/).

**Phase0 is an external prerequisite, not an AEP implementation package.** The operator supplies a qualified standard Kubernetes environment with CNI/CSI/ingress/DNS/TLS. Any compatible provider or self-hosted cluster is eligible; Nebius Managed Kubernetes is an optional profile. Infrastructure preparation/provisioning remains outside the AEP installer. Production infrastructure is supplied and qualified separately after8A.

##### Implementation priority phases

Implement in this order: **Phase 0 → W-01 → W-02 → W-03 → W-04 → W-05 → W-06 → W-07 → W-08/8A → W-08/8B**. Read each implementation row from left to right. Each phase starts after its predecessor's scoped exit checks pass; the bounded early runtime feasibility experiment below is an explicit parallel preparation track, not permission to advance dependent phases.

The [implementation catalog](implementation.json) remains authoritative for the complete `completion_checks` and inherited acceptance obligations. Check IDs identify evidence requirements, not execution order: W-02-C3's Temporal authorization prerequisite precedes worker access, and W-04-C9's provider/SDK qualification precedes dependent task execution. Stable package IDs remain; the current catalog owns scoped assignments. Edition 1.32 places the C-33 containment foundation and RM-05/RM-06 in W-04 before TP-14/WI-05/EX-03; W-06 consumes that boundary for complete user-facing execution.

| Phase / package | Build in this priority order | Required exit checks and evidence |
| --- | --- | --- |
| **0 — External Dev infrastructure prerequisite** | Operator supplies Dev Kubernetes → declare the trial profile and supplied prerequisites → validate platform suitability before application deployment. No AEP infrastructure-provisioning work. | Supplied environment meets the existing installation prerequisites; the AEP installer checks them before installing application components. |
| **1 / W-01 — Application foundations** | Application repository, reproducible builds/CI and evidence harness → strict platform/agent/model/extension/native-service contracts → separate domain databases, credentials, migrations and pools → tenant/project RLS, identity/session/federation, model grants and role catalog → admission, finite budgets and idempotency → configuration compiler, signature/ownership checks and initial installer handlers → authenticated durable request. Establish frontend pins, generated API client/event validation, session/CSRF, scoped query lifecycle and design tokens alongside these contracts. | **All W-01 completion checks.** Deploy the real foundation slice from a clean checkout; authenticate and independently verify a durable admitted/pending request. Prove isolation, model-grant separation, agent/profile validation and denied/unimplemented routes. Frontend foundations and identity callbacks do not prove complete React journeys, agent execution or final activation. |
| **2 / W-02 — Durable Runs and support intake** | Temporal authorization before worker access → project/namespace provisioning → immutable agent/Run admission, model-selection precedence and conserved budgets → independent ticket-only Web/Slack intake and CaseWorkflow create/reopen → later authorized ASA-to-AEP investigation intent, semantic deduplication and nullable Run binding → ordered commands/outbox and workflow → service-model gateway and immutable Jira/notification effect ledger → receipts, cancellation, reopening and reconciliation → independently queried metric/log/trace/dashboard/alert slice. Implement Run conversation/input receipt and snapshot/event/reset persistence; build connection primitives from anonymous documentation through API-key mediation to qualified OAuth. | **All W-02 completion checks.** Prove case-free Run admission and support linkage through actual APIs/transactions, explicit Slack project selection, namespace readiness and finite graph/queue accounting. Exercise duplicate/lost responses, restart, service effects, current-authority projections and telemetry. Input acceptance is distinct from application; actual task dispatch/results, runtime reconstruction and agent-dependent completion remain W-04 or later. |
| **3 / W-03 — Authorized knowledge** | Freeze corpus and evaluation thresholds → source capture, owner closure and child access checks → uncached exact/lexical retrieval → embedding/vector retrieval compared with exact eligible search → bounded temporal SQL graph traversal → publication, freshness, revocation/deletion races and load baseline. Apply the same source entitlements and lineage to repository/build artifacts; connection registration alone never grants indexing rights. | **All W-03 completion checks.** Representative retrieval preserves permissions, project isolation, provenance and freshness. Real transaction races and declared correctness, recall, latency and database-work thresholds pass. Retain the uncached workload and measurement methodology. |
| **4 / W-04 — Hosted agents, diagnostics and isolated builds** | Exact native Responses/provider and SDK qualification → ready namespaces, dedicated Run/task Pods, identities and gateway fences → qualified C-33 process/PID/storage containment (W-04-C18) before hostile execution (W-04-C17) → signed MCP/skill/hook closure → deterministic context compilation, typed continuity and protected artifacts → case-free read-only Run, then support diagnostic Run → distributed children, observation history, input application, steering/cancellation and fenced reconstruction → inventory/quarantine APIs. Qualify native connections, isolated checkout and restricted offline builds before build activation. Deliver selected Search/Extract before Map/Crawl. | **All W-04 completion checks.** Prove general execution without support configuration, linked diagnostics, model pinning, per-Run isolation, bounded fan-out, input/result projections and recovery. Freeze I-03/I-05/I-12/I-13 before their activation boundaries. Local builds do not authorize remote repository writes or publication; those journeys, full admin UI and Research follow in W-06. No default SDK compaction, model-written summaries or weaker builder fallback. |
| **5 / W-05 — Governed memory and diagnostic evidence** | Memory Service and separate read/submission MCP identities over the established domain boundary → lineage-complete ingestion/extraction → independent curation/verification → bounded authorized recall and domain references → temporal correction, deletion and denial propagation → recovery preparation → representative no-memory/raw-history/hybrid comparisons. Independently qualify diagnostic telemetry source scope/completeness; preserve repository-derived context entitlements. | **All W-05 completion checks.** Demonstrate useful recall, uncited dependency lineage, temporal correction, intent/outcome separation, project isolation and permission-safe publication. Prove diagnostic no-data/partial/denied states separately from product telemetry. Unverified conclusions and protected build content cannot become unrestricted trusted memory. Complete multi-store restore remains W-08 proof. |
| **6 / W-06 — Complete experience and controlled actions** | Case-free Run browser journey through input/reconnect/result → AEP agent/model/tool authoring, administration and ASA ticket journeys → exact approvals and bounded actions through the existing effects owner → containment-qualified code repair, independent review and distributed repository integration → permitted branch/PR/MR and protected merge when required → exact final-source build/verification → artifact/release publication → connection/federation/configuration publishing and selected integration writes/Research. Qualify direct-source verification before Research, containment before execution and I-14 before publication. | **All W-06 completion checks.** Complete UI-01–UI-12/Q-WEB-UI with I-11/I-15, including mobile/keyboard/accessibility/performance, approver-only views and inherited ADM-01/ADM-20 UI clauses. Prove exact approvals, stale authority denial, cancellation, partial/unknown writes, writer quiescence, cleanup and independent outcomes. Qualify investigation/code repair separately and preserve disabled unqualified routes. |
| **7 / W-07 — Measured caching** | Redis/Sentinel integration → bypass, cold-cache, outage and current-authorization safety → compare each cache class with the same current candidate with caching bypassed → enable only classes meeting safety and benefit criteria → test the combined enabled configuration. Exclude native credentials and unverified outputs; keep protected repository/build bytes project-contained. | **All W-07 completion checks.** Use identical offered load and equivalent authorization/quality with W-03's methodology. Prove isolation and correctness during outages. Retain failed measurements; unqualified classes stay bypassed. Baseline safety checks remain mandatory even with all optimization classes disabled. |
| **8A / W-08 — Complete source and release candidate** | Finish selected source, packaging, installation/upgrade/recovery, evaluation tooling and operator docs → build the immutable complete candidate → genuine first installation/activation and upgrade/rollback/recovery trials → applicable nonproduction platform/support/UI/native-provider/security/quality/fault/load checks, including selected self-hosted telemetry → record remaining production-target obligations. | Complete selected source and applicable nonproduction proof. Missing source, failed scoped checks and non-target-dependent defects block 8A; only later-target evidence may remain outstanding. Unresolved vendor-support gates stay explicit and block production enablement. This interim milestone neither completes W-08 nor authorizes production activation. |
| **8B / W-08 — Production qualification and launch** | Operator supplies production infrastructure after 8A → validate actual target/configuration bindings → rerun target-dependent and invalidated evidence → close applicable inherited acceptance, provider/skill matrices and support gates → bounded activation and observation against numeric stop/expansion criteria and qualified rollback/recovery → operational handoff. | **All W-08 completion checks and the complete release gate.** Close complete platform and support journeys, target capacity, isolated runtime/build demand, recovery, alerts and ownership. Freeze I-06/I-07/I-09/I-10 before their stated boundaries. Disruptive trials stay within authorized scope. Expand only after the bounded rollout passes; only then close W-08. |

This sequence covers the whole platform: general agents and Runs are baseline;
ASA is an integrated section on the same owners; support-case involvement is
optional for general AEP Runs. The [whole-design handoff](behavior/qualification-and-delivery.md#whole-design-phase-alignment--edition-135)
maps AEP first-owner checks and the UI/native prerequisites. The
[readiness register](design-readiness.json) covers every behavior topic;
its qualification owner is not a reason to postpone prerequisites assigned to an
earlier package. Full scenario and release evidence remain separate from scoped exits.

##### Prerequisites that must start early

1. **Domain separation starts in W-01.** W-01-C5/M-19 requires distinct database owners, runtime/migration credentials, pools, migration ledgers and object policies, denied cross-domain SQL, and explicit shared WAL/PITR and I/O boundaries. Memory behavior arrives in W-05; its foundational isolation cannot wait until then.
2. **Runtime feasibility runs alongside W-01.** Pin the selected SDK/provider closure and prove request fidelity, unattended authentication, start/observe/interrupt/checkpoint/reconstruction/close, credential boundaries and containment in a bounded declared experiment. Checkpoints remain application-owned; SDK serialization does not restore authority. A contract-changing failure blocks dependent agent work and requires a reviewed amendment; unrelated foundation work can continue. The experiment does not replace W-04 qualification or production support gates.
3. **Effects and reconciliation start in W-02.** Implement the immutable service-operation ledger and receipts before task actions. W-06 extends the same effects owner with task/action authority; do not fabricate task authority for service operations or introduce a second effects system.
4. **Security, observability and lifecycle support accompany every slice.** Deliver the required authorization, denial/fencing, instrumentation, bounded failure handling and installer handlers as their components appear. W-08 completes and qualifies these capabilities rather than introducing them.
5. **Evaluation inputs precede experiments.** Assign accountable owners and freeze representative corpora, independent success criteria, quality/latency/cost/load limits and the applicable target profile before dependent retrieval/model trials. Keep privacy, false-completion, revocation and ambiguous-outcome cases in the evaluation set; do not invent thresholds from synthetic fixtures.
6. **Edition 1.24 boundaries apply throughout.** Tenant/project isolation, federation, governed observation history, project-local credentials/configuration and finite aggregate budgets are baseline obligations at their assigned phases. They are not optional post-release additions. Preserve required, conditional, deferred and rejected dispositions from the feature roadmap.
7. **Platform, UI and native delivery are built into the existing phases.** W-01 establishes agent/model/native contracts and frontend foundations; W-02 admits general Runs independently of support; W-04 proves execution, extensions and isolated builds; W-06 completes lifecycle, browser and publication journeys. Freeze I-12/I-13 before native connection/build activation and I-14 before publication. Builder feasibility may be explored early, but failure cannot relax containment or introduce external agent execution. W-08 inherits every unfinished clause.

Use the [whole-system implementation handoff](behavior/qualification-and-delivery.md#whole-system-implementation-handoff) for planned module ownership and the [repository layout](behavior/packaging-configuration-and-deployment.md#proposed-public-repository-and-release-artifacts) for initial paths. Keep the implementation's README, relevant design documents and Unreleased changelog aligned with each delivered slice.

##### Evidence and phase advancement

During Phases 1–7, the application repository's integration harness deploys implemented component subsets using their real images, chart templates and installer phase handlers. It supplies each subset's complete prerequisites and declares fixture configuration, identities and synthetic external targets. Product authentication, authorization, RLS, effect admission, budgets and fencing remain enforced; unimplemented routes fail closed. Harness setup is fixture work and produces scoped integration evidence, not proof of product configuration import, complete-release installation or activation. Complete signed-release manifests and compiled installation plans still require the full baseline, including components built later; absent artifacts must never be fabricated or exempted. The [development trial boundary](behavior/installation-and-upgrades.md#development-slice-integration-trials) keeps this test harness outside shipped runtime authority and requires fresh product-owned activation trials in W-08.

These are **development phases**, distinct from the installer's I-00–I-10 stages. Every installation of a completed candidate follows the existing installation dependency and verification sequence. Installer preflight stage I-00 is not development Phase 0 and does not provision infrastructure.

Dev success does not establish production availability, capacity or recovery guarantees. [Kubernetes production guidance](https://kubernetes.io/docs/setup/production-environment/) identifies the additional availability, scaling and access-management requirements. A small Dev cluster cannot qualify production N−1 capacity, failure-domain resilience or RPO/RTO. Use a suitable nonproduction target for those trials when available and retain missing target-dependent evidence as unqualified until 8B; do not waive it to complete 8A.

For every implementation phase:

1. Freeze scope, accountable owner, exact trial profile and measurable exit criteria before implementation. Use the package's existing `completion_checks`; 8A is only the interim candidate milestone described above.
2. Build, integrate and deploy small increments with the relevant security, instrumentation and failure handling included.
3. Demonstrate the working capability, execute its scoped checks and run affected regression tests. Keep full-system acceptance obligations open until their complete criteria are observed.
4. Record failures, evidence, lessons, required design corrections and invalidated earlier evidence. Correct the authoritative contracts and implementation, then rerun affected checks before advancing. Learning does not silently select another stack or expand authority.
5. Start the next phase only after the current exit criteria pass. The phase record identifies the owner, exact candidate/configuration/test profile, results and evidence references, lessons, corrective actions and inherited obligations. Mocks, partial results, failed or intervened trials and unexecuted tests retain their actual evidence status.

The [qualification guidance](behavior/qualification-and-delivery.md#phased-delivery-evidence-and-production-handoff) defines the 8A/8B evidence boundary. Evidence may be reused only when its candidate, configuration, workload and applicability remain valid; changed dependencies or target bindings require affected requalification. No new acceptance catalog or runtime authorization is introduced by this delivery sequence.

Foundation implementation and the bounded feasibility track can begin under the [implementation-entry guidance](behavior/qualification-and-delivery.md#implementation-entry-and-evidence-ownership). A priority or first-owner assignment is planning metadata, never evidence of completed implementation or authority to enable a capability.

The [decision register](decisions.json) is the authoritative selected-decision index. It records rationale and revisit triggers without historical narratives. Required/selected choices implement now; conditional capabilities require their named gate; deferred capabilities stay disabled; rejected duplicate authorities do not appear as alternate code paths.

An implementation agent must use these contracts as acceptance boundaries, preserve stable identities and semantic versions, and report contract gaps explicitly. It must not infer missing authority from a tool name, a successful call, a retry, a model response, a restored database or a passing mock test.

#### Primary technical references

Current evidence and limitations are recorded in the validation report and [OpenAI Agents SDK source register](research/openai-agents-sdk-2026-10-28.md). The earlier [owned-runtime comparison](research/owned-agent-runtime-2026-10-27.md) remains historical evidence. Decisive references include the [OpenAI Python client](https://github.com/openai/openai-python), [Agents SDK](https://openai.github.io/openai-agents-python/running_agents/), [Token Factory Responses](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response), [Temporal Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning), [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), [pgvector](https://github.com/pgvector/pgvector) and [OAuth security guidance](https://www.rfc-editor.org/rfc/rfc9700.html).
