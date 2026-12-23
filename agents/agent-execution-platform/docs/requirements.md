<!-- markdownlint-disable MD001 MD024 -->
<!-- markdownlint-disable-next-line MD013 -->
<!-- maintain-project-specs:requirements:start schema=maintain-project-specs/requirements-v2 -->
# Agent Execution Platform requirements

Edition **1.41**, active design revision **2026-11-25**, based on snapshot `da66992e4bfe7908578412797f297f22048821490dbcc95fcb882ff8f27b60c6`. Accepted product intent; local implementation is in progress, with partial evidence recorded in the design. Full milestone delivery remains incomplete. See [documentation index](README.md), [traceability](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv) and [design closure](reports/design-closure-2026-11-25/closure.md).

## Product constraints

The product is open source under Apache-2.0 and vendor neutral. Standard
Kubernetes/Helm is the production baseline. No Nebius account, CLI, identity,
registry, model or telemetry service is mandatory. Nebius internal use is one
optional profile; other customers can use their own environment. Third-party
licenses remain separate and the baseline must be self-hostable with OSS
dependencies. Managed/commercial integrations are explicit optional profiles.
Selected local foundations are implemented. Broader application, deployment and runtime qualification remain incomplete; partial checks do not satisfy whole-feature acceptance.

## Design sign-off tooling

A project-owned deterministic validator must make the complete active design
package independently reproducible from a relocated checkout. It accounts for
every fixture family, current contract invariants and qualification input;
unknown coverage and stale evidence fail. Reports bind the exact checked bytes
and toolchain. Static success never advances application delivery or runtime
acceptance. Validation requires no private source folder, cloud credentials,
archived executable or network access after dependency installation.

## Delivery traceability

The delivery map must account for every current design document and normative
obligation, implementation package, phase and recovered slice. Preserve stable
slice and criterion identities, declared dependencies, phase exits and the
separate candidate and production qualification boundaries. Every source needs
an explicit role; every current obligation needs an owner or a visible, scoped
reconciliation gap. Historical definitions and completion evidence remain
distinct from current requirements and verified delivery.

Completeness checks must detect omitted or newly added documents, sections,
contract identities, stale source bindings and unresolved mappings. A counted
file, matching identifier or component test cannot by itself prove semantic
coverage or full-slice completion. Missing historical definitions and unverified
evidence must remain visible. The map must be portable without private workflow
state and must never start an archived scheduler or authorize runtime effects.

<!-- REQUIREMENT: REQ-001 status=active priority=P0 type=feature -->
### REQ-001: Administrator capabilities and connections

#### User Story

Administrators can register, test and activate exact connection revisions with separate configuration, credential and lifecycle permissions.

#### Acceptance Criteria

- AC-001-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/administration-and-connections.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-001-2: Execute ADM-01, ADM-02, ADM-03, ADM-04, ADM-05, ADM-06, ADM-07, ADM-08, ADM-09, ADM-10, ADM-11, ADM-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-001: A failed replacement preserves its predecessor; stale enablement cannot override a later disable.

#### Validation Method

Check source → REQ-001 → FEAT-001 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[SMTP configuration and effects](contracts/behavior/smtp-email.md); [Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply SMTP-01–SMTP-10, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-001 -->

<!-- REQUIREMENT: REQ-002 status=active priority=P0 type=feature -->
### REQ-002: Agent execution and skills

#### User Story

Run bounded SDK agents in dedicated trusted runtimes, with application-owned admission, context, delegation, budgets and independent review and verification.

#### Acceptance Criteria

- AC-002-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/agent-execution-and-skills.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-002-2: Execute X-25, X-27, X-28, X-34, CTX-01, CTX-02, CTX-03, CTX-04, CTX-05, CTX-06, CTX-07, CTX-08 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-002: No shared unrelated-Run runtime, ambient authority, nested unadmitted dispatch or success inferred from SDK output.

#### Validation Method

Check source → REQ-002 → FEAT-002 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md); [Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply AIQ-01–AIQ-06, CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-002 -->

<!-- REQUIREMENT: REQ-003 status=active priority=P0 type=feature -->
### REQ-003: Agent feature and context-engineering roadmap

#### User Story

Implement selected agent capabilities in their recorded order and retain every AF-01–AF-45 disposition and qualification condition.

#### Acceptance Criteria

- AC-003-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/agent-feature-roadmap.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-003-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-003: Deferred summaries, compaction and extra modalities remain disabled; rejected SDK memory and hosted-tool authority remain absent.

#### Validation Method

Check source → REQ-003 → FEAT-003 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-003 -->

<!-- REQUIREMENT: REQ-004 status=active priority=P0 type=feature -->
### REQ-004: Agent resource management and self-monitoring

#### User Story

Enforce finite CPU, RAM, storage, PID, time, output and queue budgets from trusted observations, including cleanup and recovery reserves.

#### Acceptance Criteria

- AC-004-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/agent-resource-management.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-004-2: Execute RM-01, RM-02, RM-03, RM-04, RM-05, RM-06, RM-07, RM-08, RM-09, RM-10, RM-11, RM-12 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-004: Unknown observation or uncontrolled writers cannot free reservations; warning alone does not stop compliant work.

#### Validation Method

Check source → REQ-004 → FEAT-004 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

#### Explicit resource policy and continuous recovery

The current signed resource policy uses schema version 2, an explicit independently
qualified response reserve and ceiling percentage boundaries with strict rounded
ordering. No universal byte floor or omitted-value default supplies authority.
Every workload profile declares closed recovery rules; the policy carries a signed
inline platform qualification declaration. Required continuous metric/condition
proof arrays retain original receive custody and never qualify themselves.

Recovery candidacy requires complete fresh continuous evidence, current independent
authority and retained reservations. Preserve the earliest stop deadline across
unknown samples, retry and restart; no wall-clock or polling renewal is permitted.
A lost lease or committed stop requires original-owner reconciliation, fresh resume
and a new admitted execution epoch. Pure results cannot dispatch or release capacity.

Validate exact original schema/identity joins, independent arithmetic agreement,
all-scope continuous coverage, conservative clock conversion, replay/CAS and retained
stop history. Source preparation remains distinct from original-owner runtime proof.

<!-- /REQUIREMENT: REQ-004 -->

<!-- REQUIREMENT: REQ-005 status=active priority=P0 type=feature -->
### REQ-005: Built-in specialist agents and independent model bindings

#### User Story

Offer bounded specialists with independently selected model bindings and typed assessments; mandatory reviewer and verifier duties remain independent.

#### Acceptance Criteria

- AC-005-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/builtin-specialist-agents.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-005-2: Execute SA-01, SA-02, SA-03, SA-04, SA-05, SA-06, SA-07, SA-08, SA-09, SA-10, SA-11, SA-12 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-005-3: New mandatory-duty assignments select the exact current root,
  reviewer and verifier revisions after acquiring their ordered head locks.
  Retain immutable authored references and real stored authors; a historical
  assignment never follows a newer head or grants activation or execution.
  Current policy, authorization, revocation and custody checks still govern use.

- AC-005-4: Successful model consumption retains genuine current runtime and
  settings/cache originals. Detached process captures, synthetic capability
  diagnostics and unavailable/null evidence cannot substitute for those originals.

- AC-005-5: Current specialist input validation rejects foreign Python values
  before invoking their methods. Published migrations retain the exact source
  bytes and import paths used to compute their historical identities.

#### Negative Criteria

- NC-005: Optional helper settings and Judge cannot remove mandatory independent verification or grant recursive delegation.

#### Validation Method

Check source → REQ-005 → FEAT-005 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-005 -->

<!-- REQUIREMENT: REQ-006 status=active priority=P0 type=feature -->
### REQ-006: Cache and Redis

#### User Story

Use Redis only for disposable cache and hints with fresh owner authorization, scoped versioned keys, finite validity and bounded bypass.

#### Acceptance Criteria

- AC-006-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/cache-and-redis.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-006-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-006: Cache entries never own approval, effect, task or budget truth; enablement requires measured benefit.

#### Validation Method

Check source → REQ-006 → FEAT-006 → W-07 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-07 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-006 -->

<!-- REQUIREMENT: REQ-007 status=active priority=P0 type=feature -->
### REQ-007: Capability registration and configuration

#### User Story

Compile a signed immutable capability and role dependency closure; activate exact reviewed bytes with immediate revocation fences.

#### Acceptance Criteria

- AC-007-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/capability-registration-and-configuration.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-007-2: Execute CAP-01, CAP-02, CAP-03, CAP-04, CAP-05, CAP-06, CAP-07, CAP-08, CAP-09, CAP-10, CAP-11, CAP-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-007: Installation success, metadata or dependency expansion cannot grant execution rights or erase a later denial.

#### Validation Method

Check source → REQ-007 → FEAT-007 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md); [Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply WSL-01–WSL-08, AUTO-01–AUTO-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-007 -->

<!-- REQUIREMENT: REQ-008 status=active priority=P0 type=feature -->
### REQ-008: Channels and public API

#### User Story

Expose strict scoped APIs and thin channels with durable actor-bound idempotency, authoritative receipts and replayable authorized SSE.

#### Acceptance Criteria

- AC-008-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/channels-and-public-api.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-008-2: Execute X-21, X-22, X-23, X-24 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-008-3: Every operation declaring X-AEP-Contract-Identity rejects a well-formed but
  mismatched identity with HTTP 409 and code contract_mismatch before mutation effects.
  Missing or malformed required identity uses the existing HTTP 422 invalid_input schema-
  validation response. Current authentication, authorization and required Origin/CSRF checks
  remain enforced; a matching identity never grants permission or bypasses receipt
  authorization.

- AC-008-4: ASA owns a backend API for ticket creation, queries, messages and
  lifecycle controls, consumed by the Support WebUI. AEP owns a versioned backend
  API consumed by the Agent Execution WebUI and the authorized ASA backend for
  on-demand execution. Both use the same AEP admission implementation; ASA never
  bypasses it through AEP storage, scheduler or runtime access.

#### Negative Criteria

- NC-008: Admission is not completion; retries retain intent identity and stale browser state cannot overwrite current authority.

#### Validation Method

Check source → REQ-008 → FEAT-008 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-008 -->

<!-- REQUIREMENT: REQ-009 status=active priority=P0 type=feature -->
### REQ-009: Cloud workspaces, sustained work and automations

#### User Story

Support persistent private workspaces, bounded uploads, reviewed specifications and finite background authority through explicit durable transitions.

#### Acceptance Criteria

- AC-009-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/cloud-workspaces-and-automation.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-009-2: Execute CW-01, CW-04, CW-08, CW-13, CW-14 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-009: Creating an agent starts no work; accepted input heads cannot be overwritten by a sandbox or changed implicitly on resume.

#### Validation Method

Check source → REQ-009 → FEAT-009 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-009 -->

<!-- REQUIREMENT: REQ-010 status=active priority=P0 type=feature -->
### REQ-010: Distributed agent Runs

#### User Story

Admit finite project-scoped task graphs with disjoint budgets, private repository writers, fenced integration and reserved recovery capacity.

#### Acceptance Criteria

- AC-010-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/distributed-agent-runs.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-010-2: Execute DW-01, DW-02, DW-03, DW-04, DW-05, DW-06 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-010-3: Ticket creation and reopening require no agent or Run. A Case may
  retain historical investigations with nullable current Run linkage; initially
  permit at most one nonquiescent investigation, including pending or unknown
  admission. Keep immutable Case/generation correlation and conserved aggregate
  accounting. AEP provisions runtime agents only for admitted execution.

- AC-010-4: Parallel repository tasks use private Git writers and independently isolated verification, with dependency-ready dispatch, complete attempt/result joins, one fenced integrator and exact combined-tree validation before accepted-head CAS. Preserve the repository workspace contract and cancellation/recovery accounting. See the [selected repository workspace design](contracts/behavior/repository-workspaces.md).

#### Negative Criteria

- NC-010: 10,000 active agents is a qualification target, not capacity evidence; unknown tasks retain accounting and authority never refills on reopen.

#### Validation Method

Check source → REQ-010 → FEAT-010 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-010 -->

<!-- REQUIREMENT: REQ-011 status=active priority=P0 type=feature -->
### REQ-011: Corporate SSO administrator guide

#### User Story

Reserve a tenant connection callback, register and verify a qualified OIDC client, test the exact candidate and activate by compare-and-set.

#### Acceptance Criteria

- AC-011-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/federation-onboarding.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-011-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-011: Provider identity cannot change after activation through disable/restore; callback selection cannot default or alias another tenant.

#### Validation Method

Check source → REQ-011 → FEAT-011 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-011 -->

<!-- REQUIREMENT: REQ-012 status=active priority=P0 type=feature -->
### REQ-012: Git repositories, builds, and artifact publication

#### User Story

Bind repository access, isolated build inputs, verified output and remote publication to exact immutable identities and separately authorized effects.

#### Acceptance Criteria

- AC-012-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/git-repositories-and-artifact-registries.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-012-2: Execute GRA-01, GRA-02, GRA-03, GRA-04, GRA-05, GRA-15 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-012-3: Users register a project repository through AEP and explicitly select its current revision, source ref/commit and permitted work for an agent Run. Use trusted staging, private task clones/worktrees and branches, separate current source/effect authority, bounded compatibility and governed publication under the repository workspace contract. See the [selected repository workspace design](contracts/behavior/repository-workspaces.md).

#### Negative Criteria

- NC-012: Builders receive no publication credential; absent preflight plus unconditional push is not conflict protection; unknown publication is reconciled.

#### Validation Method

Check source → REQ-012 → FEAT-012 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-012 -->

<!-- REQUIREMENT: REQ-013 status=active priority=P0 type=feature -->
### REQ-013: Hosted extensions

#### User Story

Install qualified MCP, skills, hooks and bundles through bounded quarantine and immutable closure; combine mandatory tenant controls with narrowing project selections.

#### Acceptance Criteria

- AC-013-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/hosted-extensions.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-013-2: Execute EX-01, EX-02, EX-04, EX-05 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-013: Install permission is not execution authority; unqualified protocol features, coordinator package installs and silent downgrades are forbidden.

#### Validation Method

Check source → REQ-013 → FEAT-013 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-013 -->

<!-- REQUIREMENT: REQ-014 status=active priority=P0 type=feature -->
### REQ-014: Human access and federation

#### User Story

Authenticate humans with explicit tenant/project scope, current identity leases and separate recent-auth proof; preserve local recovery and explicit work reauthorization.

#### Acceptance Criteria

- AC-014-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/human-access-and-federation.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-014-2: Execute IAM-01, IAM-02, IAM-03, IAM-04, IAM-05, IAM-06, IAM-07, IAM-08, IAM-09, IAM-10, IAM-11, IAM-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-014-3: Logout checks the current contract identity after its required authentication and
  Origin/CSRF checks. Identity rejection leaves the presented session, its SSE streams and
  cookie unchanged. A matching identity follows the existing logout behavior without adding an
  Idempotency-Key requirement.

#### Negative Criteria

- NC-014: Login does not resume work; email similarity cannot link identities; restored state cannot erase current revocation.

#### Validation Method

Check source → REQ-014 → FEAT-014 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-014 -->

<!-- REQUIREMENT: REQ-015 status=active priority=P0 type=feature -->
### REQ-015: Identity and access management

#### User Story

Enforce the current 63-permission, 18-role catalog with explicit scoped assignments, typed-diff authorization and concurrent last-administrator protection.

#### Acceptance Criteria

- AC-015-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/identity-and-access-management.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-015-2: Execute IAM-21, IAM-22, IAM-23, IAM-24, IAM-25, IAM-26 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-015-3: Support-only user access confers no AEP agent/team authoring or
  direct Run-creation capability. AEP roles are separately assignable. ASA uses
  a narrowly registered workload identity and current project/operation grants,
  preserving the initiating human lease, source rights and execution authority
  for human-triggered work. A service certificate alone grants no execution.

#### Negative Criteria

- NC-015: No role implies credential-read permission or bypasses source rights; project grants are not positively inherited.

#### Validation Method

Check source → REQ-015 → FEAT-015 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-015 -->

<!-- REQUIREMENT: REQ-016 status=active priority=P0 type=feature -->
### REQ-016: Information boundaries and handling

#### User Story

Enforce five custody boundaries and one owner per setting across public product, private configuration, protected runtime stores, databases and public artifacts.

#### Acceptance Criteria

- AC-016-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/information-boundaries.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-016-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-016: Public source and artifacts contain no private binding, secret, customer material or private registry identity.

#### Validation Method

Check source → REQ-016 → FEAT-016 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-016 -->

<!-- REQUIREMENT: REQ-017 status=active priority=P0 type=feature -->
### REQ-017: Whole-system installation and upgrade contract

#### User Story

Compile and verify deterministic pinned deployment plans with explicit ownership, domain migrations and exact-candidate activation.

#### Acceptance Criteria

- AC-017-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/installation-and-upgrades.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-017-2: Execute P-41, P-42, P-43, P-44, P-45, P-46, P-47, P-48, X-36, X-37, X-38 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-017-3: Install the combined ASA/AEP product through standard Helm or Flux without cxcli or a separate host installer, with exactly one release owner and the same finite product-owned migration, verification, activation and recovery operations. Preserve I-00–I-10 ordering, reconcile interrupted outcomes before retry, and qualify explicit ownership handoff; delivery readiness never grants business activation.

- AC-017-4: Service SQL roles use an explicit signed application-service
  binding, separate credentials and only their fixed owner functions. Preserve
  original domain bindings, least privilege, current publication and catalog
  validation; neither schema ownership nor configuration parsing grants runtime
  authority.

#### Negative Criteria

- NC-017: No resource takeover, mixed authority or blanket rollback; an installer stage cannot claim product acceptance.

#### Validation Method

Check source → REQ-017 → FEAT-017 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-017 -->

<!-- REQUIREMENT: REQ-018 status=active priority=P0 type=feature -->
### REQ-018: Integrations and credentials

#### User Story

Authenticate independent caller-to-gateway and gateway-to-provider hops; use immutable write-only secret versions, scoped credentials and explicit renewal and revocation.

#### Acceptance Criteria

- AC-018-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/integrations-and-credentials.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-018-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-018: No token passthrough across audiences, silent protocol/credential fallback, blind uncertain refresh or cross-project credential custody.

#### Validation Method

Check source → REQ-018 → FEAT-018 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-018 -->

<!-- REQUIREMENT: REQ-019 status=active priority=P0 type=feature -->
### REQ-019: Knowledge retrieval and memory

#### User Story

Provide authorized Knowledge retrieval through PostgreSQL full-text, pgvector and a typed temporal SQL graph with complete transitive provenance and bounded work.

#### Acceptance Criteria

- AC-019-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/knowledge-retrieval-and-memory.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-019-2: Execute X-29, M-19, M-20, M-21, M-22, M-23, M-24, M-25, CTX-10, CTX-11 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-019: Every intermediate and uncited producing input is authorized; missing is not deleted; Graphiti and a separate graph engine remain deferred.

#### Validation Method

Check source → REQ-019 → FEAT-019 → W-03 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-03 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md). Apply CLOSURE-01–CLOSURE-04 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

#### Pure corpus-grant component boundary

The selected five-record kernel validates bounded inert data and computes
detached transitions. Shape validation and pure tests do not establish current
Human permission, corpus membership, authenticated source custody, durable denial
completeness or runtime qualification. Existing acceptance criteria and
qualification gates remain unchanged.

<!-- /REQUIREMENT: REQ-019 -->

<!-- REQUIREMENT: REQ-020 status=active priority=P0 type=feature -->
### REQ-020: Model provider administration

#### User Story

Manage model connections separately from MCP; resolve trusted-purpose model bindings within project grants and pin provider/model/settings per Run.

#### Acceptance Criteria

- AC-020-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/model-provider-administration.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-020-2: Execute ADM-27 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-020-3: Execution-process capture binds actual process generation, namespace
  and cgroup observations to one bounded challenge and owner lifetime. Changed
  identity, cancellation or deadline refuses the result; capture alone grants
  neither runtime authority nor qualification.

#### Negative Criteria

- NC-020: Invalid explicit selection fails; no ambient credentials, provider/model fallback or changed resume pins.

#### Validation Method

Check source → REQ-020 → FEAT-020 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-020 -->

<!-- REQUIREMENT: REQ-021 status=active priority=P0 type=feature -->
### REQ-021: Nebius workload identity and authorization

#### User Story

Use eligible inbound federation and exact workload identities for IAM APIs, with independent resource permits and renewal through projected tokens.

#### Acceptance Criteria

- AC-021-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/nebius-workload-identity.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-021-2: Execute WI-01, WI-02, WI-03, WI-04, WI-06, WI-07, WI-08, WI-09, WI-10 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-021: No CLI/private-key/ambient fallback; outbound WIF is not inbound bootstrap; C-33 receives no cloud identity.

#### Validation Method

Check source → REQ-021 → FEAT-021 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-021 -->

<!-- REQUIREMENT: REQ-022 status=active priority=P0 type=feature -->
### REQ-022: Nebius observability deployment and investigation

#### User Story

Keep managed metric, log and trace storage and external Grafana as separately authenticated, constrained datasets with task-scoped query authority.

#### Acceptance Criteria

- AC-022-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/observability-nebius.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-022-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-022: Provider metrics and custom metrics are not one dataset; missing, denied, empty and partial responses remain distinct.

#### Validation Method

Check source → REQ-022 → FEAT-022 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-022 -->

<!-- REQUIREMENT: REQ-023 status=active priority=P0 type=feature -->
### REQ-023: Observability runbooks

#### User Story

Give each alert and degraded state an owner, evidence path, bounded diagnostic procedure and independently verified recovery condition.

#### Acceptance Criteria

- AC-023-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/observability-runbooks.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-023-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-023: Dashboard presence and process health do not prove user outcomes; diagnostic actions cannot silently mutate criterion-relevant state.

#### Validation Method

Check source → REQ-023 → FEAT-023 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md); [Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05, NOBS-01–NOBS-03 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-023 -->

<!-- REQUIREMENT: REQ-024 status=active priority=P0 type=feature -->
### REQ-024: Observability

#### User Story

Emit bounded sanitized OpenTelemetry with one collection owner, distinct signal transports and independent destination queues.

#### Acceptance Criteria

- AC-024-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/observability.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-024-2: Execute OBS-01, OBS-02, OBS-03, OBS-04, OBS-05, OBS-06, OBS-07, OBS-08, OBS-09, OBS-10, OBS-11, OBS-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-024: Telemetry cannot own business success, audit or containment; secrets and high-cardinality customer content are excluded.

#### Validation Method

Check source → REQ-024 → FEAT-024 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-024 -->

<!-- REQUIREMENT: REQ-025 status=active priority=P0 type=feature -->
### REQ-025: Operations ha and recovery

#### User Story

Recover durable owners using fencing, retained Temporal builds, coordinated restore barriers and independently reconciled effects and denial journals.

#### Acceptance Criteria

- AC-025-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/operations-ha-and-recovery.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-025-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-025-3: Establish original installation identity through the product lifecycle producer, reserve intent before protected product effects after an explicitly bounded delivery bootstrap, and independently observe and retain original resource identities and journal pin/genesis references outside the application cluster. Private Git desired configuration and protected inventory cannot replace backups, denial recovery, old-writer exclusion or qualified successor-generation handoff; missing evidence never means a fresh installation.

#### Negative Criteria

- NC-025: Database rollback does not restore old authority; unknown external effects and writers cannot be replayed or declared clean.

#### Validation Method

Check source → REQ-025 → FEAT-025 → W-08 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-08 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-025 -->

<!-- REQUIREMENT: REQ-026 status=active priority=P0 type=feature -->
### REQ-026: Packaging configuration and deployment

#### User Story

Build a signed immutable artifact closure, exact runtime profiles and ownership-aware chart families with separate trusted runtime and credential-free execution Pods.

#### Acceptance Criteria

- AC-026-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/packaging-configuration-and-deployment.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-026-2: Execute P-29, P-30, P-31, P-32, P-33, P-34, P-35, P-36, P-37, P-38, P-39, P-40 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-026-3: Source distributions and their installed wheels contain every runtime-required schema; installed consumers exercise resource-dependent behavior outside the checkout.
- AC-026-4: Canonical development setup prepares each independent locked Python and frontend/generator environment. Each job in the AEP GitHub Actions workflow has a six-hour timeout. CI exercises portable component checks; local infrastructure integration and external qualification are named separate lanes and cannot be inferred from offline success.
- AC-026-5: The pure deployment ownership planner normalizes rendered resources into immutable identities; rejects duplicate identities across API versions, unknown scopes, unauthorized namespaces or sites, ungranted cluster resources and conflicting observed ownership; preserves inputs and performs no filesystem, process, network or deployment effects. Offline planning never grants apply authority.

- AC-026-6: Deliver one public `aep` chart for the shared ASA/AEP product, preserving logical APIs, five namespace trust boundaries, distinct workload identities and controller-owned task Pods. Keep upstream releases independent, pin public source/release inputs, retain required old worker builds and persistent resources, and complete chart/install/recovery qualification within the existing 190 slices. Defer only the optional cxcli wizard/catalog adapter until afterward; Nebius MK8s infrastructure provisioning is external and Soperator is excluded.

#### Negative Criteria

- NC-026: No mutable tag authority, shared unrelated-Run coordinator or duplicate installer ownership; deployment bindings are external inputs.

#### Validation Method

Check source → REQ-026 → FEAT-026 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-026 -->

<!-- REQUIREMENT: REQ-027 status=active priority=P0 type=feature -->
### REQ-027: Integrated AEP and ASA

#### User Story

Provide one integrated AEP + ASA system with distinct backend APIs and business owners. AEP owns agents and execution; ASA owns support tickets and requests AEP investigation work on demand. Both share login, tenants, projects and qualified platform services.

#### Acceptance Criteria

- AC-027-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/platform-and-agents.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-027-2: Execute AEP-01, AEP-02, AEP-03, AEP-04, AEP-05, AEP-06, AEP-07, AEP-08, AEP-09, AEP-10, AEP-11, AEP-12 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-027-3: The shared Error.code enum, OpenAPI x-error-codes status map and Problem409 schema
  admit exactly the same contract_mismatch response. The error uses the existing sanitized
  problem envelope and correlation identifier; no submitted identity or credential is
  reflected.

- AC-027-4: After authentication, Agent Execution Platform (AEP) and AI Support Agent (ASA) are persistently reachable sections in one WebUI. Navigation requires no product-mode switch, second login or duplicated configuration.
- AC-027-5: Separately authorized AEP users create independently revisioned agents from the release-owned profile catalog or Custom, run one or multiple independent agents, or select a root agent and explicitly bounded helpers as a team. Existing task graphs, mandatory review/verification, narrowed authority and conserved budgets govern team execution.
- AC-027-6: ASA users manage support cases/tickets without creating agents or teams. ASA requests AEP Runs only when investigation needs execution for infrastructure/code diagnosis, authorized remediation or independent outcome verification. A model claim or completed Run alone cannot resolve a case.
- AC-027-7: Both sections remain discoverable when project access or a required connector is unavailable; their views expose no unauthorized names, counts or content and do not imply an unavailable workflow is operational.

- AC-027-8: A Case is an independent support ticket. Its closed intake accepts
  message, project and optional source, with no agent, team or model selection.
  Valid ticket persistence remains possible when AEP execution is unavailable.
- AC-027-9: ASA decides when investigation needs agents and requests AEP execution
  through its API using approved definitions and immutable admitted bindings.
  AgentDefinition authoring remains distinct from runtime provisioning; do not
  create a definition merely because a ticket was created.
- AC-027-10: The ASA-to-AEP request preserves durable intent, deduplication, current
  authority, cancellation fences and finite budgets. Concurrent requests, lost
  replies and canceled pending admissions cannot create duplicate execution or
  release uncertain reservations. AEP outcomes remain evidence for ASA's own
  authorized resolution decision.

#### Negative Criteria

- NC-027: General execution requires no support ticket or support bundle; saving agent configuration starts no workspace or Run.

#### Validation Method

Check source → REQ-027 → FEAT-027 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-027 -->

<!-- REQUIREMENT: REQ-028 status=active priority=P0 type=feature -->
### REQ-028: Prompt-prefix caching and model-selection controls

#### User Story

Expose provider/model-specific authorized cache controls and immutable per-binding settings with disjoint uncached/read/write/output accounting.

#### Acceptance Criteria

- AC-028-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/prompt-prefix-caching.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-028-2: Execute PC-01, PC-02, PC-03, PC-04, PC-05, PC-06, PC-07, PC-08, PC-09, PC-10, PC-11, PC-12 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-028: A cache hit never weakens authorization or context budgets; misses cannot cause paid retries; TTL is not a deletion guarantee.

#### Validation Method

Check source → REQ-028 → FEAT-028 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-028 -->

<!-- REQUIREMENT: REQ-029 status=active priority=P0 type=feature -->
### REQ-029: Governed public-web research

#### User Story

Use local evidence, missing internal context and qualified public retrieval through bounded disclosure and spend controls, verifying decisive generated claims in originals.

#### Acceptance Criteria

- AC-029-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/public-web-research.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-029-2: Execute PW-01, PW-02, PW-03, PW-04, PW-05, PW-06, PW-07, PW-08, PW-09, PW-10, PW-11, PW-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-029: No private content in public requests, invented polling/cancellation, duplicate uncertain Research job or alternate credential route.

#### Validation Method

Check source → REQ-029 → FEAT-029 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-029 -->

<!-- REQUIREMENT: REQ-030 status=active priority=P0 type=feature -->
### REQ-030: Qualification and delivery

#### User Story

Deliver W-01 through W-08 with exact first-owner coverage, scoped completion checks and full inherited acceptance; separate 8A candidate from 8B production.

#### Acceptance Criteria

- AC-030-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/qualification-and-delivery.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-030-2: Execute G-01, G-02, G-03, G-04, G-05, G-06, G-07, G-08, G-09, G-10, G-11, G-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-030: Static checks, a scoped slice, fixtures or historical success cannot certify runtime acceptance or production readiness.

#### Validation Method

Check source → REQ-030 → FEAT-030 → W-08 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-08 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-030 -->

<!-- REQUIREMENT: REQ-031 status=active priority=P0 type=feature -->
### REQ-031: OpenAI Agents SDK integration

#### User Story

Use the fixed public Model and sandbox adapter seams while the application owns request preparation, execution identities, deadlines and receipt reconciliation.

#### Acceptance Criteria

- AC-031-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/sdk-runtime-integration.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-031-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-031: SDK state is not authority; no PTY, detached execution, arbitrary coordinator shell or unqualified fallback.

#### Validation Method

Check source → REQ-031 → FEAT-031 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-031 -->

<!-- REQUIREMENT: REQ-032 status=active priority=P0 type=feature -->
### REQ-032: Security and governance

#### User Story

Apply exact reviewed proposals, current policy and audience-clean evidence at every trust and effect boundary, with independent verification.

#### Acceptance Criteria

- AC-032-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/security-and-governance.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-032-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-032: Untrusted source text, model judgment and approval for another revision cannot grant authority or disclose restricted data.

#### Validation Method

Check source → REQ-032 → FEAT-032 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-032 -->

<!-- REQUIREMENT: REQ-033 status=active priority=P0 type=feature -->
### REQ-033: Task permissions and sandboxing

#### User Story

Assess target access as sufficient, missing, excessive or unknown; separate task, temporary-access and evidence approvals; prove independent cleanup dimensions.

#### Acceptance Criteria

- AC-033-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/task-permissions-and-sandboxing.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-033-2: Execute TP-01, TP-02, TP-03, TP-04, TP-05, TP-06, TP-07, TP-08, TP-09, TP-10, TP-11, TP-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-033-3: HTTP approval admission reads a size-bounded request body within a finite deadline before acquiring database connections or authorization locks. Disconnect, timeout and malformed input create no command; current authorization is checked inside the subsequent transaction.

#### Negative Criteria

- NC-033: Control-plane bootstrap grants no target access; namespaces or workspace paths alone do not prove confinement or grant removal.

#### Validation Method

Check source → REQ-033 → FEAT-033 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-033 -->

<!-- REQUIREMENT: REQ-034 status=active priority=P0 type=feature -->
### REQ-034: Tenants, projects and execution isolation

#### User Story

Use explicit immutable tenant/project ownership, composite keys, non-owner RLS and atomic project bootstrap with independent cloud identity.

#### Acceptance Criteria

- AC-034-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/tenancy-and-projects.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-034-2: Execute TEN-01, TEN-02, TEN-03, TEN-04, TEN-05, TEN-06, TEN-07, TEN-08 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-034: No default project, cross-project content sharing or retry that reinstates removed grants; model connection exceptions stay explicit.

#### Validation Method

Check source → REQ-034 → FEAT-034 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-034 -->

<!-- REQUIREMENT: REQ-035 status=active priority=P0 type=feature -->
### REQ-035: Troubleshooting method, routing and specialist roles

#### User Story

Run workload-aware, evidence-driven diagnosis with discriminating hypotheses, bounded experiments, qualified specialist routing and independent resolution verification.

#### Acceptance Criteria

- AC-035-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/troubleshooting-method.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-035-2: Execute DG-01, DG-02, DG-03, DG-04, DG-05, DG-06, DG-07, DG-08, DG-09, DG-10, DG-11, DG-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-035: Mitigation is not a verified cause/fix; no-progress loops, arbitrary commands and unsupported causal conclusions cannot pass.

#### Validation Method

Check source → REQ-035 → FEAT-035 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-035 -->

<!-- REQUIREMENT: REQ-036 status=active priority=P0 type=feature -->
### REQ-036: Web UI and agent workspace

#### User Story

Provide the selected React/TypeScript/Vite workspace with explicit project scope, typed API/events, durable receipts, permission-safe actions and WCAG 2.2 AA journeys.

#### Acceptance Criteria

- AC-036-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/web-ui.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-036-2: Execute UI-01, UI-02, UI-03, UI-04, UI-05, UI-06, UI-07, UI-08, UI-09, UI-10, UI-11, UI-12 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-036-3: An authenticated mutation rejected as contract_mismatch displays a reload action
  and obtains fresh session contract identity after reload. It does not automatically replay
  the rejected mutation, invent a new mutation identity or bypass current authorization.

- AC-036-4: AEP and ASA navigation remains available across both sections, with one authenticated principal and explicitly selected tenant/project. Navigating between sections preserves that context without remounting the session owner.
- AC-036-5: Project routes use the declared tenant/project scope. A mismatched deep link never silently selects its project; the user explicitly selects authorized scope before content is displayed. Sign-out clears scoped content.
- AC-036-6: The foundation presents truthful availability states for unimplemented agent execution and support workflows, dispatches no unsupported API commands, and retains the working project provisioning flow. Persistent navigation is keyboard accessible and remains usable on narrow screens.

- AC-036-7: The Support WebUI uses ASA's ticket API and offers no agent/team
  authoring or provisioning controls. The Agent Execution WebUI uses AEP's API.
  Tickets without investigations remain usable and display truthful state;
  a separate AEP role may grant the same person access to its authoring area.

- AC-036-8: The AEP WebUI exposes repository registration and explicit Run selection through the existing resource/Run owners, showing source identity, isolated task branches, checks, conflicts and publication uncertainty separately. Do not expose repository selection until its typed API and execution capability are implemented and qualified. See the [selected repository workspace design](contracts/behavior/repository-workspaces.md).

#### Negative Criteria

- NC-036: Protected content stays out of browser persistence and URL state; reconnect cannot create a new mutation identity or bypass server authority.

#### Validation Method

Check source → REQ-036 → FEAT-036 → W-06 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-06 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Cross-contract correctness](contracts/behavior/contract-consistency.md); [SMTP configuration and effects](contracts/behavior/smtp-email.md); [Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply CLOSURE-01–CLOSURE-04, SMTP-01–SMTP-10, WSL-01–WSL-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-036 -->

<!-- REQUIREMENT: REQ-037 status=active priority=P0 type=feature -->
### REQ-037: Workflows and effects

#### User Story

Keep immutable command streams and transactional outboxes as business authority; use deterministic Temporal workflows and idempotent short Activities.

#### Acceptance Criteria

- AC-037-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/workflows-and-effects.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-037-2: Execute X-26, X-30, X-31, X-32, X-33, X-39 with retained exact-candidate evidence before claiming the corresponding outcome.

- AC-037-3: Deterministic Case workflow creation/reopening is separate from AEP
  Run admission. A Case-owned command/receipt may have no Run but must retain a
  real Case/generation/binding. An investigation intent and exclusive slot are
  durable before the cross-API call; no transaction spans HTTP. Preserve exact
  retry identity, current denial barriers, old-writer reconciliation and budgets.

- AC-037-4: The initial Case Jira-create profile requires a genuine applied
  initial transition, an immutable Case-wide operation and separate current
  service authority. Ensure holds one actual budget reservation without sending;
  only a newly acknowledged submitted commit permits one create. Unknown or
  replayed outcomes retain identity, accounting and bounded reconciliation;
  neither retry nor settlement grants another create or a refund.

#### Negative Criteria

- NC-037: Signals are wakeups, not truth; unknown effects retain reservations and cannot be refunded, resent or marked canceled without reconciliation.

#### Validation Method

Check source → REQ-037 → FEAT-037 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-037 -->

<!-- REQUIREMENT: REQ-038 status=active priority=P0 type=feature -->
### REQ-038: Workspace tools, agent assignments and execution environments

#### User Story

Use Purpose → Capabilities → Review, nine profiles plus Custom, independent Safeguards, explicit tool selection and recoverable principal-scoped setup.

#### Acceptance Criteria

- AC-038-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/workspace-tools-and-sandboxes.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-038-2: Execute WT-01, WT-02, WT-03, WT-04, WT-05, WT-06, WT-07, WT-08, WT-09, WT-10, WT-11, WT-12 and remaining mapped criteria with retained exact-candidate evidence before claiming the corresponding outcome.
- AC-038-3: Authorized project users can browse and preview the versioned release profile catalog through the existing list_agent_profiles API and AEP area. Current project.agents.read is required; pagination is bound to current scope and catalog revision. Selection grants no capabilities, stores no agent and starts no work; Custom is a blank General starting point.

- AC-038-4: Git workspaces preserve private common directories and writable object stores per independent writer; validation and integration have separate custody and runtime resources. Repository content grants no tool, secret or policy authority, and missing-checkout recovery never falls back to human work. See the [selected repository workspace design](contracts/behavior/repository-workspaces.md).

#### Negative Criteria

- NC-038: Configuration check, tool test, agent test and Start work have different effects; optional dependency closure cannot widen selected access.

#### Validation Method

Check source → REQ-038 → FEAT-038 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md); [Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply WSL-01–WSL-08, NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-038 -->

<!-- REQUIREMENT: REQ-039 status=active priority=P0 type=feature -->
### REQ-039: Governed durable memory

#### User Story

Publish reusable memory through the Memory owner, bounded extraction, complete input lineage and independently tracked indexes.

#### Acceptance Criteria

- AC-039-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/knowledge-retrieval-and-memory.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-039-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-039: Memory cannot alter accepted specifications, grant authority or treat admission as verified knowledge.

#### Validation Method

Check source → REQ-039 → FEAT-039 → W-05 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-05 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

<!-- /REQUIREMENT: REQ-039 -->

<!-- REQUIREMENT: REQ-040 status=active priority=P0 type=feature -->
### REQ-040: Wider workspace and environment interfaces

#### User Story

Materialize typed environment, checkpoint, sharing, export and lifecycle interfaces coherently before dependent features.

#### Acceptance Criteria

- AC-040-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/cloud-workspaces-and-automation.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-040-2: Execute CW-02, CW-03, CW-05, CW-06, CW-07, CW-15, CW-16 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-040: No implicit latest-head adoption, shared writable home or untyped environment authority.

#### Validation Method

Check source → REQ-040 → FEAT-040 → W-01 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-01 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Workspace lifecycle and immutable state](contracts/behavior/workspace-lifecycle-and-schedules.md). Apply WSL-01–WSL-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-040 -->

<!-- REQUIREMENT: REQ-041 status=active priority=P0 type=feature -->
### REQ-041: User automation and email interfaces

#### User Story

Materialize calendars, occurrences, standing authority and qualified email effects with exact DST, overlap and reconciliation behavior.

#### Acceptance Criteria

- AC-041-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/cloud-workspaces-and-automation.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-041-2: Execute CW-09, CW-10, CW-11, CW-12 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-041: Provider acceptance is not recipient delivery; an unknown send never authorizes blind resend.

#### Validation Method

Check source → REQ-041 → FEAT-041 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Scheduled work](contracts/behavior/workspace-lifecycle-and-schedules.md); [SMTP configuration and effects](contracts/behavior/smtp-email.md). Apply AUTO-01–AUTO-06, SMTP-01–SMTP-10 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-041 -->

<!-- REQUIREMENT: REQ-042 status=active priority=P0 type=feature -->
### REQ-042: Restricted native build qualification

#### User Story

Qualify the separate native BuildExecutionProfile and gVisor tuple with approved sandbox-local root/capabilities with isolated offline inputs, hard bounds and independent output verification.

#### Acceptance Criteria

- AC-042-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/git-repositories-and-artifact-registries.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-042-2: Execute GRA-06, GRA-07, GRA-08 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-042: No host-privileged fallback, shared daemon, builder credential or direct builder push.

#### Validation Method

Check source → REQ-042 → FEAT-042 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-042 -->

<!-- REQUIREMENT: REQ-043 status=active priority=P0 type=feature -->
### REQ-043: Conflict-safe artifact distribution

#### User Story

Qualify server-enforced immutable or conditional publication and an approved public locator with anonymous digest-bound retrieval.

#### Acceptance Criteria

- AC-043-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/git-repositories-and-artifact-registries.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-043-2: Execute GRA-09, GRA-10, GRA-11, GRA-12, GRA-13, GRA-14, GRA-16 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-043: Preflight absence plus unconditional push cannot satisfy no-overwrite or private-identifier exclusion.

#### Validation Method

Check source → REQ-043 → FEAT-043 → W-06 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-06 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md); [Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply NBUILD-01–NBUILD-08, PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-043 -->

<!-- REQUIREMENT: REQ-044 status=active priority=P0 type=feature -->
### REQ-044: Provider observability activation

#### User Story

Establish least-privilege queries, required retention and support, bounded cost and compliant Grafana credential custody before activation.

#### Acceptance Criteria

- AC-044-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/observability-nebius.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-044-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-044: Reversible credential ciphertext in Grafana PostgreSQL does not meet the selected custody boundary.

#### Validation Method

Check source → REQ-044 → FEAT-044 → W-02 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-02 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Optional Nebius observability qualification](contracts/behavior/provider-neutral-platform.md); [Portable deployment and open source](contracts/behavior/provider-neutral-platform.md). Apply NOBS-01–NOBS-03, PORTABLE-01–PORTABLE-05 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-044 -->

<!-- REQUIREMENT: REQ-045 status=active priority=P0 type=feature -->
### REQ-045: Conditional native model and scorer adapters

#### User Story

Define and qualify native-provider and scorer wire contracts, purpose defaults and expert-owned quality thresholds before enabling them.

#### Acceptance Criteria

- AC-045-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/builtin-specialist-agents.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-045-2: Execute the source contract constraints and mapped package checks with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-045: Common model-binding schemas do not qualify native adapters, simulator rewards or model quality.

#### Validation Method

Check source → REQ-045 → FEAT-045 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Models scoring and evaluation](contracts/behavior/model-and-evaluation-profiles.md). Apply AIQ-01–AIQ-06 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-045 -->

<!-- REQUIREMENT: REQ-046 status=active priority=P0 type=feature -->
### REQ-046: Hostile execution and storage containment

#### User Story

Prove the exact Kubernetes/kernel/gVisor profile, hard per-task storage quotas, metadata exclusion and independently verified quiescence.

#### Acceptance Criteria

- AC-046-1: Preserve every item mapped to this requirement in the [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv), using the complete associated behavior and failure clauses in the [owning reference](contracts/behavior/task-permissions-and-sandboxing.md). Other sections of that reference retain their separately mapped owners and gates.
- AC-046-2: Execute TP-14, WI-05, EX-03 with retained exact-candidate evidence before claiming the corresponding outcome.

#### Negative Criteria

- NC-046: A namespace, PVC, UID or subdirectory cannot establish host-compromise isolation or a hard write cap.

#### Validation Method

Check source → REQ-046 → FEAT-046 → W-04 coverage in the extraction ledger; validate exact schemas, permissions, state transitions and evidence boundaries.

#### Test Method

Implement the mapped W-04 scoped checks and full inherited acceptance with negative, concurrency, lost-response and recovery cases at the declared owners.

#### Evaluation Method

Judge observed outcomes against the current active passing_evidence and qualification gates. Document-only checks cannot satisfy this requirement. See [item crosswalk](reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/traceability.csv).

#### Design closure — 2026-11-25

[Native builder and storage](contracts/behavior/portable-execution-profiles.md). Apply NBUILD-01–NBUILD-08 in addition to the inherited acceptance, with exact first owners in [implementation.json](contracts/implementation.json). Design readiness does not satisfy runtime qualification.

<!-- /REQUIREMENT: REQ-046 -->

<!-- maintain-project-specs:requirements:end -->
<!-- markdownlint-enable MD001 MD024 -->
