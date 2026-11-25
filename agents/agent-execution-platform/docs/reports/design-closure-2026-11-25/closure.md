# Design closure report — 25 November 2026

The seven previously incomplete dependent capabilities now have selected designs,
typed interfaces, authority/data ownership, failure behavior and exact acceptance
plans. This closes their design gaps; it does not claim executed qualification.
All 46 feature designs are ready, all delivery remains not-started and all 605
acceptance cases remain not-run. The source package and frozen Edition 1.41
extraction are preserved unchanged.

## Dependent capability closure

| Former gate | Selected resolution | Active contract |
| --- | --- | --- |
| GAP-001 workspace/environment | Complete manifests, membership/lifecycle/export, environment/checkpoint/restore and ordered adoption | [Workspace lifecycle](../../contracts/behavior/workspace-lifecycle-and-schedules.md) |
| GAP-002 schedules/email | Immutable admission templates and nominal-slot ledger; SMTP wizard and governed email effects | [Schedules](../../contracts/behavior/workspace-lifecycle-and-schedules.md), [SMTP](../../contracts/behavior/smtp-email.md) |
| GAP-003 native builds | Separate sandbox-local root/capability profile with no host privilege or fallback | [Execution profiles](../../contracts/behavior/portable-execution-profiles.md) |
| GAP-004 publication | Server immutability/atomic conflict, verified digest/signatures and explicit visibility | [Portable platform](../../contracts/behavior/provider-neutral-platform.md) |
| GAP-005 observability | OSS/BYO baseline; optional Nebius managed-first with eight qualification areas | [Portable platform](../../contracts/behavior/provider-neutral-platform.md) |
| GAP-006 native models/scorer | Purpose defaults, public SDK adapters, existing paid-model ledger and typed scoring/evaluation | [Model profiles](../../contracts/behavior/model-and-evaluation-profiles.md) |
| GAP-007 containment/storage | Exact runtime/storage/geometry/fencing and independent termination | [Execution profiles](../../contracts/behavior/portable-execution-profiles.md) |

## Whole-package corrections

The review also corrected OAuth credential-generation CAS, UI/API/event release
identity, truthful context timing and shared retrieval limits, the complete five
knowledge tools, self-hosted provider metadata, OIDC/provider-account onboarding,
and mandatory Nebius defaults. Independent review caught and corrected steering
permission, automation server-state input, paid-model admission duplication,
receipt authorization, lifecycle states, storage quantity bounds and reserve-
before-Pod creation. Existing acceptance IDs and package ownership are retained;
50 new acceptance cases cover these changes.

## Qualification inputs that remain intentionally unexecuted

Exact release/transitive artifact pins and license obligations, deployed identity
and provider scopes, storage geometry/fencing, runtime syscall/capability behavior,
native model wire/evaluation quality, SMTP acceptance ambiguity, registry races,
retention/support and measured capacity/RPO/RTO/SLOs must be frozen and tested by
their implementation owners. Expert numerical evaluation thresholds and customer
infrastructure values are operator inputs with typed policy and explicit gates.
They are not invented evidence. Optional failed profiles remain unavailable;
the portable baseline does not require their provider.

Executable source validators and visual/archive artifacts excluded during the
original extraction remain historical coverage exclusions, not missing normative
interfaces. Their original files are untouched. The project-owned validator now covers
the active JSON/Markdown package and explicit fixture inventory; runtime and browser behavior are not
claimed. No application code, chart deployment, email, commit, push
or external publication was performed.

## Follow-up alignment findings

The earlier scoped `$align` pass found gaps beyond shape validity and repaired
them in place without changing the canonical pair. The later whole-package pass
below also corrects canonical catalog counts and current-plan links.

| Finding | Correction | Proof boundary |
| --- | --- | --- |
| ALIGN-01 | Workspace checkpoints select an explicit Run and exact execution binding; the server fences that Run graph only | Required fields plus a two-Run semantic acceptance plan |
| ALIGN-02 | Workers submit bounded clock candidates through the API-owned occurrence admission route | Route/caller/schema checks; duplicate/stale/revoked admission plan |
| ALIGN-03 | Standing SMTP consent is subordinate to WorkAuthorization; automations bind exact grants; notification preparation and effect reservation retain separate owners; proposal/receipt manifests are registered | Typed positive/negative fixtures, operation closure and independent scoped review; live SMTP not-run |
| ALIGN-04 | Image builds select native builder profiles; ordinary chart/release packaging selects non-root sandbox profiles | Matching profile examples and wrong-registry acceptance plan |
| ALIGN-05 | Run snapshots freeze subordinate scorer configuration/adapter/rubric/evaluation pins and bind them to the existing paid request path | Frozen-binding fixtures and cross-Run/replaced-pin acceptance plan |
| ALIGN-06 | Resolved model admission preserves discriminated provider metadata and qualified no-credential profiles | Self-hosted positive fixture and obsolete cloud-field negative |
| ALIGN-07 | Active prose no longer calls materialized interfaces pending or claims absent validators are delivered; Nebius/native-builder qualifications are correctly scoped | Current-text and cross-contract checks |

All eight focused structural checks fail against the pre-alignment candidate and
pass against the current package. Twenty-three added schema fixtures and two HTTP
fixtures pass; eight added semantic plans remain not-run. Existing acceptance IDs
and first package ownership are preserved. No application code or runtime proof
was added.

## Complete design-document alignment

The subsequent whole-package `$align` reconciles the following owners and direct
consumers. The selected architecture and W-01–W-08 dependency graph are retained.

| Area | Aligned outcome |
| --- | --- |
| Storage and runtime topology | Core databases excluded from task hosts; RBD geometry/fencing owns recovery. C-21 remains a dedicated Run/task Pod on core nodes. Capacity examples do not become portable requirements. |
| Optional provider gates | WI-01/WI-05 generic authority/containment remain baseline; Nebius-positive cases and Entra-specific trials require their selected profiles. Disabled profiles are excluded with evidence, never marked passed. |
| Automation | Six consistent states; finite start/end window; selected numeric calendar grammar and normalization; no early future-slot admission; immutable UTC accounting period, action limits and older unresolved holds across rollover/revision. |
| Model resolution | Invocation → agent → project purpose → eligible non-root parent when earlier tiers are absent. Invalid selections fail, and independent reviewer/verifier bindings remain required. |
| Workspace adoption | Explicit same-Run adoption is materialized separately from text-only steering, with old-writer fencing/quiescence and unchanged snapshots/budgets. |
| Email | Qualified SMTP is the selected baseline; Gmail/Graph APIs are not prerequisites. Final-reply ambiguity remains unknown and does not trigger resend. |
| Lifecycle vocabulary | Workspace deletion is `deleting` everywhere; no legacy alias. |
| Workload identity | Generic `workload_identity_bindings` plus qualified adapter/schema registry replaces stale Nebius-only field guidance. |
| Federation | Multiple approved OIDC connections, one active revision per connection; D-118 and IAM-09 agree with D-130. |
| Canonical handoff | 60 permission keys and 18 roles; all 47 implementation guidance links use the current plan. No new built-in role grant is implied. |
| Evidence and navigation | Excluded previews/validators are historical; three missing system-design TOC entries restored; corrected official Rook evidence locator. |

Thirteen focused structural checks fail against the frozen pre-alignment package
and pass against the corrected contracts. Forty additional schema fixtures pass;
eleven additional semantic plans remain **not-run**. Independent read-only review
caught and verified correction of the C-21 placement wording and the early-trigger
admission gap. No concrete blocker remains in the reviewed design changes.

This is implementation-entry readiness. Start W-01 with its required frozen
inputs; actual application behavior, infrastructure, provider feasibility and
production activation still require the existing qualification gates. No runtime
result is inferred from this alignment.

## Sign-off plan implementation

The project-owned [design validator](../../../tools/design-validation/README.md)
replaces the private audit harness. Its locked Python environment, confined
snapshot and explicit fixture registry make the checks reproducible from a clean
checkout. No historical exceptions are suppressed. Predicate ports now use the
current support path, native protocol vocabulary, generic workload bindings and
machine IAM surfaces; excluded HTML and live provider behavior remain outside
static proof. The source package and extraction remain unchanged.

The nine original finding groups are closed at design level and retain their
implementation gates. The machine [coverage matrix](coverage.json) records each
acceptance case's first delivery package and each gate's authoritative owner.

| Finding group | Selected contract | Acceptance / qualification |
| --- | --- | --- |
| Storage and runtime topology | [portable-execution-profiles.md](../../contracts/behavior/portable-execution-profiles.md) | P-12, NBUILD-01; Q-NBUILD, Q-RESOURCE-SAFETY |
| Optional provider applicability | [provider-neutral-platform.md](../../contracts/behavior/provider-neutral-platform.md) | WI-01, WI-02, PORTABLE-01; Q-PORTABLE, Q-WORKLOAD-IDENTITY |
| Bounded automation | [workspace-lifecycle-and-schedules.md](../../contracts/behavior/workspace-lifecycle-and-schedules.md) | AUTO-01, AUTO-02, AUTO-03, AUTO-04, AUTO-05, AUTO-06; Q-AUTO |
| Purpose and parent model precedence | [model-and-evaluation-profiles.md](../../contracts/behavior/model-and-evaluation-profiles.md) | AIQ-01; Q-AIQ |
| Same-Run workspace adoption | [workspace-lifecycle-and-schedules.md](../../contracts/behavior/workspace-lifecycle-and-schedules.md) | WSL-06; Q-WSL |
| Qualified SMTP baseline | [smtp-email.md](../../contracts/behavior/smtp-email.md) | SMTP-01, SMTP-02, SMTP-03, SMTP-04, SMTP-05, SMTP-06, SMTP-07, SMTP-08, SMTP-09, SMTP-10; Q-SMTP |
| Workspace deleting lifecycle | [workspace-lifecycle-and-schedules.md](../../contracts/behavior/workspace-lifecycle-and-schedules.md) | WSL-04; Q-WSL |
| Generic workload identity | [nebius-workload-identity.md](../../contracts/behavior/nebius-workload-identity.md) | WI-01, WI-05; Q-WORKLOAD-IDENTITY |
| OIDC connection cardinality | [human-access-and-federation.md](../../contracts/behavior/human-access-and-federation.md) | IAM-09, OIDC-01, OIDC-02, OIDC-03, OIDC-04, OIDC-05; Q-HUMAN-ACCESS |

All 23 qualification inputs and 42 gates were reconciled. I-05 now qualifies the
materialized native Messages interface, I-13 permits only approved sandbox-local
build privileges, and I-18 selects SMTP. Additional gate links cover portable
profiles, native builds, automation, workspace lifecycle, model quality and
conditional Nebius observability. Gate owners resolve to registered components.
Every input remains **not-qualified**; every runtime gate remains **not-run**.

The validator also found and corrected stale workload-identity connection,
observability scope and package-ownership fixtures. These are synthetic checks,
not implementation or provider trials. The existing CI contract job now runs the
locked offline validator, its negative tests and lint, while preserving exact
checkout identity and post-merge evidence routing. CI wiring is locally checked;
no hosted CI run or publication has been performed in this task.
