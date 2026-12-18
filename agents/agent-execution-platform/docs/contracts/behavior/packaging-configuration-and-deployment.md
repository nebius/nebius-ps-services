# Packaging configuration and deployment

> Selected installation amendment: [one ASA/AEP product chart](product-installation.md),
> exclusive Helm/Flux ownership and finite product lifecycle Jobs. Earlier component
> chart IDs and evidence below await coherent compiler/catalog consolidation.
>
> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Ownership and publication matrix](#ownership-and-publication-matrix)
- [Proposed public repository and release artifacts](#proposed-public-repository-and-release-artifacts)
- [Proposed customer private deployment repository](#proposed-customer-private-deployment-repository)
- [Declarative configuration contract](#declarative-configuration-contract)
- [Configuration delivery and authority](#configuration-delivery-and-authority)
- [Apache-2.0 and the publication boundary](#apache-20-and-the-publication-boundary)
- [Component, package and release inventory](#component-package-and-release-inventory)
- [Placement in release-owned workload templates](#placement-in-release-owned-workload-templates)
- [Container images and chart families](#container-images-and-chart-families)
- [Image and chart implementation standard](#image-and-chart-implementation-standard)
  - [Knowledge read facade deployment](#knowledge-read-facade-deployment)
  - [Local chart archive inspection boundary](#local-chart-archive-inspection-boundary)
- [Registry, release and signature contracts](#registry-release-and-signature-contracts)
  - [Compatibility evidence binding](#compatibility-evidence-binding)
- [Publication sequence and Nebius example](#publication-sequence-and-nebius-example)
- [Defaults, settings and value resolution](#defaults-settings-and-value-resolution)
- [Helm release ownership and deployment tool](#helm-release-ownership-and-deployment-tool)
- [Kubernetes Secrets and credential lifecycle](#kubernetes-secrets-and-credential-lifecycle)
- [Installation stages and readiness contract](#installation-stages-and-readiness-contract)
- [Upgrade classes and compatible active releases](#upgrade-classes-and-compatible-active-releases)
- [Rollback, recovery and uninstall](#rollback-recovery-and-uninstall)
- [Automated boundary and publication checks](#automated-boundary-and-publication-checks)
- [Alternatives, operational ownership and revisit conditions](#alternatives-operational-ownership-and-revisit-conditions)
- [API configuration qualification](#api-configuration-qualification)
- [Observability lifecycle and configuration](#observability-lifecycle-and-configuration)
- [Separate domain database and memory profiles](#separate-domain-database-and-memory-profiles)
- [Context compiler release policy](#context-compiler-release-policy)
- [Task runtime credential and execution boundary](#task-runtime-credential-and-execution-boundary)
- [Dynamic project execution ownership](#dynamic-project-execution-ownership)
  - [Local ownership normalization foundation](#local-ownership-normalization-foundation)
  - [Project lifecycle controller](#project-lifecycle-controller)
- [Nebius workload identity packaging](#nebius-workload-identity-packaging)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Customer build/publication tooling — edition 1.34](#customer-buildpublication-tooling--edition-134)
- [Native builder profile boundary](#native-builder-profile-boundary)
- [Temporal server implementation selection — 2026-12-04](#temporal-server-implementation-selection--2026-12-04)
  - [Protected immutable startup policy](#protected-immutable-startup-policy)
  - [Initial frontend authorization surface](#initial-frontend-authorization-surface)
  - [Implementation and qualification boundary](#implementation-and-qualification-boundary)
- [Deployment ownership observation — 2026-12-04](#deployment-ownership-observation--2026-12-04)
- [Fixed Knowledge and Memory installation custody](#fixed-knowledge-and-memory-installation-custody)

## Ownership and publication matrix

Classify artifacts by content and intended consumer, not simply by filename or whether a repository is private. Private Git is neither a runtime database nor a secret store. The [five-boundary inventory](../information-boundaries.json) and [handling contract](information-boundaries.md) consolidate ownership and environment rules.

| Material | Public product repository | Customer private deployment repository | Runtime or distribution destination |
| --- | --- | --- | --- |
| First-party API, UI, workflows, controllers, gateways, connectors and agent-development source | Complete Apache-2.0 implementation | Release references only | Immutable signed public images; optional private mirrors. |
| Python scripts, installer, configuration compiler and migration tooling | Complete Apache-2.0 implementation | Declarative parameters only | Pinned release tools/jobs. |
| Reusable skills, role definitions, diagnostic procedures and tool implementations | Public reviewed source, fixtures and provenance | Select capabilities and supply approved customer parameters | Verified read-only role subsets. |
| Generic Helm templates, schemas, example values and operating profiles | Public; no customer-specific values | Customer/environment overrides | Packaged public charts in the fifth OCI boundary; rendered Kubernetes resources and validated application settings stay in the selected installation. |
| Built first-party release artifacts | Public source and generic release metadata | Release/digest selections only | Qualified public OCI registry: `images/<image-name>` and `charts/<chart-name>` under the approved public prefix. |
| Registry tenant/project/resource ownership and publisher configuration | Placeholders only; no actual IDs or derived private paths | Nonsecret publisher infrastructure binding, separate from customer application inputs | Scoped publishing credentials in protected stores; anonymous consumers receive only public artifact locators. |
| PostgreSQL migrations, graph predicates and generic data contracts | Public source and migration checksums | Pin the compatible release; no private schema fork | Controlled database migrations. |
| Customer identities, domains, storage classes, sizing and integration mappings | Synthetic examples only | Actual nonsecret values | ConfigMaps or active configuration registry. |
| Tenant, site, channel, project and repository authorization policies | Generic schema and deny-by-default examples | Actual approved allowlists, grants, budgets and approval requirements | Immutable validated revisions with current denial overlays. |
| Customer-specific procedural context or confidential runbooks | Generic procedure implementation only | Classified declarative parameters or approved source references | Governed knowledge access; no hidden private product implementation. |
| Model/embedding profiles and source selections | Generic schema and public examples | Approved nonsecret bindings, residency, limits and qualification references | Validated runtime configuration. |
| Passwords, API/OAuth tokens, TLS private keys, signing/codec keys and sensitive settings | Never | Secret names/key references only | Namespace-scoped Kubernetes Secrets by default; narrow trusted consumers. |
| Tickets, Slack messages, approvals, action receipts and customer evidence | Synthetic fixtures only | No runtime content | PostgreSQL and protected object storage. |
| Embeddings, database dumps, logs, traces and native/workspace snapshots | Synthetic or explicitly releasable fixtures only | No runtime exports | Protected stores with access and retention controls. |
| Evaluation data | Synthetic or explicitly publishable/licensed datasets | Dataset references and acceptance policy | Controlled private evaluation store when confidential. |
| Backups and disaster-recovery keys | Never | Policies, inventory references and recovery procedures only | Protected off-cluster storage/custody, independent of the failed cluster. |

First-party trusted runtime extensions and reusable public skill implementations belong in the public product. Tenant/project uploads remain private application artifacts, including isolated executable skills and hooks; they are never promoted to public product code by installation. Replace specification's private executable-extension route with public implementations and private declarative bindings. Private configuration cannot introduce arbitrary Python, shell hooks, Helm templates, package dependencies, tool implementations or a parallel trusted skill implementation. Hosted extension installation uses protected object artifacts and database revisions, not executable private-Git configuration. Customer code being investigated remains external task data; this distribution decision neither publishes that code nor grants rights to confidential scripts or documents. If an existing procedure cannot be released, extract a newly authored generic implementation with proper rights and keep its confidential inputs outside the product.

Nonsecret does not automatically mean public. Customer mappings and deployment topology remain private even when they contain no credentials. Conversely, a private repository is not an acceptable place for secret values. Classify a sensitive configuration field as a Secret reference rather than embedding it in a private values file. Large sensitive records remain in governed data stores, not Kubernetes Secrets.

## Proposed public repository and release artifacts

The selected public application root is `agents/agent-execution-platform/` in the
public `nebius-ps-services` repository. Its local checkout is recorded in
[repository bindings](information-boundaries.md#repository-bindings). That root
contains the initial root Python, frontend and independent deployment scaffolds.
The complete tree below remains the target implementation layout; initial tooling
does not establish service behavior or W-01 acceptance. Preserve logical boundaries without requiring one wheel, image or
service per directory. Existing child names, including `src/ai_support/`, remain
unchanged.

```text
agent-execution-platform/
  src/ai_support/
    api/
    slack/
    workflow/
    activities/
    knowledge/
    memory/
    diagnostics/
    policy/
    effects/
    integrations/
    agent_runtime/
    deployment_config/
  frontend/
  site_connector/
  deployment/                     # deterministic validation and phase runner
  skills/                         # reusable skills, roles, references and evals
  schemas/                        # deployment, policy, role and release schemas
  migrations/                     # separately targeted application, knowledge and memory ledgers
  deploy/
    charts/                       # first-party charts
    profiles/                     # generic dev/production defaults
    releases/                     # Helm/Flux release inputs and dependency locks
  tests/
    unit/
    integration/
    deployment_contract/
    upgrade_recovery/
    security/
    agent_evals/
  docs/
    architecture.md
    installation.md
    configuration.md
    private-deployment.md
    upgrades.md
    runbooks/
  pyproject.toml
  uv.lock
  README.md
  CHANGELOG.md
  LICENSE
  NOTICE
  SECURITY.md
  CONTRIBUTING.md
  CODEOWNERS
```

Start with a modular Python application distribution, plus independently installable deployment tooling and a minimal target-side connector where their dependency/trust boundaries justify separate distributions. Share versioned contracts rather than copying validation code. The frontend retains its own package manifest and lock. The skills directory is a content artifact, not a reason to create a Python service per specialist.

| Published artifact | Content and consumer | Release identity |
| --- | --- | --- |
| Python wheel and source distribution | Application modules, public tools and source for developers/builds | Version, source revision, digest, license and dependency lock. |
| Backend image | API, gateway, knowledge and worker entrypoints; separate workload permissions | Immutable image digest; explicit process/role selection. |
| Frontend image | Built static/UI assets and nonsecret runtime-config interface | Digest; no customer credentials or customer build-time values. |
| Agent coordinator image | Pinned Agents SDK, OpenAI Python/Pydantic/MCP packages and trusted Model/tool/workspace adapters | Exact dependency, instruction/tool closure, SDK seam and coordinator image qualification. |
| Trusted integrations image | Application adapter and pinned GitHub stdio MCP executable in a trusted workload | Digest plus upstream executable provenance. |
| Temporal server assembly image | Pinned upstream engine with required ClaimMapper/Authorizer registration | Digest plus upstream source and authorization policy qualification. |
| Site connector image | Narrow remote-site runtime and public diagnostic protocols | Digest and supported control-plane protocol contract. |
| Lifecycle image/tool distribution | Pinned product lifecycle implementation, qualified Helm/Flux interfaces and validators | Complete signed toolchain; no mandatory host installer or apply-time downloads. |
| OCI Helm charts | Generic first-party templates and referenced upstream chart packages | Chart version plus content digest; locked transitive dependencies. |
| Skills bundle | Public skills, references, role catalog and evaluation definitions | Content digest and role/compiler schema versions. |
| Product release manifest | Exact compatible artifacts, toolchain, schema/upgrade constraints and qualification references | Signed immutable manifest digest; product release version is a human label. |
| Supply-chain evidence | SBOMs, license notices, provenance and test evidence | Bound to exact source and artifact digests. |

Build dependencies into images using checked lockfiles. A deployment never downloads an unpinned Python package, MCP server, skill, script or CLI into a running pod. A customer changes runtime configuration without rebuilding the public image. OCI supports chart distribution and digest-based identity; registry tag immutability alone is not sufficient. [Helm OCI registries](https://helm.sh/docs/topics/registries/), [uv locking](https://docs.astral.sh/uv/concepts/projects/sync/)

The signed release manifest pins first-party and third-party charts/images, Python and frontend locks, runner/skills/tool schemas, product lifecycle/Helm/Flux tool versions, supported Kubernetes APIs, PostgreSQL/pgvector/CNPG/Barman versions, Temporal server/SDK/admin-tools/UI/schema/codec versions and Redis/client/chart identities. It records allowed upgrade edges, required migration checksums, active-worker compatibility, external prerequisites and qualification status. No illustrative placeholder or rolling documentation URL is an installable pin.

Public releases contain generic qualification/synthetic evidence. Customer-specific model/profile/source approvals and acceptance evidence stay in private records linked by the private release definition. Private mirrors preserve artifact bytes/digests, signatures and upstream notices; they do not become private product forks. Mirroring into an air-gapped environment still requires checking each component's distribution terms and supplying the complete pinned dependency closure.

## Proposed customer private deployment repository

For the internal Nebius installation, use the existing private `ai-support-agent`
repository on GitLab inside the Nebius network. Keep that repository name and its
existing environment names. Its local checkout is recorded in
[repository bindings](information-boundaries.md#repository-bindings). The tree below
shows the intended configuration layout under that root; it does not claim that
application implementation or deployment has begun.

```text
ai-support-agent/
  clusters/
    dev/
      <platform-bundle>/            # existing generator-owned infrastructure layout
      application/                  # reviewed application configuration only
        release.yaml
        infrastructure.yaml         # nonsecret platform bindings, not provisioning code
        application.yaml
        integrations.yaml
        policies.yaml
        secret-references.yaml
        target-binding.yaml
        values/
        tenants/
        sites/
        repositories/
        knowledge-sources/
        model-profiles/
        role-bindings/
        evaluation/                 # references and policy only
    prod/                           # unconfigured until separately supplied
      README.md
  operations/                       # environment-neutral procedures only
  .ci/                              # pinned verification tool distribution; never bundled
```

Each customer owns its private repository and environment authorization. Dev and Prod may use separate repositories when access policy requires it; no topology depends on a particular Git host. There are no private product `src/`, executable `extensions/` or reusable product `skills/` implementations in this deployment contract. Reviewed generated infrastructure definitions belong to the external platform owner and are excluded from application bundles. An exact checksum-pinned distribution copy of public verification tooling is allowed under `.ci/`; it is never a private implementation fork or runtime payload. References to confidential knowledge are data, not permission to execute repository content as instructions.

Private CI compiles only the selected environment's application directory using an explicit allowlist of nonsecret configuration paths into a signed private configuration bundle. Exclude `.git`, credentials, unrelated files, symlink escapes, generated dumps and executable payloads. Publish it only to a private registry/artifact store and keep its provenance private. The public release, customer configuration and runtime secrets remain distinct artifacts. Workloads receive the smallest selected configuration/role subset, never the entire private checkout or a general Git credential for it.

Treat `release.yaml` and the deployment receipt as detached selection metadata, excluded from the hashed configuration payload. `infrastructure.yaml` under `application/` contains schema-approved nonsecret platform bindings only; actual provisioning artifacts stay in the platform subtree. Build the configuration payload first, then record its digest/signature beside the selected public manifest; do not include a bundle's own digest or signature inside the bytes being hashed. The complete `DeploymentProfile` in [Declarative configuration contract](packaging-configuration-and-deployment.md#declarative-configuration-contract) is the assembled installation input, not a self-referential bundle payload.

The first local provenance verifier authenticates a signature over the existing
`DesiredConfigurationRevision` as exact canonical JSON. Its configuration digest
identifies a separately supplied canonical payload: `DeploymentProfile` with only
`spec.configuration_digest` and `spec.release_manifest_digest` absent. Derive its
validator from the canonical schema; reject either excluded field instead of
stripping it or inserting placeholder values. `ConfigurationTrustPolicy` is an
independent exact repository/environment policy with approved signer/SPKI pairs.
Public release trust is a separate policy instance. One key cannot be attributed
to multiple identities within the configuration policy.

Match expected repository/environment against the signed revision, independent
policy and exactly one payload repository binding. Reject duplicate binding IDs.
An independently supplied deployment identity must match `metadata.name`; an
environment ID is not a deployment identity. The signer name is a policy selector,
not a signed field. Keep private byte snapshots out of representations and errors.
Verification returns immutable bytes and observed schema/content/key/policy/bundle/
verifier identities, never runtime authority. Review identity, commit and proposed
generation remain signed claims requiring their existing admission checks.

This boundary does not authenticate a release/configuration pairing. Later
assembly must invoke both verifiers on original inputs and insert only their
verified digests, then validate the complete profile and shared policy. It cannot
accept caller-created verification records as authority. No loader, service,
database, deployment action or current-Git observation belongs to this verifier.

There is no special provider-specific application mode. An internal Nebius deployment consumes the same schemas and public software as any other customer. Provider endpoints, resource mappings and approved operating policy stay in its private definition.

The [capability administration contract](capability-registration-and-configuration.md) adds reviewed GitHub/GitLab configuration changes to this existing compilation path. Activation binds exact reviewed commit/configuration, ordered desired generation and expected active digest. Only lifecycle workloads activate; admin UI never bypasses private Git. Emergency denials remain immediate database/journal overlays.

## Declarative configuration contract

Required `DeploymentProfile.spec.agent_budget_profiles` supplies strict
`AgentBudgetProfile` records with unique IDs, required exact max_model_calls from
1 through 10000 and parallel-child limits no higher than total children. Model-call
ceilings remain independent of model steps and tool calls. Required `spec.distributed_execution` supplies
`DistributedExecutionPolicy`: release-bounded lifetime graph ceilings and positive
project <= tenant <= global pending-Run limits. `spec.resource_management` remains
the required resource policy. Compile these together with agent/template bindings;
reject missing, duplicate, contradictory or unresolved values without defaults.
These are operator-owned ceilings, not permissions or measured capacity claims.
Run admission retains their exact canonical digests under the
[agent profile contract](platform-and-agents.md#agent-definitions-and-templates).

Validate one canonical schema version. The system contract includes explicit release, installation and Secret bindings. No compatibility alias for superseded fields is required because no implementation was supplied. Reject unknown security-critical fields, unresolved required references and incompatible releases. No hidden legacy aliases or compatibility shims are part of this design.

Illustrative application-level contract:

See `DeploymentProfile` in [domain schemas](../schemas/domain.schema.json).

MCP profile validation rejects unspecified credential modes, wildcard tool exposure, missing resource allowlists, writer credentials on read routes and unqualified protocol/auth combinations. Jira and Slack writer bindings live in their existing integration/notification profiles, not in the investigator MCP list. Secret values remain runtime-only.

This is a proposed custom configuration schema, not a Kubernetes built-in resource or an implemented CRD. Secret references resolve to approved namespaced Kubernetes Secrets by default ([Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle)); an optional external provider must preserve that consumer contract. InstallationSettings supplies explicit operator ownership and optional/site selections. Product artifacts/versions derive from the signed manifest, with no competing arbitrary image/chart override. Values must never fall back to developer credentials or arbitrary URLs from user input.

Redis policy validation rejects an enabled cache class without a matching schema, scope/freshness contract and qualified workload profile. Store recovery-generation identity in protected runtime state, not declarative Git. Validate fleet process/surge limits, all pool/queue/byte bounds, class TTL ceilings, aggregate deadline and fallback reservations together; a field-by-field valid configuration can still exceed the total budget. Qualification references identify evidence, not a claim that illustrative values have been deployed.

## Configuration delivery and authority

1. Public CI builds generic code, images, charts and skills from reviewed source and pinned dependencies, using synthetic fixtures.
2. Customer private CI selects a signed product release, validates desired configuration against that release's schemas, and reviews policy and effective-value differences.
3. The public configuration compiler produces a signed private nonsecret bundle and a deterministic set of per-release values/manifests. Generated files are private outputs, not a second hand-edited source of truth.
4. The selected Helm or Flux owner delivers approved resources; finite product lifecycle jobs enforce explicit phases, migration, configuration import and activation ([Helm release ownership and deployment tool](packaging-configuration-and-deployment.md#helm-release-ownership-and-deployment-tool)).
5. The application records immutable activated configuration revisions and provenance. Every task binds to its image, worker build, runner, role/skills, policy, model and configuration identities.
6. Trusted consumers resolve approved Kubernetes Secret bindings at runtime. Application agents receive task capabilities and scoped data, not deployment/credential administration.

Git owns desired static configuration; PostgreSQL owns validated active revisions and runtime facts. An administrative UI change to a Git-owned setting produces a reviewed configuration change instead of a competing durable override. Immediate audited revocation can narrow access ahead of Git reconciliation. Old configuration and task pins never override a current denial; restoring an old bundle cannot reactivate revoked permissions.

A candidate revision is validated and imported before activation. Ordinary new tasks use the activated revision; only isolated lifecycle verification uses the explicitly bounded [staged candidate grant](installation-and-upgrades.md#initial-configuration-and-candidate-verification). Existing tasks retain their reproducible nonsecurity settings only while shared contracts remain compatible; current restrictions apply at the next protected operation. Material goal, target or permission changes invalidate affected approvals. Private settings cannot disable tenant isolation, evidence lineage, effect receipts, source authorization or independent review.

## Apache-2.0 and the publication boundary

**Selected:** all first-party application source, Python scripts, installers, charts, agent-development source, reusable skills and product documentation are distributed under Apache-2.0. Include the license, appropriate copyright/SPDX information and required notices in source and binary distributions. This replaces the earlier tentative license decision. [Apache licensing guidance](https://www.apache.org/foundation/license-faq.html)

Third-party components retain their own licenses. The application license does not relabel PostgreSQL, Redis, SDKs, chart dependencies, base images, embedded tools or model weights. In particular, Redis 8 and later offer AGPLv3, RSALv2 and SSPLv1 choices; they are not Apache-2.0. Select and document the applicable terms for the exact distributed release, including required source/notices. A literal Apache-only dependency requirement would require a separate stack decision; it is not claimed here. [Redis licenses](https://redis.io/legal/licenses/)

Publication requires provenance and rights review for imported source/skills, a complete dependency/license inventory, and artifact scanning. Existing confidential material is not automatically authorized for open-source release. Keep untrusted contributor jobs separate from privileged release jobs. Public PR CI receives no private repository, customer dataset, production endpoint or deployment credential. Private integration tests run only in trusted customer-controlled workflows and export only reviewed redacted/synthetic evidence.

## Component, package and release inventory

Every component retains one resource owner, controlled job, task-runtime artifact or supplied binding. The following component boundaries feed the selected combined product chart; earlier separate chart IDs remain predecessor implementation references until W-01 updates the catalog, compiler and fixtures together. Different permissions and lifecycle owners require distinct workloads even when images/charts are shared. C-20-created task Pods have no Helm owner.

| Component | Package/release approach | Required configuration and lifecycle owner |
| --- | --- | --- |
| Kubernetes control plane, nodes, CNI/network enforcement, CSI/storage classes, ingress/load balancing, DNS/TLS foundations | Supplied existing platform; provisioning excluded | Platform owner supplies tested interfaces, topology, capacity and cluster protection. |
| Application namespaces and quotas, plus separately owned workload identity/network resources | Foundation chart owns static service namespaces/quotas/default deny; C-02 project-lifecycle owns dynamic project execution namespaces and their policies/quotas; workload charts own service accounts/RBAC/allow policies | Customer supplies namespace and network bindings; platform/application owners approve the boundary. |
| CloudNativePG operator/CRDs | Official operator chart, separately owned dependency release | Pin operator and API schema; explicitly install or bind an existing compatible owner. |
| Barman Cloud plugin and its certificate prerequisites | Official plugin chart in the operator namespace; separately owned | Pin compatible plugin/cert-manager; backup endpoint, retention and Secret references; data/platform owners. |
| Domain PostgreSQL | Shared CNPG cluster release permitted, qualified pgvector image and three logical domain databases | Primary plus two standbys, synchronous policy, PVCs, resources, backup/WAL and separate roles. |
| Application PgBouncer | CNPG Pooler resources | Connection budgets and tenant/session semantics; application/data owners. |
| Temporal PostgreSQL | Separate CNPG cluster release | Separate persistence/visibility databases, credentials, schema jobs, pools/budgets and backups; workflow/data owners. |
| Temporal services | Official Temporal chart with the custom server authorization assembly as a separate release | Frontend/history/matching/internal worker, private TLS/auth/authorizer, capacity and compatible image/admin-tools/chart pair. |
| Temporal UI and codec/decoder support | Optional authenticated UI/decoder deployment; codec library in worker image | Identity/authorization, allowed namespace, retained codec-key references; no public unauthenticated admin endpoint. |
| Temporal namespace, Search Attributes and schedules | Idempotent bootstrap/activation jobs using supported APIs | Names, retention, typed attributes, owners and paused-by-default schedule definitions. |
| Redis/Sentinel | Dedicated release; `redis-ha` community chart is the first qualification candidate | Three data processes plus three Sentinels, quorum two, auth/TLS, writable Sentinel state, AOF/PVCs and client/capacity profile. |
| Web frontend | Public frontend image/application chart | Runtime public URL and nonsecret UI settings; no customer-specific image build. |
| API/SSE and Slack ingress | Backend image, separate deployments | Ingress/session identity, durable intake limits, Slack installation mappings and signing Secret bindings. |
| Outbox relay | Backend process deployment | Database identity, Temporal service binding, bounded claims/retries and shutdown policy. |
| Policy/action/Jira/GitHub writers and notifier | Backend image, separately permissioned deployments | Exact targets, approval/action policy and distinct writer/notification credentials. |
| Application Temporal workers | Combined product chart represents every required active/retained immutable worker build | All required queues, registered operations, concurrency, resources and pinned Worker Deployment Version. |
| Knowledge API and retrieval MCP | Knowledge entrypoints and knowledge_db | Source permissions, knowledge search/graph and independent owner/model bindings. |
| Memory API and two MCP profiles | Memory backend plus separate retrieval/submission entrypoints | memory_db, common Memory policy, separate read/contributor audiences, credentials and quotas. |
| Knowledge source capture and independently owned Memory curation/embedding | Backend Activity worker entrypoints | Source allowlists, profiles, deadlines, generation/lineage and workload budgets; no separate product per pipeline step. |
| Required temporal knowledge and memory graphs | Separate knowledge_db and memory_db SQL tables, migration ledgers and query templates | Domain-local predicates, revisions and generations; no shared graph records or extra graph engine. |
| Agent session controller and trusted model/credential access boundary | Controller and gateway deployments; shared service only where needed | Restricted workload templates, task fencing, runner/model policies and current task or admitted case/job grants; workload-only service operations and task inference share the trusted provider boundary. |
| Trusted SDK coordinator | aep-agent-runner and runtime-content templates | Dedicated core-services Pod per Run/task epoch, exclusive leases, no repository code execution. |
| Isolated execution workspace | aep-task-sandbox and controller adapter | Optional C-33 task-runners Pod per admitted workspace, no coordinator or upstream credentials. |
| GitHub stdio MCP | Pinned vendor binary in `aep-integrations`, inside a dedicated trusted integration workload, outside the code worker Pod | Separate GitHub App Secret and governed adapter; the App key never enters the code worker boundary ([Identity and authentication decision](integrations-and-credentials.md#identity-and-authentication-decision)). |
| Skills and role catalog | Public signed content bundle, approved subset compiler | Mandatory skill/reference closure, exact tool bindings and per-task content digests. |
| Other MCP adapters/servers | Application adapters; pinned VictoriaMetrics/Grafana servers where enabled; hosted vendor endpoints where selected | Per-source read identities, endpoint/tool schema qualification, source/tenant allowlists and denied-write tests. |
| Site gateway and Site Connector | Gateway deployment plus connector image/chart per target site | Site identity, capabilities, target allowlists and fencing; remote sites do not host a second control plane. |
| Product observability | Upstream OTel SDK/Collector and native inputs; configured remote sinks by default | Typed ObservabilityProfile; three signal/query bindings; separate export, query, provisioning and diagnostic identities. |
| Optional observability HA bundle | Explicit VM cluster, distributed Loki/Tempo, Kafka via Strimzi, Grafana and separate CNPG metadata cluster | Separately owned releases, supplied HA object storage, pinned compatible charts/operators; no resources in external mode. |
| Application migrations, policy/config import and verification | Explicit controlled jobs using pinned release images | Migration/checksum ledger, configuration activation and synthetic tests; never run migrations in every replica. |
| Backup/WAL and restore jobs | Operator/plugin resources and versioned runbooks | Separate domain-cluster/Temporal physical streams, object/key recovery and independent denial journal; data/security owners. |
| Object storage, IdP, model/embedding/extraction endpoints, Slack/Jira/Confluence/GitHub | Supplied external-service bindings | Customer identity, data policy, capability/availability qualification and Secret references. |

Prefer official upstream charts for CNPG, Barman, Temporal and VictoriaMetrics; keep product-specific default values and bindings in the public release. Do not fork upstream charts merely to change customer values. Required CNPG fields must be expressible by the pinned cluster chart or first-party typed CR templates before qualification; no silent loss of synchronous durability, backup or pooling settings is allowed. [CNPG charts](https://cloudnative-pg.io/charts/), [Barman installation](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/), [Temporal charts](https://github.com/temporalio/helm-charts), [VictoriaMetrics chart](https://docs.victoriametrics.com/helm/victoria-metrics-cluster/)

The Redis chart candidate exposes auth/TLS/existing-Secret configuration, but that does not prove [main specification](../system-design.md) conformance. Acceptance must prove persisted writable Sentinel identity, primary discovery after restart, TLS address validation, sequential rollout and full-restart recovery. If the candidate fails, stop its release qualification and select one supported chart implementation; do not silently relax the contract or introduce a second cache engine. HAProxy is not required for the selected Sentinel-aware client path. [Redis chart source](https://raw.githubusercontent.com/DandyDeveloper/charts/master/charts/redis-ha/README.md)

Keep deployment and enablement distinct: install Redis in the production composition, but activate each cache class only after its evidence passes. Model endpoints are supplied bindings; the installer does not implicitly provision a GPU/model-serving stack. Hosted MCP code cannot be pinned like a local binary; retain endpoint/catalog evidence and drift tests under [main specification](../system-design.md).

## Placement in release-owned workload templates

The [node-group operating contract](operations-ha-and-recovery.md#node-groups-and-workload-placement)
owns the fixed pool label, task taint and hard selectors. Core, integrations,
versioned Temporal workers, C-21 SDK coordinators, operators and lifecycle Jobs target core. C-33 workspaces are controller-created on the task pool; they are not a Helm Deployment. Render
placement through each selected upstream chart/operator's supported fields and
inspect its final Pods, including hooks, sidecars, backups and retained builds.
Provider-managed node agents have explicit qualified cross-pool exceptions.
There is no new free-form scheduling override in the closed application settings.
CPU requests, not limits, enforce the current Dev/Test task placement ceiling.

## Container images and chart families

**Selected:** upstream vendor artifacts are the default. First-party OCI artifacts support `linux/amd64` initially. An emulated build, successful cross-compilation or an available upstream manifest does not qualify native execution. Public image/chart/evidence downloads are anonymous; publishing is authenticated. Image and chart registries are independent configuration inputs. Direct upstream consumption is the default; mirrors are explicit and preserve bytes and verification requirements.

The [typed packaging catalog](../packaging.json), validated by its [schema](../schemas/packaging.schema.json), owns component-to-workload-to-artifact mappings, chart families, release instances, runtime profiles, ownership and qualification requirements. It contains no executable version pins. Every C-01–C-33 component is covered, including external bindings and content-only components. A logical component is not necessarily one container, and a chart package is not an installed release count. Its runtime profiles plus each workload's entrypoint define the required identity, configuration, secret interface, health, shutdown, writable paths, storage, networking and sizing contract.

| Custom image family | Contents and process boundaries |
| --- | --- |
| `aep-backend` | One application distribution with explicit entrypoints for API/SSE, Slack ingress, relay, knowledge, workflows/Activities, gateways/controllers, effect writers/notifier and lifecycle Jobs. Separate workloads and identities enforce each authority; no all-services process mode. |
| `aep-frontend` | Built UI assets and an unprivileged static server; nonsecret runtime configuration avoids customer-specific rebuilds. |
| `aep-agent-runner` | Trusted Agents SDK coordinator, OpenAI Python/Pydantic/MCP packages and scoped adapters. One admitted root Pod per Run epoch plus isolated concurrent/independent child Pods; role subsets are signed content. |
| `aep-task-sandbox` | Isolated workspace files/tools and one-shot process execution. Controller-created C-33 Pod; no agent loop, SDK session store or gateway credentials. |
| `aep-integrations` | Trusted adapter and pinned GitHub stdio MCP executable. Its vendor credential and child process remain outside runner Pods. Other supported vendor MCP servers use their upstream images. |
| `aep-site-connector` | Narrow per-site connector. Kubernetes sites use its chart; other target sites use an equivalent qualified supervised process. |
| `aep-installer` | Existing distribution name for the deterministic compiler/lifecycle implementation; package it as finite product Jobs/commands with qualified Helm/Flux interfaces. No mandatory host installer, separate wizard or persistent business scheduler. |
| `aep-temporal-server` | Minimal Go assembly importing the pinned upstream Temporal engine and registering the required ClaimMapper/Authorizer. This is an explicit custom-build exception, not an engine fork. |

Temporal's current built-in JWT claim mapping and coarse reader/writer/admin authorization do not express the selected mTLS role separation. A write role includes both ordinary workflow operations and recovery operations. The custom assembly maps verified certificate chains and exact SANs to approved workload identities, namespaces and explicit full-RPC allowlists. Unknown methods, unknown certificates, missing roles and namespace mismatches deny by default. Relay, Activity/workflow workers, observers, release operators and recovery operators receive distinct permissions. Internal server/bootstrap/health/streaming calls have explicit qualified identities and rules; they must not accidentally inherit an external admin path. Every server upgrade reviews the upstream RPC/permission diff and reruns positive internal-operation and negative role tests. Retain upstream UI/admin-tools/schema tooling and Helm chart with the custom server image override. Exact selected-release extension APIs and build support remain gates. [Temporal authorizer](https://github.com/temporalio/temporal/blob/main/common/authorization/default_authorizer.go), [claim mapper](https://github.com/temporalio/temporal/blob/main/common/authorization/default_jwt_claim_mapper.go), [server options](https://docs.temporal.io/references/server-options).

| Product chart profile | Owned resources and release instances |
| --- | --- |
| `aep` central | First-party service Deployments, every candidate/retained worker build, quotas and default-deny policies in the five declared static namespaces. Logical lifecycle and readiness steps remain distinct. |
| `aep` connector | One closed connector-only release per enabled Kubernetes site. |
| `aep` lifecycle | One immutable finite operation/attempt Job release for migration, bootstrap, import, verification, activation or recovery. No business scheduler or polling Deployment. |

Upstream operators and service charts remain separately owned releases. Retained
Namespaces, Lease and protected receipts belong to installation lifecycle custody.
C-20 creates separately leased C-21 runtime Pods outside all chart profiles.

The foundation compiler's required `DeploymentProfile.spec.namespace_quotas`
contains explicit aggregate allocations for `control`, `integrations`, `data`,
`temporal` and `observability`; `namespace_bindings` supplies their exact physical
namespaces. The existing profile-only CLI returns five detached
`namespace_resource_quotas` under the
[canonical compiler contract](../../design.md#static-namespace-quota-compiler--c-02-component-boundary).
Values are caller-supplied deployment policy, never inferred from task counts or
per-workload profiles. Rendering remains unqualified and performs no application
or cluster operation. This component adds no chart or phase engine; the eventual
foundation release retains static quota ownership and must verify actual
admission independently.

The subsequent [offline foundation chart increment](../../design.md#offline-static-foundation-chart--c-02-component-boundary)
packages the declared chart with exactly five Namespaces, five compiled quotas
and five ingress/egress default-deny NetworkPolicies. All fifteen objects retain
`helm.sh/resource-policy: keep`, matching the foundation uninstall-retain policy.
The existing ownership normalizer admits only the two exact namespaced foundation
resource kinds across the five validated namespaces. The release itself remains
in the control namespace. There is no automatic adoption, deletion switch or
PodSecurity policy inference. Offline installed/archive rendering is separate
from actual installation, ownership reconciliation and CNI enforcement.

These six first-party chart families describe the predecessor decomposition. The selected `aep` chart consolidates them while retaining distinct workload identities, narrow RBAC/network allowances and collision-free build/site/operation resources. The controller owns dynamic task Pods; there is no per-task Helm release. Stateful dependencies and shared operators remain separately owned, outside the product chart.

Two predecessor resource groups retain their narrow conditions when the combined catalog is materialized:

- `aep-observability-resources` contains owned Kafka custom resources and explicit provisioning assets. Backend resources render only for `self_hosted`; external-mode provisioning may manage explicitly owned remote Grafana assets but creates no local storage, Kafka or backend workloads. Strimzi owns Kafka Pods; the resources chart owns only its declarations.
- `aep-cnpg-resources` is an exception candidate only after a demonstrated missing field in the pinned upstream cluster chart. Record the field-gap evidence and revise the release-bound catalog to replace the affected cluster/Pooler resource owner. Never install both templates for the same object, silently omit durability/backup/pooling fields or enable the exception as an unreviewed fallback. The baseline catalog intentionally rejects selecting its candidate alongside the existing cluster owners.

Reuse upstream CNPG operator/cluster, PostgreSQL with pgvector, PgBouncer, Barman/certificate prerequisites, Temporal UI/admin/schema tools, Redis/Sentinel and OTel Contrib images. PostgreSQL graph logic and codecs are application schema/library content, not new service images. OTel uses separate node, cluster and export-gateway roles; no OTel Operator is required by the baseline. Redis `redis-ha` is a community chart candidate, not a vendor-official chart. The optional VM/Loki/Tempo/Kafka/Strimzi/Grafana bundle retains separately qualified upstream releases and a separate Grafana CNPG database; Kafka serves Tempo only. Hosted Rovo/Slack MCP, model endpoints, object storage and IdP have no image built or implicitly deployed by this product. Chart maintainer provenance is recorded separately from image provenance. [CNPG image contents](https://github.com/cloudnative-pg/postgres-containers), [OTel Collector chart](https://opentelemetry.io/docs/platforms/kubernetes/helm/collector/).

## Image and chart implementation standard

### Knowledge read facade deployment

C-17 owns two explicit baseline workloads in the existing backend image/core
chart: `knowledge` runs `knowledge-api`; `knowledge-read-mcp` runs
`knowledge-mcp --profile retrieval`. This materializes the independently budgeted
Knowledge MCP facade without introducing another logical component or database.
Give each Deployment its own service account, workload identity, Secret bindings,
network policy, readiness and bounded pool/queue allocation. The capacity report's
existing two facade replicas remain the initial planning assumption.

The facade registers the canonical Knowledge tools and calls the same C-17
retrieval/policy library, with a distinct least-privilege knowledge read role and
only the bounded retrieval-manifest bookkeeping permissions required by that
library. It cannot capture, ingest, curate or publish source data, inherit the
Knowledge writer/migration role, access application_db, or hold provider keys.
Application case-history and model-call correlation remain with their existing
application owner; do not duplicate those records in knowledge_db. Preserve
current task/source/audience checks and the existing authenticated owner calls.
Readiness and installation verification must observe both workloads and prove
denial of source writes and foreign tenant/task access; a ready API alone is
insufficient. P-29/P-30 and the existing Knowledge/MCP gates own runtime proof.

Each custom image has a dedicated build target and bounded build context; use reviewed lockfiles, a trusted upstream base pinned by digest and a multi-stage build. Exclude Git history, private configuration, local caches and credentials. Build-time credentials use ephemeral secret mounts and never layers, arguments, logs or provenance fields. Final runtime contents contain only required application/runtime dependencies and notices; developer tools appear only in explicitly qualified runner/installer profiles. Record source revision, build toolchain, base and dependency identities, OCI labels, SBOM, provenance, licenses and vulnerability evidence. Patch base/embedded dependencies through a new immutable version. Do not download packages, tools, skills or MCP executables during application startup. [Docker build guidance](https://docs.docker.com/build/building/best-practices/), [build attestations](https://docs.docker.com/build/metadata/attestations/).

Run ordinary first-party application processes as a fixed non-root UID/GID with exec-form startup, read-only root filesystem, explicit writable mounts, dropped capabilities, no privilege escalation and the qualified seccomp profile. Disable service-account token automount unless the process needs narrowly scoped Kubernetes API access. The session controller receives scoped Pod-management authority; runners do not. The installer uses explicit operator credentials and does not mount the host container socket. Upstream workloads require inspected, compatible UID/write-path settings rather than blindly applying a universal UID. The node log collector's narrowly scoped read-only host mounts are an explicit observability exception, not permission for application host mounts.

Startup probes cover initialization; liveness detects a stuck local process; readiness expresses whether that workload can admit its work. Do not restart healthy services because an optional external provider or telemetry sink is unavailable. Workers prove authorized polling on every required queue; Jobs use exit status and authoritative postconditions; task Pods use launch/heartbeat/result protocols. SIGTERM stops admission/polling, drains within measured finite grace, and preserves cancellation/fencing/ambiguity semantics. Declare requests/limits, disk/PID/queue bounds, writable paths, topology and N−1 sizing per runtime profile. Native amd64 runtime trials must prove these settings and each embedded executable; sizes and grace periods are qualification inputs.

First-party charts use `apiVersion: v2`, independent SemVer chart versions and a documented `appVersion` label that never selects image bytes. Require `Chart.yaml`, documented `values.yaml`, closed `values.schema.json`, stable helper names/selectors, `NOTES.txt`, README and tested template fixtures. Version/name/selector changes must preserve release ownership and upgrade behavior. Environment values select qualified resource/Secret bindings; the compiler resolves all image digests from the signed manifest. No arbitrary image tag override, inline secret value, arbitrary `tpl` execution or startup migration is accepted. Probes and security contexts derive from the runtime contract. Public/internal service exposure follows the existing API/ingress policy; a chart must not add a public admin endpoint.

Prefer independent upstream releases over subchart dependencies. When a first-party chart has dependencies, commit Chart.lock, audit archives and verify signed-manifest digests; the lock alone does not prove bytes. Dependency updates belong to reviewed release preparation, never apply. Lint/render all supported profiles, validate exact Kubernetes/operator schemas, reject duplicate ownership and secret values, and qualify install/upgrade/uninstall with lifecycle postconditions in both delivery modes.

### Local chart archive inspection boundary

The local archive inspector composes the existing authenticated release payload
verifier and rehashes the exact chart archive bytes it inspects. It never
extracts files, renders templates, runs Helm or retrieves registry content.
Use the existing bounded archive reader and inspection budgets: 16 MiB, 4,096
members and depth 8 by default, with existing hard ceilings of 64 MiB, 10,000
members and depth 32. Fully consume the archive before accepting observations;
reject unsafe or duplicate paths, links, devices, sparse entries, incomplete
members and trailing non-padding or concatenated archives.

Parse `Chart.yaml` with the repository-selected maintained safe YAML parser.
Limit metadata to 1 MiB, 100,000 parser events and nesting depth 32 before
construction. Reject multiple documents, aliases, anchors, duplicate or
non-string mapping keys, merge keys, unsupported tags and non-JSON values.
Require the chart root, name and exact string version to match its signed
artifact. First-party metadata requires `apiVersion: v2` and nonempty string
`appVersion`; an application version is descriptive, never an image selector.
Upstream charts retain their own supported metadata conventions.

For first-party archives, require regular files at exactly these relative paths:
`Chart.yaml`, `values.yaml`, `values.schema.json`, `README.md`,
`templates/_helpers.tpl` and `templates/NOTES.txt`. This is the selected product
package convention, based on the shipped foundation chart, not a universal Helm
requirement. Check it only after full bounded archive validation; directory entries
or files under another chart root cannot satisfy it. Foundation-specific resource
filenames are not required for other chart families. Template tests and fixtures
remain source/build qualification, not mandatory archive paths. `Chart.lock` is
conditional on declared dependencies and keeps its separate dependency owner.

Record only bounded metadata and file-presence observations. Presence does not
prove that values schemas are closed, README content is sufficient, template
fixtures passed or templates meet security and ownership rules. Report declared
dependencies and lock presence without claiming their closure; dependency alias,
range and repository mapping require separate qualification. Nested chart
packages remain opaque and unqualified. Archive inspection does not establish
evidence authenticity, rendering, installation, upgrade or runtime readiness.

## Registry, release and signature contracts

`PublicationProfile` is protected release-tool input, separate from customer `DeploymentProfile`. Its nonsecret locations are independently configurable. The release operator selects qualified OCI destinations for the independently configurable image and chart prefixes; account/resource ownership stays in separate private publisher infrastructure configuration. These placeholders describe the public locator contract:

```yaml
image_repository_prefix: registry.example.com/<public-prefix>/images
chart_repository_prefix: registry.example.com/<public-prefix>/charts
evidence_base_url: https://<public-evidence-host>/<release-path>
```

Credential IDs resolve to purpose-bound protected CI handles. The signing key has its own protected handle and release approval/custody policy. No token/private key value belongs in this profile, charts, public evidence or application runtime. Publisher access is scoped to the selected repositories/evidence location; untrusted PR jobs never receive it. Cluster pull credentials are separate `SecretRef` bindings, and public first-party downloads must work without them.

`ReleaseArtifact` is the exact byte authority: stable artifact ID, catalog-family ID, origin, exact version, source revision, transport/location, digest kind, platform list, dependency IDs and evidence references. Image digests identify OCI manifests or indexes; the selected amd64 descriptor and complete dependency/base/embedded-tool closure must also be retained in release evidence. OCI chart manifest digests and `.tgz` archive digests are distinct fields. An unchanged upstream HTTP chart may remain a digest-verified HTTPS archive; do not repackage it merely to impose OCI. Only image artifacts carry platforms. Evidence binds the artifact digest and identifies release versus upstream issuers. All first-party/assembled artifacts require protected-key signatures, SBOM, provenance, license, vulnerability and qualification evidence. Preserve upstream signatures when available; our qualification attestation never impersonates the upstream signer.

`ReleaseManifest` contains a nonempty uniquely identified inventory, selected workload IDs, platform, catalog/schema digests, compatibility record and supported data interval. Hash the exact published UTF-8 payload bytes. The detached `ReleaseSignature` records that manifest digest, signer identity and verification-bundle location/digest; it is not inside the signed payload. Artifact evidence digests may be in the manifest because they sign artifact bytes, not the containing manifest. Neither a payload nor its evidence includes its own hash/signature. The release signing identity is checked against independently provisioned public-key fingerprints in `ReleaseTrustPolicy`; downloading a key beside an artifact does not establish trust. Rotation/revocation updates the independently managed trust policy and recovery procedure explicitly.

### Compatibility evidence binding

`ReleaseManifest` schema version 2 requires `compatibility_record` with record ID,
HTTPS URL, exact record SHA-256 and subject SHA-256. The former unbound
`compatibility_record_id` and manifest version 1 reject; no alias or migration
path is supplied for this unimplemented contract. Retrieve and verify the record
before release acceptance. A matching name, URL, HTTP success or signature on
different bytes is insufficient. Missing, substituted or stale evidence blocks
the release; do not silently generate an empty passing record.

`ReleaseCompatibilityRecord` is public artifact-compatibility evidence. Its
`ReleaseCompatibilitySubject` binds every artifact descriptor except its
`repository` and `evidence` fields, sorted by artifact ID; sorted selected workload
IDs; configuration-schema, packaging-catalog and deployment-catalog digests;
platforms; supported data-version interval; and all upgrade-edge behavior fields
except `qualification_ref`. Preserve the order of remaining arrays. The subject
includes artifact families, origins, dependencies, versions/source revisions,
archive digests and upgrade predecessors/migrations/retained-build/rollback rules,
not merely top-level artifact bytes. Thus changing runtime composition or an
upgrade policy invalidates the record. A location-only mirror preserves subject
identity and still requires the existing access/signature checks.

Serialize subjects and these records as UTF-8 JSON with object keys sorted by
Unicode code point, no insignificant whitespace, no ASCII escaping of non-ASCII
characters, and standard JSON escapes for control characters, quotes and backslash.
Reject duplicate keys, invalid Unicode/lone surrogates and nonfinite numbers;
the schemas permit only integer numeric fields. SHA-256 covers those exact bytes.
This bounded encoding is explicit application contract, not a claim of generic
RFC 8785 support. The static helper exercises synthetic bytes only; the publisher
and installer must prove matching serialization and actual fetched-byte checks.

The record also pins the exact acceptance and compatibility catalog digests and
contains one unique entry per compatibility gate with its complete acceptance-ID
set, applicability rationale and immutable qualification evidence references.
Each evidence reference binds the same subject digest and an exact HTTPS
artifact/digest. `artifact_pass` proves only the described public artifact scope;
`not_applicable` requires evidence for the exclusion; `deployment_required`
explicitly leaves the target-dependent obligation open. Neither of the first two
can waive a baseline runtime requirement or an operator's selected capability.
Unknown gates, missing acceptance coverage, unsupported results and unverified
evidence reject. Any upgrade `qualification_ref` must resolve to the exact URL of
a verified evidence reference in this record; a bare unresolved label is invalid.

The dependency graph is acyclic: freeze artifact/upgrade behavior and subject;
produce evidence about that subject; produce the compatibility record; put its
digest reference in the manifest; sign the final manifest. Excluded qualification
references and artifact evidence are still integrity-bound by the signed manifest
and verified record; exclusion from the subject never skips their verification.
No subject or record contains the current manifest's digest/signature or its own
digest. Predecessor manifest digests are allowed in upgrade subjects.

Keep customer configuration, resource IDs, credentials, internal endpoints and
target trial evidence out of this public record. After signing, the private
activation evidence index binds the final manifest digest, configuration digest,
target/workload identity, test/profile revisions, accountable owners and exact
evidence references. It must close all applicable acceptance and compatibility
gates under `implementation.json.release_gate`; public `artifact_pass` or
`deployment_required` cannot authorize activation. P-34/P-36/P-37 and W-08 retain
actual signature/download/privacy and full target-qualification proof.

Use the pinned Cosign protected-key signing/verification workflow. Publish detached signature bundles and evidence at the configured public evidence location; OCI referrers are an optional verified optimization, not a baseline assumption. Verification checks the actual bytes, subject digest, trusted key and required evidence before unpacking/executing an artifact. A mirror changes location only: `DeploymentProfile.spec.artifact_access` maps signed artifact IDs to replacement repositories and optional pull credential IDs. It cannot change versions, digests, platforms or trust. Absent access settings mean direct upstream/public locations. An OCI mirror preserves manifest/index and child-manifest bytes; chart mirrors preserve the full OCI manifest and archive. Verify signatures against their original signed identity/subject when relocation changes a repository name; never disable digest/key checks to make a mirror work. All verification material must remain available in disconnected installations through a separately integrity-checked copy.

Registry relocation does not rebuild artifacts. A changed canonical locator can produce a newly signed release manifest selecting identical bytes; an approved deployment mirror changes only private access configuration. Neither operation overwrites an existing release identity. Unverified redistribution rights, changed digest/media type or unavailable evidence blocks a mirror.

## Publication sequence and Nebius example

The deterministic release workflow is:

1. Resolve reviewed source, locks, upstream artifacts and toolchain pins; prohibit placeholders, moving tags and unresolved dependency closure in a publishable release.
2. Build/test first-party images and reconstruct chart dependencies from committed locks in trusted infrastructure.
3. Lint/render/validate/package charts; generate and review SBOM, provenance, license and vulnerability results. Qualify native amd64 and all selected runtime/compatibility gates.
4. Publish versioned images/charts to their configured destinations. Enforce exclusive publication per version; reject conflicting bytes. Reconcile interrupted uploads by remote digest, not blind overwrite. Do not run Helm dependency update here.
5. Sign exact artifact bytes with the protected release key; publish detached public verification material and generic qualification evidence. Private customer evidence stays private.
6. From clean clients with empty auth stores, verify image/chart/evidence anonymous downloads, exact digests and trusted signatures. Prove anonymous publishing is denied and scoped authorized publishing succeeds.
7. Assemble the complete manifest and detached signature; stage and verify both, then publish the release discovery/selection record last. A consumer accepts only a complete verified pair. Partial objects are not a consumable release, and no atomic cross-registry transaction is assumed.
8. Retain images, charts, dependencies, signatures, evidence, tools and codecs for every active worker build and the recovery horizon. Garbage collection requires proof that no active/recovery reference needs the bytes. Roll back only along qualified compatibility edges.

For charts, push the **parent** repository prefix; Helm appends the chart name and version:

```text
helm push aep-core-<version>.tgz oci://<chart-host>/<namespace>/charts
# Result: <chart-host>/<namespace>/charts/aep-core:<version>
```

A destination ending in `nccl-test/chart` produces `nccl-test/chart/nccl-test:<version>`; that nesting is valid if intentional. Registry login takes only the hostname (and optional port), not an OCI scheme/path. Independently versioned charts can share the parent `charts` prefix. [Helm OCI naming](https://helm.sh/docs/topics/registries/).

A capability-qualified OCI registry is the fifth information boundary for public
project images and Helm charts. For the optional Nebius adapter, the public service endpoint is
`cr.eu-north1.nebius.cloud`. The supplied tenant/project/registry ownership binding
belongs only in private publisher infrastructure configuration. No actual IDs or
ID-derived paths belong in public source, releases, build inputs, logs or this
design. Nebius's ordinary path strips `registry-` from the ID; that does not make
the identifier nonconfidential. Supply the approved public prefix independently,
verify its mapping privately and stop publication if it exposes a protected ID.
[Boundary and custody](information-boundaries.md#public-oci-registry),
[Nebius registry paths](https://docs.nebius.com/container-registry/registries/manage).

The following publication and pull examples retain the predecessor component
chart name, aep-core. They illustrate release-build mechanics, not the selected
combined product layout, a complete release approval or commands run by this
design task. W-01 must materialize the aep chart and align publication paths
together; these examples do not prove that chart exists. For charts with dependencies, the release
workflow first requires a reviewed `Chart.lock` and verifies dependency bytes.
Use `helm dependency update .` only when intentionally updating dependencies and
reviewing/committing the resulting lock; release packaging reconstructs that lock:

```bash
set -euo pipefail
cd deploy/charts/aep-core
helm dependency build .
helm lint .
helm package .
nebius iam get-access-token | \
  helm registry login cr.eu-north1.nebius.cloud \
    --username iam --password-stdin
helm push 'aep-core-<version>.tgz' \
  'oci://cr.eu-north1.nebius.cloud/<public-prefix>/charts'
```

Helm derives `charts/aep-core:<version>` from the package name/version; do not
append `aep-core` or `chart` to the push parent. Project-built images use the
sibling `images` prefix:

```bash
set -euo pipefail
nebius iam get-access-token | \
  docker login cr.eu-north1.nebius.cloud \
    --username iam --password-stdin
docker tag 'aep-backend:<version>' \
  'cr.eu-north1.nebius.cloud/<public-prefix>/images/aep-backend:<version>'
docker push 'cr.eu-north1.nebius.cloud/<public-prefix>/images/aep-backend:<version>'
```

Use a configured scoped publisher identity, short-lived access tokens and protected
job-local Helm/Docker login stores. Never print credentials or enable shell tracing
around login. Keep authentication out of the build context and public CI logs.
[Nebius authentication](https://docs.nebius.com/container-registry/authentication),
[Helm OCI naming](https://helm.sh/docs/topics/registries/).

Pulling public first-party artifacts requires no login. From separate clean clients
with empty auth stores and no inherited credential helper, qualification includes:

```bash
helm pull 'oci://cr.eu-north1.nebius.cloud/<public-prefix>/charts/aep-core' \
  --version '<version>'
docker pull 'cr.eu-north1.nebius.cloud/<public-prefix>/images/aep-backend@sha256:<digest>'
```

Verify the downloaded chart's manifest/archive digests and image digest against
the signed release, plus independently trusted signatures; a successful pull alone
is insufficient. Anonymous push must fail, and scoped authenticated push must
succeed only at approved destinations. Public consumers never need the private
ownership IDs, publisher profile or publisher credentials.

Authenticated push and anonymous pull are the project owner's required target
policy. The current public Nebius documentation confirms login and ordinary path
semantics but does not document anonymous-access configuration for this target.
Clean anonymous pulls, OCI media preservation, signatures/evidence, immutability
and retention remain **not-run live qualification**, including P-32/P-35/P-37.
Selection is settled; a failed gate requires a reviewed resolution, never a silent
registry substitution or authenticated-pull fallback. OCI referrers remain optional
and separately qualified; detached public evidence retains its configured HTTPS
location. No registry, IAM policy, credentials or artifacts are changed by this
design update.

Static packaging fixtures test schemas, references, closure and synthetic verification receipts only. They do not verify cryptography, image builds, live registry access, Temporal authorization or Kubernetes execution. P-29–P-40 and the corresponding compatibility gates remain `not-run` until implemented and exercised.

## Defaults, settings and value resolution

| Setting class | Public default/schema | Customer override | Runtime delivery |
| --- | --- | --- | --- |
| Placement and resources | Generic profiles, requests/limits, probes and topology constraints | Qualified sizing, storage classes, topology and quotas | Helm values rendered into workloads/PVCs. |
| Service exposure and identity | Private internal services, required authentication and explicit ingress contract | Domains, TLS Secret/issuer references and allowed identity bindings | Services/ingress/configuration; secrets remain references. |
| Application behavior | Validated queue, timeout, parser/retrieval and model-profile contracts | Approved profiles and measured limits | Small immutable ConfigMaps or signed private configuration bundle. |
| Policy | No unconfigured integration/source/action access; application invariants enforced | Customer grants, source/repository allowlists, budgets and retention | Validated immutable revisions in PostgreSQL plus current denial state. |
| Credential and sensitive configuration | References only; no usable default credentials | Namespaced Secret/key bindings | Narrow mounts or explicitly scoped credential API access. |
| Release identity and compatibility | Signed artifact/contract manifest | Select an approved release and permitted private configuration digest | Digest verification and recorded active release; no arbitrary image overrides. |
| Operational evidence | Synthetic fixture definitions and acceptance criteria | Private dataset/qualification references | Private evidence store; not baked into public artifacts. |

Resolve public base defaults → selected public operating profile → private customer settings → private environment settings, then validate the complete result. Maps merge by documented keys; lists replace explicitly. Never union permission/source allowlists as a convenience. A Secret reference is a typed input, not an interpolation that materializes its value into the merged document. Component tuning is allowlisted; schema owners add necessary settings rather than exposing arbitrary template execution.

Separate deployment settings from business policy: Helm controls resource shape and Secret/configuration references; the application configuration importer controls activated policy and integration revisions. Both derive from the same reviewed private input. Do not let Helm values and an administrative UI independently own the same policy field. Show effective nonsecret differences with their source layer, and redact confidential fields in shared output.

Each first-party chart includes `values.schema.json`; application/role/release inputs have versioned schemas and semantic validators. Validate upstream values against the exact qualified chart and rendered Kubernetes APIs, plus cross-component limits. Required production inputs fail if missing; a development profile is explicit and never selected as a fallback. Safe defaults include private service exposure, disabled unconfigured integrations, restricted workload permissions and no real endpoints or credentials. Generic replica/resource values are qualification starting points, not measured capacity guarantees.

Do not use `--reuse-values` as the upgrade contract. Recompute desired values from the selected release and reviewed inputs, and compare them to the recorded deployment. Pin schemas locally in the release; validation must not resolve arbitrary external schema URLs or execute customer expressions. Small nonsecret configuration may use immutable, revision-named ConfigMaps; larger bundles use private artifact/object storage. ConfigMaps have a 1 MiB limit. [Kubernetes ConfigMaps](https://kubernetes.io/docs/concepts/configuration/configmap/)

The explicit development operating profile still requires the complete baseline release and its dependency closure. Before the complete release exists, Phases 1–7 use [development-slice integration trials](installation-and-upgrades.md#development-slice-integration-trials) owned by application test support. Their exact built component inventory is fixture metadata, not an incomplete ReleaseManifest or a production installer bypass. No omitted workload, invented artifact identity or test-only activation authority may be promoted into a product release.

## Helm release ownership and deployment tool

The [whole-system installation and upgrade contract](installation-and-upgrades.md) and [typed deployment catalog](../deployment.json) specify explicit install/reuse inputs, exact instance artifact bindings, operation attempts, chart adapters, upgrade edges and an implementation handoff. The catalog is a recipe; the compiler expands builds, targets and sites into the [resolved plan schema](../schemas/deployment-plan.schema.json).

**Selected deployment stack:** one public product chart, native Helm or Flux as mutually exclusive release owners, and the existing deterministic Python lifecycle implementation packaged as finite product Jobs/commands. No second wizard, required host installer or continuously running installation controller. Temporal remains the business-workflow owner. See [product installation](product-installation.md) for source pins, inventory and the post-190 cxcli adapter.

Keep foundation, operator bootstrap, each database cluster, Redis, Temporal, observability, core application, integrations, each active worker build and each site connector as separately owned lifecycle units. Use explicit release dependencies, waits and observed postconditions. Group same-lifecycle stateless resources where useful; do not put stateful dependencies and shared cluster operators under a single application umbrella release.

Helm/Flux readiness does not prove database recoverability, valid credentials, all-queue worker polling or business activation. The finite lifecycle owner verifies those postconditions explicitly. Preserve exact dependency closure and phase ordering without a release-readiness cycle; chart hooks and reconciler retries are not exactly-once migration or activation protocols. [Flux HelmRelease behavior](https://fluxcd.io/flux/components/helm/helmreleases/)

Proposed tool operations are validate, plan, install, upgrade, status, verify and application uninstall; names/flags are finalized in implementation and are not existing commands here. Validation/plan never provisions credentials, starts jobs, executes customer hooks or mutates the cluster. An optional live plan reads only the declared target's required metadata; operational verification that writes synthetic data is a separately declared test phase. Resource changes and secret bootstrap occur only in the corresponding apply phase.

The first apply may create only the approved deployment-control namespace and coordination resource through an idempotent create-if-absent bootstrap; an object owned by another deployment is a collision. It then acquires one lease/lock per deployment before any component mutation, records the target cluster identity and desired release/configuration digests, and uses bounded per-phase waits. Before application PostgreSQL exists, retain nonsecret phase receipts in a protected deployment-control namespace; later mirror deployment history into the application audit registry without changing resource ownership. Receipts are hints: after interruption, compare actual resources, release identity, migration ledger and authoritative postconditions before resuming. Reject a different target or unresolved concurrent writer.

The deployment-control namespace remains the existing
`DeploymentProfile.spec.namespace_bindings.control`. Minimal delivery bootstrap
precedes finite installation reservation. Retained lifecycle custody owns all five
static Namespaces, the stable Lease and protected receipts; the central chart
owns only their quotas/policies and selected service placements. Ordinary Helm
cleanup cannot remove installation custody. Source/manifest/plan validation and
protected target/owner checks remain mandatory. Earlier standalone chart proofs
are predecessor evidence; complete bootstrap/application and cluster enforcement
remain unqualified.

On lock loss, stop starting mutations and reconcile already submitted operations. A Kubernetes Lease is coordination, not a fence for an already in-flight database job or Helm process; prove earlier writers/jobs are quiescent and use database locks/idempotent operation IDs before taking over. A failed phase stops dependent work. Do not promise transactionality across Helm releases or automatically uninstall databases to compensate for a later failure.

Only reviewed first-party release code may orchestrate lifecycle jobs. Do not hide destructive database changes in ordinary chart hooks, and do not rely on a hook being executed exactly once. Every migration/job has a stable operation identity, bounded retries, separate permissions and an authoritative completion check. Helm's `crds/` handling does not provide a complete upgrade/removal lifecycle; follow the pinned operator's documented CRD procedure. [Helm CRD lifecycle](https://helm.sh/docs/chart_best_practices/custom_resource_definitions/)

Each release has exactly one durable selected owner: native Helm or Flux. Switching requires explicit transfer after reconciling pending outcomes and proving prior writers quiescent. Under Flux, neither cxcli nor the product runner applies competing Helm changes. Suspension alone is not fencing. Both modes preserve identical migration, verification, activation and recovery contracts. [Flux Helm releases](https://fluxcd.io/flux/components/helm/helmreleases/)

## Kubernetes Secrets and credential lifecycle

**Default:** namespace-scoped Kubernetes Secrets store credentials, private keys and small sensitive settings. Values never enter either Git repository, chart values, rendered Helm resources, release bundles, image layers, task prompts or logs. The installer translates typed application bindings into each pinned chart's `existingSecret`/key-reference or mounted-file interface. Reject an enabled component whose qualified chart cannot consume externally owned credentials safely.

Illustrative private references contain names only; the fields are proposed application-schema fields, not universal upstream Helm keys:

```yaml
credentials:
  applicationDatabase:
    namespaceRef: control
    secretName: support-agent-database
    usernameKey: username
    passwordKey: password
  slackNotifier:
    namespaceRef: integrations
    secretName: support-agent-slack-notifier
    tokenKey: bot-token
```

A reference resolves only in its declared consumer namespace and approved binding. Pods cannot mount Secrets across namespaces directly. Prefer distinct per-consumer credentials; if a shared trust/key value must exist in several namespaces, the credential owner explicitly provisions and rotates each bounded copy. Do not deploy a blanket all-Secrets replication controller.

| Lifecycle | Required behavior |
| --- | --- |
| Bootstrap | Securely import supplied credentials or generate necessary internal credentials directly into their intended Secret. Never accept a usable secret on a command line or echo it. Create-if-absent is idempotent; an existing mismatched Secret is an error, not permission to rotate it. |
| Ownership | Record credential owner, consumer, intended scope, issuer/expiry and nonsecret binding generation. Keep value custody with the credential owner; Helm owns references only. Operator-created database/TLS Secrets remain under their operator's declared lifecycle. |
| Consumption | Prefer narrow read-only file mounts where supported; use per-key environment references only when the component requires them. No broad `envFrom` or model-visible config dump. Trusted adapters inject upstream credentials; code-capable agent pods get no general Secret API access. |
| Rotation | Explicitly create/replace the authorized credential, stage a distinct Secret generation, verify same-or-narrower scope, CAS-promote the reference against current connection/authorization/credential generations, then prove consumer reload/restart. Failed replacements preserve the active generation. Mounted-file refresh and process reread are separate; environment credentials require a controlled restart. Pin/reload policy must be tested per component. |
| OAuth renewal | Serialize per-binding refresh across trusted replicas and use Secret version conflict detection for stored rotating tokens. Prove the previous writer/external exchange quiescent before takeover; timeout or lease expiry does not authorize a duplicate refresh. This does not make an external refresh plus Secret write atomic; ambiguous provider outcomes still require the [Credential lifecycle, failure behavior and operations](integrations-and-credentials.md#credential-lifecycle-failure-behavior-and-operations) reconciliation/reauthorization behavior. |
| Revocation | Disable the application binding and fence new protected calls immediately; reconcile upstream revocation separately. Restoring an old Secret or configuration cannot reactivate a revoked binding. |
| Recovery | Preserve required historical codec/signing/backup-decryption keys in encrypted off-cluster recovery custody. Keep recovery access independent of the failed cluster and avoid circular dependence on the lost key. Reissue replaceable credentials where appropriate. |
| Retirement | Retain decryption keys for the approved history/artifact horizon, then retire under explicit security policy. Application uninstall neither rotates nor deletes credentials or recovery keys. |

Require encryption of Secret data at rest, least-privilege RBAC, protected cluster/Secret backups and restricted pod creation/exec. Base64 is not encryption. Mounting a Secret does not require granting its workload general `get/list/watch`; workloads that genuinely call the Secret API receive only the needed bindings/verbs. Pod creators can potentially mount other Secrets in their namespace, so agent-controller admission must constrain permitted templates, mounts, identities and images. [Kubernetes Secret good practices](https://kubernetes.io/docs/concepts/security/secrets-good-practices/)

Keep secret values outside Helm even if Helm itself uses Secrets for release records: release history includes charts and values, creating another retained disclosure surface. The Temporal chart supports externally owned credential Secrets. Private nonsecret values can also be confidential, so protect release-history access. [Helm release storage](https://helm.sh/docs/topics/advanced/), [Temporal chart credentials](https://github.com/temporalio/helm-charts)

Kubernetes Secrets are not an evidence/corpus store; individual objects are size-limited and high-volume content belongs in the governed data layer. An external secret manager or controller may later supply the same consumer bindings after separate qualification. Vault, External Secrets and encrypted Git secret files are not baseline dependencies. [Kubernetes Secrets](https://kubernetes.io/docs/concepts/configuration/secret/)

## Installation stages and readiness contract

The existing cluster must already supply working nodes, networking, network-policy enforcement, storage, ingress/load-balancing interfaces, DNS/TLS foundations and platform recovery. Object storage and IdP/model/SaaS endpoints are supplied bindings. The product does not provision a Kubernetes cluster, cloud networks, GPU capacity, buckets or external SaaS accounts as a hidden install step.

Application dependency installation is included. A ready cluster need not already contain CNPG or Barman. A separately owned bootstrap stage may install pinned operators/CRDs under the platform-admin identity. If shared instances exist, require explicit compatible reuse; never adopt, downgrade or upgrade them as a side effect of an application release. The selected Barman installation requires its certificate/operator prerequisites; a missing cert-manager is handled explicitly by the bootstrap owner, not silently by a namespaced application chart. [Barman prerequisites](https://cloudnative-pg.io/plugin-barman-cloud/docs/installation/)

| Phase | Product-owned operation | Evidence before proceeding |
| --- | --- | --- |
| I-00 Validate and plan | Resolve signed release/configuration, target cluster identity, supported APIs, platform/external bindings and ownership | Complete nonsecret plan; no unresolved references, unqualified enabled capability, unowned collision or incompatible schema. |
| I-01 Foundations | Establish the installer-owned coordination bootstrap/lock, then approved application namespaces, default-deny policies and quotas; workload charts create their own narrow identity/network prerequisites | Network/identity boundaries and target ownership verified; one deployment writer. |
| I-02 Dependency bootstrap | First import/verify declared bootstrap image-pull Secrets in the owned operator namespaces; then explicitly reuse or install approved CNPG/Barman/certificate prerequisites as separate releases; self-hosted observability additionally requires its qualified Strimzi and any chart-required operators before custom resources | Recorded owner/version; required CRDs established and controllers healthy before their CRs. External mode installs no optional telemetry-backend operator. |
| I-03 Credentials | Bind/import/generate required credentials directly into approved Secrets; continuing Case workers instead establish approved issuer/operator trust for their private Pod-local enrollment in I-07 | Required keys/ownership and exact consumer bindings are verified; rerun preserves existing values. Authenticate and test denied consumers when each service is available. |
| I-04 Data and telemetry | Install application/Temporal CNPG clusters, Pooler, backups, Redis/Sentinel and collectors; validate remote ingestion/query bindings | External mode installs no telemetry storage or Grafana. Explicit self-hosted mode adds only the qualified bundle. Verify replication/PVCs, backups, Redis discovery and collector-local readiness. Attempt bounded three-signal canaries; remote outage is degraded, not a core admission failure. Release/profile qualification and cache gates remain. |
| I-05 Schemas | Execute locked application migrations and separately owned Temporal persistence/visibility schema jobs | Checksums and authoritative schema/ledger postconditions; no competing migrator. |
| I-06 Workflow service | Deploy secured Temporal services and optional authenticated UI/decoder; register namespace/Search Attributes and paused schedules | Service authentication/authorization, schema compatibility and admin-denial tests; no public service exposure. |
| I-07 Application | Deploy control/data-access/integration services; import candidate configuration; create continuing Case workers as Running/credential_pending, observe and enroll them before readiness, then admit every queue for the selected immutable worker build | Durable admission prerequisites, current policy, complete queue registration and declared shutdown behavior. |
| I-08 Agent/site runtime | Register verified runner/skills/tool subsets, constrained pod templates and approved site bindings | Runtime/model qualification, isolated task identity and required source authentication; unqualified execution remains disabled. |
| I-09 Verification | Run declared synthetic end-to-end workflow, denial, idempotency and recovery checks under the exact staged ConfigurationVerificationGrant | Candidate-bound independent postconditions, approved evidence, reconciled effects and no contaminated acceptance trial; ordinary intake cannot use the grant. |
| I-10 Activation | CAS the validated revision, fence candidate verification authority, enable intended intake routes and unpause approved schedules | Exact candidate/trial and desired revision, null predecessor only on first activation, independent review evidence, owner authorization and required production gates closed. |

Development qualification can stop before I-08/I-10 with mocked integrations and explicitly disabled capabilities. It must not be described as a production installation. Installing Redis does not enable every cache class; [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance) governs enablement. Readiness of an optional integration is reported separately from the durable core path.

Every phase is bounded and resumable. On restart, revalidate target identity, ownership, pending jobs and authoritative state; neither a local receipt nor a Helm status alone establishes success. Retain already provisioned state on later failure, report the phase and safe next action, and do not turn retries into repeated credential creation, migration or external effects. A single successful pod startup is not the acceptance oracle.

## Upgrade classes and compatible active releases

Upgrade staging first with the exact proposed artifacts/configuration and representative retained work. A product release specifies typed ReleaseUpgradeEdge records under the signed manifest, including exact predecessor/data versions, ordered changes, migration checksums, retained builds and rollback policy; reject unsupported jumps instead of silently running guessed migrations. A normal application upgrade leaves unchanged dependency pins and shared operators untouched.

| Change class | Owning procedure and promotion gate |
| --- | --- |
| Customer values/policies | Recompute effective values, validate semantic limits, import a candidate revision, review changes and activate; restart only affected consumers; current denials remain authoritative. |
| Stateless API/frontend/gateway | Readiness-aware rolling update with spare capacity and connection drain when contracts coexist; otherwise explicit maintenance cutover. |
| Application Temporal worker build | Start all queues for a new immutable build, verify version routing, admit new executions gradually and retain old builds until [Worker release, replay and server upgrade policy](operations-ha-and-recovery.md#worker-release-replay-and-server-upgrade-policy) drainage/recovery conditions pass. |
| Shared application schema | Check every retained worker/task build against shared SQL, service APIs, config and codecs; use controlled single-writer migration jobs. Drain/quiesce incompatible work before destructive changes. |
| Temporal server/schema | Separate maintenance operation; follow exact sequential version requirements and migrate persistence/visibility schemas before their corresponding server binary. |
| PostgreSQL engine/pgvector | Dedicated data-maintenance procedure with extension/image/operator compatibility, backup/restore proof, storage headroom and explicit cutover; no automatic engine downgrade. |
| CNPG/Barman/CRDs | Platform-owned operation covering every affected cluster; follow vendor CRD/instance-manager behavior and agreed disruption window. |
| Redis/chart/client | Preserve Sentinel ownership/quorum and prove failover/restart/TLS behavior; bounded bypass and cold-cache recovery remain available. |
| Skills/MCP/runner | New approved immutable artifact identity and tool/permission conformance; no live replacement of an active task's instructions or binaries. |
| Credential/certificate | Explicit rotation/renewal procedure with consumer verification; never implicitly rotate because a chart is upgraded. |
| Observability/site connector | Independently verify storage/retention/alerts or protocol/site fencing; no change to customer source authority. |

Worker Versioning isolates workflow code selection, not a shared database schema. Maintain a live-build compatibility matrix and test an old pinned workflow with a pending Activity before and after candidate migrations. Reject promotion if it can break an active build. If coexistence is impossible, use finite drainage or a separately designed fenced state migration/cutover; do not add hidden legacy flags or aliases. Retained build/image/key/configuration artifacts must remain recoverable for their approved horizon. [Temporal Worker Versioning](https://docs.temporal.io/production-deployment/worker-deployments/worker-versioning)

Temporal server upgrades have their own sequential and schema requirements. CNPG operator upgrades can trigger PostgreSQL instance updates and switchovers, so an apparently small operator image change is not an ordinary application rollout. PostgreSQL major-version changes require the database owner's upgrade procedure. [Temporal upgrades](https://docs.temporal.io/self-hosted-guide/upgrade-server), [CNPG upgrades](https://cloudnative-pg.io/docs/1.30/installation_upgrade/), [PostgreSQL upgrades](https://www.postgresql.org/docs/current/upgrading.html)

## Rollback, recovery and uninstall

Rollback is a compatibility-checked return to a coherent image/configuration/skills combination. It does not reverse external writes, erase delivery receipts, automatically downgrade a database, move already pinned Temporal executions or resurrect revoked credentials/policies. Route new work away from a bad build while reconciling affected existing work under [Worker release, replay and server upgrade policy](operations-ha-and-recovery.md#worker-release-replay-and-server-upgrade-policy). When a previous binary cannot operate on the current data/schema, use a tested forward repair or isolated restore/reconciliation, not an automatic Helm rollback claim.

Whole-cluster recovery needs application and Temporal backups, exact object versions, release/configuration artifacts, independent denial history and retained keys. Restore access to required key material before decoding encrypted history/backups; verify current revocations before restoring credential use. The secret/key recovery path cannot depend only on the failed cluster or a credential encrypted by the same unavailable key. [Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery) remains the authoritative multi-store recovery sequence.

Application uninstall drains/stops application work and removes only its explicitly selected stateless releases. It preserves separately owned database releases, PVCs, credential/key Secrets, backup resources/objects, dependency operators and CRDs. The installer never exposes a blanket release destruction as the default uninstall path. Retention must be established at the actual operator/CR/PVC/storage lifecycle, not assumed from a Helm annotation. Destructive data removal is a separately scoped operation with exact targets and recovery/retention checks.

## Automated boundary and publication checks

- Run classification/rights review and local or private checks before the first public push, PR or upload. Public CI cannot undo disclosure. Known private-value comparisons stay outside public CI; no customer-data classifier is introduced.
- Bind selected environment, target, credential references and state/object/backup destinations before apply or activation. Folders alone do not establish isolation; Prod has no Dev fallback.
- Public builds have no access to private deployment repositories, production credentials or customer datasets. Test a clean public checkout against synthetic fixtures without internal connectivity.
- Classify schema fields and release paths as public defaults, private configuration or runtime Secret references. Reject a value of the wrong class at the owning boundary.
- Build images, charts, wheels and skills from explicit file allowlists. Reject escaping symlinks/path traversal, unexpected executable content in private bundles and unreviewed generated files.
- Scan candidate Git history and final artifacts, including container layers, chart archives, wheels, frontend assets, logs and provenance, for secrets/private endpoints/customer data and inappropriate source reuse. Scanning cannot replace rights/classification review.
- Prove that changing customer configuration does not change public image bytes and that the public build requires no private product source.
- Validate rendered workloads and application inputs together: no secret payload in Helm values/history/ConfigMaps, no wildcard tool exposure, no privilege-expanding settings or unowned resources.
- Sign public releases and private bundles separately. Public transparency/provenance must not include private bundle contents, customer URLs or private configuration evidence; choose an appropriate private signing/publication path.
- Freeze a signed acceptance record for the exact release; a dependency lockfile, passed lint or successful image pull is not production qualification.

## Alternatives, operational ownership and revisit conditions

| Option | Benefit | Cost/risk | Decision and revisit trigger |
| --- | --- | --- | --- |
| specification unspecified operator deployment mechanism | Lets each operator use existing tooling | No common install/upgrade/readiness contract | Superseded by the explicit release/phase contract. |
| Standard Helm with product lifecycle Jobs | Portable installation without cxcli | Requires explicit dependency and lifecycle postconditions | Supported and qualified alongside Flux; raw commands alone cannot bypass activation. |
| One umbrella chart for the whole stack | One initial Helm action | Couples operators/data/application deletion and rollback; obscures ownership | Rejected for independently owned stateful/shared dependencies. |
| Helmfile plus external phase runner | Earlier explicit composition | Extra mandatory host toolchain | Superseded by product-bundled lifecycle operations and exclusive Helm/Flux delivery. |
| Flux continuous reconciliation | Git-driven convergence | Requires explicit resource ownership and lifecycle coordination | Supported alternative to native Helm; never a concurrent writer. |

Application release owners own public code/charts/tooling and compatibility evidence. Customer deployment owners own private configuration and promotion. Platform owners own the supplied cluster and separately managed operators/CRDs. Data owners own schema, backup, restore and database lifecycle. Security/integration owners own credentials, identity grants and policy. Observability owners distinguish product telemetry from customer diagnostic sources. Each role may be held by the same team, but every action and retained resource still has one named owner.

The selected packages/lifecycle and [ordered implementation handoff](installation-and-upgrades.md#plan-handoff) guide implementation; this workspace delivers design documents, typed contracts and synthetic fixture specifications. Static validation evidence is recorded separately; historical executable validators are not part of the active package. Exact pins, chart conformance, sizing, hosted-runtime support, live identity permissions and production HA/restore evidence are unresolved qualification inputs, not assumed facts. No application code, chart, installer or runtime acceptance is delivered by this document.

## API configuration qualification

The compiler consumes `DeploymentProfile.spec.api_limits` and OpenAPI surface/owner/caller metadata. Compile only declared operations into each listener and public ingress allowlist; internal listeners and their OpenAPI/docs endpoints remain private. Validate finite request/body/header/depth/SSE/download limits, cursor TTL versus event retention, and idempotency retry window versus receipt/recovery retention. Session secrets, workload identities and cursor-signing keys stay in protected stores; rotation invalidates affected cursors/sessions explicitly. Configure proxy no-buffer/heartbeat/idle behavior for SSE and preserve critical admission/cancellation capacity. Q-API tests the exact ASGI, ingress, browser and IdP composition; syntactic settings alone do not qualify it. Configuration activation uses its private status route, never a browser identity.

## Observability lifecycle and configuration

`DeploymentProfile.spec.observability` is required. Its absent mode resolves to `external`, with independent metrics/logs/traces `TelemetryExportBinding` and `TelemetryQueryBinding` records. [Typed schema](../schemas/domain.schema.json) and [compiler predicates](observability.md#configuration-and-compiler-predicates) own TLS, SecretRef consumers, queue storage/identity, backend mappings, finite budgets and validation. Missing bindings fail preflight; unreachable remote endpoints yield degraded telemetry health without backend installation. No legacy mandatory-VictoriaMetrics switch or compatibility alias is retained.

External installs include scoped OTel collection and export only. Self-hosted mode explicitly enables the [complete HA bundle](observability.md#optional-self-hosted-ha-bundle) and its separately owned releases/dependencies; bundled endpoint/query bindings must resolve to those releases. The bundle target is the current declared cluster; an independently operated bundle uses its own deployment profile and is an external destination from the product's perspective. The product installs neither an object store nor a new cluster implicitly. Freeze exact SDK/Collector/exporter/receiver/operator/chart/backend/plugin and MCP pins under Q-OBSERVABILITY.

The optional [Nebius profile](observability-nebius.md) resolves `provider_binding` against the versioned exporter/backend registry. Preserve the declared project/region in endpoint templates and signal-specific credential/project headers; register customer-ingested and provider-emitted metric datasets separately. Reject mixed providers, wrong read authentication/dialects and declarations shorter than the 14-day history requirement. Trace-retention declarations remain unproven until independently qualified. Generic external gRPC and metrics remote-write use their own registered profiles; they are not aliases or automatic Nebius fallbacks.

External Grafana and its independent watchdog are operator-supplied prerequisites outside the application-cluster failure domain. The product may reconcile explicitly owned remote Grafana assets through the existing lifecycle binding; it does not install that external service. Require all eight provider gates and applicable OBS evidence before production activation. Authorized nonproduction qualification follows the existing [development-slice trial boundary](installation-and-upgrades.md#development-slice-integration-trials), preserving real authority/custody controls and separate fixture setup. It does not pass release gates or enable production. A subsequent outage of a qualified binding yields bounded degradation. Runtime configuration cannot mark a gate passed.

Grafana bindings default to export-only. Explicit managed provisioning uses a lifecycle job and separate service binding, inventories only declared owned UIDs/folders/alert groups and rejects collisions. Reconcile and roll back only owned resources; preserve unrelated resources. Provision data-source query credentials through protected runtime secret delivery, never Helm values/history, dashboard files or telemetry. Application upgrade/rollback cannot redirect a persisted export queue to a different destination or tenant. Record original authorized drain or bounded quarantine/discard before retiring queue volumes.

OBS-01–OBS-16 are runtime qualification gates, not installation-script success checks. Introduce instrumentation with every component and complete the external API/dashboard slice before optional storage implementation. Backend maintenance, retention, volume ownership, operator permissions, backups and independent watchdog ownership must be declared before the HA profile can be selected for production.

## Separate domain database and memory profiles

DeploymentProfile.spec.domain_databases requires application_db, knowledge_db and memory_db bindings, each with its own owner/runtime/migration role, credential SecretRef, connection pool limit, access grants, migration ledger and object namespace. The shared physical cluster budget includes all pools plus critical/maintenance reserve; no database owner/runtime grant may cross domains. Secret values remain outside configuration. `schema:aep-schema` may package all three migration sets; each job targets one ledger with one migration identity. `application-schema`, `knowledge-schema` and `memory-schema` must finish before core serving starts.

Memory API, memory-read-mcp and memory-submit-mcp are distinct workload profiles in the existing backend artifact. Read/submission adapters share code and Memory policy, with separate process identity, credentials, audiences, quotas and grants. Configuration administration must enroll and qualify each exact identity/authentication-profile/resource tuple independently. Disabling submission does not erase accepted jobs; disabling retrieval denies new reads. The administration generation and emergency denial fences apply to both direct and MCP calls.

Independent model and embedding configuration follows [memory model profiles](knowledge-retrieval-and-memory.md#independent-model-profiles). Catalog model IDs are documented candidates; routing_key and exact provider revision are operator-supplied. Validate closure before activation; no implicit model, provider or embedding-space fallback.

## Context compiler release policy

Mandatory context compilation uses the existing API/controller services and signed policy/tool/skill artifacts. No hook may replace mandatory context compilation. Hosted hook manifests use the separate isolated extension path; Codex CLI/App Server and native-helper examples are not the selected runtime. Pin compiler, serializer, runtime, schemas and full transitive dependencies. Protected application storage owns prepared input and continuation records; no second conversation database or service is introduced.

## Task runtime credential and execution boundary

The trusted supervisor and platform adapter belong to C-20. C-21 contains trusted SDK coordination and scoped helper-request/status clients; it never runs repository commands. C-33 contains executed code and workspace state. The parent local-execution start command activates a bounded scope only; individual SDK helper phases start once through controller admission. Parent settlement waits for all phases and descendants to be proven quiescent.

The controller issues task-control mTLS material only after verifying the trusted coordinator workload/template, current instance/incarnation/lease revision and task epoch, independently of optional workspace allocation. Bind the short-lived certificate to the server-owned task record, exact listener/route grants and lease deadline; it is not a general service certificate. Mount private material read-only outside workspace/context/artifact paths, rotate through the current authenticated controller lease, and deny renewal after cancellation or fencing. Revocation is checked on every operation, independent of certificate expiry. No issuer key enters the Pod. Model-data and admitted MCP audiences use separate scoped capabilities. Preflight proves the complete fresh coordinator-lease prepare/dispatch/tool path; a model bearer never authenticates control requests.

The trusted platform supervisor is a controller responsibility outside the C-33 workspace trust boundary. Its own identity alone writes generation-bound execution lifecycle receipts. Local tools run in a distinct qualified containment scope with bounded shared workspace access and no runner credentials or supervisor sockets. Pin that platform interface and its image/permission/resource envelope with the release; failure to prove start deduplication, independent termination or isolation blocks code repair. The supervisor executes admitted commands and cleanup only; Temporal remains the scheduler and recovery owner.

## Dynamic project execution ownership

### Local ownership normalization foundation

`aep_deployment.plan.normalize_owned_resources` consumes already resolved profile,
instance, render-scope and grant inputs. It returns only immutable sorted
`cluster_binding/api_group/kind/namespace/name/owner_instance_id` records. It
performs no I/O, rendering or deployment. Full catalog/schema/cryptographic
qualification remains with the complete compiler and its trusted input owners.

Version selects the exact GVK scope, but does not distinguish duplicate object
identities. Core Lists are flattened and hooks retained; even empty Lists require
a selected authorized owner. Namespaced objects use their instance's explicit
namespace. Operators and sites match their declared bindings. Cluster objects
require separate exact grants to selected foundation/operator owners; rendered
labels and annotations never grant authority. On the installation cluster,
the project namespace prefix is reserved even when no Namespace object is rendered.
A remote site's namespace belongs to its explicitly bound separate cluster.

An optional observation must describe the same target and contain unique resource
identities, nonempty UIDs and complete matching deployment/owner/instance/release
coordinates. `None` supports offline structural planning only. The apply owner
must re-observe ownership and UIDs under its deployment lock. Bounds and cycle
checks reject malformed render trees with fixed public-safe errors.

### Project lifecycle controller

The project-lifecycle Deployment belongs to C-02 in the combined product chart (the predecessor catalog uses aep-core), starts after application schema readiness, and uses a distinct workload identity/entrypoint. It owns only deterministic project namespace provisioning, baseline network policy and quota reconciliation under [PROJECT-PROVISION](../protocols.json). Its API/database authority is restricted to project lifecycle receipts and readiness; it has no project-content or model authority. Cluster permissions to create namespaces are confined by deterministic name/ownership admission and independent UID checks. C-20 cannot create namespaces. Static charts never adopt dynamic project namespaces. Installation runtime-content registers immutable content in control; no task workspace is launched there. Readiness in W-04 is required before SandboxAgent admission.

## Nebius workload identity packaging

The [workload identity contract](nebius-workload-identity.md) adds explicit
renewable machine identity to eligible Nebius IAM API consumers. Kubelet-projected
JWTs and in-memory IAM tokens are not persisted Kubernetes Secrets. The default
Secret backend still owns credentials needed by other destination protocols.
The consumer chart owns its dedicated KSA/projection; IAM trust/grant lifecycle
has its separately declared infrastructure owner. Reject projections on runner
or sandbox Pods and credential-bearing unapproved sidecars. Pin the Nebius SDK
closure in the trusted image; no runtime installation or CLI token subprocess.

An eligible registry publisher can obtain a short-lived IAM token through that
SDK path. Its existing private protected handle resolves a runtime credential
delivered directly to the registry client; logs, layers, artifact bundles and
persistent client configuration must not retain it. Publisher identity, runtime
identity and signing-key custody stay separate. Public anonymous pulls need no
federation. CI with a custom OIDC issuer must pass provider eligibility and
renewal/scope qualification before this profile is enabled.

## Distributed Run and extension alignment

Bundle private executable dependencies in protected object artifacts built by isolated jobs. Use fixed qualified runtime images; do not install packages into coordinators or mutate environments at session startup. Keep deployment and hosted extension activation records distinct.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Customer build/publication tooling — edition 1.34

[Native delivery](git-repositories-and-artifact-registries.md) uses the existing
sandbox/integrations/effects packaging owners. Add pinned qualified Git/SSH,
BuildKit, Helm and provider adapter/toolchain closures to the applicable images and
release inputs; do not add an external CI platform or shared credentialed build daemon.
The BuildKit/gVisor composition must satisfy I-13 before activation. Customer source
and artifacts remain protected and separate from public AEP product-release inputs,
registry identities and publisher credentials. No application images are built by
this design-package change.

## Native builder profile boundary

Ordinary application and C-33 controls remain the default. Native image builds use the separately admitted [BuildExecutionProfile](portable-execution-profiles.md), allowing only approved sandbox-local root/capabilities/escalation inside qualified gVisor. Host isolation, credential exclusion, offline network policy, resource limits and independent termination remain mandatory.

## Temporal server implementation selection — 2026-12-04

Implement the existing C-08 custom assembly under `deploy/temporal`, as one Go
module, without an engine fork, proxy, policy service or additional scheduler.
Pin upstream server `v1.32.2` and its API dependency `v1.63.5`; use Go `1.26.11`.
The upstream module requires Go `1.26.10`; the selected patch contains subsequent
security fixes. These are implementation inputs, not qualified release images.
The Python SDK candidate is not introduced by this server-only contribution.
Keep `go.mod` and `go.sum` in this component and tool/cache/build output private.
Use ordinary upstream server construction with `WithClaimMapper` and
`WithAuthorizer`; retain upstream configuration and shutdown ownership. This
initial contribution supports only the frontend service; reject any other service
selection. Other server services require their own identity qualification.

### Protected immutable startup policy

Read one bounded, regular, non-symlink policy file from a protected installation
input. The installed assembly verifies its exact SHA-256 against a separately
supplied protected installation pin before parsing. This detects substitution;
the digest is not a signature or proof that configuration was approved. C-10 and
the release/installation owner still authenticate its provenance. Reject unknown
fields, duplicate keys, duplicate or ambiguous identity bindings, invalid values
and unsupported schema versions. No environment or request-header role fallback.

The closed JSON object contains `schema_version` (1), `policy_id`,
`deployment_id`, `environment_id` and a nonempty bounded `bindings` array.
Each binding contains `workload_id`, `role`, `namespace`, a `san` object with
`kind` (`dns` or `uri`) and exact `value`, and `certificate_sha256` identifying
the approved DER leaf. A worker binding additionally contains
`worker_deployment_name`, `worker_build_id` and `release_digest`; other roles
must omit these fields. These are protected identity constraints, never proof
that the process actually executes that build. Configuration/release qualification,
the authenticated worker adapter and C-10 registration provide that separate join.
Bounds are explicit and finite; repeated identical bindings are invalid.

Use only the TLS connection's successfully verified chains and exact leaf SAN;
require all accepted chains to identify the same presented leaf. Reject missing
verification, no match, multiple matches, expired/not-yet-valid leaves and a
leaf digest mismatch. Compare SANs exactly, without CN, wildcard, case-folding,
URI normalization or bearer/header fallback. Reject duplicate matching SANs.
The authorizer independently derives the binding from verified TLS peer context
on each RPC, including current certificate validity; it must not trust caller
Claims or cached mapper output as sufficient authority. Do not log certificates,
policy contents or request payloads. Denials use bounded fixed reason codes.

Load policy once at startup. Rotation installs a new approved policy and restarts
the affected server processes through upstream drain semantics; removing a leaf
pin revokes it only after every serving process has adopted that policy and old
connections have drained. A rolling update is not immediate global revocation.
Do not claim hot reload, CRL/OCSP or instantaneous revocation. The installer owns
that rollout and its observed completion; this library starts no watcher.

### Initial frontend authorization surface

Compile the full RPC allowlists in the assembly; policy files cannot add methods.
Each binding authorizes exactly one logical namespace. Every namespaced request,
including embedded cross-namespace command targets, must match that namespace.
Supply `WithDynamicConfigClient` with an immutable upstream `StaticClient`: set
`frontend.enableTokenNamespaceEnforcement=true` and
`system.disableStreamingAuthorizer=false` globally. Reject a separately configured
dynamic configuration file in this initial fixed-settings mode. Other settings
retain upstream defaults; no file watcher can later weaken these controls.
Unknown methods, roles, missing namespace, namespace mismatch and ambiguous
request metadata deny. A matching role does not grant application tenant, Case,
project, task-queue, source or effect authority.

The initial application surface uses these full method suffixes under
`/temporal.api.workflowservice.v1.WorkflowService/`:

| Role | Methods |
| --- | --- |
| `relay` | `StartWorkflowExecution`, `SignalWorkflowExecution`, `DescribeWorkflowExecution`, `GetWorkflowExecutionHistory` |
| `worker` | `PollWorkflowTaskQueue`, `RespondWorkflowTaskCompleted`, `RespondWorkflowTaskFailed`, `GetWorkflowExecutionHistory`, `PollActivityTaskQueue`, `RespondActivityTaskCompleted`, `RespondActivityTaskFailed`, `RespondActivityTaskCanceled`, `RecordActivityTaskHeartbeat`, `ShutdownWorker`, `RecordWorkerHeartbeat`, `FetchWorkerConfig` |
| `observer` | `DescribeWorkflowExecution`, `DescribeTaskQueue`, `DescribeWorkerDeployment`, `DescribeWorkerDeploymentVersion` |
| `release` | `DescribeWorkerDeployment`, `DescribeWorkerDeploymentVersion`, `SetWorkerDeploymentCurrentVersion`, `SetWorkerDeploymentRampingVersion` |
| `recovery` | `DescribeWorkflowExecution`, `GetWorkflowExecutionHistory`, `ResetWorkflowExecution`, `TerminateWorkflowExecution`, `RequestCancelWorkflowExecution` |
| `bootstrap` | `RegisterNamespace`, `DescribeNamespace` |

All mapped roles may call exactly `GetSystemInfo` without a namespace and the
explicit unary `/grpc.health.v1.Health/Check` with request Service exactly equal
to upstream `frontend.WorkflowServiceName`. The same frontend gRPC server and
authorization interceptor receive this actual request. Reject empty or other
service names and streaming Watch. Require authenticated TLS identity for both. No anonymous readiness exception,
namespace wildcard, OperatorService admin, Schedule, Query, Nexus, standalone
Activity or completion-by-ID path is selected in this initial contribution.
Explicitly deny streaming handshakes, whose upstream CallTarget has no namespace
or request body; retain `system.disableStreamingAuthorizer=false`. This is an
initial supported subset and does not satisfy P-38's eventual positive streaming
and complete internal-operation qualification.

Upstream `internal-frontend` replaces the configured mapper with an internal
admin mapper. Reject selection of that service in this initial assembly; never
accept its admin Claims as external authentication. History, matching, internode
transport and system-worker authorization remain distinct owners. Preserve their
separate mTLS identities; do not give external callers the system namespace or
introduce an internal wildcard. Actual required internal/bootstrap RPCs must be
traced and explicitly qualified before a complete server deployment claim.
Do not automatically expand allowlists in response to a denied call.

### Implementation and qualification boundary

Test the strict policy parser, real test-CA verified chains, exact SAN/leaf joins,
expired certificate on an existing context, header/Claims spoofing, role matrix,
unknown RPC, namespace and embedded-command mismatch, bootstrap/health scoping,
and stream/internal-frontend denial. Build the actual pinned assembly and inspect
its linked module versions. Keep native service execution, actual mTLS matrix,
internal/bootstrap behavior, retained PINNED worker routing, Linux amd64 image,
drain/revocation and P-38 qualification separate from unit/build evidence.
The initial assembly is implemented with 245 passing component cases, successful
vet/module/format checks and an actual Darwin ARM64 build whose linked versions
match these pins. This is not native server or P-38 qualification. The startup
validator also rejects frontend HTTP gateway, debug/development logs and pprof;
Prometheus and other diagnostic listeners retain their separate deployment,
network and observability ownership. This does not claim complete upstream log
redaction or mTLS on every listener. No whole-slice acceptance status advances.

The existing Makefile and CI include this module. The sync-temporal target
prepares and verifies modules; check-temporal requires the exact local compiler
and runs format, module, test, vet and build checks without module/toolchain
downloads. The project-level check-offline remains a portable-test selection,
not a network sandbox: its Python wheel build may still fetch isolated build
dependencies. See the [component guide](../../../deploy/temporal/README.md).

Sources: [upstream module](https://github.com/temporalio/temporal/blob/v1.32.2/go.mod),
[Go security patch](https://go.dev/doc/devel/release#go1.26.11),
[server extensions](https://github.com/temporalio/temporal/blob/v1.32.2/temporal/server_option.go),
[TLS and stream interceptor](https://github.com/temporalio/temporal/blob/v1.32.2/common/authorization/interceptor.go),
[CallTarget and authorizer](https://github.com/temporalio/temporal/blob/v1.32.2/common/authorization/authorizer.go),
[internal frontend mapping](https://github.com/temporalio/temporal/blob/v1.32.2/temporal/fx.go),
[pinned RPC declarations](https://github.com/temporalio/api-go/blob/v1.63.5/workflowservice/v1/service_grpc.pb.go),
[frontend interceptor wiring](https://github.com/temporalio/temporal/blob/v1.32.2/service/frontend/fx.go),
[health registration](https://github.com/temporalio/temporal/blob/v1.32.2/service/frontend/service.go),
[immutable dynamic settings](https://github.com/temporalio/temporal/blob/v1.32.2/common/dynamicconfig/static_client.go).

## Deployment ownership observation — 2026-12-04

Implement one bounded authenticated Kubernetes reader in the existing deployment
control package. It produces immutable observed facts, not a deployment lock,
SQL mutation grant, configuration approval or verified release. Positive fence
bootstrap, retained verification, activation and takeover remain separate owners.
The installer-held I-01 coordination Lease is independent of the delegated
lifecycle Job. Do not equate its holder with the Job or Pod.

The closed protected expectation has schema_version 1, deployment_id,
environment_id, owner_id, cluster_binding, operation_id, deployment_lock_id,
release_manifest_digest, registration_instance_id and expires_at. It additionally
contains coordination_namespace and workload_namespace objects with name and uid;
lease with name, uid and holder_identity; job with name and uid; and pod with
name, uid, container_name, image and service_account_name. The image is an exact
protected repository-at-SHA256 declaration, not authenticated release evidence.
Use existing bounded identifier/digest/protected-input conventions and reject
unknown input keys. Credentials stay in explicit protected runtime files.

Fetch current objects through an explicitly trusted API origin and CA, with the
selected protected token. Disable ambient proxies, credential discovery and
redirects; construct fixed API paths from validated names. Use ordinary current
GET semantics with resourceVersion unset, never zero. Bound the entire observation
to 60 seconds, each GET to at most 5 seconds, each response to 1 MiB, aggregate
response bytes to 8 MiB and request count to 128. Poll no faster than twice per
second. Preserve the earlier applicable expiry and monotonic deadline across
retries; no observation resets the total budget.

Require exact Namespace names and UIDs, without making either namespace exclusive
to this deployment. Match the protected Lease, Job and Pod UIDs; reject deletion,
Job suspension/termination and a nonrunning or terminated selected container.
Require the Pod's controller owner to be the exact Job UID and require
registration_instance_id to equal the actual Pod UID. Match the selected service
account name on the Job template and Pod. Preserve any existing component meaning
of the instance-id annotation; it is not reinterpreted as a Pod UID.

Use existing aep.nebius.com/deployment-id, owner-id and cluster-binding annotations
on the Lease, Job and Pod, together with aep.nebius.com/environment-id and
deployment-lock-id. Job, its PodTemplate and Pod additionally retain
aep.nebius.com/operation-id and release-manifest-digest; the PodTemplate has the
same deployment/environment/owner/cluster/lock joins. Annotations are cross-checks,
never sufficient ownership or permission evidence by themselves.

Under the exact Lease UID, holder and transition count, observe an advancing
renewTime within the first observed finite leaseDurationSeconds. Track elapsed
age with the observer's monotonic clock rather than comparing the holder's
wall clock to database time. Reject regressions or identity changes; fresh final
Namespace, Job, Pod and Lease reads must still satisfy the original bounds.
Lease renewal neither extends the protected expiry nor permits reacquisition.
An unavailable, expired or ambiguous observation grants nothing.

Return only bounded immutable identities, resource versions and observation
metadata. Keep the selected container's observed imageID separate from its declared
image: a runtime platform digest need not equal a multi-platform index digest.
Neither field authenticates the release. Return the observed service-account name
without claiming service-account UID or token-issuer verification. Do not retain
tokens, certificates, raw API objects or payloads in observations or diagnostics.

Future fenced lifecycle writes must compose actual current caller registration,
authenticated configuration/release verification and this observation with the
authoritative SQL fence. Network reads stay outside SQL locks. Lease observation
and SQL are not atomic: observed loss stops new dispatch; committed database
invalidation is the serialized write cutoff. No caller-created success boolean
or typed record alone may substitute for those owners. Initial observation work
does not create Kubernetes objects, acquire a Lease, issue credentials, renew
ownership, prove old-writer quiescence or enable recovery reopening.

Sources: [object UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/),
[Job duplicate execution](https://kubernetes.io/docs/concepts/workloads/controllers/job/),
[current GET semantics](https://kubernetes.io/docs/reference/using-api/api-concepts/#semantics-for-get-and-list),
[Lease fields](https://kubernetes.io/docs/reference/kubernetes-api/cluster-resources/lease-v1/).

## Fixed Knowledge and Memory installation custody

The selected domain chooses a fixed source profile, never permission or a caller
runner. Separately protected domain database/schema authorities join the genuine
original installation and journal, signed profile/binding, exact schema artifact
and selected ordinary wheel. Knowledge and Memory manifests retain unchanged
M1/M2 and postconditions 1. Their ordinary packaged inventories and signed schema
catalog entries depend on the exact `wheel:aep-python` instance.

The composed application profile requires migration 66 and postconditions 16.
M66 registers the accepted empty mandatory-duty assignment schema and adds its
fixed catalog verification.
M65 creates empty Case-worker bindings after M64 duty-policy storage and M63
defaults. Current catalog verification includes exact Case, assignment, policy and defaults
predicates without creating enrollment or authored originals. Dispatch verifies
the actual contiguous ledger prefix, executes only missing units, and verifies
the fixed current catalog on completion and replay without replaying historical
DDL. Full installation verification retains the additional immutable checksum,
origin and seal checks. All M1–M64 metadata and source closures remain unchanged.

Fresh absent-schema creation commits immutable checksums and schema provenance
with an empty domain-original relation. A separate witnessed database transition
inserts the complete original plus original journal locator. Neither phase
invents application platform tables, enrollment or allocation-purpose authority.
Domain-separated witnesses preserve one dispatch and observation-only recovery;
complete fixed catalog and exact canonical-byte readback are required.

Available protected authority pairs, reservation and journal operations must be
distinct and internally joined. No authoritative inventory of other workspaces
is available at this interface, so global cross-workspace operation uniqueness
remains a design/proof gap. Ambiguity fails closed. See the
[implementation and evidence boundaries](../../development/domain-installation-custody.md).
