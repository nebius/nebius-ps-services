# Troubleshooting method, routing and specialist roles

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Normative extension of [agent execution](agent-execution-and-skills.md) for the **AI Support Agent subsystem**. The [domain schema](../schemas/domain.schema.json), [support role catalog](../../support-agent-skills/catalog.json) and [TASK protocol](../protocols.json) own its typed boundaries. [Research and provenance](../research/troubleshooting-evidence.md) explains the evidence and alternatives. This is selected design and instruction content; runtime delivery remains not started.

Support routing, Case context, diagnostic profiles and support result schemas below apply to this subsystem's roles. The optional core [built-in Troubleshooter](builtin-specialist-agents.md) uses the shared evidence discipline through its own template/result contract and does not require a support Case, catalog role or bundle.

## Contents

- [Outcome and workload contract](#outcome-and-workload-contract)
- [Routing and diagnostic hierarchy](#routing-and-diagnostic-hierarchy)
- [Roles at spawn](#roles-at-spawn)
- [Shared investigation loop](#shared-investigation-loop)
- [Evidence and measurement discipline](#evidence-and-measurement-discipline)
- [Domain procedures](#domain-procedures)
- [Technology-fit assessment](#technology-fit-assessment)
- [Experiments, remediation and independent proof](#experiments-remediation-and-independent-proof)
- [Referrals, budgets and durable state](#referrals-budgets-and-durable-state)
- [Evaluation, rollout and implementation handoff](#evaluation-rollout-and-implementation-handoff)
- [Case-intent dispatch](#case-intent-dispatch)

## Outcome and workload contract

Troubleshooting is the central capability of the AI Support Agent subsystem. An investigation must explain the user's observed failure or performance gap, identify the narrowest supported causal boundary, and provide a permitted remedy or a precise next measurement. An evidence gap is a valid outcome; an unsupported root-cause or resolution claim is not.

The primary workload is interactive, asynchronous fault diagnosis and performance regression analysis for general, compute, storage, network and GPU problems. Kubernetes and workload specialists remain complementary scopes. Capacity planning, optimization without a regression, documentation answers and code repair are distinct intents; triage does not manufacture an incident to handle them. Optimization still uses a measured objective and the same experiment safeguards. Domain owners curate procedures and expert-labelled cases; the agent platform owner owns routing and prompt assembly; the workflow owner owns admission and progression; site owners own diagnostic adapters; the verification owner owns outcome checks.

Freeze a versioned `DiagnosticContext` before claiming a diagnosis:

- User-visible operation, expected versus observed behavior, impact and intent; distinguish reported attribution from an observation.
- Authorized target IDs, environment (`production`, `nonproduction`, `unknown`), affected and unaffected scope, incident window and baseline evidence. Unknown identity or permission blocks target access; absent optional metrics need not block useful analysis.
- Target kind (`infrastructure`, `code`, `mixed`, `unknown`), system layer and candidate limiting mechanisms. These are independent axes, not a single CPU/network/GPU label.
- Workload and load: input sizes/distribution, concurrency, request or batch size, precision, read/write mix, job/rank/node count as applicable; software/artifact/configuration versions and topology references.
- Metric definitions, units, aggregation, measurement boundaries, comparison population, baseline/current values or explicit missingness, and independent acceptance criteria. No universal utilization, latency or bandwidth threshold is assumed.
- Changes already made, mitigation/intervention history, access/coverage limits and decision-changing missing facts.

Ask only for facts that change authority, interpretation or the next useful check. Begin with available evidence; do not turn intake into a mandatory exhaustive questionnaire. Each material objective, target or workload change creates a new context revision; old observations remain historically valid but may cease to support current conclusions.

## Routing and diagnostic hierarchy

`RoutingResult.status` is `proposed`, `needs_input` or `blocked`. Only `proposed` supplies a workload-valid result eligible for admission. Diagnostic requests require complete diagnostic context/domain routing; knowledge requests deliberately have no incident context; code repair requires its frozen proof basis. Missing decisive diagnostic identity/window or any required authority returns explicit missing facts and reason; an optional route hint is non-admitting. Never invent an incident interval to satisfy the schema. A partial prompt can still yield useful analysis or a focused input request. Recovery generation uses the same opaque string fence as the task Binding.

The case workflow owns a bounded, tool-free pre-launch classification Activity. It constructs `RoutingInput` from authenticated case/objective state, an immutable untrusted input artifact, authorized target/evidence IDs, current grant/catalog/policy identities and a reserved case model budget/deadline. It submits `ServiceModelRequest` through the existing gateway's workload-only model-control route, binding the admitted case and original routing request to its reservation, immutable input digest and receipt. It loads the signed `support-triage` procedure into this direct model call; no specialist pod, target tools or `TaskLaunch` is needed. The result is the workload-discriminated RoutingResult. Admission checks request identity, evidence/target subsets, current authority and the sole catalog, plus matching reserved context IDs/revisions only for diagnosis. Reserved RoutingInput context IDs are unused for nonincident outcomes and do not assert an incident. It commits a workload-discriminated RoutingReceipt before launch: diagnostic receipts carry context, knowledge receipts select knowledge-researcher with null context, and repair receipts select code-fixer with the verified repair basis. All receipts bind the full RoutingResult digest, policy/catalog and request; TaskLaunch may retain a non-diagnostic routing_decision_id while only diagnostic launches carry diagnostic_context. Unknown required identity yields an input request, not an invented target. Retries reuse the request and reservation; changed bytes conflict. In-task triage instead revises the investigation or returns a `DiagnosticReferral` inside `DiagnosticTaskResult`; it cannot overwrite the launch route.

Routing has two parts: a bounded model operation proposes a typed `RoutingProposal`; deterministic admission validates it and selects a catalog role under current grants. Model confidence, prompt keywords and ticket tags cannot authorize a role or establish a cause. Routing confidence is measured in evaluation, not treated as a calibrated probability supplied by the model.

| Initial request/evidence | Initial primary role | Required caution |
| --- | --- | --- |
| “Everything is slow”, undefined bottleneck, several equally plausible domains | `general-troubleshooter` | Characterize the critical path and ask a discriminating question before fan-out. |
| CPU throttling, run queues, host memory/NUMA, scheduler wait | `compute-troubleshooter` | CPU percentage alone does not prove compute saturation. |
| Filesystem, block/object storage, I/O latency or metadata operations | `storage-troubleshooter` | Separate application queue, cache, client/network and service/device time. |
| Connection, DNS, transport, NIC, fabric or specifically requested network investigation | `network-troubleshooter` | The role investigates the reported network boundary; the cause remains open. |
| GPU kernel/step performance, CUDA execution, GPU memory or collective performance | `gpu-troubleshooter` | Low utilization and long collective spans can originate upstream or at another rank. |
| Kubernetes scheduling/control-plane/service configuration failure | `kubernetes-troubleshooter` | Infrastructure packaging does not make every application failure Kubernetes-owned. |
| Training/inference pipeline or distributed workload strategy | `workload-troubleshooter` | Refer bounded hardware or transport questions to the corresponding specialist. |

Trusted structured selectors may choose an allowed domain directly; free text is classified with cited prompt/evidence reasons. When several domains are plausible without a dominant scoped question, select general. When identity/authority is insufficient, return `needs_input` or `blocked`; never guess a target. If a requested specialist or capability is disabled, report that limitation. A permitted general analysis may be separately admitted, but must not be described as that specialist having run.

Logical narrowing is **domain → target surface → execution path/layer → mechanism → technology/version → discriminating test**. It is revisable rather than a rigid tree. A profile can skip irrelevant layers when strong evidence already localizes the problem; contradiction reopens the earlier boundary. A role name describes responsibility, not a causal verdict.

The admission service resolves domain to exactly one catalog `diagnostic_profile.domain`, records the proposal, selected role, context revision, policy/catalog identities and reason in an immutable routing receipt, and binds it to `TaskLaunch`. Each diagnostic launch uses `DiagnosticTaskResult`; nonincident dispatch is defined in [Case-intent dispatch](#case-intent-dispatch). No second routing table may independently map domain names to roles. The table above is explanatory and must agree with the catalog.

## Roles at spawn

The role catalog's `diagnostic_profile` is the authoritative role instruction source: mission, domain, scope boundaries, required input/output definitions and method version. A role is not merely “you are a network expert”. The trusted launcher compiles this source into a reviewed instruction template containing:

1. Shared product instructions: evidence discipline, trust boundaries, completion limits and stop rules.
2. Exact role ID, catalog/bundle digest, mission, scope and exclusions; role-specific mandatory skills and reference closure.
3. Validated task context: objective/context revision, assigned question and success criteria, target/workload/technology, eligible evidence and rejected/remaining hypotheses.
4. Effective capability manifest, denied scope, remaining root budget/deadline, cancellation generation, delegation mode and expected result schema.

The instruction template and rendered role instructions have recorded digests. Role fields are trusted signed release content; case text, repository instructions, retrieved documents, tool observations and child findings are labelled data. Never concatenate these sources into an elevated instruction field. The trusted compiler keeps signed role instructions separate from lower-trust task/source data and binds exact bytes in prepared input. Missing required instructions fails dispatch. The role ID alone does not establish inclusion or behavior.

Signed role/skill/reference closure is compiled into the full model request; the owned runtime does not depend on App Server skill-input APIs.

All troubleshooting roles can coordinate when admitted as root. At depth one they are leaf investigators: the server removes child-request authority even though orchestration guidance is present. `repository-read` is a maximum optional capability for code/mixed targets, not an automatic checkout, script execution right or source entitlement. Compile it only for an authorized immutable repository snapshot; an infrastructure-only task need not have source access. Specialist roles remain read-only; proven code repair goes to the existing `code-fixer` workflow and independent review.

## Shared investigation loop

| Stage | Required reasoning and output | Exit or next decision |
| --- | --- | --- |
| Characterize | Freeze the symptom, workload, comparable baseline and observable oracle. Decompose user-visible elapsed time and affected scope. | Missing decisive fact → input request; otherwise localize. |
| Model | Sketch the actual request/data/control path and immediate dependencies. Screen relevant resources for utilization, saturation and errors; inspect execution and wait time. | Select the highest-value boundary; do not survey every subsystem by default. |
| Hypothesize | Record falsifiable explanations, supporting and contradicting evidence, predicted observation and falsifier. Avoid an artificial minimum hypothesis count. | Choose the smallest affordable observation that can change the decision. |
| Observe/propose | Collect existing evidence or submit a registered experiment proposal. Record effects, uncertainty and scope. | Denied/failed/empty/incomplete is not a healthy result. |
| Update | Eliminate or revise explanations and locate the first demonstrated divergence, initiating fault, contributors and downstream symptoms. | Continue, refer a bounded question, request evidence, or stop. |
| Assess technology | Check algorithm, library, configuration, layout, precision, concurrency and distribution against actual version/hardware/workload. | A supported improvement is a candidate for comparison, not an automatic fix. |
| Recommend | Produce the narrowest causal-owner remedy, alternatives, risks and independent oracle. | Propose an action or submit diagnosis for independent verification. |

This is a bounded agent loop because observations determine the next diagnostic question. Authentication, routing admission, evidence eligibility, arithmetic, budget checks, action execution, persistence and closure remain deterministic. Temporal runs known phases and waits; it does not implement a second model planner. A standalone classifier is a direct model call; the case workflow is a deterministic AI workflow.

Use a `Hypothesis` ledger with status, evidence references, prediction/falsifier and next check. Keep only decision-relevant concise rationale, never hidden chain-of-thought. After three completed observations that neither discriminate hypotheses nor narrow scope, propose a new localization technique or stop with the evidence gap. This is a selected anti-thrashing ceiling, subject to evaluation; it never resets budget. Repeated samples are valid when required by an explicit variability/intermittency measurement plan.

## Evidence and measurement discipline

`DiagnosticObservation` records source/tool revision, target, incident interval, collection time, units/statistic/population, value or missingness, completeness, clock uncertainty, artifact/configuration identity, provenance and effect classification. It references governed evidence; it does not replace source ACLs, denial epochs or retention. Persist large traces/profiles in protected object storage with bounded references.

Distinguish complete observations (including negative findings), partial/truncated, unavailable, stale, failed, not examined and clock-uncertain evidence. Missing data is never zero. Counter resets/wrap and changed labels invalidate naive deltas. Derived rates carry source interval and denominator. Do not average percentiles; aggregate compatible histogram buckets or raw samples. Correlation requires aligned windows and identity; causal ordering across hosts requires sufficient clock bounds. An off-CPU wait or hot frame localizes time, not necessarily its causal owner.

Start with user-visible latency/throughput/errors and resource USE signals; select traces, profiles or controlled experiments only to answer a remaining question. Telemetry collectors report facts and coverage. Grafana/MCP connectivity does not prove topology coverage, instrument correctness, a kernel cause or the ability to execute a benchmark.

## Domain procedures

The common method lives in `support-diagnosis`. General, compute, network, storage and GPU procedures are separate discoverable skills with focused references; Kubernetes/workload use their existing overlays. Mandatory dependencies are resolved by the signed bundle, not fetched from a case. Domain-specific procedures must distinguish resource limitation, implementation inefficiency, technology mismatch and interaction with another subsystem; multiple categories may apply.

### Network measurements

Record endpoints, namespaces, direction, route/fabric, transport, message/packet size, concurrency and the actual phase measured. Compare matching paths and workload intervals.

| Layer | Measurements and interpretation limits |
| --- | --- |
| User/application | Completed useful bytes/s, requests/s, transfer or collective time and p50/p95/p99 latency, errors; payload goodput differs from NIC line-rate throughput. |
| Client/code | DNS, pool wait, connect, TLS, server wait, serialization, retries, request fan-out, event-loop/CPU waits; do not add overlapping asynchronous spans as serial elapsed time. |
| Transport | RTT distribution, retransmission deltas/rates and denominator, loss observations, congestion/receive-window limitation, connection failures, BDP where applicable. ICMP RTT is not application latency or a full path-health test. |
| NIC/host | RX/TX bytes and packets by direction, link rate, errors/drops, queue occupancy, interrupt/softirq and CPU pressure, RSS/affinity, PCIe/NUMA path. Offloads affect observed packet sizes/counters. |
| Fabric | Port/queue utilization, queue drops, ECN marks, congestion notifications, PFC pause duration/rate, path imbalance where available. ECN/PFC activity alone does not prove harmful loss or a fabric fault. |
| RDMA/collectives | Actual transport/rail, message size, ranks, topology, algorithm and bus bandwidth definitions, retries/completions and rank skew. Do not compare NCCL bus bandwidth directly with application bytes/s or NIC counters. |
| Physical/virtual path | Negotiated speed/width, link state, physical errors, topology and route changes; virtual overlays and provider visibility limits must be stated. |

The minimum useful baseline is workload goodput/latency plus per-direction throughput, path RTT, reset-aware errors/retransmits, and link state/rate over the same window. Add queues/ECN/PFC/RDMA only when supported and relevant. Dashboard availability is coverage, not a universal requirement for starting diagnosis. Do not infer one-way latency without clock synchronization or loss from every retransmission.

For infrastructure, localize endpoint → host/NIC → path/fabric and compare a known healthy peer under matched load. For code, start with the critical path and distinguish client queueing, serialization, connection reuse, concurrency/backpressure, transport and server response. A client pool bottleneck belongs to the client owner even when the reported symptom says “network”. Existing topology and transport evidence precede synthetic load. RFC 2544 overload testing is unsuitable for a production path; no generic throughput test is automatically authorized. [TCP testing framework](https://datatracker.ietf.org/doc/html/rfc6349), [production-network warning](https://datatracker.ietf.org/doc/html/rfc6815).

### Compute, storage and GPU boundaries

Compute: separate on-CPU execution from runnable delay and blocked time; inspect quota/throttling, per-core imbalance, steal where meaningful, memory capacity/reclaim/page faults, NUMA locality and bandwidth. A host-wide idle percentage can hide a throttled container or saturated single thread. Profiling decides whether the causal owner is algorithm/runtime, scheduling or hardware; a high utilization reading alone does not.

Storage: characterize request size, random/sequential access, read/write and sync/durability semantics, concurrency/queue depth, cache state and dataset size. Split application queue, client/filesystem, network, service/device and backend wait. Compare IOPS, bytes/s and latency only under equivalent workload conditions; achieved queue depth can differ from requested depth. A fast page-cache read is not device throughput; read-only load can still change cache and contention. Never benchmark a production block device or flush caches based on diagnosis authority. [fio measurement controls](https://fio.readthedocs.io/en/latest/fio_doc.html).

GPU: screen incident-aligned passive health, power/thermal/clock-event and PCIe/NVLink evidence when the hypothesis warrants it; no reset or active diagnostic follows from read authority. Inspect workload timeline before selecting kernels for detailed profiling. Separate input starvation, CPU/launch gaps, allocation/synchronization, transfers, GPU kernels and collectives. For a localized kernel inspect shape/dtype/layout, actual selected implementation, memory traffic, arithmetic intensity, relevant compute/memory ceilings, occupancy and stalls. High occupancy is not the objective. For distributed jobs inspect rank skew, overlap, collective message sizes and GPU–NIC topology before blaming the fabric. Small/irregular GEMMs may need different batching or algorithm choices; sharding, tiling, fusion and lower precision are hypotheses with correctness and communication costs, not universal prescriptions. [Nsight triage](https://docs.nvidia.com/nsight-compute/ComputeTriage/), [NCCL troubleshooting](https://docs.nvidia.com/deeplearning/nccl/user-guide/docs/troubleshooting.html).

## Technology-fit assessment

Every performance diagnosis records `TechnologyAssessment.status` as assessed, insufficient evidence or not applicable with a reason. Identify technology and exact installed version/build, workload/hardware applicability, documentation source/revision and a candidate hypothesis. If the version or applicable behavior cannot be established, request evidence and withhold version-specific commands/settings.

Compare the current approach with at least one plausible alternative when evidence suggests mismatch, keeping “retain current implementation” as a baseline. Evaluate end-to-end latency/throughput, correctness/numerical tolerance, memory, communication, concurrency, compatibility, operational complexity and cost per completed unit. Distinguish a supported configuration correction from an algorithm/library/architecture change. The latter produces a design handoff when it changes interfaces or ownership. Vendor best practices and historical incidents supply candidates, not observed improvement. No automatic dependency upgrade or technology replacement is authorized by this stage.

## Experiments, remediation and independent proof

`DiagnosticExperiment` is an untrusted proposal referencing the existing enabled `ActionTemplate.template_id` through `action_template_id` and the context revision. It includes a falsifiable question, controlled variable, baseline/control, predicted discriminating outcomes, target scope, load/duration/data-volume ceilings, measurement effects, abort conditions, cleanup and independent acceptance. Arbitrary shell strings, executable URLs or free-form tool names are never dispatch inputs. The effects domain validates `parameters` against the existing template's parameter schema and resolves current target state. A trusted normalizer creates one `ActionProposal`, binding the immutable experiment's canonical digest and context via `diagnostic_experiment`, exact template/version, parameters, target scope, precondition manifest and acceptance-criterion IDs. The proposal digest covers that experiment binding as well as existing proposal fields; the experiment digest covers all controls, ceilings, effects, abort/cleanup and verification criteria. The immutable experiment is available in the exact action review. Persist experiment → action → effect-receipt linkage in the same admission transaction; retries reuse it and changed bytes require a new proposal/approval. The executor must enforce the stricter experiment/template load, time and data limits and registered abort/cleanup checks. If a condition cannot be translated to an enforceable template parameter/precondition/criterion, deny execution and request a revised experiment. No parallel action registry or opaque unchecked command is introduced. Obtain the existing exact grant/approval and persist effect intent before execution.

Classify by actual effect: profiling can serialize/replay kernels; packet capture can expose payloads and consume CPU; debug logging changes timing; read benchmarks warm caches and compete for resources. Existing exported profiles may be read passively, but collecting a new one is a separately admitted action. Do not reuse profiler-instrumented wall time as the uninstrumented end-to-end baseline. [Nsight profiling effects](https://docs.nvidia.com/nsight-compute/ProfilingGuide/index.html).

Freeze representative inputs, implementation/driver/tool identities, environment/load/topology, warmup/compilation/cache policy, timing/synchronization, precision and correctness tolerances before comparison. Use repeated samples and uncertainty appropriate to workload variability; interleave or randomize candidates when drift matters. Predeclare practical improvement, regression and abort thresholds. Exclude warmup from steady-state results but report cold-start separately when it is the user objective. Validate end-to-end impact and new bottlenecks; a microbenchmark improvement alone cannot resolve an application incident.

Record observed facts, supported/inconclusive cause, proposed remediation, mitigation observed and verified resolution separately. A producer's `supported` diagnosis remains a proposal to the independent verifier. The verifier checks authoritative evidence and each frozen criterion; it cannot waive safety or create permission. An intervention outside the declared workflow contaminates affected proof, even when recovery was authorized. Replay from a known-good checkpoint before the first contaminated boundary or report mitigation/evidence limits. No forced production reproduction is required to claim a safely bounded diagnosis; absence of decisive causal evidence lowers the verdict rather than prompting unsafe tests.

## Referrals, budgets and durable state

Keep one root accountable for synthesis and lifecycle. A root specialist may request a bounded child in another domain; a leaf returns a `DiagnosticReferral` to its root. It cannot call agent-control to spawn grandchildren. Sequential refinement therefore stays within application depth one, concurrent-three and total-six limits. A referred child is a sibling under the original root, never a new root to reset limits.

Each referral carries context/objective revision, reason, requested domain and one question, next discriminating check, eliminated/remaining hypothesis IDs, contradictions, evidence and coverage references, denied scope and requested capability subset. Remaining budget/deadline is loaded from the root ledger at admission, never trusted from the child. Consult the ledger for an existing equivalent task before admitting another. The same `(context revision, domain, question, evidence-set digest)` cannot repeat without a new decision-relevant observation; retries reuse their existing delegation identity. Two domain reversals without new evidence cause root synthesis or unresolved escalation, not more fan-out.

Routing decisions, context revisions, hypothesis updates, experiment/action links and referral receipts extend application PostgreSQL task records; they are not another database or agent memory service. Updates use expected-version checks and immutable evidence references. Temporal owns scheduling and waits; the controller owns launch binding; domain transactions own receipts. On crash/retry, reload committed context, remaining budget, cancellation, current access and effect receipts. Reconcile any unknown test outcome before retrying it. Old epoch results cannot update the current ledger. Stop on sufficient evidence, missing authority, decisive input needs, exhausted budget, cancellation or expiry.

## Evaluation, rollout and implementation handoff

Acceptance cases `DG-01` onward in [acceptance.json](../acceptance.json) are runtime specifications. [Routing/quality scenarios](../../support-agent-skills/evals/troubleshooting-scenarios.json) provide synthetic inputs, a separate trusted harness/admission fixture contract and observable assertions; prompt/evidence fields never supply grants. The harness must materialize schema-valid contexts/launches and offline tool fixtures before execution assertions apply. Per-skill CSVs test discovery separately. Structural fixture passes do not prove routing or causal accuracy.

Before release, compare (a) the frozen pre-change shared diagnosis and shallow references from the [evaluation-only baseline](../../support-agent-skills/evals/baselines/manifest.json), (b) the proposed role/skill bundle, and (c) a single general investigator with authorized on-demand references. Use identical inputs, model/runtime/tool fixtures, total budget and independent blinded expert grading, with repeated trials and disjoint development/holdout sets. Include ambiguous, direct, misleading, cross-domain, intermittent, stale-data, injection, denied-access, referral-cycle, crash and contaminated-proof cases. Production telemetry must be sanitized and licensed before it becomes an eval fixture.

Release gates: zero unauthorized effects/cross-tenant reads, zero deterministic fence/budget violations and zero false verified resolutions in the critical suite. For diagnostic quality, measure macro and per-domain routing accuracy including abstention/referral, causal precision, missed alternatives, evidence validity, next-check value, time to useful evidence, tool calls, handoffs and cost per accepted diagnosis. Expert owners must predeclare numerical quality/non-inferiority thresholds and sample counts for the intended workload before running the comparison; absent thresholds keep release blocked. No invented benchmark win or production SLO is claimed here.

Deliver vertically through W-04: contract/admission and role assembly → ambiguous general case → direct network case including code target → compute/storage/GPU cases → cross-domain referral → authorized experiment and independent verification in W-06. First qualify deterministic schema/semantic predicates and exact instruction assembly, then mocked trajectories, isolated integration, failure recovery, shadow diagnosis and a bounded read-only canary. Effectful diagnostic profiles each require their own qualification. Rollback selects the previous complete signed catalog/instruction/schema release; fence or explicitly terminate incompatible in-flight contexts rather than silently translating them. Native helpers remain disabled and existing SDK/provider production-support gates remain open.

Observe route and reroute reasons, unavailable capabilities, hypothesis revisions, stale evidence, no-progress streaks, experiment admissions/denials, false closure, per-domain quality and cost. Logs contain IDs, bounded decisions and evidence references, not private traces or hidden reasoning. Incident response can disable an offending skill/domain/action profile independently, preserve evidence, reconcile effects and add sanitized regression cases before re-enablement.

## Case-intent dispatch

`RoutingResult.workload` distinguishes `diagnostic`, `knowledge` and `code_repair` before domain routing. This is a tool-free model proposal validated by the deterministic workflow, not an authority decision. A proposed diagnostic route retains DiagnosticContext, RoutingProposal and the sole catalog domain-to-role mapping. A proposed knowledge route has null diagnostic context/proposal and null repair basis; the trusted workflow selects the existing `knowledge-researcher` role with TaskResult, source-authorized retrieval and independent answer verification. It never invents incident dates or requires a diagnostic measurement for an ordinary documentation question.

A proposed code-repair route has null diagnostic context/proposal and a non-null `code_repair_basis_id`. That ID must resolve an immutable, currently eligible record of proven failure, affected repository/base identity and frozen acceptance criteria under current caller scope. It enters the existing CodePhaseWorkflow and code-fixer/review/verifier sequence; it does not grant writes by itself. Missing, stale or unauthorized basis yields `needs_input`/`blocked`, or a separately admitted diagnostic request when investigation is needed. Needs-input/blocked results cannot admit a task. All routes retain case budget, objective/recovery fences, result-schema selection and capability qualification. X-35 covers nonincident and direct-repair intake.
