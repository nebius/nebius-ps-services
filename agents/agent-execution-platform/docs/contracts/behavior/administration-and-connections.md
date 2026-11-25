# Administrator capabilities and connections

> Active design revision 2026-11-25. Runtime qualification remains not-run.

[Hosted extensions](hosted-extensions.md) own Tenant Foundation and Project Tools installation,
including executable skills/hooks and bundles. The curated product/deployment review journeys
below apply only to trusted first-party release changes. They are not an installation queue
for project users; database installation receipts own that lifecycle.

Normative edition 1.29 contract. This extends [capability admission](capability-registration-and-configuration.md), [integration mediation](integrations-and-credentials.md), the [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), and existing recovery/effects owners. It specifies product behavior; no runtime, accounts or infrastructure are delivered by this workspace. [Evidence](../research/administration-and-connections-evidence.md) distinguishes vendor documentation from deployment qualification.

## Contents

- [Identity inventory and authority](#identity-inventory-and-authority)
- [Four administrator areas](#four-administrator-areas)
- [Model administration boundary](#model-administration-boundary)
- [Onboarding and candidate submissions](#onboarding-and-candidate-submissions)
- [Availability and dispatch fencing](#availability-and-dispatch-fencing)
- [Authentication and identity verification](#authentication-and-identity-verification)
- [Credential generations, renewal and disconnect](#credential-generations-renewal-and-disconnect)
- [Atlassian agent-facing writes](#atlassian-agent-facing-writes)
- [Delivery and acceptance](#delivery-and-acceptance)
- [Memory connection profiles — edition 1.11](#memory-connection-profiles--edition-111)
- [Human role and tenant facade alignment](#human-role-and-tenant-facade-alignment)
- [Application project boundary](#application-project-boundary)
- [Project configuration transaction boundary](#project-configuration-transaction-boundary)
- [Nebius workload connection bindings](#nebius-workload-connection-bindings)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Native service connections — edition 1.34](#native-service-connections--edition-134)
- [Current contract completion](#current-contract-completion)

## Identity inventory and authority

Use a project-local binding to the actual provider identity or credential-owning account/team per target service and environment. A separately provisioned service account is required only where the selected provider profile calls for one. Distinct projects never share a credential connection or credential custody. Where a provider principal must be reused, each project still has independently scoped credentials, grants, review and revocation; unsupported isolation blocks that binding. Jira and Confluence are one Atlassian service for this purpose. Production and non-production have distinct credentials and grants; service-account-based profiles use distinct principals. Account/team key profiles retain independently scoped keys and custody for each environment. An Entra-backed interactive user account, an Entra application service principal, and a provider-native service account are different identity types. Record the actual type; an account name or SSO dashboard does not prove an unattended grant or MCP login path.

| Target | Selected identity | Required access and unresolved qualification |
| --- | --- | --- |
| Jira and Confluence | `service-principal-placeholder` | Provider-supported identity or credential-owning account with approved product/project/space access; Entra-managed identity is an optional organization profile; appropriate product access, approved projects/spaces/parents, read/search and bounded writes. One principal for live MCP and qualified background API acquisition. |
| Tavily | Existing Tavily account/team that owns the API key; no separate service account | Administrator creates the intended billing key and configures remote MCP through the portal. Verify actual ownership/billing context and finite usage limits. No Entra account, service-user provisioning or browser OAuth is required for this selected API-key profile. |
| GitLab | `service-principal-placeholder` when enabled | Conditional corporate identity with explicit repository scope and purpose: reads or branch/MR creation. No administration, protected-branch bypass or inherited broad Maintainer membership merely for convenience. |
| Slack | Slack App bot installation; separate live-MCP user connection | SSO federation is relevant to account lifecycle; bot installation and consenting-user MCP OAuth remain separate provider identities. No artificial service user replaces the bot. |
| GitHub | Repository-scoped GitHub App | Native exception; selected installations/repositories and permissions. Corporate SSO alone does not prove MCP app authentication. |
| Grafana / VictoriaMetrics / Nebius APIs / site connectors | Supported native service or workload identities | Conditional organization/tenant/project/namespace/target grants, with independent caller-to-gateway and gateway-to-provider identities. |
| Nebius documentation | None | Public `https://docs.nebius.com/mcp`, explicit anonymous profile, approved documentation retrieval subset only. Feedback or other effect tools are not automatically enabled. |
| Token Factory, Nebius deployment | Separate DEV/PROD system identities / API-key owners specified in [Token Factory connectivity](../system-design.md#token-factory-connectivity) | The administrator issues an API key for the designated system identity; that identity runs no AEP workload. Verify the exact identity/group/project mapping, actual principal type and provider-supported key ownership evidence. Group membership and project authorization require separate evidence. Credentials and dedicated endpoint access remain environment-isolated and gateway-only. |

These are proposed bindings, not proof of provisioned accounts. The private deployment identity register is represented by IntegrationIdentity: owner, application project, environment, principal type, Entra reference if applicable, provider subject/site/organization, approved resources and permissions, approval evidence and review date. CredentialConnection supplies protected binding references and credential generations. IntegrationIdentity.intent_digest covers canonical declarative request fields, excluding generated ID, generation and verification/status observations; the signed binding pins ID, generation and that digest. Identity revisions require the current approval ceiling, invalidate verification and increment dependent authorization generations before new calls; changed subject or principal type cannot inherit an existing verified connection. No passwords, keys, private directory exports or confidential identity documents belong in the public source inventory. Provisioning follows the operator's approved provider process; product onboarding records and verifies existing ownership rather than creating directory accounts. For Tavily, `IntegrationIdentity.principal_kind=provider_account` records the actual account/team owning the key, with `entra_identity_ref=null`; it does not fabricate a service account. `identity_id` remains required for authenticated connections so removing the service-account prerequisite does not remove ownership, billing or isolation checks. The `service_api_key` auth-profile name denotes a credential mechanism, not a mandate to provision a service account. A verifier needs authoritative provider/admin evidence; a typed account name or a successful paid call alone is insufficient.

The Atlassian principal necessarily holds the union of Jira and Confluence permissions. Provider-supported purpose-scoped credentials may share that principal. This is an accepted principal-level compromise: source-read credentials should be narrowed where possible, but gateway checks remain mandatory even when the upstream principal can write. Every call intersects principal rights, token scopes, approved resources, requester/case-service entitlement, task authority and output-audience rights. No shared credential authorizes cross-requester disclosure.

## Four administrator areas

Every read and mutation requires current human authority, browser session/CSRF controls and non-disclosing errors. Environment views use platform.environment.manage and explicit environment authority; the project operational facade uses category-specific project grants with explicit application_project_id on create/list and stored ownership on resource routes. Tenant-only shared-definition catalog and tenant-wide restrictive revocation metadata retain tenant.agent.manage; they cannot expose project configuration, credentials, probes or private previews. The agent runner cannot call either surface. Execution grants remain in the sole agent role catalog; human access roles are separate. Browsing an item or pressing a toggle never creates either kind of role grant.

| Area | Required layout and actions |
| --- | --- |
| Skills | Searchable full inventory; source/version/digest, instruction preview, declared files, dependency closure, assigned roles, validation/admission status, administrator setting and effective availability. Add Skill, inspect, request review and toggle. |
| MCP servers and tools | Expandable server rows plus independently addressable tool rows; search/filter by service, kind, status, effect and role. Server and individual-tool toggles, connection link and inventory-completeness banner. |
| Connections | Identity, authentication method, approved resources/scopes, verification and expiry, credential generation, last successful check and sanitized failure. Connect, verify, reconnect, replace credential and disconnect; never reveal saved credentials. |
| Activity and reviews | Candidate/configuration submissions, permission diffs, review links, activation progress, availability changes, credential operations, failures and audit evidence. Show actor, time, environment, generation and outcome without secrets or untrusted payloads. |

Default listings include catalogued disabled, pending, unavailable, rejected and revoked entries. Within the selected project, merge approved signed definitions, retired project bindings and sanitized provider-observed inventory into AdminInventoryEntry. Project views do not enumerate tenant-wide quarantined candidate bytes. The separate platform candidate-submission routes retain their explicit product-review authority. Project entries without pretending unadmitted entries are signed CapabilityView objects. Unknown provider tools remain unapproved. Items absent from discovery retain tombstone/status history. Pagination is stable, snapshot-bound and complete across all pages; counters distinguish known entries from unknown provider inventory. No hidden enabled-only filter.

Every tool detail presents purpose, exact local name and server, reviewed schema (or clearly marked unreviewed preview), read/active-read/write classification, required permissions/resources, roles, dependency links, connection and blockers. Render descriptions, Markdown, schemas and repository text as inert escaped content; no scripts, remote images, executable schema widgets or fetched links. Unknown tool schemas cannot execute. The inventory preview endpoint resolves only bounded text/schema/instruction artifacts in that entry's authorized closure; it never fetches arbitrary URLs or serves secret-bearing artifacts. Activity uses the scoped paginated admin activity route and metadata-only event records. Review capability/schema drift before admitting a changed digest.

Use separate columns for **Administrator setting**, **Effective availability**, **Connection**, and **Admission**. A disabled parent, revoked grant, stale schema, unavailable credential or missing role appears as a specific blocker. Incomplete authenticated discovery displays “Inventory incomplete” with reason and last observation; do not seek broader scopes simply to fill the inventory. A provider cannot make unobserved tools visible; report the limit honestly.

The default screen retains disabled rows and filter chips; status is conveyed by text/icons as well as color. Switches have accessible names including item and scope, keyboard operation and visible focus. Pending requests disable duplicate submission and announce completion/failure in a live region. Failed changes retain the authoritative prior setting. Conflict responses reload current state and require a fresh explicit action; do not automatically replay enable. Small screens use cards with the same fields/actions. Never lose filters or expanded rows after a refresh. Confirm disconnect and show affected connections/tasks; ordinary reversible toggles do not require a generic approval modal. New authority presents a permission diff and review action.

## Model administration boundary

The four areas above own MCP/Skill administration. A separate **Admin → Models**
page is specified by [model provider administration](model-provider-administration.md)
for Token Factory, OpenAI and Anthropic. It uses the same credential-custody and
review principles through the edition 1.29 typed project model API and separate
model/credential grants within platform-approved environment ceilings. Existing MCP `CapabilitySelection` and
`IntegrationProfile` payloads are not repurposed for models. This extension is a
design requirement; no model-editor backend or Claude adapter is delivered here.

## Onboarding and candidate submissions

Connection journey for an already approved binding: **Choose reviewed server → Select provider identity or key owner → Authenticate → Select tools/resources/roles → Test → Review or enable**. For a new binding, first reserve an inert connection ID, select the proposed identity/profile/destination and submit that exact tuple for private configuration review. Reservation holds no Secret, approved digest or execution authority and makes no provider calls. The reviewed IntegrationProfile pins the reserved ID and immutable IntegrationIdentity intent digest/generation. After independently verified review, the enroll endpoint binds the current desired configuration generation and permits authentication/verification. Missing credentials may be shown during review; they still block activation. A passing connection check never bypasses signed configuration activation. This ordering removes the first-connection bootstrap cycle. The form only offers authentication mechanisms supported by the server's admitted profile. ProviderAuthenticationProfile records live in the signed RegistryBundle; IntegrationProfile and CredentialConnection reference the same exact profile ID. The admin authentication-profiles routes expose reviewed choices for the selected server/environment, never credentials. The compiler checks profile/server/mode/destination/resource/scope closure. Preview current versus proposed permissions. Existing approved capability/binding changes may use immediate availability; new destinations, auth modes, principals, scopes, roles or capabilities require existing private-configuration review. Authentication or a passing test alone cannot activate authority. Current permissions are checked again at dispatch.

Skill/server journey: choose a catalogued definition or submit a candidate. CapabilitySubmission accepts a pinned repository reference or an uploaded bounded package, metadata, declared resources and intended dependencies. Uploads use a separate authenticated write-only multipart endpoint into private quarantine; the returned handle is tenant/environment/owner-bound, finite-lived and single-claim. Reject cross-owner handles, oversize streams and unapproved remote fetches before ingestion. Never accept mutable branch names as immutable source pins. Credentials for approved source fetching stay in trusted adapters, never candidate URLs.

Candidate bytes belong to the `capability_quarantine` class in [the inventory](../information-boundaries.json): protected objects hold payloads; application PostgreSQL holds owner, claim, digest, lifecycle and review metadata. Private deployment Git is not quarantine storage.

Curated instruction-only Skill admission accepts SKILL.md and declared non-executable references/assets; hosted Skill admission also accepts explicitly declared executable resources under isolated profiles. Validate Agent Skills structure, names, file closure, digests, path normalization, links/devices, archive bombs, size/depth/count, content types, executable modes, secrets and license/provenance. An upload container is unpacked only in quarantine; nested archives, scripts and install hooks do not execute. Hosted executable resources and MCP packages require automated validation and a qualified isolated build/test/execution pipeline; trusted adapter implementation changes retain product review. Skills declare tool dependencies; they have no independent login or credential binding.

State: quarantined → validating → review_pending → approved → admitted; rejection/withdrawal remain visible. Approval is not signed release admission. The publisher for candidate **product** review is a separate constrained adapter from the existing private **configuration** publisher. Private candidates stay private; explicit publication authorization and content review precede any public repository transfer. The adapter cannot merge, bypass protection, activate, mint credentials, edit its own destinations or widen its path/identity allowlist. Bind review and release evidence to the exact submission digest; revisions invalidate previous evidence. Revision and withdrawal commands use expected revision/content digest and preserve prior immutable evidence. No execution, endpoint probing or credential delivery to an unapproved candidate server.

## Availability and dispatch fencing

CapabilityAvailability is a durable narrowing overlay keyed by tenant, application project, environment, kind and stable capability ID, independent of version/digest. The selected signed release/configuration remains the authority ceiling. Missing overlay uses the reviewed initial setting; after uncertain recovery default to disabled. Definitions, role grants, resource scopes and authentication modes cannot be edited by a toggle.

An availability command includes expected generation plus exact active definition/configuration digests. Under the existing command lock order, compare all at commit. The first change compares against authoritative generation zero/absence. Same-key replay returns its receipt without reapplying it; changed intent conflicts. Commit setting, increment generation, dispatch fence, audit/outbox and recoverable denial-history evidence before acknowledging success. A stale enable must never overwrite a newer disable, including one committed by another administrator. APIs return both intent and effective availability with blocker codes.

Disabling a server blocks all its tools. Disabling a required Skill blocks dependent task admission; a task that already loaded it cannot continue from contaminated context. Suppress ineligible results, interrupt affected tasks and rebuild/re-admit from a clean safe checkpoint under existing task control. Optional unrelated capabilities can continue. Disable blocks new dispatch immediately at the gateway's authorization commit point; requests already submitted to the provider may finish and require reconciliation. It does not assert undo or cancel upstream effects.

Re-enable an unchanged approved item immediately only after current connection, entitlement, policy, role and qualification checks pass. It cannot override a disabled parent/dependency, emergency revocation, expired grant, unapproved digest or missing role. A blocked enable leaves intent unchanged and returns current blockers. Effective availability may subsequently change independently as a connection expires. Cancelled calls and invalid continuations never resume automatically. Re-enable cannot clear CAPABILITY-REVOCATION; there is no un-revoke alias.

Preserve administrator settings across upgrades by stable identity. Renames require reviewed identity mapping and carry forward the restrictive state; deleted IDs retain tombstones. Extend the existing independently recoverable denial journal with ordered availability generations. Restore reconciles the latest committed settings and denial high-water mark before dispatch; missing or inconsistent evidence disables affected scope. Restoring an older PostgreSQL snapshot, Secret or signed configuration cannot erase a later disable/revocation. Do not acknowledge a restrictive change whose recovery evidence is not durably committed.

## Authentication and identity verification

| UI choice | Profile and deterministic behavior |
| --- | --- |
| Sign in through browser | delegated_oauth. Backend starts provider authorization; provider may redirect to Entra. Validate actual subject/site/organization and granted scopes before marking verified. A service-owned user can use delegated OAuth; this does not make it an application grant. |
| API key or token | service_api_key. Write-only typed secret fields chosen by provider profile; protected ingestion stages a new Secret generation. Header scheme is fixed by that profile. No credential-bearing URLs. |
| No authentication | none. Identity, SecretRef and credential generation are null; no Secret lookup, cookies, client certificate or Authorization header on the upstream hop. Internal worker-to-gateway authentication still applies. |
| Application/workload identity | service_oauth, github_app or workload_identity only when provider-qualified. Profile-specific client/certificate/key references and resource grants; no generic assumption of client_credentials support. |

Atlassian user-owned API tokens use the documented Basic email/token scheme; native Atlassian service-account keys use the documented Bearer scheme. An Entra-provisioned user is not automatically a native Atlassian service account. Tokens, grants and MCP/REST scope namespaces are not interchangeable. Tavily uses the selected API-key profile: the administrator supplies a key for the intended account/team and C-24 injects its Bearer header into the approved remote MCP request. No separate service account or OAuth login is required. OAuth is vendor-supported but is not selected for this deployment; enabling it later requires an explicitly reviewed profile and billing-key verification. Unknown identity/billing proof leaves the connection unverified. No silent credential-mode fallback.

OAuth start requires existing approved identity/profile/destination and current administrator authorization. Persist a finite-lived attempt bound to browser session, tenant, environment, connection, expected subject, current connection/authorization generations, issuer, client, resource, redirect URI and scopes. Use PKCE S256 and single-use unpredictable state; keep verifier and temporary authorization code only in protected Secret custody. Store a nonreversible state lookup and nonsecret attempt metadata in PostgreSQL. Do not place usable state/verifier/code in normal audit or workflow history.

Validate authorization-server/protected-resource metadata and every outbound destination/redirect against approved HTTPS and DNS/IP policy before contacting it; do not fetch arbitrary metadata from an untrusted URL. Prefer pre-registration or supported client metadata registration; DCR is a separately qualified exception, not automatic fallback. Exact callbacks, issuer/resource/audience checking, resource indicators where supported, and minimum scopes are required. Opaque access tokens are not assumed JWTs: each profile specifies authoritative identity/resource verification and evidence freshness.

The dedicated integration callback is distinct from AEP login. It accepts only the existing browser-bound, unconsumed attempt with a live session and current admin authority. Consume the attempt atomically once, reject replay/expiry/mismatch before exchange, and send a server-side code exchange. Provider passwords/MFA stay on the provider page. Callback query/code is excluded from access logs, error URLs, analytics and referrers. Respond with a fixed same-origin result redirect; return no token or arbitrary return URL. Cancellation/error terminates the attempt without modifying an existing working connection. Exchange timeout with unknown outcome does not replay a one-time code.

Wrong-account login is a failed verification, not an identity-register update. Stage returned credentials under the attempt, validate provider subject, tenant/site, resources and scope ceiling, and promote only against unchanged connection/authorization generations. A disconnect during login makes callback promotion fail. If the provider cannot prove the requested identity/resources, require reconnect or operator qualification; never trust a typed display name.

## Credential generations, renewal and disconnect

Kubernetes Secrets are the sole baseline credential backend. PostgreSQL owns identity/connection metadata, promoted SecretRef, generations, expiry, scopes, status, operation receipts and redacted proof references. Verify API-server Secret encryption at rest, consumer RBAC, restrictive pod creation/exec and protected backups. Storage-volume encryption alone is insufficient evidence. Tokens stay out of Git, browser persistence, logs, model context, caches, Temporal histories and generic idempotency request bodies. A password input clears after submission and cannot reveal saved values.

Creation/replacement is a staged operation: allocate operation ID and proposed generation, ingest directly into a distinct immutable Secret version, verify the provider/account/scopes, then atomically compare-and-swap the promoted reference in PostgreSQL against connection, authorization and active credential generations. A successful Secret write alone never activates a connection. Consumers resolve only the promoted generation. Failed replacement leaves the prior generation active; neither retry nor crash overwrites it. Receipt replay stores only nonsecret metadata; credential routes are exempt from generic payload persistence and have a protected operation-key binding, not a reusable plaintext secret hash. Uncertain client submission inspects operation status before any resubmission. Reconcile staged orphan Secrets by operation identity with finite retention and protected cleanup; do not garbage-collect a possibly promoted generation.

Refresh is supported only when the provider issues the necessary renewable grant. Record expiry and show Reconnect required if no refresh is available or consent is invalid. Serialize per connection with durable ownership and Secret version checking. **Lease expiry or timeout alone cannot authorize takeover:** establish that the previous renewal writer and external request are quiescent before another provider exchange. A rotating token request whose outcome may have succeeded enters reconciliation/reauthorization; no blind retry that could invalidate the token family. Persist returned rotating credentials before retiring the prior generation, and fence promotion against disconnect/revocation/configuration changes. This cannot make the external provider and local Secret/PG transaction atomic.

Disconnect commits the local authorization-generation fence immediately and blocks new dispatch/refresh/promotion; then the trusted owner attempts provider revocation if supported. Status distinguishes local disconnection, provider revocation pending/confirmed/unsupported/unknown and cleanup. Provider revocation failure never restores local authority. Credentials remain in bounded protected reconciliation custody until policy permits retirement. Reconnect creates a fresh staged generation; it cannot resurrect old requests. Already submitted writes remain in the effects ledger and require authoritative reconciliation.

## Atlassian agent-facing writes

All agent-facing Jira/Confluence operations use the qualified Rovo MCP adapter. Read-only investigator profiles remain read-only. Agents submit typed intents; the existing effects gateway authorizes and executes exact reviewed write tools. The account may have `read`, `search`, and `write` for `jira:agent-interface` and `confluence:agent-interface`, but coarse scopes do not authorize every tool in those groups.

| Intent | Allowed target and mandatory preconditions |
| --- | --- |
| Jira create | Approved project/type and allowlisted fields; service reporter; immutable case/action correlation and authoritative readback. |
| Jira update/comment/transition | Bound issue; allowlisted fields, comment visibility and fresh expected state/transition. No arbitrary assignments, reporter change, deletes, permission/admin or worklog operations. |
| Confluence create | Approved space and parent; audience-clean content, current requester rights, stable action correlation and authoritative result identity. |
| Confluence update | Approved page, exact version precondition enforced by upstream tool/adapter and independently verified new version/content. A check-then-unconditional-write is not sufficient concurrency protection. |
| Confluence comment | Approved page/comment intent and audience, exact target, immutable correlation and authoritative readback. Comment editing requires a separately selected intent. |

Bind exact tool/schema digest, target, arguments, principal, audience, policy/grant and expected state to the effect identity. Complete flat paginated discovery is preferred; generic discovery/execute wrappers must authorize the inner tool and arguments identically. No wrapper can widen the exact allowlist.

MCP request IDs are not provider idempotency keys. Dispatch one attempt unless the exact operation has a qualified idempotent replay contract. On timeout/duplicate/ambiguous response, reconcile by authoritative provider evidence; eventual search absence does not prove non-commit. Never issue a second create or overwrite on unknown outcome. Version conflict yields explicit conflict, not blind retry. Missing conditional-write support, correlation or authoritative readback disables that operation; no agent-facing REST fallback. JSM-specific request/comment semantics require independent MCP qualification and remain disabled if unsupported.

Background indexing, ACL/deletion synchronization and corpus reconciliation retain qualified API paths with the same service identity and exact REST scope manifests. This exception never authorizes an agent-facing fallback. It preserves full ACL coverage independent of live MCP search.

## Delivery and acceptance

Keep React, FastAPI, PostgreSQL, Temporal, the existing agent runtime and trusted gateways. C-12 UI, C-13 API and existing integration/effects/lifecycle owners implement these deterministic paths; no additional model/framework or credential database is selected. The [protocols](../protocols.json), [data model](../data-model.json), [acceptance catalog](../acceptance.json) and [delivery packages](../implementation.json) assign concrete ownership.

Delivery order within those packages: complete inventory and durable toggles; anonymous Nebius documentation; Tavily API key without service-account provisioning; provider-qualified browser OAuth for integrations that select it; Atlassian read and governed write intents; private candidate intake/review. Additional providers remain visible but disabled until qualified. Playwright journeys cover onboarding, wrong-account/error paths, reconnect/replacement, pending review, toggles/conflicts/parent blockers and keyboard accessibility. Contract fixtures are synthetic model checks only. Live identity assignment, provider grants/refresh, upstream conditional writes, encryption and recovery remain not-run deployment qualification.

## Memory connection profiles — edition 1.11

Knowledge retrieval, Memory retrieval and Memory submission are separate registered capability surfaces. Memory read/submission may share adapter packaging and a backend policy, but connection enrollment binds separate runtime identities, credentials, resource audiences and quotas. The ordinary role catalog includes memory-read; memory-submit is an explicitly authorized external-contributor profile. Tool visibility and annotations never establish grants. Publication, verification, correction and deletion do not enter the contributor catalog. Apply existing reviewed configuration, current resource checks, generation fencing and emergency disablement independently to each profile.

## Human role and tenant facade alignment

The support role-to-skill catalog and platform agent templates compile into one admitted execution-role catalog, separate from human portal RBAC. General execution requires no support bundle. [Human access](human-access-and-federation.md) defines a separate signed permission catalog and tenant access roles. Existing `/v1/admin/` operations require current `platform.environment.manage` plus explicit environment authority. The finite `/v1/tenants/{tenant_id}/agent-administration/` facade uses the [IAM-ADMINISTRATION permission matrix](identity-and-access-management.md#administration-and-credential-separation) with immutable project ownership. Agent configuration, integration metadata, credential lifecycle, audit and receipt reads have separate grants; mixed changes require all trusted-diff permissions. Shared-definition metadata and tenant-wide restrictive revocation use `tenant.agent.manage` separately; they cannot grant or disclose project operations. Tenant membership alone grants neither.

The facade reuses these deterministic owners and signed review/credential/availability protocols. Tenant changes compose only owned configuration fragments into the current environment baseline; shared bindings, global source/role catalogs, publisher/installer destinations and other tenants' sections remain immutable. Every downstream probe/status/secret/activation binds the initiating tenant and current authority. Tenant federation is a distinct database-owned identity domain; it does not widen this editor or turn a successful login/test into capability authority.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Project configuration transaction boundary

ConfigurationChangeCreate, ConfigurationChange, probe evidence, publication receipts, inventory/availability and operation/activity projections carry application_project_id. The project must agree with the candidate's reserved connection, identity, source profiles and every referenced project binding. Review and signing cannot widen that scope. An actor with every required category grant can complete reserve → configuration review → enrollment → credential verification → activation, while a tenant Agent Administrator without that grant cannot use a probe or preview as an alternate route into project data.

The existing configuration API submits a project slice into the private desired-configuration repository. Its allowed paths and exact project identity are pinned by the publisher; it cannot change shared service settings, global policy, other projects or its own authority. The global compiler/lifecycle still owns the single signed deployment configuration and independently checks the complete environment. Shared deployment edits remain operator-owned private-configuration changes. Shared software definitions confer no credential or project data access. Tenant-level emergency denials may narrow every affected project; a project enable cannot clear them.

Every project configuration list explicitly selects a project. Resource-ID status, revision, probe, review, publication and preview routes resolve the stored project and reauthorize it. Background probes/publishers bind immutable project ownership and current revocations before external access and before publishing evidence; service identity cannot substitute for the human grant or independent review. No tenant-wide operation list exposes project payloads. Platform recovery metadata remains independently authorized, and does not confer content access.

ConfigurationReviewEvidence has an explicit review_scope: project names exact tenant/project; deployment names exact deployment/environment and forbids project fields. Application publication requires project scope. Direct Git reviews declare either scope; missing scope never implies deployment authority. Scope is included in immutable review evidence and digest comparisons. Project review verifies only that project’s exact diff and cannot authorize shared edits or global activation; the existing independently authorized compiler and verification grant still verify the complete environment.

## Nebius workload connection bindings

[Nebius workload identity](nebius-workload-identity.md) specializes the existing
`workload_identity` connection profile. The registered Nebius profiles bind an
exact `workload_identity_binding_id` after reviewed enrollment. Reservation keeps
that field null; the server derives it from the approved destination configuration,
without adding an authority-bearing caller input to `ConnectionCreate`.
`credential_ref` and `credential_generation`
are null. The trusted verifier resolves the signed private inventory, current
generation, environment/application project, immutable Nebius account and cloud
tenant before activating the connection. Evidence references are independently
resolved; nonempty strings never establish eligibility or successful validation.
Issuer/trust changes invalidate configuration and verification; token renewal
does not mutate identity or create a Secret generation. Existing current
authorization, probes, CAS promotion, disconnect and denial-recovery fences apply.

Application connection administration neither creates Nebius IAM permissions nor
grants access to the bootstrap identity. Other workload identity providers retain
their admitted profiles and have null Nebius binding references. Required static
SaaS credentials remain in the protected Kubernetes Secret backend.

## Distributed Run and extension alignment

Use the five-step source/inspect/access/test/install wizard, typed component compatibility reports and durable installation receipts. Mandatory tenant entries are locked in project views. Activity distinguishes validation/configuration/policy/deployment/unavailable states; unsupported components fail explicitly.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Native service connections — edition 1.34

[Native delivery](git-repositories-and-artifact-registries.md) adds typed Git,
provider-API, OCI and classic-Helm targets to the same credential lifecycle.
CredentialConnection/ConnectionCreate and ProviderAuthenticationProfile now use
ServiceTarget rather than a top-level server_id. Authentication-profile listing
filters by target_kind and target_definition_id. MCP server/tool fields remain
MCP-specific; model_provider preserves existing model facade ownership. Native
connections are project-owned. SSH requires protected key custody and independently
verified host keys; active SSH cannot omit its promoted Secret generation.
Registration and proof metadata never approve publishing or reveal credentials.
Native binding verification/activation follows current connection review and proof
owners; only trusted verification can write proof fields. The UI presents connection,
repository, build and publication status independently with actionable blockers.

## Current contract completion

The [2026-11-25 completed contract](smtp-email.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
