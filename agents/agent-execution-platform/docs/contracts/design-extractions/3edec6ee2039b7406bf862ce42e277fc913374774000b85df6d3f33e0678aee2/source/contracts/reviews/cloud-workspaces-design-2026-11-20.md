# Cloud workspace design and integration review

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Date: 20 November 2026 · edition 1.37. Scope: persistent user workspaces,
prompt/upload-led specifications, sustained execution, user schedules/email and
the Agent Execution / AI Support Agent distinction. Application delivery stays
**not-started** and product qualification **not-run**.

## Decision and document ownership

The [normative behavior](../behavior/cloud-workspaces-and-automation.md) owns
requirements REQ-CW-01–REQ-CW-12, domain semantics, interfaces and operational
acceptance. [Research](../research/cloud-workspaces-2026-11-20.md) owns its
source-ranked evidence and gap analysis. Existing contracts retain ownership of
Run control, containment, context/memory, identity, effects and support lifecycle.

The user's direct request supplies durable intent for both product areas,
persistent workspace inputs, prompt-led design, long work and automations.
The laptop/skills examples are workflow patterns, not requirements to copy
personal hooks or operate an unrestricted desktop. Operational numbers, private
default and the initial rollout order are explicit selected design assumptions.

This is a standalone non-Git design package with an established document layout,
not a tracked `docs/requirements.md`/`docs/design.md` pair. Reconciliation follows
the user's explicit request to integrate that layout. No Git-bound spec-owner
publication receipt is claimed and no shadow canonical pair is created. Stable
requirement/acceptance IDs and readiness/delivery separation are preserved here;
future source-package intake must map them without renumbering.

## Architecture review findings and dispositions

| Category | Finding | Resolution / remaining evidence |
| --- | --- | --- |
| Product/domain | Workspace previously meant a Run view or task sandbox. | CloudWorkspace is a separate durable aggregate; two product areas consume common services. |
| Data/concurrency | A shared writable cloud home would break isolation and independent review. | Immutable manifests, per-task copies and fenced CAS integration; CW-03/CW-14. |
| Authority | Short-lived initiating-user leases do not provide multi-day unattended execution. | Explicit WorkAuthorization and qualified current-principal refresh; activation blocked until I-17 proof. |
| Reliability | Eternal processes and schedule triggers are not recovery contracts. | Bounded tasks, durable checkpoints, preserved budgets, occurrence admission and safe successor epochs. |
| Effects/security | Email retry can duplicate mail; recipient changes can exfiltrate data. | Frozen message digest, constrained or exact approval, uncertain outcome reconciliation and current disclosure checks. |
| Context/skills | Copying local hooks would create hidden authority and mutable state owners. | Platform-owned structured continuity/spec records; signed hosted skills remain procedures. |
| Operations/cost | Always-on workspace could be interpreted as always-on compute. | Separate storage/waiting/active usage, finite quotas, visible checkpoints and qualified service targets. |
| Delivery | Existing wire schemas and UI previews do not implement the new design. | Explicit materialization and feature-gated vertical slices; preserve unrun evidence. |

The system-design checklist was applied to product intent, domain boundaries,
data ownership, APIs, reliability, security, scale/cost, observability and delivery.
No new control plane, queue, runtime engine or storage service is selected.
The fixed application/AI stack remains justified; stack selection was not reopened.
Agent-specific design classifies capabilities individually and keeps authorization,
admission and effect execution deterministic. Nebius guidance confirms storage
options only; capacity, containment compatibility and recovery are unqualified.

## Formal contract materialization boundary

The semantic design is selected; wire/schema completeness is **pending** for this
increment. Before implementing dependent endpoints, materialize in one coherent
candidate:

1. CloudWorkspace/upload/manifest/specification/environment/grant/automation/
   occurrence/email request and response definitions in domain schemas, with
   strict bounds, lifecycle transitions, revision/digest bindings and errors.
2. Exact OpenAPI operations, required RunCreate/initial RunExecutionSnapshot
   binding and immutable per-objective-revision successor bindings,
   server-derived scheduled origin, TaskLaunch resolution, ordered Run pause/resume
   controls with waiting reasons and event/reset shapes.
3. Human permission vocabulary, object capabilities, role-schema branches,
   action registration, connection/mail adapter profiles and WorkAuthorization
   semantics. Do not weaken the existing interactive lease path to enable offline work.
4. Relational constraints/lock order, data retention, immutable specification
   head, manifest commit, grant/occurrence uniqueness, budget period accounting
   and transaction/outbox receipts at existing owners.
5. Positive/negative schema and semantic fixtures, operation-to-permission
   coverage, deny-by-default admission and edition-matched UI client generation.

Do not change an old strict payload piecemeal or advertise a preview as a live
endpoint. The following implementation steps own this work; the current static
validator covers existing wires plus the new acceptance/delivery references,
not the missing runtime or schema behavior. No legacy aliases are planned.

## /plan handoff

**Objective:** deliver the selected workspace and automation journeys alongside
AI Support Agent using the existing AEP components. Preserve the 33 component
identities and W-01–W-08 order. Use the public application root already specified
by the package; its inspected directory is empty. No live service or consumer
inventory was inspected, so no destructive migration or unused-user assumption
is authorized.

**Selected option:** persistent logical workspace, immutable artifacts and
ephemeral isolated execution. Rejected as baseline: immortal per-user VMs,
chat-only storage, shared writable agent homes, duplicate scheduling and
automatic arbitrary email. A files/manual-run first milestone is a rollout
stage, not a substitute for the complete scope.

**Fixed decisions:** React/TypeScript/Vite experience; FastAPI/Pydantic API;
application PostgreSQL; Temporal workflow/schedule owner; existing object store,
OpenAI Agents SDK C-21 runtime and C-33 containment; existing model, context,
knowledge/memory and effects owners. No AI/application technology reselection.
The [behavior map](../research/cloud-workspaces-2026-11-20.md#design-principles-and-behavior-classes)
freezes deterministic code, direct calls, deterministic model workflows and
bounded agents independently. Multi-agent execution is conditional, not default.

| Step | Vertical outcome and exact ownership | Required proof before advancement |
| --- | --- | --- |
| W-01 | Materialize shared contracts/permissions/data constraints; create private workspace and bounded upload/view slice through web → api → app-db/artifact store. | CW-01–CW-05 structural prerequisites; strict schema/API and authorization-negative fixtures; no pretend implementation of later agents. |
| W-02 | Run admission pins workspace/spec/environment; accept background delegation; persist automation intent/occurrence and schedule reconciliation. Effects foundation stays shared. | CW-08–CW-10 transactional clauses, admission races and conserved budgets. Freeze I-17 before unattended dispatch; no real email claim yet. |
| W-03 | Authorized document extraction and source-linked retrieval support upload/prompt planning. | CW-04/CW-13 lineage, omissions, hostile uploads, source revocation and context tests with real owners. |
| W-04 | Execute bounded coding/research with environment readiness, checkpoints, isolated workers and independent integration. | CW-02/CW-03/CW-06/CW-07/CW-14 scoped runtime proof; freeze I-16. Existing builder/containment gates remain mandatory. |
| W-05 | Govern reusable workspace preferences/facts through existing memory owner. | CW-13 current-denial and poisoning tests; memory cannot overwrite specs/checkpoints or grants. |
| W-06 | Complete browser journeys, workspace collaboration/lifecycle/export, user automation controls and qualified email draft/review/send. | CW-01/CW-04/CW-05/CW-08–CW-12/CW-15 complete journeys; freeze I-18; real test-mailbox proof only under declared authority. |
| W-07 | Apply only useful qualified cache/scale optimizations. | Repeat CW-13/CW-15 with revocation and deletion; measure benefit without making cache authoritative. |
| W-08 | Complete sustained trial, recovery/security/load/accessibility/operations and every inherited obligation. | CW-01–CW-16 for exact release; I-19 measured targets; separate 8A candidate and 8B production qualification. |

**Likely implementation modules:** extend planned `api` domain modules for
workspaces/specifications/delegation/automations and `app-db` migrations; `workers`
for workspace/automation workflow Activities; `controller`/`sandbox` for manifest
materialization, readiness and checkpoint export; `effects` for mail adapter and
reconciliation; `web` for product switcher/workspace/specification/automation
surfaces; `knowledge`/`memory`/`lifecycle-jobs` for provenance and retention. These
are planned integration points, not paths to existing application code. Reuse
the package's scaffold/module layout when implementation begins.

**Validation:** strict schemas and OpenAPI validation; same-scope/cross-scope
authorization tests; transactional CAS/duplicate/outbox tests; deterministic
clock/DST/overlap/edit/backfill cases; actual runtime node loss/context reconstruction;
offline grant revocation and identity-outage cases; crash-after-send without resend;
reviewer independence and conflicting writes; source/derived-data deletion;
Playwright desktop/mobile/keyboard journeys; measured 72-hour run and declared
load/cost targets. Existing `python -B contracts/validate.py` and Markdown checks
validate this design package, not the application acceptance above.

**Rollout:** keep new capabilities hidden/disabled until each matched contract,
API, authorization and UI slice is qualified. Start with private workspaces and
manual draft-only work, then background work, schedules, approved sends and
finally constrained standing sends. A new capability cannot weaken current
support policy or existing Run admission.

**Rollback:** pause new automation/Run admissions, revoke/fence affected grants,
drain or reconcile active work, preserve immutable artifacts/receipts, then
return to the last qualified matched release. Schema rollback must not delete
accepted user work; forward repair/read-only operation is preferable when data
cannot be safely interpreted. Do not resume an older writer against newer
schema or silently downgrade an admitted snapshot. There is no dual legacy path.

**Documentation:** maintain README, main design, owning behaviors, acceptance,
delivery/readiness/decision catalogs and validation record. The package has no
CHANGELOG.md; future implementation repository Unreleased entries accompany
delivered behavior. Existing HTML previews are marked as earlier synthetic
studies; the new navigation/journeys require later implementation and browser QA.

## Remaining inputs and confidence

I-16 freezes storage/environment/import limits; I-17 freezes qualified offline
identity and delegation enforcement; I-18 chooses/qualifies the first mail
provider, consent/scopes, recipients and reconciliation; I-19 freezes workload,
capacity, time-zone and service targets. An accountable deployment owner supplies
these inputs. Missing provider or identity evidence disables the affected
capability without blocking independent workspace drafting. No claim of runtime
readiness or an immediately deployable package is made.

## Independent review corrections

A bounded independent review identified and rechecked three corrected design
issues: fall-back DST now selects the canonical first UTC instant independently
of deduplication (including outage/activation between folds); active Run pause
and resume now have explicit ordered controls, quiescence and waiting-reason
semantics; and specification steering creates a new immutable per-objective
binding while preserving the initial Run snapshot. CW-09, CW-06 and CW-05 carry
corresponding runtime acceptance cases. The re-review found no remaining
issue within that bounded scope; this is design evidence only.
