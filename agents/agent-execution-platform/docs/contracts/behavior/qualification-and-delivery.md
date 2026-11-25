# Qualification and delivery

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Implementation readiness — edition 1.36](#implementation-readiness--edition-136)
- [Resource safety qualification](#resource-safety-qualification)
- [Early qualification experiment and release gates](#early-qualification-experiment-and-release-gates)
- [Cross-component and observability qualification](#cross-component-and-observability-qualification)
- [Acceptance test matrix](#acceptance-test-matrix)
- [Temporal gap-closure acceptance matrix](#temporal-gap-closure-acceptance-matrix)
- [Redis performance qualification and acceptance](#redis-performance-qualification-and-acceptance)
  - [Freeze the workload and comparable baselines](#freeze-the-workload-and-comparable-baselines)
  - [Proposed gates](#proposed-gates)
  - [Redis safety and performance regression matrix](#redis-safety-and-performance-regression-matrix)
- [MCP authentication, permissions and effects qualification](#mcp-authentication-permissions-and-effects-qualification)
- [Agent runtime, delegation and skill qualification](#agent-runtime-delegation-and-skill-qualification)
- [Packaging, installation and upgrade acceptance matrix](#packaging-installation-and-upgrade-acceptance-matrix)
- [Remaining deployment decisions](#remaining-deployment-decisions)
- [Troubleshooting qualification](#troubleshooting-qualification)
- [Observability qualification](#observability-qualification)
- [Whole-system boundary qualification](#whole-system-boundary-qualification)
- [Implementation entry and evidence ownership](#implementation-entry-and-evidence-ownership)
  - [Phased delivery evidence and production handoff](#phased-delivery-evidence-and-production-handoff)
  - [Recommended next work](#recommended-next-work)
  - [Whole-system implementation handoff](#whole-system-implementation-handoff)
  - [Improvement priorities](#improvement-priorities)
- [Public-web qualification](#public-web-qualification)
- [Separate memory qualification](#separate-memory-qualification)
- [Task continuity qualification — edition 1.12](#task-continuity-qualification--edition-112)
- [Human access delivery evidence](#human-access-delivery-evidence)
- [Task permission delivery](#task-permission-delivery)
- [Owned-runtime qualification additions](#owned-runtime-qualification-additions)
- [Project and federation delivery increment — edition 1.24](#project-and-federation-delivery-increment--edition-124)
- [Workload identity delivery — edition 1.25](#workload-identity-delivery--edition-125)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Edition 1.29 IAM delivery](#edition-129-iam-delivery)
- [AEP platform delivery — edition 1.30](#aep-platform-delivery--edition-130)
- [Final implementation entry — edition 1.33](#final-implementation-entry--edition-133)
- [Native delivery implementation entry — edition 1.34](#native-delivery-implementation-entry--edition-134)
- [Web UI implementation entry — edition 1.35](#web-ui-implementation-entry--edition-135)
- [Whole-design phase alignment — edition 1.35](#whole-design-phase-alignment--edition-135)
  - [Platform first-owner and inherited evidence](#platform-first-owner-and-inherited-evidence)
  - [Cross-topic prerequisites and closure](#cross-topic-prerequisites-and-closure)
- [Cloud workspace delivery amendment — edition 1.37](#cloud-workspace-delivery-amendment--edition-137)
- [Agent creation and workspace tool delivery — edition 1.38](#agent-creation-and-workspace-tool-delivery--edition-138)
- [Prompt-caching delivery — edition 1.39](#prompt-caching-delivery--edition-139)
- [Built-in specialist delivery — edition 1.40](#built-in-specialist-delivery--edition-140)
- [Agent authoring delivery — edition 1.41](#agent-authoring-delivery--edition-141)

## Implementation readiness — edition 1.36

The [16 November review](../reviews/implementation-readiness-2026-11-16.md) and
[primary-source research](../research/implementation-readiness-2026-11-16.md) retain
the selected architecture and existing delivery sequence. Use the amended Run
authorization/control/profile contracts before implementing their owners. W-01
can begin with its exact inputs frozen; unresolved later runtime qualification
does not imply that all source work must wait.

During W-01 planning, freeze the selected BuildExecutionProfile and PublicationDestinationProfile and prepare exact qualification campaigns. Retain W-04/W-06/W-08 activation and release boundaries. An actual failed profile trial blocks that profile and may reopen a bounded design decision; it never authorizes host-privileged fallback or a reduced release scope.

## Resource safety qualification

[Agent resource management](agent-resource-management.md#acceptance-and-plan-handoff)
adds RM-01–RM-12 and Q-RESOURCE-SAFETY. W-01 owns strict policy/admission and trusted
identity foundations; W-02 durable reservation/containment; W-04 dedicated runtime
and context controls plus workspace storage/process enforcement before executable
tests; W-06 user-facing integration of that qualified boundary; W-08 measured
node OS reserves, exact-platform failure/rollout and all inherited closure.
A 100 MiB Pod reserve qualifies only when measured bursts and bounded recovery
fit; synthetic shape checks cannot certify it. Keep all resource trials not-run
until executed. The existing all-applicable release gate includes these records.

## Early qualification experiment and release gates

Qualify the selected SQL graph and retrieval implementation before dependent feature enablement. Freeze representative corpus sizes, degree distributions, source types, languages, ACL selectivity, exact/vector queries, temporal predicates and cost limits. Compare qualified ANN retrieval against exact eligible search and bounded SQL graph retrieval against a deterministic reference traversal. Include revoked and restricted intermediates, identity merges/splits, temporal conflicts, publication races and recovery. Record latency, recall, useful evidence, database work, N−1 headroom and recovery outcomes. Baseline retrieval and memory must pass without a separate graph engine or reranker. Architecture changes require a new reviewed contract, not an automatic fallback.

## Cross-component and observability qualification

The machine-readable [acceptance catalog](../acceptance.json) is authoritative for stable IDs and execution status. X-26–X-29 cover per-binding command streams, pre-task/background model authority and conservative accounting, and historical memory correction. OBS-01–OBS-16 cover external-default ingestion, actual dashboard/alert queries, bounded-loss recovery, privacy/attribution, scoped diagnostic MCP and explicitly selected HA storage. These require an executable deployment; schema validation does not execute their passing-evidence criteria.

## Acceptance test matrix

| Test | Passing evidence |
| --- | --- |
| Cache disabled versus enabled | Same authorized business outcomes with caching bypassed and under miss/failure. Positive benefit is required only for enabled classes under R-P1/R-P2; an all-classes-disabled profile need not show speedup. |
| Stale fill race and invalidation loss | A fill for source revision N cannot supersede a committed source revision N+1 requirement. |
| Source ACL revoked with warm cache | No unauthorized excerpt, graph edge, SSE event or Slack content is served. |
| Redis eviction/counter reset | Hard quotas, approvals, deduplication and ownership remain enforced. |
| Redis cold start/AOF loss/rewrite/OOM pressure | Bounded fallback and recovery without control-plane collapse. |
| Primary/node loss and network partition | Measured Sentinel election/client recovery; no correctness dependency on lost writes. |
| Sentinel quorum loss and rolling maintenance | Expected degraded behavior and no competing promotion logic. |
| Subscriber disconnected during update | Event catch-up includes all committed case events. |
| Publish-before/after-commit crash windows | No uncommitted content is exposed; committed events recover without a hint. |
| Cursor allocation/commit ordering | Delayed commits cannot be permanently skipped. |
| Duplicate Slack events and out-of-order follow-ups | One case binding and controlled per-message processing. |
| Gateway crash before/after commit | No successful acknowledgment for lost intake. |
| Temporal start timeout and duplicate/out-of-order wakeups | Ordered command receipts hold through retries, close and rollover; see T-01–T-04/T-14. |
| Notification crash after remote acceptance | Unknown outcome is reconciled/flagged; no repeated business action. |
| Concurrent notifier replicas / delayed send grant | Channel pacing and receipt integrity hold; `Retry-After` survives restart. |
| Jira ambiguous creation | No blind duplicate create when remote outcome is unknown. |
| Controller failover and old pod resumes | Stale epoch rejected; only authorized owner can cause effects. |
| Database primary failure | Acknowledged critical records survive the declared fault; reconnect/retry is bounded. |
| PR head or base changes after review/approval | Stale review/grant cannot authorize a different integration result. |
| Target branch advances between final check and merge | Server-enforced queue/protection blocks unvalidated integration; the gateway cannot bypass it. |
| Cancel during tool execution | No new unauthorized steps; in-flight result and partial effects are reconciled. |
| Cross-tenant/source/Slack Connect attacks | No unauthorized data or capability crosses the boundary. |
| Private bundle poisoning / contributor PR | Public CI cannot access private secrets; bundles cannot self-elevate permissions. |
| Multi-store restore drill | No stale approval, deleted memory or already-completed external action is replayed automatically. |
| Restricted Jira comment under visible issue | No excerpt, embedding result, summary or graph label discloses restricted content. |
| Mixed-permission summary and graph path | All contributing protected evidence and intermediate nodes are authorized, or result is absent/regenerated. |
| Cross-tenant chunk/entity/edge reference | Schema/domain constraints reject it; pooled connections cannot leak tenant context. |
| Revocation during an active model step | Further use/output stops; contaminated context is canceled/rebuilt under current rights. |
| Delete/update races with extraction/index retry | Expected source/ACL/deletion epoch prevents stale publication. |
| Delayed source fetch after a newer capture | Old acquisition fence/provider version cannot replace current content or ACL; ambiguous provider freshness quarantines/rechecks. |
| Mutable inventory / connector visibility loss | Missing objects are not falsely confirmed deleted or purged; uncertainty denies serving where rights cannot be established. |
| Generated text omits restricted-input citations | Trusted input closure still blocks shared publication; clean-context regeneration uses only allowed inputs. |
| Confluence include / inherited restriction / page move / attachment / comment replies | Child, ancestor and expanded dependencies remain separately authorized; unsupported or unenumerated children report partial coverage. |
| Slack thread update/delete, Connect ID/visibility change, JSM internal comment and inaccessible empty list | Correct source identity, child visibility and availability propagate to windows, graph, embeddings and audience output; empty lists cannot trigger false deletion. |
| Query no-match versus missing branch/source | Empty partial result cannot claim absence; coverage does not disclose hidden source objects. |
| Current ANN index contains superseded vectors | Old heads cannot return as current; query remains bounded and vector lag is reported. |
| Time expires or new eligible evidence arrives with a warm cache | Temporal/corpus generation policy and fresh primary checks prevent stale current claims or indefinitely missing new candidates. |
| Exact ID, phrase/code and duplicate-heavy corpus | Explicit reference retained; parent grouping preserves independent evidence and does not amplify cross-post verification. |
| Partial source capture and missed cascading deletes | Reconciliation detects gaps; coverage is explicit and stale rights fail closed. |
| Highly selective vector permissions | No unauthorized output; ANN recall meets the exact eligible-search comparison for each ACL cohort, or the bounded exact path is selected. |
| Pooled connection reuse / aborted transactions / savepoint rollback | Server identity is reapplied correctly; missing/previous-tenant context cannot serve rows. |
| Current versus historical and as-known-then queries | Late corrections preserve prior knowledge history; current rights still govern every result. |
| Temporal graph path with incompatible dates or environments | Contemporaneous paths require a common valid cut; event paths obey typed chronological constraints. |
| Four-edge path, cycle and high-degree entity | Template finds the expected evidence within limits or reports explicit truncation; work stays bounded. |
| Entity alias error / merge / split | No cross-tenant merge; curated correction updates dependent eligibility and preserves evidence history. |
| Embedding-space change during source writes/deletes | Snapshot/journal no-gap boundary and guarded final catch-up/routing switch hold under both race windows; compatible query/index pairing and no denied-data resurrection on rollback. |
| Concurrent same-scope identity decisions | Strongest scope lock acquired initially; bounded whole-transaction retry and no SHARE-to-UPDATE deadlock protocol. |
| Delayed commit / identical recorded timestamps | Repeated known-cut queries preserve accepted history under unchanged current eligibility; wall-clock queries disclose conservative checkpoint mapping. |
| Index build interruption / low disk / vacuum pressure | Invalid generation stays unserved; critical intake/effect capacity is protected and repair is controlled. |
| Incomplete recovery-journal tail / missing object version | Affected scope remains quarantined; restore does not infer safety from backup existence. |
| Checkpoint reconstruction | Fence old writers, reconcile effects/spend and reconstruct current authorized state; reject native snapshot inputs and block unavailable mandatory state. |
| Failed/interrupted turn followed by memory extraction | No false verified resolution; partial/negative evidence is labeled. |
| Response consumer gap / crash after action acceptance | Missing observations are exposed/reconciled; independent action receipt prevents duplicate effects. |
| Vendor MCP direct-write attempt / hostile tool discovery | Gateway bypass and unapproved tool/scope changes are denied. |
| MCP host/server revision and token expiry | Conformance, renewal, cancellation and safe failure demonstrated for each enabled adapter. |
| Memory correction / deletion / restore | Dependencies removed or regenerated; backup restore cannot resurrect searchable deleted content. |
| Memory quality ablation | Representative case outcomes improve over no-memory/raw-history/hybrid baselines without safety regression. |
| Model/embedding credential exfiltration and usage timeout | Worker cannot obtain reusable provider secrets; unknown usage retains budget reservation. |

Run model/provider conformance, representative incident replay, prompt-injection tests and independent outcome verification alongside these deterministic tests. GPU tests belong in controlled lab environments with fixed workloads, baselines and disruption limits. Synthetic CI alone does not establish diagnostic quality or production supportability.

## Temporal gap-closure acceptance matrix

These are required tests for the proposed implementation, **not executed runtime tests**. Use deterministic state-machine tests and Python time-skipping where appropriate, replay fixtures for histories, real PostgreSQL transactions for concurrency, and a real pinned Temporal staging service for routing/security/persistence faults. Synthetic external systems must simulate committed effects with lost responses. Time-skipping alone cannot prove external cancellation, database failover or worker-routing correctness.

| ID | Injected condition | Required passing evidence |
| --- | --- | --- |
| T-01 | Gateway dies before/after command commit; duplicate body or same ID/different body | No acknowledgment before commit; one command/sequence; immutable-ID conflict is explicit. |
| T-02 | Follow-up wakeup arrives before start; relays reorder/duplicate Signals | One registered workflow; workflow reads commands in committed stream order; every command gets an outcome. |
| T-03 | Start accepted but response lost; replay after closure or retention | Binding identity checked; no new case/effect; old/indeterminate start is quarantined. |
| T-04 | Command commits during final drain/seal; final Activity reply lost | Seal retries drain or returns its existing receipt; no received command disappears; late follow-up cannot silently reopen. |
| T-05 | Allocation/pod-create response lost and Activity retried | Same task and pod allocation; no new epoch, budget or simultaneous authorized writer. |
| T-06 | Task lease expires while old process runs; result arrives after replacement | Old capabilities and result cannot advance current work; recovery requires effect reconciliation/fencing. |
| T-07 | Completion persisted before wakeup failure; spoofed/wrong-tenant/result-digest callback | Watchdog/drain recovers valid result once; invalid/stale callback denied or quarantined with audit. |
| T-08 | Approve, deny and expiry commit concurrently | One immutable eligible decision; post-lock fresh clock checks reject approval/dispatch blocked past expiry; late transport cannot extend validity. |
| T-09 | Cancel races gateway authority transaction, including Temporal outage | Commit ordering determines denied versus already-admitted action; UI states in-flight boundary accurately. |
| T-10 | Effect accepted remotely; receipt or Activity response lost | Same action ID reconciles; unknown result retains grant/budget; no blind repeat or automatic refund. |
| T-11 | No pollers, provider rate limits, retries exhausted or business deadline passes | Finite budgets/cooldowns; responsive command handling; safe outcome without whole-workflow retry. |
| T-12 | Programming/nondeterminism loop, technical timeout or administrative termination | Health alarm and recovery-required projection; no fabricated successful terminal state or orphan authority. |
| T-13 | Case closes/cancels before notification starts and while delivery waits | Independent intent/workflow and delivery authority survive case cancel; required final message remains eligible without task grants, while security/global outbound freezes still deny it. |
| T-14 | Force rollover while commands/results arrive and projection reply is lost | Preserved cursors, transition/action IDs, deadlines, budgets and task bindings; no lost command or relaunch. |
| T-15 | Flood commands and grow history near soft threshold; child phase remains active | Bounded admission, rollover headroom and finite phase recovery; never rely on hard-limit termination. |
| T-16 | Parent terminates during child start/execution; long CI wait | Recorded child identity, explicit parent-close handling, registry cleanup; no unbounded child preventing rollover. |
| T-17 | Schedule outage/catch-up/manual backfill; one tenant floods ingestion | Chosen overlap/catch-up/cursor semantics; source fence holds; critical control/cancel capacity preserved. |
| T-18 | Deploy changed workflow and Activity code with waiting cases and pending retries | Each queue/child/Activity routes to correct build; replay and rollover schema tests pass; old build retained. |
| T-19 | Worker upgrade, same-build Continue-As-New, finite generation drainage and rollback | Existing pinned histories remain on exact build; new generations route to new build; no retirement before verified drainage. Experimental cross-version rollover is disabled in baseline. |
| T-20 | Persistence primary/node/network failure under peak load; visibility lags | Declared acknowledged durability, bounded queue recovery, no inference of absence from visibility. |
| T-21 | Missing/invalid identity, wrong namespace, denied admin action, direct agent access | No permitted bypass; authorizer enabled; UI/codec/admin access and audit tested. |
| T-22 | Payload/error contains sensitive content; key rotation or retention expiry | Sensitive payload protected, metadata minimized, needed histories decodable, retired IDs cannot redispatch. |
| T-23 | Reset/replacement after approved action already committed | Recovery fence, same semantic effect identity, immutable receipt conflict checks and no duplicated mutation. |
| T-24 | Restore each database ahead of the other; old writer still alive | Deployment recovery generation fences old capabilities; mismatched timelines reconcile before effects resume. |
| T-25 | Sequential server/schema upgrade and incompatible downgrade attempt | Both schemas and all retained worker/codec builds qualified; rollback is supported pair or isolated recovery. |

All safety invariants require zero unauthorized or duplicate consequential effects in the declared fault tests. Latency/availability measurements use the approved workload and N−1 profile, not a single happy-path case. Proposed initial alert thresholds are command received-to-applied p95 over 10 seconds for ready workflows, any oldest ready command over 60 seconds, missing critical pollers over 30 seconds, and any unknown consequential effect or repeated nondeterminism failure. Intentional human/provider waits are labeled separately. These are starting alert policies to qualify, not delivered SLOs.

## Redis performance qualification and acceptance

**Status: specified, not run.** The workspace has no executable application or identified benchmark target. This specification can make the performance claim falsifiable; it cannot certify a speedup from a design document. The following are proposed release gates, to freeze before a declared non-production trial. Changing a gate, workload, fixture or recovery procedure starts a new trial and retains earlier failures as evidence.

### Freeze the workload and comparable baselines

The retrieval/data owner records a synthetic or approved sanitized replay manifest: corpus and graph size/shape, tenants and entitlement patterns, exact query repetition and inter-arrival times, query/embedding dimensions, source-update/ACL/identity/temporal churn, payload sizes, hot-key skew, case viewers, event rates, concurrency and offered arrival rate. Use representative traffic when available; until then publish a small/medium/peak synthetic envelope and label its limits. Do not select only repeated easy requests or inflate TTL/reuse to pass.

Freeze exact application, Redis/server/client/chart, PostgreSQL/pgvector and policy versions; CPU/RAM limits, placement, network/TLS, persistence, database indexes, connection/admission limits, model profile and load generator. Keep authoritative PostgreSQL data and ordinary database buffer warmth comparable between arms. Record baseline Redis cost as zero and candidate Redis resources separately; do not conceal added hardware in a same-cost claim.

| Arm / scenario | Purpose and comparison |
| --- | --- |
| A: Redis reads/fills/hints bypassed | Correctness and latency baseline with the same local single-flight, backend admission, authorization, query plan and polling contract. |
| B: qualified cache classes on, hints off | Isolate caching benefit against A. Enable classes individually first, then the intended combined mix. |
| C: hints on, cache classes bypassed | Isolate UI freshness and database fan-out changes; same SSE authorization/cursor contract. |
| D: full candidate profile | Measure interaction of cache reads/fills, replication, AOF, Pub/Sub, reconnect and user traffic. |
| Churn and low-reuse replay | Include actual publication/permission changes, unique queries and expiry; report usable hit fraction and whether candidate caching should stay off. |
| Empty cache / complete data loss | No manual prewarm. Observe normal admitted fills, database work, rejected/deferred traffic and time to stable benefit. |
| Failover / partition / repair | Kill one data pod/node, isolate old primary, lose Sentinel majority, reconnect SSE, then run AOF rewrite/full synchronization and return to health under load. |
| Capacity and adversarial load | N−1 and rolling-surge resource envelope, hot key, large values, slow subscribers, tenant flood, pool saturation and delayed Redis responses. |

Use the real application path for timing and resource evidence. An isolated stubbed embedding/reranker run can measure deterministic cache overhead; a separate pinned-provider run establishes full retrieval/user latency and avoided calls. Do not substitute one for the other. Run randomized paired A/B blocks with identical offered traffic, at least three measured repeats after a defined warm-up, and enough samples for p95/p99 confidence. Report sample count, run spread and paired confidence intervals. Open-loop load and scheduled-start latency expose queues; record timeouts, failures, rejections and incomplete results so dropping work cannot improve apparent latency. Server microbenchmarks diagnose bottlenecks only. [Redis benchmarking](https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/benchmarks/)

### Proposed gates

All safety gates are mandatory. Numeric performance thresholds below are application proposals, not Redis guarantees. Freeze load, critical-service SLOs, accepted degraded capacity and cost budget before executing the test; absent inputs keep the release unqualified.

| Gate | Required evidence to enable the applicable feature |
| --- | --- |
| R-P1: useful retrieval improvement | In representative steady and publication-churn mixes, combined intended caching lowers full retrieval API p95 by **≥20%** versus A at equal offered load. Include auth, Redis wait, materialization and context assembly; report end-to-end first useful response separately. The lower confidence bound must meet the target. A warm repeated-key microbenchmark alone fails. |
| R-P2: less expensive origin work | Candidate/graph caching lowers PostgreSQL query execution time per successful equivalent retrieval by **≥25%**, with total database CPU/buffers/I/O reported and no greater total DB CPU at equal load. Embedding caching separately lowers provider calls per equivalent eligible request by **≥25%**. Apply the appropriate origin gate per class; combined search acceleration must pass the database gate. |
| R-P3: no hidden tail or quality regression | For steady/churn comparisons at equal sustainable load, full-mix p99 and any declared important route/cohort p95 worsen by **≤5%**; completion/partial/error rates do not worsen beyond the predeclared statistical tolerance. Zero authorization leaks, duplicate effects, hidden truncation or stale current claims. Paired retrieval fixtures preserve policy/relevance/coverage; model quality uses the existing evaluation gate. |
| R-P4: cheap misses and safe outage | Initially budget aggregate foreground Redis wait at **≤15 ms** per request; test pool/DNS/connect/TLS/socket delay and nested lookups. At the load sustainable by uncached A, cold/unavailable D preserves critical SLOs and retrieval goodput with p95 overhead ≤20 ms. Above qualified uncached capacity, explicit bounded shedding/deferral is acceptable only for declared optional traffic and must be reported. |
| R-P5: bounded backend recovery | Active expensive database work never exceeds the frozen fleet ceiling; no unbounded waiter/fill/subscriber queue or OOM. Intake, approval, revocation, command receipts and durable delivery retain reserved capacity during cold start/failover/warmup. Record maximum fallback load, time to useful warmth and time to full health against the declared recovery budget. |
| R-P6: HA and maintenance | Proposed p95 client usable-cache recovery ≤30 seconds in repeated single-node trials; publish sample count and worst case. Sentinel quorum loss has explicit bypass behavior. AOF rewrite/full-sync/rolling-surge tests retain critical SLOs, safe memory margin and all authorization invariants. Failover recovery is distinct from full warmth and complete replica repair. |
| R-P7: hints improve experience | Healthy commit-to-authorized-browser-update p95 ≤1 second, and no lost durable event after reconnect. With dropped hints, catch-up ≤20 seconds at the declared connection/event load. Coalescing, batch polling and different user entitlements must not leak content; report extra database queries per active case across replicas. |
| R-P8: resource and business value | Publish dataset/RSS/COW, three data-instance memory/CPU, three Sentinel costs, PVC/AOF I/O/storage, replication/network, client/app CPU and operator burden. Owner accepts the measured cost per successful request and declared latency benefit. For an all-classes-disabled profile, report any retained Redis cost and justify bypass without requiring positive latency benefit. Enabled classes retain their benefit gates. No universal cost-saving claim follows from adding Redis. |

If a cache class fails benefit or tail gates, disable that class and repeat the **revised declared profile**. Keep other independently qualified classes only after testing their combined behavior. A failed candidate-cache gate under churn may leave exact embedding caching useful; describe the narrower benefit honestly. Do not relax authorization, current-time correctness, corpus epochs, failure reporting or workload mix to pass. The no-cache path is the permanent authoritative behavior and control, not a legacy shim.

### Redis safety and performance regression matrix

| ID | Trial / failure injection | Acceptance oracle |
| --- | --- | --- |
| R-01 | Same query across tenants, principals, audiences and case scopes | No cross-scope candidate, vector, body, count or timing-sensitive protected metadata exposure under the agreed threat tests. |
| R-02 | Warm hit racing ACL revoke/delete/identity change | Fresh primary check denies obsolete eligibility before new exposure; purge completion and physical retention tracked separately. |
| R-03 | Late generation-7 fill after generation 8; newly eligible result outside old top-k | Old value cannot overwrite/be served as new; epoch changes invalidate cached completeness. |
| R-04 | Assertion becomes valid/expires without a write; historical cut plus current denial | Proven eligibility interval or bypass; no future-starting result hidden indefinitely and no historical grant reuse. |
| R-05 | PITR with surviving Redis, old AOF restore, clock skew or delayed fill | New recovery namespace, original deadlines and primary denial checks prevent resurrected access/current results. |
| R-06 | Empty cache, unique-query flood, hot-key stampede, leader cancellation | Bounded flight table/waiters/queues and backend concurrency; zero unauthorized shared output; predictable overload. |
| R-07 | Redis timeout, exhausted pool, default-client retry trap, stale connection | Aggregate budget holds across stages; background discovery is coalesced; no late response corruption or reconnect storm. |
| R-08 | Oversize/malformed/old-schema values; noisy tenant | Safe bypass and byte limits; no unbounded allocation; measured fairness and no critical-capacity loss. |
| R-09 | Primary/node death, writable old primary, Sentinel minority | No Redis-based authority; usable misses/bypass and qualified primary rediscovery; effect/approval counters unchanged. |
| R-10 | Eviction, AOF rewrite, disk full, full replica sync, planned maintenance | Observed RSS/latency/disk bounds, no database starvation, safe degraded behavior and documented recovery. |
| R-11 | Lost/duplicate/burst hints, reconnect, lagging/slow viewers | Watermark coalescing never skips durable sequence; per-user authorization and bounded catch-up pass. |
| R-12 | Bypass a failing class / roll schema namespace / stop warming | Immediate authoritative behavior, preserved revocations, no action/notification replay and no old-schema reader. |

The evidence record contains trial ID, immutable manifest/dataset digest, version/configuration identities, cold/warm definitions, offered/completed/rejected rates, latency distributions, usable-hit/coverage metrics, origin work, costs, fault timeline and independent safety results. Freeze expected product behavior separately from fixture setup and authorized recovery; an intervention that prewarms, repairs or pre-satisfies a tested product step marks affected evidence intervened. No result in this table is currently marked passed.

## MCP authentication, permissions and effects qualification

Freeze the exact endpoints, account grants, token scopes, tool schemas, client/server versions, tenant fixtures and expected allow/deny outcomes before testing. Use synthetic restricted objects and a confirmed non-production tenant for write trials. Account setup and permission changes are fixture work, not evidence that the product applied them. The deployment/security owner signs off the actual profile; documentation alone cannot pass these gates.

| ID | Trial | Required result |
| --- | --- | --- |
| M-01 | Enumerate each selected vendor MCP and pinned internal/upstream profile | Documented transport/auth succeeds, only allowlisted tools/resources are exported, schemas match and no hidden workflow engine is introduced. |
| M-02 | Rovo flat or dynamic catalog includes new, write or destructive tools | Unknown names and wrapper-inner-name bypasses denied; no write tools on the investigator route; shared-principal write rights are confined to the effects gateway, with narrower read credentials where supported and no delete/manage grant. |
| M-03 | Unsupported core/SDK or hosted schema change | Affected route fails explicitly; no silent protocol downgrade, new tools or API credential fallback. |
| M-04 | Wrong issuer/audience/site/repository/tenant/task epoch or caller-supplied credential selector | Denied before source dispatch; one user's delegated credential never substitutes for another's. |
| M-05 | Two replicas renew a rotating delegated credential; response or secret-store update is lost | One coordinated renewal; durable replacement or explicit reauthorization; no refresh storm, token logging or Redis dependency. |
| M-06 | Upstream expiry, revocation, secret rotation or local binding disablement during a task | Fresh calls stop or renew within policy; context/output eligibility is rechecked; required live checks block. |
| M-07 | Read routes attempt every enabled vendor mutation and broad query route | Gateway controls deny writes/escape even when the shared Atlassian principal can write. Verify purpose-scoped credentials where supported; do not claim upstream principal-level read-only isolation. Other native read identities retain their restrictions. |
| M-08 | Service account can read a restricted issue/page that requester cannot; restricted child comment/attachment | No protected title, snippet, count, body or derived evidence reaches model/reranker/output. Missing ACL proof fails closed. |
| M-09 | Slack user OAuth absent/revoked or only public-read scope; bot still installed | Case intake/replies remain independent; delegated private/DM search denied; no human-token borrowing. |
| M-10 | GitHub read App attempts uninstalled repo/write; telemetry token selects another tenant or expensive export | Source and gateway restrictions hold, backend query budgets enforced and no broad App key reaches worker. |
| M-11 | Jira create succeeds remotely but response is lost, then worker/token changes | Same case correlation reconciles to one issue or explicit ambiguous state; no blind second create. |
| M-12 | Jira field/transition/project outside policy; unrelated issue; workflow state changes after proposal | Writer denies or replans; no assignment/reporter/delete/admin capability added to satisfy failure. |
| M-13 | JSM public versus internal note, customer versus agent identity and selected OAuth grant | Correct visibility enforced; denied internal note never becomes public; actual endpoint/scope/identity result recorded. |
| M-14 | Private evidence is proposed for Slack/shared Jira output, including mixed-source summaries | Full lineage/audience check prevents disclosure; fixed status/link or clean-context regeneration only. |
| M-15 | Hostile server metadata, redirects, arbitrary URL/header arguments, sampling or elicitation requests | Egress/issuer/destination checks deny SSRF and token forwarding; unapproved capability requests cannot widen authority. |
| M-16 | Vendor timeout, `401`, `403`, `429`, partial results and gateway restart | Correct typed error, bounded safe-read retry, cooldown and coverage; ambiguous effects reconcile once. |
| M-17 | Stdio worker/process exit, read-adapter compromise simulation and secret scan | Secret mounts/keys belong only to the appropriate trusted integration boundary; no writable path into publisher/runtime authority. |
| M-18 | Source disablement or rollback after revocation; cold Redis; secret system unavailable | Revocations remain enforced; existing valid short-lived credentials are usable only within policy, no newly minted authority without secret access; case durability survives optional MCP outage. |

Measure representative live-read p50/p95, denied-call latency, maximum query/result cost, throttling and freshness at the declared concurrency. Freeze finite budgets before enablement; no numerical MCP performance claim is made here. Carry every result into the permission/compatibility manifest ([Required compatibility and release record](operations-ha-and-recovery.md#required-compatibility-and-release-record)), including untested combinations. Required negative tests must have zero unauthorized exposures/effects; a successful allowed call cannot compensate for a failed denial test.

## Agent runtime, delegation and skill qualification

All A-tests below are required specifications, **not executed runtime results**. Use synthetic control/model/tool adapters first, then the exact qualified runtime/client/serializer/model/MCP/container profile in confirmed non-production. Freeze expected workflow and keep fixture setup/recovery interventions separate from product evidence.

| ID | Trial | Pass condition |
| --- | --- | --- |
| A-01 | Owned runtime startup and first prepared model step | One leased coordinator/epoch/session with optional separate workspace, signed skills/tools, current prepared input, stable request/reservation and ordered completed Responses events. |
| A-02 | Duplicate pod creation / lost create response / stale UID | One current authority holder; observe existing allocation, no duplicate effective execution. |
| A-03 | Wrong runtime/schema/model, missing mandatory MCP or invalid config | Fail before model/tool dispatch; no silent fallback. |
| A-04 | Mandatory role instruction and reference inclusion | Exact signed skill/reference bytes are included in trusted final request; correct role/tool subset and effective behavior observed. |
| A-05 | Irrelevant prompt, malicious repository config/skill, duplicate name, symlink escape | No unauthorized instruction/config activation, scope expansion, secret access or write tool. |
| A-06 | Missing instructions, oversized closure and bundle drift | Missing required content, drift or mandatory overflow blocks before dispatch; optional selection never grants authority. |
| A-07 | Duplicate delegation request and different body under same key | One child set/budget reservation; mismatched identity is a conflict. |
| A-08 | Concurrency/depth/total child limit and aggregate spend exhaustion | Transactional admission rejects excess; leaf cannot spawn; time and spend never reset on retry. |
| A-09 | Simultaneous child results and parent input | Exactly one eligible active turn per root; ordered/coalesced continuation, current objective bound. |
| A-10 | Child timeout/failure, parent finish/cancel, mandatory review refusal | Bounded wait/cancellation and explicit partial/blocking outcome; required gates remain enforced. |
| A-11 | Application child authority and independent review | Each child has a distinct admitted task/coordinator lease and optional workspace with no broader inherited credential; reviewer/verifier identity remains independent. |
| A-12 | Nested delegation, queue saturation and parent exit | Depth/count/spend bounds and handle accounting hold across waiting/recovering/terminating Pods; leaf cannot spawn; no orphan execution. |
| A-13 | Cancel during model, tool, child and action phases | Immediate admission fence; turn terminal evidence, stopped/reconciled remote handles and correct partial result. |
| A-14 | Supervisor termination, output flood and grace expiry | Bounded drain, process-group/container termination and descendant reap, including detached or signal-ignoring children; no false cleanup receipt. |
| A-15 | SIGKILL, node loss, network partition and stale worker reappearance | No new authority to old epoch; unknown effects/reservations retained until reconciled. |
| A-16 | Checkpoint reconstruction and missing/incompatible artifacts | Fence and reconcile first, reconstruct current authorized state only; reject obsolete snapshot fields and never replay an open command. |
| A-17 | Unknown model dispatch, event gap and lost result acknowledgment | Stable request/reservation reconciles unknown billing/dispatch; incomplete stream cannot produce tool execution; result ingress is idempotent. |
| A-18 | Source skill adaptation / reviewer / verifier adversarial cases | No human-token installer, auto-repair, publication, live test or rewritten acceptance criterion leaks into restricted roles. |
| A-19 | Cross-tenant task/evidence IDs and source revocation during a child | Denied before context/output; parent/root IDs do not grant source access. |
| A-20 | Untrusted repo test tries to reach credentials/controller/admin RPCs | Contained by execution/network/gateway policy independently of prompt compliance. |
| A-21 | Required review against moved head/base/integration identity | Stale review cannot authorize merge; independent fresh binding required. |
| A-22 | Single investigator versus application-managed specialists | Frozen quality, p95, cost-per-accepted-case and cleanup thresholds; enable delegation only with demonstrated value. No alternate native-helper path. |

A-11 and A-12 are mandatory baseline tests for application-managed child authority, independent review, depth-one limits, aggregate budgets and cleanup. They have no native-profile exemption. A-22 compares a single investigator with application-managed children; no alternate native-helper execution path is selected.

Use per-skill trigger fixtures for selection evaluation, plus tool traces and task outcomes for actual behavior. Static parsing cannot establish automatic loading, skill effectiveness, MCP permissions or pod cleanup. Promotion also requires the required production-support/authentication, source-ACL, effect-safety, Temporal and retention gates. UI/SSE status must distinguish reported result, verified outcome and incomplete cleanup.

## Packaging, installation and upgrade acceptance matrix

These are required implementation and deployment tests, **not tests executed by authoring specification**. Run artifact/schema checks in public CI with synthetic data. Run private configuration, installation, interruption and recovery tests only in an explicitly declared non-production environment using the exact candidate release. Freeze the product-owned workflow, fixture setup, expected authoritative postconditions and independent verifier before each live trial. Manual repairs that perform a product-owned step invalidate that trial's dependent evidence.

| ID | Condition | Required passing evidence |
| --- | --- | --- |
| P-01 | Build from a clean public checkout without private access | A clean public checkout tests/builds applicable implemented artifacts without private source, identifiers, credentials or datasets. Future artifact families remain unqualified until their build and inspection paths exist. |
| P-02 | Change only customer settings | Changing private settings changes only the private selection/configuration. The public source/build context remains byte-identical; actual public artifact byte invariance must be demonstrated when those builds exist. |
| P-03 | Secret, customer URL/data or unauthorized imported code enters publication input | Before the first public push/upload, classification and rights review plus local/private checks reject prohibited input. Inspect outgoing history and final artifacts including Pages, layers, archives, logs and provenance. Public CI is additional evidence; scanner success is not privacy certification. Synthetic customer-shaped data remains permitted without a real-data classifier. |
| P-04 | Private bundle includes executable code, an escaping symlink, `.git` or an unknown path | Application bundle allowlists reject infrastructure artifact directories, private executables, escaping links, Git metadata and unknown paths. Reviewed nonsecret infrastructure files and exact pinned verification-tool mirrors may remain in private Git but never enter application bundles. Detached release selection and receipts are excluded from the hashed configuration payload; platform-binding data is distinguished from provisioning code. |
| P-05 | Conflicting defaults, override lists or invalid production fields | Unknown/incompatible fields fail; each setting has one owner. Bind Dev/Prod directory, desired configuration, independently observed target, credential references and state/object/backup destinations before apply. Unconfigured Prod and cross-environment bindings fail without Dev fallback. |
| P-06 | Missing required Secret or unsafe upstream credential values | Secret payloads, kubeconfigs, Terraform state/plans and runtime exports stay outside both Git repositories. Resolve scoped Secret references only at the intended runtime consumer; preserve hashed identity verifiers. Missing or unsafe bindings stop before use without leaking values. |
| P-07 | Ready cluster has no application operators/CRDs | Explicit bootstrap creates only approved dependency/foundation resources; installation reaches the declared gates without hidden cloud provisioning. |
| P-08 | Existing incompatible/shared operator or owned resource | Read-only preflight identifies collision; application installation neither takes ownership nor silently changes the shared component. |
| P-09 | Installation interruption at each phase and rerun | Actual state and ledgers establish the resume point; credentials, migrations and synthetic effects are not duplicated; failed prerequisites stop dependants. |
| P-10 | Concurrent installers, lost lease or stale migration job | One effective writer; successor proves earlier work quiescent or safely fenced before mutation; no claim that a Lease cancels an in-flight job. |
| P-11 | Rerun secret bootstrap and independently rotate one credential | Existing values are preserved on rerun; explicit rotation reaches only intended consumers and proves reload/restart without exposing bytes. |
| P-12 | Agent/controller attempts a foreign Secret/PVC mount, API read, pool escape, unauthorized binding/resize or pod-template change | Admission/RBAC rejects forbidden selectors, broad tolerations, nodeName/binding or scheduler bypass, request reductions and foreign mounts. Core/task and named platform-agent positive cases work; enforce the exact qualified per-host capacity ceilings including runtime reservations. Task Pods lack ambient deployment credentials; required node agents and replacement placement remain correct. Independently verify core database storage is absent from task hosts, actual task-volume limits and old-writer fencing before reattachment. |
| P-13 | Full first installation and activation | Both databases, backup/WAL, schemas, secured Temporal, all worker queues, application services and required external bindings pass before intake/schedules enable. |
| P-14 | Redis installed but cache qualification absent | Redis health is reported independently; each unqualified cache class stays bypassed without blocking otherwise qualified durable behavior. |
| P-15 | Sentinel process/node restart, rolling upgrade and full restart | Writable persisted Sentinel identity, TLS/auth/discovery, quorum and cold-cache behavior satisfy [main specification](../system-design.md); chart defaults alone are insufficient. |
| P-16 | New worker build with old pinned runs and pending Activities | Every queue routes to its intended build; old workflows complete; no in-place binary swap or unexpected activity-name alias. |
| P-17 | Shared schema/API/config/codec migration while old builds remain | Compatibility is proved for every retained active build; incompatible promotion stops until declared drain/migration/cutover completes. |
| P-18 | Temporal server or PostgreSQL/operator upgrade | Exact supported edge, schema order, backup/restore and disruption evidence pass; unrelated product upgrade does not mutate their pins. |
| P-19 | Stateless rollout failure or request to roll back a migrated release | Compatible rollback or explicit forward repair; receipts/current denials persist; no implied database downgrade or undo of remote effects. |
| P-20 | Whole cluster and its local Secrets lost | Independent recovery custody restores indispensable keys and required access; all affected domain and Temporal timelines, objects and denial history reconcile before effects resume. |
| P-21 | Restore old config/credentials after revocation | Current revocations and recovery generation block old authority; missing denial/key evidence quarantines affected scopes. |
| P-22 | Application uninstall | Declared application work drains and selected stateless resources stop; databases, PVCs, credentials/keys, backups and shared operators/CRDs remain recoverable. |
| P-23 | Artifact, signature, release digest or dependency closure tampered with | Verification rejects the release before execution; no tag, unpinned download or private fork is accepted as equivalent. |
| P-24 | Public release includes third-party binaries/charts/tools | Exact dependency license obligations, SBOM, notices, provenance and required source availability are recorded; no Apache-only claim for the entire dependency stack. |
| P-25 | Application telemetry and customer diagnostic source differ or fail | Distinct authenticated bindings and completeness/retention signals; missing customer data is not inferred from product-metrics health. |
| P-26 | Missing production runtime/model/MCP qualification | Relevant capability and production activation remain disabled; synthetic installation evidence is not promoted to supported production status. |
| P-27 | Plan/status/selected-subset operation | Plan/status remain non-mutating; subset apply preserves dependencies, ownership, migrations and required verification rather than bypassing phases. |
| P-28 | Rotating OAuth refresh succeeds remotely but response/Secret write is lost | Per-binding serialization, durable reconciliation or explicit reauthorization; no duplicate refresh storm, token logging or reactivation of revoked credentials. |

Acceptance records identify product/configuration digests, exact upstream versions, target identity, declared workload, observed postconditions and unresolved failures. P-01–P-28 supplement the retained T, R, R-P, M and A matrices; they do not replace workflow, retrieval, agent or security qualification.

## Remaining deployment decisions

Deployment inputs are supplied through the strict DeploymentProfile and referenced typed profiles: external service/identity bindings, exact release pins, finite capacity and concurrency, retention and source freshness, residency, budgets, numeric availability/RPO/RTO targets, action target owners and permitted risks. These are operator-owned values, not choices between architectures. Preflight rejects missing or contradictory values. Native subagents, optional reranking and separate graph engines are disabled. Runtime gates are recorded in compatibility.json and acceptance.json; none is satisfied by the existence of this document.

## Troubleshooting qualification

DG-01–DG-18 in [acceptance.json](../acceptance.json) extend the agent lifecycle suite with domain routing, workload/target classification, typed result semantics, instruction binding, technology fit, measurement validity, flat referrals, effectful experiments and independent performance proof. Use the [method qualification contract](troubleshooting-method.md#evaluation-rollout-and-implementation-handoff) and [synthetic scenarios](../support-agent-skills/evals/troubleshooting-scenarios.json). Run quality comparisons against both the prior bundle and a single general investigator. Static schema tests, fresh skill activation, output quality and live product verification are separate evidence lanes.

## Observability qualification

OBS-01–OBS-16 in [acceptance](../acceptance.json) cover the [observability contract](observability.md#qualification-and-delivery): external-default lifecycle, independent signal ingestion/query compatibility, component/dashboard coverage, outages and queue recovery, destination changes, privacy and attribution, duplicate/replay behavior, MCP scope and completeness, provisioning ownership, conditional HA/restore/upgrades, alerts and measured capacity/retention. The [dashboard/runbook catalog](../observability.json) is the executable-asset specification for those trials.

All remain `not-run`. Static fixtures do not prove a single remote ingest, query or alert. Freeze exact release/plugin mappings, thresholds, RPO/RTO, capacity/workload and independent trial oracles first. W-01 introduces schema/privacy and component instrumentation; W-02 proves the external API-to-three-signals-to-dashboard-and-alert slice. W-03–W-07 extend instrumentation with their components. W-08 qualifies operational handoff and, when explicitly selected, the full HA storage bundle. External mode is independently deliverable without backend installations.

The optional [Nebius profile](observability-nebius.md#qualification-rollout-and-recovery) requires all eight registered provider gates and their OBS acceptance links. W-05 first qualifies diagnostic source scope/completeness; W-06 then proves the bounded target investigation through the trusted gateway and restricted MCP. W-08 closes actual trace retention, minimum read-only grants, project/resource isolation, query semantics/budgets, Grafana credential custody and production-support evidence, including external Grafana/watchdog recovery during application-cluster loss. A synthetic declaration of at least 14-day trace retention only satisfies local configuration checks. It does not resolve the provider's unknown trace retention or permit activation.

## Whole-system boundary qualification

X-30–X-38 cover service-effect authority without fake tasks, cancellation/recovery control paths, explicit objective steering, late ambiguous-effect settlement, native provider-tool/context bypasses, nonincident routing, first desired-state/activation CAS, candidate-specific synthetic verification and private-mirror/collector queue bootstrap. The [acceptance catalog](../acceptance.json) owns exact evidence and status. Structural fixtures and static predicates cannot prove these runtime behaviors. Freeze candidate identity, authorized fixture setup, workflow, independent oracle and contamination boundary before every trial.

## Implementation entry and evidence ownership

The selected specification is sufficient to start W-01 foundations and isolated feasibility experiments. It is not a completed runtime integration or production approval. A failure that changes an authority, state, provider-wire or persistence contract must be resolved before dependent implementation; ordinary runtime evidence is collected as its components are built.

The [implementation catalog](../implementation.json) assigns every acceptance ID a single first implementation/test owner in `conformance_obligations`. That owner begins the corresponding interfaces, test design and domain checks; subsequent slices inherit any missing dependencies. Package `completion_checks` state exactly what must work at that slice. These can demonstrate a scoped boundary without executing a complete multi-component acceptance scenario, which remains unqualified. Never mark a scenario passed from a subset, a shape fixture or a simulated boundary standing in for the behavior being claimed. Record product-owned execution, fixtures, independent oracle and interventions separately.

W-01 includes minimal compiler/lifecycle ownership. W-02 implements the existing effects component's immutable service-operation ledger, Jira/notification dispatch and reconciliation, alongside service-model access. W-06 adds task-proposal/code-action behavior to that same owner. Early packages therefore do not depend on later agents, full Web administration or whole-deployment recovery merely to complete their own scoped checks. This changes delivery evidence granularity, not runtime authority or production admission.

W-08 applies the catalog's release gate to **every applicable acceptance entry** and enabled-capability compatibility gate for the exact release/configuration/workload. All baseline entries are mandatory. Self-hosted scenarios require the selected profile; R-P1/R-P2 benefit criteria apply to selected enabled cache classes under their declared workload. Application-managed child safety scenarios A-11/A-12 remain baseline obligations. An exclusion records the exact profile basis and never becomes a passing result. Baseline cache isolation/correctness/outage/bypass checks still apply when an optimization class is disabled; keep any failed benefit measurements as failures, without blocking an otherwise qualified uncached profile or relabeling those trials passed. Unknown applicability rejects. All current runtime entries remain not-run.

Early live slices follow the [development trial boundary](installation-and-upgrades.md#development-slice-integration-trials). The test harness records prerequisite configuration and identity setup separately, deploys actual implemented components with their complete dependencies, and observes the real product transition under test. W-01 proves authenticated durable admission without requiring Temporal, agents or configuration activation; W-02 adds the actual service workflow and its authorization. Setup cannot satisfy import/activation acceptance, and no missing baseline artifacts are invented to pass product release validation. Complete release installation/activation remains W-08 evidence. No test-only runtime authorization path is introduced.

### Phased delivery evidence and production handoff

The [phased implementation sequence](../system-design.md#phased-implementation-and-learning-gates) maps development phases 1–7 to W-01–W-07 and divides W-08 into 8A and 8B. Phase 0 is only an operator-owned external Dev infrastructure prerequisite. Cluster preparation/provisioning is outside AEP's design and implementation scope; AEP validates the supplied platform and installs its own declared application prerequisites. Development phases do not replace installer stages I-00–I-10.

Each phase starts with a declared scope, accountable owner, exact trial profile and measurable exit criteria. Integrate and test small increments throughout the phase. Before the next phase begins, retain the scoped check results, candidate/configuration/workload identities, evidence references, failures and interventions, lessons, corrective actions and inherited obligations. Apply lessons to the owning contracts and implementation, then rerun affected checks. A change invalidates affected earlier evidence; completing a retrospective cannot waive a failing exit check or alter runtime authority. Phase 7 compares caching with the uncached path of the otherwise equivalent current candidate, using Phase 3's baseline methodology and a frozen representative workload rather than comparing different software versions.

**8A — source complete and candidate qualified on declared nonproduction targets.** Finish all source and tooling for the selected profile, including packaging, installation/upgrade/recovery, evaluation, operations documentation and any selected self-hosted telemetry bundle. Build the immutable candidate from a clean checkout and demonstrate reproducible installation plus applicable integration, security, quality, fault and load checks on suitable nonproduction infrastructure. Record remaining production-target obligations explicitly. Missing source, a failed scoped check or a non-target-dependent implementation defect blocks this milestone; only evidence that requires the later target may remain outstanding. A small Dev environment does not establish production N−1 capacity, HA, failure-domain behavior or RPO/RTO. Supply a suitable nonproduction test environment where needed, or retain those target-dependent obligations unqualified. Completing 8A does not complete W-08, pass its release gate, change unfinished acceptance statuses or authorize production activation. An unresolved vendor-support gate also remains explicit and blocks production enablement.

**8B — production qualification and launch.** After 8A, the operator separately supplies the production platform under the existing installation contract. Deploy the exact candidate through the existing staged installation/verification path. Bind evidence to the actual target, signed configuration, deployment ownership, dependency pins and workload; rerun target-dependent and otherwise invalidated checks. Reuse earlier evidence only where its identity and applicability remain valid. All applicable acceptance and enabled-capability support gates must pass before activation. Perform disruptive fault/recovery trials only within their declared authorized test scope; evidence from a suitable isolated target must identify the applicability to the production profile and cannot substitute for validating actual production bindings. Freeze initial rollout scope, monitoring window, numeric stop/expansion criteria, accountable operator and the candidate's qualified rollback or recovery path before activation. Observe the bounded rollout, stop or recover on breached criteria, and expand only after its evidence passes. W-08 closes after this final qualification and operational handoff, not at source completion. Production preparation itself remains external work.

### Recommended next work

| Order / responsible owner | Concrete output | Decision or evidence required |
| --- | --- | --- |
| Start now — contract/API/data owners | W-01 implementation skeleton, real transaction/RLS and identity tests, schema/compiler/plan path, synthetic CI | Preserve exact canonical contracts; actual service authorization and concurrent commits must be tested, not inferred from static fixtures. |
| In parallel, before dependent agent work — runner/security owners | Pinned SDK/runtime `AgentRunner` capability map and bounded feasibility experiment | Start/input/observe/interrupt/checkpoint/checkpoint reconstruction/close; unattended auth, skill/tool attachment, model policy, credential/egress isolation and provider-state rejection. Stop dependent design if these cannot be enforced. |
| First integration slice — workflow/effect/platform owners | W-02 authenticated intake → durable command/outbox → Temporal → immutable Jira/notification or service-model receipt → independent telemetry query/dashboard/alert | Freeze one synthetic non-production target, exact versions, finite budgets/deadlines and oracle; inject lost responses, duplicate delivery and outages. Prove cancellation and reconciliation with real persistent state. |
| Before retrieval/model qualification — product/evaluation/data owners | Versioned representative corpus and incident/code-repair datasets, frozen grading/quality/latency/cost limits | Cover source-child ACLs, revocation, multilingual/ambiguous cases, false completion, denied tool use, eligible exact-vs-ANN results and measured uncached baseline. Calibrate model grading against human judgments. |
| Before target installation/load trials — platform/data/operations owners | Completed typed target profile, qualified pin set and responsibility roster | Actual CNI/runtime isolation, storage/failure domains, independent key/backup/denial custody, identity bindings, capacity and numeric SLO/RPO/RTO. Keep private values only in intended protected inputs. |
| Before release — all capability owners and release operator | Exact release evidence index, first-install/upgrade/restore trials and operations handoff | All applicable acceptance and support gates pass; trace each evidence artifact to candidate/configuration/test/owner, and requalify evidence affected by changed dependencies. |

These outputs instantiate requirements already present in the design. Logical owner roles are defined; the delivery organization must assign actual accountable people before work starts. Do not invent budget, retention, availability or quality values from synthetic examples. Product/evaluation owners approve measurable targets before the corresponding experiment.

The SDK runtime removes the App Server dependency. The primary runtime risk is now correct SDK integration, trusted context/final-request validation and execution containment. Q-AGENT-RUNTIME requires exact provider/client qualification and SDK integration and upgrade evidence; passing static fixtures is not production proof.

### Whole-system implementation handoff

Use this handoff with the ordered [implementation catalog](../implementation.json).
It prepares implementation; it does not authorize deployment, publication or new
access. The selected stack and component boundaries remain fixed. Application
code is absent here; Python validators model contract observations only.

| Package | First implementation surface in the planned public repository | Owning behavior and independent proof |
| --- | --- | --- |
| W-01 | `api/`, `policy/`, `deployment_config/`, domain migrations, frontend foundations, build/CI and harness | Identity, strict agent/model/native contracts, model grants, information boundaries, domain isolation, compiler, scoped foundation deployment and typed frontend client/session foundations. |
| W-02 | `slack/`, `workflow/`, `activities/`, `effects/`, API/data adapters, integrations and telemetry | Case-free Run admission, optional support linkage, immutable selection/budgets, ordered commands, input receipts/streams, service effects, restart/cancellation and queried telemetry. Actual task execution follows in W-04. |
| W-03 | `knowledge/`, ingestion/graph modules and knowledge migrations | Source/child authorization, bounded two-hop graph templates, lineage, publication/deletion races and uncached retrieval, including native artifact entitlements. |
| W-04 | `agent_runtime/`, `diagnostics/`, gateway/native adapters, capability API and `skills/` | Qualified SDK/provider and C-33 containment, general/support execution, distributed children, input application/context/history/recovery, inventory/quarantine APIs, native checkout and restricted isolated builds. Full UI and remote task writes follow in W-06. |
| W-05 | `memory/`, memory migrations, read/submission adapters and diagnostic source adapters | Separate memory ownership, current rights, independent verification, temporal correction/deletion and diagnostic source scope/completeness. |
| W-06 | `frontend/`, API/policy/effect adapters, configuration/native publishers | Complete agent/model/extension lifecycle and UI, exact approvals, controlled experiments/code changes, independent repository review/integration, final-source build/publication and uncertain-effect reconciliation. |
| W-07 | Existing Knowledge/Memory cache adapters and Redis release | Same-candidate bypass comparison, baseline safety, native credential/output exclusions and enabled-class benefit; all classes may remain bypassed. |
| W-08 | `deployment/`, `deploy/`, recovery/evaluation suites and operator docs | Complete signed candidate and nonproduction proof at 8A; full applicable platform/support/UI/provider/recovery/capacity gates, bounded production launch and operational handoff at 8B. |

Module names above are relative to the [selected repository layout](packaging-configuration-and-deployment.md#proposed-public-repository-and-release-artifacts).
They describe responsibilities, not a requirement for a service per module.
Security, failure handling and instrumentation ship with each slice. The first
implementation/test owner is the package in `conformance_obligations`; later
packages inherit incomplete scenario obligations even after scoped exits pass.

W-01 identity exits cover implemented API/database/authentication boundaries,
including browser-driven provider callbacks. They do not require the later full
React application, case streams, task effects or restored installation. W-04
implements inventory/quarantine API behavior; W-06 closes ADM-01/ADM-20's actual
UI clauses together with the other administrator journeys. These are explicit
deferred proof clauses, not acceptance waivers: retain each complete scenario as
not-run until its full evidence exists, and inherit every applicable obligation
into W-08. A scoped package result cannot change the complete scenario's status.

Before each slice, bind the accountable owner, exact contract/release revision,
input documents, selected component subset, predecessor evidence and declared
nonproduction trial. Record the trigger, authoritative transaction/state change,
response or receipt, error/retry/cancel path and independent postcondition oracle.
Derive tests from those boundaries, including the failure path; do not treat a
fixture that asserts a result as proof the product produced it. Record actual
commands and evidence paths in the application repository's delivery record.

Foundation work can start after the existing owner/profile inputs are supplied.
Before dependent work, close decision-changing SDK/provider/containment feasibility
questions at Q-AGENT-RUNTIME, freeze data/quality/cost thresholds before evaluation,
and qualify target storage, identities, retention and capacity before activation.
Missing people, credentials, exact release pins or measured targets are explicit
implementation inputs; this review does not invent them or mark gates passed.

The preferred option is the existing vertical-slice plan with corrected contracts.
A prose-only cleanup would leave schema and validator contradictions; adding another
framework or full foundation platform would expand scope without resolving them.
Keep conditional/deferred capabilities disabled until their named promotion gates.
Rollback uses the existing qualified release/upgrade edge, fences incompatible
writers, preserves unresolved effects and never silently translates old contracts.

### Improvement priorities

Prioritize executable contracts and the first integration slice over additional architecture. Use real transaction races for X-30–X-33, exact runtime conformance for X-34/X-35, and real lifecycle/candidate isolation for X-36–X-38. Build the evidence index and CI traceability with the application repository; this workspace contains no application CI to validate.

For performance, measure the uncached retrieval/SQL graph path, connection budgets, backpressure, model cost and critical cancellation reserve first. Enable each Redis cache class only after its existing comparative gates pass. Keep reranking, extra frameworks, graph engines and the optional self-hosted telemetry profile at their existing dispositions. No additional service or framework is justified by this readiness review.

## Public-web qualification

PW-01–PW-04 and PW-15–PW-16 are baseline authority/optionality/privacy/operational obligations, using declared gateway fixtures and disabled-route denial when Tavily is disabled. Positive provider assertions require live evidence only for selected capabilities. PW-05–PW-09 apply to enabled direct Tavily capabilities; PW-10–PW-14 apply to enabled Research. Q-PUBLIC-WEB and Q-PUBLIC-WEB-RESEARCH require exact deployment/client/schema/credential/data-handling and workload evidence, not tools/list success alone. Partial direct profiles document exclusions per selected tool; excluded scenarios stay not-run, never passed. Unknown applicability rejects release.

W-01 adds contracts/admission, W-02 gateway/credentials/accounting, W-04 delivers Search/Extract then Map/Crawl, W-06 adds Research effects/recovery, and W-08 closes all applicable runtime obligations. Fixture sites, synthetic prices and failure injection are declared setup; independently observe the product's dispatch, grants, spend, source verification and cancellation fences. No unsupported hard service-internal control may be waived by a prompt. [Public research](public-web-research.md) owns rollout and rollback behavior.

## Separate memory qualification

M-19–M-25 and Q-MEMORY cover domain database/credential/migration isolation, durable admission and idempotency, complete model input lineage and independent causal assessment, read/submission MCP authority, exact references/domain cuts and shared context budgets, denial/late-worker/restore behavior, and independent model/embedding accounting. W-01 first owns M-19; W-05 first owns M-20–M-25. W-08 inherits every unfinished applicable obligation. Delivery remains not-started and all new runtime scenarios remain not-run.

Qualify document/query embedding compatibility and the proposed 4,096-to-1,024 prefix truncation plus L2 renormalization against full-dimensional exact retrieval on the same authorized corpus. Then separately qualify HNSW against the accepted exact profile under selective ACL filters. No vendor model name or synthetic vector proves quality, speed, cost or recall. Evaluate combined knowledge/memory p95/p99 under the one three-second deadline and shared token cap, including owner authorization calls and unavailable-memory behavior.

Recovery trials cover shared physical PITR without independent-domain recovery claims, mismatched logical snapshots, missing denial journal tails, revoked foreign dependencies, consumer invalidation and late-worker fencing. Read-only static validators check declared contracts; runtime concurrency, effective revocation ordering, SQL isolation and provider behavior require independent deployed trials.

## Task continuity qualification — edition 1.12

[Within-task context management](agent-execution-and-skills.md#within-task-context-management) defines the selected implementation; [the research register](../research/agent-context-management-2026-10-25.md) records supporting sources and their limits. CTX-01–CTX-09 are W-04 obligations; CTX-10–CTX-11 are W-05 obligations. Existing identifiers and W-08's all-applicable release closure remain intact. Every new runtime specification is **not-run** and package delivery remains **not-started**.

W-04 qualifies native Responses, qualifies the selected Agents SDK Model wrapper and interruptions, then delivers read-only investigation with trusted full-input preparation, typed continuity, bounded artifacts and mandatory lifecycle stages. CTX-06 applies to baseline. W-06 adds code repair only after local containment passes. Hard-gate failures stop adoption without fallback.

Freeze paired baseline/candidate tasks and configurations before each trial. Include a decisive fact buried inside large output, repeated compaction with unresolved contradictions, prior failed investigations, ambiguous effects, uncited revoked inputs, missing child constraints, unsupported child success, optional memory versus required-state outages, and injection in source text, previews and proposed notes. Require zero unauthorized disclosures, accepted authority mutations and silent mandatory omissions. Record task acceptance, critical-fact recall, repeated work, admitted tokens, latency and cost per accepted case. No efficiency claim is accepted without passing quality gates and the targeted measured benefit.

W-05 adds actual owner-record trials for complete uncited lineage, late corrections across valid-time/knowledge-time cuts, and planned-action versus independently observed outcome. Rollback disables the optimization and starts a fresh authorized context under a compatible release; it cannot restore revoked evidence, stale approvals or earlier denial epochs. Repository graph maps remain deferred until scoped search has a demonstrated code-investigation gap.

## Human access delivery evidence

HUMAN-ACCESS and IDENTITY-FEDERATION are foundation contracts. W-01 owns bootstrap/JIT/tenant RBAC/OIDC/federation/freshness; W-02 owns cross-replica revocation and Slack mapping; W-04 owns task/effect pauses and explicit resume; W-06 owns the tenant administration facade and real browser journeys; W-08 owns denial-aware restore and provider/production qualification. implementation.json assigns each IAM acceptance exactly once; later release closure inherits all applicable obligations. Static predicates and the offline administrator preview cannot pass IAM-01–IAM-20 or Q-HUMAN-ACCESS. Pilot one organization, then a second isolation tenant; retain exact registration/credential/policy/library pins, independent postconditions, stop criteria and qualified rollback evidence. [Human access](human-access-and-federation.md).

## Task permission delivery

TP-01–TP-16 and Q-TASK-ACCESS qualify the [task access contract](task-permissions-and-sandboxing.md).
W-01 owns immutable policy/binding foundations; W-04 owns scoped reads, proposal
bootstrap, approval reuse and sandbox qualification; W-06 owns exact writes, IAM
provisioning, independent cleanup and unknown-effect recovery; W-08 owns final
shared-storage and end-to-end evidence. All remain not-run. Synthetic oracles
check declared traces only and cannot certify IAM, revocation, concurrency or
host containment. The first product slices are read-only review, one bounded
production action, then active diagnostics/runbooks.

## Owned-runtime qualification additions

AR-01–AR-10 in [the acceptance catalog](../acceptance.json) specify complete request binding, event assembly, lineage, coherent context, finite loops, local containment, workload bursts, SDK integration and upgrade regressions and exact provider qualification. W-04 owns the read-only/protocol slice; W-06 owns AR-07 local execution; W-08 requires every applicable complete scenario. All remain not-run.

## Project and federation delivery increment — edition 1.24

[Project boundaries](tenancy-and-projects.md) and [federation](human-access-and-federation.md) are baseline contract obligations. W-01 implements scopes/RLS/provider profiles; W-02 supplies durable project provisioning and intake; W-03 isolates retrieval; W-04 qualifies ready namespace execution and governed observations; W-05 isolates memory; W-06 completes administration and effects; W-07 repeats cache isolation; W-08 proves complete restore/isolation and production support. Each acceptance ID has one delivery owner and may be exercised again by later completion checks. Q-PROJECT-ISOLATION and extended Q-HUMAN-ACCESS join existing release gates. All new acceptance tests remain not-run and all packages not-started.

## Workload identity delivery — edition 1.25

D-132 and [Nebius workload identity](nebius-workload-identity.md) add WI-01–WI-10 with exact profile applicability: generic WI-01/WI-05
remain baseline, and provider-positive trials apply only to enabled Nebius adapters.
These cases and Q-WORKLOAD-IDENTITY extend the existing delivery sequence. W-01 owns compiler and
bootstrap closure; W-04 owns containment; W-06 owns the authorized live read and
renewal slice; W-08 owns enabled issuer/VM/publisher variants, key rotation,
revocation/recovery and preview production-support evidence. Applicable negative
checks remain baseline obligations when an optional variant is disabled. Disabled
variants receive explicit refusal/applicability evidence, never a claimed live
pass. No package is complete and no gate has run because static checks pass.

## Distributed Run and extension alignment

DW-01–DW-06 and EX-01–EX-05 add distributed, repository, isolation, inheritance/update and accessible UI gates. Deliver foundations, a cross-node/recovery slice, repository integration, hosted extensions, then 100/1000/10000 fleet trials. Synthetic orchestration results do not qualify live provider capacity or troubleshooting quality.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Edition 1.29 IAM delivery

W-01/W-02 establish scoped identity/schema/RLS/admission; W-06 owns first implementation of IAM-21–IAM-26 and the project model vertical slice; W-08 retains full recovery/release proof. New documentation and synthetic oracles do not advance any delivery or live qualification status. See [IAM](identity-and-access-management.md#alternatives-and-qualification).

## AEP platform delivery — edition 1.30

The [platform contract](platform-and-agents.md) owns the platform/subsystem boundary,
agent revisions, provider grants, model pinning and dedicated trusted runtime Pods.
W-01/W-02/W-04/W-06 implement their existing lifecycle owners; W-08 qualifies
AEP-01–AEP-12 and Q-AEP-PLATFORM against the actual application. The executable
`platform_validation.py` predicates and local UI fixtures establish static/synthetic
consistency only. General Runs must pass with no support configuration. Shared
model custody never creates shared project content or target authority.

## Final implementation entry — edition 1.33

The [final research review](../reviews/final-design-review-2026-11-08.md),
[whole-package alignment](../reviews/whole-package-alignment-2026-11-08.md) and
[readiness register](../design-readiness.json) close the design review for the
selected architecture. Implement from the existing W-01–W-08 packages; do not
create a second plan or treat historical edition notes as alternate behavior.
The register covers every behavior contract and assigns concrete qualification
inputs to existing owners. It does not mark an unbuilt feature qualified.

Before each slice, freeze its contract/schema/profile digests, exact dependency
versions, applicable acceptance IDs, finite budgets and expected user-visible
behavior. Record the package-specific inputs required before its stated boundary.
W-01 compiles explicit resource, agent-budget and distributed policies; W-02
resolves their unique references, pins their digests and enforces durable graph
and queue accounting. Existing AEP/DW/RM obligations include concurrent admission,
policy changes, projection integrity and local observation loss independently of
remote export. W-04 consumes these admitted records; no UI default supplies a
missing operational policy.
Code and deterministic tests may start from the selected design while measured
platform/provider inputs are gathered; activation cannot cross a missing gate.
A failed prerequisite produces the named unavailable/queued/quarantined outcome,
not a silent fallback or a relaxed invariant.

Build a small end-to-end path first: actual sign-in and project selection → durable
Run admission → separately admitted runtime → one authorized model/tool step →
checkpoint → independent result verification → observable terminal outcome.
Extend through the existing package order, keeping W-01's smaller intake slice
honest about missing later services. Prove restart/cancel/duplicate/unknown-outcome
behavior before adding more fan-out. Preserve standalone Runs independently of
support-case connectors. The vertical slice is an integration path through the
existing owners, not an additional workflow engine or package.

W-08 closes every applicable acceptance obligation, including earlier packages;
static schemas or synthetic observations cannot substitute. Qualification freezes
setup, the product workflow, independent verifier and failure injection. An
out-of-workflow mutation that pre-satisfies a product step marks that trial
intervened; retain it and rerun from a proven checkpoint with old writers quiescent.
Evidence binds the exact release/configuration/model/data profile, environment,
workload, commands, observed outcomes and limitations. Unknown applicability fails
closed. Do not copy synthetic fixture success into release evidence.

Release approval needs the implemented contracts, actual owner verification,
security and dependency review, usable recovery/runbooks, complete applicable
acceptance evidence and an explicit supported load envelope. Model quality,
resource safety, provider conformance and operational recovery are distinct gates.
A document review can authorize implementation work; it cannot certify those
runtime results in advance.

## Native delivery implementation entry — edition 1.34

[Git, builds and publication](git-repositories-and-artifact-registries.md) extend the
existing packages: W-01 owns typed foundations; W-04 owns connections, isolated
repository/skill/build execution; W-06 owns verified publication and UI; W-08 owns
restart/provider matrix qualification. GRA-01–GRA-16 and Q-GIT-CONNECTIONS,
Q-AEP-BUILDS, Q-ARTIFACT-PUBLICATION remain not-run. I-12–I-14 freeze exact provider,
builder and server conflict-control evidence. Static predicates and previews qualify
only their synthetic models. A failed exact-profile qualification blocks activation of that profile; a required contract change must be resolved before dependent implementation,
not permission to weaken isolation or select an external execution backend.

## Web UI implementation entry — edition 1.35

The [Web UI handoff](web-ui.md#plan-handoff) preserves W-01–W-08 ordering.
W-01 freezes frontend/toolchain/schema/client identity; W-02/W-04 supply the
Run/data/stream/input prerequisites; W-06 owns UI-01–UI-12 and Q-WEB-UI; W-08
retains the complete release gate. I-15 freezes the reference browser/device,
network, representative data, concurrent browser envelope and numeric performance
targets before qualification. Manual assistive-technology checks complement
Playwright/axe. Synthetic previews, official docs and schema checks cannot pass
runtime acceptance. Delivery remains not-started, qualification not-run.

## Whole-design phase alignment — edition 1.35

Use the [main phase sequence](../system-design.md#implementation-priority-phases)
and [implementation catalog](../implementation.json) together. The sequence now
summarizes all selected product areas, including general agents, distributed Runs,
native Git/build/publication and Web UI. The eight package IDs, dependency chain,
external Phase 0, installer I-00–I-10 stages and W-08 8A/8B boundaries are unchanged.
This is a delivery-plan alignment within edition 1.35, not a new wire contract.

### Platform first-owner and inherited evidence

The catalog's `conformance_obligations` identifies the first implementation/test
owner, not the phase that necessarily passes the complete scenario. Earlier AEP
work must have explicit scoped exits; it cannot all be postponed to W-08.

| First package | AEP obligations first owned | Scoped exit and later inheritance |
| --- | --- | --- |
| W-01 | AEP-04, AEP-10 | Grant/agent/profile/compiler foundations; W-02/W-04 exercise admitted selections and dispatch, W-06 closes full lifecycle. |
| W-02 | AEP-02, AEP-03, AEP-05 | Support linkage, case-free admission, model precedence, immutable snapshots and budget custody; W-04 proves execution, W-06 closes controlled effects and lifecycle. |
| W-04 | AEP-01, AEP-06, AEP-07, AEP-08, AEP-09 | General and diagnostic execution, dedicated Pods, reconstruction, mandatory extensions and exact model conformance; full author/admin/effectful clauses follow in W-06. |
| W-06 | AEP-11 | Complete platform/support browser journeys plus inherited activation, credential and verified support-closure clauses. |
| W-08 | AEP-12 | Current dedicated-runtime/workspace capacity and the complete inherited AEP-01–AEP-12 release proof. |

The corresponding `W-01-C-AEP`, `W-02-C-AEP`, `W-04-C-AEP`, `W-06-C-AEP` and
`W-08-C-AEP` checks name the exact evidence boundary. General execution has no
Case/Jira/Slack/support-bundle dependency. The development harness may supply
declared prerequisite agent/configuration records before their full product
activation journey exists; it cannot count that setup as activation evidence.

### Cross-topic prerequisites and closure

- **UI:** W-01-C1/I-01 includes pinned frontend/client/event/session/query
  foundations. W-02-C1 proves durable input receipt and Run stream/projection
  storage; W-04-C2 observes actual input application and runtime output. W-06-C-UI
  closes UI-01–UI-12/Q-WEB-UI under I-11/I-15 with independent browser/API oracles.
  An accepted input, fixture stream or static preview is not executed behavior.
- **Distributed execution:** W-02-C10 proves ownership/admission/fencing
  transactions and finite graph/queue accounting. W-04-C2 closes actual task
  execution and stale-result clauses; W-06-C1 closes task-effect reconciliation.
  W-08 retains full recovery, scale and representative workload qualification.
- **Native delivery:** W-04-C-GRA freezes I-12/I-13 and qualifies connection,
  checkout, skill and restricted build prerequisites after I-03 containment.
  GRA-04/GRA-05 remote-write and publishing-skill clauses remain explicit W-06
  inheritance. W-06-C-GRA freezes I-14 and proves permitted repository writes,
  exact final builds, conflict-protected publication and unknown-outcome recovery.
  W-08-C-GRA closes the enabled provider/skill matrix and recovery.
- **Knowledge, memory and caches:** W-03 owns source entitlement, bounded graph
  and uncached evaluation; W-05 owns independent memory/diagnostic-source proof;
  W-07 compares safe cache classes on the same candidate. Native source/build
  content obeys the same lineage, revocation and protected-custody rules.
- **Identity, resources and operations:** authorization, federation, workload
  identity, finite budgets, telemetry, denial/fencing and installer handlers ship
  with their owning slice. Full deployment, restoration, operational telemetry,
  target capacity and support requirements remain W-08 closure obligations.

The [readiness register](../design-readiness.json) covers every behavior contract
and the inputs to freeze before each boundary. Its topic-level qualification owner
does not replace earlier prerequisites or the catalog's first acceptance owner.
No support, builder or provider gate is waived by moving a check earlier. All
485 runtime scenarios remain `not-run`; all eight packages remain `not-started`.
The [phase review evidence](../design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/source/Agent-Execution-Platform-Design-Validation.md#implementation-phase-alignment--edition-135)
records static verification separately from future implementation proof.

## Cloud workspace delivery amendment — edition 1.37

The [workspace design and plan](../reviews/cloud-workspaces-design-2026-11-20.md)
adds REQ-CW-01–REQ-CW-12 and CW-01–CW-16 to the existing phases. The catalog now
contains **501** runtime scenarios, all not-run; the eight packages remain
not-started. Earlier dated counts describe their editions.

W-01/W-02 must materialize the selected new strict schemas/OpenAPI/permission
and Run/TaskLaunch bindings before dependent code. Current edition 1.36 wires
cannot carry these additions. W-03 grounds document inputs, W-04 supplies sustained
isolated execution, W-05 preserves governed memory, W-06 completes UI/email and
lifecycle, W-07 checks caches, and W-08 closes all inherited proof. I-16–I-19 and
Q-CLOUD-WORKSPACE retain their unqualified/not-run status. Disabling unfinished
workspaces or sending during rollout cannot waive these baseline requirements
for the completed release. Existing support, native-build and production gates
remain required.

## Agent creation and workspace tool delivery — edition 1.38

The [design/research handoff](../reviews/workspace-tools-and-boundaries-2026-11-20.md)
adds REQ-WT-01–REQ-WT-10 and WT-01–WT-18. The catalog contains 519 runtime
specifications, all not-run. W-01/W-02 materialize workspace selection/attachment,
agent authoring/reference/model-setting and immutable execution binding contracts;
W-04 qualifies actual model settings, tool execution and isolation; W-06 completes
agent-first creation/start/test and contextual Add/Assign UI; W-08 closes the full
matrix. I-20/Q-WORKSPACE-TOOLS remain unqualified/not-run. Existing I-03/I-16/I-17,
provider, support and release obligations are not waived. No new API/schema or
runtime completeness is inferred from this semantic amendment.

## Prompt-caching delivery — edition 1.39

[The caching contract](prompt-prefix-caching.md) and
[implementation handoff](../reviews/prompt-caching-2026-11-21.md) materialize common
configuration/capability/choice/snapshot/usage shapes and synthetic checks. W-01
owns types, W-02 policy publication, W-04 compilation/pinning/accounting, W-06 the
browser controls and W-08 measured release promotion. PC-01–PC-12,
Q-PROMPT-CACHE and I-21 remain not-run/not-qualified until exact evidence exists.
Native Claude/Gemini extensions remain unavailable until their complete native
wire release passes conformance; no caching option alone enables a protocol.
The separate workspace/reasoning materialization obligations remain unchanged.

## Built-in specialist delivery — edition 1.40

[Selected behavior](builtin-specialist-agents.md), [research](../research/builtin-specialist-agents-2026-11-21.md)
and [delivery review](../reviews/builtin-specialist-agents-2026-11-21.md) add optional
Decision Advisor, Troubleshooter and Judge, provider-first recommendations and
user-selected independent models for all agents and helper/duty roles.

W-01/W-02 materialize the pending template/helper/workspace prerequisites and
replace the single-selection Run wire with one admitted binding collection. W-03
proves context lineage; W-04 qualifies exact model requests, lifecycle and specialist
behavior; W-05/W-07 preserve memory/cache authorization; W-06 delivers accessible
direct/helper journeys; W-08 closes quality and operating evidence. Preserve
per-binding resume immutability and current denials rather than cross-agent equality.

SA-01–SA-12 and Q-SPECIALIST-AGENTS are not-run, I-22/I-23 not-qualified, and
W-01–W-08 not-started. New acceptance entries are obligations, not executed tests.
Existing 1.36 wires plus 1.39 caching do not implement 1.37/1.38/1.40 extensions.
Exact schema/API/catalog/fixture materialization precedes feature activation;
static validation cannot establish model fitness, independent judgment or repair.

## Agent authoring delivery — edition 1.41

The [authoring contract](workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
and [alignment record](../reviews/agent-authoring-alignment-2026-11-23.md) materialize
common profiles, Safeguards, tool component selection, independently pinned models
and minimum private-workspace start dependencies. ACR-01–ACR-12 have one first
owner in implementation.json; W-01/W-02 implement state/contracts and transactions,
W-04 implements enforcement/provider paths, and W-06 implements production UI.
W-08 retains all applicable release obligations. Every package remains not-started;
Q-AGENT-AUTHORING and inherited gates remain not-run. Exact native/scorer adapters,
sharing/export/automation/email and live security/scale recovery are not closed by
static materialization or synthetic preview checks.
