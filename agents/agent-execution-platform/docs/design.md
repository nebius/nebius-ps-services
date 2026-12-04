<!-- markdownlint-disable MD001 MD024 -->
<!-- markdownlint-disable-next-line MD013 -->
<!-- maintain-project-specs:design:start schema=maintain-project-specs/design-v2 -->
# Agent Execution Platform design

Edition **1.41**, active design revision **2026-11-25**. The target contained no
application files at intake. These records specify intended behavior; `ready`
means design-ready within its declared boundaries, never implemented or
qualified. Follow the [implementation plan](implementation-plan.md),
[current contract ownership](contracts/README.md) and
[design closure](reports/design-closure-2026-11-25/closure.md).

## Architecture overview

A React/TypeScript/Vite client and thin FastAPI/Pydantic API use explicit
tenant/project scope. PostgreSQL owns durable commands, identity, budgets and
receipts; Temporal owns deterministic business orchestration. A controller
admits dedicated trusted SDK runtime Pods and separate credential-free execution
Pods. Model, integration and effect gateways enforce current authority.
Knowledge and Memory have independent writable owners; Redis is disposable
acceleration.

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

The active contracts under `docs/contracts/` govern implementation. The
Edition1.41 extraction is immutable historical provenance. Product design is
selected, including the previously incomplete dependent interfaces; runtime/production qualification remains not-run. Local foundations are partially
implemented; full milestone delivery and qualification remain incomplete. The portable OSS baseline and optional provider profiles are
defined in
[provider-neutral platform](contracts/behavior/provider-neutral-platform.md).

## Design validation and sign-off

The isolated Python 3.12 tool under `tools/design-validation/` owns
deterministic
static checks, fixture classification and synthetic contract predicates. Its
locked environment and local-only schema registry operate on one byte snapshot;
reports bind input, validator, registry and lock digests and installed versions.
The CLI accepts `--project-root` and optional `--json-output`; default checks do
not write documents or statuses. Exit 0 means static success, 1 a validation
failure, and 2 invalid invocation or unreadable inputs. Existing project CI runs
the same command while preserving exact checkout identity and evidence handling.

The sign-off record traces all original findings and 23 qualification inputs to
current owners, acceptance and gates. Design-ready and runtime-qualified remain
separate: partial local implementation does not complete any whole-feature or W-01–W-08
milestone acceptance. Advance delivery only with implementation and independent
verification evidence for the exact declared scope. The validator is supporting
tooling,
not an application runtime or a new authority owner.

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-001: Administrator capabilities and connections

#### Requirements Covered

- REQ-001

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/administration-and-connections.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Administrators can register, test and activate exact connection revisions with
separate configuration, credential and lifecycle permissions. A failed
replacement preserves its predecessor; stale enablement cannot override a later
disable.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
administration-and-connections; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, integrations, credential custody. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-001: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[SMTP configuration and effects](contracts/behavior/smtp-email.md);
[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply
SMTP-01–SMTP-10, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance,
with exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-001 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-002 reqs=REQ-002 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-002: Agent execution and skills

#### Requirements Covered

- REQ-002

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-execution-and-skills.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Run bounded SDK agents in dedicated trusted runtimes, with application-owned
admission, context, delegation, budgets and independent review and verification.
No shared unrelated-Run runtime, ambient authority, nested unadmitted dispatch
or success inferred from SDK output.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
agent-execution-and-skills; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, controller, task gateway. First package: W-04. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-002: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md);
[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply
AIQ-01–AIQ-06, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance,
with exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-002 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-003 reqs=REQ-003 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-003: Agent feature and context-engineering roadmap

#### Requirements Covered

- REQ-003

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-feature-roadmap.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Implement selected agent capabilities in their recorded order and retain every
AF-01–AF-45 disposition and qualification condition. Deferred summaries,
compaction and extra modalities remain disabled; rejected SDK memory and
hosted-tool authority remain absent.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
agent-feature-roadmap; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, context compiler, evaluation. First package: W-04.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-003: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-003 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-004 reqs=REQ-004 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-004: Agent resource management and self-monitoring

#### Requirements Covered

- REQ-004

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/agent-resource-management.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Enforce finite CPU, RAM, storage, PID, time, output and queue budgets from
trusted observations, including cleanup and recovery reserves. Unknown
observation or uncontrolled writers cannot free reservations; warning alone does
not stop compliant work.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
agent-resource-management; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: controller, resource ledger, node observer. First package: W-04.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-004: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact
first owners in [implementation.json](contracts/implementation.json). Design
readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-004 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-005 reqs=REQ-005 status=ready delivery=unassessed priority=P0 version=3 -->
### FEAT-005: Built-in specialist agents and independent model bindings

#### Requirements Covered

- REQ-005

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/builtin-specialist-agents.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Offer bounded specialists with independently selected model bindings and typed
assessments; mandatory reviewer and verifier duties remain independent. Optional
helper settings and Judge cannot remove mandatory independent verification or
grant recursive delegation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
builtin-specialist-agents; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner, specialist registry, quality evaluation. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-005: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

The W-01 specialist contract foundation now has backend and frontend
working-tree implementations: packaged catalog and strict immutable binding evaluation, plus the
27-root client schema closure and result validators. This is partial foundation
work; specialist runtime execution, model selection operations, independent
quality duties and all W-04 obligations remain incomplete.

#### Verification Evidence

Initial test qualification preserved 202 obligations and 286 vectors. After
repairing the two-lock generator setup, source environment bindings and additive
installed-consumer fixture checks, the complete local specialist lane passes:
453 results over 286 unique vectors, including all backend and frontend framework
cases, inherited regressions, type/lint/format checks, isolated builds,
generator/tamper controls, installed artifacts and documentation. Original archive
and consumer assertions remain intact. Earlier failures remain evidence; the
inherited workflow cap remains retired under the
[development retry policy](development/current-status.md#development-retry-policy).
This accepts the local specialist contract foundation only. Provider behavior,
quality duties, task admission and live runtime delivery remain unqualified.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md).
Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-005 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-006 reqs=REQ-006 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-006: Cache and Redis

#### Requirements Covered

- REQ-006

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cache-and-redis.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use Redis only for disposable cache and hints with fresh owner authorization,
scoped versioned keys, finite validity and bounded bypass. Cache entries never
own approval, effect, task or budget truth; enablement requires measured
benefit.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
cache-and-redis; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: cache adapters, Redis, request budgets. First package: W-07.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-006: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-07 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-006 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-007 reqs=REQ-007 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-007: Capability registration and configuration

#### Requirements Covered

- REQ-007

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/capability-registration-and-configuration.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Compile a signed immutable capability and role dependency closure; activate
exact reviewed bytes with immediate revocation fences. Installation success,
metadata or dependency expansion cannot grant execution rights or erase a later
denial.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
capability-registration-and-configuration; use one canonical interface path and
the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: catalog compiler, api, configuration controller. First package:
W-01. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-007: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md);
[Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply
WSL-01–WSL-08, AUTO-01–AUTO-06 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-007 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-008 reqs=REQ-008 status=ready delivery=not-started priority=P0 version=3 -->
### FEAT-008: Channels and public API

#### Requirements Covered

- REQ-008

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/channels-and-public-api.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Expose strict scoped APIs and thin channels with durable actor-bound
idempotency, authoritative receipts and replayable authorized SSE. Admission is
not completion; retries retain intent identity and stale browser state cannot
overwrite current authority.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
channels-and-public-api; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, public/private listeners, channel adapters. First package:
W-02. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-008: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Contract identity clarification — 2026-11-26

Use HTTP 409 with `contract_mismatch` for the existing release/API/event/UI
identity guard. Apply this response to every operation already declaring the
header, including logout. The existing schema-validation rule remains HTTP
422 `invalid_input` for a missing or malformed required identity; a well-formed
but stale identity uses HTTP 409 `contract_mismatch`. Authentication,
authorization and required Origin/CSRF checks retain their established
precedence. Successful identity comparison supplies no authority.

The API and generated client use the same closed error vocabulary. Select
409 because the request conflicts with the current release contract; generic
`conflict` loses the required client decision. HTTP 412 would introduce a new
conditional-request status without an existing HTTP precondition contract.
See [HTTP 409](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.10)
and [HTTP 412](https://www.rfc-editor.org/rfc/rfc9110.html#section-15.5.13).

Validate the exact status/code across OpenAPI and the shared domain schema.
Runtime cases must show 422 before mutation effects for missing/malformed
identities, 409 for stale identities, successful current-identity handling,
and unchanged 401/403/404 behavior. Receipt lookup continues to require current
authorization. No compatibility header or automatic mutation retry is added.

This revision clarifies existing CLOSURE-02 behavior. Contract validation is
separate from product implementation; runtime and delivered proof of this
revision remain pending.

<!-- /FEATURE: FEAT-008 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-009 reqs=REQ-009 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-009: Cloud workspaces, sustained work and automations

#### Requirements Covered

- REQ-009

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Support persistent private workspaces, bounded uploads, reviewed specifications
and finite background authority through explicit durable transitions. Creating
an agent starts no work; accepted input heads cannot be overwritten by a sandbox
or changed implicitly on resume.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
cloud-workspaces-and-automation; use one canonical interface path and the
current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workspace service, api, specification owner. First package:
W-01. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-009: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-009 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-010 reqs=REQ-010 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-010: Distributed agent Runs

#### Requirements Covered

- REQ-010

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/distributed-agent-runs.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Admit finite project-scoped task graphs with disjoint budgets, private
repository writers, fenced integration and reserved recovery capacity. 10,000
active agents is a qualification target, not capacity evidence; unknown tasks
retain accounting and authority never refills on reopen.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
distributed-agent-runs; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: controller, scheduler, repository integrator. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-010: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-010 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-011 reqs=REQ-011 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-011: Corporate SSO administrator guide

#### Requirements Covered

- REQ-011

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/federation-onboarding.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Reserve a tenant connection callback, register and verify a qualified OIDC
client, test the exact candidate and activate by compare-and-set. Provider
identity cannot change after activation through disable/restore; callback
selection cannot default or alias another tenant.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
federation-onboarding; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, federation administration. First package: W-01. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-011: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-011 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-012 reqs=REQ-012 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-012: Git repositories, builds, and artifact publication

#### Requirements Covered

- REQ-012

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Bind repository access, isolated build inputs, verified output and remote
publication to exact immutable identities and separately authorized effects.
Builders receive no publication credential; absent preflight plus unconditional
push is not conflict protection; unknown publication is reconciled.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
git-repositories-and-artifact-registries; use one canonical interface path and
the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: repository service, build controller, effects. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-012: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-012 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-013 reqs=REQ-013 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-013: Hosted extensions

#### Requirements Covered

- REQ-013

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/hosted-extensions.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Install qualified MCP, skills, hooks and bundles through bounded quarantine and
immutable closure; combine mandatory tenant controls with narrowing project
selections. Install permission is not execution authority; unqualified protocol
features, coordinator package installs and silent downgrades are forbidden.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
hosted-extensions; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: extension registry, api, isolated execution. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-013: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-013 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-014 reqs=REQ-014 status=ready delivery=unassessed priority=P0 version=7 -->
### FEAT-014: Human access and federation

#### Requirements Covered

- REQ-014

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/human-access-and-federation.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Authenticate humans with explicit tenant/project scope, current identity leases
and separate recent-auth proof; preserve local recovery and explicit work
reauthorization. Login does not resume work; email similarity cannot link
identities; restored state cannot erase current revocation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
human-access-and-federation; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, identity service, recovery. First package: W-01. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Federation reservation implementation boundary — 2026-12-03

Implement the existing federation create/get/list/draft-revision routes under
current tenant federation authority. Supply `Settings.human_access` from the
trusted runtime configuration as the existing `HumanAccessDeploymentPolicy`.
Validate its full shape and installed permission-catalog digest, then retain a
detached immutable approved-profile index; duplicate identifiers fail startup.
Missing policy makes new admin writes unavailable; an unknown profile is invalid
input. Never infer approval from an existing connection's profile snapshot.
This input implements deployment-owned approval; it is not a public policy editor
or an authenticated configuration-import claim.

Keep one connection head owner: add a candidate pointer to the existing identity
provider row and append immutable tenant-qualified federation revisions. Preserve
active connection/profile/revision/credential-location fields during draft edits.
Migration and initial insertion capture the supplied initial revision; reads never
invent missing history. Candidate CAS and retry receipt commit together. Inert
drafts permit null client IDs, derive the callback from the trusted public origin,
retain absent credentials at generation zero and produce no provider, identity,
session, grant or activation effects. Tenant federation audit/outbox records reuse
the existing audit event schema and commit atomically without changing authority.
Project authorization journals retain their existing scope and fence semantics.

Prefer this explicit policy input over copying a connection's snapshot: copying
cannot establish current approval. A separate profile service or policy API adds
an unnecessary owner. Test missing/unknown/duplicate policy, isolated immutable
history, stale/concurrent CAS, exact retries, audit/outbox rollback and unchanged
active/authentication state through actual HTTP and independent SQL. Revisit
policy distribution only at authenticated configuration import/activation; do not
turn this local input into a substitute for that lifecycle.

#### Test-First Success Criteria

- TDD-014: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

The local OIDC-01 candidate composes connection selection, exact identity,
protected Secret resolution and freshness predicates through API/auth/domain
owners. Migration v5 appends private session metadata after unchanged v4;
sensitive callback success rotates predecessor/session/proof atomically.
Login preparation/persistence and callback consumption/predecessor/finalization
now execute complete synchronous transactions through the existing thread pool.
Provider and credential IO stays asynchronous outside database connections;
post-lock freshness checks and final rotation remain in their original transaction.
Federation reservation create/list/get/revise now uses explicit deployment-approved
profiles, immutable tenant-qualified candidate revisions, atomic CAS/replay and
federation audit/outbox records. Application migration 8 captures complete initial
snapshots and preserves the active connection. Missing policy denies new writes;
nullable-client drafts remain inert. Credential staging, connection testing,
activation and live policy reload remain pending. See the
[federation draft guide](development/federation-drafts.md).
The deployment fixture now consumes credential location metadata only. See the
[local login guide](development/oidc-login.md). Broader federation, recovery and
production obligations remain incomplete.

#### Verification Evidence

Scoped lint, formatting and independent security/concurrency review pass. An
isolated frozen candidate passes its component/profile/cache gates, 2,851 backend,
22 frontend and 66 deployment checks, plus all 33 inherited real-network cases.
The repaired new-identity cases pass; its next runtime failure is the missing
federation reservation HTTP route. Preserve that required behavior and failed
candidate; later runtime cases remain unverified. Historical producer bytes and
all 669 case mappings are retained.

Newer authentication source additionally passes 368 focused regressions and four
real HTTPS contention trials, including independently observed atomic sensitive
session rotation. These tests hold only fixture locks and observe the product
perform its transitions after release. Ordinary sessions still resolve current
grants, sensitive proofs retain exact revision/freshness binding, and logout
returns the contracted redirect. Thirteen federation HTTP/PostgreSQL cases and a 221-case combined regression pass,
including immutable history, authority, retries and unchanged active state. The
next frozen candidate includes these repairs and passes 167 connection-policy
cases. It stops in identity fixtures: 46 setup failures share one empty initial
snapshot, and one historical-upgrade case declares incomplete prior provider
metadata. Those fixture prerequisites are now repaired: all original 57 identity
cases and two new guards pass. The retained and current federation schemas are
identical; the sparse producer was invalid under its own contract. A separately
bound historical wrapper declares complete synthetic records before unchanged
retained migration/seeding; all original test assertions remain intact. The sparse
producer remains unchanged and proves atomic rejection without partial migration.
No product history is invented. A new frozen full lane includes these repairs;
earlier full runtime results qualify their older source only. Full login,
federation lifecycle and production acceptance remain pending under the
[development retry policy](development/current-status.md#development-retry-policy).

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply
CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

#### Contract identity clarification — 2026-11-26

`POST /auth/logout` declares shared HTTP 409 `contract_mismatch` and HTTP
422 `invalid_input` problem responses for the corresponding identity failures.
After required authentication and Origin/CSRF checks,
compare the presented contract digest before session revocation, SSE closure
or cookie clearing. A missing, malformed or stale digest leaves those effects
unperformed. A current digest follows the existing logout protocol.

Do not add an idempotency-key prerequisite to logout. Verify both rejection
with the session still usable and the successful current-identity revocation,
including existing pending/expired-session restrictions.

This revision clarifies existing CLOSURE-02 behavior. Contract validation is
separate from product implementation; runtime and delivered proof of this
revision remain pending.

<!-- /FEATURE: FEAT-014 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-015 reqs=REQ-015 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-015: Identity and access management

#### Requirements Covered

- REQ-015

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/identity-and-access-management.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Enforce the current 60-permission, 18-role catalog with explicit scoped
assignments, typed-diff authorization and concurrent last-administrator
protection. No role implies credential-read permission or bypasses source
rights; project grants are not positively inherited.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
identity-and-access-management; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, policy evaluator, PostgreSQL RLS. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-015: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-015 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-016 reqs=REQ-016 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-016: Information boundaries and handling

#### Requirements Covered

- REQ-016

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/information-boundaries.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Enforce five custody boundaries and one owner per setting across public product,
private configuration, protected runtime stores, databases and public artifacts.
Public source and artifacts contain no private binding, secret, customer
material or private registry identity.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
information-boundaries; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: release boundary checker, storage custody. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-016: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Local revision `65d4e73bd6b41ac0c176aafcd05ebdc80eeb6818` implements the scoped
public/private input boundary checker and protected, bounded per-stage diagnostic
reports. Its Python API and CLI cover supplied publication inventories, private
bundle allowlists, exact mirror comparisons and supplied environment bindings.
This is partial feature implementation; broader information-handling, runtime
secret resolution and release qualification remain incomplete.

#### Verification Evidence

The unchanged scoped local acceptance suite passed all 25 mandatory cases and
86 tests, including five driver-diagnostic regressions, with lint, formatting,
frozen-environment and cleanup checks. Fresh task and combined-wave receipts
bind their exact local revisions. Synthetic bundle, mirror and environment
fixtures establish the checker behavior only; they do not qualify deployed
bundles, built-artifact invariance, human classification decisions, production
secret handling or a public release.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-016 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-017 reqs=REQ-017 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-017: Whole-system installation and upgrade contract

#### Requirements Covered

- REQ-017

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/installation-and-upgrades.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Compile and verify deterministic pinned deployment plans with explicit
ownership, domain migrations and exact-candidate activation. No resource
takeover, mixed authority or blanket rollback; an installer stage cannot claim
product acceptance.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
installation-and-upgrades; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: configuration compiler, installer, Helm ownership. First
package: W-01. Preserve source component/data/protocol ownership; dependent
capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-017: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-017 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-018 reqs=REQ-018 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-018: Integrations and credentials

#### Requirements Covered

- REQ-018

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/integrations-and-credentials.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Authenticate independent caller-to-gateway and gateway-to-provider hops; use
immutable write-only secret versions, scoped credentials and explicit renewal
and revocation. No token passthrough across audiences, silent
protocol/credential fallback, blind uncertain refresh or cross-project
credential custody.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
integrations-and-credentials; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: integration gateway, secret staging, effects. First package:
W-02. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-018: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-018 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-019 reqs=REQ-019 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-019: Knowledge retrieval and memory

#### Requirements Covered

- REQ-019

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/knowledge-retrieval-and-memory.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Provide authorized Knowledge retrieval through PostgreSQL full-text, pgvector
and a typed temporal SQL graph with complete transitive provenance and bounded
work. Every intermediate and uncited producing input is authorized; missing is
not deleted; Graphiti and a separate graph engine remain deferred.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
knowledge-retrieval-and-memory; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: knowledge service, retrieval, SQL graph. First package: W-03.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-019: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-03 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply
CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-019 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-020 reqs=REQ-020 status=ready delivery=unassessed priority=P0 version=4 -->
### FEAT-020: Model provider administration

#### Requirements Covered

- REQ-020

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/model-provider-administration.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Manage model connections separately from MCP; resolve trusted-purpose model
bindings within project grants and pin provider/model/settings per Run. Invalid
explicit selection fails; no ambient credentials, provider/model fallback or
changed resume pins.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
model-provider-administration; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model gateway, api, model catalog. First package: W-01. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-020: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: tenant and project model connection metadata now uses
one immutable revision store and scoped current heads. Application migration 7
preserves existing settings, credential references and active pointers, refusing
unreconstructable active history atomically. Routes check current authority
before replay; revisions require both model and credential management. Writes
lock the head before reading the exact revision and atomically persist CAS,
new settings and retry receipts. Forced RLS and bounded server cursors retain
ownership and pagination boundaries. Saving remains draft/provider_not_qualified;
no credentials, grants, provider calls or activation are created. See the
[model draft guide](development/model-connection-drafts.md). The shared WebUI now
supports explicit tenant/project owners, metadata creation and immutable revision
editing independently of agent access. Tenant administration needs no project
membership; revision controls require both current permissions. Forms accept
provider references as unverified draft intent, never secret values or readiness.

#### Verification Evidence

Twenty-one focused model/tenancy tests pass against disposable PostgreSQL and
the actual API, retaining authority, scope, rollback and immutable-history checks.
A controlled database waiter reproduced a joined-read race as [200,404]; locking
the head separately yields [200,409] for distinct keys and identical [200,200]
for same-key replay. Fixture timing delays real product commits without supplying
product transitions. Initial model/foundation and affected API checks also pass.
Migration, native database concurrency and HTTP behavior are bounded local proof;
complete provider administration, grants and runtime qualification remain open.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md).
Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-020 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-021 reqs=REQ-021 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-021: Nebius workload identity and authorization

#### Requirements Covered

- REQ-021

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/nebius-workload-identity.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use eligible inbound federation and exact workload identities for IAM APIs, with
independent resource permits and renewal through projected tokens. No
CLI/private-key/ambient fallback; outbound WIF is not inbound bootstrap; C-33
receives no cloud identity.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
nebius-workload-identity; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workload identity adapter, platform bindings. First package:
W-01. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-021: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-021 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-022 reqs=REQ-022 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-022: Nebius observability deployment and investigation

#### Requirements Covered

- REQ-022

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-nebius.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Keep managed metric, log and trace storage and external Grafana as separately
authenticated, constrained datasets with task-scoped query authority. Provider
metrics and custom metrics are not one dataset; missing, denied, empty and
partial responses remain distinct.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
observability-nebius; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: observability adapter, Grafana connection. First package: W-02.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-022: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-022 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-023 reqs=REQ-023 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-023: Observability runbooks

#### Requirements Covered

- REQ-023

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-runbooks.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Give each alert and degraded state an owner, evidence path, bounded diagnostic
procedure and independently verified recovery condition. Dashboard presence and
process health do not prove user outcomes; diagnostic actions cannot silently
mutate criterion-relevant state.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
observability-runbooks; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: operations runbooks, monitoring owners. First package: W-02.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-023: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md);
[Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md).
Apply PORTABLE-01–PORTABLE-05, NOBS-01–NOBS-03 in addition to the inherited
acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

<!-- /FEATURE: FEAT-023 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-024 reqs=REQ-024 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-024: Observability

#### Requirements Covered

- REQ-024

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Emit bounded sanitized OpenTelemetry with one collection owner, distinct signal
transports and independent destination queues. Telemetry cannot own business
success, audit or containment; secrets and high-cardinality customer content are
excluded.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
observability; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: instrumentation, collectors, signal compiler. First package:
W-02. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-024: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-024 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-025 reqs=REQ-025 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-025: Operations ha and recovery

#### Requirements Covered

- REQ-025

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/operations-ha-and-recovery.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Recover durable owners using fencing, retained Temporal builds, coordinated
restore barriers and independently reconciled effects and denial journals.
Database rollback does not restore old authority; unknown external effects and
writers cannot be replayed or declared clean.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
operations-ha-and-recovery; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workflow workers, recovery controller, data owners. First
package: W-08. Preserve source component/data/protocol ownership; dependent
capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-025: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-08 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-025 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-026 reqs=REQ-026 status=ready delivery=unassessed priority=P0 version=7 -->
### FEAT-026: Packaging configuration and deployment

#### Requirements Covered

- REQ-026

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/packaging-configuration-and-deployment.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Build a signed immutable artifact closure, exact runtime profiles and
ownership-aware chart families with separate trusted runtime and credential-free
execution Pods. No mutable tag authority, shared unrelated-Run coordinator or
duplicate installer ownership; deployment bindings are external inputs.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
packaging-configuration-and-deployment; use one canonical interface path and the
current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: release builder, compiler, charts. First package: W-01. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-026: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Development and artifact stabilization — 2026-12-03

Keep the existing source/component topology and separate lock authorities. Include
the deployment domain schema explicitly in the sdist and installed artifact checks.
Prepare root, deployment, design-validator, frontend and generator environments via
canonical locked setup. Run portable application/deployment unit, frontend and
artifact gates in CI; keep Docker-local integration explicit until its fixture
images have reproducible owners. Never equate an offline pass with full integration.

#### Pure deployment ownership planning — 2026-12-03

Implement `aep_deployment.plan.normalize_owned_resources` at the existing internal
resolved-render boundary. It takes the deployment profile, explicit deployment ID,
selected instances, rendered objects and exact GVK scopes, trusted cluster-owner
grants and an optional target observation. Return only detached immutable resource
identity mappings, sorted by cluster/group/kind/namespace/name. API version selects
schema/scope but is excluded from object collision identity. Flatten core Lists;
retain hooks and test objects. Require explicit instance namespaces, exact operator
and site bindings, and separately supplied foundation/operator cluster grants.
Never adopt dynamic project namespaces. Observed resources require nonempty UIDs
and matching deployment, owner, instance, release and release-namespace coordinates.
Reject malformed/duplicate observations and mismatched target envelopes.

This kernel consumes already resolved compiler inputs; it does not implement
catalog expansion, signature verification, Helm rendering, deployment locking or
apply. `observations=None` permits structural planning only. Bound nested render
inputs and reject cycles; use fixed public-safe error codes. Preserve the existing
17 fixture vectors across 12 tests and add malformed-input and authority-boundary
regressions. The full compiler and live ownership rechecks remain separate gates.
Kubernetes documents [version-independent object identity and UID](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/)
and [namespace scope](https://kubernetes.io/docs/concepts/overview/working-with-objects/namespaces/).

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: canonical locked setup and portable CI are wired;
deployment source/wheel archives include the runtime schema. The pure
`aep_deployment.plan.normalize_owned_resources` kernel is implemented with
explicit scopes, separate cluster grants, immutable output and observed-owner
checks. The exact-byte release verifier authenticates original manifest bytes,
detached signature metadata and bundle using independent trust policy/public keys
and a pinned local Cosign executable. Role-artifact consumption invokes that
same verifier before safe-file and blob digest checks; the obsolete separate RSA
path is removed. The composed inventory verifier authenticates exact packaging,
deployment-catalog and configuration-schema bytes and checks declared workload,
artifact and transitive build closure. The composed local payload verifier also
hashes supplied blobs and every retained OCI index/manifest/configuration/layer
reference, checks descriptor sizes, records declared Linux/amd64 image leaves and
binds chart content-layer digests. It performs no retrieval or extraction. Results
are immutable byte observations, not leases on mutable paths or runtime platform
selection. Archive contents, artifact evidence, signed desired import, full compiler
composition, rendering, installation and release qualification remain pending. Component topology is
retained. See the [release verification boundary](development/release-manifest-verification.md).

#### Verification Evidence

Local application tests: 2,572 passed; deployment tests: 66 passed, including
the unchanged 17 ownership vectors in 12 original tests and 25 additional
boundary regressions. Source/wheel installed-consumer smoke checks passed
for both distributions; the final baseline reruns the planner consumer.
The combined foundation, agent compiler and manifest suite additionally passes
113 tests under OS network denial, including actual native Cosign verification
and a freshly signed role-artifact composition. Mocked file-consumer seams are
explicitly unit-only. Darwin native proof does not establish Linux execution or
artifact-evidence qualification. Thirty-three inventory tests pass, including
native signature composition, exact current catalog bindings and substituted-byte
rejection under network denial. The signed fixture declares 55 artifacts and 36
workloads; those counts are declared inventory. Forty-four local payload tests
add exact-byte and descriptor-closure proof, including fresh native signing and
authenticated composition with networking denied. Synthetic layer/archive bytes
prove hashes only, not archive structure or uncompressed filesystem contents.
An isolated sdist-to-wheel consumer imports the new model/federation services and
compiler/manifest/inventory/payload verifiers successfully. See the
[inventory verification guide](development/release-inventory.md) and
[payload boundary](development/release-artifacts.md). The combined
local domain fixture now has a source-owned preparation command with pinned
public images, Debian packages and Go modules, an explicitly local builder and
protected exact-image receipts. Twenty-four preparation guards and all nine
unchanged domain-storage cases pass against the rebuilt image. These results
qualify the local fixture on the tested architecture; ordinary checks never build
or pull it implicitly. Hosted CI, full Docker-local integration and release
qualification remain separate.
Setup follows [uv locked synchronization](https://docs.astral.sh/uv/concepts/projects/sync/),
[npm ci](https://docs.npmjs.com/cli/v11/commands/npm-ci) and
[setuptools source-distribution inclusion](https://setuptools.pypa.io/en/latest/userguide/miscellaneous.html).

<!-- /FEATURE: FEAT-026 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-027 reqs=REQ-027 status=ready delivery=unassessed priority=P0 version=4 -->
### FEAT-027: Agent Execution Platform

#### Requirements Covered

- REQ-027

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/platform-and-agents.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Deliver one integrated AEP + ASA system. AEP hosts profile-based cloud agents,
independent Runs and bounded root/helper teams. ASA owns support cases/tickets,
infrastructure/code investigations and verified resolution, consuming AEP execution.
Both sections remain reachable in one authenticated WebUI with shared tenant/project
context, Models, Tools, Knowledge and Settings; no product switcher or duplicate
control plane is introduced. General execution requires no support ticket or bundle.
Saving an agent starts no workspace or Run and grants no tool or target authority.

The release catalog's nine versioned profiles plus Custom supply starting content
for independently revisioned definitions. A team uses one selected root plus explicit
helpers through existing bindings, task graphs, admission and conserved budgets;
reusable team entities and arbitrary peer orchestration remain separate scope.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
platform-and-agents; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, agent registry, runtime controller. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-027: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Shared-system acceptance amendment — 2026-12-03

Verify AC-027-4–AC-027-7 through the existing AEP/CW/UI/WT owners. The current
increment implements shared navigation and availability foundations, not live
agent creation/execution, ticket connectors, team dispatch or remediation.
Retain their independent runtime gates. ASA ticket terminology maps to the existing
Case owner; no second ticket ledger is added.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: the shared AEP/ASA WebUI identifies both product
areas under one session and project selection, with authorized release profile
browsing and read-only previews. Profile-based creation,
agent/team execution and ASA case/investigation/resolution workflows remain
planned capabilities; landing pages state their unavailability.

#### Verification Evidence

Shared-navigation regression tests pass in the 399-test frontend suite.
A controlled Playwright trial using synthetic API responses verified
desktop navigation, a 390px layout without horizontal overflow, keyboard
activation and logout. This proves UI behavior only, not real login,
agent execution, ticket handling or full accessibility qualification.

#### Contract identity clarification — 2026-11-26

Keep `contract_mismatch` in the shared `Error.code` enum and map it only to
HTTP 409 in OpenAPI `x-error-codes` and `Problem409`. Preserve every existing
code and status pairing, response fields, bounds and permission checks.
Use the existing `urn:agent-execution-platform:problem:<code>` form with
sanitized text and server correlation; do not reflect the supplied digest.

Validate a representative problem against both schemas, reject the same code
under a different status-specific response, and retain unrelated error cases.
The release/schema identity changes when these source bytes change; previous
client and acceptance evidence cannot be reused as current-contract proof.

This revision clarifies existing CLOSURE-02 behavior. Contract validation is
separate from product implementation; runtime and delivered proof of this
revision remain pending.

<!-- /FEATURE: FEAT-027 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-028 reqs=REQ-028 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-028: Prompt-prefix caching and model-selection controls

#### Requirements Covered

- REQ-028

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/prompt-prefix-caching.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Expose provider/model-specific authorized cache controls and immutable
per-binding settings with disjoint uncached/read/write/output accounting. A
cache hit never weakens authorization or context budgets; misses cannot cause
paid retries; TTL is not a deletion guarantee.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
prompt-prefix-caching; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model request compiler, usage ledger, UI. First package: W-02.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-028: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-028 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-029 reqs=REQ-029 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-029: Governed public-web research

#### Requirements Covered

- REQ-029

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/public-web-research.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use local evidence, missing internal context and qualified public retrieval
through bounded disclosure and spend controls, verifying decisive generated
claims in originals. No private content in public requests, invented
polling/cancellation, duplicate uncertain Research job or alternate credential
route.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
public-web-research; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: research gateway, egress admission, effects. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-029: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-029 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-030 reqs=REQ-030 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-030: Qualification and delivery

#### Requirements Covered

- REQ-030

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/qualification-and-delivery.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Deliver W-01 through W-08 with exact first-owner coverage, scoped completion
checks and full inherited acceptance; separate 8A candidate from 8B production.
Static checks, a scoped slice, fixtures or historical success cannot certify
runtime acceptance or production readiness.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
qualification-and-delivery; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: delivery verification, release owner. First package: W-08.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-030: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-08 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-030 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-031 reqs=REQ-031 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-031: OpenAI Agents SDK integration

#### Requirements Covered

- REQ-031

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/sdk-runtime-integration.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use the fixed public Model and sandbox adapter seams while the application owns
request preparation, execution identities, deadlines and receipt reconciliation.
SDK state is not authority; no PTY, detached execution, arbitrary coordinator
shell or unqualified fallback.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
sdk-runtime-integration; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runner adapter, model gateway, sandbox gateway. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-031: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-031 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-032 reqs=REQ-032 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-032: Security and governance

#### Requirements Covered

- REQ-032

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/security-and-governance.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Apply exact reviewed proposals, current policy and audience-clean evidence at
every trust and effect boundary, with independent verification. Untrusted source
text, model judgment and approval for another revision cannot grant authority or
disclose restricted data.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
security-and-governance; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: policy, effects, verification, custody. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-032: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-032 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-033 reqs=REQ-033 status=ready delivery=unassessed priority=P0 version=3 -->
### FEAT-033: Task permissions and sandboxing

#### Requirements Covered

- REQ-033

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/task-permissions-and-sandboxing.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Assess target access as sufficient, missing, excessive or unknown; separate
task, temporary-access and evidence approvals; prove independent cleanup
dimensions. Control-plane bootstrap grants no target access; namespaces or
workspace paths alone do not prove confinement or grant removal.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
task-permissions-and-sandboxing; use one canonical interface path and the
current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: permission evaluator, sandbox controller, effects. First
package: W-04. Preserve source component/data/protocol ownership; dependent
capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-033: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Request admission resource boundary — 2026-12-03

Read approval JSON before opening its database transaction. Enforce the existing
1 MiB cap and a 10-second total body-receipt deadline, returning the existing
sanitized invalid-input response on timeout or disconnect. Then obtain the session
and revalidate current authority inside the transaction. Body receipt grants no
authority and creates no command. Regression checks must hold an incomplete body,
prove no session/connection is borrowed, and cover timeout, cancellation, malformed
JSON and a normal approval reaching the authoritative owner.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: approval routes read and validate JSON input before
entering the domain transaction. The common reader limits bodies to 1 MiB
and ten seconds; timeout/disconnect returns sanitized invalid input and
external cancellation propagates. Authority is checked after input completes.
The complete synchronous approval transaction runs in the existing thread pool,
with its connection acquired and released there. A database wait no longer blocks
unrelated event-loop requests; required authority serialization is preserved.

#### Verification Evidence

Sixteen focused route/stream tests pass across approve/deny, revocation
during input, timeout, disconnect, cancellation, malformed, oversized and
schema-invalid bodies. An isolated in-memory restoration of the former lock
ordering failed all four ordering tests as expected. Database custody was
isolated in that earlier regression. New actual HTTPS/PostgreSQL lock-wait tests
add approval/denial responsiveness and independent command/handoff observations.
The 39-case focused API suite also covers project creation, current-authority
replay and atomic failure rollback. This remains local request behavior, not
throughput or deployment qualification.
The deadline uses [Python asyncio.timeout](https://docs.python.org/3.12/library/asyncio-task.html#asyncio.timeout).

<!-- /FEATURE: FEAT-033 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-034 reqs=REQ-034 status=ready delivery=not-started priority=P0 version=3 -->
### FEAT-034: Tenants, projects and execution isolation

#### Requirements Covered

- REQ-034

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/tenancy-and-projects.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use explicit immutable tenant/project ownership, composite keys, non-owner RLS
and atomic project bootstrap with independent cloud identity. No default
project, cross-project content sharing or retry that reinstates removed grants;
model connection exceptions stay explicit.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
tenancy-and-projects; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, domain databases, authorization. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-034: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Local revision `48da8a6edada9a5b9c8f69be5717a8bfc382928c` implements the scoped
project access administration APIs: creator bootstrap, project-owned groups and
role assignments, eligible member candidates, current authorization before
idempotent replay, and serialized usable-last-administrator protection. Access
migration version 3 preserves the preceding task-permission migration and routes.
Atomic audit/outbox/denial writes and authorization revision fences are included.
Project creation and access mutations now move their complete synchronous
transaction into the existing thread pool after bounded body admission. The
connection and authorization locks remain owned by that transaction.
This is partial feature implementation; the broader tenant/project lifecycle,
execution isolation and rollout obligations remain incomplete.

#### Verification Evidence

The unchanged scoped suite passed all 16 mandatory project-access cases,
including three concurrent-removal variants, through real local database-backed
checks. Both fresh corrective-task criteria and subsequent combined validation
passed, including inherited domain/foundation checks, lint, formatting, typing,
tests and builds. Independent observations verified fixture cleanup. Suspended
state was established by pre-trial fixtures: the proof covers API denial and
authorized metadata behavior, not a suspension/resumption controller. Durable
outbox insertion does not establish distributed event delivery, HA recovery,
production readiness or full W-01/tenant qualification. The original 16 cases
and one new actual HTTPS access-lock regression pass together. The new test
observes a blocked product group update, requires an independent anonymous HTTP
refusal before releasing the fixture lock, then observes the committed name and
revision independently. It reproduced the event-loop stall before repair.
<!-- /FEATURE: FEAT-034 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-035 reqs=REQ-035 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-035: Troubleshooting method, routing and specialist roles

#### Requirements Covered

- REQ-035

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/troubleshooting-method.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Run workload-aware, evidence-driven diagnosis with discriminating hypotheses,
bounded experiments, qualified specialist routing and independent resolution
verification. Mitigation is not a verified cause/fix; no-progress loops,
arbitrary commands and unsupported causal conclusions cannot pass.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
troubleshooting-method; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: support workflow, diagnostic skills, evaluation. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-035: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-035 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-036 reqs=REQ-036 status=ready delivery=unassessed priority=P0 version=7 -->
### FEAT-036: Web UI and agent workspace

#### Requirements Covered

- REQ-036

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/web-ui.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use the selected React/TypeScript/Vite application with one mounted authenticated
shell and explicit tenant/project scope. AEP and ASA are persistent sibling
navigation sections. Root access/project setup remains shared; project area routes
use /t/:tenantId/p/:projectId/execution and /t/:tenantId/p/:projectId/support.
The /execution and /support overviews explain each area before project
selection and expose no project content.
A deep link never changes selected scope implicitly. Both sections remain visible
when one capability is unavailable, without leaking protected data or issuing
unsupported API requests. Preserve typed contracts, reload behavior, sign-out,
provisioning receipts and WCAG 2.2 AA requirements. Protected content stays out of
browser persistence and URL state; current API authorization remains authoritative.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
web-ui; use one canonical interface path and the current precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: web, generated client, UI tests. First package: W-06. Preserve
source component/data/protocol ownership; dependent capabilities require their
exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-036: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Shared-shell acceptance amendment — 2026-12-03

Test both navigation entries after login and after moving between areas; preserve
principal/project and in-flight session ownership. Exercise missing scope, foreign
deep links, unknown routes, sign-out, contract reload, narrow screens and keyboard
navigation. Assert that foundation pages send no Run/Case commands and disclose
unavailable workflows honestly. This W-01 foundation does not complete W-06.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-06 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: `FoundationPage` remains mounted as session owner
with nested AEP/ASA routes, persistent navigation and explicit project
selection. Profile browsing reuses the same client and current access; previews
clear on scope changes or session invalidation. Section changes retain foundation
form and pending-receipt state. Foreign
deep links do not change scope; logout clears both areas. Unimplemented
capabilities are visible without unsupported API calls. Saved agent drafts can
be opened and their purpose revised through Purpose → Capabilities → Review,
preserving exact capability settings and revision CAS. Responses are validated
for schema, scope, identity, settings and freshness. One shared mutation result
exposes server retry timing; explicit retries retain the payload/key and require
both monotonic and wall-clock windows, with page lifecycle invalidation. Model
metadata creation/revision has a separate explicit tenant/project owner selector.
Uncertain model creation reserves an opaque marker in the existing session client
before dispatch, surviving owner navigation and access-refresh remounts. A fully
validated late success resolves only its own marker without exposing old-scope
content; later retry denials cannot erase the original uncertainty. Payloads and
retry keys stay editor-local. Sign-out, disposal and full reload end this memory
state; matching list rows do not establish receipt admission. There is no new
browser persistence or service. New-agent creation, configuration checks and
activation remain pending. W-01 and W-06 whole-feature delivery and qualification
remain incomplete.

#### Verification Evidence

The final frontend suite passes all 495 cases across 11 files. Production build,
typing, lint, formatting and independent review pass; the existing main-bundle
warning remains at approximately 621 kB. The shared client/UI scope passes 124
cases, including 13 new uncertainty regressions. The owner-roundtrip regression
failed before repair and passes afterward. Declared synthetic API Playwright trials
observe agent CAS save, tenant model create/revise/reload, project model creation,
required headers, narrow layout, keyboard order, area navigation and logout.
Later uncertainty guards have component coverage. These trials do not establish
browser-to-database or complete accessibility qualification. The navigation trial in FEAT-027 remains separate. The existing full
specialist foundation gate now passes its complete local lane; login acceptance
remains pending. Ordinary component checks do not replace those separate gates. Nested
routing follows [React Router Data routing](https://reactrouter.com/start/data/routing).

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md);
[SMTP configuration and effects](contracts/behavior/smtp-email.md);
[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md).
Apply CLOSURE-01–CLOSURE-04, SMTP-01–SMTP-10, WSL-01–WSL-08 in addition to the
inherited acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

#### Contract identity clarification — 2026-11-26

Treat HTTP 409 `contract_mismatch` as the existing CLOSURE-02 reload state.
Show an accessible reload action and re-bootstrap session contract identity
from the current release. Preserve safe user context under the existing UI
storage rules, but do not automatically replay the rejected mutation or mint a
replacement idempotency identity. Current server authorization remains
required after reload.

Verify stale-tab rejection, the visible reload action, fresh bootstrap and a
subsequent explicitly initiated action. This clarification does not introduce
a compatibility path, background mutation retry or new browser persistence.

This revision clarifies existing CLOSURE-02 behavior. Contract validation is
separate from product implementation; runtime and delivered proof of this
revision remain pending.

<!-- /FEATURE: FEAT-036 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-037 reqs=REQ-037 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-037: Workflows and effects

#### Requirements Covered

- REQ-037

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/workflows-and-effects.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Keep immutable command streams and transactional outboxes as business authority;
use deterministic Temporal workflows and idempotent short Activities. Signals
are wakeups, not truth; unknown effects retain reservations and cannot be
refunded, resent or marked canceled without reconciliation.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
workflows-and-effects; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: api, workflow workers, effects gateway. First package: W-02.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-037: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-037 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-038 reqs=REQ-038 status=ready delivery=unassessed priority=P0 version=6 -->
### FEAT-038: Workspace tools, agent assignments and execution environments

#### Requirements Covered

- REQ-038

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/workspace-tools-and-sandboxes.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use Purpose → Capabilities → Review, nine profiles plus Custom, independent
Safeguards, explicit tool selection and recoverable principal-scoped setup.
Configuration check, tool test, agent test and Start work have different
effects; optional dependency closure cannot widen selected access.

The first authoring increment exposes the existing project-scoped
`list_agent_profiles` operation through the current session/permission owner.
Read the immutable release catalog through `SpecialistContracts`; use bounded
pages whose opaque continuation binds current authority, release and catalog
content. The AEP area fetches only after explicit matching project selection
and `project.agents.read`, validates the response and offers profile previews
and Custom. Scope changes, denial and logout remove stale results; malformed
responses fail closed. Preview supplies no grant, persistence, activation or
runtime qualification. Durable save is now implemented; configuration checks
and activation remain subsequent work.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
workspace-tools-and-sandboxes; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: agent authoring, tool setup, workspace binding. First package:
W-01. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-038: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Partial local delivery: the canonical profile catalog API and scoped AEP
previews use the release-owned catalog, current project permission checks and
the shared session client. Nine profiles remain versioned starting content;
Custom is blank General. The draft API now creates, lists, reads and revises
immutable project-owned settings with current authority, atomic retry receipts,
revision CAS and forced tenant/project isolation. Application migration 6 adds
revision rows and scoped heads; revision writes preserve an active predecessor.
New settings remain draft with configuration_not_checked. Saving grants no
capability and starts no work. The saved-draft UI can revise purpose while
preserving capabilities, exact current revision and the shared session boundary.
New-draft creation in the UI, configuration checks, activation and other
workspace/tool services remain pending; see the
[agent draft guide](development/agent-drafts.md).
The pure agent configuration compiler additionally resolves exact release and
deployment resource/budget references from one supplied profile, returning
detached records and source digests. This does not authenticate a signed current
revision, establish grants/model readiness or activate an agent; see the
[compiler boundary](development/agent-configuration.md).

#### Verification Evidence

Sixteen catalog/API component tests, seven catalog UI regressions and the
existing 29 focused frontend regressions pass. Two real local HTTPS/PostgreSQL
trials verify complete pages, current grants/suspension, foreign/invalid cursors
and no authoring effects. Their controlled issuer and SQL denial injections are
fixture preconditions, not complete login or administration qualification.
The shared-request 401 regression failed before teardown wiring and passes
afterward. Fourteen draft/catalog HTTPS/PostgreSQL integration tests additionally
cover durable replay, concurrent CAS, rollback without partial receipts,
immutable revisions, current permission revocation, suspension, profile
provenance and bounded pagination. A 101-large-draft trial observes one-row
fetches and one-document lookahead; unsupported NUL text is rejected before
admission. Malformed agent path identifiers fail before draft storage or retry
admission. Installed-wheel consumers import the draft service and migration.
Fixture grants, failure injection and synthetic active predecessors are setup,
not administration or activation proof. Full W-01-C141/WT/CW/SA and production
gates remain open. Forty-five new compiler tests and 36 existing foundation
compiler regressions pass, along with scoped lint, formatting and type checks.
Independent review found no confirmed issue in this pure dependency. The
saved-draft UI and shared mutation client have 78 focused passing cases and
participate in the final 495-test frontend pass described in FEAT-036, including
path-identity and model-create uncertainty guards. Its declared
synthetic API browser trial verifies draft revision behavior without implying
backend integration, activation or execution.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md);
[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply WSL-01–WSL-08, NBUILD-01–NBUILD-08 in addition to the inherited
acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

<!-- /FEATURE: FEAT-038 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-039 reqs=REQ-039 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-039: Governed durable memory

#### Requirements Covered

- REQ-039

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/knowledge-retrieval-and-memory.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Publish reusable memory through the Memory owner, bounded extraction, complete
input lineage and independently tracked indexes. Memory cannot alter accepted
specifications, grant authority or treat admission as verified knowledge.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
governed-memory; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: memory service, outbox/inbox, denial journals. First package:
W-05. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-039: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-05 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

<!-- /FEATURE: FEAT-039 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-040 reqs=REQ-040 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-040: Wider workspace and environment interfaces

#### Requirements Covered

- REQ-040

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Complete manifest-based workspace revision, sharing/lifecycle/export, immutable
environment/checkpoint/restore and ordered Run adoption contracts. Preserve
expected-head/membership/lifecycle/control CAS, source authority, effect
reconciliation and predecessor quiescence. Design complete; exact-profile
qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
wider-workspaces; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: workspace service, schemas, API, protocols. First package: W-01.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-040: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-01 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md).
Apply WSL-01–WSL-08 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-040 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-041 reqs=REQ-041 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-041: User automation and email interfaces

#### Requirements Covered

- REQ-041

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/cloud-workspaces-and-automation.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Temporal supplies clock candidates; the application owns immutable Run
templates, finite work authorization and nominal-slot deduplication. SMTP Admin
wizard configures verified TLS/auth/sender; email is a separate frozen
MIME/envelope effect with explicit accepted/unknown outcomes and no blind
resend. Design complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
automations-email; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: automation scheduler, email adapter, effects. First package:
W-02. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-041: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md);
[SMTP configuration and effects](contracts/behavior/smtp-email.md). Apply
AUTO-01–AUTO-06, SMTP-01–SMTP-10 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-041 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-042 reqs=REQ-042 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-042: Restricted native build qualification

#### Requirements Covered

- REQ-042

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Select the dedicated BuildExecutionProfile: native BuildKit OCI worker/native
snapshotter with sandbox-local root and explicit capabilities inside attested
gVisor, offline staged inputs, no host privilege/credentials/network/push and
independent whole-sandbox termination. Ordinary C-33 remains
non-root/drop-all/no-escalation. Design complete; exact-profile qualification
remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
restricted-builds; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: build controller, C-33, sandbox profile. First package: W-04.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-042: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact
first owners in [implementation.json](contracts/implementation.json). Design
readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-042 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-043 reqs=REQ-043 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-043: Conflict-safe artifact distribution

#### Requirements Covered

- REQ-043

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/git-repositories-and-artifact-registries.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Select capability-qualified PublicationDestinationProfile with server
immutability or atomic conditional creation, exact digest/signature and explicit
public/private visibility. Optional external Harbor reference; no provider
mandate, mutable version alias or local-precheck-only safety claim. Design
complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
safe-publication; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: publication adapters, release verifier. First package: W-06.
Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-043: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-06 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md);
[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply NBUILD-01–NBUILD-08, PORTABLE-01–PORTABLE-05 in addition to the inherited
acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

<!-- /FEATURE: FEAT-043 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-044 reqs=REQ-044 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-044: Provider observability activation

#### Requirements Covered

- REQ-044

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/observability-nebius.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use portable OSS/BYO observability baseline. Optional Nebius profile prefers
managed storage only when selected and qualifies eight named areas including
dataset history, least privilege, trace support, Grafana credential mediation
and independent outage alerts. Design complete; exact-profile qualification
remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
provider-observability; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: selected telemetry backends, Grafana and credential mediator;
optional Nebius profile. First package: W-02. Preserve source
component/data/protocol ownership; dependent capabilities require their exact
qualification evidence before activation.

#### Test-First Success Criteria

- TDD-044: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-02 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md);
[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md).
Apply NOBS-01–NOBS-03, PORTABLE-01–PORTABLE-05 in addition to the inherited
acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

<!-- /FEATURE: FEAT-044 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-045 reqs=REQ-045 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-045: Conditional native model and scorer adapters

#### Requirements Covered

- REQ-045

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/builtin-specialist-agents.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Use explicit eight-purpose defaults and qualified SDK public Model adapters,
including optional native Messages. Typed scoring flows through the existing
controller model ledger/receipt with exact ID/label/probability/formula
validation. Expert-owned numerical evaluation policies freeze before execution;
reasoning-only capability does not require a closed scorer. Design complete;
exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
conditional-model-adapters; use one canonical interface path and the current
precedence corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: model adapters, scorer contracts, evaluation. First package:
W-04. Preserve source component/data/protocol ownership; dependent capabilities
require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-045: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md).
Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-045 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-046 reqs=REQ-046 status=ready delivery=not-started priority=P0 version=2 -->
### FEAT-046: Hostile execution and storage containment

#### Requirements Covered

- REQ-046

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/task-permissions-and-sandboxing.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Select exact ordinary sandbox/storage/termination profiles with real byte/inode
geometry, no auto-expansion, CSI/controller single-writer fencing, quarantined
uncertain nodes and independent pressure/termination observation. Rook/Ceph is
an operator-provided OSS reference, not proof of runtime containment. Design
complete; exact-profile qualification remains not-run.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
execution-profile; use one canonical interface path and the current precedence
corrections.

#### Alternatives Considered

An unstructured source copy would preserve stale/private bindings; a new
parallel interface would fragment authority. The selected mapped reference
preserves details with explicit evidence limits. Current provider/runtime
alternatives and their rejection reasons are recorded in the
[research register](contracts/research/design-closure-2026-11-25.md); existing
deterministic owners are retained.

#### Implementation Boundaries

Planned owners: runtime profile, node placement, storage enforcement. First
package: W-04. Preserve source component/data/protocol ownership; dependent
capabilities require their exact qualification evidence before activation.

#### Test-First Success Criteria

- TDD-046: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Validation Plan

Validate exact contract/API/permission closure, then the mapped W-04 checks; use
[implementation plan](implementation-plan.md) and full active acceptance.

#### Test Plan

Cover normal, denied, stale, duplicate, concurrent, canceled, unknown-outcome
and restored-state paths appropriate to this owner. Do not pre-satisfy a
product-owned transition in the test harness.

#### Evaluation Plan

Retain exact candidate, environment, independent observer and full criterion
evidence; distinguish design/static, implementation, runtime and production
proof.

#### Rollout And Rollback

Enable only the qualified exact revision within current authority; fence
dependent dispatch on failure. Recover through the owning protocol without
erasing denials, reservations or prior evidence.

#### Done Definition

The mapped full requirements and acceptance obligations pass for the delivered
scope, every dependency gate is closed, and independent verification supports
the claimed boundary.

#### Implementation Evidence

Application implementation has not started. This phase changes design documents,
contracts and synthetic fixtures only.

#### Verification Evidence

No application or live qualification executed. Extraction validation is recorded
separately in the report.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact
first owners in [implementation.json](contracts/implementation.json). Design
readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-046 -->

<!-- maintain-project-specs:design:end -->
<!-- markdownlint-enable MD001 MD024 -->
