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
<!-- FEATURE: FEAT-001 reqs=REQ-001 status=ready delivery=unassessed priority=P0 version=14 -->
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

#### Project integration identity intent records

Implement only tenant_create_integration_identity, tenant_list_integration_identities
and tenant_get_integration_identity using the existing closed request/response
schemas. These are initial project-owned declarations for later reviewed connection
reservations. Generate the ID and generation one; owner_scope is project and
verification_state is unverified. Hash canonical declarative request fields exactly
as the owning administration contract specifies, excluding generated identity,
generation and verification observations. No caller can set verification or obtain
credential, enrollment, signed configuration, provider or execution authority.

Creation introduces provider principal and resource/permission declarations.
Under IAM-ADMINISTRATION, require BOTH current project.integrations.manage and
project.credentials.manage, including before same-key historical replay; the static
route permission is only the base requirement. Read/list independently require
project.integrations.read and disclose no secret material. Resolve immutable
stored project ownership through the closed Domain.resource_project mapping and
currently visible project scopes before disclosure, retaining tenant RLS and
current project/session checks. List selects the explicit project and environment
and filters before stable byte-bounded pagination. Bind cursors to that environment,
project, collection and current authority; cross-environment reuse is invalid. Tenant governance
alone grants no project access. Validate the exact request, including conditional
Entra-reference rules, finite UTF-8 identifiers and valid review timestamp.

Environment, provider ownership, approved-resource/permission lists and approval
references remain declared intent, not evidence of verification or admission.
Persist one exact immutable initial record in migration 18 with project-qualified
foreign keys, forced tenant/project RLS, runtime SELECT/INSERT only, and an atomic
existing audit/outbox/admission receipt. No new credential catalog or external
calls are needed. Revision, verification, reservation, enrollment and activation
remain separate: adding them must enforce their current review ceiling and
invalidation of dependent generations. Reuse the existing API/domain owners;
keep the platform administration facade unavailable within this project increment.

Verify actual HTTPS/PostgreSQL create, restart/read/list, exact digest and replay,
independent permission denials (including missing credential authority), current
authority loss before replay/after lock waits, cross-project/tenant isolation,
environment-filtered pagination, caller-forged state rejection and atomic rollback.
Prove no credential/connection/provider effects and no implicit verified claim.
The selected small persistent owner supplies real future connection references;
returning synthetic IDs or adding a parallel approval registry would not.

#### Project connection reservation metadata

Implement only tenant_create_connection, tenant_list_connections and
tenant_get_connection through their existing project-owned connection routes.
Keep platform administration, credential submission, OAuth, enrollment,
verification, activation and effects unavailable. The separately selected
never-enrolled reservation disconnect below extends this initial owner. Preserve the
existing model-provider facade; reject that target on this initial generic route.

Validate the closed ConnectionCreate request and return a schema-valid
CredentialConnection with a server-generated ID, immutable tenant/project/environment
ownership, state reserved, generation one and authorization_generation one.
Approval digest, credential reference/generation, workload binding, verification
observations and expiry remain null; granted scopes are empty, refresh support
is false and upstream revocation is not requested. Report the blocker
configuration_review_required. Creation grants no capability or credential authority.

Support declarative MCP, Git, provider-API, OCI, Helm and SMTP targets. Definition,
integration-profile, authentication-profile and destination IDs remain unresolved
proposals. Do not fabricate approved catalog resolution, perform discovery or
require enrollment prerequisites at reservation. Anonymous requests require null
identity. Authenticated requests resolve the supplied migration-18 identity in the
same tenant, project and environment and capture its exact generation and intent
digest. An unverified identity intent is sufficient here; its free-text service
name and declared approvals establish no compatibility or verified ownership.

Creation requires current project.integrations.manage and, for authenticated
reservations, project.credentials.manage. Anonymous/null-identity reservations
require integration management. Reads independently require project.integrations.read.
Enforce original permissions, content-aware project/session authorization, Origin,
CSRF, contract identity and one exact Idempotency-Key before every replay. Reuse
existing admission and transaction-exit expiry checks. Exact replay returns the
original result and retained Location/expiry; changed intent conflicts. The current
public response has no generated Location declaration; this backend increment does
not add one or claim generated-client header support.

Migration 22 adds ONE immutable connection-reservation table containing canonical
ConnectionCreate bytes and SHA256, the reserved public record and captured identity
binding. The intent digest is distinct from approved_configuration_digest, which
stays null. Retain one initial configuration revision in this row, not a separate
journal, active head, lifecycle service or workflow. Use project-qualified foreign
keys, forced tenant/project RLS and runtime SELECT/INSERT only. Enforce exact
same-environment identity generation/digest in storage as well as service checks;
the existing identity primary key alone is insufficient. A narrow closed insert
constraint/trigger may reuse that existing parent without a second registry.

SMTP retains its existing typed profile, with top-level/nested authentication
agreement and valid calendar/timestamp syntax. SecretRefs and OAuth connection IDs
are unresolved metadata: never read or create referenced material. Provider
ownership, destination reachability, SMTP qualification and secret custody remain
unverified. Do not change REST/SMTP profile schemas or expand pure reference
checking for this reservation increment.

Commit the row, minimal existing audit/outbox events and command receipt together.
Audit contains no request body or captured pins; changed_permissions is empty.
List requires explicit project and environment, filtering before byte-bounded
keyset pagination with its existing default of 50. Bind cursors to collection,
environment, project and current authority. Detail resolves stored immutable
ownership through currently visible projects; callers cannot substitute an owner.
Do not change authorization epochs, identity verification, model state or activation.

Native proof creates identity intent through its actual API, then reserves through
HTTPS/PostgreSQL. Verify restart/persistence, exact bytes/digest/pins, independent
anonymous/authenticated permissions, concurrency/replay/conflict/expiry, authority
loss around lock waits, rollback, cross-tenant/project/environment denial, cursor
rejection and immutable SQL grants. Independent SQL verifies one row, receipt and
audit/outbox pair with unchanged authority/model state. Prove zero custody/provider
calls and continued unavailability of all excluded lifecycle operations.

##### Reservation implementation evidence

The three project reservation routes and migration 22 are implemented. Independent
review verifies ten changed files and 142 evidence artifacts. All 104 distinct
cases pass: 37 new unit, 49 inherited checks and 18 actual local HTTPS/PostgreSQL
cases. Positive runs capture exact resource identities and independently verify
cleanup. A later local type annotation has focused unit/type proof; native results
retain their original source identity. Earlier baseline cleanup/source-binding
gaps remain disclosed. These checks establish inert reservation behavior, not
provider ownership, enrollment, verification or activation. A separate combined
migration17/18/19/20/22 HTTPS/PostgreSQL case now passes in 7.40 seconds. All 41
earlier assertions remain, with 22 additions for reservation pins, role-epoch
replay and unchanged federation/model state. Independent review verifies 114
artifacts and 1098 unchanged source entries; 229 product/fixture/contract inputs
match the lead. Exact cleanup passes after correcting the checker's path-alias
handling, preserving its failure and the native result without a product rerun.

#### Test-First Success Criteria

- TDD-001: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Project administration UI evidence — 2026-12-04

The AEP project view now mounts integration identity intent and connection
reservation forms using the existing backend APIs and shared session client.
Both require an explicitly selected active project and environment; Support
never mounts either form. Read permission remains independent of creation.
Identity creation requires both integration and credential management; an
authenticated reservation additionally requires credential management. Saved
identities remain unverified and connections remain reserved. No credential
material, provider verification, activation or execution is introduced.

The runtime generator preserves all 149 prior definitions and adds exactly nine,
for 158 total, without changing API declarations. The combined mounted candidate
passes 249 frontend cases, full TypeScript checks, scoped lint and production
build. Independent review verifies the AEP-only mounting and permission boundary.
These are component/build checks; a real administration browser journey remains
unrun. Existing backend native qualification retains its separate source basis.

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

Initial project integration identity intent create/list/detail operations and
migration 18 are integrated. Records are immutable, project-owned and unverified,
with server IDs/generation one and canonical declarative intent digests. Creation
and exact retry require both current integration and credential management grants;
read authority remains independent. Stored ownership, environment-bound pagination,
forced row security and atomic audit/outbox/receipt persistence are implemented.
This is partial administration delivery; provider verification, credentials,
connection enrollment, identity revisions and activation remain open.

#### Verification Evidence

Independent review verified nine contribution files, 41 evidence artifacts and
1,055 stable source entries. There are 81 distinct passing cases: 25 new unit,
13 actual local HTTPS/PostgreSQL and 43 existing pagination/contract regressions.
The native coverage combines ten initial successes, two corrected permission
expectations and one actual same-database API restart; failures and test-only
corrections remain retained. Restart verifies current read/list, exact replay and
independent unchanged postconditions with the same database, session and identity
fixture. Ruff, formatting, Markdown and exact owned-resource cleanup pass.
These checks do not qualify external identity ownership or provider behavior.
The separate combined migration 17/18/19 case now passes. Integrated shared
wiring matches its reviewed candidate; see FEAT-009 for the bounded evidence.

#### Design closure — 2026-11-25

[SMTP configuration and effects](contracts/behavior/smtp-email.md);
[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply
SMTP-01–SMTP-10, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance,
with exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

#### Combined local validation after integrated contributions

A frozen 1,124-file candidate containing the reviewed readiness, activation,
artifact-reference and authoring contributions passes 17,903 static assertions
with zero failures across 30 suites. Independent review verifies all 343 captured
validator inputs, 25 evidence artifacts, actual import origins and unchanged
source/tool environment. Totals include repeated shape and cross-catalog checks;
they are not distinct runtime cases.

The same candidate passes 256 test executions across six focused frontend files,
three selected generator-oracle cases, generated-output verification, type checking
and a production build. The generator selection explicitly excludes 189 other
cases. The 256 executions include repeated parameterized names and are not claimed
as 256 unique identifiers. Independent review verifies 31 artifacts, exact source
and dependency snapshots, all three built assets and their HTML references.

Fresh CPU admission and active memory supervision cover each executed command;
earlier CPU denials remain preserved without allocated workloads. All foreground
jobs have exited; no external service was created. The existing large-bundle and
private-output-directory warnings remain recorded. This proof belongs to the
frozen combined candidate before later documentation and local-factor design
updates; it does not qualify browser workflows, deployment or complete slices.

#### Never-enrolled reservation disconnect — local contribution

Implement existing tenant_disconnect_connection with ConnectionCommand carrying
exact positive safe-integer expected_generation and expected_authorization_generation.
Require current project.credentials.manage, original actor, content-aware project
access and existing Origin/CSRF/contract/idempotency admission. Resolve the stored
immutable project owner; do not infer it from an untrusted body or tenant role.
Only M22's never-enrolled reservations are supported: generation and authorization
generation one, no promoted credential, approval/verification/workload binding,
no granted scopes or refresh support. M42 validates all predecessor records under
checked-owner exclusive locks, preserving forced RLS on commit or rollback. Reject
unknown or enrolled predecessors instead of pretending their revocation is done.

Store an immutable project-scoped disconnect fence with exact expected generations,
original actor and succeeded AdminOperation kind disconnect. The current connection
projection retains generation one and reservation configuration/identity bytes,
advances authorization_generation to two, sets state disconnected and blocker
connection_disconnected. Keep upstream_revocation not_requested because no
upstream credential or grant exists. This is local reservation closure, not a
provider revocation or cleanup claim. No provider, credential or enrollment I/O.
Atomically commit the fence, exact access audit/outbox pair and original-key receipt;
reverse deferred integrity rejects partial journals, and SQL guards prevent fence
or reservation reset/delete/recreation. Lock and recheck current authority after
waiting and before commit; expired authority denies without effects. Fresh duplicate
or stale-generation requests conflict; exact authorized replay returns its original
operation and canonical tenant administration-status Location without new effects.

Move the existing tenant administration-status reader to one shared closed owner
and explicitly dispatch only native-profile disablement and connection disconnect.
Resolve the stored project via actor-filtered immutable audit metadata, then apply
the originating command's current permission set and project RLS before reading its
operation. Preserve native-profile status behavior and unsupported-kind refusal.

Native-profile service and SQL revision admission must lock the connection and
then read its current disconnect fence in a fresh statement. Reject new attachment
or revision carrying a disconnected reservation, including a writer that waited
behind disconnect. If profile revision commits first, retain that immutable history;
later disconnect still fences the connection. Do not rewrite existing profiles or
claim cancellation of active dispatch. Future enrollment/promotion must honor the
same authorization fence; none is implemented at this boundary.

Add saved-reservation review and confirmation to ConnectionReservations. Show
identity/environment, both generations, local-only effect and retained history;
exclude unsaved create fields. Bind 202 and immutable AdminOperation/status to the
saved resource/scope, then require a nonregressing disconnected current projection.
Share create/disconnect uncertainty across navigation through the existing memory
owner; retain body/key only in the mounted control, original retry deadline and
lifecycle invalidation. Fence old reads/query deduplication so reserved projections
cannot reopen a confirmed disconnected control. Status refresh never resends.

Verify actual HTTP/PostgreSQL reservation/disconnect/read/list/status, both
attachment/disconnect winner orders, exact retry, current credential permission
and originating actor, tenant/project isolation, session expiry after waits,
atomic outbox failure, SQL integrity and populated migration rollback/reapplication.
Use focused UI/contract checks and a frozen browser confirmation/status trial.
This contributes to SLICE-150; SLICE-149/W-07, enrolled revocation, runtime dispatch,
real providers and deployment/full feature acceptance remain open.

CredentialConnection admits a narrow never-enrolled local-disconnect branch: disconnected with null approved_configuration_digest
must have project ownership, generation one, authorization generation two,
null credential/verification/expiry/workload fields, empty scopes, no refresh,
upstream_revocation not_requested and exactly connection_disconnected. Apply
the same branch to the Nebius workload-binding conditional. Preserve the enrolled
non-null-approval branch and reject arbitrary disconnected/active records without
its required proof; never fabricate approval evidence to satisfy a response schema.
PostgreSQL row locking requires UPDATE on one column. Grant only connection_id
and install an unconditional UPDATE/DELETE immutability trigger before that grant;
prove both runtime and owner writes remain rejected while row locking succeeds.

#### Never-enrolled disconnect local implementation evidence

Migration 42 and the mounted consumer now implement this selected contribution.
The final backend selection passes 178 checks, including exact retry and actor
status, current credential authority, expiry after waiting, immutable rows and
journals, transactional rollback, and both HTTP/direct-SQL attachment race orders.
Historical/current migration alignment passes 43 checks. The full frontend suite
passes 2,589 tests; after correcting two new test signatures, 119 focused checks
and the type/build gate pass. Late acknowledgements resolve only their own
uncertainty entry, and selecting another reservation starts a fresh control.

A frozen local browser/API/PostgreSQL trial confirms one reviewed HTTP 202 with
saved generations 1/1 while excluding an unsaved form value. Current reads show
generation 1, authorization generation 2 and disconnected state. Operation GET
returns the exact succeeded record without resend. Independent SQL observes one
new fence, audit, outbox and receipt, with byte-identical original reservation,
native-profile, identity and authorization records. A fresh duplicate and a
otherwise matching native-profile attachment both return 409 without effects.
The 390-pixel view has no horizontal overflow, Web Storage or page errors. All
1,511 frozen inputs stay unchanged through the trial, and owned context, API,
container, volumes and runtime directories are independently retired.

The first browser trial is retained as partial evidence because its fixture lacked
a valid native-profile attachment prerequisite. A fresh fixture supplies that
prerequisite for the passing trial; no production or provider behavior is inferred.
Full slice 150, predecessor slice 149, W-07, active-consumer termination, enrolled
credential revocation and deployment qualification remain open.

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
<!-- FEATURE: FEAT-004 reqs=REQ-004 status=ready delivery=unassessed priority=P0 version=13 -->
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

The W-01 shared compiler prerequisite in FEAT-038 validates explicit resource,
budget and distributed-limit inputs. The runtime controller, resource ledger and
node observer remain unimplemented.

#### Verification Evidence

Focused compiler/startup/signed-assembly and authoring projection evidence is
recorded in FEAT-038. It does not qualify resource observations, capacity
reservation, runtime enforcement or the wider RM-01/RM-07 boundary.

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact
first owners in [implementation.json](contracts/implementation.json). Design
readiness does not satisfy runtime qualification.

#### C-21 runtime-content template compiler — W-01 boundary

Add a fixed single-container C-21 renderer to the existing deployment compiler.
Consume the existing DeploymentProfile, one explicitly selected
ResourceWorkloadProfile ID with `workload_class=runtime` and local ReleaseManifest bytes. Require a unique
profile selection and unique artifact identities. Bind the complete canonical
profile, selected resource record, resource policy and raw manifest digests.
The profile release-manifest digest must match those exact bytes. Select exactly
one first-party OCI image for `image:aep-agent-runner`, with OCI-manifest digest
semantics and Linux/amd64 platform. Render its immutable digest-addressed image
reference; reject tags, fallback images and caller command overrides. Local schema,
identity and digest consistency do not establish authenticated provenance.

Emit canonical runtime-content JSON containing a PodTemplateSpec and immutable
input/template identities, with `qualified_for_runtime=false`. It is not a
standalone Pod, Deployment or namespaced PodTemplate resource. Do not supply a
namespace, Pod name/UID, service-account name, task secret or capability value.
Record these unresolved controller identity and platform obligations. C-20 must
bind the exact ready ProjectExecutionBinding, dedicated coordinator service
account and current task/epoch/lease before creating a Pod. Omission never permits
the default service account. Rendering grants no controller or task authority.

Assign the complete selected CPU, memory and ephemeral requests/limits to the sole
container. Require positive exact safe integers, request no greater than limit,
and equal memory request/limit. Render CPU millicores and byte quantities without
floating-point rounding. Set `restartPolicy=Never`, disable service-account token
automount, and require Linux/amd64 plus the existing core-pool node selector.
No extra, init or ephemeral containers, host namespaces/mounts/sockets, projected
service-account tokens, arbitrary patches or repository workspace are accepted.
Use one disk-backed `/tmp` emptyDir with size limit equal to
`limits.ephemeral_bytes - storage_reserve_bytes`; require a positive result and
retain the declared remainder for logs and writable-layer growth. This allocation
does not prove storage enforcement or measured usage.

Use non-root execution, read-only root filesystem, no privilege escalation or
privileged mode, all Linux capabilities dropped, and RuntimeDefault seccomp.
Inherit the pinned image's ENTRYPOINT/CMD and non-root USER. No C-21 image build
or executable currently implements the declared agent-coordinator entrypoint;
do not invent an executable, numeric UID/GID or qualification result. Image
command/user/group, writable-volume compatibility and seccomp behavior remain
qualification prerequisites. Leave RuntimeClass absent for this trusted runner;
do not substitute C-33's sandbox runtime. The selected core-node/default runtime
and namespace Pod Security enforcement remain separately qualified prerequisites.

Wire a private `compile_runtime_content` owner into the existing foundation CLI.
Preserve profile-only compilation. Rendering requires all three new options
together: `--release-manifest`, `--resource-profile-id` and
`--runtime-content-output`. Strictly parse bounded UTF-8 JSON, reject duplicate
members and malformed Unicode, and bound each input file to 1 MiB. Complete
validation before atomically publishing canonical output; a failed render must
preserve an existing output. Never follow output symlinks, fetch artifacts,
contact Kubernetes, apply manifests or execute the image. The immutable private
result exposes canonical bytes, digest and explicit unqualified status.

Validate the renderer's consumed local envelope and structure without duplicating
the application owner's complete resource-policy arithmetic. Compilation remains
unqualified; actual admission must run the existing full semantic/resource checks.
Add no shared runtime framework, dependency, namespace quota or production numeric
resource default. In particular, neither task counts nor copied tenant ceilings
supply missing namespace storage, PVC, Job or aggregate quota allocations.

Test the real CLI and installed deployment-package consumer, exact image/profile
joins, canonical determinism, immutable inputs, missing/duplicate/foreign records,
integer and scratch boundaries, unsafe identity/transport/patch inputs, and
failure-before-output. Preserve existing profile compilation and ownership tests.
Rendering does not prove node capacity, PID/inode controls, reservations, runtime
identity, actual Pod admission or the measured response-reserve bound. Full quotas,
C-33 templates, platform qualification, SLICE014 and complete W-01 remain open.

The six-file renderer is integrated after independent source/security and
89-artifact review. All 208 distinct focused cases and the installed sdist-to-wheel
CLI smoke pass. Three retained original-source CLI failures prove the input-alias
repair; no-follow directory traversal and physical file identity protect input
paths. Source and final reviewed payloads agree. The installed smoke verifies
module bytes and executes success and refusal outside the source checkout.

The final 76-case batch passed under memory supervision but lacked a normal CPU
admission: its prospective lightweight classification did not have prior measured
evidence for the complete scope. Preserve that operational limitation separately
from the functional result. The separate 132-case regression and installed smoke
runs had fresh normal CPU admission. No runtime qualification or SLICE014
completion follows from these local results.

#### Static namespace quota compiler — C-02 component boundary

Require `DeploymentProfile.spec.namespace_quotas`, a closed object with exactly
`control`, `integrations`, `data`, `temporal` and `observability` allocations.
Each allocation requires `requests` and `limits`, each containing
`cpu_millicores`, `memory_bytes` and `ephemeral_bytes`, plus
`nonterminal_pods`, `job_objects`, `persistent_volume_claims` and
`requested_storage_bytes`. Every quantity is an exact integer from zero through
9007199254740991; reject booleans, fractions, missing or unknown fields, and
request ceilings exceeding the corresponding limit ceilings. Zero is an explicit
denial, never an omitted-value default. Production values are caller-supplied
deployment policy. Synthetic fixtures carry explicit illustrative allocations
without capacity approval. Per-workload resource profiles and tenant ceilings
cannot supply missing aggregate namespace allocations.

Extend the existing pure `aep_deployment.foundation.compile_profile` owner to
return `namespace_resource_quotas`: exactly five detached Kubernetes `v1`
ResourceQuota objects in the logical order above. Resolve physical namespaces
only through the same profile's `namespace_bindings`. Share the existing static
namespace/name/prefix validation with workload selection through the foundation
owner; preserve uniqueness, DNS-label limits, reserved project prefix and existing
operator/site checks. No foundation-to-selection import cycle or second policy
owner is needed.

Use fixed metadata name `aep-foundation-quota` and the exact bound namespace.
Emit only `apiVersion`, `kind`, `metadata` and `spec.hard`; no status, UID,
ownership assertion, scopes, scopeSelector or arbitrary patch. The ten hard keys
are `requests.cpu`, `limits.cpu`, `requests.memory`, `limits.memory`,
`requests.ephemeral-storage`, `limits.ephemeral-storage`, `pods`,
`count/jobs.batch`, `persistentvolumeclaims` and `requests.storage`.
CPU values are decimal millicore strings; byte and count values are decimal
integer strings. `pods` counts nonterminal Pods; Job object counts include
retained completed Jobs. Unfiltered quotas match the namespace's resources;
quota changes do not evict existing objects.
[Kubernetes quota semantics](https://kubernetes.io/docs/concepts/policy/resource-quotas/)
and [ResourceQuota API](https://kubernetes.io/docs/reference/kubernetes-api/policy-resources/resource-quota-v1/)
define these meanings; selected platform versions still require qualification.

Canonical profile bytes and digest include the allocations. Preserve
`qualified_for_runtime=false`. Existing profile-only CLI output exposes the
rendered list; no new command, artifact registry, service, chart or apply engine
is introduced. Missing allocations reject the current profile shape, without
aliases or compatibility defaults. Update the three current schema mirrors and
five current DeploymentProfile fixture values together; preserve fixture IDs
and intended outcomes. Regenerate affected current schema identities/types and
only their actual consumer pins. Historical signed artifacts, archived design
extractions and original validation corpora remain immutable.

Verify exact output/order/units, input/output detachment, safe-integer boundaries,
zero-denial rendering, missing/extra roles or quantities, request/limit
contradictions, unsafe/colliding/reserved namespaces and changed profile digest.
Exercise the real installed-wheel profile CLI. This is a compiler proof without
cluster resources; it neither reserves physical capacity nor proves scheduling,
rollout headroom, actual admission, platform qualification or tenant/project
allocation enforcement. It is a separate increment from the earlier C-21
renderer, whose original evidence and scope remain unchanged. LimitRange,
dynamic project namespaces, real quota application and complete C-02/W-01
qualification remain open.

The fourteen-file namespace-quota compiler contribution is integrated after
independent source and evidence review. The current selection passes 306 compiler,
35 driver, 12 Python-generation and two client-generation cases. Actual current
TypeScript generation changes only its source identity, leaving API and runtime
schema output unchanged; Python generation reconciles the recorded preexisting
whole-domain header drift. Existing sdist-to-wheel installed CLI smoke passes
against the explicit five allocations. Its owner runs Python 3.12.16 while the
isolated locked installed consumer selected supported Python 3.13.14; these are
reported separately. Prior staging and guard failures remain retained. These
checks do not qualify cluster admission, scheduling or complete product gates.

#### Private cgroup-v2 measurement reader prerequisite

Implement a private synchronous file reader in `ai_support.resource_measurements`
for one explicitly selected directory. The future protected node-observation
owner supplies its expected device/inode identity. The reader does not discover
workloads from names or PIDs, authenticate that binding, verify cgroup filesystem
provenance or create a ResourceObservation. It supplies detached file measurements
for later trusted composition; its immutable result remains partial and
`qualified_for_runtime=false` regardless of file contents.

Open every directory component and fixed measurement file without following
symlinks. Refuse special files, changed identities, missing mandatory fields,
duplicate keys, malformed or overflowing unsigned integers, incompatible cgroup
types and changing enforcement settings. Bound path depth and file bytes; check the finite capture deadline and
cancellation cooperatively between operations. Synchronous filesystem IO may
block; use independent process custody where needed and retain uncertainty if
termination cannot be confirmed. Close
every descriptor on success or a returned error, cancellation or deadline.
Read only the fixed memory, CPU, cpuset, PID and cgroup event files. No writes,
commands, network, target discovery, periodic sampler or public route is added.

Require and recheck `cgroup.type=domain`; threaded and invalid domains are
unavailable. Capture charged `memory.current`, local `memory.max`, `memory.events` and
`memory.stat`; `cpu.max`, `cpu.stat` and `cpuset.cpus.effective`; `pids.current`,
`pids.max`, `pids.events` and `cgroup.events`. Preserve explicit unlimited settings
as null, finite zero where kernel interfaces permit it, raw event counters and
monotonic capture bounds. Cpu-set ranges are parsed without expanding unbounded
lists. The files are not an atomic kernel snapshot. Recheck enforcement settings
and directory/path identity before returning. A populated value of zero grants
no containment, cleanup or reservation-release authority.

A separate pure comparison accepts only two matching scope/settings captures in
non-overlapping time order and with identical counter-key sets. Reject counter
regression or identity/limit changes. Compare only documented cumulative
fields in `cpu.stat`, `memory.events` and `pids.events`. Preserve `memory.stat`
raw because it mixes gauges and counters; do not compare gauges or
`cgroup.events` state as counters. Keep unknown fields raw. Return raw counter
deltas and timing only;
do not infer CPU throttling basis points, health or capacity from a snapshot.
Ancestor, node, storage, process-membership and gVisor/CRI coverage remain unknown.
The eventual trusted adapter must join current registration, generation, freshness,
complete visible ancestor headroom and independent storage/platform observations.
It must not sum overlapping scopes or replace charged memory with process RSS.

Temporary-directory tests prove parsing, custody, identity/limit changes,
bounded reads, cancellation, descriptor cleanup and counter-reset refusal. They
are file-reader evidence, not Linux enforcement or gVisor qualification. Preserve
full C-33 runtime/storage/termination and RM-05/RM-06 obligations. No local launch
or public admission path is enabled by this prerequisite. This implements existing
measurement semantics without introducing a second resource policy evaluator.

The [Linux cgroup-v2 documentation](https://docs.kernel.org/admin-guide/cgroup-v2.html)
is the interface source. Charged `memory.current` and `pids.current` include
descendants; event-counter subtree coverage depends on mount settings such as
`memory_localevents` and `pids_localevents` and remains unverified by this reader.
CPU quotas have scheduler-specific semantics, and unlimited local limits do not
establish effective ancestor or node headroom.

The private reader and counter comparison are implemented with 76 passing
file-fixture checks. Scoped lint, formatting and Markdown checks pass; independent
source/security review found no actionable issue. The actual sdist-built wheel
imports both reader entry points in an isolated installed environment and retains
the exact runtime lock. That packaging check does not execute a genuine Linux
cgroup or establish trusted observation, complete C-33 containment or runtime
acceptance. Full S049 and resource-safety qualification remain open.

#### Private measurement child custody prerequisite

Add one caller-owned `CgroupMeasurementProcess` around the fixed file reader.
The caller constructs and retains the owner before a single capture. Execute only
its fixed installed Python module with isolated imports, an empty environment,
closed inherited descriptors and a new process session. No caller executable,
module, command, callback or environment override is admitted. The input contains
only the explicit directory, device/inode pin and finite cooperative read budget.

Bound the closed JSON request and aggregate stdout/stderr pipes; reject duplicate
or unknown keys, invalid types, identities, ranges, settings, tables and monotonic
capture bounds. Reconstruct immutable measurements with partial/unqualified flags
set by the parent. A supplied device/inode remains a file-custody pin, never proof
of cgroup provenance, workload membership or trusted resource health.

The parent stops accepting results at its finite deadline or cancellation, then
attempts bounded TERM/KILL cleanup. Return measurements only after successful
protocol validation, direct-child reaping and observed process-group absence.
Signal delivery and a direct-child exit alone do not prove group cleanup. If
cleanup cannot be confirmed, raise `MeasurementCleanupPending` carrying the exact
retained owner; its cleanup method retries cleanup only and cannot start a new
measurement. Keep unresolved descriptors and process custody until absence is
proven. Cleanup may outlive measurement authority. Serialize capture and cleanup with a
nonblocking ownership lock; concurrent capture rejects and concurrent cleanup
returns false without touching active custody. Recheck capture deadline and
cancellation after successful cleanup immediately before returning measurements.

This provides a separately owned deadline path without an unconditional physical
termination guarantee. Process creation and uninterruptible kernel IO can exceed
an intended deadline. Preserve unknown cleanup, never release runtime reservations
or return a healthy fallback. The existing direct reader remains available for
callers that explicitly accept cooperative IO; neither path grants resource
admission, starts a periodic observer or exposes a public route.

Verify actual fixed-module capture and isolated installed-wheel execution on
bounded file fixtures, plus controlled timeout, cancellation, malformed/oversized
output, child death, lingering descendants and retained-cleanup trials. Fixture
children used for faults are test setup, never production command authority.
These proofs do not qualify real cgroups, C-33 containment or RM-05/RM-06.
[Python process documentation](https://docs.python.org/3.13/library/subprocess.html)
defines spawn/session/wait limits; its
[monotonic clock contract](https://docs.python.org/3.13/library/time.html#time.monotonic)
permits comparing capture bounds between processes on the same supported host.

The fixed child custody implementation passes 139 combined reader, protocol and
actual local process checks. Two review regressions first reproduced concurrent
double admission and cancellation during cleanup; both are repaired and covered,
including expiry during a real cleanup delay. The actual sdist-built wheel also
executes its installed fixed child against bounded file fixtures, preserving the
exact runtime lock. Source/security review found no remaining serious issue.
These are local file/process and packaging proofs; trusted node binding, genuine
cgroup measurements and complete resource/containment qualification remain open.

#### Conserved physical reservation kernel — S026 component boundary

Implement the existing application allocation owner and RunResourceReservation
accounting kernel in PostgreSQL, with an empty migration and no new service,
issuer, public importer or dispatch route. Genuine installation/configuration
origin, allocation issuance, current Run admission and independent release-evidence
production remain required predecessors. Synthetic predecessor fixtures qualify
only the database component. The full W-02-C9/RM-03/RM-08 and measured 100 MiB
response-reserve obligations remain open.

Use one immutable physical pool key derived from canonical
`[capacity_kind, platform_uid, resource_uid, resource_class]`. Deployment aliases,
policy revision, environment, windows, tenants/projects and Runs cannot create
another pool for that tuple. The future importer must prove physical identities
and uniqueness across independent stores. Bind original installation/recovery/
configuration source identity and policy to the pool without treating that
association as a grant. Runtime credentials cannot create or edit allocations,
source identities, ceilings or accounting counters.

Select node capacity for CPU, memory, processes, active agents, workspaces and
runtime Pods; volume capacity for scratch, persistent bytes and inodes; provider
capacity for model-request slots. Output bytes may bind a volume or provider.
Reject other joins. Exclude positive cost_microunits admission here: physical
quiescence cannot refund settled spending. Preserve separate spending authority.
Global normal capacity plus explicit control reserve fits the total ceiling;
all tenant partitions fit normal capacity and project partitions fit their
respective tenant. Normal admission cannot borrow the control reserve through
another key or scope. Positive control-service admission remains unavailable.

Reserve whole vectors atomically under sorted pool and ancestor locks, and retain
canonical request identity, exact retry receipts and journal/outbox events. These
are reservation events, not executable TaskLaunch grants. The future C-20 caller
owns the transaction and must join current Run, authorization, profile, source
and resource-decision checks there. The kernel validates and binds the canonical
Binding; it does not introduce a replacement Run-authority registry.

A root is charged once at global, tenant and project levels. Select its canonical
parent_reservation_id as the immutable project-allocation reservation ID; a child
points to an actual parent reservation. Separate relational FKs and disjoint
pa:/rr: identity namespaces prevent ambiguity. No self-parent, sentinel, cycle,
reparenting or cross-pool/project/Run lineage is permitted. Child allocation
partitions unused parent capacity without copying the root charge. Enforce
`consumed + uncertain + allocated_children <= reserved`, with consumed and
uncertain as disjoint physical ownership portions, not sampled utilization.
A child release returns its partition to its parent, not directly to the global
pool. Occupied or uncertain capacity cannot silently shrink or be refunded.

Release consumes immutable owner evidence bound to the exact reservation/vector,
quantities, runtime identity, epoch/generation and not-created/quiescent reason.
Enforce unique permitted evidence consumption; runtime cannot issue/edit it.
Retain receipts after release. TTL, deletion acceptance, policy edits, lease
expiry, restoration or caller flags never release capacity or reset accounting.

Use database-owned accounting, FORCE RLS, narrow lock grants and fixed definer
search paths, with native concurrent PostgreSQL tests and independent state reads.
Prioritize direct-SQL counter/limit bypasses, concurrent final-capacity acquisition,
all-or-nothing vectors, child conservation, exact replay, unknown retention,
control-reserve exclusion and release-evidence reuse. No capacity, throughput,
controller safety or complete runtime acceptance follows from these kernel tests.

<!-- /FEATURE: FEAT-004 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-005 reqs=REQ-005 status=ready delivery=unassessed priority=P0 version=5 -->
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
The earlier frozen 950-file candidate reconfirms all 453 original result identities
and 286 vectors after the public model runtime-schema extension. All 272 backend
oracle cases, 133 backend regressions and 168 frontend oracle cases pass without
skips, including actual pinned Cosign verification. Generator drift rejection and
restoration, installed-wheel consumption and undeclared-resource archive negatives
remain intact. Exact source/index stability and independent absence checks for
all owned fixture trees pass. Later assembly changes preserve the original semantic
helper body and have separate 540-case and installed-wheel verification; specialist,
frontend and schema contracts remain unchanged. Independent reconciliation closes
the original W-01 foundation scope without changing historical workflow receipts.
A fresh frozen 1,209-file candidate passes the complete specialist command:
all 453 original result identities over 286 unique vectors and all 24 stages.
The 16 declared commands include actual pinned Cosign verification, installed
consumers and 18,612 design assertions. Source/runtime and raw index bindings
remain stable; all seven owned temporary trees and phase owners are absent.
This includes current SDK/comparator inputs and the corrected journal readiness
row, but predates newer Case authority and saved-capability UI changes. Prior
failures remain retained. This is local contract/artifact qualification.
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
<!-- FEATURE: FEAT-007 reqs=REQ-007 status=ready delivery=unassessed priority=P0 version=3 -->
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

A pure tool-definition compiler prerequisite is implemented. Definitions use
globally unique tool IDs and exact names unique within their server namespace.
Different MCP servers may reuse a local name; domain and runtime definitions
retain the shared null-server namespace. Schema validation, definition content
and ordering remain unchanged, and qualified_for_runtime remains false. Signed
registry admission, gateway routing and live MCP qualification remain separate.

#### Verification Evidence

Two valid cross-namespace cases failed before the correction; all five focused
compiler cases now pass with same-server and global-ID negative controls. The
containing foundation file passes 46 cases and skips one unrelated opt-in composed
Cosign case. Ruff, formatting, Markdown and independent six-file review pass.
The reviewed additive test update preserves every original test byte and changes
only its exact consumer pin; the actual guard rejects the stale pin and accepts
all 28 retained input bindings after correction. This is source evidence only,
not installed-consumer, registry, gateway or provider qualification.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md);
[Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply
WSL-01–WSL-08, AUTO-01–AUTO-06 in addition to the inherited acceptance, with
exact first owners in [implementation.json](contracts/implementation.json).
Design readiness does not satisfy runtime qualification.

<!-- /FEATURE: FEAT-007 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-008 reqs=REQ-008 status=ready delivery=not-started priority=P0 version=4 -->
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

#### ASA and AEP API boundary amendment — 2026-12-04

Apply the [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md) through the existing API facade with distinct ASA
and AEP domain routers. The Support WebUI calls ASA's Case endpoints; the Agent
Execution WebUI and the trusted ASA backend call AEP's lifecycle endpoints.
Retain the same versioned routes, typed errors and clients. Keep browser session
transport separate from the private certificate-required listener, with the same
AEP admission owner behind both. Case commands retain 202 receipts; a created
queued Run retains 201/Location without implying runtime readiness.

Implement the ticket API independently of execution availability, then the narrow
service caller and cross-API handoff. Static contracts do not prove either path.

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
<!-- FEATURE: FEAT-009 reqs=REQ-009 status=ready delivery=unassessed priority=P0 version=32 -->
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

#### Initial workspace metadata boundary — 2026-12-03

Implement existing project create/list/detail routes with current workspace
permissions and private owner membership. A newly created workspace is active
and private, with null input/specification heads, lifecycle and membership
revision zero, capability selection revision one, empty installation/tool
selections and denial generation zero. Bind the complete selection object,
excluding its digest field, with SHA-256 of canonical JSON. No agent attachment,
file, specification acceptance or execution is implied.

Persist metadata, initial owner membership and empty capability selection in
one transaction with the existing admission receipt and access audit/outbox.
Use qualified foreign keys and forced tenant/project/principal isolation; project
administration does not grant private content access. Current authority precedes
replay. Serialize creation against revocation and reject expiry after waits;
creation changes no authorization epoch.

The next browser increment is an inline panel on the existing AEP project landing,
with separate read/create permission checks and the shared session client. Reuse
its scoped uncertain-create guard across navigation/access refresh; keep retry
contents editor-local, require explicit retry within existing deadlines and do
not replay automatically. Show empty metadata honestly. Files, sharing, accepted
specifications and Runs retain their own later implementation boundaries.

#### Retained-content private workspace suspension — 2026-12-06

The selected lifecycle contribution extends the same command to the
original owner's private workspace with retained file revisions, specifications,
assessments and acceptances. Retain the exact initial membership and capability
selection constraints, current management authority, reviewed file head and
lifecycle revision. Lock the workspace before a fresh database predicate reads
its children. Content presence does not establish activity; quota totals and
expired attempts do not establish quiescence.

Every upload attempt, including download, recovery, scan and collection, must be
released with positive worker quiescence and spool cleanup. A retained upload
must have verified object custody, a quiescent writer, cleaned scan execution
and positive scanner quiescence. Its existing reserved or retained charge stays
held. A completed collection may instead have a deleted object state and a
released charge, including the collector's established never-sent outcome.
Unsent admissions, uncertain writers, incomplete scans, active downloads and
retiring collection claims refuse suspension. No timeout clears a claim.

Forward migration 48 replaces the current admission predicate and the deferred
terminal-head check; migration 44 remains historical. Preserve the immutable
operation, exact audit/outbox binding, original owner RLS and shared workspace
child-write fence. The transition changes only state and lifecycle revision:
all content, accepted specification pins, file heads, quota counters and child
history remain byte-for-byte unchanged. No provider operation or refund occurs.
Completed unreferenced originals remain retained and charged while suspended.
Metadata, membership and capability reads survive; content operations retain
their active-workspace requirement. Restore remains unavailable in this subset.

The existing browser review and uncertain-operation barrier consume the same
endpoint and receipt. Its description explains retained content and the server's
pending-work refusal. This does not claim general Run/lease quiescence, shared
workspaces, cancellation/drain, archive, restore or deletion. Full W-06 workspace
acceptance remains open. Verification must include actual upload/scan and
accepted-specification producers, exact retained SQL/provider postconditions,
pending-claim refusals, both lock winner orders, migration rollback, and current
authority/replay checks before claiming this contribution locally verified.

The retained-content subset is implemented and locally verified. Three actual
HTTPS/PostgreSQL/versioned-object-store trials use the real source-bound scanner:
accepted specifications with retained originals, never-sent collection, and exact
object-version collection followed by suspension. Independent SQL and passive
provider observations verify unchanged content, heads, charges and object versions.
The collection trials declare a scoped eligibility-clock fixture and make no
naturally elapsed retention-time claim. Thirty-five database cases exercise
unsettled claims, all attempt purposes, cleanup, collection and lock ordering;
two M48 cases verify populated upgrade/rollback/idempotency. Three historical M44
and all 21 existing lifecycle cases pass. Ten browser-consumer cases include the
reviewed retained file head. The native API negative control returned HTTP 409
before the extension; the browser negative control exposed its obsolete null-head
eligibility guard. Both pass after their owning changes.

A removed scanner fixture image and unreadable image-local package modes were
repaired at the fixture owner, with non-root import and real scanner verification.
Those failed setup trials are separate from lifecycle proof. No product scanner
repair, general runtime quiescence, restored content access or full workspace
acceptance is claimed.

#### Empty private workspace suspension — 2026-12-06

The existing `change_workspace_lifecycle` command initially supports only
`suspend` with `reject_if_active` for the original owner's empty private workspace.
The saved file head and lifecycle revision must match the reviewed command.
Under the workspace row lock, require active state, lifecycle revision zero,
null file and accepted-specification heads, the exact initial owner membership
and capability selection, and no upload quota, upload, attempt, file revision,
specification draft, assessment or acceptance history. Null heads alone never
prove quiescence. This is a bounded local never-dispatched producer subset;
general Run/lease quiescence, populated-workspace suspension, cancel-and-drain,
archive, restore and deletion remain separate unqualified work.

Migration 44 installs an immutable scoped suspension operation/fence, exact
audit/outbox binding, deferred completeness checks and sticky suspended metadata.
Every workspace child writer joins the same workspace lock/fence protocol.
Preserve active file/specification head updates and all immutable history rules.
Lock ordering remains tenant authority, workspace, quota, upload, attempt and
shared capacity; direct SQL inversions may abort safely through deadlock detection.
Do not alter shared capacity or infer quiescence from expiry. Existing custody
prevents suspension so normal cleanup cannot become stranded. The migration
rejects unrecognized predecessor lifecycle states rather than inventing provenance.

Current `project.workspaces.manage`, private ownership and original principal
are required before admission, after lock waits, on replay and status reads.
The atomic local transition returns HTTP 202 with a terminal succeeded
`WorkOperation(kind=workspace_lifecycle)` and the canonical work-operation
Location. The stored originating operation is `change_workspace_lifecycle`.
Status dispatch is closed to implemented stored kinds and reauthorizes current
workspace access. Metadata, owner membership and capability reads remain usable.

The browser offers an explicitly reviewed suspension request using the saved
head/revision. A per-workspace in-memory uncertainty marker excludes file and
specification mutations, including post-await continuations, while preserving
their separate custody records. Exact retry retains its original deadline and
mounted body/key; late acknowledgements settle only their own operation.
Completion requires the exact succeeded receipt and fresh suspended metadata.
Read epochs and monotonic lifecycle state prevent stale active detail/list
responses from restoring writers. UI eligibility is only a preliminary check;
the server independently verifies absence of history and pending work.

The empty private suspension API, M44 writer fences and browser consumer are
implemented and locally verified. Seventy-five focused native cases pass,
including lifecycle admission/replay/status, rollback, both writer winner
orders, expiry after waits, SQL guards, upload-storage compatibility and M44
upgrade rollback. The existing metadata suite's 43 cases also pass; the
45-case historical migration pass retains earlier upgrade boundaries.
All 2626 frontend tests pass with the canonical runtime schema closure
extended to 183 definitions. Type/build/lint/format checks pass. Read-only
backend/security and frontend reviews have no confirmed remaining findings.

Negative-first evidence exposed a missing endpoint and a historical creation
receipt overwriting a newer suspended projection. The latter now settles its
own creation marker while retaining the known current workspace. Initial
fixture authority/import/status assumptions, a lock-queue observer assumption,
contract-oracle alignment and asynchronous test observations were corrected at
their test owners; failed evidence remains separate from product proof.

A frozen 1,524-file source/build browser trial uses ordinary login and the
real HTTPS/PostgreSQL API. Exactly one reviewed command returns HTTP 202;
independent SQL verifies lifecycle revision one, suspended metadata, one exact
operation/audit/outbox/receipt and unchanged child history. Status GET returns
the same immutable receipt without another command; a fresh duplicate returns
409 without effects. The 390-pixel view has no overflow, browser storage or page
errors. Fixture API, database, volumes, directories and browser context are
independently closed. This does not qualify populated workspaces, Run/lease
quiescence, other lifecycle actions, full SLICE-141/W-07 or deployment.

#### Private text uploads and immutable manifests — 2026-12-04

Implement the existing workspace upload, content, completion, revision and file
routes in the workspace owner. Require current project workspace permissions plus
private ownership and original source entitlement; initial support is limited to
the same owner's original uploads in the same workspace. Retain Origin/CSRF,
contract identity and transport idempotency checks. GETs are observation only.
No file sharing, archive/PDF extraction, specification acceptance, execution,
provider deployment or production scanner qualification is included.

PostgreSQL owns canonical complete manifest bytes and immutable revision metadata.
Store the bytes once, their SHA-256 and an opaque manifest_artifact_id with the
revision, file references, head CAS, quota accounting, receipt and audit/outbox in
one transaction. Compose the public DTO on read. Original files remain exact
version-pinned objects; no second remote manifest write or fake S3 locator is
needed. Failed CAS can leave already uploaded files staged, but creates no
committed manifest or manifest charge. Charge each retained file object and each
canonical manifest once. Historical references retain their files and charges;
quota pressure never deletes history.

Materialize two narrow public contract additions: required nullable
UploadAdmission.ready_artifact with the existing Artifact shape, and GET
workspaces/{workspace_id}/revisions/{revision_id} returning WorkspaceRevision.
Only ready admissions expose non-null file_id and ready_artifact. Match the
artifact's scope, identity, type, digest and size to server-owned admission and
custody records. artifact_id equals staging_artifact_id; promotion does not copy
bytes. Workspace Artifact.object_version is an opaque application identity whose
private immutable mapping selects one real non-null storage VersionId. Storage
keys, endpoints, bucket names and credentials never enter public records.
Manifest entries must exactly match trusted file/artifact, digest, size,
classification and lineage records, including totals and normalized path policy.
Admission expiry prevents new custody and first publication; it does not expire
previously committed files or prevent reuse in successor manifests.

The revision GET rechecks current source entitlement for every entry and denies
the whole response if any entry is inaccessible. Do not reuse the Run/case-owned
global artifact route. Existing file listing keeps only limit/cursor query fields:
the first page captures the current immutable head, and its signed cursor includes
that revision ID as well as purpose, scope, current authority and continuation.
A later head cannot mix the page sequence. The existing Page scope hash alone
cannot recover this snapshot. File-content GET keeps its current no-query shape
and serves only a file referenced by an authorized committed revision in that
workspace. Ready unpublished files remain inaccessible. Fetch and verify exact
version bytes into reserved local storage, recheck authority/expiry after remote
I/O and during bounded delivery, and return attachment/no-store/nosniff responses.
No database transaction remains open across remote reads or client delivery.

Enable only the explicit private-text-v1 local qualification profile. Four startup
inputs select that profile, a protected object-store binding, a protected scanner
binding and a positive per-workspace storage quota. Missing inputs keep the
feature unavailable after authorization; partial or malformed configuration fails
startup. Existing metadata remains independent. No caller-selected endpoint,
image, command, credential or storage locator is accepted. Kubernetes remains the
production baseline; this increment does not grant a deployed API Docker access.
Unqualified production adapters remain unavailable.

Keep other limits in the versioned release-owned profile: strict UTF-8 text/plain
and text/markdown with only tab, newline and carriage return among control
characters; classification evidence; 100 MiB per upload, 10,000 entries, 4 MiB
canonical manifests and 1,000 retained revisions. Permit four outstanding upload
attempts per workspace, a one-hour admission lifetime, ten-minute transfer
deadline, one-hour orphan grace and cleanup batches of at most 32 objects with a
finite deadline. The scanner has one CPU, 128 MiB memory with no additional swap,
16 PIDs, a 60-second wall deadline and 4 KiB result. Qualify these selected bounds;
they are not measured production capacity. Only revision ingress passes 4 MiB
through both the body reader and strict_json(max_bytes=...). Keep every other
caller's 1 MiB default, depth 32 and 100,000-node limits unchanged.

Persist two transfer slots and 200 MiB aggregate spool capacity per approved local
binding, and one scan slot per approved engine identity. Capacity identity survives
process restart, credential rotation and image/profile revision; none can conceal
unresolved owners. Reserve before consuming upload bytes or fetching objects.
Timeout or unknown ownership never releases a slot. Release local capacity only
after its actual I/O worker is quiescent and exact spool cleanup is observed.

The API alone owns migration 13, durable attempts, authorization, reservations,
receipts and transitions. Commit prepare/dispatch ownership before remote effects;
ambiguous commit grants no send. Perform S3/Docker I/O outside Domain.admitted and
all database transactions, then settle with fresh current authority, expiry and
workspace checks. Use one consistent lock order: tenant, session, workspace,
quota, artifact/attempt, binding capacity. GC follows the same relative order and
uses separate transactions for different workspaces. A new transport key resumes
the same unresolved semantic attempt rather than dispatching a replacement.
Never log or journal raw file content or credentials.

Use a small S3 custody adapter and plain frozen private records. A WriteIntent
binds storage binding, never-reused server object/operation IDs, intent digest,
expected SHA-256, length and media type. Derive keys beneath the fixed namespace;
VerifiedCustody includes the exact StorageVersion and checked intent/content.
The adapter has no DB access: put_once, recover, read_verified and delete_exact
operate only on supplied owned spools and bounded deadlines. API owns spool
creation, sealing and cleanup. Validate immutable input identity before use.
Use the provider SDK with explicit credentials and endpoint/region, connect/read
timeouts of 5/30 seconds and bounded overall calls. Disable ambient profile,
credential, endpoint and proxy discovery; reject redirects and endpoint changes.
Qualify actual pinned-SDK wire behavior, not just a retry setting.
Enforce the overall deadline with one short-lived exec/spawn SDK worker per
admitted operation, reusing the same custody module. Pass only explicit owned
file descriptors and bounded private control data; never put credentials in
arguments, environment or logs. Avoid fork from the threaded API. The parent
bounds, terminates and reaps only its exact worker; the worker also has a finite
wall bound if its parent disappears. Report positive local worker quiescence
separately from remote write outcome. Unconfirmed local cleanup retains transfer
capacity, and a reaped local worker does not establish remote writer quiescence.
This is an adapter implementation detail, not another service or job framework.

Send one conditional PutObject with IfNoneMatch=*, exact length/checksum and intent
metadata; use no transfer manager, multipart or automatic resend. The target must
qualify conditional-create and version semantics. Lost-response recovery is
read-only: inspect the exact key with HEAD and one ListObjectVersions request,
exact prefix and MaxKeys=2, never paginate. Require exactly one matching concrete
non-null version, no delete marker or truncation and agreement with HEAD. Missing,
ambiguous or inconsistent observations remain unresolved. GET that explicit
version into a reserved spool and independently verify returned version, persisted
intent metadata, type, exact length and SHA-256. HEAD, listing, ETag or metadata
alone is not custody proof. Use only narrowly scoped version discovery/read/delete
permissions in local fixtures; this is not cloud IAM authority.

A verified matching version can settle custody under qualified atomic conditional
create and a never-reused, non-deleted key. It does not prove an old writer is
quiescent. Retain its no-delete fence and accounting while that writer is unknown;
a late conditional write cannot overwrite the retained object. Publication converts
its reservation to retained accounting rather than dropping the charge. GC first
marks an eligible never-committed, unreferenced object non-publishable under the
same lock used by publication, then deletes only its exact version outside locks
and verifies absence before releasing accounting. Unknown writers, scans or
deletes remain reserved. Age, timeout and 404 alone do not establish quiescence;
committed-content purge is outside this increment.

Invoke one bounded cleanup batch opportunistically during a new, valid upload
admission POST. First establish current private-workspace authority, strictly
validate its request and check existing admission receipts; a known replay does
not trigger collection. Collect only eligible objects in that same workspace,
outside database transactions, before reserving new upload quota. Each object
still needs its durable publication fence and exact writer-quiescence proof.
Concurrent requests serialize those claims; cleanup remains independently valid
if another request records the same admission key meanwhile. The final admission
transaction rechecks current authority, receipt identity and quota. GETs never
collect. No new public route, maintenance service or scheduler is introduced.

The scanner owner provides start, observe and cleanup for one persisted ScanIntent.
Bind scan/engine identities, private input-binding digest, exact content, policy,
image/profile digest and deadline. The child receives only nonsecret bindings and
verified bytes through stdin, never storage locators or credentials. Use a closed
local-container factory, pinned image, fixed module command with no shell, no
mounts, cleared environment, non-root identity, dropped capabilities, no new
privileges, no network and inspected finite resources. Incremental UTF-8 decoding,
final flush and hashing must handle 100 MiB within 128 MiB. Return bounded fixed
metadata/codes, never uploaded text; this is format admission, not malware or
arbitrary document-extraction qualification.

Persist the semantic scan attempt and engine slot before dispatch. observe accepts
an optional actual runtime handle; absent handles permit discovery only by the
exact deterministic attempt identity on the approved engine. Inspect immutable
ownership, image and command before adopting its actual ID. Missing or merely
created containers never authorize another create/start after uncertain dispatch.
Observe the same attempt; only proven semantic phase and sender/engine quiescence
can resolve uncertainty. Persist a bound terminal observation before cleanup, then
require quiescence and exact cleanup before readiness and slot release. Resource
cleanup settlement is separate from public readiness: the resource owner may
persist its exact captured terminal observation and cleanup receipt and release
only that attempt's engine slot after the initiating session or admission expires.
It must preserve the original attempt, engine, input and runtime identity under
the existing lock order, and may not mark content ready, create a public command
receipt, grant authority or authorize another dispatch. Public readiness still
requires fresh current authority and unexpired admission. Unknown ownership,
quiescence or cleanup retains the slot; elapsed time never releases capacity.
Verify expiry and logout between cleanup and settlement without readiness or
receipt effects, followed by an independently authorized fresh admission.
The same resource owner may settle a definitive pre-send refusal after session
or admission expiry. Require an exact captured PUT or scan attempt and worker,
positive local quiescence, an explicit dispatched=false result and no runtime
handle for a refused scan. Mark the upload blocked/no-send and retain its original
identity; release only positively cleaned local capacity. For PUT, persist proven
writer quiescence so the existing expired-orphan collector can reclaim its charge.
Do not mark ready, issue a public receipt, restart the attempt or infer no-send
from absence, elapsed time, a timeout or an unknown result. Verify logout/expiry
between dispatch claiming and refusal settlement, plus unknown and foreign-attempt
controls, without adding provider writes or public authority.

Unknown cleanup remains unresolved. This conservative restart behavior may block capacity;
it is not a claim of automatic recovery or guaranteed finite physical retention.

Implement private upload types/custody, scanner/worker and workspace HTTP/DB owners
without a generic job manager or another service. Preserve the independent design
oracles. Verify actual HTTP/PostgreSQL/object-store/scanner two-file/two-revision
publication, reload and exact downloads, with independent custody/manifest/quota/
receipt observers and zero S3 writes during manifest publication. Cover two API
owners, restart/unknown slots, lost responses, delayed writes, stale head pages,
GC/publication races, revocation during I/O/delivery, malformed metadata, rollback,
100 MiB incremental scan and exact cleanup. Separate actual container containment
qualification from pure/mocked tests; fixture-supplied verdicts cannot qualify the
upload workflow. Real provider and production/runtime acceptance remain separate.

The added retention tests now pass all seven actual cases: six controlled SQL
cases and one local HTTP/S3/scanner case. Independent source and 60-artifact review
verify the one-file fixture isolation repair, unchanged product code and all 142
assertions, normal resource observations and 74 exact cleanup checks. The failed
predecessor remains five passes, one failure and one unrun case. Shared fixture
capacity caused that failure; tenant-scoped bindings preserve deliberately held
uncertain claims without consuming another case's slots. The collector-only
eligibility clock setup does not prove natural expiry or deployed retention.

#### Immutable workspace specification proposals

Implement the existing create_specification_revision and list_workspace_specifications
operations as immutable draft proposals over committed workspace files. Reuse the
existing private workspace membership/source owner, Domain session/admission,
Page, canonical JSON and atomic project audit/outbox. A write requires current
project.specifications.write; listing independently requires
project.specifications.read. Neither grant implies the other or private object
membership. Reauthorize current workspace membership and source ownership before
historical receipt replay; a stale or suspended scope cannot recover content.

Resolve source_revision_id within the exact tenant/project/workspace. Resolve
both artifact IDs only through that committed revision's manifest/file rows,
with the existing trusted upload integrity facts. Reject foreign, unpublished,
missing or inconsistent references before persistence. Retain both original
artifact references and server-derived digests atomically; do not fetch arbitrary
URLs, write object storage, parse document prose as authority or infer latest.
A retained committed revision remains usable even after the workspace head moves.

Each new POST creates a server ID and revision one. Return the existing
SpecificationRevision DTO with state=draft and
blocking_codes=[SPECIFICATION_READINESS_UNASSESSED]. Caller acceptance IDs are
unverified declarations; they cannot establish traceability, readiness, evidence,
acceptance or permission to execute. Bind the digest to canonical JSON of exactly tenant_id,
application_project_id, cloud_workspace_id, source_revision_id,
source_manifest_digest, requirements, design and acceptance_ids. Each document
object contains file_id, artifact_id and sha256 from trusted source metadata;
retain acceptance_ids in supplied order. Exclude generated candidate ID/revision,
state, blockers and current authorization from this semantic identity. Reuse
UploadStore.revision integrity checks without requiring upload-runtime availability.
Repeated manifest paths for the same artifact are valid aliases; deduplicate
artifact identity. Both document references may identify the same committed
artifact; proposal creation adds no purpose/MIME restriction beyond existing
workspace/source policy. These choices cannot establish document readiness. Preserve the
workspace accepted_specification_head and input head unchanged. Acceptance and
readiness transitions remain unavailable until their independent owners exist.

Add one immutable application-owned specification table in migration 17, with
composite workspace/source foreign keys, forced tenant/project/private-membership
RLS and runtime SELECT/INSERT only. Reuse the established transactional migration
owner and non-owner runtime; no additional store, service or lifecycle engine.
Retain byte-bounded stable pagination and strict bounded UTF-8 identifiers. Test
actual committed uploads through proposal creation/listing, exact replay and
conflicting keys, cross-owner/source denial, independently granted read/write,
authority loss while waiting, source-head changes, atomic pair/journal/receipt
rollback, restricted SQL isolation and unchanged accepted head. Keep fixture setup
separate from product transitions; no acceptance or execution qualification claim.

#### Specification proposal Web controls

Add a small Specification drafts panel within the existing private workspace
Files view on the project Agent Execution page. Reuse the selected workspace,
current session transport and the Files owner's validated complete immutable
revision; do not add a route, a second head reader, a generic controller or a
second outcome ledger. Pass specification read/write permissions independently
through the existing workspace owner and include them in permission teardown.
The named workspace and source picker uses existing project.workspaces.read
access; specification permissions do not grant workspace discovery. Listing
requires project.specifications.read; creation independently requires
project.specifications.write. Neither specification permission implies the other.
Keep every request bound to the active principal, tenant, project and private
workspace. A proposal list may remain available with no loaded file revision;
creation requires an authorized complete committed source revision.

Starting a proposal snapshots the observed committed file revision. Present
requirements and design choices from its complete manifest, deduplicating exact
artifact identity while retaining named path aliases. Reject inconsistent aliases;
allow one artifact to serve both documents. Add no MIME or purpose restriction,
raw artifact-ID entry, history picker or document parsing. Collect one to one
hundred distinct acceptance IDs in explicit order, each one to 512 Unicode scalar
values, without NUL or unpaired surrogates. Preserve literal values and order;
never silently trim, sort, deduplicate or normalize the declarations. Review the
source revision, document choices and acceptance IDs before saving. A subsequently
observed workspace head does not retarget the pinned proposal. The existing
backend permits retained historical sources; choosing a new source is an explicit
new review, unavailable while the prior submission is unresolved.

Submit the existing create_specification_revision operation with exactly
source_revision_id, requirements_artifact_id, design_artifact_id and acceptance_ids.
Use one original transport key and the existing current contract/CSRF/session
checks. Validate the 201 receipt against the exact scope and source, server-issued
bounded identity, revision one, draft state, the single
SPECIFICATION_READINESS_UNASSESSED blocker, ordered acceptance IDs, both selected
document hashes and the complete semantic digest already defined above. Reuse the
existing canonical JSON digest helper over the frozen trusted source facts. Declare
the existing 201 Location header in OpenAPI and validate its exact workspace
specifications collection URI using the existing backend's fully quoted path
components. It is not a specification detail route. A receipt confirms only this
immutable proposal; it updates neither workspace input head nor accepted
specification head and never establishes current or accepted configuration.

Add one workspace-specification kind to the existing session creation marker.
Its conservative principal/tenant/project scope pauses new proposals in every
workspace of that project while an outcome is unknown. Keep one mounted original
body, key and advertised retry window; the session marker stores no body or
document content. Retry only the exact original intent explicitly, while its
server-advertised window and current authority permit. Never retry automatically,
invent a deadline, substitute a fresh key or reconstruct a retry after remount.
A lost or invalid response remains uncertain. Similar list entries, absent rows,
head changes, refreshes or a later denied retry cannot settle it; only the exact
validated original receipt resolves prior uncertainty. A first definitive rejection
may release its marker only under the existing documented admission semantics.
Preserve the marker across navigation and access refresh; clear protected local
state and abort work on teardown, and clear session markers on logout/disposal.
Fence late responses by the existing session epoch and operation identity. File
publication remains independent because this proposal retains an immutable source.

List immutable proposal summaries with the existing bounded collection pagination.
Show identity, source revision, document digests, ordered acceptance IDs and the
unassessed draft status. The current DTO omits original artifact/file references;
do not infer their exact named selections from hashes, offer editing of saved
proposals or claim round-trip reconstruction. Keep cached pages, continuation
cursors and rendered protected values scoped to current authority. Unknown
outcome recovery is separate from listing. No readiness, acceptance, Run,
activation, deployment or execution control belongs to this increment.

Add SpecificationRevisionCreate, SpecificationRevision and
SpecificationRevisionPage as three explicit runtime-validation roots, preserving
all prior independent closures and acceptance inventories. The existing API and
domain DTOs remain authoritative; only the existing response header declaration
changes the public route typing. Contract-backed frontend checks may use an
explicit frozen pending backend candidate. Native and browser proof require the
independently accepted migration-17 backend and a fresh coherent combined snapshot;
partial backend qualification cannot support a complete feature claim.

#### Explicit specification readiness and accepted head

Use one immutable final assessment per immutable proposal. Preview and form
preparation create no assessment. An explicit final submission freezes the review,
including blockers; correcting a blocked or mistaken review requires a new
proposal, which may reuse the same pinned documents. Do not add assessment
sequences, a current-review registry, an issue tracker, an AI judge or an engine.
Content hashes and scanner success establish integrity, not semantic readiness.

##### Bounded document profile

The initial aep-markdown-review-v1 profile supports a self-contained requirements
and design pair: two committed UTF-8 Markdown documents, each at most 1048576
bytes. Reject invalid UTF-8, NUL and submitted unpaired surrogates. Preserve raw
bytes and line endings; anchors are half-open offsets into original UTF-8 bytes.
Never execute content, follow links or import the repository acceptance catalogue.
This profile does not certify the entire extracted AEP design package merely
because its markers parse; unresolved external normative dependencies block it.

Outside fenced code, structural lines have zero to three leading ASCII spaces,
no indentation tabs and optional trailing ASCII spaces. Markers occupy whole
lines. Recognized malformed marker prefixes block readiness. Requirements use
paired REQUIREMENT markers with exact status, priority and type attributes;
features use paired FEATURE markers with exact reqs, status, delivery, priority
and version attributes. Reject unknown or duplicate attributes, nested blocks,
mismatched or unclosed markers and duplicate IDs. Attribute values are ASCII
[A-Za-z0-9_.-]{1,128}, except the typed comma-separated reqs list and version.
Authored status/delivery labels confer no product readiness or delivery authority.

REQ-, FEAT- and AC- identifiers have their respective prefix followed by one or
more ASCII alphanumeric segments separated by hyphens, with total length at most
128. Version is canonical positive decimal at most 9007199254740991. The reqs
attribute is a nonempty comma-separated list of unique existing requirement IDs,
with no interior whitespace. Every block has exactly one matching level-three
heading of the form ID: title; titles are nonempty and at most 256 Unicode scalars.

Fences open with at least three identical backticks or tildes and zero to three
leading spaces. Backtick opening information strings contain no backticks. A
closing fence uses the same character, at least the opening length and trailing
spaces only. Ignore nested openings inside a fence; an unclosed fence blocks
readiness. A section ends at the next ATX heading of any level or block closure.
Allow at most one level-four Acceptance Criteria section per requirement and one
each Selected Option and Alternatives Considered per feature. Required sections
are nonempty for included scope. Under Acceptance Criteria, an AC definition is
a bullet beginning with AC-ID: nonempty text; continuation ends at the next
heading, bullet/numbered list item or block closure. An AC-looking definition
elsewhere blocks readiness. IDs are globally unique within their kind.

Extract at most 100 requirements, 100 features and 512 AC definitions. The server
derives requirement-to-feature references and AC ownership; callers never submit
a parallel graph. This profile does not parse Markdown links or classify prose
references. Full document hashes and anchored human review retain their context.
Human review must declare unresolved external normative dependencies, including
links and plain-text references; informational links cannot supply definitions.
Do not add a general Markdown/link parser or a link-syntax readiness gate.

##### Preview and final review routes

Under the existing scoped specification-detail route, add GET readiness-preview,
and POST/GET readiness-assessment. Preview requires exact expected_revision and
digest query parameters; reject duplicate or unknown parameters. It returns the
profile, proposal/source identities, extracted inventory, machine blockers and
preview_digest. Bound the complete response to 1 MiB; overflow returns 413, not a
partial inventory. Display titles/definition excerpts are at most 256 scalars and
explicitly identified as excerpts; full documents use existing authorized reads.

The closed final command contains expected_revision, digest, preview_digest,
dispositions, questions, external_normative_dependencies and review_statement.
Every extracted requirement has exactly one disposition: included; deferred or
rejected with nonempty rationale; or superseded with nonempty rationale and
unique replacement requirement IDs. Questions have unique IDs matching
`[A-Za-z0-9][A-Za-z0-9_-]{0,127}`, text, anchors and nullable answer containing text
and anchors. Dependencies contain nonempty description and anchors. The nonempty
review statement and anchors explicitly attest review of included scope,
completeness, decisions, assumptions and self-contained acceptance definitions.

An anchor has document requirements or design and exact safe-integer start_byte
and end_byte, with 0 <= start < end <= original length and both offsets on UTF-8
boundaries. Every anchor array is nonempty. Record its source digest and exact
anchored-byte SHA256. Bound final command bytes to 64 KiB, dispositions to 100,
questions plus dependencies to 64, total anchors to 64 and narrative fields to
2048 Unicode scalars. Reject overflows without trimming; reject NUL and unpaired
surrogates in every submitted text field. Clients cannot submit authoritative
ready/state, blockers, reviewer identities or verification results.

Readiness requires every included requirement to have at least one feature and
AC definition, with supporting features containing the required design sections.
The proposal's selected acceptance-ID set must equal ALL ACs belonging to included
requirements and contain at most 100 IDs; retain its original order. Reject
dangling replacements, self-reference and cycles; every supersession chain must
terminate at included requirements. Missing coverage, unresolved questions,
declared external normative dependencies and machine structural errors block
readiness. Human semantic judgment is recorded explicitly; it is not independent
test evidence or deterministic proof of semantic completeness.

##### Integrity and access

Preview and a new final assessment require project.workspaces.read plus
project.specifications.read; assessment also requires project.specifications.write.
Preserve private workspace and source access. Use the existing verified-version
transfer/spool owner for exact bounded document reads outside database locks,
with its normal slots and cleanup. Recompute extraction and preview identity;
recheck current permissions and exact source pins after I/O, after admission
advisory waits and before persistence. Historical assessment replay checks the
same current operation permissions before receipt lookup but performs no new
object-store read. A stored assessment GET requires specification read and
private object/source rights, with no content I/O. Absence cannot settle an
uncertain POST. Acceptance retains specification accept plus private object/source
rights and performs database-only work.

Use existing canonical_json and SHA256 for identities, without coercion or floats.
Preview digest binds exactly profile, proposal, source, inventory and
machine_blocking_codes. Proposal contains exact tenant/project/workspace scope,
specification ID, revision and semantic digest. Source is the complete existing
source_identity object, including manifest/document pins and ordered acceptance
IDs. Inventory contains parsed requirements, features and ACs in document and
byte order, with identities, references, section identities, original anchors and
complete-source-span hashes. Blocker codes are unique and sorted. Exclude excerpts,
authorization state, timestamps and the preview digest itself.

Assessment digest binds exactly profile, assessment_id, proposal, preview_digest,
review, blocking_codes, reviewer and created_at. Review preserves the complete
validated final command's semantic arrays and their order, excluding transport
retry fields and duplicate optimistic guards. Reviewer is server-derived tenant
and principal. Created_at is server UTC ISO8601 with microseconds and Z. Exclude
the assessment digest itself. Persist canonical preview bytes with the assessment
so original provenance remains recoverable without a second mutable registry.
POST and GET return the compact semantic assessment and its digest, excluding the
stored preview. Bound the complete response to 128 KiB. POST returns 201 and the
canonical assessment-detail Location; GET returns 200. Existing authorized
preview/document reads retain human inspection without repeating the inventory
in every assessment response.

##### Storage and acceptance

Migration 23 adds immutable assessment and acceptance facts with scoped proposal
foreign keys, forced tenant/project/private-workspace RLS, narrow runtime grants
and a unique assessment constraint per proposal. Preserve migration17's immutable
draft rows. A unique final-assessment conflict is checked only for new production;
exact authenticated original-key replay still returns the historical result.
Concurrent distinct keys create exactly one assessment and atomic existing
receipt/audit/outbox records. No assessment changes authorization epochs or
input-revision heads.

Project public state from facts: no assessment is draft with the existing
unassessed blocker; blocked assessment remains draft with derived blockers; clear
assessment is ready; the current accepted baseline is accepted and a previously
accepted replacement is superseded. Do not add a blocked enum or mutate the
original proposal row. An assessment binds proposal ID as well as content digest,
so identical pinned documents in a new proposal cannot alias an older review.

Extend existing SpecificationAccept with readiness_assessment_id and
readiness_assessment_digest. Check current acceptance permission and source rights
before historical admission lookup. For a new operation, require the exact unique
clear assessment, candidate revision/digest and nullable expected accepted head.
Under existing workspace locking, append acceptance facts, update the accepted
head and commit the existing audit/outbox/receipt atomically. A fresh acceptance
key for any previously accepted candidate, including a superseded one, conflicts
and cannot rewind the head. Exact original-key replay remains historical. No new
assessment is permitted after acceptance. Acceptance grants no Run or execution
authority and never marks implementation or verification delivery complete.

##### Ownership and proof

Keep pure bounded extraction, anchors, semantic review checks and canonical
identities in cloud_workspaces/specification_readiness.py. The existing application
service owns specification_assessments.py, its migration23 module and narrow
specification projection/API/migration wiring. Update existing schema/OpenAPI
owners and generated consumers consistently; add no parallel client or framework.
An independent parser worker owns only that pure module and its unit tests; a
service worker consumes the frozen interface and owns persistence/contracts.
Root retains canonical documentation and serial shared-file integration.

Verify exact-byte/fence/marker/anchor bounds, complete selected-AC coverage,
disposition cycles, stale previews, unresolved questions/dependencies and blocked
final review correction through a new proposal. Native proof uses actual uploaded
documents through preview, explicit final review and acceptance; it covers duplicate
assessment races, source/authority loss, exact replay without object reads,
concurrent accepted-head CAS, rollback and unchanged input heads. Separate local
static/API proof from browser, Run and deployed qualification. This contract is
implemented at the service and acceptance boundaries described in the delivery
evidence below; browser and full-workspace qualification remain separate.

The pure two-file readiness parser is integrated after independent review of 43
artifacts and 1,100 unchanged source entries. All 139 distinct cases pass, with
Ruff, formatting and scoped type checks. A retained memory-amplification control
fails on the earlier parser and passes after streaming physical lines, enforcing
cumulative AC limits before further facts, and bounding duplicate sections while
preserving blockers and full source hashes. Tests include 1 MiB documents and
large AC/duplicate-section inputs. This proves local extraction/review identity
behavior, not API persistence, native uploaded-document acceptance or UI delivery.

#### Specification readiness and acceptance controls

Extend the existing workspace Specifications panel after the readiness service
and shared contracts are accepted. Reuse the current workspace scope, session
client, proposal list, pinned-file downloads and metadata owner. Add no route,
review framework, persistent draft storage or automatic acceptance.

##### Current projections and explicit workflow

The existing list adapter must accept legitimate draft, ready, accepted and
superseded projections. Validate identity, immutable proposal/source pins and
state/blocker consistency without requiring every current record to be unassessed.
Historical create receipts retain their operation-specific draft/unassessed
validation; a current list result is not an original admission receipt. Replace
unconditional Draft labels with the authoritative current projection.

Select a proposal and explicitly load its exact readiness preview using its
revision and digest. Bind the response to the same tenant/project/workspace,
proposal and source identity. Display requirement/feature/AC identities, title
excerpts, named sections and blocking findings. Mark excerpts clearly and retain
authorized access to both exact pinned source documents; excerpts alone are not
the complete specification. Render untrusted text as text, never executable HTML.

Resolve source_revision_id through the existing revision GET and match both
preview document file/artifact/SHA pins to that exact complete manifest. Reuse
bounded verified downloads and existing object-URL cleanup. The current Files
head or a digest-only match cannot substitute for an older pinned source; show
unavailable source access explicitly instead of silently selecting another file.

Selection also reads the existing readiness-assessment GET: proposal and preview
DTOs contain no stored assessment identity. Render an existing assessment read-only
and use only its exact clear ID/digest for acceptance. A 404 denotes no readable
stored assessment and never settles an uncertain POST. A ready or blocked list
projection does not authorize a second final review.

Present an unselected disposition for each requirement. The user chooses included,
deferred, rejected or superseded and supplies the contract's rationale and
replacement selections. Do not preselect inclusion or manufacture attestation
text. Provide bounded editors for questions, nullable answers and external
normative dependencies, plus the explicit human review statement. Preserve the
user's order and enforce the existing command/count/text limits without trimming.

Anchor selectors use the preview's named requirement, feature, AC and section
facts. Display readable IDs/titles and translate chosen facts to their exact
document and byte ranges internally. Do not ask users to type offsets, invent
anchors, infer that every Markdown link is normative, or add a general document
parser. Binding and semantic digest production remain server-owned; retain the
exact returned identities and preview digest for final submission.

Anchor choices bind document identity and exact byte span, not ID alone: blocked
previews can contain duplicate IDs. When no server-named anchor exists, disable
final submission, explain the structural correction and return explicitly to
new-proposal creation. Do not fabricate an anchor to make the form submittable.

Preview and form editing make no durable assessment. Before explicit final submit,
explain that the assessment is immutable and a blocked or mistaken review requires
a new proposal, which may reuse the same pinned documents. Require a deliberate
confirmation of that consequence. Show the stored assessment and blockers after
acknowledgement. Correction returns to the existing proposal-creation workflow;
it never silently resubmits a final review or creates a replacement proposal.

Offer Accept specification separately for a current ready proposal with its exact
clear assessment ID/digest. Refresh authoritative workspace metadata before a new
accept command and use its nullable accepted-head CAS alongside the proposal
revision/digest. A stale head produces a visible conflict and fresh read; it does
not silently rebase and resend. Never accept automatically after final review.
After an acknowledged acceptance, refresh metadata and the proposal list to show
the current accepted and superseded projections. Acceptance grants no Run,
execution or implementation-completion authority.

##### Authority, receipts and uncertainty

Preview requires workspace-read and specification-read; final submission also
requires specification-write; acceptance requires specification-accept and
current private workspace/source rights. Thread acceptance permission through
WorkspaceMetadata and WorkspaceFiles rather than deriving it from write access.
Server checks remain authoritative and late responses from another scope are
discarded. Authority loss, logout and unmount clear sensitive form/navigation
state using the existing lifecycle behavior.

Use the existing workspace-specification uncertainty registry and a closed
create/assess/accept pending-command union. Retain the exact original body, key
and retry window only in the mounted owner. Block new mutations while an outcome
is uncertain. List, preview, stored-assessment reads, denials and absence never
settle an uncertain command. Do not persist bodies/keys or reconstruct a pending
command on remount. Only an exact operation receipt acknowledges its command.

Assessment POST returns 201 with its canonical assessment-detail Location;
accept returns 201 with the existing specifications-collection Location. Check
actual HTTP status, operation-specific Location and exact identity/digest/body
bindings. Historical receipt acknowledgement is separate from present readiness
or accepted-head eligibility; subsequent reads show current state. A retry never
adopts a newer preview, assessment, proposal or accepted head implicitly.

##### Ownership and proof

One shared-contract owner adds the four runtime roots SpecificationReadinessPreview,
SpecificationReadinessAssessmentCreate, SpecificationReadinessAssessment and
SpecificationAccept, preserving existing roots and their historical corpora.
Regenerate API types, runtime schema and identity from the exact accepted combined
contracts. Preserve the already delivered authoritative SessionView changes.

The leaf owns WorkspaceSpecifications, its existing typed adapter and focused
tests/guide. Narrow WorkspaceMetadata/WorkspaceFiles plumbing carries acceptance
permission and a dedicated metadata-refresh callback; file publication callbacks
do not stand in for specification acceptance. Keep existing create controls and
their receipt validation intact.

Verify current-state versus historical-receipt validation, exact preview/source
bindings, named-anchor mapping, no default attestation, blocked-review correction,
permission combinations, stale-head conflict, exact retry and remount/logout
fences, and cross-workspace late-response rejection. Separate component proof,
actual uploaded-document API acceptance and browser qualification. The controls
are implemented with synthetic UI and separate API evidence below; combined
browser readiness/acceptance proof remains pending.

#### Test-First Success Criteria

- TDD-009: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Workspace metadata read APIs — 2026-12-04

The [workspace owner](development/cloud-workspaces.md) now implements the declared
membership and capability-selection GETs. Both preserve current read/content
authority and private owner isolation. They return exact stored membership and
the immutable capability revision selected by the workspace head, never the
highest available revision. Missing protected objects remain invisible; missing
required metadata for a visible object fails closed. Reads create no receipts,
journals, revisions, grants or epoch changes.

All 39 focused unit cases and scoped lint, formatting, type and documentation
checks pass; independent source/security review is clean. The first native trial
passes one criterion before an inherited blanket-update-denial assertion fails.
After correcting that oracle, the successor passes creation and RLS criteria,
then fails fixture setup for saved selections; eleven criteria remain unrun.
Both failures retain independent cleanup and unchanged-source evidence. The
INSERT-only saved-state successor passes two criteria, then reaches the membership
GET's correct status/body but fails its declared X-Request-ID assertion; eleven
criteria remain unrun. All 28 independent cleanup checks pass. The shared response
owner now emits a server-generated X-Request-ID after validation without reflecting
caller input. All 14 native successor criteria and a separate six-criterion
regression pass with independent cleanup; 107 focused unit cases also pass. These
new outcomes preserve the earlier failed trials. Sharing, selection mutation,
effective runtime capabilities, providers and complete slice qualification remain
separate.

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

Migration 10 and the cloud workspace service implement private empty metadata
creation, bounded listing and detail reads through the existing API. Metadata,
owner membership and initial capability selection commit atomically with admission
and audit/outbox. The inline browser panel now creates, lists and inspects this metadata.
See the [workspace guide](development/cloud-workspaces.md).

#### Verification Evidence

Thirty-one real HTTPS/PostgreSQL workspace cases and 33 adjacent cases pass.
Independent SQL verifies initial state, isolation, current-authority replay,
atomic rollback and migration. A controlled logout/admission race failed for both
creation and replay before the exclusive authorization guard repair; both now
pass. Review found no remaining confirmed finding. These trials establish local metadata behavior;
sharing, lifecycle, execution, deployed service and full CW acceptance remain
unqualified. Separate file API evidence follows below.

The workspace frontend increment passes the full 600-case suite and 177 independent
contract-parity cases. A final test-fixture type correction is followed by 41
workspace cases and a successful type/build check; production bytes stayed fixed
through review. After the authentication lock-order correction, a separate frozen
production frontend passed a real local HTTPS/API/PostgreSQL browser trial for
create, list, detail and reload with explicit project selection. Independent
read-only SQL confirmed one exact initial workspace, membership, capability
selection, receipt, audit/outbox, unchanged authorization epochs and no execution
commands. Narrow layout and empty browser storage checks passed; owned cleanup
was independently verified. Two earlier harness failures remain retained. Static
assets used the fixture API origin; deployed ingress, external identity and full
accessibility are outside this proof.

The private file API is now integrated with migration 13, durable upload/resource
journals, immutable manifest revisions and committed downloads. Migration 14 and
the model credential routes remain wired in the combined application. Publication
commits manifest bytes, exact references, head CAS, charges and receipt/audit
atomically without an object-store write. Exact positive no-send and terminal
cleanup observations settle only their owned resources; unknown outcomes retain
reservations. See the [private file API guide](development/private-workspace-uploads.md).

The selected local HTTPS/PostgreSQL/object-store/scanner workflow verifies two
files, two revisions, reload, pagination, exact downloads and independent quota,
receipt and no-object-store-write observations. Five native cases and 54 focused
manifest/spool cases pass on the preceding candidate. The final no-send repair
has seven focused PostgreSQL/resource checks and an actual native concurrent
completion replay; historical receipts and the single scan intent remain exact.
A separate controlled-scanner HTTPS test observes a lost scanning response,
fresh status read and explicit fresh-key completion without another scan start;
that controlled adapter does not qualify the native scanner. The final installed
wheel matches all 16 workspace modules. After serial integration, all 57 combined
manifest/spool, upload authorization and model migration/project-route checks
pass. Independent source, artifact and merged-wiring reviews are clean. This
qualifies the selected local API paths, not a full final native-suite rerun,
Files panel, deployed service, provider or complete workspace lifecycle.

The existing session owner now supports metadata-only model/upload outcomes and
bounded binary transfer with current scope, epoch cancellation and exact download
length/digest verification. It retains original upload identity and bounded
completion keys; only an acknowledged or fresh observed matching state permits
explicit completion reconciliation. All 76 session tests, 256 independent
consumer guards/parity checks and two generator cases pass. The 100 original
runtime definitions remain unchanged with 12 exact additions. These shared
prerequisites are separate from the leaf UI and browser acceptance.

The Files panel is integrated with the existing workspace metadata view and
session owner. It validates text uploads, observes readiness, reviews the complete
manifest, publishes with current-head CAS and verifies committed downloads.
An exact historical receipt settles its original command; a fresh authorized
workspace head and complete immutable revision establish the current view and
next editor base. Failed refresh keeps editing paused. Successful initial,
manual and post-save observations update the parent through the same epoch guard.
Ready uploads alone do not publish files or accept a specification.

The reviewed preceding frontend passes 881 cases and a production build. The
final parent-refresh correction passes 100 affected cases, type checking,
formatting and component lint. Independent review verifies all final source and
evidence bindings; the preceding full-suite/build results are not relabeled as
the final source. Historical-receipt, invalid Unicode and parent-refresh negative
controls are retained. Actual combined browser/API/storage qualification remains
separate and pending; sharing, execution and deployed service remain unqualified.

The shared specification UI prerequisites are integrated: one closed session
creation kind, the existing create response's collection Location, and three
runtime roots. The original 128 runtime definitions remain intact, with exactly
131 after addition. The original 1,218 generated members and 25 additions remain;
only one further reviewed header member changes, with 1,196 unchanged members and
22 exact reviewed changes. Only three affected protected input pins are updated.

Independent source and evidence review verifies 12 contribution paths, 70 artifacts
and the frozen 1,066-file source. Initial focused checks pass 221 frontend and
177 Python parity cases. After restoring the original JSON escape convention,
12 affected generator cases, 34 driver cases and all 17 parser cases pass; the
180 generator cases filtered by that final selection are not new executions.
Three stale positive parser counts were corrected; original negative controls
remain unchanged. Types, generation, lint, formatting and closure checks pass.
These shared prerequisites do not alone establish proposal delivery. The
separately verified API and UI increments are recorded below; combined browser
qualification remains pending. The shared transport also returns the observed HTTP status
on every successful JSON, empty-body and download response. Six retained negative
controls demonstrate the former omission; all 90 affected transport checks pass,
with types, lint, format and independent two-file/evidence review. Error behavior
is unchanged. The leaf enforces exact HTTP 201 before resolving its marker; this shared
correction alone does not qualify the UI workflow.

#### Specification proposal delivery evidence

The migration-17 proposal API and Files-panel controls are integrated. The API
stores immutable unassessed drafts over trusted committed documents, with current
private-workspace authority and atomic retry/audit/outbox records. The UI selects
an exact saved source, preserves ordered declarations and validates an exact
HTTP 201 receipt. It never moves workspace heads or promotes readiness. See the
[API guide](development/workspace-specifications.md) and
[UI guide](development/workspace-specifications-ui.md).

Sixteen unit and 29 distinct fixture-ready HTTPS/PostgreSQL cases pass. A separate
actual workflow uploads and scans two files, publishes their manifest, creates,
replays and lists a proposal, and verifies immutable SQL postconditions. Passive
provider observation confirms no provider mutation during manifest/proposal
creation. Its eight canonical resource admissions and 14 exact cleanup checks
pass. Independent review verifies eight files, 232 evidence artifacts, 1,055
source entries and 113 source/wheel/installed package bindings. Earlier denied
or partially allocated trials and the harmless JUnit property warning remain
retained; no failed evidence is relabeled.

The separate combined migration 17/18/19 case passes in 6.27 seconds. The root
adds only the specification import/registration and migration import/call to the
current shared owners, preserving 18/19. Resulting bytes exactly match the
reviewed combined candidate and its dependency checks; this reuses that evidence
without claiming a new combined native execution.

The UI passes 135 focused cases plus types, generation, scoped lint, formatting
and Markdown. Independent review verifies nine files, 50 artifacts and a
1,071-file source reconstructed from original inputs and accepted shared overlays.
The retained initial six failures include two wrong-status product failures and
four fixture corrections. HTTP 200/202 cannot confirm a save; an explicit retry
retains the original body/key and needs the exact 201 receipt. Original Files and
metadata assertions remain intact. These synthetic frontend checks are separate
from native API proof; no combined browser trial, specification acceptance,
execution, deployed service or complete workspace qualification is claimed.

#### Readiness assessment and acceptance delivery evidence

The 19-file readiness API, 11-file shared contract increment and ten-file review
UI are integrated. Exact-byte preview, one immutable final assessment and fresh
accepted-head CAS use current workspace authority and original operation receipts.
A blocked assessment requires a new proposal. The UI keeps original command
uncertainty separate from current GET observations and refreshes parent metadata
without resending a confirmed acceptance.

The API passes 58 unit, 15 fixture-ready and one actual uploaded-document workflow.
The actual case uploads/scans two files, persists one assessment and publishes one
accepted head with zero execution commands. Historical replay makes no non-observer
S3 requests; the post-upload window performs no provider writes. Independent review
verifies 448 artifacts, exact 1,108 source entries, 129 source/wheel/installed files
and the runtime bindings. Eight heavy admissions and all 25 actual-trial cleanup
checks pass; the earlier fixture trial has its own 95 cleanup checks.

Shared prerequisites pass 55 focused checks while preserving historical corpora
and existing SessionView. The UI passes 194 synthetic cases, preserving all 135
original test definitions, with types, generation, lint and formatting. Independent
review verifies its 55 artifacts and 1,102 source entries. The retained metadata
recovery failure passes after explicit first-page refresh reads parent metadata
under the current epoch. No new POST or uncertainty settlement is introduced.

Lead integration preserves the reviewed shared interfaces and both route owners.
The combined source passes 573 selected Python and 194 UI cases plus types and
generation, with source unchanged across those checks. These do not relabel the
separate native candidates. Browser, execution, sharing and full workspace
qualification remain open; broader FEAT-009 delivery stays unassessed.

#### Frozen Files/specification-draft browser evidence

The original local workflow now passes an independently reviewed browser trial.
Forty-nine observed requests contain exactly ten writes, each with one HTTP 201
response and one finished event. Two actual uploads/scans, two manifest revisions
and one pinned unassessed draft are followed by reload and two exact-byte
downloads. Independent SQL/version observations and passive provider traces
confirm receipts, canonical manifests and zero publication-side provider mutations.

All 44 evidence artifacts are verified. Frozen source, installed runtime, product
and built assets remain unchanged; exact process, browser, container and protected
fixture cleanup is independently checked. Fourteen successful resource-admission
observations and 19 memory samples are retained. Earlier failed trials remain
preserved, with no intervention or weakened criteria in the passing trial. This
proves the original draft workflow only; newer readiness/assessment/acceptance UI,
execution, deployment and real-provider qualification remain separate.

<!-- /FEATURE: FEAT-009 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-010 reqs=REQ-010 status=ready delivery=unassessed priority=P0 version=6 -->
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

#### Private graph accounting prerequisite — 2026-12-06

The W-02 scoped prerequisite is a private participant in an already owned
PostgreSQL transaction. Migration 51 creates empty protected graph contexts and
immutable cumulative graph revisions. The runtime cannot issue contexts, alter
original policy, update history, or write counters. A future genuine Run owner
must supply its current authorization, configuration and resource checks in the
same outer transaction; this participant never admits a Run or grants execution.

A fixed database transition locks the exact scoped context, resolves identical
command replay, checks revision and original/current policy digests, and appends
only immutable task identities, assignment digests, groups and dependencies.
It retains every earlier task and edge across revisions. Iterative DAG validation
rejects cycles, unknown dependencies and lifetime/group/depth/revision bounds
under both original and current policy. Returned receipts are historical and
explicitly unqualified for runtime. No reservation, spend or uncertain counter
is reset or changed. No scheduler, queue, lease, result fence, Run route or
policy/context issuer is introduced by this prerequisite.

Native tests use explicitly synthetic protected predecessor contexts, concurrent
PostgreSQL transactions and independent database observations. They must verify
replay, CAS, rollback, stricter policy, immutable history, isolation, denied direct
writes and unchanged resource accounting. Migration tests cover empty upgrade,
late-fault rollback and retry. These trials do not qualify full DW-01, S027,
Run admission, dispatch or execution.

#### Test-First Success Criteria

- TDD-010: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### ASA and AEP API boundary amendment — 2026-12-04

The [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md) separates Case lifecycle from AEP execution. Ticket intake
and reopen create no Run. Preserve nullable current linkage, immutable historical
Case/generation references and one nonquiescent investigation slot per ticket.
The pending ASA command owns that slot before a Run is known. AEP admission owns
Run/snapshot/reservation/start-intent atomicity; ASA binds its returned identity
by expected generation and command. Lost replies and cancellation reconcile the
same semantic intent. Unknown work retains its slot and budget.

#### Repository workspace amendment — 2026-12-05

Use the [repository workspace contract](contracts/behavior/repository-workspaces.md)
for the existing repository transaction. Every independent writer, verifier and
integrator has separate mutable Git custody. Linked worktrees are task-local
checkouts inside private copies, not isolation across agents. Dependencies,
claims and resource admission determine parallel dispatch; one fenced owner
merges verified quiescent results and validates the exact combined tree before
CAS. Recovery preserves attempts, evidence, unknown effects and resource charges.
No new queue or orchestration service is selected.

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

The private [graph accounting participant](development/task-graphs.md) and empty
migration 51 are implemented. PostgreSQL owns immutable command replay, scoped
context locking, revision/policy checks, cumulative lifetime bounds and iterative
DAG validation. Runtime credentials cannot issue contexts or rewrite history;
receipts explicitly carry no execution authority. Original Run/configuration
issuance, current admission, queues, dispatch and full FEAT-010 remain unfinished.

#### Verification Evidence

Native PostgreSQL 18.6 tests use explicitly synthetic protected predecessors and
independent database observations. They verify concurrent replay/CAS and lifetime
admission retry, actual policy-lock contention, immutable task identities,
original/current ceilings, exact 10,000-task/100-group/40,000-edge bounds, depth
32, 100 revisions, rollback and isolated direct-SQL refusals. Existing consumed
and uncertain resource quantities remain unchanged across graph appends.

Migration checks preserve original saved authoring data across empty upgrade,
late-fault rollback and retry; existing historical migration fixtures preserve
their exact declared predecessor. These are local scoped proofs, not cloud
qualification, execution, full DW-01 or full SLICE-027 acceptance. Earlier failing
fixture trials remain retained separately from their corrected successful trials.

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
<!-- FEATURE: FEAT-012 reqs=REQ-012 status=ready delivery=unassessed priority=P0 version=16 -->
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

#### Repository workspace amendment — 2026-12-05

Select [repository workspaces](contracts/behavior/repository-workspaces.md) and
the accompanying [six-product research](contracts/research/repository-workspaces-2026-12-05.md).
Users register repositories through AEP and select explicit revisions, refs,
observed commits and inspect/propose modes for agent Runs. Trusted staging owns
credential-bearing fetches; agents get isolated source/worktrees and local
branches. Local acceptance, remote push/PR/merge and ASA ticket resolution remain
separate authorized outcomes.

The W-01 contract prerequisite now materializes bounded ref-preview inputs,
explicit Run repository selections, immutable manifests and exact checkout/result/
integration joins in all schema mirrors, OpenAPI, permission mappings, protocols,
fixtures and generated frontend types. Python and JavaScript reject duplicate
repository IDs and malformed refs, unsafe revisions and inconsistent inspect/propose
inputs. Canonical manifest validation also rejects object-format mismatches. Internal records remain closed and contain
opaque workspace identity rather than paths or credentials. Checkout cleanup
states are active, cleanup_pending, cleanup_unknown and removed; only the later
controller may perform their transitions after the required custody proof.

Implementation evidence: canonical schemas and ContractRegistry, the frontend
repository-contract validator and generator, and distributed synthetic predicates.
Focused verification covers 82 Python and 24 frontend cases, including real Git
ref spelling and the reproduced/fixed Unicode line-separator parity defect.
Historical generator closures and original API members remain separately bound.
These are local contract checks, not runtime source authority or admission proof.
Preview IO, immutable persistence, staging, task execution and integration remain
unavailable; no repository UI is exposed. W-04/W-06/W-08 retain their existing
owners, and no whole feature or recorded slice is completed. The initial profile
still requires rejection of unsupported filename/submodule/LFS cases before
runtime admission.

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

The native integration profile draft owner, migration and existing route mounts
are implemented as the bounded inert-draft increment described below. Provider
verification, source authorization, builds and publication remain open.

#### Verification Evidence

Source review and 61 unique unit cases cover the inert-draft owner. Native
database/HTTPS execution and broader GRA-01 qualification remain pending.

#### Native integration profile draft owner — W-01 boundary

Implement the four existing project-scoped native-profile metadata operations as
an inert application-database owner: create returns HTTP 201, revise returns 200,
and list/get return the existing profile and page schemas. Reads require current
`project.integrations.manage`; writes additionally require
`project.credentials.manage`. Preserve existing operation IDs and routes, including
`revise_nativeintegrationprofile`. Listing uses only existing limit/cursor inputs,
default 50 and maximum 100. Add no environment filter or history endpoint.

Create assigns a server profile ID and revision 1. Revision checks the exact
positive safe-integer expected revision, rejects successor overflow, preserves
tenant/project/environment ownership and appends an immutable revision before
advancing its head. Derive `state="draft"`, `qualification_evidence_ref=null` and
`configuration_review_evidence_ref=null` on every response. Callers cannot supply
identity, revision, digest, state or result evidence. Define configuration digest
as lowercase SHA-256 of RFC 8785 `canonical_json` over the complete ten-field
Create configuration, excluding `expected_revision` and server response fields.

A null connection permits unresolved target-definition and authentication-profile
references as explicitly unqualified draft intent. Introduce no registry, startup
setting, default authentication profile, provider lookup or credential resolution.
A nonnull connection must resolve through the current stored project owner to an
existing reserved CredentialConnection with identical tenant, project, environment,
target, authentication-profile ID and endpoint destination-binding ID. Its
integration-profile ID must equal this profile's server-owned ID. Preserve the
existing SSH-key and host-key metadata requirements when that transport and
authentication mode are selected. Never change or rebind the connection. The
ordinary sequence is create with null connection, reserve a connection against
the returned ID, then revise to attach it.

Preserve closed-object, unique-array, string and numeric bounds for Git, provider
API, OCI-registry and Helm-repository targets. Reject NUL, unpaired surrogates and
unsafe integers without trimming or coercion. Resource/operation allowlists,
endpoint IDs, concurrency and deadline remain bounded declarations, not resource
grants, qualified adapter capabilities, admitted capacity or authority for effects.

Reuse current session/project authorization, Origin/CSRF, contract identity,
strict single Idempotency-Key, bounded JSON parsing, threadpool transactions and
Domain.admitted. Authorize before historical receipt lookup. An exact authorized
retry returns its original response before new CAS or connection checks, without
another revision/event. Changed-body reuse conflicts; receipt expiry retains the
existing policy. Recheck wall-clock session expiry after lock waits and before
commit. Commit revision, head, metadata-only audit/outbox and receipt atomically;
failure rolls back all of them. Preserve forced tenant/project RLS, scoped
relational ownership, immutable history, byte-bounded pagination and unchanged
authorization epochs. Use the existing receipt response and canonical GET target;
add no public Location header requirement or OpenAPI change.

Use a private native_profiles owner with migration 24, immutable revision rows and
a current-head row. Root serially owns migration-number allocation and shared
API/migration integration. Database constraints bind stored configuration/digest,
scope, head/revision identity and attached-connection ownership. The four existing
routes already carry project identity; Domain.resource_project needs no change.
No schema, generated client, runtime root, dependency or custody change is needed.

Verify actual create-null, list/get, product connection reservation and revise-
attach with independent SQL observations of digest, history, head, receipt, audit
and outbox. Cover current permission loss, suspended project, cross-scope access,
session expiry after waits, foreign/mismatched connections, target/authentication
discrimination, malformed commands, same-key concurrency, historical replay after
a successor, conflicting body, single CAS winner, journal failure rollback,
restricted runtime SQL, repeat migration and bounded/foreign/stale pagination.
Profile operations must make zero provider/custody calls; distinguish ordinary
HTTPS login fixture setup from the product workflow.

This increment performs no Secret access, enrollment, provider verification,
activation, source authorization, build, publication or execution. Complete
authentication-profile allowlists, admitted adapter ceilings, repository/resource
joins and provider qualification remain later verification/activation obligations.
It supplies the native-profile portion of W-01/GRA-01, not full GRA-01 or complete
SLICE016 acceptance. Broader repository/build/effect delivery retains W-04 ownership.

The eight-file native-profile draft owner is integrated after independent source
and evidence review. All 61 unique unit cases and 21 actual database/HTTPS cases
pass on the frozen combined candidate. Independent SQL checks cover migration 24,
immutable scoped history and heads, current authority, exact replay, concurrent
CAS and atomic journals. Lint, function-body typing and Markdown pass. The pilot
and remaining cases have normal resource admission, active memory monitoring and
independently verified cleanup; earlier denied trials remain unexecuted evidence.
No provider or custody effects occurred. This qualifies the tested inert metadata
workflow only; provider behavior, activation and complete SLICE016 remain open.

#### Native integration draft WebUI — bounded authoring

Add one Native integration drafts panel beside the existing model configuration
draft panel in the shared ProductLanding. Use the current matched, nonsuspended
AEP project and session shell. ASA Support uses its dedicated ticket page and
does not mount this editor. Read access requires
`project.integrations.manage`; create and revise also require
`project.credentials.manage`. Reuse session epochs, access-loss teardown,
late-response rejection and existing memory-only unresolved-create tracking;
add only the native-profile creation kind to that owner.

Support listing, pagination, inspection, creation and revision through the four
existing routes. Show environment, profile ID, saved revision, configuration
digest and draft state. Edit the complete ten-field Create configuration with
typed bounded controls and explicit reference IDs. Do not trim or coerce submitted
strings, invent defaults for environment/target/authentication identities or add
a discovery registry. Keep the three forbidden security flags false. Explain
that references and operation/resource limits are unqualified declarations.

Create with a null connection and show the assigned server profile ID. Revision
may attach an existing reserved connection by explicit ID; the server owns all
scope, target, authentication and destination joins. Preserve environment identity
after creation. Expose no enrollment, credential value, verification, activation,
source-access, build, publication or execution control.

Freeze body, key and expected revision for each command. Confirm create only from
an exact valid HTTP 201 and revise only from an exact valid HTTP 200; validate the
complete returned configuration, scope, identity and derived draft fields. Keep
the original saved revision result separate from a fresh read of the current
head. Historical receipt replay must not replace a newer current revision.
A conflict requires explicit refresh/review and a new command, never an automatic
rebase or retry with changed content.

Permit exact retries only within the advertised retry window. Preserve unresolved
create state across SPA navigation under the existing memory-only owner. A full
reload loses original-command correlation and these routes provide no original-key
lookup: do not infer success from a matching list row or claim durable unknown-
create recovery. Existing authenticated session teardown rules remain unchanged.

Extend the existing generated runtime roots with the four native-profile DTO
roots and their exact schema closure. Preserve all prior roots, historical test
corpora and independent generator oracles. Existing generated API declarations,
route definitions and contract identity remain unchanged. Add no backend route,
dependency, settings framework or general form engine.

Verify strict schema bounds, permission combinations, scope/environment identity,
create/read/revise and pagination, stale CAS, historical replay after a successor,
corrupt receipts, expired retry windows, navigation and authorization changes.
Run generator parity, types and relevant session/model-panel regressions on frozen
candidates. Actual Playwright HTTPS/API/PostgreSQL authoring proof follows native
backend validation and a deliberately combined source/build. Independently verify
history/head/receipts and unchanged provider/custody/authorization state; declare
lost-response fault trials separately. UI simulation does not qualify the native
backend, provider access or complete SLICE016.

The six-file shared contract contribution is integrated. Four new roots add six
canonical definitions, taking the runtime closure from 137 to 143 while preserving
all prior definitions, API declarations and contract identity. Independent review
verifies 137 distinct contract/oracle cases, generated-output checks, typing,
lint and formatting. Historical corpora and comparator counts remain unchanged.
This is shared contract proof; UI/browser qualification remains separate.

The ten-file native draft UI is integrated after independent source/security,
154-artifact test review and 151-artifact build review. All 309 test executions
pass, including 138 uniquely named native cases. There are 302 distinct display
labels because an unchanged foundation test reuses its name across eight rows.
Type, lint, format and Markdown checks pass, as does the production TypeScript/Vite
build on the exact combined UI/shared-contract candidate. The session-refresh
availability defect is repaired. Only an initial definitive revision rejection
allows explicit correction at the same head; ambiguous retries remain unresolved.
The failed npm configuration setup and denied build are retained. The ordinary
local HTTPS/Playwright/PostgreSQL workflow now passes independent final review:
two UI writes create a null-connection draft and revision two; a separately
declared API reservation supplies an inert connection; a fresh second window
attaches it through the UI as revision three. All 56 requests complete, with
exactly three profile POSTs. Independent SQL verifies canonical configuration
digests, immutable history, head, receipts, audit/outbox and unchanged named
authority/custody effects. Nine allocation checks and 18 memory observations
are normal; the monitor joins and all 17 independent cleanup checks pass.
Current preparation is bound by 22 inert controls; earlier missing preparation
snapshots remain explicitly unavailable. This qualifies the declared ordinary
local flow only, not credential enrollment, external providers, activation,
negative paths, deployment or complete SLICE016.

#### Never-active native integration profile disablement — selected local contribution

Implement the existing disable_nativeintegrationprofile command with exact
positive safe-integer expected_revision and both current project.integrations.manage
and project.credentials.manage permissions. Only the installed immutable draft
owner is supported: migration 24 admits draft projections with null qualification
and review evidence and has no enrollment/dispatch writer. Migration 41 must
validate that predecessor invariant; do not classify arbitrary legacy active or
unknown resources as never active. Active-resource/queued-dispatch enforcement
and in-flight reconciliation remain unqualified.

Persist a separate immutable disable fence and succeeded AdminOperation without
rewriting configuration bytes, digest, revision, connection or earlier history.
Bind the fence to the exact owned head/revision, original actor and matching
metadata-only audit/outbox pair. Commit all effects with the original-key receipt
before HTTP 202 and canonical tenant administration-operation Location. SQL
immutability, exact journal integrity and head/revision guards make the fence
sticky: refuse later revisions and delete/recreate/reenable attempts until a
separately implemented enable owner exists. No provider, credential, enrollment
or external I/O occurs. Current configuration GET/list projects disabled state;
exact historical save replay keeps its original immutable draft response.

Implement only this operation kind in the existing tenant administration-status
route. Resolve the immutable stored project through a tenant-and-originating-actor
scoped selector, then reauthorize that project and both originating permissions
before reading or returning the operation. Full fence reads/writes retain forced
project RLS; a same-actor tenant-only lookup may resolve the stored owner but never
bypass public current-project checks. Other kinds remain unsupported. Recheck
current actor/permissions and real expiry after command/admission locks and before
commit. Exact original-key replay returns historical status without repeated
effects; stale/fresh duplicate commands conflict.

Expose reviewed disablement in the existing native-profile draft panel. Review
saved identity/environment/revision/digest and credential/history retention,
excluding unsaved edits. Validate the complete bound succeeded AdminOperation,
202 and exact canonical Location; explicit status refresh never resends. Share
native-profile uncertainty with create/revise/disable across navigation. Keep
body/key only in the mounted editor, preserve the original server retry window
and invalidate retry access on page lifecycle changes. Fence old reads and query
deduplication before installing/refreshing a confirmed disabled projection; it
cannot reopen from a stale same-revision draft. Disabled profiles remain readable
and never expose a fresh revision or disable control.

Verify real HTTP/PostgreSQL create/reserve/revise/disable/read/list/status,
independent unchanged immutable/connection history, both race orders, exact retry,
either-permission loss, originating actor/tenant/project isolation, session expiry
while waiting, SQL guards and atomic populated migration rollback/reapplication.
Run focused UI/contract tests and a frozen browser review/disable/status trial.
This contributes to SLICE-162 without completing its larger inventory, SLICE-161,
W-07 prerequisites, active dispatch, provider or deployment acceptance.

Local source now implements this never-active contribution with M41, the bound
operation-status reader and reviewed native draft UI. Negative-first checks
reproduced and repaired privileged journal rewriting, mismatched outbox inserts,
noncanonical URL encoding, lost revision uncertainty after navigation and retry
deadline extension. Hidden noninert predecessors refuse migration without
rewriting their history; populated upgrade, rollback and repeat application pass.
The expanded backend run has 42 passing cases plus a fixture teardown failure
caused by a second actor login inside the no-custody-I/O observation window.
Moving actor setup before that window passes the isolated regression; retain the
original failed run. All 36 migration alignment checks pass. The full frontend
suite passes 2,535 tests; type, production build, lint, format and generated-schema
checks pass with existing bundle-size/control-regex warnings. Scoped reviews find
no remaining confirmed backend or UI defects.

A frozen 1,504-file production-build browser trial passes ordinary synthetic-
issuer login, explicit project selection, saved-candidate review and keyboard
confirmation. Exactly one UI command returns 202 with the bound terminal operation;
status GET returns that immutable operation without resending. Independent SQL
proves one fence, audit/outbox pair and receipt, unchanged configuration/head,
connection/identity and authorization histories, and no effects after fresh
revision/disable commands return 409. Unsaved form limits are excluded. The 390px
view has no horizontal overflow, Web Storage or page errors. The exact browser
context, API, database container, volumes and directories are closed and verified
absent. The initial deep-link reload needed explicit project selection before any
command; this setup correction is retained. This is local persistence/UI proof,
not active-runtime, provider, recovery, deployment or full SLICE-162 acceptance.

Native profile attachment must also honor the never-enrolled connection disconnect
fence selected in FEAT-001, at both service and SQL revision admission. Serialize
against disconnect and reject a disconnected reservation without modifying earlier
configuration or connection history. This does not qualify active native execution.

The implemented migration-42 reservation fence is verified through service and
SQL attachment races in both winner orders. A frozen local browser trial also
rejects an otherwise matching native-profile attachment after disconnection,
without rewriting earlier profile or connection history. This supplements the
selected local draft owner; it does not qualify active Git consumers or W-07.

<!-- /FEATURE: FEAT-012 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-013 reqs=REQ-013 status=ready delivery=unassessed priority=P0 version=9 -->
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

#### Quarantine upload selection — 2026-12-06

The [quarantine API](development/extension-quarantine.md) implements the existing
project `tools/uploads` and tenant `foundation/uploads` operations, which
accept an inert raw ZIP stream of at most 50 MiB. They return only the existing
`ExtensionUploadReceipt`; an upload confers no validation, installation or
execution authority. Current scoped permission, session, CSRF and contract
identity are checked before reading and again at publication and retry.

One installation-wide PostgreSQL pool pins its protected physical storage
binding and finite byte, object and transfer limits. All scopes share that pool;
neither a configuration alias nor restart creates a new budget. Configuration
identity excludes rotating credentials but cannot otherwise change in place.
Migration 46 owns accounting through fixed database transitions. The runtime
cannot update counters or configuration directly. Attempts have exact null-safe
parent scope; deferred constraints retain the object charge while custody-bearing
attempts remain active. Historical metadata retries still require bounded
transfer capacity after the original object is collected.
Admission reserves the full 50 MiB and an object slot before receiving bytes;
the conservative charge remains until positively proven cleanup. Transfers have
separate durable slots and a 600-second deadline. Crashes never free capacity
merely because a deadline passed. Original expiry is fixed at 24 hours and marks
collection eligibility, not proof of deletion. Persisted retry tombstones keep
their original identity and expiry; bounded failed admissions cannot be resumed
with different bytes.

A private sealed spool is hashed before one conditional PUT. The durable
dispatch fence precedes remote I/O. A success receipt requires the exact
non-null object version and an independent bounded GET verifying metadata,
length and SHA-256. An uncertain write is never resent; recovery may establish
custody without settling the remote writer. Such a row stays charged and cannot
be collected. Completed retries consume bounded transfer capacity, hash the
supplied body and compare the immutable identity before returning the receipt.
Concurrent active retries fail without another write. No unsupported status
resource is invented: optional Location and Retry-After headers are omitted.

An opportunistic collector operates only in the caller's currently authorized
scope. Under row locks it fences consumption before deleting an expired,
unreferenced, settled version. Exact version deletion plus independent absence
proof and local worker/spool cleanup precede a single capacity release. Unknown
writers, references, or unresolved attempts retain their charges. Automatic
recovery of crashed spool owners and cross-scope administrative collection are
not selected by this prerequisite; they cannot silently waive these fences.

Unbounded buffering, workspace quota reuse, retrying ambiguous writes, and
time-only reclamation were rejected because they violate custody or capacity
boundaries. Qualification must use actual HTTP, PostgreSQL and a versioned
object-store fixture for concurrency, revocation, retry, expiry and failure
cases, with injected faults clearly distinguished from native provider proof.
Complete extension inventory, dependency checks, validation/activation and the
W-06 journeys remain separate obligations; this selection does not close S057.

The current primary evidence is the [Nebius S3 compatibility contract](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility),
[versioning contract](https://docs.nebius.com/object-storage/buckets/versioning),
[PostgreSQL 18 row locking](https://www.postgresql.org/docs/18/explicit-locking.html)
and [Starlette streaming requests](https://www.starlette.dev/requests/).
Nebius documentation was retrieved through NebiusDocs. The Starlette request
page required built-in retrieval after Tavily extraction of its old URL failed.
These sources establish interface semantics, not qualification on Nebius.

#### Embedded-secret rejection — 2026-12-04

The [extension package validator](development/extension-package-validation.md)
now reuses the information-boundary scanner's single pure text rule for complete
bounded decoded metadata strings and expanded text files. It rejects existing
private-key markers and literal credential assignments, preserving the original
reference/placeholder exceptions. Those exceptions are syntax, not verified
secret-store references. Responses contain fixed error codes, not matched text.
No arbitrary encoded payload decoding or new detection policy is introduced.

Sixteen causal negative cases failed on the predecessor and pass after repair.
The final candidate passes 216 distinct affected unit cases and six actual
boundary CLI cases, with 70 existing test/helper functions unchanged. Scoped
lint, formatting, types and independent source/security review pass. These finite
rules do not establish comprehensive secret safety, installation authority or
runtime qualification; the earlier 152-case structural proof retains its basis.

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

The bounded instruction-only upload package validator described below is
implemented. Hosted installation, current-policy admission, active heads and
executable containment remain open.

#### Verification Evidence

The structural validator passes 152 distinct focused cases and quality checks.
This local evidence does not qualify hosted installation or runtime behavior.

#### Instruction-only upload package structure — W-01 boundary

Add one private structural validator accepting external ExtensionPackage JSON bytes
and one immutable ZIP byte string. This initial profile supports upload sources
only, with null source commit. Package artifact digest, source digest and every
component artifact digest must equal SHA-256 of the exact ZIP bytes. Every component
is an instruction-only SkillDefinition, shares one artifact ID equal to the upload
source reference, and declares null metadata source commit. These joins prove only
internal consistency, not authenticated upload ownership. Preserve independent
package/component version labels and unverified metadata/evidence declarations.
The external manifest is not an embedded self-hashing archive member.

Interpret SkillFile paths relative to the ZIP root. Each skill owns a disjoint
complete file subset; the union must equal the ZIP's complete regular-file set.
Reject duplicate ownership even when hashes agree. Each unique entrypoint must be
a declared file with final segment exactly SKILL.md. Hash actual raw file bytes
without Unicode or newline normalization. Require unique skill IDs and exact
in-package dependencies; reject missing/self references and cycles, and use lexical
skill-ID tie breaking for deterministic topological order. External tool-profile
requirements, execution profiles, executable skills and MCP/hook components are
unsupported and reject explicitly. Never silently drop components.

Freeze these private bounds: manifest 1 MiB, ZIP 8 MiB, total expanded content
16 MiB, each file 1 MiB, total files and file declarations 500, and path depth
16 segments. Retain the schema's component bounds. Accept ordinary single-disk
stored/deflated ZIP entries only; reject ZIP64, encryption, data descriptors,
comments, extra fields and unsupported flags. Reject directory entries, links,
devices, nonregular types, executable/special Unix mode bits and ambiguous paths.
Paths must use the existing ASCII schema, with no empty, dot, parent, absolute,
backslash, percent-escaped or trailing-slash segments; reject case-fold aliases.
Allow exact .md/.txt suffixes only, strict UTF-8 and no NUL or binary controls
apart from tab, CR and LF. Reject leading script shebangs. Do not interpret text
as instructions during validation, decode embedded payloads or execute any content.

Check bounds and local/central directory identity, sizes, offsets and nonoverlapping
coverage before decompression. Reject prepended/trailing material, hidden records
and filename truncation. Count actual streamed output, require complete compressed
stream consumption and CRC/hash agreement, and reject size mismatches or expansion
past bounds. Use Python's standard ZIP/compression tools with small bounded format
checks, no extraction, temporary files, network, general archive framework or new
dependency. Unsupported archive variants fail rather than taking a fallback path.

Return immutable structural observations: canonical manifest digest, exact carrier
digest, sorted file identities and deterministic skill order, with explicit scope
and `qualified_for_runtime=false`. Add no timestamp or self-digest. Uploaded text
remains untrusted. This result does not establish absence of secrets, authentic
provenance/evaluation evidence, upload scope, current policy, installation rights,
executable containment, activation or runtime readiness. No installation receipt,
active head or effective bundle is produced. Complete secret scanning and all
current-authority joins remain required at their later owning boundaries.

Verify real two-skill ZIP bytes, complete/disjoint inventory, entrypoints, forged
hashes, local/central disagreement, mode/type/path smuggling, malformed streams,
actual expansion limits, cycles and forbidden external tools. A synthetic
credential-looking string must not make structural success claim secret safety.
Verify inputs remain unchanged and failure errors contain no uploaded content.
This delivers a bounded precursor to hosted installation, not full SLICE015 or
W-01 installation/containment qualification.

The four-file structural validator is integrated after independent source/security
and 54-artifact review. All 152 distinct cases and final lint, formatting, typing
and Markdown checks pass. The earlier 144-case result is a subset, not additional
coverage. Exact source and all observed dependency payloads remain unchanged;
executed checks have normal admission and memory supervision. The retained
high-level ZIP-reader counterexample demonstrates why the validator checks full
compressed-stream consumption. Uploaded content is never extracted or executed.
These results establish local structural validation only, without installed-wheel,
hosted installation, secret-safety, authority or runtime qualification claims.

#### Selected extension-bundle candidate structure prerequisite

Add a private `inspect_bundle_candidate` that compares one immutable
EffectiveExtensionBundle JSON byte string with three independently supplied
selected-component JSON arrays: platform, mandatory tenant and project. Reuse the
existing flattened component schema for every array. A frozen private expectations
record supplies tenant/project IDs and tenant, project, policy and project-
authorization revisions. These are unverified structural inputs, not an
authenticated registry, active installation inventory or current-authority grant.

The selected profile supports only mandatory tenant components. Optional tenant
placement is not defined by the current three-tier contract and must reject
explicitly. Require the candidate to contain the exact disjoint union of selected
components, without additions, omissions or changes to artifact/version,
mandatory flag, eligible roles or dependencies. Bind the candidate scope and
exact integer revisions to the independent expectations. Keep all original
metadata untrusted and apply the existing shared metadata secret-pattern check.

Treat the middle identity segment as an opaque namespace: the current contract
does not establish equality with an owner ID or package namespace. Require the
leading scope segment to equal both component origin and its selected array;
reject duplicate identities and reserved-scope substitution. No short-name alias
resolution is supported. Neither names nor namespace consistency authenticate
ownership or artifact contents.

Resolve dependencies in the declared platform, mandatory-tenant, project order.
Reject missing/self dependencies, cycles and dependencies on a higher tier.
Platform and project components use lexical component-ID tie-breaking among
ready nodes. Preserve the independently supplied mandatory-tenant sequence
exactly; an incompatible dependency rejects rather than reorders that sequence.
This also preserves tenant hooks before project hooks. The candidate's order
must equal the resolved sequence; never repair it silently.

Bound each of the four byte strings to 1 MiB, their combined size to 4 MiB and
all selected components together to the existing 500-component ceiling. Retain
existing per-component 100-dependency/100-role limits and strict JSON bounds.
Check cancellation throughout bounded schema and graph work. This is cooperative
cancellation, not interruption of an individual synchronous JSON/schema call.
Use the existing canonical JSON implementation for detached content fingerprints.

No public EffectiveExtensionBundle digest-normalization rule currently exists.
Therefore preserve its declared bundle digest as unverified metadata and compute
a separate candidate-content SHA-256 over the complete canonical object,
including that declaration and timestamp. Fingerprint each selected array as
well. Do not remove fields, assert a self-digest convention, mint a new effective
bundle or claim artifact verification. Return frozen structural observations with
`qualified_for_runtime=false` and `declared_digest_verified=false` set locally.

Verify cross-tier shadows, scope/revision substitution, mandatory omission and
weakening, tenant sequence reversal, missing/cyclic/higher-tier dependencies,
deterministic ordering, strict limits/types, cancellation and immutable detached
results. This prerequisite produces no receipt, installation, active pointer,
context compiler, credential access or dispatch authority. Current-policy,
installation provenance, bundle-digest authentication, executable containment and
full S015 qualification remain with their later owners.

The candidate inspector passes 61 focused structural cases; together with the
existing package validator, all 243 selected cases pass. The actual sdist-built
wheel executes a three-tier inspection in an isolated installed environment and
preserves the exact runtime lock. Scoped lint, Markdown and independent source/
security review pass. The new content fingerprint does not authenticate the
declared bundle digest, artifacts or selected inventories. Positive installation,
current authority, effective publication and full S015 qualification remain open.

#### Project ZIP quarantine browser consumer — S096 component boundary

Add a project Tools upload panel using the existing raw ZIP quarantine POST and
ExtensionUploadReceipt. Gate it independently by current project.tools.install,
active access and the selected unsuspended project. Do not require agent-read
permission or add a foundation upload control to this project step. Show a
quarantined receipt, never validated, installed, activated or executable status.
Full EX-02 build/test/activation and S096 qualification remain open.

The session client owns one bounded retained File across SPA navigation, with a
separate extension-upload owner; file bytes never enter the metadata-only outcome
registry, query cache, local storage, logs or durable browser storage. Limit raw
input to 50 MiB and hash incrementally without extracting or interpreting ZIP
contents. Retain a scoped operation identity, original retry key, digest, size
and outcome. Bound remembered scope records to 64 and refuse new scope admission
at that ceiling instead of evicting unknown outcomes. Replace a confirmed record
only on a new explicit selection. Abort/clear the retained file on access
invalidation, actor/project changes, logout or disposal; preserve uncertain
metadata across access refresh and permit exact file reselection under restored
matching authority. Logout/disposal clears this client state consistently with
existing session behavior; no durable cross-reload recovery is claimed.

Explicit upload and same-upload retry use current CSRF and contract identity,
same-origin credentials, redirect rejection and the original file/key. Recheck
permission after asynchronous hashing and before every dispatch. A selected-file
or request owner outlives its editor, so navigation cannot produce a duplicate
attempt; settle a validated response against its exact original owner independently
of whether that editor remains mounted. Reject foreign, malformed or mismatched
receipts; compare tenant/project, digest, bytes, artifact identity and expiry.

There is no upload-status GET and no advertised retry window on a lost response.
Allow only explicit original-file/key reconciliation, with the backend enforcing
its immutable 24-hour identity; never infer a fresh allowance from timeout, 409,
503, missing retry headers or a malformed receipt. Do not automatically retry,
resubmit a remote PUT, generate a replacement key or claim a cleanup/refund.
Keep unresolved outcomes visible when matching access returns; another actor or
project must not see their receipt or retained bytes.

Qualify client/React behavior, the actual Playwright browser upload and native
API/PostgreSQL/versioned-object-store custody separately. Declare fixture identity,
configuration and permission setup, any response-loss intervention and independent
storage observations. This UI step supplies no installation or containment proof.

<!-- /FEATURE: FEAT-013 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-014 reqs=REQ-014 status=ready delivery=unassessed priority=P0 version=15 -->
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

The scoped tenant-administrator session-revocation command uses the existing
`revoke_access_user_sessions` endpoint and `AccessRevisionCommand`. Its exact
integer expected revision binds the target principal's current
`authorization_revision`; the receipt's `revision` is that incremented principal
revision and its `authorization_revision` is the resulting tenant fence. No new
counter, user status, grant or membership is introduced. Current
`tenant.access.manage`, tenant/user ownership and all ordinary mutation guards
precede admission and replay.

The tenant authorization write guard serializes against login and access
changes. The transaction locks target sessions before the target principal,
preserving the existing session/provider/principal order. A new command checks
the target revision, marks existing target sessions revoked, clears only their
sensitive-authentication proof, advances principal and tenant revisions, and
commits audit/outbox/denial plus the saved receipt atomically. A stale command
conflicts without effects. Exact replay precedes target CAS and revocation SQL,
so it cannot revoke sessions created by a later login. User suspension remains
independent. The original self-revoke may return its committed receipt; its
revoked cookie cannot authenticate another request. A fresh login of the same
principal may replay the saved result without revoking the new session. This
endpoint adds no replacement or cookie-clearing behavior.

Forward application migration 37 extends the existing tenant journals. Every
old event retains its existing validated predicate and a non-null group guard.
One disjoint closed branch permits a null group and non-null target user only
for `revoke_access_user_sessions`, binding tenant/user/resource identity,
principal/tenant revision deltas and the exact metadata keys. Direct event-key
foreign keys and null-safe exact delivery triggers retain audit/outbox/denial
integrity when group is null. Migration checks ownership, forced RLS and all
historical delivery matches under ordered locks; it rewrites no historical
records and grants no runtime update/delete privileges. Old shapes and corrupt
history remain fail-closed. The current owning migration transaction commits
the schema and its ledger together; no legacy API path is added.

Local proof requires real signed-issuer sessions, authenticated HTTP mutations,
independent PostgreSQL observations, exact retry/new-login behavior, self-revoke,
concurrency, current-authority rejection and rollback. Populated upgrade tests
retain old event bytes, validate new closed shapes, parent delivery, forced RLS
and append-only grants. These checks do not qualify upstream IdP logout,
Slack-link identity, distributed runtime termination, production recovery or
the full IAM-11/IAM-19/S033 obligations.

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

#### Credential staging implementation boundary — 2026-12-03

Implement the approved generic OIDC client-secret staging and metadata-only
reconciliation path defined by the [owning contract](contracts/behavior/human-access-and-federation.md#credential-staging-and-reconciliation).
Use one credential journal and one nullable candidate attempt pointer; preserve
active login and immutable history. Pre-body preflight is read-only. Allocate
only after bounded valid input and locked authority/fence checks. Commit the
single accepted-to-uncertain dispatch CAS before external Secret I/O. Use the
existing exclusive tenant authorization guard for short admission, dispatch and
finalization transactions, with fresh expiry checks after lock waits; ambiguous
commit cannot dispatch, and post-dispatch 404 cannot authorize another send.

Add the tenant generation reconciliation POST with existing
AccessRevisionCommand and FederationCredentialMetadata. expected_revision always
compares the current candidate; original ingestion revision independently fences
attachment. GET/list remain database-only; detail GET and duplicate/outstanding
upload advertise the unresolved generation through Location. Any current manager
may reconcile, but cannot rebase the original actor/session and authorization
fences. Authenticate recovered Secret bytes with an operation-bound HMAC under
existing protected server custody. Keep failed/uncertain generations and inactive
orphans; no deletion, lease, engine, provider test or activation is introduced.

Prove invalid/partial input has no journal effect, concurrent first uploads admit
one generation, delayed send loses a reconciler's pre-dispatch CAS, ambiguous
POST/commit does not resend, recovered bytes must match HMAC, and expiry,
revocation, recovery or candidate changes prevent attachment. Test metadata-only
reload discovery across candidate edits, current-head reconciliation CAS, no
secret exposure and unchanged active authentication through HTTP and independent
SQL/custody observations. This clarifies the accepted design; implementation and
full federation qualification remain pending.

#### Tenant federation Web administration boundary

Expose existing-connection administration in tenant-scoped Settings under the
current federation permission. Preserve approved profile selection when editing;
profile discovery, guided creation, test, activation and platform recovery remain
pending. Reuse the authenticated session client's single request/abort/epoch owner
for bounded response action metadata and exact tenant/provider Location checks.
Reject JSON-mutation redirects, preserving the separate logout contract.

Credential submission is one-shot: clear the input and retain only safe outcome
metadata, never the model editor's body-bearing retry record. Unknown completion
requires refreshed authoritative detail and explicit metadata reconciliation;
absence is not proof of quiescence. Use current candidate revision even for an
older unresolved generation. Scope/access changes discard protected state and
late responses. Extend the generated runtime schema with the existing federation
and AccessRevisionCommand roots, keeping the independent Python inventory aligned.

Test no-access and foreign-scope paths, validated/foreign recovery hints,
redirect refusal, lost responses, old-generation/current-head reconciliation,
no secret retention/replay, and teardown races. Browser trials use Playwright;
synthetic API proof and actual backend integration remain distinct.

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

#### Lost upload response recovery

Retain only the opaque original upload key in session-owned UI metadata. The
read-only operation lookup at
`GET /v1/tenants/{tenant_id}/access/identity-providers/{id}/credentials/operations/{operation_key}`
requires current tenant federation permission and selects the exact retained
journal record by session tenant/principal, provider and validated original key.
Return existing credential metadata and its matching generation action hint,
including terminal or older operations, without Secret IO or state transitions.
Unknown/foreign-principal keys return `404` meaning not observed; this cannot
prove writer quiescence or permit resubmission. Lookup is implemented with the
scoped local proof recorded below. Generic detail hints never correlate an
unknown original key. Correlated terminal metadata may clear its local marker,
then fresh detail supplies the current candidate projection. Reconciliation of
an old operation never overwrites that projection. Existing unresolved hints
remain available to other current administrators. No new storage or retry engine.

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
nullable-client drafts remain inert. Migration 9 adds a metadata-only credential
journal and candidate attempt pointer, one immutable Secret dispatch and explicit
reconciliation. Original authority and operation-bound HMAC fences protect final
custody; audit/outbox outcomes commit atomically. Connection testing, activation
and live policy reload remain pending. See the
[federation draft guide](development/federation-drafts.md).
The deployment fixture now consumes credential location metadata only. See the
[local login guide](development/oidc-login.md). Broader federation, recovery and
production obligations remain incomplete.

The metadata-only GET keyed by the original upload identity recovers an exact
actor/tenant/provider operation, including terminal or older generations, without
Secret IO. A missing result is not absence or permission to resubmit. Tenant
Settings now edits existing candidates and stages/reconciles credentials through
one session-owned request envelope. The browser clears secret inputs before
submission and retains only an opaque operation marker on uncertainty. Exact
correlation resolves that marker; refreshed detail owns the current candidate.
No profile creation, provider test or activation UI is claimed.

#### Verification Evidence

The sixth separately frozen local login candidate passes all 82 stages,
including 3,095 inherited backend tests, 22 frontend tests, 66 deployment tests,
33 inherited real-network cases and all 51 original login runtime cases.
Its 890-file source inventory, HEAD and index remained unchanged; owned jobs,
containers, networks, images and the internal snapshot were cleaned up.
This source predates the later credential and UI increments. Earlier failures,
original historical producer bytes and all 669 case mappings remain retained;
the [development handoff](development/current-status.md) records fixture repairs.

A later frozen 949-file candidate containing the final session-lock repair and
model-configuration backend passes the original 51 real-network login runtime
cases again: all mandatory cases pass with no missing, skipped or intervened
results. The canonical focused runner completes all 17 stages; independent review
verifies the 83 indexed artifacts, source bytes/modes and exact owned-resource
cleanup. Combined with the earlier full lane and affected 107-case authentication
regression proof, this closes the local OIDC-01 foundation acceptance gap. It is
not a new 82-stage run or external-provider, deployment or complete IAM proof.

Credential staging separately passes 50 focused HTTPS/PostgreSQL cases and
612 adjacent unit/auth cases. Tests cover admission, concurrent reconciliation,
lost responses, ambiguous commits, delayed writers, actual recovered-byte HMAC,
revocation, expiry, forced isolation and atomic audit/outbox/receipt rollback.
Independent security/concurrency review found no remaining confirmed finding.
Custody uses a local HTTP transport double; live Secret storage, external-provider
qualification, certificate staging, platform recovery and activation remain open.
The exact original-operation-key lookup separately passes 14 HTTPS/PostgreSQL
cases, including actual committed staging with a lost response, foreign-principal
non-disclosure, old-generation lookup, no custody IO and expiry after a held lock.
The three original lost-response cases failed before the route was implemented.
Frontend recovery passes 191 focused cases plus both independent schema-closure
checks, with type/build/lint checks and clean review. A synthetic API Playwright
trial observes one save, one secret submission, lost-response blocking across
navigation, one exact-key lookup, cleared input, keyboard order, a 390px layout
and sign-out. This UI trial is separate from backend/database proof.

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

The local tenant session-revocation owner and forward migration 37 are now
implemented. The original real HTTP negative control returned unavailable.
After implementation, 42 combined session/tenant-role cases passed, followed by
the final 18 session cases covering current permission removal, foreign users,
normal mutation prerequisites, self-revoke, replay after new login, distinct-key
and same-key concurrency, rollback and two independent HTTPS API processes.
The initial second-process origin and membership-revision fixture failures are
retained; their corrected trials pass without product changes.

All 17 migration/journal cases pass, including populated history preservation,
transaction rollback, repeatability, hidden cross-tenant corruption refusal,
closed user-event constraints, null-group parent matching and runtime append-only
privileges. Six older-schema and combined-migration regressions also pass; their
fixtures explicitly hold later migration 37 out until their declared upgrade.
The actual sdist-built wheel imports both new owners and preserves its runtime
lock; this smoke does not execute the installed HTTP/database workflow. Scoped
lint, formatting, Markdown, diff and independent code/security review pass.
The user-directory projection, upstream IdP logout, Slack identity and broader
IAM/runtime/production qualification remain open.

#### Server-owned browser idle expiry — 2026-12-06

Login and sensitive rotation now create a tenant-qualified idle deadline
atomically with the new session. The deadline is bounded by 30 minutes and the
original one-hour/token-expiry lease. Implemented authenticated browser requests
record activity once, without changing identity validation, creation metadata,
permissions or MFA freshness. Current-authority observations, repeated checks
inside a request, streaming Accept requests and unavailable routes do not renew
activity. Future SSE transport remains a separate implementation obligation.

A short transaction on the existing pooled connection serializes activity
before the application transaction. It checks database wall time after lock
waits, cannot revive expired state, and releases its activity lock before
command/resource waits. Application authorization and final idle expiry are
checked again. Existing logout, rotation and independent-request ordering are
preserved; recording authenticated activity does not grant operation access.

Forward migration 49 creates an empty forced-RLS table with a session foreign
key and deadline-only runtime update privilege. Historical session bytes are
preserved, with no manufactured activity backfill: existing sessions require
fresh login. Upgrade before starting the updated API; no legacy path is added.

The baseline HTTPS regression accepted a session missing idle evidence. After
implementation, 355 focused unit cases and 86 distinct HTTPS/PostgreSQL cases
pass across reconciled trials, including original issuance, absolute bounds,
two API owners, real lock waits, schema-48 upgrade, rollback/retry, atomic login,
tenant isolation, privileges and existing revocation concurrency. Test-fixture
and lock-oracle corrections are retained separately from earlier passing
product evidence; these counts are not one combined test execution. Deliberate
deadline aging is fixture setup, not a 30-minute wall-clock measurement.

This is scoped local source/runtime evidence. It does not qualify a selected
external provider's disablement propagation, SSE, deployment or full S090 and
OIDC-04. See the [idle-expiry guide](development/browser-session-idle.md).
FEAT-014 remains ready with unassessed full delivery.

<!-- /FEATURE: FEAT-014 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-015 reqs=REQ-015 status=ready delivery=unassessed priority=P0 version=57 -->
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

#### Project model configuration drafts — 2026-12-03

Implement the existing project model-configuration collection/detail GET and
create/revisions POST routes as inert synchronous metadata operations, with both
writes returning the existing HTTP 200 response. Reuse the application database,
current Domain session/mutation/admission and Page owners. Reads require current
project.models.read; writes require project.models.manage. No parallel operation
ledger, provider call, credential custody, validation, review or activation is added.

An optional immutable Settings.model_configuration_approvals input binds the full
startup DeploymentProfile SHA-256 to 1–256 unique exact tenant/project/environment/
provider-profile/model-profile/purpose tuples. Validate and detach both inputs at
startup. Missing approval input makes new writes unavailable after authorization;
malformed or mismatched supplied inputs reject startup. Saved drafts remain readable
under current read authority even when approvals are absent.

Resolve each approved model profile and its model-kind ServiceBinding uniquely. This first
slice permits general, code, investigation, decision, troubleshooting, judging,
review and verification purposes only, with responses/messages protocol and nonempty
runtime role eligibility. This is an authoring predicate; actual agent-role and
adapter qualification remain later admission work. Service, memory and scoring
purposes remain in the canonical enum but are not admitted by this first map.
Require exact provider_revision equality and explicit output/cost/deadline requests
within declared model-profile ceilings, with canonical finite integer bounds.
No model name, assignment role or provider name invents compatibility or authority.

Require a same-tenant/project ModelConnection with matching environment and provider
profile, connection_grant_id=null, locked head and exact immutable revision. The
current connection contains opaque credential identity and provider metadata, not
an endpoint/custody relationship. Separately pin the complete approved ServiceBinding
hash; do not claim that this establishes its credential destination. Persist only
nonsecret digests and metadata references, never its endpoint or SecretRefs.

Each immutable revision stores ProjectModelDraftSourcePins: approval_policy_sha256,
deployment_profile_sha256, connection_revision and effective_binding_sha256. The
effective-binding digest hashes canonical tenant_id, application_project_id,
environment_id, connection_id, credential_connection_id, provider_profile_id,
provider_metadata and service_binding_sha256. Connection display name and revision
are excluded from this binding digest. The candidate digest hashes canonical
{tenant_id, application_project_id, environment_id, settings, source_pins}; changed
admitted meaning cannot alias identical authored settings. Pins are server-owned,
never public request authority. Expected revision remains an independent CAS guard.

Revision additionally requires project.credentials.manage when the effective binding
changes. Persist that original transition classification with the immutable revision
and recheck it on receipt replay under current authority before commit/response.
Never infer replay authority from the current head or run this check only inside
the save callback: admitted receipts bypass that callback. Preserve an existing
active predecessor without changing its settings or granting a credential generation.

Migration 11 adds only project_model_configurations heads and append-only
project_model_revisions, with forced project RLS, composite scope keys, an exact
same-project connection-revision foreign key and atomic head/revision/retry effects.
New configurations have null active and credential pointers. Every new revision
remains draft/configuration_not_checked with no candidate credential generation;
an existing active revision pointer is preserved separately. No model/cache
readiness is inferred from startup input or a saved connection.

Correct unavailable capability DTOs narrowly: SupportedModelSettings permits null
max_output_tokens/settings_digest only while unavailable; PromptCacheOptionsView
permits null capability_digest only while unavailable. Qualified/ready/verified
not_applicable branches retain their non-null evidence constraints. This slice
returns unavailable with no options/defaults/recommendations and unknown fields
null; never substitute a configured ceiling or sentinel hash for observed support.
Align generated schemas and independent oracles explicitly for these three fields,
retaining all prior qualified/ready assertions and mandatory test identities.

Compared with a new configuration service, this reuses existing scoped persistence
and admission. Accepting arbitrary provider references or fabricated capabilities
would weaken the existing facade contract. The fixed stack and deterministic
business transitions remain unchanged. Test startup approval/digest isolation,
exact revision and declared bounds, all eight purposes and unsupported protocols,
foreign/tenant-grant denial, binding-change authority including downgraded replay
after later revisions, source-pin digest changes, CAS/concurrent retries/rollback,
RLS/immutability, unavailable versus qualified shapes, bounded pagination and no
provider/credential/execution effects. Complete this backend slice before a UI or
activation consumer. The bounded backend proof below does not complete IAM.

#### Tenant group membership administration — 2026-12-04

Implement the existing GET and POST tenant access/groups/{id}/members routes,
with their existing list_access_members and set_access_membership operation IDs,
AccessMembershipCommand, AccessMembershipPage and AccessMutationReceipt contracts.
Require current tenant.access.manage, exact tenant/session agreement and an existing
tenant-owned group. Project-owned and foreign groups are rejected. Operate only
on existing tenant principals; do not create an identity from email or add a
platform recovery, federation, custom-role or group-creation workflow.

Reuse Domain.session with authorization_write=true for mutations, the tenant guard,
current mutation/admission checks and the bounded Page owner. Validate exact finite
safe-integer expected_revision before receipt lookup. Preserve existing membership
CAS semantics: absent membership expects zero, removal of absence fails, and a
retained tombstone makes remove/re-add revisions monotonic. One logical command
atomically commits membership, affected principal state/revision, authorization
fences, audit/outbox/denial and idempotency receipt; replay checks current authority
and returns its original receipt without repeating any transition.

Migration 12 adds explicitly tenant-scoped audit, outbox, denial and membership
revision storage under the existing access owner, with tenant-qualified foreign
keys, forced tenant RLS and append-only runtime journal grants. Membership revision
records reference the existing tenant/group/user identities and permit only their
bounded monotonic update. Validate null project ownership under the tenant guard
before membership reads or changes. Preserve existing project journal constraints;
do not fabricate a project, weaken its non-null foreign keys, introduce another
service or route through unrelated feature audit tables.

Extend the existing access journal owner with an explicit tenant operation path.
Increment the tenant authorization revision once and affected project authorization
revisions for explicit project assignments on the changed group, using bounded
set-based SQL instead of an unbounded Python fanout. The public mutation receipt
reports the new tenant authorization revision. The tenant journal stores the exact
public AccessAuditEvent plus bounded tenant-scope metadata and affected user/group
identity. Its denial fence invalidates that user's tenant authority, including
project projections, without reconstructing old assignments from later state.
Do not emit one event per member or project. Existing project operations retain
their current schema and semantics.

Reuse principal access-state reconciliation: an awaiting-assignment principal may
become active only through a current explicit supported assignment; membership
administration never unsuspends a principal. Adding a member requires an eligible
existing principal and active identity provider. Removing a member must preserve
a usable tenant administrator and every affected project's usable administrator,
including indirect tenant-group project assignments. Use the current active
principal/provider and exact administrator-role predicates under the same tenant
guard. An unqualified local recovery route cannot satisfy this check. Tenant roles
never create implicit project-content access; preexisting explicit project grants
remain authoritative. Do not perform network operations under database locks.

Keep this in the existing access package, with minimal API/migration wiring.
Factor only genuinely shared membership/state/administrator helpers; do not build
a generic governance framework or change unrelated group/role endpoints. Compared
with making every project column nullable, explicit tenant-owned tables retain
existing project integrity and make the authority scope reviewable. New public
schemas, dependencies and a new UI are unnecessary for this backend increment.

Verify real HTTP/PostgreSQL add/remove/list, exact CAS/replay and monotonic
remove/re-add history; foreign/project group denial and project-admin denial;
awaiting activation versus suspension; direct and indirect last-admin protection
including concurrent removals; affected versus unrelated project revisions; current
authority after lock waits and revocation/logout/expiry before replay; full rollback
on receipt/audit/outbox failure; bounded cursor scope and non-owner forced RLS.
Retain all original project-access and authentication regressions. Existing groups,
provider configuration and initial administrators are declared fixture prerequisites;
product routes must perform every membership/epoch/receipt transition being tested.
This does not complete tenant bootstrap, local MFA, federation activation or IAM.

#### Project-owned group and role administration UI

Add a project-scoped Settings panel for the existing group and role-assignment
APIs. Require the selected tenant/project and current project.access.manage.
Discover named project-owned groups and built-in project roles through bounded,
authorization-bound lists; let administrators create or rename a group and grant
or revoke a discovered role. Validate every returned identity, ownership, revision
and receipt before updating the view. Show the role's permission summary before
an explicit grant or revoke, and retain the backend's last-administrator denial.
Label the scope Project-owned groups: these lists do not describe all inherited
or effective access. Membership, group deletion, tenant administration and custom
role authoring remain outside this first UI increment; do not substitute raw-ID
entry or fabricate a complete user directory.

Reuse the existing session transport, current epoch/teardown, query cache and
closed scoped command barrier in its creation registry for all four mutations.
Keep the original exact nonsecret command and key only
in the active editor for an explicit retry inside an observed valid retry window.
Never change a key to resolve an unknown outcome or infer a successful creation
from a matching group name. An unconfirmed command blocks new mutations across
navigation/access refresh when its original intent can no longer be replayed;
current read-only lists remain available. Only an exact validated receipt or a
proven no-effect denial resolves that command. Unknown, malformed and server-error
responses do not prove completion. Generic conflict responses do not identify a
particular last-administrator violation; explain the protection without claiming
an unobserved denial cause.
Full reload does not establish the previous command's outcome. Mutation Location
metadata is not a new GET-by-group-ID endpoint. After a confirmed command, refresh
current access and restart the bounded catalogs; prior authorization cursors and
receipts do not establish current membership or authority. Lost access clears
protected views and rejects late responses.

Use one new panel and a narrow contract adapter, the existing Settings navigation,
and additive runtime validator roots for only the consumed existing contracts.
No backend API, public DTO, dependency or state service is added. Keep shared
session changes limited to the existing closed creation-kind registry. Test
scope/permission denial, pagination and incomplete catalogs, exact safe revisions,
CAS conflict, original-key retry, unknown/remounted creation, role grant/revoke,
self-revocation, stale responses and receipt-versus-current-state separation.
A separate frozen Playwright trial should use the actual local API/PostgreSQL and
independent group, assignment, authorization and audit observations; component
HTTP doubles alone do not establish that integration.

#### Readable existing membership projection

Extend the closed AccessMembership response with only required display_name,
one to 512 Unicode characters, alongside its existing tenant, group, user and
revision fields. Both tenant and project membership readers join existing
membership rows to aep.principals by tenant_id and principal_id. Preserve current
authorization, identity-based pagination/order and membership revision. The
display name is current presentation metadata, never mutation or CAS authority;
duplicate names remain distinct by their existing opaque identities. A principal
rename updates this projection without changing the membership revision.

Existing suspended members and members of disabled identity providers remain
listed and removable under existing authorization. Do not filter them through
candidate eligibility or add a directory lookup, account/provider state fields,
email field, provider identifiers or migration. Display names may themselves
contain user-provided personal information and remain behind current access
administration permissions. Candidate/add eligibility stays unchanged.

Align ProjectMemberCandidate.display_name to the same 512-character bound already
accepted by login and AccessUser. Keep the search query bound of three to 120
characters and the existing result limit. Reject malformed response names rather
than truncate them. Update the three current domain-schema copies and generated
consumers through their existing owners; preserve historical fixtures and avoid
adding unused browser runtime roots.

Before integration, retain the failing long-name candidate regression and verify
exact 121- and 512-character output, closed response shapes, empty/over-bound
rejection, tenant-qualified joins, foreign-group denial, suspended/provider-disabled
existing members, duplicate names, continuation and rename-without-revision-change.
Read-only listing must leave authorization epochs and journals unchanged. This
backend projection prepares a later membership UI; the present Groups/Roles
panel remains limited to its declared scope.

#### Project group membership controls

Extend the existing project Groups and Roles panel with a Members section for
the selected validated project-owned group. Reuse the existing selected scope,
project.access.manage predicate and single parent command/retry owner for all
six actions: create, rename, grant, revoke, add member and remove member. A small
view component may separate rendering, but it must not introduce another mutation
coordinator, session registry or transport.

List named existing members through bounded forward pages. Use an explicit
literal candidate search of three to 120 Unicode characters and at most 20
results; the existing endpoint supplies currently eligible tenant identities.
This is neither a directory inventory nor proof of absence from the selected
group. Names may repeat; retain read-only opaque identity details beside names,
with no raw-ID entry or ID-only fallback. Existing suspended/provider-disabled
members remain named and removable. Do not add account/provider state fields,
tenant membership controls or lifecycle actions.

Add uses AccessMembershipCommand with member=true and expected_revision=0.
An existing membership outside the displayed page may conflict; never infer its
absence from partial discovery. Remove uses member=false and the exact selected
membership revision. Both commands POST the selected group's members path and
return AccessMutationReceipt whose resource_id is the group, with that exact
members Location. Add accepts a positive safe revision rather than requiring 1:
retained tombstones make a re-add revision greater than 1. Remove requires the
exact safe successor of its selected revision. Validate authorization_revision,
scope and scalar opaque identities. Correlate the user and requested membership
through the retained exact command/body/key; do not invent receipt fields absent
from the contract. A display-name change is not membership CAS authority.

Only a confirmed command resolves its own uncertainty barrier. Retain the
existing original-key/observed-window retry rules and conservative conflict,
unknown-outcome and remount behavior across all six actions. Read-only refreshes
never resolve a command. After success, refresh current access and restart the
catalogs/member page; do not infer current membership or effective permissions
from the historical receipt. Self-revocation clears protected views. Preserve
last-administrator protection without attributing a generic conflict to that
specific cause.

Bind member pages and candidate results to current scope, selected group and
cursor or literal query. Reset results, selected person and continuation state
on group/catalog/authorization change or teardown. Cancel owned reads and reject
late results from a prior group, search or epoch. Keep memory and concurrency
bounded through existing parent busy/working ownership and explicit forward
pagination; no full-directory scan or automatic command is needed.

Add only the AccessMembershipPage, AccessMembershipCommand and
ProjectMemberCandidatePage runtime roots and their required transitive membership
and candidate definitions. Preserve all 123 existing runtime definitions and
consumer inventories; the expected closure is 128 definitions. No backend route,
public DTO, dependency or persistence change is required.

Verify HTTP-double behavior for absent authority, group/query changes, partial
pages, duplicate and long Unicode names, exact add/remove bodies, tombstone
re-add receipts, malformed/foreign receipts and unsafe revisions, CAS conflict,
cross-action uncertainty, exact retries, stale responses and self-revocation.
Then use a separately declared frozen Playwright trial with actual API/PostgreSQL
for candidate selection, add/list/remove/re-add and revision growth. Independently
observe membership/tombstone records, exact receipts, audit/outbox and applicable
authorization epochs. Keep self-revocation/last-administrator and inactive-member
removal scenarios separately declared; no fixture may pre-satisfy their product
transitions. Component tests alone do not establish browser or deployed proof.

#### Tenant group and candidate discovery prerequisite

Implement the existing GET `/v1/tenants/{tenant_id}/access/groups` operation
`list_access_groups` for tenant-owned groups only. Use current tenant authority,
`tenant.access.manage`, tenant/session equality and the existing bounded Page
owner with a distinct tenant-access:groups collection. Return AccessGroupPage with
owner_scope.kind=tenant and required application_project_id=null. Default to 50
rows, allow 1–100, preserve forward cursor authority binding and exclude
project-owned groups.

Add GET `/v1/tenants/{tenant_id}/access/member-candidates` as
`list_tenant_member_candidates`. Require the same current tenant permission with
no selected project or project permission. Reuse the existing closed
ProjectMemberCandidatePage response: its two-field records are tenant identities,
not project ownership assertions. Preserve explicit literal name search of 3–120
Unicode characters and 1–20 results, default 20, deterministic ordering, active
identity providers and active/awaiting-assignment principals. Share only the
existing query parsing and eligible-principal SQL between the two scope owners;
project discovery continues to require its original project permission.

This bounded discovery is not a full directory, a membership-absence proof or an
account lifecycle operation. Existing inactive members remain visible in the
separate membership list. Do not fabricate last-login timestamps or expose the
broader unimplemented AccessUser inventory merely to select a named member.
Tenant group creation/deletion, role administration and effective-rights views
remain separate. No database migration, new service or credential input is needed.

Add the new operation to canonical OpenAPI and canonical/runtime human-access
mappings,
regenerate existing clients through their owner, and preserve original consumer
inventories with exact additive controls. Existing candidate schemas and runtime
roots are reused unchanged. Validate tenant-only administrators with no project,
project-only and cross-tenant denial, project-group exclusion, duplicate names,
bounds/Unicode/literal wildcard searches, duplicate or unknown query parameters,
inactive candidate exclusion, stale/cross-principal/cross-collection cursors and
unchanged project permissions. Actual HTTPS/PostgreSQL trials and independent
read-only postconditions must show successful discovery makes no membership,
authorization-epoch or journal changes. This is a prerequisite for the later
tenant membership UI, not complete IAM qualification.

#### Tenant discovery implementation evidence

Tenant group and candidate discovery is implemented with its original project
permission boundary preserved. Fourteen actual HTTPS/PostgreSQL cases and 459
focused Python/parity checks pass, plus three selected generated-client checks,
exact original consumer guards, type checking, formatting and lint. The shared
query parser now rejects NUL with 422; both former 500 results remain retained.
Two stale unit expectations were corrected to the previously implemented suspended
state and named-member behavior. Independent review verified all 15 changed files,
75 evidence artifacts and 1,038 source identities, including exact owned cleanup.
This proves bounded discovery; browser and complete IAM acceptance remain open.

#### Tenant membership interface increment

Expose `/t/:tenantId/settings/members` under FoundationPage, linked as
Settings · Tenant members. Require active current access, matching route/session
tenant and tenant.access.manage; no selected project or project permission is
required. TenantMembership owns tenant reads, selections and its two membership
commands. A small tenant-membership adapter validates tenant paths and ownership.
Extract only stateless member list/search/review presentation from ProjectAccess
into GroupMembersView; keep each scope's command controller and ownership checks
explicit. Reuse the existing session transport, command uncertainty registry and
pure shape/query validators. Do not introduce a generic controller or second ledger.

Tenant groups must carry owner_scope.kind=tenant with application_project_id=null.
Read groups and selected membership in bounded 50-row pages; use explicit literal
candidate search of 3–120 Unicode characters and at most 20 results. Display names
first with read-only identifiers to distinguish equal names. Do not accept raw
identifier input or treat a partial list as proof of membership absence. Existing
inactive members remain visible and removable through their current revisions.

Review add/remove intent against the selected named group and person. Add sends
expected revision zero; remove sends the selected membership revision. Validate
the group resource and exact tenant members Location in the receipt. An add can
return a positive revision beyond one after a tombstone; removal must return the
selected revision plus one. Historical receipts never become current rights or
membership state. After success, refresh current tenant authority and catalogs,
clear selection and require a fresh explicit selection before another command.

Foundation/session remains the sole access-refresh owner. Add an explicit
tenant-only refresh using bootstrap(null), publish the fresh session, and clear
or reconcile stale project selection without depending on its access. Propagate
refresh failure to the tenant controller; a swallowed refresh failure must not
be presented as current authorization. Preserve existing project refresh behavior.
This handles tenant membership changes that remove access to the selected project.

Extend both creationScope tenant branches with a distinct tenant-access kind.
Keep its principal/tenant marker independent of project selection and isolated
from tenant-model and project command markers. Preserve original body/key only in
the mounted editor and permit explicit retry solely within the server-observed
retry window. Reads, refreshes, catalog changes, conflicts or denied retries cannot
clear an earlier unknown send. Retain the uncertainty marker across navigation and
remount; without original intent and window, block new commands. No receipt lookup
or status endpoint is inferred. Abort/reject stale responses after group, query,
session epoch, permission or identity changes and clear drafts on teardown.

Validate tenant administrators without project access, unauthorized zero-request
behavior, foreign/project group rejection, duplicate names, bounded paging/search,
late epoch responses, exact original retries, unknown remounts, permission loss,
logout and self-affecting authority refresh. Rerun existing project membership
coverage for the stateless extraction and shared session changes. The backend
owner alone generates API/identity artifacts; the UI reuses existing runtime
roots. Component checks do not establish actual API/PostgreSQL/browser acceptance.
A separately frozen Playwright trial follows integration of the discovery backend.
Tenant group creation/deletion, role administration, full user inventory and
whole IAM qualification remain outside this increment.

#### Tenant membership interface implementation evidence

The tenant membership panel, shared stateless member presentation and tenant-only
Foundation refresh are integrated. All 1,135 frontend cases across 31 files pass,
including 216 focused tenant/project/session cases. Type checking, formatting,
lint and build pass with existing advisories. Independent review verified all
11 contribution files, the separately accepted 15-file backend dependency,
31 evidence artifacts and 1,044 source identities. These are component tests with
synthetic API responses; actual tenant browser qualification remains separate.

#### Tenant group creation and rename increment

Implement the already declared create_accessgroup and update_accessgroup POST
operations with their existing AccessGroupCreate/AccessGroupUpdate inputs and
AccessGroup outputs. Extend TenantAccess and the existing guarded tenant command
transaction/admission owner. Require current tenant.access.manage and exact
session/route tenant; rename must currently own a tenant group before receipt
replay. Use server-generated group identities, application_project_id=null and
revision one on creation. Rename requires exact integer CAS, safe successor bounds
and current tenant ownership; project/foreign groups remain unavailable. Validate
literal 1–512-character names as encodable Unicode without NUL before admission;
do not trim or normalize names. Reject invalid integer representations and unsafe
revision successors before receipt lookup. Return the exact tenant group Location
and explicit tenant owner_scope with application_project_id=null.
Bind the exact canonical Location header explicitly in both POST 200 OpenAPI
responses and regenerate their existing API consumers through the backend owner.
Quote each tenant/group path component independently before producing headers,
using the existing URI convention; raw Unicode must not fail after commit.
Use the same correct component quoting for existing tenant membership Locations
without changing membership authority, journal or revision semantics.

Each new successful command increments the tenant catalog authorization revision
once and writes one atomic audit event/outbox entry with its original admission
receipt. Replay returns that historical result without another increment or event.
Neither command changes memberships, assignments, principal/project authorization
revisions, last-administrator state or content access. Keep membership-specific
projection fencing unchanged; do not route catalog events through it.

Append migration 16 to extend the same tenant_access_audit and
tenant_access_outbox tables, preserving historical rows, forced tenant RLS,
append-only runtime grants, group identity/resource linkage and existing membership
checks. Only these two group operations may use SQL user_id=NULL; require explicit
JSON affected_user_id=null and changed_permissions=[] with closed catalog metadata.
Membership events retain nonnull affected users and their current metadata.
Catalog metadata uses only scope={kind:tenant}, group_id, affected_user_id=null,
previous_tenant_authorization_revision, tenant_authorization_revision and
authority_scope=tenant_catalog. Membership retains tenant_and_project_projections.
Require each complete closed branch to evaluate IS TRUE so missing JSON keys and
SQL NULL cannot satisfy it accidentally. Metadata cannot overlap public event keys
or claim principal/project fencing for catalog-only changes.

Nullable membership linkage cannot establish the catalog parent: add an always
nonnull tenant/event/group unique key and foreign key from outbox to audit. Retain
the existing membership-user linkage. A narrow insertion trigger also requires the
outbox payload to equal its parent's record plus metadata; validate historical
rows against that invariant before recording migration completion. Reuse migration
8's owner-only validation pattern: lock audit then outbox ACCESS EXCLUSIVE, retain
RLS enabled but temporarily remove FORCE for the checked migration owner, inspect
all historical rows with an existence/LEFT JOIN and IS DISTINCT FROM comparison,
then restore FORCE on both tables and verify RLS/constraint flags before the ledger
entry. Locks remain held through the existing outer transaction; any failure rolls
back all DDL. No runtime grant, policy, credential or intermediate commit changes.
Ordinary owner SELECT under FORCE RLS is insufficient historical validation.
Keep denial
and membership-tombstone tables unchanged. Reject inconsistent historical data
without rewriting evidence or silently relaxing constraints. This follows the
qualified [PostgreSQL 18 constraints](https://www.postgresql.org/docs/18/ddl-constraints.html)
and [insertion-trigger semantics](https://www.postgresql.org/docs/18/sql-createtrigger.html).

Verify create/discover/rename, exact replay and conflicting keys, concurrent CAS,
foreign/project ownership, authority lost while waiting or before replay, bounded
Unicode/numeric input, receipt/journal failure rollback, migration repeatability
and preservation of existing membership journals/denials. Direct restricted-role
SQL controls reject absent JSON fields, wrong null-user operations, foreign or
missing parents, mismatched group/event identities and divergent outbox payloads.
Read-only postconditions prove unchanged memberships/assignments and principal/
project epochs. Use actual HTTPS/PostgreSQL proof and preserve pre-fix evidence.
This increment adds no schema DTO, generated runtime root, service or ledger.
Deletion, role mutation and bootstrap remain separate. The corresponding group
editor is the bounded interface increment below.

#### Tenant group command implementation evidence

The existing tenant transaction owner now implements create and rename, with
migration 16 extending the same tenant audit/outbox tables. Independent review
verified all 16 contribution files, 81 evidence artifacts and 1,043 source inputs.
All 32 distinct local HTTPS/PostgreSQL cases pass, with two additional affected
migration-policy reruns. All 462 focused Python checks, three selected generated
consumer checks, exact consumer guards, generation, types and quality checks pass.
Retained failures include Unicode response construction after commit and an
incomplete SQL null-event check; both have owner repairs and passing controls.
Canonical Location headers are present for both group operations and existing
membership responses. Local evidence does not qualify browser behavior, deletion,
role administration, bootstrap or the wider IAM feature.

#### Tenant group editor increment

Extend the existing TenantMembership route and controller with create and rename;
retain Settings · Tenant members and the existing tenant-access command marker.
Use bounded name/review controls for a new group or the selected existing group.
Names are literal valid Unicode of 1–512 characters without NUL; preserve spaces
rather than normalize them. Clear drafts on selection or authority teardown.
No project selection or permission is required beyond current tenant.access.manage.

Replace only the adapter's membership-specific command shape with a closed union
of create, rename and membership intents. All four user actions share the same
pending intent, mounted original body/key/window, uncertainty marker and send/retry
owner. Do not add a generic controller, framework, transport or second registry.
An unknown create, rename, add or remove blocks every new action across reads,
refreshes and remounts; rejected retries cannot clear a prior unknown command.

Create sends {name} to the tenant group collection. Rename sends the literal name
and selected group expected_revision to the exact encoded group resource. Reuse
existing runtime AccessGroup/Create/Update definitions without adding DTOs or
runtime roots. Validate returned tenant/null-project ownership, exact name,
server-generated valid identity and revision one for creation; rename must match
the selected identity and advance its revision once. Require the exact encoded
tenant group Location. Historical replies resolve only their original intent;
bootstrap(null) plus fresh catalogs establish current access and current names.
Require a fresh selection before another change, retaining existing membership
receipt/revision behavior and current-authority refresh failure handling.

Limit edits to TenantMembership, its small adapter, their tests and the scoped
guide; shared session and GroupMembersView need no change. Verify literal names,
CAS and revision bounds, foreign/malformed receipts, exact Locations, historical
retry followed by a newer current name, cross-action uncertainty and original-key
retries, no-project authorization, permission loss and refresh failures. Preserve
all membership behavior. Backend ownership includes public response headers and
generated consumers; integrate that exact dependency before combined API/browser
acceptance. A local group editor does not prove deletion, role management or IAM
completion.

#### Tenant group editor implementation evidence

The five-file editor extension is integrated after its exact 16-file backend
dependency. Independent review verifies 55 artifacts and 1,049 source entries.
All 78 affected assertions pass: 51 component and 27 adapter cases, retaining
all 34 original membership assertions (31 distinct parameterized labels).
Generated-output checks and type checking pass on the combined source. Prior
lint, formatting and build checks cover identical UI production code, but that
build predates the backend contract-identity update and is not a combined browser
artifact. Actual browser qualification remains separate; no full-IAM claim is made.

#### Tenant-owned group role assignments

Implement the existing list_access_roles, list_tenant_role_assignments,
create_tenant_role_assignment and revoke_tenant_role_assignment operations.
Require current tenant.access.manage under the existing exclusive tenant guard;
this governance permission does not require project content rights. Discover only
release-defined built-in roles assignable at tenant or project scope, excluding
platform/custom roles. Assignment listing contains only tenant-owned groups.
Keep role scope distinct from group ownership: tenant-owned groups may receive
tenant roles with an explicit null project or project roles at one explicit
same-tenant project. Project-owned and foreign groups remain unavailable here.

Use current role scope/assignable_scopes and exact closed request DTOs. Reject
unknown/ineligible roles or scope mismatches; duplicate group/role/scope grants
conflict, including null project scope. Create generates an assignment ID and
revision one. Revoke requires an exact safe integer expected_revision and safe
successor, returning AccessMutationReceipt for the original assignment identity.
Preserve current authority and strict input admission before historical replay.
Create checks the current owned group before replay. Revoke resolves its live
assignment only inside first execution because successful revocation deletes that
row; an authorized exact replay returns the original receipt, never changes a
later regrant's distinct identity, and never reinstates a removed grant.

Before revocation, pin the assignment ID, group, role, exact project-or-null
scope and revision. Delete under the same guarded transaction, then ensure a
usable tenant administrator and, for a project assignment, a usable administrator
in that PINNED original project. Active principal plus active identity provider
is required. Do not rediscover affected projects only from surviving assignments.
Set-wise reconcile the group's current members and increment each affected
principal revision once, preserving suspended accounts. Memberships remain stable
under the tenant guard. Advance the tenant authorization revision once and only
the selected project revision once when project-scoped. Tenant-scoped changes do
not advance unrelated project revisions. Preserve existing membership and catalog
command semantics; avoid collecting unbounded user lists into application memory.

Extend the SAME tenant audit/outbox and denial tables through migration 19.
Assignment events use the two exact operation IDs above, resource_id=assignment_id,
selected role permissions and SQL user_id=NULL. Preserve existing closed membership
and catalog branches. The new metadata branch contains exactly scope={kind:tenant},
group_id, affected_user_id=null, previous_tenant_authorization_revision,
tenant_authorization_revision, authority_scope=tenant_role_assignment,
assignment_id, role_id, assignment_scope, previous_project_authorization_revision
and project_authorization_revision. Both project revisions are null for tenant
scope; for project scope they record the pinned project's actual predecessor and
successor. This bounded assignment-wide record avoids a fabricated affected user
or an unbounded event array. Revoke additionally commits one exact assignment
denial with that same event/payload; grants do not write a denial.

All complete closed SQL branches must evaluate IS TRUE. Add nonnull
tenant/event/group parent linkage and exact parent event+metadata equality to
assignment denials; nullable user linkage alone is insufficient. Keep the existing
outbox equality and foreign-key checks. Validate all historical audit/outbox/denial
rows with the checked migration owner, preserving old branches and records.
Lock audit then outbox then denials, temporarily remove FORCE only for owner
inspection while RLS stays enabled, restore and verify FORCE before recording
migration19. The existing outer transaction rolls back every DDL/data/ledger
effect on failure. Preserve append-only runtime grants, policies and tombstones.
Use the already qualified PostgreSQL18 constraints and row-security semantics.

Normalize only the three assignment operations' tenant path schemas and the revoke
assignment ID to the existing bounded string convention by removing their ASCII-only
pattern. Keep request/path validation strict for valid UTF-8 and NUL exclusion.
Declare canonical component-quoted Location headers on both POST200 responses,
using the exact assignment resource URI without inventing a detail GET route.
Regenerate existing API/identity consumers; admit only the exact two header-bearing
POST member changes in retained consumer guards. Removing path patterns does not
change the list operation generated member, which remains byte-identical. Preserve every original member,
addition and runtime root; do not replace inventories or widen approval.

Prove tenant/project role-scope combinations, discovery and stable pagination,
duplicate null/project grants, grant/revoke/new-ID regrant, exact historical replay,
current authority/expiry after waits, foreign/project-group denials, strict numeric
and Unicode handling, concurrent last-administrator races including inactive users
and providers, original-project fencing after deletion, principal reconciliation
without unsuspension, and journal/denial/receipt rollback. Exercise populated-history
migration rejection/rollback/repeat and restricted SQL negative controls, with
independent postconditions. Group deletion, custom-role CRUD, UI controls,
distributed delivery and whole-IAM qualification remain separate.

#### Tenant role backend implementation evidence

The 17-file role assignment API and migration 19 are integrated. Independent
review verified all contribution preimages, 71 artifacts and 1,053 frozen source
entries. All 43 distinct native cases pass: 30 command, five migration and eight
adjacent history cases, plus 465 Python and three selected generated-client cases.
Generation, types, scoped lint and formatting pass. Four actual invalid-key
failures exposed permissive inherited admission; the routes now require one
Idempotency-Key header in the declared alphabet before admission. Earlier failures
remain retained. The root preserves independent identity migration 18 and the
foundation-test input pin when combining the changes.

The 465 Python cases took 2.89 seconds under memory supervision and were classified
as light work; no heavy-work CPU admission is claimed for that run. Native
fixtures verified teardown; the worker also recorded no remaining owned processes.
The separate combined migration 17/18/19 case now passes with matching integrated
wiring; see FEAT-009. Browser, distributed delivery and complete IAM qualification
remain separate obligations.

#### Tenant membership browser evidence

A separately frozen local membership candidate passes the actual browser,
HTTPS API and PostgreSQL add/remove/re-add workflow. Three original mutations,
four same-cookie teammate session checks and four independent database snapshots
confirm revisions one/two/three, tenant and affected principal increments,
unchanged project revision, three receipts and audit/outbox pairs, and one denial.
Independent review verifies 48 artifacts, all 1,044 source files, 89 frontend
inputs, three assets and exact owned-resource cleanup. All four allocation guards
admitted the trial; the prior selector failure and resource denials remain retained.

This candidate predates the group editor and later role and identity changes.
It qualifies existing-group membership locally with a broader fixture
administrator; it does not establish minimum-role sufficiency, group editing,
corporate SSO, project content, deployment or whole-IAM acceptance.

#### Tenant role assignment controls

Extend the existing TenantMembership panel under a selected tenant-owned group.
Keep tenant.access.manage as the independent governance requirement. Use the
existing session transport, tenant adapter and tenant-access pending-outcome
owner. Grant and revoke join create, rename, add and remove in one closed command
union, so any uncertain command blocks all six actions and retains only its exact
original bytes/key while its retry opportunity remains valid.

Discover built-in roles and tenant-owned assignments through their existing
bounded APIs. Tenant-role grants send an explicit tenant scope with null project.
Project-role grants require an explicitly selected named same-tenant project
returned by the existing paged list_access_projects API. That endpoint returns all
projects for tenant.projects.manage and otherwise only visible projects; do not
infer that tenant.access.manage includes project discovery. The panel's target
selection must not select Foundation's content project or require project.view.
An empty or unavailable project catalog leaves tenant-scope controls usable and
explains why project-scope controls are unavailable. Never substitute raw ID entry
or broaden backend read authority.

Use forward pages of 50 and bounded retained name maps for group, role and project
joins. A page is not a complete inventory. Missing, foreign or unresolved named
records disable the affected action until current catalogs resolve them; never
auto-crawl every page. Scope and role are explicit in the review and assignment
list. Revoke pins the original assignment identity, group, role, project-or-null
scope and exact safe revision. Unknown/custom/platform roles and project-owned
groups remain ineligible.

Grant validates the full returned assignment against the reviewed group, role,
scope and tenant, plus a valid generated identity and revision one. Revoke checks
the original assignment receipt and exact successor. Both require the exact
component-encoded assignment Location, without inventing a detail GET or appending
the command suffix. Historical replies settle only their original command; they
cannot replace a later regrant's identity or establish current access. After a
confirmed command use bootstrap(null), reload current catalogs and require a fresh
group selection. Preserve permission-loss, refresh-failure and unknown-outcome
behavior; a generic conflict does not identify its cause.

Limit implementation to TenantMembership, its small tenant adapter, focused tests,
one stateless role view if helpful, and the scoped guide. Reuse existing generated
DTOs and session controls; no new route, dependency, cache service or permission.
Verify explicit scope independent of selected content project, restricted project
discovery, bounded unresolved joins, exact receipts and Unicode URLs, stale CAS,
historical replay/new-ID regrant, six-action uncertainty, permission loss and
refresh failures. Preserve existing membership/group behavior. Qualify browser
integration separately on the exact combined backend/frontend candidate.

#### Tenant role controls implementation evidence

The six-file tenant role UI extension is integrated into the existing panel.
Independent review verifies 37 artifacts and 1,060 source entries. All 110 distinct
focused assertions pass, retaining the original 78 membership/group assertions
and adding 32 role/discovery cases. Types, generation, scoped lint, formatting and
Markdown checks pass. Two retained failing continuation cases exposed old name
maps surviving a rejected page; the correction invalidates only the affected
catalog names and selection. The same cases pass within the 110 total.

The subsequent frozen production build and combined browser/API/PostgreSQL trial
pass. Nine original commands create and rename a group, grant a tenant role,
add/remove/re-add a member, revoke that role, then grant and revoke a project role.
Nineteen same-cookie teammate reads and ten independent snapshots over 56 tables
verify tenant epoch two to eleven, selected-project epoch one to three, six
principal increments, group revision two, membership/tombstone revision three,
nine receipts and audit/outbox pairs, and three denials. Independent review checks
45 artifacts, all 1,060 source files, 90 build inputs and three browser-served
assets. All four allocation checks admitted the trial; exact owned resources are
independently absent, without product-state cleanup intervention.

The existing bundle-size warning, earlier failed/denied trials and superseded
unexecuted group-editor build remain retained. No full frontend-suite rerun is
claimed. Earlier membership proof retains its older source boundary. This new
trial qualifies a local single-project workflow with a broad administrator;
minimum permissions, second-project isolation, last-administrator and suspension
behavior, corporate SSO, deployment and complete IAM remain unqualified.

#### Candidate-bound federation test producer

Implement only the existing tenant start_federation_test operation and its
callback producer. Activation, platform recovery, provider enrollment and new
authentication methods remain outside this increment. Initially support the
installed generic OIDC/client-secret path; reject unsupported or unqualified
profiles before provider I/O.

##### Persistence

Migration 20 adds one federation_tests table and nullable
identity_providers.current_test_id. Reuse oidc_transactions for encrypted callback
state and idempotency_requests for the original command receipt. The table is
needed because callback transactions are consumed/deleted and candidate revision
history is immutable; neither existing record can retain the durable result.

Each test owns immutable tenant/provider/test identity, candidate revision,
original administrator/session binding, complete authority/configuration
bindings, encrypted browser-retry material, start/deadline timestamps and a
monotonic internal outcome. Bind it by tenant-qualified FKs to provider,
candidate revision and initiating identity/session; use forced tenant RLS and
narrowly scoped runtime grants. A nullable public receipt is permitted only when
actual verified facts satisfy FederationTestReceipt.

The current-test pointer references the same tenant/provider. A newly admitted
test replaces that pointer; older attempts remain historical and cannot publish
current success. Candidate history remains immutable.

##### Start and replay

Require exactly one Idempotency-Key header matching ASCII
[A-Za-z0-9_-]{16,128}; reject duplicates and the broader punctuation accepted by
the general Domain helper. Authenticate current federation permission,
Origin/CSRF, contract identity, exact-integer input and recent sensitive proof
before original-key lookup. Look up an original receipt before candidate CAS,
profile/custody eligibility or discovery I/O. A historical reply does not depend
on current candidate eligibility. Freshness after the advisory wait and before
transaction exit must cover both replay and a new producer; Domain.admitted
does not call its producer on replay.

For a new attempt only, authorized bounded metadata discovery may occur outside
database guards. Reacquire the guards, recheck the key for a concurrent admitted
result and revalidate all current bindings before writing. Under the existing
tenant, session, provider ordering, capture:

- Candidate revision/digest and complete approved profile/metadata identity.
- Credential generation, protected location and custody binding.
- Initiating principal/session, authentication-provider identity/revision,
  principal/tenant authorization revisions and recovery generation.
- Exact issuer/client/directory/callback, nonce, PKCE verifier and deadlines.

Inside Domain.admitted, recheck freshness after its advisory wait. Atomically
insert the test, encrypted OIDC transaction, current-test pointer, existing
federation audit/outbox entries and command receipt. Retain the original candidate
revision links and bind each attempt to its event identities; record no secret
material. Perform a final freshness check before transaction exit.

The HTTP cookie cannot be atomic with the database. Persist its recovery material
encrypted in the same transaction; emit Set-Cookie only after commit. Use a
dedicated federation-test cookie with the existing secure host-only, HttpOnly and
callback-compatible SameSite attributes. Do not reuse the ordinary login cookie
or session/CSRF cookies. An eligible exact retry by the same original, currently
authorized session can recover its original browser binding without creating
another test. Both start and retry retain the original absolute cookie deadline;
neither can extend it.

Preserve the ordinary 24-hour command-receipt window. Replaying a superseded,
consumed or expired test returns its original historical FederationTestStart,
including original expiry, but does not restore its cookie, transaction or
current-test pointer. It never renews eligibility. Changed body/key scope follows
existing conflict semantics.

##### Callback

Authenticate and decrypt the stored transaction before selecting its
purpose-specific handler. Neither a query flag nor an active-provider lookup
selects federation testing. Preserve ordinary login/sensitive callback branches.

Authenticate the current callback request's session cookie and require the exact
original tenant, principal and session before resolving custody or making provider
requests. A stored session being live is insufficient. The administrator may
authenticate through a different connection from the candidate being tested.
The cross-site GET uses authenticated transaction purpose, state, browser binding
and that exact session; it does not require ordinary mutation Origin/CSRF headers.
Before callback consumption, custody resolution or provider I/O, recheck current
tenant.federation.manage, original sensitive-proof/recovery/authority bindings,
exact candidate/profile/credential bindings, current-test eligibility and the
original deadline under the existing guards. A still-authenticated session with
revoked federation authority must send no provider request. Recheck these bindings
again at finalization.
Atomically consume the matching unexpired state/browser/provider transaction and
mark the internal test exchanging before external exchange.

Resolve custody and perform bounded existing issuer/token/JWKS operations outside
database locks. Finalization reacquires existing guards and rechecks all captured
authority, exact current request session, configuration, credential, current-test
and deadline bindings. Publish
a passing receipt and existing federation audit/outbox records only after those
checks.

Do not create a JIT principal, rotate the administrator session, update grants or
active configuration, or increment authorization epochs. Callback responses never
delete or set cookies: let the short-lived dedicated test cookie expire naturally.
This avoids an old delayed callback deleting a newer test cookie. Historical
replay, stale, failed and superseded callbacks make no cookie mutation. Do not add
a per-attempt cookie framework. Responses use fixed same-origin navigation and
sanitized errors.

##### Lifetime and outcomes

- Transaction deadline: minimum of start plus five minutes, session expiry and
  sensitive-proof expiry.
- Passing receipt deadline: minimum of verification plus five minutes, session
  expiry and sensitive-proof expiry.
- Internal outcomes: pending to exchanging to passed or failed. Expired or
  superseded eligibility derives from immutable deadlines/current pointer; no
  background job is required.
- Callback consumption is distinct from public receipt state consumed, which is
  reserved for the later activation consumer.
- Provider failure may record internal failure only while existing authorization
  permits it. If authority disappears during I/O, publish nothing; leave the
  already-consumed attempt ineligible, eventually expired. Introduce no privileged
  failure writer.
- Failed/unverified attempts never populate mandatory public verified fields.
  The public failed enum does not authorize fabricated evidence.
- Historical passed rows may remain after expiry, but candidate projection
  exposes tested/receipt identity only while all current eligibility checks hold.
  Otherwise return the existing draft projection without changing history.

##### Implementation ownership and checks

- federation_drafts/testing.py: start, exact replay, candidate-bound callback
  finalization and eligible receipt projection.
- federation_drafts/test_migration.py: migration20, current-test linkage,
  immutable bindings, forced RLS and monotonic outcomes.
- auth.py: authenticated purpose dispatch and narrowly shared cryptographic
  validation, preserving ordinary login behavior.
- federation_drafts/service.py: current eligible receipt projection only.
- api.py and db/migrate.py: minimal route and migration wiring.
- Focused tests and development guide: local proof and exclusions.

Verify actual TLS issuer/API/PostgreSQL success; original-key cookie recovery;
superseded/expired replay without revival; competing tests; callback replay;
post-wait/post-I/O authority expiry; candidate/profile/credential/recovery changes;
rollback; and unchanged principals, sessions, grants and active head. Preserve
existing login and sensitive-authentication regression assertions. Synthetic
issuer proof does not establish real-provider or installed recovery qualification.

##### Test producer implementation evidence

The 14-file producer is integrated after independent review of 205 artifacts.
Evidence covers 655 distinct cases: 611 pure/admission/login, 40 actual local
HTTPS/PostgreSQL runtime and four fixture-mode controls. The runtime set includes
23 federation, four authentication and 13 model credential cases. Original
failures and prior source bindings remain retained. A narrow URI repair has
three causal failures, 37 affected passing checks and one actual Unicode
start/replay case: persist component-quoted ASCII Location, preserving one
attempt, receipt and event pair. The earlier 650 cases were not all rerun on the
URI change. Exact owned cleanup is independently checked. Real-provider,
activation, deployment and browser qualification remain separate.

#### Federation test Settings controls

Extend existing tenant federation Settings with explicit candidate testing. The
existing SessionView gains required nullable tenant_slug from the current tenant
row: nonnull for tenant_user, null for local_operator. Only the tenant-user runtime
producer currently exists; schema controls do not claim a local-operator runtime.
Use the existing login route, authoritative tenant slug and current session's
identity_provider_id for purpose sensitive_reauthentication, never the candidate
provider. Preserve its existing fixed root return; add no caller return parameter.

Test start uses current authority, exact candidate revision and one test kind in
both tenant branches of the existing session uncertainty owner. Original mounted
body/key/window controls explicit retries. Reads, denials and expiry do not settle
uncertainty; do not reconstruct an uncertain command after remount or persist
URLs, bodies or keys in browser storage. An exact HTTP 200 admission receipt with
its canonical Location acknowledges the original operation even after the test
deadline expires. Acknowledgement grants neither renewed cookie eligibility nor
test success. Keep receipt validation separate from navigation eligibility.
The tenant test-start OpenAPI HTTP 200 response declares that canonical relative
Location, matching the existing server and UI. Credential-stage success is a
separate metadata response and does not require this test-start header.

Only an explicit Continue sign-in test action may navigate while the original
deadline and current scope/candidate bindings remain eligible. No navigation from
mounting, reads, denials, retries or receipt arrival. Discard an expired navigation
URL; starting another attempt requires an explicit action. Fresh authorized detail
reports Current candidate has a passing test or No current passing test. Pending,
failed, expired and superseded attempts retain the existing draft projection; add
no attempt-status DTO or equivalence between test IDs and command-receipt IDs.

The original redirect URL must use ASCII URI serialization; percent-encoded
Unicode remains supported under [RFC 3986](https://www.rfc-editor.org/rfc/rfc3986.txt).
This keeps producer acceptance aligned with the existing generated URI validator,
without normalization or schema relaxation. Limit it to 32768 UTF-8 bytes,
absolute HTTPS with an authority and no userinfo, fragment, raw controls through
U+0020, DEL or backslash. Parse without a base and retain original bytes; do not
reserialize or infer a hostname allowlist. The producer is the approved-endpoint
authority. Before committing an attempt or receipt, reject oversized URLs and
strictly once-decoded, case-sensitive query names matching response_type,
client_id, redirect_uri, scope, state, nonce, code_challenge,
code_challenge_method, max_age, request, request_uri or response_mode. The last
three can replace request semantics or callback transport in
[OIDC Core](https://openid.net/specs/openid-connect-core-1_0.html#AuthRequest).
Preserve unrelated approved query bytes; do not recursively decode names. Generated OIDC parameters are single-valued and match pinned client,
callback and scopes; state and nonce remain opaque.

The successful test callback returns only to the fixed tenant identity-provider
Settings route with trusted components quoted. Location uses the same canonical
component quoting. No caller-supplied return destination, automatic restart,
activation, grants, session rotation or persistent browser state is added.

One shared owner updates SessionView's three schema copies, actual producer,
fixtures, generated types/identity, current schema bindings and one additional
FederationTestStart runtime root. Preserve historical generated corpora. The leaf
owner changes only existing FederationSettings and federation helper/tests plus
its guide after shared contract delivery; root owns canonical and behavior docs.
Verify differing tenant ID/slug and current/candidate providers, nullable schema
variant, encoded reserved-query collisions, unsafe/oversized URLs, expired receipt
acknowledgement with Continue disabled, original-key retry, stale authority and
zero implicit navigation. Native callback and browser proof remain distinct.

##### Settings test implementation evidence

The 35-file shared producer/contracts and five-file leaf controls are integrated.
Shared evidence covers 816 distinct focused passes, one existing optional Cosign
skip and three native cases in 10.77 seconds: two actual TLS issuer cases plus
one HTTPS API case with a mock issuer. Independent review verifies 202 artifacts,
1,098 unchanged source entries and 17 exact resource-absence checks. Eleven
separate harness controls verify cooperative cancellation and delayed cleanup;
the original foreground-supervisor cutoff remains retained. CPU observations
describe measured light work, not heavy-work admission.

The leaf has 165 focused passing cases plus generated-contract, type, lint,
formatting and Markdown checks. Review verifies 80 artifacts and the exact
five-file contribution over its approved shared overlay. Retained timing failures
verify click-time credential expiry and pre-dispatch wall/monotonic deadlines
across network waits. Historical acknowledgement never renews navigation.
Earlier failures and source identities remain distinct. This is local component
and native API proof; browser, activation, external provider, installed recovery,
deployment and full IAM qualification remain separate.

#### Tenant federation disablement

The existing disable_federation command uses the exposed candidate revision as
its exact integer CAS, including when a newer candidate exists than the active
login publication. It requires current tenant.federation.manage and all ordinary
mutation guards. Its bounded independently usable administration path is the
requester's actual unexpired, unrevoked session through a different active
provider, with an active principal and a current tenant-administrator assignment.
Resolve and recheck that authority under the tenant write guard after waits and
before commit. A configured provider or role alone is insufficient; disabling
the requester's own provider is refused. This predicate proves present
administrative usability, not future sign-in health or disaster recovery.
Disablement adds no recent-sensitive-authentication requirement.

A complete connection may be disabled before or after activation. Incomplete
null-client reservations and a fresh-key request for an already disabled runtime
are refused. A successful transition creates the next immutable candidate
revision, preserves issuer/client identity and first_activated_at, retains the
last active_revision, and publishes a disabled login head. It clears current
candidate credential and test eligibility, revokes target sessions and their
sensitive proofs, removes pending target login/test transactions, and advances
the tenant authorization fence. Reactivation requires credential staging and a
fresh successful test for the new candidate; historical tests cannot qualify it.
Exact retry returns the stored response after current authorization without
repeating effects or disabling a later reactivation.

Application migration 38 adds a forced-tenant-RLS, append-only disablement denial
journal. Each entry binds the prior runtime tuple/digest, new disabled-head digest,
candidate revision, actor/session/alternative provider, tenant fence and existing
federation audit/outbox event. Activation history remains immutable. Current
publication verification recognizes only an exactly journaled disabled head and
validates its previous publication; arbitrary mutation of a managed head remains
an error. A later draft is projected separately from the still-disabled runtime.
The command, denial event, audit/outbox and idempotency receipt commit together.
No external provider or credential-store request occurs in disablement.

Proof uses the existing controlled HTTPS issuer/API and PostgreSQL owners:
product test/activation, real sessions, pending callback rejection, current
alternate-path checks, stale revisions, replay after reactivation, concurrent
retirement, rollback, immutable history and native RLS/append-only enforcement.
Real-provider/browser/deployment qualification, independently protected recovery
tail replication, distributed dispatch termination and full OIDC-03/S089 and
its predecessor acceptance remain separate open obligations.

The local native suite records 38 passing disablement, populated-upgrade and
existing activation cases. It exercises actual HTTPS transitions and independent
PostgreSQL observations, including replay after reactivation, pending callback
fences, concurrent mutual retirement, denied authority, immutable client identity,
transactional rollback and runtime RLS/append-only privileges. The installed
sdist-built wheel imports the new owners and retains the exact runtime lock.
These are local controlled-issuer results, not hosted provider or recovery proof.

#### Tenant federation activation consumer

Implement the existing activate_federation operation after shared test producer
acceptance. Reuse the actual passed receipt and existing eligibility checks.
Activation performs no provider request, Secret mutation or credential-journal
promotion. Its database publication consumes verified evidence; it does not
repeat the external test or establish real-provider availability.

##### Binding and persistence

Add one closed producer-owned target_binding(pins) projection that validates the
existing candidate-pin shape and excludes only runtime_digest. Preserve every
other pin, including full candidate-record/profile and credential-binding digests.
Use existing canonical serialization and hashing. Full original pins, including
the predecessor runtime digest, remain mandatory before activation. The target
projection identifies the intended configuration after that predecessor changes.

Migration 21 adds immutable tenant/provider-qualified once-only consumption facts.
Bind the exact stored test and validated receipt identity, target-binding digest,
nullable predecessor active revision, activated revision, actor/session, audit
identity and published-head digest. Use scoped foreign keys, forced tenant RLS,
narrow runtime grants and unique tenant/provider/test consumption. Preserve
migration20's passed history and migration9's terminal staged custody attempt.
Hash the same runtime tuple already owned by FederationCredentials.head: provider
state, revision, connection, profile and credential location. Expose that existing
producer narrowly if needed; do not reconstruct a second tuple in activation.

Resolve the supplied receipt ID through a scoped stored-receipt lookup, validate
the public receipt and require exactly one match. Do not interpret receipt IDs as
test IDs, even when the current producer happens to assign the same value.

##### Admission and atomic publication

Check current authentication, federation permission, sensitive proof and exact
header/input semantics before historical command lookup. Use the existing
Domain.admitted post-lock validator for freshness on replay and new admission.
Historical replay requires current operation authority; it does not require the
old test session or an unconsumed test, and cannot publish another activation.

For a new operation, acquire the exclusive tenant guard, then lock all sessions
bound to the target provider in deterministic session-hash order before provider
and test locks. Require the exact original test session and eligible(state=passed),
the latest test, complete captured bindings, valid receipt deadline, absence of
consumption, independent candidate and nullable-active CAS, and ten-active capacity.
Reject a redundant new activation when the complete target binding matches a valid
publication fact whose published-head digest matches the actual current head.
A different credential generation on the same candidate revision is a new target.

Recheck test and receipt deadlines, the original session and sensitive-proof
deadlines, and candidate credential expiry after every admission/row-lock wait and
immediately before publication. Current-caller validation alone is insufficient
for original test authority. Capture the exact deadlines for the final commit
check; do not rely on eligible's earlier pre-wait timestamp.

Atomically insert consumption, publish the active connection/profile/location
with verified credential metadata, revoke all target-provider sessions and clear
their sensitive proofs, then write existing audit/outbox and command receipt.
Preserve immutable issuer/client identity and first_activated_at. The initiating
session may be deliberately revoked; do not rerun its live authorization after
that intentional transition. Verify captured deadlines before transaction exit.
Concurrent old login finalization must fail its existing provider/head checks.

##### Active and candidate projection

Managed activation projection uses the exact publication fact and current head,
independently of later test expiry or consumption. New drafts do not demote the
separately active runtime connection. Compare candidate target bindings, not
candidate revision alone: a staged credential rotation at the same revision
remains staged until its own passed evidence is consumed and published.

Existing fixture or imported active heads may predate consumption facts and may
have no staged credential operation. Preserve their actual runtime active state
without calling candidate() merely to reconstruct history or fabricating test
receipts or consumption. The initial-head candidate projection applies only when
the provider has no migration21 consumption history, runtime state is active,
candidate/runtime/connection active revisions all match, the candidate credential
pointer is null, and the complete immutable candidate record/profile equals the
current connection/profile. Matching revisions alone never classify a newly staged
generation as active. A damaged managed publication cannot use this fallback.

Migration8 retains no original credential location or runtime digest. Validate the
current location through its existing typed runtime owner; do not claim historical
location or Secret-byte provenance. Add no initial-runtime registry, migration
column or insertion trigger. For managed publication, missing or inconsistent
consumption/head evidence fails closed. Keep the pin constructor in one pure
producer helper reused by admission and current target comparison; projection
does not inherit test or credential eligibility deadlines.

##### Ownership and proof

Own federation_drafts/activation.py and activation_migration.py, narrow shared
testing binding/receipt helpers, existing runtime-head hashing exposure and
service projection. Add minimal API and migration wiring, focused tests and a
development guide. Retain the accepted URL checks. The existing activation DTO
already supplies candidate CAS, nullable active CAS and receipt ID; add no public
schema, generated client, Domain helper, registry or provider transport.

Native proof uses product stage, test and activation followed by actual login.
Cover same-revision rotation, old in-flight login, self-session revocation,
null-head and replacement races, expired/consumed/superseded receipts, historical
replay versus fresh redundant keys, ten-active capacity and atomic rollback.
Independently verify consumption, head, session/proof and journal effects and zero
provider/custody I/O during activation. This is a local runtime boundary, separate
from browser, installed recovery, real-provider and deployment qualification.
Activation is implemented with the scoped local runtime evidence below. Browser,
real-provider and complete IAM qualification remain separate.

#### Explicit activation controls and sign-in handoff

Extend the existing tenant Identity providers panel with explicit activation of
saved tested settings. Reuse the activation API, session transport, opaque command
marker and existing candidate/detail views; add no backend route, database,
credential transport, registry or browser persistence. This section is ready for
implementation; activation UI and browser proof remain pending.

Show the freshly retrieved saved candidate independently of unsaved editor fields.
Require current tenant administration authority, tested state and its public
passing receipt; same-revision credential rotation remains eligible through the
actual credential generation and receipt. Warn that activation ends every session
using the target provider, including the caller when applicable. On confirmation,
read the current candidate and compare its complete displayed projection before
dispatch; changed settings require another explicit review. The server retains
all original-session, sensitive-authentication, deadline and current-authority
checks. No UI observation supplies activation authority.

Submit exactly expected_revision, nullable expected_active_revision and
test_receipt_id, with bounded IDs and safe integers. Use the existing canonical
Python-quote-equivalent URI component helper for the request and expected provider
resource Location; do not add another encoder. Declare the already-emitted
Location header on activate_federation's HTTP 200 response. Acknowledge only HTTP
200, canonical Location and a validated FederationConnection matching the frozen
tenant/provider/candidate, receipt and credential generation. Every frozen field
remains exact except state becoming active, active_revision becoming the submitted
candidate revision, staged credentials becoming verified, and an initially null
first_activated_at becoming a validated timestamp. Preserve an existing first
activation timestamp. Validate a historical acknowledgement without treating
current credential/test expiry as a reason to reject its original receipt.

Create one principal/tenant-scoped federation-activation marker in the existing
opaque owner. Keep request path/body/key and the original retry window only in
the mounted command owner. While that marker is unknown, disable this client's
new tenant federation draft, credential, test and activation writes. Authorized
reads and the mounted original activation retry remain available; unrelated
product features are unaffected. Admission also respects the selected provider's
credential uncertainty and an outstanding test intent. Do not clear other markers
or use GET state, denial, expiry, remount or matching revision to resolve the
unknown operation. A remount cannot reconstruct or replace the original command.
Explicit logout and disposal retain their existing marker-clearing behavior.

Resolve a fully validated activation receipt before clearing local access. Read
current provider state separately when the caller uses another provider; a later
GET denial cannot undo acknowledgement. Successful self-activation clears the
inaccessible local session/project/selection/receipt/editor views immediately.
It calls a narrowly exposed existing session clear() operation, which retains
operation markers; never call logout(), dispose() or an extra bootstrap merely
to invalidate access. No logout POST or implicit navigation is added.

Foundation owns the safe sign-in handoff above the editor's teardown boundary.
Before dispatch, capture the handoff with validated tenant slug/target provider,
current client/session identity and Foundation access generation. Handle 401/403
before an editor-version early return: transport clearing synchronously tears
that editor down. The parent rejects late handoffs after newer access, project
selection, bootstrap, logout or unmount, then advances its own generation while
clearing protected views. An unknown 401/403 does not resolve the marker or prove
activation; preserve a safe unconfirmed message. A valid receipt followed by
access loss retains a confirmed message. Store no command body, key, secret or
reconstruction data in the parent.

Offer an explicit same-origin ordinary /auth/login link constructed with
URLSearchParams from the captured authoritative tenant_slug, target connection_id
and purpose=login. The server retains active-provider/profile/credential checks
and its fixed root callback return. Never use sensitive reauthentication after
self-revocation or automatically follow a link. An unconfirmed target may not be
active: retain generic configured-provider sign-in guidance and do not promise
availability. New login requires fresh bootstrap and Settings observations; it
never resumes the old activation command.

A shared owner adds the existing FederationActivate runtime root (136 to 137
runtime definitions), both tenant-scoping branches for the marker and the narrow
access invalidation entry. Align the generated API/runtime/identity outputs,
independent Python root inventory, protected consumer oracle and only its three
affected input pins. Preserve original corpora, definitions and all unrelated
members; S21 records the additive runtime closure and exact existing activation
operation member change. Domain schemas, SDK, backend and dependency versions
remain unchanged. The leaf owns FederationSettings, its helper and focused tests,
FoundationPage, ProductLanding's outlet context, a separate parent activation
test and the guide. Keep the existing frozen foundation test unchanged.

Focused controls cover permissions and zero-I/O denials, fresh saved review,
same-revision rotation, exact fields/Location/timestamps, uncertain dispatch and
original-window retry, tenant write barriers, historical receipt versus newer
head, synchronous 401/403 teardown, confirmed POST followed by denied GET, and
stale handoffs after new access or logout. Preserve all earlier session/federation
assertions. Separate synthetic UI proof from actual browser proof: use different-
provider and same-provider activation with explicit ordinary re-login through the
real controlled issuer/custody/API/PostgreSQL flow. Independently verify exact
consumption/publication, target-session revocation, unchanged credential journals
and no provider/custody IO during activation; later login is outside that window.

#### Test-First Success Criteria

- TDD-015: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### ASA and AEP API boundary amendment — 2026-12-04

The [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md) gives the project User role support capabilities only;
existing Run Operator and Project Agent Administrator roles separately grant AEP
access. Ticket persistence does not require task.start; actual investigation does.
Preserve current source/object permissions before replay and dispatch.

Extend the protected deployment-control registrar with a closed ASA service
registration and tenant/project/audience/operation/configuration grant binding.
It registers operator-provided approved-CA certificates; it is not an issuer.
Keep lifecycle-job roles separate and private transport certificate-required.
Human-triggered requests retain their original human lease and denials; service
authentication does not create unattended authority. Verify real mTLS, revocation,
wrong scope and canceled-intent races before claiming this path implemented.

#### External local journal publication contract — 2026-12-04

The [private local journal contract](contracts/behavior/local-operator-journal.md)
selects the declared recovery storage binding, a required regular-bucket profile
and one stable deployment,
environment and recovery-generation identity. Consume the original protected
installation locator, immutable pin UID and exact genesis; this increment does
not create or reset them. Publish verified immutable entries and advance one
conditional external head, then freeze only its published prefix. Reuse bounded
storage/custody and the existing database owner, with migration 28 and no service
or scheduler. Missing, changed or ambiguous installation evidence stays closed.

The prefix does not prove that a lost database had no unacknowledged denial tail.
Original-source completeness, writer fencing, independent recovery copies and
real provider qualification remain prerequisites. No public login or recovery
opening follows from publication. Validate races, lost replies, exact versions,
wrong storage/profile/UID and cleanup at the owning boundaries.

#### Local journal component evidence — 2026-12-04

The migration-28 journal and shared bounded storage adapter are implemented.
All 50 distinct local native criteria have passing outcomes across two trials:
25 passed before an observer-only SQL failure, then that corrected criterion and
the 24 previously unrun criteria passed. This is not one successful full run.
The original failure remains retained; all 811 and 207 cleanup observations
pass. Independent review confirms exact source, runtime and coverage bindings.
The separate TLS fixture comparison establishes its fixture correction only.
No provider qualification, original-source completeness, recovery barrier or
recovery reopening follows from the published prefix.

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

Partial local delivery: the project model-configuration service and migration 11
implement the inert draft boundary above. Startup approvals are detached and
source-bound; current authorization, exact-integer intent and immutable transition
classification apply to new saves and replay. See the
[draft API guide](development/project-model-configurations.md). Tenant connection
grants, provider qualification, validation/review/activation and remaining IAM
obligations remain pending.

#### Verification Evidence

The combined local model draft, connection and authoring-option suites pass
117 tests using bounded HTTP/PostgreSQL fixtures and independent database checks.
Three integral-float receipt replays failed before exact-integer admission moved
before receipt lookup and pass afterward. The historical migration fixture skips
dependent migrations only during historical setup and restores them before its
unchanged assertions. Lint, formatting, focused typing and independent review
pass. Generated unavailable-capability changes pass 522 Python and 376 client
checks plus 13 specialist closure controls. This does not establish provider,
credential-custody, activation or whole-IAM qualification.

The [tenant membership backend](development/tenant-group-membership.md) now
implements the two existing routes and migration 12. Exact current authority,
CAS/replay and monotonic membership history share the tenant guard with principal
and tenant/project fences, audit/outbox/denial records and receipts. Removal
preserves usable tenant and indirectly granted project administrators. Suspended
principals are fenced without being re-enabled; existing project behavior remains
unchanged. No new public schema, dependency or frontend is introduced.

All 699 distinct focused and affected HTTP/PostgreSQL and unit cases pass without
skips. The combined run has 88 cases; a 613-case final run repeats two strengthened
project-usability cases. Migration rollback, retry and ledger idempotence also
pass. Lint, formatting, typing including untyped bodies, guide checks and independent
final review pass; owned fixture cleanup is verified. Three initial fixture/assertion
failures are retained and were corrected at their test owner, without a production
bugfix claim. This establishes local tenant-membership behavior, not installed
release, tenant bootstrap, local MFA, federation activation or complete IAM.

The project-owned Groups and Roles panel is integrated into project Settings.
It discovers named groups, built-in roles and assignments; creates or renames
groups; and grants or revokes discovered roles through existing APIs. Current
authority, exact receipts, original-key uncertainty and refresh boundaries use
the existing session owner. Every catalog remains reachable through forward
pagination with bounded retained names; unresolved joins disable that action.
Membership controls are delivered by the following increment.

All 185 focused frontend/shared checks and 315 Python parity/guard/parser checks
pass, alongside three selected generation checks, types, build, formatting and
scoped lint. The 112 prior runtime definitions are unchanged with 11 required
additions; original consumer corpora and mandatory identities are retained.
Independent source and final evidence reviews are clean. An inherited parser
source pin was updated only after its exact accepted upload-limit delta was
verified; setup and test-timing failures remain retained. The full frontend suite
was not rerun. A later frozen browser trial is recorded below; complete IAM
acceptance and deployed qualification remain pending.

The readable membership projection is integrated. Tenant and project member
lists return current display names through tenant-qualified principal joins,
including suspended members and members of disabled providers. Identity-based
pagination and membership revisions remain unchanged. Candidate names now accept
the 512-character bound already supported by login; search-query limits stay
unchanged. Current schemas and generated consumers are aligned, with only the
reviewed AccessMembership member change and directly affected input pins admitted.

Actual HTTPS/PostgreSQL checks reproduce the prior 121- and 512-character candidate
failure and verify the repaired responses. All 66 selected API/concurrency cases
and 278 repository parity/guard checks pass. Three selected generator cases and
four supplemental exact-member controls pass, alongside type, generation,
formatting and lint checks. Original runtime definitions, historical fixtures
and consumer corpora remain unchanged. Independent final source and artifact
review is clean; the lead refreshes the active schema provenance after integration.
These checks establish the scoped backend projection, not a membership browser
workflow, complete IAM acceptance or deployed qualification.

The project Members controls are now integrated into the same Settings panel.
Named existing members and explicit literal candidate search use bounded pages,
current scope and abortable reads. All six mutations share one command/retry
owner. Add supports retained tombstone revisions; removal uses the exact selected
revision. A confirmed change refreshes access/catalogs and requires a fresh group
selection before observing current members. Partial discovery does not establish
absence, and receipts do not establish current permission.

All 217 focused frontend/shared checks and 288 Python contract/guard checks pass,
with three selected generation cases, types, production build, scoped lint,
formatting and generation checks. The 123 prior runtime definitions remain
unchanged; three roots and two transitive definitions produce 128 definitions.
Original consumer inventories are preserved. Independent source and all final
artifacts are reviewed. Earlier test-oracle and unused-parameter failures are
retained without a product-fix claim. The full frontend suite was not repeated
for this focused change; later browser proof has its own frozen source below.

The combined project Groups/Roles/Members browser trial passes seven actual
commands, 68 administrator GETs, ten same-cookie teammate GETs and eight
independent snapshots across 53 tables. Membership revisions 1/2/3, tenant epoch
2 to 9, project epoch 1 to 8 and four affected-principal increments match seven
receipts/audit-outbox pairs and two denials. Reload, narrow layout and empty
storage checks pass. Independent review verifies 137 artifacts, 1,027 historical
source files, 84 build inputs and three served assets. Four fresh resource
admissions pass; exact recorded API/Node/container/volume/directory/cookie cleanup
is verified. The launch Docker endpoint was not recorded, with unchanged local
context supporting attribution. Chromium closure uses bound successful Playwright
close records, not a separate PID-absence claim. This proves the declared local
single-project administrator workflow on its frozen build, not complete IAM,
minimum permissions, external SSO or deployment qualification.

#### Federation activation delivery evidence

The 12-file activation increment is integrated through the existing route and
migration owners. Current authority and immutable test/credential pins are checked
before publication; one transaction consumes the receipt, publishes the exact
candidate and revokes target-provider sessions, including the caller when
applicable. Activation itself performs no provider or credential-custody IO.

All 297 unit and 17 controlled HTTPS/PostgreSQL cases pass. The first native pilot
and remaining 16 cases retain their exact source boundaries; final production is
unchanged, with only a guide update after the latter trial. Expiry cases prove
entry before the deadline rather than merely observing an already-expired input.
Independent final review verifies 95 artifacts, 1,105 source files, 81 distributions
and 7,228 runtime file hashes. All 52 batch cleanup checks pass and 74 memory
observations are normal with the watcher joined. Earlier helper failures and a
CPU denial before allocation remain retained. These results qualify the scoped
local activation boundary; activation UI, browser, real-provider, installed
recovery and complete IAM qualification remain open.

The Settings activation leaf and shared contract/session changes are integrated.
The browser client reviews the saved tested candidate, compares a fresh complete
projection, validates the exact activation acknowledgement and retains an opaque
tenant-scoped unresolved marker. A Foundation-owned, generation-bound handoff
survives editor teardown. Explicit 401/403 reasons reach it before query
cancellation; transport-triggered handoff clears protected React views without
re-entering access teardown. Confirmed self-activation resolves the marker before
local access invalidation and offers ordinary sign-in without a logout POST,
automatic navigation or reconstruction of the prior command.

Independent review verifies 14 shared and eight leaf contributions. Their
respective focused evidence includes 132 session/foundation checks, 115 Python
contract checks, three actual parser controls and 227 leaf/adapter/composition
checks with the unchanged foundation oracle. Original Unicode-scalar,
query-cancellation and duplicate-teardown failures are retained and corrected.
The 192 prompt-cache cases retain unchanged relevant inputs, alongside a disclosed
missing CPU-admission observation for that earlier batch. Types, generation, lint
and formatting pass. These component observations are separate from a combined
browser build, actual browser/provider workflows and full IAM qualification.

#### Local-operator factor primitives — first implementation boundary

Use one private application module and the existing locked `cryptography`
dependency. It performs factor computations only, with no I/O, database writes,
session issuance, bootstrap consumption, throttling or authorization. No public
schema, deployment field, service or dependency is added. The future identity
owner must revalidate authority/deadlines and atomically consume counters or codes
before granting authentication. These helpers alone do not deliver local login or
independent recovery.

Password enrollment accepts 15–1024 NFC-normalized Unicode characters, strict
UTF-8 and at most 4096 bytes. Reject NUL and unpaired surrogates; do not trim.
Enforce the existing 1024-character submission bound before normalization and all
bounds afterward. Verification accepts the existing 1–1024-character submission
range with the same normalization and byte checks, returning mismatch for a
well-formed incorrect password without tightening the public submission schema.
Use Argon2id v19 with exactly 65536 KiB, three passes, four lanes, a fresh 16-byte
salt and 32-byte output. Validate bounded canonical PHC encoding, exact parameters
and decoded salt/output lengths before expensive derivation. Unsupported crypto
fails closed without fallback. Immutable verifier objects redact routine
representations; explicit storage access is separate from display.

Generate a fresh 32-byte TOTP seed. Use HMAC-SHA-256, six ASCII digits, 30-second
steps and epoch zero. Require full-string digit validation. Trusted observation
time is an exact integer from zero through `2**63 - 1`, excluding booleans; the
last-consumed counter is `-1` initially or a nonnegative integer within the
corresponding counter range. Return the greatest matching current/prior counter
strictly greater than the supplied last counter, or no match. Return values do
not consume counters or confer authority.

Generate ten distinct random 160-bit recovery codes represented as exactly 40
lowercase hexadecimal characters. Each verifier has a fresh 16-byte salt and
SHA-256 over a fixed domain separator, salt and decoded code; this fast hash is
only for generated high-entropy codes, never passwords. Validate all ten distinct
slot identities and canonical salt/digest lengths before comparisons. Compare
every slot using constant-time digest comparison without a match-position early
exit; return only a unique matching slot, or no slot for ambiguous matches.
Future consumption retains the ten verifier slots and checks consumed state
atomically at the identity owner.

Secret handles follow existing redacted, nonserializable material patterns and
support explicit release; dropping references does not claim memory erasure.
Fixed errors contain no supplied password, seed, code or verifier. Malformed
inputs/records reject; well-formed nonmatches return false or no match. Do not
claim constant-time parsing, normalization or complete function execution.
Unknown-account dummy verification, admission limits and throttling belong to
the future identity owner.

Focused verification covers real fixed-profile password round trips, NFC and
pre/post-normalization boundaries, malformed/oversized PHC rejection before KDF,
unsupported crypto without fallback, published TOTP vectors and the selected
six-digit profile, time boundaries and consumed-counter replay, recovery
uniqueness/full-set comparison/ambiguous records, redacted representations,
serialization refusal and use after release. No network, database or session
side effect is permitted. Independent design/security review finds no material
blocker for this limited boundary.

The selected profile uses the versioned
[Argon2id API](https://cryptography.io/en/48.0.0/hazmat/primitives/key-derivation-functions/),
[TOTP API](https://cryptography.io/en/48.0.0/hazmat/primitives/twofactor/),
[RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html#section-4),
[RFC 6238](https://www.rfc-editor.org/rfc/rfc6238.html) and
[NIST password guidance](https://pages.nist.gov/800-63-4/sp800-63b.html).
Authenticator interoperability and complete local recovery remain unqualified.

The integrated activation/session/leaf candidate now also passes a combined
six-file selection of 256 frontend test executions, three selected generator
oracles, generated-output verification, types and a production build. Independent
review verifies the source, dependency and three-asset bindings. These combined
local observations preserve the original focused oracles and remain separate from
the planned real browser/controlled-issuer workflows. The common validation
boundary and retained warnings are recorded under FEAT-001.

The local-factor module is implemented and independently reviewed. Its three-file
contribution passes 114 unique focused tests, Ruff, formatting, typing and Markdown
checks. Independent review verifies 44 artifacts, unchanged assignment files and
runtime origins, and fresh CPU/memory controls. Actual fixed-profile Argon2id round
trips and RFC-derived SHA-256 TOTP checks pass; exact integer HOTP counters avoid
floating-point time conversion at the declared upper bound. Recovery comparisons
cover the complete ten-slot set and refuse ambiguity. This remains private factor
computation, with no local-login, session, bootstrap or recovery-transaction grant.

The controlled federation issuer fixture now supports opt-in browser authorization
with a startup-frozen protected callback/subject registration, bounded query input,
existing signed one-use code and token/PKCE checks. Independent review accepts two
files and 44 artifacts; 54 Python and 18 inert routing controls pass, with the
original route failure and all 11 native test bodies preserved. No product session,
grant, test receipt or activation state is fabricated.

The separate synthetic TLS/Chromium transport control now passes with independent
30-artifact review: exactly three GETs and their 200/303/200 responses, one issued
code and the expected synthetic callback-cookie observation. Source/runtime
bindings, admission, cooperative monitoring and exact cleanup pass. The failed
predecessor remains failed; its private cleanup helper's temporary-root mismatch
is repaired and covered by 56 Python and 35 Node controls. The browser accepts the
fixture certificate explicitly, so this does not qualify browser certificate
trust. That earlier transport control exercised no product callback, session or
activation; both controlled product trials were then unexecuted.

Two later controlled frozen browser workflows now pass independent review. In
A-to-B activation, the current A session remains usable and explicit ordinary B
login succeeds. In A-to-A activation, prior A sessions and sensitive proofs are
revoked; explicit ordinary A login restores the existing principal with a new
session. Each observes the three actual stage/test/activate POSTs, exact tested
credential tuple, single consumption/audit/outbox/receipt, and unchanged unrelated history and grants
apart from the declared activation/session transitions. No issuer/custody I/O
occurs during activation. The later
ordinary login independently requires and observes that I/O. Exact source/runtime
bindings, resource monitoring and independent cleanup pass. Earlier failed trials
remain failed; private observer/query corrections change no product actions.
These are two distinct controlled frozen scenarios, with explicit fixture
certificate acceptance. They do not qualify newer source, external providers,
browser certificate trust, upstream secret-value rotation or the full OIDC gate.

#### Private local-operator persistence and enrollment

Use one private application-DB owner for local operator accounts, enrollment,
attempt reservations, sessions, sensitive proofs and platform audit/denial
outbox. Keep public routes, shared Domain and tenant journals unchanged. Use
the existing local_factors computations and explicit Kubernetes runtime client;
add no service or workflow framework. This increment does not complete local
login, installed bootstrap or recovery-safe reopening.

Establish one immutable platform anchor under the existing protected operator
command authority, keyed by explicit deployment and environment. Validate the
full installation profile and bind deployment to its metadata.name, not the
API Settings.deployment_id release identity. Bind the independently protected
recovery generation. File-only command, database binding, profile and factor
inputs use existing protected-input conventions. Allocate migration 25 to this
owner; it creates platform-owned rows with no tenant sentinel or tenant FK.

Use a closed bootstrap Secret payload containing format, bootstrap_id,
deployment_id, environment_id, recovery_generation, expires_at and a random
256-bit enrollment grant. Bind its physical Secret UID and store only the
one-way grant binding and consumption fact. The supported bootstrap SecretRef
uses logical namespace_ref control, resolved through the validated profile's
namespace_bindings control entry. Require exact equality between that physical
namespace and KubernetesRuntime.namespace; reject unknown or other references,
with no logical-key/physical-value fallback. Initial bootstrap also requires
authoritative absence of completed enrollment; a new Secret UID or grant cannot
reopen it. Prepare consumes exact grant authority under the platform guard,
then creates immutable TOTP custody outside database locks. Unknown custody
remains pending and grants nothing. The new account remains inactive.

Claim the single protected disclosure attempt durably before its first output
byte. Write exclusive, no-follow, owner-only 0600 JSON containing enrollment
identity, TOTP provisioning values, ten recovery codes and a random confirmation
nonce, never stdout, logs, receipts or ordinary responses. File fsync and a
database delivered flag are not an atomic disclosure boundary. Ambiguous output
is never redisclosed; possession of the original nonce, password and fresh TOTP
can still confirm it. Otherwise a privileged owner must abandon and replace the
inactive generation. Retain unknown custody without pretending cleanup succeeded.

Confirmation and recovery replacement bind exact operation, account/factor
revision, physical custody UID, scope and recovery generation. Serialize the
platform guard before account/session/transaction locks. Recheck authority,
revisions and original server-time deadlines after waits and external I/O and
immediately before commit. Retries cannot renew deadlines. TOTP advancement,
recovery-slot consumption, session rotation and audit/outbox effects commit
atomically with one concurrent winner. Recovery-code login revokes other sessions
and grants recovery authority only; sensitive proof requires password plus TOTP.
Last-operator changes preserve the old usable enrollment until replacement commits;
pending enrollments and recovery-only sessions are not usable replacements.

Use one fixed versioned initial private policy: preauthentication and sensitive
proof last 300 seconds, sessions have 3600-second absolute and 900-second idle
limits, and bootstrap grants last at most 900 seconds. For private network
authentication methods, admit at most five failed or pending attempts per
challenge and per account in 300 seconds, twenty per
trusted transport IP in that window, 1024 live challenges and 4096 throttle
buckets per platform anchor. Bound factor input at 16 KiB. These ceilings are
chosen operating limits, not measured capacity. A future HTTP ingress owner must
separately enforce its body deadline; private command tests cannot qualify it.

Atomically reserve challenge/account/IP capacity before hashing or custody work,
counting pending attempts across processes alongside completed failures. New
challenges do not reset account/IP counters. Timeout or cancellation retains an
unresolved reservation until positively settled. Use keyed bucket identities,
generic failures and bounded dummy verification for unknown accounts. Limit
Argon work to one actual future per process with no waiting queue, retaining
capacity until actual completion even after cancellation. No database lock spans
Argon work or Secret I/O. The protected local CLI has no transport IP and must
not invent one or accept a caller's assertion as trusted ingress. Its enrollment
path uses protected migration-owner authority and the exact consumed enrollment
operation/account, with at most five failed or pending confirmation attempts
before abandonment. Both paths retain the same actual Argon capacity bound.

Under the same platform guard, allocate monotonic sequence/hash linkage and
commit account revision, session fencing and metadata-only audit/denial/outbox
records atomically. Immediate denial may have external acknowledgment pending.
Reuse the already selected protected object-storage ServiceBinding and denial
journal retention for the eventual independent receipt/contiguous-checkpoint
owner. Neither an application-DB watermark nor Kubernetes Secret substitutes
for that external tail. This increment cannot report recovery-safe completion,
reopen restored authority or turn pending evidence into public administration.

Verify real PostgreSQL concurrency, lock-wait expiry, rollback and role isolation;
controlled HTTPS custody ambiguity; exact one-time output and loss; account/IP
reservation saturation; and canceled Argon work retaining capacity. Keep the
existing 114 pure factor cases distinct from these new durable behavior checks.

The ten-file private owner is now integrated after independent source and final
artifact review. Forty-four unit and 29 actual local PostgreSQL/HTTPS cases pass,
with ten separate inert execution-owner controls and 129 independent cleanup
checks. Final lint, formatting and guide checks pass. Two real lock-wait expiry
cases remain distinct from two injected-clock rollback cases. This qualifies the
private owner and file-only command path; public login, installed CLI, deployed
Kubernetes RBAC, external acknowledgment and recovery reopening remain unproven.

#### Runtime local authentication prerequisite

After migration 25, use migration 26 to expose private authentication through the
existing checked application runtime pool. Preserve the nine-role/pool model;
add no role, credential, service, schema or public route. Local principals receive
no tenant grants; the runtime credential's existing tenant privileges do not
change. Separate authentication into a small private owner sharing the existing
factor and transition helpers. Protected enrollment and operator lifecycle remain
migration-authorized; authentication never falls back to migration credentials,
SET ROLE or a tenant transaction.

Grant named-column reads and writes only. Runtime reads the anchor's scope,
generation, epoch, sequence and head; it may update only epoch, sequence and head.
Operator identity/revision/enabled/current-enrollment columns are read-only.
Enrollment reads include the authentication identity, state, generation, profile
and custody bindings, verifier material and consumption facts; only last_counter
and consumed_slots are writable. Bootstrap grants, nonces, disclosure, replacement
and lifecycle fields remain unavailable to runtime writes. Challenges permit
unbound insertion and only account binding, stage and password-time updates.
Attempts permit authentication insertion and status settlement, never installer
confirmation. Buckets permit insertion, bounded expiry updates and safe expired
row deletion. Sessions permit insertion and only revocation or idle refresh.
Audit, outbox and denial records permit insertion and only the narrow reads needed
for chain guards, never historical mutation. Grant no ownership, role membership,
table-wide UPDATE, DDL, TRUNCATE or trigger-management rights.

Use explicit projections rather than SELECT * with these grants. Reuse
DomainPool.connection and check_identity(runtime). Acquire the existing exclusive
platform advisory guard before anchor and mutable authentication row locks;
read operator identity under that guard without granting UPDATE solely to lock it.
Keep the process-wide single actual Argon future, no waiting queue, original
transaction bounds and final fresh-time checks. No lock spans factor work or
Secret I/O. PostgreSQL 18's [column privileges](https://www.postgresql.org/docs/18/sql-grant.html),
[row-lock privilege requirements](https://www.postgresql.org/docs/18/ddl-priv.html)
and [transactional invoker triggers](https://www.postgresql.org/docs/18/trigger-definition.html)
define the selected enforcement mechanisms; actual restricted-role checks remain
required.

Add database guards for nondecreasing TOTP counters and append-only unique valid
recovery slots. Session identity, enrollment/revision, generation, authority,
original absolute expiry and proof times cannot change; revocation cannot reverse
and idle refresh cannot revive expired/revoked authority or exceed the original
absolute and 900-second limits. Challenge scope, browser, purpose, predecessor,
generation and original times are immutable; binding occurs once and stages move
forward. Attempts start pending and settle once, with immutable identity, keys,
kind and creation time. Buckets retain immutable identity/kind, finite expiry,
and cannot be deleted before expiry or while a pending attempt refers to them.
Runtime inserts cannot manufacture terminal challenges/attempts or future-dated,
overlong sessions. These structural guards do not independently verify factors
or make a compromised runtime credential harmless.

Preserve audit -> outbox -> optional denial -> anchor-head insertion order.
Audit insertion checks the old head and next sequence; head advancement checks
the exact already-inserted audit and outbox. Preserve existing epoch-only bumps
without inventing a journal advance. Runtime events identify the actual checked
runtime role and a closed authentication-operation set, never impersonating
installer operations. Invoker trigger queries receive only their required named
SELECT columns. Existing immutable history and scope constraints remain enforced.

The private interface is challenge(browser, purpose=login, prior_session=None),
password(challenge_id, browser, username, password, trusted_ip), second_factor
with trusted_ip and optional recovery selection, and current_session with optional
sensitive checking. Initial challenge creation uses private stage unbound, null
account binding and the original 300-second deadline; the eventual public
projection remains password_required. Alter migration 25's account_key NOT NULL
and closed stage constraint accordingly. Distinguish unbound, bound-unknown and
consistently bound-known account states, including disabled or not-yet-enrolled
accounts without granting authentication. For a known account, operator identity
and revision are present together; enrollment may be null only when its captured
active enrollment is null. A later enrollment cannot replace that observation.

The first shape- and browser-valid password submission atomically binds the
keyed username and its current identity/revision/enrollment observation once.
An unknown username binds its key with null identity and cannot adopt a later
account creation. Sensitive authentication also binds the captured predecessor.
A different username cannot rebind the challenge. A definite password or capacity
refusal retains committed binding without granting authority; capacity refusal
returns an internal refusal inside the transaction and reports it only after
commit, without starting factor work. Recheck the original deadline before that
commit. Unexpected transaction failure remains uncommitted. Preserve account/IP
ceilings, unresolved reservations, cancellation ownership and original deadlines.

Verify restricted runtime SQL grants and forbidden owner escalation, protected
column mutation, counter/slot rollback, session revival, challenge rebinding,
attempt reset, unsafe bucket deletion and history rewriting. Verify actual
concurrent different-name binding, unknown-account-later-created, capacity refusal,
lost responses, original expiry and sensitive predecessor checks. Preserve every
existing factor, enrollment, custody-loss, disclosure, last-operator, concurrency,
cancellation and lock-wait scenario. Retain the frozen migration-25 denial proof;
current migration-26 tests replace only its newly authorized read expectations.
This prerequisite leaves all public local-authentication routes and recovery
opening closed. External delivery, verified tail completeness, replay application
and a protected successor-generation transition need their separate recovery owner.

The ten-file private runtime-authentication owner is now integrated after
independent source and final evidence review. Sixty-two unit and all 66 declared
local PostgreSQL/HTTPS cases pass with no skips. Eighteen post-repair unit cases
repeat a subset, not additional coverage. The original enrollment/journal case
now passes after the three-line SQL alias correction; prior native and diagnostic
failures remain recorded. Exact source/runtime inputs and 286 successful cleanup
observations, including repeated identities, are independently verified.
This qualifies the private runtime-role component, not public authentication,
tenant authority, recovery reopening or complete slice acceptance.

#### Protected local-operator opening and platform dispatch

Select one protected opening producer in the existing local-operator owner.
Opening is a durable produced transition, not a supplied readiness flag,
authentication result, published-prefix receipt or pending-outbox count. Reuse
the checked migration identity, exact deployment/environment scope, protected
recovery generation, exclusive platform guard and immutable audit/outbox.
Do not create a tenant principal, new permission, recovery service or parallel
configuration store. Prior private authentication proofs keep their original scope.

The producer establishes original installation lineage, the exact immutable
journal pin UID/digest and genesis, a currently usable explicitly enrolled local
operator, and actual independently qualified recovery for those exact inputs.
Fresh opening is allowed only for the original once-provisioned installation;
absence of rows or a new bootstrap Secret cannot select this branch. Restored
opening additionally requires the original source's complete fenced cut, verified
external tail and deny-only replay, old-writer exclusion and a protected successor
generation. A restored database, current prefix, protected file alone or caller
evidence object cannot establish those facts. Missing producers keep opening closed.

Keep current opening on the existing platform anchor: monotonic opening revision,
closed/open/fenced state and an immutable opening-event reference. The event binds
exact scope, original initialization identity, pin/genesis and actual recovery
qualification evidence identities. Runtime compares current opening, protected
generation and operator/session under the same platform guard. Runtime cannot
publish opening, clear a fence, rotate generation or mint its own grant. Fencing
invalidates a captured opening revision; earlier out-of-lock factor/custody work
must recheck it before commit. External work runs outside SQL transactions;
reacquire the guard and check exact original cut, inputs, deadlines and expected
revision before atomic audit/outbox/opening commit. Exact lost-response replay
returns the original receipt only after current protected authority and never
reopens a subsequently fenced scope.

The first producer may qualify fresh opening only with real installation and
independent-recovery predecessors. Restored opening remains unavailable until
the successor-generation journal/replay handoff is selected and implemented:
journal v1 starts each generation at sequence zero, while current local audit
sequencing is monotonic and the anchor forbids generation mutation. Do not reset
history, relabel old records, thaw a frozen head or promote a prefix into a complete
barrier. Existing denial acknowledgment and recovery-copy obligations remain;
a one-time opening event cannot make later unacknowledged denials recoverable.

Public local authentication consumes this producer; it does not create readiness.
Dispatch local tokens through the local authentication owner, tenant tokens through
the tenant session owner. A local SessionView retains null tenant/provider/project
fields and the real operator identity. Platform permissions require explicit
protected installation authority; factor success alone grants none. Recovery-only
sessions retain their already specified restricted scope. Separate enrollment-only
bootstrap inputs from shared runtime scope parsing so qualified runtime accepts a
null bootstrap reference without recreating consumed authority. Still validate the
full profile, physical deployment name, environment, namespace and generation.

The separate PlatformFederationActivate request adds required audited reason to
the existing activation fields. Preserve local authorship through the same
federation candidate/credential/test/activation owner and current recent-password/
MFA checks. Target tenant ownership never makes the platform actor a tenant user.
HUMAN-ACCESS owns its exact reason, actor and receipt rules. Public mounting and
positive platform activation remain unavailable until the actual opening,
actor-storage and independent recovery prerequisites are qualified.

The separate platform request, exact-text decoder, OpenAPI operation reference
and generated client/runtime definition are now implemented. All 161 earlier
runtime definitions remain byte-identical; the existing tenant request is
unchanged. Focused verification passes 170 distinct contract cases: 77 new Python,
48 new AJV, 44 existing tenant cases and one closure check. A separate guard
successor passes 30 repository tests and two private controls while retaining
historical fixtures and exact original/current operation bindings. This proves
the request contract, not actor storage, audited activation or public mounting.

#### Local authentication denial replay facts

Include the source facts needed for later deny-only recovery in migration 26's
existing event owner and guards. Each newly inserted audit record adds
replay_facts_version exactly 1, recovery_generation equal to the current anchor,
and a closed replay_facts array of at most two entries. The existing canonical
hash of previous head plus event record binds these fields. Add no second ledger,
table, migration number, service, public DTO or generated contract.

Use these exact operation/fact pairs and ordered payloads:

- Initial enrollment.prepare emits bootstrap_consumed with bootstrap_id,
  secret_uid, operator_id and enrollment_id; other prepare events emit no facts.
- enrollment.disclosure_claim emits disclosure_claimed with operator_id and
  enrollment_id; enrollment.abandon emits enrollment_abandoned with those fields.
- Successful enrollment.confirm emits enrollment_committed with operator_id,
  committed account_revision, enrollment_id and nullable predecessor_enrollment_id,
  followed by totp_consumed with operator_id, enrollment_id and accepted counter.
- session.login emits totp_consumed with those same fields; session.recovery emits
  recovery_slot_consumed with operator_id, enrollment_id and consumed slot.
- operator.disable emits operator_disabled with operator_id, committed
  account_revision and nullable enrollment_id.
- Both enrollment.custody paths and every factor.result emit an empty array.

Revisions and counters are bounded exact integers; recovery slots are exact
integers from 0 through 9. Construct facts only from locked authoritative rows and
actual accepted factor results, never request-provided fact dictionaries. Capture
confirmation's predecessor before replacing the account pointer. Initial prepare
records bootstrap consumption in its existing transaction, before out-of-lock
factor work or custody dispatch. Confirmation or session events own successful
factor consumption; the later factor.result must not duplicate it. Failed factors
emit no consumption fact.

Keep the existing 4096-byte PostgreSQL record bound. Bound the private builder;
fact construction, validation or database size failure rolls back the entire
transition. Preserve audit -> outbox -> optional denial -> head order and runtime
actor/operation restrictions. Closed guards reject missing, extra, reordered or
malformed facts and bind subjects and current counter/slot state. They do not
independently prove factor verification or recover a predecessor pointer after
replacement; the owner retains that locked preimage. Runtime cannot emit installer
facts or gain access to bootstrap/disclosure fields for this addition.

Export no passwords, verifiers, seeds, recovery codes, nonces, session tokens or
session hashes in these facts. Later recovery fences every old session, challenge
and proof with an independently authorized generation; it never reconstructs
sessions from this stream. Historical migration-25 records and hashes remain
unchanged and are not retrospectively replay-complete. No external receipt,
acknowledgment, checkpoint, replay application, generation transition or opening
flag is implemented or qualified by this fact producer.

Preserve all original scenarios and verify exact facts for initial/additional/
replacement enrollment, disclosure failure, abandonment, TOTP/recovery winners,
disabling and failed factors. Include restricted-runtime malformed-fact SQL,
actual PostgreSQL size-bound rollback, predecessor capture, single consumption
emission and fact mutation changing the event digest. Retain original migration-25
proof separately from the new guarded runtime and event behavior.

#### Tenant custom role definitions and current authority

Implement the existing tenant custom-role create/update/delete contracts with
current tenant.access.manage, ordinary session/Origin/CSRF/contract identity,
strict revision CAS and scoped idempotency. Create and update return AccessRole;
delete returns AccessMutationReceipt. Definitions belong to one tenant and have
tenant or project scope. Release-owned built-ins cannot be edited or shadowed.
Enforce the packaged custom_assignable permission ceiling and matching scope;
retain the current schema limit of 44 permissions. Role administration alone
never grants the administrator content access.

Keep a durable tombstone after deletion and never reuse a role identity. Reject
deletion or a scope change with HTTP409 while assignments exist; administrators
must explicitly remove those assignments first. An unassigned definition may
change scope through the existing update contract. Name/permission revisions of
assigned roles remain supported under the tenant authorization write guard.
Empty permission sets are valid definitions but convey no effective grant and
cannot make a pending principal active. Suspension always wins over membership
and role reconciliation.

Use one transaction-scoped current-role resolver for session authority, tenant
and project assignment validation, affected-principal reconciliation, role
catalogs and current Case audience eligibility. Resolve requested or actually
assigned identities; do not load an unbounded custom-role inventory into every
session. Catalog discovery remains bounded and tenant-scoped. Custom project
roles may be assigned through the existing project-owned and tenant-owned group
paths; project administrators cannot edit role definitions.

A forward migration stores tenant-qualified definitions and enforces forced RLS,
immutable identity, scoped shape/permission ceilings and tombstones. Extend the
existing tenant journals with a disjoint role-definition branch using null group
and user fields; never fabricate a group identity. Preserve every predecessor
group, assignment and user-event predicate and append-only/exact-parent guards.
Every role command commits its audit, tenant epoch and outbox with the definition.
Updates fence all affected principals/projects; permission removal also records
a denial. Assigned-role mutations, assignment creation/removal and current reads
serialize on the same tenant guard. Replay preserves the original result and
never repeats grants, updates, fences or journals. Current authority and expiry
are rechecked before commit; SQL failure rolls back the complete transition.

Prove native HTTPS/PostgreSQL CRUD, exact replay and conflicts, both assignment
owners, cross-tenant and reserved/builtin denial, current permission removal,
empty-role reconciliation, concurrent update/assignment/delete, lost replies,
rollback and expiry while waiting. Verify migration upgrade retention, RLS,
append-only journal custody and packaged source execution. Align existing role
selection consumers without adding a definition editor in this unit. Full
SLICE-146, its phase predecessors, full IAM/browser and distributed revocation
qualification remain open.

Local source now implements this boundary through migration 39, existing HTTP
routes and transaction-scoped role resolution. Twenty-six native HTTP/PostgreSQL
cases cover role commands, both assignment owners, current permission removal,
empty grants, competing assignments/edits/deletion, actual lost HTTPS reply,
current-authority replay, expiry and SQL rollback, foreign-tenant refusal and
both guarded Case-audience phases. A separate 24-case combined run covers the
new populated migration, retained group/assignment/session-event history,
restricted SQL custody and predecessor migrations. Existing assignment selectors
pass 259 focused UI checks; updated audience unit models pass 82 checks. The
installed-wheel smoke, frontend build/type check and 30 design suites pass.
These results are local source and controlled-fixture evidence only.

Custom role records now enforce the command permission/scope ceiling, non-builtin
identity and positive bounded revision in the shared schema and its packaged
copies. Audit events accept the full current permission catalog. Explicit
project.view or tenant.projects.manage is required for project metadata listing
and detail even when a custom role grants other project permissions; an empty
role never creates project visibility. Full slice and deployment qualification
remain open as described above.

#### Tenant role-definition Settings

Add tenant Settings for current role discovery and custom-role create/update/delete
through the existing S146 APIs. Require current tenant.access.manage and the exact
route tenant, independently of the selected project. Builtins are visible and
immutable. Generate scope-specific permission choices from the canonical human
access catalog; include only custom_assignable keys, retain the 44-permission
limit, and never infer read grants. Explain empty-role behavior and the requirement
to unassign before deletion or changing scope. Review name, declared scope,
permissions, expected revision and deletion impact before each explicit command.

Use bounded paged discovery with tenant/cursor/identity/revision validation.
Validate successful role records or deletion receipts against exact target,
revision, body and canonical same-origin relative Location. A successful command
clears old views and refreshes tenant authority before further editing. Stale
revision or assigned-role 409 is a first-request rejection requiring a new review;
a rejected retry cannot erase uncertainty about an earlier attempt.

Retain token-free original command metadata in the existing session outcome owner
across navigation and access refresh, scoped to tenant and principal. Retain the
exact body only inside the mounted editor. Share the existing tenant-access
mutation barrier with membership/assignment Settings. An unresolved role command
blocks fresh tenant-access mutations. Lists and role metadata never prove that
an earlier command succeeded. Retry only the original body/key after explicit
user action and within a server-provided live retry window; invalidate that window
on page lifecycle changes. No automatic retry, regenerated body, Web Storage or
cross-tenant recovery is allowed. Remount without the body retains uncertainty.

Verify focused validators, shared-barrier/session transitions, malformed and
foreign results, 409 and unknown-response behavior, expiry and stale asynchronous
responses. Run a frozen local browser/API/PostgreSQL trial of role creation,
assignment, permission edit, assigned scope/delete refusal, explicit unassignment
and deletion, plus builtin immutability, keyboard/mobile layout and independent
journal/fence observations. This is a scoped SLICE-099 contribution; IAM-21–26,
its W05/SLICE098 prerequisites and full production/restore qualification remain
open. No user-directory or role-inheritance mechanism is added.

The local editor now implements this boundary. The complete frontend suite passes
2,450 checks; type checks, production build, formatting and deterministic generated
contract checks pass. Shared authority refresh now fences and aborts stale work
even during an unrelated shell command. Regression tests cover blocked refresh,
success and failure across navigation, plus metadata-only uncertainty and exact
explicit retries. Final changed-scope review reports no remaining findings.

A frozen 1,485-file local browser/API/PostgreSQL trial performs ordinary login,
project creation and seven role/assignment commands. Two assigned-role commands
return 409 without changing any observed role, assignment, principal/project/tenant
fence or journal. Explicit unassignment then allows deletion with a revision-three
tombstone. Eight independent SQL snapshots verify tenant epoch two to seven,
project epoch one to four, reader epoch zero to three, five audit/outbox pairs and
three denial records. Builtin immutability, keyboard review, 390-pixel layout,
empty Web Storage and zero page errors pass. Owned API, database, volumes and
runtime directories are independently absent after cleanup. Pre-trial fixture
failures and a corrected locator assertion remain retained separately. These
results qualify this local workflow only; full slice and deployment claims remain
open. Existing bundle-size and control-regex warnings are unchanged.

#### Reviewed federation disablement Settings

Expose the existing disable_federation command through tenant Identity provider
Settings. Require current tenant.federation.manage and a different current
identity provider; explain that the server additionally verifies an active
tenant-administrator assignment. Do not infer that assignment from a permission
projection or substitute a local recovery checkbox. Review the exact saved
provider identity, candidate revision and impact: new sign-in and pending
callbacks stop, existing target-provider sessions are revoked, the candidate
credential is cleared and activation history remains retained. Self-provider
disablement is unavailable. Disabled/retired or incomplete candidates cannot
start another fresh disable command.

Use the existing AccessRevisionCommand and POST disable route. Validate HTTP 200,
the exact successor revision, disabled state, retained provider identity and
activation history, absent credential/test references and canonical relative
Location. A confirmed result clears stale views and refreshes tenant authority
before further editing; failure cannot regain stale authority through navigation.
Use one canonical session-owned federation-write barrier for activation and
disablement. Unknown disablement blocks new edits, tests, credentials and
activation across navigation; unknown activation blocks disablement. Existing
target credential/test uncertainty also blocks a fresh disablement.

Keep the original immutable disable body/key and candidate only in the mounted
control; retain only outcome identity in session memory. Retry explicitly with
the exact original command inside a server-issued live retry window. Page
lifecycle changes invalidate that window, including late responses. Remount
without the body retains uncertainty. A fresh definite rejection can settle its
own attempt; a denied retry, current disabled record or readback cannot settle an
earlier unknown attempt. Stale revision requires refresh and new review. Do not
retry automatically or persist command material in Web Storage.

Verify response binding, authority loss, navigation, cross-command barriers,
stale CAS and unknown/retry behavior. A frozen browser/API/PostgreSQL trial uses
two actual controlled providers: an administrator signed in through the alternate
provider reviews and disables a product-activated target. Independently verify
target-session denial, preserved actor access, disabled head/history, and atomic
tenant epoch/journals. Fixture identity and issuer registration are declared
setup; they cannot pre-perform tested activation or disablement. This contributes
to SLICE-086/W-06-C6 and IAM-18; IAM-16, complete IAM-18, SLICE-085/W05 prerequisites,
real corporate-provider and deployment/recovery qualification remain open.

The reviewed disablement control is implemented and locally verified. One shared
federation-write barrier also invalidates issued test continuations; a retry
cannot extend its original server-provided lifetime. Two negative regressions
failed before these review repairs and pass afterward. The full frontend suite
passed 2,468 tests before the repairs; the final focused run passed 124 tests,
with type, build, lint, format and generated-contract checks passing.

A frozen browser trial over the real API and PostgreSQL passed using two
controlled providers. Product test/callback and activation created the target's
active publication, and ordinary sessions authenticated through both providers.
Keyboard review and confirmation at a 390-pixel viewport issued one exact
revision-bound disable command and refreshed current tenant access. Independent
SQL verified candidate revision 1 to 2, tenant epoch 1 to 2, target-session
revocation and proof clearance, unchanged test/activation record counts and
publication identity, and one new revision, disablement, audit and outbox record.
Historical row contents were not compared byte for byte. Pending callback count
was zero before and after, so this UI trial does not prove in-flight cancellation.
Target session access returned
401; alternate session access returned 200. Session probes did not change the
captured postconditions. No Web Storage or browser errors were observed, and
the owned API, database, volumes and fixture directories were removed.

Earlier fixture setup and premature-navigation attempts remain separate
evidence. The latter performed disablement but discarded the mounted response
consumer, correctly retaining uncertainty; it did not establish normal confirmed
refresh. The fresh trial above establishes that path. These results do not close
the broader slice, prerequisite, corporate-provider or deployment gates.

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
<!-- FEATURE: FEAT-017 reqs=REQ-017 status=ready delivery=unassessed priority=P0 version=47 -->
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

The private protected installation reservation consumer is implemented, alongside
previously integrated structural installation/preview prerequisites. It consumes
preexisting original state and does not issue installation origin. See the
[consumer boundary](development/installation-intent.md). Whole-system execution,
genuine issuance and independent recovery remain unfinished.

#### Verification Evidence

Controlled native TLS Git tests verify actual exact-head reservation, concurrent
updates, lost replies, cancellation, protected-state refusals and bounded history.
Process tests verify limits and joined cleanup. A final cleanup result-admission
race was reproduced in four regressions and repaired at the process/reservation
owners; the same four regressions now pass. A later combined trial exposed a
transient inconclusive process-group probe during termination. Cleanup now
reconciles it within its original budget and retains custody if uncertainty
persists; focused native and controlled-fault checks pass. Failed and diagnostic
trials remain separate from subsequent product verification. Fixtures synthesize predecessor
state, never original installation authority. A separate fixture-assisted native
Kubernetes pending-worker trial verifies installed inventory and termination,
not combined installation or enrollment. Full acceptance remains open.

#### Combined product delivery amendment — 2026-12-05

Select the [product installation contract](contracts/behavior/product-installation.md)
as the successor to mandatory Helmfile orchestration. Standard Helm and Flux
are alternative release owners. Persist exact release coordinates and owner;
handoff requires quiescence, reconciliation and an explicit transfer. Package
the deterministic lifecycle runner as finite product Jobs/commands, with one
implementation for both modes. It is neither another wizard nor a continuous
release controller. Under Flux it observes delivery, never applies competing
Helm changes. Preserve I-00–I-10 prerequisites, immutable operation/attempt
identity, migration locks/checksums and independently verified activation.
Jobs must not depend on services they unblock; delivery readiness must not
create a dependency cycle with lifecycle readiness. No final post-install hook
can stand in for these phases.

The combined-chart catalog, ProductInstallationPlan and structural values/graph
compiler are implemented prerequisites. Delivery adapters and the original
installation producer remain required work. Existing standalone chart/Helmfile
proof is predecessor evidence. W-01 completes original verification and delivery
composition; W-02 supplies runtime assembly and W-08 qualifies both modes,
interruption and upgrade without cxcli. No whole-slice delivery status advances.

#### Protected installation reservation prerequisite — 2026-12-06

Select a private lifecycle-owned smart-HTTPS Git reservation consumer with an
explicit `--force-with-lease=ref:expected` and atomic single-ref update. Preserve
one deterministic SHA-1 commit, exact parent and canonical nonsecret intent.
Its installation-domain key is SHA256 of canonical `[cluster_uid,
release_namespace, release_name]`; the namespace-identity convention below
specifies `cluster_uid` without asserting physical-cluster uniqueness. The original protected bootstrap record immutably binds repository,
ref, inventory prefix, source/release/configuration, owner and recovery references.
It is separate from task publication grants and runtime repository credentials.

Require the preexisting canonical protected operation record, exclusive local
serialization and durable monotonic bound/prepared/dispatched/observed phases.
There is no creation/reset API. Missing or rebound state always refuses. Persist
the exact candidate before dispatch and the irreversible dispatch marker before
one push. After ambiguous delivery, resume only by bounded independent readback
of the original candidate ancestry and unchanged inventory; never allocate or
resend an attempt. Closed Git environment, fixed trusted toolchain, authenticated
pinned TLS, bounded process/output/deadline and cleanup custody apply. Aggregate
workspace containment is a lifecycle-host prerequisite, not a polling claim.

This is an implementation prerequisite under S024/W02-C3/P43, not the once-only
producer. Filesystem ownership cannot detect restoration of a previously valid
record or independent duplicate stores. Genuine bootstrap issuance, externally
retained anti-rollback custody and target uniqueness across hosts remain required.
Keep combined installation and configuration-origin admission unavailable.
Synthetic preexisting fixture state proves only the consumer; it never proves
installation birth, journal genesis, recovery or opening authority.

Validate against an authenticated native TLS Git fixture: deterministic first
reservation, exact replay, stale-head/concurrent CAS, actual remote update with
lost response, missing/tampered state, redirects/auth failures, cancellation and
independent exact commit/tree/ref observations. Retain failed trials and separate
fixture setup from product effects. Generic REST non-fast-forward updates and
bare leases are rejected because they do not establish exact-old-head CAS.

#### Independent reservation dispatch witness — 2026-12-06

Extend the existing private reservation consumer with a required, lifecycle-owned
external witness in the independently selected recovery store. This is a concrete
anti-replay prerequisite, not original installation issuance or opening authority.
Keep the pending approved bootstrap, immutable cluster-identity observation and
recovery-authorization joins explicit; fixture-created original state proves none
of them. No public command, new service or parallel runtime authority registry.

Reuse JournalStorage and its existing bounded authenticated S3 child owner.
Select a regular versioned bucket with a fixed independently approved binding,
namespace and physical-target key. Changes to deployment IDs or configuration
cannot choose another uniqueness domain. Bind canonical nonsecret intent,
repository/ref/prefix, original expected parent, deterministic candidate and exact
storage location. Exclude local custody paths and credentials so independently
hosted copies can reconcile the same command. The caller must retain the exact
qualified binding; a private constructor is not proof of its authorization.
Use one canonical local record format aep.installation-reservation.v2, adding a
closed witness location with storage_binding_id, endpoint_url, region, bucket,
namespace and ca_sha256. Compare it with the actual JournalStorage binding and
pinned CA before any network operation. Reject v1 rather than silently migrating
or inferring a location. The private reserve_intent entry requires an
InstallationWitness owner; no optional bypass. That owner retains and joins its
actual JournalStorage children, including uncertain cleanup, without accepting a
caller-supplied transport implementation. Its exact object key is the bound
namespace plus /installation_reservations/ and the existing physical-target key.

Create the original prepared witness with If-None-Match only on the invocation
that moves local bound state to prepared. Persist that local phase first; a crash
before creation may strand the attempt. An existing local prepared state never
recreates missing external evidence. Reconcile an existing exact witness; reject
contradictory command or location bindings. Missing, malformed or uncertain
observations cannot authorize a push. Verify non-null version IDs and exact
version bytes; ETags remain opaque condition tokens, never content digests.

Persist local dispatched state before the external prepared-to-dispatched CAS.
Only the invocation receiving a successful conditional PUT response for that
transition may perform the one push. A GET, retained success record, restored
local phase or later observation of dispatched never grants another send.
Unknown CAS response, marker failure, cancellation or crash may permanently consume
automatic sending; absent remote effects never justify retry or takeover. A delayed
winner may still send, so recovery cannot release or replace it without independent
old-writer quiescence. Distinct monotonic phase contents prevent protocol ABA.

After independently reconstructing and observing the exact reserved commit, the
consumer may conditionally mark the witness observed. Returning observed requires
both current Git evidence and matching external evidence. Readback reconciles lost
responses without resending the push. No observation becomes a reusable authority
token for initialization, genesis, migration, activation or public opening.

Conditional-write support is documented for Nebius regular buckets; configured
atomicity, retention and administrative separation remain live qualification.
Versioning is not WORM. Safety does not depend on a GET being the latest head:
a fresh successful conditional dispatch transition is required. It does depend
on atomic conditions and intact independent custody; deletion, replacement or
rewinding that custody is outside this prerequisite's proof. Do not import AWS
strong-consistency guarantees or filesystem-bucket condition semantics.

Validate real authenticated TLS Git plus the existing native versioned S3 fixture:
one dispatch across independent host directories, contradictory command/location,
stale observation and rejected CAS, lost CAS reply, crash boundaries, restored
local plus remote branch state, delayed writer and lost push reply. Independently
count actual pushes and inspect exact witness versions/commit ancestry. Retain all
failed trials; native fixture proof does not qualify Nebius or complete S024.

#### Reservation witness delivery evidence — 2026-12-06

The required external witness and canonical local v2 binding are implemented
in the existing private reservation consumer. Thirty-nine focused unit checks
pass. The built distribution, installed in an isolated environment, passes all
47 native authenticated TLS Git and versioned S3 cases, including cross-host
contention, stale observations, lost replies, restoration, cancellation and
contradictory evidence after dispatch. The actual storage server rejects wrong
signatures. Independent cleanup checks confirm termination and removal of the
owned trial processes, temporary directories and storage containers.

The source distribution and wheel retain the exact authored Python sources;
the canonical installed-wheel smoke check passes. These are local fixture and
installed-artifact results. Nebius recovery-store qualification, genuine approved
bootstrap issuance, immutable cluster identity, recovery authorization and
combined installation remain open. FEAT-017 and S024 are not fully accepted.

#### Reviewed original installation inputs — 2026-12-06

Select a private, side-effect-free reviewed-original preflight in the existing
product deployment lifecycle. It consumes immutable original configuration,
release, artifact and plan bytes; selected values, retained builds and release
owners; pinned verifier inputs; and bounded original repository-review inputs.
It always invokes the actual content, reference, compatibility, archive and
composition owners. Caller-created verification objects, booleans and retained
receipts cannot replace those observations.

Share the existing original-verification path with product preview; preserve
its canonical plan, complete retained history, configuration digest, selected
product archive and installed-chart equivalence checks. Preview keeps its current
local-only behavior and Helm renderer; it does not acquire a new repository
network dependency. Share verifier cancellation, deadline and cleanup custody
rather than adding a second detached verifier worker.

The reviewed-original path additionally calls the existing concrete repository
review reader with its closed provider profile, independently selected scope and
pinned TLS inputs. Require the exact deployment/environment scope and original
identity selectors before local tool or repository I/O; a project-scoped review
cannot satisfy this boundary. Reuse one canonical comparison of signed configuration against
observed review: merged commit, reviewed source/compiled payload, release manifest,
schema, repository/environment/deployment scope, directory, review request,
review-policy digest and reviewed head must all agree. Keep persistence-specific
receipt construction with the configuration-evidence owner. The new path neither
opens a database connection nor retains evidence through that owner's SQL API.

Return immutable content and a review projection with exact source digests and
observation times. Omit full review-evidence bytes and the raw reader-secret
reference from that projection; retain the original evidence digest and observed
semantics. Keep reader credentials transient and excluded from results,
representations and errors. Pin and copy the actual verifier into the owned
private execution directory; bound all inputs and elapsed work. Cancellation
joins actual verifier/client owners, including repeated cancellation and uncertain
cleanup. Retain one original client-close task: an unfinished task can later prove
quiescence, but a failed or cancelled close cannot be retried into an assertion
that detached connections stopped. No caller-supplied transport or verifier
callback establishes proof.

This establishes authenticated content plus observed review correspondence;
it does not authorize installation, import, activation or runtime access.
Independent authorization of trust/target/recovery selections, immutable target
identity and once-only original issuance remain required. Referenced release
qualification artifacts remain subject to their existing authenticity limits.
Do not write Git reservations, external witnesses, Kubernetes resources or SQL
from this preflight, and do not enable combined apply.

Validate exact positive originals and mismatched signed/observed commits,
configuration payloads, manifests, schemas, scopes, directories and review heads.
Use real pinned signature verification and authenticated TLS repository fixtures;
preserve preview regressions, installed-artifact identity and resource cleanup.
Fixture results do not qualify a hosted repository or full installation.

#### Reviewed-original delivery evidence — 2026-12-06

The private preflight, shared original verification and canonical review comparison
are implemented. The deployment-only input boundary rejects mismatched selectors
before observation. Client cleanup retains its original task and unresolved owners;
a failing actual connection-pool regression established the false-quiescence defect
before the repair. The focused reader/preflight suite passes 191 checks, including
sanitization and cleanup custody through the public reader and persistence wrappers.

All 23 source-native and 23 installed-wheel cases pass with actual pinned signature
verification, authenticated TLS repository observations and local Helm preview.
The installed replay uses packaged schemas, permissions and runtime lock without
source resource substitution. Eighteen existing PostgreSQL retention and TLS-reader
regressions pass. The source archive and wheel preserve the authored package bytes;
the canonical installed-wheel smoke check also passes. Independent checks establish
cleanup of the owned children, listeners, verifier directories, trial directories,
database container and volume. Earlier failed trials remain retained separately.

These results verify this component and its existing consumers. They do not
establish hosted repository qualification, authenticity of every referenced release
qualification artifact, approved original bootstrap issuance, immutable target or
recovery binding, installation, activation or runtime qualification. FEAT-017 and
S024 remain incomplete.

#### Existing installation-target observation — 2026-12-06

Select a private authenticated observer of existing target identities. Represent
`cluster_uid` by the original `kube-system` Namespace UID as an explicit
installation-domain convention. Record the separately pinned original control
Namespace UID. Kubernetes assigns UIDs to object lifetimes, not physical clusters:
cloned or restored state may retain both UIDs, and changed UIDs mean a continuity
discontinuity, never permission to declare a new installation.

Consume a closed protected expectation document containing the exact HTTPS API
origin, independent CA digest, deployment/environment identities, finite expiry,
and both namespace names and distinct original UIDs. The system namespace name is fixed;
the distinct control namespace must equal the runtime namespace. Runtime CA and
rotating token references remain deployment-owned. Validate selectors, endpoint,
expiry and a single captured CA against its independent digest before network
I/O. Protected file ownership establishes input custody, not approval. This
observer neither discovers replacement originals nor authenticates the human or
platform decision selecting those bindings.

Reuse the existing bounded Kubernetes reader with fixed GET routes, current reads
without resource-version query selectors, explicit CA trust, disabled environment
proxies and redirects, per-request token reopening, strict JSON and response,
request and total elapsed bounds. Observe both namespaces twice and require equal
name, UID and opaque resource-version observations; reject deletion, missing or
foreign objects, malformed responses, expiry and changing bindings. Do not compare
resource versions numerically or claim an atomic cross-object snapshot. Return
immutable identity observations, expectation/CA digests and bounded timestamps;
credentials, raw response bodies and authorization grants are absent.

Reuse one concrete asynchronous client cleanup owner for this observer and the
existing repository-review reader. Preserve the original close task, bounded
repeated-cancellation handling and sticky uncertainty after failed cleanup.
Each caller retains its own sanitized cleanup error and actual owner; a completed
failed close must not be retried into false quiescence. Keep unrelated Kubernetes
ownership and mutation owners behaviorally unchanged.

The public installation/apply path remains disabled. No namespace, bootstrap Job,
Git intent, witness, database anchor, InstallationLocator, journal pin or genesis
is created. The later installation producer must independently authorize target
and bootstrap selection, join the fixed recovery witness and original journal
lineage, and establish old-writer exclusion where required. This observation
cannot replace those owners or authorize recovery/opening.

Validate real authenticated TLS GETs and exact method/path counts; wrong CA/token,
redirects, authorization denial, absence, replaced/deleting namespaces, changed
resource versions, oversized/truncated/malformed responses, deadline and repeated
cancellation. Preserve the repository-reader cleanup regressions after sharing its
owner. Frozen installed-wheel replay and independent resource cleanup are required
for component proof. Synthetic fixture identities do not qualify a live cluster
or original bootstrap authority; FEAT-017 and S024 remain incomplete.

Source basis: Kubernetes [object UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/)
and [API resource versions and deletion](https://kubernetes.io/docs/reference/using-api/api-concepts/),
retrieved 2026-12-06. The installation-domain convention and fail-closed continuity
handling are product decisions, not Kubernetes guarantees of clone exclusion.

#### Target-observer delivery evidence — 2026-12-06

The private observer, closed original-target expectations and shared asynchronous
client custody are implemented. Actual CA capture and its digest precede TLS;
the same bytes establish trust. Equal UIDs for the distinct original namespaces
were reproduced as an invalid accepted input, then rejected before client creation.
The final combined target, Kubernetes ownership and repository-reader unit suites
pass 315 checks, including unchanged cleanup failure custody and final freshness.

Thirty-five source-native target cases pass with authenticated TLS and synthetic
original pins. The installed source-distribution-derived wheel passes those cases
plus ten existing Kubernetes/repository-reader TLS regressions: 45 total. All 1,240
runtime inputs and 311 installed application/deployment package files remain
unchanged. Independent postflight observes all 47 installed-trial listeners and
35 protected target directories absent, matching owner cleanup records and an
absent trial process. Canonical wheel smoke and focused lint pass. Multiple
queued native cancellations are distinct from the unit cases that interrupt
asynchronous cleanup. Test expectation alignment preceded the native trials;
its earlier source and the negative input regression remain retained.

These are component and installed-artifact results. They do not qualify a live
installation target, platform/bootstrap approval, original journal issuance,
recovery continuity or whole-system execution. FEAT-017 and S024 remain incomplete.

#### Original reservation-state issuance — selected 2026-12-06

Entrust the existing out-of-cluster installation/recovery custodian with original
installation approval. Before running the product, that platform role provisions
and independently retains one original authority artifact in the protected
installation environment. The fixed artifact binds the complete uniqueness tuple
(original cluster-domain UID, release namespace and release name), original API
and CA, distinct control Namespace UID, exact initial reviewed configuration and
release inputs, repository/ref/inventory location, stable installation/operation
identities and timestamp, and the independently fixed dispatch-witness location.
The product neither creates nor rotates this trust root. Another host must obtain
the same retained original; missing or conflicting originals mean unresolved
installation/recovery, never permission to choose replacement values.

Select a private lifecycle issuer that reads the fixed original-authority filename
from the independently selected protected installation environment. No candidate
field or separate authority-file argument selects it. Ownership and file modes
protect custody; the explicit custodian role supplies authority. Out-of-band
replacement of this trust root is outside product authorization and guarantees.
Profile changes, new deployment IDs, alternative credentials and repeated product
invocations cannot change the root's uniqueness tuple or recovery destination.

Consume original candidate bytes and invoke the existing signature/composition,
remote-review and authenticated target-observation owners. Pin the complete
credential-free original-input digest set, including trust and review selectors,
before I/O. Join the actual verified profile, selected release/plan, observed
review source, target identities and concrete witness location to the original
approval. Derive observed source/release/configuration associations from those
owners and compare them with the original pins. The custodian pins a dedicated
inventory ref distinct from the reviewed source ref, with its initial expected
head equal to the actual reviewed merge and signed configuration revision.
Advancing inventory must not invalidate the original review by moving its source
branch. The custodian owns the concrete Git URL/ref association with the reviewed
repository identity; possession of a commit proves content availability, not that
repository mapping. Keep inventory outside all applicable configuration paths.
Reject mismatch before local reservation creation
or external mutation; caller-constructed observations and approval booleans are
not inputs. No new DeploymentProfile schema or parallel authority registry is
needed for these independently entrusted installation-environment facts.

After successful joins, durably create canonical v3 bound reservation state
with exclusive file creation, stable original IDs and exact protected Git
transport references. Its required transport CA digest comes from the original
custodian approval; the concrete Git owner verifies that digest on the exact CA
bytes copied into its private workspace before any Git process or network use.
Reject v2 records rather than adding a migration or optional unpinned path.
The fixed local transport input remains four path references; the issuer adds
the approved CA digest to its durable state. Reconcile an existing matching state without overwriting it;
conflicting or partial state fails closed. Preserve original lock ownership and
fsync ordering. Invoke the existing reservation consumer and witness lifecycle:
conditional creation serializes the fixed external domain, and only its fresh
dispatch CAS permits one Git send. Lost replies, restored local snapshots and
replayed issuance do not mint IDs, reset phases or regain a send permit. Retain
all real process/client/storage cleanup owners through cancellation and errors.

Target observation expiry bounds the original reads and admission to local state
publication and reservation start. It is not a reusable target grant or a claim
that target state remains current throughout subsequent bounded Git-only work.
The returned reservation observation establishes its Git/witness outcome only.
Later Kubernetes initialization must independently reobserve and admit its own
target effects through the owning lifecycle.

Validate negative joins before effects, ordinary issuance and exact replay,
competing hosts, interrupted publication, conflicting/partial local state,
changed release tuple or recovery location, cancellation and lost responses.
Exercise actual signed originals, authenticated review/target reads, TLS Git and
conditional versioned storage; independently inspect the original Git record and
external versions, then verify resource cleanup. Bind installed-artifact trials
to frozen source. Synthetic custodian setup qualifies the issuer boundary only;
real custodian provisioning/retention, provider storage and live deployment remain
separate qualification work. This operation creates no database anchor, journal
pin/genesis, enrollment or admission opening. FEAT-017 and S024 remain incomplete.

#### Original issuer delivery evidence — 2026-12-06

The private issuer is implemented with fixed original custodian inputs, actual
verification/review/target joins, exclusive lock-first state publication and the
existing reservation consumer. Canonical v3 state requires the original Git CA
digest; the concrete Git owner checks the exact bytes it captures. Earlier
records are rejected. Original IDs and phases survive matching replay; partial
or conflicting custody is not reset. No public installation route is enabled.

Two review findings were reproduced before correction: replacement CA bytes
reached the controlled first Git-process boundary, and expiry, deadline or
cancellation crossing the final authority recheck could still create local state.
The corrected CA capture and immediate pre-publication checks pass those same
negative controls. The CA negative control launches no process or network call.
One hundred focused issuer, state and witness unit cases pass; their remote-owner
substitutes establish unit boundaries only.

Both source and ordinary installed-wheel trials pass the same 63 cases: 28 issuer
journeys through actual signing/verification, authenticated review/target reads,
Git and versioned local storage; 25 existing reservation regressions; and ten
controlled POSIX process cases with synthetic executables. The latter are process
and cleanup evidence, not actual Git-server qualification. The final trials keep
all frozen inputs unchanged. The installed replay verifies 290 authored
application and 23 deployment package files against the source-distribution-derived
wheels, uses actual packaged resources and preserves the exact runtime lock.

Independent postflight in each final trial observes 1,911 recorded native child
PIDs, 162 listener ports, 53 fixture directories, 84 verifier directories, 28 target
directories and both exact local storage containers absent. Controlled process
cases retain their own process-group checks and explicit descendant observations;
those identities are not silently included in the native event counts. The
installed forwarding observer accounts for every bound listener. Earlier fixture
and predecessor trials, observer-only failures and their non-intervening rechecks
remain separate evidence; none is relabeled as the corrected final result.

This verifies the original reservation issuer and its installed artifact under a
synthetic explicitly trusted custodian. It does not qualify real custodian
provisioning/retention, a hosted review provider, Nebius storage, live Kubernetes
installation, journal pin/genesis, recovery or public opening. FEAT-017 and S024
remain incomplete.

#### Original journal initialization selection — 2026-12-06

The existing product deployment lifecycle owns a private once-only initializer
for the local operator journal. It invokes the actual original reservation issuer
and requires its observed reservation, then creates the original immutable pin
and exact genesis before publishing the InstallationLocator. No caller-provided
observation or boolean grants an effect. This unit creates no database anchor,
enrollment, restored generation, public installation route or admission opening.

The same explicitly entrusted installation/recovery custodian provisions and
independently retains two additional fixed protected inputs before product use:
`journal-authority.json` and `journal-binding.json`. The authority is closed
canonical `aep.installation-journal-authority.v1` with fields `format`,
`original_authority_sha256`, `identity`, `initialization_id`, `operation_id`,
`profile_sha256` and `binding_sha256`. Identity is the existing JournalIdentity;
the two operation identities are stable originals, never generated on retry.
The authority binds the exact original authority file, canonical approved profile
and existing closed JournalBinding bytes. Original reservation and journal
operation IDs are distinct. The original target, runtime namespace and independent
witness location remain inherited from the original installation authority.
The product cannot issue, replace or rotate these custodian inputs. Modes protect
custody; they do not establish the role's authority. Missing or conflicting roots
remain unresolved. Privileged out-of-band replacement is outside this trust model.

Reuse RuntimeScope, JournalBinding.from_profile, validate_pin and validate_head.
Derive the one pin name and head key from the original JournalIdentity, not a
candidate profile or binding digest. Construct the exact canonical pin with the
original initialization ID and the existing genesis grammar: publishing,
revision 1, sequence 0, zero event hash, null entry and null freeze ID. Capture and
validate all originals before remote effects and recheck them before dispatch.
No candidate field can redirect the API, namespace, credential Secret, storage
binding, bucket, prefix or independent witness.

Use the existing concrete LocalCustody and JournalStorage owners. Borrow the
journal credential from its declared immutable Secret with the original pinned
UID; do not accept ambient credentials or caller-supplied storage observations.
Construct the initializer's HTTP client from the exact approved captured CA bytes,
without reopening a mutable CA path. Its cleanup uses the existing
AsyncClientOwner, retaining the original close task and uncertainty after failure
or cancellation. Keep source-compatible consumers unchanged except narrowly
shared credential-borrowing or custody extraction required to avoid duplication.
Capture and verify the actual S3 CA bytes through JournalStorage as before.

A separate record at the independently fixed witness location tracks this
operation. Its deterministic key is `journal_initializations/<JournalIdentity
SHA-256>` below the original witness namespace. It is not a new registry or
service and does not reuse the reservation dispatch record as journal permission.
The canonical record binds both authority digests, exact pin/genesis digests and
the sole identity/location. Its irreversible phases are `prepared`,
`pin_dispatched`, `pin_observed`, `genesis_dispatched`, and `complete`. It records
the actual original pin UID and exact genesis ObjectVersion once established.
Every accepted observation verifies the exact non-null stored object version.

Only a fresh successful prepared-to-pin_dispatched conditional write permits one
Secret POST. Only a fresh successful pin_observed-to-genesis_dispatched
conditional write permits one create-only genesis PUT. A GET, restored local
state, missing local artifact, stale prepared version, or 404 cannot grant either
send. Conditional initialization and updates must use enabled versioning and a
qualified regular bucket with independent retention and no deletion, rollback or
unconditional-writer authority over these records. Phases and bodies never cycle;
the product has no delete/reset/replacement operation. Versioning alone is not
retention or provider qualification. A failed or ambiguous dispatch CAS grants
no effect, even if later reads observe its dispatched state.

Before pin dispatch, observe the original cluster and control Namespace UIDs
through the existing target observer. Check target freshness, cancellation and
the aggregate deadline immediately before each dispatch. Compare the POST reply
to the exact planned canonical pin bytes, retain its actual UID, and independently
GET the same UID/body. Bracket creation with fresh namespace observations before
advancing pin_observed or authorizing genesis. Kubernetes Secret addressing uses
namespace names: these checks detect replacement but cannot atomically fence a
concurrent namespace deletion/recreation. Any mismatch leaves the possible effect
unresolved and withholds the locator; it never establishes continuity.

After a successful genesis creation reply, retain the exact non-null version ID,
then GET that specific version and compare bytes with the planned genesis. Never
adopt the latest matching body, a same-name Secret with another UID or an unknown
original object version. Persist acknowledged effect identities in the external
operation record before reporting their durable establishment. Cancellation or
process interruption before that persistence may leave a dispatched operation
unresolved; it does not justify a resend, new identity or automatic adoption.
An unknown outcome can therefore require independently retained original evidence
and a separately selected recovery procedure; this unit has no manual override.

The complete witness retains the nonsecret InstallationLocator independently of
the application database and local files. Before local publication or matching
replay, freshly verify the original target, exact pin UID/body and exact genesis
version. Publish only the fixed protected `journal-installation.json` in the
original environment custody directory, exclusively and durably. Matching
existing bytes are replayable; partial or conflicting files are not overwritten.
A missing local locator may be reconstructed only from the completed independent
record plus those original resource readbacks. The unchanged LocalJournal
attachment consumer must validate the produced locator; attachment evidence does
not authorize enrollment or opening.

All remote work is bounded, cancellation-aware and joined before return, outside
database guards. Uncertain HTTP, SDK or Git cleanup retains its concrete owner.
No credential values enter operation records, diagnostics, Git or test evidence.
Source and ordinary installed-package trials must cover real transport owners,
concurrent initializers, stale reads, lost replies, interruption boundaries,
conflicting or replaced originals, cancellation/cleanup, exclusive publication
and attachment through the unchanged consumer. Fixture setup and independent
observation must not pre-satisfy product-owned transitions. Local HTTPS/MinIO
tests do not qualify live Kubernetes or Nebius storage, custodian provisioning,
retention policies or recovery without the original cluster. FEAT-017 and S024
remain incomplete until their broader acceptance is proven.

Official provider documentation rechecked through Nebius documentation MCP on
2026-12-06 confirms conditional PutObject headers, the filesystem-bucket
atomicity limitation and unique version IDs. For an existing bucket, first-time
versioning enablement can take up to 15 minutes; deployment qualification must
account for that before writes. This initializer does not enable versioning.
Sources: [S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)
and [object versioning](https://docs.nebius.com/object-storage/buckets/versioning).

#### Original journal initialization delivery — 2026-12-06

The private `installation_journal.initialize_installation_journal` entry point
now implements this selection. Its authority, witness and custody modules reuse
the actual reservation issuer, target observer, LocalCustody and JournalStorage.
The shared canonical profile projection and credential-to-storage construction
remain the same paths used by existing consumers. Cleanup retains concrete nested
owners and the original HTTP close task; SDK expiry cannot outlive the observed
target deadline. Locator publication follows cleanup and final original checks.

Forty-four focused unit tests pass. The same 33 integration cases pass from source
and ordinary installed wheels, using actual signed configuration/review/Git,
one authenticated TLS Namespace/Secret peer, versioned MinIO and a separate SQL
fixture prerequisite. The product creates the pin, genesis, external witness and
locator. Trials cover competing initializers, fresh-process reconstruction,
response loss, stale conditional versions, replaced originals, conflicting local
files, cancellation and uncertain cleanup. The unchanged attachment consumer then
uses product-created originals; initializer execution leaves its SQL baseline
unchanged. Nine existing attachment regression cases also pass, separately from
initializer provisioning proof.

Both native trials retain unchanged source, dependency and tool inputs. Independent
audits verify recorded children, listeners, containers, volumes and credential
directories are absent. Installed parent and child origins resolve to the ordinary
wheel installation, with all 294 authored application and 23 deployment package
files matching their source archives and wheels. The runtime lock matches source,
source archive and installed package; the canonical installed-wheel smoke passes.

This verifies the selected local composition, not live Kubernetes or Nebius,
custodian authority or retention qualification, abrupt-crash recovery, database
anchor creation, enrollment, admission opening or whole-system installation.
FEAT-017 and S024 remain incomplete.

#### Original database initialization selection — 2026-12-06

The existing deployment lifecycle owns a private original application-database
initializer after the actual original reservation and journal producers. It
invokes `initialize_installation_journal` itself; a caller locator, boolean,
database URL or constructed observation cannot authorize SQL creation. This
unit creates the original platform anchor and its exact journal attachment in
one transaction. It grants no enrollment, restored-generation authority,
configuration activation, public installation route or admission opening.

The same explicitly entrusted installation/recovery custodian independently
retains a fixed protected `database-authority.json` before product use. Its
closed canonical format is `aep.installation-database-authority.v1`: `format`,
`original_authority_sha256`, `journal_authority_sha256`, `identity`,
`operation_id`, `profile_sha256`, `binding_sha256` and `target`. Identity is the
existing JournalIdentity; the stable original operation ID differs from both
reservation and journal operation IDs. The binding digest covers the exact
approved profile's application DomainDatabaseBinding. Target contains exactly
`hostname`, `port` and `ca_sha256`. It selects one validated ASCII DNS hostname
and one integer TCP port, never a URL, address list or socket. The fixed
protected `database-ca.pem` supplies matching captured CA bytes. The fixed
protected `database-password` supplies the declared migration-secret-reference
credential: these bytes are transient, nonempty and bounded, with no value or
secret-derived digest in provenance, diagnostics, Git or evidence. This is an
explicit local custody projection of the approved secret reference, not a new
credential store. The product neither issues nor rotates these custodian roots.
Missing, changed or conflicting originals fail closed; file mode alone does
not establish the custodian's authority.

Validate the logical binding with the existing database owner and require
`application_db`. Reuse the captured journal authority, approved profile,
original target/control Namespace identities and exact produced locator.
Verify the genuine completed journal chain and freshly observe its original
target, pin UID/body and exact genesis version before the first SQL dispatch.
Require the current journal head still equals that original genesis before
creating an absent anchor; legitimate journal writers require the anchor.
Matching replay may observe an advanced journal and anchor without resetting
either. These observations establish original lineage, not restored-database
freshness, denial completeness, physical instance identity or old-writer
exclusion. Privileged out-of-band replacement remains outside this trust model.

A separate deterministic record at the existing independently fixed witness
location uses `database_initializations/<JournalIdentity SHA-256>`, below its
original namespace. It binds the original authority digests, exact logical and
physical target projection, operation ID, original target/control Namespace
UIDs, journal pin UID/body digest and exact genesis ObjectVersion. It has only
`prepared`, `sql_dispatched` and `complete` phases. Its expected immutable SQL
origin and attachment are fixed before dispatch. This is another operation in
the existing retained witness, not a new registry or service. The existing
versioning, conditional-write, independent retention and no-reset assumptions
apply unchanged. A GET, 404, stale version, restored local state or an absent
database never grants SQL creation. Only a fresh successful conditional
prepared-to-sql_dispatched transition grants one creation attempt. Ambiguous
dispatch CAS grants no send, even if a later read observes dispatched state.

Before consuming that transition, a bounded read-only connection preflight
checks TLS, connected migration role, database ownership, required schema and
absence of both rows. It cannot create or adopt rows. After dispatch, the fixed
SQL child performs one transaction under the existing platform advisory lock.
It rechecks the binding and requires both anchor and attachment absent, then
inserts both or commits neither. Refactor transaction-local helpers from the
existing LocalOperators and LocalJournal owners; do not instantiate enrollment
or Argon owners and do not create a second platform registry. The original
anchor begins at the existing zero counters and unenrolled state. A new
migration adds immutable original-installation provenance to local_platforms;
the closed provenance shape and update/delete guards are enforced in SQL.
Existing component-level anchors without this provenance remain explicitly
unproven and cannot be upgraded or adopted by this producer. The existing
component initialization/attachment operations are not installation authority.
The exact existing local_journal_pins record grammar remains unchanged.

After any sql_dispatched observation, including an unknown commit result,
only read-only reconciliation is allowed. Under the same platform lock it must
observe both rows with exact planned original provenance and attachment, while
preserving any progressed enrollment, epoch, sequence and head values. A missing
row, incomplete pair, unproven anchor or mismatch stays unresolved. It never
resends creation, recreates an empty restored database or resets counters,
even if an earlier rollback is known. A separately selected recovery protocol
is required for unresolved dispatched work. Exact row observation can establish
an acknowledged lost COMMIT outcome; child termination alone cannot prove
rollback. Complete witness publication follows independent exact SQL readback.
Matching replay requires the completed original journal chain and fresh exact
SQL checks. No durable local success file or supplied receipt can replace them.

Run all SQL in one fixed product-owned subprocess per bounded request with a
closed input protocol, isolated Python startup and explicit minimal environment.
Do not mutate the parent's environment. No inherited PG, TLS, dynamic-loader or
Python override can influence connection setup; private empty home/service/
password-file locations prevent default-file lookup. Pass the transient
password through an owned protected descriptor, never argv or environment.
Use a protected captured CA snapshot, not a reopened mutable original path.
No caller-supplied conninfo, arbitrary options or injectable child command is
accepted. Keep the entire creation transaction in a single child invocation.

Select the installed binary Psycopg implementation and qualify libpq 18.x;
record the actual nonsecret implementation and libpq version. Use fixed
parameters: one approved host/port, application database and migration role,
explicit password, `sslmode=verify-full`, captured `sslrootcert`,
`sslcertmode=disable`, `sslnegotiation=postgres`, `gssencmode=disable`,
`require_auth=scram-sha-256`, `channel_binding=require`, `connect_timeout=5`,
`target_session_attrs=read-write`, `load_balance_hosts=disable`, fixed empty
search path and fixed application name. Keep generic DSN validation unchanged;
this private closed constructor supplies no caller options. The existing
checked role/database/owner, SQL timeouts and transaction bounds still apply.
TLS authenticates the selected hostname through the captured CA; it does not
prove a unique physical PostgreSQL incarnation or exclude a restored clone.

One aggregate 420-second deadline and cancellation owner covers the actual
issuer/journal chain, fresh observations, witness operations, SQL children and
cleanup. Internal composition may pass a stricter deadline to existing owners;
it never extends their budget. Join all work before return. Reuse concrete
child/HTTP/SDK custody patterns, retaining owners and protected workspaces when
cleanup is uncertain. A nonsecret produced outcome is returned only after
fresh readback, complete witness persistence and confirmed cleanup; it is not
authority for admission. No asynchronous background job survives untracked.

Source and ordinary installed-package trials use real PostgreSQL 18.6 with
server TLS and SCRAM credentials, the actual journal initializer, HTTPS target
and custody owners, and conditional retained storage. Fixture setup may provision
schema and custodian roots but must not precreate either product-owned SQL row.
Cover atomic rollback between inserts, concurrent contenders, stale witness
versions, wrong role/database/binding, wrong CA/hostname/password and plaintext,
hostile ambient service/password/client-certificate settings, lost commit
replies, cancellation, retained cleanup uncertainty, missing/partial/restored
rows, changed original resources and preservation of advanced anchor state.
Independently verify SQL, remote identities and cleanup after writers quiesce.
These local trials do not qualify live Nebius/Kubernetes, operational custodian
provisioning, retention, recovery or the combined installation. FEAT-017 and
S024 remain incomplete and the accepted 190-slice denominator is unchanged.

PostgreSQL 18 connection, TLS and environment semantics were verified against
official documentation. Transaction-scoped advisory locks release on transaction
end; Psycopg connection contexts commit on success and roll back on exception.
Sources: [libpq connection parameters](https://www.postgresql.org/docs/18/libpq-connect.html),
[environment defaults](https://www.postgresql.org/docs/18/libpq-envars.html),
[TLS verification](https://www.postgresql.org/docs/18/libpq-ssl.html),
[transaction locks](https://www.postgresql.org/docs/18/explicit-locking.html),
[Psycopg transactions](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
and [libpq version observation](https://www.psycopg.org/psycopg3/docs/api/pq.html).

#### Original database implementation and local verification

Delivered the private original application-database initializer and migration
53. The lifecycle owner invokes the actual reservation/journal chain, binds the
independently retained database authority and TLS target, consumes one conditional
dispatch permission, and atomically creates the original platform anchor with its
exact journal attachment. Source and ordinary installed-package trials each
passed all 46 declared cases: 24 full-producer cases and 22 SQL cases. They
verified guarded creation, rollback, contention, connection isolation, interrupted
outcomes and read-only reconciliation without recreating or resetting originals.
Independent checks verified all 73 SQL children in each trial, unchanged frozen
inputs and resource cleanup. The ordinary sdist-to-wheel package retained exact
runtime source parity; current external frozen tests exercised that installed
runtime. The separately retained 109-case backend regression also passed.

Progressed-head preservation uses explicitly synthetic guarded journal setup;
it does not establish authentication or enrollment. These local results do not
qualify operational custodian issuance, live deployment, retention, recovery,
enrollment or admission opening. FEAT-017 and S024 remain incomplete; the accepted
190-slice denominator is unchanged.

#### Authenticated migration payload selection — 2026-12-07

Establish a private non-SQL preparation boundary before the later fresh-schema
operation. Build an ordinary application wheel, produce a deterministic RFC8785
migration sidecar from its exact bytes, authenticate both through the existing
signed release chain, capture the complete first-party package in protected
operation custody, then describe its canonical migration sequence in a fixed
fresh child. A caller-created verification record or digest of ambient installed
code is never authority. This contribution grants no SQL dispatch, schema
creation, original anchor, enrollment, activation or whole-installation acceptance.

Use a distinct release artifact instance under catalog `schema:aep-schema`, kind
`schema`, with explicit wheel and migration artifact selectors and distinct
coordinates. Preserve existing workload/model schema instances. The closed
`aep.application-migrations.v1` sidecar contains `format`, `domain=application_db`,
`predecessor=absent`, `target_version=53`, `runner=aep.application-schema.v1`,
`wheel={artifact_id,sha256}`, `runtime_lock_sha256`, `files`, `units` and
`postconditions_version=1`. Files contain path, bytes and SHA256 in ASCII order;
units contain version, fixed entrypoint, sorted source paths and checksum. Each
checksum hashes canonical version, entrypoint and exact selected file records.
The complete authenticated wheel closure separately binds executable helpers.
Identical wheel inputs yield identical sidecars; independent wheel-build
reproducibility is not claimed. No timestamps or absolute paths enter the artifact.

One checked-in declarative inventory under `ai_support/data/` owns application
migration order and execution through version53. Extract inline versions1/4 and
one application runner into the database owner. Preserve all existing SQL,
transaction, role, preflight and knowledge/memory behavior. The three-domain
development orchestrator and later schema operation share this runner. Normalize
private callable signatures at their owners; update historical test patch targets
without compatibility aliases. Ordinary wheels and sdists include the inventory;
no application/migration import occurs during isolated builds.

Validate bounded archive/member sizes, paths and installation layout before
capture. Include every regular first-party package/data file and generated
runtime lock; reject duplicate/case-colliding paths, traversal, links, encrypted
entries, bytecode, native extensions and unsupported layouts. Measure an ordinary
wheel before finalizing explicit limits. Bind exact sidecar and wheel artifact
instances to the genuinely authenticated manifest; never re-open mutable input
paths after capture or accept unrelated same-catalog artifacts.

Use a fresh trusted interpreter with `-I -B -S`, a fixed bootstrap and closed
request/reply. Reject preloaded first-party modules, verify the captured package
inventory immediately before importing it, and import only that captured package.
The child describes the fixed inventory without SQL, credentials, pip, hooks,
`.pth` execution, arbitrary entrypoints or child processes. The full locked
third-party environment, interpreter and native libraries remain independently
trusted prerequisites. Private workspace custody and read-only captured files
exclude concurrent product writers; ordinary imports do not defend against a
malicious same-UID or privileged writer.

Extract only protected attempt custody, nonblocking owner serialization, bounded
receive, exact direct-child join and retryable retained cleanup from the existing
database child owner. Concrete owners retain commands, environments, descriptors
and protocol validation. Preserve the database child command/environment,
1024-byte reply limit and observation semantics. Expose no generic caller-selected
command, environment, import or cleanup interface. Never release custody or return
success until the exact child and protected workspace cleanup are confirmed.

Verify real ordinary-wheel/sidecar production through genuine release signatures
and the actual captured child in source and ordinary installed-package trials.
Independently observe origin and exact cleanup. Exercise wrong artifact instances,
wheel/member/manifest tamper, missing closure, unsupported archive layouts,
captured drift, ambient-package shadowing, cancellation, spawn failure,
malformed/oversize replies, unreaped children and failed cleanup. Retain database
descriptor isolation and retained-workspace regressions and original failed trials.
Existing preview fixtures remain explicitly synthetic until actually replaced.

The subsequent SQL unit still requires separate fresh-only schema authority,
exact checksum/provenance rows and catalog predicates, a single acknowledged
dispatch permission, fresh readback after ambiguous COMMIT, and no automatic
resend after dispatch even after known rollback. Partial/restored/missing state
remains unresolved. Anchor creation must itself verify completed schema authority
and fresh SQL state; this description contribution does not satisfy that gate.
FEAT-017/S024 and the full190-slice objective remain open.

Packaging and child startup semantics were checked against the official
[wheel specification](https://packaging.python.org/en/latest/specifications/binary-distribution-format/),
[Python3.13 startup options](https://docs.python.org/3.13/using/cmdline.html) and
[setuptools package data](https://setuptools.pypa.io/en/latest/userguide/datafiles.html).

#### Authenticated migration payload implementation evidence

The ordinary application sequence now consumes its packaged 53-unit inventory;
inline foundation SQL and later application SQL retain their original owners and
transaction behavior. The deterministic sidecar authenticates the complete
first-party package and runtime lock, and the concrete non-SQL child imports
only its protected captured package after pre-import inventory verification.
The shared custody extraction preserves the database transport protocol.

A real ordinary sdist-to-wheel build and installed-wheel smoke pass. The measured
wheel is 1,016,194 bytes; its 313 package files total 4,552,213 bytes. The canonical
sidecar is 57,791 bytes. Every installed first-party file matches those wheel
bytes. The fixed archive ceilings remain independent hard limits.

Focused inventory, archive, custody, runtime-binding and package checks pass
238 cases. The frozen PostgreSQL migration selection passes all 77 cases.
Source and ordinary installed-package trials each pass 10 cases through genuine
signed originals and the actual captured child. They verify import origin,
artifact refusal, drift, cancellation, spawn failure and exact child/workspace
cleanup. Recorded database resources are independently absent after the trial;
the other foundation fixtures verify their exact cleanup through their owner.
All declared source inputs remain unchanged during their corresponding trials.

Review exposed a successful-result race with cancellation or expiry during
cleanup. Its negative controls fail before repair; the final owner checks again
after joining cleanup. Historical setup fixes restore defining migration
functions and suppress dependent units only while their prerequisites are absent.
The earlier failed trials remain evidence, not successful product qualification.

This verifies the local authenticated non-SQL preparation contribution. It does
not grant schema dispatch, original-anchor creation, enrollment or activation,
and does not qualify the preview fixture's synthetic images or compatibility
evidence as a published release. Fresh schema authority and one-shot SQL work
remain next; FEAT-017, S024 and the full 190-slice objective remain incomplete.

#### Fresh application schema selection — 2026-12-07

Compose authenticated migration capture with separately entrusted fresh-schema
authority before original-anchor creation. Keep this a private deterministic
operation in the existing installation lifecycle. Neither credentials, anchor
permission, an ambient migration module, ledger version53 nor a caller-supplied
observation authorizes schema creation. No new service, generic executor, public
route, compatibility bypass, enrollment or admission operation is introduced.

The custodian retains protected canonical `application-schema-authority.json`,
format `aep.installation-schema-authority.v1`, with exactly `format`,
`database_authority_sha256`, `operation_id`, `release_manifest_sha256`,
`migration_artifact_id`, `migration_manifest_sha256`, `wheel_artifact_id` and
`wheel_sha256`. Join the existing database authority and original signed release;
require a distinct operation ID and exact artifact instances. The database root
already binds identity, approved profile/binding, TLS target and journal lineage.
Recheck the original authority bytes before effects; no secret-derived digest
enters provenance. Authenticate and capture the complete ordinary wheel and
sidecar from that same original release before SQL dispatch.

A separate retained `schema_initializations/<JournalIdentity SHA-256>` witness
binds the planned schema projection and original lineage. Reuse the exact-version
read and conditional phase semantics: `prepared`, `sql_dispatched`, `complete`.
Only an acknowledged conditional prepared-to-dispatched transition permits one
create. An ambiguous CAS sends nothing; any later dispatched observation permits
only readback. Known rollback, missing/partial metadata, changed provenance or
restored empty state never permits automatic resend. Recovery is separately
selected. Completion requires fresh independent SQL readback and retained witness
publication; no local success receipt substitutes for them.

Preflight uses the existing strict TLS/SCRAM, role and database checks and
requires the `aep` schema absent. The create child repeats absence under the
transaction-scoped `aep.foundation.migration` advisory lock, creates schema and
ledger without `IF NOT EXISTS`, runs the canonical53 application units, then
writes exact version/checksum rows and singleton nonsecret schema provenance in
that same transaction. Metadata belongs to this installation operation, not a
new numbered migration or a development-database backfill. Runtime roles and
PUBLIC receive no metadata privileges; mutation guards preserve those records.
The complete transaction commits or rolls back together. Child exit or COMMIT
acknowledgment alone is insufficient evidence.

The schema projection binds the authority, existing database-origin digest,
release manifest, sidecar, wheel, complete package closure, runtime lock, target53
and fixed postconditions version1, plus the exact53 version/checksum pairs.
Fixed catalog predicates check schema and relation ownership, required ledger,
metadata and anchor columns, unconditional original/metadata guards bound to
exact functions, and all 101 expected tenant tables with enabled/forced RLS and
policies. Metadata excludes effective runtime privileges (including column grants
and MAINTAIN) and PUBLIC table/column privileges. These are targeted predicates,
not an entire catalog fingerprint, physical instance identity or restored-clone defense.
The existing trusted-host and privileged-writer limitations remain explicit.

Use a separate fixed SQL bootstrap with `-I -B -S`. Verify every captured
first-party file before import, then call only the product-owned schema runner.
Keep the non-SQL description boundary unchanged. Narrow private capture/custody
factoring may be shared; SQL and description commands, protocols and permissions
remain concrete. The trusted complete dependency environment, interpreter and
native libraries remain prerequisites. Reuse protected credential descriptors,
captured CA, minimal environment, bounded replies and retained cleanup custody.
One aggregate420-second deadline and existing10-second SQL transaction limits
cover the composition; check cancellation/deadline again after cleanup.

Original database initialization composes schema completion before preparing its
anchor witness. Its closed SQL payload requires a schema projection joined to
the existing unchanged original-origin grammar. Every anchor preflight, create
and observe transaction independently verifies exact schema rows and catalog
predicates under foundation lock before taking platform lock. The lifecycle
freshly verifies completed schema witness before anchor effects. No optional
legacy payload, old-schema adoption or precomputed caller receipt is accepted.

Native trials must route a genuine ordinary wheel and sidecar through the same
signed issuer/journal producer chain. Fixture setup provisions roles, databases
and TLS but leaves application schema and anchors absent. Independently verify
all53 ledger/checksum rows, exact provenance, original rows and owned-resource
cleanup after writers join. Cover authority changes, wrong artifact joins,
existing schemas, contention, lost CAS/COMMIT responses, rollback without resend,
missing/partial/restored rows, catalog drift, connection failures, ambient input,
captured drift, cancellation and uncertain cleanup. Anchor component fixtures
may explicitly establish prerequisites but cannot prove fresh-schema creation.
Run separate source and ordinary installed-package trials, relevant migration,
capture and child regressions, packaging parity and static design checks.

The design review retains separate authority, cooperative lock ordering and
non-intervened fixture setup as required boundaries. The fixed application stack,
AI design and provider choices are unchanged; no unresolved organizational
question requires internal retrieval. PostgreSQL18 behavior was verified on
2026-12-07: [BEGIN](https://www.postgresql.org/docs/18/sql-begin.html) delimits the
transaction, [advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html)
release at transaction end and require cooperating writers, while
[CREATE TABLE](https://www.postgresql.org/docs/18/sql-createtable.html) explicitly
states that `IF NOT EXISTS` does not validate an existing relation. Operational
custodian issuance, live deployment, recovery, enrollment, admission and combined
installation remain unverified; FEAT-017/S024 and the190-slice objective stay open.

#### Fresh application schema implementation evidence

The private schema authority, retained witness, captured SQL child and database
schema owner now implement this selection. The original database lifecycle
composes authenticated capture, schema completion and original-anchor creation;
every anchor SQL operation verifies the same schema projection under the required
lock order. The 53 canonical migration bodies and dependency locks are unchanged.
See [schema initialization](development/installation-schema-initialization.md).

Both full producer suites pass 36 cases: one from source and one against the
ordinary installed wheel. Each starts with absent application schema and routes
the actual wheel through the signed original issuer/journal chain. Separate
focused runs pass three cases per origin, including actual lost COMMIT replies
for schema and anchor creation and the existing SQL-component proxy regression.
Together these cover 37 distinct producer/payload cases per origin, not one
contiguous 37-case run. All corresponding frozen inputs remain unchanged.

The focused unit suite passes 142 cases, and the final PostgreSQL 18.6 component
and migration regression selection passes 42 cases. The catalog selection passes
20 cases after three review findings were repaired: disabled RLS hidden by a
current-state filter, conditional or foreign-function mutation guards, and
metadata column privileges or MAINTAIN omitted by table-only checks. Real negative
controls reproduce each finding before repair. Fixed checks enumerate all 101
required tenant tables, bind unconditional guards to their exact functions and
exclude effective runtime and PUBLIC table/column privileges. These remain
targeted predicates, not a complete catalog fingerprint. PostgreSQL 18 documents
[column ACLs](https://www.postgresql.org/docs/18/catalog-pg-attribute.html) and
[privilege inquiry](https://www.postgresql.org/docs/18/functions-info.html).

The ordinary source-archive-to-wheel-to-installed smoke passes. All 320 authored
application/deployment package files match the qualified ordinary wheel; its
sidecar and runtime lock are bound to the actual trials. Independent postflight
checks find all recorded resources absent: 54 containers, 52 volumes and 984
directories for the two full trials; eight containers, six volumes and 122
directories for the focused COMMIT-loss trials. These counts exclude unrecorded
resources and do not independently prove process, listener or thread absence.
Failed observer/setup trials are retained and are not counted as qualification.

This verifies only the selected local authenticated schema/anchor composition.
Custodian issuance and independent retention qualification, live Kubernetes or
Nebius deployment, physical clone detection, recovery, enrollment, activation,
admission and complete installation remain open. The preview fixture does not
qualify a published release. FEAT-017 stays ready with unassessed full delivery;
S024 and the full accepted implementation objective remain incomplete.

#### Original installation observation selection — 2026-12-07

Add private observe_original_installation using the same protected original
inputs, actual signature/review verification, exact wheel/sidecar capture and
transport owners as initialization. It authenticates retained originals itself;
caller-created observations, matching database state or credentials cannot stand
in for those inputs. Return bounded nonsecret observation metadata only, with no
durable success receipt or reusable effect capability.

Observation requires the protected original reservation state already observed
and the existing local journal locator. Missing local originals fail closed;
this unit neither reconstructs them nor performs recovery. Verify the exact
retained observed reservation version and actual Git branch evidence using only
fetch/local deterministic candidate construction/readback. Do not call the
reservation issuer, reserve_intent, a witness preparation/transition, Git push,
locator publication, schema creation or anchor creation on this path.

Require completed exact journal, schema and database witnesses, freshly observed
original cluster/control Namespace identities, original pin UID/body and exact
genesis object version. Check current declared target/custody before and after
bounded operations. A progressed journal head is permitted: this proves original
lineage, not current-prefix publication, denial completeness or old-writer fencing.
The existing local locator is only a hint joined to independent retained evidence.

Use the existing fixed SQL observe child: strict captured TLS/SCRAM, bounded
read-only transaction, foundation lock then exact schema/catalog checks, platform
lock then original anchor/pin comparison. Preserve enrollment/counters/head and
all rows. PostgreSQL read-only is a SQL access mode, not zero physical disk writes;
locks may serialize concurrent product work. Native proof runs with writers
quiescent; do not classify the observer as non-intervening during a contention
criterion merely because it sends no DML.

Extract only the common concrete database-lineage reads/custody from the existing
initializer; keep create/transition methods in its initializer subclass. Share
capturing of exact database/schema originals where this prevents divergent joins.
Add a fixed read-only reservation entry with the existing state lock, Git owner
and witness cleanup. No arbitrary callback, generic executor, optional verified
record or compatibility shim. Existing initializer behavior remains canonical.

One 420-second aggregate deadline covers verification, captures and reads, with
the existing tighter target, HTTP, SDK and SQL bounds. Join cancellation and retain
actual uncertain Git/HTTP/SDK/SQL owners; cleanup uncertainty prevents success.
Recheck cancellation, original custody and target expiry after cleanup.

The existing initializer is unsuitable as a prerequisite checker because it may
create missing state. The selected observer reuses its concrete lineage reads,
while creation and transitions remain initializer-only. Before first enrollment,
a later lifecycle integration must still recheck original/schema authority inside
each transaction and before external effects. Observation metadata confers no
permission and is never accepted as a caller-supplied verified result.

Use genuine producer-created originals for source and ordinary installed trials.
Require unchanged SQL, protected roots, remote Git refs and object versions during
successful and failed observation. Cover missing/nonterminal/conflicting records,
changed identities and artifacts, progressed-state preservation, cancellation,
deadline and retained uncertain cleanup. Component fixtures establish only their
explicit prerequisites. Full enrollment and complete installation remain open.

Official behavior rechecked on 2026-12-07: PostgreSQL18
[read-only transactions](https://www.postgresql.org/docs/18/sql-set-transaction.html)
restrict SQL effects, while Psycopg3 [transaction contexts](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
finish with commit or rollback. [Git fetch](https://git-scm.com/docs/git-fetch)
changes local objects/refs; the observer has no remote push path. The fixed stack,
AI behavior and provider selection are unchanged. Existing independent retention,
trusted-host and namespace-observation limitations remain explicit; no new cloud
qualification is claimed. FEAT-017 remains ready/unassessed and S024 incomplete.

#### Original installation observation delivery evidence

The private observer now follows the selected existing-state-only path. Shared
lineage reads and protected database/schema capture remain common with the
initializer; creation and witness transitions remain initializer-owned. The
reservation observation path requires the already observed original and has no
push or preparation branch. Its diagnostic result cannot authorize enrollment.

Focused reservation/database/schema regressions pass 138 unit cases. Genuine
producer-to-observer qualification passes 23 distinct native cases from source
and 23 against the ordinary installed wheel across split runs: 15 earlier cases,
seven remaining cases and one corrected product-return-boundary case per origin.
This is not a contiguous 23-case suite result. Both origins reject changed or
missing originals, incomplete retained witnesses, wrong database credentials,
changed pin/genesis/schema evidence and final custody/deadline failures. Repeated
observation and a synthetic progressed-state fixture preserve the declared state.
The latter is preservation evidence only, not enrollment or journal publication.

Snapshots cover six scoped lifecycle tables, migration ledger, schema checksums
and origin, protected root bytes/modes, remote Git refs and relevant retained
object versions. They do not cover every application table. Protected bytes stay
in memory with assertion rewriting disabled. The corrected return test freezes
its observed process and directory sets at product return, then checks absence,
unlocked concrete owners and completed cleanup tasks before fixture cleanup or
event-loop shutdown. Source and installed versions both pass. Independent final
resource checks find all 22 recorded containers, 17 volumes and 459 directories
absent; this separate check makes no process, thread or listener claim.

Failed fixture trials and a corrected return-receipt overclaim remain retained;
none establishes a product defect or repair. Frozen source/test inputs were
verified unchanged after each qualified run. The ordinary source-distribution
build and installed-wheel smoke also pass. Local TLS peers, Git, PostgreSQL and
versioned object storage establish only this bounded native composition. Live
Kubernetes/Nebius, custodian issuance, independent retention, recovery, first
enrollment and complete installation remain unqualified. FEAT-017 stays
ready/unassessed and S024 remains incomplete.

#### Original local binding-key custody

Add required `human_access.local_binding_key_ref` to DeploymentProfile using the
existing SecretRef shape. It is independent of the removable bootstrap reference,
uses the control namespace and the local-authentication consumer. The credential
owner provisions an immutable Opaque Secret with exactly one selected field of
32 random bytes. Values never enter profiles, authorities, receipts or hashes in
documentation. Preserve the existing aep.local.v1 HMAC domain: deployment,
environment, purpose and value. Do not add profile or recovery generation to it.

A protected `local-key-authority.json` binds format, original-authority digest,
authenticated profile digest, exact reference and original Secret UID. Existing
original authority supplies approved API/CA and original cluster/control
Namespace identities. Custodian provisioning of these originals is a prerequisite,
not something that matching live names or an observer result can invent.

Implement one private `borrow_original_local_key` async context manager. It loads
actual protected originals, verifies release/configuration signatures and review,
joins the authenticated profile and current target identities, and observes the
existing reserved intent without preparation or push. It does not accept a
caller-created verified observation. No schema, SQL, enrollment, locator, witness
transition, Secret creation, repair or public route belongs to this borrower.

Use the existing concrete HTTP/target/reservation cleanup owners and LocalCustody
immutable single-field GET with expected UID. Reject deleting objects as well as
wrong namespace/name/UID/type/immutability/key shape and non-32-byte material.
Bracket key reads with actual target observations. The live redacted,
nonserializable handle exposes only scoped HMAC binding and an explicit concrete
refresh; it cannot export raw key bytes or become a durable permission receipt.
Each refresh rereads the exact original Secret and compares bytes in memory,
without extending the original deadline. HMAC use checks local protected
authority, cancellation, expiry and handle lifetime; it performs no remote I/O
inside a future SQL transaction. Fresh remote checks detect drift, not an atomic
fence against deletion, SQL commit or disclosure.

One fixed caller deadline of at most 420 seconds limits usable handle lifetime.
Every use also requires a current target-observation expiry. Explicit refresh
may renew target observations within that fixed deadline; the durable original
reservation has no expiry and refresh cannot extend the caller deadline.
Refresh disables HMAC use until the complete target/Secret sequence succeeds.
Each context permits at most 128 target observations. Cancellation and errors
invalidate material before concrete HTTP/target cleanup. The reservation observer
owns its witness acquisition and release; key-context cleanup must never close an
independently acquired witness. Uncertain cleanup retains the actual owner and
prevents success; final custody/deadline checks follow cleanup. Dropping references
is not memory zeroization. Borrowed material is never process-wide cached or
serializable.

The key outlives bootstrap. Keep the key and independently protected original
binding through ordinary operation. No routine replacement, rotation, per-recovery
rekey or same-name adoption is supported here: persisted HMAC identities include
enrollments, sessions and failure budgets. Loss or replacement remains unresolved.
Cross-cluster recovery cannot preserve object UIDs; a separate selected succession
protocol must establish authorized continuity, even when key bytes are retained.

##### Existing boundaries and alternatives

At the original-key prerequisite's delivery, raw-key constructors and the private
CLI remained an explicit integration gap. The protected operator contribution
below integrates enrollment and its CLI with mandatory operation-scoped custody,
fresh effect checks and original SQL authority guards. Runtime authentication
still needs its separately selected role-correct integration. Additional,
replacement and ordinary management operations remain supported.

Baseline arbitrary protected local bytes provides file custody but cannot prove
original key identity. Adopting the first Secret by name fails replacement
continuity. Per-recovery new keys invalidate persisted bindings and denial
budgets. A broad authentication refactor first mixes unqualified custody with
irreversible enrollment effects. The selected prerequisite is independently
testable and will be immediately followed by consumer integration.

Fixed Python/PostgreSQL/Kubernetes stack and AI behavior are unchanged. No new
provider-specific behavior, IAM, cloud operation or organizational question is
introduced. Design/security review covers secret lifetime, source authority,
identity continuity, expiry, uncertain outcomes, cleanup and recovery limits.

##### Validation and alignment

Update
active schema/profile fixtures and owned generated schema resources; preserve
immutable historical extraction and historical runtime fixtures. Missing new
required configuration fails fast; add no default or legacy alias.

Units cover closed authority/profile/ref parsing, redaction/serialization,
released/expired/cancelled handle, exact HMAC domain, deleting Secret refusal and
existing LocalCustody regressions. Genuine native trials use actual signed
originals and reservation/journal producer fixtures, real TLS Git/Secret peers and
versioned witness storage. Custodian key provisioning is declared fixture setup.
The borrower must perform the GETs and preserve protected roots, Git remote refs,
witness/object versions and Secret writes. No SQL criterion is inferred from this
key-only proof. Repeat with the ordinary installed wheel and frozen external
test bundle; immediate-return cleanup must precede fixture teardown.

Exercise wrong/missing key metadata, replaced original Namespace/Secret UID,
mutable/deleting/malformed/oversized Secret, data drift under the same mock UID,
changed authority, cancellation, expiry/deadline and uncertain HTTP cleanup.
Compare secret values only in memory with --assert=plain. Preserve failed trials.
Run affected schema/preview/ownership fixtures, package smoke, static design,
Ruff/Markdown, code/security review and align. Reconcile README, CHANGELOG,
development/install/human-access contracts, canonical delivery and provenance.
Commit exact scope, promote clean baseline, retire every lane, close child, then
continue consumer/enrollment integration under the unchanged full objective.

##### Current primary evidence

Kubernetes documents immutable Secret data and distinguishes same-name object
recreation using lifetime UIDs. These are API semantics, not proof of retention,
independent custody, server honesty or a live cluster qualification:
[Immutable Secrets](https://kubernetes.io/docs/concepts/configuration/secret/) and
[object names and UIDs](https://kubernetes.io/docs/concepts/overview/working-with-objects/names/).

Existing Python3.13 cancellation and Psycopg3.3.9 transaction evidence remains
applicable. Actual cancellation/cleanup must still pass native trials. No new
cryptographic algorithm or key derivation is selected.

##### Partial local delivery: original key custody

Implemented the private borrower, independent required profile reference,
protected original key metadata and scoped HMAC handle. Refresh withholds use
until the complete reread succeeds; cleanup owns only actual HTTP/target clients
and preserves a separately acquired witness. Secret deletion is rejected by
shared LocalCustody. No raw-key consumer entry point is replaced by this step.

The 548 focused checks passed with the actual signature verifier. After refreshing
the deployment package to the changed schema, four current-schema/signature
regressions, 15 ownership-fixture cases and 13 federation-draft integration cases
passed. The initial native attempt stopped during fixture setup because that
package still contained its older schema; it is retained separately. The source
product and tests were unchanged during the successful 22-case native run.

A separate 22-case run passed against the ordinary noneditable installed wheel.
Each origin ran all cases without skips. Source and installed input manifests
remained unchanged through their respective joined trials; package origins were
checked independently. These are local component trials, not live deployment
qualification.

The ordinary source-distribution build and installed-wheel smoke passed. All 323
installed application files match the retained wheel. Of these, 322 match source
bytes (including the generated runtime lock's locked input); the generated version
module differs only in the source archive's absent Git commit ID, with identical
version text. The signed fixture payloads are synthetic and do not qualify a
product release. The ordinary wheel supplies the borrower implementation tested.

Cases cover original metadata/identity conflicts, malformed and replaced Secrets,
HMAC-domain continuity, refresh races/data drift, lifetime/custody cutoffs, actual
Task cancellation during the first Secret GET, and immediate HTTP cleanup before
fixture teardown. Cleanup-confirmation loss is deliberately injected after actual
cleanup; it is not evidence of a naturally failing transport close. No claim is
made for cancellation during refresh of an already yielded handle, memory
zeroization, live Kubernetes/custodian retention or recovery succession.

At that prerequisite boundary, mandatory consumer integration, transaction-local
lineage guards and actual enrollment/publication remained open. The following
protected operator contribution addresses enrollment and its CLI; runtime
authentication and public admission remain unfinished. The original-key evidence
does not qualify whole installation or advance FEAT-017 beyond ready/unassessed;
S024 remains incomplete.

#### Original-bound protected operator lifecycle

Replace the actual protected LocalOperators and enrollment CLI boundary with
one operation-scoped owner. Each action authenticates retained originals itself,
borrows the original binding key and verifies schema/original anchor/journal pin
inside every database transaction. No caller-created observation, raw key,
caller-selected database URL or component initialize path grants admission.
Preserve prepare, confirm, reconcile, abandon, status, disable, additional
operators and replacement. The scoped implementation evidence is recorded below.

Retain the authenticated original profile and recovery generation as enrollment
provenance. Only initial prepare requires and reads bootstrap material. Ordinary
management continues after bootstrap Secret removal. Never replace historical
row digests with a changed current profile or silently rebind existing accounts;
configuration succession and recovery remain separate authority owners.

Reuse the observer's actual authenticated original-lineage context, not its
returned diagnostic record. Enter key custody before lineage acquires the
reservation witness. Share one fixed caller deadline of at most 420 seconds.
Mandatory admission retains that deadline independently of the three-second
Secret I/O budget. The concrete request hook suspends the I/O timer during
admission and rearms it before HTTP dispatch, covering response headers and body.
Refresh concrete key and original journal/target/witness lineage before every
SQL request and external effect, outside SQL locks. Join their scope, profile,
original authority and recovery identity. Final local custody checks remain
mandatory; remote observations detect drift but cannot atomically fence a later
commit, HTTP send or disclosure.

Move the existing transaction algorithms into one fixed child implementation.
Each request has a closed action-specific schema and the authenticated original
lineage projection. The projection is transport data, never independent
permission. Reuse strict TLS/SCRAM parameters, binary libpq18 checks, isolated
child environment and foundation lock -> schema verification -> platform lock
-> exact original anchor/pin. No schema/anchor creation, adoption, repair or
arbitrary SQL/callback/module action is exposed. Each child performs exactly one
transaction; the parent owns its cancellation, reap and protected workspace.
Unknown outcomes never authorize resending a transaction.

Use twelve fixed actions: platform_probe, prepare_reserve, factor_stage,
custody_commit, disclosure_claim, enrollment_inspect, status,
confirmation_reserve, confirmation_complete, factor_not_started, abandon and
disable. Bound closed request/result shapes, aware UTC expiry encoding, integer
revisions/counters, PHCs and recovery-verifier records. Protected requests and
results use separate anonymous descriptors. Ordinary child output carries only
bounded nonsecret completion and implementation observations. Keep the existing
observation reply limit. Raw recovery codes and disclosure nonce remain in the
parent; no HMAC key is exported to the child.

LocalOperators remains the single orchestration algorithm and accepts only its
concrete live owner. Parent HMAC calls use OriginalLocalKey.bind. Confirmation
inspection may read the username before parent-side account HMAC; the reservation
transaction must recheck that exact account, username, enrollment and revision.
Final confirmation rechecks the current seed binding and computes TOTP validity
against the SQL clock/current counter inside the transaction. An observed seed
may cross only the protected transient request descriptor. Failed TOTP settles
the admitted attempt and commits before denial is returned. Only known
ArgonNotStarted can select factor_not_started for the exact pending attempt;
cancellation or uncertain started work retains its pending charge.

Preserve acknowledged unknown staging before the single factor Secret POST and
committed disclosure_claimed before exclusive output. Refresh before the actual
POST/disclosure. A late failure withholds success without refunding bootstrap,
resending creation or permitting redisclosure. Reconcile remains GET-only and
cannot reconstruct output. Keep revision checks, last-enabled-operator guards,
session revocation, audit and outbox semantics. Retain each actual Argon future
through cancellation, including with other process-pool borrowers. Uncertain
SQL, HTTP or Argon cleanup retains concrete owners and withholds success; no
zeroization or hostile in-process isolation is claimed. After key resources close,
an already failing consumer preserves its exception and retained cleanup owner;
only a successful consumer proceeds to final local custody/deadline admission.

The protected CLI resolves a closed installation-input manifest into existing
original, selection, review, verifier, Kubernetes runtime and witness owners.
The manifest references protected operational files; it does not accept inline
secrets, alternative transports or verified flags. Use separate journal command
inputs and preserve their existing boundary. Remove the old enrollment raw-key,
URL and component initialize routes without compatibility aliases. The manifest
is bounded to 1 MiB, with incremental protected-original and aggregate selection
limits. Confirmation requires its factor path initially absent. After authenticating
the operation, the CLI requests a fresh protected password/TOTP/nonce file and
waits within the fixed deadline with periodic custody refresh. It holds no SQL
lock or confirmation reservation while waiting; the TOTP acceptance window stays
unchanged.

##### Runtime role boundary and alternatives

Runtime LocalAuthentication has no production constructor caller yet and uses a
restricted DomainPool. Its current schema deliberately denies runtime access to
migration/provenance metadata, and verify_schema's trigger owner check assumes
migration-owner context. Therefore protected operators are the next cohesive
integration, followed by separately selected runtime key/lineage integration.
This contribution changes no runtime grants or privileged functions and cannot
claim mandatory original custody for runtime sign-in. Both remain in the full
accepted objective; FEAT-017/S024 stay incomplete.

Raw local bytes/URLs and optional observer callbacks cannot establish original
authority. A new factory beside unchanged actual callers preserves a bypass.
Blocking SQL inside the async lifecycle weakens cancellation ownership; a whole
operation subprocess adds nested Git/storage descendant custody and broader
serialization. Fixed per-transaction children reuse the existing bounded SQL
owner while keeping one transaction algorithm and actual external-effect owner.

Research and system-design review cover authority separation, transaction-local
checks, irreversible outcomes, IPC bounds, actual cleanup and provenance.
Existing Python/PostgreSQL/Kubernetes and deterministic behavior remain fixed;
no AI stack, provider or organizational decision changes. PostgreSQL documents
[connection parameters and per-host timeouts](https://www.postgresql.org/docs/18/libpq-connect.html).
Psycopg documents that [task cancellation may coincide with completed SQL](https://www.psycopg.org/psycopg3/docs/advanced/async.html).
Python's [executor shutdown contract](https://docs.python.org/3.13/library/concurrent.futures.html)
requires retaining running work. These sources explain boundaries, not proof
that the selected implementation already satisfies them.

##### Validation and delivery boundary

Start genuine native trials without premigrated application schema or platform
anchors. Run the actual issuer/reservation/journal/schema/database producers,
then prepare and confirm as separate authenticated operations. Declare key and
bootstrap custodians as fixture setup. Extend the TLS peer only with closed
factor Secret grammar. Independently inspect enabled account, bootstrap/TOTP
consumption, revisions, audit/outbox, immutable origin/pin and no repeated
POST/disclosure. Publish through actual LocalJournal using the product-produced
locator and compare stored object versions with SQL events.

Exercise additional/replacement and management after bootstrap removal, stale
revisions, changed originals/UID/schema/pin/generation, expiry, denied factors,
SQL and Argon cancellation, uncertain cleanup and late effect cutoffs. Observe
actual ownership at return before fixture teardown. Component algorithm fixtures
remain separately labeled and cannot replace original-admission proof.

Repeat applicable paths with an ordinary sdist-built installed wheel and frozen
external tests; verify actual import origins and unchanged inputs until jobs
join. Disable secret assertion introspection. Preserve failed trials, run focused
regressions, code/security review, align, static contracts and package checks.
Align README, Unreleased, operator/install guides, canonical pair and provenance.
No public opening, cloud, recovery, released-artifact or whole-installation
qualification follows from a passing contribution. Continue the full objective.

##### Partial local delivery: protected operator integration

The protected `LocalOperators` constructor and enrollment CLI now require the
concrete original-bound operation owner. The fixed SQL child verifies schema,
original anchor and journal pin inside each transaction; the parent retains key,
HTTP, SQL and Argon custody. Actual CLI preparation and confirmation, original
provenance, audit/outbox and subsequent LocalJournal publication are exercised.
Additional enrollment, replacement and disabling remain usable after physical
bootstrap Secret removal. Runtime `LocalAuthentication` integration remains open.

Native coverage comprises 26 original-operator cases and six database/observation
regressions from source. The ordinary sdist-built installed wheel also passes five
key-exit regressions. Each initial run passed 17 cases before a test incorrectly
expected task cancellation from a cooperative cancellation event. The corrected
test requires the existing exact event-cancellation error and retains every
state, disclosure, one-POST, reconciliation and cleanup assertion. Fresh producer
replays pass the remaining 15 source and 20 installed cases. Their disjoint case
identities combine with the unchanged earlier passes to match the complete
32-source/37-installed inventories, with no skips. The earlier failed runs remain
retained; these are verified partitions, not single complete-suite pass reports.

All 276 focused unit cases and 93 source component cases pass. Component fixture
repair mints a prior TOTP counter with sufficient ordinary setup headroom; the
short-expiry lock test prepares that token before starting its deadline. Actual
SQL counter-boundary controls and the retained lock-wait/expiry assertions cover
those test-owned changes without widening product TOTP acceptance or retrying
confirmation. Native trials cover failed factors, lost POST and COMMIT replies,
changed originals and transaction-local drift, consumed disclosure claims, SQL
cancellation and actual Argon futures with joined, pending and expired cleanup.

Frozen source and external-fixture inputs, actual import origins and installed
package parity were verified after the runs. Independent checks confirm recorded
process, directory, container and volume cleanup; reused PIDs were distinguished
by their later start times. The ordinary package smoke, focused code/security
reviews and lint checks pass. Static contract validation remains separate from
runtime qualification. Signed fixture payloads and local TLS/storage peers do not
qualify a released payload, live Kubernetes, independent custody/recovery, public
opening or whole installation. FEAT-017 remains ready/unassessed; S024 is incomplete.

#### Runtime original-schema readback prerequisite

The next bounded prerequisite makes the existing original schema and anchor
predicates usable by the restricted application runtime identity. Mandatory
original credential/key custody and the actual LocalAuthentication constructor
integration follow separately within the accepted objective. This predicate
does not open login or confer platform, tenant or administrator permission.

Select fresh-schema postconditions version 2. Keep all 53 historical application
migrations unchanged. The fresh original-schema producer additionally grants
named-column SELECT on ledger `version`, checksum `version`/`checksum`, schema
origin `singleton`/`origin`, and platform `original_installation`. These records
contain nonsecret provenance; no credential, factor, disclosure or bootstrap
column becomes readable through this change. Retain the existing runtime
authentication grants and deny metadata writes, whole-table privileges, grant
options, PUBLIC access and runtime role memberships. Add no privileged function,
role switch, metadata copy or separate admission store.

The sidecar producer and schema projection accept only postconditions version 2.
The authenticated complete-package capture continues to bind the exact creator
and verifier bytes. Reject old projections and mismatched installed schema
postconditions before a dependent effect. There is no version-1 fallback,
backfill, schema adoption or upgrade path in this fresh-only contribution.
Existing installation succession and upgrade design retains its separate owner.

Use one schema predicate implementation from both installer-owner and runtime
contexts. Compare trigger function ownership with the explicit binding owner,
not the caller's current role. Verify every required or forbidden metadata
column privilege, no SELECT WITH GRANT OPTION, and no whole-table privilege;
table and column grants are additive. Preserve exact ledger/checksum/origin,
column, RLS, trigger and PUBLIC-exclusion checks. Runtime membership checks
prevent another granted role from supplying an alternate privilege path.

A private transaction-local runtime verifier requires an active transaction,
the checked restricted identity, and both `session_user` and `current_user`
equal to the bound runtime role. A privileged session using SET ROLE cannot
masquerade as that runtime login. Use a tuple-row cursor without changing the
caller's row factory, including on refusal. Apply the existing SQL bounds,
take the foundation lock, verify schema, then take the platform lock and
compare the exact original origin, recovery generation and one exact journal
pin using named columns. The caller retains this transaction through its
dependent operation and owns commit, cancellation and transport.

The verifier never opens a connection, selects credentials, changes roles,
creates or repairs records, or mints an admission receipt. Its supplied
projection is data, not authenticated original authority. The future runtime
operation owner must derive it from retained originals and use runtime
credentials without reading the installer's migration password. It must also
refresh original key and remote lineage at its actual effect boundaries.

Baseline native diagnosis confirms that the migration-53 platform update
trigger works under the runtime identity through its NEW/OLD records; its
explicit provenance SELECT belongs to pin insertion. No trigger repair is
selected. The corrected probe confirms all four direct original/metadata reads
are denied. Its initial unqualified-ledger query failure is retained as a
test-owned error, not a product defect or successful complete trial.

Reusing the installer observer unchanged would expose migration credentials.
A SECURITY DEFINER projection adds privileged execution, while copied metadata
adds consistency obligations. Named read grants on existing immutable records
are the smallest selected mechanism. They reveal those nonsecret records to the
runtime identity; they do not make a compromised runtime credential harmless.
Revisit the choice only for measured catalog cost or a selected upgrade/recovery
contract that changes these boundaries.

The design and security review cover original ownership, effective privileges,
transaction ordering, strict version rejection, bounded work and package
provenance. PostgreSQL documents additive
[table and column grants](https://www.postgresql.org/docs/18/sql-grant.html)
and the [NEW/OLD trigger context](https://www.postgresql.org/docs/18/trigger-definition.html).
The fixed Python, PostgreSQL and package stack stays unchanged. Cooperative
advisory locks and targeted catalogs cannot fence arbitrary privileged writers
or prove a physical database incarnation.

Validate actual runtime-role success and wrong-role refusal, metadata write/DDL
denial, privilege excess/removal/grant-option drift, PUBLIC grants, old schema
projections, origin/pin/generation drift and unchanged authoritative rows.
Require rollback of a dependent marker after a failed guard and exercise the
foundation-before-platform ordering. SQL-component setup and genuine signed
producer composition remain distinct. Repeat applicable cases from source and
an ordinary sdist-built installed wheel; bind inputs, actual import origins,
package parity and exact resource cleanup. Retain failed trials, run focused
regressions, code/security review, alignment and static validation.

This prerequisite is implemented and locally verified. The 45 focused unit cases
pass. The exact union of passing source testcase identities across the retained
schema, runtime, original-database and genuine producer/operator trials contains
74 distinct cases. The same 74 cases pass together from an ordinary, noneditable
sdist-built wheel. The genuine producer case creates the signed original schema
and then verifies it through the runtime identity; the existing protected local
operator CLI case still prepares, confirms and preserves original provenance.
These are local fixture trials, not admission through a production authentication
constructor or live deployment.

The installed trial binds 1,010 unchanged external fixture inputs and verifies
three actual product import origins. All 329 installed package files match the
wheel; its 327 nongenerated source files match the reviewed source. Independent
post-trial inspection confirms all 641 recorded process identities, 202 owned
directories, 76 containers and 74 volumes are absent, with Docker visibility
confirmed. All 53 historical migration units and their inventory remain unchanged.

Retain the failed trials separately: a negative pin test initially reused the
fixture pin; a retry omitted its private event directory before any product
criterion ran; an inherited provenance test still expected the newly authorized
SELECT to fail. Correcting those test or invocation owners and replaying the
applicable criteria does not erase earlier failures. The source passing set and
the complete installed replay agree exactly. Focused code/security reviews and
lint checks pass; static contract checks remain a separate evidence boundary.
Runtime login, live deployment, recovery and whole installation remain
unqualified. FEAT-017 stays ready/unassessed and S024 remains incomplete.

### Runtime database input separation

Separate nonsecret original database records from installer credential capture.
Both consumers retain one canonical validator for the original authority,
journal, profile, domain binding, physical target and CA. The installer still
requires and rechecks its fixed migration-password file; no missing-credential
fallback or optional-password path is introduced.

Select a protected file handoff for runtime inputs, matching the existing
opaque `runtime_secret_ref` used by domain provisioning. This reference is not
a Kubernetes SecretRef and does not imply a Secret UID. The entrusted custodian
supplies `runtime-database-custody.json` and `runtime-database-password` beside
retained originals. The closed canonical custody record contains `format`,
`database_authority_sha256`, `profile_sha256` and `runtime_secret_ref`, using
format `aep.runtime-database-custody.v1`. These values must match the exact
original records and profile binding. No caller-selected password path, database
URL, connection override, credential creation or rotation is accepted.

The private runtime input reader never opens `database-password`. It captures
only the fixed runtime password and shared records; rechecks compare secret
bytes directly without hashing or recording them. Missing, changed, unsafe or
malformed inputs fail closed. Its redacted carrier cannot be pickled. Parsed
inputs remain data: they do not authenticate the signed release, establish
remote lineage, verify a connected role, mint permission or open authentication.
The later concrete runtime owner must perform those joins and keep the
original-schema guard in each dependent transaction. Original key custody and
mandatory LocalAuthentication integration remain required subsequent work.

Validate the actual file-reading path with the migration credential absent or
unreadable, exact provenance/reference mismatches, missing/malformed runtime
material, protected-file checks and post-capture drift. Retain installer loading
and recheck regressions. Unit models establish input separation only; ordinary
package and installed tests do not establish original-release authentication,
SQL/TLS, deployment or complete runtime admission. No migration or privilege
change is selected by this input prerequisite.

The input prerequisite is implemented. All 84 focused runtime-input and existing
installer-model tests pass from source and from an ordinary noneditable wheel
built through the source distribution. Their testcase identities agree exactly.
The new module and all 328 nongenerated package files match source, sdist and
wheel. All 330 installed product files match the wheel; the actual tested runtime
input module resolves beneath that installed environment. Independent post-test
checks confirm those package bytes and all 1,100 external fixture files remain
unchanged. Both test runs report one denied socket-attempt warning under the
unit network guard; no external-network qualification is claimed.

Focused code/security review reports no confirmed finding, and scoped Python
checks pass. The initial invocation named a nonexistent test module and ran no
tests; the corrected source trial and installed replay are retained separately.
These unit models prove protected input behavior and installer regression only.
They do not prove actual signed-release review, remote custody, connected SQL
identity, TLS, LocalAuthentication admission or complete installation. Those
owners and required runtime verification remain unfinished.

### Authenticated runtime-original readback owner

The concrete runtime owner consumes the fixed runtime database input handoff,
then authenticates the original signed release and captured application schema,
reviewed profile and bindings, target namespace identities, retained reservation,
original locator, journal pin and exact genesis. It reads the terminal journal,
schema and database witnesses without preparing or advancing them. Shared capture
and review logic operates on nonsecret records; the installer continues to load
and recheck its mandatory migration credential independently.

Runtime SQL uses a single fixed isolated child with protected inherited file
descriptors, scrubbed environment and owned cleanup. It connects as the exact
runtime role at the original host/database using the original CA, verify-full,
SCRAM and required channel binding, with the existing binary libpq18 constraint.
Its bounded read-only transaction invokes the shared runtime original predicate
under foundation/schema/platform lock ordering. Neither caller-supplied payloads
nor a successful diagnostic result confer authority for a subsequent operation.
The concrete owner rechecks fixed protected inputs, locator, cancellation and
expiry, and retains all cleanup owners until exact local quiescence is proved.

This contribution exposes diagnostic observation and a private scoped owner for
later authentication composition. It does not open admission, initialize, repair,
rotate credentials, alter privileges, or integrate LocalAuthentication. Its live
fixtures must first create real signed originals through the existing producer,
then remove the migration password before the runtime trial. Verify unchanged
durable SQL, witness, Git and pin state; original/input/schema/identity drift;
cancellation and cleanup before fixture teardown; installer observation
regressions; and the actual ordinary installed package. Runtime transactions
acquire locks, so these observations are not non-intervening contention probes.

The runtime-original owner is implemented and locally verified. All 153 focused
unit cases and 31 genuine integration cases pass from source and from ordinary
noneditable application and deployment wheels. The exact union of 184 passing
test identities agrees. Genuine producer trials remove the migration-password
file before runtime observation. They cover original and witness refusal,
progressed-journal preservation, final custody drift, missing runtime material,
retained uncertain cleanup, cancellation during an independently observed SQL
lock wait, and installer-observer regressions. Return-boundary checks inspect
actual process, directory, client and witness cleanup before fixture teardown or
event-loop shutdown.

All 331 application and 23 deployment nongenerated package files agree with
source, sdist and wheel. The 333 application and 24 deployment installed product
files match the wheels. Post-trial checks confirm 356 source package inputs,
953 source fixture inputs and 1,105 installed fixture inputs remain unchanged;
the four checked runtime/deployment import origins resolve inside the installed
environment. Generated version metadata and the packaged lockfile retain their
explicit build provenance.

The first installed integration attempt lacked the external fixture's lockfile
and stopped during setup after 153 passing unit cases. Its failure and cleanup
evidence remain retained; adding the exact missing fixture inputs enabled the
31-case installed replay. Review also found and corrected a malformed-deadline
error path before the final frozen trials; focused refusal and late-cutoff tests
cover that correction. Earlier smoke evidence remains diagnostic. Pytest
report-format warnings do not replace the passing testcase or resource evidence.
These are local fixture and package checks, not production release, deployment,
key/authentication composition, public admission or whole-installation acceptance.
FEAT-017 stays ready/unassessed; S024 and the full 190-slice objective remain open.

### Original-bound runtime authentication selection

Replace the component constructor with one concrete private owner composing the
retained original runtime and original local key under a single bounded lifetime.
Join their installation authority, deployment/environment scope and profile.
All challenge, password, second-factor and current-session operations are async,
and each context admits one action. There is no raw-key or arbitrary-pool
constructor, migration credential, bootstrap dependency or compatibility path.

Move authentication SQL into a fixed runtime-only child using protected inherited
request, credential and result descriptors. Each transaction verifies the exact
runtime original before dependent SQL under foundation/schema/platform locks.
The parent derives browser, account, IP and session bindings with the live original
key and retains the session token. A TOTP seed and code cross only the protected
request descriptor so matching uses the authoritative database clock inside the
factor-consumption and session-issuance transaction; the HMAC key never crosses.
Closed bounded replies are validated before selecting a dependent effect.

Preserve immutable challenge/account binding, including its commit after a known
capacity refusal, deadline checks, account/enrollment revalidation, and atomic
factor consumption, revocation, session insertion, audit and attempt settlement.
Split completion actions join the pending attempt to its exact challenge, account
and factor kind. Only definite unstarted factor work may settle a reservation as
failed; cancellation and uncertain outcomes never authorize refunds or retries.
Session refresh checks the original idle/sensitive deadline before commit.

Fresh original/key checks precede every SQL dispatch and actual factor GET.
Retain SQL, HTTP and Argon cleanup owners through cancellation and deadlines.
Existing backend fixtures explicitly exercise the shared algorithms and
orchestration without claiming original admission. Separate genuine signed
producer/key trials must prove complete login/recovery/session flows, custody
drift between phases, bounded cleanup before fixture teardown, and ordinary
installed-package replay with exact source, fixture and package identity.
This selection grants no public API opening, migration or privilege change,
production qualification, or full FEAT-017/S024 acceptance. Implementation and local
verification evidence is recorded below; full feature delivery remains unassessed.

#### Partial local delivery: original-bound runtime authentication

The concrete runtime/key operation owner and fixed runtime SQL child are
implemented. The production facade accepts only that owner; all four operations
are async and each context admits one action. Transaction-local original checks
precede dependent SQL. The parent retains the binding key and session token,
refreshes original/key custody before SQL and factor GET, and joins actual SQL,
HTTP and Argon cleanup. The runtime needs neither migration credentials nor the
bootstrap Secret after the declared custodian handoff.

All 126 focused source component and unit cases pass. Five separate genuine
producer trials pass complete TOTP login, recovery and session refresh, key and
runtime-password drift after reservation, schema drift after parent freshness,
and cancellation during an independently observed SQL lock wait. These trials
start with actual original schema, enrollment and key producers; component
fixtures do not substitute for original admission. Return-boundary assertions
inspect actual children, attempt directories, clients and witness ownership
before fallback cleanup, fixture teardown or event-loop shutdown. Independent
post-run audits confirm recorded source and installed processes, owned groups,
directories, listeners, containers and volumes are absent.

Review found and corrected a denial-only settlement check that incorrectly
required a still-live challenge. Known unstarted work now joins the exact
attempt, challenge, account and kind without granting authority; focused cases
cover expiry, stage advance and account revision. The first expiry fixture
violated its own timestamp constraint; that failure is retained and the corrected
setup passes. The earlier component pass lacked independent resource identities;
a fresh 126-case replay records them and passes the independent cleanup audit.
Neither failure is relabeled as completed proof.

Ordinary source distributions and wheels match all 335 nongenerated application
and 23 deployment package files. Generated version metadata differs only in the
expected absence of Git commit metadata from wheels built through their sdists.
The pretrial application artifacts precede the genuine source run and preserve
its tested inputs. The ordinary noneditable installed replay passes all 131 cases,
with exactly the same identities as the disjoint 126-case source component/unit
replay and five genuine source trials. Post-run checks confirm unchanged bytes,
modes and complete file inventories for 360 source package inputs, 958 source
fixture inputs and 1,109 external installed fixture inputs. All 337 application
and 24 deployment installed product files match their wheels. Actual loaded
product modules resolve inside the installed environment before and after tests;
reviewed import-path files are unchanged and editable links are absent.

Local fixture and package evidence does not establish a published release,
production deployment, public admission, independent recovery or complete
installation. FEAT-017 remains ready/unassessed; S024 and the full accepted
190-slice implementation objective remain incomplete.

### Original-bound runtime journal-publication selection

The production journal publisher must enter through one concrete retained-original
runtime owner. Derive its scope, profile, binding, locator, pin and storage from
that owner; accept neither an arbitrary runtime pool nor caller-selected journal
records. The owner requires the runtime credential handoff, without a migration
password, bootstrap Secret or local binding key. Each context admits one action.
Migration attachment, freeze, read and observation-only reconciliation remain
separate operations; their original-admission composition is not delivered here.

Reuse the actual storage and HTTP owners borrowed during original admission.
Refresh retained original and terminal witness observations before every SQL phase
and each storage PUT separately. Reobserve the pinned storage credential UID and
material before writes and settlement, rejecting changes within the operation.
Gate again in the dispatched worker immediately before a storage effect. These
observations detect drift; they cannot atomically fence remote custody changes.

Extract shared journal SQL into one implementation. Fixed protected-descriptor
children admit only closed pin/read, reservation and settlement actions using the
runtime credential. Each transaction verifies original identity, schema, anchor
and pin under foundation/schema/platform lock ordering before dependent SQL.
No SQL lock spans HTTP or storage. Require the acknowledged committed reservation
for the exact authoritative audit/outbox entry, predecessor and publish-sequence
operation before any PUT. An uncertain reservation permits neither write nor
resend. Create the entry conditionally and verify its exact version, then refresh
authority independently before head CAS. Verify the exact resulting head/version
and atomically settle its receipt with the outbox acknowledgment. Receipts join
the stored request and authoritative source; uncertainty never authorizes retries.

Retain and join the actual storage thread task through cancellation before owner
cleanup. SDK child tracking alone does not prove an in-flight call is finished.
Bound each call by the remaining operation and target lifetime. Keep remote
outcome uncertainty distinct from unconfirmed local cleanup, retaining concrete
cleanup owners and the CLI's signal and cleanup-only behavior.

The actual journal-publish CLI accepts only --installation-inputs-file with the
closed aep.original-local-journal-publication-inputs.v1 manifest. Share protected
structural loading with existing operator inputs, preserving their own format.
Reject former raw credential flags before loading them. Total admission lifetime
is at most 420 seconds; the publication window starts after admission and lasts
at most 60 seconds, bounded by remaining original and target lifetime. No command
file, caller SQL or compatibility alias is selected. Other journal actions retain
their distinct migration interface. Shared head/entry checks remain canonical;
component adapters live only in tests and confer no original admission.

The fixed Python/PostgreSQL/S3 stack is unchanged. Official
[S3 conditional-write documentation](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)
and [Psycopg asynchronous documentation](https://www.psycopg.org/psycopg3/docs/advanced/async.html)
support conditional effects and conservative unknown outcomes, not provider
qualification or automatic resend. Design review covered ownership, transactions,
least privilege, secrets, integration, cancellation and recovery. A CLI-only check
leaves a library bypass; retaining raw runtime construction fails original
admission; a whole-operation child duplicates nested custody. Select the concrete
owner with fixed transaction children and separately joined storage effects.

Required proof includes focused closed-protocol and component SQL/S3 regressions,
genuine signed producers followed by runtime handoff with migration credentials
absent, and exact CLI/library publication. Negative trials cover drift after
reservation and between PUTs, lost reservation/head/settlement replies, actual SQL
lock-wait cancellation and actual SDK-write cancellation. Check cleanup at the
return boundary before fallback or fixture teardown. Compare ordinary installed
replay with frozen source cases, bytes, modes, imports and independent resource
observations. No public admission, recovery opening, migration/grant change,
provider or whole-installation acceptance is selected. The partial implementation
and local verification below leave FEAT-017 ready/unassessed.

#### Partial local delivery: original-bound runtime journal publication

The concrete retained-original owner, one-action async publisher and dedicated
protected CLI manifest are implemented. Shared journal SQL and record validation
remain canonical. Runtime publication uses fixed protected-descriptor SQL
children, verifies the original predicate inside each transaction, acknowledges
the exact reservation before writing, refreshes custody separately before entry
creation and head CAS, verifies exact versions and atomically settles the receipt.
Actual storage threads and SQL children remain owned through cancellation and
cleanup. The production raw-pool publisher and former CLI flags are removed.
Migration attachment, freeze, reading and reconciliation remain distinct paths.

All 152 focused component and protocol cases pass. Ten separate genuine producer
cases pass the CLI entry point and existing enrollment-to-publication flow,
runtime-password drift after reservation, storage material and namespace drift
between writes, lost actual reservation/head/settlement replies, independently
observed SQL lock-wait cancellation and cancellation of an actual storage write.
Signed schema and enrollment producers precede the declared runtime handoff;
migration-password, bootstrap and local-key custody are absent during the new
publication trials. Component adapters do not establish original admission.
Return-boundary assertions inspect actual process groups, attempt directories,
joined work, successful close futures, HTTP clients and witness owners before
fallback cleanup, fixture teardown or event-loop shutdown.

Ordinary source distributions and wheels match 340 nongenerated application and
23 deployment package files, with 396 packaged test-source files matching source.
Generated version metadata differs only in the expected Git commit field after
building wheels through their source distributions. Frozen source and installed
runs pass exactly the same 162 disjoint case identities. Post-run checks confirm
unchanged bytes, modes and complete inventories for 374 source package inputs,
963 source fixture inputs and 1,115 external installed fixture inputs; all 342
application and 24 deployment installed files match their wheels. Actual product
imports resolve inside the ordinary noneditable environment before and after
each group. The private execution harness remains unchanged; its separate hash
record was captured during the first source groups and before installed trials,
so that record alone is not independent pretrial timestamp evidence.

Independent source and installed audits each cover 29,087 recorded events,
5,408 processes, 1,270 process groups, 660 directories, 80 listener ports,
14 container identities and 11 volumes/owner labels. All recorded resources are
absent, with no unresolved identity reuse. Earlier fixture-import failures and
an early smoke run without complete independent resource metadata remain
retained; completed proof comes from the corrected frozen trials.

This is local fixture and package evidence. It does not qualify a provider,
published release, public authentication, recovery opening, complete installation,
FEAT-017, S024 or the full accepted 190-slice objective. Migration journal original
admission and recovery composition remain unfinished.

### Original-bound runtime journal-observation selection

Journal reads and publication reconciliation must require a concrete retained
original runtime observer. Derive scope, locator, pin and borrowed storage from
authenticated originals. Require runtime credential handoff without bootstrap,
migration password or local-key authority. Replace the raw migration-input
read/reconcile production paths; attachment and freeze retain their separate
migration boundary and remaining original-admission work.

Reuse the finite journal cleanup mechanism with disjoint internal publication
and observation purposes. The observer facade accepts only its exact live owner;
it permits pin/observe SQL and storage GETs, refusing reservation, settlement and
PUT at the owner boundary. The publisher facade refuses observation owners.
Factory callers cannot supply arbitrary SQL, callbacks, storage or purpose.
Each context admits one action, at most 60 seconds after admission within the
total 420-second admission lifetime and remaining target lifetime.

Add a bounded closed observe action selecting the exact scoped operation without
row-locking reads. Validate its operation identity, kind, closed request, stored
request digest, state and receipt presence; publication requests also join the
authoritative audit/outbox source. Share exact publication and freeze request and
receipt validation. Bind fixed-child output to the requested operation and
original pin. Pin and observe transactions set READ ONLY before their first query,
then verify original runtime identity, schema, anchor and pin under existing
foundation/schema/platform advisory locks. These locks can block other work;
read-only is not a claim of noninterference. No transaction spans storage I/O.

Refresh originals and pinned storage credential before logical reads and again
after actual reads before exposing output. Recheck the owner at each dispatched
GET. Retain and join actual storage workers and fixed SQL children through
cancellation; withhold output if expired, cancelled or local cleanup remains
unconfirmed. Fresh observations detect drift without atomically fencing remote
changes. Reuse the existing CLI cleanup-only behavior and concrete owner custody.

Reconciliation verifies the exact target head/version and request/entry bytes.
An unrelated newer head remains unresolved; an already-settled receipt must
match the observed receipt. Freeze observations validate the exact target and
freeze identity. Entry reads verify exact key/version/size/hash/shape and one
predecessor, without claiming complete-prefix verification. Neither operation
persists receipts, acknowledges outbox rows, resends or opens recovery.

The actual journal-read and journal-reconcile CLI accepts only protected
--installation-inputs-file and --command-file inputs. The dedicated manifest
format is aep.original-local-journal-observation-inputs.v1. Closed commands carry
only object_version/sequence or operation_id; scope and deadline derive from
authenticated inputs. Reject old raw flags before loading credentials. Keep one
canonical algorithm, with explicit component adapters only in tests; add no
compatibility aliases.

The Python/PostgreSQL/S3 stack and existing grants remain fixed. The original
runtime database observer already uses a read-only transaction around the same
predicate. Official PostgreSQL documentation describes
[read-only transaction restrictions](https://www.postgresql.org/docs/18/sql-set-transaction.html)
and [transaction advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html#ADVISORY-LOCKS);
[Psycopg transaction documentation](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
describes the explicit transaction context. These support the selected mechanism,
subject to actual PostgreSQL fixture proof; they do not qualify a provider.
Design review covered authority, data ownership, closed interfaces, secrets,
failure/cleanup and bounded resource use. Raw callers fail original admission;
CLI-only checks leave a library bypass; duplicating the whole owner multiplies
cleanup paths. Select the shared mechanism with disjoint purposes.

Required proof includes closed-protocol/unit and real SQL/S3 regressions, genuine
producer-to-observer CLI/library trials, unchanged SQL/object state including
pending lost-reply operations, post-GET custody drift, actual SQL lock-wait and
SDK GET cancellation, and publication regressions for the shared mechanism.
Verify return-boundary cleanup before fallback or teardown. Compare exact frozen
source and ordinary installed testcase sets, imports, bytes/modes, package
artifacts and independently audited owned resources. There is no migration,
new grant, public ingress, recovery opening or provider acceptance. This selected
contribution has the bounded delivery below; FEAT-017 remains ready/unassessed
and the full 190-slice objective remains open.

#### Partial local delivery: original-bound runtime journal observation

The concrete retained-original observer, disjoint owner purposes and protected
read/reconcile CLI are implemented. The observer can only select pins/operations
and read storage; it cannot reserve, settle or write objects. Fixed SQL children
set READ ONLY before checking the original runtime predicate. Exact operation,
request digest, source, state and receipt validation is shared with publication.
Freshness checks run before and after reads; actual storage workers and SQL
children remain owned through cancellation and cleanup. Production raw migration
read/reconcile methods and former CLI flags are removed. Attachment and freeze
retain their separate migration boundary.

All 210 focused component/protocol cases and 16 genuine producer cases pass from
source and ordinary installed packages, with exactly the same 226 case identities
and no failures, errors or skips. Six new genuine cases exercise actual CLI
read/reconcile with unchanged SQL/object state, pending lost-head-reply observation
without settlement or resend, namespace/storage-material drift after GET, actual
SQL lock-wait cancellation and actual SDK GET cancellation. Ten publication and
original-operator regressions also pass. Product-created signed originals,
enrollment, runtime handoff and publication precede observation; migration
password, bootstrap and local-key authority are absent during these operations.
Component adapters remain explicitly weaker admission evidence.

Ordinary distributions match 340 nongenerated application and 23 deployment
package files, plus 398 packaged test-source files. Generated version metadata
differs only by the expected Git commit field when built through the source
distributions. Post-run verification confirms unchanged complete inventories,
bytes and modes for 374 source package inputs, 965 source fixtures and 1,117
external installed fixtures; 342 application and 24 deployment installed files
match their wheels. Actual product imports resolve within the ordinary
noneditable environment before and after every group. All nine harness files
were bound before any final trial and retain their hashes, modes and timestamps.

Independent metadata-only source and installed audits each bind 63,020 events,
1,131 directories, 22 container identities, 17 volumes/owner labels and 22
return-boundary records. They cover 8,957/8,938 process identities, 2,174/2,179
process groups and 112/111 listener ports respectively. All original resources
are absent; two numeric PIDs in each audit were independently distinguished as
later processes by their recorded birth times. There are no unresolved holds
or retained attempt directories. Return assertions precede fallback cleanup,
fixture teardown and event-loop shutdown. The auditors perform no cleanup.

This is local fixture and package evidence, not provider, published-release,
public-authentication, recovery-opening or complete installation qualification.
Migration journal original admission and recovery composition remain unfinished;
FEAT-017, S024 and the full accepted 190-slice objective remain open.

#### Selected original-bound migration journal attachment and freeze

Select separate concrete migration journal admission for attachment and freeze.
Authenticate retained signed originals/schema, exact locator, pin UID/body and
external genesis, target/repository observations and completed original witnesses.
Factor their custody lifetime from strict SQL admission without exposing a public
bypass. Ordinary original/runtime observation and freeze still require the exact
SQL pin. Only attachment may admit its absence, with exact original anchor and
schema already present. Never recreate or adopt an absent or foreign anchor.

A dedicated fixed migration child checks migration identity, signed schema and
exact original anchor/generation in each bounded transaction under the existing
schema/platform locks. Inspect all pins for the deployment/environment; a foreign
generation is not missing state. Attachment inserts only the exact original
secondary pin when none exist, then verifies it before commit. Independently
read back the pin before returning. No anchor, schema, remote object or witness
creation belongs to attachment. An uncertain reply remains unresolved; later
attachment may verify and reuse an exact existing immutable pin.

Keep finite thread joining, freshness and cleanup in one neutral private owner.
Concrete runtime and migration owners fix their own credentials, child and closed
actions; no caller callbacks or role selectors. Exact facades enforce purpose.
Each context exposes one action, at most 60 seconds within the existing
420-second total lifetime; attachment includes SQL admission in its action window.
Attachment cannot PUT. Freeze admits only its
exact conditional head write. Actual workers and owners remain retained through
cancellation or unresolved cleanup; no result precedes confirmed local cleanup.

Freeze takes the exact observed head and freeze ID, requires publishing phase,
and reserves the exact predecessor/target request with a fixed freeze-only SQL
action. Only an acknowledged new reservation permits one If-Match head PUT.
Refresh originals and credential custody before effects and settlement, verify
exact target/version and receipt, and bind settlement to that same reservation.
An uncertain claim or write never permits blind resend. The existing original
observer can verify the target without settling or granting recovery authority.
No transaction spans remote storage I/O. Fresh observations detect drift without
atomically fencing remote changes. FrozenPublishedPrefix remains a published
prefix, with no completeness or recovery-opening claim.

Replace raw migration journal constructors and CLI selectors with one dedicated
protected manifest, aep.original-local-journal-migration-inputs.v1. Attach and
freeze accept installation-inputs and closed command files only. Freeze never
implicitly attaches. Preserve runtime manifests and authority separately; retain
component adapters only in tests and add no compatibility aliases.

The Python/PostgreSQL/S3 stack, schema and grants remain fixed. Current
[Nebius S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)
requires opaque ETags and documents non-atomic filesystem-bucket conditions;
regular versioned buckets remain required. Local MinIO results do not qualify
Nebius. Design review covered authority, derived-state reconstruction, SQL
invariants, unknown outcomes, secrets and bounded cleanup. Keeping raw callers
or CLI-only validation leaves an admission bypass; relaxing general observation
weakens runtime/freeze; duplicating cleanup multiplies cancellation paths.

Required proof includes exact reuse and narrowly declared missing-pin repair
from genuine product-created originals, refusal of absent/foreign anchors or
foreign pins, actual freeze CLI after runtime publication, missing-pin freeze
refusal, lost reservation/head responses without resend, and actual SQL/SDK
cancellation. Capture complete relevant SQL/object/original state and actual
resource quiescence before fixture cleanup. Retain failed/intervened evidence;
compare exact frozen source and ordinary installed case identities, imports,
bytes/modes and independent resource audits. This selected contribution has the
bounded local delivery below; FEAT-017/S024 and the full 190-slice objective remain
incomplete.

#### Partial local delivery: original-bound migration journal

Retained-original attachment and freeze, fixed migration SQL children, exact
purpose facades and the dedicated protected CLI manifest are implemented.
Attachment admits only an absent secondary pin under the exact original anchor,
schema and completed witnesses. It inserts or reuses that pin and independently
reads it back. Freeze requires the pin and permits one conditional head write
only after an acknowledged new reservation, with settlement bound to that request.
Shared finite cleanup mechanics preserve distinct runtime/migration authority.
The CLI propagates cancellation after retained cleanup even when a late cleanup
exception arrives. Raw production constructors and former selectors are removed.

All 259 focused component/protocol cases and 23 genuine producer cases pass in
source and ordinary installed packages, with the same 282 testcase identities
and no failures, errors or skips. Thirteen new genuine cases cover attachment
reuse, declared missing-pin reconstruction/replay, absent/foreign-anchor and
foreign-pin refusal, the actual freeze CLI, missing migration custody without
runtime fallback, missing-pin freeze refusal, lost attachment/reservation/
settlement replies, lost-head-reply observation without resend or settlement,
post-reservation migration-custody drift, actual SQL wait cancellation and actual
SDK freeze cancellation. Ten observation, publication and original-operator
regressions also pass. Fixture faults follow genuine product-produced checkpoints;
fixture writers close before dispatch, and complete SQL/object/original state
is independently checked before teardown. Component adapters retain weaker
admission and make no original-authority claim.

Ordinary distributions match 346 nongenerated application and 23 deployment
package files plus 402 packaged test-source files. Only the expected generated
Git commit field differs in wheels built through source distributions. Post-run
checks verify unchanged complete inventories, bytes and modes for 380 source
package inputs, 969 source fixtures and 1,122 external installed fixtures;
348 installed application and 24 deployment files match their wheels. All product
imports resolve within the noneditable environment before and after each group.
Nine harness files were bound before every final trial and retain exact hashes,
modes and timestamps afterward.

Independent source and installed resource audits each bind 109,367 events,
1,447 directories, 30 container identities and 24 database volumes/owner labels.
They require per-case return evidence for all 21 relevant cases, with 38 total
return-boundary records. Source/installed observations cover 11,299/11,300 process
identities, 2,722/2,721 process groups and 149/148 listener ports. All original
resources are absent with no unresolved holds or retained attempt directories;
two/five numerical PIDs respectively were distinguished as later processes by
birth time. Return checks precede fallback cleanup, fixture teardown and event-loop
shutdown. The auditors perform no cleanup. A separate cleanup-only audit covers
the earlier preliminary trial; its freeze failure remains retained and was
caused by a four-field test-oracle unpacking error, corrected before final trials.
No product fix is claimed for that test defect.

This qualifies the local original-bound migration interface and affected
regressions. Provider conditional-write/retention, complete recovery, public
opening, published release and whole installation qualification remain open.
FEAT-017 stays ready/unassessed; S024 and the full 190-slice objective are incomplete.

#### Selected original-bound frozen published-prefix verification

Add one read-only original-runtime observer operation that verifies the complete
current frozen published prefix. Derive scope, pin, original genesis and storage
from authenticated retained originals. It consumes no caller head, genesis,
completeness assertion, cursor or resumable progress. This is diagnostic published
history evidence; it proves neither an unpublished source tail nor recovery safety.

The observer accepts exact integer max_entries from 0 through 4096 and max_bytes
from 1 through 16777216; booleans are invalid. These are finite work limits, not
measured provider capacity. Reject a frozen head above the entry limit before any
traversal entry GET. Admit each declared entry length before its exact-version GET,
then require actual size/hash equality and canonical record, scope, sequence and
fact grammar. The byte limit counts verified entry payload, not total network
transfer: malformed replies can consume one existing record-bounded read before
rejection. Head/genesis and original admission retain their separate existing
bounds. Retain O(1) entry state within the existing 60-second action and 420-second
whole admission lifetimes, including target expiry and actual worker joining.

Factor canonical current/exact head metadata verification from the existing
reader without weakening its current latest-entry/predecessor checks. The new
observation-only metadata path checks the real current head is frozen, walks exact
predecessor versions backwards once each, and joins every event hash to the head
or successor. Decrement sequence exactly and require sequence one's null/zero
boundary. Independently read the authenticated locator's exact genesis version;
require retained original bytes and publishing sequence zero/revision one.
Verify the entire current frozen head record again, including version and ETag.
Refresh original and credential custody before traversal and after actual reads;
recheck lifetime at each GET and withhold output until actual workers are quiet.
These observations detect drift; they do not atomically fence remote changes.

Return bounded canonical diagnostic metadata with requested limits, verified entry
count/payload bytes, exact frozen head and original genesis reference, and explicit
source_history_complete=false and recovery_authorized=false. A missing version,
malformed link, exhausted limit, changed head/originals, deadline or cancellation
returns no complete-prefix diagnostic. There are no partial receipts or fallback
to a latest entry. The journal-verify-prefix CLI reuses the protected observation
manifest with closed {max_entries,max_bytes} command input. No new SQL action,
schema, grant, credential, object write, public route or compatibility layer.

Retain the Python/PostgreSQL/S3 stack and actual storage/custody cleanup owner.
Official [versioning](https://docs.nebius.com/object-storage/buckets/versioning)
and [S3 compatibility](https://docs.nebius.com/object-storage/interfaces/s3-api-compatibility)
document version identity and opaque ETag limits. Current NebiusDocs search was
followed by official-page Tavily extraction after the filesystem retrieval stalled.
Regular versioned buckets and independent retention/provider qualification remain
required; this local verifier grants none. Current single-entry reads cannot prove
an old gap; caller-fed progress cannot establish a complete chain; a separate
reader would duplicate authority and cleanup. Select the existing observer and
one shared metadata reader. Design review covered data ownership, exact identity,
closed inputs, constant memory, resource limits, lost outcomes and cancellation.
No new AI or application stack decision is needed; this is deterministic code.

Required proof: complete three-or-more-entry and empty frozen prefixes produced by
real enrollment/publication/freeze, including a published prefix with additional
unpublished source rows; actual protected CLI; older exact-version missing/corrupt
transport faults beyond the old one-predecessor check; count/byte exhaustion;
post-older-GET custody drift; actual SDK GET cancellation; unchanged SQL, object
versions and originals. Component negatives cover malformed scope/facts/sequence,
links, cycles, hashes, genesis, final head and invalid limits. Retain affected
publisher, migration-freeze and observer regressions. Freeze harnesses before
source and ordinary installed-package trials; bind case identities, imports,
package bytes/modes and independent return-boundary/resource cleanup evidence.
The selected contract does not itself qualify recovery. FEAT-017 remains
ready/unassessed; S024, recovery opening and the full accepted 190-slice objective
remain open.

#### Delivered original-bound frozen-prefix verification and scoped qualification

The original runtime observer and protected journal-verify-prefix command now
implement the selected bounded traversal. The shared reader retains existing
publication and observation checks. Invalid limits fail before credential-manifest
loading; exact published history is checked without SQL or object mutations and
without accepting caller-selected history or recovery authority.

A frozen source trial and ordinary sdist-to-wheel installed trial each pass the
same 327 distinct cases: 310 component/protocol checks and 17 genuine producer
cases. Nine new genuine cases cover empty and three-entry frozen prefixes through
the actual CLI, missing/corrupt older exact-version transport faults, entry/byte
limits, original namespace/storage-material drift after the oldest GET, and actual
SDK GET cancellation. Every successful prefix fixture retains additional pending
source rows. Eight affected observation, publication and migration-freeze cases
also pass. No final cases fail, error or skip. Earlier preliminary CLI trials pass
both prefix sizes and have their own independent cleanup audit.

All nine private harness inputs were bound before every final trial and remain
hash/mode/mtime-exact. Source and installed testcase identities match exactly.
All 380 source-package inputs, 971 source-fixture inputs and 1,125 installed-fixture
inputs remain unchanged; installed imports resolve inside ordinary site-packages,
and 348 application plus 24 deployment product files match the wheels. Ordinary
sdists preserve all 404 test sources. Nongenerated source, sdist and wheel contents
match; only the documented generated commit metadata differs when the wheel is
built from its sdist without Git metadata.

Independent read-only resource audits bind 92,548 events per mode and require all
17 return-boundary cases with 59 records before fixture fallback and event-loop
shutdown. All recorded original processes/groups, 1,610 directories, 116 ports,
24 container identities and 18 database-owner volumes are released. Five source
and two installed numeric PIDs were independently identified as later reuse, not
surviving original processes. The auditors perform no cleanup. Production, test
and evidence reviews report no confirmed findings.

This establishes local source and ordinary-package qualification for the bounded
frozen published-prefix diagnostic and affected regressions. It does not establish
source-tail completeness, old-writer exclusion, replay, successor handoff, recovery
opening, provider qualification, a published release or complete FEAT-017/S024
acceptance. The full 190-slice objective remains incomplete.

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
<!-- FEATURE: FEAT-020 reqs=REQ-020 status=ready delivery=unassessed priority=P0 version=26 -->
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

#### Initial model credential staging boundary — 2026-12-04

Add model-owned immutable credential staging and explicit reconciliation for
existing tenant and project connections. Reuse the established one-send admission
pattern and deployment-owned Kubernetes transport, with a separate model parser
and journal. Keep model credentials separate from login and MCP material. No new
service, secret database, agent or generic job framework is needed.

The optional protected model_credential_approvals startup object is a closed
schema_version=1 document containing deployment_profile_sha256 and at most 100
approvals. Each approval contains tenant_id, owner_scope, application_project_id,
environment_id, provider_profile_id, model_service_binding_id and one complete
ProviderAuthenticationProfile as authentication_profile. Tenant ownership requires
a null project; project ownership requires its exact project ID. Reject duplicate
selector tuples, duplicate JSON keys, unknown fields, invalid identities and
ambiguous bindings. Missing
approval keeps this operation unavailable after authorization; malformed configured
approval fails startup. Existing metadata editing remains independent.

Validate the complete DeploymentProfile and its canonical digest. Select exactly
one spec.services binding by model_service_binding_id, require kind=model and
reject workload-identity configuration for this API-key slice. Validate the full
authentication profile; require target.kind=model_provider, service_api_key,
bearer_api_key, client_registration=none and refresh_policy=none. The selected
binding must appear in allowed_destination_binding_ids. Each approval explicitly
associates the connection's provider_profile_id with that authentication profile's
target; do not infer identifier equality or invent a provider registry/revision.
Other allowed destinations grant this operation no authority. Pin canonical hashes
of the entire selected approval row, authentication profile, binding and deployment
profile. Sibling-row changes do not invalidate an unchanged selected row.
These operator-approved startup bytes authorize staging only. Qualification and
verifier references do not establish provider validity, signed/current registry
admission or permission to contact a model endpoint.

Preserve existing credential POST routes and ProjectModelCredentialSubmission.
Require only the originating owner.credentials.manage permission, plus current
scope and stored ownership; model-management permission remains independent.
Before body consumption, check authority, contract identity, Origin/CSRF, exact
retry-key syntax, known-key recovery, retained custody and applicable approval.
Validate expected_revision as an exact bounded positive integer and
expected_credential_generation as null or an exact bounded positive integer.
Compare the latter with the connection's promoted credential_generation, separately
from proposed journal generations. Check candidate digest and current connection
CAS. A known key or retained
attempt returns a safe operation Location without consuming another secret.

Use one immutable Opaque Secret with exactly data.api_key and a random,
operation-specific name. The selected KubernetesRuntime and existing HTTP client
remain deployment-owned; the browser cannot choose namespace, endpoint, Secret
name/key, credential reference or transport. Pin the approved custody binding in
each operation. Preserve the existing 1–65,536-character secret contract without
trimming or normalization, bounded by 262,144 UTF-8 bytes, 1 MiB JSON ingress and
512 KiB custody response. Use a model-specific parser, never the login parser's
client_secret shape or 4 KiB bound. Keep material transient, out of database,
receipts, audit/outbox and logs; releasing Python references is not memory erasure.

A model-owned journal stores accepted, uncertain, staged or failed state with the
original actor/session, current authority fences, exact candidate revision/digest,
proposed generation, random nonce, approved source hashes and custody binding.
Use a model-domain-separated HMAC over material and the full operation binding;
store no plaintext or ordinary secret hash. Atomically admit metadata, safe audit
and outbox under the existing tenant/session/connection lock order. A definite
committed accepted-to-uncertain transition permits exactly one Secret POST outside
all database transactions. An ambiguous commit permits no send. Reconciliation
can fence an accepted, undispatched attempt; it never grants another POST after
uncertain dispatch. Recheck current authorization and original fences after waits
and custody I/O. Preserve immutable historical terminal receipts.

Return 202 ModelConnectionOperation for accepted ingress. Public states map to
accepted, reconciliation_required, succeeded and failed; kind remains credentials.
Succeeded means exact material staged, not a qualified provider or active model.
Preserve connection state, active revision and promoted credential generation;
keep provider_not_qualified. Proposed generations belong only to this journal.
Operation-ID GET remains database-only, requires the initiating principal and
current originating credential permission, and never reads Secret material.
Add owner-scoped GET model-connections/{id}/credentials/operations/{operation_key}
with the same restrictions and canonical operation Location for lost-ID recovery.
Add POST model-connections/operations/{id}/reconcile with ModelConnectionCommand,
current candidate CAS and independent original operation fences. Exact recovered
UID/type/immutability/namespace/name/data and HMAC must match before staging.
Missing lookup, expired sessions, changed candidates and Secret 404 never prove
absence or authorize secret replay. Never bind a different object after ambiguity.

Set an initial 24-hour staging eligibility lifetime in the release-owned policy.
Its expiry prevents subsequent promotion; it does not prove deletion or request
quiescence. Initial staging deliberately has no automatic orphan deletion. Retain
one custody slot per connection across staged success, eligibility expiry,
candidate edits, unknown outcomes and failed reconciliation with possible or known
custody. Release only after a proven pre-dispatch no-send or definitive no-create
rejection. Failed status alone is insufficient. This bounds retained credentials
while cleanup is unavailable and can leave the connection blocked for explicit
operator recovery. There is no promise of finite physical retention. Later cleanup
requires durable original-sender completion evidence, an exact never-promoted UID
and retirement fence, UID-preconditioned deletion outside locks, and independent
absence verification; GET recovery or elapsed time cannot supply that evidence.

Implement the policy, custody parser and journal in the existing model_connections
owner, with migration 14 following workspace migration 13. Keep the two narrow
recovery routes and startup approval schema aligned with packaged contracts and
permission mappings. Prove local HTTP/PostgreSQL admission and actual bounded
Kubernetes HTTP custody-adapter behavior using explicit disposable fixtures.
Cover independent permissions, tenant/project isolation, authorization before body
or custody, malformed complete profiles and Unicode bounds, atomic rollback,
concurrent submissions, lost response and original-key recovery, delayed writers,
revocation/candidate changes, no duplicate POST, retained slot after success/expiry,
and unchanged active/provider state. Fixture tests do not qualify a real cluster,
provider credentials, physical retention, promotion or complete model administration.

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

The model-owned credential staging path is also implemented: closed startup
approval validation, immutable one-send custody, a durable operation journal and
both owner-scoped recovery routes. Migration 14 follows workspace migration 13.
Success means staged material only and preserves model state, active revision,
promoted generation and provider blockers. One custody slot remains held after
success or uncertainty; automatic cleanup and provider qualification are absent.
See the [staging guide](development/model-credential-staging.md).

#### Verification Evidence

Twenty-one focused model/tenancy tests pass against disposable PostgreSQL and
the actual API, retaining authority, scope, rollback and immutable-history checks.
A controlled database waiter reproduced a joined-read race as [200,404]; locking
the head separately yields [200,409] for distinct keys and identical [200,200]
for same-key replay. Fixture timing delays real product commits without supplying
product transitions. Initial model/foundation and affected API checks also pass.
Migration, native database concurrency and HTTP behavior are bounded local proof;
complete provider administration, grants and runtime qualification remain open.

The staging suite passes 142 distinct cases: 79 new policy, custody, local TLS
and actual PostgreSQL/API checks plus 63 existing model/federation regressions.
The expanded project recovery case passes separately without adding a distinct
case. Root integration also passes the two focused migration and project-route
cases. Real advisory-lock regressions reproduce original-session and eligibility
expiry before the repair and pass afterward; a generated-column trigger failure
is repaired without weakening source scope immutability. Exact source and failed
results remain retained. Controlled custody fixtures and local TLS-socket I/O do
not qualify a Kubernetes cluster, provider key, promotion or physical deletion.
Generated contracts, consumer guards and build setup are separately checked;
these bounded results do not replace earlier full login, prompt-cache or
specialist acceptance evidence.

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md).
Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first
owners in [implementation.json](contracts/implementation.json). Design readiness
does not satisfy runtime qualification.

The model credential UI is now integrated into existing visible tenant and
project model drafts. It independently checks credential-management permission,
uses a masked uncontrolled single-line input cleared before dispatch, and retains
only operation metadata in the existing session owner. Multiline paste/drop is
rejected before browser normalization; the API's full scalar contract is
unchanged. Explicit original-key status recovery and current-candidate
reconciliation preserve the original operation revision and retained-custody
barrier without changing model readiness or promoted generation. Navigation may
retain metadata; full reload cannot discover an unknown submission.

The final frozen frontend passes 886 tests, including 170 focused cases, plus type,
production build and formatting checks. Independent review and the reproduced
Unicode scalar-bound regression are clean. The intentional control-character
lint warning and existing bundle-size warning remain visible. These component
checks and built assets do not establish actual API/browser, Kubernetes custody
or provider qualification; the separate browser trial remains pending. See the
[credential UI guide](development/model-credential-ui.md).

#### Positive model qualification and publication — selected continuation

The [initial anonymous model path](contracts/behavior/model-provider-administration.md#initial-anonymous-model-qualification-and-publication)
uses a project-owned approved synthetic Responses target and no credential or
tenant-connection grant. Authentic base B/Gbase/reservation execution and
independent completion precede Q; compiled reviewed/signed P has its own Gpub and
actual verification/load. Q never hashes future P or relabels B evidence as P.
New or changed mappings require the fixed finite Q consumption window at final
commit; exact already-active mappings have a separate current-authority carryover
rule. Static policy ceilings remain binding. No model call or execution side
effect occurs during agent create/check/activate. Implementation and qualification
of these producers remain pending; existing draft/staging evidence is unchanged.

The selected controlled-target reader consumes a live retained protected owner,
with target-written pipe observations separated from the executor and independently
observed cleanup. It qualifies only that declared synthetic protocol target.
Actual C10 accounting supplies settlement; synthetic emitted usage is not real
provider billing. Missing owners remain unavailable. The complete retained draft
approval snapshot can reproduce its original canonical approval document only
when its full ordered content matches the original retained digest.

The public model-operation API hands an admitted operation to one fixed private
qualification endpoint on the existing protected control application. Its scoped
relay identity cannot invoke gateway or lifecycle actions. Original human rights,
candidate inputs, Gbase and send claims are resolved by the protected owner.
Exact public retries may redeliver the same selector to recover a lost handoff;
they never create another operation or repeat a claimed send. No queue service or
background operation scanner is introduced. Missing installed identity, origin,
policy or runtime producers remain explicit unavailable dependencies.

Validate performs the actual local settings, approval, connection and source-pin
checks and records their outcome without network, Q or active-head changes.
Probe alone requests protected execution. The initial controlled profile accepts
a settings execution deadline of at most sixty seconds; claim uses the minimum
of that duration from the actual claim clock and the original grant/budget
deadlines. This execution cutoff does not renew or shorten the original
qualification-consumption lifetime. Freeze the protected per-operation plan once
from the actual admitted operation and authenticated selected template.

#### Draft model-configuration disablement

Implement the existing project model-configuration disable route for a saved
configuration with no active revision. Require current project.models.manage,
exact immutable project owner and expected candidate revision/digest. Recheck
authority after lock waits. Disablement narrows availability and does not require
current provider approvals, a usable connection or credential-management rights.
Reject an active revision, revoked/disabled state or stale candidate with 409.
Active-model disablement remains unavailable until an actual gateway dispatch
fence can be implemented and qualified; signed-publication reads are insufficient.

Commit a disabled head, immutable succeeded ProjectModelOperation, exact audit and
outbox records and original-key receipt atomically before returning 202 and the
canonical operation Location. Preserve settings, candidate revision/digest,
credential binding/generation and all earlier operations/publication history.
No provider or credential I/O occurs. The succeeded status describes this local
draft fence only, not reconciliation of already-admitted probe work. Current
originating actor and models.manage govern replay and status; a historical
binding-changing revision does not add a credential permission to this command.

Persist the fence at the SQL owner as well as the API: a disabled head cannot be
deleted/recreated, revised back to draft or promoted by a delayed writer. Draft
revision and validate/probe admission reject it, and protected claim/publication
checks retain their disabled-head refusal. Existing operation records and send
claims remain intact for their original reconciliation owner. Fresh-key repeated
disablement conflicts; exact original-key replay returns the historical operation
without repeating journals. Future reactivation needs a separately designed
owning transition; no implicit reenable or compatibility path is introduced.

Add a reviewed draft-only UI with exact saved identity/revision/digest and clear
credential-retention impact. Validate the bound 202 operation and canonical
status Location before resolving its outcome. Explicit status refresh never
resends the command. Use the existing project model-configuration session barrier
to block new writes while a disablement is unknown. Keep command body/key only in
the mounted control, retain uncertainty across navigation, preserve the original
server retry lifetime and invalidate retry access on page lifecycle changes.

Verify native HTTPS/API/PostgreSQL positive disablement, receipt replay, current
authority, CAS, scope isolation, rollback and concurrent revision/disablement;
inspect immutable history and unchanged credential state independently. Prove SQL
fence and migration behavior, plus a frozen browser draft review/disable/status
trial. This is a contribution to SLICE-152, not completion of its Phase-8A inventory,
SLICE-151/W07 prerequisites, active dispatch, provider or deployment qualification.

This local draft-disable contribution is implemented. Migration 40 binds each
terminal operation to the exact disabled head and immutable audit/outbox pair,
including a deferred reverse-integrity check. Native HTTP/PostgreSQL tests prove
exact receipt recovery, current actor authority without credential permission,
both revision/disable winner orders, real expiry during a head-lock wait, SQL
immutability and atomic populated upgrade/rollback. Expiry returns 401 after
rollback. Draft revision responses preserve the protected credential generation
already stored on the head. Historical migration fixtures use one patch owner
so a temporary no-op cannot escape into later upgrade trials.

The frontend review, binding, canonical encoding, uncertainty and stale-read
regressions pass. A full frontend run passed 2,500 tests with one generated-root
oracle mismatch; the corrected root/delta/count oracle passed independently.
Build, type, format and lint checks pass with existing non-fatal warnings.
The frozen 1,496-file browser trial uses ordinary login, explicit project
selection, saved-candidate review and keyboard confirmation. Exactly one UI POST
returns the bound succeeded operation, refreshes the disabled detail and blocks
editing. Status reads do not resend. Independent SQL proves one operation,
audit/outbox pair and receipt, unchanged candidate/history/credential hashes,
and no additional effects after fresh disable/revision refusals. The 390px view
has no horizontal overflow, Web Storage or page errors. Exact owned browser,
API process, container and temporary directories are independently closed.
This is local never-active draft proof only; the wider SLICE-152 prerequisites,
active dispatch fence, provider qualification and deployment acceptance remain
open. Feature delivery remains unassessed.

#### Never-active project model connection disable — implemented local contribution

Implement the existing disable_project_model_connection operation with the closed
ModelConnectionCommand(expected_revision, candidate_digest) and HTTP 202
ModelConnectionOperation(kind disable, state succeeded). Only project-owned draft
heads with null active_revision and null promoted credential_generation are
eligible; retain provider_not_qualified predecessor identity. Tenant disablement,
active/promoted/unknown histories and reenablement remain unavailable. This is a
scoped contribution to SLICE-102/W-06-C-AEP, not complete W-06, W-05 or slice proof.

Migration 43 must inspect every project predecessor under exclusive locks and a
checked forced-RLS owner, restore forced RLS, and reject unsupported rows atomically.
Tenant connection behavior remains with its existing owner. The command takes
current project.models.manage authority, locks the connection head, reads its exact
immutable revision, compares revision and digest, and rechecks authority after waits.
It does not require credential-management permission for this narrowing action.
Commit a sticky disabled head with connection_disabled, an immutable project fence,
exact succeeded operation, originating actor, audit/outbox and retry receipt in one
transaction. Preserve revision, settings, candidate digest, active pointer, promoted
generation, immutable revision rows and all credential attempts. Prevent partial
journals, forged operations, fence deletion and head restoration through SQL guards.

Extend the single existing project operation-status route with closed persisted
kind dispatch: disable status requires the originating actor and current models
management; credential status retains originating credential authority. Never place
a disable operation into the credential-attempt journal or invent a generation.
ModelConnectionOperation carries revision but no candidate digest or environment;
retain the submitted digest in the immutable fence and bind UI confirmation to
resource, owner, revision and exact canonical Location.

A disable fence prevents new connection revisions and credential admission through
both service and SQL paths. Keep shared credential head and operation readers
usable for historical status and reconciliation. Accepted work that has not
received a send permit becomes failed/no-send. If a custody send permit committed
first, external work may still finish: settlement must fail the obsolete runtime
context and retain uncertain or observed custody, never stage fresh authority or
reenable the head. Existing staged terminal receipts remain immutable. A failed
retained attempt is not cleaned up or released. Credential SQL guards reject new
admission and post-disable uncertain/staged transitions while allowing the existing
failed/no-send/no-create reconciliation transitions. Preserve authority -> head ->
credential lock order in services; test direct SQL contention and do not claim
that reversed direct-update lock order is deadlock-free.

Model-configuration creation/revision and new validate/probe admission must reject
a disabled connection through their current locked connection reader. Existing
configuration and operation histories remain readable. Publication and dispatch
continue checking the current source head; immutable source pins cannot override
its disabled state. Local disablement does not cancel an already issued provider
call, revoke enrolled material, terminate active consumers or qualify deployment.

Verify actual HTTP/PostgreSQL exact retry/current actor and permission separation,
CAS and both revise/disable winner orders, expiry after waits, journal rollback and
SQL invariants. Cover staging-before-disable retention, disable-before-dispatch,
and an already-dispatched custody observation arriving after disable. Inspect
unchanged immutable/credential history at the appropriate trial boundaries and
retain all earlier failures. Use a frozen browser review/confirm/status journey.

The local owner is implemented in model_connections/disablement.py and application
migration 43, with the existing project operation route dispatching persisted
operation kinds. Native HTTP/PostgreSQL tests establish both revise/disable winner
orders, exact receipt replay, current actor/authority, lock-wait expiry, rollback,
immutable SQL journals and all four credential custody orderings. Dependent
configuration save/validate/probe refusals and current/historical migrations pass.
A negative-first runtime INSERT test exposed and repaired disabled-head
initialization without a fence. No positive provider or deployment claim follows.

A frozen 1517-input production-build browser trial issued one reviewed disable
POST and observed HTTP 202, exact saved revision/digest, a disabled revision-1
head with null active/promoted pointers, and immutable operation status. Independent
SQL observation found one fence/audit/outbox/receipt and unchanged revision,
credential, configuration and access setup history. Fresh duplicate and revision
commands returned 409 without effects. Unsent secret input cleared; 390-pixel
layout had no overflow, Web Storage entries or page errors. Fixture and browser
owners were independently confirmed closed. Earlier landing/selector mismatches
occurred before any product command and remain retained as harness observations.
The [local disablement guide](development/model-connection-disablement.md) records
the supported boundary. Broad SLICE-102/W-06 and provider execution remain open.

#### Staged credential catalog observation — 2026-12-06

Select a distinct project-owned catalog-check operation, separate from the
existing synthetic inference probe. Require both current model and credential
management permissions and exact candidate/staged-generation pins. Protected
approval must explicitly authorize the fixed destination, authentication profile,
trust and finite limits; staging approval alone permits no upstream request.

The existing protected control owner issues single-use claims from original
admission and current authority to the designated registered gateway. Only that
gateway retrieves the exact immutable Secret and calls the provider; neither
public API nor control database owner injects upstream keys. Recheck current
actor, candidate, approval, registration and deadline after custody retrieval,
before committing the one-send dispatch decision. Ambiguous decisions never
permit sends; uncertain results retain claims and forbid automatic retry.

The initial Token Factory transport performs bearer-authenticated GET /v1/models
with the exact approved provider project in the sole ai_project_id query field.
Use explicitly trusted HTTPS, bounded total time, headers, body and unique model
identifiers. No ambient provider-project default, caller URL/header/query, proxy
environment, redirect, retry or TLS key logging. Preserve only sanitized outcomes and discovered IDs; never
store provider response text or credential material. Catalog success leaves
credential access, identity and billing unverified, runtime qualification required
and promotion not performed. It creates no model profiles or defaults.

Migration 52 retains scoped immutable admission, claims and one-send dispatch.
The API and WebUI expose explicit checks and original-operation/key status with
both management permissions, exact staged pins and no automatic resend. The
protected C10 composition restores original and current authority; the registered
C20 composition performs real boot CAS, exact immutable Secret UID retrieval and
bounded catalog transport. Staging validates the custody HMAC; C20 receives no
application HMAC key. Uncertain senders retain their slot indefinitely: no timer,
new boot or retry releases it or grants another send.

Native PostgreSQL, custody and registered-mTLS trials verify the positive chain,
revocation after custody, replaced Secret identity, competing dispatch, dropped
dispatch replies, boot replacement, bounded completion and exact replay. Controlled
TLS transport and API/migration tests cover independent limits and rollback.
Frontend component checks and the production build cover explicit controls,
current access, original-request recovery and rejected foreign receipts. These
are separate proof boundaries, not a native combined browser/provider trial.
M36 regression checks also verify global hidden-predecessor validation, forced
RLS restoration, replay and autocommit refusal before schema mutation.

Select a continuing C20 catalog worker using the existing registered boot and
protected control channel. C10 discovery authenticates the current designated
boot before tenant lookup and uses forced project RLS. It returns at most eight
accepted, unfinished, unexpired operation IDs for exact independently approved
provider-policy digests in that project and environment. Discovery conveys no
claim or dispatch permission and never changes operation state.

The worker rotates through the finite approved project scopes, one ordered
keyset page per scope, with a separate cursor for each. It advances past refused
operations and resets only an exhausted scope. Validate response scope, cursor,
strict ID order and uniqueness. Bound each interruptible interval to 0.05–30
seconds, default one second, including after a nonempty page. Execute serially
through the existing claim, custody, fresh dispatch and completion owners; never
retry an operation within its page or rediscover held, dispatched or uncertain
claims. A failed discovery request or malformed discovery page stops this worker
without rebootstrap. An expected per-operation refusal or ambiguous control reply
retains that operation and permits progress on other pending operations.

Check shutdown before discovery and each new operation, join already-started
work before closing custody, and preserve cancellation/unknown-send evidence.
Expired accepted operations remain retained and keep their unfinished slot;
this worker neither reconciles nor cleans expired operations. Native validation
must observe worker startup before API admission, automatic execution, current
boot and policy isolation, cursor fairness, lost replies and joined shutdown.
The continuing owner is implemented. Registered native trials observe discovery
before API admission and automatic completion through real custody and provider
TLS fixtures. They verify unknown/replaced boot rejection, project/environment
and independently selected policy isolation, both approved provider profiles,
pagination past eight refused operations without starving another project,
retained lost-dispatch uncertainty without another send, and joined shutdown
during custody and provider work. Unit controls separately cover malformed pages,
lower-ID insertion, interval bounds and stopped/duplicate worker admission.

Deployment packaging remains unfinished. Controlled providers
and operator connectivity do not establish live provider compatibility, inference,
identity/billing or activation. The
[implementation guide](development/model-catalog-check.md) fixes these boundaries;
full FEAT-020 delivery remains unassessed.

#### Saved model configuration local validation — 2026-12-06

Expose the existing validate command in the project model configuration editor.
Validate only the authoritative saved revision and candidate digest; unsaved form
fields do not enter this command. Require current project.models.read and
project.models.manage in this panel, with the backend retaining any additional
credential-management requirement for the original binding. Never infer that
requirement from displayed metadata or add a provider probe to local validation.

Use the existing session client, exact revision/digest command, stable retry key,
server-derived retry window and opaque model-configuration uncertainty barrier.
Send once. An explicit exact retry retains the original path/body/key and cannot
extend its retry lifetime. Unknown outcomes block fresh configuration mutations
across navigation; neither later denial, missing data nor expiry proves failure.
Validate HTTP 202, canonical same-origin operation Location, exact tenant/project,
configuration ID, revision, candidate digest, kind=validate, terminal succeeded
state and empty blocking codes. Refresh through the existing operation GET using
the validated identity; it never resends the command. Reject changed terminal
receipts. Clear stale view-local state on navigation, permission or session loss.

Show successful local validation separately from current configuration detail.
It leaves the saved head, settings, active revision and credential generation
unchanged, grants no runtime capability, and creates no provider effect,
qualification, publication or agent activation. Preserve existing Not checked
capability views and activation blockers. Do not turn an older exact receipt into
current-head authority. Current-detail reads after receipt reconciliation must
remain scoped and cannot regress an observed revision or terminal disablement.

Focused tests cover exact successful validation/replay/status, malformed or foreign
responses, stale revision, changed permissions, navigation, lost replies, expired
retries and cross-command uncertainty. A frozen browser-to-real-API/PostgreSQL
trial must observe the browser command and its durable operation independently,
while proving the model head and qualification/activation state stay unchanged.
This is a scoped prerequisite contribution; full qualification and S091 acceptance
remain open.

The shared validation/disablement UI owner is implemented, including revision-save
uncertainty across navigation. Focused frontend verification passes 166 cases and
the production build. Native backend verification passes 32 cases initially and
the remaining expiry-during-lock case after correcting only its existing fixture
activity deadline to match the shortened absolute session expiry. The original
failure is retained; production session guards and the three-second expiry remain.

A frozen browser/API/PostgreSQL trial proves one exact saved-revision validation
command despite unsaved editor changes, the canonical HTTP 202 receipt and one
read-only status refresh. SQL independently verifies one durable local-validation
operation and idempotency receipt, zero send claims, and unchanged model heads,
revisions, credentials, qualification, publication and agent records. Draft and
Not checked capability views remain. All 1,631 source/build inputs are unchanged;
390px layout, empty Web Storage, no page errors and exact owner cleanup pass.
Synthetic issuer routing belongs to declared authentication fixture setup; two
earlier pre-baseline routing failures and their cleanup evidence remain retained.
No product validation request or result is intercepted. These results do not
qualify a live provider, deployment, positive activation or full FEAT-020 delivery.

#### Installed catalog gateway command — 2026-12-06

Select one Unix process command: python -m ai_support.model_gateway catalog
--config with an absolute protected JSON file. Help performs no file or network
access. Reject unsupported commands/arguments with a fixed diagnostic; report
runtime failure without protected values, paths or exception details. Preserve
the existing Case-worker image default; no chart or deployment activation is
selected by this command addition.

The closed input has deployment_profile_file, staging_approvals_file,
catalog_approvals_file, control, custody, deployment_id, environment_id,
registration_id, expected_designation_revision, expected_boot_epoch and
poll_interval_seconds. Control contains only origin, certificate_file, key_file
and ca_file. Custody contains only api_origin, namespace, ca_file and token_file.
Require every field and reject extras, duplicate keys, nonfinite/coerced numbers,
relative or malformed file references, unbounded content and unsafe protected
input files. Reuse the existing protected regular-file reader; its leaf/ownership
checks are not an ancestor or atomic multi-file snapshot guarantee. Bound the
primary file to 64 KiB and each of the three policy/profile files to 2 MiB;
retain their captured bytes and reject changed inputs on a final reread before
returning the startup snapshot. These deployment-owned files must remain stable
during startup. Keep credential values out of this document and all diagnostics.

Construct the existing staging approvals against the actual DeploymentProfile,
then the existing catalog approvals against that same profile and staging
snapshot. Never accept caller-serialized CatalogApprovals, a boot receipt, a
registration/designation record, a qualification flag or database credentials.
Validate lifecycle identities and exact CAS integers; require an approved scope
for the selected environment. Deployment/registration identity is confirmed by
the actual protected boot response, not inferred from profile display metadata.
Reuse KubernetesRuntime for custody references and GatewayClient for the actual
control TLS and bounded transport; do not introduce an alternate client or
provider path. The poll interval retains the worker's existing 0.05–30 second
bound and finite exact numeric checks.

Register SIGINT/SIGTERM handlers in the main event loop before boot. They set
the existing stop event, prevent new intake, and await the existing worker's
joined operation/custody cleanup. Repeated signals do not cancel the worker or
resend a command. Restore prior handlers on normal and failed exits, including
partial handler setup. Unsupported signal ownership fails closed. No automatic
restart, boot-CAS retry, registration creation or uncertain-claim release occurs.

Verify closed inputs and help/refusal behavior, then launch the actual installed
module as a subprocess against the existing native protected control, TLS,
Kubernetes-custody and provider fixtures. Observe automatic pickup, exact approval
rejection, idle and in-flight signal shutdown, independently retained uncertain
dispatch and exact owned cleanup. Source imports or a mocked command invocation
do not qualify installed execution. These tests do not supply live deployment
originals, issue runtime authority or prove provider qualification.

Local installed-command delivery: the command and protected loader are implemented
without new dependencies or deployment activation. Loading uses the existing owned
thread join so signals remain responsive before boot; a stopped load cannot begin
a boot. Unrestorable prior signal ownership is rejected. Negative-first controls
reproduced both signal-during-load races and unsupported prior-handler startup;
all 107 focused unit cases now pass, including repeated cancellation that waits
for the owned loader. Final review found no remaining confirmed findings.

A frozen source distribution produced the installed wheel; all 275 packaged Python
sources matched the candidate. Nine actual installed-process trials pass against
the controlled PostgreSQL, API, mTLS, custody and provider fixtures. They cover
pickup after admission, idle shutdown, repeated signals during held custody and
provider work, no intake after stop, lost dispatch with retained uncertainty,
invalid approval/profile/boot CAS and independent control-policy rejection.
All 1,634 frozen inputs remained unchanged. Independent postflight verified all
18 API/gateway processes, 28 fixture directories, one container and one volume
absent without forced cleanup. The canonical source-to-wheel clean-install smoke,
including command help/refusal, and ten archive-owner controls pass. Earlier
source-process trials and failed unit oracles remain separate evidence. These
results establish local installed catalog execution, not Dev installation,
credential qualification, inference access or full feature delivery.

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
<!-- FEATURE: FEAT-025 reqs=REQ-025 status=ready delivery=not-started priority=P0 version=4 -->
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

#### Installation identity and cluster-loss amendment — 2026-12-05

The [product installation contract](contracts/behavior/product-installation.md)
selects protected customer Git for desired configuration plus a separate
nonsecret installation inventory outside applied paths. The existing product
lifecycle owner must implement the once-only installation producer: reserve
identity and operation intent before protected product effects, independently read actual resource
UIDs and original journal pin/genesis, and retain observed outcomes and protected
recovery references. Git review/protection is not undeletability; independent
custody, backups, denial journals and recovery qualification remain mandatory.
An uncertain or lost response is reconciled against original evidence, never
reinitialized as a fresh installation.

Bootstrap repository access and external recovery prerequisites before AEP is
active. An explicitly authorized platform/delivery owner supplies the minimal
control namespace, identity/network and finite Job footprint before reservation;
it performs no protected initialization, journal creation, enrollment or opening.
The hosted producer reserves intent before those product effects. Bootstrap
resources alone never prove original installation lineage. Runtime RepositoryBinding registration is not an installation
prerequisite. Restored opening still requires original-source denial recovery,
old-writer exclusion and qualified successor-generation handoff. This selects
the previously missing producer owner; it does not claim that producer or
restored reopening has been implemented or verified. Complete the product
recovery work within the existing program, independently of the later cxcli
adapter.

<!-- /FEATURE: FEAT-025 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-026 reqs=REQ-026 status=ready delivery=unassessed priority=P0 version=90 -->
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
one ownership-aware product chart with separate trusted runtime and credential-free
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

The pure workload selector consumes explicit validated DeploymentProfile,
packaging/deployment catalogs and declared release workload inventory. Derive
Grafana/VictoriaMetrics diagnostic workloads from actual matching integration
profiles and telemetry bindings independently from product observability mode.
Require paired optional UI/site selections, explicit managed provisioning inputs,
correct operators/watch scopes and static namespace boundaries. Return detached
sorted workload/unit IDs and input-value digests. This component authenticates
no inputs, performs no target IO and does not produce a complete rendered plan.

#### Initial private configuration source compilation

The first implemented source format contains exactly application.yaml and
release.yaml relative to an independently selected application directory. The
broader proposed directory layout remains unimplemented. Reject unsupported
fragments rather than merging, defaulting or silently dropping them. One pure
configuration_source owner accepts an exact tuple of two name/bytes pairs, each
canonical filename once. Accept concrete immutable bytes and strings only; no
path normalization, filesystem lookup, Git retrieval or caller conversion hooks.
The caller owns complete-tree selection and regular-file provenance.

Supply original raw_manifest bytes and independent expected repository-binding,
environment and deployment identities separately. Bound application.yaml and the
manifest to 1 MiB each, release.yaml to 16 KiB and canonical payload output to
1 MiB. Require strict UTF-8 without a BOM. Each file contains exactly one mapping
document. Allow ordinary block/flow collections, comments and quoted/block
strings. Reject directives, explicit tags, anchors, aliases, merge keys and empty
implicit scalars. Quoted empty strings and explicit null remain distinct.

Use the pinned PyYAML parser with compiler-owned scalar resolution. Plain true,
false and null use only their lowercase JSON spellings; numbers use the JSON
number grammar. Other nonempty plain scalars remain strings, avoiding YAML-specific
coercions. Require finite numbers and RFC 8785-compatible integer values.
Integer-typed schema positions require integer tokens, excluding booleans,
fractional and exponent tokens even when numerically integral. Mapping keys must
be strings, with decoded duplicates rejected. Bound collection depth to 32 and
total YAML events across both files to 100,000 before constructing their complete
object graphs. Do not change the chart parser's existing scalar semantics.

application.yaml is exactly ConfigurationPayload, derived from the installed
canonical DeploymentProfile schema by the existing owner. Reject both excluded
digest fields without stripping them or inserting placeholders. Apply existing
resource, budget and distributed-policy semantic checks. release.yaml is closed:
one required release_manifest_digest with 64 lowercase hexadecimal characters
equal to SHA256(raw_manifest). Reuse expected-scope and unique repository-binding
checks; matching identities alone do not prove immutable authorizing closure.

Return immutable canonical payload bytes, their SHA256, selected manifest digest,
source-byte and schema digests, and qualified_for_runtime=false. Suppress private
bytes in representations and use content-free static errors. Compilation signs
nothing and authenticates neither Git nor release inputs. Native composition
passes the actual emitted bytes and original independent signatures to the
existing configuration/release verifier and assembly owner. Caller-created
verification objects never establish authority.

Keep this increment to the pure compiler, focused parser/schema tests, existing
configuration-assembly composition tests and one development guide. No schema,
dependency, generated client, service, database, CLI or deployment package change
is needed. Verify equivalent presentation/canonical payload with distinct raw
source hashes; missing/extra files, decoded duplicates, unsupported constructs,
scalar ambiguity, bounds, wrong scope and embedded digest rejection. Exercise
real pinned local signature success and tampered source, signature and detached
release selection failure without mocked verification success. Independently
verify unchanged payload and exactly two inserted assembly digests.

Complete release-bound reference resolution, auxiliary catalogs, publisher and
installer credential-reference traversal, authoritative current-binding comparison,
review/protected-head observation, import and activation remain separate. This
increment establishes source-content compilation and provenance only. The fixed
stack and deterministic architecture remain unchanged. PyYAML's pinned
[resolver source](https://github.com/yaml/pyyaml/blob/6.0.4/lib/yaml/resolver.py) and
[parser documentation](https://pyyaml.org/wiki/PyYAMLDocumentation) explain why
the restricted scalar grammar must be implemented and tested explicitly.

#### Initial release-bound model-wire reference checks

The next pure reference checker covers model-wire declarations only. A narrow
facade in configuration_artifacts consumes the same original configuration and
release signature inputs and calls the existing assembly owner itself. Reuse one
captured canonical schema snapshot for assembly and registry validation. No
caller-constructed verification record or boolean establishes authentication.

RegistryBundle version 2 is canonical JSON, bounded to 1 MiB, with duplicate JSON
members and noncanonical bytes rejected. Select exactly one authenticated manifest
artifact whose catalog_id is policy:aep-policy and whose blob SHA256 equals the
complete raw registry bytes. Require the first-party policy catalog, policy kind
and blob digest semantics with HTTPS location. Zero or multiple matches reject;
retain the selected artifact's actual artifact_id. Catalog family identity is not
artifact identity. Do not fetch its location or RegistryBundle.signature_ref.

RegistryBundle.digest equals SHA256 of its canonical object with only digest and
signature_ref omitted. DeploymentProfile.spec.policy_bundle_digest must equal
this independently recomputed inner digest. The authenticated release binds the
complete outer bytes; no independent detached registry-signature verification is
claimed. Preserve the distinction between the inner and full-byte digests.

Reject duplicate ModelProfile.profile_id and RegistryBundle model-wire IDs before
constructing lookup maps, including duplicate unselected wires. Every configured
ModelProfile must resolve exactly one wire_contract_id, with identical protocol
and provider_revision. For each selected wire contract, resolve its request and
event schema artifact IDs to schema artifacts and its execution policy artifact
ID to a policy artifact. Resolve exact artifact IDs, require blob digest semantics
and compare the corresponding declared SHA256 values. Never select by name,
version or arbitrary matching digest. The selected execution-policy artifact
must differ from the registry carrier's actual artifact_id, preventing a
self-referential full-byte hash cycle.

Return immutable input and selected-artifact digests and sorted checked references
with scope model-wire-declared-reference-closure and qualified_for_runtime=false.
Suppress private representations and supplied content in errors. The pure checker
performs no provider, Git, filesystem-artifact, credential or deployment access.
It authenticates registry bytes and checks the named declarations; referenced
artifact payloads, runtime_digest, provider behavior, full configuration closure,
current binding immutability and publisher/installer credential traversal remain
outside this increment. It cannot satisfy import dependency_closure_verified or
authorize activation.

Own one configuration_references module, the narrow existing verification facade,
focused unit cases, appended native assembly composition cases and a development
guide. Preserve all existing tests and public verification behavior. Verify
duplicate/missing identities, wrong catalog/kind/digest semantics, inner and outer
digest substitutions, ambiguous carrier selection, schema/protocol/revision
mismatch, self-reference and selected versus unselected wire boundaries. Native
tests compile actual YAML with a populated synthetic registry, independently sign
configuration and release bytes and use pinned Cosign. Re-sign malformed graphs
to establish semantic rejection after successful authentication. These are local
source checks; installed and deployed qualification remain separate.

#### Initial direct-Git review policy and immutable intent

This initial private library contract is ready for implementation. It produces
policy observations and pre-sign intent, without approved review or import
authority. Both provider profiles remain required V1 implementation scope.

##### Ownership and trust boundary

Add one pure `configuration_review.py` owner and one fixed GET-only
`configuration_review_reader.py` owner. Reuse the installed canonical domain
schema, `strict_json`, RFC 8785 `canonical_json`, the two-file
`configuration_source` compiler, existing `httpx`, and existing protected secret
resolution. Add no service, registry, database table, public endpoint or engine.

Installation supplies the policy and repository/service bindings independently
of the configuration being reviewed. The private source cannot choose or change
its authorizing policy, credential, endpoint, expected scope or provider profile.
Validate those independent inputs before any provider request. Policy parsing,
source compilation and intent construction establish no authenticity, approved
review, desired-generation, merge, deployment or activation authority.

##### Exact private JSON contracts

Every object below is closed: all displayed members are required and additional
members are rejected. There are no omitted-value defaults. Accept concrete UTF-8
JSON bytes, reject duplicate keys, BOM, invalid Unicode scalar values, nonfinite
numbers and unsafe integers. JSON depth is at most 32 and nodes at most 100,000.
Input JSON need not have canonical whitespace; retain its exact input digest and
produce canonical bytes using the existing canonical owner.

Types taken from current `domain.schema.json`:

| Type | Exact representation |
| --- | --- |
| ID | JSON string, 1..512 Unicode scalar values; no Unicode normalization |
| Provider | `"github"` or `"gitlab"` |
| CommitSHA | lowercase `^(?:[a-f0-9]{40}\|[a-f0-9]{64})$` |
| SHA256 | lowercase `^[a-f0-9]{64}$` |
| SecretRef | closed object with `namespace_ref`, `secret_name`, `key`, `consumer_id`, each ID |
| ProjectScope | closed `{ "kind": "project", "tenant_id": ID, "application_project_id": ID }` |
| DeploymentScope | closed `{ "kind": "deployment", "deployment_id": ID, "environment_id": ID }` |
| ReviewScope | exactly one of ProjectScope or DeploymentScope |
| ConfigPath | string 1..512 matching the existing `allowed_config_paths` pattern |

ConfigPath uses the existing pattern unchanged:
`^(?!/)(?!.*(?:^|/)\.\.?(?:/|$))(?!.*[\\%])[A-Za-z0-9_./-]+$`.

The first provider profiles deliberately narrow provider-owned numeric IDs:
ProviderID is a canonical positive decimal JSON string, no leading zero, numeric
value 1..9007199254740991. Repository IDs, user IDs, GitLab project approval-rule
IDs and request IID/number use ProviderID. Provider response integer IDs must be
actual integers in that range, excluding booleans, and are converted exactly to
that representation. This is a private profile restriction, not a domain-schema
change: the existing repository ID contract remains ID. A provider ID never
means a login, project path, repository name or URL. Changing a display name
cannot rebind it.

Protected policy shape (type notation, not example authorization values):

```text
{
  "format_version": 1,
  "review_policy_id": ID,
  "provider": Provider,
  "repository_binding_id": ID,
  "service_binding_id": ID,
  "repository_id": ProviderID,
  "environment_id": ID,
  "target_branch": ID,
  "review_scope": ReviewScope,
  "rules": [{
    "rule_id": ProviderID | "classic",
    "user_ids": [ProviderID, ...],
    "required_approvals": integer
  }, ...],
  "allow_author_approval": boolean,
  "allow_committer_approval": boolean
}
```

Policy input is at most 64 KiB. Rules number 1..32, rule IDs are unique; each user
list contains 1..1000 unique IDs; at most 1000 distinct users occur across the
whole policy. `required_approvals` is an actual integer, not boolean, from 1 to
that rule's user count. Duplicate IDs are rejected, never deduplicated silently.
For canonical output sort rules by rule_id and user IDs numerically. GitLab
rule_id is the independently configured project approval-rule ID. GitHub has
exactly one rule with rule_id `classic`; its explicit users are installation
policy, not a list inferred from native required-review counts. Its
required_approvals must also be 1..6, inclusive, and no larger than its user
count. Reject a GitHub policy outside those bounds before any provider IO; the
GitHub classic API supports 0..6, but this positive-approval profile excludes 0.

Protected binding inputs are original JSON bytes of exactly the existing
ConfigurationRepositoryBinding and ServiceBinding, each at most 64 KiB, plus an
explicit SecretRef `reader_secret_ref`. Validate against the captured installed
schema. Require all corresponding policy identities to equal the repository
binding; repository.service_binding_id equals service.binding_id and
service.kind equals provider. Require reader_secret_ref to occur exactly once
in service.secret_refs. Reject reader and publisher references with the same
physical key tuple (namespace_ref, secret_name, key), even if consumer_id differs.
consumer_id names an authorized consumer; it does not create separate custody.
Different reference tuples alone cannot prove distinct credential material or
distinct provider IAM authority; those remain qualification obligations. Reject
workload-identity-only service bindings in these initial credential profiles.
Never choose the first secret or fall back to publisher credentials.

The existing secret owner resolves only that exact approved reference. The
reader receives the resolved credential separately as private immutable bytes,
bounded to 16 KiB, containing only bytes 0x21..0x7e; never in JSON, argv, environment, URLs,
logs or artifacts. The reader constructs only the profile's authorization
header. Resolution provenance and actual provider permissions remain separate
qualification obligations, not properties inferred from a SecretRef.

Expected repository binding ID, environment ID, deployment ID and ReviewScope
are independent concrete inputs; all are required. DeploymentScope must match
the expected deployment and environment. ProjectScope must match the independent
tenant/project pair exactly; it does not grant project authority. Compiler
deployment matching remains required for either scope kind.

Direct-Git intent shape:

```text
{
  "format_version": 1,
  "source": "direct_git",
  "provider": Provider,
  "repository_binding_id": ID,
  "service_binding_id": ID,
  "repository_id": ProviderID,
  "environment_id": ID,
  "deployment_id": ID,
  "review_scope": ReviewScope,
  "target_branch": ID,
  "application_directory": ConfigPath,
  "review_request_id": ProviderID,
  "target_base_commit_sha": CommitSHA,
  "review_base_commit_sha": CommitSHA,
  "review_head_commit_sha": CommitSHA,
  "release_manifest_digest": SHA256,
  "configuration_digest": SHA256,
  "review_policy_digest": SHA256
}
```

Canonical intent is at most 16 KiB. application_directory must equal one complete
allowed_config_paths entry and use a canonical relative directory spelling: no
empty path segments, repeated/trailing slash, `.` or `..`; reject rather than
normalize. Within it the existing compiler consumes exactly application.yaml
and release.yaml. Do not infer a directory from a prefix match. Capture complete
regular-file source provenance outside this pure owner; symlinks, submodules or
incomplete tree enumeration cannot later establish verified Git provenance.

The compiler takes original files and raw_manifest with its existing bounds;
its payload/release digests supply the two intent digests. Original input bytes
and compiler/schema digests remain in the private result. No caller-supplied
CompiledConfigurationSource record or digest overrides that execution.
Set candidate_digest to SHA256(canonical_json(intent)); the digest is not a
member of its own input. This is pre-sign intent compilation.

##### Fixed provider profiles

GitLab profile `gitlab-v4-regular-explicit-users-v1` uses the approved API base
ending exactly `/api/v4`. Read only project metadata, one MR, all project
protected branches, all project approval rules, project
`merge_request_approval_setting`, and MR `approval_state`.
The endpoint forms are the official API v4 forms; all path components are
percent-encoded individually. The request IID and repository ID are fixed for
the entire operation. Source project and target project must both equal the
bound repository ID; forks are unsupported in this first profile.

This first mode is project-backed: require MR state=opened and the effective
allow_overrides_to_approver_list_per_merge_request setting=false. Current GitLab
documentation says an open MR in that mode uses project approval rules instead
of its own stored regular/any_approver rules. approval_state returns the rules
that apply; the MR approval_rules list returns only stored rules and can both
omit effective project rules and include inapplicable stored rules. Therefore
do not read that stored-rule endpoint as an authority source or demand equality
with it. Other MR states/modes are unsupported by this initial pre-sign resolver.

The first GitLab protection profile accepts only a literal target-branch
protection. Read the entire protection collection: reject any wildcard-bearing
protection entry, any inherited protection entry, missing inheritance
visibility, multiple exact target entries or absent exact target protection.
This conservative restriction deliberately avoids an invented wildcard matcher
or a claim of complete inherited protection. For the exact target require no
force push, no Code Owner requirement, explicit no-direct-push access, and a
nonempty supported merge-access list. Only standard role access levels are
supported initially; user/group/custom-role/deploy-key access exceptions are
unsupported. Server/version qualification must prove that the project list
exposes all protection relevant to that target; otherwise the profile remains
unqualified and cannot authorize import.

Applicable approval rules are regular, explicit-user, positive-count rules only.
Use applies_to_all_protected_branches/protected_branches to select project rules
for the one exact target. Every applied project rule must have its policy ID,
exact configured user set and exact count. Require each effective
approval_state.rules[].id to match exactly one selected project rule's id and
the independently pinned policy rule_id. Require equality of the resulting
project-rule ID sets and compare rule_type, configured user IDs and count for
each matched pair. Never join by name or list position. Duplicate, unmatched,
ambiguous or missing identities and contradictory rule contents fail closed;
the qualified server profile must expose this direct project-rule identity.
Do not infer or require a source_rule pointer: it may be null in the documented
response. Any reported source_rule is retained as observation metadata, never
used to replace or manufacture the direct identity mapping.
Reject extra applied rules, overridden rules, approval_rules_overwritten,
groups, contains_hidden_groups, any_approver, code_owner and report_approver.
Eligible users may be a subset of configured users; fewer eligible users than
the count fails closed. No eligible user outside the configured set is accepted.

Read all documented project approval settings, retaining each setting's value,
locked and inherited_from. Each setting is closed `{value: boolean,
locked: boolean, inherited_from: null | "group"}`. The supported setting names
are allow_author_approval, allow_committer_approval,
allow_overrides_to_approver_list_per_merge_request, retain_approvals_on_push,
selective_code_owner_removals, require_password_to_approve and
require_reauthentication_to_approve. Both authentication-related settings must
be present for this first profile. Required semantic values are: approver-list
override disabled, retention-on-push disabled, selective Code Owner removal
disabled, and author/committer flags exactly equal
the protected policy. Missing required settings, unknown setting names or
unresolved inheritance are unsupported. Reauthentication settings are retained
and bound, never translated into an approval grant. Do not use the top-level
`/approvals.approved` Boolean as evidence. The settings read requires the
documented Maintainer visibility and applicable paid-tier capabilities; no IAM
expansion or automatic permission repair is allowed.

GitHub profile `github-rest-2026-03-10-classic-explicit-users-v1` uses the explicitly
approved API base, with the exact X-GitHub-Api-Version header `2026-03-10`.
Public API root or an explicit Enterprise `/api/v3` base is supported only when
that API version is qualified there; never discover or substitute another base.
Read repository metadata, one PR, classic target branch protection, all active
rules for the exact target branch, the exact base/head commit comparison and all
PR reviews. Repository metadata supplies the current owner/name route locator;
every identity-bearing response must still match the pinned numeric repository
ID. Source and target repository IDs must both match; forks are unsupported.

Require an empty complete active-rules collection, because this first profile
does not resolve ruleset bypass visibility. Any active rule is unsupported,
including organization rules. Require classic protection with administrator
enforcement, positive required review count exactly equal to the policy count,
within the already validated 1..6 range,
stale-review dismissal, no Code Owner requirement, empty review bypass lists,
and disabled force-push/deletion allowances. Missing visibility is not an empty
list. Native requested reviewers and dismissal-restriction users are never the
policy approver set. Require explicit allow_author_approval=false and
allow_committer_approval=true for this first profile. Other values fail
unsupported; in particular require_last_push_approval is not an equivalent
implementation of excluding every committer. Retain its actual value in the
policy observation without treating it as that substitute.

The explicit GitHub user set is an additional independent policy requirement;
native approval counts cannot invent it. Review collection retains provider
user ID, review ID, state, submitted_at and commit_id; omit review text, names,
email and avatar data. This increment records these observations without
declaring approved evidence. A later approval evaluator must account for
current/dismissed reviews and exact head before emitting approved evidence.

##### Two complete snapshots, not anchor-only consistency

Perform two sequential complete passes A and B under one overall deadline. Each
pass reads an opening repository/request anchor, every applicable policy and
protection/settings endpoint with complete bounded pagination, review state,
then a closing repository/request anchor. Opening and closing anchors must
agree within that pass. A and B must have identical canonical semantic
snapshots, including policy, settings, protection and review-state projections,
not merely the same commit SHAs. Reject drift; do not merge pages/passes or retry
automatically. Any repeated/contradictory page, missing terminal pagination proof,
unrecognized rule or uncertain visibility rejects the observation.

For GitLab semantic snapshots include: numeric repository/source/target/request
identity; target branch; MR state/draft/merge-status fields; author ID;
diff_refs.start_sha, base_sha and head_sha; merged commit when present; all
protection names/IDs/inheritance and push/merge/unprotect/force/code-owner fields;
applicable project rules and directly matched approval_state rules, including
any reported source_rule metadata; users/eligible-user IDs/counts,
groups/hidden/overridden/type flags; every documented approval-setting value and
provenance; approval_rules_overwritten and per-rule approved/approved_by IDs.
Reject checking/approvals_syncing or absent diff refs. Map start_sha to target
base, base_sha to review merge base, and head_sha to review head.

For GitHub snapshots include: repository/source/target/request identity; target
ref; PR state/draft/author/merged fields; base.sha/head.sha and comparison merge
base; the full supported protection projection, including all review settings,
restrictions, administrator enforcement and bypass/force/deletion fields;
complete active-rules result; and all review projections above. Map PR base.sha
to target base and compare.merge_base_commit.sha to review merge base. Never use
merge_commit_sha as a review-head substitute.

Canonical semantic snapshots discard only documented decorative data such as
URLs, display names, avatars and response ordering. They do not discard a known
security-relevant field. Unknown policy/rule types or required-field omissions
are unsupported. Provider identity sets are unique and sorted; contradictory
duplicates fail. Capture start/end times and input/response digests separately;
timestamps are not part of equality, but review submitted_at is semantic data.

Two equal passes establish only a stable observed window. They cannot prove an
atomic provider snapshot, absence of an intervening ABA change, or future
authority. Later import must recheck original current authority, protected head,
policy and ancestry before its existing CAS. No database lock spans provider IO.

Fixed read limits: per_page=100; at most ten pages/1000 records per collection,
128 total requests across both passes, response 1 MiB, aggregate response bytes
8 MiB. Bound bytes before parsing, including chunked/error bodies; refuse
compressed bodies in the initial profile. Overall deadline is the lesser of
explicit binding.max_operation_seconds and 60 seconds, including both passes,
DNS/connect/read/parse. Reject invalid/non-safe-integer operation budgets.
Use one awaited asynchronous operation, no background reader, automatic retry,
redirect, proxy environment, credential discovery or cached-observation fallback.
TLS verification stays enabled. Require explicit immutable CA PEM bytes bounded
to 1 MiB and an independent expected CA SHA256 from protected deployment inputs.
Verify that digest before IO; reject malformed material or private-key blocks.
Construct a private TLS-client SSLContext using only the supplied trust material,
with hostname verification and CERT_REQUIRED. Do not accept a caller-created
mutable SSLContext or transport callback. Never load ambient CA environment
variables, a default trust store or an insecure fallback. Record only
tls_ca_sha256 in the private observation's input identity; omit CA bytes and
credential bytes or hashes. Different trust material requires a new observation.
TLS authentication alone does not establish review or import authority. Reject credentials, query or fragment in the
configured endpoint; never accept an endpoint from a provider response. Unknown
TLS/credential profile inputs fail closed. Pagination targets must preserve exact approved
origin/base/route and change only the bounded pagination parameters.

##### Digests, outputs and integration

Resolve the policy only from a valid protected policy plus a successful stable
observation. Canonical resolved-policy shape is closed:

```text
{
  "format_version": 1,
  "provider_profile": one of the two profile strings above,
  "policy": the canonical protected policy,
  "repository_binding_sha256": SHA256(canonical_json(repository binding)),
  "service_binding_sha256": SHA256(canonical_json(service binding)),
  "effective_policy": provider policy/protection/settings projection above
}
```

effective_policy excludes current request anchors, eligible-user activity and
approvals/reviews; retain those in the observation. Configured users, rules,
protection and settings remain included. Thus approval activity changes
observation_digest, not review_policy_digest; policy/protection drift changes
both. Hash canonical resolved-policy bytes into review_policy_digest. Capture
the reader SecretRef and its provenance in the private observation, not secret
values. No secret, credential byte hash or authorization header is retained.

Return frozen repr-suppressed result records containing canonical policy/intent/
observation bytes and digests, original source/schema/input digests, observation
times and provider profile, always qualified_for_runtime=false. Plain result
construction grants no authority. Errors are static content-free codes such as
invalid_policy, scope_mismatch, unsupported_provider_policy, incomplete_read,
observation_changed, deadline_exceeded and input_limit_exceeded.

The eventual ConfigurationReviewEvidence retains candidate_digest,
review_policy_digest and the private evidence artifact. Its commit_sha is the
verified final protected merge commit, distinct from review head/merge-base.
Approved evidence requires a later qualified observer to verify approvals and
exact compiled configuration equivalence at that commit. Existing signature
verification authenticates original signed inputs independently. Neither this
resolver nor source compilation sets admission booleans, creates a publication
receipt, advances desired generation or activates configuration.

##### Files and acceptance

Implementation files: src/ai_support/configuration_review.py and
src/ai_support/configuration_review_reader.py. Keep policy/intent semantics in
the first and provider transport/projection in the second. No public schema or
runtime-root change is needed for these private library contracts. Add focused
tests/unit/test_configuration_review.py,
tests/unit/test_configuration_review_reader.py and
tests/integration/test_configuration_review_reader.py, plus
docs/development/configuration-review.md. Root owns canonical/shared docs.

Tests must prove both supported profiles; every identity/scope/digest mismatch;
duplicate/zero/unsafe counts; no invented IDs/defaults; complete two-pass equality;
settings/protection drift with unchanged heads; hidden/extra/inherited/wildcard
policy refusals; GitHub active-rules/bypass invisibility, committer restriction
and pre-IO rejection of counts 0/7, plus valid endpoints 1/6; GitLab project-backed
approval_state success with null source_rule and with absent/stale stored MR
rules, plus duplicate/unmatched project IDs or unequal users/counts; same physical
secret key with a different consumer_id rejected before IO without asserting
that distinct references establish distinct credentials; pagination
duplicate/truncation/foreign links;
chunked oversize/error/timeout/redirect/TLS failure; no secret-bearing outputs;
and exact compiler composition. A private installed-wheel consumer exercises
original two-file input -> policy/observation validation -> intent outside the
checkout and proves no approval/admission claim. Local TLS fixtures test actual
HTTP behavior but do not qualify a provider offering, server version or token.

Actual GitLab version/tier, GitHub API/server version and complete credential
visibility remain explicit deployment qualification gates. Unknown or failed
qualification blocks import; no automatic IAM change is part of this work.
No provider calls or qualification resources were used to prepare this design.

Official documentation retrieved 2026-12-04 through Tavily; no provider account
or internal endpoint was queried:

- [GitLab approval rules/state](https://docs.gitlab.com/api/merge_request_approvals/#approval-rules-for-a-merge-request): effective project-backed rules for open MRs with editing prevented; stored MR rules differ from effective approval_state.
- [GitLab approval settings](https://docs.gitlab.com/api/merge_request_approval_settings/): Maintainer read prerequisite and value/locked/inherited_from provenance.
- [GitLab protected branches](https://docs.gitlab.com/api/protected_branches/): literal/wildcard and inherited protection representation.
- [GitLab MR anchors](https://docs.gitlab.com/api/merge_requests/): base/start/head meanings and asynchronous diff/status fields.
- [GitHub branch protection](https://docs.github.com/en/rest/branches/branch-protection): native count/settings and Administration read permission.
- [GitHub active rules](https://docs.github.com/en/rest/repos/rules): active repository/organization rules and hidden bypass-actor visibility.
- [GitHub reviews](https://docs.github.com/en/rest/pulls/reviews): paginated review identity/state/commit and Pull requests read permission.
- [GitHub PRs](https://docs.github.com/en/rest/pulls/pulls) and [comparison](https://docs.github.com/en/rest/commits/commits): separate target/head/merge-base identities.

#### Initial merged GitHub content and approval observation

This private producer extends the existing Git reader and source compiler. It
observes current approvals of exact source content present at the current
protected tip. It does not establish historical protection or policy continuity,
an atomic provider snapshot, retained artifact durability, import authorization
or runtime eligibility. The complete configuration-import feature remains open.

The initial approved-content profile is GitHub REST 2026-03-10, classic explicit
users, same-repository requests and the exact two-parent relation below. Both existing
open-request policy profiles remain supported without changed semantics.
GitLab approved-content production is not qualified: its documented approval
responses do not bind each approval to a source SHA, approval reset may use
patch equivalence, and the existing effective project-rule interpretation is
documented for open requests. Reject that new operation before network IO with
unsupported_approval_provenance; do not substitute timestamps, one diff version,
an approved boolean or a fabricated approval record. This is an explicitly partial
implementation step, not removal of GitLab from V1 scope.

##### Existing owners and inputs

Add configuration_review_evidence.py for the merged observation. Reuse
configuration_review's protected-input/policy checks and canonical intent
construction, configuration_review_reader's fixed transport and TLS owner, and
configuration_source's exact two-file compiler. Factor the existing canonical
policy/intent constructors only where needed to keep one identity calculation;
do not synthesize a fake open-request observation. Preserve old public/private
function results and old evidence identities. No new dependency, endpoint,
database table, registry, background work, user-supplied transport or schema is
needed.

The awaited entry point receives the same original protected policy,
repository/service/reader bindings, independent expected scope, resolved
credential and CA bytes/digest as the existing reader, plus request ID,
independently allowed application directory and original raw release manifest.
An optional prior desired commit SHA is a comparison input only, never authority
to change desired state. Do not accept caller-constructed verified records,
approved booleans, precomputed source hashes or caller-supplied file contents as
the network evidence. Installation remains responsible for protected input and
credential provenance. No secret bytes, credential hashes, authorization headers
or private source contents appear in errors, reprs or ordinary logs.

##### Exact commit, tree and content checks

Resolve repository identity through the existing immutable repository-ID GET.
Pin the derived route for the whole operation and reject identity/path changes
between passes. Read the PR, current branch ref, complete current protection and
active rules. Require the expected repository on both PR sides, exact target
branch, merged=true, state=closed, draft=false and a valid merged_at timestamp.
Let H be the PR source-head SHA and M its final merge_commit_sha. Require the
current exact target ref to be M. Read M as a Git commit object; require its SHA
and exactly two distinct parents, with second parent H. Its first parent B is
the target-base identity. Reject every other shape. This observable relation
does not identify a historical merge strategy or prove that a queue was unused.

Compare B...H and require the reported base_commit to be B; retain the returned
merge-base R as the review-base identity. If a prior desired SHA D was supplied,
compare D...M and require reported base_commit and merge_base_commit to be D,
and status identical or ahead. Bind the comparison head to the exact immutable
full-SHA request route plus independently read commit/ref anchors; the response
has no documented head_commit field. Reject divergent, behind,
unavailable or inconsistent ancestry. Do not infer ancestry from a truncated
commit/file list or permit an arbitrary newer protected tip.

Read Git commit objects at H and M, then their nonrecursive trees. Traverse each
component of the independently allowed application directory through exact
unique tree entries. Every traversed directory must be an ordinary tree;
require complete, untruncated responses with unique names and exact object IDs.
The final directory must contain exactly application.yaml and release.yaml as
ordinary nonexecutable 100644 blobs. Reject symlinks, submodules, extra entries,
missing entries, duplicate names, malformed object kinds/modes and incomplete
trees. Unrelated entries in ancestor directories are allowed and never followed.

Fetch each blob by full immutable SHA using the fixed Git blobs endpoint and
Accept: application/vnd.github.raw+json. Retrieve original bytes without text
normalization, transcoding or base64-content substitution. Independently
recompute the Git object ID from blob framing and bytes using SHA-1; this initial
provider profile accepts only lowercase 40-hex Git object IDs and rejects
unqualified 64-hex identities. Also retain SHA-256 byte digests. Reject invalid
object-ID widths or mismatches. Apply
the existing 1 MiB application and 16 KiB release bounds before accumulation.

Require exact original source-byte equality between H and M, and independently
compile both through the existing source compiler with the supplied raw release
manifest and expected scope. Require identical canonical payload bytes and
release identity. The existing compiler still rejects unsupported encoding and
grammar. Signed release/configuration authentication and complete dependency
closure remain separate; the supplied manifest is not authenticated by these
Git observations.

##### Approval and policy checks

Reuse the complete classic-policy projection and independently configured users
and positive count. Active rules must be empty and bypass visibility complete,
as before. Additionally reject require_last_push_approval=true for this approved
observer: these bounded PR/review/commit endpoints do not establish the identity
of the latest pusher, and a Git author or committer is not a substitute. Preserve
the existing allow_author_approval=false and allow_committer_approval=true
profile rather than claiming an all-committers exclusion.

Read the complete bounded review collection, retaining unique review IDs and
each row's user ID, state, submitted time and commit_id. Multiple reviews from
one user remain available for chronological folding. Approvals count only for
configured distinct
user IDs other than the PR author, with APPROVED at exact H and submitted no
later than merged_at. Interpret substantive state per reviewer in chronological
submitted order: APPROVED or CHANGES_REQUESTED replaces earlier substantive
state; DISMISSED invalidates that reviewer's preceding substantive approval,
without resurrecting an older APPROVED row. Only COMMENTED leaves substantive
state unchanged. Reject ambiguous same-user
timestamp ordering, invalid times, unresolved latest CHANGES_REQUESTED, pending
reviews by configured users, post-merge substantive reviews or incomplete state.
Never count an older approval behind a newer substantive decision. Require the
configured count from the resulting eligible exact-H approvals. Preserve all
current policy and review identities in the observation, not just a native count.

##### Consistency, bounds and output

Perform two complete sequential semantic passes, each with opening and closing
PR/ref anchors. Current protection, rules, review identities/states, PR fields,
commit/tree/blob identities, byte digests, compiler identities and optional
ancestry must agree within and across the passes. Do not cache a mutable
observation or retry automatically. Hash every received response separately;
different decorative response bytes may coexist with equal semantic projection.
These checks establish a stable observed window, not absence of intervening ABA
changes or future authority. A later importer must call its trusted observation
owner afresh before its own generation CAS; no database lock spans this IO.

Reuse one overall asynchronous deadline of min(binding.max_operation_seconds,
60 seconds), 128 total requests, 8 MiB aggregate raw responses, 1 MiB per response,
and ten pages/1000 reviews. Budget every raw and JSON request across both passes.
Apply narrower per-file limits before bytes are appended. Bound directory depth
to 16 components and each tree to 1000 entries; reject larger inputs without
partial evidence. Preserve strict JSON, explicit CA-only TLS, no ambient proxy,
no redirects, no credential discovery and no compressed-body policy. Add raw
body handling within the existing transport owner so JSON/raw paths share byte,
deadline, request, origin and response-header checks.

Return a frozen repr-suppressed private result with canonical evidence bytes and
SHA-256, canonical intent bytes/candidate_digest, policy digest, original
input/schema/manifest digests, H/M/B/R, tree/blob/source digests, counted approval
identities, observed times and explicit profile identity. Derive the intent using
the existing canonical constructor with actual B/R/H and compiled source, never
an invented open-request record. Preserve qualified_for_runtime=false.
Result construction by itself grants nothing. Do not mint evidence_artifact_id
or a durable ConfigurationReviewEvidence: the future protected artifact owner
must first retain these exact bytes and independently bind its real artifact
identity. No application publication receipt, desired generation, active head,
Run, provider mutation or deployment change is produced.

##### Files, checks and continuation

Own the new configuration_review_evidence.py and narrow existing
configuration_review.py/configuration_review_reader.py changes. Add dedicated
unit and loopback-HTTPS integration tests and one development guide. Root owns
README, changelog and canonical delivery notes. Test both correct current GitHub
observation and rejection before IO for unsupported approved provenance. Preserve
all existing two-provider open-policy tests and original source/intent identities.

Focused cases cover every scope, parent, ref, source, tree and object-ID mismatch;
wrong/executable/link/submodule modes; exact byte and compiled equality; complete
pagination; state chronology and withdrawn/stale/foreign/author approvals;
last-pusher policy rejection; optional ancestry; changed protection with stable
heads; non-atomic observations; byte/depth/request/deadline boundaries; and
content-free errors. Actual owned HTTPS fixtures exercise raw bytes, wrong TLS,
redirects, compression, truncated/oversized streams and slow responses. Use a
private installed-wheel consumer to prove the entry point works outside the
source checkout. Local evidence does not qualify a real GitHub offering, reader
permissions, policy visibility, historical provider state or GitLab approval
provenance. No external provider mutation is part of this increment.

Official evidence retrieved 2026-12-04:

- [GitHub PR merge identity](https://docs.github.com/en/rest/pulls/pulls#get-a-pull-request), [reviews](https://docs.github.com/en/rest/pulls/reviews), [Git commits](https://docs.github.com/en/rest/git/commits) and [comparison](https://docs.github.com/en/rest/commits/commits#compare-two-commits).
- [GitHub trees](https://docs.github.com/en/rest/git/trees), [raw blobs](https://docs.github.com/en/rest/git/blobs#get-a-blob), [API versions](https://docs.github.com/en/rest/about-the-rest-api/api-versions) and [last-push approval](https://docs.github.com/en/rest/branches/branch-protection).
- [GitLab approvals](https://docs.gitlab.com/api/merge_request_approvals/) and [approval reset semantics](https://docs.gitlab.com/user/project/merge_requests/approvals/settings/): no documented per-approval SHA binding in the selected responses.
- [GitLab repository objects](https://docs.gitlab.com/api/repositories/) and [repository-file conversion](https://docs.gitlab.com/api/repository_files/): raw immutable blob bytes must not be replaced by potentially transcoded JSON content.

#### Private configuration provenance boundary — 2026-12-03

Authenticate exact canonical bytes of the existing DesiredConfigurationRevision
and its separately supplied ConfigurationPayload. The payload is the canonical
DeploymentProfile with exactly spec.configuration_digest and
spec.release_manifest_digest absent. Derive that private validator from a detached
canonical schema copy, removing both properties and required entries; preserve
all remaining constraints and reject either excluded property. Do not inject
placeholder digests or duplicate the full profile schema.

Add one independent ConfigurationTrustPolicy scoped to an exact repository binding
and environment, reusing the trusted-key entry shape without reusing public-release
trust. Match expected repository/environment to the revision, policy and exactly
one payload configuration-repository binding. Reject duplicate binding IDs. Require
an independent expected deployment identity matching payload metadata.name; never
infer deployment identity from an environment ID. The signer name is an untrusted
selector attributed through an approved identity/SPKI pair, not a signed field.
Reject one key mapped to multiple identities; allow explicit rotation keys for
one identity. The payload hash must equal the signed configuration digest.

One verify_configuration_revision library entry point owns bounded strict parsing,
canonical-byte equality, schema/scope checks and the existing pinned protected-key
verification primitive. Bound revision/key bytes to 16 KiB and payload/bundle/policy
to 1 MiB, retaining JSON depth/node limits. Snapshot mutable policy inputs before
validation; no path retrieval, credential access or network discovery is added.
Return immutable private revision/payload bytes with observed source/schema,
policy, key, bundle and verifier digests and qualified_for_runtime=false. Suppress
private bytes from representations and use static errors without supplied content.

This establishes signed configuration content and policy-attributed key identity.
Commit, review-evidence identity and proposed generation remain signed claims;
current protected head, review approval, ancestry, desired-generation CAS, complete
compilation, deployment authority and runtime readiness remain with their existing
owners. The desired record contains no release digest, so this slice proves no
signed release/configuration pairing. Later assembly must invoke both verifiers on
original inputs itself before inserting their two verified digests; caller-created
Verified objects grant no authority.

The existing artifact and admission owners are retained. A new selection manifest,
configuration service, database or loader would duplicate existing responsibilities.
Runtime-derived payload validation avoids restructuring public schemas/generators.
The fixed stack and deterministic behavior are unchanged. Existing pinned Cosign
3.1.6 protected-key verification supports exact local blob bytes; see its
[verification source](https://github.com/sigstore/cosign/blob/v3.1.6/cmd/cosign/cli/verify/verify_blob.go).
Require real pinned signature success with network denied, tampered content/key/
bundle rejection, wrong trusted/expected scope and deployment rejection, ambiguous
key attribution rejection, canonicalization/bounds/derived-schema negatives and
unchanged release/admission regressions. The bounded implementation below does not establish current-state or runtime
qualification.

#### Verified configuration assembly — 2026-12-04

Add verify_and_assemble_configuration to configuration_artifacts. Accept original
private revision/payload/trust/key/bundle and expected repository/environment/
deployment identities, original release manifest/signature/trust/key/bundle,
explicit packaging/deployment catalog bytes and the pinned local Cosign executable.
Accept neither supplied schemas nor preconstructed verified records. This local
composition adds no service, loader, route, storage, network discovery or
application-to-deployment import.

Bound bytes before parsing; detach concrete mutable policies and signature metadata
before validation. Retain 16 KiB revision/key/signature metadata, 1 MiB payload/
bundles/policies/manifest/catalogs and 2 MiB installed-schema limits with existing
strict JSON depth/node bounds. Capture the installed configuration schema once
for private and complete-profile validation. Factor the private verifier internally
so the public facade and assembly retain one implementation. Invoke the release
inventory verifier on original inputs with captured schema bytes. Its separate
installed manifest-shape validation remains unchanged; do not claim one schema-file
read across all verifiers.

Require equality of captured, private and authenticated release-inventory schema
hashes. Insert exactly spec.configuration_digest from the verified private payload
hash and spec.release_manifest_digest from the verified manifest hash. Validate the
complete DeploymentProfile and share resource/budget semantics through one pure
helper factored from agent_configuration_profiles. Existing compiler and authoring
callers retain full-schema validation. Deployment-specific database, namespace and
origin checks remain with the deployment compiler.

Canonicalize and bound assembled output to 1 MiB. Return a frozen slotted private
VerifiedConfigurationAssembly containing profile_bytes, profile_sha256,
schema_sha256, configuration: VerifiedConfigurationRevision,
release: VerifiedReleaseInventory and qualified_for_runtime=false. Suppress private
bytes from representations. The profile hash identifies assembled bytes; the
configuration payload hash still identifies private signed content. Neither input
signature nor assembly proves signed release/configuration pairing, current Git
head, review approval, desired-generation CAS, complete compilation or activation.

Reuse two production modules and existing verifiers instead of a parallel compiler
or storage owner. Verify independent real signatures under OS network denial,
valid signatures with mismatched schema identities, wrong scope/key/content and
malformed/oversized input rejection, unchanged inputs, exactly two inserted fields,
independent canonical hashes, full-schema and shared semantic failures, output
bounds and immutable unqualified observations. Exercise native composition from an
sdist-built wheel outside the checkout with exact module/schema origins; retain
private, release, inventory, compiler and authoring regressions. The bounded assembly implementation and local verification are recorded below.

#### Local chart archive implementation boundary

Compose the existing authenticated payload verifier with a bounded read-only
chart inspector. Reuse archive safety primitives through a small shared reader
without coupling this path to credential scanning. Preserve the existing
scanner's checks and regression cases. Use the repository-selected PyYAML safe
parser with preconstruction event/depth/byte bounds, duplicate-key and alias
rejection; do not implement a YAML subset or change global constructors.

Bind exact archive bytes, safe chart root and metadata name/version to the signed
artifact. Apply first-party v2/appVersion rules without imposing first-party
conventions on upstream charts. Return immutable metadata and file-presence
observations. Dependencies, values-schema semantics, template fixtures, rendering,
secret classification, evidence authenticity and runtime qualification remain
separate, as specified by the [archive boundary](contracts/behavior/packaging-configuration-and-deployment.md#local-chart-archive-inspection-boundary).

Verify real signed composition and independent tampered/malformed/path/link/
trailing-data/expansion-limit cases. Preserve opaque earlier payload fixtures as
byte-proof tests, and retain the original archive-boundary regressions unchanged.
No extraction, Helm execution, network access, new public route or lifecycle
engine is introduced.

#### Registered lifecycle identity prerequisite

Implement the private deployment-control identity boundary inside the existing
application package. Keep desired/active configuration and activation receipts
in application_db, owned by deployment_id plus environment_id; project drafts,
reviews and publication records retain tenant/project ownership. Correct the
data-model inventory that conflates these scopes. A deployment is not a synthetic
tenant, and an alternate repository does not create a parallel active head.

The platform operator owns lifecycle certificate registration through a dedicated
local command using the existing application DomainDatabaseBinding migration
login. Validate the connected role/database and assume only its declared owner
role inside the transaction, following the migration owner. This credential is
privileged bootstrap authority and never enters the runtime API or lifecycle
client. The runtime uses its application credential with SELECT-only access to
registration and operator-receipt records; it cannot self-register, revoke,
rotate or acquire deployment ownership. No public identity-management route,
new identity service, tenant-administrator fallback or cluster-superuser runtime
connection is introduced.

Register the exact client-certificate DER SHA-256 with deployment/environment,
the lifecycle-jobs service role, immutable workload-instance identity, explicit
registration identity/revision, certificate validity bounds, bounded registration
expiry and revocation state. Registration admits only a non-CA client-auth leaf;
the private listener independently verifies its chain against the explicitly
configured approved trust bundle. Registration does not issue certificates or
establish Kubernetes Job/Lease ownership. The operator supplies approved server
and client credentials through existing protected bootstrap/custody paths.
Do not generate production CA material or infer trust from ambient certificate
stores. Rotation registers a distinct certificate; revoked identities cannot be
silently resurrected or reassigned to another instance/scope.
The certificate fingerprint has one immutable binding across this application
registry, including revoked records; the same certificate cannot authorize a
second scope, role or instance. Derive certificate validity from the parsed leaf,
never caller-supplied timestamps. Require an explicit finite registration expiry
no later than the certificate expiry and 24 hours after registration admission.

Operator commands use an explicit nonsecret command identity, canonical request
digest and expected revision. Persist an immutable bounded metadata receipt with
the registry change in one transaction, including the authenticated migration
role and original transition. Exact replay is safe; changed intent under the
same identity, stale revision and attempted identity reassignment fail closed.
Keep certificate/private-key values and database credentials out of these rows,
receipts and logs. Read credentials only from protected runtime files, never
command-line values or documentation examples.
Define one closed, bounded input shape per register/revoke command. Reject unknown
fields, duplicate keys, malformed identities, non-scalar text, unsafe revisions
and invalid times. Exact replay describes the original recorded transition,
never renewed current authority.

Both operator changes and runtime admissions acquire the same deployment/environment
transaction advisory guard before fresh registration reads. Use database time
after lock waits and recheck certificate/registration validity before commit.
Use fresh clock_timestamp(), not transaction-start now(): a two-second lock
timeout, five-second statement/idle timeout and ten-second transaction timeout
plus a monotonic owner deadline bound local work. Qualify these controls on the
selected PostgreSQL version; unsupported timeout behavior fails closed. The transaction owner performs the
last validity check after local work and immediately before commit; no additional
work or network wait follows that check inside the transaction.
The admission owner controls the transaction lifetime and rejects mismatched
service role, configured scope, revoked registration or unavailable authority.
No network calls occur while this guard is held. A caller-created context object
or successful TLS handshake alone never authorizes a configuration mutation.

The locked Uvicorn 0.54.0 H11 implementation does not expose peer certificates in
ASGI scope. Use a small private protocol subclass with its existing parser:
after TLS handshake, obtain the actual peer DER from the transport SSL object,
then attach immutable per-connection evidence through a per-instance application
wrapper to each request scope. Never mutate shared loaded application state.
Raw DER is transient parsing input, never ASGI scope, receipt or log content.
Carry only minimal fingerprint/validity evidence with a safe representation and
private transport provenance; fabricated ordinary scope/context data must fail
admission. Do not enable Uvicorn TRACE ASGI-message logging on this listener.
Explicitly require client certificates and the selected CA bundle; disable proxy
headers, WebSockets, alternate protocol selection and plaintext fallback. Reject
missing transport evidence and ignore all client-supplied identity headers.
Check current registration on every operation, including keep-alive requests.
Do not claim the complete standard ASGI TLS extension is implemented. Qualify
this private adapter against the exact locked server version before upgrades.
See the [Uvicorn protocol source](https://github.com/Kludex/uvicorn/blob/0.54.0/uvicorn/protocols/http/h11_impl.py),
[configuration source](https://github.com/Kludex/uvicorn/blob/0.54.0/uvicorn/config.py)
and [Python SSL contract](https://docs.python.org/3.12/library/ssl.html).

This increment owns registry persistence, operator commands, transport evidence
and the registered-lifecycle transaction boundary. Keep the public application
mounting unchanged. Do not mount successful configuration activation or receipt
handlers, add a probe API, grant deployment-lock authority or synthesize active
configuration. Desired import, current Git/review observation and activation
remain dependent work. A fixture-only ASGI consumer may exercise this same
boundary over actual TLS and PostgreSQL; it is explicitly component proof, not
an implemented activation workflow or production issuer qualification.

The later configuration owner must compose registration checks with a server-owned
database fence in the same transaction. The fence is scoped to deployment/environment,
binds exact instance, monotonically increasing ownership/recovery generation,
lock identity, expiry and observed Kubernetes Lease identity, and cannot be
created by an ordinary runtime caller. Lease observation and SQL are not atomic:
database invalidation is the serialized database-write cutoff, while observed
Lease loss stops dispatch. Replacement still requires reconciliation and proven
old-writer quiescence; unknown external effects block it. Neither Lease expiry
nor this identity increment establishes those missing ownership transitions.

Verify with the real restricted PostgreSQL roles and actual local TLS: absent,
untrusted, expired and wrong-purpose certificates; registered versus unknown
leaf; forged headers and missing scope evidence; simultaneous identities;
keep-alive revocation; distinct rotation; wrong deployment/environment/service;
expiry during guard waits and before commit; operator replay/conflict/rollback;
duplicate-certificate cross-scope rebinding; captured-log credential/DER exclusion;
concurrent same-certificate registration and revoke-versus-admission ordering;
runtime denial of registry writes and owner-role escalation; and absence of
public/internal activation mounting. Preserve existing migrations and use the
next application migration. No dependency, public DTO, generated SDK or browser
runtime-root change is needed for this prerequisite.

#### Initial release-bound MCP declaration checks

Extend the existing verify_configuration_references facade and pure reference
checker; retain both original signature chains, one captured canonical schema,
registry carrier/digest validation and all model-wire checks. Use one canonical
path, with no new registry, public verification override or compatibility wrapper.

Check IntegrationProfile records whose transport is stdio or streamable_http.
Return REST/SMTP profile IDs explicitly as unchecked by this MCP increment.
Reject duplicate integration profile and service binding IDs, MCP server IDs,
authentication profile IDs and tool IDs, including unselected records. Preserve
unique tool names within each server namespace while allowing the same name in
distinct namespaces. Extract the existing tool compiler's tiny prevalidated
identity predicate and call it from both consumers after their schema validation;
do not load another schema during authenticated reference checking.

For each checked integration, resolve binding_id to exactly one ServiceBinding
and mcp_server_id to exactly one RegistryBundle MCPServerDefinition. Require equal
transport and protocol_revision and require the integration auth_profile in the
server's auth_profiles. Service-binding existence proves neither purpose nor
current destination authority; do not invent a service-kind mapping.

Resolve authentication_profile_id exactly. Require equal auth_profile, target.kind
mcp, target.definition_id equal to the selected server ID, and the selected binding
ID in allowed_destination_binding_ids. Apply these checks to anonymous profiles
too. Retain the schema's anonymous-mode null identity and credential-free rules;
never resolve credentials or treat a matching profile as a grant.

Resolve every selected tool_definition_id exactly. This initial MCP subset requires
kind mcp and server_id equal to the selected server. Reject mixed native/domain
selections as unsupported rather than silently dropping them; their trusted-route
consumer remains separate. Require duplicate-free allowed_read_tools containing
exactly the names of the selected passive_read tools. Active/effect tools never
enter that passive allowlist, and their presence establishes no effects authority.

Resolve the selected server configuration schema and selected tool input/output
schema artifact IDs to manifest schema blobs with matching declared digests.
Resolve selected model_metadata_artifact_id and managed_stdio executable_artifact_id
by exact manifest artifact ID and declared digest, recording the manifest kind and
digest_kind without inventing a content-format or executable-transport policy.
Neither selected model-metadata nor managed-executable reference may equal the
actual RegistryBundle carrier artifact_id: reject these full-byte self-hash cycles,
as already required for selected model-wire execution policies. Resolve by artifact
ID rather than catalog ID, name, version or arbitrary matching digest. Fetch or
execute nothing; an OCI manifest digest is not proof of its payload contents.

Return sorted immutable checked integration/server/tool/authentication/binding and
artifact observations, plus explicitly unchecked REST/SMTP profile IDs. Generalize
the private checker/result names directly without retaining aliases. Keep private
representations, content-free errors, a scope naming only model-wire and MCP
declarations, and qualified_for_runtime=false.

Do not recompute tool_schema_digest without a defined aggregate serialization, or
equate source_allowlist with allowed_resource_ids or scope_ceiling. Referenced
payload contents, service purpose, current bindings/credentials, identity and
connection generations, revocations, routes, action/policy admission, hosted
qualification, publisher/installer immutability and full configuration closure
remain outside this increment. It cannot satisfy import dependency_closure_verified
or authorize activation.

Preserve existing model-wire, assembly and tool-compiler cases. Add hosted and
managed_stdio positive declarations; anonymous and authenticated target/mode/
destination checks; selected and unselected duplicate identity failures; exact
passive-name sets; same local name in distinct server namespaces; wrong server,
transport/protocol and unsupported mixed tool selections; schema artifact kind/
blob/digest mismatches; metadata/executable exact-ID/digest substitutions and
carrier self-reference negatives for each. Report REST/SMTP IDs as unchecked.
Compile actual YAML and independently sign the original configuration and release
bytes for native positive and re-signed malformed-graph tests. Preserve both
signature failures and the single captured-schema proof. Local declaration checks
are separate from installed, provider or deployed qualification.

#### Initial artifact-access declaration checks

Extend the existing authenticated configuration-reference facade and its pure
checker directly. Preserve independent verification of the original private
configuration and release signature chains, the single captured canonical schema,
registry carrier checks and all model-wire/MCP observations. No new registry,
wrapper, dependency, API, storage owner or verification override is needed.

Check optional DeploymentProfile.spec.artifact_access. Its absence retains direct
upstream/public-location behavior and produces no mirror observations. Reject
repeated mirrors[].artifact_id and pull_credentials[].id, including unused
credential definitions; whole-object schema uniqueness is insufficient for
identity uniqueness. Resolve every mirror by exact authenticated release-manifest
artifact_id, never by catalog ID, digest, name or replacement repository. Preserve
the original signed digest, kind and digest-kind observation. A mirror changes
location only and supplies neither artifact contents nor trust qualification.

Resolve an explicitly selected pull_credential_id to exactly one declared pull
credential. Its absence selects no credential; never infer a default. Preserve
the existing closed SecretRef fields namespace_ref, secret_name, key and
consumer_id as reference metadata only. Schema validation applies to unused
credential definitions too. Return sorted immutable mirror observations binding
artifact identity and original digest/kind/digest-kind to the selected credential
ID and the digest of canonical SecretRef metadata, with null selections when no
credential is declared. Do not return raw reference metadata or replacement
repositories; the complete authenticated profile digest already binds those
inputs. Keep private representations and content-free errors.

Read no secret, fetch no artifact and contact no repository. Do not infer
repository format, credential purpose, namespace authority or runtime consumer
qualification absent from the contract. Retain explicitly unchecked REST/SMTP
profile IDs, qualified_for_runtime=false and a scope naming only model-wire,
MCP and artifact-access declarations. This increment does not establish current
bindings, publisher/installer credential protection, complete configuration
closure, dependency_closure_verified or import/activation authority. Installer
host acquisition credentials and Kubernetes image-pull Secrets remain separate
owners; an authenticated reference declaration does not conflate them.

Preserve all existing model-wire, MCP, assembly and independent-signature cases.
Add positives for absent access settings, credential-free mirrors, exact selected
credentials and deterministic immutable observations. Add negatives for duplicate
identities with distinct bodies, unknown artifact/pull IDs, catalog-ID or digest
substitution, and malformed selected or unused references. Compile actual YAML
and independently sign original configuration and release bytes for native
positive and re-signed malformed-join cases. Preserve both signature-failure
paths and the single-schema-capture proof. These are local declaration checks;
installed, provider, deployed and complete-closure qualification remain separate.

#### Test-First Success Criteria

- TDD-026: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Ticket-intake internal contract — 2026-12-04

The [internal ticket-intake interfaces](contracts/behavior/asa-aep-api-boundary.md#internal-ticket-intake-interfaces)
freeze the protected CaseWorkflowRegistration and CaseSourceBinding shapes,
existing journal integration, independent start/generation/authority deadlines,
and source-present/source-absent audience checks. C-10 publishes current approved
registrations only after release/build and runtime qualification; parsed settings
and immutable configuration verification grant no activation authority. C-13
atomically admits ticket state and one start intent without a Run or agent;
C-14/C-16 deliver and validate the registered workflow. Reuse existing identity,
policy, command and outbox owners, preserving approval constraints. The declarations and initial
Case create/detail/receipt routes, current-authority consumers and migration 27
are implemented with focused source/unit proof. Actual HTTP/SQL qualification,
qualified publishers, relay and workflow runtime remain separate pending gates.

#### Ticket authority publication boundary — 2026-12-04

The [current ticket authority contract](contracts/behavior/asa-aep-api-boundary.md#current-ticket-authority)
separates C-10's qualified immutable observation/current head from C-13 consumption.
C-10 and recovery invalidate the live head before intake can resume; the protected
startup generation alone is insufficient. Identity/source owners publish current
project-group audiences and source grants through existing authorization fences.
Consumer fixtures may supply declared predecessor records, but cannot establish
real deployment qualification, current source ACLs or recovery coordination.

The first audience publisher is an access-owned callable under the existing
validated migration/owner SQL binding. It captures complete current membership
and effective case.read eligibility under the tenant shared guard, then rechecks
the original pins under the exclusive guard before exact revision CAS. Add no
public endpoint, role, grant or scheduler; the Case HTTP role remains read-only.
Equivalent refresh does not change access epochs. Production invocation and
recovery coordination remain separate from callable/component proof.

Historical projections survive group deletion. Forward migration 29 replaces only
the live-group foreign key with a write-time exact project/group existence guard
under the existing tenant fence, preserving project scope, RLS, revision CAS and
runtime SELECT-only privileges. Ordinary authorized deletion advances its existing
epoch and current Case consumers reject the missing group.

All 28 local PostgreSQL/HTTPS audience criteria pass, including the expected
pre-migration rollback, migration-29 rollback/commit/repeat, ordinary group
deletion with retained projection, and exact correlated audit/outbox/denial
records. All 97 independent cleanup observations pass. Earlier failed trials
remain retained. The corrected deletion oracle observes the access owner's
existing removal denial; it is not a product or CPU-helper repair. Protected
production invocation, C-10 and live recovery synchronization remain unqualified.
The projection itself never restores access.

#### Temporal frontend assembly implementation inputs — 2026-12-04

The [packaging contract](contracts/behavior/packaging-configuration-and-deployment.md#temporal-server-implementation-selection--2026-12-04)
selects the existing C-08 module at deploy/temporal with upstream server v1.32.2,
API v1.63.5 and Go 1.26.11. The first implementation supports only frontend.
Use the upstream mapper/authorizer extensions, exact verified SAN and approved
leaf bindings, a protected immutable startup policy and compiled method rules.
The authorizer rechecks TLS peer identity for each call; caller Claims and headers
cannot confer authority. Protected policy replacement requires an observed server
restart/drain before revocation is complete.

An immutable upstream StaticClient fixes namespace-token enforcement on and stream
authorization on, with dynamic files rejected in this initial mode. Health is
authenticated and scoped to the exact upstream frontend service. Initial streams,
internal-frontend and other service selections deny. Source review confirms these
extension and interceptor paths. The frontend-only assembly is implemented:
245 distinct component test cases pass, with module verification, formatting,
vet, actual Darwin ARM64 compilation and linked-version inspection. The binary
links the exact selected server, API and Go versions. Startup also rejects the
frontend HTTP gateway, debug/development logging and pprof. Prometheus listeners
remain under deployment/network/observability ownership; frontend checks do not
qualify every listener or complete upstream log redaction.

The existing Makefile and portable CI now include this component with exact Go
selection, explicit networked dependency preparation and checks that disable Go
module/toolchain downloads. The later local frontend smoke below verifies a
bounded running-server subset. Internal identities, Linux images and full P-38
qualification remain open. Component and local proof do not bypass C-10,
application authority or worker-build verification.

#### Local Temporal frontend smoke — 2026-12-04

One declared trial on the frozen frontend-only assembly passes actual PostgreSQL
schema setup, frontend startup and the typed local RPC matrix. The running server
reports version 1.32.2 and admits approved certificate health/GetSystemInfo calls.
Anonymous and wrong-CA peers fail TLS; unapproved leaves and incorrect health
service names are denied. The pinned streaming path returns Unknown with the
fixed authorization-denial message, no status details and no data for HealthWatch;
arbitrary Unknown errors cannot satisfy this criterion. Health remains serving
after denials. Earlier failed trials retain their original outcomes.

Independent SQL verifies schema versions 1.19/1.14 and the declared empty-to-startup
record transition, exact membership endpoint and zero workflow executions.
All 17 independent cleanup checks pass, including frontend process/group, exact
PostgreSQL container/volume, private inputs and listener absence. The frontend
and PostgreSQL exit zero; no SIGKILL is observed. The cooperative memory monitor
joins after 15 normal observations. Postflight retains exact source, helpers,
binaries and runtime inputs.

This is local frontend/mTLS/selected-RPC/startup proof. Full P-38 role/namespace,
internal-server, bootstrap and upgrade permission-diff checks remain open, as do
P-43 interrupted installation/resume, P-44 retained-history/Activity/build routing,
and P-46/OBS-02/OBS-08 independent telemetry/correlation/reset/degradation checks.
No history, matching, worker execution, deployed installation or whole slice is
accepted from this trial. These wider obligations do not become new prerequisites
for an already narrower compiler or rendering criterion.

#### Additional local component evidence — 2026-12-04

The [registration denial fence](development/case-registration-fences.md) now
implements privileged one-head invalidation with tenant serialization, exact
scope/revision CAS and immutable history. All 62 unit cases and scoped quality
checks pass. All ten native API/PostgreSQL criteria pass on the corrected frozen
candidate, with 56 independent cleanup checks and unchanged source/runtime. The
first trial remains retained: one pass, a recovery-mismatch status assertion
failure and eight unrun criteria. The correction preserves the existing 404
recovery boundary. No positive publisher or deployment-wide recovery orchestration
is qualified.

Twenty additional Temporal TLS cases pass using the actual upstream provider
over bounded in-memory pipes, covering TLS 1.2/1.3, default/SNI CA separation,
anonymous and wrong-CA refusal, and verified peer state through the real
authorization interceptor. No listener or server is started. The exact shared
check-temporal target also passes formatting, module checks, tests, vet and build.
Workflow lint passes; hosted CI, Linux and full P-38 remain unverified.

#### Bounded deployment ownership reader — 2026-12-04

The [packaging contract](contracts/behavior/packaging-configuration-and-deployment.md#deployment-ownership-observation--2026-12-04)
selects an authenticated Kubernetes observation owner with closed protected pins,
exact Namespace/Lease/Job/Pod identities, monotonic Lease freshness and finite
request/body/time budgets. Installer coordination and lifecycle workload identity
remain distinct. Shared namespaces remain possible. Original component annotations
retain their meaning; exact Pod UID supplies the individual instance join.

This reader returns bounded immutable facts, including distinct declared image
and observed runtime imageID. It supplies no SQL fence, current caller permission,
verified release, activation or recovery grant. The reader is implemented: 70 unit cases and one controlled HTTPS case pass,
including exact listener, thread and private-file cleanup. This proves the local
transport and observation component; live Kubernetes, positive ownership and C-10
publication require their other authoritative predecessors.

#### First-party chart archive convention — 2026-12-04

The packaging contract selects six required regular archive paths for first-party
charts, following the shipped foundation package: Chart.yaml, values.yaml,
values.schema.json, README.md, templates/_helpers.tpl and templates/NOTES.txt.
This strengthens structural presence only. Upstream conventions, opaque nested
packages, dependency qualification, schema closure and tested template behavior
retain their separate owners. The implemented presence check runs after complete
archive validation and rejects missing or non-regular required entries. All 103
focused archive cases pass, including actual signed composition under network
denial. Earlier guard and fixture failures remain retained; no template or runtime
qualification follows from file presence.

#### Common integration reference integrity — 2026-12-04

Every integration transport now resolves its explicit service binding and
explicit authentication profile, checks matching authentication mode and requires
the binding in the profile destination allowlist. This includes anonymous,
REST and SMTP declarations. MCP retains its additional server, target, tool and
artifact joins. REST/SMTP IDs remain explicitly unchecked for target, tool,
connection and runtime semantics; no SMTP service-kind mapping is introduced.
The focused corpus passes 222 distinct cases, including 51 actual signed assembly
cases. Thirty-two causal negative failures are retained. This establishes common
reference integrity only, not complete configuration or runtime qualification.

#### Continuing Case-worker identity and qualification — 2026-12-04

Use the existing protected deployment-control registrar and private TLS peer
adapter for a closed asa-case-worker identity. Enrollment proves the approved
certificate-to-instance binding; it grants no Case application or activation.
Preserve one immutable certificate fingerprint binding across every registered
role, the existing 24-hour maximum registration lifetime, revocation checks on
reused TLS connections and the ten-second bounded SQL transaction. The existing
lifecycle-jobs and asa-service roles do not inherit Case-worker operations.

Observe the continuing worker's actual Namespace, Deployment, ReplicaSet and Pod
UID chain, selected running container, service-account name and exact approved
image declaration through authenticated bounded Kubernetes GETs. The installer
I-01 Lease and delegated lifecycle Job remain a distinct publication owner;
successful installation does not require that Lease to remain alive for ordinary
Case work. Runtime imageID remains an observation, not release verification.

The protected I-03/operator delivers an externally approved leaf for a key
generated inside the selected trusted worker Pod. Keep that key in a bounded
Pod-local private mount, outside workspace/history/artifacts, with no shared
Deployment certificate Secret or general Secret API permission. Use a fixed
non-shell enrollment command and current UID checks around CSR retrieval and
public-certificate delivery. A replacement Pod needs a new key and registration.
Restrict Pod creation, exec, attach and debugging to approved platform owners;
this profile trusts the cluster, node and approved workload and is not hardware
attestation. The registrar does not issue certificates or generate production CAs.

The protected operator authenticates first-install enrollment and initial
deployment SQL ownership through the existing application migration identity.
Its protected target/trust/recovery inputs and actual Kubernetes observation
must agree; bootstrap CAS requires exact absence at expected revision zero.
Absence, a self-supplied trust bundle, a typed observation or historical evidence
does not approve an owner. Restored-state absence cannot bypass denial recovery
or old-writer fencing/quiescence. Lifecycle callers subsequently receive only
their fixed bounded operation under that current SQL owner.

Use the existing finite I-09 ConfigurationVerificationGrant for
[worker qualification before Case application](contracts/behavior/asa-aep-api-boundary.md#worker-qualification-before-case-application).
The required C10 artifact covers actual worker identity, polling, configured
routing and exact CaseWorkflow/support-control/namespace/build/registration pins;
it does not require a successful ordinary Case initialization before publication.
The grant cannot select ordinary commands or publish itself. Keep ordinary C10
heads absent on first install, or unchanged during upgrade, until I-10 consumes
independent succeeded/quiescent evidence and the real activation/C10 publisher
completes its current checks. Successful Case application is separately qualified
after activation through its ordinary current-head path. Do not introduce hidden
trial Cases, a qualification-only Case schema or a second grant store to simulate
that application. Historical C10 retention remains historical. Missing positive
ownership, desired/active persistence, grant issuance or independent verification
keeps dependent work unavailable.

Implement the identity/continuing-observation prerequisite first, without Case
DML, a worker database credential, a new broker or a generic runtime. Native
TLS/SQL and controlled Kubernetes proof are distinct from actual Temporal/C10
qualification; the initial component cannot claim the latter.

The continuing-worker observer is now implemented through the existing bounded
HTTP reader, including an explicit expiry bound. All 163 unit cases and two
controlled HTTPS cases pass with independent cleanup and unchanged-source checks.
These tests establish ownership observation and rejection behavior; actual
Kubernetes enrollment, registrar composition and runtime authority remain pending.

#### Fixed Pod-local enrollment — 2026-12-04

Select the [fixed worker enrollment profile](contracts/behavior/asa-aep-api-boundary.md#fixed-worker-enrollment-profile):
one bounded Pod-local prepare/install command and one authenticated v5 WebSocket
exec adapter in the existing backend. The selected future image uses UID/GID
65532 and `/opt/aep/venv/bin/python`; a private 1 MiB memory-backed mount retains
one key/CSR per exact Pod/registration/input/expiry. Private keys never leave the
Pod. Exact retry preserves material, and altered intent fails.

I-03 establishes approved trust; I-07 starts the normal worker in credential_pending
(Running/liveness healthy, readiness false, no polling), observes it, performs
external-issuer enrollment and only then applies existing queue/build admission.
No init-container cycle or shared certificate Secret is introduced. The adapter
reuses protected Kubernetes trust and the locked websockets dependency, refuses
redirects/proxies and requires bounded explicit v5 command success. Cancellation
retains uncertainty; no socket closure or installed certificate grants authority.

Implement and qualify local command and controlled transport first. Actual Pod
custody, worker chart/image, issuer integration, registry composition, queue
qualification and Case application remain separate delivery obligations.

#### Initial pending Case-worker deployment target — 2026-12-04

Select the [pending worker process, image and chart](contracts/behavior/asa-aep-api-boundary.md#initial-pending-case-worker-deployment-target)
as the next continuing-worker prerequisite. One fixed loopback process exposes
liveness while readiness remains credential_pending; enrollment alone cannot
start polling. A separate aep-workers chart consumes explicit immutable image,
resource and identity inputs and preserves the existing foundation boundary.
Omit fsGroup to preserve the local custody owner's exact private directory mode;
keep UID/GID 65532 and the dedicated memory-backed identity mount. The ordinary
wheel and sole root lock supply the image, without the optional agent SDK.
The fixed process, ordinary image recipe and eight-member worker chart are now
integrated. The process passes 44 unit and three actual local cases on a private
source-staged interpreter: liveness, permanent pending readiness, fixed probes,
ignored ambient overrides and finite SIGTERM cleanup. This is not an installed
wheel or Linux image proof. The chart passes 65 worker and 79 unchanged foundation
cases; its ordinary installed-wheel smoke verifies packaged resources and actual
Helm render equivalence. One local Linux/amd64 image build and finite installed
inventory now pass under ARM64 Docker Desktop emulation: the ordinary wheel,
40 exact distributions, UID/GID 65532 and embedded lock are verified. The private
owner failed on its BuildKit cleanup inspection assumption; that original failure
remains retained. Separate authorized cleanup and independent observations confirm
nine exact resource-absence observations and 72 recorded PIDs absent, monitoring joined,
and source/tools unchanged. There was no build or inventory retry. This inventory
does not exercise the running worker or prove native AMD64 execution. Linux/Pod
custody, issuer/I-09 and Case qualification remain separate obligations. No polling, agent execution or Case authority is added.

A later local composition trial repairs the backend image's omitted deployment-peer
metadata and model-credential approvals schema. The ordinary recipe retains
locked, wheel-only dependency installation and excludes the deployment peer from
the build-tool installation. A fresh installed-image trial under emulated
Linux/amd64 verifies 40 exact distributions, seven exact package resources and
installed import origins, then runs the default pending worker as UID/GID 65532
with a read-only root, no external network, no mounts or published ports, removed
capabilities and bounded CPU/memory/PIDs. Live/ready responses and probe statuses,
HTTP/CLI refusals, ten seconds of stable pending readiness and SIGTERM exit zero
within ten seconds pass. Exact container and output-image absence is independently
verified. Prior build and harness failures remain evidence. Native AMD64,
Kubernetes/gVisor custody, credential enrollment, queue/build admission, signing
and Case application remain separate obligations.

#### Protected C10 evidence retention — 2026-12-04

Implement historical evidence retention through the existing protected application
migration/operator identity and transaction bounds. The owner invokes original-byte
configuration/release assembly and the current merged-review reader itself; caller
verification objects or success flags are not authority. Preserve the existing
GitHub approved-content profile and unsupported-provider rejection.

Use one immutable deployment/environment/review-evidence record with bounded
original bytes, public trust, canonical review provenance, normalized
ConfigurationReviewEvidence and the original operator receipt. For this operation,
evidence_artifact_id resolves that C10 record, separately from the tenant/project
Artifact DTO. No synthetic tenant, second journal or current-evidence head is
introduced. Preserve per-input limits and cap retained canonical metadata plus
original-byte columns at 16 MiB. Store no reader credential, database connection
secret or raw exception text.

Authenticate before preliminary replay lookup, then close the transaction before
signature verification or provider reads. Snapshot mutable inputs and hash the
semantic action/version, operation/evidence IDs, scope, original signed bytes,
bundles, public trust, catalogs, review policy/bindings/scope, reader secret
reference, TLS trust digest, review request, application directory and nullable
prior-desired commit. Exclude credential values, local paths, generated observation
timestamps and implementation hashes. Exact replay returns the original receipt
without refreshing review or signature observations.

For new retention, bind signed review_evidence_id to the stored ID and commit_sha
to the observed merge commit, distinct from its reviewed head. Join exact
repository/deployment/environment, configuration payload, release, schema and
policy digests. Derive candidate digest from returned canonical intent and preserve
observed verification time. Reauthenticate in a short committing transaction;
acquire global operation then scoped locks, repeat lookup and insert against
absence with uniqueness constraints. Recheck transaction bounds after waits.
Changed-intent or cross-scope operation reuse and conflicting evidence-ID reuse
fail. The signed desired generation remains a claim and is never reserved here.

Use additive migration 31 after existing migrations 29 and 15, independent of Case
migration 30. Grant no application-runtime access initially, perform no backfill
and expose no API. Retention proves authenticated historical evidence, not current
provider state at commit, full dependency closure, desired/active publication,
positive Case registration or runtime authority. Import must observe current
review again and satisfy its own complete admission and CAS.

Verify both actual signature chains, controlled TLS review observations, restricted
PostgreSQL roles, exact replay after provider change, concurrent same/different
intent, scope/evidence conflicts, merge/head mismatch, secret exclusion, bounded
retention, tamper detection, rollback and no network under SQL locks.
The retention owner and migration are implemented. All 118 component criteria pass:
112 pure checks and six actual signature/controlled-review-reader checks. Independent
source/security review is clean. Migration 31 is registered after 30 in the central
dispatcher. All eleven PostgreSQL criteria pass on the frozen retention candidate
with manual migration 31, including exact replay, conflicts, tamper detection and
rollback. Seven separate storage/upgrade criteria pass on the combined candidate: four
manual Case-storage criteria and three historical upgrade paths. Independent
cleanup and source/runtime identity checks pass. These results do not establish
positive publication or current runtime authority.

#### Native configuration network-denial proof — 2026-12-04

The [configuration provenance test](development/configuration-provenance.md) now
owns the denial mechanism and verifies both the kernel rejection and actual pinned
Cosign in the same child. The prior environment-dependent skip is removed.
On Darwin, all 69 affected cases pass; 61 unchanged configuration cases give
130 current scoped passes. Three cleanup regression failures remain retained.
The fixed child retains the actual verifier handle through failed observation
and cleanup; the parent preserves unresolved custody and continues bounded output
draining until positive quiescence. Cleanup may outlive the operation deadline.

Linux/x86_64 filter structure and failure controls pass, but Linux execution is
unqualified. This is local original-byte verification and test-owner cleanup proof,
not protected review, runtime authority, full login acceptance or a complete slice.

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

The local worker credential command and shared strict contract are implemented.
All 62 focused cases pass, with source/security review and scoped quality checks.
Ten retained causal failures cover final trust-read and certificate-validity races;
the corrected path rechecks both clocks after trust reads. This is Pod-local
command logic only: actual Kubernetes delivery, issuer enrollment, worker
registration, I-09 and ordinary Case application remain unqualified.
The bounded Kubernetes v5 exec transport is integrated with 70 unit passes and
source/security review. Its only dependency change declares the already locked
websockets version directly. The product now omits the unintended empty extensions
header with the explicit None option while compression remains disabled. A fresh
controlled TLS/WSS trial passes all 15 declared cases, including intended channel
refusals, replacement, cancellation and timeout stages. All 20 independent
child/group/listener cleanup checks pass, monitoring joins, and source/runtime
inputs remain exact. Earlier fixture and handshake failures remain retained;
the prior eleven coarse reported passes are not regraded as channel proof.
This qualifies controlled local transport, not actual Kubernetes custody,
approved issuer enrollment, registrar composition, queue/I-09 or Case authority.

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
selection. The evidence binder authenticates declared references and binds exact
report/SBOM bytes to required subjects, kinds and license rules. The compatibility
binder checks the canonical record, current catalog gate closure and exact
qualification references through the same authenticated release chain. Declared
gate results remain observations, not verified qualification. The chart inspector
composes authenticated payload verification, rehashes archive bytes and consumes
bounded complete gzip/TAR and strict YAML metadata. It reports immutable metadata
and file presence without extraction or execution. Dependency closure, rendering,
individual evidence authenticity, signed desired import, full compiler
composition, rendering, installation and release qualification remain pending. Component topology is
retained. See the [release verification boundary](development/release-manifest-verification.md).

The [workload selector](development/deployment-selection.md) now implements
that pure selection boundary. Its installed schemas are exact canonical copies;
there is no application-package dependency or duplicate catalog owner.

The [private provenance verifier](development/configuration-provenance.md) now
authenticates original private revision/payload bytes with independent scoped
trust and the shared protected-key primitive. Its immutable result grants no
desired-import or runtime authority. The assembly entry point now independently
verifies both original trust chains, binds captured configuration-schema identity
and inserts the two verified content digests. It reuses the original resource and
budget semantics through one shared helper; existing callers retain full-schema
validation. No application-to-deployment dependency is introduced.

The [registered lifecycle identity component](development/deployment-identity.md)
now implements the private prerequisite. Application migration 15 owns immutable
certificate registrations and operator command receipts; protected register/revoke
commands require the existing migration identity. The runtime has SELECT only.
The exact Uvicorn adapter derives minimal per-connection evidence from verified
TLS, and registered SQL transactions recheck fresh validity after guard waits and
immediately before commit. Original receipt replay never renews authority.
No public API or activation consumer is mounted by this component, and Job/Lease
ownership and the database activation fence remain separate prerequisites.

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
compiler/manifest/inventory/payload/evidence/compatibility verifiers successfully.
The latest isolated consumer also imports chart inspection and credential
staging/migration, using a Python 3.12 builder and Python 3.13 consumer. The chart
inspector and unchanged boundary/payload regressions pass 213 tests with zero
skips, including native Cosign under OS network denial. PyYAML and its type
stubs are the only added dependencies; existing locked versions are preserved. Twenty-seven evidence-binding tests and forty-four
compatibility tests pass, including actual native Cosign with network access
denied. Those original suites do not authenticate individual evidence issuers,
predecessor manifests or actual gate conclusions. The historical-manifest
extension below separately authenticates selected predecessor bytes; runtime
qualification remains open. See the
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

Workload selection and adjacent checks pass 143 tests with no skips. A fresh
source distribution, wheel and separate installed consumer exercise selection
and both schema resources. Namespace newline regressions failed before exact
matching was added and now pass. Lint, focused typing and independent review pass.
These results do not authenticate release declarations or qualify deployment.

Private provenance passes 87 focused checks, including native signatures, and
640 affected checks on its captured candidate, plus an installed consumer. The latest canonical schema passes 86
checks and the separately enabled OS network-denial canary; pinned native Cosign
succeeds without network access. Assembly additionally passes 156 focused and
384 existing inventory/compiler/authoring/admission cases with zero skips under
OS network denial. Independent real signature, wrong-schema, schema-replacement,
complete-profile, shared semantic and exact one-MiB output-boundary cases pass.
The separate sdist-built wheel consumer verifies independent native signatures,
measured network denial, unchanged inputs, exact module/schema origins and the
two inserted digests without importing the deployment package. Focused lint,
formatting and independent final review pass. These remain local composition
observations, not protected Git review, desired admission or runtime proof.

Lifecycle identity passes 28 focused unit checks and 17 distinct actual local
TLS/restricted-PostgreSQL cases on unchanged production source. The final
candidate strengthens disclosure assertions only; its two affected TLS/CLI cases
pass again. Source, lint, formatting, CLI help and owned-resource cleanup checks
pass, with independent final source/evidence review. The malformed-DSN diagnostic
regression fails before safe translation and passes after it; separate fixture
and command-admission failures are retained at their owners. The synthetic issuer
and fixture-only ASGI consumer prove the local identity boundary, not production
issuer qualification, an activation workflow, Kubernetes Job/Lease ownership,
database fencing or installed-wheel qualification.

The shared distributed-limit checks described in FEAT-038 also apply to this
original-byte assembly path. Correct signatures do not admit contradictory queue
limits. Its focused native signature evidence establishes policy admission only.

The initial [private source compiler](development/configuration-source.md) is
implemented and locally verified. Its 106 parser/schema cases and 77 assembly
cases pass with no failures or skips, preserving all 72 original assembly cases.
The five added assembly cases compile actual YAML and use original independent
signatures with pinned native Cosign. Focused lint, formatting, types, Markdown
lint and independent source/evidence review pass. This source-based increment
does not establish installed-wheel or OS network-denial qualification,
complete-tree provenance, release-bound reference closure, desired import or
activation. Broader FEAT-026 delivery remains unassessed.

The initial [model-wire reference checker](development/configuration-references.md)
is implemented and locally verified through the original-input assembly facade.
All 160 distinct focused cases pass: 77 inherited assembly cases and 83 new cases,
including re-signed malformed graphs and native signature composition. Two
pre-existing type-checking errors were reproduced on the assignment snapshot and
corrected with a local variable rename and dictionary annotation. The final
61-case affected subset passes, including original/new success and both signature
failure paths; it is not additional distinct coverage. Scoped lint, formatting,
types, Markdown lint and independent source/evidence review pass. These results
establish source/local-native declared model-wire references only. Installed
qualification, referenced payloads, full configuration closure, current authority,
desired import and activation remain open. Broader FEAT-026 delivery remains
unassessed.

The MCP declaration extension is integrated into the same authenticated facade.
It retains both original signature chains and one captured schema while checking
exact integration, server, authentication-profile, tool and artifact references.
The existing tool compiler shares its prevalidated identity predicate. All 248
distinct cases pass: 131 unit/compiler, 14 new native and 103 prior assembly cases,
with 165 inherited cases and 83 additions. Retained pre-implementation failures
and the managed-executable field correction pass in the final corpus. Independent
review verifies six files, 44 artifacts and unchanged frozen source, alongside
lint, formatting, types and Markdown. These are source/local-native declarations;
REST/SMTP, artifact payloads, current credential/binding authority, installed
qualification, complete closure, import and activation remain open.

The initial private Git review reader and policy/intent compiler are integrated.
They enforce independent protected scope, physical credential-reference separation,
explicit CA trust, bounded fixed GETs and two complete semantic passes. The pure
intent path compiles original two-file source bytes; neither output grants review
approval, import or runtime authority. All 225 distinct cases pass, comprising
64 policy, 46 reader, nine actual loopback TLS and 106 original source-compiler
cases. Independent review verifies six new files, 73 artifacts, the frozen 1,069
source entries and unchanged original 1,063 inputs. Both provider consumers pass
from an isolated installed wheel outside the source checkout, with exact module
and schema origins. Version 0+unknown records source-copy packaging only; the
selected OS deny-network profile has no independent denial canary in this work.
Lint, formatting, Markdown and exact owned cleanup pass. Actual provider version,
tier, policy visibility and credential scope remain unqualified, as do protected
merge/ancestry, approval evidence, import and activation. Broader FEAT-026 delivery
remains unassessed.

#### Merged-review observer delivery evidence

The six-file GitHub merged-review observer is integrated. Two bounded semantic
passes bind current classic policy, exact merge parents and ancestry, exact-H
eligible approvals, complete ordinary trees and raw original bytes. Repeated
immutable tree/blob identities must describe the same content. It reuses the
canonical intent compiler and transport owner; existing GitLab/GitHub observation,
policy and intent identities remain unchanged. The GitLab approved-content
producer still fails before network access under its unsupported profile.

All 235 distinct cases pass: 218 unit and 17 loopback HTTPS cases. A separate
installed-wheel positive repeat runs outside the source checkout. Independent
review verifies 84 artifacts, exact 1,105 source entries, 129 installed package
payloads and all 18 listener/thread/protected-path cleanup observations. The
immutable-object negative and initial wrapper-exit failure remain retained.

The result is private immutable observation and intent bytes, not a durable
ConfigurationReviewEvidence artifact, qualification, import permission or active
configuration. Real-provider version/tier/visibility and reader scope, protected
retention, full signed reference closure, deployment locking and desired-state
import remain open. Broader FEAT-026 delivery stays unassessed.

The existing authenticated reference checker now implements optional
artifact-access declarations. Exact signed artifact IDs and explicit pull
credential IDs resolve without default selection; duplicate identities, including
unused credentials, reject. Immutable sorted observations preserve original
artifact digest/kind/digest-kind and optional canonical SecretRef metadata digest.
No secret or repository is accessed and runtime qualification remains false.

Independent review accepts the five-file extension with 151 unit and ten actual
pinned-signature cases, zero failures or skips, and retained causal failures.
Original model-wire/MCP tests and signature/schema paths remain preserved. Native
cases compile actual YAML, independently sign both original chains, reject
re-signed malformed joins and both signature failures, and verify one schema
capture. Lint, formatting and typing pass. Installed/deployed qualification,
current credentials, publisher/installer protection and complete closure remain
separate; this increment grants no import or activation authority.

#### Workload identity declaration guard — bounded configuration check

Extend the existing original-byte configuration/reference verification facade to
reject unresolved workload-identity declarations rather than allowing them to pass
without an explicit check. Preserve both independent signature chains, the single
captured schema, original configuration/release digests and immutable observations.
The facade passes the already verified
`assembly.configuration.environment_id` into its private checker; this identity
has matched the independently expected environment, signed revision and trust
policy. Do not derive environment authority from a service or identity declaration.

Require unique workload-identity binding IDs and unique service binding IDs across
the complete declared inventories. Each identity binding must match that verified
environment. Each selected service workload-identity ID must resolve exactly;
reject dangling selectors and any simultaneous SecretRef selection. Keep the
existing closed schema and metadata bounds. These are declaration checks only:
consumer names, purpose strings, issuer URIs and evidence IDs establish no grant.

At the bounded declaration-guard checkpoint, the release/configuration contracts
did not yet identify an authenticated adapter catalog, exact adapter configuration
carrier/schema closure, qualification evidence resolver or consumer-purpose
authority mapping. The selected continuation below resolves the declaration joins;
the guard remains effective until that continuation is implemented and verified. Therefore reject every
nonempty workload-identity inventory, including an unused declaration, as unresolved
adapter authority. An empty inventory with no selectors records only exclusion of
this unsupported boundary. Do not invent registry fields, adapter defaults,
provider lookup, credentials or a new approval store to make a declaration pass.

Use a private validation function returning no authority object. Extend the named
reference-observation scope to include the workload-identity declaration guard;
retain `qualified_for_runtime=false` and the existing rule that observations cannot
satisfy import dependency closure. No new always-empty tuple or public API is
needed. Existing model-wire, MCP and artifact-access checks retain their behavior.

Verify the empty-inventory path and rejection of duplicate bindings/services,
foreign environments, dangling/mixed selectors and nonempty unresolved inventories,
including otherwise schema-valid unselected records. Through the actual facade,
re-sign malformed configuration while retaining authentic release inputs and prove
that both signature chains and one schema snapshot still precede semantic checks.
Preserve input bytes and content-free errors. No provider, token, Secret, network
fetch, current-configuration import or activation is performed. This closes a
bounded fail-closed declaration gap only; positive workload-identity qualification,
SLICE013 and broader W-01 acceptance remain open.

The five-file workload-identity declaration guard is integrated after independent
source/security and 50-artifact evidence review. All 300 distinct reference/assembly
cases pass, including 22 new cases and ten new actual re-signed Cosign facade cases.
Six original-source missing-refusal failures are retained as causal controls.
Lint, formatting, typing and Markdown pass; source and read-only dependency guards
remain exact. Every nonempty unresolved workload-identity inventory now rejects,
while empty exclusion grants no positive identity or import authority. Positive
SLICE013 qualification and complete reference closure remain open.

#### Authenticated workload-identity declaration closure

Replace the unresolved declaration refusal only after materializing the following
four joins through the existing original-byte release/configuration verifier.
This selection implements the generic configuration prerequisite for WI-01;
it does not satisfy actual workload qualification, WI-05 containment, import,
activation or the complete SLICE013 acceptance.

Use RegistryBundle version 3 as the single authenticated registry. Its existing
first-party HTTPS/blob policy carrier and policy-bundle content digest retain
their signature owners. Require `workload_identity_adapters` and
`workload_identity_consumers` arrays, each bounded to 100 records and explicitly
empty when unused. Version 2 is not accepted by this current verifier; immutable
historical evidence remains unchanged. No compatibility default, provider lookup,
new signer, approval store or independent attestation service is introduced.

Each closed WorkloadIdentityAdapterProfile has `profile_id`, `revision`, `digest`,
`consumer_id`, `destination_kind`, `purpose`, `configuration_schema_artifact_id`,
`configuration_schema_digest`, `qualification_evidence_ids` and `release_status`.
IDs use existing bounded identity conventions; revision is positive. The digest
hashes the canonical complete row excluding only `digest`. `release_status` is
`qualified`, `disabled` or `revoked`; only qualified rows can support a declared
binding. This is the release publisher's recorded status, not current runtime
revocation or environment qualification. Profile IDs are unique across all rows.
Evidence IDs are a duplicate-free nonempty array of at most eight artifact IDs.

Each closed WorkloadIdentityConsumer has exactly `consumer_id`,
`destination_kind`, `scope_profile_id`, `capability_profile_id` and `purpose`.
IDs and the (destination_kind, scope_profile_id, capability_profile_id) route
tuples are unique across all rows; destination kind
uses the existing ServiceBinding kind vocabulary. The signed consumer row is the
declaration allowlist: it must match the adapter and each binding's exact consumer
and purpose. Resolve the service's route tuple independently of its selected
identity binding, then require the resolved consumer to equal that binding's
consumer. A site/nebius-iam-v1 route must have purpose=read. Different privilege
purposes require different consumer identities and registered route tuples.
It does not authenticate an executing process or a user's project entitlement.
Actual consumer identity, current project/task permission, lease and revocation
remain mandatory runtime checks at their existing owners.

Every declared WorkloadIdentityBinding, including one unused by a ServiceBinding,
must resolve its exact qualified profile ID, revision and digest; its environment
must equal the independently verified configuration environment. The selected
schema digest must match the adapter. Its evidence-ID set must exactly equal
the adapter's set. Every ServiceBinding selector resolves exactly one binding,
has the adapter's destination kind and has no SecretRefs. Preserve complete
inventory uniqueness, closed schemas and content-free errors. Issuer, subject,
audience and provider project/trust values remain signed configuration
declarations; string equality is not current issuer or scope authority.

Resolve each binding's configuration artifact by exact signed manifest ID as a
first-party HTTPS/blob policy artifact and match its configuration digest against
the exact canonical JSON bytes. Resolve the adapter's exact schema artifact ID
as a first-party HTTPS/blob schema artifact and match both schema digest
declarations against its exact canonical bytes. The configuration root is an
object. Neither role can select the registry carrier or an evidence artifact.
Reuse within the same role is allowed when all consuming digest constraints agree;
cross-role reuse rejects. Locations are never fetched.

Use a closed finite subset of JSON Schema Draft 2020-12 for adapter configuration
validation. Allow a single explicit type per schema node; finite closed objects
with properties, required and additionalProperties=false; homogeneous arrays with
items and maxItems; strings with maxLength; number/integer bounds; boolean/null;
and scalar enum/const constraints. Require object roots, at most 16 nested schema
levels, at most 100 properties per object, at most 1,000 elements per array and
at most 4,096 characters per string. Enums contain at most 64 scalar values and
enum/const strings contain at most 512 characters. Permit root-only standard $schema and inert
title/description annotations. Reject every other keyword, including references,
IDs/anchors, regexes, formats, combinators, conditional schemas and dynamic
evaluation. Validate the schema against the pinned dialect before applying it.
Before applying each schema, account for its actual paired schema/configuration
walk under one aggregate budget shared by every binding in the operation. Charge
node/property/required-item visits and the bounded scalar comparison work,
including string lengths and every enum candidate. Refuse before evaluation
exceeds 2,000,000 work units. Check cancellation at each bounded walk step and
between schema applications. No per-binding budget reset or unbounded native
validation call may evade the aggregate limit.
This finite profile avoids external retrieval and combinatorial/regex work;
unsupported schemas fail rather than silently treating keywords as annotations.
The release publisher owns review of schemas as nonsecret adapter metadata.
No heuristic can prove an arbitrary string contains no credential; the verifier
never logs, returns in repr or persists configuration payload values.

Qualification evidence IDs resolve exact first-party HTTPS/blob policy artifacts.
Each contains a canonical closed WorkloadIdentityAdapterQualification record:
schema_version=1, kind=workload-identity-adapter-qualification, the exact
QualifiedProfileReference, configuration_schema_digest, consumer_id,
destination_kind, purpose, scope=adapter_contract and result=passed. The original
release signature authenticates each complete payload digest. Compare every
scope field with the selected adapter and consumer; changing a payload, revision,
digest or scope fails. These records authenticate the publisher's release-time
adapter-contract statements only. They do not prove the tests ran, a deployed
configuration is qualified, the provider currently grants access or a credential
generation is current. Original ArtifactEvidence URLs and opaque strings are not
substituted for these typed payloads. Current qualification and generation/denial
owners must independently admit actual use.

The existing facade gains one required concrete
`workload_identity_artifact_bytes_by_id` dictionary, explicitly empty for no
bindings. Snapshot it before authentication with at most 120 artifacts, 1 MiB per
artifact and 16 MiB total; require actual str keys and bytes values. Consume
exactly the required configuration/schema/evidence artifact IDs, with no missing
or additional payloads. Reject duplicate JSON members, noncanonical bytes,
nonfinite numbers, malformed Unicode, depth above 32 and more than 100,000 total
parsed nodes. This collection is bounded separately from the existing selected
model collection. Check cancellation before and after bounded semantic work.
Both original signature chains and one schema capture remain prerequisites.

Return private frozen declaration observations binding original profile,
manifest, registry and captured-schema digests, each adapter/consumer selection,
each service selection and each exact artifact byte digest. Representations hide
content. Keep qualified_for_runtime=false and do not let these records satisfy
dependency_closure_verified, current qualification, import or activation. The
empty case proves only exclusion. There is no provider call, credential read,
token request, process launch or resource mutation in this validator.

Verify genuine positive declaration closure plus tampered originals, both failed
signature chains, one-schema capture, duplicate/unselected inventory identities,
foreign environments, wrong kind/purpose/consumer, profile state/revision/digest,
mixed or dangling selectors, missing/extra/cross-role payloads, changed evidence
scope, a read service selecting a provisioning identity, invalid configuration,
unsafe/unbounded schemas and aggregate worst-case evaluation exhaustion. Native signature tests
use actual independently signed originals, and remain controlled declaration
proof rather than provider or workload qualification. Preserve existing model,
MCP, artifact-access, human-catalog and budget behavior and their proof boundaries.

Technical basis: JSON Schema Draft 2020-12 treats unknown keywords as annotations,
and python-jsonschema does not assert formats by default. The explicit closed
subset therefore rejects unsupported semantics before validation. Official
references: [JSON Schema core](https://json-schema.org/draft/2020-12/json-schema-core)
and [python-jsonschema validation](https://python-jsonschema.readthedocs.io/en/stable/validate/).

The implementation materializes RegistryBundle v3, exact authenticated declaration
and payload joins, independent service-route resolution and the finite validation
budget. All 51 new controls pass, including seven real independently signed
original-input cases. Re-signed wrong-scope evidence and invalid configuration
reject after authentication; changed bytes and both failed signature chains reject.
One and two individually valid bindings pass the shared budget; a third exhausts
it without a per-binding reset. The initial duplicate-coordinate fixture failure
was repaired in the fixture; product inventory checks remain unchanged.

The application facade and installation preview require explicit identity
artifact collections. The existing fixed anonymous-model publication/loader
profile explicitly supplies an empty collection and retains its narrower scope.
These are source and local cryptographic declaration checks. Executing consumer
identity, current qualification/revocation, provider grants, WI-05 containment,
import, activation and complete SLICE013 acceptance remain unverified; broader
FEAT-026 delivery stays unassessed.

#### Selected model artifact bytes — authenticated content increment

Extend the existing verify_configuration_references facade with a required
artifact_bytes_by_id input: a concrete dictionary of exact artifact IDs to
immutable bytes. Retain both original signature-verification paths, the single
captured domain schema and existing MCP, artifact-access and workload-identity
declaration checks. Add one private configuration_model_artifacts helper; no
omitted-argument compatibility path, fetcher, route, installation or execution
owner is introduced.

Derive the required request-schema, event-schema and execution-policy artifact IDs
from every selected model wire, then derive its client-tool-manifest ID from the
actual validated policy bytes. Bind every consuming edge to the exact signed
manifest ID, kind, blob digest and actual bytes. Schemas require kind=schema;
execution policies require kind=policy. Equal hashes never substitute for IDs.
The client-tool manifest is a distinct HTTPS/blob policy artifact in the existing
policy:aep-policy catalog family; it cannot be the registry carrier or its
containing execution policy. This explicitly selects its previously unspecified
artifact kind without creating a new release family.

Require every blob to equal canonical_json(strict_json(blob)). Consequently raw
blob SHA-256, signed artifact digest and the existing model-policy canonical
object digest agree. Validate execution-policy content against the captured
ModelExecutionPolicy, including its fixed SDK and provider-denial settings, exact
numeric types and policy/wire runtime-digest equality. Preserve all declared wire
protocol variants; do not call the Responses request-admission helper as though it
were a protocol-neutral policy validator. SDK closure hashes remain declarations
until their own content owners are implemented.

The initial client-tool-manifest content profile is a canonical JSON array of at
most 128 objects with exactly type, name, description, parameters and strict.
Type is function; names are distinct nonempty strings of at most 64 characters,
descriptions are strings of at most 4096 characters, parameters are schema objects
and strict is an actual boolean. An empty array is valid and grants no tools.
This is an explicit new content restriction at this verification boundary, not a
claim that the existing model_policy request consumer already imposes this closed
shape. Leave that consumer's behavior unchanged. Neither these declarations nor
their signatures authorize tool execution.

Bound the supplied collection before copying or parsing: at most 120 distinct
artifacts, each at most 1 MiB, aggregate at most 16 MiB, JSON depth at most 32 and
100,000 parsed nodes across distinct content. Reject custom mappings, byte
subclasses, invalid or oversized IDs, duplicate JSON members, malformed Unicode,
nonfinite numbers and noncanonical spellings. Require exactly the derived ID set,
including nested manifests; reject missing and extra blobs. Read/hash/parse each
ID once, preserve every consuming edge and check all consumers. Compatible
request/event schema sharing and policy/manifest sharing are allowed. Incompatible
role reuse, different expected hashes for one ID and runtime mismatches reject.

Request, event and parameter schemas are canonical JSON objects using the
supported Draft 2020-12 profile. Root schema dialect is absent or exactly
`https://json-schema.org/draft/2020-12/schema`. This URI maps to the distinct wire
literal json-schema-2020-12; do not compare these two spellings as equal strings.
Validate the schema itself and every supported local
reference, including unused branches. Support local JSON-pointer references only;
reject external or dynamic references, anchors, all $id resources (including root) and
recursive schema graphs, including both containment/applicator and reference
edges. A child referencing an ancestor must reject. Walk schema-bearing positions, not
data inside const, enum, examples or defaults. Reference targets must be recognized
schema positions. Use an explicit in-memory referencing registry without a
retrieval callback; no network or filesystem resolution is permitted. Unsupported
schema forms fail explicitly rather than selecting another dialect or resolver.

Return frozen private observations containing exact bounded bytes, hashes and
wire-to-role edges, with no mutable parsed objects or content-bearing repr. Preserve
qualified_for_runtime=false. This is authenticated selected-model content only:
model/service/memory/role joins, SDK/tokenizer/platform/budget/permission content,
provider-wire compatibility, regex execution cost, current review authority,
deployment ownership and complete dependency closure remain outside the claim.
Never set admit_import's dependency_closure_verified from this result.

Update actual facade callers and preserve all existing declaration negatives and
optional MCP behavior. Verify independently re-signed positive model contents,
shared-artifact joins, nested-manifest omission, ID/kind/digest mismatches,
noncanonical JSON, dangling references in unused branches, offline-only refusal,
cycles, unsupported schema positions, resource bounds, immutable inputs and
sanitized failures. Retain pure checks separately from actual Cosign verification.
No desired import, activation, model grant or complete SLICE013 is established.

The implementation uses the locked jsonschema 4.26.0 and referencing 0.37.0 APIs.
[Schema validation](https://python-jsonschema.readthedocs.io/en/stable/validate/)
and [explicit registry behavior](https://python-jsonschema.readthedocs.io/en/stable/referencing/)
distinguish schema checking from reference resolution; the
[referencing API](https://referencing.readthedocs.io/en/stable/api/)
owns immutable in-memory resources.

The five-file selected-model content contribution is integrated after independent
source/security and 166-artifact review. All 197 distinct cases pass: 124 new pure
cases, 13 new actual Cosign cases and 60 inherited cases, including 51 actual
signature checks. Existing declaration assertions remain intact. Retained fixture
failures preceded the intended verification boundary and are not product fixes.
Final lint, formatting, function-body typing and Markdown pass with exact source
and dependency guards. This proves local authenticated selected content, not
installed consumers, provider behavior, complete closure or activation.

#### Human permission catalog content — installed vocabulary binding

Bind the required human_access.permission_catalog_digest to the actual packaged
human-access.json resource and its authenticated release declaration. Preserve the
existing federation policy convention: this digest covers the complete raw file,
including formatting, not canonicalized JSON or a permissions subsection. Human
permissions remain separate from agent role catalogs.

Use a small private configuration_human_permissions owner. Bound each supplied
and captured catalog to 1 MiB of concrete immutable bytes and strictly parse it as
a JSON object. The owning facade captures DATA/human-access.json once from its
fixed packaged location; callers cannot select a path or replace that snapshot.
Require supplied and captured bytes to agree exactly, and require their raw
SHA-256 to equal the authenticated profile's human-access catalog digest.
A schema-valid synthetic digest or semantically identical reformatting is not an
acceptable substitute. Matching packaged bytes is vocabulary identity, not
verification of current database grants or a running server's loaded snapshot.

Select exactly one authenticated ReleaseManifest artifact with that raw digest
and catalog_id policy:aep-policy; require kind=policy, origin=first_party,
transport=https and digest_kind=blob. Retain its actual artifact ID and reject
missing or ambiguous matches. It must be distinct from the authenticated registry
carrier. This is an explicit content-selection rule within the existing release
family, not a new registry, policy store, artifact kind or catalog schema.
Do not alter or replace the installed catalog.

The same authenticating verify_configuration_references facade now requires
raw_permission_catalog bytes, preserves both original signature paths and composes
this private check with its existing assembly/model/reference checks. The pure
helper derives the human digest and artifact selection from the owner's bounded
profile and manifest snapshots. It receives the immutable registry-carrier ID
produced by this same facade invocation's existing reference check, and rejects
selection of that artifact. The public facade accepts neither a caller-supplied
carrier ID nor a preverified helper result. Stage the helper independently, then integrate
and validate its facade wiring serially after the selected-model content change.
Do not claim the helper alone establishes release authentication.

Return frozen private artifact ID, exact bytes, raw digest and captured-resource
digest observations, with content excluded from repr and runtime qualification
fixed false. Add no live role mutation, permission grant, installation authority,
configuration admission, import route or activation. There is no complete
dependency_closure_verified claim.

Verify exact current packaged content, missing/duplicate/wrong-kind declarations,
registry-carrier selection, exact internal forwarding without a caller override,
profile digest mismatch, modified permissions,
reformatted-equivalent JSON, malformed and oversized bytes, snapshot mismatch,
input immutability and sanitized failures. Preserve existing federation digest
behavior. Add independently re-signed positive and negative facade cases when
serial wiring is integrated; pure helper tests remain a separate proof boundary.

The three-file private helper is integrated after independent source/security
and 28-artifact review. All 105 distinct pure cases and scoped quality checks pass.
The tests use exact packaged catalog bytes and synthetic profile/release inputs.
These pure checks remain separate from authenticated composition; the helper
alone grants no authentication or current permission authority.

The five-file facade composition is now integrated after independent source and
121-artifact review. All 111 distinct tests pass: 25 new catalog cases, including
11 actual two-chain signature cases, plus 86 affected regressions. The latter
include 12 preexisting schema-negative cases omitted from the earlier 197-case
model selection; their required arguments are repaired and original assertions
preserved. The earlier 197-case coverage is not expanded retroactively. Ruff,
formatting, function-body typing and Markdown pass; final import-only changes
preserve reviewed behavior. Exact packaged bytes are captured once before both
signature paths and composed with the same authenticated references and model
contents. This establishes local authenticated vocabulary binding, not installed
consumers, current database grants, complete dependency closure or activation.

#### Historical release manifests — one-hop authentication

Extend verify_release_compatibility with required historical_manifest_inputs:
a concrete dictionary keyed by exact SHA-256. Derive the required set only from
the authenticated current upgrade_edges: every from_release_manifest_digest and
compatible_build_manifest_digests member. Require exact set equality; no edges
requires an empty dictionary. Each value has exactly raw_manifest,
detached_signature, public_key_pem and bundle_bytes. No supplied verification
record, per-history trust override, retrieval or recursive traversal is accepted.

Snapshot bounded concrete JSON signature documents and the independently supplied
top-level trust policy before any verification subprocess. Each raw manifest and
bundle is at most 1 MiB, each signature document and public key at most 16 KiB,
the trust policy at most 1 MiB, at most 32 distinct historical manifests and at
most 16 MiB aggregate historical input. Bound JSON depth to 32 and nodes to
100,000 before copying; reject custom containers, malformed values and byte
subclasses. These are explicit initial supported-profile limits.

Authenticate current evidence through the unchanged existing chain. Authenticate
each distinct historical manifest once through verify_release_manifest, using
the same captured independent trust policy and pinned local Cosign executable.
Require original-byte SHA-256 to equal the selected key and preserve the current
supported schema without historical conversion. Explicitly trusted rotation keys
are allowed; signer labels and historical timestamps cannot establish trust.
This proves acceptance under the supplied policy snapshot, not policy currency.

Reject current-manifest self-reference and duplicate edge identities by the pair
from_release_manifest_digest/from_data_version. Shared histories across distinct
edges are valid. Require exact integer versions, from_data_version within the
authenticated predecessor interval, to_data_version within the current interval
and no decreasing edge. Binary-only rollback also requires the predecessor to
support to_data_version. Each declared retained-build manifest must support that
target version. Preserve compatibility subject encoding and existing evidence
reference checks; the list does not prove which builds are actually active.

Return immutable historical verification observations and exact edge bindings.
Set predecessor_manifests_verified only for a nonempty, completely authenticated
required set; an empty set remains explicitly empty and false. Keep evidence
authenticity, compatibility qualification and runtime qualification false. No
deployed-predecessor, migration, rollback, import or activation authority follows.
Keep the owner in release_compatibility.py and update its current callers, focused
tests and guide. Preserve prior negatives; separately prove real signing of both
current and historical original bytes, wrong trust/digest/signature, missing or
extra inputs, sharing, self-reference, interval failures, bounds and mutation.

This reuses the canonical verifier instead of introducing another signature or
history service. A recursive historical graph adds no authority needed by the
current one-hop edge contract and is outside this increment.

The three-file implementation is integrated after independent source/security
and evidence review. The final 117 focused cases pass. A missing early four-field
bound was repaired with two retained failing controls followed by two passes;
the count now precedes key traversal and set allocation. Prior test functions
remain unchanged. The separate original native case verifies actual current and
historical signatures, trusted rotation and wrong trust/digest/signature under
OS network denial. Its original source basis is retained; no fresh native rerun
is claimed. All quality checks pass. This does not qualify evidence issuers,
deployed predecessors, migration, rollback, import or runtime authority.

#### Agent runtime dependency producer — existing package and lock

Use the application distribution's existing pyproject.toml and uv.lock for one
optional agent-runtime extra, pinned to openai-agents==0.24.0. Keep SDK optional
features disabled and preserve every existing direct constraint and locked package
version during the initial resolution. A concrete incompatible transitive result
requires review before changing those versions. Do not create a second lock,
package graph format, dependency manager or service for this proof.

The initial dependency_closure_sha256 meaning is SHA-256 of the complete raw
reviewed uv.lock. That identifies the authoritative lock, including unselected
entries; it does not itself prove the installed closure. Bind the selected
agent-runtime extra, absence of default development groups, Python implementation,
version, ABI and platform to the actual build/consumer evidence. The policy and
wire runtime_digest denotes the selected C-21 image:aep-agent-runner artifact's
OCI manifest digest. Do not use generated RuntimeContent.sha256, which includes
the release-manifest binding and would introduce a content-addressing cycle.
Configuration enforcement of these producer bindings follows producer proof.

Extend the existing installed-wheel smoke owner with explicit --agent-runtime
selection, preserving its ordinary default. Build the application sdist and wheel,
then install the selected locked runtime into a fresh private consumer outside
the source tree. Use exact locked synchronization with no development groups and
no editable application installation. Retain the actual selected wheel archives
and lock hashes; verify installed distribution identity/version, Requires-Dist,
import origins and payload bytes against their wheel METADATA/WHEEL/RECORD.
Handle only documented installer-generated RECORD rows and script relocation;
never exempt arbitrary changed payloads. The exact installed distribution set
must match the selected resolution, including the built application wheel.

Perform imports without model/tool execution, credentials or provider access,
with SDK tracing disabled and network denied for the installed-consumer proof.
Check missing/tampered wheels, missing/incompatible dependencies, unexpected
distributions and modified installed payloads. Reuse existing smoke/qualification
patterns and private outputs, not their historical fixtures as production input.
Keep local-host installation distinct from Linux/amd64 C-21 image qualification.
No coordinator executable, image build, Pod, current grant, SDK capability or
complete dependency_closure_verified claim is introduced by this increment.

The pinned [SDK package definition](https://github.com/openai/openai-agents-python/blob/v0.24.0/pyproject.toml)
owns its dependency constraints. [uv synchronization](https://docs.astral.sh/uv/concepts/projects/sync/)
owns exact installation and extra/group selection; the
[wheel specification](https://packaging.python.org/en/latest/specifications/binary-distribution-format/)
owns archive metadata and installer transformations. Existing shared pins satisfy
the inspected direct SDK constraints. The seven-file implementation now preserves
all 83 existing external lock versions and adds 15 packages. Its 67 focused unit
cases and scoped quality checks pass. Native local installation observations bind
54 distributions and 6,452 files, with OS network denial exercised before imports.
Independent review accepts the completed native wheel/installed-content checks
together with the corrected final membership check over the same retained
snapshot. Those four full-smoke executions remain failed and their diagnostic
and cleanup-evidence limitations remain recorded in private evidence.

A later fifth full smoke exposed bytecode written by the isolated raw-lock probe.
The smoke-owner repair adds explicit Python -B to that probe without relaxing
strict package membership. Seven focused controls and scoped quality checks pass.
One fresh full smoke then exits successfully in 18.80 seconds; a separate post-exit
verifier and independent review confirm 54 distributions, 6,269 payload files,
exact raw-lock source/sdist/wheel/installed bytes, import origins, frozen inputs
and owned process/cache cleanup. All five earlier failures remain failures. This
is source-bound local macOS installation proof; Linux image, runtime authority
and complete configuration closure remain unqualified.

#### Build-derived runtime lock resource

Before a configuration consumer can compare an execution policy with the installed
package's lock, the existing application build must supply that resource. Keep
setuptools.build_meta, setuptools-scm, dependency constraints and the sole root
uv.lock unchanged. Register a small private build_py subclass in pyproject.toml;
its module is outside ai_support package discovery and is not a runtime wheel
module. Include exactly that build hook and the root lock in the source archive.
Do not introduce setup.py, another backend, an editable lock copy or a graph format.

For ordinary wheel builds, capture the root lock as a regular non-symlink file of
at most 1 MiB and copy its exact bytes into
build_lib/ai_support/data/agent-runtime.uv.lock. Reject missing, empty, oversized
or unsafe input before writing the resource. Replace stale build output regardless
of timestamps, declare build inputs and outputs independently of execution, and
respect dry-run. Never write this resource into the source package. Building a
wheel from the sdist must use that archive's original root lock.

The existing smoke owner checks exact source, sdist, wheel and installed resource
bytes and retains their identities. Its fresh installed consumer runs outside the
checkout; the build hook must be absent from the runtime wheel. Preserve existing
package checks and test source refusal, byte parity, stale outputs, source-tree
immutability and tampered archive/resource rejection.

Ordinary editable development remains available, but this generated resource is
an ordinary-wheel contract only. A later configuration consumer captures the fixed
installed resource once and fails resource-missing without searching a checkout
or accepting caller-supplied substitute bytes. Do not add an editable linking path
or rely on a custom hook exception to reject editable construction. Setuptools
84.2.1's [command registration](https://github.com/pypa/setuptools/blob/v84.2.1/setuptools/config/setuptools.schema.json)
and [editable implementation](https://github.com/pypa/setuptools/blob/v84.2.1/setuptools/command/editable_wheel.py)
define those build boundaries. This increment supplies lock bytes only; it does
not authenticate an OCI payload, qualify Linux execution or establish complete
dependency_closure_verified. Consumer enforcement remains a subsequent change.

The six-file producer is integrated after independent source and final evidence
review. All 95 distinct cases pass (28 new and 67 inherited), as do scoped quality
checks. The ordinary sdist-to-wheel-to-installed-consumer smoke exits successfully,
using Python 3.12.16 for the builder and 3.13.14 for the consumer. Executed assertions
verify identical 216,653-byte lock content across source, sdist, wheel and installed
resource, with the build hook absent from the wheel. Full temporary archives were
cleaned by the existing smoke owner; retained source-bound assertions and identities
support this result rather than a later independent archive reinspection. Cleanup
and unchanged source/runtime checks pass. This ordinary-resource proof does not
repeat SDK qualification or replace its four retained failed full-smoke exits.

#### Selected tenant-budget policy content

Extend the existing authenticated configuration-reference facade with required
immutable raw_tenant_budget_policy bytes, bounded to 1 MiB. They encode exactly
one TenantBudgetPolicy object and must equal its canonical JSON bytes. Their
SHA-256 must equal the assembled ProjectExecutionPolicy.tenant_budget_policy_digest.
Require exactly one authenticated release artifact with that digest in the
existing policy:aep-policy family, with policy kind, first-party distribution,
HTTPS location and blob digest kind. Its carrier must differ from the registry
carrier. Do not select by name, infer a default, retrieve bytes or create another
registry, service, lock authority or verification override.

Validate the complete closed contract against the facade's single captured
schema. Factor the existing compiler's semantic checks into one private helper:
the direct compiler retains its canonical validation entry point, while this
facade uses the captured schema without reopening ContractRegistry or accepting
a public schema override. Both paths enforce six complete unique dimensions,
nonnegative integer limits and allocations, sum of domain allocations no greater
than this tenant limit, and execution-resource allocations only in application_db.
The supported profile additionally requires revision to be an exact integer in
1..2^53-1 and every limit/allocation to be an exact integer in 0..2^53-1; booleans
and integral floats are not accepted. These are explicit implementation limits,
not claims that the existing schema alone enforces them.

Bind policy.deployment_id to the independently authenticated
assembly.configuration.deployment_id. Tenant and window fields remain
authenticated content claims: this check establishes neither current allocation
or window authority, global cross-tenant conservation, settled/held reservation
continuity nor publication/import authority. Return detached immutable content
observations with qualified_for_runtime=false and keep private bytes out of
representations. Full configuration dependency closure remains pending.

Preserve the existing model, foundation and human-permission negative cases.
Exercise bounds, canonical bytes, numeric types, conservation, deployment and
digest mismatches, absent/ambiguous/wrong-family carriers, immutable observations
and single-schema capture. Independently sign original configuration and release
bytes for native positive and re-signed invalid-content controls, with wrong
trust and tampering retained and network denied. Component evidence must not be
reported as current budget admission, runtime or deployed qualification.

The seven-file tenant-budget implementation is integrated after independent source
and final evidence review. All 607 distinct cases pass: 404 focused cases and a
203-case native-enabled selection, including 14 new signed budget cases and two
preexisting pure cases previously excluded by a name filter. Some negative cases
stop before cryptography; the selection count is not a count of native operations.
Separately, 205 actual pinned Cosign processes ran under OS network denial, with
615 independent process/group/directory cleanup checks. Exact source, runtime and
single-schema capture checks pass. Current tenant/window allocation, global
conservation, reservation continuity, activation and full closure remain unproven.

#### Authenticated runner and installed-lock declarations

Compose the existing model-content checker with the build-derived ordinary-wheel
lock resource above. The configuration-reference facade captures the fixed
data/agent-runtime.uv.lock resource once before either signature path. Require a
regular non-symlink file, nonempty raw bytes bounded to 1 MiB, and a bounded
descriptor read. Retain the immutable captured bytes privately; do not reopen the
resource per policy, accept a caller override or search the checkout. Its raw
SHA-256 is the complete lock identity, without parsing another dependency graph.
Editable/source operation with no resource fails explicitly. Implementation can
proceed independently, but installed qualification waits for the packaging
producer's accepted artifact.

For every selected ModelExecutionPolicy, require
sdk_policy.dependency_closure_sha256 to equal that captured raw lock hash. When
at least one model execution policy is selected, select exactly one artifact with
catalog_id image:aep-agent-runner across the authenticated release manifest before
comparing any digest. Require first-party image kind, OCI transport, OCI-manifest
digest kind and platforms exactly [linux/amd64], matching C-21's supported profile.
Require each selected policy and model-wire runtime_digest to equal this artifact's
bare 64-hex digest. Do not filter by the expected digest before checking family
uniqueness; that would hide ambiguous runner rows. Empty model selection requires
no runner-image observation, while the ordinary-wheel lock resource remains a
required package property. Do not use RuntimeContent.sha256 or private test output
as an authority input, or add an application dependency on the deployment package.

Retain immutable private observations of the captured lock hash and, when selected,
the runner artifact ID and digest. Preserve both original signature paths, the
single captured domain schema, budget/permission content and all model protocols.
No new public DTO, registry, service or verification token is needed. The result
means authenticated declarations match the installed package's lock resource and
selected release image identity. It does not prove OCI payload equivalence,
installed optional dependencies, Linux behavior, capabilities, current grants or
complete dependency_closure_verified; qualified_for_runtime remains false.

Cover absent, empty, oversized, symlinked or changed resource observations;
single capture; empty selection; duplicate/wrong-kind/wrong-platform runner rows;
and re-signed lock/image mismatches, trust failures and tampering. Unit fixtures
may explicitly supply the fixed resource boundary. Actual installed proof must
consume the accepted ordinary-wheel resource outside the checkout and verify
original independently signed bytes with network denied. Preserve all existing
negative cases and distinguish this identity check from platform qualification.

The eight-file declaration consumer is integrated after independent source and
final evidence review. It passes 205 distinct unit cases, 13 separate harness
controls and nine actual installed cases. The ordinary wheel's 143 product files,
151 installed RECORD hashes and existing dependency payloads match their declared
inputs. Both original signature paths execute with network denied; all fourteen
actual Cosign processes have independent process/group/directory absence checks.
Historical resource-helper bytes remain bound to those completed trials.
This proves authenticated declaration binding to the installed lock and selected
release identity; OCI payload equivalence, Linux behavior, optional SDK closure,
current authority and runtime qualification remain unproven.

#### Installed foundation component harness

Add an explicit installed-foundation action to the existing
`python tools/foundation-validation/check.py` driver. Preserve its existing
backend, web, deployment and all actions. This bounded C2 prerequisite exercises
already implemented provisioning, migrations, pool/object-policy construction and
API handlers from real built artifacts. It does not implement or qualify absent
Kubernetes phase handlers, charts, operator/API/telemetry deployment, complete
installation, activation, SDK execution or the whole W-01-C2 acceptance.

Capture the existing scoped candidate once, then build both application and
deployment wheels before allocating services. Use the selected locked build tools
and retain exact wheel hashes and product payload inventories. Create a private
consumer outside the source snapshots and checkout; populate dependencies from
the application lock with the project excluded, then install both exact wheels
without dependency resolution or index lookup. Verify deployment wheel requirements
against actual installed versions and markers; refuse conflicts or missing
requirements rather than relaxing either lock. Identify test tooling separately
from product distributions. Use private UV/PIP/build caches and no editable product.

Copy only selected original tests, fixtures, pytest configuration and required
contract/fixture data into a separate test tree. Copy neither product src tree.
Run the original foundation and domain-storage oracles with their case identities
and assertions preserved; reject skips. In this explicit installed mode, fixture
imports must reject source-path fallback and verify both product package origins
and exact wheel payload/resource membership before allocation and after execution.
The API subprocess uses the same consumer interpreter with Python isolated mode
and independently verifies installed origins before serving. Missing bindings fail
before resource allocation. Preserve ordinary source-test semantics outside this
mode; these are distinct supported validation paths, not compatibility aliases.

The existing product owners provision roles/grants, apply migrations, construct
pool configuration and S3 policies, and perform actual API admission. Existing
independent SQL, pool, storage and protocol assertions remain the postconditions.
Keep identity/fixture setup separate; never pre-create a product-owned role,
schema, policy or receipt to satisfy a criterion. Require preprepared pinned
fixture images; this action neither pulls nor builds service images. Retain the
existing database, protocol and domain-service cleanup owners, use cooperative
cancellation while services exist, and independently verify exact resource absence.
Keep task-specific monitoring/evidence paths outside repository code; add no
agent-home dependency, scheduler, generic phase framework or alternate installer.

Change only the foundation driver, foundation fixture import/subprocess setup,
domain-storage oracle import setup, focused harness controls and its existing
development guide. Preserve product modules, locks, schemas, other fixtures and
all original oracle assertions. Cover missing/tampered wheels, extra/substituted
product payloads, editable/source leakage, wrong child origins, fail-before-allocation
and cleanup after failure. Bind the observed original case multiset and runtime
versions to this installed trial; earlier source-mode results remain separate.

The current [uv command contract](https://docs.astral.sh/uv/reference/cli/) and
installed 0.13.12 help support frozen dependency setup with no-install-project and
explicit offline/no-dependency wheel installation. The repository pins pytest
9.2.0; its [import behavior](https://docs.pytest.org/en/stable/explanation/pythonpath.html)
requires explicit control of fixture/test paths and product origins. A test directory
on sys.path is not proof of a product source import, and a successful import alone
is not installed-payload identity proof.

The five-file installed harness is integrated after independent source and final
trial review. All 50 original local cases pass without skips on the frozen
candidate, including both wheel builds, installed preflight/postflight and 30
API-child origin checks. Independent review verifies 57 evidence bindings and
recorded container, network, volume, process and fixture cleanup. The missing
UI contract input was causally reproduced and repaired without changing product
code or the original oracle assertions. Earlier failures remain retained.
Source temporary directory removal has owner-unwind evidence only; four inherited
mypy findings remain disclosed. The combined lead passes 86 focused harness and
driver tests, while its subsequent ASA/AEP contract changes are outside this
frozen native proof. Whole C-02, Kubernetes and activation remain unqualified.

#### Static namespace quota compilation prerequisite

FEAT-004 defines the required five explicit namespace allocations and the pure
foundation compiler's `namespace_resource_quotas` output. Use the existing
DeploymentProfile, packaged schema and profile-only CLI. The finite rendered
objects remain unqualified declarations until the owning installation phase
applies and independently verifies them. This component adds no chart, phase
runner, coordination ledger or deployment authority; broader C-02 acceptance
remains separate from the installed component-harness evidence above.

#### Offline static foundation chart — C-02 component boundary

Historical predecessor specification and evidence: the standalone foundation
chart/writer and specialized terminal methods have been retired. This subsection
does not describe a current installation path. The combined product amendment
below owns current chart/release semantics; generic custody and coordination
primitives remain separately available. Previous tests do not qualify the successor.

The namespace quota compiler is followed by the implemented
`chart:aep-foundation` package data under
`deployment/src/aep_deployment/data/charts/aep-foundation/`. Use a normal Helm
chart with a closed values schema, empty default values, three resource templates
and no chart dependencies, hooks or CRDs. Check in an explicit development SemVer
in `Chart.yaml`; neither that version nor the Python package version establishes
release trust. Existing ReleaseManifest verification and plan `artifact_bindings`
remain the owners of the selected chart artifact ID and exact digest.

The selected bootstrap-owned successor renders exactly four static Namespaces,
five ResourceQuotas and five `networking.k8s.io/v1` NetworkPolicies. Exclude only
the Namespace named by `namespace_bindings.control`: its installer ownership is
defined below. Keep its quota and policy in the foundation chart. Each policy selects all Pods in its
namespace, names both Ingress and Egress policy types, and supplies empty ingress
and egress arrays. Reuse the compiler's exact five quotas and namespace bindings;
there is no second allocation calculator or resource default. Use fixed quota
name `aep-foundation-quota` and policy name `aep-foundation-default-deny`.
Do not add workloads, service accounts, RBAC, allow policies, dynamic project
namespaces, Secrets, PodSecurity labels or exemptions.

A private `foundation_chart.py` adapter beside the current foundation compiler
consumes the validated DeploymentProfile, deployment ID and one explicit existing
plan-instance record. Require the deployment ID to equal profile `metadata.name`,
owner ID to equal `metadata.owner`, cluster to equal `spec.cluster_binding`, unit
to be `foundation`, mode to be `install`, site binding to be null, and release
namespace to equal `namespace_bindings.control`. Instance ID and release name are
explicit valid inputs; invent no naming convention or implicit release.
Return detached closed values and their canonical digest, with an explicit
unqualified boundary. Templates require Helm's release name and namespace to
match the supplied coordinates. Labels and annotations express declared identity,
never independently observed ownership or permission to adopt existing objects.

Set fixed `helm.sh/resource-policy: keep` on all fourteen chart objects, matching the
existing foundation `uninstall: retain` contract. Supply no deletion/adoption
switch, cluster `lookup`, take-ownership or force replacement. Retained objects
can become orphaned from Helm release management; their presence does not
establish automatic reinstall/adoption authority.
[Helm retention semantics](https://helm.sh/docs/howto/charts_tips_and_tricks/#tell-helm-not-to-uninstall-a-resource)
define that limitation. An existing control namespace or retained resource still
requires the future installer's observed-ownership procedure before mutation.

Extend the existing `normalize_owned_resources` boundary narrowly: a foundation
instance may own core `v1` ResourceQuota and `networking.k8s.io/v1` NetworkPolicy
objects in the same profile's five validated static namespaces. Preserve the
control release namespace, exact group/version/kind checks, namespace safety,
cluster-owner grants for Namespace resources, single ownership and current
observed-identity checks. All other units and kinds retain their existing scope
rules. Feed actual parsed Helm output into this existing owner; do not manufacture
five releases or add another ownership registry, installation handler or ledger.

Explicitly package chart files in both deployment sdist and wheel. Validate the
installed package's chart and a Helm-packaged archive with the exact observed
Helm toolchain. Cover closed/missing/extra values, release-coordinate mismatch,
namespace collision/reserved-prefix refusal, deterministic fourteen-object output,
control-Namespace exclusion, exact compiler quota equality, retention annotations,
no extra kinds/permissions,
cross-namespace normalization and foreign/dynamic namespace rejection. Preserve
all prior plan-boundary cases. Source/installed/archive parity and offline
rendering are component proof only; Helm template does not perform server-side
API validation. [Helm template](https://helm.sh/docs/helm/helm_template/)

Actual installation, upgrade, retention behavior, CNI traffic denial, quota
admission, PodSecurity and complete C-02 qualification remain open. A later
controlled cluster trial needs declared product transitions and independent
postconditions, along with the existing installation lock/fence and ledger owner.
No Kubernetes or remote mutation belongs to this offline increment.

The eighteen-file chart component is integrated after independent source,
security and evidence review. All 143 focused cases pass: 28 exercise actual
offline Helm and 115 cover pure behavior. Formatting, lint, types and Markdown
checks pass. The ordinary sdist-to-wheel smoke succeeds once with a fresh
installed consumer and preserves the existing profile and runtime CLI checks.
Twelve declared package resources match source, sdist, wheel and installation.
The installed chart and a Helm-packaged archive each render the expected fifteen
objects, and their actual output passes the existing ownership normalizer.
Helm normalizes Chart.yaml metadata, so that archive member is compared
semantically; the other eight chart members retain exact bytes.

Executed assertions, source identity and logs support the installed proof;
temporary archives and the consumer environment are removed by the smoke owner.
Independent review confirms exact source and runtime inputs before and after,
artifact bindings and complete cleanup. Earlier schema, diagnostic and cleanup
failures remain separate evidence. These checks establish the offline component
boundary above, without cluster, release-authentication or runtime-authority
qualification. The complete feature delivery remains unassessed.

#### Foundation bootstrap ownership — selected successor

Historical predecessor specification and evidence: the standalone foundation
chart/writer and specialized terminal methods have been retired. This subsection
does not describe a current installation path. The combined product amendment
below owns current chart/release semantics; generic custody and coordination
primitives remain separately available. Previous tests do not qualify the successor.

The preceding fifteen-object evidence remains historical. For the first actual
foundation-apply profile, select `namespace_bindings.control` as the approved
deployment-control coordination namespace. No sixth namespace or new profile
binding is introduced. The installer owns that Namespace and its coordination
Lease/nonsecret receipt objects; the chart owns the other four Namespaces and
all five quotas and default-deny policies. The Helm release namespace remains
control. Preserve all five compiler allocations and the separate worker chart.

Before ordinary component mutation, bootstrap only this exact control Namespace
under protected target/deployment ownership, refusing a foreign object; acquire
the existing deployment lock contract before applying foundation resources.
An existing name, expired Lease, supplied success flag or receipt is not adoption,
recovery or writer-quiescence proof. Use current UID/resourceVersion conditional
operations, bounded attempts and independent authoritative postconditions.
Receipts remain nonsecret hints; unresolved earlier writers hold dependent work.
Do not add force adoption, automatic destructive rollback or a second scheduler.

Update the existing ownership normalizer to reject a foundation-owned control
Namespace, including an explicit cluster-owner grant for it. Keep foundation
quotas/policies in control valid, preserve other namespace/operator/site rules,
and grant no new general cluster authority. Bootstrap ownership is the existing
installer boundary, outside ordinary chart-resource normalization; it is not a
fabricated plan instance or an additional application lifecycle unit.

Implement one fourteen-object path with no legacy rendering switch. Requalify
source/installed/chart-archive output and ownership refusal while retaining the
old fifteen-object result. This selected successor is not implemented by the
older proof. The later fixed coordination/foundation handler and supplied-cluster
component harness must still exercise product-owned transitions. Full release
validation remains intact; a component fixture inventory cannot impersonate an
incomplete production manifest. Whole W-01-C2 also needs its declared operator,
credential, database, migration, API/admission and telemetry composition. It does
not inherit later full Temporal role, family activation or workflow obligations.

The fourteen-object chart/normalizer successor is now integrated. Three causal
controls fail against the predecessor and pass after the seven-file change; all
149 focused cases pass (58 ownership-boundary, 79 chart and 12 original ownership
cases). The ordinary source-to-sdist-to-wheel-to-fresh-consumer smoke verifies
20 packaged resources and actual fourteen-object Helm rendering. The eight-member
worker chart, pure compilers, dependency locks and quota/policy templates remain
unchanged. This local source/installed/render proof grants no cluster bootstrap,
Lease/receipt persistence, quota/CNI enforcement or complete C2 qualification.

#### Fixed private coordination and foundation component — selected increment

Historical predecessor specification and evidence: the standalone foundation
chart/writer and specialized terminal methods have been retired. This subsection
does not describe a current installation path. The combined product amendment
below owns current chart/release semantics; generic custody and coordination
primitives remain separately available. Previous tests do not qualify the successor.

Implement the next fixed component in application-side `deployment_control`;
keep compilation and chart ownership in the independent `aep_deployment` wheel.
The installer toolchain can contain both wheels; do not add an application
package dependency to the deployment wheel. This increment exposes no production
install dispatch, public API, generic phase engine or new deployment-plan unit.
The development-slice harness exercises the actual component under its declared
protected operator/target authority, not a runtime test flag or release bypass.

Compose original protected inputs through `verify_configuration_references`,
`verify_release_compatibility` and `verify_release_archives`, preserving each
owner's complete input/closure checks. Bind their exact release/configuration
identities to the existing foundation instance and `FoundationChartValues`.
`VerifiedConfigurationReferences`, `BoundReleaseCompatibility` and archive or
ownership observations remain facts with `qualified_for_runtime=False`; they
are not release approval or mutation capabilities. Complete production release
qualification and approved target composition remain prerequisites for a later
production dispatcher. No supplied success flag or partial manifest fills them.

Use existing `KubernetesRuntime` with explicit trusted origin, CA and protected
token references. Its namespace must equal the authenticated profile's control
binding; match deployment, owner, cluster and environment to the corresponding
profile/configuration identities. Bind the protected target's origin and CA
digest without storing credential bytes or their hashes. Preserve bounded,
strict protected inputs, original UTC/monotonic deadlines, fresh checks after
waits, explicit TLS, no ambient proxies, no redirects and content-free errors.

Use private frozen intent and observation records, not new public schemas. The
intent binds operation/attempt, exact target and release/configuration/profile,
plan/instance/chart/values/tool identities and original deadline. Lease facts
retain the existing object name/UID/resourceVersion shape plus holder and time
bounds. One bounded nonsecret ConfigMap per attempt records that exact intent,
Namespace/Lease pins, fixed foundation phase, state (`prepared`, `submitted`,
`observed`, `failed` or `unknown`) and actual bounded postcondition observations.
Receipts are reconciliation hints; callers cannot supply passing postconditions.

Before foundation submission, bind the exact current attempt receipt name/UID
and intent digest into the stable Lease by conditional update. Retain that
association as the last attempt until exact authoritative reconciliation resolves
it. Acquisition and release read the pinned receipt; a submitted/unknown attempt
cannot be cleared, replaced or bypassed merely because its local child exited.
This permits exact-name discovery without listing receipts or adding a store.

The coordinator has fixed exact-name Namespace/Lease/ConfigMap reads, control
Namespace and Lease create-if-absent, conditional Lease renewal/release and
conditional attempt-receipt creation/update. Expose no arbitrary request path,
resource, patch, deletion or adoption operation. The Lease name is stable per
deployment, independent of release/configuration/attempt, so changed desired
bytes cannot select another lock. On create conflict, re-read and check exact
ownership/identity. Updates require the pinned UID and current resourceVersion;
check returned identities. A changed UID, conflict, lost acknowledgment or
malformed response stops new work and requires exact-object reconciliation,
not blind mutation replay. Changed target/control scope is not a fresh lock.

Kubernetes documents optimistic concurrency through
[resource versions](https://kubernetes.io/docs/reference/using-api/api-concepts/#resource-versions)
and distinct object UIDs in its
[API conventions](https://github.com/kubernetes/community/blob/master/contributors/devel/sig-architecture/api-conventions.md).
Its [leader-election implementation](https://github.com/kubernetes/client-go/blob/master/tools/leaderelection/leaderelection.go)
does not provide writer fencing; the retained-owner requirements below remain
application responsibilities.

An expired Lease, historical receipt or recorded PID never proves an earlier
writer quiescent. Support fresh acquisition and orderly release by the retained
owner; refuse an unresolved holder or prior submitted attempt. Stop starting
mutations on Lease loss. Retain each exact Helm child through cancellation,
timeout and cleanup; only positive child/process-group quiescence permits
release. Receipt/diagnostic failure must not skip cleanup or report completion.
Unsupported restart/takeover recovery remains unavailable without inventing an
external quiescence assertion or another coordination service.

The foundation handler uses only the pinned local chart/tool and fixed command
profile, with no dependency updates, customer hooks, force adoption or automatic
rollback. Recheck its exact inputs and ownership after waits, then independently
observe the fourteen objects and their owners. Object equality establishes
presence, not CNI traffic enforcement. Until actual `network-policy-enforced`
postconditions pass, retain an applied/observed result without advancing dependent
phases or claiming complete foundation, W-01-C2, release or activation authority.

The first code assignment owns `deployment_control/coordination.py`, the minimum
shared bounded HTTP factoring in `kubernetes_ownership.py` that preserves its
existing GET interface, and focused unit/controlled-HTTPS tests. Keep the existing
lifecycle/continuing-worker callers unchanged in behavior. The separate
`foundation_apply.py` composition follows this owner and the fourteen-object
chart/normalizer successor. Cover competing creation/CAS, foreign or replaced
UIDs, ambiguous writes, deadline/Lease loss, retained child cleanup and receipt
failure. Actual supplied-cluster validation needs its own frozen target,
resources, transitions and independent postconditions; none is claimed here.

The five-file private coordination component is now implemented with 272 distinct
passing cases: 233 existing reader/worker regressions, 37 unit controls and two
actual controlled HTTPS tests. Its protected intent, stable Lease/receipt pins,
fresh Namespace observation and monotonic prepared/submitted/unknown state retain
uncertainty; submitted attempts cannot be released by this owner. Four causal
failures remain recorded, and controlled listener/process cleanup passed. These
protocol facts do not authenticate original release/configuration inputs or grant
deployment approval. The approved-input facade, Helm child custody, terminal
reconciliation and actual Kubernetes/CNI qualification remain separate work.

#### Fixed original-input foundation apply — selected composition

Historical predecessor specification and evidence: the standalone foundation
chart/writer and specialized terminal methods have been retired. This subsection
does not describe a current installation path. The combined product amendment
below owns current chart/release semantics; generic custody and coordination
primitives remain separately available. Previous tests do not qualify the successor.

Implement the private original-input facade and single shared complete-plan
predicate described in the [foundation apply contract](contracts/behavior/installation-and-upgrades.md#current-installation-component-boundary).
The handler captures the complete original signed configuration/release/archive
closure and complete raw first-install plan; it derives the unique foundation
instance, values and coordination intent. Protected target/operator authority is
independent of candidate data. Existing verification results remain facts, not
current production approval; public dispatch stays unavailable until its genuine
approval, compiler and release-qualification producers exist.

Move complete-plan predicates and their pure helper closure into the existing
aep_deployment.plan owner. The design validator imports that owner directly,
using an ordinary non-editable sibling dependency and native lock resolution.
Preserve all algorithms and diagnostics. There is no new package, copied
validator, source-path fallback or application dependency in the deployment
distribution. Prove two actual source distributions, their wheels and both
installed consumers against the locked third-party closure. Package the exact
existing complete-plan schema and preserve its canonical shape.

The fifteen-path predicate/package extraction is implemented and independently
reviewed. Its 59 deployment tests and 47 affected design-tool tests pass; the
latter retain the original 22 selection tests and must not be counted again.
Actual source-distribution-to-wheel consumers pass all 149 complete-plan criteria
and four installed code-binding controls. The ordinary deployment-wheel/Helm
smoke remains exact and passing. The selected project's two executed deployment
modules now join the immutable input inventory, executing-code comparison,
provenance and protected output paths. Native local-directory lock metadata is
handled without weakening registry dependency checks. Earlier binding failures
and packaging/fixture repairs remain retained. This establishes reusable local
predicate and installed-consumer behavior, not foundation apply or approval.

Use one bounded offline Helm render and one mutating first install with identical
pinned inputs. Declare all fourteen chart objects, Helm's separate revision-one
release Secret and existing coordination effects. Only install receives target
credentials. Preserve exact child/group custody through loss, cancellation and
cleanup. Terminal success requires actual quiescence, all current object specs
and owners, and the exact deployed Helm record; exit zero alone is insufficient.
Ambiguous post-dispatch outcomes retain unknown state without replay, adoption,
rollback or deadline renewal. CNI enforcement, full C2, production release and
original journal-lineage provisioning remain separate obligations.

The fourteen-file [foundation apply component](development/foundation-apply.md)
is implemented and independently reviewed. Its original-input capture, bounded
Helm child custody and terminal observation paths pass 300 unit executions;
the final deadline correction passes 57 affected executions, overlapping that
suite. The saved causal failures remain retained. Original authority is checked
after waits and at dispatch; each terminal return also rechecks the independent
coordination deadline after its final authority check. Expiry before dispatch
does not leave a heartbeat task running.

One actual offline Helm execution passes two chart-metadata probes and one
template render, producing the fourteen expected resources. Its owned process
groups are absent and monitoring is joined. That fixture models upstream
signature/artifact verifiers; complete original-verifier composition, a mutating
Helm install, actual Kubernetes/CNI behavior and whole-slice qualification remain
unverified. Neither these tests nor a terminal observed result supplies current
production approval or opens public dispatch.

#### Protected model publication — selected producer boundary

The [selected publication contract](contracts/behavior/model-provider-administration.md#initial-anonymous-model-qualification-and-publication)
requires actual current import, finite grant/reservation, independent completion
and activation owners. Historical M31 retention stays immutable and inaccessible
to runtime roles. Complete original-input authenticity/closure, current Lease,
policy and recovery come from their real owners, never caller success flags.
The signed payload's bounded project-model mapping preserves original candidate
pins and distinct candidate/configuration/review digests.

Reuse private verified-mTLS with a separate registrar-designated model-gateway
role. Actual boot/load identities and one ACTIVE/one PENDING snapshot per model
do not themselves activate it. After complete P verification and all necessary
P-bound loads, atomically CAS the global C10 publication and every affected model
and load association across projects. Recheck the affected set and each scope's
authority; any failed join preserves the predecessor. Align existing draft
locking with the selected sorted tenant/project, deployment, gateway, connection,
model and operation order. No new service, queue or acknowledgement signing key
is introduced. These are selected implementation dependencies, not delivered
current authority or whole I-09 proof.

Publication uses the current publisher's genuine Domain authority for every
affected project; the originating probe session need not remain alive. Preserve
Q's original principal/revision, revocation and recovery fences. The initial
single-gateway profile groups one whole-P load under one issued load/boot identity,
with exact per-model associations and complete installation before acknowledgement.
These refinements preserve the atomic whole-publication cutover. Actual gateway
execution identity is separate from a declared agent-runner OCI digest; missing
workload/runtime observations cannot be replaced by an acknowledgement.

Forward migrations restrict runtime model writes to draft-owned columns and
enforce the bidirectional scoped association between active model revisions and
gateway load heads. Whole-publication changes commit together; historical orphan
heads fail migration rather than being adopted. Dedicated gateway status reads
authenticate the current gateway and report current database associations without
requiring the historical publisher's human session to remain live. They grant no
request authority or runtime-readiness claim.

Additional scoped evidence: seven signed synthetic original-input checks pass
through the real configuration/release verifiers and offline Helm normalization.
The trial's raw Git-index preservation guard failed and remains failed; frozen
source/runtime/tool inputs and all staged entries were unchanged. This is neither
current production approval nor target apply. The separate missing model-approval
schema packaging repair passes an ordinary source sdist-to-wheel-to-fresh-consumer
check, four resource comparisons, five installed tests and ten historical-owner
controls. Its source-only version is 0+unknown, not release-version qualification.

The closed publication declaration/compiler and private gateway source components
are integrated with their scoped checks. The compiler compares Q's configuration
and release identities directly with original B, in addition to the profile hash.
The gateway/control composition admits only its fixed routes and closed roles.
Current native migration, TLS and complete producer composition remain separate;
these source increments close no whole slice.

#### Combined ASA/AEP chart amendment — 2026-12-05

Select one public `aep` Helm chart for the shared frontend/backend and existing
AEP workloads, as specified in the
[product installation contract](contracts/behavior/product-installation.md).
One chart preserves ASA ticket APIs, AEP agent/provisioning APIs, five namespace
trust zones, workload-specific identities and C-20 ownership of dynamic tasks.
Upstream charts remain separate pinned releases; no new agent/fleet operator or
CRD is introduced for packaging. A closed connector-only profile may use the
same chart in an explicitly bound remote cluster, without core resources.
Nebius MK8s is the selected deployment target; its infrastructure/Flux bootstrap
is external and Soperator is excluded. Provider-neutral chart consumption remains.

Public chart source is pinned to an exact verified revision/release; customer
values and nonsecret references remain private, with secrets in protected stores.
The product lifecycle computes candidate plus required retained worker builds.
Chart reconciliation, rollback and uninstall cannot implicitly retire active
builds, namespaces, data, installation identity or recovery material.

The current structural implementation uses only `chart:aep`, closed central,
connector and finite-operation profiles, separate release/step/build records,
exact source/artifact/value joins and explicit retained custody. The old component
chart IDs and per-instance writer have been removed from the selected path.
The candidate compiler reconstructs complete first-party values, bounds original
retained manifests, checks mandatory delivery/readiness prerequisites and binds
rendered placement to selected namespace/GVK permissions. The fixed pending-worker
handoff preserves the actual process and credential-mount contract. No source
comparison, digest or declared owner grants authenticated installation authority.

The private installation admission boundary refuses before input or side effects.
Shared immutable capture, bounded parsing, read-only preview and generic
coordination retain their owners. Typed operator custom-resource assembly and
complete runtime handoffs remain unfinished; unsupported rendering fails closed.
Original-input authentication, actual rendering provenance, current ownership,
exclusive delivery, receipts and authoritative postconditions must be composed
before installation or activation. W-02 assembly, W-07 recovery and W-08 delivery qualification remain
inside the existing 190 slices. Only cxcli's optional wizard/catalog adapter and
its integration qualification follow all 190; it feeds the same inputs and
cannot become a runtime dependency, second reconciler or lifecycle authority.

Documentation implementation and verification: the combined installation
contract, accepted requirements, package/acceptance handoff, research, navigation
and provenance are aligned. Installed design validation and scoped Markdown
checks pass. Independent design/security review identified and verified the
minimal delivery-bootstrap correction; no remaining finding was reported.
Synthetic catalog/subject/record digests were rebound without advancing acceptance
statuses or changing expected outcomes. This verifies documentation and synthetic
consistency only and remains predecessor evidence for the current source change.
The combined chart and structural contracts are now materialized; the
lifecycle/inventory producer, native Helm/Flux installation and cluster-loss
recovery remain unimplemented or unqualified. The current work closes no whole
slice and introduces no cxcli dependency.

#### Actual Kubernetes coordination proof — 2026-12-06

Two opt-in development-cluster cases now exercise the unchanged private
coordination owner against a real authenticated Kubernetes API. Independent
HTTPS reads verify original Namespace/Lease/receipt identities, held-contender
refusal without object changes, renewal, stale publication-pin rejection,
prepared release and same-Lease/new-attempt reacquisition. A separate attempt
verifies submitted/unknown receipt retention after release and successor refusal.
Both unique namespaces are deleted by the fixture only after product contexts
close, with ownership/UID checks and authoritative absence independently verified.
Seven isolated cleanup controls cover foreign/replaced identity refusal, exact
UID preconditions, absent resources and replacement after deletion.

The artifact and configuration intent pins are synthetic fixture inputs, never
release approval or installation authority. Source hashes are frozen throughout
the passing trial; protected temporary credential files are removed afterward.
An earlier invalid fractional expiry failed before product requests and remains
failed fixture evidence. The corrected trial and 46 protocol/cleanup/local-TLS
checks pass. No production implementation correction was required. Complete
installation, expired-holder recovery, writer fencing, Helm/CNI qualification
and full DEPLOY/S155 acceptance remain open. The external gate and operational
cleanup boundary are documented in the
[coordination guide](development/deployment-coordination.md).

<!-- /FEATURE: FEAT-026 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-027 reqs=REQ-027 status=ready delivery=unassessed priority=P0 version=20 -->
### FEAT-027: Integrated AEP and ASA

#### Requirements Covered

- REQ-027

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/platform-and-agents.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Design Details

Deliver one integrated AEP + ASA system. AEP hosts profile-based cloud agents,
independent Runs and bounded root/helper teams. ASA owns support cases/tickets and its backend API, requesting AEP execution
only when an investigation needs it. AEP owns its own agent and execution API.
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

The startup authoring projection in FEAT-038 supplies explicit resource and budget
choices for inert drafts. Reuse the existing compiler through one product-owned
profile validator. This input and its content hashes do not replace authenticated
configuration import, current activation authority or runtime admission.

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

#### ASA and AEP API boundary amendment — 2026-12-04

The [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md) is the normative integration contract. ASA owns support
tickets and its backend API; AEP owns agent definitions, provisioning and execution
through its backend API. The Support WebUI calls ASA; ASA requests AEP work when
needed. The Agent Execution WebUI calls AEP directly under separate permissions.
Retain one shared deployment and platform infrastructure without merging business
ownership or exposing another domain's storage/scheduler as an integration API.

CaseCreate remains message/project/optional source and creates no agent or Run.
ASA selects approved support definitions at investigation admission, outside the
ticket-user request. Saving an AEP definition is inert; Run admission provisions
runtime instances through the existing controller. Runtime completion is not
ticket resolution. Keep ticket identity, current investigation and history distinct.

The selected design reuses existing API routes, command/outbox, authorization,
agent registry, Run admission and runtime owners. Reject per-ticket agent selectors,
automatic intake provisioning, a separate Provision ledger and duplicated platform
services. Independently deployed services are unnecessary for the current boundary;
revisit deployment only for a demonstrated isolation or operating requirement.

Deliver vertical slices in order: ticket API/UI without execution; AEP human/service
caller admission; durable ASA-to-AEP handoff and cancellation; then qualified
execution, evidence and ASA resolution. Test missing AEP capability, denied service
authoring, origin spoofing, foreign scope, expired authority, concurrent/lost replies
and cancel-before-bind. This amendment changes design; runtime delivery is pending.

#### Ticket-intake internal contract — 2026-12-04

The [internal ticket-intake interfaces](contracts/behavior/asa-aep-api-boundary.md#internal-ticket-intake-interfaces)
freeze the protected CaseWorkflowRegistration and CaseSourceBinding shapes,
existing journal integration, independent start/generation/authority deadlines,
and source-present/source-absent audience checks. C-10 publishes current approved
registrations only after release/build and runtime qualification; parsed settings
and immutable configuration verification grant no activation authority. C-13
atomically admits ticket state and one start intent without a Run or agent;
C-14/C-16 deliver and validate the registered workflow. Reuse existing identity,
policy, command and outbox owners, preserving approval constraints. The declarations and initial
Case create/detail/receipt routes, current-authority consumers and migration 27
are implemented with focused source/unit proof. Actual HTTP/SQL qualification,
qualified publishers, relay and workflow runtime remain separate pending gates.

#### Ticket declaration implementation evidence — 2026-12-04

The [private Case declaration component](development/case-intake.md) now provides
closed immutable settings, registration and source-binding records, exact physical
deployment/environment joins, and pure absolute deadline calculations. Independent
review and 208 focused tests cover malformed and coerced inputs, detached source
references, policy/profile joins, expiry clipping and overflow. Lint, formatting
and Markdown checks pass. These checks establish declaration behavior only;
current authority, API routes, persistence, delivery and workflow qualification
remain pending. Parsing a valid declaration grants no authority.

#### Current ticket authority and history — 2026-12-04

Use the [current ticket authority contract](contracts/behavior/asa-aep-api-boundary.md#current-ticket-authority)
for the immutable registration observation, live head, current source binding and
principal/audience projections. The initial audience is an exact project-owned
access group with 1–100 complete eligible recipients; this qualification bound
does not limit ordinary group administration. Preserve independent sender and
recipient source rights, original observation age and current denial fences.

Intake stores the user message and exact source reference without fetching or
releasing source content. Later content use still needs its fresh nonreusable
owner decision. New admission requires qualified intake; authorized history and
exact receipt replay use current originating rights plus original narrowing,
without requalifying a new workflow. Case GET retains independent current
case.read/content authorization.
The stored object is visible only to its original creator or a current member
of its stored project-owned audience group, in addition to those read/content
rights. Receipt-only access remains separate. Migration 27 owns the existing journal's closed
Case branch. Real publisher and workflow qualification remain separate gates.

New project bootstrap atomically records the matching initial membership
revision needed by audience publication, without adding permissions. Existing
memberships are not backfilled, and exact retry cannot recreate removed state.
The audience component refuses incomplete evidence and does not create source
grants or a qualified registration head; it cannot open intake by itself.

Retain historical audience bytes after ordinary group deletion while refusing new
publication or current consumption for the missing group. Migration 29 preserves
project scope and existing authority guards; it replaces only the live-group
foreign key with an exact write-time group check under the tenant guard. Validate
populated upgrade/repeat/rollback, deletion races, epoch invalidation and retained
history. All 28 local native criteria pass with input stability and exact cleanup;
protected production invocation, C-10 and live recovery remain separate.

#### Case intake source integration — 2026-12-04

The [Case intake API](development/case-intake-api.md) implements atomic ticket,
message, generation fence, workflow binding and received command/input/receipt
with one pending start handoff. It creates no Run, agent or execution allowance.
Independent source/security review and 389 combined unit/adjacent checks pass,
with lint, formatting and type checks. The original HTTP 500 was traced to a
read-only registration-head locking query and repaired without broader database
grants. All 30 original native criteria now have passing outcomes across three
declared trials with identical product bytes and reviewed fixture repairs; this
is not one complete 30-case run. Cleanup and input bindings pass; prior failures
remain retained. This component proof predates the private authority-context
change below and does not establish production publishers, workflow start,
recovery coordination or end-to-end ticket availability.

#### Ticket initialization authority and events — 2026-12-04

Follow the [initialization foundation](contracts/behavior/asa-aep-api-boundary.md#ticket-initialization-authority-and-case-events):
persist the original private session reference in the immutable command, reuse
one typed current-project authorization resolver, and preserve current source
and audience checks. Public SessionView and historical receipt authorization
remain separate from pending application authority. Logout/rotation fences pending
application without erasing history or substituting a later login.

Case Event requires a real Case, generation and workflow binding, with a nullable
Run association; standalone RunEvent is unchanged. The eventual first application
atomically records the applied receipt, event, projection and cursor while leaving
the ticket received and execution-free. Event consumers, relay and workflow
runtime require their own source and native proof before any delivery claim.

The private authority foundation now records the closed original-session reference
inside new immutable Case command inputs and their digest. A shared typed resolver
separates principal revision from tenant authorization epoch, rechecks database
time after waits, and classifies expired, denied and unavailable authority at its
owner. Public session fields and the three-item HTTP adapter are preserved;
historical receipts use current requesting rights without requiring the original
session to remain live. The internal helper is not worker authentication or a
complete application grant. Independent source/security review, 443 focused unit
checks and scoped quality checks pass.

The original-session authority foundation now has 82 distinct passing native
criteria across six declared trials, including login/session rotation, revocation,
locking, retained history and ledger replay. The first Case trial failed on a
fixture-created partial session; the reviewed successor used the existing actual
session. Product bytes were unchanged across those trials, all independent
cleanup checks pass, and the failed trial remains retained. This is combined
coverage, not one complete 82-case run. It predates the pending-authority resolver
below and does not qualify a C-10 publisher, worker or workflow application.

The later pending-command resolver composes the original human session, current
registration and source/audience owners without writing application state.
Exact validated current revocation is denied; original human/session/command
expiry is expired; missing, malformed, stale or ambiguous evidence is unavailable.
It rechecks database time after reads and before returning a terminal denial.
All 202 focused tests pass, including 58 new controls and 144 existing regressions;
independent review, lint, formatting and scoped types pass. Combined backend
type checking passes 159 files. This is synthetic component evidence; native
locking, authenticated worker identity and final commit authority remain separate.

The Case Event contract is now integrated across the three current schema copies
and generated client identity. All 82 focused ownership/negative checks pass,
including the application registry, while the four original fixture purposes,
RunEvent and all 149 frontend runtime definitions remain unchanged. This is schema
and source proof; no workflow, event persistence or event-stream endpoint is claimed.

#### Local ticket browser evidence — 2026-12-04

A frozen local browser trial now exercises ordinary login through a controlled
issuer, manual Support submission with HTTP 202, explicit receipt and metadata
reads, and reload. A separate forbidden agent_id request returns 422. Independent
database observations verify one durable intake graph with no Run or investigation
and unchanged agent, model, connection and authority records. All 18 cleanup
checks pass. Earlier failed trials remain retained. Controlled issuer setup and
the declared local TLS exception limit this proof: it predates newer Case
authority, Event, journal and administration UI changes and does not qualify
external SSO, Temporal execution or a complete slice.

#### Initial command outcome and closure — 2026-12-04

The [ticket initialization contract](contracts/behavior/asa-aep-api-boundary.md#ticket-initialization-authority-and-case-events)
distinguishes receipt-only rejection/expiry from the later terminal seal.
Final negative processing stores its receipt at projection version zero and
advances the contiguous resolved-command cursor, without changing the Case
projection or Event watermark. Unavailable evidence advances neither cursor.
Applied initialization keeps the existing atomic receipt/projection/case_created
transition, with no Run or agent.

Drain all accepted commands and account for children before the normal seal
atomically emits the unresolved Case outcome and required notification. A newer
command under the admission lock returns retry_drain. Reopening also requires
the original create receipt to be applied; a later login cannot bypass rejected
or expired initialization. No new Event type, public field or alternate journal
is introduced. Authenticated worker, persistence, seal and native application
proof remain implementation prerequisites, not established by this selection.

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
<!-- FEATURE: FEAT-030 reqs=REQ-030 status=ready delivery=unassessed priority=P0 version=3 -->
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

Delivery verification and the release owner retain the W-08 delivery boundary.
The implemented [local source-composition checks](development/local-composition.md)
repair package and validation-tool drift without advancing full W-08 acceptance.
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

Local source composition now synchronizes both packaged domain schemas and
generated server types, explicitly updates independent definition inventories,
and retains immutable historical qualification inputs beside reviewed current
postimages. The current driver binds the dynamic local deployment dependency to
its exact source snapshot and non-editable installed origin. The deployment
artifact includes its inline typing marker. Native-preview test setup uses exact
package inputs; product code gains no checkout fallback. Temporal preparation
includes its dependency-test closure while offline checks keep downloads disabled.
The design fixture inventory remains strict, including the newly added cases.

#### Verification Evidence

The frozen 1,529-file current driver passes all modes: 302 server cases,
233 client cases, 177 parity cases and 79 backend cases, including every mandatory
native-signature obligation. Locked dependency inventories, generation, formatting,
lint and type checks pass; candidate and snapshot stability and owned snapshot
cleanup pass. These groups overlap the broader component runs and are not an
additive count. The independent dependency-inventory repair has 69 focused passes.

The preceding frozen broad component trial passes 9,043 offline backend cases,
with its five chart-handoff skips subsequently passing under their explicit
deployment interpreter; 667 deployment cases and 2,626 frontend cases pass.
Both ordinary wheel smoke checks pass. An additional isolated installed-registry
probe proves canonical schema equality in source archive, wheel and installation,
accepts the disconnected reservation and rejects all seven forged-enrollment
variants. The final design validator passes 19,028 assertions and its 432 tests.
Temporal offline formatting, module verification/tidiness, tests, vet and build
pass. Its isolated-cache regression rejects the old preparation and accepts the
repaired preparation without changing either committed module manifest; the
fixture uses a read-only local module proxy.

Forty-two distinct local HTTPS/PostgreSQL component cases pass. A repeated
23-case subgroup supplies missing resource observations without increasing that
unique count. Recorded process, directory, container and volume cleanup is
independently verified. Authority predecessors remain explicitly synthetic where
declared; these tests do not issue genuine runtime grants or qualify publication.
Earlier failed trials remain evidence, including fixture/input/tooling repairs.
Changed-scope lint, formatting and source/security review have no remaining
confirmed findings. The broad component results are local macOS evidence.
A separate emulated Linux/amd64 image build and installed pending-worker trial
also pass: 40 exact distributions, all seven package resources, installed imports,
non-root/read-only execution, fixed live/pending-ready responses, refused HTTP/CLI
inputs, ten seconds of stability and bounded SIGTERM. Independent observations
confirm exact container and output-image cleanup. The image repair supplies
local-peer metadata for locked validation, excludes that peer from build-tool
installation and includes the missing model-credential schema. Earlier build
and harness failures are retained. Kubernetes/gVisor behavior, native AMD64
performance, credential enrollment, full FR/FF and W-08, candidate release
and production acceptance remain open.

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
<!-- FEATURE: FEAT-034 reqs=REQ-034 status=ready delivery=unassessed priority=P0 version=6 -->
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

The scoped Settings suspension consumer is specified in FEAT-036 and uses
this same lifecycle authority and terminal receipt without a second mutation path.

#### Selected Option

Retain the current selected architecture and deterministic authority owner for
tenancy-and-projects; use one canonical interface path and the current
precedence corrections.

The first lifecycle mutation is suspension through the declared lifecycle POST.
Its complete synchronous transaction takes the tenant authorization write lock,
then resolves current session and project ownership. Either
`project.lifecycle.manage` or `tenant.projects.manage` is sufficient; ordinary
Origin/CSRF, contract identity and scoped idempotency rules remain mandatory.
Both expected revisions must be exact integers before admission or replay.
Matching retries return the original receipt after current authorization and
never repeat the suspension. New commands compare both stored revisions.

A fresh suspend from `provisioning`, `active` or `provisioning_failed` changes
status to `suspended`, advances project and authorization revisions and commits
the tenant fence, denial journal, audit/outbox, terminal suspension receipt and
retry record atomically. The receipt binds resulting revisions and no bootstrap
assignments. Existing execution-binding identity, blocking codes, grants,
project slots and reservations remain held. No readiness work is scheduled.
Stale commands commit a `fenced` receipt with `revision_conflict`; a fresh key
against an already suspended current revision commits a `failed` receipt with
`project_already_suspended`. These receipts bind the supplied revisions and
change no project/fence/journal state. Failed SQL commits roll back all effects.
Enable/retry remain unavailable without the genuine readiness owner and create
no receipt or activation work in this bounded implementation.

Receipt polling uses current `project.view` or `tenant.projects.manage` for
the stored tenant/project, including receipts initiated by another principal.
This is the declared sanitized lifecycle metadata policy; it confers no project
content permission. Suspended project metadata and membership administration
remain available within current authority; content/configuration/models/tools
and effects remain denied. Tenant/user suspension and grant removal override
both command retries and receipt polling. PostgreSQL's
[row and transaction advisory locks](https://www.postgresql.org/docs/18/explicit-locking.html)
remain owned until transaction completion; the common session context rejects
expiry before publication.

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

Project access response headers and frontend requests now encode each identifier
component with the same canonical URI convention, preserving structural resource
separators. This prevents raw Unicode headers from failing after a committed
mutation and reserved characters from changing the selected identity. Two Python
and one frontend pre-fix failures are retained; 11 Python and 147 affected frontend
checks pass, with types, Ruff, native frontend lint and independent four-file
review. This focused repair does not add database/browser proof or rewrite
historical receipt records.

The scoped suspension transaction is now implemented in the lifecycle API and
`project_lifecycle.py`, with the canonical receipt polling permission. The
initial native negative control returned unavailable instead of the required
receipt. After implementation, all 38 combined lifecycle/access cases passed;
the final lifecycle suite passes 26 cases, including both source-state fixtures,
both permission branches, independent fence/journal/receipt observations,
same-key and distinct-key concurrency, changed-body conflict, both stale
revisions, integer-only admission/replay, unavailable readiness operations,
mutation prerequisites, rollback and revoked authority. Actual lock-wait trials
keep independent HTTP responsive and roll back all suspension effects when
the session expires before commit. Existing access-lock regression also passes.
The real sdist-built wheel imports the new owner in isolation and preserves the
runtime lock. This installed smoke does not execute the HTTP/database workflow.
Scoped lint, formatting and independent code/security review pass. The local
transaction evidence does not qualify readiness, running-task termination,
distributed enforcement, aggregate quotas or full W-02-C7/TEN acceptance.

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
<!-- FEATURE: FEAT-036 reqs=REQ-036 status=ready delivery=unassessed priority=P0 version=51 -->
### FEAT-036: Web UI and agent workspace

The empty private workspace suspension consumer implements the selected command,
uncertainty and read-fencing boundary in FEAT-009, including the local frozen
browser proof recorded there. Broader workspace qualification remains open.

#### Requirements Covered

- REQ-036

#### Context Evidence

[Edition 1.41 owning contract](contracts/behavior/web-ui.md);
[source manifest](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/portable-manifest.json);
[research](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/research.md).
No implemented path existed in this target at intake.

#### Project suspension Settings control

Add a project lifecycle Settings route in the authenticated shell. Current
project.lifecycle.manage or tenant.projects.manage admits the control for the
selected tenant/project. Load authoritative project metadata, show current status
and review the suspension impact with a bounded required reason before sending
one exact AccessProjectLifecycleCommand. The control exposes suspension only;
enablement and provisioning retry still lack their product-owned prerequisites.

The command binds both current project revisions and one retained retry key.
An independent client validator binds the response to tenant, project, requester,
operation, canonical request digest and expected revision transition. Suspension
receipts are terminal: only state=suspended with both revisions advanced once,
no blocking codes and no bootstrap assignments confirms success. Failed/fenced
receipts retain the original expected revisions and are refusals. HTTP202 alone
is insufficient. Require the exact same-origin receipt Location. Poll only that
validated receipt identity; read projection must satisfy the same binding.

Use the existing session-owned outcome registry for closed token-free command
metadata: key, digest, revisions and optional receipt identity. Retry bodies and
reason remain only in the editor and are cleared on teardown. Unknown requests
survive route remount/access refresh as uncertainty; never reconstruct a lost
body, silently resend, or clear uncertainty on a later denied retry. An explicit
same-request retry requires retained exact body/key and a currently valid
server-advertised retry window. No browser persistence or query-string state is
added. A matching terminal receipt resolves only its own operation marker.

After confirmed suspension, refresh through the existing session owner so its
abort/epoch/cache teardown rejects late pre-fence replies, then reload project
metadata and current permissions. The shared shell withholds suspended project
content routes while preserving permitted lifecycle and membership settings and
tenant administration. A current metadata observation of suspension also triggers
that refresh; it is not evidence that an earlier uncertain command succeeded.
The backend remains the authority for all content and metadata requests.

Validate scope/receipt/Unicode/revision helpers, permission branches, review,
unknown outcomes and exact retries, remount, failed/fenced results, permission
loss, late responses and content teardown. A frozen production build uses the
existing controlled HTTPS issuer/API/PostgreSQL fixture and Playwright for real
click/receipt/storage observations, keyboard/mobile layout and cleanup. Fixture
identity/grant setup is separate from the product suspension transition. Full
S101, phase predecessors, deployment, real provider and distributed execution
qualification remain open.

Local delivery now implements this control and passes 67 focused client/shell
checks, including unknown outcomes, exact retries, current authority, concurrent
shell creation and case-variant routes. An independent review found the original
busy-refresh and route-matching gaps; both are repaired with regression coverage.
The full frontend run passed 2,417 tests and found one stale generated-inventory
assertion; the corrected additive inventory then passes its 192-test oracle.
All 172 prior runtime definitions remain intact alongside the new command root.

One frozen production build passes ordinary controlled-issuer browser login,
product project creation, keyboard review and exactly one suspension command.
Independent PostgreSQL observations bind the browser receipt and native request
digest to the exact project/tenant revision increments and atomic journal rows.
Authorized metadata and membership Settings remain available; content is denied,
reload preserves suspension, 390px layout has no overflow and web storage stays
empty. No page errors are observed. Earlier fixture static/issuer hosting and
assertion errors are retained separately; product lifecycle rows were not repaired
by the fixture. Browser context and exact API/container/directory cleanup pass.
This is local UI/API evidence, not full S101 or distributed lifecycle acceptance.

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

The next workspace foundation uses an inline AEP landing panel and existing
CloudWorkspace, CloudWorkspaceCreate and CloudWorkspacePage contracts. Keep
read/create permission checks independent and protect owner-only metadata across
scope changes. Extend generated roots and the independent closure inventories
additively. Reuse session-owned uncertain-create state; no route hierarchy,
background retry, persistence or separate client owner is introduced.

#### Project model-configuration draft UI — 2026-12-04

Add one project panel to the AEP project landing page using the
current session client, a typed adapter and a distinct opaque creation marker.
Reuse existing components and retry behavior; add no route, transport, dependency,
browser persistence or generic editor framework. The workflow is bounded list,
current detail, explicit fields, review, save and authoritative detail refresh.
Reads require project.models.read; writes require project.models.manage. The
server decides whether a binding change also needs project.credentials.manage;
the UI must not require that permission for every save or infer effective binding
from display metadata.

There is no public approval catalog. Require operator-supplied environment,
connection, provider/model references, provider revision, one of the eight backend
purposes and exact integer limits. Numeric fields start blank; references are
supplied values, not approved choices. Preserve environment on revision; create
with null grant/cache-policy fields and preserve existing cache policy on revise.
Show unavailable capabilities as Not checked; distinguish requested ceilings from
observed support. Add no caching, reasoning, temperature, recommendation or
activation controls. The saved-revision local validation continuation in FEAT-020
uses the existing operation API without a provider probe or runtime qualification.
Saved drafts remain absent from agent model selection until eligibility is implemented.

Add only four public runtime validation roots: ProjectModelConfiguration,
ProjectModelConfigurationPage, ProjectModelConfigurationCreate and
ProjectModelConfigurationRevision. Their closure adds ProjectModelSettings and
SupportedModelSettings. Keep approval/source-pin definitions server-owned. Extend
independent closure assertions explicitly without removing existing roots or cases.

Send once; explicit retry retains exact path/body/key/CAS and current retry windows.
A replay can describe an older saved revision: show that receipt separately and
fetch authoritative current detail before another edit. Never replace a newer
head with the historical receipt. Validate scope, identity, settings and response;
construct the detail path from validated ID because OpenAPI does not require
Location. Retain the session opaque create guard across navigation/access refresh;
payload/key remain editor-local. Matching rows, missing records, expired windows
or later denial never prove the original create failed. No operation-key lookup
exists. Preserve uncertainty until exact success or existing session cleanup,
without automatic resend.

Test permission/scope denial without requests, pagination/unsafe IDs, numeric
bounds, unavailable rendering, exact saves/CAS, historical replay with newer head,
lost responses, expiry, navigation, permission refresh, logout and stale responses.
Then declare a frozen real HTTP/PostgreSQL browser save/revise/reload trial with
independent observations. Backend draft delivery is integrated; accept generated
closure before UI writing. Local proof remains distinct from deployment.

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

#### ASA and AEP API boundary amendment — 2026-12-04

Apply the [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md) to both WebUI areas. Support routes call the ASA
ticket API and remain usable without an AEP Run; they do not show agent/team
selectors or call provisioning routes. Execution routes call AEP under separately
assigned permissions. Show a requested investigation, queued Run, active execution
and verified support outcome distinctly, using authorized receipts and projections.
Keep service credentials entirely in the backend. Validate both API journeys and
negative capability boundaries before claiming browser delivery.

#### Support ticket intake and metadata detail — 2026-12-04

Use a dedicated Support page for manual ticket intake and ticket metadata.
The project route is `/t/:tenantId/p/:projectId/support`; an authorized ticket
link uses `/t/:tenantId/p/:projectId/support/cases/:caseId`. Keep `/support` a
project-selection overview. Preserve a ticket locator only after fresh session
bootstrap confirms the exact selected tenant and project. A scope change drops
that locator; a deep link never silently changes project or supplies authority.
Support does not mount shared agent, model or native-integration editors.

Manual intake uses `chat.use` and sends only `message` and
`application_project_id` to `POST /v1/cases`. The backend retains its optional
source-binding input; the browser does not invent a source-discovery API or
selector. Accept admission only from a schema-valid `202 CommandReceipt` and
matching `/v1/commands/{command_id}` Location. Keep the original body, key and
server retry window for an explicitly requested retry. Maintain project-scoped
unconfirmed-creation metadata across navigation and access refresh; ambiguous
responses, expiry, denial and unrelated successful reads do not settle it.
A confirmed admission remains confirmed if subsequent detail loading fails.

Refresh a receipt only through an explicit authorized command read. Ticket
metadata uses `GET /v1/cases/{case_id}` with separate `case.read`, exact object
and project checks, response validation and stale-response fencing. Nullable
Run fields mean a ticket can exist without execution. The Case projection has
no message, title or conversation history: display its returned metadata without
presenting an input echo as a loaded transcript. No list endpoint is implied.
Unavailable backend routes remain visibly unavailable. Mocked frontend checks
prove client behavior only; real API and browser journeys remain separate gates.

#### Support client implementation evidence — 2026-12-04

The [dedicated Support client](development/support-tickets-ui.md) is integrated.
It uses the shared transport for manual intake, strict receipt status/Location,
explicit receipt refresh and metadata detail, preserving unknown-create state
and fresh project selection for deep links. No model, native-integration or
agent editor is mounted in Support. Independent review and 121 distinct focused
client cases pass; nine Python parity/current-pin checks pass. The runtime closure
preserves all 143 prior definitions and adds six, with API types unchanged.
This original result is synthetic HTTP/component evidence. Subsequent native,
browser and complete frontend/specialist results retain their exact source bases
and prior failures; the local browser result is recorded below.

#### Mounted administration and Support browser evidence — 2026-12-04

The AEP project view now mounts integration identity intent and connection
reservation forms using the existing backend APIs and shared session client.
Both require an explicitly selected active project and environment; Support
never mounts either form. Read permission remains independent of creation.
Identity creation requires both integration and credential management; an
authenticated reservation additionally requires credential management. Saved
identities remain unverified and connections remain reserved. No credential
material, provider verification, activation or execution is introduced.

The runtime generator preserves all 149 prior definitions and adds exactly nine,
for 158 total, without changing API declarations. The combined mounted candidate
passes 249 frontend cases, full TypeScript checks, scoped lint and production
build. Independent review verifies the AEP-only mounting and permission boundary.
A subsequent frozen local administration browser trial passes ordinary login,
identity creation and connection reservation through the mounted AEP UI, with
exactly two HTTP 201 writes followed by explicit reads and reload. Independent
SQL confirms the unverified identity, reserved connection and exact captured
identity generation/digest, with two receipts, audit events and outbox rows.
The 29 protected table families remain unchanged. A separate foreign-environment
request returns 404 with all 35 observed tables unchanged. All 18 cleanup checks
pass; source, dependencies and assets remain bound to the trial. The earlier
selector timeout is retained. Controlled issuer/static-asset setup limits this
proof to the local UI/API/storage journey; provider, activation, C-10 and complete
slice qualification remain open.

A frozen local browser trial now exercises ordinary login through a controlled
issuer, manual Support submission with HTTP 202, explicit receipt and metadata
reads, and reload. A separate forbidden agent_id request returns 422. Independent
database observations verify one durable intake graph with no Run or investigation
and unchanged agent, model, connection and authority records. All 18 cleanup
checks pass. Earlier failed trials remain retained. Controlled issuer setup and
the declared local TLS exception limit this proof: it predates newer Case
authority, Event, journal and administration UI changes and does not qualify
external SSO, Temporal execution or a complete slice.

#### Workspace access and saved capabilities — 2026-12-04

Extend explicit authorized workspace detail with read-only membership and saved
capability-selection metadata through the declared GET APIs. Show stored principal
IDs and roles, identifying the current principal as You without a directory lookup.
Show the saved revision and installation/component references, with an honest
empty state and a clear indication that runtime availability is not checked.
An unavailable request is not an empty result. Preserve current read permission,
exact selected-head revision and stale-response cancellation on workspace, project,
session or access changes.

This view introduces no sharing, mutation, installation, testing, activation or
execution controls. Reuse the shared session transport and existing workspace
detail mount. The two existing response roots now extend runtime validation from 158 to 160
definitions, preserving every prior definition and generated API identity. All 33
focused generator/parity controls pass. The mounted read-only view passes 112
distinct component/adapter cases plus type, lint, generation and documentation
checks. A causal parent-view refresh regression was repaired: verified access
refresh restores the view while suspended/denied/no-read access stays closed and
previous detail requires explicit reselection. These are synthetic HTTP/component
checks; native backend and browser qualification retain their own input boundaries.

#### Repository workspace amendment — 2026-12-05

The [repository WebUI journey](contracts/behavior/repository-workspaces.md#webui-journey)
uses project Tools/Repositories and the agent New Run resource selector. Show
active binding/permissions, exact source preview, private task branches, combined
diff/checks, conflicts and separate publication state. Registration grants no
source rights; a URL in a prompt is not typed selection. Preserve accessibility,
current project scope and the ASA/AEP API boundary. Expose the journey only after
the selected ref-preview/Run contract and required capability are qualified.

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
be opened and their purpose, resource/budget references and three requested usage
limits revised through Purpose → Capabilities → Review, preserving other settings
and revision CAS. Responses are validated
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
browser persistence or service. New-agent creation now supports conversation-only
drafts from a release profile or Custom, with explicit resource, budget and
safeguard requests. Model, scorer, tool and helper choices remain unconfigured.
Save validates exact returned scope, settings, candidate digest, first revision,
draft/null-active state and Location. Configuration checks and activation remain
pending. W-01 and W-06 whole-feature delivery and qualification
remain incomplete.

Tenant federation Settings now lists and edits existing candidates, submits
client secrets once and recovers unknown outcomes by exact original operation
key. The common ResponseResult envelope carries validated data and bounded action
metadata. JSON mutations refuse redirects; logout keeps its separate 303 contract.
Secrets are cleared before sending and never placed in React state or browser
storage. The inline workspace metadata panel now creates, lists and inspects private
metadata with independent read/create permissions. One closed session creation
registry serves agent, model and workspace uncertainty; federation upload ownership is
unchanged. Empty file/specification heads remain explicit.

#### Verification Evidence

The saved-draft capability extension changes resource/budget references and
three requested usage limits while preserving other settings and exact retries.
Replacement profiles must come from validated current scoped choices. Unchanged
unresolved references remain valid inert draft input, including purpose-only
edits when choices are unavailable. Requested limits are independent of declared
ceilings; saving neither clamps them nor grants effective access. All 111 focused
saved/new-draft tests, full type checking, lint/format and build pass. These are
historical component checks. The later accepted local capability-revision browser
trial documented in the [agent draft guide](development/agent-drafts.md) verifies
all 36 request completions, ordinary UI revision/read/reload, separate original-key
API replay, SQL invariants and cleanup. The distinct Check configuration browser
journey remains unrun.
The earlier frontend suite passes all 495 cases across 11 files. Production build,
typing, lint, formatting and independent review pass; the existing main-bundle
warning remains at approximately 621 kB. The shared client/UI scope passes 124
cases, including 13 new uncertainty regressions. The owner-roundtrip regression
failed before repair and passes afterward. Declared synthetic API Playwright trials
observe agent CAS save, tenant model create/revise/reload, project model creation,
required headers, narrow layout, keyboard order, area navigation and logout.
Later uncertainty guards have component coverage. These trials do not establish
browser-to-database or complete accessibility qualification. The navigation trial in FEAT-027 remains separate. The existing full
specialist foundation gate passes its complete local lane. A separately frozen
login candidate passes all 82 stages and 51 original runtime cases; this result
predates subsequent credential staging and federation UI changes. Ordinary component checks do not replace those separate gates. Nested
routing follows [React Router Data routing](https://reactrouter.com/start/data/routing).

The final federation/client scope passes 191 tests and both independent generated
closure checks; production build, typing, lint and review pass. Real local HTTP
307/308 trials verify JSON bodies are not replayed on redirects. A separate
synthetic API Playwright trial verifies candidate save, one interrupted credential
submission, persistent uncertainty across area navigation, exact-key recovery,
input clearing, keyboard order, narrow layout and logout. No browser-to-database
or complete accessibility qualification is claimed.

The workspace increment passes 600 frontend cases, 177 independent Python parity
cases, generator checks, lint and production build. Review found no confirmed
finding. The 41 workspace cases pass after the final test-fixture typing correction;
production hashes are unchanged. A subsequent frozen production frontend passes
actual local HTTPS/API/PostgreSQL create, list, detail and reload with explicit
project selection. Independent read-only SQL verifies exactly one initial
workspace transaction and no execution commands. The narrow viewport and empty
browser storage checks pass; exact owned cleanup is verified. This local
browser-to-database metadata proof uses harness-served static assets and a
controlled signed issuer, not deployed ingress or full accessibility qualification.

A later frozen workspace metadata recheck passes all 23 request/response pairs,
explicit unavailable-files handling and ordinary sign-out with protected UI
clearance. Its exact redirect terminal precedes cleanup; independent 48-table
SQL checks verify session revocation and unchanged non-session state. All 37
cleanup observations pass. The private terminal-event wait changed; product,
runtime and asset inputs remain unchanged. Earlier failed trials remain retained,
and this journey adds no file-upload or deployed-ingress qualification.

The new-draft editor passes a 661-test frontend run; after final path-character
validation cleanup, 67 focused cases, type checking, production build, lint and
independent review pass. A separate frozen production frontend passes actual
local HTTPS/API/PostgreSQL create, refresh, detail and full reload with explicit
project reselection. Independent read-only SQL verifies exactly one draft head,
revision and receipt, exact settings/digests, null active revision, unchanged
authorization/audit state and no execution records. All 936 source files and built
assets remain unchanged; narrow layout, empty browser storage and exact cleanup
checks pass. One earlier harness text mismatch is retained; only that expectation
changed for the fresh trial. Controlled issuer and harness-served static assets
bound this proof to local inert draft persistence, excluding deployed ingress,
complete accessibility, configuration readiness, activation and execution.

The [model configuration editor](development/project-model-configuration-ui.md)
now lists, reads, creates and revises inert candidates in AEP. The dedicated
Support page does not mount this authoring editor.
It uses the existing session client and four generated runtime contracts, keeps
operator references and numeric limits explicit, preserves grant/cache settings
on revision, and retains exact retry/CAS intent. Saved immutable receipts stay
separate from current-head reads; an opaque creation marker survives navigation
and access refresh without browser persistence. Unknown capabilities read Not
checked, and a qualified not-applicable projection reads Not applicable.

An earlier captured source passed all 786 frontend tests, with type checking,
production build, scoped lint/format checks and independent review. One review
finding corrected the not-applicable cache label. An additional trailing-newline
input suspicion did not reproduce and required no production change. These tests
use declared fetch fixtures. The build retains its existing bundle-size warning.
A subsequent frozen production-browser trial passes actual local HTTPS/API and
PostgreSQL create, revise, list/detail and reload with exactly two browser saves.
Independent read-only SQL verifies one draft head, two immutable revisions and
receipts, exact settings/source pins/digests and null active/credential fields.
The declared prerequisite connection, authorization, audit/outbox and execution
tables remain unchanged. All 957 source files and three built assets remain
stable; narrow layout, empty browser storage, no page errors and exact cleanup
pass. Identity setup uses a synthetic signed issuer with injected outbound
transport/resolver; application API traffic is not intercepted. This does not
qualify external identity networking, model providers, grants, activation,
deployment, execution or complete UI accessibility.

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

The selected Case conversation profile preserves the original private input seed
as sequence one and exposes it only after applied initialization. Its revision
identity is its existing canonical record digest. ConversationMessage keeps
run_id required but permits null for a non-null Case and positive generation;
case-free messages require a non-null Run and null generation. The scope
conditional branches on case_id alone. This contract is now implemented across
all three schema mirrors and the generated frontend type. The exact ten-file
increment passes 122 distinct cases: 46 Python, 43 AJV and 33 historical-member
comparison cases, including 91 new and 31 inherited cases. The original schema
failures and stale current-source/comparator refusals remain recorded. All 591
other definitions, 162 runtime definitions and historical corpora are preserved;
only the selected generated ConversationMessage member changes. Focused lint,
generation, type and source-preservation checks pass. This proves contract
behavior only; it adds no runtime root, message application or authorized reader.

Tenant Settings additionally expose the role-definition workflow selected in
FEAT-015, with generated permission choices, explicit review and the existing
session-owned tenant-access barrier. Current tenant authority owns route access;
project selection does not change role ownership. Preserve keyboard labels,
responsive layout and honest unknown-command state through navigation.

The role-definition editor and its shared tenant-access outcome barrier are now
implemented and locally verified as recorded in FEAT-015. Confirmed changes
refresh authority despite concurrent shell work; failed refresh cannot restore
editing through navigation. Full frontend, generated-contract and frozen browser
checks pass within that evidence boundary. Broader web and IAM delivery remains
unassessed.

Identity provider Settings additionally exposes the reviewed disablement workflow
selected in FEAT-015, using the existing API and shared federation-write outcome
barrier. Keep target metadata and impact review distinct from server-verified
administrator authority. Preserve exact-response and explicit-retry boundaries;
do not add an automatic alternate-login or recovery path.

This control and its shared uncertainty barrier are implemented and locally
verified by the frontend and frozen browser/API/database checks recorded in
FEAT-015. Broader web and federation acceptance remains unassessed.

Project model drafts expose the reviewed local disablement selected in FEAT-020.
Active configurations remain unavailable for this action. Preserve current
authority, exact operation binding and the shared unknown-outcome barrier.

The reviewed model draft-disable consumer is implemented and locally verified
by the native and frozen browser evidence recorded in FEAT-020. Confirmation
fences both older reads and in-flight query deduplication before current-head
refresh; a stale same-revision draft cannot restore editing. Strict component
encoding matches producer status Locations. Broader web acceptance remains
unassessed.

Native integration drafts additionally expose the reviewed never-active disable
workflow selected in FEAT-012, using the saved projection, originating-operation
status binding and shared native-profile uncertainty barrier. Disabled projections
remain readable while authoring and repeated disablement stay unavailable.

The native disablement consumer now passes the full 2,535-test frontend suite
and the frozen browser trial recorded in FEAT-012. Shared uncertainty includes
revision requests across navigation; original retry deadlines and canonical
opaque path encoding are enforced. Disabled records remain readable with fresh
revision/disable submission controls disabled. Full UI feature acceptance remains
unassessed beyond the bounded local evidence.

The connection-reservation panel gains reviewed never-enrolled disconnect as
specified in FEAT-001, including bound operation status, shared uncertainty and
stale-read fencing. Provider revocation and credential-enrollment UI remain outside
this local reservation contribution.

The connection reservation disconnect consumer now passes reviewed confirmation,
current-detail fencing, immutable operation GET and shared create/disconnect
uncertainty checks. Negative-first regressions repair late acknowledgements and
control state leaking between selected reservations. A frozen local mobile-width
browser trial confirms saved generations while excluding unsaved create fields;
independent storage and exact cleanup evidence are recorded under FEAT-001.
Provider revocation, active-work cleanup and full UI/deployment acceptance remain
unqualified.

#### Project model connection disable consumer — implemented local contribution

Review the saved project connection revision and digest, excluding unsaved form
values. Allow only never-active draft heads and current project.models.manage.
Use one project-model uncertainty marker for every fresh create, revision and
disable, with exact body/key custody only in the mounted editor. Reads or a newer
revision never confirm an unknown save. Denied retries retain uncertainty and no
retry extends the original server deadline. A valid late response resolves only
its original marker without populating a departed view.

Keep credential custody uncertainty separate and visible. An authority-narrowing
disable may coexist with an existing credential attempt; it must not erase or
release that attempt. Metadata uncertainty blocks fresh credential submission and
reconciliation writes, including a reconciliation whose read began earlier.
Read-only credential status remains available with current credential permission.
A disabled connection forbids new secret staging but preserves status and allowed
reconciliation of earlier attempts. Fence old list/detail reads with a new epoch
before installing a bound disabled projection, reject same-revision state
regression, and key the disable control by stable scoped connection identity.
Operation refresh is a GET and does not resend. Test navigation, late responses,
permission loss, malformed binding, lifecycle invalidation and stale reads before
recording bounded local browser evidence under FEAT-020.

The consumer is implemented and locally verified. Negative-first regressions
repaired retained unsent input when staging becomes unavailable and historical
revision acknowledgements after newer detail or disabled list observations.
An exact historical receipt settles its marker and installs the validated current
head, preserving disabled controls. The final 90 focused model UI tests and
production build pass; the broader 2611-test frontend run passed 2610 before a
status test was corrected to await its enabled control, then all affected tests
passed. Backend and final UI/security reviews have no confirmed findings.
The frozen browser journey and independent SQL effects are recorded in FEAT-020;
these checks do not establish broader execution or deployed provider acceptance.

#### Project role provenance and assignment review — implemented local contribution

The project access catalog contains both built-in and tenant-owned custom project
roles. Present it as Project roles. Expose role type, exact role identifier,
project scope and displayed definition revision in discovery, grant review and
assignment/revocation details, so duplicate names do not obscure the selected
identity. Keep assignment identifier/revision distinct from role identifier and
definition revision. Do not mislabel an undiscovered role as built-in. Definition
editing remains with the tenant-owned role workflow.

Use the existing AccessRole DTO and grant/revoke API without new authority or a
compatibility path. Grant submits the selected role ID; the displayed definition
revision is not a revision pin or a new CAS precondition. Explain that assignments
follow the current definition. Preserve exact tenant/project validation, current
project.access.manage, permission-loss teardown, pagination/name-cache bounds and
the shared unknown-command barrier.

Verify duplicate built-in/custom display names through exact-ID grant/revoke
requests, foreign-tenant/tenant-scope refusal and permission loss. A frozen local
browser trial should create the custom definition through its actual tenant API
owner during declared fixture setup, then grant and revoke through the project
UI with independent SQL verification. This is a bounded S147 assignment-flow
contribution, not full W-07, effective-access inventory or deployment acceptance.

The ProjectAccess consumer now implements this display contract without changing
API commands or backend authority. The duplicate-name regression failed before
implementation; 192 focused UI/adapter/session checks and 42 native project/custom
role checks pass. Production build/type checks, native frontend lint and formatting,
changed-scope Markdown, code/security review and alignment pass with existing
unrelated warnings. Foreign roles remain rejected and permission loss clears the
selected custom role details.

A frozen 1517-input production-build browser journey discovered builtin Approver
revision 1 and tenant-custom Approver revision 2, reviewed the exact custom ID,
granted it and revoked its exact assignment through the project UI. Independent
SQL found the intended assignment added and removed, two matching project journal
and receipt transitions, and unchanged role definitions, tenant journals, groups
and memberships. Assignment revision 1 remained distinct from definition revision
2. The 390-pixel view had no overflow, Web Storage entries or page errors; fixture
owners were independently confirmed closed. A read-only verifier assumption about
outbox metadata was corrected against the existing journal owner without product
intervention. The setup group's lack of members makes this display/identity proof,
not effective-access qualification. The [project access guide](development/project-access-ui.md)
retains the local boundary; full S147/W-07 and deployment remain open.

#### Access-page keyboard continuation — 2026-12-06

Project group, role and assignment catalogs and the shared project/tenant
member view now focus the new page heading after successful explicit forward
paging. Associate the bounded page summary with that heading. Preserve focus
on initial/background reads, failure, scope changes and when the reader moves
to another control during loading. The existing request, cursor, authority and
mutation owners remain unchanged. Long project access identifiers, permissions
and shared member text wrap at narrow widths.

Both original component regressions left focus behind the new results. The
143 focused component cases now pass, including tenant-member regressions and
failure/scope/reader-movement controls. The production frontend typecheck and
build pass after installing its locked generator dependency workspace.

A frozen production Chromium/HTTPS/PostgreSQL trial passes keyboard-only group
and member paging at 320, 390, 1024 and 1440 pixels. It checks heading focus,
visible focus, page descriptions, bounded DOM rows and no horizontal overflow.
Independent SQL compares all 52 groups and 51 members against browser responses
and confirms unchanged access grants and journals, no browser mutation requests,
frozen source/build inputs and exact owned-resource cleanup. Dataset population
is explicit fixture setup, not proof of directory or group/member producers.

The first driver observed the loading state too early; its corrected trial
found existing permission/identifier overflow at 320 pixels. Both earlier
results are retained. A scoped source CSS repair and fresh fixture replay
establish the final native result. The shared tenant-member consumer has local
component coverage; native browser coverage here is project access only.

This contributes to UI-08 and Q-WEB-UI, without completing S172, screen-reader
qualification, zoom/forced-colors/themes, Run/task paging, hosted-tool setup,
performance or deployment. FEAT-036 remains ready with unassessed full delivery.

#### Authoring contract coverage — 2026-12-06

All 136 original authoring schema examples pass through the product registry.
Nineteen explicit authoring boundaries retain accepted/rejected examples and
closed object shapes; canonical, packaged backend and deployment schemas agree.
Ten currently generated browser boundaries retain exact schema parity and Ajv
checks without input mutation. The focused suites pass 178 Python cases and
25 frontend authoring cases. Four native HTTPS/PostgreSQL draft controls separately
prove immutable replay, concurrent CAS and invalid-input refusal without writes.
Start/setup declarations retain project scope, required idempotency/CSRF/contract
headers and their existing permission owner. Product behavior, generated schema
inventory and contract identity are unchanged.

These are scoped S019/W-01-C-WT contract and existing draft-operation results.
They do not implement start/setup transactions, allocate workspaces, install tools,
qualify models or grant runtime authority. Full WT-01/03/04/06/16 and program
acceptance remain open; FEAT-036 remains ready/unassessed. See
[authoring contract coverage](development/authoring-contracts.md).

#### Saved tool-setup browser handoff — 2026-12-06

The saved agent Capabilities step now observes and saves the principal-private
context through the canonical GET/PUT owner before exposing project-tool
navigation. Unchanged current context needs no mutation; uncertain saves retain
the original key/body and advertised retry window. Pending setup locks draft
editing. Current access loss clears protected content and fences late responses.
The consumer validates exact actor, tenant, project, agent and draft pins using
two canonical schemas and their four-definition reference closure; generated
browser inventory grows from 186 to 190 definitions without changing the API.

The dedicated project route recovers context and the current draft. It reuses
existing quarantine upload, identity-intent and connection-reservation controls.
Stale drafts suppress setup controls and require explicit review and a fresh
context save. Reload requires deliberate project selection and retains only the
exact authorized route. Return opens the same agent at Capabilities; route
headings receive focus on entry. No installed-version or automatic-selection
success is represented.

The focused suites pass 125 editor/navigation, 188 shared session and existing
consumer, and 228 canonical contract cases. Production typecheck/build pass.
A frozen Chromium/HTTPS/PostgreSQL trial at 320, 390, 1024 and 1440 pixels proves
original context save, reload, exact-agent return, draft revision, stale-context
refusal and explicit renewal. Independent SQL verifies four setup records at
revision two, eight exact immutable draft revisions, no active pointers and
unchanged commands, workspaces and connections. Source/build identity and owned
resource cleanup are checked separately.

The first browser trial established persisted effects but screenshot inspection
found retained scroll position on route entry. Two focused regressions failed
before the route-focus repair; a fresh fixture and browser replay now prove
visible heading focus and no horizontal overflow. The earlier result is retained.
Identity/grants, four initial inert drafts and static SPA serving are declared
fixture setup, not deployed-server or issuer qualification. This is the saved
context subset of S104/W-06-C-WT. Full authoring, I20 usability, installed-version
selection and execution remain open; FEAT-036 stays ready/unassessed. See
[saved agent tool setup](development/agent-tool-setup.md).

Saved model local validation is now implemented in the existing project editor,
with original-command uncertainty shared across save, validate and disable actions.
The 166 focused frontend checks and frozen browser/API/SQL evidence are recorded
under FEAT-020. This preserves the distinction between local validation and
provider/runtime qualification; full FEAT-036 delivery remains unassessed.

<!-- /FEATURE: FEAT-036 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-037 reqs=REQ-037 status=ready delivery=unassessed priority=P0 version=29 -->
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

#### ASA and AEP API boundary amendment — 2026-12-04

Follow the [ASA/AEP API boundary](contracts/behavior/asa-aep-api-boundary.md): retain deterministic CaseWorkflow startup on
intake/reopen while making investigation admission a separate durable command.
Allow Case-owned Command/CommandReceipt run_id to be null only with real Case,
generation and workflow-binding ownership. No ownerless receipt or fabricated Run
is valid. The existing outbox delivers one immutable ASA intent through AEP's API;
no database transaction spans HTTP and no second command ledger is introduced.

Reopen preserves seals, old-writer/effect reconciliation, history and denied-state
fences, but grants no execution and needs no remaining execution budget merely to
reopen a ticket. Later execution still consumes remaining aggregate allowances.
Controls target exact admitted bindings; late predecessor results cannot advance
the successor or resolve its ticket. Preserve independent cleanup and verification.

#### Ticket-intake internal contract — 2026-12-04

The [internal ticket-intake interfaces](contracts/behavior/asa-aep-api-boundary.md#internal-ticket-intake-interfaces)
freeze the protected CaseWorkflowRegistration and CaseSourceBinding shapes,
existing journal integration, independent start/generation/authority deadlines,
and source-present/source-absent audience checks. C-10 publishes current approved
registrations only after release/build and runtime qualification; parsed settings
and immutable configuration verification grant no activation authority. C-13
atomically admits ticket state and one start intent without a Run or agent;
C-14/C-16 deliver and validate the registered workflow. Reuse existing identity,
policy, command and outbox owners, preserving approval constraints. The declarations and initial
Case create/detail/receipt routes, current-authority consumers and migration 27
are implemented with focused source/unit proof. Actual HTTP/SQL qualification,
qualified publishers, relay and workflow runtime remain separate pending gates.

#### Ticket initialization authority and events — 2026-12-04

Follow the [initialization foundation](contracts/behavior/asa-aep-api-boundary.md#ticket-initialization-authority-and-case-events):
persist the original private session reference in the immutable command, reuse
one typed current-project authorization resolver, and preserve current source
and audience checks. Public SessionView and historical receipt authorization
remain separate from pending application authority. Logout/rotation fences pending
application without erasing history or substituting a later login.

Case Event requires a real Case, generation and workflow binding, with a nullable
Run association; standalone RunEvent is unchanged. The eventual first application
atomically records the applied receipt, event, projection and cursor while leaving
the ticket received and execution-free. Event consumers, relay and workflow
runtime require their own source and native proof before any delivery claim.

The private authority foundation now records the closed original-session reference
inside new immutable Case command inputs and their digest. A shared typed resolver
separates principal revision from tenant authorization epoch, rechecks database
time after waits, and classifies expired, denied and unavailable authority at its
owner. Public session fields and the three-item HTTP adapter are preserved;
historical receipts use current requesting rights without requiring the original
session to remain live. The internal helper is not worker authentication or a
complete application grant. Independent source/security review, 443 focused unit
checks and scoped quality checks pass.

The original-session authority foundation now has 82 distinct passing native
criteria across six declared trials, including login/session rotation, revocation,
locking, retained history and ledger replay. The first Case trial failed on a
fixture-created partial session; the reviewed successor used the existing actual
session. Product bytes were unchanged across those trials, all independent
cleanup checks pass, and the failed trial remains retained. This is combined
coverage, not one complete 82-case run. It predates the pending-authority resolver
below and does not qualify a C-10 publisher, worker or workflow application.

The later pending-command resolver composes the original human session, current
registration and source/audience owners without writing application state.
Exact validated current revocation is denied; original human/session/command
expiry is expired; missing, malformed, stale or ambiguous evidence is unavailable.
It rechecks database time after reads and before returning a terminal denial.
All 202 focused tests pass, including 58 new controls and 144 existing regressions;
independent review, lint, formatting and scoped types pass. Combined backend
type checking passes 159 files. This is synthetic component evidence; native
locking, authenticated worker identity and final commit authority remain separate.

The Case Event contract is now integrated across the three current schema copies
and generated client identity. All 82 focused ownership/negative checks pass,
including the application registry, while the four original fixture purposes,
RunEvent and all 149 frontend runtime definitions remain unchanged. This is schema
and source proof; no workflow, event persistence or event-stream endpoint is claimed.

#### Case start handoff storage evidence — 2026-12-04

The [handoff storage seam](development/case-start-handoffs.md) uses the existing
command handoff record and runtime grants. Scoped claims acquire tenant, Case,
binding and handoff locks in order, use finite database-time leases and compare
the complete predecessor on acknowledgment. Returned claims contain identifiers
and digests, not private command inputs. Reclaimed, expired or closed work requires
reconciliation; a transport acknowledgment changes no receipt, projection or
application cursor. No relay or Temporal client is mounted.

All 51 unit cases and three actual HTTPS/PostgreSQL criteria pass, including
runtime-role persistence, rollback, scope isolation, concurrent claims and lease
expiry after lock waits. Independent cleanup and exact input checks pass.
Explicit transport observations are fixture inputs, not real Temporal delivery.
C-10 publication, authenticated relay/worker and first application remain pending.

#### Initial command outcome and closure — 2026-12-04

The [ticket initialization contract](contracts/behavior/asa-aep-api-boundary.md#ticket-initialization-authority-and-case-events)
distinguishes receipt-only rejection/expiry from the later terminal seal.
Final negative processing stores its receipt at projection version zero and
advances the contiguous resolved-command cursor, without changing the Case
projection or Event watermark. Unavailable evidence advances neither cursor.
Applied initialization keeps the existing atomic receipt/projection/case_created
transition, with no Run or agent.

Drain all accepted commands and account for children before the normal seal
atomically emits the unresolved Case outcome and required notification. A newer
command under the admission lock returns retry_drain. Reopening also requires
the original create receipt to be applied; a later login cannot bypass rejected
or expired initialization. No new Event type, public field or alternate journal
is introduced. Authenticated worker, persistence, seal and native application
proof remain implementation prerequisites, not established by this selection.

#### Initial Case application storage — 2026-12-04

Preserve the immutable admitted Case and intake and the existing command, input,
receipt, workflow-binding and fence owners. Add only the missing application
storage: one scoped application head and append-only transition, projection and
Case Event records. The transition references the existing admitted command and
final receipt; its retained canonical result is immutable replay evidence, not a
second command or receipt authority. Bind tenant, project, Case, generation and
workflow identity throughout, with exact original intake associations, decision
digest and recovery epoch. Keep resolved-command, transition, projection and Event
watermarks separate; rejected or expired initialization advances the command
cursor while leaving projection and Event at zero.

Enforce the published first-create outcome matrix atomically with scoped foreign
keys, immutable history and deferred consistency checks. Include relevant
old-table-only receipt or binding mutations, scoped to actual Case application
relations; preserve approval-only bindings and legitimate admission sequence
updates. Preserve historical binding and receipt identities without freezing
current fence invalidation or recovery. An unavailable decision writes no
transition. Seal, reopening and later command application remain separate owners.
Use the existing closed Case and Event envelopes, including nullable run_id.

Use additive migration 30 after migration 29, without rewriting earlier migrations
or backfilling an application decision. New storage grants the application runtime
SELECT only. It introduces no writer role, SECURITY DEFINER operation, public or
private API, Activity, workflow, authority boolean or changed Case GET behavior.
The authenticated worker, current build/configuration/recovery fence and commit
owner must be implemented before application writes become available.

Verify populated-predecessor preservation and repeat migration, complete applied
and negative tuples, incomplete-transaction rollback, scoped joins, immutable
replay/conflicts, independent watermarks, old-table-only inconsistency, runtime
write denial and unchanged approval admission. Fixture-owner SQL proves storage
constraints only; it does not prove authenticated Case application. The migration
and four native storage criteria now pass on a frozen candidate, with independent
resource cleanup and unchanged-source checks. This includes manual migration
29-to-30, replay, rollback, immutable outcome tuples and runtime write denial.
The central dispatcher now registers migrations 30 and 31 in order after 29.
Seven separate storage/upgrade criteria now pass on the combined candidate,
covering four manual Case-storage criteria and three historical upgrade paths
with independent cleanup. Authenticated application remains pending.

#### Authenticated initial Case application — 2026-12-04

Select one fixed private Case handler in the existing backend. The trusted
Activity calls commit_initial_create over the mandatory-client-certificate
listener; the server owns SQL and original-human/source resolution. No worker
receives an application database credential. Keep this role separate from the
lifecycle registrar, ASA-to-AEP Run caller, browser listener and recovery owner.

The closed request contains schema_version, command_id, workflow_binding_id,
transition_sequence=1 and decision_digest. Resolve scope and original payload
from stored ownership. The server computes the canonical initial-create intent
digest and compares the supplied digest; outcomes, projections, Events, session
references and authority flags are not request inputs. After authenticating the
real peer, check current worker enrollment, continuing Pod observation, exact
stored command/binding/build and current ordinary C10 authority, then use the
existing pending-human/source resolver. I-09 verification does not supply a
substitute current head or authorize this command operation.

Preserve deployment guard before tenant authority, tenant before session, and
Case before binding locks. All network reads occur outside SQL transactions.
Use fresh database time after waits and immediately before commit, with the
existing ten-second SQL deadline and current revocation/recovery cutoff. An
expired or denied worker cannot write even a negative human receipt.
Applied, rejected, expired and unavailable original-human outcomes retain the
published initial-create matrix and migration-30 storage invariants. Exact
authorized replay returns the saved result; changed semantic identity conflicts.
Do not add seal, reopen, Run admission, task execution or arbitrary transition RPCs.

I-09 proves the exact worker identity, polling, configured routing and installed
CaseWorkflow/build coverage before the real activation/C10 publication. It writes
no Case commands, projections or current C10 heads. Successful initial Case
application and executed PINNED Case routing are separately qualified afterward
through the same ordinary admission and authenticated commit owners, with a real
current head and actual initiating human. No qualification-only Case rows, public
filters, fabricated final results or production bypass are introduced.

Future application grants belong only to the fixed server SQL owner through an
additive migration; preserve migration 30's storage-only evidence and earlier
migration bytes. Test real TLS identities, current cutoff and deadline races,
wrong-role/scope/build/Pod denial, exact replay and atomic first-create outcomes.
Pre-publication worker evidence needs independent observation and positive
cleanup. Successful Case application and executed PINNED Case routing need their
separate post-activation evidence. Implementation and those proofs remain pending.

#### Ordinary ticket-message admission — 2026-12-04

Select the existing ASA `messages_case` API and shared receipt owner, with the
[message admission contract](contracts/behavior/asa-aep-api-boundary.md#ordinary-ticket-message-admission).
Current contributor access and exact authorized replay precede new command
fences. Persist immutable input, received command/receipt, pending SIGNAL intent
and stream sequence atomically under Case-before-binding locks. Preserve the
initial generation deadline and capture the contributor's own initiating session.
Allow ordered admission before initialization applies; do not fabricate an applied
head or make negative initialization a seal. Current C10 and exact stored worker
registration remain authoritative. Bound complete pending-input count and bytes,
including initialization and any control entries, while retaining reserved
control capacity. Missing inputs cannot count as zero. New stale/sealed requests
return 409 before admission mutation; the existing full-product post-seal outcome
requirement remains unimplemented and is not waived by this initial subset.

Forward application migration 32 extends message input constraints without
rewriting prior migrations or approval/create behavior. The implementation owns
cases/service.py, cases/message_migration.py, db/migrate.py, the shared receipt
route, focused unit/native tests and the Case API guide. Admission writes no
message business state, projection, Event, Run, agent or START intent. SIGNAL
delivery, authenticated message application and generation reopening remain
separate later work. No runtime message proof is claimed by this design.

#### Support message frontend — 2026-12-04

Extend the existing SupportTickets detail UI and support-tickets adapter with
the [message form contract](contracts/behavior/asa-aep-api-boundary.md#support-ticket-message-form).
Use current Case/session/permission checks, the unchanged closed CaseMessage,
202/Location and Case/generation receipt validation, explicit receipt refresh,
original-key uncertainty and a separate case-message session marker. Received
admission does not populate conversation history or establish application or
agent execution. No agent/team authoring or AEP call enters Support.

The runtime generator first adds the existing reference-free CaseMessage root,
changing selected runtime definitions from 160 to 161 while preserving all 160
predecessors and public API/declaration identities. That narrow generator/oracle
update is a real shared prerequisite. The UI leaf owns SupportTickets.tsx/tests,
support-tickets.ts/tests, only the session marker union literal, and the existing
support-ticket UI guide. Backend implementation proceeds independently against
the same fixed contract. Scoped combined-source browser/API evidence is recorded
below; persisted conversation, post-seal outcomes and workflow delivery remain
separate work.

#### Received-message transport storage and pending authority

Select two independent private seams under the existing
[message continuation boundary](contracts/behavior/asa-aep-api-boundary.md#received-message-continuation-components).
One fixed SIGNAL handoff owner reuses command_handoffs and the existing bounded
claim/token-CAS pattern; a separate message-specific resolver checks the original
human/session/source context. Neither mounts a workflow, supplies worker/C10
authority, applies a message or publishes an Event. Keep initial START and
create-only resolution unchanged. No migration, new queue or public API belongs
to these seams. Qualify storage/current-authority behavior separately from actual
Temporal delivery, authenticated application and full generation sealing.

Both private components are now implemented. SIGNAL storage passes its final 69
focused controls after 215 earlier regression executions; the counts are not
combined as distinct cases. Message authority passes 231 distinct unit cases,
including 89 new and 142 existing controls. Independent source/security reviews
are clean. Four SIGNAL and ten authority PostgreSQL criteria now pass as part
of a fresh 23-case trial on the frozen predecessor to migration 33 and the later
conversation-contract correction. Its complete locked runtime contains 82
dependencies plus the application; source and runtime remain exact before/after.
The trial also passes nine activation-refusal criteria, in 203.743 seconds total,
with 37 complete API handoffs. Independent cleanup finds all 41 recorded PIDs,
38 groups, 46 ports, 26 directories and exact database resources absent. All 203
memory samples are normal and the monitor joins without forced cleanup. Earlier
failed trials remain separate. This is scoped native proof, not a current full
backend run, authenticated worker execution, real Temporal acknowledgment,
conversation application or Event publication.

#### Received-message application storage — selected forward extension

Implement migration 33 against the existing message/history owners using the
[received-message application contract](contracts/behavior/asa-aep-api-boundary.md#received-message-application-storage).
Preserve all earlier migration bytes and initial-create outcomes. Reuse immutable
case_messages with Case-wide sequence/revision metadata and exact follow-up
command/transition associations; add no second table, queue or writer role.
Generalize only the required initial-only constraints for ordered generation-one
human follow-ups. Atomic applied tuples finalize the existing receipt and append
one message/projection/conversation_changed Event; negative outcomes advance
command/transition cursors without conversation, projection or Event increments.
Unresolved predecessors cannot be skipped, and exact replay preserves all IDs.

The stored initial seed becomes readable only after applied create; rejected or
expired initialization cannot publish follow-ups. Fixture-owned application SQL
may qualify storage consistency and populated upgrade, never worker authority.
Actual authenticated commit, current C10/enrollment, Temporal execution, public
conversation reads and complete seal/reopen remain separate implementations.

Migration 33 and its exact ten-file source increment are now integrated after
independent review. The 135 unit/regression cases, focused lint/format/types and
89 integration collections pass. All six new PostgreSQL criteria now pass in
20.44 seconds, including populated upgrade, ordered positive/negative outcomes,
atomic rollback, immutable older receipts, runtime-role refusal and competing
expected-head transactions. Independent cleanup verifies exact processes, ports,
container/volume and private directories absent, with the memory monitor joined;
captured source and dependency runtime remain unchanged.

The earlier trial's six body passes remain distinct from its failed final import
guard. Its private successor permits only the captured deployment-source prefix
that the unchanged fixture actually prepends; loaded application origins and
hashes remain enforced. All 39 earlier migration files and existing test criteria
are preserved. The worker's index metadata changed without retained original
bytes, so byte preservation there is unproven; its staged entries match HEAD.
Lead integration preserves the lead index, HEAD and unrelated files. This is
actual scoped SQL storage proof with fixture-owned application writes. Separate
combined-migration fixtures, full backend execution, authenticated worker
application, Temporal and release qualification remain pending.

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

Partial application delivery now includes the existing ticket-message route and
received-only admission. The backend passes 237 component cases after correcting
strict scalar validation before exact retry lookup; mutable authority fences
remain after historical retry resolution. Forward migration 32 extends the
existing immutable input journal and is registered centrally. Five historical
fixture/oracle updates retain predecessor and upgrade assertions. All ten declared
native message criteria now pass in one frozen HTTPS/API/PostgreSQL trial,
including authorization, exact retry, concurrency, capacity and rollback cases.
Saved custody observations distinguish the three declared login reads from
unchanged Case/session windows. Independent cleanup confirms owned processes,
groups, container, volume and directories absent; 17 observed listener ports are
sampled evidence, not exhaustive allocation enumeration. Source/runtime bindings
remain exact and monitoring joins. The preceding one-pass/teardown-error trial
remains failed; the successor repairs only its test fixture. These tests use
fixture-owned C10/source prerequisites and qualify received-message admission,
not real Signal delivery or applied conversation state. The separate historical
migration fixture changes are outside this native capture.

The Support message UI is integrated with 181 focused passing executions
(175 rendered XML identities because parameter labels repeat), whole-frontend
types, scoped quality and a private production build. The bundle-size warning
remains visible. The runtime generator adds only the reference-free CaseMessage:
all 160 prior definition bytes and public declaration identities are unchanged;
102 Python and three selected TypeScript checks pass. The existing validator's
two environment pins are aligned only to the accepted transport dependency delta.
One frozen ordinary-login/intake/message/receipt/metadata/reload browser trial
now passes with 26 requests, responses and completions. Independent SQL confirms
the actual browser-session message input, one unchanged initial START, one pending
SIGNAL at sequence two, next sequence three and five journal rows. No additional
START, business-message state, projection, Event, Run linkage or agent is created.
All 19 independent cleanup checks and owner absence pass; monitoring joins and
source/runtime/assets remain exact. The prior C10/source prerequisites are fixture
setup. Original-key uncertainty/409/retry, Signal dispatch, authenticated message
application, full generator qualification and complete workflow acceptance remain
separate. A later metadata-only scope correction preserves the original trial.

#### Case cancellation admission and durable denial — 2026-12-06

The existing public `cancel_case` accepts the closed `CaseControl` and returns
`CancellationReceipt`. Current `task.cancel`, Case object access and source/audience
rights are required before admission, after waits and before replay or status
results. No administrative bypass is introduced. Cancellation targets the current
first-generation Case-owned binding without a Run; applied workflow cancellation,
steering, later generations and investigation drain remain separate work.

The API locks Case fence before workflow binding, then atomically appends one
immutable `cancel` command, input, received receipt and pending cancellation
handoff. It records immutable cancellation evidence and closes both new-work
admission flags. Case-owned fences start with `cancel_requested=false`,
`cancellation_generation=0` and `effect_admission_generation=0`; this first
cancellation advances both generations to one and sets `cancel_requested=true`.
Migration 45 extends only genuine Case-intake-owned predecessor fences; unknown
predecessors fail without partial migration. Unrelated approval fences retain
their existing owner. SQL checks retain the cancellation fence, prevent new
message inputs after it and bind evidence to the command/receipt/handoff/retry.

Exact same-key retries retain the original receipt and generations. A different
request against that canceled generation returns conflict without effects.
Control admission may use the registration's reserved command capacity and does
not require a still-active C10 publication or generation deadline; it still
requires a current human lease and current source/audience rights. The immutable
input records original registration identity and the canceling actor's current
source evidence. Status returns the nested CommandReceipt. Historical create or
message retries remain historical reads and never reopen admission.

Pending start/message owners observe the existing closed admission flags and
cannot claim fresh work; already claimed or ambiguous handoffs retain all prior
evidence and reconciliation obligations. The new cancellation handoff is a
distinct pending kind with no relay/application success claim. Case phase,
objective revision, projections, Events and Run linkage remain unchanged;
`cleanup_pending=true` and `admitted_effects_may_complete=true` remain explicit.
Qualification requires actual HTTP/PostgreSQL admission, replay, denied authority,
concurrency/rollback and independent no-fresh-handoff checks.

The API, M45 storage guards and authority consumers are implemented and locally
verified. The frozen 1,526-file native trial passes all 45 cancellation,
migration and combined checks, including both admission winner orders, exact
replay, minimal task.cancel-only and shared-member authority, foreign-tenant
denial, reserved capacity, lock-wait expiry, rollback, SQL fence/receipt forgery
rejection and preserved handoff reconciliation. Independent API/database reads
confirm received-only receipts and unchanged business state. All 929 Case unit
tests pass. The 37 existing message/handoff/authority/application-storage and
39 intake/storage cases pass; these groups overlap in their ten storage cases.
Fifty historical migration checks pass with one existing framework warning.
Design validation passes 19,026 assertions. Scoped Python/Markdown checks and
read-only source/security reviews have no remaining confirmed findings.

The missing-route baseline and failed test trials are retained separately.
Review corrected relational command ownership, duplicate cancellation journal
admission and retry-response erasure. Test-owned repairs corrected migration
fixture selection, masked PostgreSQL lock observations, shared audience role
inheritance and the declared storage-writer identity. These setup corrections
do not grant runtime authority or convert failed evidence into acceptance.

Independent cleanup confirms 90 recorded API process IDs, 46 directories, one
recorded database container and its volume absent, with 45 API owner closure
pairs. Migration/combined fixture owners additionally enforce their own cleanup;
the independent record is not an exhaustive resource-allocation ledger. Actual
Temporal delivery, authenticated workflow drain, terminal cancellation,
investigation cleanup, later generations, steering, full SLICE-165/W-07 and
deployed acceptance remain open. Fixture C10/source prerequisites are explicit.

#### Support cancellation review and received-only UI — 2026-12-06

The Support ticket detail selects an explicit cancellation control over the
existing Case cancellation API. Current `case.read` and `task.cancel` permit
review independently of chat or contribution permission. The supported target
is the existing first-generation Case with no Run. The review binds the saved
Case generation and objective revision, displays the bounded user reason, and
explains that admitted work may complete while cleanup remains pending.
Confirmation sends one exact `CaseControl` and idempotency key. No command is
sent by opening the page, reviewing, changing a reason or refreshing status.

A closed in-memory outcome record is scoped to principal, tenant, project,
Case and generation. It retains only command identity and uncertainty metadata,
never the reason or retry body. Pending and confirmed cancellation prevent new
message submissions for that Case across navigation and access refresh. Other
Cases remain independent. Original in-flight messages may still return their
own receipts; neither cancellation nor a late message response grants fresh
admission. Server authorization and durable fences remain authoritative.

Only the exact supported `CancellationReceipt` with a correlated command,
committed fence, positive cancellation generation and pending cleanup confirms
admission. The UI never reports completed workflow cancellation or canceled
effects from that receipt. Unknown transport outcomes and malformed or foreign
responses retain uncertainty. A metadata read and a denied retry cannot clear
it. A definite first-request rejection may release its own pending marker;
exact late confirmation may settle only its matching operation. Same-request
retry requires the original mounted body/key and still-valid original server
window, and is invalidated by lifecycle or access changes. A refresh after
confirmation reads only the correlated CommandReceipt and cannot prove cleanup.
Browser storage is unused. Full reload recovery remains a server-authorized
metadata/command responsibility rather than fabricated local continuity.

The selected verification boundary is rendered component/contract testing plus
an actual production-UI to HTTPS/PostgreSQL cancellation journey with fixture
identity and registration prerequisites declared separately. It must verify
one command/fence/handoff, no replacement execution, current permissions,
unknown-outcome barriers and independent cleanup. This is a contribution to
SLICE-081's Web/API control scope. Temporal drain, terminal cancellation,
Task effects, steering and complete W-06 acceptance remain open.

#### Support cancellation implementation and native evidence — 2026-12-06

The selected control is implemented in the Support detail, generated runtime
validators and shared session outcome registry. Explicit reason/revision review
precedes transport. Current read/cancel permission is independent of chat and
contribution. Original body/key and server deadline are retained only by the
mounted form; lifecycle invalidation prevents retry. Unknown and received
markers block fresh messages while keeping other Case scopes independent.
Exact late navigation responses settle only their original operation; access
refresh aborts transport and preserves an unresolved marker.

Focused component and contract checks cover malformed/foreign receipts,
definite first refusal, denied retry, original deadline retention, maximum
Unicode reason, page lifecycle, access loss, navigation, concurrent message
settlement and correlated status reads. Production-build Playwright verification
exercised real HTTPS creation/cancellation, review, receipt GET, SPA navigation
and access refresh against PostgreSQL. Independent SQL observed one Case and
one create plus one cancel command, the exact received receipt/input/pending
handoff, a closed Case admission fence and unchanged no-Run projection.
Inputs remained frozen during the trial and all fixture owners completed cleanup.

Identity, registration/source prerequisites, loopback TLS and same-origin static
serving were declared fixture setup. This proves the selected local Web/API
contribution, not deployment qualification, workflow drain, terminal cleanup,
Task effects, steering or all of SLICE-081/W-06. The broader feature remains
unassessed. A full reload ends the local marker; durable admission enforcement
continues to belong to the server.

#### Verification Evidence

The component evidence above is source-bound local verification. The wider
workflow feature remains unassessed; workflow application, runtime authority and
deployed qualification remain separate. Prior failures
and extraction evidence remain intact.

#### Committed Case detail reader — 2026-12-06

The existing Case GET now consumes the latest committed M30/M33 projection
through one scoped SQL snapshot. Join the application head and exact immutable
projection, validate their original intake/binding and canonical associations,
and refuse missing or ambiguous positive state. Absent progress or negative
initialization retains the admitted projection zero. Pending and negative
message commands do not fabricate a version increment. Existing deferred
constraints retain receipt/transition/Event consistency ownership.

Current permission, content eligibility and original source/output-audience
checks precede the read; source and session expiry remain checked before
publication. Generate the existing reader/authority/version-bound cursor rather
than reusing stored cursor bytes. No application write, new route, schema,
database privilege, event stream or execution authority is introduced.

The baseline native regression returned projection zero despite committed
projection one. The final 262 focused Python cases and 17 HTTPS/PostgreSQL
criteria pass: seven new reader checks and ten storage/upgrade regressions.
Independent SQL checks compare projected versions and unchanged business state;
real uncommitted/rollback reads, source revocation and removed shared membership
are covered. Frozen source and exact owned-resource absence are verified.
Earlier cursor-comparison and predecessor-fixture failures remain separate.

Application tuples are explicit fixture-owner prerequisites. These results
qualify the reader, not authenticated application, Temporal, conversation/Event
delivery, Run execution, deployment or full S029/W02-C1. See the
[detail-reader guide](development/case-projection-reads.md). FEAT-037 remains
ready with unassessed full delivery.

<!-- /FEATURE: FEAT-037 -->

<!-- markdownlint-disable-next-line MD013 -->
<!-- FEATURE: FEAT-038 reqs=REQ-038 status=ready delivery=unassessed priority=P0 version=33 -->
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
and activation remain subsequent work. Before historical receipt lookup, current
authorization must be followed by exact positive safe-integer admission for
expected_revision and a selected profile.revision. Integral floats and booleans
cannot reuse an integer command's canonical retry identity. Recheck CAS under
the existing row lock and reject advancing beyond the safe-integer ceiling.
Preserve exact integer replay, immutable history, active predecessors and
incomplete draft persistence; this repair adds no activation authority. The
four-file repair is integrated after independent source and evidence review.
Twenty causal cases reproduce seven failures before repair and all pass afterward;
29 owner controls and ten actual local HTTPS/PostgreSQL cases also pass. Existing
integration case bodies are preserved. Independent resource cleanup and exact
source/runtime checks pass; the existing type-checker body-coverage limitation
remains. These results qualify strict inert-draft revision admission only.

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

#### Startup authoring choices boundary — 2026-12-03

Expose one bounded project GET `agent-authoring-options` under current
`project.agents.read`. An explicit optional `Settings.deployment_profile` is the
only source. Validate and detach it at startup, requiring exact public-origin
binding to the API settings. Missing input returns unavailable after authorization;
malformed input rejects startup. No configuration loader, table, service or inferred
default is introduced. This immutable startup input does not establish signed,
currently active configuration or a configuration generation.

Return `AgentAuthoringOptions` with exact tenant/project, existing release identity,
source `startup_configuration`, declared configuration digest, computed full-profile
SHA-256, sorted resource/budget choices and `qualified_for_runtime=false`. The
projection digest binds canonical JSON of the complete response excluding that
digest. Include only runtime resource IDs and request/limit quantities plus the
existing budget profile fields, bounded to 32 resources and 64 budgets. Exclude
endpoints, namespaces, bindings, SecretRefs, private paths and internal reserves.
Use explicit IDs and quantity summaries; no display metadata or recommendation is
invented. Make safe-integer ceilings explicit in the existing budget schema.

One product-owned validation/indexing helper serves the existing compiler and
projection. Validate canonical finite integers, unique references, child budget
ordering and the existing resource-policy sample/node ordering, request/limit,
memory reservation, watermark and response-reserve invariants. Keep the independent
synthetic design predicate as an oracle, never a runtime dependency. Reject malformed
unselected profiles too. Return detached values; caller mutation cannot alter the
retained startup snapshot or later responses.

Draft saving still permits incomplete intent and unresolved references. Do not add
an active-configuration token or projection CAS to inert draft commands. The UI
requires explicit available resource/budget choices for its new-draft flow, clears
stale scope responses and labels the result as a draft whose configuration is not
checked. Later validation/activation must resolve the exact signed current revision,
model/tool grants and readiness; these choices confer no runtime authority.

The prior baseline lacked this projection and could not safely invent
resource/budget IDs. A separate catalog service or new active-configuration
database is unnecessary for inert draft authoring. Revisit the input owner when authenticated configuration
import/activation is implemented. Test allowlist privacy, complete source/scoped
response digests, numeric limits, immutable snapshots, missing/mismatched input,
current authority and no effects, including unresolved draft saves when options
are absent. The backend is now implemented and reviewed: 116 affected unit and
actual HTTPS/PostgreSQL tests pass, including all five safe-integer boundaries,
privacy, current authority before unavailable, immutable snapshots and incomplete
draft persistence without options. Four generated-client oracle cases and 177
independent Python parity cases pass. Static design validation passes 17,482
assertions before this delivery-note update. New-draft UI and local browser
persistence evidence follows below; these checks establish no active configuration
or runtime readiness.

The first new-draft editor offers Conversation only for every profile and Custom.
Profile instructions/examples and exact identity seed the purpose; suggested
capabilities remain visibly unconfigured. Require explicit resource/budget choices
and three positive user-entered safeguard requests within their own schema bounds.
Show budget ceilings separately: do not map calls to model steps, round duration,
clamp valid zero-cost/subsecond budgets or invent defaults. Incomplete drafts may
retain incompatible requests; configuration checking owns effective eligibility.
Show Configuration not checked and save through the existing draft operation.
Other safeguard presets, checking, activation and work remain subsequent steps.

#### Explicit model-setting compatibility — 2026-12-04

Add one small deterministic product helper beside configuration compilation to
compare ModelSelection with SupportedModelSettings. Validate both complete
contracts before interpreting values; reject malformed or internally inconsistent
support metadata, nonfinite numbers and integer coercion. Retain the independent
design oracle rather than importing it into product code. No provider probe,
configuration lookup, API route, persistence, dependency or new public schema is
needed for this calculation.

Return stable compatibility diagnostics only. Explicit settings require qualified
support, an equal capability digest, a supported reasoning effort, an available
inclusive temperature range and a positive output-token count within the stated
maximum. Reject reversed bounds and recommendations outside the supported set.
Preserve unspecified settings without defaults. An all-null request can have no
setting conflicts but establishes no model eligibility, evidence authenticity,
current grant, configuration validation or activation. Caching stays with its
existing owner. Future lifecycle callers must acquire current authoritative
capabilities and enforce those separate prerequisites.

Retain all six independent model-settings oracle scenarios. The historical
unknown-support fixture contains malformed unavailable metadata: product code
must reject its complete contract, while a separate valid unavailable record
exercises the unqualified diagnostic. Do not weaken schemas or alter the oracle
to force identical diagnostics. Also verify exact bounds, stale evidence, malformed
support, unsafe numbers, integer coercion and unchanged caller inputs. Keep
diagnostics detached from input records and test the installed product module.
This is a compiler prerequisite; it does not complete ACR-01/ACR-02 or expose
lifecycle endpoints.

#### Test-First Success Criteria

- TDD-038: Demonstrate that violating the negative criterion is rejected at its
  authoritative boundary, then observe the successful scoped transition and
  independent postcondition.

#### Durable agent configuration check — 2026-12-04

Select the [existing validation endpoint and owners](contracts/behavior/platform-and-agents.md#durable-agent-configuration-check).
One optional protected startup candidate is authenticated through the existing
original-byte signature/assembly owner and must exactly match the already supplied
profile, public origin, release and physical deployment/environment bindings.
Missing input becomes an explicit draft blocker; invalid input fails startup.
It establishes candidate identity for checking, never current activation authority.

The route checks current author/content authority and exact revision/digest, then
resolves the original receipt before new CAS or candidate checks. It changes only
diagnostic state and blockers, preserving immutable settings, revision and active
predecessor. Existing receipt storage retains a private record/check envelope;
only the saved AgentDefinition projection is public. Model, installation and
capability authority remain independent blockers. This first increment cannot
produce validated while the current model resolver is absent, and invokes no
provider, workspace, Run or tool. Canonical retry-key admission follows the exact
public single-header grammar. No new store, service, DTO or migration is needed.

Implement the signed candidate loader, reference diagnostics and existing API
route as one bounded owner. Prove startup/replay/CAS/rollback/current-authority
behavior; successful current validation and activation remain separate work.

#### Initial activation admission — selected blocked boundary

Implement the existing activate_project_agent operation and AgentDefinitionCommand
through current content/project session authority, project.agents.manage, strict
revision/digest checks, canonical retry identity and fresh post-wait authority.
Lock and compare the exact current candidate and active predecessor. Saved
diagnostics or a manually validated row are not current activation authority.

Select HTTP 409 with unchanged state when current model/configuration or selected
installation/capability authority is unavailable. The ordinary exception path
rolls back: do not write an activation receipt, rewrite the existing validation
receipt/diagnostics, move the active head or create a revision or work. Existing
authentication, permission and malformed-input statuses keep their meanings.
This is a known rejected attempt, not a durable successful activation subreceipt;
do not introduce a second receipt model or a supplied eligibility flag.

The current model authority resolver remains absent. This increment therefore
has no successful activation producer. Actual eligible activation, atomic head
movement and successful replay require that real owner and the existing complete
authority checks. Create-agent create/validate/activate composition and full
ACR-01/02 remain open. Do not enable a frontend success path using fixture state.

The bounded assignment owns agents/service.py, focused activation unit/native
cases and the agent-drafts guide. Preserve existing create/revise/validate and
original-key retry behavior. Verify unavailable authority, forced scope, wrong
revision/digest, permission loss and expiry after lock waits without any draft,
active predecessor, workspace, Run, model/tool call or schedule mutation.

This four-file blocked boundary is now implemented and source/security reviewed.
Its 139 passing unit cases comprise 37 new activation controls and 102 inherited
passes; eight unchanged optional signature cases remain skipped in that scope.
Existing create/revise/validate functions and prior native cases are preserved.
All nine new PostgreSQL criteria now pass in the independently reviewed 23-case
frozen trial recorded under received-message transport storage. Actual lock-wait
expiry, denied replay and state preservation are observed. That trial predates
migration 33 and the conversation-contract successor; it does not establish a
current full backend run, successful activation or complete ACR-01/02.

#### Saved capability API revision evidence — 2026-12-04

One affected native API/PostgreSQL criterion now verifies saved capability
revision and exact replay, including all five edited fields, preservation of other
capabilities and immutable predecessors. Independent database and cleanup checks
pass on its frozen candidate. This is one API/storage criterion, not a complete
suite, capability browser journey, activation or execution qualification.

A separate local browser trial now passes ordinary empty-context login, a five-field
capability revision through the WebUI, read/reload and an original-key API replay.
The replay is separate API evidence, not a UI lost-response retry. All 36 requests
have responses and finished events, with no failed requests or browser errors.
Independent observations across 50 SQL tables preserve the 46 protected families,
immutable predecessor and inactive draft; one new revision and receipt are
produced, with a single current head. All 18 cleanup checks pass, five owned processes are absent and the
memory monitor joins. Source, runtime and assets remain exact. The earlier failed
trial is retained. Synthetic issuer, catalog/grants and initial draft are declared
fixtures; this qualifies the scoped UI/API/storage journey, not provider trust,
activation, runtime execution or a complete slice.

#### Repository workspace amendment — 2026-12-05

Apply the [repository workspace isolation contract](contracts/behavior/repository-workspaces.md#preparation-and-isolation).
A private Git copy plus task worktree/branch is the writing default; the user's
checkout is never a task fallback. Verification/integration use separate Git
custody and execution resources, including tests that can write files or mutate
shared state. Source hooks/settings/setup are untrusted and cannot install tools
or widen authority. Read-only snapshots, bounded compatibility and explicit
cleanup/recovery retain their existing workspace/resource owners.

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

The initial agent-validation backend is implemented and integrated. All 196
distinct component checks pass, including eight original-signature startup cases,
with independent source/security review and focused quality checks. Seven native
HTTP/PostgreSQL test cases now pass in 49.64 seconds, but their enclosing trial
fails its cleanup lifecycle. Seven API ownership handoffs remain incomplete;
their original signal exit codes were not retained. Independent checks establish
recorded resource absence, and the exact stalled controller was disposed under
existing authority: exit 137, monitor terminated but not joined. Preserve that
failed outcome separately from the seven passing test bodies. The private
observer's signal/final-handoff repair now passes causal controls and independent
review. One fresh replay of the same seven criteria passes in 50.81 seconds with
all seven ownership handoffs complete and lifecycle exit zero. Independent checks
confirm ten recorded processes, eight groups, eight fixture directories, fourteen
recorded listener ports, the exact PostgreSQL container/volume and private
temporary directory absent. All 53 memory observations are normal and the monitor
joins without forced disposal. Frozen source/runtime inputs remain exact. This is
the seven declared PostgreSQL/HTTP criteria, not full-backend, activation or whole
slice qualification; the earlier failed trial remains unchanged. Two older outer-supervision
batches retain command/exit summaries without original tool chunk IDs; that
operational evidence limit remains explicit. The configured candidate is checked
before pools open; missing current model/installation/capability authority keeps
draft blockers. No successful activation, provider execution or whole-slice proof
is claimed. The Check configuration WebUI is now integrated with 149 passing focused test
executions (147 XML display identities; distinct parameter cases share one
label), type/lint/format checks and a private production build. Its exact six-file
source and 136 evidence bindings passed independent review. The UI explicitly
checks only the saved candidate, preserves original-key uncertainty, clears
protected state on authority loss and accepts only the unchanged resource
projection plus declared draft diagnostics. One frozen browser/API/PostgreSQL
journey now passes with 35 requests, responses and completions: Check configuration
shows the two declared unavailable blockers, and reload preserves them. A separate
original-key API replay passes; it is not a UI retry claim. Independent SQL over
50 tables confirms diagnostics-only changes, one receipt and unchanged revision,
head and active pointer; replay changes nothing. All 18 cleanup and five process
absence checks pass, monitoring joins, and source/runtime/assets remain exact.
The fixture intentionally supplies no protected validation candidate; successful
configured validation, provider execution, activation and whole-slice acceptance
remain unqualified.

Partial local delivery: the canonical profile catalog API and scoped AEP
previews use the release-owned catalog, current project permission checks and
the shared session client. Nine profiles remain versioned starting content;
Custom is blank General. The draft API now creates, lists, reads and revises
immutable project-owned settings with current authority, atomic retry receipts,
revision CAS and forced tenant/project isolation. Application migration 6 adds
revision rows and scoped heads; revision writes preserve an active predecessor.
New settings remain draft with configuration_not_checked. Saving grants no
capability and starts no work. The saved-draft UI revises purpose, resource/budget
references and three requested usage limits while preserving other capabilities,
exact current revision and the shared session boundary.
The new-draft editor now implements the conversation-only boundary above.
Configuration checks, activation and other workspace/tool services remain pending;
see the
[agent draft guide](development/agent-drafts.md).
The pure agent configuration compiler additionally resolves exact release and
deployment resource/budget references from one supplied profile, returning
detached records and source digests. This does not authenticate a signed current
revision, establish grants/model readiness or activate an agent; see the
[compiler boundary](development/agent-configuration.md).

#### Authoring step orientation and keyboard focus — 2026-12-06

The existing new and saved draft editors share one presentation owner for the
Purpose, Capabilities and Review step indicator. Use an ordered list with one
current step and a visible heading naming the step and its position. On an
in-place step transition, move keyboard focus to that heading after React commits
the updated content. The heading is outside the normal Tab sequence; Tab moves
into the new step's controls. Initial mount and same-step data refreshes do not
take focus. Preserve entered values and the existing explicit forward/back
controls, validation, permissions, uncertainty barriers and save semantics.
No mutation is admitted merely by moving focus or changing steps.

This selected ACR-12 contribution repairs lost focus when a wizard replaces the
currently focused navigation button. It adds no form library, routing, dependency,
API or authoring authority. Test actual rendered new/saved editors for focus,
current-step semantics, retained inputs and unchanged mutation counts, including
invalid transitions and asynchronous choice updates. A frozen production build
must exercise keyboard navigation and usable authoring layout at 320, 390, 1024
and 1440 px against the real local HTTPS API and PostgreSQL. Declare synthetic
identity, author grants and startup choices as fixture prerequisites; saving and
revision creation remain product-owned and require independent database proof.

Unavailable models, tools and effective settings remain visibly unqualified.
These checks do not complete all ACR-12 journeys, I20 usability qualification,
SLICE-107, W-06, activation or Start work. The current source still lacks their
broader product-owned prerequisites. Initial editor-entry and save-result focus
are outside this selected in-place step transition contract.

The shared step presentation is implemented. Both original focus regression
checks fail before the repair; all 162 affected editor checks pass afterward,
including initial/asynchronous focus preservation, invalid navigation, retained
purpose and no implicit writes. The production TypeScript/Vite build, frontend
formatting and lint pass with existing warnings. Design validation passes 19,037
assertions. Two pre-existing canonical Markdown blank-line findings remain.

The frozen production browser trial passes at all four declared viewport widths.
Keyboard-only Tab, Enter, input and native select typeahead traverse the new and
saved editors; each in-place transition focuses its heading, Tab enters its
controls, entered purpose survives back navigation, and no horizontal overflow
is observed. Each journey creates one draft, saves one revision, explicitly checks
configuration and reloads the persisted revision and blockers. Independent SQL
matches all eight immutable settings/digests across four definitions, revision-two
draft heads and null active pointers, with no new work commands or model
connections. Custody and all 921 frozen inputs remain unchanged. Browser, API,
database, volume and protected cookie cleanup are independently verified.

Two earlier harness attempts stop at project selection before creating drafts;
their failed evidence is retained. A bounded key-event probe establishes native
select typeahead on this host. The successful replay changes only that harness
interaction and uses fresh browser contexts. These are scoped local UI/API/storage
results with declared prerequisites, not completion of the wider acceptance
boundaries above.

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

The saved-draft capability extension changes resource/budget references and
three requested usage limits while preserving other settings and exact retries.
Replacement profiles must come from validated current scoped choices. Unchanged
unresolved references remain valid inert draft input, including purpose-only
edits when choices are unavailable. Requested limits are independent of declared
ceilings; saving neither clamps them nor grants effective access. All 111 focused
saved/new-draft tests, full type checking, lint/format and build pass. These are
historical component checks. The later accepted local capability-revision browser
trial documented in the [agent draft guide](development/agent-drafts.md) verifies
all 36 request completions, ordinary UI revision/read/reload, separate original-key
API replay, SQL invariants and cleanup. The distinct Check configuration browser
journey remains unrun.

The new-draft editor passes a 661-test frontend run; after final path-character
validation cleanup, 67 focused cases, type checking, production build, lint and
independent review pass. A separate frozen production frontend passes actual
local HTTPS/API/PostgreSQL create, refresh, detail and full reload with explicit
project reselection. Independent read-only SQL verifies exactly one draft head,
revision and receipt, exact settings/digests, null active revision, unchanged
authorization/audit state and no execution records. All 936 source files and built
assets remain unchanged; narrow layout, empty browser storage and exact cleanup
checks pass. One earlier harness text mismatch is retained; only that expectation
changed for the fresh trial. Controlled issuer and harness-served static assets
bound this proof to local inert draft persistence, excluding deployed ingress,
complete accessibility, configuration readiness, activation and execution.

The product-owned explicit model-setting helper is implemented independently of
the design oracle. It validates complete inputs and metadata before returning
stable detached compatibility diagnostics; no defaults, provider calls or lifecycle
authority are introduced. All 188 focused and affected cases pass, including 73
new cases. Lint, formatting, types, guide checks and independent review pass.
An sdist-built wheel passes 12 checks in a separate isolated installed environment
with exact module/schema bytes and no source imports. That installed proof uses
call guards, not OS-enforced network isolation. The malformed historical
unknown-support oracle fixture remains unchanged and is rejected by the complete
product contract; valid unavailable support has a separate diagnostic case.
This is a compiler prerequisite, not complete ACR-01/ACR-02 acceptance.

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md);
[Native builder and storage](contracts/behavior/portable-execution-profiles.md).
Apply WSL-01–WSL-08, NBUILD-01–NBUILD-08 in addition to the inherited
acceptance, with exact first owners in
[implementation.json](contracts/implementation.json). Design readiness does not
satisfy runtime qualification.

The shared compiler now also checks all eight distributed_execution quantities
as exact integers and requires pending Run limits to satisfy
project <= tenant <= global. Canonical schema validation owns closed shapes and
ceilings; the shared helper supplies no defaults or clamping. Compiler, startup
authoring choices and authenticated configuration assembly use the same owner.
Distributed fields stay outside the authoring projection while its complete
source digest binds them. This is admission validation, not runtime enforcement.

Fifteen pre-fix compiler/startup and correctly signed assembly failures are
retained. All 217 focused checks, including 72 assembly cases, pass; one actual
HTTPS/PostgreSQL authoring-options case with valid lowered limits passes and
preserves the original scope/digest/no-write assertions. Independent six-file
source/evidence review, lint, formatting and owned cleanup checks pass. Runtime
capacity, resource observations, Run dispatch and full W-01-C14 remain unqualified.

#### Synthetic setup-receipt and workspace-binding evidence

The existing authoring validator now includes ten sequential setup-receipt cases
and 32 concrete workspace-binding cases. Current ownership and permission checks
precede tenant/principal/project/agent-scoped receipt lookup. Canonical operation,
target and body digests preserve exact original-result replay before later CAS;
changed bodies and failed transitions leave both detached stores unchanged.

Schema-valid selection, attachment, capability and execution records join exact
tenant/project/workspace, agent revision, principal and binding identities. Two
attachments narrow selected capabilities independently through the existing
intersection oracle, without mutating shared definitions or granting runtime
authority. Both new fixture families use the existing authoring runner.

Independent review accepts six files and 84 bound evidence artifacts. All original
fixture values and ordered case identities are preserved; 16 focused tests pass
and two pre-implementation negative controls remain retained. Lint, formatting
and scoped Markdown checks pass. The subsequent combined static candidate passes
17,903 assertions, including 454 authoring assertions, with independent evidence
review as recorded under FEAT-001. These synthetic checks do not prove database
atomicity, HTTP replay, installation,
current runtime authority or complete dependency closure. The complete workspace
dependency and subsequent tool/user journeys remain open.

#### Positive activation — selected authority composition

The positive successor consumes the
[qualified model/publication boundary](contracts/behavior/model-provider-administration.md#initial-anonymous-model-qualification-and-publication):
current signed configuration, actual project-model qualification/publication,
current gateway boot/load, and existing authorization owners. Successful agent
activation atomically advances its exact head and records its existing successful
subreceipt; saved diagnostics remain insufficient. Recheck current authority,
heads, policy/recovery and database-clock expiry after waits and before commit.
Preserve draft blockers for missing optional owners. Agent operations create no
workspace, model call, Run, tool execution or schedule. Existing blocked-activation
and scoped native evidence does not qualify this positive path.

#### Private saved tool-setup context — 2026-12-06

The existing GET/PUT agent tool-setup contract now has an original HTTP and
application-storage owner. Context is keyed by tenant/project/agent/principal,
with current read/manage permission, exact draft revision/digest and independent
setup CAS. Return navigation is the closed tools-and-knowledge step. Stale draft
context remains recoverable for display. Exact retries return their original
response after current authorization, even after subsequent draft/context writes.
Saving context does not create a workspace, install a tool or select capabilities.

Migration 50 creates empty forced-RLS storage with immutable identity columns,
actual draft/principal foreign keys and narrow runtime grants. A head share lock
precedes a fresh immutable-draft read and private-context lock. Concurrent first
inserts choose one winner. Non-null installation references require current tool
read permission and fail unavailable until genuine project inventory can verify
an installed version; uploaded packages and browser claims are insufficient.

Thirty-three actual local HTTPS/PostgreSQL cases pass, including private recovery,
immutable replay, concurrent first/subsequent saves, current permissions after
waits, exact integer types, a real draft-update race, RLS and privileges, atomic
receipt rollback, and original M49 upgrade with late DDL failure and no backfill.
Identity and grants are explicit fixture setup; timing gates alter no product
state. Focused existing unit controls pass 339 cases with nine optional signature
cases skipped for the absent pinned signing executable. These are scoped
S039/W-02-C141 saved-context results. Browser callback, installed-version recovery,
selection, positive activation and Run execution remain open; FEAT-038 retains
ready/unassessed status. See [saved context](development/agent-tool-setup.md).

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
<!-- FEATURE: FEAT-040 reqs=REQ-040 status=ready delivery=not-started priority=P0 version=3 -->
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

The bounded private-text upload and immutable revision increment is specified in
FEAT-009. It materializes the ready-artifact admission projection and authorized
immutable revision read without changing source entitlement, global Run/case
artifact ownership or the Kubernetes production baseline. Local qualification
and full workspace lifecycle delivery remain separate.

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
