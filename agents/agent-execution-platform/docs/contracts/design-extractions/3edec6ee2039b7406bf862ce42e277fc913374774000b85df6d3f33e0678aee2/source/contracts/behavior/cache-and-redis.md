# Cache and Redis

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../../Agent-Execution-Platform-Design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Correcting the proposed Redis responsibilities](#correcting-the-proposed-redis-responsibilities)
- [Performance contract and read path](#performance-contract-and-read-path)
- [Key, revision and value contract](#key-revision-and-value-contract)
- [Cache classes and admission](#cache-classes-and-admission)
- [Invalidation and races](#invalidation-and-races)
- [Deadlines, stampedes and fallback](#deadlines-stampedes-and-fallback)
- [Rate limiting and sessions](#rate-limiting-and-sessions)
- [How performance benefit is established](#how-performance-benefit-is-established)
- [Decision comparison](#decision-comparison)
- [Placement](#placement)
- [Kubernetes and client contract](#kubernetes-and-client-contract)
- [Persistence and memory](#persistence-and-memory)
- [Starting operating parameters](#starting-operating-parameters)
- [Security and operations](#security-and-operations)
- [When to move to Cluster](#when-to-move-to-cluster)
- [Open-source dependency policy](#open-source-dependency-policy)

## Correcting the proposed Redis responsibilities

| Proposed use | Selected design | Reason |
| --- | --- | --- |
| Database/API response cache | **Redis** for selected authorized reads | Avoid repeat expensive queries and assembly. |
| Current temporary agent status | **PostgreSQL projection**, optionally cached | Status needed for recovery and audit must survive eviction. |
| Agent task queue / Streams | **Temporal Task Queues** | One owner for durable dispatch, retries and cancellation. |
| Durable workflow checkpoints | **Temporal service persistence** | Application SQL stores links/projections, not a substitute engine checkpoint. |
| Agent coordination | **Temporal**, plus fenced controller ownership | No Redis coordinator, peer-chat bus or leader lock. |
| Session continuity | **PostgreSQL and governed context/workspace artifacts** | Cache loss must not destroy an investigation. |
| Web authentication session/revocation | **Identity system and PostgreSQL-backed application state** where needed | No sole Redis session/security authority in the baseline. |
| Cosmetic presence / typing / live heartbeat | **Redis**, if useful | Explicitly disposable and never proof of execution or ownership. |
| Temporary locks | **Only cache-fill suppression** in Redis | Duplicate cache work is tolerable; duplicate real-world effects are not. |
| Rate limiting | **Redis for approximate load smoothing only** | Strict spend, access and action limits use authoritative enforcement. |
| Lightweight notification | **Redis Pub/Sub refresh hints** | Lost hints are repaired through durable reads. |
| Slack messages, approval requests, completion notices | **PostgreSQL intent + Temporal delivery** | Must survive Redis loss and subscriber disconnects. |

Redis is not a transparent cache in front of all PostgreSQL connections. Explicit application modules choose cacheable read contracts and their freshness bounds.

## Performance contract and read path

**Redis is enabled to remove repeated expensive work, not merely to add a fast GET.** The intended gains are lower knowledge/memory retrieval latency, fewer embedding calls and expensive PostgreSQL searches, and faster browser refresh. Redis does not accelerate model reasoning, an external diagnostic command, or a durable Temporal transition by itself. Each cache class must pass [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance) before serving production traffic; a class that does not improve its declared workload stays bypassed.

Expose one typed application cache adapter with `lookup_many`, `enqueue_fill`, targeted invalidation, bounded local single-flight and outcome metrics. It accepts trusted scope/revision metadata, a deadline and a registered cache-class policy. It returns `usable_hit`, `miss`, `ineligible`, `bypassed` or `unavailable`, never an authorization decision. Reject unknown schemas and oversize/invalid values as misses. Use validated JSON or an explicitly versioned non-executable vector encoding; never arbitrary object deserialization.

Each domain has its own read path and metadata snapshot. Knowledge uses knowledge_db; Memory uses memory_db. Combined context carries independent domain manifests, never a cross-database atomic snapshot. The read path is:

See the [system diagram](../../Agent-Execution-Platform-Design.md#diagram-9).

1. **Resolve metadata once per request.** A bounded primary-database transaction resolves the acting principal/service, tenant, purpose, audience, allowed-source digest, current authorization/identity/policy epochs, recovery generation, active retrieval generations, committed domain-and-tenant publication epoch and temporal mode/cut. Batch these indexed metadata reads; do not run vector search, graph traversal, fetch every source body, or discover every possible result's revision just to build a cache key. The transaction ends before Redis/network work. This is an optimization within [Authorization and derivative lineage](knowledge-retrieval-and-memory.md#authorization-and-derivative-lineage), not cached permission.
2. **Try the pre-rerank candidate bundle.** On a valid hit, reuse ordered IDs, immutable revision references, branch ranks, graph evidence references and coverage. It skips query embedding, exact/lexical/vector candidate generation, fusion and any graph expansion already represented in that bundle. An exact request that requires a live source check remains on its live path. A bundle cannot claim work it did not perform.
3. **On miss, execute the same authorized retrieval plan.** Reuse an eligible exact query embedding if available. A separately eligible graph-neighborhood hit skips only its named traversal. All uncached branches retain the SQL predicates and budgets in [Hybrid retrieval and bounded context](knowledge-retrieval-and-memory.md#hybrid-retrieval-and-bounded-context). The candidate cache is outside Temporal Workflow replay; only application read handlers/Activities use it.
4. **Always reauthorize and materialize.** Batch candidate IDs, source heads, transitive lineage, tombstones, scope epochs and generation checks on the owning primary in a fresh short local transaction, followed by current cross-domain dependency checks through owner APIs before text reaches a model or caller. No database replica or Redis value supplies this authority. If relevant generations changed, discard the bundle and permit one bounded fresh retrieval within the original deadline. Dropped/denied candidates require the same bounded refill or explicit partial/abstaining response as an uncached request. Never call a filtered, stale or incomplete hit complete.
5. **Return independently of cache fill.** The successful authoritative result may enter a bounded process-owned fill queue; enqueue/serialization is budgeted and queue-full means drop. The response never waits for Redis SET, replication, persistence, or a fill retry. Fill workers recheck publication metadata where needed, retain the captured generation and original validity deadline, and drop obsolete work. Process death may lose the queue. It is not a second durable scheduler.

Caching a candidate bundle does **not** skip final authorization, required live checks, content loading, context-budget enforcement or generation by the agent. Trace these costs separately; a high Redis hit rate with unchanged user latency is not a successful outcome.

## Key, revision and value contract

Use one canonical new schema namespace for the baseline; there is no fallback reader for an older cache schema:

```text
aep:<deployment>:v4:<domain>:<recovery-generation>:<tenant>:<application-project>:<class>:<scope-digest>:<input-digest>:<revision-digest>
```

The recovery generation changes during the fenced restore process in [Backups and disaster recovery](operations-ha-and-recovery.md#backups-and-disaster-recovery), before serving resumes, so restored PostgreSQL counters cannot accidentally match a surviving newer Redis cache. Schema and key-format versions advance together. Old namespaces expire and are asynchronously purged where required.

Use canonical typed encoding before hashing, with stable field order and explicit absent values. Derive opaque digests using a deployment-managed keyed hash when inputs could be guessed; keep the key in the approved Kubernetes Secret binding by default and include its version in the encoding. Do not log raw keys, queries, embeddings or payloads. Opaque IDs/digests remain protected metadata and are not access control.

| Class | Required cache identity beyond deployment/domain/tenant/application-project/schema |
| --- | --- |
| Candidate bundle | Principal/service scope and effective source/audience entitlement digest; purpose/case restrictions; normalized exact query and filters; top-k/budgets; route, lexical/chunker/fusion/ranking policy; active embedding and graph/identity generations; committed domain-and-tenant publication epoch; temporal mode, known cut and eligibility interval. |
| Graph neighborhood | The same authorization/publication/time context plus ordered seed IDs/revisions, named template/version, predicates, direction and traversal budgets. Never a globally shared unfiltered neighborhood. |
| Exact query embedding | Exact normalized model-input digest, tenant/project and principal/service security domain, immutable embedding model revision, preprocessing version, dimension, normalization and embedding space. Corpus publication epoch is intentionally absent: this is a function of the permitted query input, not corpus results. Mutable model aliases without a pinned revision are ineligible. |
| Case display / source excerpt / metrics | Effective scope, exact object/query identity, required projection/source revision, policy and source-observation/freshness contract. Live action, approval and cancellation preconditions bypass these classes. |

Principal identity is part of protected cache scope initially. Cross-principal reuse requires a later proof of equivalent complete entitlements, purpose and audience; a shared role name is insufficient. Public metadata has an explicitly public scope. Never collapse distinct tenant, project, case or source security contexts to increase hits.

Candidate bundles use the existing conservative **domain-and-tenant publication epoch** from [Transactional ingestion and index publication](knowledge-retrieval-and-memory.md#transactional-ingestion-and-index-publication). This invalidates all affected query namespaces on newly eligible revisions in that domain, even if old result IDs are unchanged. Measure epoch churn and usable reuse. Do not omit the epoch, batch away its visibility, or extend TTLs to improve a benchmark. Scoped corpus epochs are deferred until every writer and cross-corpus query has a complete change-impact proof; exact query embeddings can still help when corpus churn defeats candidate caching.

For `current` temporal queries, a hit must also be valid for the requested time. Its deadline cannot pass the next relevant eligibility transition, including future-starting assertions not in the cached result. If the service cannot cheaply prove that interval, bypass candidate/neighborhood reuse for that query; a time bucket or the minimum expiry of returned rows alone is insufficient. Historical known cuts do not waive **current** authorization. All partial/truncated results retain their original limitations; partial bundles are not admitted by default.

Illustrative candidate envelope; the schema additionally requires all key dimensions above:

See the canonical [schema and fixtures](../README.md#schemas-and-fixtures).

The envelope is a disposable optimization of a registered plan, not a signed grant or durable evidence record. Parse size/type/tenant/schema before use; require key/envelope agreement, known policy/model generations and validated timestamps. Preserve exact references and authorized coverage without caching full source bodies in this bundle.

## Cache classes and admission

These are **qualification candidates**, not automatically enabled production features. TTLs are maximum ages, not sliding expirations. Choose 80–100% jitter below each maximum; cap further at policy retention, source freshness and temporal validity boundaries. Compute Redis expiry from remaining absolute validity, not a fresh TTL after a delayed fill. Reads, retries, copy/migration and failover never renew age. Account conservatively for qualified clock skew; uncertain clock/age means miss.

| Class | Maximum age | Work avoided / admission rule |
| --- | --- | --- |
| Pre-rerank hybrid/graph candidate bundle | 60 seconds | Expensive candidate collection/fusion and represented expansion; exact repeated query/scope only; complete eligible bundle and proven temporal interval. |
| Named bounded graph neighborhood | 60 seconds | Repeated traversal for identical seeds/template; IDs/revisions/evidence paths only; full authorization remains. |
| Exact query embedding | 15 minutes | Repeated permitted embedding-provider call; protected vector only, no query text; no credentials or high-sensitivity queries by default. |
| Case display/status projection | 10 seconds | Repeated display assembly; only enable if cheaper than its indexed PostgreSQL read after authorization. Commands, approval rendering and SSE durable catch-up bypass it. |
| Approved immutable source excerpt | 5 minutes | Repeated object fetch/decompression; conditional, off initially; current reauthorization and retention/purge proof required. |
| Public/generic model metadata | 5 minutes | Repeat static metadata lookup; no endpoints, credentials, grants or mutable capability claims. |
| Live metric summary | 5 seconds | Duplicate observational query only; source age and completeness preserved; never an action verifier. |
| Completed fixed-window metric summary | 60 seconds | Identical interval/query result; late-arrival/completeness policy must permit it. |
| Cosmetic presence | 15 seconds | Disposable UI hint; absence means unknown, never task death or cancellation. |
| Safe negative lookup | 3 seconds | Only a qualified complete no-match tied to current scope/publication/time; never cache timeout, denial, partial search or unaccepted work as absence. |

Prefer candidate IDs, immutable references and exact computation outputs over protected bodies. Embeddings can reveal sensitive input and inherit its classification, deletion scope and retention; they are not anonymous. Source-derived inputs retain full lineage. Deletion/revocation invalidates eligibility immediately, schedules bounded targeted purge, and covers AOF/PVC retention ([Deletion, object lifecycle and restore barriers](knowledge-retrieval-and-memory.md#deletion-object-lifecycle-and-restore-barriers)/[Persistence and memory](cache-and-redis.md#persistence-and-memory)). Do not promise physical erasure from disk simply because a key expired.

Initial admission profile: candidate/neighborhood value ≤64 KiB, any value ≤256 KiB, key ≤512 bytes, at most 100 candidate IDs, and registered graph budgets from [Hybrid retrieval and bounded context](knowledge-retrieval-and-memory.md#hybrid-retrieval-and-bounded-context). Validate serialized size before enqueue and decoded size before use. Oversize values bypass; do not silently truncate evidence to fit. Compression is deferred until a measured CPU/network trade-off justifies it.

Use a bounded process-local recent-key frequency sketch to admit candidate/neighborhood/embedding entries after a second eligible observation within their useful lifetime; the first request still executes normally. Limit that sketch, in-flight key table, waiter count and fill queue by entries and bytes. Approximation or loss may reduce reuse but cannot grant access. Exceptions for proven hot or expensive keys require the same measured class policy. Avoid filling one-use random queries, unrestricted key cardinality, full transcripts, raw logs/profiler files, final model answers, semantic-similarity answers, approval artifacts, receipts or any sole copy of state.

Per-tenant admission/write-rate and footprint budgets protect fairness. Redis LFU is global and key prefixes do not reserve RAM: enforce conservative per-process write/byte allowances divided by a declared maximum replica/surge count; bounded asynchronous accounting audits expiry-adjusted tenant footprint and stops new fills when a tenant exceeds policy. These are performance controls, not strict billing/security quotas. Prove noisy-tenant isolation and critical capacity in [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance); a shared pool cannot promise hard tenant memory isolation. Strict isolation would require a separately justified deployment boundary.

## Invalidation and races

PostgreSQL commits first. Source/projection/ACL versions and the committed publication epoch advance with the corresponding durable changes; only then can an outbox consumer issue targeted eviction or a refresh hint. There is no Redis write-behind or dual-write success condition.

- A reader that captured generation 7 may finish after generation 8 commits. It may only write a generation-7 key with the original expiry, or drop the fill; it can never relabel the value as generation 8 or overwrite an unversioned latest value. The fresh materialization check rejects obsolete serving candidates.
- Lost invalidations, eviction, failover to a lagging replica, or a writable partitioned old primary may leave old entries. Fresh primary metadata and final materialization checks still determine eligibility. No Redis-only current-ACL or current-generation key is accepted.
- Known revocation/deletion wins immediately over TTL, stale-while-revalidate, outage policy and old AOF contents. Protected stale serving is not selected. A required primary/source authorization check that is unavailable returns an explicit wait/deny/degraded result, never a previously authorized answer.
- New evidence, generation switches, identity changes, source movement and time-driven validity transitions are separate test cases. Publication epoch equality alone cannot prove temporal or upstream permission freshness.
- Use bounded targeted deletion; `UNLINK` may defer value memory reclamation but does not establish a security barrier. Background scans are rate-limited operational cleanup only, never request-path `KEYS`/broad scans or the proof that revocation took effect. Expiring namespaces remove obsolete schemas without a compatibility reader. [UNLINK](https://redis.io/docs/latest/commands/unlink/)

## Deadlines, stampedes and fallback

**One aggregate foreground Redis budget per API request: initially 15 ms**, including pool wait, all cache lookups, connection establishment if attempted, decoding and any nested cache stage. Target healthy lookup p95 ≤5 ms; these are staging hypotheses. Do not allow each layer its own 15/50 ms or a retry multiplier. Exhaustion means immediate cache bypass while the original application deadline continues. A required authorization check is never skipped to meet this budget.

Use one process-lifetime async Sentinel-aware client with a bounded command pool, separate bounded fill pool and a dedicated Pub/Sub connection. Explicitly configure socket/connect/pool-acquisition limits and disable implicit command retries on the foreground cache path. Cancel/drain or discard timed-out connections so late replies cannot corrupt reuse. Aggregate deadlines take precedence over library defaults. Sentinel discovery/reconnect runs in one background recovery loop per process with bounded attempts/backoff/jitter; requests do not serially probe every Sentinel while waiting. A cold/disconnected pool bypasses until ready. Pin and test actual async cancellation, TLS, authentication and retry behavior. [Client production guidance](https://redis.io/docs/latest/develop/clients/redis-py/produsage/), [Sentinel client specification](https://redis.io/docs/latest/develop/reference/sentinel-clients/)

Batch only independent keys already known from trusted metadata: one `MGET` or non-transactional pipeline per stage, initially ≤32 keys/commands and ≤512 KiB aggregate replies. Large batches queue memory and can monopolize service time; enforce expected and actual byte bounds. Do not add an artificial batch-wait delay to an interactive request. Do not use per-request `PING`, `EXISTS` then `GET`, or `GET` plus a separate TTL read when the validated envelope already has an absolute deadline. Pipelining reduces round trips; it is not an atomic authorization snapshot. [Pipelining](https://redis.io/docs/latest/develop/using-commands/pipelining/)

Coalesce equivalent misses with **bounded local single-flight keyed by the complete scope and revision identity**. One leader performs an ordinary authorized read under backend admission; waiters have their own request deadlines/cancellation and reauthorize before exposure. Initially permit ≤32 waiters per key; excess waiters receive an explicit retryable overload response. Shared work has its own capped deadline and stops when no eligible waiter needs it. A failed leader releases the slot; at most one eligible successor may retry within remaining budgets. Never turn every timed-out waiter into an independent database query.

A cross-process fill lease is conditional only after measurements show material duplicate work. It uses `SET NX PX` with a random owner token, finite TTL and atomic compare-token deletion; never separate GET then DEL. Lease expiry/failover can produce duplicates, so it owns no correctness, effect, workflow or resource fence. Losers wait only within a small bounded cache-recheck budget, then use the same backend admission or return overload. They do not busy-poll or wait for a whole lease lifetime. The baseline uses local single-flight without this extra round trip. [SET](https://redis.io/docs/latest/commands/set/)

Backend protection is independent of Redis. Separate pools/semaphores and priority reservations protect intake, approvals, command receipts, revocations and delivery from optional retrieval. Bound miss concurrency, per-tenant fairness, queue time and database statement time. Enforce a fleet-wide ceiling through the qualified maximum worker/replica/surge count and backend connection limits; a per-pod limit without a fleet bound is insufficient. Expensive work beyond capacity returns an explicit retryable response or a durable Temporal deferral where the operation supports it. Partial graph reduction is disclosed and cannot turn a mandatory query into an equivalent complete result.

Open the circuit on a measured error/timeout threshold; initially test ≥5 failures among the last 20 attempts in 10 seconds, with a separate consecutive-failure trigger for low traffic. Open state bypasses lookups and drops fills for 5 seconds with jitter. Half-open permits one background probe per process; one success allows a paced ramp, failures reopen it. Bound the fleet probe rate. Readiness for durable intake does not depend on Redis. Track requests already in flight during the first failure burst, not only steady bypass performance.

Recovery warms only known hot eligible reads at low priority, initially ≤5% of the qualified spare backend-read capacity with tenant fairness. Pause warming on primary-database pressure, elevated user latency or security-generation changes. Do not run new model reasoning, historical effects, notifications, or a full corpus scan merely to fill Redis. Normal requests repopulate other keys under admission. AOF restoration never skips validity checks.

## Rate limiting and sessions

The cache pool uses eviction, so counters can disappear during normal operation and failover. Redis may provide approximate early burst-rejection hints; it cannot establish strict quotas, execution concurrency, auth sessions, ownership or approved spend.

PostgreSQL-backed admission/action logic enforces hard tenant budgets and reservations. Temporal owns durable waits and scheduling, not an alternative atomic quota ledger. Slack/Jira gateways honor remote throttling regardless of local hints. If approximate limiting is unavailable, use conservative bounded local admission or reject optional traffic. Never silently fail open for authentication protection or material-cost limits.

Web login follows the selected identity/session/revocation contract. Agent continuity remains PostgreSQL plus governed artifacts; presence is cosmetic. Adding Redis to these authority paths is outside the baseline.

## How performance benefit is established

For one fixed cacheable workload, let `B` be measured mean latency with cache bypass, `H` a usable hit including authorization/materialization, `M` a miss including all foreground overhead, and `h` the usable-hit fraction. The estimated mean is `h × H + (1 − h) × M`. If `H < B < M`, break-even reuse is `h > (M − B) / (M − H)`. Measure those quantities at comparable load; contention and asynchronous fill costs require the full experiment in [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance). Never average percentiles or use this mean formula to predict p95.

**Illustration only:** `B=120 ms`, `H=20 ms`, `M=125 ms` gives a break-even hit fraction of about 4.8%; at a hypothetical 70% usable-hit fraction the mean is 51.5 ms. These are invented arithmetic inputs, not measured application results. If model inference dominates total case time, even a large retrieval improvement may yield a small overall change; report end-to-end latency separately.

Instrument each decision: eligible, admitted, Redis hit, usable hit, stale/epoch/ACL/schema rejection, miss, bypass reason, fill/drop, coalesced waiter, backend work, lookup budget and source age. Define usable-hit rate as usable hits divided by attempted eligible lookups; report eligible-request coverage and total-request hit fraction alongside it. Redis server `keyspace_hits` alone cannot show whether the application safely reused a value. Record per-class stage latency, generation churn, eviction/refill rate, embedding calls, PostgreSQL work and user-visible latency; use bounded class/route/outcome labels, not raw queries, keys or unbounded tenant labels.

Keep a bounded sampled bypass cohort during canary operation for ongoing comparison, under the same backend admission. Do not double-run every request or change authoritative data for measurement. Pause promotion if the bypass cohort cannot be supported safely. [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance) owns the frozen experiment and acceptance thresholds; no benchmark was executed in this document-only task.

## Decision comparison

| Criterion | Sentinel | Redis Cluster | Decision for this application |
| --- | --- | --- | --- |
| Main purpose | Failover for a replicated, unsharded dataset | Sharding plus failover | Choose Sentinel while one primary fits the workload. |
| Proposed HA footprint | 3 Redis data instances + 3 Sentinel processes | At least 3 primaries + a replica for each in the proposed profile | Cluster is not a cheaper way to obtain the same baseline. |
| Write/memory scale | One primary's capacity; replicas duplicate its dataset | Dataset and command load spread across primaries | No measured need for sharding yet. |
| Client behavior | Sentinel discovery, reconnect and role validation | Slot routing, redirections and topology refresh | Sentinel is the smaller client/operations contract. |
| Multi-key operations | Ordinary single-server semantics | Related keys must share a slot for applicable multi-key operations | Keep cache primitives simple either way. |
| Persistence/replication safety | Acknowledged writes can be lost during failover | Also has asynchronous replication loss windows | Neither owns durable application truth. |
| Notifications | Ordinary Pub/Sub is lossy | Pub/Sub remains a separate delivery-semantic decision | Neither replaces Temporal or durable notification records. |
| Operations | Promotion, replica repair and quorum monitoring | Also shard balancing, slot movement and resharding | Defer until justified by measurements. |

Redis Cluster manages its own failover; do not add Sentinel on top of it. Cluster clients and multi-key constraints would require explicit qualification if the topology changes. [Cluster specification](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/)

The simpler alternative is PostgreSQL with no Redis and periodic UI polling. Keep this as a supported degraded/development mode and a performance baseline. It reduces operational cost but does not provide shared cached reads or immediate cross-replica hints. The production Redis feature must pass the quantified comparison in [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance).

| Application option | Improvement | Cost / limitation / revisit condition |
| --- | --- | --- |
| specification cache-aside as written | Shared versioned cache with sound authority boundaries | Hit-stage savings, composed deadlines and benefit gates were unspecified; not sufficient evidence of acceleration. |
| specification selective stage caching with Sentinel | Reuses measured expensive work, exact embeddings and coalesced hints; preserves fresh authorization | Three replicated datasets, AOF/network/CPU and operations cost; enable only classes passing [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance). |
| PostgreSQL-only plus local single-flight and polling | Smallest dependency footprint; same authoritative correctness and usable low-reuse path | More repeated origin work and slower UI refresh; prefer when Redis benefit/cost gates fail. |
| Cluster, Redis replica reads or an additional L1 protected-content cache | Potential capacity/locality gains for a later proven bottleneck | More topology/staleness/invalidation complexity; deferred until measurements require them. |

Redis Search/Vector and semantic/final-answer caching are not added: PostgreSQL remains the selected retrieval engine and final generated answers require current evidence/audience evaluation. Request-local memoization and local single-flight are sufficient initial local optimizations.

## Placement

```text
Failure domain A           Failure domain B           Failure domain C
----------------          ----------------          ----------------
Redis instance 0          Redis instance 1          Redis instance 2
  initially primary        initially replica         initially replica
Sentinel 0                Sentinel 1                Sentinel 2
own data PVC              own data PVC              own data PVC
own Sentinel state        own Sentinel state        own Sentinel state

                  Sentinel quorum = 2
           Any qualified replica may be promoted.
```

Use required node anti-affinity/topology spread for the three data instances and separately for the three Sentinel instances. Distribute across real zones where available. Co-locating one data process and one Sentinel on each of three nodes is acceptable for the declared single-node-failure target; do not co-locate a majority on one node.

Sentinel quorum detects an unavailable primary; a majority of Sentinels must authorize failover. Loss of two voters can prevent automatic failover even if a Redis data instance remains. Redis replication is asynchronous, so a partitioned old primary may accept cache writes that later disappear. These are acceptable cache/hint losses, not acceptable approval or action-ledger losses. [Sentinel operation](https://redis.io/docs/latest/operate/oss_and_stack/management/sentinel/)

## Kubernetes and client contract

Use stable identities, a qualified StatefulSet/chart/operator arrangement, per-instance volumes and appropriate peer discovery. Choose one owner for Redis role changes: Sentinel performs promotion; the Kubernetes operator/chart must respect that topology and must not independently force an ordinal back to primary after restart.

Sentinel needs writable evolving configuration/state. Bootstrap from an immutable template into a protected writable volume; do not mount a read-only ConfigMap as the live Sentinel configuration. Retain Sentinel identity/state across ordinary pod restarts and test total restart/bootstrap recovery.

Configure clients with multiple Sentinel endpoints and a logical primary name, for example `support-cache`. Discovery and data connections both need authentication, TLS and certificate validation. Advertised addresses must be reachable and match the chosen certificate/hostname strategy. Verify restart/IP changes with the actual client and chart.

Do not point clients at a generic Kubernetes Service that balances Redis traffic indiscriminately across primary and replicas. Use a Sentinel-aware connection pool to discover the writable primary; initially send cache reads there too. Replica reads add staleness and are deferred until measurements justify them. On topology change, discard obsolete connections, rediscover, verify role, reconnect and resubscribe. [Sentinel client requirements](https://redis.io/docs/latest/develop/reference/sentinel-clients/)

Use one qualified client implementation throughout the Python services, including its async behavior, Sentinel authentication, TLS, Pub/Sub reconnect and timeout support. Pin the tested release; do not assume a generic Redis client automatically implements Sentinel correctly.

## Persistence and memory

**Baseline choice: enable AOF with `appendfsync everysec` and a separate PVC per data instance to reduce cache loss during ordinary restarts.** This is a cache-warmth optimization, not a business-data durability requirement. There is no Redis restore dependency in the business recovery procedure. Pub/Sub messages remain ephemeral regardless of AOF.

Redis warns that a persistence-disabled primary which restarts empty can cause replicas to synchronize the empty dataset. Kubernetes automatic restarts make this failure mode relevant. A no-persistence profile is allowed only after full-cache-loss tests prove bounded database fallback and safe bootstrap. Redis replication acknowledgments or `WAIT` do not turn it into a strongly consistent authority. [Replication](https://redis.io/docs/latest/operate/oss_and_stack/management/replication/), [Persistence](https://redis.io/docs/latest/operate/oss_and_stack/management/persistence/)

Use `allkeys-lfu` as the initial eviction policy for this cache-only pool and compare it with LRU under representative traces. All application cache keys still have finite expiry. Explicitly configure `maxmemory` below the pod memory limit, with measured space for replication/client/AOF buffers, fragmentation, full synchronization and persistence rewrite overhead. Do not size the pod as `maxmemory` plus a token margin. Watch RSS as well as logical dataset size. [Redis eviction](https://redis.io/docs/latest/develop/reference/eviction/)

Private cache content can persist in AOF/PVC data. Encrypt the underlying storage, restrict volume access, implement retention/secure retirement, and do not copy cache volumes into public troubleshooting bundles. Avoid sensitive bodies in the cache where IDs or redacted summaries suffice.

**Performance and capacity model:** estimate each class's simultaneously resident keys as `min(reusable hot set, admitted distinct keys/second × effective lifetime)`, plus still-live obsolete generations, fill leases if enabled and housekeeping entries. Measure key/value/allocator overhead with sampled `MEMORY USAGE`; include key and expiry metadata, not just serialized payload bytes. Derive the primary working set from the sum by class and replay measured churn against LFU/LRU. A bounded sample can estimate capacity; it cannot prove an exact tenant quota. [MEMORY USAGE](https://redis.io/docs/latest/commands/memory-usage/)

**Illustrative arithmetic, not sizing:** 200,000 resident entries at an observed hypothetical 2 KiB each require about 391 MiB per data copy. Three data instances require about 1.14 GiB for those entries before process, fragmentation, buffers, rewrite and safety headroom. Replicas improve recovery, not usable single-primary capacity.

Start staging with `maxmemory` no higher than 50% of the pod limit as a conservative hypothesis, then replace that ratio with measured evidence. Require measured peak RSS plus an explicit safety margin below the limit during concurrent write churn, AOF rewrite and full synchronization; copy-on-write can make even 50% unsafe. Include replication/client buffers, process overhead and allocator fragmentation without double-counting components already in RSS. Monitor `mem_not_counted_for_evict`, dataset bytes, RSS, evictions, CPU throttling, fork/rewrite latency, disk space/fsync and full-sync duration. Size all three data pods for promotion/load and resynchronization; CPU requests and node placement must protect PostgreSQL/Temporal from cache interference. No swapping or unqualified host tuning is assumed. [Latency diagnosis](https://redis.io/docs/latest/operate/oss_and_stack/management/optimization/latency/)

AOF everysec remains the single baseline profile because the previous design chose warmth during automatic restarts. Measure it against a separate no-persistence experiment only after safe empty-primary/bootstrap and bounded fallback are proven. Short-lived entries may have expired before restart, so AOF's benefit must be observed, not presumed. RDB-only and no-persistence are alternatives requiring a recorded profile decision, not additional runtime paths to deploy together. Application code never waits for AOF/replica acknowledgments to complete a cache fill. Disk failure or rejected cache writes lead to bypass and bounded recovery, not failed business commits.

Client sizing is fleet-wide: `max_app_processes_including_surge × (command_pool + fill_pool + subscription_connections + discovery_connections)` plus replication, monitoring and operational reserve must fit the server/client/file-descriptor budget. Pool size follows measured in-flight work; increasing it blindly can worsen tail latency. Separate pool limits isolate local clients but not the Redis server's CPU/network, so cap aggregate fill, hint and warming rates and test their interference.

## Starting operating parameters

These values are proposals for staging qualification, not universal production defaults:

| Item | Starting proposal | Required measurement or trade-off |
| --- | --- | --- |
| Data instances | 3, one primary and two replicas | N−1 capacity and synchronization duration. |
| Sentinel processes | 3, quorum 2 | Single-node loss, partition and quorum-loss behavior. |
| Failure detection | Test `down-after-milliseconds` between 5,000 and 10,000 | Balance false failover versus observed outage duration. |
| Failover timeout | Start qualification around 60,000 ms | Tune with promotion, reconnect and replica synchronization tests; not an RTO promise. |
| Replica resynchronization | `parallel-syncs 1` initially | Preserve serving capacity during repair. |
| Write safety bound | Evaluate `min-replicas-to-write 1`, `min-replicas-max-lag 10` | May reject cache writes when replicas are unavailable; not a strong-consistency guarantee. |
| Redis data PDB | `minAvailable: 2` for three instances | Health must include replication/role checks before planned maintenance. |
| Sentinel PDB | `minAvailable: 2` | Avoid planned majority loss. |
| Persistence | AOF every second | Measure useful retained warmth, rewrite/full-sync latency, disk growth and peak RSS; [Redis performance qualification and acceptance](qualification-and-delivery.md#redis-performance-qualification-and-acceptance). |
| Foreground cache wait | Aggregate 15 ms/request; healthy lookup p95 target ≤5 ms | Includes all stages/pool/connect/decode; no implicit request-path retries. |
| Initial memory ceiling | `maxmemory` ≤50% of pod limit for staging only | Replace with observed dataset/RSS/COW/buffer headroom; the ratio alone is not safe-sizing proof. |
| Cache failover target | Proposed p95 client recovery ≤30 seconds for a single-node test | Must be demonstrated under peak load; correctness uses fallback immediately. |

Budget full recovery as detection + election/promotion + client rediscovery + reconnection/resubscription + catch-up. A five-second detector does not imply a five-second application recovery guarantee. PDBs protect eligible voluntary evictions; they do not prevent crashes or replace maintenance sequencing.

## Security and operations

- Redis and Sentinel are private ClusterIP/headless endpoints with no public ingress.
- Use TLS for supported data, replication and Sentinel connections; qualify end-to-end configuration rather than only encrypting the API edge.
- Give applications narrow data/command/key/channel permissions. Sentinel, replication, monitoring and application identities have distinct needs.
- Deny application administration commands such as configuration mutation, broad flushes and unnecessary script/module capabilities. Pin any permitted cache-fill script implementation.
- agent workers do not receive Redis administrative credentials or direct unrestricted Redis access. They use scoped application tools.
- Monitor primary identity, reachable Sentinel majority, replica lag, failover count/duration, connection errors, evictions, hit rate, RSS, disk/AOF health, cache payload sizes, Pub/Sub reconnects and database fallback load.
- During maintenance, change one instance at a time and wait for validated replication and membership health. Rolling-update counts alone do not prove safe stateful maintenance.

## When to move to Cluster

Revisit Cluster when sustained measurements show that one adequately sized primary cannot meet memory/throughput/latency goals, after removing low-value cache entries, bounding values, tuning queries and addressing hot keys. Confirm the workload is distributable: a single dominant hot key does not become parallel merely by adding shards.

A proposed migration starts with three primaries and three replicas, slot-aware clients, verified key/hash-tag strategy and full fault testing. Sentinel is then removed. Since the cache is disposable, drain/recreate/warm it from authoritative systems instead of introducing a durable dual-cache synchronization layer. UI polling bridges the transition. Do not present this as an already-supported runtime option until qualified.

## Open-source dependency policy

The public product must pin and document its Redis release, image provenance and selected licensing terms. Redis licenses differ by release family; Redis 8 and later offer an AGPLv3 option alongside other terms. Do not label every Redis release permissively licensed or copy licensing assumptions from an old image. Dependency distribution obligations require release review. [Redis licenses](https://redis.io/legal/licenses/)

Valkey remains an alternative decision if a deployer's licensing or distribution requirements favor it. It is not a second engine deployed beside Redis, and compatibility is not assumed. A change would require explicit client, command, Sentinel, persistence and failure qualification. This document selects Redis because it is the requested component.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Provider prefix caching boundary

[Prompt-prefix caching](prompt-prefix-caching.md) is provider inference reuse,
owned by the trusted compiler/profile/gateway. Redis does not store provider
KV state, model transcripts or authoritative cache decisions. Disabling an
application cache does not disable an upstream implicit cache. AF-35/PC gates
remain separate from AF-36/Q-CACHE and all current authorization checks apply.
