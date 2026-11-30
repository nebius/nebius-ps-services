# Observability runbooks

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

These runbooks define the investigation and handoff for the eleven dashboards in the [catalog](../observability.json). They do not authorize remediation. Resolve the active deployment, exact destination/query binding, incident time window and workload first. Use scoped read access. Preserve sanitized evidence and the existing action/approval workflow for changes. Never copy raw logs or credentials into tickets, metric labels or exported dashboards.

Each symptom alert uses its release-qualified threshold and sustained duration. The capability fencing-failure alert instead has fixed_for_seconds=0: the compiler emits zero hold, cannot substitute a generic symptom delay, and qualifies one isolated failure at the next evaluation before it leaves the rate window. An alert has exactly one duration form, a bound parameter or fixed zero. Alert compilation substitutes fixed authorized selectors and typed parameters; Grafana alert rules cannot depend on dashboard template variables. Alert rules sharing a failure domain are deduplicated by the declared notification policy. An independent watchdog remains required. A disabled/unqualified panel shows that condition explicitly; it cannot silently render healthy zeros.

## Agent resource pressure

Owner: platform operations with C-20/controller and runtime owners. Follow the
[resource contract](agent-resource-management.md#observability-and-operations).
First establish signal freshness and the exact affected execution/node/volume.
Distinguish container OOM from node eviction, CPU throttling/stalls, ephemeral
bytes/inodes, persistent capacity and observer loss. Verify that resource
admission is fenced, cleanup has reserved capacity, and exact owned execution
is stopped or explicitly unknown. Preserve the last valid checkpoint and held
effect/capacity reservations; a deletion acknowledgement is insufficient.

Check node reservations, all co-located Pods and actual volume enforcement before
changing task sizes. A warning alone permits compliant launches. Critical or
unknown state follows bounded drain; no automatic limit/quota increase, unrelated
process kill, host-cache flush or model retry is allowed. Recovery needs stable
fresh signals and the existing authorized resume path. Existing dashboards must
add these signals and RM-11/RM-12 proof before the feature is considered delivered.

## Overview

Owner: operations, with API/workflow owners. Compare admission-to-first-progress, completion, cancellation and delivery as separate journeys. Choose explicit eligible outcomes and latency objectives; cancellation is not automatically a service failure. Compile multi-window error-budget burn separately for each declared journey with its own thresholds, preserving numerator/denominator and low-traffic/no-traffic behavior. The eligible denominator includes success/failure only. Required health and certificate lifetime use worst-case minima; independent connection counts are summed. Cross-check API, workflow and dependency health before assigning a cause. Escalate only after distinguishing overload, dependency outage and telemetry gaps. Trace sampling never determines an SLO numerator.

## Nebius-managed telemetry and target investigation

Owners: platform operations for product collection/Grafana; integration/security for target reads; the environment owner for target collection. Follow the [selected profile](observability-nebius.md).

1. Resolve the active project/region, signal, dataset, connection, current requester/case grant and incident interval. Distinguish provider metrics from custom metrics; application signals do not appear merely because provider dashboards work. Never print keys or raw customer logs during diagnosis.
2. Check signal freshness, scoped collector/exporter health and bounded queue age/drop counters. Verify remote-write metrics versus gRPC logs/traces, exact path and signal-specific project/authentication headers against the pinned profile. Do not copy trace headers into log configuration. An ingest acknowledgement does not prove query visibility.
3. For empty logs, verify the authorized `__bucket__`, actual collection coverage and supported filter fields. For traces, distinguish sampling, missing instrumentation, unsupported TraceQL and unknown/expired retention. Keep denied, unavailable, partial and empty outcomes separate; audit buckets need explicit audit authority.
4. Check current read entitlement and independent query identity. A custom-metrics authorization error must not trigger an editor grant, ingestion-key reuse, tenant-wide group membership or alternate-source retry. Route genuine missing authority to the existing environment-owner/task-delta process.
5. Start with a coarse historical range, narrow anomalous intervals, and correlate workload and resource metrics before bounded logs/traces. Record timestamps, step, units, population, resets, sampling and truncated pages. Respect task-wide limits across subdivisions; stop with explicit incomplete coverage when the provider cannot enforce required query budgets.
6. On revocation, stop subsequent queries and reuse/disclosure of affected evidence through existing denial controls. On backend outage, retain bounded authorized queues and alert independently; do not redirect backlog or install a local backend. During application-cluster loss, use the external Grafana/watchdog and retain the distinction between historical visibility and missing new samples.
7. Before activation or a provider/plugin change, verify the eight provider gates and the actual Grafana credential-persistence/backup path. Unresolved trace retention, support, query isolation or custody keeps the profile unqualified. Restore only a previously qualified configuration, without restoring revoked access.

## API

Owner: API/UI. Compare request rate, p95 route latency, admission/errors, active SSE connections and oldest delivery lag. Break down bounded route/outcome values; never inspect captured request bodies. Check ingress and dependency timings against the same interval. For Slack, distinguish provider retries from accepted unique events and delivery confirmation. For SSE, verify durable cursor catch-up independently of live connection count. Optional browser telemetry must remain disabled when privacy or overhead qualification fails.

## Workflows

Owner: Temporal/application workers. Inspect server and SDK queue delay/pollers separately, oldest outbox age, Activity attempts, history size, gate age and old-build drainage. Identify durable owner/epoch through protected records, not metric labels. Distinguish a legitimate approval wait from a stalled gate. Check persistence/visibility separately. Replay must not generate new domain completion counts. Recovery uses the existing workflow/effect reconciliation contract; dashboards never reset workflows or manufacture receipts.

## Agents

Use the owned-runtime panels for trusted context preparation outcomes, model-step dispatch/settlement, local lifecycle outcomes and oldest unsettled execution. Context overflow requires task partition or an admitted policy change; do not discard mandatory state. For `aep-runtime-unsettled`, inspect generation-bound platform receipts, fence new starts, reconcile the registered handle and keep capacity/spend reserved until quiescence is proven. Do not release a slot based on runner exit status or retry an unknown start. Configure cleanup age/hold thresholds before trials; unavailable telemetry is unknown, never a zero. These signals use bounded operations/outcomes and contain no task IDs, prompts, tool arguments or opaque reasoning.

Owner: controller/model gateway. Start with supervisor-observed admission, startup, lease, termination and recovery outcomes. Correlate short operation traces when available; abrupt task death may lose its last spans. Compare model request/first-token latency and provider failure classes against admitted concurrency. Keep provider-reported usage, estimates and budget reservations distinct; unknown usage does not release a reservation or prove zero cost. No prompt/tool payload access is required for these panels.

## Knowledge

Owner: knowledge/ingestion. Separate source inventory, ACL freshness, extraction, embedding/index readiness, graph truncation and knowledge lifecycle. Compare stage duration/outcome counters with backlog age and bounded work counts. An empty retrieval is not proof of absence without authorized coverage. Check publication fences and readiness before allowing stale data; verify deletion and correction through their durable records. Reindex/backfill and quota changes require the existing authorized workflow.

## Databases

Owner: database/recovery operators. Compare client duration and pool pressure with native locks, replication lag, WAL/archive failures, backup age and last restore-test result/age. Distinguish application_db, knowledge_db, memory_db, Temporal persistence/visibility and optional Grafana metadata; retain their physical cluster identity separately. Preserve native instance identity before aggregating; a slow/missing standby cannot be hidden by healthy peers. Verify the actual Barman plugin mapping. Backup success does not establish recoverability. Failover, restore and credential/key recovery follow the existing fencing and recovery-generation contract.

## Cache

Owner: cache/platform. Compare eligible usable-hit/miss/bypass classes and lookup latency with independently measured database fallback load. Check native memory/buffers, replication, evictions, persistence and all Sentinel votes. Do not infer HA merely from one healthy Redis endpoint. Use supported status interfaces; never MONITOR, scan keys or capture values. Distinguish correctness-preserving cache bypass from overload in the authoritative database. Follow the declared rediscovery and bounded fallback contract.

## Integrations

Owner: integrations/sites. Distinguish authentication denial, schema drift, timeout, rate limit, partial result, unknown effect and stale heartbeat. Resolve the source, exact MCP route, data-source UID and enforced time/tenant scope before querying. Do not retry through alternate credentials or sources. External providers are observed only through authorized interactions/status. For notifications, verify remote receipts using the effect reconciliation contract; a timeout is not permission to issue a duplicate write.

For Tavily, inspect the admitted semantic tool, policy/catalog/pricing identities and linked budget/effect receipt. Distinguish partial direct retrieval from Research pending/unknown outcome; preserve reservations and never retry an equivalent unknown job. Disable the affected profile on schema/price drift or disclosure failure through the existing admin path. Do not claim vendor cancellation, refund or complete cleanup without authoritative evidence. Metrics use bounded integration/tool/model labels; queries, URLs, briefs and user/case IDs stay out of labels and ordinary logs. See [public research](public-web-research.md).

## Platform

Owner: platform/release. Check scoped pod readiness/restarts, OOM/pending/resource pressure, certificate lifetime and activation/artifact validation. Resolve the release/configuration digest through protected records. Separate a rejected artifact from a running deployment fault. Confirm node/failure-domain placement before HA claims. Rollback uses the qualified lifecycle workflow and respects database/storage compatibility and active worker drainage; a dashboard alert never starts an upgrade or rollout.

## Telemetry

Owner: observability/platform. Use the independent watchdog first if all dashboards disappear. Enumerate the expected metrics/logs/traces destination canaries and check each missing/stale result separately; a healthy metric canary cannot hide a missing trace canary. Compare producer acceptance, receiver refusals, exporter failures, queue age/bytes, drops, partial rejections and query visibility for each signal. Confirm tenant/destination identity before inspecting a queue; do not repoint existing WAL. For exhausted capacity, use the declared drop-newest behavior and preserve loss counters. Repair credentials through the secret owner; do not disable TLS verification. Use original authorized drain or recorded quarantine/discard on binding change.

For the optional bundle, inspect VM ingestion/query/storage and completeness separately; Loki ingester WAL/replication, serving paths, compactor retention and object storage; Tempo partition ownership and Kafka lag against retention; Kafka controller/broker quorum/ISR; Grafana shared database and alert HA peers. Supply capacity under the declared node loss. Drain Tempo partition owners with the pinned procedure before scale-down. Restore requires backend data/configuration and Grafana database/keys, with independent postconditions. If external providers expose no internal health, show the capability as unavailable and use bounded synthetic ingestion/query checks.

## Release thresholds and query qualification

The release profile supplies each panel's named threshold and comparator, symptom durations, canary freshness bounds, histogram buckets, query limits, service-value allowlists, alert contact points, SLO targets/windows/burn rates and low-traffic policy. Positive quantities must be finite, SLO targets strictly between zero and one, long windows larger than short windows, and histogram buckets must cover the selected objective. Reject unresolved parameters or impossible combinations before provisioning. These are release inputs, not numbers inferred from sample fixtures.

Execute every generated panel and alert query against its actual plugin/backend, including missing/partial data, resets, histograms, units and authorized cross-signal links. Match Loki promoted service labels and structured metadata and Tempo resource attributes to the declared mapping. Alert query compilation uses a fixed evaluation window in place of Grafana's dashboard-only rate interval. Unsupported fields, absent mappings and sampled trace gaps must remain visible. [OBS-02, OBS-03 and OBS-15](../acceptance.json) remain not-run until this evidence exists.

## Capability administration and revocation

<a id="capabilities"></a>

Use the [capability lifecycle](capability-registration-and-configuration.md) and current authorized operation receipts to distinguish failed validation, ambiguous Git publication, stale activation, catalog drift, and revocation cleanup. Capability operation counters use fixed operation/outcome codes; IDs and digests belong only in scoped audit/traces. Missing series means unknown. Existing agent startup latency panels cover mandatory loading overhead.

For stuck publication, reconcile the exact operation-owned branch/tree/review request before retrying. For activation conflict, inspect protected-head ancestry and current desired generation; never force an older job active. A changed credential, candidate or destination requires a new authorized probe. For drift or fencing failure, immediately contain the affected route and context under current denial authority, interrupt tasks and reconcile started effects. Do not clear a denial to silence an alert. Report cleanup completion only from authoritative postconditions; rollback retains current denials. Thresholds and alert timing require CAP-18 and OBS qualification, and fencing failures page immediately in the qualified deployment.

## Memory

Owner: Memory Service. Separate admission queue age, extraction, validation, canonical publication, exact/lexical/vector/graph readiness, correction/deletion and model reservation reconciliation. `aep_memory_*` stage/outcome/freshness/pending signals use bounded operation labels; dashboards and alerts retain Memory ownership instead of combining it with Knowledge. Track owner-check unavailable/denied outcomes, stale publication rejection, restore quarantine and context deadline/token exhaustion without content, tenant IDs or unbounded provenance in labels.

An accepted receipt is not a published or verified memory. Diagnose missing recall using its current authorized receipt and per-index readiness. A stale or unavailable external authority omits only dependent content. Never repair recall by relaxing ACLs, replaying denied revisions or using a different embedding space. Denial-journal gaps keep serving fenced; retries cannot clear quarantine. Read/submission MCP identity/audience failures are security signals, not an invitation to share credentials.

## SDK coordinator and workspace capacity

Check controller lease and containment receipts separately. An idle stream or expired coordinator does not establish a free workspace. Stop admission at either limit, preserve reservations for unknown operations, and use authorized reconciliation. Never clear leases or replay a command to make a capacity alert disappear. A coordinator loss reduces available capacity by that instance’s admitted profile; replacement capacity is usable only after fencing and checkpoint reconstruction.

## Prompt-cache regression

For low reuse or increased cost, compare the exact qualified model/profile,
serializer, options and price revision with the last accepted workload. Inspect
sanitized usage receipts for missing counters, write/read ratios, full input size,
reuse gaps, concurrency and required context reconstruction. Never dump prompts,
cache keys or reasoning. A miss is valid; do not retry it or weaken reauthorization.
Dedicated Token Factory savings are throughput/latency observations, not token
invoice discounts. Fence unsafe options and restore a still-qualified profile for
new admissions; preserve running pins, denial barriers and unknown accounting.
Follow [qualification and rollback](prompt-prefix-caching.md#qualification-failures-and-rollback).
