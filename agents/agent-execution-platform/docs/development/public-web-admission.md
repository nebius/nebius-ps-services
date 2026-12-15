# Public-web admission

The pure [public-web admission owner](../../src/ai_support/public_web_admission.py)
implements the schema, role and optional-capability boundary of W-01-C4 / PW-01.
Its governing sources are the [delivery contract](../contracts/implementation.json),
[PW-01 acceptance scenario](../contracts/acceptance.json) and
[public-web behavior contract](../contracts/behavior/public-web-research.md).
It returns eligible tool bindings or rejects the supplied decision inputs.
It does not retrieve content, run agents, dispatch provider calls or grant authority.

## Callable and inputs

Import `admit` from `ai_support.public_web_admission`. All nine arguments are
required and keyword-only:

```python
admit(
    *, role_id, role_profiles, task, integration, tools, tool_profiles,
    qualification, current, now
)
```

| Argument | Contract |
| --- | --- |
| `role_id` | Nonempty role identifier. Only `knowledge-researcher` may select public-web profiles or tools. Other roles may submit knowledge-only inputs with no such profiles or selections. |
| `role_profiles` | Resolved role ceiling: a unique list drawn from `public-web` and `public-web-research`. It is supplied by the trusted caller, not resolved or authenticated here. |
| `task` | Exact object with `selected_tools`, `required_tools` and `verification_tools`, each a unique list. Selected/required names are semantic `search`, `extract`, `map`, `crawl`, `research`; required tools must be selected. Verification identifiers name admitted original-source reading routes. |
| `integration` | Typed `IntegrationProfile` with a typed `public_web_policy`, or `None` when the optional integration is absent. Configured public web requires qualification observations even when currently unavailable. |
| `tools` | List of typed `ToolDefinition` records with unique IDs and upstream names. Policy bindings resolve semantic names to exact reviewed IDs; IDs and upstream names are not interchangeable or guessed. |
| `tool_profiles` | List of typed `ToolProfileDefinition` records with unique IDs. The configured public-web profiles and their exact members must agree with the policy, tool catalog and effect classes. |
| `qualification` | Exact trusted projection described below, or `None` for absent integration. These observations are compared, not independently established. |
| `current` | Exact current-authority projection described below, including explicit authorization, availability, revocations and canonical policy identity. Required even for knowledge-only admission. |
| `now` | Explicit timestamp string with a time-zone offset, used for quote expiry. Admission does not read the system clock. |

The owner reuses [ContractRegistry and canonical_json](../../src/ai_support/contracts.py)
and the packaged counterparts of the
[normative domain types](../contracts/schemas/domain.schema.json).
Inputs use exact JSON-compatible objects, arrays and scalar types. Tuples, floats,
coercible strings in numeric fields and booleans in integer fields are rejected;
unknown fields, malformed collections and duplicate identities fail closed.
Inputs are bounded structurally and remain unchanged on success and denial.
The product owner does not import or delegate to the design-validation checker.

## Trusted observations

`current` has exactly these fields:

| Field | Meaning |
| --- | --- |
| `authorized` | Must be exactly `True`; false or missing authorization rejects the whole decision. |
| `integration_available` | Exact boolean indicating current integration availability. |
| `allowed_tools` | Unique semantic tool names allowed by the current authority intersection. |
| `available_tool_ids` | Unique exact tool IDs currently available. |
| `revoked_tool_ids` | Unique exact tool IDs revoked from availability. |
| `revoked_profile_ids` | Unique revoked `public-web` / `public-web-research` profile IDs. |
| `policy_sha256` | Exact SHA-256 hexadecimal digest of `canonical_json(integration["public_web_policy"])`, or `None` for absent integration. |

`PublicWebPolicy.version` is the integer constant `1`. Version `2` is invalid.
A valid change to `policy_id` or any other policy content invalidates the previous
current digest; the trusted caller must supply the newly bound digest. A
nonempty or syntactically plausible digest alone does not satisfy this comparison.

`qualification` has exactly these fields:

| Field | Meaning |
| --- | --- |
| `tool_bindings` | Reviewed semantic-name-to-tool-ID mapping, with unique exact IDs. Each enabled policy binding must match it. |
| `pricing` | Exact reviewed quote: `artifact_id`, `artifact_digest`, `valid_until`, `max_credit_price_microunits`, `direct_credit_ceilings`, `research_credit_ceilings` and `argument_bounds`. The bounds contain exactly `search`, `extract`, `map` and `crawl`. |
| `traversal_evidence_ids` | Unique identifiers for reviewed Map/Crawl traversal evidence. |
| `action_template` | Typed `ActionTemplate` required by configured Research; may be `None` for direct-only policy. A supplied non-null template is still schema-validated when Research is disabled. |
| `admitted_verification_tools` | Unique identifiers for source-verification routes already admitted by the caller. |

The caller owns authenticity, freshness and atomicity of both projections,
including role resolution, verification-route authority and quote/traversal
qualification. Matching identifiers and synthetic fixtures cannot establish
those facts. These inputs contain no credentials and must not be constructed
from model assertions as if they were authenticated evidence.

## Decisions and denial

A successful call returns exactly these fields, with independent collections:

| Field | Value |
| --- | --- |
| `admitted_tools` | Sorted semantic names that survive the intersection. |
| `tool_bindings` | Mapping for admitted names only, inserted in sorted semantic-name order. |
| `passive_tool_ids` | Sorted exact IDs for admitted Search, Extract, Map and Crawl. |
| `active_tool_ids` | The admitted Research ID as a one-element list, or an empty list. |
| `missing_coverage` | Sorted selected semantic names that are currently unavailable. |
| `qualified_for_runtime` | Always `False`. |

The result narrows the role ceiling, explicit task selection, configured policy,
current allowed/available tools and tool/profile revocations. Selection does not
inherit other available tools. There is no fallback or implicit dependency
expansion.

Knowledge-only inputs with empty role profiles and task lists, no integration,
no catalogs and no qualification remain valid with a complete authorized current
projection and `policy_sha256=None`. Optional selected tools without an
integration produce missing coverage. For otherwise valid configuration,
integration unavailability, a narrower current allowlist, unavailable IDs or
revocations can likewise remove optional tools. If a missing tool is required,
the call raises `ValueError` instead of returning a partial decision.

Malformed or excessive configured scope also raises `ValueError`, even if the
integration is currently unavailable or a selected tool was optional. Examples
include selecting beyond the role or policy ceiling, incomplete observations,
wrong server/effect/profile bindings, stale policy identity, invalid quotes and
unsupported Research boundaries. Missing authorization denies the entire call.
Callers must handle denial separately from explicit optional `missing_coverage`;
neither case authorizes another provider, credential or transport route.

## Direct tools and active Research

`public-web` contains only Search, Extract, Map and Crawl with `passive_read`
effect classes. `integration.allowed_read_tools` must contain exactly the upstream
names of the policy-enabled direct tools. Research belongs only to
`public-web-research`, uses `active_read`, and must never appear in a passive
profile or allowlist. A null `research` policy disables it and must agree with
the policy's enabled tools.

Configured policy limits must be finite and fit the integration and exact tool
limits. Policy domains must fit the integration source allowlist; vendor-official
mode requires a domain. Map/Crawl additionally require a nonempty domain list,
`allow_external=False`, qualified traversal-evidence IDs and exact reviewed
argument bounds. Quote artifact identity and digest must match; policy expiry
must be after `now` and no later than the quote expiry. Credit-price and applicable
per-tool/model ceilings must cover the supplied quote. Enabled direct-tool bounds
must exactly match their reviewed quote; a changed configuration requires new
qualification. No historical credit figure is a hardcoded admission constant.

Research policy admits explicit `mini` and/or `pro` models, never `auto`, and
requires `max_jobs_per_scope=1`. A nonempty `hard_internal_limits` list or
`require_hard_domain_boundary=True` makes configured Research invalid. Direct-only
policy may require a hard domain boundary, but this pure predicate does not prove
that a live request or redirect enforces it.

Research also requires the exact reviewed active-read action template:
`approval_requirement=task_scope`, `remote_idempotency=reconcile_only`, no
compensation, matching template/executor/tool/integration route identities and
a template duration within the policy deadline. This comparison issues no grant.

When Research is selected, `task.verification_tools` must be nonempty and every
route must be declared: either selected `extract`, or a route present in the
trusted `admitted_verification_tools`. At least one route must remain usable.
If Extract is its only route and Extract becomes unavailable or revoked,
Research loses eligibility too; required Research then denies. An explicitly
admitted external documentation route can remain usable when direct public-web
tools are revoked. An empty or unknown declared route is invalid configuration,
not optional missing coverage. Admission does not read or verify any source.

The one-job value is a configuration eligibility check. Repeated calls do not
consume authority or persist an investigation-scope allowance. Durable job
identity, deduplication, grants, budgets, dispatch, unknown-spend reconciliation
and cancellation belong to later owners. No polling, cancellation or alternate
transport is invented here, and a local deadline cannot prove upstream termination.

## Research requests and reconciliation

Use these private checks inside the existing effects protocol. They accept
authenticated observations from the transaction owner. They have no network
or database side effects. None of the returned values authorizes a send.

1. [Prepare the request](../../src/ai_support/public_web_research.py) with
   `prepare_research`. Supply the current admission inputs, selected tool and
   policy digest, an explicit mini or pro model, a scope reason and the exact
   approved public brief. The trusted owner supplies `ResearchScope` from the
   tenant, project, lineage, objective and evidence gap. A task or epoch change
   cannot create another allowance. `PublicRelease` binds the canonical input
   and model to this scope, policy, release ID and expiration. The caller must
   authenticate the release and the underlying disclosure review.
2. Supply the budget envelope, operation, revision, fence and deadline without
   request ID, digest or amounts. Supply task calls and both concurrency counts
   including unresolved work. The quote uses one tool call and the configured
   credit ceiling for the selected model. The deadline cannot exceed the
   template, policy, release or price validity. Both passive and active checks
   compare pricing timestamps without rounding fractional seconds.
3. Use the plan's `parameters()` in the task ActionProposal. They bind the
   approved intent and the exact quote without including the public brief or
   the final proposal digest. Keep the original reviewable inputs protected.
   [Check the supplied approval](../../src/ai_support/public_web_grants.py)
   with `bind_research` after locking and rereading current evidence. Verify
   the pinned preview, template, task binding, lease, target, permission and
   policy digests, cancellation and recovery generations and unconsumed Grant.
   The Grant identifies the authenticated policy issuer. The Binding retains
   the requester. The proposed reservation uses the scope digest as request
   ID and the complete proposal digest as request digest.
4. The effects owner must serialize the one-job allowance, reserve the
   budget, consume the grant and record submission atomically before any send.
   The comparisons above cannot prevent concurrent submissions on their own.
   Never submit a replacement for an unresolved operation.
5. [Reconcile a submitted operation](../../src/ai_support/public_web_settlement.py)
   with `assess_research`. Supply the original budget input, submitted and
   current EffectReceipts, protected report bytes when available and an
   independent `Reconciliation` observation. Keep the reservation on invalid
   evidence, unknown execution or cost, or a conflict between pending status
   and claimed completion. A confirmed late outcome can settle the original
   operation without making it current. Local cancellation supplies no proof
   of remote termination or refund.

The private adapter projection contains a nonempty `report`, an ordered
`sources` list of unique URL records and optional `status` equal to
`completed`. The adapter owns provider schema checks and the exact protected
artifact binding. Source identities are opaque leads. Apply disclosure,
destination and retrieval controls independently before reading any source.
A generated report remains model-proposed. A known charge for a malformed
or truncated response remains a charge. No automatic publication, source
verification, memory promotion, polling or cancellation is implemented here.

The [request](../../tests/unit/test_public_web_research.py),
[approval](../../tests/unit/test_public_web_grants.py) and
[settlement](../../tests/unit/test_public_web_settlement.py) tests use
synthetic owner observations. Run them with the existing admission, result
and budget tests. These checks are separate from deployment qualification.

## Passive read cost

Before each Search, Extract, Map or Crawl attempt, `prepare_passive_read`
in the admission module derives the proposed budget amounts. Supply the
existing `admission` dictionary, semantic `tool`, exact `tool_id` and
`policy_sha256`, and the [budget request](domain-budget-reservations.md)
as `reservation` without `amounts`. The caller owns the original request
digest, envelope, fence, deadline and attempt identity.

Pass current `task_calls`, `tenant_in_flight` and `provider_in_flight`
counts including unresolved use. The function checks the task and concurrency
ceilings, the remaining deadline and pricing expiry. It proposes one tool
call and the configured maximum credits times the maximum price per credit
in USD microunits. Token and model call amounts are zero. The existing
domain budget input validator checks the complete request, including overflow.
Tests cover [the exact limits and refusals](../../tests/unit/test_public_web_reservation.py).

The function is pure. The transaction owner must bind the approved arguments,
recheck authority and counters, acquire the actual budget hold and enforce
concurrency before dispatch. A retry requires another reservation. No result
or time limit releases an uncertain charge.

## Direct retrieval results

The [local result checks](../../src/ai_support/public_web_results.py) cover
part of W-02-C4 / PW-07. Both functions take the existing `admission` keyword
arguments as one dictionary. Pass the exact dispatched `tool_id` and
`policy_sha256`, the adapter's normalized UTF-8 JSON `output` bytes and an
explicit batch `truncated` boolean. Both functions rerun eligibility and
check the current binding. They reject oversized bytes before decoding,
duplicate JSON members, unknown fields and inconsistent result identities.

| Function | Additional arguments | Normalized reply |
| --- | --- | --- |
| `assess_extract` | `urls` from the approved batch | `results` rows contain `url`, `raw_content` and `truncated`. Each `failed_results` row contains just the original `url`. |
| `assess_discovery` | `tool` and the dispatched `limit` | `results` rows contain `url` for Map. Search adds `snippet` and `truncated`. Crawl adds `raw_content` and `truncated`. |

Extract preserves request order and a zero-based position within each reply
list. Each URL appears once. Only a declared cut permits missing URLs, which
remain visible as missing. A mixed or truncated batch is partial. A fully
accounted batch with only failures is failed. The other tools preserve rank
and distinguish empty results, leads and page text. Never treat a Search
snippet or Map link as source verification. Retained text is untrusted and
its digest covers the exact UTF-8 bytes. A retrieved batch describes only
the returned pages, without asserting complete coverage or claim validity.

These are private projections for a trusted adapter. The adapter must verify
the original response schema and transport size, authenticate dispatch and
apply disclosure, destination and redirect policy. The checks do not fetch
links, qualify upstream schemas, grant access, settle charges or publish
evidence. Run the [result tests](../../tests/unit/test_public_web_results.py)
separately from the PW-01 driver.

## Search and Extract routing

The controller supplies observations about one remaining gap in an authorized
investigation. [Choose one step](../../src/ai_support/public_web_routing.py)
using the existing admission inputs. Start with relevant local material.
Consult internal sources only for missing organizational context. A resolved
internal question can leave a public question open. An unresolved internal
question cannot be sent to a public provider.

Prefer a relevant, qualified vendor documentation tool. A configured tool
name alone does not establish availability. A vendor gap, failure or lack of
coverage can leave a public step. Denial stops the route. Sufficient evidence
ends retrieval, and an unknown or mismatched version cannot count as sufficient.
The controller supplies a SHA-256 digest of each exact UTF-8 query or URL and
the attempt history, including uncertain calls. Select remaining known URLs
directly for Extract. Without known URLs, select Search for discovery or a
quick public question. Never switch tools just to repeat a prior attempt.

The [direct read checks](../../src/ai_support/public_web_direct.py) accept
canonical JSON bytes for a private, reviewed projection. The adapter retains
the qualified wire schema. Search supplies `query`, `depth`, `limit` and
`domains`. Extract supplies `urls` in remaining request order and `depth`.
Use exact allowed DNS names and HTTPS URLs. Reject credentials in the host,
explicit ports, fragments, numeric addresses and local host names. A name
comparison cannot establish that a host resolves to a public address.
The egress owner must check the complete URL, query, disclosure and destination,
including any credentials in a path or query, DNS resolution and redirects.

`prepare_direct_read` binds a current public release and the accepted targets
to one priced budget request. The transaction owner supplies the request ID
and must acquire and record the hold. `assess_direct_read` checks the original
route observations, release, dispatch and adapter response binding under
current admission. A deadline, scope, price or tool mismatch precludes using
the content. A rejected result leaves accounting and reconciliation open.

### Original source review

For one Extract batch, [review the claim](../../src/ai_support/knowledge/web_claims.py)
with the authenticated Knowledge references and complete independent
assessments. Match each URL and revision to a single page digest, retrieval
time, freshness deadline and transformation history. Compare the exact
half-open byte range and excerpt digest with the returned UTF-8 text. Check
the current request's lineage, including its scope, principal and audience.
A Search snippet, truncated page or model proposal cannot serve as an original.

Only eligible, documented assessments for the requested product and version
contribute to the current decision. Preserve stale and inapplicable anchors.
Show a conflict when current sources both verify and refute the claim. An
unreviewed page or incomplete batch leaves partial coverage. These comparisons
do not issue assessments, persist evidence or authorize serving. Recheck access
at delivery. There is no automatic corpus import or memory promotion.

The [route tests](../../tests/unit/test_public_web_routing.py),
[read tests](../../tests/unit/test_public_web_direct.py) and
[claim tests](../../tests/unit/test_public_web_claims.py) use synthetic
observations. Actual Search and Extract dispatch, Map and Crawl traversal,
Research activation and end-to-end qualification remain open.

## Requirement and feature participation

All 24 pairs below participate in W-01-C4 / PW-01 through this bounded predicate.
The links point to the canonical requirement, feature and owning behavior source.
Each row describes this criterion's contribution, not completion of that feature
or its inherited acceptance. Existing delivered foundations retain their own
proof; later UI, runtime, provider and release gates remain open.

| Canonical pair and source | W-01-C4 participation | Remaining integration and proof |
| --- | --- | --- |
| [REQ-001](../requirements.md#req-001-administrator-capabilities-and-connections) / [FEAT-001](../design.md#feat-001-administrator-capabilities-and-connections); [source](../contracts/behavior/administration-and-connections.md) | Typed integration and reviewed tool identity checks. | Admin mutations, connection onboarding and protected credentials. |
| [REQ-002](../requirements.md#req-002-agent-execution-and-skills) / [FEAT-002](../design.md#feat-002-agent-execution-and-skills); [source](../contracts/behavior/agent-execution-and-skills.md) | Explicit role/task ceilings and optional knowledge-only operation. | Agent loops, runtime dispatch, delegation and independent review/verification. |
| [REQ-004](../requirements.md#req-004-agent-resource-management-and-self-monitoring) / [FEAT-004](../design.md#feat-004-agent-resource-management-and-self-monitoring); [source](../contracts/behavior/agent-resource-management.md) | Finite declared input/output/call/concurrency/deadline bounds. | Host resource accounting, reservations, hard enforcement and cleanup. |
| [REQ-005](../requirements.md#req-005-built-in-specialist-agents-and-independent-model-bindings) / [FEAT-005](../design.md#feat-005-built-in-specialist-agents-and-independent-model-bindings); [source](../contracts/behavior/builtin-specialist-agents.md) | Only the knowledge-researcher ceiling can select these capabilities. | Specialist execution, independent model bindings and typed assessments. |
| [REQ-007](../requirements.md#req-007-capability-registration-and-configuration) / [FEAT-007](../design.md#feat-007-capability-registration-and-configuration); [source](../contracts/behavior/capability-registration-and-configuration.md) | Exact policy/tool/profile closure and current revocation narrowing. | Signed configuration compilation, activation and atomic revocation integration. |
| [REQ-014](../requirements.md#req-014-human-access-and-federation) / [FEAT-014](../design.md#feat-014-human-access-and-federation); [source](../contracts/behavior/human-access-and-federation.md) | Explicit current authorization is required before any decision. | Authentication, role resolution, identity leases and transactional enforcement. |
| [REQ-016](../requirements.md#req-016-information-boundaries-and-handling) / [FEAT-016](../design.md#feat-016-information-boundaries-and-handling); [source](../contracts/behavior/information-boundaries.md) | Bounded supplied policy with no provider egress or authority expansion. | Disclosure classification, credential custody and all five information boundaries. |
| [REQ-019](../requirements.md#req-019-knowledge-retrieval-and-memory) / [FEAT-019](../design.md#feat-019-knowledge-retrieval-and-memory); [source](../contracts/behavior/knowledge-retrieval-and-memory.md) | Knowledge-only operation and an explicit original-source verifier for Research. | Authorized retrieval, claim verification, provenance, graph and memory persistence. |
| [REQ-020](../requirements.md#req-020-model-provider-administration) / [FEAT-020](../design.md#feat-020-model-provider-administration); [source](../contracts/behavior/model-provider-administration.md) | Exact tool identities and passive versus active classification. | Model connection/grant resolution, gateway dispatch and provider qualification. |
| [REQ-023](../requirements.md#req-023-observability-runbooks) / [FEAT-023](../design.md#feat-023-observability-runbooks); [source](../contracts/behavior/observability-runbooks.md) | Explicit missing coverage and deterministic denial for diagnostic consumers. | Operational signals, runbooks, alert ownership and verified recovery. |
| [REQ-024](../requirements.md#req-024-observability) / [FEAT-024](../design.md#feat-024-observability); [source](../contracts/behavior/observability.md) | Detached deterministic results and unchanged inputs for later audit use. | Sanitized telemetry, audit persistence, transport and destination queues. |
| [REQ-025](../requirements.md#req-025-operations-ha-and-recovery) / [FEAT-025](../design.md#feat-025-operations-ha-and-recovery); [source](../contracts/behavior/operations-ha-and-recovery.md) | Current observations and revocations narrow every new decision. | Durable fencing, HA, restore barriers and unknown-effect reconciliation. |
| [REQ-029](../requirements.md#req-029-governed-public-web-research) / [FEAT-029](../design.md#feat-029-governed-public-web-research); [source](../contracts/behavior/public-web-research.md) | Optional/required distinction, exact bindings, Research separation and policy checks. | Provider/privacy enforcement, retrieval, grants, budgets, job identity and recovery. |
| [REQ-030](../requirements.md#req-030-qualification-and-delivery) / [FEAT-030](../design.md#feat-030-qualification-and-delivery); [source](../contracts/behavior/qualification-and-delivery.md) | Independent local predicate checks scoped to W-01-C4 / PW-01. | Full inherited acceptance, W-01 exit, candidate release and production gates. |
| [REQ-031](../requirements.md#req-031-openai-agents-sdk-integration) / [FEAT-031](../design.md#feat-031-openai-agents-sdk-integration); [source](../contracts/behavior/sdk-runtime-integration.md) | Exact selected tools remain separated by effect class for future runtime callers. | SDK adapters, request/stream qualification, deadlines and receipt reconciliation. |
| [REQ-036](../requirements.md#req-036-web-ui-and-agent-workspace) / [FEAT-036](../design.md#feat-036-web-ui-and-agent-workspace); [source](../contracts/behavior/web-ui.md) | Reusable eligibility and missing-coverage results for future authenticated UI callers. | UI/API wiring, durable receipts, reconnect behavior and accessibility. |
| [REQ-038](../requirements.md#req-038-workspace-tools-agent-assignments-and-execution-environments) / [FEAT-038](../design.md#feat-038-workspace-tools-agent-assignments-and-execution-environments); [source](../contracts/behavior/workspace-tools-and-sandboxes.md) | Explicit tool selection cannot widen the supplied role or policy. | Workspace setup, tool tests, assignments and execution-environment effects. |
| [REQ-040](../requirements.md#req-040-wider-workspace-and-environment-interfaces) / [FEAT-040](../design.md#feat-040-wider-workspace-and-environment-interfaces); [source](../contracts/behavior/cloud-workspaces-and-automation.md) | Reusable admission boundary for future environment/workspace callers. | Environment, checkpoint, sharing, export and lifecycle interfaces. |
| [REQ-041](../requirements.md#req-041-user-automation-and-email-interfaces) / [FEAT-041](../design.md#feat-041-user-automation-and-email-interfaces); [source](../contracts/behavior/cloud-workspaces-and-automation.md) | Future automation callers can consume explicit eligibility or denial. | Calendars, occurrences, standing authority, email effects and reconciliation. |
| [REQ-042](../requirements.md#req-042-restricted-native-build-qualification) / [FEAT-042](../design.md#feat-042-restricted-native-build-qualification); [source](../contracts/behavior/git-repositories-and-artifact-registries.md) | Exact supplied qualification identities and bounds; no native-build qualification inferred. | Native build profile, offline isolation, hard bounds and independent output verification. |
| [REQ-043](../requirements.md#req-043-conflict-safe-artifact-distribution) / [FEAT-043](../design.md#feat-043-conflict-safe-artifact-distribution); [source](../contracts/behavior/git-repositories-and-artifact-registries.md) | Immutable reviewed policy and pricing-artifact identity comparisons. | Artifact distribution, conflict-safe publication and anonymous digest-bound retrieval. |
| [REQ-044](../requirements.md#req-044-provider-observability-activation) / [FEAT-044](../design.md#feat-044-provider-observability-activation); [source](../contracts/behavior/observability-nebius.md) | Explicit decisions and missing coverage for future operational consumers. | Provider observability activation, least privilege, retention/cost and Grafana custody. |
| [REQ-045](../requirements.md#req-045-conditional-native-model-and-scorer-adapters) / [FEAT-045](../design.md#feat-045-conditional-native-model-and-scorer-adapters); [source](../contracts/behavior/builtin-specialist-agents.md) | Exact supplied qualification and explicit supported Research models without auto fallback. | Native model, embedding and scorer adapters, wire contracts and quality thresholds. |
| [REQ-046](../requirements.md#req-046-hostile-execution-and-storage-containment) / [FEAT-046](../design.md#feat-046-hostile-execution-and-storage-containment); [source](../contracts/behavior/task-permissions-and-sandboxing.md) | Finite declared bounds and no widening beyond current scope. | Hostile execution/storage containment, quotas, metadata isolation and writer quiescence. |

## Local checks and proof limits

From the **Git checkout root**, run the frozen
[public-web validation driver](../../tools/public-web-validation/check.py):

```bash
python3 -B agents/agent-execution-platform/tools/public-web-validation/check.py all
```

The driver freezes the candidate into a private disposable snapshot and uses
`uv run --frozen --python 3.12 --group dev`. It runs the complete
[independent public-web oracle](../../tests/unit/test_public_web_admission_oracle.py),
[supplemental public-web cases](../../tests/unit/public_web_admission/test_boundaries.py),
the three existing objective/model/configuration admission oracles and foundation
contract regressions. Every collected case must pass without skips, xfails,
deselection or missing selected oracles. Targeted Ruff lint and format checks,
source stability and verified snapshot cleanup are also part of the driver.
The [existing admission guide](admission-predicates.md) describes the predecessor
owners and their separate boundaries.

The public-web cases cover exact bindings, knowledge-only and optional/required
behavior, revocations, verifier availability, strict types, scope/quote rejection,
version-1 policy identity changes, input nonmutation and detached results. The
pure owner reads packaged schemas; it performs no provider/network, database,
process, grant, budget or persistent-state effects. Fixtures are synthetic;
their identifiers and flags confer no runtime authority.

A passing local check demonstrates only this candidate's pure predicates and
selected regressions. It does not authenticate observations, prove atomic
revocation, qualify a provider/MCP transport, protect runtime credentials, enforce
egress or custody, reserve/settle spend, persist grants or job allowances, execute
Temporal recovery, or establish production readiness. Full feature acceptance,
independent integration acceptance and later runtime qualification remain
separate. This guide and historical test counts are not acceptance receipts.

## Callback-free JSON input restoration

Check each key and value by type identity before comparison or schema
validation. Reject subclasses and all floats. Keep the depth limit of 32,
the 100,000-node limit and the distinction between denied and optional
coverage. Return a detached result without mutating the original input.

The [shared regression tests](../../tests/unit/test_json_input_boundaries.py)
use callback markers and serializer guards to check the ordering of these
operations on nested data.
