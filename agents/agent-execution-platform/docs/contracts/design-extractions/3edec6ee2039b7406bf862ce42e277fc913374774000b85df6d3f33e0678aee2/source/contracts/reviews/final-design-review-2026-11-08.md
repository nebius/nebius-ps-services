# Final design review — edition 1.32

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Reviewed 2026-11-08. Scope: the complete standalone AEP design package, including
the platform and optional support-agent subsystem, all 32 behavior contracts,
machine-readable interfaces/catalogs, delivery plans, skill bundles, UI previews,
executive architecture and capacity amendment. Application services are not
implemented in this package. No cloud, provider or production qualification ran.

## Disposition

The selected architecture is suitable to begin implementation through W-01–W-08
with the explicit entry conditions below. The review corrected concrete design
gaps; it does not certify that an unbuilt system is operationally qualified or
free of undiscovered defects. Runtime gates remain mandatory and not-run.

Keep the fixed stack and its owners: OpenAI Agents SDK for bounded orchestration,
C-20 for deterministic admission/fencing, dedicated C-21 runtime Pods, C-33 for
untrusted execution, Temporal for durable progression, PostgreSQL domain owners
for authority, and Redis for optional acceleration. No new agent supervisor,
scheduler, graph database, compatibility shim or parallel authority store is needed.

## Findings and in-place disposition

| ID / priority | Finding and consequence | Resolution and proof boundary |
| --- | --- | --- |
| FR-01 / P1 | Resource safety was mandatory in prose but absent from accepted wire records. Implementers could not build one complete launch/observation/context path. | Added nine strict definitions, required deployment/launch/context bindings, extended the existing reservation ledger, private observation API, protocol/data ownership and synthetic negative checks. RM-01–RM-12 still require real enforcement. |
| FR-02 / P1 | Main inventory and resource alternatives still described pooled coordinators after dedicated runtime selection. Model-wait wording could incorrectly release residency. | Corrected inventory, admission, measurement, alternatives and RM-02/RM-09. Dedicated Pods retain resources until checkpoint/fence/quiescence; node loss retains unknown reservations. |
| FR-03 / P1 | Hook retries had finite counts but no complete prior-attempt quiescence rule or exact attempt identity. Timeout could overlap live execution. | Bind hook/input schema, attempt, containment, reservation and deadline; stale results cannot complete successors. Mediated egress, domain-owned effects and reconcile-before-retry are explicit. EX-03 remains a hostile-code/runtime gate. |
| FR-04 / P2 | Group size did not bound a complete Run graph or repeated replanning. | Added finite lifetime task/group/edge/depth/revision and pending-Run ceilings, with boundary fixtures and fairness/overflow acceptance. Values are safety ceilings, not throughput certification. |
| FR-05 / P1 | Generic S3/backup terminology could be interpreted as WORM, native replication or independent logical-database PITR. | Explicitly document Nebius feature limits, independent protection/copy verification and cluster-wide physical recovery. Deployment remains gated on the actual recovery threat model and drills. |
| FR-06 / P2 | Many qualification prerequisites were distributed across dated increments; no complete implementation-entry register tied them to owners. | Added current research, every-contract coverage, eleven owned prerequisite records and input links in all eight work packages. Preserve every runtime acceptance status. |
| FR-07 / P2 | Existing UI/SLO tests did not give one explicit cross-journey accessibility target and outcome-indicator contract. | Select WCAG 2.2 AA critical journeys and frozen user-centered SLI/burn policy; extend existing AEP-11/OBS-15 ownership without claiming preview certification. |
| FR-08 / P1 | W-04 required actual hostile/runtime containment tests while the workspace storage/process foundation was deferred to W-06. | Bring C-33 foundation and RM-05/RM-06 into W-04 before TP-14/WI-05/EX-03. W-06 consumes that qualified boundary for full installation/UI/effects. Existing acceptance IDs remain unique and W-08 closes all gates. |

## Scope-by-scope decisions

Each row was checked against the selected ownership, failure, authority and
delivery model. “Retain” means the contract remains selected, not runtime proven.
Evidence IDs refer to the [primary-source register](../research/final-design-evidence-2026-11-08.md).

| Contract | Owner / first delivery | Decision and remaining proof | Evidence / gates |
| --- | --- | --- | --- |
| [administration and connections](../behavior/administration-and-connections.md) | api / W-01 | Separate connection, credential, test and activation authority; prove current revision and disconnect races. | E13, E15, E16, E17; Q-ADMIN-CONNECTIONS |
| [agent execution and skills](../behavior/agent-execution-and-skills.md) | runner / W-04 | Retain application-owned child admission, bounded context and independent verification; no native snapshot authority. | E01, E02, E03, E14, E24; Q-AGENT-RUNTIME, Q-QUALITY |
| [agent feature roadmap](../behavior/agent-feature-roadmap.md) | runner / W-04 | Keep summaries, compaction and direct SDK durable integration deferred until explicit contract and quality gates. | E01, E02, E05; Q-AGENT-RUNTIME, Q-CONTEXT |
| [agent resource management](../behavior/agent-resource-management.md) | controller / W-04 | Close resource schemas, observation route, ledger and dispatch semantics; calibrate actual platform bounds. | E05, E06, E07; Q-RESOURCE-SAFETY |
| [cache and redis](../behavior/cache-and-redis.md) | redis / W-07 | Retain cache-only authority, bounded bypass and stampede controls; prove benefit per enabled class. | E12; Q-CACHE |
| [capability registration and configuration](../behavior/capability-registration-and-configuration.md) | controller / W-01 | Keep digest-bound publication, mandatory dependencies and immediate revocation independent of install success. | E13, E14, E20, E23; Q-CAPABILITIES |
| [channels and public api](../behavior/channels-and-public-api.md) | api / W-06 | Retain durable idempotent intake, no-store errors and authorized SSE; qualify full accessible user journeys. | E17, E22, E25; Q-API |
| [distributed agent runs](../behavior/distributed-agent-runs.md) | controller / W-04 | Correct dedicated-runtime waits; add whole-Run graph bounds, fair admission and quiescence before reuse. | E03, E04, E05; Q-DISTRIBUTED, Q-AEP-PLATFORM |
| [federation onboarding](../behavior/federation-onboarding.md) | api / W-01 | Keep callback reservation and immutable provider identity; actual Entra and recovery flows remain tests. | E17; Q-HUMAN-ACCESS |
| [hosted extensions](../behavior/hosted-extensions.md) | runner / W-04 | Bind exact hook and attempt identity; mediated network and domain effects; reconcile before retry. | E03, E07, E13, E14, E23; Q-HOSTED-EXTENSIONS |
| [human access and federation](../behavior/human-access-and-federation.md) | api / W-01 | Retain confidential code flow, current group grants and independent local recovery; upstream logout alone is insufficient. | E17; Q-HUMAN-ACCESS |
| [identity and access management](../behavior/identity-and-access-management.md) | api / W-01 | Retain group-only scoped roles and separation of model/tool/credential duties; no implicit content access. | E08, E17, E18; Q-HUMAN-ACCESS, Q-PROJECT-ISOLATION |
| [information boundaries](../behavior/information-boundaries.md) | lifecycle-jobs / W-01 | Keep public source/artifacts separate from private deployment, secrets and runtime data; prove anonymous distribution. | E19, E20, E21; Q-RELEASE |
| [installation and upgrades](../behavior/installation-and-upgrades.md) | lifecycle-jobs / W-01 | Release graph and one migration owner remain canonical; freeze exact supported tuples and old-worker drainage. | E04, E10, E18, E20; Q-RELEASE |
| [integrations and credentials](../behavior/integrations-and-credentials.md) | mcp / W-04 | Qualify transport-specific auth, renewal and token audience; writes retain one domain owner. | E13, E15, E16, E18, E23; Q-INTEGRATION |
| [knowledge retrieval and memory](../behavior/knowledge-retrieval-and-memory.md) | knowledge / W-03 | Keep current rights and complete derivative lineage; test selective ANN recall, source completeness and denial-preserving restore. | E08, E09, E11, E19; Q-KNOWLEDGE, Q-MEMORY |
| [model provider administration](../behavior/model-provider-administration.md) | api / W-01 | Retain write-only credentials and pinned effective models; native Messages remains disabled until typed conformance exists. | E01, E16, E17; Q-ADMIN-CONNECTIONS, Q-AEP-PLATFORM |
| [nebius workload identity](../behavior/nebius-workload-identity.md) | platform / W-01 | Preserve inbound/outbound distinction and preview/external-issuer prerequisites; no inferred IAM authority. | E18; Q-WORKLOAD-IDENTITY |
| [observability nebius](../behavior/observability-nebius.md) | observability / W-04 | Retain separate export and authorized diagnostic paths; no telemetry-based expansion of access. | E18, E21; Q-OBSERVABILITY |
| [observability runbooks](../behavior/observability-runbooks.md) | observability / W-08 | Use independent watchdog and bounded recovery paths; test alerts with real failures and user-journey indicators. | E05, E06, E21, E24; Q-OBSERVABILITY, Q-RESOURCE-SAFETY |
| [observability](../behavior/observability.md) | observability / W-01 | Retain external-default transport, bounded loss and privacy; distinguish dashboard availability from authoritative outcomes. | E21, E24; Q-OBSERVABILITY |
| [operations ha and recovery](../behavior/operations-ha-and-recovery.md) | platform / W-08 | Clarify object protection and cluster-wide PITR; freeze numeric recovery objectives and prove coordinated restore. | E03, E04, E06, E10, E11, E19; Q-HA, Q-WORKFLOW, Q-RELEASE |
| [packaging configuration and deployment](../behavior/packaging-configuration-and-deployment.md) | lifecycle-jobs / W-01 | Keep exact digest/signature closure, explicit resources and separate credentials; no tag-based or private-data publication. | E05, E18, E20; Q-RELEASE |
| [platform and agents](../behavior/platform-and-agents.md) | runner / W-04 | Keep configured agents and standalone Runs primary; support cases optional; dedicated Pod per admitted epoch. | E01, E02, E05; Q-AEP-PLATFORM |
| [public web research](../behavior/public-web-research.md) | mcp / W-04 | Keep public-only requests, source verification, explicit paid Research grants and unknown-cost reconciliation. | E13, E16, E23; Q-PUBLIC-WEB, Q-PUBLIC-WEB-RESEARCH |
| [qualification and delivery](../behavior/qualification-and-delivery.md) | lifecycle-jobs / W-08 | Add unified entry and input register; preserve all runtime tests as not-run until actual evidence exists. | E03, E04, E24, E25; Q-RELEASE |
| [sdk runtime integration](../behavior/sdk-runtime-integration.md) | runner / W-04 | Retain public SDK seam, canonical checkpoint reconstruction and C-33 execution; pin dependency closure. | E01, E02, E03; Q-AGENT-RUNTIME, Q-CONTEXT |
| [security and governance](../behavior/security-and-governance.md) | effects / W-06 | Keep deterministic authorization/effect commit, current source rights, containment and explicit threat model. | E07, E08, E13, E17, E23; Q-TASK-ACCESS, Q-PROJECT-ISOLATION |
| [task permissions and sandboxing](../behavior/task-permissions-and-sandboxing.md) | effects / W-06 | Keep exact target permission review and independent cleanup; hostile execution must not inherit cloud/provider credentials. | E05, E07, E18, E23; Q-TASK-ACCESS |
| [tenancy and projects](../behavior/tenancy-and-projects.md) | api / W-01 | Keep composite project ownership, RLS and finite disjoint budgets; namespace creation cannot multiply capacity. | E08, E18; Q-PROJECT-ISOLATION |
| [troubleshooting method](../behavior/troubleshooting-method.md) | runner / W-04 | Retain controlled experiments, negative evidence and independent outcome proof; evaluate representative unseen incidents. | E24, E26; Q-QUALITY |
| [workflows and effects](../behavior/workflows-and-effects.md) | workers / W-02 | Keep durable commands, effect receipts and unknown-outcome reconciliation; test real concurrent failover and rollover. | E03, E04, E22; Q-WORKFLOW, Q-TEMPORAL-AUTH |

## Other package surfaces

| Surface | Review / implementation boundary |
| --- | --- |
| Main design and executive architecture | Product/subsystem ownership and dedicated-runtime topology are authoritative; executive HTML remains explanatory. |
| JSON schemas, OpenAPI, protocols, component/interaction/data catalogs | One strict current contract; schema validity does not grant permission or prove transaction/lease enforcement. New resource route stays private and source-scoped. |
| Acceptance, compatibility and implementation catalogs | Stable acceptance IDs and one package owner per obligation; W-08 closes all applicable gates. No runtime status was promoted by this review. |
| Support skills, diagnostic scenarios and role bundles | Preserve mandatory safety/diagnostic closure, evidence discipline and bounded authority. Representative held-out incident/quality evaluation remains Q-QUALITY. |
| Synthetic fixtures and Python validators | Check shapes, wiring and independent negative predicates; boolean observations are supplied test facts, never measured implementation proof. |
| UI previews and Playwright scenarios | Test local synthetic interaction and role presentation only. Real browser/provider/accessibility and backend authorization remain explicit delivery work. |
| Capacity report | Retain the dedicated-runtime amendment; older small deployment estimates are historical examples. Recompute resource vectors and N−1/rollout capacity before scale claims. |
| Dated research/reviews and validation history | Preserve provenance. Current edition and readiness register govern interpretation; old successful static counts do not imply later runtime delivery. |

## Required inputs and failure behavior

The machine-readable [readiness register](../design-readiness.json) supplies the
full input, owner, freeze boundary, passing evidence and safe failure behavior.
These are implementation/qualification tasks, not unanswered architecture choices.
Do not replace them with invented endpoint names, credentials, pins or measurements.

| Input | Owner / package | Required before |
| --- | --- | --- |
| I-01 — Exact supported SDK/Python/Pydantic/OpenAI/Temporal/Kubernetes/CNPG/PostgreSQL/pgvector/Redis/chart/image versions, transitive lockfiles, digests, licenses and security support windows. | lifecycle-jobs / W-01 | before first executable slice |
| I-02 — Actual node allocatable/reserves, cgroup/CRI/runtime profile, source registration, independent node observation, CPU stop latency and finite workload envelopes. | platform / W-01 | before protected runtime admission |
| I-03 — Qualified gVisor/runtime tuple and enforced per-task filesystem byte/inode/PID limits, including tmpfs, deleted-open files and persistent storage. | platform / W-04 | before arbitrary code or extension execution |
| I-04 — Provider registration/callback, issuer/client/audience/subject, signing/rotation profile, Nebius federation eligibility and independent recovery custody. | api / W-01 | before each identity profile activation |
| I-05 — Exact provider model/endpoint/adapter, protocol/tokenizer/stream/accounting behavior, limits, data handling and allowed destinations. | runner / W-04 | before each model/tool connection activation |
| I-06 — Approved numeric RPO/RTO, fault model, synchronous failover policy, complete domain/Temporal/object/key recovery chain and independently protected denial journals. | platform / W-08 | before production and each recovery profile change |
| I-07 — Registry/evidence hosts satisfying anonymous image/chart/evidence pull, denied anonymous push, scoped publishing and independently trusted signatures. | lifecycle-jobs / W-08 | before release distribution |
| I-08 — Representative corpus, real ACL cohorts, source freshness/completeness, deletion semantics, embedding profile and retention policy. | knowledge / W-03 | before retrieval/memory serving |
| I-09 — Representative mixed workload and cost envelope, provider quotas, scheduler/Pod lifecycle limits and labeled independent incident outcomes. | runner / W-08 | before increasing supported scale |
| I-10 — User-journey SLI denominators/window/targets, burn policy, alert owners, retention, external watchdog and endpoint availability. | observability / W-08 | before production |
| I-11 — Accessible real browser journeys, error/retry semantics, secret handling and current role/source policy at every read/write. | api / W-06 | before user-facing release |

## Implementation and qualification sequence

1. Freeze each package’s exact inputs and contract digests. Implement the accepted schemas, owners and fail-closed behavior.
2. Deliver the small actual authenticated Run path through the existing package order. Prove duplicate/cancel/restart/unknown outcomes before expanding fan-out.
3. Add source/ACL retrieval, controlled effects, hosted execution and provider modes only as their specific gates pass.
4. Rehearse whole-system recovery, N−1 and rolling release overlap; then increase the supported scale through measured stages.
5. Bind release evidence to the exact tuple and workload. Keep model quality, deterministic safety, accessibility and operational recovery evidence separate.

The [implementation-entry contract](../behavior/qualification-and-delivery.md#final-implementation-entry--edition-133)
defines trial integrity and completion. A qualifying run observes the product
perform its steps; setup or recovery that bypasses them is not passing evidence.

## Verification record

See the current [validation entry](../../Agent-Execution-Platform-Design-Validation.md#final-design-review--edition-132)
for executed checks and exact counts. The design register statically requires
coverage of every behavior document, valid existing delivery/gate owners and
honest not-run runtime status. No application, live provider, cloud IAM, deployment,
load test, failover, restore or hostile-code qualification was performed.
