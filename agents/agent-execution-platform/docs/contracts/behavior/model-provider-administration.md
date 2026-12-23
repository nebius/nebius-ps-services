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

## Authored project-purpose defaults

The singleton `/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-defaults`
stores authored intent for general, code, investigation, decision, troubleshooting,
judging, review and verification. GET requires current `project.models.read`,
accepts no query parameters and returns 404 without creating a row when absent.
An explicit all-null map is a saved revision, distinct from absence.

POST requires current `project.models.manage`, the ordinary same-origin/CSRF and
contract checks, and the sole transport idempotency key. Its closed 64 KiB body
contains `expected_revision` and all eight `purpose_defaults` members. Revision
zero creates revision one only when absent; subsequent writes require the exact
head revision and replace the entire map and each non-null selection. Revisions
are exact integers bounded by 9007199254740991. Boolean, fractional and integral
floating-point revision or token-count values cannot alias an admitted integer
request. Duplicate keys fail before canonical request identity or replay lookup.
First creation and later writes return 200; stale or exhausted CAS returns 409.

Each non-null selection names a genuine current draft model configuration from
the same project with the same purpose. The immutable member records its exact
model revision and candidate digest alongside the authored settings. Missing,
foreign or wrong-purpose references are concealed; disabled references cannot
be saved. Saving does not resolve active models, qualify capabilities or call a
provider. AgentActivation and Run admission remain separate owners.

One transaction acquires current authority, Domain retry ownership, the defaults
head at rank 50 and the complete distinct model-head set at rank 80 in UTF-8
order. It rereads models after waits and checks current authority after waits and
before commit. Retry lookup precedes defaults CAS, so a valid replay returns the
original immutable revision after later saves. Changed-body reuse returns 409;
expired receipts return 410. The original 24-hour expiry is never renewed.

Ordinary migration 63 adds `project_agent_default_revisions`,
`project_agent_default_members` and `project_agent_default_heads`, with forced
tenant/project row security, scoped foreign keys, immutable canonical public
bytes and digests, original author/authority references, eight complete members
and contiguous heads. The existing Domain receipt commits atomically with those
rows. Installation postconditions 13 verify the new owners. Migrations 1–62 and
their source checksums retain their historical meaning.

The defaults and installation verifiers compare every column's type, nullability,
default, identity/generated state and collation, plus exact CHECK/NOT NULL
definitions and validation/enforcement flags. All 17 CHECK constraints remain
required. A missing or weakened digest, bound or shape check cannot pass a fresh
installation check merely because foreign keys and triggers remain present.

Insertion independently renders the closed `ProjectAgentDefaults` record and
requires exact UTF-8 byte equality. This catches whitespace, reordered fields,
escaped field names and numeric aliases before immutable history commits. The
renderer uses only the fixed schema fields and accepted temperature range 0–2;
it adds no generic JSON interpreter, extension or wire normalization. Its pure
SQL function retains fixed precision and scoped execution privileges. Differential
fixture checks compare 2,114 accepted records with the existing RFC 8785 owner,
including subnormal temperatures, exponent boundaries, negative zero and Unicode
escaping; actual routed saves also exercise the boundary values.

Local source tests use the repository's task-owned PostgreSQL and signed HTTPS
login fixtures, then ordinary model-draft and defaults routes. Fixture provisioning,
deliberate SQL faults, authority changes and a declared populated M62 setup are
test controls. They establish scoped SQL/HTTP behavior, not an installed artifact,
historical deployed release, original external issuer, live provider, runtime
model resolution or full-feature acceptance.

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

The existing project agent-defaults command requires all eight nullable purpose
entries and replaces the complete map. Its expected_revision ranges from zero
through 9007199254740991: first CAS zero creates revision one; responses range
from one through the same ceiling. GET is a singleton with no list limit or cursor.
These schema and generated-contract changes do not implement the missing route or
storage owner. That owner must reject duplicate JSON keys, booleans and fractional
wire revisions before canonicalization/retry lookup, preserve current authority,
idempotency and the composed lock order, and publish no resolved model on save.

## Current contract completion

### Initial API-key staging and recovery

The initial credential increment stages immutable material for an existing
tenant- or project-owned model connection. It does not validate a provider key,
qualify a provider, activate a connection, promote a credential generation or
contact a model endpoint. Metadata editing remains independent.

The optional protected `model_credential_approvals` startup object follows
[the closed approval schema](../schemas/model-credential-approvals.schema.json).
It contains `schema_version: 1`, the full canonical deployment-profile digest and
at most 100 explicit approvals. Each row binds tenant, owner scope, nullable
project, environment, provider profile and model service binding to a complete
`ProviderAuthenticationProfile`. Tenant rows require a null project; project rows
require their exact project. Reject duplicate selector tuples, duplicate JSON
keys, unknown fields, malformed identities and ambiguous bindings. Missing
configuration leaves staging unavailable after authorization; malformed configured
input fails startup.

Validate the complete DeploymentProfile, resolve exactly one named `kind: model`
service binding and reject workload-identity configuration in this API-key slice.
The full authentication profile must use `service_api_key`, `bearer_api_key`,
`target.kind: model_provider`, `client_registration: none` and
`refresh_policy: none`. The selected binding must occur in
`allowed_destination_binding_ids`; other destinations grant no authority.
`provider_profile_id` is explicitly associated with the profile's target, not
inferred to equal its identifier. Pin the canonical hashes of the whole selected
approval row, authentication profile, service binding and deployment profile.
Sibling-row changes do not invalidate an unchanged selected row. Qualification and
verifier references are data, not proof of provider validity or current registry
admission. Resolve the schema's complete domain-profile reference through an
explicit offline registry of packaged resources, never network retrieval.

Existing credential POST routes require only current originating
`tenant.credentials.manage` or `project.credentials.manage`, plus exact scope
and stored ownership. Check authority, contract identity, Origin/CSRF, retry-key
syntax, known-key recovery, retained custody and approval before consuming a
body. Known keys or retained attempts return `409` with a safe canonical operation
`Location`, without reading another secret. `ProjectModelCredentialSubmission`
keeps its existing fields. Compare exact bounded positive `expected_revision`
and nullable positive `expected_credential_generation` with current candidate CAS
and the connection's promoted generation; journal proposals are separate.

Preserve secret text exactly within 1–65,536 characters, 262,144 UTF-8 bytes and
1 MiB JSON ingress. Use a separate model parser, not the login secret shape or
4 KiB bound. The deployment-owned Kubernetes transport creates one immutable
Opaque Secret containing exactly `data.api_key`, with a random operation-specific
name and a 512 KiB custody-response bound. No material enters database metadata,
receipts, audit/outbox or logs. A model-domain-separated HMAC binds material to
the full operation; dropping Python references is not memory erasure.

Atomically admit safe journal/audit/outbox metadata under the existing
tenant/session/connection lock order. Only a definitely committed
accepted-to-uncertain transition permits one Secret POST outside transactions.
Ambiguous commits permit no send. Recheck authorization and original operation
fences after waits and custody I/O. Public `kind: credentials` states are
`accepted`, `reconciliation_required`, `succeeded` and `failed`; `succeeded` means
staged material only. Retain connection state, active revision, promoted
generation and `provider_not_qualified`.

For both tenant and project namespaces:

- Existing `GET /model-connections/operations/{id}` is database-only and preserves
  the originating-operation permission dispatcher. Credential operations require
  their initiating principal and current originating credential permission.
- `GET /model-connections/{id}/credentials/operations/{operation_key}` recovers the
  exact original-key operation and canonical operation `Location`, including
  terminal or older-candidate attempts. It returns `200 ModelConnectionOperation`.
- `POST /model-connections/operations/{id}/reconcile` uses
  `ModelConnectionCommand` and returns `200 ModelConnectionOperation`. Current
  candidate CAS and original operation fences remain independent. It can fence an
  accepted undispatched attempt or verify exact recovered UID, type, immutability,
  namespace, name, data and HMAC. It never permits another Secret POST after an
  uncertain dispatch.

Ingress remains `202 ModelConnectionOperation`; reads and explicit reconciliation
do not replay secret bodies. A missing lookup, expired session, changed candidate
or Secret `404` proves neither absence nor original-writer quiescence. Never bind
a different object after ambiguity. Retain immutable terminal receipts.

The initial staging eligibility lifetime is 24 hours. Expiry blocks promotion;
it proves neither deletion nor quiescence. One custody slot remains occupied
across staged success, expiry, candidate edits, unknown outcomes and failed
reconciliation with possible custody. Release only after proven pre-dispatch
no-send or definitive no-create rejection. There is no automatic orphan deletion
or finite physical-retention promise. Later cleanup requires original-sender
completion evidence, an exact never-promoted UID and retirement fence,
UID-preconditioned deletion outside locks, and independent absence verification.

The [2026-11-25 completed contract](model-and-evaluation-profiles.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.

## Initial anonymous model qualification and publication

### Qualification before publication

The first positive path uses a project-owned, approved self-hosted Responses
profile with `auth_profile=none`, null credential generation and null connection
grant fields. Its exact static destination, TLS profile, settings and applicable
policy come from original authenticated configuration. No credential promotion,
tenant connection grant, purpose default or optional capability is inferred.

Approved signed base configuration B and immutable project candidate C precede
qualification. A genuine finite `ConfigurationVerificationGrant` Gbase, issued
by the protected lifecycle owner with an actual effect reservation, authorizes a
fixed `kind=model_qualification` plan. Keep the existing grant's closed
`staged_verification` scope and `ordinary_intake=false`; add no grant mode or
ordinary-admission bypass. Every actual attempt records its owner and immutable
pins before provider dispatch. The fixed executor and independent verifier
produce retained qualification Q from actual bounded effects and observations.

Q retains its original B/release/desired-generation, grant, attempt, candidate,
source pins, target, settings, policy/recovery, accounting, observation, finite
expiry and cleanup provenance. It contains no future publication digest. A
cancelled, expired, superseded or fenced grant admits no new effects. Ambiguous
remote outcomes retain their reservation and reconciliation requirement; closing
a local socket does not prove remote completion or permit a paid retry.

For this first profile, new or changed mapping admission requires
`now < valid_until = min(original Gbase.expires_at, original budget.deadline)`.
Check this again at final activation; pending expiry cannot exceed it and replay
never extends it. This is a selected conservative consumption window, not an
existing generic qualification-TTL policy. Allocate enough approved time for
review and verification; otherwise obtain fresh qualification. Completion must
occur within the original execution bounds. Historical Q remains immutable.
B supersession stops new Gbase effects without requiring B to remain desired for
use of completed Q inside the window.

The compiler subsequently consumes C and Q through their actual owning readers
to construct a project-model mapping in independently reviewed and signed whole
publication P. P has its own desired generation, Gpub and P-specific verification,
including its mapping and actual gateway load. Q is target qualification under B,
never evidence that P was executed or verified. A P-specific conformance call
gets its own actual grant/effect/result evidence. Neither scoped stage alone
completes whole I-09.

The initial probe is fixed, public-synthetic, tool-free and bounded by calls,
bytes, events, tokens, cost and deadline. It uses `store=false` and
`background=false`; it accepts no caller executable, redirect, ambient proxy,
remote reference, arbitrary tool or automatic retry. Factor structural wire
validation from ordinary admission without inventing `wire_qualified=True`.
Qualification covers only the exact protocol, model and setting tuples actually
tested. It establishes neither general model quality nor a physical context
maximum. Static signed policy ceilings remain binding; Q supplies evidence within
them and cannot override an explicit prohibition. Agent create/check/activate
performs no model call, workspace creation, Run, tool execution or schedule.

### Signed project mapping

The signed deployment payload may contain a closed optional
`project_model_publications` collection: 1–256 entries when present, at most
64 KiB per canonical entry within the existing 1 MiB whole-payload bound.
Absence means no project publication. It never reinterprets static
`model_profiles`. Enforce canonical order and unique publication and scoped
configuration identities. Use the existing canonical-byte implementation for
deterministic IDs and hashes; add no independent serializer.

Each mapping joins the original immutable project revision and complete settings
and source pins to exact connection scope/revision, provider revision text,
model/service/authentication digests and authentic qualification identity/digest.
The first profile requires project ownership, `auth_profile=none`, null credential
generation and null tenant-connection grant ID/revision. All scalars are strict;
booleans/floats are not integer revisions. No secret material enters a mapping.

Compile the entry before whole-payload hashing, signing and review. Keep project
candidate digest, whole configuration digest and review-intent candidate digest
distinct. Preserve C's original source-profile pins; rewriting them to P would
change C and create a cycle. Do not insert Q into the static profile it qualified.
The first transition permits the selected mapping addition and required
publication metadata only. Changes to execution target, provider/model revision,
wire/runtime/schema, connection, settings or applicable policy require fresh
qualification. There is no generic configuration-equivalence shortcut.

The complete mapping fields are:

| Field | Exact type or meaning |
| --- | --- |
| publication_id | `pmp:` plus SHA256(canonical_json(entry excluding publication_id)); deterministic ID for this selected mapping |
| tenant_id, application_project_id, environment_id, configuration_id | Existing bounded identity strings |
| configuration_revision | Exact integer 1..2**53-1 |
| candidate_digest | Existing project candidate SHA256, recomputed unchanged |
| connection_owner_scope | Constant project |
| credential_connection_id | Existing distinct opaque identity from the exact ModelConnection revision |
| model_profile_digest | SHA256(canonical_json(complete selected ModelProfile)) |
| provider_binding_digest | Explicit new hash definition: SHA256(canonical_json(complete selected model-kind ServiceBinding)) |
| authentication_profile_id, authentication_profile_digest | Exact RegistryBundle profile ID and complete canonical profile SHA256 |
| auth_profile | Constant none |
| credential_generation, connection_grant_revision | Required null |
| qualification_record_id, qualification_digest | Authentic retained qualification record ID and complete canonical record SHA256 |
| settings | Existing complete ProjectModelSettings; connection_grant_id must be null |
| source_pins | Existing complete ProjectModelDraftSourcePins |

Avoid duplicate selectors: settings alone owns provider_profile_id,
model_profile_id, provider_revision, connection_id and connection_grant_id;
source_pins alone owns connection_revision. provider_revision is the existing
bounded string, not a fabricated integer revision. No standalone ProviderProfile
record or ModelProfile integer revision exists. provider_binding_digest above is
not source_pins.effective_binding_sha256. All hashes are exactly 64 lowercase
hex; identities retain exact text, 1–512 Unicode scalars, no NUL/surrogates.
Require actual safe integers, not bools or integral floats. No secret or SecretRef
is copied into an entry.

The initial project-owned profile has no ModelConnectionGrant: that existing
record exclusively authorizes tenant connections for recipient projects.
Non-null grant ID/revision or credential generation fails this profile. Current
human management permissions remain Domain authority, never invented grant IDs.

### Protected publication owner

Historical M31 retention remains immutable and unavailable to the runtime role.
The protected C10 owner composes the actual original-byte signature/review,
artifact, reference and qualification owners. Pure predicates, matching digest
strings, retained metadata and caller success flags do not manufacture current
desired state, complete closure, grants, reservations or verification evidence.
Every producer input must name its real current source and exact proof boundary.
Unchecked integration profiles and opaque qualification bytes remain unchecked.

Protected import establishes desired state by CAS; bounded verification issues
real grants/reservations, records actual attempts and independent completion;
activation consumes exact current desired state and genuine verification. These
are existing product-owner responsibilities, not a new service or queue. Keep a
separate nonsecret scoped runtime projection. Runtime/gateway callers receive no
migration credentials and no access to retained M31 material.

Actual current Kubernetes ownership, protected recovery lineage and the SQL fence
are independent inputs. A SQL row cannot create a Lease or prove prior-writer
quiescence. Original lineage and whole release qualification remain genuine
prerequisites; no fixture may seed successful grants, qualifications, pending
publications, acknowledgements or active heads as proof of their production.

### Gateway designation and actual loading

Reuse the existing private verified-mTLS transport. Activation needs an
authenticated acknowledgement that the designated gateway actually installed the
exact signed publication; introduce no additional acknowledgement signing key.
Keep `RegisteredLifecycle` unchanged. A separate closed `model-gateway` role is
designated only by the existing protected registrar, with certificate uniqueness
across roles. Scope and certificate identity come from verified peers, never
request headers or caller-created actors.

Closed private commands cover boot CAS, preparation by genuine pending-publication
ID, acknowledgement by issued load ID and exact loaded digests, and status.
No command accepts success, qualification, expiry override or activation flags.
The pending-publication owner binds exact project/candidate/mapping/whole payload,
release/desired/grant/lock/recovery/review/Q identities, expected active head,
designated registration and finite expiry. Exact initial absence is not wildcard
comparison. Deliver only bounded original authenticated inputs required by the
loader, never protected database or migration credentials.

Begin-boot CAS advances the epoch and invalidates prior-boot acknowledgements.
A process starts empty and actually reloads before serving. Each model has one
ACTIVE and at most one PENDING immutable loaded snapshot. Verify the original
signed whole inputs and exact mapping, install PENDING locally, then acknowledge.
PENDING B does not authorize dispatch or invalidate eligible ACTIVE A. The
model/publication owner alone performs current activation CAS; local promotion
requires current database authority matching the exact installed snapshot.
Exact replay returns its original receipt without restoring superseded state,
reloading memory or extending expiry. Acknowledgement proves a bounded historical
load, not continuous liveness or predecessor quiescence. Uncertain acknowledgements
reconcile the same load identity rather than allocating another generation.

Because P is a whole deployment publication, its cutover is one transaction:
after complete P verification and all necessary actual P-bound gateway loads,
CAS the global C10 active publication and every affected model/load association
together. Include active models referencing the predecessor across projects;
revalidate the complete affected set after acquiring locks. Missing loads,
changed heads, expiry or denial abort the whole cutover and preserve A. A
project-scoped request grants no authority over another project's mapping;
the protected publisher checks each affected scope through its owning authority.
SQL commit does not prove process liveness; local promotion follows committed
authority and cannot restore a superseded association.

An exact unchanged mapping from the current active predecessor may carry forward
without treating its historical Q as a fresh candidate. Require identical entry
and execution pins, fresh current authority/revocation/recovery checks and an
actual P-bound load and verification. This preserves an already-active binding;
it neither refreshes Q nor accepts expired Q for a new or changed mapping.
Retained historical rows alone are insufficient. An expired historical Q must
not force unrelated active models to requalify solely because P adds another
mapping. Any changed target or applicable execution semantics takes the fresh
qualification path.

### Transactions, tests and implementation order

Project transactions acquire sorted tenant/project authority, deployment guard,
designation/registration/boot, connection, model, then operation/publication/load
rows. Agent paths take their agent head before connection/model heads; model
paths never acquire agent heads. Gateway-only boot/designation operations never
acquire tenant locks afterward. Do not wrap project flows in deployment-first
`RegisteredLifecycle.run`. Network, crypto and protected artifact retrieval stay
outside SQL transactions. Recheck current authorization, exact heads, policy,
recovery, registration, boot/load and database-clock expiry after waits and before
effects or commit.

Align the existing model-draft revision path with this order: it currently locks
the model head before reading the connection under a share lock. Resolve only
immutable scope before locks, then lock connection before model and recheck the
exact revision relationship; do not introduce a second order or stale read.

Freeze precise Q-reader, protected-producer and pending-load interfaces first.
Then implement their disjoint owning modules in parallel; shared schema
integration, central migration wiring and migration allocation have one owner. Positive wiring
consumes real upstream producer outputs. Controlled fixtures may supply original
signed inputs and TLS infrastructure; product owners must perform the transitions.
Cover wrong-scope/role/revision/signature, expiry/revocation during waits, duplicate
and concurrent CAS, interrupted effects, replay after replacement, actual load
ordering and B failure retaining A. Source/unit, local protocol, installed and
production qualification remain separate. No whole slice closes on these plans.

### Fixed controlled-target observation and publication inputs

For the initial synthetic Responses profile, the protected C10 invocation owns a
fixed source-pinned local TLS target and its exact attempt lifecycle. Freeze the
approved endpoint, CA and fixture implementation identities before Gbase dispatch;
an allocated or random target cannot silently replace the signed binding. The
fixed factory grants no authority: C10 resolves the genuine grant, reservation
and attempt before starting it and retains the resulting live owner.

Only the target child receives the observation pipe's write descriptor. The
executor receives the approved endpoint and trust input, never that descriptor.
Inside its actual handler, the target records every received request, including
rejected and extra requests, exact bounded method/path/body, actual response
status/emitted bytes and emitted usage. Bind the original attempt, verification,
request and fixture identities. The fixed executor enforces one approved target
and one send, with no redirects, ambient proxies, other calls, tools or child
tasks. Do not turn its transcript into the independent observation source.

Keep the target available until the executor is positively quiescent; then stop
acceptance, join the target and consume the complete bounded pipe through EOF.
The parent establishes exact process/group/listener cleanup independently of
child assertions. Missing, malformed, truncated or excess observations, lost
custody or unknown cleanup leave completion unavailable and preserve the original
reservation. Completion resolves this live owner by its admitted attempt, never
by opening a caller-selected observation document. After restart, only an already
committed genuine completion can replay; retained bytes do not recreate a lost
owner or authorize another send.

One private qualification_fixture owner returns immutable raw request, response,
executor transcript and target-observation bytes. The separate fixed
qualification_probe verifier joins these observations to original expectations
and actual C10 reservation/accounting reads. Reservation state and settled cost
never come from the target. The target effect count describes its declared
controlled scope; it does not attest system-wide OS containment. Synthetic usage
qualifies the emitted protocol fields, not real inference, quality or provider
billing. This component qualifies no different model, endpoint or provider.

Preserve the complete immutable startup draft-approval snapshot. Its admitted
rows retain every original approval object in order plus the deployment-profile
digest. Reconstituting the closed original canonical document is permitted only
when its full hash matches both the retained approval-policy hash and C's source
pins. Retain those canonical bytes with the operation. Do not reconstruct from Q,
a selected subset, inferred limits or later mutable policy; raw input formatting
is not retained or claimed.

Final publication uses the current publisher's authentic per-project Domain
authority. The existing authenticated API admission captures the protected
current-session reference; the publication owner resolves it again after waits
and before commit for the complete affected set. Public request fields do not
supply session references or constructed actors. The original probe session need
not still be live, so logout alone adds no new Q lifetime. Original principal and
revision, explicit revocation, recovery and qualification fences remain checked.
Absent genuine publisher admission is unavailable; protected database access is
not a blanket project authorization bypass.

For the initial single designated gateway, one issued whole-P load ID, boot and
monotonic generation binds the canonical ordered mapping-list digest. Per-model
ACTIVE/PENDING associations reference that load. Install every selected pending
snapshot before acknowledging; conflicting or incomplete sets fail closed.
Issuing B does not invalidate A. Bind the designation revision independently of
the registration revision. Keep every model's signed runtime/lock pins; a declared
agent-runner OCI digest is not an observation of the executing gateway runtime.
That observation needs its real protected workload/process owner; acknowledgement
or a supplied digest cannot replace it. These remain component implementation
boundaries, not completed runtime or whole I-09 qualification.

### Protected active associations and gateway status

The runtime role may write legitimate draft columns but cannot insert or update
active_revision or credential_generation. Apply this restriction in a forward
migration: revoke the broad table-level INSERT/UPDATE grants before granting only
the draft-owned columns, and omit protected columns from draft INSERT statements.
Preserve historical migrations. No gateway or runtime API receives the protected
control database credentials or control-table write grants.

The protected gateway association is an index of the actual current active set,
not another model catalog. Bidirectional scoped foreign keys join tenant,
project, configuration, environment and active revision to its load association;
NULL active revision and NULL active load are paired. Foreign keys are deferrable
and initially deferred so all affected heads can change in one transaction;
referenced unique keys remain non-deferrable. Explicit constraints cover the NULL
case. Validate existing rows and reject orphan heads instead of silently importing
or adopting them. Reconcile the complete active set against the genuine signed
predecessor before scoped model locks and again at the final cutover boundary.
A failed transaction preserves the prior whole publication.

These details follow PostgreSQL's documented
[column and table privileges](https://www.postgresql.org/docs/18/sql-grant.html)
and [deferred foreign-key constraints](https://www.postgresql.org/docs/18/sql-createtable.html).
Actual migration, rollback, forced-row-security and runtime-forgery checks are
required; predicate/unit checks alone do not qualify the database boundary.

Gateway STATUS is a dedicated protected metadata read. Authenticate the current
designated gateway peer, registration, designation revision, boot and exact load.
Derive the sorted tenant/project lock set only from the genuine immutable signed
publication mappings, then read current global, model and load associations.
Do not restore the historical publisher session for this read. A still-active A
can coexist with an inert latest draft B; explicit disable/revoke remains a
refusal. STATUS grants no model invocation, current human authority, provider
reachability or executing-runtime proof. Prepare, inputs, acknowledgement and
final activation retain their current publisher and freshness checks. Do not add
a generic skip-authority flag or broaden row access.

### API-triggered protected qualification

Use one fixed POST at /internal/v1/model-qualification/execute in the same private
protected control application/process as the model-gateway handlers. It is not
mounted in the public WebUI API. A new closed model-probe-relay registration role
authorizes only this operation; existing lifecycle-jobs and model-gateway roles
do not inherit it. Reuse the protected registrar's finite validity, certificate
uniqueness and current revocation checks. The public API receives only its relay
client identity and explicit server trust, never the control database credential.

The installed client's certificate must chain to the independently approved CA
and its private key must remain in protected installation custody. Registration
is not certificate issuance or workload-custody proof. Missing installed identity,
server trust or authenticated protected owner leaves qualification unavailable;
do not self-authorize a CA or relabel a different role's credential.

After committing authenticated, scoped, idempotent public admission and releasing
SQL locks, make one bounded synchronous mTLS request with only the exact tenant,
project and operation selectors. No caller actor, grant, target URL, command,
credential or success field is accepted. Disable ambient proxies, redirects and
automatic transport retries. Return bounded operation metadata; the immutable
admission receipt is not completion. Operation GET exposes actual owner state.

The protected receiver authenticates its real TLS peer before resolving the
stored operation. Restore original principal/session and candidate inputs from
that admitted record; recheck current rights, scoped revision, connection,
policy and recovery fences. The fixed C10 composition owns original-input
verification, Gbase, reservation, the durable one-send claim, controlled target,
executor, independent evidence and completion/Q settlement. No future P, ACTIVE
model or already-qualified gateway is a prerequisite for this initial Q path.

An exact public retry may redeliver the same operation selector to recover loss
before private handoff. The protected owner atomically distinguishes an unclaimed
operation from running, terminal and unknown attempts. Only the never-claimed
case can claim the original send; concurrent, repeated and ambiguous calls return
current reconciliation state without another send or renewed deadline. Do not
scan operations, add a broker or detach a fire-and-forget task.

Cancellation, timeout or disconnect stops new effects and retains the actual
attempt owner until executor, target, process groups, listeners and temporary
secret material have been reconciled. Joining cleanup can outlast the product
deadline but grants no more effects. Unknown completion retains its reservation
and cannot become retry authority. TLS, cancellation, duplicate-handoff and
actual protected composition require separate native validation.

External merged-review reads preserve their original signature and immutable
commit checks but remain sampled observations. They are not atomic with the
database transaction. Final cutover rechecks the real protected SQL desired,
policy and recovery generations; an absent genuine current-policy producer
remains unavailable. A cache age or synthetic generation cannot supply it.

### Local validation and the initial execution cutoff

Validate runs the actual current local settings, approval, connection and
source-pin checks. It records local success only when those checks pass, with no
provider call, Gbase, Q, model-head or active-pointer change. It is not a claim of
provider reachability or successful qualification. Probe alone uses the private
relay and protected C10 execution path.

For the selected initial controlled profile, settings.deadline_seconds must not
exceed sixty seconds. Keep one canonical profile limit. At the actual durable
send claim, derive the execution cutoff from the minimum of the retained Gbase
expiry, original budget deadline and database claim time plus the selected
settings duration. Recheck after waits and before target/child creation. Never
dispatch against a replacement owner's later plan deadline. Q's existing fresh
consumption cutoff remains the original grant/budget minimum; execution duration
does not create a second qualification lifetime or renew either bound.

The server-owned template must be a genuinely authenticated selected artifact in
the retained complete configuration/release closure. Strictly bind its original
fixture, source, wire, target, request, response and policy inputs. Derive only the
operation identity from the original admitted row and stricter finite minima from
the real policy and clock; callers supply no plan or template path. Persist one
immutable canonical plan in the existing protected verification family before
grant creation. Grant and claim bind its exact digest. Same-operation redelivery
reads that plan and its original deadlines unchanged. Missing original template,
lineage or current policy remains unavailable.

Cancellation uses one explicit event from the actual protected attempt owner,
checked before allocations, child creation and sends and inside existing bounded
loops. Cancellation can only remove work; it cannot grant another attempt,
increase a deadline or replace cleanup evidence. Keep process handles and exact
temporary secret paths with the parent before any fallible handoff and retain
them until positive child absence permits cleanup.

The finite controlled TLS exchange completes its orderly shutdown after the exact
declared response length. The executor initiates shutdown; the target checks for
extra application data and answers the close notification. Both sides close the
returned raw socket without plaintext communication. Extra bytes, ragged close,
timeout and lost custody remain failures. Native positive and negative controls
must qualify the actual paired implementations, rather than substituted sockets.
[Python's SSL shutdown interface](https://docs.python.org/3.12/library/ssl.html#ssl.SSLSocket.unwrap)
describes the mechanism, not this application's qualification result.
