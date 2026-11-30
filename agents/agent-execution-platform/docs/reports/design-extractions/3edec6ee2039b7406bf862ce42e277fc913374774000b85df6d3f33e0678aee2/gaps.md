# Unresolved Design Decisions and Evidence Gaps — Review Required

The seven capability gates below affect their dependent scopes; W-01 deterministic foundations can begin after the documented input freeze. GAP-090 is an extraction-format limitation with no newly identified product obligation. No runtime acceptance has passed.

## GAP-001: EnvironmentManifest, WorkspaceCheckpoint, sharing/export/lifecycle and changed-baseline steering are not fully materialized

- Original source: `contracts/behavior/cloud-workspaces-and-automation.md`; SHA-256 `fa5fe8bd1447cc40afb026f71de98d6e1772108d677ae4ed3012b99f759af6d8`.
- Locator: Workspace and execution model; Documents and specification ownership.
- Affected records: REQ-040, FEAT-040.
- Research and alternatives: Current schema/API inspection confirms absent wider definitions/routes. Minimum start/upload/specification/WorkAuthorization shapes are present.
- Required next action and implementation impact: Before dependent W-01/W-02 implementation, author matched schema, API, permissions, protocol, data constraints, fixtures and acceptance. Until then start a new Run with reviewed references.

## GAP-002: AutomationRevision/Occurrence, calendar/standing-send/email and full pause/resume interfaces remain unmaterialized

- Original source: `contracts/behavior/cloud-workspaces-and-automation.md`; SHA-256 `fa5fe8bd1447cc40afb026f71de98d6e1772108d677ae4ed3012b99f759af6d8`.
- Locator: Automations and email.
- Affected records: REQ-041, FEAT-041.
- Research and alternatives: Semantic DST, overlap, finite authorization and unknown-send rules are selected; provider-specific profile I-18 and complete wire closure are absent.
- Required next action and implementation impact: Materialize one coherent calendar/occurrence/effect interface and select a qualified email profile before dependent implementation; preserve CW and I-16–I-19 gates.

## GAP-003: The exact restricted BuildKit/gVisor composition is unproven

- Original source: `contracts/native-integrations.json`; SHA-256 `a32884380af2c81bce160fbc7edd177770338c5a787b055f927fe94d70bf474c`.
- Locator: /builder; design-readiness I-13.
- Affected records: REQ-042, FEAT-042.
- Research and alternatives: Upstream rootless examples relax security settings and cannot prove the selected no-privilege/offline profile. No supported alternative has been established.
- Required next action and implementation impact: Run an explicitly authorized bounded W-01 feasibility experiment before W-04 build activation; retain no privileged fallback and reopen this design if the fixed constraints cannot be met.

## GAP-004: The destination-specific anonymous distribution and server-enforced no-overwrite contract is not established

- Original source: `contracts/behavior/git-repositories-and-artifact-registries.md`; SHA-256 `5f4ffe38be46cdb8265b5a43cb5c148f86ededc3bf74a4b3a23abff73a8270fb`.
- Locator: Publication, reconciliation and disclosure; I-07/I-14.
- Affected records: REQ-043, FEAT-043.
- Research and alternatives: OCI digests and Helm workflows are documented, but generic registry documentation supplies neither immutability nor a public locator satisfying private-identity exclusion.
- Required next action and implementation impact: Freeze destination profile and demonstrate conditional/immutable publication plus anonymous digest retrieval before publication activation; reject unsafe destinations.

## GAP-005: Least-privilege custom-metric reads, required history, provider support and Grafana credential custody remain unresolved

- Original source: `contracts/behavior/observability-nebius.md`; SHA-256 `03976d7a2e5a57fbf54091246abfae875a436f9b9a1167dde946f50e2b9d5ef2`.
- Locator: Qualification, rollout and recovery.
- Affected records: REQ-044, FEAT-044.
- Research and alternatives: Official read/write profiles are distinct; current public documentation does not close the minimum-read-privilege, retention or selected credential-storage constraints.
- Required next action and implementation impact: Obtain provider/profile evidence, verify exact read scopes and credential persistence, and qualify retention/query limits before enabling this profile; common instrumentation can proceed.

## GAP-006: Native model/scorer adapters, advanced authoring and numerical expert evaluation inputs remain conditional

- Original source: `contracts/behavior/builtin-specialist-agents.md`; SHA-256 `87425a37e55884af92df2a627baea8acd136ce6a6b9c590be01ab0399d9ce140`.
- Locator: Evaluation, activation and operation.
- Affected records: REQ-045, FEAT-045.
- Research and alternatives: Common 1.41 templates, independent bindings and result shapes exist; they do not supply native adapter behavior, reward validity or expert thresholds.
- Required next action and implementation impact: Complete the exact conditional adapter/scorer schemas and select expert holdouts, thresholds and sample sizes before enabling them. Keep deterministic foundations and baseline qualified adapter work separate.

## GAP-007: Exact hostile-execution containment and hard per-task filesystem caps lack target evidence

- Original source: `contracts/behavior/task-permissions-and-sandboxing.md`; SHA-256 `4b8af3f4c3c6cfba15bab4569b158d0393d864ca27bbedabdda42c6680493208`.
- Locator: Execution isolation; qualification and cleanup; I-02.
- Affected records: REQ-046, FEAT-046.
- Research and alternatives: Kubernetes and gVisor documentation support the mechanisms but not this composition. Shared CSI attachment and namespace/UID/PVC boundaries do not prove host-compromise isolation.
- Required next action and implementation impact: Freeze and qualify runtime/kernel/RuntimeClass/storage profile before untrusted W-04 execution; independently prove quota enforcement, metadata denial, quiescence and cleanup.

## GAP-090: Non-document formats and generated metadata are excluded from the normative extraction, including source validation/browser scripts and the historical evaluation archive

- Original source: `.DS_Store`; SHA-256 `not captured`.
- Locator: whole file; unsupported by the extraction reader, intentionally excluded.
- Affected records: none; exclusion inventory only.
- Research and alternatives: All paths were inventoried. Python/JavaScript/CJS and ZIP are not admitted by the snapshot reader; cache metadata has no normative obligation. No missing product requirement was inferred from these files.
- Required next action and implementation impact: No W-01 design blocker. If original validation or preview execution is later needed, explicitly admit and inspect those source artifacts in that task. Do not advertise their commands as runnable from this extraction.

## Operational inputs and later qualification

Readiness inputs I-01–I-23 retain their original before-boundary obligations. Exact pins, numeric SLO/RPO/RTO, actual resource envelopes, identity bindings, representative corpora, source permissions, workload/cost targets and expert evaluation thresholds must be supplied or measured by their owners. Fixtures cannot provide these values. These are separate from missing typed interfaces and do not automatically block unrelated foundation work. No access or permission blocker was encountered during this local extraction.
