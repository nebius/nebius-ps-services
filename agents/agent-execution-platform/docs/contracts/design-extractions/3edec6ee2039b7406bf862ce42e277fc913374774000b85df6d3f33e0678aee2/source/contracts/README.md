# Implementation contracts

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Start with the [system design](../Agent-Execution-Platform-Design.md). This directory is its normative implementation package. All paths are local; no historical design document is needed at implementation time.

## Current design — edition 1.41

[Agent profiles, Safeguards and tool setup](behavior/workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
owns the three-step creation journey and during/after-creation tool connection.
Nine curated profiles plus Custom reuse five core templates. Common strict
schemas/API, narrowed tool/workspace attachments, independent per-role model
bindings, minimum private-workspace start/upload/specification/authorization
contracts, synthetic fixtures and authoring previews are materialized together.
Follow-up alignment adds principal-scoped tool-setup recovery, separately assignable
specification acceptance, accepted-head conflict detection and trusted model-purpose
checks. Adopting a new workspace baseline through steering remains explicitly
unmaterialized; use a new Run with exact reviewed references.
[Research](research/agent-authoring-and-safeguards-2026-11-23.md) and the
[alignment record](reviews/agent-authoring-alignment-2026-11-23.md) distinguish
this design work from unstarted application delivery. ACR-01–ACR-12 and inherited
runtime gates remain not-run. The earlier edition summaries below record their
original status; use the current materialization map for implementation.

## Prompt-prefix caching — edition 1.39

[Prompt-prefix caching](behavior/prompt-prefix-caching.md) defines stable
authorized context, provider/model-specific options in the user interface,
admin constraints, immutable settings and normalized usage. Common cache
schemas, API references, fixtures and static predicates are materialized.
[Research](research/prompt-caching-2026-11-21.md) and [delivery review](reviews/prompt-caching-2026-11-21.md)
retain exact native adapter, billing, performance and browser gates as not-run.
This amendment does not materialize the separate 1.37/1.38 workspace/effort wires.

## Agent authoring design — edition 1.38

[Agent creation, workspace tools and sandboxes](behavior/workspace-tools-and-sandboxes.md)
selects agent-first start, automatic private workspaces for new work, exact
capability assignment and separate durable/execution lifecycles.
[Research](research/workspace-tools-and-boundaries-2026-11-20.md) evaluates workspace
value and complete authoring UX; [review/plan](reviews/workspace-tools-and-boundaries-2026-11-20.md)
assigns the delivery gates. WT-01–WT-18 and I-20 remain not-run/not-qualified.
Reasoning-effort/profile metadata, authoring references, workspace selection and
agent-attachment wires must be materialized coherently before implementation.
Existing strict wires remain edition 1.36; no new runtime is delivered.

## Workspace design baseline — edition 1.37

[Cloud workspaces and automations](behavior/cloud-workspaces-and-automation.md)
defines Agent Execution and AI Support Agent as distinct areas over shared AEP
services. It adds persistent user files/specifications, prompt/upload journeys,
finite background delegation, user schedules and email effects. [Research](research/cloud-workspaces-2026-11-20.md)
and the [plan/review](reviews/cloud-workspaces-design-2026-11-20.md) explain the
gaps, selected design and W-01–W-08 integration. CW-01–CW-16 remain not-run;
I-16–I-19 remain not-qualified. The new semantic interfaces are selected but
formal wire schemas/OpenAPI/permission entries are pending materialization in
W-01/W-02. Existing strict wires retain the edition 1.36 baseline. Static success
does not certify the new interfaces or runtime behavior.

## Prior wire baseline — edition 1.36

The [implementation-readiness review](reviews/implementation-readiness-2026-11-16.md)
closes the standalone Run reauthorization journey, unifies linked Case/Run control
ordering, defines request/agent budget-profile agreement and aligns Run states.
Schemas, API, human access, data/protocol owners, fixtures and acceptance obligations
carry the same corrections. [Current evidence](research/implementation-readiness-2026-11-16.md)
supports the fixed architecture and early builder/registry feasibility work. W-01
may begin with frozen inputs; delivery and live qualification remain not-started/not-run.

## Prior baseline — edition 1.35

[Web UI and agent workspace](behavior/web-ui.md) owns the complete experience,
visual system, component stack, responsive/accessibility behavior and vertical
journeys. [Research](research/web-ui-2026-11-13.md) supports the selected SPA and
conditional agent UI adapters. The [visual study — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) is synthetic.
Run conversation/input receipts, scoped SSE/reset, action/resource discovery and
project attention align the general workspace with the existing domain owners.
UI-01–UI-12, Q-WEB-UI and I-15 remain unexecuted runtime gates. See the
[alignment record](reviews/web-ui-alignment-2026-11-13.md).

The [whole-design phase handoff](behavior/qualification-and-delivery.md#whole-design-phase-alignment--edition-135)
aligns that experience with general agents/Runs, distributed execution, native
build/publication and the existing knowledge, memory and operations owners.
The [catalog](implementation.json) assigns early AEP exits, UI data prerequisites
and inherited native-write clauses without changing W-01–W-08 or the release gate.
See the [phase-alignment evidence](../Agent-Execution-Platform-Design-Validation.md#implementation-phase-alignment--edition-135).

## Prior baseline — edition 1.34

[Native Git/build/publication](behavior/git-repositories-and-artifact-registries.md)
extends project connections beyond MCP while retaining separate model targets and
credential custody. Strict schemas/API, permission separation, protocol/data owners,
[native catalog](native-integrations.json), synthetic fixtures and the
[preview — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) cover AEP-hosted skill workflows. Public
product builds and protected customer builds have distinct information boundaries.
Server conflict protection, exact release-source binding and partial/unknown receipts
are mandatory. [Research](research/git-and-registry-integrations-2026-11-09.md)
records primary evidence and limits. I-12–I-14 and GRA-01–GRA-16 retain provider,
builder and runtime qualification as not-qualified/not-run; W-01–W-08 remain
not-started. Existing publishing skill sources are not modified.

The [repository bindings](behavior/information-boundaries.md#repository-bindings)
identify the public `nebius-ps-services/agents/agent-execution-platform/` root and
the existing private `ai-support-agent` repository for internal Nebius
configuration. Only these source/deployment locations are clarified; the five
boundary names, custody rules and other folder/module names are unchanged.
The public application root remains empty; its layout and boundary checkers are
future implementation work.

The [whole-package alignment evidence](../Agent-Execution-Platform-Design-Validation.md#whole-package-alignment--edition-134)
records the verified-build/result constraint, exact IAM table reconciliation,
current executive presentation and historical bundle-evidence correction. Schema
and synthetic preview checks remain separate from application qualification.

## Prior baseline — edition 1.33

The [whole-package alignment review](reviews/whole-package-alignment-2026-11-08.md)
records the follow-up audit across requirements, contracts, delivery and fixtures.
Typed agent-budget and distributed policies now resolve saved-agent references
and configurable Run bounds. Immutable Run policy digests, component resource
obligations and decision/view consistency close the identified static gaps.
Capability guidance and C-23 now describe platform templates plus enabled support
records feeding one compiled role catalog; general execution needs no support bundle.
The same 457 runtime acceptance specifications retain their not-run status, with
explicit profile-change, concurrent-queue and observation-loss proof obligations.

## Prior baseline — edition 1.32

The [final scope review](reviews/final-design-review-2026-11-08.md) maps every
behavior contract and surrounding plan to its owner, research and qualification.
[Primary evidence](research/final-design-evidence-2026-11-08.md) supports the
selected architecture. [Implementation entry](behavior/qualification-and-delivery.md#final-implementation-entry--edition-133)
and the [readiness register](design-readiness.json) identify concrete inputs and
failure behavior before each activation boundary.

Strict resource schemas and private observation ingestion now bind deployment,
launch, reservations and context. Dedicated runtime topology is consistent;
hooks carry attempt/containment identity and reconcile before retry. Whole-Run
graph growth is finite. Runtime delivery remains not-started and every live
acceptance specification remains not-run. No compatibility layer is introduced.

## Prior baseline — edition 1.31

[Company SSO onboarding](behavior/federation-onboarding.md) keeps direct corporate
OIDC independent of cloud accounts. Callback reservation precedes client
registration; first activation locks identity through disablement/restore;
strict credential variants expose only safe metadata with explicit expiry
provenance. Approved profiles pin outbound client assertion and inbound ID-token
algorithms independently. The existing tenant/platform routes and IAM/OIDC
delivery gates remain canonical. No legacy credential blob is accepted.

[Research](research/corporate-sso-2026-11-07.md) distinguishes Entra and generic
OIDC requirements, admission versus application grants, and local versus upstream
revocation. [Validation evidence](../Agent-Execution-Platform-Design-Validation.md#company-neutral-sso--edition-131)
separates static/synthetic checks from pending real-provider qualification.
Application delivery remains not-started; live SSO remains not-run.

## Prior baseline — edition 1.30

[AEP platform and agents](behavior/platform-and-agents.md) makes hosted configured
agents the core and **support agent** a first-party subsystem. Immutable agent
revisions, model catalogs and tenant connection grants, Run selection snapshots,
and dedicated C-21 runtime Pods extend existing owners. General Runs require no
case or support integrations. The [template catalog](agent-templates.json) keeps
general agents independent of the existing support role bundle.

Schemas, API/IAM, protocols, data constraints, packaging, fixtures and delivery
packages are aligned together. AEP-01–AEP-12 and Q-AEP-PLATFORM specify runtime
proof; static checks and previews are not deployment or provider evidence. Earlier
edition notes below are provenance, not alternate current behavior.

## Prior baseline — edition 1.29

[Hierarchical IAM](behavior/identity-and-access-management.md) consolidates explicit
project grants, group-based assignments, sixteen human roles and separate agent,
model, integration, credential, tool, Run and audit permissions. The typed project
model facade preserves platform ceilings and write-only credential custody.
[Research](research/iam-rbac-2026-11-07.md) records Nebius adaptation; the
[validation report](../Agent-Execution-Platform-Design-Validation.md#iam-alignment--edition-129)
distinguishes static evidence from IAM-21–IAM-26 runtime obligations. No application
delivery or cloud IAM change is implied.

## Prior baseline — edition 1.28

[Distributed Runs](behavior/distributed-agent-runs.md) add standalone project work and
case-linked execution, groups of at most 100 tasks, isolated repository copies and
fenced integration. The target is 10,000 active mixed-workload agents; code-workspace
capacity is separate and unmeasured. [Hosted extensions](behavior/hosted-extensions.md)
add self-service MCP, executable skills/hooks and bundles, mandatory tenant inheritance,
project additions and checkpoint updates. [Execution policy](distributed-execution.json)
and [extension policy](extensions.json) own bounds. Runtime delivery remains not-started.

## Prior baseline — edition 1.27

[Agent resource management](behavior/agent-resource-management.md) connects context
engineering to deterministic resource admission, local guards, trusted node
observations and bounded recovery. [Research](research/agent-resource-safety-2026-11-06.md)
verifies Kubernetes/Linux/Nebius behavior and explains why 100 MiB is not a
universal Pod safety margin. Protect dedicated runtimes and the OS, as well as
execution workspaces. Memory, CPU, scratch/PVC storage and PIDs have separate
bounds; warning, shedding, draining and unknown states have explicit semantics.

RM-01–RM-12, Q-RESOURCE-SAFETY and their W-01–W-08 delivery mappings are runtime
specifications, not passing evidence. The new logical resource records still
require strict schema/API/protocol delivery; existing wire contracts do not yet
accept them. Read the [current validation report](../Agent-Execution-Platform-Design-Validation.md#resource-safety-alignment--edition-127)
and the [capacity amendment](../docs/nebius-capacity-planning.md#resource-safety-amendment--edition-127).

## Prior baseline — edition 1.26

[Model provider administration](behavior/model-provider-administration.md) defines
separate model and MCP portal flows, provider-specific key ownership, secure
credential entry and lifecycle, and per-purpose model selection. Tavily requires
an account/team API key, not a separate service account. Token Factory's system
identity owns access and runs no application workload. See [current evidence](research/provider-authentication-2026-11-05.md)
and [validation](../Agent-Execution-Platform-Design-Validation.md#provider-connection-alignment--edition-126).

Edition 1.29 defines project model-editor API contracts; their runtime delivery and the native Claude protocol extension remain explicit prerequisites. Existing Responses/embeddings schemas do not
claim native Messages support. `IntegrationIdentity` adds `provider_account`
for account/team key ownership; authenticated connection ownership stays required.
No application delivery or live qualification is claimed.

## Prior baseline — edition 1.25

[SDK workload identity](behavior/nebius-workload-identity.md) adds eligible external
OIDC federation, native VM attached identity, explicit private configuration and
separate cloud/application authorization. Read the [current validation report](../Agent-Execution-Platform-Design-Validation.md#workload-identity-alignment--edition-125).
Tenancy and human SSO below remain applicable; no application delivery or live
qualification is claimed.

## Prior baseline — edition 1.24

[Tenants/projects](behavior/tenancy-and-projects.md), [federation](behavior/human-access-and-federation.md) and [governed history](behavior/agent-execution-and-skills.md#governed-observation-history) extend the existing trusted coordinator/execution/state architecture. [Tenancy catalog](tenancy.json) owns scope inventory and bounds; [research](research/project-isolation-and-federation-2026-10-31.md) records current primary evidence. The new schemas, APIs, provisioning owner and qualification scenarios use one canonical path. Application delivery remains not-started; live qualification remains not-run.

## Prior baseline — edition 1.23

The [complete topic review](reviews/implementation-readiness-2026-10-30.md) closes
sensitive-authentication proof and federation-CAS gaps, binds release compatibility
evidence through manifest schema version 2, packages the separate Knowledge read
facade, and makes early delivery exits executable without waiving later proof.
Metric retention is explicitly unknown pending dataset qualification; supported
workspace checkpoints are distinct from forbidden SDK-native snapshots.

Read the [current evidence report](../Agent-Execution-Platform-Design-Validation.md#implementation-readiness-review--edition-123)
and the [implementation handoff](behavior/qualification-and-delivery.md#whole-system-implementation-handoff).
Application delivery remains not-started and runtime qualification remains not-run.

## Public registry boundary — edition 1.22

The fifth information boundary separates public Nebius OCI distribution from source
ownership: `charts/` for packaged Helm charts and `images/` for built project images,
with authenticated push and anonymous pull. Private ownership IDs and credentials
remain excluded. The boundary inventory is schema version 2; all 28 information
classes retain explicit custody and runtime qualification remains not-run.

The preceding whole-system review reconciles permission-view confidentiality, safe retry
headers, blocked-context dispatch, rendered namespace bounds, capability inventory,
child/cache acceptance and delivery ownership. The selected architecture is unchanged.
Use the [workspace guide](../README.md), [implementation handoff](behavior/qualification-and-delivery.md#whole-system-implementation-handoff)
and [boundary evidence report](../Agent-Execution-Platform-Design-Validation.md#public-registry-boundary--edition-122).
Application delivery remains not-started and runtime qualification remains not-run.

## Authority and reading order

1. [Components](components.json), [decisions](decisions.json) and [interactions](interactions.json) establish ownership and connections.
2. [OpenAPI](openapi.json) owns routes, transports, security schemes, listener/caller allowlists, status-operation links and HTTP outcomes. Runtime exports and frontend types must match it; [API behavior](behavior/channels-and-public-api.md) owns retry, SSE, pagination, error and resource-flow semantics.
3. [Domain schema](schemas/domain.schema.json) owns fields and structural validation. [Role catalog schema](schemas/role-catalog.schema.json) validates the existing [support role catalog](../support-agent-skills/catalog.json).
4. [Protocols](protocols.json) own ordered transitions, concurrency and atomicity. The `behavior/` documents expand the protocol rules; they must agree, not override one another.
5. [Data model](data-model.json) owns persistence constraints and required index families. Migrations implement these invariants with the selected SQLAlchemy Core/Alembic stack.
6. [Acceptance](acceptance.json), [compatibility](compatibility.json) and [implementation packages](implementation.json) define proof and delivery order.

The [phased implementation and learning gates](../Agent-Execution-Platform-Design.md#phased-implementation-and-learning-gates) explain the sequential Dev-to-production roadmap. Phase 0 is an external operator-supplied Dev environment, outside AEP infrastructure provisioning scope. Phases 1–7 map to W-01–W-07; W-08 spans source-complete candidate milestone 8A and production qualification/launch 8B. Production infrastructure is supplied after 8A. Each phase retains scoped exit evidence and lessons before advancement; [qualification guidance](behavior/qualification-and-delivery.md#phased-delivery-evidence-and-production-handoff) preserves unfinished acceptance obligations and the final release gate. Development phases are distinct from installer stages I-00–I-10.

A field-valid request is not authorized. Cross-field, path/identity, source entitlement, temporal interval, signature, policy and database predicates are enforced by the named domain protocol. An unknown application-owned field fails structural validation. The signed Slack raw envelope permits additive provider fields before strict normalization; it does not confer application authority. The explicitly provider-owned Responses wire schema is validated against the exact profile-bound upstream schema; missing upstream schema blocks that route. A conflict between documents and schemas is a defect to resolve before dependent implementation; there is no implicit precedence that permits silently weakening a requirement.

The current alignment defines explicit temporal query/validity contracts, independent memory lifecycle and verification, template-specific graph limits, one domain-local publication lock order, durable conversation reads, complete approval/outcome projections and pending-delegation checkpoints. These repair the unimplemented specification in place; no legacy field aliases or runtime migration are introduced. Exact schema digests remain part of release identity, and an incompatible in-flight release must drain or follow its qualified recovery path.

`source-coverage.json` is audit-only provenance, not runtime or implementation input. It inventories the source section/paragraph identities and their new owner; consolidated historical summaries are recorded separately. Stable component and D/T/R/M/A/P IDs are retained; observability gates use OBS IDs; new cross-component tests use X IDs and general acceptance scenarios use G IDs.

## Current materialization and qualification boundaries

Selected behavior and materialized wire contracts are tracked separately. A pending
extension is not an alternate accepted payload: current strict schemas continue to
reject it until the owning delivery packages replace schemas, APIs, fixtures,
validators and consumers together. Implementers must close the relevant boundary
before exposing the new behavior. No legacy compatibility shim is selected.

| Selected scope | Current gap and owner | Closure evidence |
| --- | --- | --- |
| Private-workspace start, uploads, specifications and finite background authorization (1.37/1.41) | Minimum common types/routes, grants and receipt/binding contracts exist. Sharing/export/lifecycle administration and automation/email wires remain pending; all services require implementation. | CW-01–CW-16, ACR-08/ACR-10/ACR-11 and existing readiness gates. |
| Agent authoring, Safeguards, profiles and tool attachments (1.38/1.41) | Common fields, per-component selections, workspace restriction, effective views and static checks exist. W-01/W-02 implement state/transactions; W-04 enforces boundaries; W-06 delivers UI. | WT-01–WT-18, ACR-01–ACR-12, I-20, Q-WORKSPACE-TOOLS and Q-AGENT-AUTHORING. |
| Prompt-prefix caching (1.39/1.41) | Common settings/accounting remain materialized and now pin per-role model bindings. Exact native adapters, billing, isolation and performance remain unqualified. | PC-01–PC-12, I-21 and Q-PROMPT-CACHE. |
| Built-in specialists and independent model bindings (1.40/1.41) | Five core templates, nine profiles, common results, helper configuration and bounded model-binding collection exist. Specialist behavior, exact native/scorer adapters, representative evaluations and production UI remain unqualified. | SA-01–SA-12, ACR-04/ACR-05, I-22/I-23 and Q-SPECIALIST-AGENTS. |
| All selected runtime behavior | W-01–W-08 remain not-started. Provider, SDK, sandbox/build, recovery, security, scale and production claims need actual evidence. | [Readiness inputs](design-readiness.json), [compatibility gates](compatibility.json), [acceptance obligations](acceptance.json) and [phase ownership](implementation.json). |

The [current alignment review](reviews/agent-authoring-alignment-2026-11-23.md) records
resolved inconsistencies, verification scope and remaining gates. Earlier dated
research, screenshots and reviews retain their original evidence boundaries;
current normative contracts and cumulative delivery obligations govern new work.

## Behavioral contract map

| Responsibility | Complete owning document set |
| --- | --- |
| Platform, agent definitions and model selection | [Platform/agents](behavior/platform-and-agents.md), [model administration](behavior/model-provider-administration.md), [project boundaries](behavior/tenancy-and-projects.md) |
| Workspaces, specifications and automations | [Cloud workspaces](behavior/cloud-workspaces-and-automation.md), [agent authoring and tools](behavior/workspace-tools-and-sandboxes.md) |
| Core built-in specialists and helper model bindings | [Specialist contract](behavior/builtin-specialist-agents.md), [research](research/builtin-specialist-agents-2026-11-21.md), [delivery](reviews/builtin-specialist-agents-2026-11-21.md) |
| Prompt-prefix caching | [Behavior and user choices](behavior/prompt-prefix-caching.md), [evidence](research/prompt-caching-2026-11-21.md), [delivery](reviews/prompt-caching-2026-11-21.md) |
| Web experience and design system | [Web UI](behavior/web-ui.md), [research](research/web-ui-2026-11-13.md), [visual study — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) |
| Intake and business lifecycle | [Channels/API](behavior/channels-and-public-api.md), [workflows/effects](behavior/workflows-and-effects.md) |
| Distributed Runs and hosted extensions | [Runs](behavior/distributed-agent-runs.md), [Extensions](behavior/hosted-extensions.md), [execution policy](distributed-execution.json), [installation policy](extensions.json), [alignment review](reviews/distributed-extension-alignment-2026-11-06.md) |
| Git, builds and artifact publication | [Native delivery](behavior/git-repositories-and-artifact-registries.md), [adapter and skill catalog](native-integrations.json), [provider research](research/git-and-registry-integrations-2026-11-09.md), [interactive preview — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) |
| Agent execution and evolution | [Resource management](behavior/agent-resource-management.md), [Execution/skills](behavior/agent-execution-and-skills.md), [SDK integration](behavior/sdk-runtime-integration.md), [feature roadmap](behavior/agent-feature-roadmap.md), [support troubleshooting](behavior/troubleshooting-method.md) |
| Knowledge and performance | [Knowledge/memory](behavior/knowledge-retrieval-and-memory.md), [public research](behavior/public-web-research.md), [cache/Redis](behavior/cache-and-redis.md) |
| Identity, authorization and information | [Hierarchical IAM](behavior/identity-and-access-management.md), [Nebius workload identity](behavior/nebius-workload-identity.md), [Human access](behavior/human-access-and-federation.md), [federation onboarding](behavior/federation-onboarding.md), [task permissions](behavior/task-permissions-and-sandboxing.md), [security](behavior/security-and-governance.md), [information boundaries](behavior/information-boundaries.md) |
| Integrations and administration | [Integrations/credentials](behavior/integrations-and-credentials.md), [capability registration](behavior/capability-registration-and-configuration.md), [administration/connections](behavior/administration-and-connections.md), [model provider administration](behavior/model-provider-administration.md) |
| Delivery and recovery | [Packaging/configuration](behavior/packaging-configuration-and-deployment.md), [installation/upgrades](behavior/installation-and-upgrades.md), [operations/HA/recovery](behavior/operations-ha-and-recovery.md), [qualification/delivery](behavior/qualification-and-delivery.md) |
| Observability | [Signal and query contract](behavior/observability.md), [Nebius profile](behavior/observability-nebius.md), [runbooks](behavior/observability-runbooks.md) |

Each row is part of the same specification. Read the owning schema/API/protocol
alongside the behavior; resolve contradictions before dependent implementation.
The edition summaries below explain contract evolution and do not override the
current authorities.

## Agent features and context engineering — edition 1.20

The [agent feature roadmap](behavior/agent-feature-roadmap.md) maps 44 capabilities to OpenAI Agents Python SDK support, selected/deferred status, application ownership, W-01–W-08 delivery and existing acceptance gates. It covers context selection, trimming, compaction, offloading, working state, governed memory, three meanings of bursting, tools, approval, recovery, caching, observability and evaluation. [Current research](research/agent-features-sdk-2026-10-28.md) verifies the selected v0.24.0 release and separates SDK primitives, provider capabilities and cookbook examples.

This is an implementation guide within the current architecture. Deterministic projection and governed artifacts remain selected; summaries, provider compaction, SDK notebook memory, automatic Skills and direct SDK handoffs/nested agents remain disabled. The roadmap provides explicit reconsideration gates without enabling them. Schemas, acceptance identities, first owners and runtime statuses are unchanged. The implementation catalog includes the roadmap as an input; no application code or live qualification is supplied here.

## Whole-system review corrections — edition 1.19

[Explicit reopening](behavior/workflows-and-effects.md#explicit-reopening-across-generations)
now defines sealed-predecessor eligibility, atomic successor admission and start,
retry receipts, fresh authority, unchanged case aggregate budgets and old-effect
fencing. The existing request/receipt routes remain canonical; `case_reopened`
adds the reload event. X-39 is owned by W-02 and remains not-run. Synthetic
reopening fixtures check declared transitions only, not database concurrency or
Temporal execution. The integration diagram/security wording now consistently
separate C-21 from C-33; capacity distinguishes admitted sessions from optional
workspaces. CacheEnvelope is version 3 and image closure comes from the packaging
catalog. No application delivery or live qualification is implied.

## Nebius observability — edition 1.18

The [selected Nebius profile](behavior/observability-nebius.md) keeps external managed metrics/logs/traces, independent target authority and externally operated Grafana. The [catalog](observability.json) advances to schema version 2 for required exporter/provider registries and the explicit owned-bundle retention key; no legacy alias is accepted. Deployment validation resolves each exporter signal/protocol and provider project/region/read dataset. `ObservabilityProfile.provider_binding` selects a provider destination; provider diagnostic policies declare `backend_profile_ids`, resolved per source by the trusted connection registry. The initial history requirement is 14 days, with documented metric/log retention and explicitly unknown trace retention. Owned-bundle defaults are named `self_hosted_retention_days` and are not provider promises. Synthetic Nebius fixtures do not prove access, retention, query semantics, Grafana custody or deployment; OBS/Q-OBSERVABILITY remain not-run and implementation packages remain not-started.

Whole-design alignment carries the selected profile through component configuration, deployment preflight, external Grafana/watchdog recovery and the W-02 dashboard/alert trial. Registered generic gRPC and metrics remote-write remain explicit alternatives. Local checks reject scope-losing endpoint templates, incorrect read authentication/plugin mappings, missing acceptance links and insufficient declared history. Typed observations distinguish empty, denied and missing collection from measured zero; runtime qualification remains separate.

## SDK runtime and isolated execution — edition 1.17

OpenAI Agents SDK is the canonical framework: standard Runner.run_streamed, Pydantic contracts and OpenAI Python native Responses transport. C-21 is a controller-created trusted runtime Pod; C-33 is a separate controller-owned execution workspace. [SDK integration](behavior/sdk-runtime-integration.md), [runtime behavior](behavior/agent-execution-and-skills.md), [pinned source register](research/openai-agents-sdk-2026-10-28.md) and [synthetic fixtures](fixtures/runtime.json) define canonical request plans, final dispatch evidence, lease fencing, interruptions and one-shot filesystem/shell execution. Deterministic context projection and artifact offload are enabled; SDK compaction and model summaries are disabled. Application checkpoints, Memory/Knowledge, Temporal and gateways retain authority. Obsolete combined-Pod and raw prepared-body shapes reject without aliases. Delivery remains not-started and all live gates not-run.

Whole-design alignment adds release-owner and distinct namespace checks, stable lease fencing across renewal, persisted tool-error custody, finite argument-number parsing and complete coordinator/workspace capacity accounting. Independent memory correction/deletion is registered as `MemoryGovernanceWorkflow` on `support-ingestion`. Retained coordinator resources are included in rollout sizing. See the [alignment findings and verification limits](../Agent-Execution-Platform-Design-Validation.md#whole-design-alignment--edition-117).

## Information boundaries — edition 1.15

The [handling contract](behavior/information-boundaries.md) and [inventory](information-boundaries.json) introduced four information owners (extended to five in edition 1.22), 28 information classes, complete component coverage, Dev/Prod organization, pre-publication review and explicit settings custody. Whole-design alignment includes configuration drafts, capability quarantine and separate Grafana metadata, selected-environment publisher path checks, detached release metadata and both-repository memory-export exclusions. Grafana credential persistence remains an explicit qualification blocker for any noncompliant profile. Synthetic metadata fixtures validate this classification model, not scanner accuracy or live controls. Public application boundary checkers and their executable tests remain future implementation work; all runtime acceptance statuses remain not-run.

## Pre-deployment node-group planning

The [main design](../Agent-Execution-Platform-Design.md#node-groups-and-workload-placement)
and [operating contract](behavior/operations-ha-and-recovery.md#node-groups-and-workload-placement)
define `core-services` and `task-runners`, fixed selectors, the task taint,
admission ownership, managed-agent exceptions and initial Nebius template
settings. [Research](research/kubernetes-node-placement-2026-10-26.md) verifies
the upstream/provider behavior. D-116 records the choice and P-12 covers negative
placement trials. The [Dev/Test report](../docs/nebius-capacity-planning.md)
raises task CPU requests to four cores to enforce the three-task-per-node
ceiling; provisioned node/disk/storage quantities remain unchanged. These are
planning contracts, not deployed charts or passing live tests.

## Task permissions and sandboxing

Edition 1.14 adds [task permission behavior](behavior/task-permissions-and-sandboxing.md),
[catalog](task-permissions.json), [primary-source evidence](research/task-permissions-evidence.md)
and [synthetic fixtures](fixtures/task-permissions.json). Task manifests,
assessments and leases bind target access to confirmed scope; Nebius access
provisioning, task authorization and evidence entitlement are separate. The
shared-cluster runtime first qualifies gVisor. TP-01–TP-16 and Q-TASK-ACCESS
remain not-run. [Permission review preview — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) is synthetic.
The native validator includes task_permissions_validation.py; this is not an
application authorization implementation. No legacy risk_class aliases remain.

## Human access and federation

Edition 1.13 adds [human access behavior](behavior/human-access-and-federation.md), the [human permission catalog](human-access.json), [primary-source research](research/human-access-evidence.md) and [synthetic fixtures](fixtures/human-access.json). Human access roles are not the sole agent role-to-skill catalog. Tenant-local JIT identities, portal groups/custom roles, local operator MFA recovery, tenant federation draft/test/activate, bounded identity freshness and explicit task resume extend the existing API/database/policy owners.

PostgreSQL is the sole authority for tenant identity configuration; deployment Git retains provider trust/bootstrap ceilings and cannot overwrite tenant provider heads. Global `ServiceBinding.kind=oidc` is rejected. Current `SessionView` separates `governance_permissions` and explicitly selected `project_permissions`; no legacy capability or `effective_permissions` alias remains. Tenant Agent Administrator routes preserve signed capability ceilings and existing review/credential workflows. Static schemas, HTTP fixtures and `human_access_validation.py` validate shapes, catalog/route ownership and synthetic negative cases. IAM-01–IAM-20 and Q-HUMAN-ACCESS remain not-run.

## Troubleshooting

The [troubleshooting method](behavior/troubleshooting-method.md) is normative for routing, spawn instructions, diagnosis, measurements and experiments. [Research](research/troubleshooting-evidence.md) records primary sources and verified video provenance. TaskLaunch version 2, TaskResult version 3 and DiagnosticTaskResult replace the prior task shapes; old versions fail rather than taking a compatibility path. DG-01–DG-18 add runtime gates; static fixtures do not prove them.

## Observability

[Observability behavior](behavior/observability.md) owns the external-default product collection/export path, explicit optional self-hosted HA bundle, and separate MCP diagnostic path. [Catalog](observability.json) and its [schema](schemas/observability.schema.json) define every component's signal/dashboard coverage, eleven dashboard specifications, query mappings, alerts and [runbooks](behavior/observability-runbooks.md). [Official research](research/observability-evidence.md) records selection rationale and qualification gaps. These are specifications, not installed Grafana assets.

`ObservabilityProfile` is required in deployment settings. JSON Schema defaults are applied explicitly by the future compiler. Semantic negative fixtures reference the accepted deployment fixture with focused field mutations, avoiding duplicated full profiles. Structural fixtures and the read-only `observability_validation.py` helper check reference resolution, signal/dialect/unit mappings, credential-role separation, finite queues and coverage; they cannot verify upstream identity permissions, semantics or HA. OBS-01–OBS-16 and Q-OBSERVABILITY remain not-run. New signed vendor query/mapping profiles extend the catalog explicitly; unknown profiles fail closed.

## Packaging and publication

Edition 1.5 adds the [packaging catalog](packaging.json) and [catalog schema](schemas/packaging.schema.json), linked from every component. The [packaging behavior](behavior/packaging-configuration-and-deployment.md#container-images-and-chart-families) owns eight custom image families, six baseline chart families, conditional resource charts, runtime profiles, configurable registry locations and protected-key publication. [Research evidence](research/packaging-evidence.md) separates upstream documentation from unverified deployment capabilities.

`ReleaseArtifact` and `ReleaseManifest` own exact release bytes; the catalog owns artifact families and workloads only. `ReleaseSignature` is detached from its signed payload, and `ReleaseTrustPolicy` contains independently provisioned public-key fingerprints. `PublicationProfile` contains nonsecret destinations and protected publisher handles. `DeploymentProfile.spec.artifact_access` optionally supplies digest-preserving mirrors and separate runtime pull SecretRefs; absence means direct published locations. These changes replace unimplemented shapes in place; no compatibility aliases are provided.

[Packaging fixtures](fixtures/packaging.json) use a small explicitly synthetic release slice and focused mutations, with exact expected diagnostic codes. `packaging_validation.py` checks catalog coverage/ownership, release closure, credential resolution and synthetic verification receipts. Neither it nor a fixture boolean performs cryptographic verification, image builds, anonymous registry downloads, chart deployment or Temporal authorization. P-29–P-40 and Q-TEMPORAL-AUTH are runtime specifications and remain not-run. Exact versions, measured resources and registry capability evidence remain qualification inputs.

## Installation and upgrades

Edition 1.6 adds the [deployment graph](deployment.json), [recipe schema](schemas/deployment.schema.json), [compiled plan schema](schemas/deployment-plan.schema.json) and [installation/upgrade contract](behavior/installation-and-upgrades.md). InstallationSettings is the private input; generated plans bind exact artifacts, release owners, namespaces, dependencies and postconditions. ReleaseUpgradeEdge specifies allowed predecessor/data transitions and retained-build/rollback policy. The [synthetic whole-system fixtures](fixtures/deployment.json), [fixture builder — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) and [read-only validator — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) cover external/self-hosted/optional composition, ownership, artifact closure and upgrade failure cases. These checks do not implement rendering, cryptographic verification, a compiler or an installer. Runtime gates P-41–P-48 remain not-run.

## Capability registration and configuration

Edition 1.7 adds the [capability source inventory](capabilities.json), [schema](schemas/capabilities.schema.json), [behavior contract](behavior/capability-registration-and-configuration.md) and [research](research/capability-registration-evidence.md). RegistryBundle version 2 contains typed skills, MCP servers, tools and logical profiles. The existing role catalog remains the sole role map; its mandatory and optional lists do not grant tool authority.

The original capability operations cover signed definitions, drafts, validation/probing, GitHub/GitLab review publication, operation evidence and emergency denials. Edition 1.10 extends them with complete inventory, identity/connection lifecycle, availability and candidate intake; OpenAPI is the current operation inventory. Private Git remains desired-configuration authority; lifecycle activation additionally binds exact reviewed commit and ordered desired generation. Current denials override pinned task grants and survive rollback. No runtime service, UI, publisher or compiler is implemented here.

[Synthetic capability fixtures](fixtures/capabilities.json) and [read-only predicates — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) check closed identities/dependencies, artifact references, role permissions, exact binding/protocol, review/activation identities, probe freshness and denial retention. Domain/HTTP examples cover the new typed interfaces. These predicates do not verify artifact signatures, live authority, secret access, publisher effects or runtime fences. CAP-01–CAP-18 and Q-CAPABILITIES remain not-run; implementation slices extend W-01/W-02/W-04/W-06/W-08.

## Whole-system contract alignment

Edition 1.4 aligns independent workflow command streams and receipts, workload-authorized pre-task/background model operations on the existing gateway, and memory recorded-cut intervals. The API keeps native task inference separate from service dispatch without adding a runtime or provider-credential boundary. X-26–X-29 specify cross-component acceptance; all remain not-run. The main specification, security, bootstrap order and delivery packages now include the observability contract throughout.

## Schemas and fixtures

The JSON Schema dialect is 2020-12; API dialect is OpenAPI 3.1. Each named definition in `domain.schema.json` is referenced as `#/$defs/Name`. The schema identifier uses an illustrative URI and must be resolved from the bundled file, not downloaded. Cache envelope version 3, evidence pack version 4 and role catalog version 3 have distinct semantics and are not document revision numbers.

[Domain fixtures](fixtures/domain.json) contain synthetic accepted/rejected shapes, including a realistic evidence pack. They do not assert operational authority, completeness of deployment settings, quality or runtime compatibility. Every typed action template adds an exact parameter schema and preconditions to its signed public registry before it can be enabled; the generic proposal's scalar map does not admit arbitrary commands.

The field `Budget.max_cost_microunits` is an integer ceiling in millionths of USD for deterministic accounting. Input provider rates and exchange/charge policy belong to the qualified model profile; unknown usage remains reserved. A numeric limit in a fixture is not an approved customer budget.

## Validation

Run `python -B contracts/validate.py` from the workspace root with Python 3.10+, `jsonschema==4.25.1` and `openapi-spec-validator==0.7.2`. Validation is local and read-only: schemas, domain/HTTP fixtures, exact predicate-policy tuple fixtures, references, IDs, route security/status links, caller ownership, problem status/code mapping, component/protocol links, acceptance coverage, package ordering, complete acceptance ownership and scoped exit/release closure, observability, packaging, deployment and capability catalogs/semantic negative fixtures, Markdown links and historical-input independence. It does not install dependencies or contact a service.

Mermaid rendering is a separate local Playwright check using Mermaid 11.12.0. The [validation report](../Agent-Execution-Platform-Design-Validation.md) records the renderer and actual results. Re-render after diagram edits; syntax success alone does not establish protocol correctness.

## Release qualification

All runtime acceptance starts as `not-run`. Before a trial, bind exact artifacts, deployment profile, workload, thresholds, fixture setup, product-owned workflow and independent oracle. Record failures and interventions. A model grader cannot waive a deterministic security or correctness failure.

A release manifest must contain supported exact pins, signatures, SBOM/license evidence and the complete compatibility record. Hosted endpoints require observed schema/catalog evidence and drift checks; they cannot be treated as immutable binaries. Missing required input or failed qualification disables the affected capability explicitly.

## Registry preflight

The configuration compiler resolves the signed `RegistryBundle`: policy, source, embedding, retrieval, predicate, role, action and model-wire profiles plus skill, MCP server, tool and tool-profile definitions. Reject duplicate IDs, unresolved links, mismatched content digests/runtime/provider identities, empty required enabled-capability sets, cross-tenant references, contradictory risk classifications, impossible retention/recovery windows and insufficient reserved capacity. EvidencePack outcome semantics, assertion half-open intervals, embedding dimensions versus vector length, action parameter schema, path/body identity and expiry are domain predicates beyond JSON Schema. They must pass the corresponding acceptance tests before activation.

## Historical whole-system coherence — edition 1.8

That review closed service-effect authority, explicit steering, cancellation/recovery control paths and late effect settlement; denies provider-side tool/context bypasses; and distinguishes nonincident knowledge/code routing. Initial/direct-Git configuration now uses independent review evidence, absence-CAS and isolated candidate verification. Operator pull credentials precede operator installation, and the export collector catalog matches its StatefulSet queue contract.

Typed contracts, existing domain owners and X-30–X-38 carry these changes. That edition added no application runtime, workflow engine, database or compatibility shim; edition 1.16 subsequently selected the owned runtime. Review evidence is normalized independently of UI publication; candidate verification does not grant ordinary intake authority. The [validation report](../Agent-Execution-Platform-Design-Validation.md) records actual checks and remaining runtime/support gates.

## Implementation readiness and delivery evidence

[Implementation catalog](implementation.json) version 2 separates the first owner of each acceptance obligation from the evidence required to exit a delivery slice. `conformance_obligations` assigns every acceptance ID exactly once; `completion_checks` names scoped, executable exit evidence and its source criteria. A partial boundary test cannot mark the full runtime scenario passed. The old undifferentiated `completion_evidence` list is replaced, with no compatibility alias. W-02 explicitly implements the existing effects owner's service-operation subset; W-06 extends it with task/code actions.

W-08 inherits all unfinished obligations and closes every applicable acceptance record, not only tests mentioned in that package. Applicability is explicit: baseline is mandatory, self-hosted telemetry and cache-benefit criteria follow their selected profiles, and all runtime/child/context stages are baseline obligations. R-P1/R-P2 apply only to selected enabled cache classes; baseline isolation, correctness, outage and bypass checks remain mandatory. Failed or unqualified classes stay bypassed without turning their measurements into passing evidence. Unknown applicability rejects. [Focused delivery fixtures](fixtures/implementation.json) reject missing/duplicate owners, future-owner exits, incomplete exits, legacy lists and weakened release closure. These are metadata checks, not runtime evidence.

Foundation work can start under the selected specification. Early deployed slices use the [application integration harness](behavior/installation-and-upgrades.md#development-slice-integration-trials) with real implemented component boundaries and separately declared fixture setup. Full-baseline release/plan validation remains unchanged; those trials cannot prove complete product installation or activation. Agent-dependent work first needs its exact feasibility mapping; production support, representative quality, deployment inputs and operational qualification remain open as described in [implementation-entry guidance](behavior/qualification-and-delivery.md#implementation-entry-and-evidence-ownership).

## Public-web research — edition 1.9

[Public-web behavior](behavior/public-web-research.md) and [official evidence](research/public-web-evidence.md) define vendor-documentation-first routing, five Tavily remote MCP tools, public-only input and generated-report verification. IntegrationProfile.public_web_policy uses the strict PublicWebPolicy definition; exact semantic tool bindings, finite argument/output limits and qualified pricing are deployment inputs. The sole role catalog permits public-web and public-web-research without making them mandatory research-skill dependencies.

[Synthetic public-web fixtures](fixtures/public-web.json) and [read-only predicates — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) check binding/classification, policy bounds, optionality, quoted ceilings, Research grants and declared unknown-outcome accounting. They do not prove live disclosure classification, signatures, DNS/redirect containment, vendor controls, billing or termination. PW-01–PW-16 and Q-PUBLIC-WEB/Q-PUBLIC-WEB-RESEARCH remain not-run. Delivery ownership and profile-specific release applicability are in the existing implementation catalog. No public API route, runtime service or external deployment is added.

## Administrator tools and connections — edition 1.10

[Behavior and UI contract](behavior/administration-and-connections.md), [interactive design preview — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) and [official evidence](research/administration-and-connections-evidence.md) replace separate Atlassian accounts and the unimplemented REST Jira writer with one service principal and governed agent-facing MCP operations. Background API acquisition/ACL synchronization remains purpose-scoped under that principal. Native app/bot/workload exceptions remain explicit.

The complete admin inventory includes unadmitted, disabled, unavailable and revoked entries. Identity/connection resources, write-only credential ingestion, browser OAuth, explicit anonymous auth, private submissions and generation-checked availability extend the existing API. Kubernetes Secrets alone hold baseline credentials; PostgreSQL holds metadata and stable-ID availability. Broader authority still requires reviewed configuration/admission.

[Administration fixtures](fixtures/administration.json) and [read-only predicates — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) cover declared authorization, race, recovery and inventory invariants. ADM acceptance records and Q-ADMIN-CONNECTIONS are runtime obligations, not passing evidence from these fixtures. No application UI/backend, provider assignment or infrastructure has been built here.

## Separate knowledge and memory — edition 1.11

The existing [knowledge and memory behavior contract](behavior/knowledge-retrieval-and-memory.md) now owns separate Knowledge and Memory service/database boundaries. Application, Knowledge and Memory have independent logical databases, roles, migration ledgers, pools, artifacts and publication sequences; a shared physical PostgreSQL HA cluster remains permitted. Shared WAL/PITR and availability limits are explicit. [Research and license evidence](research/knowledge-memory-evidence.md) records the commercial-use eligibility of PostgreSQL/pgvector and explains why no commercial graph engine or memory framework is required.

C-30 owns Memory; C-31/C-32 are distinct retrieval/submission MCP profiles over the same policy. Ordinary agent roles get memory-read only; explicitly enrolled contributors may submit candidates and poll durable receipts. Admission, eligibility, verification and per-index readiness remain separate. Complete model-input manifests, immutable foreign evidence references, nonreusable owner-authorization decisions, domain-specific cuts, deny-first lifecycle and protected restore journals replace shared-database assumptions. Ordinary recall uses exact/lexical/dense retrieval, RRF k=60 and bounded SQL traversal within one combined three-second/1,500-default-token allowance (3,000 maximum).

EvidencePack advances to version 4 and `hybrid-domain-aware-v4`; CacheEnvelope/key namespace advances to version 3. New domain/database/MCP/model/authority shapes replace unimplemented contracts in place, with no compatibility aliases. Document edition is independent of wire versions. Main agent, memory extraction and memory embeddings are independently configured documented candidates, with operator-supplied routing keys and no fallback; the 1,024-dimensional embedding transform requires qualification.

[Memory fixtures](fixtures/memory.json) and the read-only [memory validator — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) cover authority, idempotency, lineage, causality, domain cuts, stale publication/projections, revocation, restore and aggregate model/context/database limits. They model declared invariants; they do not implement services, prove cryptography, execute SQL or qualify model quality. M-19–M-25 and Q-MEMORY remain not-run; W-01 first owns database isolation and W-05 first owns the new memory obligations. All application delivery remains not-started. Historical evidence in the validation report and source-coverage register is retained as historical.

## Task continuity — edition 1.12

[Within-task context management](behavior/agent-execution-and-skills.md#within-task-context-management) owns the lifecycle, checkpoint/proposal boundary, mandatory compiler stages, budgets and recovery semantics. [Context policy](context-policy.json) provides initial design defaults through `DeploymentProfile.spec.task_context`. Domain schemas, internal OpenAPI and capability profiles bind the task-context and evidence-artifacts operations. Full manifests remain server-owned; the SDK coordinator receives a bounded manifest view with an atomic context/progress revision pair.

[Research evidence](research/agent-context-management-2026-10-25.md) records pinned sources and adopt/defer/reject decisions. `context_validation.py` and `fixtures/context.json` add synthetic admission, lineage, authorization, accounting, overflow and mandatory-stage controls. CTX-01–CTX-09 belong to W-04; CTX-10–CTX-11 strengthen W-05 memory tests. Q-CONTEXT retains the existing Q-AGENT-RUNTIME conformance/authentication gate. All delivery/runtime statuses remain not-started/not-run; protected continuation records follow the edition 1.17 SDK integration contract.

## Whole-package coherence review

Historical edition 1.12 made steering discoverable through the existing Case/Event reload flow, supplied the Memory Service's private governance routes and reused canonical cross-domain evidence references. Its native snapshot and optional-hook decisions were superseded by edition 1.16: checkpoint reconstruction and mandatory trusted compiler stages are now the sole path. Synthetic temporal tests use committed intervals and sealed cuts instead of timestamps or ID ranking. The administrator preview embeds the current capability inventory and the validator rejects drift. See the current validation report for review coverage and unexecuted runtime gates.

## Nebius workload identity — edition 1.25

[Workload identity](behavior/nebius-workload-identity.md) and its
[evidence register](research/nebius-workload-identity-2026-11-01.md) select Python
SDK federation for eligible external workloads and attached identity for native
Nebius VMs. Public preview, external-issuer eligibility/JWKS rotation, exact
claims, effective permits, project/task authorization and token renewal are
separate gates. Destination-specific credentials and human SSO retain their owners.

`NebiusWorkloadIdentityBinding`, the required (possibly empty)
`DeploymentProfile.spec.nebius_workload_identity_bindings` inventory, optional
`ServiceBinding.workload_identity_binding_id` and nullable required
`CredentialConnection.workload_identity_binding_id` close configuration metadata.
The ServiceBinding selector is for the registered read-only `site` /
`nebius-iam-v1` adapter and is required when that profile is selected. The schema
and reference checks reject a missing binding or a different profile using it.
Effect, bootstrap, recovery and publisher owners select
their separate purpose-specific inventory entries under their own authorization.
Other connection profiles have a null Nebius binding. Tokens are not SecretRefs.
These changes amend the unimplemented schema in place without legacy aliases.
Synthetic [fixtures](fixtures/workload-identity.json) and
[checks — excluded source artifact](../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md) prove shapes and configuration relations
only. WI-01–WI-10 and Q-WORKLOAD-IDENTITY remain not-run; delivery stays not-started.
