# Model provider administration

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Edition 1.30 platform contract; the original provider administration lifecycle is retained. Administrators configure Token Factory, OpenAI
and Anthropic model access through the Web portal. This contract extends the
existing model gateway and credential lifecycle; it does not deliver an adapter,
portal backend or provider connection. [Research](../research/provider-authentication-2026-11-05.md)
separates documented authentication from unverified runtime compatibility.

## Ownership and scope

**Models** is separate from **Tools → MCP servers**.
Models supply inference or embeddings; Tavily supplies public research tools.
Neither is an AEP login provider. The model identity identifies the application
to its provider; it is not the Kubernetes ServiceAccount used to run a Pod, a
Nebius workload-identity grant, an agent role or a human portal role.

C-12 owns the forms; C-13 owns deterministic administration and authorization;
the existing configuration publisher/compiler owns reviewed nonsecret settings;
the credential lifecycle owns protected staging/promotion; C-20's trusted model
gateway alone resolves upstream model keys. PostgreSQL retains operation and
verification metadata. Kubernetes Secrets retain values. No new service, secret
database, agent framework or universal proxy is required.

[AEP model selection and grants](platform-and-agents.md#model-connections-grants-and-selection) define tenant/project ownership, catalog discovery, interactive defaults and admission pinning. Edition 1.29 defines the [project model administration facade](identity-and-access-management.md#project-model-administration). Project model settings require `project.models.manage`; credential ingress and binding changes require `project.credentials.manage` independently. Current `project.models.read` permits metadata reads. Platform-approved provider/profile/destination ceilings and exact project/environment ownership remain mandatory. Shared infrastructure and trust changes require `platform.environment.manage` with environment authority. Neither facade grants case content, and agents cannot call either administration surface.

## Provider identity and credential choices

| Provider | Administrator action outside AEP | Selected AEP connection |
| --- | --- | --- |
| Token Factory | Create the environment's API key for the designated system/service identity in the intended provider project through its supported operator process. Verify the real key owner and project grant. | API key, gateway-injected `Authorization: Bearer`; approved endpoint with exact serverless model ID or dedicated deployment routing key. The service identity owns access; it runs no AEP workload. |
| OpenAI | Create a project service account with least privilege and issue its project API key. Use distinct environment/project bindings. | Project service-account key and reviewed Responses model profile. Organization-management credentials are not inference credentials. |
| Anthropic | Create/use an application service account and issue a key scoped to the intended workspace, following current Claude Console controls. | Service-account API key; the current native API documents Bearer authentication. Pin API version and workspace selection in the adapter profile; never let the user supply arbitrary headers. |
| Tavily, on the MCP page | Create a key in the intended Tavily account/team and billing context. No separate service account or Entra account is required. | API key to the reviewed remote MCP destination, injected by C-24 as `Authorization: Bearer`. This is not a model profile. |

AEP accepts an existing provider-issued key. It does not ask for provider account
passwords or an organization-wide administrative key, or create provider accounts,
IAM grants, model deployments or billing subscriptions from this form. Creation
and rotation in the provider console remain administrator responsibilities.

For Token Factory, the intended service-identity ownership is a deployment
requirement. Public documentation confirms keys, projects and service-account
group access, but does not establish the exact on-behalf-of issuance procedure
or these specific account mappings. Do not infer ownership from a key label,
an email/name match or successful inference. Resolve that mapping through
provider-supported evidence before activation; do not invent an impersonation API.

## Portal workflow

1. **Select scope and provider.** Choose environment, tenant/application project
   and a reviewed provider adapter. Show its admission and qualification state.
   A new provider/destination requires the existing configuration review.
2. **Define the connection.** Enter a display name and nonsecret provider
   organization/project/workspace and credential-owner references. Select an
   approved HTTPS destination/region; custom endpoints need review before any
   credential is sent. Reject credential-bearing URLs and unsafe redirects.
3. **Submit the key securely.** Use a write-only password field over the
   authenticated same-origin TLS/CSRF-protected path. Do not persist it in browser
   storage, analytics, request-body logs, drafts, Git, ordinary PostgreSQL fields,
   Temporal history, prompts or errors. Clear the form after submission. Display
   only a masked status, generation, expiry if known and last verification result.
4. **Assign model profiles.** Select exact model IDs/revisions and provider
   routing keys for investigation, bounded classification/extraction, Knowledge
   embeddings and Memory embeddings/extraction independently. Preserve existing
   `ModelProfile` role and service-purpose restrictions. One key may serve
   several qualified profiles within one project/environment; keep project-owned custody separate. Tenant-owned model connections use explicit
   project grants through the same gateway; never share across DEV/PROD.
5. **Validate and test.** Validate local settings first. Only a reviewed
   destination may receive a staged credential. Identity/billing verification,
   credential validity, model availability and runtime conformance are separate
   results. Model listing alone proves none of the latter capabilities. A
   synthetic inference probe requires an explicit finite cost/token/deadline
   allowance and approved public test input; never submit customer content by
   default. Unknown identity, unavailable models, quota and compatibility errors
   remain distinct sanitized blockers.
6. **Review and activate.** Bind approval and tests to the exact settings,
   adapter/model revision, owner, scope and credential generation. Activate only
   after configuration admission, credential verification and applicable model
   gates pass. Show `Saved`, `Credentials verified`, `Qualification required`
   and `Active` separately. Saving a candidate never enables model traffic.
7. **Operate.** Offer replace key, retest, disable and disconnect. Stage a new
   immutable Secret generation, verify it and compare-and-swap promotion; a
   failed replacement preserves the working generation. A local disable fences
   new dispatch immediately. Upstream key revocation is a separate explicit
   provider action; do not claim it from a local disconnect. Audit actor, scope,
   configuration digest, generation and outcome without secret material.

Default routing is deterministic and pinned at admitted task/job boundaries.
Do not silently switch provider, region, credential or model after a failure.
Keep finite budgets, usage reconciliation, current authorization and output
validation at the existing gateway. An embedding change requires a reviewed
index migration and qualification, not merely a new dropdown selection.

## Compatibility and component dispositions

The active design contracts admit Responses, embeddings, native Messages and typed-scoring profiles through their explicit shared-owner interfaces. Each optional native protocol remains inactive until exact-profile qualification. API-key validity and
OpenAI SDK compatibility do not establish Responses compatibility. Anthropic's
documented compatibility interface uses Chat Completions and has semantic limits.
No compatibility shim or unqualified fallback is selected.

| Component | Status | Evidence and acceptance owner | Revisit trigger |
| --- | --- | --- | --- |
| Existing Admin/API/configuration/Secret lifecycle and C-20 model gateway | Required | Existing selected design; C-12/C-13/C-20 owners must prove scope, custody, activation and recovery. Runtime not-run. | A named requirement exceeds these boundaries. |
| Token Factory and OpenAI Responses profiles | Optional qualified provider profiles | Authentication officially documented; exact endpoints/models/runtime still require Q-AGENT-RUNTIME and Q-QUALITY. | Provider, model, adapter, API or data-policy revision. |
| Anthropic native model adapter within the existing SDK Model/gateway boundary | Conditional | Required when Claude is enabled; implementation and exact SDK compatibility are unverified. Keep its configuration candidate inactive until qualification. | An operator selects Claude and the native adapter/contract release passes the same gates. |
| Tavily remote MCP API-key profile | Required when public web is enabled | Officially documented; C-24 owns exact remote-MCP, key-owner and PW/ADM qualification. | Server/auth/schema/billing change. |
| Automatic key provisioning, alternate OAuth/WIF profiles and universal model proxy | Deferred | Not necessary for the requested manual-key workflow; provider support does not imply product adoption. | Proven operational need plus separately reviewed authority and compatibility. |

The Anthropic extension must use a reviewed provider-native request/event mapping
and preserve canonical request plans, validation of the final serialized request,
tool/result semantics, structured output, usage accounting, cancellation,
checkpoint reconstruction and credential isolation. It must not send Messages
payloads through a route validated as Responses. Pin the native SDK/adapter and
wire contract; update affected schemas, gateway/coordinator contracts and
conformance fixtures together before enabling it. The existing Responses path
remains the sole supported path for its admitted profiles.

The application stack and agent topology remain fixed. Configuration, access,
verification, routing and lifecycle transitions are **deterministic code**.
Synthetic probes and bounded extraction are **direct model calls**. Existing
ingestion/business flows are **deterministic AI workflows**. Existing bounded
investigation is an **agent** workload. This change adds no autonomous key
management, new agent or model-controlled credential selection.

## Implementation handoff and qualification

The existing `CapabilitySelection` and MCP `IntegrationProfile` intentionally
exclude model infrastructure. Do not widen their permissions or create a fake
MCP server to represent a model. Edition 1.29 supplies the separate project model-editor API and request/response
schemas. Backend implementation and live qualification remain required before
delivery, alongside the conditional Anthropic wire extension.

1. In W-01/W-02/W-04, implement the edition 1.29 ProjectModelConfiguration
   schemas and PROJECT-MODEL-CONFIGURATION protocol: scoped drafts, status,
   secret ingress, probes, review and activation. Reuse lifecycle owners, not
   MCP payloads. IAM-22–IAM-25 retain the current-authority and schema gates.
2. Deliver a vertical slice: approved Token Factory/OpenAI connection → write-only
   key → scoped probe → reviewed model assignment → active gateway dispatch.
   Bind existing `ServiceBinding`/`ModelProfile` references to the promoted
   credential generation; no independently mutable SecretRef in a form can
   bypass the credential owner.
3. Deliver Tavily API-key onboarding through the existing MCP connection path,
   using provider account/team ownership metadata instead of a fabricated
   service account. Keep public-input and Research budget rules unchanged.
4. Add the native Claude adapter and typed protocol extension only with its
   conformance release. A configured but unqualified Claude candidate remains
   visible with a precise blocker. Complete runtime/UI qualification in the
   existing W-06/W-08 gates; do not advance their delivery status from this edit.

ADM-27 and Q-ADMIN-CONNECTIONS own the model-portal acceptance; ADM-09 and
ADM-26 own the Tavily correction. Acceptance must prove unauthorized/project-crossing edits fail, secrets never
reappear, malicious endpoints cannot capture a key, wrong-account or workspace
checks fail, failed/ambiguous replacement cannot promote, concurrent disconnect
fences promotion, and missing adapter/model/usage evidence blocks activation.
Test streaming, tool calls, strict output, cancellation, replay/recovery and
representative support quality for each exact model/adapter combination.
Rollback selects a previously admitted configuration with a currently valid
credential; it cannot undo revocation or revive an old task authorization.

Compared with operator-only private Git/Secret provisioning, the portal reduces
manual coordination and exposes status but adds an authenticated secret-ingestion
surface. Compared with automatic provider account/key provisioning, it avoids
retaining upstream administrative credentials. Revisit automation only when its
measured operating benefit justifies the additional authority and recovery work.

## Agent model controls — edition 1.38

[Agent authoring](workspace-tools-and-sandboxes.md#agent-creation-and-first-run-interface)
selects only eligible project/granted-tenant models and supported settings.
Reasoning-effort choices/defaults come from the exact qualified model/adapter
profile; unknown/unsupported values fail visibly. Edition 1.41 materializes
`ModelCatalogEntry.supported_settings`, agent settings, immutable per-binding Run
settings and synthetic final-request predicates together. Changing provider/model
resets incompatible settings for review; no silent fallback or budget expansion.
Exact model/adapter support and WT-16 runtime conformance remain unqualified;
materialized contracts are not implemented production controls.

## Prompt caching controls — edition 1.39

[Prompt-prefix caching](prompt-prefix-caching.md) owns the complete user/admin
control and native mapping. Model profiles publish qualified capabilities;
project model settings restrict allowed choices and one default under current
tenant/platform data policy. The existing configuration responses expose
server-owned `cache_options`; agents and Run creators select only within that
projection. Null means inherit. Provider/model changes require review of any
incompatible explicit choice. Off appears only with verified bypass support.

Keep cache configuration, credentials and qualification independent. Option
publication changes no credential custody or model eligibility. Bind capability,
policy and pricing evidence to exact native releases; Token Factory/OpenAI are
the initial Responses slice. Native Anthropic Messages and Gemini generateContent
remain conditional extensions requiring complete wire/event conformance before
activation. No explicit cache objects, provider sessions or arbitrary parameters
are authorized. PC-01–PC-12/Q-PROMPT-CACHE cover the whole flow.

Service routing/extraction uses `ModelProfile.service_cache_policy` rather than a
project model configuration. The owning application/knowledge/memory domain
retains `ServiceModelCacheAdmission` atomically with its reservation and dispatch
intent. Exact request/profile/body bindings and current restrictive policy are
checked at dispatch; replay never adopts a changed default. See the caching
contract for nullable embeddings/non-service behavior and immutable record fields.

## Built-in defaults and per-agent models — edition 1.40

[Specialist setup](builtin-specialist-agents.md#provider-first-setup-and-recommendations)
adds provider-first defaults for Decision Advisor, Troubleshooter and Judge.
Discovery, recommendations and supported settings reuse Models and its current
connection/grant/credential owners. Installation recommendations are nonsecret;
project administrators accept purpose-specific defaults under current authority.
Authorized agent authors can select other eligible existing configurations without
gaining credential-management rights. Selecting a model never activates access.

Recommendations identify purpose, observed availability, dated evaluation evidence,
quality/cost/latency trade-offs and uncertainty. Without comparable task evaluations,
label them provisional. If no dedicated decision scorer exists, offer a suitable
qualified reasoning model from the selected provider. Never infer suitability from
model naming or silently change provider. Optional typed-decision adapters require
separate capability/protocol/usage qualification; the existing Responses path does
not admit them automatically.

All configured agents, ordinary helpers and mandatory-duty roles may use different
eligible models. Resolve and freeze complete model/settings/caching pairs under
[per-binding precedence](builtin-specialist-agents.md#independent-model-bindings).
Preserve no-fallback errors and gateway-only secret custody. Edition 1.41
materializes recommendation projections and common binding schemas/API references.
Recommendations still need evaluation evidence; purpose-default management and native/scorer interfaces are materialized in the active contracts, while their exact runtime qualification gates remain not-run.

## Current contract completion

The [2026-11-25 completed contract](model-and-evaluation-profiles.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
