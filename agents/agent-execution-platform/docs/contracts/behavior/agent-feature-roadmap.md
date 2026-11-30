# Agent feature and context-engineering roadmap

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative roadmap baseline edition 1.20, researched 28 October 2026, extended by edition 1.27 resource supervision (AF-45). This is the implementation index for common agent capabilities and their OpenAI Agents **Python** SDK v0.24.0 support. It extends the [SDK integration contract](sdk-runtime-integration.md), [task-context contract](agent-execution-and-skills.md#within-task-context-management) and [Knowledge/Memory contract](knowledge-retrieval-and-memory.md). Those contracts and their field/API owners remain authoritative. The [research report](../research/agent-features-sdk-2026-10-28.md) supplies current primary sources, internals, tradeoffs and alternatives.

## Contents

- [Scope and status vocabulary](#scope-and-status-vocabulary)
- [Capability matrix](#capability-matrix)
  - [Context engineering](#context-engineering)
  - [Memory and state lifecycle](#memory-and-state-lifecycle)
  - [Execution and bursting](#execution-and-bursting)
  - [Authority, safety and recovery](#authority-safety-and-recovery)
  - [Operations and optional capabilities](#operations-and-optional-capabilities)
- [Resource supervision — edition 1.27](#resource-supervision--edition-127)
- [Context lifecycle to implement](#context-lifecycle-to-implement)
- [Three meanings of bursting](#three-meanings-of-bursting)
- [Promotion requirements for summaries and compaction](#promotion-requirements-for-summaries-and-compaction)
- [Behavior classes and design review](#behavior-classes-and-design-review)
- [/plan handoff](#plan-handoff)
- [Application project boundary](#application-project-boundary)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Built-in specialist profiles — edition 1.40](#built-in-specialist-profiles--edition-140)

## Scope and status vocabulary

Build a bounded support investigator that preserves task constraints across long work, retrieves authorized evidence, uses governed memory, requests precise approvals, supports controlled parallel work and recovers without repeating unknown effects. There is no application runtime implementation in this workspace. Every required capability below is a design obligation, not a delivered feature.

SDK support classes distinguish **Native** (provided primitive), **Extension** (a hook/interface on which we build policy), **Provider** (requires a particular model/API capability), and **Application** (no complete inspected SDK solution for this product obligation). More than one class can apply. Absence of a complete solution does not mean the SDK has no related feature.

Dispositions are **Required** for the selected baseline, **Conditional** for an existing optional profile that may be enabled only after qualification, **Deferred** for a recorded future design candidate that remains disabled, and **Rejected** for a competing approach in this composition. The feature keys below are planning keys, not new API, schema or acceptance IDs. Referenced acceptance cases retain their existing first owner and not-run status; the matrix does not reassign them or waive W-08 closure.

Fixed technology choices remain OpenAI Agents SDK, the selected native Responses model route, Pydantic, Temporal and the existing application/Knowledge/Memory databases. No alternative framework, summarizer model, session database, automatic model switch or scheduler is introduced.

## Capability matrix

### Context engineering

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / existing proof |
| --- | --- | --- | --- |
| AF-01 Local dependencies versus model context | Native: `RunContextWrapper.context`, `ToolContext`; local data is not automatically prompt content | **Required.** C-21 holds task-scoped dependencies; trusted compiler selects visible fields. Never serialize reusable credentials or treat shared context as child isolation. | W-04; AR-01, AR-09 |
| AF-02 Instruction hierarchy and trust labels | Native instructions plus Extension input preparation | **Required.** Signed role/skill/tool closure is privileged; user inputs, documents, memory and results remain labeled lower-trust data. Context owner validates provenance. | W-01/W-04; CTX-03, AR-01, AR-05 |
| AF-03 Conversation continuity | Native `Session` and backends; explicit input is also supported | **Required through application history.** C-21 receives the current authorized projection. SDK session storage is not selected; no second database or provider conversation handle. | W-04; CTX-06, AR-04, AR-09 |
| AF-04 Full request token budget | Extension Model wrapper/filter; no complete product budget policy | **Required.** Context owner counts instructions, schemas, history, metadata, required reasoning and output reserve; gateway validates actual serialized input against the qualified model profile. | W-04; AR-01, AR-04, AR-10 |
| AF-05 Deterministic trimming | Extension `call_model_input_filter`; `SessionSettings.limit` is only item count | **Required.** Drop eligible old coherent groups, not arbitrary individual messages. Preserve mandatory state and call/result/reasoning relationships. | W-04; CTX-02, AR-04 |
| AF-06 Tool-result offloading | Extension tool output handling; sandbox files alone are not governed artifacts | **Required.** Producing adapters persist bounded protected artifacts before returning previews; evidence owner reauthorizes immutable handles on every read. | W-04/W-06; CTX-04, AR-07 |
| AF-07 Just-in-time evidence | Native function/MCP invocation; Application retrieval and ranking | **Required.** Knowledge owner applies source access before relevance, bounded hybrid retrieval, provenance, freshness and conflict handling. Re-read original evidence when detail matters. | W-03/W-04; Q-KNOWLEDGE, CTX-04, CTX-09 |
| AF-08 Working notes and deterministic brief | Application `TaskWorkingStateProposal`, `TaskBrief`, `TaskContextManifest` | **Required.** Agent proposes claims; existing context owner assembles canonical brief, preserves failures/contradictions and commits full input lineage. | W-04; CTX-01–CTX-03, CTX-06 |
| AF-09 Model-written summaries | Cookbook custom session/workflow; no automatic governance | **Deferred.** Context owner may propose a bounded direct summarization operation after measured baseline failure. No model summary is enabled by this roadmap. | Candidate after W-04; CTX-02/03/09 and AR-05 would need extended trials |
| AF-10 Explicit provider compaction | Native + Provider `OpenAIResponsesCompactionSession`, `responses.compact` | **Deferred.** OpenAI model-name restrictions and endpoint assumptions do not qualify the selected GLM route. No automatic default-model call. | Candidate after provider evidence; AR-10, Q-CONTEXT and Q-AGENT-RUNTIME require extension |
| AF-11 Inference-time compaction | Native + Provider sandbox `Compaction`, `context_management` | **Deferred.** Explicitly disable default capability. Unknown-model threshold fallback is forbidden as a capacity estimate. Opaque items need complete dependency lineage and invalidation. | Candidate after provider evidence; same promotion boundary as AF-10 |
| AF-12 Progressive skill disclosure | Native `Skills`, `LocalDirLazySkillSource`, `load_skill` | **Required through existing signed skill/role compiler.** Automatic SDK Skills discovery is disabled; load only authorized release-bound instructions/resources. | W-01/W-04; CTX-05, AR-01, CAP-01–CAP-07 |
| AF-13 Narrow tool catalogs | Native function enablement and MCP filters; Application registry policy | **Required.** Capability owner exposes only admitted schemas, pins catalog versions and checks arguments/resources at execution. Visibility is not authorization. | W-04; M-01–M-07, CAP-02, AR-01 |

### Memory and state lifecycle

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / existing proof |
| --- | --- | --- | --- |
| AF-14 Cross-task memory recall | Native sandbox Memory exists; no complete governed Memory Service | **Required through Memory Service.** Retrieve eligible claims with scope, provenance, status and time; share one bounded optional Knowledge/Memory budget. | W-05; M-22, M-23, Q-MEMORY |
| AF-15 Memory extraction and consolidation | Native Memory generation and cookbook patterns; Application admission | **Required through existing ingestion/verification workflow.** Candidate claims, deduplication, contradiction handling and independent verification precede eligible publication; agent roles cannot submit directly. | W-05; M-20, M-21, M-25 |
| AF-16 Temporal correction and preferences | Application ownership/temporal policy | **Required.** Memory owner distinguishes historical and current claims, scope and intent; current user intent does not rewrite historical truth or permission. | W-05; CTX-11, M-21, M-23 |
| AF-17 Forgetting, expiry, revocation and deletion | Session deletion is narrower; Application reverse lineage and denial barriers | **Required.** Domain owners invalidate derivatives including uncited input dependencies; rebuild clean context and preserve restore-safe denials. | W-04/W-05; CTX-03, CTX-10, M-24, AR-05 |
| AF-18 SDK notebook memory store | Native `Memory`, layout/generation configuration | **Rejected as a second product memory authority.** Keep disabled. Reconsider only as an adapter to the existing owner after equivalent lineage, custody and deletion proof. | W-04 negative configuration; AR-09 |

### Execution and bursting

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / existing proof |
| --- | --- | --- | --- |
| AF-19 Bounded investigate/observe loop | Native `Agent`, `Runner.run_streamed`, finite `max_turns` | **Required.** C-21 uses the standard loop; application admission and shared ledgers bound every step and termination. | W-04; AR-02, AR-03, AR-06 |
| AF-20 Typed tools and results | Native `function_tool`, `output_type`; Provider schema fidelity | **Required.** Validate TaskResult and domain semantics independently of JSON shape; output never grants authority or proves completion. | W-04; AR-02, AR-10, CTX-08 |
| AF-21 Parallel function tools | Native `ToolExecutionConfig.max_function_tool_concurrency`; separate `parallel_tool_calls` | **Required finite control.** C-21 caps admitted independent work; controller serializes workspace writers. No unrestricted concurrency default or assumption that model emission grants execution. | W-04/W-06; AR-02, AR-07, AR-08 |
| AF-22 Parallel child-agent burst | Native agents-as-tools primitives; Application task admission | **Required controlled capability.** Existing orchestrator admits narrow independent children with separate contexts/identities and a shared root budget; reconciles all outcomes before merge. No direct nested SDK runs. | W-04; CTX-08, AR-06, AR-08 |
| AF-23 Direct SDK handoffs / agents-as-tools | Native `handoff`, `Agent.as_tool` | **Deferred; disabled in initial profile.** Current application task delegation already serves the need. Revisit only if it preserves controller admission, authority, lineage and recovery without a second task owner. | W-04 denial/upgrade trials; AR-09 |
| AF-24 Workload burst absorption | Application queues, admission, tenant/provider quotas | **Required.** Temporal/controller enforce finite queues, fairness and root/tenant/provider reservations. Waiting, draining and unknown outcomes retain their relevant capacity. | W-02/W-04/W-08; AR-08, Q-HA |
| AF-25 Temporary context expansion | No inspected SDK policy that implements product “context bursting” | **Deferred.** No per-step override or model-window increase is permitted today. Investigate only after bounded retrieval/partitioning fails a measured quality gate. | Future contract change; CTX-02, CTX-09, AR-04, AR-10 |
| AF-26 Progress, steer and cancel | Native streaming/cancel and `RunState.add_input`; Application durable controls | **Required.** Controller fences new authority first, versions material steering, drains/settles operations and publishes canonical progress. SDK cancellation is not proof of stopped external work. | W-04/W-06; AR-03, AR-06, AR-07 |

### Authority, safety and recovery

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / existing proof |
| --- | --- | --- | --- |
| AF-27 Tool authority and least privilege | Extension callback boundary; no product IAM enforcement | **Required.** Trusted gateway binds principal, tenant, task/epoch, exact tool/arguments/resource and current grants at dispatch. | W-01/W-04/W-06; TP-01–TP-16, M-04, M-07 |
| AF-28 Human approval and interruption | Native `needs_approval`, interruptions, `RunState.approve/reject` | **Required.** Existing approval owner validates exact actions, reviewer, current state and expiry; all-call disposition before same-epoch resume. No blanket sticky approval. | W-04/W-06; AR-06, Q-TASK-ACCESS |
| AF-29 Guardrails and injection resistance | Native input/output/function-tool guardrails; incomplete coverage | **Required policy checks; SDK guardrails supplementary.** Blocking input checks must precede tool effects; enforce authorization outside all guardrails and test unsupported paths. | W-04/W-06; AR-05, M-15, Q-TASK-ACCESS |
| AF-30 Workspace isolation | Native `SandboxAgent`, `Filesystem`, `Shell`; Application controller backend | **Required for code roles.** C-20 owns credential-free C-33, finite process/output/storage limits, path/race containment and independent cleanup. SDK capabilities alone are not a security boundary. | W-06; AR-07, Q-TASK-ACCESS |
| AF-31 Durable task/checkpoint recovery | Native serializable `RunState`; external durability integrations | **Required through Temporal/application checkpoints.** SDK state stays in trusted memory for the same epoch. After loss, fence, reconcile and reconstruct; never restore authority from SDK serialization. | W-02/W-04; CTX-07, AR-06, Q-WORKFLOW |
| AF-32 Retry and unknown-outcome handling | Native opt-in model retry policies and separate transport retry controls | **Required single application retry owner.** Disable automatic paid retries; unknown dispatch/effect outcomes retain reservations and require reconciliation before any fresh attempt. | W-02/W-04/W-06; AR-03, AR-06, AR-08 |
| AF-33 Deadline, token, cost and recursion budgets | Native `max_turns`, model/tool timeout primitives; Application aggregate ledgers | **Required.** Admission intersects remaining task, root/case, tenant and provider limits. Wall-clock/containment deadlines are independent of cooperative SDK cancellation. | W-04/W-08; AR-04, AR-06, AR-08 |
| AF-34 Independent outcome verification | Application verifier/workflow; typed SDK output only helps structure | **Required.** Check environment/artifact postconditions, preserve partial/unknown states and bound revisions. The agent's completion claim cannot close the case. | W-04/W-06/W-08; CTX-08, DG-13–DG-18, Q-QUALITY |

### Operations and optional capabilities

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / existing proof |
| --- | --- | --- | --- |
| AF-35 Prompt-prefix caching | Trusted compiler/profile/gateway; SDK transmits approved native settings | **Required controls; conditional exact-provider activation.** [Typed contract](prompt-prefix-caching.md): applicable user choices, administrator defaults/limits, immutable Run pins, stable authorized prefixes, disjoint usage and worst-case reservations. No generic Off/TTL/isolation promise or native protocol substitution. | W-01/W-02/W-04/W-06/W-08; PC-01–PC-12, AR-10, Q-CONTEXT, Q-PROMPT-CACHE |
| AF-36 Retrieval/result caching | Application existing Redis profiles | **Conditional.** Existing cache owner keys by scope/revision and invalidates revoked data; correctness survives cache bypass/outage. Distinct from prompt caching. | W-07; Q-CACHE |
| AF-37 Traces, metrics and usage | Native SDK tracing/hooks; Application approved telemetry and cost ledger | **Required application observability.** Disable SDK default tracing/export before first run. Use bounded metadata, protected evidence references and authoritative usage settlement. | W-02/W-04/W-08; AR-03, OBS-01–OBS-16 |
| AF-38 Context/trajectory/outcome evals | Native trace evidence; external evaluation products/patterns | **Required application evaluation.** Version data, prompts and exact release; deterministic safety gates plus calibrated semantic review and repeated trials. Hosted eval export is not automatically enabled. | W-04/W-05/W-08; CTX-09–CTX-11, Q-QUALITY |
| AF-39 SDK/model/tool upgrade qualification | Native extension seams; Application release closure | **Required.** Pin resolved dependencies, schemas, model route, skills, tokenizer and policy; rerun interception/default/approval/streaming/tenant regressions before release. | W-04/W-08; AR-09, AR-10, Q-RELEASE |
| AF-40 Hosted tools and provider conversation state | Native + Provider tool/session surfaces | **Rejected in current composition.** Gateway denies hosted execution, unqualified connectors and conversation handles; all history/effects remain application-governed. | W-04; AR-01, AR-09, AR-10 |
| AF-41 Vision, image output and realtime/voice | SDK/provider capabilities outside qualified text/function profile | **Deferred.** No present support-investigation requirement justifies new media/custody routes. Image tool output remains disabled. | Reopen with explicit modality need and provider/security/eval gates |
| AF-42 Model selection/fallback | Native model providers/settings; Application qualified route policy | **Required explicit fixed routing.** Use the current selected route. Automatic model fallback is rejected; a new model needs independent schema/context/cost/quality qualification. | W-04/W-08; AR-10, Q-QUALITY |
| AF-43 Reflection and self-critique | Application workflow over model calls | **Deferred as an additional loop.** Existing independent review/verification remains required. Add bounded critique only if it improves accepted outcomes beyond its latency/cost. | Revisit after Q-QUALITY baseline; never waive AF-34 |
| AF-44 Code maps / semantic context indexes | Application retrieval optimization | **Deferred.** Start with scoped search and artifact retrieval; add maps only when measured retrieval gaps justify freshness, access and maintenance costs. | Revisit after CTX-09 and Q-KNOWLEDGE |

## Resource supervision — edition 1.27

| Key / capability | SDK support and exact surface | Product decision and implementation owner | Delivery / proof |
| --- | --- | --- | --- |
| AF-45 Resource-aware context and self-monitoring | Application/platform; SDK callbacks do not reserve OS memory or contain a stalled process | **Required.** Deterministic local guards and C-20 admission protect C-21, C-33 and node OS headroom. Context receives a bounded trusted view; agents cannot change limits. CPU, RAM, storage/PIDs, unknown telemetry and safe checkpoint/recovery follow the [owning contract](agent-resource-management.md). | W-01/W-02/W-04/W-06/W-08; RM-01–RM-12, Q-RESOURCE-SAFETY; not-run |

AF-45 complements all 44 earlier capabilities. Warning permits compliant work;
critical pressure fences and drains it independently of model turns. A 100 MiB
Pod margin requires a measured allocation/shutdown reserve and cannot stand in
for node OS headroom. The protected memory-reservation profile supersedes the
old request/limit sizing assumptions; numerical concurrency remains a ceiling,
not measured capacity. No model summarizer, automatic limit increase or new
agent topology is enabled.

## Context lifecycle to implement

1. Validate current resource admission before allocating context buffers; maintain the independent guard through the full run. Resolve the authenticated task/tenant/principal, current objective, execution epoch, lease, release and remaining budgets. Missing required state blocks dispatch.
2. Read canonical progress, restrictions, unresolved effects, approvals and current denials. Accept working notes only through the typed proposal route; verified facts require independent receipts.
3. Authorize evidence and memory before relevance ranking. Resolve source revisions, freshness, trust, conflicts and full transitive dependencies. Record exclusions and partial coverage without leaking denied metadata.
4. Allocate the existing brief, recall and artifact allowances. Keep the small current objective/constraints and canonical state accessible; use labeled bounded excerpts, recent coherent protocol groups and references for larger evidence. Do not copy an entire child transcript.
5. Trim/offload eligible material deterministically. Never split call/result/required-reasoning groups, erase unresolved uncertainty, fabricate successful observations or promote evidence into trusted instructions. Recompute from canonical state rather than repeatedly shortening a lossy note.
6. Compile the canonical request plan and complete input manifest. Include all actual instruction/tool/context overhead and reserve output capacity under the qualified provider accounting rule. The final serialized request must agree with the plan before reservation claim/upstream dispatch.
7. Persist admitted tool observations before continuing. Refresh after tool results, steering, child results and checkpoint reconstruction. Recheck rights at dispatch and delivery; revoke all affected derivatives, including uncited ones.
8. On overflow, omit only optional material or partition through existing admitted tasks. If mandatory state still cannot fit, stop with an explicit blocked result. There is no hidden automatic truncation, summarizer, larger model or budget extension.

The existing design defaults remain: brief target/max 1,500/3,000 tokens; separate optional combined Knowledge/Memory recall 1,500/3,000 tokens with a shared 3-second deadline; artifact response at most 2,000 tokens **and** 16 KiB; artifact scan at most 1 MiB and 3 seconds. These are initial policy limits, not optimal measurements or the model's total window. The [context policy](../context-policy.json) and [runtime behavior](agent-execution-and-skills.md#budgets-and-overflow) own their exact fields. Provider/model input limits and output/reasoning accounting must be qualified, never inferred from an SDK default or another model.

## Three meanings of bursting

“Bursting” is not used here as a claimed SDK feature name. The roadmap distinguishes three design concerns:

| Meaning | Selected behavior | Limits and failure handling |
| --- | --- | --- |
| Child-agent burst | Temporarily delegate independent bounded questions using existing task-control APIs; parent merges typed results with evidence and uncertainty. | Controller reserves root/child tokens, cost, time and capacity before start. Count waiting parents; avoid spawning when parent reservations leave no child capacity. Queue, run fewer children sequentially, or return capacity-limited status under current policy. No circular waits or unaccounted nested SDK calls. |
| Workload burst | Absorb concurrent cases through bounded admission and fair scheduling. | Qualify 10,000 active mixed-workload agents using bounded task groups and measured per-replica concurrency; workspaces and uncertain operations are accounted separately. The 12-session development profile is not a fleet ceiling. Exhaustion backpressures intake; lost writers do not free capacity. |
| Context-budget burst | A possible future temporary increase in selected evidence allowance within an already qualified model window. | Deferred. It needs explicit policy/schema, trigger, finite ceiling, cost reservation, scope, expiry/reset and audit; it cannot expand the model window, revive denied data or auto-switch models. Current limits remain immutable for the bound profile. |

Independent child work is justified by context/authority separation or measured quality/latency benefit. One investigator remains the baseline. Compare parallel and sequential execution on the same task set and total budget; count repeated context and failed/canceled children in cost per accepted case.

## Promotion requirements for summaries and compaction

AF-09–AF-11 are future candidates, not executable configuration. Before any enablement, update the owning behavior, schemas, SDKRuntimePolicy, fixtures, validator, capability/model profile and acceptance catalog together. Preserve one canonical path for the selected profile; do not add legacy aliases or an automatic failure fallback.

For application summaries, use a bounded direct model operation inside a deterministic workflow. Define a typed summary with original objective/constraints, evidence references, completed receipt references, failed hypotheses, unresolved contradictions, pending work and explicit omissions. Treat generated statements as unverified lower-trust data; reconstruct permissions, approvals, budgets and verified progress independently. Carry the union of all producing-input dependencies, including earlier derived inputs, not merely the summary's citations. On summary failure keep the still-valid prior projection only if it fits and remains authorized; otherwise block. No silent destructive replacement of source records.

For opaque provider compaction, first prove exact endpoint/model compatibility, retention, stream/item fidelity, usage accounting, cancellation and complete originating-input closure. Treat an opaque item's dependency set conservatively as every input to its production. Any dependency revocation invalidates the item; clean recovery reloads currently authorized source material rather than trying to redact encrypted content. Compaction cannot restore an approval or turn private reasoning into audit evidence. Verify distinct standalone versus server-side continuation rules against the pinned API.

Both candidates require repeated-compression and adversarial trials: buried constraints, changed objectives, unresolved/unknown effects, conflicting facts, failed hypotheses, large recent tool outputs, prompt injection, uncited revoked inputs, interrupted compaction and stale checkpoints. Compare against the selected deterministic baseline with identical tasks and total budgets. Hard gates are zero unauthorized exposure, authority mutations, duplicate effects and silent mandatory omissions in the declared trial. Freeze task-quality/critical-recall non-regression tolerances, latency/cost targets and repeated-trial method before measurement. Numerical quality thresholds remain qualification inputs, not invented research results.

## Behavior classes and design review

| Class | Capabilities and decision owner |
| --- | --- |
| Deterministic code | Identity, authorization, canonical state, context selection/budgets, protocol trimming, artifact custody, approval validity, admission, cancellation fencing and accounting. |
| Direct model calls | Existing bounded classification/extraction/embedding; a future summary would be a bounded proposal, never a policy owner. |
| Deterministic workflows with model steps | Memory candidate processing, independent review/verification and bounded publication; application controls continuation and promotion. |
| Bounded agents | Investigation and independently admitted specialist tasks choose evidence/tools/next observations when the diagnostic path is not known in advance. Fixed sequences remain workflows. |

The system-design review preserves one truth owner for each state class, authorization before retrieval, task/root shared budgets, idempotent receipts and reconciliation for unknown outcomes. It rejects session-memory equivalence, default compaction on an unknown model, handoff-as-isolation, guardrail-as-IAM, token-stream-as-completion and model-self-approval. The main operational risks are context loss, opaque lineage, accumulated inference cost, parallel capacity starvation and accidental SDK defaults. Each has an owner and acceptance mapping above.

The simplest comparison baseline is a single investigator with complete short history. The selected option adds deterministic projection and bounded retrieval as history grows. Summaries/compaction are the next conservative experiment only if measurements show a gap. Defaulting to all SDK conveniences is rejected because it conflicts with existing data and authority owners. Application/AI stack selection is fixed; Nebius consultation only limits provider assumptions. No new infrastructure or agent topology is selected.

## /plan handoff

Implement through the existing [W-01–W-08 packages](../implementation.json), not as a parallel project or a replacement phase order. The main [phased delivery contract](../system-design.md#phased-implementation-and-learning-gates) still controls progression.

1. **Foundations and durable envelope (W-01/W-02).** Preserve strict task/tool/result contracts, rights, release identities, receipts, gateway reservations and Temporal transitions. Supply the minimal observability needed for each vertical slice. Target the planned foundation/API/model-gateway/controller boundaries in the component catalog; do not run network inference inside deterministic Temporal replay.
2. **Evidence-to-answer slice (W-03/W-04).** Integrate authorized retrieval, public Model wrapper, explicit SDK history, complete input manifest, final-request check, typed results and one read-only investigation. Qualify exact provider serialization and streaming before dependent features. Test denial, malformed/incomplete stream, unknown spend and cross-tenant concurrency.
3. **Long-task continuity and controlled children (W-04).** Implement TaskBrief/proposal/manifest, deterministic trimming, bounded artifacts, current entitlement refresh, finite function concurrency and application child admission. Exercise buried constraints, large result spikes, repeated projections, child merge, starvation, steering, cancel and crash reconstruction. Close scoped exit checks while preserving unfinished full-runtime obligations.
4. **Governed cross-task memory (W-05).** Add existing producer-outbox ingestion, candidate/verification lifecycle, bounded recall, temporal correction and delete/revoke closure. Compare no-memory versus eligible-memory trials and reject poisoned, stale, unauthorized or unsupported claims. Do not add SDK notebook storage.
5. **Controlled action/code slice (W-06).** Connect exact approval interruptions, one-shot sandbox tools, callback custody, independent containment and outcome verification. Test all-call disposition, expired approvals, partial patch, ambiguous termination and coordinator loss. No action is enabled on schema-only evidence.
6. **Optimization and release (W-07/W-08).** Qualify selected retrieval caches separately from provider prompt caching; measure representative quality, safety, recovery, latency and total cost. Re-run exact SDK/dependency/model/profile upgrade regressions and close all applicable inherited acceptance before production. Deferred rows remain disabled until their own approved contract change and trials exist.

Planned code owners are `src/ai_support/agent_runtime` (C-21), `src/ai_support/agent_runtime/controller` (C-20), `src/ai_support/model_gateway`, `src/ai_support/agent_runtime/sandbox` (C-33), the Knowledge boundary and `src/ai_support/memory` with separate read/submit MCP surfaces. These are future component paths, not inspected executable application code. Follow [components](../components.json) for exact ownership; update that implementation's README and Unreleased changelog when created or present.

Local design verification is recorded in the [scoped static validation report](../../reports/design-closure-2026-11-25/validation.md); the historical validator is not an active executable. Runtime tests must be implemented with the actual owners; offline validators do not test SDK execution, model fidelity, databases, concurrency, containment or quality. Keep Q-AGENT-RUNTIME, Q-CONTEXT, Q-MEMORY, Q-QUALITY and all applicable release gates separate. Roll out read-only slices before effects; rollback to a qualified release/profile without restoring revoked inputs or unknown-effect authority. Unqualified optional capabilities remain disabled rather than trigger a second runtime or provider path.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Distributed Run and extension alignment

Distributed Runs and hosted executable extensions are required features. Per-task diagnostic helper defaults remain bounded; Run-owned groups support larger parallel graphs. Native SDK handoffs and nested runs remain disabled for remote dispatch.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Built-in specialist profiles — edition 1.40

[Decision Advisor, Troubleshooter and Judge](builtin-specialist-agents.md) are
selected optional core templates over existing C-23/C-20/C-21 owners. They provide
typed result contracts, explicit workspace helper assignments and independently
configured per-agent models. Formal template/result/binding wires are materialized in the active schemas;
AF-23's direct SDK handoffs remain deferred. Application-managed child delegation
is the selected execution path.

Use direct scoring/judging calls and fixed Decision Advisor workflows where
sufficient, and the existing bounded agent loop for dynamic troubleshooting.
Cynefin/RPD/bounded rationality guide strategy, hypotheses and budgets. Reflexion
is conditional governed learning; ToT/MCTS, fine-tuning and new model serving remain
deferred until evidence justifies them. SA-01–SA-12 and I-22/I-23 add delivery and
evaluation obligations without qualifying any existing runtime feature.
