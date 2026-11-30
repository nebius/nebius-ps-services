# Whole-design alignment — 21 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Scope and outcome

This review applies to the complete edition 1.40 design package: architecture,
normative behavior, ownership/decision/protocol/data catalogs, schemas/OpenAPI,
acceptance and delivery/readiness metadata, support skills and evaluations,
executive presentation, synthetic UI studies, and their local validators.
It reconciles the accepted product decisions without changing the selected
architecture or claiming application delivery.

The current user correction is authoritative: **all agents, helpers, reviewers
and verifiers may use independently configured eligible models**. Each declared
model/settings binding remains immutable within its Run. Earlier task-state
completion covered only the specialist amendment, not this whole-package pass.
The directory is a standalone design tree without Git metadata or a CHANGELOG;
comparison uses a task-start snapshot and preserves earlier work.

## Findings and safe repairs

| Finding | Resolution and owning surface |
| --- | --- |
| Execution prose required dedicated Nebius endpoints and a preferred named model, conflicting with optional deployment examples. | [Execution contract](../behavior/agent-execution-and-skills.md#model-provider-contract) now follows authorized provider/model selection, exact qualification and no silent fallback. |
| A model-migration exception could change pins within a resumed Run. | The same contract now allows selecting only already admitted bindings; changing or adding a binding requires a new Run. Credential lifecycle transitions cannot change the pinned model selection. |
| Support troubleshooting wording appeared to govern core specialists and require the support catalog. | [Support troubleshooting](../behavior/troubleshooting-method.md) and its execution cross-reference explicitly scope Case/routing/diagnostic-profile requirements to the AI Support Agent subsystem. The core Troubleshooter retains its separate template/result contract. |
| Decision register stopped before the caching and specialist amendments. | [D-148–D-150](../decisions.json) record already selected caching, specialist and independent-model decisions, including pending materialization. |
| Reading order called edition 1.35 the current complete handoff; the ownership map omitted workspace and specialist owners. | Root/index navigation now identifies cumulative delivery amendments, complete owner rows and a [current materialization map](../README.md#current-materialization-and-qualification-boundaries). |
| Executive summary and older UI studies were easy to mistake for the current full experience. | The 12-slide summary now reflects edition 1.40. Older interaction studies have visible historical scope notices; browser checks retain those notices and the summary's current model-binding rule. |

These are consistency repairs to selected behavior and its presentation. No new
runtime, provider, permissions, schema variant or compatibility layer is added.
Historical research, capacity measurements, screenshots and dated review counts
retain their original dates and limits. No unsupported performance improvement
is claimed, and no speculative optimization is selected.

## Open work and implementation entry

The [current materialization map](../README.md#current-materialization-and-qualification-boundaries)
is the entry point for unfinished design-to-wire work. Editions 1.37, 1.38 and
1.40 still require coherent schema/API/catalog/fixture/validator changes before
dependent feature implementation or activation. Current strict wires remain the
earlier baseline with common 1.39 caching additions; this review does not make
them capable of carrying workspace, helper or multi-model extensions.

W-01/W-02 own those foundations. W-03–W-07 retain their context, execution,
memory, UI/effects and cache responsibilities; W-08 inherits every applicable
release obligation. [Readiness inputs](../design-readiness.json),
[compatibility gates](../compatibility.json), [acceptance](../acceptance.json)
and [implementation packages](../implementation.json) remain the authoritative
owner/evidence records. Provider-native protocols and typed scorers stay
unavailable until their complete exact release is qualified.

Outstanding proof includes model quality and judge calibration, actual provider
requests/accounting, SDK behavior, sandbox and restricted image-build feasibility,
recovery, tenant isolation, accessibility, scale and production operation.
Historical UI studies do not implement current workspace creation, specialist
attachments, independent helper models or caching controls. Their checks cannot
substitute for those product journeys. No completed acceptance or production
readiness status is inferred from a static or synthetic pass.

No further unresolved contradiction was substantiated in the reviewed ownership,
authority, effects, recovery and delivery paths. This is a bounded review result,
not proof that every possible design defect is absent. The known materialization
and runtime gaps above remain explicit and owned; implementation must close them.

## Verification

The alignment lanes cover cross-document/catalog wiring, nested read-only code
review, security review, Markdown/Python lint, static fixtures and browser checks.
Final results are recorded in the [validation evidence](../../Agent-Execution-Platform-Design-Validation.md#whole-design-alignment--21-november-2026).
The checks use local synthetic state, existing tools and no provider credentials.
They do not deploy services or execute the runtime acceptance specifications.

## Recommendation

Use the cumulative edition 1.40 contract and begin W-01 with its required inputs
frozen. Materialize the matched workspace/authoring/specialist/model-binding
contracts before dependent delivery. Keep all remaining not-started, not-run and
not-qualified statuses until the owning evidence exists.
