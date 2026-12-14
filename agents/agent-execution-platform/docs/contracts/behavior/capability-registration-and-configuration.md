# Capability registration and configuration

> Active design revision 2026-11-25. Runtime qualification remains not-run.

This document owns **trusted product release and deployment configuration**. Tenant/project
uploads and self-service installation are owned by [hosted extensions](hosted-extensions.md).
Product admission and Git publication below apply to trusted runtime/adapters and curated
first-party releases; they are not prerequisites or alternate paths for hosted installations.

## Contents

- [Scope and authority](#scope-and-authority)
- [Definition and dependency contract](#definition-and-dependency-contract)
- [Product admission workflow](#product-admission-workflow)
- [Administration workflow](#administration-workflow)
- [Probe authority and discovery](#probe-authority-and-discovery)
- [Git publication and ordered activation](#git-publication-and-ordered-activation)
- [Agent loading and emergency revocation](#agent-loading-and-emergency-revocation)
- [Delivery and operating evidence](#delivery-and-operating-evidence)
- [Initial and direct-Git configuration](#initial-and-direct-git-configuration)
- [Public-web capability profiles](#public-web-capability-profiles)
- [Administrator connections and immediate availability](#administrator-connections-and-immediate-availability)
- [Memory consumer classes](#memory-consumer-classes)
- [Human role and tenant facade alignment](#human-role-and-tenant-facade-alignment)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Scoped administration permission categories](#scoped-administration-permission-categories)
- [Workspace capability bindings — edition 1.38](#workspace-capability-bindings--edition-138)

## Scope and authority

This contract extends the existing signed RegistryBundle into a capability catalog. It introduces no service, database, agent framework or direct model call. The API, workers, integration adapters, credential lifecycle, compiler and lifecycle Jobs retain their current owners. Registration and configuration are deterministic operations. Runtime implementation is absent in this workspace.

Platform product maintainers admit reusable definitions through product Git and release CI. Environment-authorized platform administrators configure admitted definitions through private Git, either directly or through the administration UI. Project Install tools permission uses the application-managed installation API. Project agent configuration may narrow existing deployment bindings; it cannot publish tenant uploads into product Git. Tenant membership alone confers no administration permission. Agents may select permitted tools and optional skills; they cannot register content, install packages, widen permissions, manage credentials or access administration endpoints.

| Authority | Owned information |
| --- | --- |
| Product Git and signed ReleaseManifest | Skill/server/tool/profile definitions, integration code, schemas, evaluation evidence, and the sole agent role catalog |
| Private deployment Git | Selected release, enabled bindings, destinations, resource restrictions, credential references, and desired configuration |
| PostgreSQL | Drafts, quarantined candidate metadata, identity/connection metadata, operation receipts, review/activation observations, audit, durable reversible availability and current deny overlays |
| Kubernetes Secrets | Sole baseline credential backend for secret values and OAuth tokens; never Git, model context or ordinary API responses |
| Task role bundle | Resolved skill/tool/policy/configuration identities, covered by the existing role_bundle_digest |

[capabilities.json](../capabilities.json) is the source inventory, not an installable registry or another role map. It enumerates the current skill sources, approved integration families (including the conditional VictoriaMetrics MCP server) and logical tool profiles. Counts come from the catalog rather than duplicated prose. Release CI materializes exact typed definitions and pins their content in the existing RegistryBundle and ReleaseManifest. [catalog.json](../support-agent-skills/catalog.json) remains the only support role-to-skill map, with mandatory and optional sets. [Platform templates](../agent-templates.json) own general execution roles. The existing compiler produces one admitted role catalog from those templates and enabled subsystem records; general-agent startup and dispatch do not require support sources. Existing RoleBinding selects that compiled catalog and narrows its logical profiles; it cannot grant a new role capability.

## Definition and dependency contract

RegistryBundle version 2 adds SkillDefinition, MCPServerDefinition, ToolDefinition and ToolProfileDefinition. The domain schema owns their fields. Every definition has a stable ID, version, owner, source/provenance, license, compatibility/evaluation evidence and revocation identity. Version labels and names never substitute for content digests. Registry payload digest excludes its own digest and detached signature reference; canonicalization and signature verification follow the release contract. The release manifest binds the registry bytes and referenced schema/content artifacts; no self-referential signing cycle is permitted.

The initial registry carrier is canonical RegistryBundle JSON in a first-party
policy artifact from catalog family `policy:aep-policy`. Select exactly one
manifest artifact matching that catalog ID and the complete raw registry SHA-256;
require `kind=policy` and HTTPS `digest_kind=blob`. Retain its actual artifact ID,
which is distinct from the catalog family ID. The manifest binds the complete
bytes, while `DeploymentProfile.spec.policy_bundle_digest` selects the recomputed
inner registry digest described above. A selected model wire's execution-policy
artifact must differ from the carrier, preventing a full-byte self-hash cycle.
Release authentication of these bytes does not establish independent verification
of `signature_ref` or qualification of referenced contents. The initial bounded
model-wire checker and its remaining closure limits are specified in
[FEAT-026](../../design.md#initial-release-bound-model-wire-reference-checks).

- Skills bind an approved artifact, entrypoint and complete file manifest. Resolve dependencies transitively with deterministic ordering. Reject cycles, missing references, duplicate IDs, duplicate native names, duplicate canonical file paths, links/escapes and digest mismatches. The curated first-party instruction bundle admits SKILL.md and declared references/assets. Hosted executable resources use the isolated execution profiles and automated validation in the hosted-extension contract; they cannot be smuggled through a non-executable reference. Apply archive entry-count, expanded-byte, depth and file-size limits before extraction into an isolated directory; reject symlinks and device entries.
- Skill dependencies may require tool profiles but never confer them. The role's admitted profiles must already cover the full dependency closure. Missing mandatory content or tools blocks task admission. Missing optional content produces an explicit coverage limitation, unless that content is a dependency of a mandatory skill. Never drop a mandatory dependency to fit the model context budget.
- MCP server definitions bind deployment type, exact supported transport/protocol/auth profiles, configuration schema, trusted adapter, and a pinned executable artifact or hosted-service qualification. Managed stdio executes only in the approved integration workload, not in an agent task. Hosted qualification records service identity, catalog fingerprint and observed behavior; matching metadata is not proof of unchanged implementation.
- Tool identity is the application-controlled server ID plus exact server-local name. Native and domain routes also receive definitions, so every logical profile resolves deterministically. Reject wildcard exposure and conflicting names within one server. Multiple servers may use the same local name only through disjoint qualified bindings. The release owns model-visible descriptions, annotations, input/output schemas and risk classification. Server-supplied annotations are not authorization.
- Passive reads use trusted adapters. Active reads and effectful operations require an admitted action template and existing effects authority. A new authentication scheme, resource semantics or write operation requires adapter/writer review; metadata alone cannot add it. IntegrationProfile retains destination binding, credential mode, scope, limits and writer-route responsibilities and now references admitted server/tool IDs. Its allowed_read_tools must equal the passive-read subset selected by tool_definition_ids. ToolDefinition.kind=mcp uses the selected MCP server; native/domain tools bind their named trusted route separately.

The product compiler resolves trusted runtime artifacts only from the selected verified release. The effective extension compiler additionally resolves scoped immutable artifacts admitted through the hosted installer. Private configuration cannot supply arbitrary archives, MCP executables, skill text, prompts or schema replacements. The public MCP Registry and plugin manifests can seed a reviewed candidate; discovery does not admit or authorize one. Native Agent Skills is the baseline. Skills over MCP remains conditional on exact host conformance; it is not enabled by this contract.

## Product admission workflow

1. Author supplies definition metadata, portable SKILL.md content or integration source, schemas, dependency declarations and evaluation/conformance cases.
2. Product CI validates structure, closed references, duplicate identities, bounded paths, provenance/license, exact digests and compatibility. Skill CI checks routing, mandatory loading and representative task outcomes. Integration CI checks complete pagination, authorization partitions, schema/metadata drift and effect routing.
3. A platform maintainer reviews the changed capability and admitted compiled role catalog. A role grant is an explicit product change, never inferred from a dependency.
4. Release CI publishes a signed registry/skills bundle and manifest. Compatible unchanged application images can be reused by digest. New artifacts still require new release identity and qualification evidence.

## Administration workflow

The project UI presents approved shared Skill, MCP server and tool definitions with project bindings in disabled, pending, unavailable and revoked states; unadmitted submissions remain in the separately authorized platform quarantine view, plus dependencies, connection requirements, permissions and review state. [Administrator capabilities and connections](administration-and-connections.md) owns the four areas, inventory projections, credential onboarding and reversible toggles. Forms derive from reviewed schemas; they cannot execute schema-provided code. Render capability and Git content as untrusted text. Use existing authenticated browser sessions, CSRF, current environment-scoped platform authority or explicit project agent-administration authority for operational bindings; shared-definition governance remains separately tenant-scoped, as selected by the explicit API surface and sanitized problem responses. The agent runner receives no administration routes or publisher credentials.

DeploymentProfile requires ConfigurationRepositoryBinding through the existing installation/private configuration path, including installations configured directly through Git. This is the source for required desired-revision identity at activation; it is not conditional on using the UI. It binds one environment, provider (GitHub or GitLab), supplied service binding, repository, target branch, exact permitted configuration paths, publisher credential reference, review policy and finite operation budget. It cannot be edited by the draft it authorizes. Neither provider is optional in V1 implementation qualification; a deployment may select either. No publisher credential may merge or bypass protected-branch policy.

CapabilitySelection contains typed capability service bindings, integration profiles and existing RoleBindings. These are the complete desired capability-managed sections, not a merge patch. The compiler derives the editable binding IDs and allowed kinds from verified release integration schemas and current environment ownership. New IDs require an admitted integration definition and must not collide with existing bindings. Reject unrelated IDs, identity-domain settings and infrastructure kinds (object storage, models, extraction/embedding), protect the entire repository-publisher/installer destination and credential-reference closure, and reject deletion or mutation of bindings referenced outside the managed capability graph. Even a capability-kind binding is immutable through this UI when shared with those protected consumers. The separate [model editor](model-provider-administration.md) is a required extension with its own typed API and platform authority; it does not widen this MCP editor. Empty selection removes only unreferenced capability-owned bindings; it never clears the global service-binding list. The publisher preserves every unrelated base configuration section. Scope-profile, policy and role references resolve against the selected release and existing environment configuration. Changes to selected release require compatibility and full compilation; they cannot carry unrelated deployment edits. Raw credentials are rejected, including embedded credentials or sensitive query parameters in endpoints. Sensitive endpoints remain in private configuration; responses, logs and traces apply field visibility and redaction.

| Operation | Route | Result |
| --- | --- | --- |
| Browse definitions and availability | GET /v1/admin/capabilities, GET /v1/admin/capabilities/{id} | Scoped pages/details |
| Create/list/read a draft | POST/GET /v1/admin/configuration-changes, GET /v1/admin/configuration-changes/{id} | Immutable candidate plus revision |
| Revise a draft | POST /v1/admin/configuration-changes/{id}/revisions | New revision; prior evidence invalidated |
| Validate, probe, submit for review | POST /v1/admin/configuration-changes/{id}/validate, /probe, /submit-review | 202 durable operation reference |
| Observe an operation | GET /v1/admin/capability-operations/{id} | Current authorized receipt |
| Read publication/probe evidence | GET /v1/admin/configuration-publications/{id}, /v1/admin/capability-probes/{id} | Sanitized evidence |
| Emergency deny | POST /v1/admin/capability-revocations | 202 operation after committed denial barrier |
| Observe deny/cleanup | GET /v1/admin/capability-revocations/{id} | Fence and reconciliation receipt |

OpenAPI owns exact methods, schemas, status links and headers. Operational list cursors bind tenant, application project, environment, current visibility and filter digest, with stable pagination and finite bounds. Signed-definition lists default to the environment's active release; the complete /v1/admin/inventory also includes pending and retained entries; an optional admitted release digest selects another version for configuration. Each CapabilityView returns an opaque capability_view_id bound to tenant, environment, release and exact definition. GET /v1/admin/capabilities/{id} consumes that ID, not a reusable skill/tool name. Detail IDs resolve their tenant/environment before authorization; caller-supplied environment cannot rebind an object. Unknown or inaccessible objects use the established non-disclosing error convention. Draft/command writes use API-IDEMPOTENCY and expected_revision; same key plus different bytes conflicts. A draft revision computes candidate_digest from canonical intent and configuration_digest from complete rendered private configuration. Neither digest is client-authoritative. Every read and retry rechecks current administrator access, even for existing receipts.

Validation performs schema, release signature/artifact, dependency, policy, entitlement, scope, credential-reference and budget checks. New connections may be reserved inertly before review; missing credential/probe evidence is explicit and blocks activation, not submission of the exact binding for review. Reviewed enrollment precedes authentication, and activation still requires fresh candidate verification. The preview is derived from that exact candidate, not from a second mutable form state. Editing increments the revision, clears validation/probe/publication eligibility and requires another review submission. A submitted revision remains immutable; later edits create a new candidate/review lineage and cannot mutate the reviewed head silently.

Draft candidates and their operation/review metadata use the `configuration_drafts`
classification in [the inventory](../information-boundaries.json). They remain
unactivated PostgreSQL records; only reviewed private Git advances desired state.

The private current-base native-only compilation prerequisite accepts the complete
ConfigurationChangeCreate but treats its non-native arrays as immutable global
context: exact ordered payload integration profiles, complete authenticated
RegistryBundle roles, and payload services filtered by CapabilityServiceBinding's
existing kind enum. Duplicate identities, changed context and unrepresentable
empty-role bases refuse. Excluded services stay untouched. Exact equality grants
no project ownership, disclosure permission or role qualification and does not
implement the general editable-section projection. Bind every request pin to the
locked original-owned desired import and compute both digests from exact canonical
intent/rendered bytes. This operation remains private, unsigned and nonpersistent;
its detached observation cannot authorize subsequent storage or publication.

The separate private original-owned draft commands reuse those checks inside the
committing current-authority transaction. Protected immutable history retains
complete intent/payload bytes and exact provenance; shared retry receipts and
audit/outbox records contain only safe metadata. Replay checks current authority
and the exact actor, scoped request and retry-key binding before returning the
historical result, even after later desired imports. New revisions use exact CAS.
Precommit failures roll back all effects; postcommit response loss resolves through
the retained receipt. Current-authorized historical reads do not require the old
base to remain current. This private path implements no public draft route, general
editing, review transition or activation. See the
[private draft guide](../../development/configuration-change-drafts.md).

Submit-review publishes a validated nonsecret declarative projection to a private
operation branch under `desired_settings`, without copying draft envelopes or
runtime receipts. That proposal cannot activate authority before review, protected
merge and the existing lifecycle checks.
Resolve the selected Dev/Prod environment independently of caller-supplied paths.
Every publisher allowlist and changed configuration path must be a canonical
JSON/YAML path beneath that environment's `clusters/<environment>/application/`,
using the named input files/subtrees in the [packaging layout](packaging-configuration-and-deployment.md#proposed-customer-private-deployment-repository). Hidden paths are excluded.
A matching but wrong-root allowlist does not authorize publication. Infrastructure,
executable files and another environment's application tree remain excluded.
Opaque application environment IDs must resolve to this deployment binding; their
spelling alone does not establish Dev/Prod identity.

## Probe authority and discovery

Trusted adapters run fixed bounded operations. For authenticated profiles, before secret resolution, authorize the entire definition–destination–credential–tenant–application-project–environment tuple, including namespace/consumer, service identity, allowed resource scope, protocol/auth profile and egress destination. Probe failure never prompts an agent to repair credentials. The existing protected credential lifecycle owns staging/promotion and returns references only. Explicit none connections have null credential identity/generation and never invoke Secret resolution. Probe evidence binds the connection and authentication profile even for anonymous upstreams.

Reject unauthorized redirects and DNS/IP destination changes, prohibit ambient credentials, and enforce destination policy on every connection. Validation itself must not contact arbitrary addresses from a draft. Probe capabilities are limited to the reviewed operation set; potentially effectful checks use existing action/effect admission. A field-valid endpoint is not an authorized destination.

Consume every tools/list page with bounded pages/items/bytes/time, reject repeated cursors and conflicting identities, and treat authorization-specific catalogs as separate observations. Use a stable catalog snapshot mechanism if available; otherwise repeat enumeration within the budget and require matching complete canonical fingerprints. Never union inconsistent pages into a grant. Cache by server, credential generation, authorization scope, tenant, application project, current project authorization revision and environment. Discovery does not expand the approved tool list. Additional tools, schema changes or model-visible metadata changes invalidate the affected binding pending review; compile only the exact release-admitted subset.

CapabilityProbeEvidence binds the candidate digest, integration/server/destination, credential binding and generation, authorization decision, protocol, observed catalog, time window and retained evidence. Recheck its complete binding and freshness before activation. Credential rotation, revoked entitlement, destination change, stale evidence or reviewed-content change requires a fresh probe. Hosted schema equality does not waive behavioral conformance or ongoing drift monitoring.

## Git publication and ordered activation

The dedicated deterministic configuration publisher is an adapter under the existing effects owner, driven by workers and exposed only through authorized admin operations. It uses a narrow provider-neutral contract: inspect base, create/update an operation-owned branch from an exact base, write an allowlisted canonical configuration tree, create/read a review request, and reconcile state. It does not execute repository content, merge, force-push shared branches, edit workflows, change repository settings or run hooks. GitHub and GitLab adapters implement the same contract with provider-specific APIs.

Bind operation ID to tenant/application-project/environment/repository/base commit/candidate digest and a deterministic operation-owned branch name. Serialize on the draft revision. Before writing, verify expected branch ownership/head and exact changed-path set; reject symlinks, path escapes, workflow paths and unexpected base changes. A changed base requires rebase through a new candidate validation/review, not silent conflict resolution. Network calls occur outside database locks.

After timeout or lost response, read the branch/tree/review request and compare exact identities before deciding whether an operation succeeded. Do not issue another blind create. If the provider cannot establish uniqueness or observed bytes disagree, record reconciliation_required. A review request URL alone is not evidence of matching contents. PublicationReceipt binds candidate/configuration digests and actual base/head commits; protected merge must independently establish reviewed tree equivalence, including squash/rebase results, against the final merge commit. A modified review head invalidates previews and probes. CI never executes newly submitted configuration as code.

Protected merge advances the durable desired configuration generation for that environment under CONFIG-CHANGE. Notifications only trigger reconciliation: the trusted observer reads the current protected head and independently verifies review/tree equivalence and Git ancestry before comparing and swapping the prior desired commit/generation. Only a descendant protected head may advance it. Duplicate/stale notifications coalesce against that head; arrival order never determines generation order. Unknown ancestry, force-push or changed review evidence requires reconciliation. Reads happen outside locks and are retried if the expected prior desired state changes. Thus merging A then B and delivering B's notification first cannot later assign A a higher generation.

The lifecycle activation request binds repository/environment, exact reviewed merge commit, configuration digest, generation, selected release, expected active digest, deployment lock and recovery generation. Private CI verifies review/protected-branch policy and compiles/signs exact merged bytes; lifecycle revalidates artifact, evidence and live authorization/readiness before activation. Application-managed publication must be merged; direct-Git changes instead require independently normalized approved ConfigurationReviewEvidence for the protected commit. Probe evidence must match this activated candidate/environment as well as its authorization observation; two agreeing stale observations are insufficient.

At the activation transaction, compare both desired generation/digest/commit and expected active revision. A delayed job for generation N cannot replace N+1, even if active still matches its earlier expectation. Retry of the already-active same generation returns the original receipt. Different bytes at one generation conflict. Readiness failure leaves the old active revision and desired failure visible. Only qualified lifecycle workloads call /internal/v1/configuration/activate; the UI never does.

The lock order is API-IDEMPOTENCY receipt, environment desired/denial generation, draft or operation row, then activation ledger; acquire only applicable rows in that order. No locks span provider/network/probe/credential calls. Workers persist intents/outbox atomically with receipts and own deadlines/retries/cancellation through the existing orchestration. Crash after an external write reconciles observed provider state; crash before activation repeats exact checks. Finite per-environment concurrency and reserved revocation/reconciliation capacity prevent catalog probes starving control operations.

## Agent loading and emergency revocation

Ordinary task admission resolves the complete role-approved closure against one active signed configuration. Lifecycle synthetic verification alone uses the exact staged configuration bound by its protected ConfigurationVerificationGrant, with the same closure and deny checks. Include release/configuration identities, agent template/revision, definition/file/schema/model-metadata digests, applicable support role catalog, policy, resource scopes and effective tool profiles in the existing role_bundle_digest. Optional skills may remain model-selected inside this closure. Recovered tasks cannot silently upgrade it.

Mount admitted skill files read-only at `/opt/aep/skills`. The trusted compiler verifies exact signed closure and includes all required instructions/references before dispatch; drift or omission blocks. The runner uses the official MCP client with reviewed scoped routes/tool schemas. Upstream secrets remain in adapters. Current authorization, denial generations and task fences apply on every call; local allowlists are defense in depth. New releases apply only to newly admitted tasks.

Emergency revocation commits the current deny overlay and dispatch/result-acceptance barrier before returning 202. The async operation covers cleanup, not deferred admission fencing. Target identity includes kind, ID and exact digest; a server/binding denial covers dependent tools, and a skill denial covers dependent roles/tasks. Resolve affected running task closures from retained role-bundle metadata. Return dispatch_fenced only after the authoritative barrier commits; cleanup completion is separate.

If revoked instructions have entered model context, fence subsequent turns, calls, output publication and result acceptance, request interruption and quarantine that continuation. An optional skill being unused does not justify retaining a context in which revoked bytes were loaded. Re-admit from a safe checkpoint with a currently approved release and clean context. Existing effect owners cancel/reconcile in-flight operations; do not claim rollback of an external effect that has already occurred. Denial generations also fence results arriving after a revocation race.

Rollback selects an eligible older signed configuration through a new higher desired generation. It preserves current denials and credential generations; historical grants cannot clear them. This API has no un-revoke operation. Any future restoration policy requires separately authorized audited governance and new qualification, not a config rollback. Denial journal durability and recovery follow existing cancellation/recovery contracts.

## Delivery and operating evidence

Deliver within existing packages: W-01 typed definitions and compiler contracts; W-04 skill and read-MCP vertical slices including task pinning; W-06 admin UI, both publishers and complete review journey; W-08 drift/revocation/rollback and operational qualification. W-02 supplies durable operation orchestration. Product maintainers own definition admission, platform administrators own deployment bindings, integration owners own auth/conformance, and runner/controller owners own loading and fences.

Staging begins with signed skills and one qualified read integration. Run CAP-01–CAP-18, mandatory context stages and lifecycle gates, including both Git publisher journeys, negative tests and rollback drills. Pin the owned runtime/OpenAI/MCP client combination and selected MCP 2026-07-28 protocol; unsupported combinations fail without downgrade. Q-AGENT-RUNTIME replaces the former App Server support prerequisite.

Extend existing API/control, agent, integration and release dashboard families with operation outcomes/age, activation conflicts/failures, missing dependencies, skill load failures, catalog/schema drift, authorization/credential denial, startup latency and revocation barrier/cleanup lag. Metric labels use bounded owner/kind/outcome codes; IDs/digests belong in access-controlled audit/traces, never secrets or arbitrary metadata. Alert on fencing failure immediately and on stuck reconciliation by qualified deadlines. Runbooks preserve denials, contain affected routes/contexts, reconcile effects and require new qualification before re-admission.

Static fixtures exercise deterministic predicates only. Extension allowlists check obvious executable references; actual admission must also inspect content, executable mode and archive entries, since a suffix alone cannot establish instruction-only content. The fixtures do not verify signatures, Git review permissions, signed instruction inclusion, hosted behavior, credential isolation, UI behavior or live cancellation. All runtime acceptance remains not-run until the declared product workflow and independent postconditions are executed.

## Initial and direct-Git configuration

`ConfigurationReviewEvidence` independently binds the reviewed protected commit/configuration tree, repository/environment, candidate, review-policy digest and retained evidence. The observer normalizes this for application-published and direct-Git changes. ConfigurationPublicationReceipt is additional provenance for application publication; it is not mandatory for direct-Git configuration and cannot substitute for verified review evidence. Initial lifecycle import uses desired generation 1 with CAS against absence; later imports require verified ancestry and generation CAS. Activation expects null active digest only for exact authoritative absence, and requires matching independent candidate verification evidence. See [initial configuration and candidate verification](installation-and-upgrades.md#initial-configuration-and-candidate-verification).

Resolve the deployment identity independently from the authenticated lifecycle/lock owner and compare it to the verification grant and evidence; matching grant/evidence deployment IDs alone are insufficient. The synthetic lifecycle predicates use an independent current-deployment observation to exercise this existing target-binding boundary.

Ordinary tasks still use one active configuration. Only a lifecycle-issued ConfigurationVerificationGrant admits isolated synthetic work against the immutable staged candidate before activation. Its finite scope and all ordinary denies apply across children, tools, models, effects and result publication; it cannot be selected by ordinary intake or used to publish customer outcomes.

## Public-web capability profiles

The [Tavily public-web contract](public-web-research.md) adds one hosted server family and two optional role ceilings. Discovery reviews all five tools; only the task-selected exact subset is exposed. IntegrationProfile.public_web_policy is mandatory for the Tavily binding and maps semantic tools to reviewed ToolDefinition IDs. Search/Extract/Map/Crawl are passive_read; Research is active_read with an exact action template and effects route, excluded from allowed_read_tools. Required skill dependencies do not make Tavily mandatory for knowledge-only tasks. Separate qualification gates govern direct retrieval and Research. Administrator disablement and current denials fence both dispatch and results while retaining unknown paid operations for reconciliation.

## Administrator connections and immediate availability

[Edition 1.10](administration-and-connections.md) extends these contracts with IntegrationIdentity, CredentialConnection, CapabilitySubmission and CapabilityAvailability. Platform policy and current scoped permissions remain the permission ceiling; private Git governs deployment configuration only. The durable stable-ID availability overlay only narrows it; unchanged approved capabilities may re-enable immediately after current checks. This is separate from emergency revocation and never clears it. All disable generations survive upgrade/restore and fence dispatch/results; stale enable commands conflict. Curated first-party candidates may enter maintainer product review. Hosted tenant/project candidates remain private and activate through the self-service installation transaction; they use neither Git publisher.

## Memory consumer classes

Edition 1.11 adds consumer_class to static tool profiles. agent_role profiles must exactly cover role-catalog references. external_contributor profiles are separately enrolled; memory-submit is the only initial member and must not appear in ordinary agent roles. memory-read and memory-submit resolve to different exact server/tool definitions, execution routes, credential bindings, audiences and quotas. `capabilities.json.memory_interfaces` binds the schemas to private API operations; release compilation supplies immutable schema/metadata digests. No discovery result or readOnlyHint bypasses the common Memory execution policy.

## Human role and tenant facade alignment

The support role-to-skill catalog and platform agent templates compile into one admitted execution-role catalog, separate from human portal RBAC. General execution requires no support bundle. [Human access](human-access-and-federation.md) defines a separate signed permission catalog and tenant access roles. Existing `/v1/admin/` operations require current `platform.environment.manage` plus explicit environment authority. The finite `/v1/tenants/{tenant_id}/agent-administration/` facade requires the category-specific project administration grants and immutable project ownership for operational configuration, inventory, probes, receipts and callbacks. Shared-definition metadata and tenant-wide restrictive revocation use `tenant.agent.manage` separately; they cannot grant or disclose project operations. Tenant membership alone grants neither.

The facade reuses these deterministic owners and signed review/credential/availability protocols. Tenant changes compose only owned configuration fragments into the current environment baseline; shared bindings, global source/role catalogs, publisher/installer destinations and other tenants' sections remain immutable. Every downstream probe/status/secret/activation binds the initiating tenant and current authority. Tenant federation is a distinct database-owned identity domain; it does not widen this editor or turn a successful login/test into capability authority.

## Distributed Run and extension alignment

The effective bundle compiler combines platform, mandatory tenant and project artifacts by stable namespaced identity. First-party role catalog remains the platform role ceiling; eligible extension roles and current permissions narrow usage. Upload validation/signature does not confer trusted code status.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Scoped administration permission categories

Use [IAM-ADMINISTRATION](identity-and-access-management.md#administration-and-credential-separation) to classify the actual typed change: agent RoleBinding requires agent management, IntegrationProfile/ServiceBinding requires integration management, and credential-bearing identity/destination/scope/binding changes additionally require credential management. Unchanged sections do not require unrelated grants; unknown fields deny. Project models use their separate typed facade and are not MCP capabilities.

## Workspace capability bindings — edition 1.38

[Workspace tools](workspace-tools-and-sandboxes.md) adds contextual onboarding and
immutable selection/attachment resolution over this registry. No duplicate registry
or workspace installation scope is introduced. Exact dependency closure, model-setting
capability metadata, per-principal connection eligibility and effective bundle/adoption
references require coherent strict-schema materialization. Remote catalog drift or
unqualified input requests cannot broaden an agent. Existing CAP and MCP gates remain.
