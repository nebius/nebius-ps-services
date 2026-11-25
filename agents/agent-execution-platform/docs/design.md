<!-- markdownlint-disable MD001 MD024 -->
<!-- markdownlint-disable-next-line MD013 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Agent Execution Platform design

Edition **1.41**, active design revision **2026-11-25**. The target contained no application files at intake. These records specify intended behavior; `ready` means design-ready within its declared boundaries, never implemented or qualified. Follow the [implementation plan](implementation-plan.md), [current contract ownership](contracts/README.md) and [design closure](reports/design-closure-2026-11-25/closure.md).

## Architecture overview

A React/TypeScript/Vite client and thin FastAPI/Pydantic API use explicit tenant/project scope. PostgreSQL owns durable commands, identity, budgets and receipts; Temporal owns deterministic business orchestration. A controller admits dedicated trusted SDK runtime Pods and separate credential-free execution Pods. Model, integration and effect gateways enforce current authority. Knowledge and Memory have independent writable owners; Redis is disposable acceleration.

```mermaid
flowchart LR
  UI[Web and channels] --> API[Scoped API and durable commands]
  API --> DB[(Domain PostgreSQL)]
  DB --> WF[Temporal workers]
  WF --> CTRL[Controller and admission]
  CTRL --> RUN[Dedicated trusted agent runtime]
  RUN --> GW[Model and tool gateways]
  RUN --> EXEC[Isolated execution Pod]
  GW --> EFFECT[Authorized effects and receipts]
  RUN --> KM[Knowledge and Memory owners]
```

## Current contract and scope

The active contracts under `docs/contracts/` govern implementation. The Edition1.41 extraction is immutable historical provenance. Product design is selected, including the previously incomplete dependent interfaces; all runtime/production qualification remains not-run and all delivery remains not-started. The portable OSS baseline and optional provider profiles are defined in [provider-neutral platform](contracts/behavior/provider-neutral-platform.md).

## Design validation and sign-off

The isolated Python 3.12 tool under `tools/design-validation/` owns deterministic
static checks, fixture classification and synthetic contract predicates. Its
locked environment and local-only schema registry operate on one byte snapshot;
reports bind input, validator, registry and lock digests and installed versions.
The CLI accepts `--project-root` and optional `--json-output`; default checks do
not write documents or statuses. Exit 0 means static success, 1 a validation
failure, and 2 invalid invocation or unreadable inputs. Existing project CI runs
the same command while preserving exact checkout identity and evidence handling.

The sign-off record traces all original findings and 23 qualification inputs to
current owners, acceptance and gates. Design-ready and runtime-qualified remain
separate: all application features and W-01–W-08 stay not-started until their own
implementation and independent verification. The validator is supporting tooling,
not an application runtime or a new authority owner.

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-001: Administrator capabilities and connections

#### Requirements Covered

- REQ-001: Administrators can register, test and activate exact connection revisions with separate configuration, credential and lifecycle permissions.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/administration-and-connections.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Administrators can register, test and activate exact connection revisions with separate configuration, credential and lifecycle permissions. A failed replacement preserves its predecessor; stale enablement cannot override a later disable.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for administration-and-connections; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, integrations, credential custody. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-001: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[SMTP configuration and effects](contracts/behavior/smtp-email.md); [Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply SMTP-01–SMTP-10, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-001 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-002 reqs=REQ-002 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-002: Agent execution and skills

#### Requirements Covered

- REQ-002: Run bounded SDK agents in dedicated trusted runtimes, with application-owned admission, context, delegation, budgets and independent review and verification.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-execution-and-skills.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Run bounded SDK agents in dedicated trusted runtimes, with application-owned admission, context, delegation, budgets and independent review and verification. No shared unrelated-Run runtime, ambient authority, nested unadmitted dispatch or success inferred from SDK output.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for agent-execution-and-skills; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, controller, task gateway. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-002: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md); [Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply AIQ-01–AIQ-06, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-002 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-003 reqs=REQ-003 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-003: Agent feature and context-engineering roadmap

#### Requirements Covered

- REQ-003: Implement selected agent capabilities in their recorded order and retain every AF-01–AF-45 disposition and qualification condition.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-feature-roadmap.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Implement selected agent capabilities in their recorded order and retain every AF-01–AF-45 disposition and qualification condition. Deferred summaries, compaction and extra modalities remain disabled; rejected SDK memory and hosted-tool authority remain absent.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for agent-feature-roadmap; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, context compiler, evaluation. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-003: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-003 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-004 reqs=REQ-004 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-004: Agent resource management and self-monitoring

#### Requirements Covered

- REQ-004: Enforce finite CPU, RAM, storage, PID, time, output and queue budgets from trusted observations, including cleanup and recovery reserves.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-resource-management.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Enforce finite CPU, RAM, storage, PID, time, output and queue budgets from trusted observations, including cleanup and recovery reserves. Unknown observation or uncontrolled writers cannot free reservations; warning alone does not stop compliant work.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for agent-resource-management; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: controller, resource ledger, node observer. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-004: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-004 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-005 reqs=REQ-005 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-005: Built-in specialist agents and independent model bindings

#### Requirements Covered

- REQ-005: Offer bounded specialists with independently selected model bindings and typed assessments; mandatory reviewer and verifier duties remain independent.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/builtin-specialist-agents.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Offer bounded specialists with independently selected model bindings and typed assessments; mandatory reviewer and verifier duties remain independent. Optional helper settings and Judge cannot remove mandatory independent verification or grant recursive delegation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for builtin-specialist-agents; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, specialist registry, quality evaluation. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-005: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-005 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-006 reqs=REQ-006 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-006: Cache and Redis

#### Requirements Covered

- REQ-006: Use Redis only for disposable cache and hints with fresh owner authorization, scoped versioned keys, finite validity and bounded bypass.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cache-and-redis.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use Redis only for disposable cache and hints with fresh owner authorization, scoped versioned keys, finite validity and bounded bypass. Cache entries never own approval, effect, task or budget truth; enablement requires measured benefit.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for cache-and-redis; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: cache adapters, Redis, request budgets. First package: W-07. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-006: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-07 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-006 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-007 reqs=REQ-007 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-007: Capability registration and configuration

#### Requirements Covered

- REQ-007: Compile a signed immutable capability and role dependency closure; activate exact reviewed bytes with immediate revocation fences.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/capability-registration-and-configuration.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Compile a signed immutable capability and role dependency closure; activate exact reviewed bytes with immediate revocation fences. Installation success, metadata or dependency expansion cannot grant execution rights or erase a later denial.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for capability-registration-and-configuration; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: catalog compiler, api, configuration controller. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-007: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md); [Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply WSL-01–WSL-08, AUTO-01–AUTO-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-007 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-008 reqs=REQ-008 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-008: Channels and public API

#### Requirements Covered

- REQ-008: Expose strict scoped APIs and thin channels with durable actor-bound idempotency, authoritative receipts and replayable authorized SSE.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/channels-and-public-api.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Expose strict scoped APIs and thin channels with durable actor-bound idempotency, authoritative receipts and replayable authorized SSE. Admission is not completion; retries retain intent identity and stale browser state cannot overwrite current authority.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for channels-and-public-api; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, public/private listeners, channel adapters. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-008: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-008 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-009 reqs=REQ-009 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-009: Cloud workspaces, sustained work and automations

#### Requirements Covered

- REQ-009: Support persistent private workspaces, bounded uploads, reviewed specifications and finite background authority through explicit durable transitions.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Support persistent private workspaces, bounded uploads, reviewed specifications and finite background authority through explicit durable transitions. Creating an agent starts no work; accepted input heads cannot be overwritten by a sandbox or changed implicitly on resume.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for cloud-workspaces-and-automation; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workspace service, api, specification owner. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-009: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-009 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-010 reqs=REQ-010 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-010: Distributed agent Runs

#### Requirements Covered

- REQ-010: Admit finite project-scoped task graphs with disjoint budgets, private repository writers, fenced integration and reserved recovery capacity.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/distributed-agent-runs.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Admit finite project-scoped task graphs with disjoint budgets, private repository writers, fenced integration and reserved recovery capacity. 10,000 active agents is a qualification target, not capacity evidence; unknown tasks retain accounting and authority never refills on reopen.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for distributed-agent-runs; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: controller, scheduler, repository integrator. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-010: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-010 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-011 reqs=REQ-011 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-011: Corporate SSO administrator guide

#### Requirements Covered

- REQ-011: Reserve a tenant connection callback, register and verify a qualified OIDC client, test the exact candidate and activate by compare-and-set.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/federation-onboarding.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Reserve a tenant connection callback, register and verify a qualified OIDC client, test the exact candidate and activate by compare-and-set. Provider identity cannot change after activation through disable/restore; callback selection cannot default or alias another tenant.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for federation-onboarding; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, federation administration. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-011: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-011 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-012 reqs=REQ-012 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-012: Git repositories, builds, and artifact publication

#### Requirements Covered

- REQ-012: Bind repository access, isolated build inputs, verified output and remote publication to exact immutable identities and separately authorized effects.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Bind repository access, isolated build inputs, verified output and remote publication to exact immutable identities and separately authorized effects. Builders receive no publication credential; absent preflight plus unconditional push is not conflict protection; unknown publication is reconciled.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for git-repositories-and-artifact-registries; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: repository service, build controller, effects. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-012: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-012 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-013 reqs=REQ-013 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-013: Hosted extensions

#### Requirements Covered

- REQ-013: Install qualified MCP, skills, hooks and bundles through bounded quarantine and immutable closure; combine mandatory tenant controls with narrowing project selections.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/hosted-extensions.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Install qualified MCP, skills, hooks and bundles through bounded quarantine and immutable closure; combine mandatory tenant controls with narrowing project selections. Install permission is not execution authority; unqualified protocol features, coordinator package installs and silent downgrades are forbidden.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for hosted-extensions; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: extension registry, api, isolated execution. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-013: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-013 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-014 reqs=REQ-014 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-014: Human access and federation

#### Requirements Covered

- REQ-014: Authenticate humans with explicit tenant/project scope, current identity leases and separate recent-auth proof; preserve local recovery and explicit work reauthorization.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/human-access-and-federation.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Authenticate humans with explicit tenant/project scope, current identity leases and separate recent-auth proof; preserve local recovery and explicit work reauthorization. Login does not resume work; email similarity cannot link identities; restored state cannot erase current revocation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for human-access-and-federation; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, identity service, recovery. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-014: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-014 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-015 reqs=REQ-015 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-015: Identity and access management

#### Requirements Covered

- REQ-015: Enforce the current 60-permission, 18-role catalog with explicit scoped assignments, typed-diff authorization and concurrent last-administrator protection.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/identity-and-access-management.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Enforce the current 60-permission, 18-role catalog with explicit scoped assignments, typed-diff authorization and concurrent last-administrator protection. No role implies credential-read permission or bypasses source rights; project grants are not positively inherited.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for identity-and-access-management; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, policy evaluator, PostgreSQL RLS. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-015: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-015 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-016 reqs=REQ-016 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-016: Information boundaries and handling

#### Requirements Covered

- REQ-016: Enforce five custody boundaries and one owner per setting across public product, private configuration, protected runtime stores, databases and public artifacts.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/information-boundaries.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Enforce five custody boundaries and one owner per setting across public product, private configuration, protected runtime stores, databases and public artifacts. Public source and artifacts contain no private binding, secret, customer material or private registry identity.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for information-boundaries; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: release boundary checker, storage custody. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-016: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-016 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-017 reqs=REQ-017 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-017: Whole-system installation and upgrade contract

#### Requirements Covered

- REQ-017: Compile and verify deterministic pinned deployment plans with explicit ownership, domain migrations and exact-candidate activation.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/installation-and-upgrades.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Compile and verify deterministic pinned deployment plans with explicit ownership, domain migrations and exact-candidate activation. No resource takeover, mixed authority or blanket rollback; an installer stage cannot claim product acceptance.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for installation-and-upgrades; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: configuration compiler, installer, Helm ownership. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-017: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-017 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-018 reqs=REQ-018 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-018: Integrations and credentials

#### Requirements Covered

- REQ-018: Authenticate independent caller-to-gateway and gateway-to-provider hops; use immutable write-only secret versions, scoped credentials and explicit renewal and revocation.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/integrations-and-credentials.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Authenticate independent caller-to-gateway and gateway-to-provider hops; use immutable write-only secret versions, scoped credentials and explicit renewal and revocation. No token passthrough across audiences, silent protocol/credential fallback, blind uncertain refresh or cross-project credential custody.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for integrations-and-credentials; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: integration gateway, secret staging, effects. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-018: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-018 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-019 reqs=REQ-019 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-019: Knowledge retrieval and memory

#### Requirements Covered

- REQ-019: Provide authorized Knowledge retrieval through PostgreSQL full-text, pgvector and a typed temporal SQL graph with complete transitive provenance and bounded work.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/knowledge-retrieval-and-memory.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Provide authorized Knowledge retrieval through PostgreSQL full-text, pgvector and a typed temporal SQL graph with complete transitive provenance and bounded work. Every intermediate and uncited producing input is authorized; missing is not deleted; Graphiti and a separate graph engine remain deferred.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for knowledge-retrieval-and-memory; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: knowledge service, retrieval, SQL graph. First package: W-03. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-019: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-03 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-019 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-020 reqs=REQ-020 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-020: Model provider administration

#### Requirements Covered

- REQ-020: Manage model connections separately from MCP; resolve trusted-purpose model bindings within project grants and pin provider/model/settings per Run.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/model-provider-administration.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Manage model connections separately from MCP; resolve trusted-purpose model bindings within project grants and pin provider/model/settings per Run. Invalid explicit selection fails; no ambient credentials, provider/model fallback or changed resume pins.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for model-provider-administration; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model gateway, api, model catalog. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-020: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-020 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-021 reqs=REQ-021 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-021: Nebius workload identity and authorization

#### Requirements Covered

- REQ-021: Use eligible inbound federation and exact workload identities for IAM APIs, with independent resource permits and renewal through projected tokens.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/nebius-workload-identity.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use eligible inbound federation and exact workload identities for IAM APIs, with independent resource permits and renewal through projected tokens. No CLI/private-key/ambient fallback; outbound WIF is not inbound bootstrap; C-33 receives no cloud identity.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for nebius-workload-identity; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workload identity adapter, platform bindings. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-021: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-021 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-022 reqs=REQ-022 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-022: Nebius observability deployment and investigation

#### Requirements Covered

- REQ-022: Keep managed metric, log and trace storage and external Grafana as separately authenticated, constrained datasets with task-scoped query authority.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-nebius.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Keep managed metric, log and trace storage and external Grafana as separately authenticated, constrained datasets with task-scoped query authority. Provider metrics and custom metrics are not one dataset; missing, denied, empty and partial responses remain distinct.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for observability-nebius; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: observability adapter, Grafana connection. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-022: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-022 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-023 reqs=REQ-023 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-023: Observability runbooks

#### Requirements Covered

- REQ-023: Give each alert and degraded state an owner, evidence path, bounded diagnostic procedure and independently verified recovery condition.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-runbooks.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Give each alert and degraded state an owner, evidence path, bounded diagnostic procedure and independently verified recovery condition. Dashboard presence and process health do not prove user outcomes; diagnostic actions cannot silently mutate criterion-relevant state.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for observability-runbooks; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: operations runbooks, monitoring owners. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-023: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md); [Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05, NOBS-01–NOBS-03 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-023 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-024 reqs=REQ-024 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-024: Observability

#### Requirements Covered

- REQ-024: Emit bounded sanitized OpenTelemetry with one collection owner, distinct signal transports and independent destination queues.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Emit bounded sanitized OpenTelemetry with one collection owner, distinct signal transports and independent destination queues. Telemetry cannot own business success, audit or containment; secrets and high-cardinality customer content are excluded.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for observability; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: instrumentation, collectors, signal compiler. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-024: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-024 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-025 reqs=REQ-025 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-025: Operations ha and recovery

#### Requirements Covered

- REQ-025: Recover durable owners using fencing, retained Temporal builds, coordinated restore barriers and independently reconciled effects and denial journals.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/operations-ha-and-recovery.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Recover durable owners using fencing, retained Temporal builds, coordinated restore barriers and independently reconciled effects and denial journals. Database rollback does not restore old authority; unknown external effects and writers cannot be replayed or declared clean.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for operations-ha-and-recovery; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workflow workers, recovery controller, data owners. First package: W-08. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-025: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-08 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-025 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-026 reqs=REQ-026 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-026: Packaging configuration and deployment

#### Requirements Covered

- REQ-026: Build a signed immutable artifact closure, exact runtime profiles and ownership-aware chart families with separate trusted runtime and credential-free execution Pods.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/packaging-configuration-and-deployment.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Build a signed immutable artifact closure, exact runtime profiles and ownership-aware chart families with separate trusted runtime and credential-free execution Pods. No mutable tag authority, shared unrelated-Run coordinator or duplicate installer ownership; deployment bindings are external inputs.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for packaging-configuration-and-deployment; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: release builder, compiler, charts. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-026: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-026 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-027 reqs=REQ-027 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-027: Agent Execution Platform

#### Requirements Covered

- REQ-027: Provide case-free Agent Execution and an optional first-party AI Support Agent over shared tenants, projects, models, tools and durable Runs.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/platform-and-agents.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Provide case-free Agent Execution and an optional first-party AI Support Agent over shared tenants, projects, models, tools and durable Runs. General execution requires no support ticket or support bundle; saving agent configuration starts no workspace or Run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for platform-and-agents; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, agent registry, runtime controller. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-027: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-027 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-028 reqs=REQ-028 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-028: Prompt-prefix caching and model-selection controls

#### Requirements Covered

- REQ-028: Expose provider/model-specific authorized cache controls and immutable per-binding settings with disjoint uncached/read/write/output accounting.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/prompt-prefix-caching.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Expose provider/model-specific authorized cache controls and immutable per-binding settings with disjoint uncached/read/write/output accounting. A cache hit never weakens authorization or context budgets; misses cannot cause paid retries; TTL is not a deletion guarantee.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for prompt-prefix-caching; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model request compiler, usage ledger, UI. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-028: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-028 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-029 reqs=REQ-029 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-029: Governed public-web research

#### Requirements Covered

- REQ-029: Use local evidence, missing internal context and qualified public retrieval through bounded disclosure and spend controls, verifying decisive generated claims in originals.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/public-web-research.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use local evidence, missing internal context and qualified public retrieval through bounded disclosure and spend controls, verifying decisive generated claims in originals. No private content in public requests, invented polling/cancellation, duplicate uncertain Research job or alternate credential route.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for public-web-research; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: research gateway, egress admission, effects. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-029: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-029 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-030 reqs=REQ-030 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-030: Qualification and delivery

#### Requirements Covered

- REQ-030: Deliver W-01 through W-08 with exact first-owner coverage, scoped completion checks and full inherited acceptance; separate 8A candidate from 8B production.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/qualification-and-delivery.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Deliver W-01 through W-08 with exact first-owner coverage, scoped completion checks and full inherited acceptance; separate 8A candidate from 8B production. Static checks, a scoped slice, fixtures or historical success cannot certify runtime acceptance or production readiness.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for qualification-and-delivery; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: delivery verification, release owner. First package: W-08. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-030: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-08 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-030 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-031 reqs=REQ-031 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-031: OpenAI Agents SDK integration

#### Requirements Covered

- REQ-031: Use the fixed public Model and sandbox adapter seams while the application owns request preparation, execution identities, deadlines and receipt reconciliation.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/sdk-runtime-integration.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use the fixed public Model and sandbox adapter seams while the application owns request preparation, execution identities, deadlines and receipt reconciliation. SDK state is not authority; no PTY, detached execution, arbitrary coordinator shell or unqualified fallback.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for sdk-runtime-integration; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner adapter, model gateway, sandbox gateway. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-031: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-031 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-032 reqs=REQ-032 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-032: Security and governance

#### Requirements Covered

- REQ-032: Apply exact reviewed proposals, current policy and audience-clean evidence at every trust and effect boundary, with independent verification.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/security-and-governance.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Apply exact reviewed proposals, current policy and audience-clean evidence at every trust and effect boundary, with independent verification. Untrusted source text, model judgment and approval for another revision cannot grant authority or disclose restricted data.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for security-and-governance; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: policy, effects, verification, custody. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-032: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-032 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-033 reqs=REQ-033 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-033: Task permissions and sandboxing

#### Requirements Covered

- REQ-033: Assess target access as sufficient, missing, excessive or unknown; separate task, temporary-access and evidence approvals; prove independent cleanup dimensions.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/task-permissions-and-sandboxing.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Assess target access as sufficient, missing, excessive or unknown; separate task, temporary-access and evidence approvals; prove independent cleanup dimensions. Control-plane bootstrap grants no target access; namespaces or workspace paths alone do not prove confinement or grant removal.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for task-permissions-and-sandboxing; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: permission evaluator, sandbox controller, effects. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-033: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-033 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-034 reqs=REQ-034 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-034: Tenants, projects and execution isolation

#### Requirements Covered

- REQ-034: Use explicit immutable tenant/project ownership, composite keys, non-owner RLS and atomic project bootstrap with independent cloud identity.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/tenancy-and-projects.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use explicit immutable tenant/project ownership, composite keys, non-owner RLS and atomic project bootstrap with independent cloud identity. No default project, cross-project content sharing or retry that reinstates removed grants; model connection exceptions stay explicit.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for tenancy-and-projects; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, domain databases, authorization. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-034: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-034 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-035 reqs=REQ-035 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-035: Troubleshooting method, routing and specialist roles

#### Requirements Covered

- REQ-035: Run workload-aware, evidence-driven diagnosis with discriminating hypotheses, bounded experiments, qualified specialist routing and independent resolution verification.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/troubleshooting-method.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Run workload-aware, evidence-driven diagnosis with discriminating hypotheses, bounded experiments, qualified specialist routing and independent resolution verification. Mitigation is not a verified cause/fix; no-progress loops, arbitrary commands and unsupported causal conclusions cannot pass.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for troubleshooting-method; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: support workflow, diagnostic skills, evaluation. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-035: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-035 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-036 reqs=REQ-036 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-036: Web UI and agent workspace

#### Requirements Covered

- REQ-036: Provide the selected React/TypeScript/Vite workspace with explicit project scope, typed API/events, durable receipts, permission-safe actions and WCAG 2.2 AA journeys.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/web-ui.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Provide the selected React/TypeScript/Vite workspace with explicit project scope, typed API/events, durable receipts, permission-safe actions and WCAG 2.2 AA journeys. Protected content stays out of browser persistence and URL state; reconnect cannot create a new mutation identity or bypass server authority.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for web-ui; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: web, generated client, UI tests. First package: W-06. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-036: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-06 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md); [SMTP configuration and effects](contracts/behavior/smtp-email.md); [Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply CLOSURE-01–CLOSURE-04, SMTP-01–SMTP-10, WSL-01–WSL-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-036 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-037 reqs=REQ-037 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-037: Workflows and effects

#### Requirements Covered

- REQ-037: Keep immutable command streams and transactional outboxes as business authority; use deterministic Temporal workflows and idempotent short Activities.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/workflows-and-effects.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Keep immutable command streams and transactional outboxes as business authority; use deterministic Temporal workflows and idempotent short Activities. Signals are wakeups, not truth; unknown effects retain reservations and cannot be refunded, resent or marked canceled without reconciliation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for workflows-and-effects; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, workflow workers, effects gateway. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-037: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-037 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-038 reqs=REQ-038 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-038: Workspace tools, agent assignments and execution environments

#### Requirements Covered

- REQ-038: Use Purpose → Capabilities → Review, nine profiles plus Custom, independent Safeguards, explicit tool selection and recoverable principal-scoped setup.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/workspace-tools-and-sandboxes.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use Purpose → Capabilities → Review, nine profiles plus Custom, independent Safeguards, explicit tool selection and recoverable principal-scoped setup. Configuration check, tool test, agent test and Start work have different effects; optional dependency closure cannot widen selected access.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for workspace-tools-and-sandboxes; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: agent authoring, tool setup, workspace binding. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-038: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md); [Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply WSL-01–WSL-08, NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-038 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-039 reqs=REQ-039 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-039: Governed durable memory

#### Requirements Covered

- REQ-039: Publish reusable memory through the Memory owner, bounded extraction, complete input lineage and independently tracked indexes.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/knowledge-retrieval-and-memory.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Publish reusable memory through the Memory owner, bounded extraction, complete input lineage and independently tracked indexes. Memory cannot alter accepted specifications, grant authority or treat admission as verified knowledge.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for governed-memory; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: memory service, outbox/inbox, denial journals. First package: W-05. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-039: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-05 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

<!-- /FEATURE: FEAT-039 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-040 reqs=REQ-040 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-040: Wider workspace and environment interfaces

#### Requirements Covered

- REQ-040: Materialize typed environment, checkpoint, sharing, export and lifecycle interfaces coherently before dependent features.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Complete manifest-based workspace revision, sharing/lifecycle/export, immutable environment/checkpoint/restore and ordered Run adoption contracts. Preserve expected-head/membership/lifecycle/control CAS, source authority, effect reconciliation and predecessor quiescence. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for wider-workspaces; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workspace service, schemas, API, protocols. First package: W-01. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-040: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply WSL-01–WSL-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-040 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-041 reqs=REQ-041 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-041: User automation and email interfaces

#### Requirements Covered

- REQ-041: Materialize calendars, occurrences, standing authority and qualified email effects with exact DST, overlap and reconciliation behavior.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Temporal supplies clock candidates; the application owns immutable Run templates, finite work authorization and nominal-slot deduplication. SMTP Admin wizard configures verified TLS/auth/sender; email is a separate frozen MIME/envelope effect with explicit accepted/unknown outcomes and no blind resend. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for automations-email; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: automation scheduler, email adapter, effects. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-041: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md); [SMTP configuration and effects](contracts/behavior/smtp-email.md). Apply AUTO-01–AUTO-06, SMTP-01–SMTP-10 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-041 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-042 reqs=REQ-042 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-042: Restricted native build qualification

#### Requirements Covered

- REQ-042: Qualify the separate native BuildExecutionProfile and gVisor tuple with approved sandbox-local root/capabilities with isolated offline inputs, hard bounds and independent output verification.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Select the dedicated BuildExecutionProfile: native BuildKit OCI worker/native snapshotter with sandbox-local root and explicit capabilities inside attested gVisor, offline staged inputs, no host privilege/credentials/network/push and independent whole-sandbox termination. Ordinary C-33 remains non-root/drop-all/no-escalation. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for restricted-builds; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: build controller, C-33, sandbox profile. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-042: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-042 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-043 reqs=REQ-043 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-043: Conflict-safe artifact distribution

#### Requirements Covered

- REQ-043: Qualify server-enforced immutable or conditional publication and an approved public locator with anonymous digest-bound retrieval.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Select capability-qualified PublicationDestinationProfile with server immutability or atomic conditional creation, exact digest/signature and explicit public/private visibility. Optional external Harbor reference; no provider mandate, mutable version alias or local-precheck-only safety claim. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for safe-publication; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: publication adapters, release verifier. First package: W-06. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-043: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-06 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md); [Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply NBUILD-01–NBUILD-08, PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-043 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-044 reqs=REQ-044 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-044: Provider observability activation

#### Requirements Covered

- REQ-044: Establish least-privilege queries, required retention and support, bounded cost and compliant Grafana credential custody before activation.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-nebius.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use portable OSS/BYO observability baseline. Optional Nebius profile prefers managed storage only when selected and qualifies eight named areas including dataset history, least privilege, trace support, Grafana credential mediation and independent outage alerts. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for provider-observability; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: selected telemetry backends, Grafana and credential mediator; optional Nebius profile. First package: W-02. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-044: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md); [Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply NOBS-01–NOBS-03, PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-044 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-045 reqs=REQ-045 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-045: Conditional native model and scorer adapters

#### Requirements Covered

- REQ-045: Define and qualify native-provider and scorer wire contracts, purpose defaults and expert-owned quality thresholds before enabling them.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/builtin-specialist-agents.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Use explicit eight-purpose defaults and qualified SDK public Model adapters, including optional native Messages. Typed scoring flows through the existing controller model ledger/receipt with exact ID/label/probability/formula validation. Expert-owned numerical evaluation policies freeze before execution; reasoning-only capability does not require a closed scorer. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for conditional-model-adapters; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model adapters, scorer contracts, evaluation. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-045: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-045 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-046 reqs=REQ-046 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-046: Hostile execution and storage containment

#### Requirements Covered

- REQ-046: Prove the exact Kubernetes/kernel/gVisor profile, hard per-task storage quotas, metadata exclusion and independently verified quiescence.

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/task-permissions-and-sandboxing.md); [source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json); [research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md). No implemented path existed in this target at intake.

#### Design Details

Select exact ordinary sandbox/storage/termination profiles with real byte/inode geometry, no auto-expansion, CSI/controller single-writer fencing, quarantined uncertain nodes and independent pressure/termination observation. Rook/Ceph is an operator-provided OSS reference, not proof of runtime containment. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for execution-profile; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new parallel interface would fragment authority. The selected mapped reference preserves details with explicit evidence limits. Current provider/runtime alternatives and their rejection reasons are recorded in the [research register](contracts/research/design-closure-2026-11-25.md); existing deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runtime profile, node placement, storage enforcement. First package: W-04. Preserve source component/data/protocol ownership; dependent capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-046: Demonstrate that violating the negative criterion is rejected at its authoritative boundary, then observe the successful scoped transition and independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use [implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome and restored-state paths appropriate to this owner. Do not pre-satisfy a product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion evidence; distinguish design/static, implementation, runtime and production proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence dependent dispatch on failure. Recover through the owning protocol without erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered scope, every dependency gate is closed, and independent verification supports the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents, contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-046 -->

<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
