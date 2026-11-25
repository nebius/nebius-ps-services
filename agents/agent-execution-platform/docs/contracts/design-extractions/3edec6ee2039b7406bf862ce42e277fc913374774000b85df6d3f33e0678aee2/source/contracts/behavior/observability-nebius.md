# Nebius observability deployment and investigation

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

This is the selected Nebius deployment profile for the [observability contract](observability.md), approved in edition 1.18. It is a specification, not an installed service. The [catalog](../observability.json) registers `nebius-managed-v1`, its exporters, four query datasets and the restricted diagnostic route. All runtime qualification remains `not-run`; application delivery remains `not-started`. Generic external deployments and the explicitly selected self-hosted option remain supported designs, without automatic fallback or compatibility aliases.

## Selected composition and ownership

| Responsibility | Selected owner and behavior |
| --- | --- |
| Product instrumentation | Application owners use the existing upstream OpenTelemetry SDKs, domain metrics and sanitized spans. Preserve the OpenAI Agents SDK, Temporal and current context/effect ownership. Native SDK trace export remains disabled. |
| Collection and export | Platform operations owns node collection, singleton/leader-owned cluster collection and replicated export gateways with bounded per-destination buffers. Existing qualified platform collection replaces overlapping scrapes; one owner collects each signal. |
| Telemetry storage | Nebius-managed metrics, logs and traces. The initial deployment installs no VictoriaMetrics, Loki, Tempo, Kafka or backend database. |
| Grafana and alerts | An independently operated external Grafana instance and the existing independent watchdog. Nebius-managed storage is not a promise that Nebius hosts or operates Grafana. Platform operations owns Grafana availability, configuration, credentials and upgrades. |
| Target collection | The environment owner supplies authorized collection and export, using the Nebius MK8s agent or a qualified existing collector. Missing telemetry is a collection gap; an investigator does not install collectors or change a target to satisfy a read task. |
| Target investigation | Integration/security owners bind the connection, read identity, source scope, requester/case authority, query limits and output audience. The model receives only typed tools and authorized observations. |
| Evidence and audit | Existing protected case-evidence and authorization/effect stores retain their own ownership and lifecycle. Telemetry retention is not audit retention. |

Both the support system and target environments may export to Nebius. Keep the product destination separate from customer/environment security domains, with independent principals, source/data-source identities, grants, budgets and retention. Use existing customer projects/tenants where appropriate; do not pool unrelated customer data into the product telemetry project. Logical names or dashboard folders alone do not establish backend isolation. Independently prove effective project and resource denial before enabling a connection. Cross-project trace navigation does not grant authority to follow a link.

The initial history requirement is **14 days**. The Nebius limits page documents 14-day metrics and log retention, but monitoring-agent documentation gives a different metric history. Resolve that [dataset-specific discrepancy](../research/observability-evidence.md#retention-source-discrepancy--29-october-2026) before claiming supported retention. Trace retention is unresolved in the reviewed sources. The catalog records it as `null`, not a guessed duration. Every selected deployment declaration must meet the 14-day history requirement; known metric/log retention must also match the provider record. A concrete trace-retention declaration requires independently retained provider/operator evidence before activation. The synthetic fixtures deliberately assume a duration only to exercise local shape and reference checks. The optional owned bundle retains its separate 30/14/7-day defaults under `defaults.self_hosted_retention_days`.

## Explicit export and read profiles

Applications continue to send portable telemetry to their collectors. Provider-specific protocols and credentials are confined to export gateways. `ObservabilityProfile.provider_binding` selects the registered profile and private `project_id`/`region_id`; it is destination configuration, not a requester identity or proof of authorization. The compiler resolves endpoint templates against that binding, uses protected `SecretRef` delivery and rejects mixed providers or the wrong project/region/path.

| Signal | Export profile and protocol | Authentication contract |
| --- | --- | --- |
| Metrics | `nebius-metrics-write-v1`; Prometheus remote write to the regional Monitoring writer | Bearer static key for Observability; project in the endpoint path. |
| Logs | `nebius-logs-write-v1`; OTLP/gRPC over TLS to the regional Logging writer | The documented pinned Collector example uses the raw static-key value in `Authorization` and a `project-id` header. Do not substitute the trace header or blindly prefix Bearer. |
| Traces | `nebius-traces-write-v1`; OTLP/gRPC over TLS to the regional Tracing writer | Bearer static key and `iam-container` project metadata; no HTTP `/v1/traces` suffix. |

The catalog's endpoint templates are public vendor endpoints with placeholders. Writer templates preserve region and, for metrics, project; read templates preserve project. Attribute/index substitutions, unknown fields, formatting and missing scope fields reject. Actual deployment identifiers and credential references remain private settings. Header values are assembled only by trusted collectors from the protected binding; the model never supplies them. Every exporter ID must resolve to the registered signal/protocol/authentication profile. Nebius exporters require the service's application-credential reference; a TLS client certificate alone cannot satisfy static-key authentication. Generic external HTTP, gRPC and metrics remote-write profiles remain explicitly registered and may use separately qualified binding identities; none is a Nebius fallback.

Register these read datasets independently:

| Query profile | Grafana plugin | Purpose and limits |
| --- | --- | --- |
| `nebius-metrics-user-read-v1` | Prometheus | Product and target application/exporter metrics ingested by the customer; the ordinary project Prometheus path. Required product metrics source. |
| `nebius-metrics-provider-read-v1` | Prometheus | Provider-emitted resource metrics; the separate `service-provider/prometheus` path. Optional additional platform source, never a replacement for product metrics. |
| `nebius-logs-read-v1` | Loki | Registered Nebius LogQL subset, mandatory `__bucket__`, qualified field/line filters and explicit result limits. |
| `nebius-traces-read-v1` | Tempo | Registered Nebius TraceQL subset: qualified basic attribute/duration/regex searches and trace-ID retrieval. Structural operators, pipeline functions and trace-derived metrics remain disabled. |

Generic Loki/Tempo profiles do not qualify Nebius semantics. LogQL functions such as `bytes_rate`, `bytes_over_time`, `absent_over_time`, `sort`, `sort_desc`, `without`, `vector` and `approx_topk` are unsupported by the reviewed service. Additional aggregation restrictions remain in the [research evidence](../research/observability-evidence.md#nebius-profile-evidence--28-october-2026). The required bucket defaults to `default` for user-ingested logs; provider buckets require their own granted purpose. Audit buckets are excluded unless an explicit audit capability grants access.

Read authentication differs from ingestion: the documented Grafana provider/custom-metrics and log sources use the raw static key in `Authorization`; the trace source uses Bearer. Validate this per registered read profile, independently of the writer profile, and retain credential mediation/custody qualification.

Before enabling any panel or rule, translate its canonical signal mapping to the selected provider profile and execute the actual query against the pinned plugin/API combination. Existing generic dashboard templates are specifications, not already compatible Nebius dashboards. SLO and absence alerts use qualified metrics queries and the independent watchdog; do not translate them into unsupported log aggregations. Nebius's built-in resource alerts do not replace application SLO alerting.

## Target connection and task authorization

Follow the existing [connection lifecycle](administration-and-connections.md) and [task authority](task-permissions-and-sandboxing.md); do not create a second credential or approval owner.

1. The environment owner registers the exact target/project/region, sources, data-source UIDs, allowed signals/resources and protected credential references. Collection/export authority is separate from diagnostic read authority. Already-collected telemetry requires no Kubernetes administrator role or kubeconfig.
2. Bind a dedicated query principal. Prefer verified project-scoped custom groups over default tenant-wide groups. Static keys are service-specific credentials, not automatically short-lived or narrowly resource-scoped capabilities. Keep expiry, rotation and revocation under the existing credential owner.
3. Resolve requester entitlement, case-service policy, task approval and output audience. Effective access is upstream rights intersected with credential/configured-source scope, current requester/case rights, bounded task authority and audience rights. An administrator's cloud grant does not grant every support user access.
4. Admit a finite read capability with target, signal, time-window and resource bounds, expiry, budgets and cancellation. Reuse matching authority; new scope follows the existing delta-approval flow. Do not demand confirmation for each already-authorized query.
5. The trusted gateway resolves each source/data-source UID to one registered backend profile and target scope. `TelemetryQueryPolicy.backend_profile_ids` constrains the registered provider set; it does not replace that per-source resolution. The gateway enforces selectors throughout parsed expressions/subqueries or registered typed templates before retrieval, including discovery, counts, trace IDs and linked evidence.
6. Use the privately hosted official Grafana MCP with the exact pinned read-tool allowlist. Disable writes, generic APIs, raw SQL, rendering/export and assistant delegation. Do not substitute browser automation, alternate credentials, another provider or a different source after denial.
7. Recheck access at every query and before evidence reuse/disclosure. Revocation fences subsequent reads and derived evidence; cache invalidation and denial records follow existing owners. Secrets remain outside model context, workspace files and product telemetry.

Grafana Viewer and dashboard/folder visibility are insufficient isolation. Use qualified data-source permissions or isolated organizations plus the trusted gateway and backend controls. If the backend cannot enforce a requested namespace/resource boundary, the capability stays disabled for that scope; do not retrieve broader data and claim post-filtering established authorization. The reviewed Nebius log pages differ on selector coverage, so resource filtering requires a real adversarial qualification trial.

The documented custom-metrics read guidance specifies `editor`, unlike the general metrics `viewer` guidance. Qualify the minimum read-only grant and resolve the conflict with the provider. Failure is a blocked read capability, never permission to grant editor or reuse an ingestion credential. A successful login or health probe is not proof of least privilege.

## Investigation and evidence behavior

The default investigation begins with authorized signal discovery and a coarse time series, narrows anomalous intervals, compares workload throughput/latency with resource signals, and then retrieves relevant logs/traces. Use deterministic unit conversion, counter-reset handling and histogram aggregation; do not average percentiles or interpret missing values as zero. Preserve population, timestamps, step, aggregation and sampling when comparing periods. Explain correlation and alternatives before proposing a causal conclusion.

The existing bounded investigator chooses follow-up tools within the task's remaining budgets. Authorization, arithmetic, retries, scheduling and evidence custody stay deterministic. A fixed report workflow may summarize results with a direct model call; no additional agent topology, model provider, memory system or AI observability platform is selected.

Each query is bounded by deadline, concurrency, time window, resolution, result bytes/rows/series and qualified backend cost controls. The 14-day history is a lookback requirement, not permission for one enormous request. Split/coarsen ranges within the total task budget; refuse impossible requests rather than silently omitting data. Nebius currently documents 3,000 series, 10,000 points per series, 1,000,000 processed samples and 500,000 aggregated samples per metrics request, and 1,000 returned log rows. Operator limits must be stricter where required. Do not claim a client timeout or output cap bounds remote scanned bytes; a hard scan/cost requirement needs enforceable backend evidence or that query capability remains disabled.

Return `DiagnosticObservation` with source/profile/target, interval, retrieval time, statistic/unit/population, freshness, coverage, sampling, truncation and protected evidence references. Typed `quality` distinguishes `empty`, `denied` and `missing_collection` with null values from an actually measured zero, stale/partial results, failures and not-examined outcomes. Expired history is unavailable with an explicit retention limitation; it is not proof of an empty source. Truncated results cannot claim complete coverage or emptiness. Treat log text as untrusted data. Raw results never enter product telemetry; only bounded query latency, result category and protected correlations do. Evidence retained beyond the telemetry window remains governed by its own purpose, retention, deletion and current entitlement.

## Qualification, rollout and recovery

The selected provider profile requires all eight catalog gates: three-signal delivery, read-only custom-metrics access, project isolation, restricted query semantics, query-budget enforcement, trace retention, Grafana credential custody and production support. Bind evidence to the exact deployment, provider/plugin/MCP/instrumentation release, scopes and configuration digest. Catalog status remains `not-run`; a configuration field or local fixture cannot mark a gate passed.

Grafana must satisfy the existing [credential custody rule](observability.md#five-boundary-custody): no reusable data-source/contact credentials, including reversible ciphertext, in metadata PostgreSQL or backups. Evaluate a trusted credential-mediated connection against the actual plugin and persistence behavior. If it cannot meet the rule, keep that composition disabled and return a design conflict; do not silently relax custody or treat Secret-to-file delivery as proof.

Delivery order:

1. W-01 registers the provider profiles, schema checks, protected bindings and instrumentation policy. Retain 30-second metric collection, parent-based 10% sampling, bounded labels and source-side minimization.
2. W-02 proves one API/workflow/service-effect metric/log/trace/dashboard/alert path using real implemented components and independent readback. Extend component coverage in its owning W-03–W-07 packages.
3. W-06 proves one target connection and investigation through the actual gateway/MCP before expanding sources. Permission, malicious-log, revoked-access, unsupported-query and partial-result trials are mandatory.
4. W-08 closes applicable OBS and Q-OBSERVABILITY gates, including backend outage/full queues, source change with backlog, workload/retention limits, actual Grafana credential persistence and cluster-loss alert usefulness. Resolve preview support, residency and service commitments before production activation.

Telemetry failures remain bounded degradation: preserve source/destination queue identity, expose dropped/late signals, and never block ordinary case work indefinitely or relax audit/evidence durability. A runtime outage of an already qualified provider is not a configuration-qualification failure. Rollback restores only a previously qualified configuration and cannot restore revoked access, redirect backlog to another project or install a fallback backend. Refer to the [Nebius runbook](observability-runbooks.md#nebius-managed-telemetry-and-target-investigation).

Revisit self-hosted storage only for a demonstrated retention, residency, isolation or query requirement that the managed profile cannot satisfy, with an explicit operating owner and new capacity assessment. The current worker/storage plan excludes that bundle. No cloud resource, IAM grant, credential, collector or Grafana instance is provisioned by these design updates.

## Workload federation boundary

[SDK workload federation](nebius-workload-identity.md) applies to separately
qualified IAM control-plane calls. The signal export/read profiles above still
require their documented service-specific static keys and exact header formats;
do not replace them with IAM access tokens on the strength of a successful STS
exchange. A future bearer-enabled endpoint profile needs new primary evidence,
typed profile alignment and live read/write denial tests. Credential refresh,
Grafana custody, separate exporter/query/provisioner identities and project scope
remain mandatory. Authentication health telemetry contains metadata only.
