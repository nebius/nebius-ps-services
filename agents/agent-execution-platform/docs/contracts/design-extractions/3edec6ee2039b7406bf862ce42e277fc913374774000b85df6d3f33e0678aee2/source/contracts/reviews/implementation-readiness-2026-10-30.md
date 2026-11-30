# Implementation readiness review — October 30, 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

This review covers the complete current design package and records the changes
made for contract edition 1.23. It is a reading and delivery guide, not a second
source of runtime policy. The [system design](../../Agent-Execution-Platform-Design.md),
[contract authorities](../README.md#authority-and-reading-order) and individual
behavior documents remain normative. See the [validation report](../../Agent-Execution-Platform-Design-Validation.md#implementation-readiness-review--edition-123)
for executed checks and their limits.

## Readiness decision

Begin W-01 foundations and the bounded SDK/provider feasibility work using the
existing vertical-slice plan. The review identified and corrected implementable
contract gaps in sensitive authentication, federation concurrency checks,
compatibility evidence, Knowledge MCP packaging and early package exits. It also
removed misleading retention and checkpoint wording. No unresolved finding from
this review is intentionally waived. This is not proof that every possible defect
has been found.

The remaining work consists of implementation, exact dependency/provider
qualification, supplied deployment inputs, measured acceptance targets and actual
runtime evidence. All eight packages remain `not-started`; all 388 acceptance
specifications and 19 compatibility gates remain `not-run`. A passing static
validator cannot authenticate a user, execute a database race, isolate a workspace,
establish source access, qualify an SDK/model, measure quality or restore a system.

The scope is the selected design folder. It contains schemas, contract checkers,
instruction skills and previews, but no application implementation, chart source,
application CI or deployable release. Planned paths in the handoff describe future
code. No sibling deployment repository was treated as implementation of this
design, and no conclusion about existing users elsewhere is inferred.

## Findings resolved

| ID | Gap and consequence | Canonical correction and required proof |
| --- | --- | --- |
| IR-01 / P2 | “Recent authentication” had no verifiable time source or ceremony; a fresh code could be mistaken for fresh user authentication. | [Sensitive authentication](../behavior/human-access-and-federation.md#sensitive-authentication-proof) uses the current provider, signed `auth_time`, same immutable principal/session, bounded expiry and current authority. Existing login routes request a ceremony; proof remains server-owned. Local password/TOTP evidence is separate. IAM-07/IAM-08/IAM-12 retain actual provider, factor and race tests. |
| IR-02 / P2 | The federation checker tested the draft revision but omitted the independent active-head CAS. | Nullable expected/current active-head revisions and proof-to-actor/session binding now reject stale or detached activation observations. An older test cannot survive session rotation. Synthetic regressions do not prove the database transaction. |
| IR-03 / P2 | A release referred to compatibility evidence by an unbound ID. | [Manifest version 2](../behavior/packaging-configuration-and-deployment.md#compatibility-evidence-binding) pins exact record bytes and an acyclic artifact/schema/catalog/workload/upgrade subject. Public artifact results cannot replace private target qualification. Unknown/stale/substituted evidence rejects without a legacy alias. |
| IR-04 / P2 | The separately described and budgeted Knowledge MCP facade had no packaged workload. | [C-17 deployment](../behavior/packaging-configuration-and-deployment.md#knowledge-read-facade-deployment) now names both API and retrieval-facade workloads under the existing backend/core chart. Distinct identities and writer denial remain live P-29/P-30/Knowledge obligations. No new logical component, database or capacity increment. |
| IR-05 / P2 | W-01 and W-04 exits implicitly required UI/workflow features assigned to later slices. | W-01 checks implemented identity/API/database boundaries; W-04 checks inventory/quarantine API behavior. W-06 explicitly inherits ADM-01/ADM-20 UI proof. Complete acceptance scenarios remain open until their full criteria pass; W-08 closes all applicable obligations. |
| IR-06 / P2 | Overview text and structured metadata treated metric retention as an established uniform duration despite conflicting vendor pages. | The 14-day requirement remains; metric support is unknown until dataset/resolution qualification, logs retain the documented value, and traces remain unknown. Main design, observability behavior/catalog/schema and capacity notes agree. |
| IR-07 / P3 | Current text still named VictoriaMetrics as mandatory and allowed native-state snapshots; navigation/counts also drifted. | Knowledge capacity is backend-neutral; durable recovery uses controller-verified workspace checkpoints and protected application protocol records, excluding serialized SDK execution/approval state. Existing README, 33 components and current-source links are identified correctly. Duplicate runtime fixture labels are distinct. |

## Topic-by-topic assessment and implementation recommendations

Each row states what is already designed, what implementers should prioritize and
what must still be demonstrated. The recommendations refine delivery; they do not
silently enable deferred capabilities or introduce another architecture.

| Topic and owning document | Assessment and implementation recommendation | First delivery and decisive evidence |
| --- | --- | --- |
| [Channels and public API](../behavior/channels-and-public-api.md) | Durable intake, original-byte Slack verification, scoped idempotency, explicit errors, SSE replay and protected downloads are specified. Generate transport/types from the contract and test actual framework behavior: duplicate JSON keys, canceled transactions, lost responses, authorization changes during streams and stale cursors. Keep the browser a projection of server truth. | W-01/W-02, completed experience W-06; Q-API and relevant channel/identity scenarios. |
| [Workflows and effects](../behavior/workflows-and-effects.md) | PostgreSQL domain receipts and Temporal progression have distinct authority. Implement the first duplicate/lost-response/cancel/reopen slice before adding agents. Preserve one effect identity through ambiguity and one aggregate budget across generations; test transaction ordering with real competing writers. | W-02; Q-WORKFLOW, X-30–X-33 and X-39; later action-specific proof in W-06. |
| [Agent execution and skills](../behavior/agent-execution-and-skills.md) | C-20 control, C-21 trusted SDK coordination and C-33 isolated execution are separated. Implement leases, bounded children, correlation, current grants and persisted observations before increasing agent autonomy. Child completion and model confidence must never close the case. | W-04, effectful workspace work W-06; Q-AGENT-RUNTIME and A/AR acceptance. |
| [SDK integration](../behavior/sdk-runtime-integration.md) | Standard SDK execution is selected, with application-owned context and authority. The highest early technical risk is exact prepared-plan/serialized-request fidelity plus interruption/reconstruction and sandbox adapter behavior. Build the smallest executable feasibility harness against the pinned closure; stop dependent work if the contract cannot be enforced. | Bounded feasibility alongside W-01; full W-04 qualification. No SDK/native-state persistence or fallback engine. |
| [Agent feature roadmap](../behavior/agent-feature-roadmap.md) | The 44 capabilities distinguish SDK primitives, provider-dependent functions and application responsibilities. Preserve required/conditional/deferred/rejected dispositions. Do not treat SDK availability as authorization to turn on summaries, compaction, notebook memory, automatic skill discovery or direct nested agents. | W-01–W-08 according to the existing feature map; promote only through its named gates. |
| [Troubleshooting method](../behavior/troubleshooting-method.md) | Domain routing, falsifiable hypotheses, controlled comparisons, effectful diagnostics and independent verification are explicit. Build representative ambiguous and misleading cases, and preserve failed/intervened trials. Differentiate diagnosis, mitigation and verified repair in the actual UI/result schemas. | W-04 diagnosis; W-06 controlled experiments/repair; DG-01–DG-18 and Q-QUALITY. |
| [Knowledge retrieval and memory](../behavior/knowledge-retrieval-and-memory.md) | Separate domain ownership, all-input lineage, temporal cuts, bounded graph templates and deletion barriers are strong. Deliver uncached exact/lexical retrieval and source-child authorization before vector/graph optimization. Establish exact eligible search as the recall oracle; demonstrate correction/revocation races and useful memory independently. | W-03 Knowledge, W-05 Memory; Q-KNOWLEDGE/Q-MEMORY with real RLS, lineage and provider evidence. |
| [Public web research](../behavior/public-web-research.md) | Public-only inputs, original-source verification, tool-specific scope, root budgets and ambiguous Research outcomes are specified. Ship Search/Extract, then bounded Map/Crawl, then separately admitted Research. A generated report is evidence to verify; unsupported hard service-internal limits cannot be promised. | W-02 mediation/accounting, W-04 direct tools, W-06 Research; PW and the two public-web gates. |
| [Cache and Redis](../behavior/cache-and-redis.md) | Redis has no authority; exact scope keys, current materialization, original age, bounded waits and safe bypass are explicit. Preserve the same-candidate uncached baseline and measure each class independently. Correctness must hold with all classes bypassed, cold caches and Redis outage. | W-07; Q-CACHE. No performance or cost benefit is assumed from installing Redis. |
| [Human access and federation](../behavior/human-access-and-federation.md) | Tenant-local identities, portal grants, local recovery and denial-aware restore are specified. The review closes sensitive-auth proof and active-head gaps. Implement actual provider callbacks, current authority, concurrent last-admin/federation transitions and same-user step-up before the full administrative UI. | W-01/W-02 foundations; W-04 task pause/resume; W-06 UI; W-08 restore/provider qualification. |
| [Task permissions and sandboxing](../behavior/task-permissions-and-sandboxing.md) | Task intent, upstream provisioning, requester entitlement and effect approval remain separate. Start with control-only proposals and bounded reads. Prove the shared-cluster runtime and filesystem boundary before code execution; pool placement alone does not establish containment. | W-04 reads/isolation; W-06 exact effects and independent cleanup; TP-01–TP-16/Q-TASK-ACCESS. |
| [Security and governance](../behavior/security-and-governance.md) | Least privilege, output audiences, independent review, workload authorization and untrusted-input rules are covered. Implement negative tests at each real process/network/storage boundary, including admission against stale grants and source injection. Keep trusted coordinators free of repository execution. | Security ships in every slice; Q-TEMPORAL-AUTH, Q-TASK-ACCESS and exact capability gates. |
| [Information boundaries](../behavior/information-boundaries.md) | Five custody boundaries, public/private separation and 28 information classes remain intact. Wire artifact inspection into actual release production, including layers, archives, provenance, annotations and evidence. Synthetic custody fixtures do not prove scanners or prevent leaks. | W-01 checks and compiler; W-08 actual artifact/publication inspection. |
| [Integrations and credentials](../behavior/integrations-and-credentials.md) | Source acquisition, requester access and effect authority are distinguished. Freeze one qualified route and credential profile per operation. Qualify deployed tool discovery, auth, pagination, schema drift and entitlement behavior; disabled or unsupported routes stay explicit. | W-02 service adapters, W-04 reads, W-06 governed writes; Q-INTEGRATION and connection gates. |
| [Capability registration](../behavior/capability-registration-and-configuration.md) | Signed registry closure, quarantine, private review, ordered activation and persistent denials are defined. Build typed registry resolution and stale-activation rejection first. Instructions, catalog visibility and successful probes never grant runtime authority. | W-01 foundations, W-04 API/inventory, W-06 complete admin flow; Q-CAPABILITIES. |
| [Administration and connections](../behavior/administration-and-connections.md) | Inert reservation, protected credential staging, account verification, renewal fencing and both Git publishers are explicit. Show every catalog state and preserve unknown/incomplete inventory. Implement API behavior before full UI, then prove actual onboarding/toggle/review outcomes independently. | W-04 and W-06; ADM scenarios/Q-ADMIN-CONNECTIONS; restore obligations W-08. |
| [Packaging and configuration](../behavior/packaging-configuration-and-deployment.md) | Source/runtime/configuration ownership, separate artifacts and signature trust are explicit. Manifest v2 now binds compatibility evidence, and Knowledge facade packaging is concrete. Build reproducibly from reviewed source/locks and exercise every workload entrypoint and credential boundary. | W-01 compiler/build foundation; W-08 full release closure/Q-RELEASE. |
| [Installation and upgrades](../behavior/installation-and-upgrades.md) | Explicit ownership, phase handlers, fencing, postconditions and state-preserving uninstall are specified. Implement the slice harness without relaxing shipped manifest closure. Test real rendering, namespace/kind ownership, ambiguous jobs and upgrade edges before calling an installer qualified. | Prerequisites delivered when each slice needs them; full first install/upgrade/restore in W-08. |
| [Operations, HA and recovery](../behavior/operations-ha-and-recovery.md) | Separate domain/Temporal recovery, independent generation/keys/denial journal, synchronous durability and retained-build drainage are covered. Prioritize real failure-domain, old-writer fencing and restore trials. Capacity arithmetic and three replicas are hypotheses until measured. | Early data/platform trials; Q-HA/Q-WORKFLOW and final W-08 recovery. |
| [Observability](../behavior/observability.md) | Product collection/export and target diagnostic access remain independent. Implement a real three-signal/dashboard/alert slice early, including exporter outage, bounded queues, authoritative query results and privacy. A working dashboard does not prove the whole pipeline or its source rights. | W-02 first slice; OBS-01–OBS-16/Q-OBSERVABILITY completed as applicable. |
| [Nebius observability](../behavior/observability-nebius.md) | Managed external storage and external Grafana remain selected. Keep metrics dataset/resolution retention, unknown trace retention, read-role differences, query limits and credential custody as explicit target qualifications. Do not substitute broad credentials or install a backend on failure. | Exact profile validation before target activation; no cloud discovery or resource changes in this review. |
| [Observability runbooks](../behavior/observability-runbooks.md) | Symptom, evidence and recovery ownership are defined. Instantiate actual contact points and rehearse operations for source lag, budget/queue saturation, unknown effects, credential failure and total pipeline loss. Keep the independent watchdog outside the failed application cluster. | W-02 initial runbook exercise; W-08 accountable operations handoff and recovery drills. |
| [Qualification and delivery](../behavior/qualification-and-delivery.md) | Evidence levels, scoped package exits and complete release closure are distinct. Use actual commands/results bound to candidate, configuration, target and workload. Preserve failed, intervened, excluded and not-run evidence. Small slice success never closes an unexecuted full-system scenario. | W-01 evidence-index foundation through W-08; 8A is an interim candidate milestone, 8B qualifies production. |

## Supporting surfaces

The main architecture, 33 components, interaction/protocol/data records, OpenAPI,
schemas, fixture families and validator wiring were reviewed together. The native
validator traverses the complete structured package; detailed semantic review
concentrated on authority, workflow ordering, evidence binding, deployment closure
and the changed predicates. This is not an exhaustive proof of every checker or
future service.

All 17 instruction skills, their references, role mappings, trigger/output cases
and diagnostic evaluation scenarios were reviewed for consistency with bounded
delegation and independent verification. Keep the frozen prior bundle as a
comparison artifact. Its archived payload was not executed and fresh model
quality evaluations were not run.

The 14 research registers preserve dated evidence and superseded decisions.
Decisive new identity and retention claims were checked against original official
pages; historical links were not all fetched again. UI source/readme and embedded
catalogs were inspected as synthetic previews. Updating a catalog does not
implement authentication or replace actual React/browser acceptance. The capacity
guide remains provisional arithmetic with historical account/quota/price inputs;
this review did not refresh live inventory or prices.

## Research and alternatives

Local contracts supplied product intent. No unresolved organizational question
required Slack or Confluence retrieval. Named people, target bindings and approved
budgets remain operator inputs, not invented facts.

Microsoft Learn verifies [forced authentication behavior](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow)
and the signed [`auth_time` claim](https://learn.microsoft.com/en-us/entra/identity-platform/optional-claims-reference).
The design's five-minute limit and 60-second clock-skew ceiling are application
decisions. Neither documentation nor the static proof schema qualifies actual
Conditional Access/MFA or the intended registration.

Fresh Nebius documentation still reports [14-day service metric/log limits](https://docs.nebius.com/observability/resources/quotas-limits)
and a different [monitoring-agent retention policy](https://docs.nebius.com/observability/agents/monitoring-agent#data-retention-and-deletion).
The pages do not establish that all datasets and resolutions are equivalent.
Consequently metric metadata now records uncertainty and target-specific proof
remains mandatory. Official public documentation establishes neither account
capacity nor current permissions.

| Option | Benefit | Cost or limitation | Decision |
| --- | --- | --- | --- |
| Leave the prior package unchanged and start building | Lowest immediate documentation effort. | Engineers would have to invent authentication evidence, compatibility binding and missing workload/exit details independently. | Rejected for the proven gaps. |
| Correct the existing authorities and deliver vertical slices | Preserves established topology and gives implementers one coherent behavior, schema and proof path. | Still requires substantial implementation and runtime qualification. | Selected. |
| Deliver only the deterministic W-01/W-02 support workflow initially | Produces early operational learning and de-risks identity, transactions, effects and telemetry. | Cannot claim the required agent/knowledge/memory/action product is complete. | Useful interim milestone within the selected plan. |
| Add another agent framework, identity broker, graph database or control plane | Could offer extra features if later evidence demonstrates a need. | Adds competing ownership, dependencies, qualification and operating cost without resolving these defects. | No evidence supports expansion now. |

Application and AI technology choices remain fixed. Agent design retains all four
behavior classes: deterministic authority/context/retrieval/effect controls;
direct classification/extraction/embedding calls; deterministic durable workflows
with explicit model steps; and bounded investigation/code-repair agents whose next
step depends on observations. A new stack selection was unnecessary. The system
design checklist covered product intent, domain/boundaries, data/API, reliability,
performance/cost, security, operations and delivery; it produced the concrete
findings above rather than another generic requirement list.

## /plan handoff

1. **Bind entry inputs.** Assign accountable owners to W-01–W-08; select the exact
   contract edition and declared nonproduction trial; supply the external Dev
   platform and protected configuration through the existing owner process.
   Freeze evaluation datasets/thresholds before the relevant measurements, not
   from the illustrative fixture values. No cloud provisioning is authorized here.
2. **W-01 — foundations and feasibility.** Scaffold the selected public repository
   from the [planned layout](../behavior/packaging-configuration-and-deployment.md#proposed-public-repository-and-release-artifacts).
   Implement strict schemas/API errors, identity and sensitive-auth proofs, RLS,
   migrations, compiler/build closure and test evidence. Run the bounded exact
   SDK/provider/containment experiment before dependent agent code.
3. **W-02 — first working support slice.** Implement intake → transaction/outbox →
   Temporal → service effect/receipt → delivery, with real duplicate, lost-response,
   cancellation, restart and independent telemetry observations. No agent path
   becomes available merely to make this demonstration pass.
4. **W-03/W-04 — knowledge then investigation.** Implement Knowledge API and its
   separate read facade with the shared policy implementation. Establish uncached
   retrieval/ACL/deletion baselines. Qualify SDK serialization, context, tool
   correlation, leases, depth-one children and recovery before agent activation.
5. **W-05/W-06 — memory and controlled actions.** Add independently governed memory,
   then complete the real Web/admin journeys, exact approvals, bounded effects and
   code experiments with independent review and verification. Close the inherited
   early-slice UI clauses explicitly.
6. **W-07 — measured acceleration.** Compare each cache class with the same current
   candidate in bypass mode under equal load. Keep any class disabled if its
   correctness or benefit criterion fails; retain negative results.
7. **W-08 — candidate and production evidence.** Build and verify manifest-v2
   evidence, every packaged entrypoint, real first install/upgrade/restore and
   independent key/denial custody. 8A completes the selected source/release
   candidate; supplied production infrastructure and exact target qualification
   precede 8B. Apply the existing release gate to every applicable obligation.

Use [the package catalog](../implementation.json) and
[whole-system handoff](../behavior/qualification-and-delivery.md#whole-system-implementation-handoff)
for module owners, dependencies and exit checks. Maintain the application README,
design and its future CHANGELOG Unreleased entries as implementation lands. Record
real commands/evidence in that repository; do not invent working product commands
in this design-only folder. Keep release rollback on qualified edges, fence old
writers, preserve unresolved effects and never restore old authorization epochs.

Before dependent activation, the remaining decision-changing evidence is: exact
SDK/provider and isolation feasibility; actual source/identity rights; supported
dependency and storage/failure-domain combinations; scoped telemetry query and
retention behavior; calibrated quality/cost limits; measured N−1 capacity; and
independent recovery custody. Failed evidence blocks the affected capability and
returns a bounded design amendment. It cannot silently select a fallback stack,
increase authority or turn a `not-run` result into a pass.
