# Observability

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Normative contract for product telemetry and separately authorized troubleshooting queries. The [main design](../../Agent-Execution-Platform-Design.md), [domain schema](../schemas/domain.schema.json), [observability catalog](../observability.json), [integration contract](integrations-and-credentials.md) and [acceptance catalog](../acceptance.json) must agree. [Research](../research/observability-evidence.md) records primary sources and qualification limits. This is an implementation specification, not evidence of deployed collection or working dashboards.

The [Nebius profile](observability-nebius.md) is the selected deployment: managed storage, independently operated external Grafana, separate product/target authority and 14-day initial history. Provider constraints specialize the portable external contract; they do not change agent/runtime ownership or qualify a live environment. Unknown trace retention, least-privilege reads, query semantics, support and Grafana credential custody remain explicit activation gates.

[Resource safety](agent-resource-management.md#observability-and-operations)
adds a local authenticated observation path for deterministic C-20 decisions.
Reuse qualified collectors, but do not put Grafana, cloud export, Metrics Server
or model calls in the fast containment path. Distinguish cgroup charged usage,
node MemAvailable and kubelet eviction memory.available; missing signals are
unknown. The resource metric/alert extensions remain implementation work and
must use this document's bounded-label, privacy and custody rules.

## Contents

- [Two independent paths](#two-independent-paths)
- [Collection ownership and transport](#collection-ownership-and-transport)
- [Component instrumentation](#component-instrumentation)
- [Signal contracts and privacy](#signal-contracts-and-privacy)
- [Configuration and compiler predicates](#configuration-and-compiler-predicates)
- [Export failure and recovery](#export-failure-and-recovery)
- [Grafana dashboards and provisioning](#grafana-dashboards-and-provisioning)
- [Diagnostic MCP queries](#diagnostic-mcp-queries)
- [Optional self-hosted HA bundle](#optional-self-hosted-ha-bundle)
- [Five-boundary custody](#five-boundary-custody)
- [Qualification and delivery](#qualification-and-delivery)
- [Coordinator and workspace measurements](#coordinator-and-workspace-measurements)

## Two independent paths

```mermaid
flowchart LR
  A[Application instrumentation and native exporters] --> B[Scoped OpenTelemetry collectors]
  B --> C[Configured metrics logs and traces backends]
  G[Grafana dashboards and alerts] --> C
  D[Bounded troubleshooting agent] --> E[Trusted integration gateway]
  E --> F[Qualified Grafana or vendor MCP server]
  F --> H[Authorized target data sources]
```

Product telemetry describes this application. Diagnostic evidence describes a separately authorized target. They may use the same physical provider only with independent identity, tenancy, scope, retention and capacity qualification. Installing collectors, Grafana or a product backend never grants access to customer telemetry. Diagnostic query responses and raw target logs are not copied into product telemetry.

`ObservabilityProfile.mode` defaults to `external`. All three signals require ingestion bindings. Remote endpoints may be operator-hosted or managed, on any reachable approved network; location does not change identity or TLS requirements. The default installation creates instrumentation, collectors and their bounded buffer storage only. It does not install VictoriaMetrics, Loki, Tempo, Kafka, Grafana or a Grafana database. Missing settings fail configuration compilation. A configured destination outage is degraded operation, never permission to install a local fallback.

`self_hosted` explicitly selects the separate production HA bundle below. It uses the same signal, export and query contracts. This replaces the old mandatory local metrics architecture in place; no legacy alias, automatic migration or dual default is provided.

Collection, provisioning, authorization and query enforcement are deterministic code. Existing bounded investigators choose evidence questions and tools; Temporal continues to own workflow progression. No new agent runtime, model, scheduler or evidence authority is added.

## Collection ownership and transport

Use pinned upstream OpenTelemetry SDKs and the Collector Contrib distribution with only reviewed configured receivers/processors/exporters. Use the existing Helmfile release model; an OTel Operator is not required for the baseline. OTLP/HTTP binary Protobuf over verified TLS is the default. OTLP/gRPC is a qualified alternate, without HTTP signal paths. Prometheus remote-write is metrics-only. Existing Prometheus exposition, CRI/JSON logs and required native exporter formats are collection inputs; additional protocols require an explicit reviewed compatibility profile, not arbitrary collector YAML.

For HTTP ingestion, `ServiceBinding.endpoint` is the complete signal-specific URL including the backend's required path; the exporter profile must preserve that path exactly once. Do not append `/v1/metrics`, `/v1/logs` or `/v1/traces` to an already complete URL. A gRPC binding contains the TLS authority without an HTTP signal path. Prometheus remote-write uses its explicit metrics endpoint. Query URLs are separate bindings even when they share a host.

Three collector roles have distinct permissions:

| Role | Responsibility | Ownership and recovery |
| --- | --- | --- |
| Node collector DaemonSet | Approved pod container logs, kubelet resource metrics, node-local scrape targets | One reader per file and one scrape owner per pod endpoint using trusted node placement. Persist file offsets and bounded buffers on approved storage; node loss can lose unread or buffered data. Host mounts are collector-only and read-only except its state directory; task pods receive none. |
| Cluster collector | Approved cluster state and events, exceptional non-node targets | Use the receiver's supported leader election for cluster metrics. Event collection has one active owner; duplicates are identified by Kubernetes event identity/resource version. Unsupported receivers use one restartable owner with explicitly visible gaps, never uncoordinated replica multiplication. |
| Export gateway | Authenticate source, normalize/allowlist fields, apply limits and export per signal | Two or more instances with distinct persistent volumes and restart/reattachment ownership. Stateful conversion requires sticky stream ownership; do not add it behind random load balancing. |

Baseline Prometheus scraping uses node-local discovery restricted to approved namespaces/labels and pod endpoints. Shared external scrape targets have one declared owner. A Target Allocator is conditional on later measured scaling needs, with its own qualification. Do not scrape the same exporter through both a native collector and an existing platform scraper unless an explicitly qualified deduplication profile owns that duplication. Existing platform collectors can supply an authorized stream in place of overlapping collection.

Processors run memory limiting, authenticated attribution, classification/allowlist redaction and normalization before persistent queues and export. Batch/queue settings are pinned to the actual exporter version. Collector internal logs cannot recursively ingest their own payload dumps. Debug exporters are disabled. Internal telemetry is monitored through independent health checks and the declared external watchdog.

## Component instrumentation

The machine-readable catalog maps every component to its owner, collection mode, signals, dashboard and tests. Infrastructure need not invent traces when it only exposes metrics/logs. Non-runtime artifacts are observed through their compiler, loader or lifecycle jobs.

| Surface | Required implementation |
| --- | --- |
| React and API | Manually defined sanitized frontend errors and API/SSE metrics; FastAPI server and HTTPX client instrumentation with normalized routes. Optional browser trace instrumentation uses a separately qualified same-origin, authenticated, rate-limited telemetry ingress; no browser backend credentials, DOM, form, console, query-string or session replay capture. Keep browser data visibly untrusted. |
| Domain services and effect gateways | Explicit spans for admission, authorization, outbox, notification, knowledge stages and effect reconciliation. Record bounded operation/result classes, errors, durations, queue age and unknown outcomes. Telemetry cannot declare a business effect successful. |
| SQLAlchemy and psycopg | One instrumentation owner for each operation: SQLAlchemy for engine-owned calls, psycopg for separate direct-driver paths. No double instrumentation, SQLCommenter, parameters or raw SQL literals. Client spans and pool metrics complement native database health. |
| Temporal | Separate server and Python SDK metrics. Use established tracing interceptors and replay-aware logging; experimental plugin support is separately gated. Capture Activity attempts and short operations, schedule-to-start, pollers/slots, persistence/visibility, build routing, replay failures, finite history, approval age, cancellation and drainage. Long waits use state-age metrics and linked spans, not one unfinished case span. |
| Controller, task runner and model gateway | Trusted lifecycle/lease/outcome metrics, context preparation/rejection/overflow, step count, tool termination and model latency/errors/usage. Separate actual usage from estimates; missing usage never implies free execution. Optional detailed agent telemetry stays disabled until sanitization qualification. Bound shutdown flush and report abrupt-death gaps. |
| Knowledge, ingestion, graph and memory | Capture authorization/coverage/freshness, parser/embedding/index lag, stage durations, source diversity, exact fallback, truncation, invalid publication, correction/deletion and recovery-journal lag. Do not export source text, search text, embeddings or memory contents. |
| CNPG, PostgreSQL, Pooler and Barman | Scrape existing instance/operator/Pooler exporters; capture structured logs. Monitor synchronous replication, WAL/archive/backup, contention, connections, vacuum/bloat and storage. Map the actual Barman plugin metrics, not deprecated in-core backup names. Successful backup metrics do not prove restore safety. |
| Redis and Sentinel | Application cache benefit/bypass/fallback and native INFO-derived health; monitor every Sentinel, quorum, role changes, replication, memory/evictions and persistence. No key scans, MONITOR, command values or raw key labels. |
| MCP, Site Connectors and external services | Tool/query duration, authorization/drift/refresh failures, cost limits, connection/reconnect/heartbeat, remote rate limits and explicit completeness. Observe SaaS/object storage/IdP through allowed client calls and supported health interfaces, not invented internal access. |
| Platform and lifecycle | Workload readiness, pending/OOM/restarts, resources, storage/network pressure, scoped events, certificate expiry, bootstrap/migration/config activation and signed skill-load outcomes. Collect only the application/platform scope granted by the deployment. |

## Signal contracts and privacy

Use stable service name/namespace/version, environment, installation and trusted component identity. Preserve distinct writer identity for cumulative streams; never drop instance identity before a correct aggregation. Bound labels and resource attribute promotion per signal. Native pod/container identity can be retained where necessary under an explicit series budget. Case, task, trace, user, source text and query values are not metric dimensions or Loki index labels. Correlations belong in access-controlled structured metadata and spans; retention and deletion policy cover those identifiers too.

The catalog's `aep_*` names are the proposed normalized product metric contract, not claims that vendor exporters already emit them. First-party code emits product measures; signed version-specific mapping/recording rules normalize native signals. A mapping must specify source metric, unit, temporality, aggregation, label policy and semantic equivalent. Missing mappings disable affected panels/alerts with an explicit unqualified status; they must not yield fabricated zeros. Metrics backends accepting OTLP still need independently qualified query mappings.

Use cumulative counters and explicit-bucket histograms initially; define histogram boundaries in the signed instrumentation profile from the operation's SLO. The selected backend's naming/resource promotion must match its dashboard mapping profile; VictoriaMetrics-specific settings apply only to that backend. Do not blindly deduplicate delta counters or convert their temporality in randomly balanced gateways. Resource promotion is allowlisted, not vendor defaults that promote every attribute.

Default metric collection is 30 seconds. Default trace sampling is parent-based 10% for trusted application roots; validate or replace external trace context so untrusted callers cannot force sampling or inject authority through baggage. Error counters and sanitized error logs are independent of trace sampling. Head sampling does not guarantee that all error traces are kept. Tail sampling, profiling and span-derived service metrics are conditional, with routing/cost/completeness qualification before activation.

Use trace/span correlation where supported and stable application correlation when propagation is unavailable; qualify application session/model-step trace propagation. Linked traces cover durable workflow boundaries and resumed epochs. Trace retention/sampling means trace lookup can legitimately be unavailable; that is not proof a task did not execute.

Task-pod and browser ingress resolve protected service/instance/task/tenant attributes from authenticated workload/session metadata and reject or overwrite conflicting payload attributes. Agent-emitted events are separated from supervisor outcomes. No model-supplied endpoint, authorization header, tenant label, trace baggage or service name grants scope. Prevent telemetry from becoming an egress channel with bounded event schemas, size/rate caps and source-side minimization in addition to collector filtering.

## Configuration and compiler predicates

The [domain schema](../schemas/domain.schema.json) owns `ObservabilityProfile`, export/query bindings, collection policy, optional bundle and Grafana provisioning. `ServiceBinding` retains endpoint, residency, capability/scope and `SecretRef` ownership. Credentials are never inline headers, chart values, debug logs or exported dashboard JSON. `IntegrationProfile.telemetry_query_policy` binds diagnostic policy to the existing source identity and MCP contract; no duplicate generic integration identity is introduced.

The configuration compiler must:

1. Apply `mode=external`, export `protocol=otlp_http_protobuf` and Grafana `mode=export_only` defaults; JSON Schema annotations alone do not apply defaults. Require metrics/logs/traces destinations and reject unknown fields, invalid protocol/signal combinations, invalid HTTPS endpoints, userinfo, fragments and query-embedded credentials. Endpoints are operator-approved egress, including private networks when declared.
2. Resolve every service/source/dashboard/scope/capability/policy reference against the signed active registries. Reject duplicate IDs, missing query mappings, mixed organizations, unmatched signal/query dialect, insufficient bounds and unqualified components. Do not trust a configured qualification label as evidence; consult the release compatibility ledger.
3. Verify separate export, data-source query, Grafana provisioning and investigator principals, actual upstream scopes and Secret consumer identities. Different strings alone do not establish permission separation. Product and diagnostic data-source namespaces are independently entitled.
4. Bind storage mode to lifecycle ownership. External mode has no bundle setting and no backend release. Self-hosted mode requires the HA bundle, object-storage binding and the matching compiled destination/query bindings. Its default includes bundled Grafana; any separately managed remote Grafana remains an additional explicit binding.
5. Bind queue identity to immutable destination, backend tenant, scope and configuration generation. `TelemetryQueueStorage` resolves each queue to an exclusive workload/PVC-template/subdirectory owner with declared encryption. Per-replica claims use stable StatefulSet identity; two replicas never open the same database files. Queue storage IDs do not grant shared process write access. Secret renewal may preserve identity only after proving the same principal/scope. Identity changes create a new queue, never redirect buffered records.
6. Freeze signal-volume/series limits, buffer/retry budgets, ingestion freshness objectives, overhead budget and applicable SLO/RPO/RTO before a runtime trial. Reject impossible capacity or retention/recovery combinations. Deployment values are not an observability availability claim.

Structural and deterministic cross-reference fixtures exercise these rules locally. Actual auth, endpoint reachability, query meaning, residency and workload capacity remain runtime obligations.

## Export failure and recovery

SDK and collector export is asynchronous with bounded memory. Exporters own their retry loops; application requests do not recursively retry telemetry. Persist only sanitized payloads. Each gateway has a stable volume owner; restart reattaches that volume, and other gateways do not concurrently open it. Permanent volume/node loss can lose queued data. Node file offsets and gateway queues have different durability limits.

Queues have finite bytes, age, retry horizon, export concurrency and request timeout. Reject/drop newest input when full and increment drop/refusal counters; no unbounded application blocking. Retry transient errors with bounded backoff/jitter and honor backend throttling. OTLP partial-success responses are not retried wholesale; record rejected counts. Invalid/auth-failed payloads require visible correction, not retry storms. A successful ingestion response is not proof of query visibility or audit persistence.

On destination changes, drain the old queue only using its original still-authorized binding within the old retention budget, or quarantine/discard it through a recorded operator procedure. Revocation prevents further draining. Quarantine retains encrypted access-controlled storage only for the declared bounded lifecycle. Rollback cannot reconnect an old queue to a different tenant or restore revoked credentials.

Expose per-signal exporter health, oldest queued age, capacity, retry/drop/partial-rejection counts, disk exhaustion and ingestion-to-query freshness. Telemetry failure degrades observability without stopping ordinary case work. It never relaxes immutable audit/evidence availability rules or establishes remediation success. A watchdog outside the telemetry failure domain monitors canary arrival and receiver health; alerts must remain possible when the whole stack is unavailable.

## Grafana dashboards and provisioning

The [catalog](../observability.json) defines eleven stable dashboard UIDs, owners, panels, units, signal/query roles, threshold parameter names, no-data behavior, alerts, runbooks and component coverage. Its queries are specifications for future generated Grafana assets, not installed dashboards. Native metric mappings and all panel queries are qualified together. Retain upstream infrastructure mixins at exact reviewed versions where useful, adapted to the same identity/label rules; do not claim a mixin covers application business outcomes.

Variables are restricted to authorized installation/environment/service selections. Data-source UIDs are provisioned bindings, never arbitrary viewer-selected endpoints. Log panels use bounded LogQL against authorized service labels; trace panels use bounded TraceQL and show sampling/missingness. Links use exact source identity and time window; absent exemplars/trace support disables a link explicitly.

Grafana binding mode is `managed` only by explicit setting, otherwise `export_only`. Managed setup runs as a lifecycle job with its own scoped credential. Reconcile only declared folders, data-source UIDs, dashboard UIDs and alert rules; inspect ownership before updates, reject collisions and preserve unrelated resources. Use supported APIs for remote Grafana and provisioning files where the installation owns Grafana. Freeze version-specific API/plugin schemas. Provision secure data-source credentials through protected runtime delivery, never reusable artifacts or Helm release values/history. Export-only packages omit secret material and clearly identify operator-required binding steps.

Freshness rules enumerate every expected signal/destination and explicitly detect missing series; one surviving canary cannot mask another missing signal. The independent watchdog evaluates these expectations outside the product telemetry path.

Default managed rule ownership is Grafana Alerting. One declared evaluator profile owns each alert; do not enable duplicate rules in Loki ruler, vmalert and Grafana. Notification destinations and thresholds come from approved deployment settings. Multi-window SLO burn alerts, queue/freshness alerts and independent pipeline absence detection have explicit no-data/error behavior. HA notification deduplication is best effort; consumers tolerate duplicates. Alerts observe state and never initiate remediation without the existing action workflow.

## Diagnostic MCP queries

For each enabled authorized Grafana source, use the privately hosted official Grafana MCP as its default declared route. Direct VictoriaMetrics MCP remains available for registered native sources. Other stores require a qualified vendor MCP/tool profile and query dialect. Grafana data-source availability does not automatically expose all plugin types or tools to agents. One route owns each source capability; outage or denial does not cause credential, tenant or provider fallback.

The trusted integration gateway authenticates the task, resolves source/tenant/credential bindings and enforces current authorization before any model-visible result. It bounds time range, resolution, series, scanned bytes/query cost, results, concurrency, deadline and cancellation. Server-side parsing or registered templates enforce selectors through all branches/subqueries; string concatenation and prompt instructions are not isolation. Metadata, labels, counts, trace IDs and logs require the same source authorization. Denied work cannot be retried through another data source.

Use read-only credentials and the reviewed Grafana read-only flag plus exact tool allowlists. Exclude generic API, SQL/InfluxDB raw query, provisioning, snapshots, render/export, assistant delegation and writer tools. A Viewer token that can query unrelated data sources is insufficient: enforce scoped permissions where supported or use an isolated organization/data-source gateway. MCP listener authentication and Grafana/backend authentication are independent. Prefer authenticated TLS Streamable HTTP for shared services; private stdio remains a qualified local vendor profile. Pin tool schemas and disable capabilities on unqualified drift.

Return the existing `DiagnosticObservation`/evidence objects with source/profile, target, interval, retrieved time, metric/statistic/unit/population, freshness, coverage, sampling, truncation and protected artifact references. Raw sensitive results stay inside authorized evidence handling, not operational logs. Typed `quality` distinguishes `empty`, `denied` and `missing_collection` from partial, stale, unavailable, failed and not-examined outcomes. These three states carry a null value; a real measured zero remains a data value. Empty telemetry has zero observed samples and no truncation; truncated results cannot claim complete coverage or emptiness. Query load can itself affect a target; preserve the existing observation-effect classification and experiment rules.

## Optional self-hosted HA bundle

The bundle is a separately owned Helmfile composition on a declared existing Kubernetes target; it may be colocated or independently operated. It never provisions a new cluster. Use supplied HA object storage and separate buckets/prefixes/credentials for logs, traces and backups; no single-node object store is implied. The baseline promise is qualified pod/node failure in one cluster; zone or region survival requires independent topology and explicit qualification.

| Unit | Starting production profile and contract |
| --- | --- |
| VictoriaMetrics | Two vminsert, two vmselect, three vmstorage; replication factor two with matched read/write settings. Qualify deduplication (replication-only versus redundant scrapes), durable volumes, query completeness, capacity under one storage-node loss and authenticated tenant gateway. |
| Loki | Distributed mode, three ingesters with replication factor three and persistent WAL, redundant distributor/query/frontend/scheduler/index-gateway and ingress. One compactor owns retention with restart recovery. Use real failure-domain placement; zone-aware rollouts require the pinned chart's supported rollout controller. Optional bloom/pattern/caches stay disabled unless measured and qualified. Native OTLP HTTP, structured metadata and a small index-label allowlist. |
| Tempo | Distributed current architecture with redundant distributor/query serving, partition-owned live stores/block builders and supplied object storage. Keep metrics-generator disabled initially. No generic HPA scale-down of partition owners: drain using the pinned supported procedure and monitor durable consumer lag. |
| Kafka/Strimzi | Separate three-controller/three-broker node pools, persistent disks, replication three, minimum ISR two and producer acknowledgments from all ISR. Dedicated precreated Tempo topic, no log compaction, explicit message-size limit and least-privilege TLS authentication. Start with 24-hour topic retention; increase to exceed outage plus catch-up/replay windows. Kafka is for the optional Tempo bundle, not a new application queue. |
| Grafana | Two or more replicas, common configured URL/authentication and independent CNPG PostgreSQL metadata cluster (one primary/two standbys), separately scoped credentials, backups and key recovery. Do not share the application/Temporal database authority. Grafana Live features are outside the baseline. |
| Alerting and watchers | Grafana Alerting HA peers and declared contact points, duplicate-tolerant notifications; independently hosted total-pipeline watchdog. Keep operator lifecycle and ownership explicit for CNPG, Strimzi and any Loki rollout controller. |

Defaults for the owned self-hosted bundle are 30/14/7 days for metrics/logs/traces, explicitly named `defaults.self_hosted_retention_days` in the catalog. External mode records the actual operator/provider retention instead; exporter settings cannot change remote storage retention. The selected Nebius profile requires 14-day initial history, documents 14-day log retention, records conflicting metric-retention sources, and leaves trace retention unknown until qualified. Resolve each selected dataset/resolution against the requirement; see the provider-specific evidence register. Retention policies cover sensitive structured metadata and enforce deletion/recovery constraints. Object storage failure, Kafka quorum loss, database failover, storage-node loss, compactor delay and query degradation each have separate dashboards and runbooks. Telemetry is bounded-loss, and replication alone is not a zero-RPO claim.

Platform/operations owns collectors, bundle lifecycle, capacity and incident response; each application owner owns instrumentation correctness. Integration/security owns MCP scope and data classification. The release owner pins compatible SDKs, Collector components, charts, databases, plugins, query mappings, MCP schemas and dashboard/alert assets, including signatures and third-party licenses.

## Five-boundary custody

Generic dashboards, alert templates and mapping code are public product source.
Environment-bound dashboard/provisioning exports are desired configuration in
private deployment Git or protected runtime configuration; export-only never
means public. Metrics/logs/traces, collector queues, backend WAL and quarantined
buffered records remain protected telemetry. Optional Grafana control metadata
uses the separate `observability_db` classification/owner, not `application_db`.
Public OCI packaging of generic observability assets follows the fifth registry
boundary; bound dashboards, telemetry and Grafana credentials never enter it.
All backup copies inherit source custody and recovery restrictions.

Reusable data-source, alert-contact and authentication credentials, including
reversibly encrypted copies, must remain in protected credential custody. Grafana
supports encrypted secure JSON settings for data-source passwords/keys; ordinary
Secret-to-file/API delivery does not establish compliance with the PostgreSQL
boundary. [Grafana provisioning](https://grafana.com/docs/grafana/latest/administration/provisioning/#secure-json-data)

Q-OBSERVABILITY and OBS-12/OBS-14 must inspect the exact Grafana/plugin/authentication
composition and its metadata database, provisioning output and backups for final
credential custody. No compliant implementation is established here. A composition
that persists reusable credentials in the metadata database remains unqualified
and disabled until it has a verified compliant delivery path or an explicitly
approved design change. Encryption alone is not an exception. External-default
telemetry remains independently qualified; do not silently enable a self-hosted
or managed profile to bypass this requirement.

## Qualification and delivery

OBS-01–OBS-16 in the acceptance catalog are runtime gates and remain `not-run`. Static schemas/fixtures cannot certify ingestion, authorization, dashboard queries, HA or performance. Before each trial, freeze target, versions, workload, numeric bounds, fixture setup, product-owned workflow and independent oracle; preserve interventions and failed attempts.

Deliver the common schema/privacy/instrumentation foundation with W-01, prove external ingestion and a complete API metric/log/trace/dashboard slice with W-02, extend component-specific instrumentation with W-03–W-07, then qualify the optional bundle and operational handoff in W-08. External mode must pass without installing optional backend dependencies. Each component's delivery is incomplete until its signal and dashboard contract is implemented and exercised.

Required fault trials include unreachable backends, authentication/revocation, OTLP partial rejection, full queues/disk, gateway restart/volume loss, destination change with backlog, forged task attributes, Temporal replay, abrupt task death, duplicate scrapes/logs, cross-source MCP attacks, provisioning collisions/rollback, Grafana/Kafka/database/backend node loss, upgrade/drain, backup restore, end-to-end canaries and measured overhead/cardinality under N−1 capacity. Rollback restores only the prior qualified configuration/assets; it preserves queue identity, source authority and backend-supported schema/storage compatibility.

## Coordinator and workspace measurements

C-20 emits separate aep_coordinator_sessions and aep_workspace_occupancy gauges from authoritative lease/containment records, including waiting, draining, recovering and unknown states. SDK event IDs are protected correlation only; public REST/SSE retains application IDs. The agents dashboard and capacity alerts expose both ceilings. SDK tracing export is disabled in the initial profile; use existing sanitized OTel instrumentation and never export prompts, raw patches, credentials or opaque reasoning. Missing signals are unknown, never zero occupancy.

## Distributed Run and extension signals

Expose bounded workload-class and outcome labels for active agents, outstanding model
requests, workspaces, draining/unknown reservations, task-group queue time, provider
throttling, integration conflicts, extension build/test failures and checkpoint adoption.
Keep Run/task/installation IDs in authorized traces and audit records, never unbounded
metric labels. Tenant governance sees rollout counts without project evidence. Correlate
alerts with the [Run recovery](distributed-agent-runs.md) and [extension lifecycle](hosted-extensions.md)
contracts; a missing signal never proves cleanup or release of capacity.

## Dedicated runtime accounting

Edition 1.30 keeps admitted task/session occupancy separate from controller-owned
C-21 Pod occupancy, C-33 workspaces and in-flight model calls. Export bounded
controller-shard aggregates for starting, active, draining and unknown runtime
Pods; do not introduce per-Run or per-task metric labels. Checkpointed waiting Runs
can retain a durable session while owning no Pod. Lease loss never releases an
unreconciled resource reservation. Include Pod churn/startup delay, admission
blocking, provider grant revocation and aggregate budget pressure in operations
views. Runtime instrumentation and alert qualification remain not-run.

## Prompt-cache evidence

[Prompt-cache accounting](prompt-prefix-caching.md#usage-billing-and-observability)
uses provider-reported disjoint token classes and protected receipts. Extend the
existing model usage metric with bounded `usage_class` values; distinguish reported
from estimated `accounting_kind`. Aggregate cache reads over total input using
validated receipts, never by summing total and component series. Missing usage
has no zero sample; expose its count through bounded outcomes. Correlate approved
profile/option revisions in authorized accounting views, not high-cardinality
metric labels. PC-09–PC-12 require full-context accounting, cost per accepted task,
first-token latency and conservative unknown-spend behavior.

## Agent authoring attribution — edition 1.41

Record configuration checks, activation and install/selection subreceipts as
separate outcomes. Safe audit events attribute model calls, normalized usage and
results to the admitted model binding ID/digest. ModelReceipt.execution_scope
requires a binding for Run inference and null for separately owned service
inference. Trusted task admission supplies the binding; never accept arbitrary
caller attribution. IDs remain in authorized traces/audit, not metric labels.
No credentials, private reference contents or tool payloads enter these events.
Configuration validation, synthetic test, real test and independent verification
remain distinct statuses; ACR static fixtures pass no runtime gate.
