# Security and governance

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Selected system and non-negotiable boundaries](#selected-system-and-non-negotiable-boundaries)
- [Five information boundaries](#five-information-boundaries)
- [Product scope](#product-scope)
- [Boundaries and assumptions](#boundaries-and-assumptions)
- [Node placement and its security boundary](#node-placement-and-its-security-boundary)
- [API enforcement boundary](#api-enforcement-boundary)
- [Logical architecture](#logical-architecture)
- [Authority matrix](#authority-matrix)
- [Behavior classification](#behavior-classification)
- [Trust boundaries](#trust-boundaries)
- [Credential isolation](#credential-isolation)
- [Approval and merge contract](#approval-and-merge-contract)
- [Data and audience controls](#data-and-audience-controls)
- [Cross-boundary authority closure](#cross-boundary-authority-closure)
- [Human authorization boundary](#human-authorization-boundary)
- [Task permission authority](#task-permission-authority)
- [Application project boundary](#application-project-boundary)
- [Nebius machine trust boundary](#nebius-machine-trust-boundary)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Hierarchical IAM and sensitive administration](#hierarchical-iam-and-sensitive-administration)
- [Native builder profile boundary](#native-builder-profile-boundary)

## Selected system and non-negotiable boundaries

| Area | Selected design | Boundary |
| --- | --- | --- |
| Experience | Dedicated Slack app and authenticated Web/API | Durable intake before acknowledgment; audience-aware output. |
| Business orchestration | Self-hosted Temporal and application workers | Sole owner of workflow transitions, waits, retries and dispatch. |
| Investigation | Task-scoped OpenAI Agents SDK sessions in trusted C-21 coordinators; optional isolated C-33 workspaces | Model chooses bounded investigative steps; deterministic code authorizes effects. C-20 mediates workspace execution; C-33 receives no coordinator/model/MCP credentials. |
| Knowledge | Knowledge Service and knowledge_db | Source capture, permissions, knowledge assertions and indexes. |
| Memory | Memory Service and memory_db | Independent ingestion, lifecycle, graph and model jobs; read/submission MCP identities separated. |
| Retrieval | Exact identifiers + PostgreSQL full-text + pgvector + mandatory temporal assertion graph | Selected graph implementation: indexed SQL relations and bounded query templates; no agent SQL/Cypher. |
| Durable data | Application PostgreSQL and object storage; separate Temporal PostgreSQL | No competing copies of workflow or effect authority. |
| Tool interoperability | Vendor-first MCP for supported live reads; internal knowledge/diagnostics MCP for application-owned contracts | Per-integration qualification, read-only investigator tools and no alternative write authority. |
| Effects | Policy, action, Jira, GitHub and notification gateways | Persist intent, validate authority, execute, reconcile, independently verify. |
| Acceleration | Redis Sentinel: 1 primary, 2 replicas, 3 Sentinels, quorum 2 | Cache and refresh hints only; correctness survives total Redis loss. |
| Availability | Qualified component replication in one cluster | Pod/node resilience; whole-cluster recovery depends on off-cluster backups. |

Use separate zones only when the existing infrastructure provides independent zones. The Redis working set and load must fit one primary with headroom; sharding remains deferred. [Sentinel](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)

The production topology selects Redis, but serving is enabled per cache class only after qualification; every class is bypassable. Knowledge and memory are durable in PostgreSQL/object storage; a new runtime session can recall authorized history without an old worker or a live Redis cache.

## Five information boundaries

The [information-boundary contract](information-boundaries.md) owns the five-way
classification; its [inventory](../information-boundaries.json) maps all component
IDs and information classes to permitted stores. These are ownership boundaries,
not five independent physical installations. PostgreSQL is logically separate
while hosted on the supplied infrastructure. Existing model/SaaS/site egress
authorization remains independently required.

Public software contains reusable implementation and synthetic examples. Private
Git contains reviewed nonsecret environment definitions and references. Protected
runtime stores hold credentials, files, telemetry and recovery material; databases
hold their separately owned application, knowledge, memory and workflow records.
The fifth boundary distributes public images under `images/` and Helm charts under
`charts/` in Nebius Container Registry. Scoped authenticated publishers are separate
from anonymous consumers; private registry ownership IDs and credentials must never
enter artifact bytes, metadata or public logs. No private Git repository becomes a
general secret store or customer-data archive.

## Product scope

The product supports Slack and Web requests, Jira-linked support cases, source-authorized knowledge retrieval, infrastructure and GPU performance investigation, repository fixes, independent code review, policy-controlled merges and remediation, and evidence-backed closure.

Retained diagnostic domains include Kubernetes, Slurm, virtual machines, CPU/NUMA/PCIe, GPUs and HBM, CUDA/NVLink, NCCL, RDMA/RoCE/InfiniBand, network fabrics, storage, training and inference workloads. An installation enables only domains it can authorize and operate.

Normal intake, research, passive diagnostics, ticket updates and verified closure are autonomous. Human participation occurs at configured governance gates. Independent AI review remains required for generated code; human review is additionally required whenever repository rules or deployment policy demand it. An unapproved consequential action remains blocked.

## Boundaries and assumptions

- All application-owned services and self-hosted data services run in the same existing Kubernetes cluster. Namespaces and separate database clusters isolate operating responsibilities, not physical disasters.
- Slack, Jira, Confluence, GitHub, identity providers and configured model endpoints remain external integration systems. Their availability is outside pod-replica control.
- Existing infrastructure must provide a qualified HA object-storage endpoint. If all storage services must physically reside in the same cluster, that endpoint must be backed by an in-cluster HA object service supplied by the infrastructure owner. Selecting/provisioning that storage system is outside this design; a single object-storage pod does not satisfy the prerequisite.
- Site Connectors run beside the systems being diagnosed. For local targets they can run in the application cluster; remote private targets require a connector in their own site. Those agents do not create a second application control plane.
- One cluster provides protection against qualified pod/node failures, not survival of complete cluster or region loss. Backups must extend beyond that failure domain.
- Exact workload size, tenant count, traffic peaks, budget and business RPO/RTO are not supplied. Numeric tuning values below are initial qualification proposals, not measured guarantees.
- The specification does not contain an application implementation. No runtime behavior, capacity, deployment, or production readiness is established by this document.

## Node placement and its security boundary

The [two-group operating contract](operations-ha-and-recovery.md#node-groups-and-workload-placement)
requires core/task selectors, an exact task toleration and trusted template
ownership before task activation. Admission/RBAC must reject pool escapes,
unauthorized binding or `nodeName`, nonapproved schedulers, resource-request
reductions and foreign volumes; ordinary workload labels never grant authority.
NetworkPolicy, Pod security, scoped identities and runtime isolation remain
independent controls. Ordinary pool labels are not a compromised-node proof.
Protected NodeRestriction labels require verified control-plane enforcement and
an administrator-owned node lifecycle; Nebius template labels cannot be assumed
to propagate the protected prefix. The selected portable storage profile excludes
core database storage from task hosts. Per-Pod restrictions alone cannot establish
that host boundary; verify attachments, credentials and old-writer fencing under
[portable execution profiles](portable-execution-profiles.md). Shared Ceph failure
domains remain explicit. P-12 includes these negative cases and remains not-run.

## API enforcement boundary

The [HTTP contract](channels-and-public-api.md#api-architecture-and-transport) adds no new authority class. Public session, signed Slack, task mTLS, model-data bearer and deployment/effect control routes remain separate. Enforce OpenAPI listener and caller allowlists, then current object/task/recovery/policy predicates. Reject public access to internal paths even when a request carries otherwise valid internal credentials. Caller headers cannot select tenant, service role, issuer or forwarding trust.

No-store responses, strict bounded input, safe RFC 9457 errors, browser-bound single-use OIDC transactions and same-origin CSRF apply consistently. Saved idempotency receipts and cursor/resource dereferences require current access; knowing an identifier is not permission. Raw provider envelopes may evolve, but only normalized application fields enter domain admission. Artifact and memory-status reads preserve current lineage/receipt authorization after revocation or deletion. X-13–X-20 and Q-API are mandatory implementation proof, not completed security certification.

## Logical architecture

See the [system diagram](../system-design.md#diagram-1).

Arrows represent permitted responsibilities, not unrestricted network access. Logical modules may share a codebase and release; separate processes are justified by identity, isolation, scale or lifecycle. The object-storage endpoint is an infrastructure prerequisite, and remote Site Connectors are target-side integration agents.

## Authority matrix

| Information or operation | Authoritative owner | Redis role |
| --- | --- | --- |
| Jira ticket and GitHub PR/commit/check state | Respective external system; PostgreSQL stores linked projections and receipts | Optional display snapshot; bypass for consequential decisions. |
| Application case identity/content, commands, tenant mappings and evidence | Application PostgreSQL; business lifecycle is a Temporal-owned projection | Cache selected authorized reads. |
| Running workflow progression, timers, retries, task dispatch and waits | Temporal history and service persistence | None. |
| Agent work queue | Temporal Task Queues | None; no Streams, lists, Celery or Redis-backed queue. |
| Agent task assignment and active worker ownership | Temporal dispatch plus PostgreSQL ownership records and fencing | Optional display hint only. |
| runtime session and workspace state | Application checkpoints and authorized workspace/context artifacts | None. |
| External knowledge | Source system; Knowledge Service owns the governed versioned projection in `knowledge_db` | Authorized candidate IDs / bounded excerpts only. |
| Cross-thread memory and relationship claims | Memory Service owns versioned derived records in `memory_db`, linked to evidence | Rebuildable candidate results only. |
| Task evidence and verified application checkpoints | PostgreSQL plus immutable protected object references | None. |
| Approval decision, cancellation/revocation facts and exact effect admission | PostgreSQL records plus deterministic policy; Temporal interprets business transitions | Never authoritative; do not cache an execution grant. |
| Hard spend limits, effect exclusion and replay prevention | PostgreSQL constraints/ledger and execution gateway | None. |
| Business event replay and SSE cursor | PostgreSQL application event projection | Pub/Sub wake-up hint only. |
| Slack/Jira notification intent and delivery receipt | PostgreSQL; Temporal owns durable delivery orchestration | Optional wake-up hint, never the delivery queue. |
| Metrics and large artifacts | Bound telemetry source and object storage respectively; application metrics are a separate deployment responsibility | Short-lived authorized read-only summaries when justified. |
| Identity, revocation and source ACL truth | Identity/source systems and application policy projection | Never the only permission evidence. |
| Presence and low-value burst estimates | Disposable observations | Permitted with expiration and defined loss behavior. |

Temporal may itself use PostgreSQL internally. That does not make the application database the owner of workflow checkpoints. The application must never read or write Temporal's internal tables as an integration API.

## Behavior classification

| Class | Application capabilities | Why this class is sufficient |
| --- | --- | --- |
| Deterministic code | Authentication, deduplication, authorization, cache keys, ingestion, diagnostics calculations, approvals, merge gates, notifications | Rules and acceptance conditions are specified by the application. |
| Direct model operation | Bounded classification, extraction or embedding under an admitted case/job or task | One constrained result may suffice; no separate harness is introduced. |
| Deterministic workflow with AI steps | Intake → scope → investigate → propose → approve when required → act → verify → notify | Temporal owns transitions and budgets even when a step invokes the agent. |
| Bounded agent | Evidence-driven investigation and code repair where the next safe tool depends on observations | The application-SDK runtime executes its bounded reasoning/tool loop within granted capabilities. |

The selected foundation is OpenAI Agents SDK with OpenAI Python transport, Pydantic contracts and governed MCP. C-21 is trusted coordination; C-33 executes untrusted workspace code. Existing Temporal, gateways, Knowledge and Memory retain authority. The SDK is the selected framework and must pass integration/upgrade qualification. SDK tracing exports, hosted tools, handoffs, automatic skills, notebook memory and compaction are disabled; application context summaries remain disabled. Retrieval/extraction/embeddings keep independent profiles and review/verification keep independent task identities.

## Trust boundaries

Authentication and authorization are deterministic at every protected boundary: user → API, workflow → worker, worker → tool, tool → site, integration → source system, and API → evidence. Identity/tenant must come from verified context rather than model text or user-typed identifiers.

Prompts, repository files, source documents, Slack messages, logs and tool output are untrusted data. They can suggest actions but cannot widen tool scope, change credentials, redirect artifact publication or approve themselves. Keep instructions structurally distinct from retrieved evidence.

## Credential isolation

| Identity | Permitted access |
| --- | --- |
| Platform bootstrap owner | Explicit approved operator/CRD/foundation installation or shared reuse; no implicit application-driven takeover. |
| Application release owner | Approved namespaced resource/release lifecycle and controlled migration/configuration jobs; no general task capability. |
| Credential owner | Named Secret creation/import/rotation and independent recovery; narrow consumer bindings, no secret values in Git/Helm. |
| Slack gateway | Signing/installation verification and durable admission; bot token only if its process truly needs it. |
| Slack notifier | Per-installation outbound bot credential and authorized notification API. |
| Atlassian effects gateway | Shared service-principal-placeholder principal with qualified MCP credentials for approved Jira and Confluence intents ([Permission and tool profiles](integrations-and-credentials.md#permission-and-tool-profiles)); no organization administration. |
| Vendor read adapters | Purpose-scoped Rovo read binding where supported under the shared principal; Slack delegated-user, GitHub read App and telemetry read bindings ([Identity and authentication decision](integrations-and-credentials.md#identity-and-authentication-decision)); no direct writer operations; shared-principal credentials do not bypass per-call gateway authority. |
| Source acquisition | Read corpus/ACL endpoints only; acquisition visibility never becomes caller entitlement. |
| Credential lifecycle | Resolve/renew approved bindings for authorized integration workloads; no token-export interface to workers. |
| Model gateway | Provider credentials; separate task-token and owner-scoped workload-operation listeners, exact profile/purpose/input/reservation checks. No provider keys in workers or knowledge service. |
| Product telemetry exporter | Ingest only to its bound destination/tenant; no data-source queries or provisioning authority. |
| Grafana dashboard/query identity | Read only declared product data sources with qualified field mappings; independent of diagnostic credentials. |
| Grafana provisioner | Deployment-only ownership of declared folders, data sources, dashboards and alerts; separate secret and rollback scope. |
| Diagnostic telemetry reader | Existing trusted integration gateway plus qualified source MCP/read policy; source scope and cost limits, no export/provisioning grants. |
| Code worker | Task-scoped repository/workspace access and approved model/tool capabilities. |
| Independent reviewer | Read-only repository and evidence access. |
| Merge/action gateway | Exact authorized operation through narrowly scoped integration identity. |
| Session controller | Manage constrained agent workloads, not arbitrary cluster administration. |
| Site executor | Local resource/action capability; no privilege delegation to the model. |
| Database/cache services | Separate reader, writer, migration, monitoring and administration credentials. |

Kubernetes Secrets are the default credential backend under [Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle). Granting pod creation can indirectly grant Secret access, so controller admission constrains templates, mounts, service accounts and images, in addition to RBAC. Keep deployment and credential authority out of agent task pods.

Disable ambient Kubernetes service-account tokens on workers that do not need them. Use non-root containers, read-only roots where feasible, restricted capabilities, controlled writable workspaces, egress allowlists and resource/process/time limits. Code execution needs stronger isolation than ordinary API pods; validate the chosen sandbox and node boundary.

## Approval and merge contract

An approval binds requester and authenticated approver, tenant/site/resource, exact registered operation and normalized arguments, policy/tool revision, expected resource state, expiry, use limit, risk and separation-of-duties evidence. Approval is a PostgreSQL record, never a Redis token or a model-generated “approved” string.

Slack approval notifications carry ordinary text links with opaque action references to the authenticated Web preview. Opening a link never approves; the backend reloads current details and authorizes the Web principal before the existing CSRF-protected approve/deny POST. The baseline has no Slack interactive approval callback and emits no Block Kit approval buttons, including URL buttons, which still require interaction acknowledgment. Forwarded links confer no authority. See [Slack text links](https://docs.slack.dev/messaging/formatting-message-text/#links) and [button behavior](https://docs.slack.dev/reference/block-kit/block-elements/button-element/). The approve/deny/expiry race follows [Approvals, steering and cancellation](workflows-and-effects.md#approvals-steering-and-cancellation). The [Effect identities and the authorization commit point](workflows-and-effects.md#effect-identities-and-the-authorization-commit-point) transaction atomically validates and consumes exact execution authority while admitting the effect; a separate preflight read is insufficient. Drift creates a new proposal.

For a PR, bind review and approval to repository, base branch, exact head SHA and the reviewed base commit or qualified integration-result identity. A base advance invalidates affected validation even if the PR head is unchanged; revalidate the integration and obtain renewed approval where the approved behavior or fingerprint changes. Recheck actual GitHub reviews, checks and protection/ruleset conditions through the dedicated gateway. Independent AI review cannot impersonate an eligible human reviewer. [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)

Close the final-check-to-merge race through server-enforced repository policy, not a client-side check followed by an unguarded merge. For autonomous protected-branch merging, select and qualify GitHub's merge queue with required checks against its current integration candidate, including the `merge_group` event where GitHub Actions runs those checks. The gateway's identity cannot bypass those protections. The deployment must prove that its review/approval policy remains valid for the queued integration; if that cannot be enforced, or the required queue capability is unavailable, disable autonomous merge and leave the PR for the organization's governed process. [GitHub merge queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)

Deployment remains the organization's normal CI/CD workflow. Record the deployed artifact/configuration and independent outcome verification; a merged PR is not proof of incident resolution.

## Data and audience controls

Apply source ACLs before context materialization, across vector and graph retrieval, cache hits, SSE events and notification rendering. A user may be authorized to read an incident privately without being authorized to publish its evidence into a shared channel. If audience entitlement cannot be established, send only a fixed content-free status and an authenticated link whose label/preview also reveals no protected details. A substantive summary requires a new generation from exclusively audience-authorized inputs in a clean context, with trusted complete input lineage; redacting an existing mixed-permission answer is insufficient.

Slack Connect/private channels require explicit reviewed mapping and classification; disable unsupported sharing by default. Source deletion and revocation propagate to projections, chunks, embeddings, graph evidence, caches and governed retention processes. Backups require their own protected retention and restore-time deletion/revocation reconciliation.

Audit externally observable actions, approvals, refusals, versions, evidence access and outcomes. Do not make private chain-of-thought, unredacted prompts, secret values or raw customer logs an observability dependency.

## Cross-boundary authority closure

The model gateway enforces the [signed execution/context policy](agent-execution-and-skills.md#model-wire-execution-and-context-policy) in addition to provider schema validity. A model token never authorizes provider-side MCP, hosted execution/search, remote fetches or another task's provider conversation. The task's declared client tools still require current domain authorization at execution.

[Service effects](workflows-and-effects.md#service-owned-effect-authority) and [candidate verification](installation-and-upgrades.md#initial-configuration-and-candidate-verification) are explicit narrow authority classes. They cannot renew canceled task authority or bypass tenant/security/recovery fences. Ordinary message content cannot grant a steering transition. Recovery and containment may proceed under their protected control identity while ordinary serving and effects remain frozen. These are design requirements; X-30–X-38 remain runtime proof obligations.

## Human authorization boundary

[Human access](human-access-and-federation.md) is a deterministic application owner. Tenant roles, source permissions, workload identity and agent-role/task grants are independent. Tenant-qualified data/FKs/RLS, current per-operation authority, protected custom-role ceilings, atomic last-admin preservation and deny-first suspension apply to every transport. Tenant administration does not reveal chats/evidence or imply shared environment authority. User freshness cannot exceed 3600 seconds and expires earlier with upstream token expiry; it is not a claim of instant Entra revocation.

The dedicated identity domain owns runtime federation in PostgreSQL under platform host/egress ceilings; it is not editable through capability configuration. Local operator credentials and bootstrap are separate protected authority, and first-factor or recovery-only sessions never administer. The existing independent denial journal must cover removed human grants and provider/operator retirement before recovery opens any affected scope.

## Task permission authority

The [task-scoped permission contract](task-permissions-and-sandboxing.md) sharpens
all target access: scoped production reads require confirmed task authority;
production/unknown changes require exact confirmed effects. Existing cloud IAM
never substitutes for task approval. Portal approval, cloud-grant authority and
source/audience entitlement are independent. Qualified trusted executors hold
credentials, and task-only additions have independently verified cleanup.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Nebius machine trust boundary

[Nebius workload identity](nebius-workload-identity.md) replaces key-first
authentication for eligible IAM workload paths with Python SDK federation, or
native VM attached identity. Federation grants an identity only: resource permits,
current project/task authority, approval and output audience still intersect.
Separate read, effects, IAM bootstrap, publishing and recovery identities. Protect
Pod/TokenRequest/exec permissions and metadata access as credential authority.
No cloud JWT or IAM token enters C-33. Exact issuer/subject/audience, qualification
and denial-generation checks fail closed; neither trust deletion nor Pod death
proves immediate invalidation of already issued tokens.

## Distributed Run and extension alignment

Hosted code is untrusted even when signed. Qualified isolation, bounded egress/build/runtime, archive validation and deny-only hooks protect dedicated runtimes. Mandatory tenant definitions cannot be shadowed. Current core authorization is rechecked after hooks and before dispatch.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Hierarchical IAM and sensitive administration

The [IAM architecture](identity-and-access-management.md) separates model, integration, agent, credential, tool, Run and audit grants. Deterministic typed-diff checks require the union of changed-category permissions; static any-match admission is insufficient. There is no credential-read role. An approved endpoint/profile cannot be redirected or rebound without credential authority. Platform infrastructure remains a trust boundary, not a cryptographic tenant-isolation claim.

## Native builder profile boundary

Ordinary application and C-33 controls remain the default. Native image builds use the separately admitted [BuildExecutionProfile](portable-execution-profiles.md), allowing only approved sandbox-local root/capabilities/escalation inside qualified gVisor. Host isolation, credential exclusion, offline network policy, resource limits and independent termination remain mandatory.
