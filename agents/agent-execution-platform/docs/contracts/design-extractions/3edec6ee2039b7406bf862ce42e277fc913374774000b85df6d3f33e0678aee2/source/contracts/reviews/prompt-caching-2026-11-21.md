# Prompt caching: implementation handoff and alignment

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

21 November 2026 · edition 1.39. Root-user intent authorizes in-place design
updates and applicable caching controls beside provider/model selection. The
[behavior contract](../behavior/prompt-prefix-caching.md) owns REQ-PC-01–REQ-PC-10;
[research](../research/prompt-caching-2026-11-21.md) separates vendor facts from
selected design. Application delivery remains not-started; live gates are not-run.

## Existing-system evidence and ownership

The selected project is this standalone design package. The public application
root contains no implementation; no deployed consumers or unused-system migration
assumption is inferred. Existing closed schemas and API references are materialized
for caching in this amendment, with independent synthetic schema/semantic checks.
Existing 1.37/1.38 workspace/reasoning wire gaps remain separately owned work and
are not silently certified by this scoped change.

The existing layout has no Git root or managed requirements/design pair. The
spec-maintenance method is applied to stable requirements, traceability and
readiness/delivery separation in the requested documents; no parallel docs pair,
Git publication receipt, application scaffold or live change is created.

## Review decisions

| Area | Gap resolved | Selected resolution |
| --- | --- | --- |
| Product | A global cache toggle misrepresents provider behavior. | Named qualified choices, server projection, honest automatic-only/unsupported states. |
| Selection | Cache overrides could follow a different inherited model. | Bind choice to concrete configuration; inherit the complete model/choice pair; review model changes. |
| Security | Application Off/TTL could falsely imply no provider caching or deletion. | Verified bypass only; separate upstream scope/maximum-retention policy and rejection of incompatible profiles. |
| Context | Append-only optimization could retain revoked or stale evidence. | Current authorization, full lineage and mandatory context win; rebuild when needed. |
| Integrity | Gateway injection could invalidate the prepared request contract. | Native mapping before signing; final equality and profile-bound schema validation. |
| Accounting | Aggregate usage cannot represent cache write premiums or unknown reads. | Canonical disjoint ModelUsage; lower bounds include partial writes; worst-case reservations; authoritative settlement. |
| Service calls | Task preparation cannot bind background service authority. | Profile-owned service policy and immutable ServiceModelCacheAdmission in the existing owning domain. |
| Compatibility | SDK compatibility could expose Claude/Gemini prematurely. | Conditional native adapter releases remain gated; no Responses translation. |
| Operations | High hit rate can coexist with worse task economics. | Frozen representative corpus, quality/cost/latency budgets and bounded rollback. |

These decisions retain the existing application and AI stack. No new agentic
capability is introduced. Provider consultation covered Token Factory's documented
cache scope and dedicated billing; no cloud inventory or credential preflight was
needed. Explicit resources, warming, manual breakpoints and model fallback remain
deferred. Unknown native-model performance is a qualification input, not a design
default or a promised saving.

## /plan handoff

| Step | Package and implementation surface | Required proof |
| --- | --- | --- |
| 1 | W-01: generate backend/frontend types from cache definitions and existing OpenAPI; retain profile/configuration digests and typed receipt shapes. | PC-01; strict positive/negative schema and contract-generation checks. |
| 2 | W-02: existing configuration/catalog API, permission checks, database revisions/CAS, default/allowlist publication and read-only options projection. | PC-02–PC-03; stale/foreign/prohibited choices fail without paid calls. |
| 3 | W-04: existing context compiler/provider serializer, immutable Run/service-call pins, gateway and usage accounting. Start with qualified Token Factory/OpenAI profiles. | PC-05–PC-10 plus AR-10/Q-CONTEXT; signed fields, revocation, window bounds and uncertain cost. |
| 4 | W-06: agent/model/Run selectors and review summaries using the same server projection. | PC-04; keyboard/mobile/accessibility, inheritance, model-change reset and persisted pins. |
| 5 | W-08: exact endpoint/model/API/SDK/serializer release, representative replay corpus and operational dashboards. | PC-11–PC-12/Q-PROMPT-CACHE; quality, billing, first-token latency, concurrency, failures and rollback. |

Public source will live under `agents/agent-execution-platform/` as already
selected. W-01 assigns physical filenames within the existing API, compiler,
model-gateway, web and accounting modules during scaffolding; this design does
not introduce a new repository or runtime service. Native Claude/Gemini work is
a conditional adapter slice using these common contracts, with complete native
wire/event mapping and conformance before any user option becomes active.

## Validation and evidence boundary

The changed-scope alignment covers schema/API references, server options projection,
selection/pinning, compiler/gateway flow, receipts, data/protocol ownership,
requirements/acceptance, delivery packages, research, README and implementation
readiness. New synthetic fixtures independently test option admission, native
mapping, accounting arithmetic, tampering and revocation. They are design oracles,
not product implementations or vendor billing proof.

Changed-scope alignment passed the integrated validator with **28,540 checks**,
**445 definitions**, **347 API operations** and **531 runtime acceptance
specifications**. Scoped Python lint and Markdown checks passed. The final
report-only code/security review found no remaining blocking findings and
independently exercised all **48 selection, execution and service predicate
fixtures**. PC-REV-001 (contradictory partial-write accounting) is fixed with
negative and valid-partial controls. The integration review confirmed closure of
the service-policy/admission ownership gap. See the
[main validation report](../../Agent-Execution-Platform-Design-Validation.md#prompt-caching-design-alignment--edition-139)
for the evidence boundary. Existing HTML previews are older studies and do not
claim this new control; browser implementation acceptance remains PC-04.

Freeze readiness input I-21 before enabling a cache option. Rollback targets the
previous still-qualified profile for new admissions and preserves active denial,
pinning, outstanding spend and unknown effects. It never claims deletion of
upstream cache entries. Longer lifetimes require an independently qualified option
and policy permission; their existence in a vendor API is insufficient.
