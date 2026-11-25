# Web UI alignment — edition 1.35

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Scope and decision

The request authorizes a researched Web UI design and alignment of the complete
standalone design package. It does not deliver the application or qualify its
runtime. The selected public application root is empty; this workspace is not
a Git checkout and has no managed requirements/design pair or CHANGELOG.
The existing main design and contract authorities are updated in place.

[Web UI and agent workspace](../behavior/web-ui.md) now defines the shared shell,
page inventory, visual tokens, responsive behavior, primary journeys, Run work,
approval review, content safety, frontend stack, operations and implementation
sequence. The [research record](../research/web-ui-2026-11-13.md) links original
sources and records assumptions. The [visual study — excluded source artifact](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md)
illustrates four representative screens with synthetic data only.

## Gaps resolved

| Finding | Resolution and owning surface |
| --- | --- |
| No complete Web UI topic or visual system | Main design topic plus normative UI behavior and visual study; README/contract/UI navigation links aligned. |
| General Runs depended on case-specific stream/conversation discovery | Typed Run snapshot/event/reset, retained message/input/status/list, action/resource routes; no fabricated Case. |
| Lost input acknowledgment could become duplicate input after reload | Durable Run input receipt collection maps to retained message IDs; uncertain work is reconciled rather than resubmitted. |
| Approver discovery could require surrounding conversation access | Project attention has per-item authorization and generic approver-only entries; exact action detail remains independently authorized. |
| Independent approver could not retrieve required review artifacts | Action-bound download checks exact proposal/preview digests, current eligibility, artifact membership and source lineage; no ambient artifact grant. |
| Standalone artifact metadata required case identity | Nullable case association for evidence/hypothesis/artifact details plus stored Run/source ownership checks; related-case variant retains case identity. |
| UI could confuse accepted work, effect success, cleanup and verification | Explicit states, separate objective/input controls, exact review and lifecycle rules. |
| Frontend defaults could silently replace fixed AI decisions | D-59 expanded for UI primitives; OpenAI Agents SDK, model gateway and Temporal retained. |
| Experience proof had no complete owner/gate | UI-01–UI-12, Q-WEB-UI, I-15 and W-06 exit; earlier API/data prerequisites and final W-08 gate retained. |

## Whole-package alignment

Ownership and fixed architecture were checked through component/interaction,
decision, API/schema, protocol/data, IAM, acceptance/compatibility, packaging,
readiness and delivery catalogs. Surrounding platform, distributed execution,
channels, qualification, executive overview and evidence index link the same
experience contract. Knowledge, memory, provider/runtime, deployment, resource,
support and Git/publication owners remain intact. Historical source-coverage
records and prior reports remain provenance, not alternate current contracts.

New runtime specifications stay `not-run`; every delivery package stays
`not-started`. Packaging compatibility fixture digests/check lists are synthetic
catalog bindings with `deployment_required` results, not release evidence.
No cloud, credential, IAM deployment, application implementation, commit or
external publication occurred. No legacy compatibility path was introduced.

## Review and validation

Alignment includes a nested report-only correctness review, changed-scope
security review, Markdown/Python/JavaScript checks, full offline contract
validation and synthetic browser inspection. Results are recorded in the
[validation amendment](../../Agent-Execution-Platform-Design-Validation.md#web-ui-alignment--edition-135).
Checks cover document/schema wiring; they do not implement authentication,
authorization, input application, effects or recovery.

Final results: 27,996 contract checks; Markdown/Ruff/JavaScript checks; 49 new
visual-study assertions and 198 existing-preview assertions passed. Desktop,
mobile and four-page print layouts were inspected. All runtime acceptance
statuses remain unchanged. The final bounded review found no further material
issue after correcting the approval download's exact schema field.

## Remaining qualification

Exact package/toolchain/browser pins, provider/runtime compatibility, approved
concurrent browser envelope, user comprehension, dark theme and complete WCAG
conformance require real implementation evidence. New API routes and migrations
must be implemented and tested with independent state/effect oracles. Lab
performance targets are assumptions until I-15 is frozen and measured. Existing
runtime/resource/build/provider blockers remain separately recorded; a complete
UI specification does not close them.
