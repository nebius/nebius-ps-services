# Model purpose, native adapters and evaluation

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Purpose and ownership

`PurposeModelDefaults` has eight explicit nullable keys: general, code,
investigation, decision, troubleshooting, judging, review and verification.
Resolve explicit invocation binding, then agent binding, then matching project
purpose, then an eligible parent binding for a non-root assignment only when
all earlier selections are absent. Roots and assignments without an eligible
parent block when no required selection exists. An invalid or unauthorized
higher-priority selection fails; it does
not silently fall back. Null means absent. Mandatory reviewer/verifier bindings
remain independently resolved and frozen. Self-hosted model metadata does not
require a cloud project or fictional billing region.

The Agents SDK public `Model` seam remains the selected runtime abstraction.
The SDK is MIT-licensed; using it does not require OpenAI-hosted inference.
Responses and native Anthropic Messages are separately qualified adapters, with
exact wire/event schemas and gateway admission. Messages translation preserves
tool IDs, streaming blocks, stop reason, usage, cancellation and protected
reasoning/signatures; unsupported fields or hidden fallback models reject.
No adapter may bypass prepared-input comparison, ledger accounting, current
lineage grants or disclosure policy. Token Factory now documents
`prompt_cache_key`; documented field support alone does not qualify cache
isolation, billing or benefit, so policy enablement remains explicit.

## Typed scoring through the existing model owner

Scorer selection is separate from ordinary `ModelSelection`. A trusted worker
submits `ServiceModelRequest` with purpose=scoring through the existing controller
model-control listener, stable request/input digest, trusted input manifest,
reservation and original deadline. Its payload artifact validates
`TypedScoringRequest`; output artifact validates `TypedScoringResult` and is
referenced by the existing `ModelReceipt`. Knowledge/Memory and runner bearer
cannot submit scoring directly. Duplicate dispatched/unknown requests return
the existing receipt without another paid call.

Boolean labels are exactly false/true. Choice has no ordered values. Ordered
scores have one finite strictly increasing value per label. Response question
IDs and labels match exactly once, probabilities are finite in[0,1] and sum to1
within1e-6. Selected label is maximal, with lexical tie-break. Expected score is
the weighted ordered value within1e-6 only for ordered scoring; otherwise null.
Complete results require answers and a usage receipt. Reject malformed output,
unknown model identity, unauthorized context, NaN/Infinity or silent text-model
substitution. Reported probability is not calibrated correctness.

Reasoning-only DecisionAdvisor remains complete without a typed scorer.
Jev/Decision3 or another scorer is an optional capability requiring its own
qualified protocol, licensing, data and evaluation profile; no closed service
is mandatory for the OSS baseline.

## Evaluation policy and acceptance

An expert owner freezes `EvaluationPolicy` before execution: holdout/rubric,
subject profile digests, representative/adversarial slices, numeric metric
thresholds, minimum samples, confidence method/level and latency/cost limits.
Zero unauthorized disclosure or effect transitions is mandatory. Task-specific
quality thresholds require measured/domain input and must not be fabricated in
a design document. Missing values block qualification of that profile.

Use paired held-out comparison against a baseline, independent outcomes and
confidence intervals, including weak slices and failed trials. Freeze expected
product behavior before testing; fixture setup cannot pre-satisfy it. A changed
policy starts a new trial and retains earlier evidence. Distribution confidence,
schema validity and upstream API documentation cannot replace evaluation.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### Models scoring and evaluation

First implementation owner: `W-04`; authoritative component: `controller`.

- **AIQ-01 — Purpose defaults:** All eight purpose keys are explicit nullable ModelSelection. Resolve invocation then agent then project purpose, then an eligible parent for a non-root assignment only when earlier tiers are absent. Invalid/unauthorized higher priority fails; roots or assignments without an eligible parent block when no required selection exists. Mandatory reviewer/verifier bindings remain independently resolved and frozen. No accidental reuse of general/default or cloud-only metadata.
- **AIQ-02 — Native Messages adapter:** Use pinned Agents SDK public Model seam. Exact Messages translation verifies tools/IDs, streamed blocks, stop reasons, usage, cancellation, hidden reasoning and signatures. Unsupported fields or fallback model options reject; actual model identity and budgets match approved selection.
- **AIQ-03 — Typed scorer validation:** Exact question IDs/labels once each; boolean/choice/ordered forms validated, finite probabilities sum within frozen tolerance, expected score equals weighted ordered values; reject extras/missing/duplicates/NaN/out-of-range/wrong formula and no text-model substitute.
- **AIQ-04 — Scorer authority and accounting:** Scorer binding separate from model selection; current role/model/data grants, same root deadline/ledger, one request identity and conservative unknown usage. Provider failure makes scorer-dependent feature unavailable; reasoning-only DecisionAdvisor remains available.
- **AIQ-05 — Evaluation policy:** Expert-owned immutable holdout, rubric, profile digests, per-slice numeric thresholds, minimum samples, confidence method/level, cost/latency budget and independent oracle frozen before test. Missing empirical input blocks qualification, not silently invented values; zero unauthorized disclosure/effect transitions.
- **AIQ-06 — Quality regression:** Run paired held-out comparison against baseline and adversarial authority/privacy/injection cases. Record measured scores, uncertainty and failure slices; high reported probability alone cannot establish correctness or production readiness.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Native wire preparation

CanonicalModelRequestPlan.protocol selects ResponsesWireRequest or MessagesWireRequest and must equal the admitted ModelWireContract and model-data endpoint. Both share trusted preparation, active-step reservation, lineage and ModelReceipt; no parallel paid-dispatch authority exists.

## Immutable admission records

For purpose=scoring, TypedScoringRequest.scorer_binding_id resolves exactly one ResolvedScorerBinding in the same immutable RunExecutionSnapshot. ServiceModelBinding.owner.kind=run and owner.run_id match that Run; owner_binding_id equals scorer_binding_id. The selecting_model_binding_id identifies the admitted agent slot. Resolve exact configuration/provider/credential/grant/adapter/rubric/evaluation pins, apply current denials and original root budget, and reject a foreign/replaced binding before paid dispatch. Resume preserves pins; changing scorer configuration or evaluation requires a new Run. Existing ServiceModelRequest/ModelReceipt and reservation ledger remain the sole paid path.
