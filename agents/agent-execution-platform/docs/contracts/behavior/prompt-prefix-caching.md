# Prompt-prefix caching and model-selection controls

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Edition 1.39 · 21 November 2026. Selected implementation contract. Schemas,
synthetic fixtures and static checks accompany this design; application delivery
is not-started and provider/browser qualification is not-run.

## Requirements and scope

| Requirement | Selected behavior | Acceptance |
| --- | --- | --- |
| REQ-PC-01 | Prefer provider automatic caching for repeated model calls, with one deterministic context compiler and exact native adapter per qualified profile. | PC-01, PC-06 |
| REQ-PC-02 | Show applicable caching choices beside provider/model selection, including inherited defaults, current limitations and qualification. | PC-02, PC-04 |
| REQ-PC-03 | Project administrators constrain allowed choices/defaults; users can choose only within those bounds. Unsupported, stale and prohibited choices fail visibly. | PC-02, PC-03 |
| REQ-PC-04 | Pin resolved model and cache option together for every Run and trusted service-model operation. Changed defaults never alter admitted work. | PC-05 |
| REQ-PC-05 | Preserve stable instructions, tools, reference versions and eligible history; append new material without changing trust or instruction precedence. | PC-06, PC-07 |
| REQ-PC-06 | Reauthorize every dispatch. Revocation, freshness, mandatory context and coherent protocol groups take precedence over reuse. | PC-07, PC-08 |
| REQ-PC-07 | Bind caching to signed preparation and exact provider schemas; no post-signing parameter or instruction injection. | PC-08 |
| REQ-PC-08 | Account for complete context and disjoint billed token classes, reserve worst-case cost and retain unknown spend. | PC-09, PC-10 |
| REQ-PC-09 | Prove quality, latency and realized economics under representative workload and failures before activating each exact option. | PC-11, PC-12 |
| REQ-PC-10 | Keep provider caching distinct from application caches, retained history, provider sessions and data-retention guarantees. | PC-03, PC-08, PC-12 |

This feature is deterministic code. Existing direct model calls, deterministic
AI workflows and bounded agents remain unchanged. No new model, cache service,
Redis transcript store, scheduler, credential boundary or application stack is
selected. Explicit provider cache objects, arbitrary user breakpoints, synthetic
warming requests and automatic routing to another model remain deferred.

## Provider baseline and native mapping

[Dated primary-source research](../research/prompt-caching-2026-11-21.md) records
the evidence. Capability support binds provider, API, exact model/deployment,
region/data policy, adapter, serializer and pricing release. Product names alone
do not establish support. Thresholds and prices are profile metadata, not global
constants or promises of a hit.

| Qualified option | Native request compilation | User-facing meaning |
| --- | --- | --- |
| Token Factory automatic | `wire_mode=provider_default`; no cache fields | Automatic, provider managed. No key, TTL or disabling control is documented. Dedicated endpoints improve latency/throughput without a cached-token discount on the hourly GPU bill. |
| OpenAI current implicit | `wire_mode=openai_implicit`; `prompt_cache_options={mode:implicit,ttl:30m}` initially | Automatic. A separately qualified `12h` option may be offered only within policy and measured economics. Cache-write premiums apply. |
| OpenAI verified bypass | `wire_mode=openai_bypass`; `prompt_cache_options={mode:explicit}` and no breakpoints anywhere | Off for this request on qualified supporting models. It does not delete earlier entries or change unrelated provider retention. |
| Anthropic automatic | `wire_mode=anthropic_automatic`; top-level `cache_control={type:ephemeral,ttl:5m}` | Automatic breakpoint placement after explicit opt-in. A qualified `1h` option may be offered within policy. |
| Anthropic verified bypass | `wire_mode=anthropic_bypass`; no top-level or block-level `cache_control` | No prompt-cache reads/writes requested on the qualified native Messages route. |
| Gemini automatic | `wire_mode=provider_default`; no cache activation field on qualified native `generateContent` | Automatic on supported models. No configurable implicit TTL or disable promise is selected. |

OpenAI support varies by model generation. A profile using a different documented
contract must have its own qualified native mapping; never forward OpenAI fields
to an OpenAI-compatible endpoint by assumption. Reusable instructions on current
GPT-6.2+ belong in initial trusted `developer` input messages, not top-level
`instructions`; preserve the separate platform/tenant/data trust classes.

The current admitted wire protocols remain Responses and embeddings. Anthropic
Messages and Gemini generateContent are selected conditional native extensions,
not Responses translations. Their options remain unavailable until the complete
request/event/tool/result/reasoning/usage/cancellation/context mapping passes
Q-AGENT-RUNTIME and Q-PROMPT-CACHE. No native protocol enum is widened by this
amendment. Their eventual adapter releases must materialize their native wire
schemas before activation; the common caching contracts do not bypass that gate.

## Model-selection experience

Show **Prompt caching** directly below the selected provider/model in agent
creation/editing and Run creation. Resolve the effective model before loading
choices. The control uses the server's `ProjectModelConfiguration.cache_options`
projection; the browser neither infers provider features nor intersects policy
itself. Provider discovery's `ModelCatalogEntry.cache_capabilities` describes the
qualified model; it cannot grant configuration or execution authority.

An unavailable projection can lack a capability identity: represent its
`capability_digest` as null, retaining empty options, no default and an explicit
blocking code. Ready and verified not-applicable projections require a non-null
capability digest. Likewise, unavailable `SupportedModelSettings` may report null
`max_output_tokens` and `settings_digest`; qualified settings retain a positive
bounded maximum, non-null digest and qualification record. Do not fabricate a
limit or digest from configured draft ceilings. These unavailable shapes allow
inert draft metadata, without relaxing provider qualification or Run admission.

| State | Presentation and interaction |
| --- | --- |
| Inherited | **Use model default — Automatic** (or the actual default), with the resolved model/configuration revision visible in review. Null means inherit, never Off. |
| Multiple permitted options | Select from **Automatic (recommended)**, **Off**, and qualified lifetime variants. Show the cost/reuse trade-off in plain language; do not promise savings. |
| Only provider-managed automatic | Read-only **Automatic — managed by provider**; explain that TTL/Off are unavailable. Do not show a misleading disabled switch. |
| No caching support | **Not applicable**; hide the selector. No cache parameters are emitted. |
| Unknown, unqualified, denied or stale | **Unavailable** with a bounded reason and remediation. An applicable but unqualified caching profile blocks activation/Run admission; saving a draft is allowed. |

**Advanced details** show lifetime semantics, upstream isolation scope, write
charges, full-context counting and missing-usage behavior. TTL is a reuse/pricing
control, not a deletion deadline. Never show API field names, hashes or credentials
in the ordinary form. Controls need labels, keyboard access, associated help/error
text, mobile fit and a review summary naming the effective choice.

The model-configuration editor lets authorized administrators choose allowed
option IDs and one default from the qualified model capabilities. Tenant/platform
data policy still bounds these settings. Agent authors may save a permitted
choice; Run creators with current model-use authority may override it for a new
Run. A cache choice grants neither provider credentials nor broader data access.

Model selection resolves independently for each execution binding under
[edition 1.40 precedence](builtin-specialist-agents.md#independent-model-bindings):
binding override → configured agent → purpose default → qualified parent
inheritance for otherwise-unconfigured non-root bindings. A non-null
`ModelSelection` contains a concrete configuration ID and nullable `caching`
choice. Null `caching` selects that configuration's active default, not an agent's
option belonging to another model. A null entire model selection inherits the
next complete model/choice pair. To customize caching while the UI displays an
inherited model, review and save the resolved concrete configuration and choice
together; show that the model is now explicit. This avoids a detached cache
override silently following future model changes.

Changing provider/model clears an incompatible explicit choice and shows the new
default for review; do not submit until that change is acknowledged. Server-side
validation rejects stale submitted digests rather than silently resetting them.
Changing an agent or project default affects new Runs only. Resume preserves every
binding; child launch uses that child's admitted model/cache pair, which may differ
from the root. Never copy cache settings into a different model. A new restrictive policy fences dispatch and
requires an eligible new admission, never a silent setting change.

Common cache shapes below are materialized; multi-binding snapshot/request wiring
is separately pending under edition 1.40. Existing single-selection fixtures do
not establish mixed-model cache dispatch.

## Typed contracts, API and persistence

The [domain schema](../schemas/domain.schema.json) owns these closed shapes:

| Contract | Meaning and owner |
| --- | --- |
| `PromptCacheOption` | Immutable named mode, native mapping, lifetime, label and billing basis; qualified with the exact model profile. No free-form provider parameters. |
| `PromptCacheCapabilities` | Known support, upstream scope, verified bypass support, maximum retention evidence, options and qualified release evidence. Canonical digest excludes its own digest field. |
| `PromptCachePolicy` | Allowed option IDs/default, allowed upstream scopes, caching permission and optional hard maximum retention; configuration or service-profile policy under platform/tenant ceilings. |
| `PromptCacheChoice` | User-selected option ID plus expected capability and policy digests; bound by the containing model configuration ID and project. |
| `PromptCacheOptionsView` | Read-only current eligible choices/default, state, bounded blocker and digests for the existing configuration list/get/create/revise response. |
| `ResolvedPromptCache` | Exact immutable option, capability/effective-policy digests and source (`selection`, `configuration` or `service_profile`). |
| `ServiceModelCacheAdmission` | Server-owned binding, request/reservation/profile identities, immutable profile/input/request/prepared-body digests and resolved caching. Lives in the named authority domain. |
| `ModelUsage` | Canonical usage availability, total/uncached/read/write/output counts, disjoint write classes, billing/pricing identity, authoritative receipt and nullable actual cost. Replaces aggregate `ModelReceipt.usage_tokens`; no alias remains. |

`ModelProfile.cache_capabilities`, `ProjectModelSettings.cache_policy`,
`ModelSelection.caching`, `ProjectModelConfiguration.cache_options`,
`ModelCatalogEntry.cache_capabilities`, `ResolvedModelSelection.caching` and
`PreparedModelInput.caching` carry the flow. Null is permitted only where the
schema states it: no applicable feature, inherited selection or no applicable
resolved caching. Unknown capability is not equivalent to known unsupported.
The complete signed request plan already binds the provider body; prepared input
also binds the resolved option before any paid dispatch.

Reuse existing OpenAPI model configuration, catalog, agent revision, Run create,
snapshot and model receipt operations; their domain references carry these fields.
No second endpoint or permission family is introduced. Existing model read/use,
model management, agent management and Run creation checks remain necessary.
`ProjectModelConfiguration.cache_options` and catalog capabilities are server
projections, never accepted as authoring input. Unknown fields fail.

The existing application database owns configuration/agent revisions, Run snapshots
and task preparation/accounting. Trusted service calls persist their cache admission,
reservation and dispatch intent atomically in `ServiceModelBinding.authority_domain`
(application, knowledge or memory); receipts reconcile through that same owner.
There is no cross-database admission transaction. Composite tenant/project/environment
references and existing CAS/outbox transactions apply. Configuration digests cover
the cache policy; profile digests cover capabilities. Immutable revisions and
retained qualification evidence support replay without restoring revoked rights.
No provider cache object ID is stored or accepted in this release.

`ModelProfile.service_cache_policy` is required and nullable: qualified applicable
routing/extraction service profiles require a policy; embeddings, non-service and
known not-applicable profiles use null. Unqualified applicable profiles cannot
dispatch. Service callers submit the unchanged `ServiceModelRequest`; they cannot
supply caching parameters. The authenticated owner resolves only the exact admitted
profile's service policy default, never a project/Run fallback. Its immutable
`ServiceModelCacheAdmission` binds the full canonical request and native prepared
body digests before dispatch, with `selection_source=service_profile`. Replay uses
this retained pin even after a default changes. Gateway checks the exact owner,
request, reservation, admitted profile and prepared body plus current restrictive
constraints; neither a substituted profile nor an old revoked admission can pass.
Task-bound `PreparedModelInput` is not reused for service authority.

Capability `max_retention_seconds` is the evidenced maximum after the **last
eligible use or refresh**; null means no proven bound. Policy compares the same
origin. An absolute deletion deadline measured from initial disclosure cannot be
satisfied by this refreshable-cache contract and blocks caching without separate
qualified evidence. Canonical effective-policy digests include enforced platform
and tenant ceilings, so a changed restriction invalidates stale user choices.

## Resolution, preparation and dispatch

1. Resolve current model/configuration, caller rights, role/purpose, connection,
   data policy and budgets. For an applicable feature require qualified capability
   evidence; validate policy option IDs and exact supported native mappings.
2. Resolve selected option or default. Compare explicit choice digests with current
   capability/policy digests. Intersect with tenant/platform constraints. A provider
   prohibition rejects automatic caching without a verified bypass. A hard maximum
   retention rejects unknown or longer provider retention; a short TTL alone does
   not satisfy it. Disabled mode still preserves all ordinary provider data policy.
3. Pin the effective option in the Run snapshot. Trusted service-model operations
   have no interactive override: resolve `ModelProfile.service_cache_policy`,
   retain `ServiceModelCacheAdmission` in the owning domain, and enforce the same
   context, preparation and accounting invariants. Embeddings are not prompt-cache
   workloads and retain null caching.
4. Compile versioned stable instructions and deterministic tool order, followed by
   bounded approved reference content in its original trust channel, canonical
   eligible history and new turn material. Newly received tool results become
   stable records on subsequent turns. Preserve exact messages and native coherent
   tool/reasoning groups; do not trim or normalize their text for cache hits.
5. Current authorization, freshness, mandatory state and context-window bounds
   decide eligibility. Exclude revoked inputs and their complete derived lineage.
   Compaction/reconstruction may start a new prefix epoch; unchanged safe foundation
   material can still be reused. No padding or irrelevant documents for thresholds.
6. Select native fields and instruction placement before signing. Track an internal
   prefix fingerprint over exact model/serializer/tool/reference/content versions;
   it predicts equality, never proves an upstream hit. Keep dynamic tracing IDs
   outside prompt content. If a qualified provider key is used, derive an opaque
   stable tenant/project scope key in the gateway's trusted preparation boundary;
   it is neither authorization nor proof of upstream tenant isolation.
7. Reserve a conservative miss plus permitted write premium and output maximum.
   Gateway rechecks authority, pins, reservation and final request semantics.
   Unsupported parameters or post-signing changes fail before dispatch. Cache miss
   is ordinary success; never retry, warm, switch provider or extend retention to
   obtain a hit. Existing uncertain-dispatch reconciliation remains mandatory.

## Usage, billing and observability

Normalize provider-reported usage into disjoint classes:

`total_input_tokens = uncached_input_tokens + cache_read_input_tokens + cache_write_input_tokens`

Complete write breakdown classes sum to `cache_write_input_tokens`; never add both
again. A partial breakdown is a lower bound: it cannot exceed a known aggregate,
and contributes to the total-input lower bound when the aggregate is unknown.
OpenAI/Token Factory total input includes cached input. Claude total input adds
its uncached, read and creation counters. Gemini maps the exact qualified API's
usage metadata; do not interchange Interactions and generateContent fields.
Preserve raw provider accounting only in protected receipts, not ordinary logs.
Output counts include the qualified provider's billable output/reasoning semantics
without double-counting; cached input never reduces full context-window accounting.

Unknown counters are null, not zero. A partial breakdown may coexist with an
authoritative total or billed cost. Settlement requires independent authoritative
cost or sufficient validated counters plus pinned prices, not merely a completed
model response. Contradictory counters quarantine the usage receipt and retain the
reservation until reconciliation. `released_no_charge` requires explicit no-charge
evidence. Failed/canceled output does not imply free execution. Cost estimates
remain estimates; do not infer actual provider billing from prefix fingerprints.

For token billing, apply the pinned input/read/write-class/output prices. Reserve
cache writes at their total rate, not ordinary input plus that rate again. For
dedicated Token Factory, retain token efficiency metrics but allocate cost through
the existing capacity/billing owner; never claim a cached-token invoice saving.

Use existing model input/usage/latency/first-token metrics and protected accounting
receipts, adding bounded cache class and known/unknown observations. Aggregate read
tokens divided by total input, rather than averaging per-request ratios. Track cost
per accepted task, write/read ratio, p50/p95 first-token latency, profile/option
revision and missing usage. Do not place tenant IDs, prompt fingerprints, cache
keys, document content or request IDs in metric labels. Logs contain bounded
reason codes and safe correlation, not prompts or provider cache material.

## Qualification, failures and rollback

PC-01–PC-12 and Q-PROMPT-CACHE qualify the complete UI → configuration → snapshot
→ compiler → gateway → provider → receipt flow. Freeze model/endpoint/API/SDK,
serializer, prompts/tools, price revision, reuse gaps, concurrency, task corpus,
quality threshold and acceptable cost/latency regression budgets before trials.
Use synthetic non-sensitive content. A first observed request is not necessarily
cold on a shared cache; document observed counters and any qualified bypass baseline.
Do not invent a no-cache control when the provider has none. Compare representative
layouts and report that counterfactual billing/latency remains estimated where needed.

Promotion requires correct task outcomes, current-authority and signed-request
invariants, reconciled accounting and measured value for the declared workload.
No universal hit-rate threshold is promised. Test concurrent first calls, small
appended turns, long responses/gaps, eviction, partial streams and cancellation.
Realized benefit must outweigh write premiums and any added operational cost.

On stale selection return HTTP 409 with `Error.code=stale_version`; other invalid
cache choices return HTTP 422 with `Error.code=invalid_input`. The existing
`violations[]` carries a field pointer and bounded code `cache_selection_stale`,
`cache_option_unsupported`, `cache_policy_denied` or `cache_qualification_required`
as cataloged by OpenAPI `x-prompt-cache-violations`. No configuration mutation
or paid call occurs. Current unauthorized/not-found behavior remains non-disclosing.
Missing usage yields existing held/unknown accounting, not a cache-specific retry.

Rollback selects a previous still-authorized qualified compiler/profile for new
admissions, fences an unsafe current option, and preserves existing uncertain
effects/spend. It does not erase upstream cache state, restore revoked content or
silently rewrite running requests. The [delivery review](../reviews/prompt-caching-2026-11-21.md)
assigns implementation steps and remaining exact-provider evidence.

## Per-role model binding — edition 1.41

The single Run model fields are replaced by model_bindings including root and
mandatory duties. Each resolved binding owns its own cache choice, qualified
settings and immutable provider identity. PreparedModelInput and dispatch
evidence match that binding; service cache admission remains separately owned.
No parent cache policy can authorize a child's different provider or credential.
