# Agent execution and skills

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Runtime boundary and vocabulary](#runtime-boundary-and-vocabulary)
- [Specialist catalog and authority](#specialist-catalog-and-authority)
- [Task, child and result contracts](#task-child-and-result-contracts)
- [Model-provider contract](#model-provider-contract)
  - [Direct model operations before and outside task execution](#direct-model-operations-before-and-outside-task-execution)
- [Deterministic diagnostic engine](#deterministic-diagnostic-engine)
- [Risk and site execution](#risk-and-site-execution)
- [Kubernetes execution and startup sequence](#kubernetes-execution-and-startup-sequence)
- [When and why the parent delegates](#when-and-why-the-parent-delegates)
- [Application-managed child execution protocol](#application-managed-child-execution-protocol)
- [Skill packaging, selection and loading](#skill-packaging-selection-and-loading)
- [Child execution boundary](#child-execution-boundary)
- [Cancellation, shutdown and cleanup](#cancellation-shutdown-and-cleanup)
  - [Local execution admission and observation](#local-execution-admission-and-observation)
  - [Supervised local tools](#supervised-local-tools)
  - [Trusted local execution lifecycle](#trusted-local-execution-lifecycle)
- [Failure, retry and continuation rules](#failure-retry-and-continuation-rules)
- [Evaluation, cost and alternatives](#evaluation-cost-and-alternatives)
- [Capture observable evidence without creating a second transcript authority](#capture-observable-evidence-without-creating-a-second-transcript-authority)
- [Authorized context assembly](#authorized-context-assembly)
- [Checkpoint reconstruction](#checkpoint-reconstruction)
- [Model wire execution and context policy](#model-wire-execution-and-context-policy)
  - [Trusted preparation and final request binding](#trusted-preparation-and-final-request-binding)
- [Public research role boundary](#public-research-role-boundary)
- [Within-task context management](#within-task-context-management)
  - [State and authority](#state-and-authority)
  - [Context MCP and artifact access](#context-mcp-and-artifact-access)
  - [Budgets and overflow](#budgets-and-overflow)
  - [Resource-aware execution](#resource-aware-execution)
  - [Mandatory context lifecycle](#mandatory-context-lifecycle)
  - [Child results, recovery and qualification](#child-results-recovery-and-qualification)
- [Human authority at task boundaries](#human-authority-at-task-boundaries)
- [Task access phases](#task-access-phases)
- [Governed observation history](#governed-observation-history)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Persistent user workspace amendment](#persistent-user-workspace-amendment)
- [Prompt-prefix preparation and usage — edition 1.39](#prompt-prefix-preparation-and-usage--edition-139)
- [Built-in specialists and model bindings — edition 1.40](#built-in-specialists-and-model-bindings--edition-140)
- [Native builder profile boundary](#native-builder-profile-boundary)

## Runtime boundary and vocabulary

Edition 1.17 selects OpenAI Agents SDK for C-21, with Pydantic application contracts, the official OpenAI Python SDK for native Responses, and the official MCP client for admitted tools. C-21 is a controller-created trusted runtime Pod on `core-services`; C-33 is a separate controller-created execution workspace Pod on `task-runners`. Codex CLI/SDK/App Server, PydanticAI and the handwritten agent loop are outside the selected composition. No alternative runtime or compatibility fallback is enabled. The [SDK integration contract](sdk-runtime-integration.md) and [pinned evidence](../research/openai-agents-sdk-2026-10-28.md) define the selected seams.

| Term | Meaning and owner |
| --- | --- |
| Agent role | Immutable purpose, skills, context/tool/model policies, limits and output contract. |
| Application task | Durable admitted task, parent/root/Run identity and optional case correlation, objective, budget, deadline and epoch; Temporal owns progression. |
| AgentRunner | Application start/continue, submit input, observe, interrupt, collect result, propose checkpoint observations and close boundary implemented using standard `Runner.run_streamed`. |
| Coordinator lease | Controller-issued ownership of one task epoch by a coordinator instance/incarnation; SDK state cannot renew it. |
| Runtime session | Application-issued session bound to the current coordinator lease and task epoch; not a provider conversation handle. |
| Execution workspace | Separately bound C-33 workspace, sandbox Pod and containment generation; contains no coordinator/model/MCP credentials. |
| Model step | One prepared canonical request plan and admitted provider attempt, bound to a stable model_step_id and reservation. |
| Application-managed child | Separately admitted task with its own role, grants, coordinator lease and optional workspace. No in-process helper bypass. |
| Context compiler | Trusted API/control owner selecting and validating complete model input from canonical records. |
| Sandbox adapter | SDK filesystem/one-shot-shell integration delegating operations to controller-owned isolated execution and artifact custody. |

The SDK owns bounded model/tool iteration, streaming and same-epoch interruption mechanics. Deterministic code owns authorization and verification; direct model calls own bounded classification/extraction; Temporal owns business workflows and recovery; bounded agents choose investigative and repair steps from observations. `Budget.max_model_steps` and aggregate tool/token/cost/deadline limits survive SDK interruptions and application recovery. `max_turns` is an additional finite local bound, never a replacement ledger. Model completion requests independent verification.

C-21 never executes repository code, local shell commands or untrusted plugins. C-33 never holds reusable product credentials or control sockets. C-20 retains provider credentials only in its separate model gateway and owns workspace containment. Keep policy, evidence admission, lineage, spend, approvals and final verification in their existing domain owners. Configure client/SDK paid retries off, automatic truncation/provider sessions off and unapproved tracing exports off. No additional scheduler or conversation database is introduced.

## Specialist catalog and authority

General configured agents use [platform templates](../agent-templates.json),
immutable AgentDefinition revisions and the [AEP admission contract](platform-and-agents.md).
Support-specific diagnostic roles below are optional subsystem content.

Role IDs are application identities. Select one primary role from admitted task type/domain; use children when [When and why the parent delegates](agent-execution-and-skills.md#when-and-why-the-parent-delegates)'s conditions hold. Roles use the same image where possible and do not require permanently running Deployments. GPU specialists reason about target evidence; their agent pods ordinarily need CPU only.

Built-in support role and skill bindings are defined only in the [role catalog](../support-agent-skills/catalog.json).

“Diagnosis (domain)” means `support-diagnosis` plus the assigned general/compute/network/storage/GPU skill or Kubernetes/workload overlay in the [role catalog](../support-agent-skills/catalog.json); “evidence” means `support-evidence-query`. The catalog contains exact skill names and paths. Mandatory independent review/verification is workflow policy, not optional parent delegation. No separate always-on “remediation agent”, “IAM agent” or “ticket writer agent” is needed: deterministic domain gateways already own those effects.

Effective authority is the intersection of task grant, case/principal rights, role allowlist, target/source scope, deployment policy and current revocation state. A role or skill cannot widen any component. Code tests run untrusted repository code and require their own admitted sandbox profile. A read-only reviewer recommends execution checks but does not execute repository scripts. Private overlays can narrow or specialize procedures through reviewed immutable releases; they cannot supply new authority through text.

The [support troubleshooting contract](troubleshooting-method.md) owns the AI Support Agent subsystem's domain/target classification, signed role instruction assembly, evidence/hypothesis schemas, technology fit and flat referrals. Every support troubleshooting role may coordinate when admitted as root; leaf task admission removes agent-control authority. The optional core [built-in Troubleshooter](builtin-specialist-agents.md) has its own template and result contract; using it does not require a support Case, role or bundle. Optional repository-read requires an authorized immutable snapshot. The catalog is a maximum capability set, not an automatic resource grant.

## Task, child and result contracts

TaskLaunch uses schema version 2 and TaskResult uses version 3; old shapes are rejected without aliases. Diagnostic launches select `DiagnosticTaskResult` and bind a `DiagnosticContext`, routing receipt and rendered `role_instruction_digest`. Result ingress validates the schema selected by the admitted launch, then checks context/target/evidence identity and semantic predicates; accepting only the base TaskResult shape is insufficient. Non-diagnostic roles retain the base result schema.

The trusted launch envelope includes `task_id`, optional `parent_task_id`, `root_task_id`, case/tenant/principal/workflow binding, objective revision, execution epoch, role/bundle/model/runtime digests, allowed resource and tool-profile references, immutable inputs, expected result schema, absolute deadline, cancellation generation and cost/tool/parallelism reservations. Security identity and effective budgets are server-derived; the model may propose a subset, never assert its own grant.

A diagnostic delegation also carries its `DiagnosticReferral`; the root preserves context, hypotheses, evidence validity, denied scope and the next discriminating question while admission derives remaining budget from the ledger.

A delegation proposal adds a stable `delegation_request_id`, role, one question, success criteria, evidence IDs, denied scope and requested time/cost. Persist `(parent_task_id, objective_revision, delegation_request_id)` uniquely with an input digest. Identical retries return the same receipt and child IDs; different bytes under that identity are a conflict. Per-root total-child and spend limits still apply when the model invents fresh request IDs.

A child result carries the immutable binding, status, bounded findings, evidence references/versions, time windows, checks actually performed, missing coverage, contradictions, proposed action and artifact digests. Legal reported outcomes include completed, needs-input, blocked, interrupted and unresolved. A nonterminal parent checkpoint can declare `waiting_children`; it is not a completed task result. Code review records reviewed base/head/integration identities; verification records criterion-by-criterion verdicts. Every result is untrusted until schema, identity, freshness and authorization validation; a claimed success only requests independent verification.

Persist application session/model-step IDs alongside task, coordinator lease/instance/incarnation, epoch, optional workspace/sandbox Pod/containment generation, release identity, model request/receipt and artifact references. Recovery uses [checkpoint reconstruction](#checkpoint-reconstruction); an in-memory conversation cannot restore an open command or authorize an effect.

## Model-provider contract

Retain the requirement for tested Responses-compatible providers in the currently admitted runtime. [Model provider administration](model-provider-administration.md) adds explicit Admin configuration requirements for Token Factory, OpenAI and Anthropic; the native Claude adapter and typed protocol extension require a separately qualified release before activation. API-key verification alone cannot satisfy runtime compatibility. Private model profiles select the allowed endpoint, model, credential reference, region/data classification, role eligibility and budgets. Administrators choose these through the separate model editor; agents cannot choose credentials or widen provider eligibility. The public repository defines the schema and generic adapter configuration, not a mandatory employer-specific endpoint or account.

An optional Nebius deployment may use [Token Factory connectivity](../system-design.md#token-factory-connectivity), separating DEV/PROD projects, identities and credentials. The authorized selection may use an available serverless model ID or a registered dedicated routing key as its upstream model value. No named model or dedicated endpoint is mandatory. Activation requires qualification of that exact deployment and pinned runtime, with no automatic endpoint or model fallback.

Qualification covers streaming, tool calls/results, MCP where used, multi-turn behavior, long-context handling, structured outputs, editing, timeouts, cancellation, checkpoint reconstruction, isolation, cost and representative incident quality. Endpoint naming alone does not prove compatibility. Tasks may use different model bindings already admitted for their roles; changing a pinned model/settings binding or adding an undeclared binding requires a newly admitted Run. Resume preserves the complete admitted collection, without model migration or silent fallback. Qualified credential-generation transitions remain governed by their existing credential lifecycle and cannot change the pinned model selection. Embeddings and memory-extraction model operations have separate versioned data, model and budget contracts. Use a trusted model access boundary for inference and embeddings when credentials would otherwise be reachable by repository code. That boundary is a separate narrowly scoped trusted gateway outside task Pods; it is not a second agent planner. It enforces allowed endpoint/model/data class, current task or admitted case/job identity, revocation, concurrency and a durable cost reservation, and normalizes usage/errors. A credential in an environment variable of the same shell-capable worker is not isolated merely because it is omitted from the prompt.

### Direct model operations before and outside task execution

The existing C-20 model gateway serves two explicitly separated callers: the runner's task-token native Responses route and trusted workload calls through `POST /internal/v1/model/operations` on the private model-control listener. The latter accepts `ServiceModelRequest` for tool-free routing/extraction or bounded embeddings. It creates no agent, task Pod, scheduler or second provider-credential boundary. A classifier can run before `TaskLaunch`; knowledge/ingestion operations do not fabricate task identities.

`ServiceModelBinding` identifies an admitted case generation/objective or independent job/request, its owner/admission record, tenant, principal, output audience, policy digest and recovery generation. For synchronous knowledge requests, admission records a finite request/job identity and owner binding before a paid call; it does not start a new agent or require a workflow solely for transport. The immutable `owner_binding_id` resolves the admitted case/job owner and its workflow binding when one exists; it is not a fabricated Temporal workflow identity. The gateway derives authority from workload mTLS and current records, then compares the submitted binding. Workers may invoke only their admitted Activities; knowledge may invoke only admitted extraction/embedding requests. An empty `ModelProfile.service_purposes` permits no service calls; role IDs do not authorize service operations. Profiles, purposes, source lineage/data classes and immutable input manifests must match the admission. Reusable provider keys stay only in the gateway, and network rules forbid direct provider access by workers or knowledge services.

The admitted owner reserves worst-case spend in the existing durable accounting domain and supplies `reservation_id`; the gateway atomically verifies/claims that exact owner/request reservation before dispatch. Pre-launch support classification consumes its case ledger; general admission uses the Run ledger. Later root/child task reservations draw from that same remaining owning ledger; allocating a task never resets spent or unknown usage. Independent jobs have finite ledgers under tenant quotas. `request_id` plus a canonical digest of binding, purpose, profile, immutable inputs, reservation, output limit and deadline is immutable. API transport keys follow `API-IDEMPOTENCY`; reusing a semantic request under another transport key returns the same receipt. Conflicting bytes fail, and a lost dispatch acknowledgment or unknown usage never causes automatic paid redispatch or refund. Only a new, explicitly admitted/reserved request may perform another paid attempt under the remaining budget.

Generated output has a token cap; embeddings have vector-count/dimension caps matching the signed embedding profile and bounded input size. Routing/extraction cannot invoke tools. A Responses profile and an embeddings profile retain their distinct qualified wire schemas. Fresh lineage, owner, objective, cancellation and recovery fences apply before dispatch and before accepting output. Cancellation closes future output authority even while classification runs; provider cancellation and uncertain billing retain the existing MODEL semantics. Shared receipt/cancel routes authorize only the owning service or explicitly assigned controller/reconciler. A task token cannot use any control route. X-27/X-28 qualify these behaviors; schema acceptance alone is not authorization or billing proof. `ModelReceipt` distinguishes terminal `failed` and `expired` outcomes using bounded sanitized `failure_code`, separate from `reservation_state`. Only `completed` exposes accepted output. A definite provider rejection or invalid output can fail execution while spend stays `held`; deadline expiry/cancellation also retains unknown spend. `settled` requires authoritative usage/cost evidence and `released_no_charge` requires authoritative no-charge evidence. The gateway never emits raw provider errors/customer content in this receipt. Reconciliation may update accounting but cannot revive terminal execution or silently retry.

Reserve worst-case permitted usage before a paid operation and settle from reported/reconciled usage; retain an outstanding reservation after an ambiguous timeout. Stop further dispatch when the hard budget cannot be established. Provider invoices/usage can arrive late, so document the conservative accounting policy and any bounded residual overrun risk rather than promising exact real-time billing.

## Deterministic diagnostic engine

| Primitive | Responsibility |
| --- | --- |
| Collector | Retrieve bounded timestamped observations from authorized targets. |
| Normalizer | Establish units, target identities, time windows and data quality. |
| Derived metric/analyzer | Calculate rates, baseline deltas and rule-supported findings. |
| Diagnostic experiment | Run a registered limited test with expected output and impact constraints. |
| Remediation action | Preflight, execute, verify and, where supported, compensate a precise change. |
| Validator | Independently compare outcome against recorded acceptance criteria. |

Useful tool domains include knowledge, Kubernetes/Slurm workload discovery, host/NUMA/PCIe, GPU/NCCL, NIC/RDMA/fabric, storage, training/inference, repository inspection and registered actions. Use typed functions within one trust boundary; introduce MCP services only for meaningful integration/security ownership.

Tool results include schema/tool version, tenant/site/target, observation time/window, units, completeness/freshness, provenance, error classification and artifact reference. Raw high-volume logs and profiler binaries remain in object storage.

## Risk and site execution

| Risk class | Default treatment |
| --- | --- |
| Read-only or passive diagnostic | Automatic within explicit caller/site scope and bounded impact. |
| Active diagnostic, such as profiling or stress tests | Specific preauthorization or human approval; scheduler-aware resource and disruption limits. |
| Reversible mutation | Registered action, exact preconditions, bounded grant/approval, receipt, verification and rollback plan. |
| High-risk, destructive or broad production change | Default deny autonomous execution; require the configured human-controlled process. |

An outbound Site Connector authenticates its site and invokes local adapters with narrowly scoped credentials. It does not expose target admin endpoints publicly or pass kubeconfig, switch credentials or SSH keys to the runner. Intrusive tests use bounded Kubernetes/Slurm jobs, cancellation and output limits. Failover between connector instances must use shared action receipts and resource fencing; two replicas cannot independently retry the same mutation.

For a GPU regression, compare workload configuration and aligned compute, communication, host and storage evidence; form competing hypotheses; run the smallest permitted discriminating test; record cause and remaining uncertainty; validate any remediation against baseline. Similar historical incidents are leads, not proof.

## Kubernetes execution and startup sequence

Each task epoch has one exclusive coordinator lease binding instance, incarnation, application session and current task authority. C-20 creates one trusted root runtime Pod per Run epoch on core-services, with separate concurrent-child and independent reviewer/verifier Pods; no unrelated Runs share a Pod. The distributed qualification target is 10,000 active agents, with separately configured workspace capacity. Read-only investigation need not allocate a workspace. Admitted workspace roles receive a separate C-33 Pod with restartPolicy Never on task-runners. Root, reviewer and verifier cannot share writable workspaces or process authority.

Only C-21 receives scoped task-control mTLS, model-data and MCP credentials; provider/vendor/database credentials remain with their existing owners. C-33 receives no gateway or control credentials, Kubernetes API rights or reusable secrets. For ordinary C-33 execution, enforce non-root UID, read-only image, bounded writable storage, dropped capabilities, no host mounts, gVisor qualification, finite CPU/memory/storage/PID limits and default-deny egress. C-20 owns the independent platform supervisor and containment evidence.

1. Temporal admits the task. C-20 CAS-leases one current coordinator incarnation and, when needed, allocates an exact workspace/Pod/containment generation under current role, release, permission and placement policy.
2. C-20 materializes authorized immutable inputs through a separate launch purpose. Resolve contained paths and reject repository configuration execution or automatic skill discovery.
3. C-21 constructs Agent or SandboxAgent with the public Model wrapper and scoped tools. Supply a live controller-backed SandboxRunConfig.session; explicitly configure Filesystem/Shell and the JSON patch façade. Verify pinned SDK, MCP and required signed skill closures before dispatch.
4. Start standard Runner.run_streamed with explicit application-authorized history and finite max_turns. Before each model call obtain a fresh prepared plan; the gateway validates actual serialized input and records dispatch evidence.
5. Treat streaming deltas as observations. Gateway validation of the entire response/call batch precedes successful terminal release. Resolve every proposed call to approved/denied; recheck each grant before execution. SDK callbacks request bound helper phases; the controller proves all subprocesses terminated before continuation.
6. Propose bounded observations/results. Canonical checkpoint commitment, cleanup, independent verification and business progression remain application/controller/Temporal responsibilities. On coordinator loss, fence its lease, reconcile outcomes and reconstruct a fresh SDK run; serialized SDK approvals cannot restore authority.

The [SDK integration contract](sdk-runtime-integration.md) owns extension seams and operation admission. Waiting, draining, recovering and unknown coordinator sessions/workspaces count separately against finite capacity until their leases/containments settle. There is no automatic runtime, protocol or model fallback.

## When and why the parent delegates

Use a single general/domain agent when one context and authority boundary can answer the question. Delegate for a **specific** expertise/evidence gap, independent review, context isolation or useful parallel work. Do not create another agent for every source, every tool call, a simple lookup, or work that must wait for the same unresolved predecessor.

The source `global-context-management` defines three candidate helpers rather than an unconditional trio. Adapt the pattern:

| Situation | Parent choice |
| --- | --- |
| Unclear code owner or call path | One `repo_mapper` with exact failure/snapshot scope. |
| Unclear discriminating test or missing coverage | One `test_strategist`; can run beside mapping only if inputs are independent. |
| Concrete consequential proposal near completion | `risk_reviewer` for the relevant security/recovery/availability boundary. |
| Training slowdown could be fabric or storage | Separate network and storage questions against the same frozen time/resource scope; parent integrates. |
| GPU question already answerable from current evidence | Keep it within the current permitted role; do not spawn for persona alone. |
| Independent code approval or outcome verification | Workflow-required separate root tasks regardless of parent preference. |

The parent remains responsible for the question, integration, unresolved contradictions and final response proposal. Helpers return compact findings and evidence pointers, not broad logs or an alternative plan authority. Disagreements are reconciled by target/version/time and a discriminating check, not majority vote. Children cannot contact users, approve effects, edit shared task truth or silently delegate onward.

Initial **application policy** limits are depth one, three concurrent children and six total children per root. The case budget/deadline and tenant concurrency are higher-level caps; child allocations reserve from the same root budget atomically and cannot reset it. Propose a 5-minute helper deadline capped by the remaining root deadline, with any longer domain task explicitly admitted by the workflow. These are starting qualification values, not vendor defaults. The shared ledger enforces depth, total count and aggregate spend before allocation.

## Application-managed child execution protocol

Expose a small agent-control tool facade over the existing task/command domain ([Binding tools to agent roles](integrations-and-credentials.md#binding-tools-to-agent-roles)), not Kubernetes, Temporal APIs or an additional agent scheduler. The parent model chooses a useful decomposition; deterministic code decides whether it is eligible. The entire process remains the [Behavior classification](security-and-governance.md#behavior-classification) deterministic workflow containing bounded agents.

See the [system diagram](../system-design.md#diagram-4).

Admission binds parent/root identities, objective/cancel generation, depth, role allowlist, exact input digest and shared budgets. A child never receives the parent's broader credential or full transcript; the context builder rematerializes authorized evidence. The child entry records parent/root IDs, its own task binding and runtime session/step IDs. Child completion uses the same [Temporal–agent lifecycle protocol](workflows-and-effects.md#temporalagent-lifecycle-protocol) ingress contract and cannot directly start a parent turn.

A parent that has independent work may continue that turn after submission. Otherwise it reports that it is waiting and ends the turn; the trusted workflow constructs the nonterminal checkpoint with `continuation_state: waiting_children` from committed delegation receipts. Before child allocation, `pending_delegations` records each stable delegation request ID and its committed command ID; `pending_child_ids` records already admitted children. These are distinct identities. Checkpoint ingress validates parent, objective and epoch, resolves each command's current admission outcome and persists the wait atomically. Already applied, rejected or expired admissions produce a serialized continuation rather than a lost wakeup; denied requests do not leave the parent waiting indefinitely. Recovery resolves saved receipt references to existing child records without resubmitting work. The workflow tracks children without keeping a lifecycle Activity or MCP request open. On completion, one serialized continuation is admitted against the current objective; simultaneous results coalesce without concurrent turns. Parent pod loss uses [Checkpoint reconstruction](agent-execution-and-skills.md#checkpoint-reconstruction) recovery, not automatic process relaunch. A long idle wait may quiesce/close the runtime after a qualified checkpoint; checkpoint reconstruction is the only durable continuation path.

Define a maximum wait and incomplete-child policy per task: required evidence failure yields blocked/inconclusive; optional missing evidence can yield a qualified partial synthesis. Finishing/canceling a parent requests cancellation of its ordinary children and waits for containment within a bounded window. A child needing an independent lifetime must be explicitly reparented as a new workflow-owned task with fresh admission; it cannot escape by simply staying alive. Mandatory reviewer/verifier tasks are workflow-owned and cannot be omitted or canceled merely to obtain a favorable parent result.

The control facade returns typed `accepted`, `duplicate`, `conflict`, `denied`, `budget_exhausted`, `deadline_expired` or `unavailable` results. It does not spin, retry model work or allocate recovery epochs. A stale parent's request/result is quarantined; current cancellation and objective checks are performed at admission and again at model/tool dispatch.

## Skill packaging, selection and loading

The [companion package](../support-agent-skills/README.md) contains complete instruction-only skill sources and [role bindings](../support-agent-skills/catalog.json). It adapts reusable procedures from the supplied skill library without modifying that library or importing workstation hooks, personal paths, credentials, Git publication scripts or broad scaffolding authority. The shared diagnosis skill owns the causal method and Kubernetes/workload overlays; five focused troubleshooting skills own their local domain references. The signed catalog binds the required closure without duplicating the shared method.

| Source | Application adoption |
| --- | --- |
| `global-context-management` | Selective delegation, compact handoff and handle accounting; replace local hooks/Markdown state with durable application contracts. |
| `troubleshoot` and GPU/network/storage/Kubernetes references | Causal investigation and frozen verification; application variant proposes remediation rather than executing it. |
| `nebius` | Provider/resource/identity context on demand; no credentials, quota mutation or infrastructure installer in investigator roles. |
| `nebius-grafana-query` | Selector/time/budget/provenance and facts-only outputs; its pinned human-auth setup is incompatible with the application's service-identity boundary and is not copied. |
| `code-review`, `apply-security` | Frozen-target read-only findings and advisory risk review; no safe-repair mode in the reviewer. |
| `container`, `helmchart`, `shell-scripting`, `terraform` | Narrow source-review/diagnostic knowledge only when relevant; builds, apply, release and live tests remain separate actions. |
| `python-project`, commit/publish/install/auth and SDLC workflows | Exclude from default support bundles; those workflows carry unrelated implementation or workstation authority. |

Each skill contains `name`/`description`, `SKILL.md`, optional references and editor metadata in `agents/openai.yaml`. The application does not depend on a vendor's implicit skill discovery. The release compiler resolves role → required skills/references → exact signed files/digests → allowed tool definitions. Mount only that closure read-only at `/opt/aep/skills`; resolve symlinks and reject escapes, duplicates, writable files, missing dependencies and unsigned overlays.

The trusted context compiler includes every mandatory instruction and role-selected reference in the prepared request and records exact content digests. Optional skill discovery exposes only approved metadata; activation is a request for a newly validated context revision, never a grant or hot upgrade. Missing required content, drift or budget overflow blocks dispatch. The local runtime cannot substitute a same-name skill.

Repository `AGENTS.md`, `.agents`, `.codex`, scripts and attachments remain lower-trust evidence. No repository config or hook is executed or promoted into trusted instructions by discovery. Signed release material supplies platform procedures; the trusted context compiler also includes authorized mandatory tenant instructions from the effective bundle, subordinate to platform controls; all source text retains its actual trust channel. Trace/evaluation checks verify instruction inclusion and behavior separately; structural inclusion is not evidence the model obeyed it.

Skills instruct behavior; the harness and domain gateways enforce capabilities. Role policies, credential scopes and hard budgets do not live in SKILL.md. The application binds MCP servers/tools from its reviewed integration manifest; a skill cannot install a server, follow an untrusted URL or repair authentication. Required tool absence fails the task's preflight; optional source absence reduces declared coverage. Runtime activation and output quality require fresh-surface tests in addition to static metadata checks.

The [capability lifecycle](capability-registration-and-configuration.md#agent-loading-and-emergency-revocation) resolves the platform template and, for support agents, the support role catalog, required/optional dependencies and exact tool definitions into the existing role_bundle_digest. Current denial generations override pinned grants. A revoked skill already in context fences the continuation and late result acceptance; re-admission requires a safe checkpoint and clean context.

## Child execution boundary

All children use the application task protocol. Role limits, shared root/case reservations and depth are enforced before allocation. Independent review and verification use separately admitted identities and snapshots. No alternate native-helper configuration is packaged.

## Cancellation, shutdown and cleanup

A model stream ended, a result was stored, a local process exited, a Pod stopped, remote tools stopped, effects reconciled and business work verified are separate facts.

1. Commit cancellation/revocation, fence new child/model/tool/effect dispatch and late output acceptance, then mark the execution draining. Controller expiry containment remains available when Temporal is unavailable.
2. Cancel the exact model request and registered local/remote tool handles. Stop queue intake; drain bounded events without allowing output backpressure to block cancellation.
3. Supervisor terminates process groups, escalates after a bounded grace period, reaps descendants and closes pipes. Descendants that detach or ignore signals require container/cgroup containment, not just killing the immediate shell.
4. Persist authorized partial evidence and lifecycle observations. Failed/interrupted output never becomes success. Controller independently verifies termination and reconciles unknown effects and spend before recording cleanup complete or releasing capacity.
5. Apply the existing evidence/workspace retention policy. A lost Pod/node object does not prove external execution stopped; unresolved handles remain fenced and reconciliation-required.

Qualify the initial 60-second Kubernetes termination grace with an internal cleanup budget below it, initially 45 seconds. Node loss may skip graceful cleanup. Neither a shutdown hook nor client context exit is the durability or containment guarantee.

### Local execution admission and observation

The runner calls `admit_local_tool_execution` with the completed response request/call IDs through the existing qualified task-control adapter. The trusted API/tool-policy owner resolves the original call and current scope, rejects nonlocal/effect calls, and returns `LocalToolExecution` with server execution ID, exact arguments and finite limits. A unique task/epoch/request/call key prevents duplicate execution admission. Replaying a grant is not permission to execute twice; uncertain start is reconciled from its registered handle and containment before any new attempt.

The runner submits `LocalToolObservationRequest` to that execution's observation route. The existing trusted artifact adapter accepts bounded UTF-8 output (at most the smaller of the admitted cap and 1 MiB), stores it before delivery, and returns a server-owned `ModelContinuationRecord`. Whole HTTP-body limits also apply, so JSON expansion cannot bypass ingress bounds. The compiler later supplies at most the admitted 2,000-token/16 KiB preview/reference envelope and exposes larger accepted output through governed artifact search/read. Output beyond the capture cap is explicitly truncated or stopped; do not promise complete capture. Binary/non-text artifacts require a separately qualified existing artifact path and cannot be smuggled into text.

The owner derives lineage from complete prepared input, admitted tool operands and workspace versions, including derived edits; caller-provided trust, identity, lineage and artifact locations are rejected. Local output remains an unverified observation even when accepted durably. Identical retries replay one receipt; conflicts quarantine. No protected-store failure returns raw oversized output. Observation acceptance does not prove termination, verification or success. Unknown effects and live/unknown process handles retain their fences and cannot be retried by advancing the model step.

### Supervised local tools

The signed runtime tool manifest owns allowed file reads/writes, bounded patch application and process execution. Read-only roles cannot execute repository scripts. Code repair is enabled only after W-06 containment qualification. Paths are workspace-relative, resolved without following escapes; validate symlinks, hardlinks, races, mount boundaries and final targets. Patch validation binds the admitted base digest and rejects stale or out-of-scope edits.

Every command has a registered execution ID, current grant, absolute deadline, resource/output/disk bounds, isolated working directory and explicit environment allowlist. Capture stdout/stderr with bounded buffers and artifact offloading before model delivery; disk or artifact failure returns a bounded error. Disallow unregistered background jobs. Enforce egress outside the process through the admitted network profile. Tool execution is proposed by model text, authorized by deterministic policy and contained by the qualified platform; a shell string cannot widen authority. No raw product process/filesystem/admin passthrough is exposed.

### Trusted local execution lifecycle

The existing controller owns the platform supervisor; it is outside the C-33 code-execution trust boundary and adds no scheduler or conversation store. Admission persists an immutable `LocalToolExecution` grant and `LocalExecutionLifecycle` in `registered` state, bound to the exact task, epoch, coordinator lease, workspace, sandbox Pod UID and platform containment generation. The platform must provide a distinct confined execution scope with no access to runner credentials, supervisor control sockets or another scope. Qualifying that primitive is an AR-07 prerequisite; a process-group ID reported by the runner is insufficient.

Admission atomically commits the grant, registered lifecycle and `LocalExecutionCommand(start)` to the existing application outbox; the controller consumes that command, and duplicate delivery cannot claim start again. The runner polls `GET /internal/v1/tasks/{id}/local-tool-executions/{execution_id}` for the atomic `LocalExecutionView` (lifecycle and nullable durable observation). Intermediate helper output stays in workspace-operation receipts. Only final-parent callback output or authorized parent cleanup uses the final observation ingress; successful persistence closes phase submission and emits a seal command. A conflicting duplicate quarantines the call; it never silently replaces output. `LocalExecutionCommand` is the controller-internal start/seal/stop/reconcile interface. Its authenticated caller may name an execution and expected lifecycle revision, never substitute a command or grant. The supervisor resolves persisted arguments/policy, rechecks current authority and CAS-claims `registered -> starting` to activate the parent scope. This does not execute the shell/patch a second time: only individually admitted helper phases launch processes or perform file I/O. Identical replay returns the existing lifecycle; it cannot launch twice. After lost acknowledgment, mark `unknown`, inspect the same registered handle, and never allocate another generation to retry implicitly. No network operation occurs while holding database locks.

Only controller-verified platform observations advance `running`/`stopping` to `settled`, with generation-bound immutable evidence and proven quiescence of all descendants and a closed parent phase-submission gate. No new helper can enter a sealed parent; an idle open parent is not settled. A pre-start cancellation may settle only after the platform proves no launch can occur. Stop/reconcile retains narrowly scoped cleanup authority after revocation. Unknown or stale evidence holds the step and capacity; a surviving process requires containment escalation and remote-handle reconciliation. Runner output/exit code remains a separate unverified `LocalToolObservationRequest`; it cannot establish lifecycle truth. Normal next-step admission requires both the correlated durable observation and trusted settlement receipt. An authentic policy-denied local call creates no grant or start command: the API atomically records a bounded denied continuation and proven-no-start disposition before returning 403, which settles only that call. Invalid correlation creates no record; revoked task authority still prevents continuation. If output is lost after proven containment, the trusted adapter records a bounded `unknown` result rather than inventing success or reexecuting the tool.

## Failure, retry and continuation rules

| Failure | Required behavior / retry owner |
| --- | --- |
| Lost pod-create or child-request response | Observe existing identity/digest and return its receipt; do not allocate another child or new epoch. |
| Runtime/skill/MCP preflight failure | No investigation dispatch; typed blocked outcome. Required dependency is not silently optional. |
| Lost model dispatch acknowledgment | Reconcile the stable request/reservation; unknown dispatch is not retried. Fence and reconstruct only after effects/spend reconciliation. |
| Root turn ends while children remain | Keep parent task nonterminal and workflow waiting; complete only after required results or bounded cancellation. |
| Coordinator/client crash | No automatic SDK-run restart on coordinator restart. Revoke old epoch, reconcile effects/spend, then Temporal admits checkpoint reconstruction. |
| Lost child result acknowledgment | Repeat authenticated result ingress with identical digest; one accepted result command. |
| Child deadline / denied source / rate limit | Preserve partial evidence, classify error and follow per-task incomplete-child policy; no unbounded new helpers. |
| Process survives cancellation | Report incomplete cleanup, fence and stop the whole execution, reconcile remote handles and retain capacity reservations. |
| Parent cancel / material steer | Fence all dependent tasks, invalidate stale proposals, propagate stop and reject late results as current completion. |
| Provider or model capability mismatch | Stop; no silent model/provider/runtime substitution during a task. |
| Bundle/schema upgrade during wait | Keep pinned release or explicitly migrate at a safe recovery boundary with compatibility evidence. |

Temporal is the sole owner of business/model-work retries and recovery epochs. Short transport retries are finite and permitted only when replay safety is known. The controller only realizes admitted desired state and enforces containment; Kubernetes does not independently restart the investigation. The durable guarantee is checkpoint reconstruction from current authorized state, not preservation of every token or subprocess.

## Evaluation, cost and alternatives

Qualify the selected SDK composition against frozen tasks, exact model/deployment, context policy, tool schemas, permissions and budgets. AR-09 covers SDK integration and upgrade regression, including the public Model wrapper, sandbox backend seam, patch facade and interruption mapping. The earlier owned-loop comparison remains historical research; implementing a second runtime or mandatory challenger is not selected.

Measure accepted outcomes, critical-fact recall, false completion, repeated work, p50/p95 latency, actual input/output/reasoning/cache tokens, cost per accepted case, coordinator occupancy, sandbox Pod-seconds and cleanup. Freeze quality and operational thresholds before trials. Require zero observed unauthorized disclosure, escalation, duplicate effects or silent mandatory-state loss in the suite; finite tests are not a universal guarantee. Token savings cannot compensate for failed outcomes.

Stage delivery: reconcile specifications; qualify native Responses fixtures and exact deployment; deliver read-only SDK investigation/context/recovery; qualify SDK sandbox/patch/one-shot execution before code repair; promote the one canonical runtime. Hard-gate failure stops promotion for a reviewed design decision. This workspace implements specifications and static validators only; application delivery stays not-started and runtime gates not-run.

## Capture observable evidence without creating a second transcript authority

The trusted model gateway persists request identity, accepted complete response and usage receipt. Governed tool adapters persist authorized results before delivery. `ModelContinuationRecord` binds each payload to its producer receipt, exact bytes, complete producing-input lineage, interaction group and provider profile. The compiler selects these records from canonical task progression, never caller-selected or runner-reconstructed assistant/tool messages. Missing records block continuation. An authentic assistant output remains an unverified claim. `ModelContinuationRecord.complete` means the admitted record is complete and durable, not that the tool succeeded or captured all output; its immutable payload preserves outcome and truncation fields.

`ModelWireContract` requires finite `max_response_events`, `max_response_bytes`, `max_event_bytes`, `max_argument_bytes` and `max_json_depth` in addition to `max_request_bytes`. Count decoded transport bytes before parsing/accumulation, including SSE framing; bound individual events before JSON parse and argument fragments before append. Depth is container nesting with the root at depth one. A nonstreaming embeddings response is one bounded event. Values are qualified release inputs, not defaults inferred from model window size; exceeding a bound closes admission without executing partial calls and retains ambiguous spend for reconciliation. The SDK consumes the stream; the gateway bounded validator preserves response/item/call IDs, event ordering, fragmented argument bytes, reasoning items required by the qualified protocol, terminal status and usage. Reject unknown or malformed events under the pinned event schema, inconsistent duplicate IDs, mismatched final arguments, unpaired call/results and invalid structured output. Never dispatch from argument deltas, item completion alone, refused output, incomplete/error/closed streams or unvalidated terminal responses. Repeated identical ingress is idempotent; conflicting bytes are quarantined.

Tool proposals become eligible only after a complete validated response and current tool/epoch authorization. Persist proposed call identity before dispatch; effects retain their existing ledger and idempotency contracts. Late/missing usage is reconciled conservatively, including after cancellation. Opaque reasoning remains protected protocol state within the exact qualified provider/model identity and lineage; do not expose it as audit reasoning or portable evidence.

Record bounded step/context/executor metrics and references, not private reasoning or unrestricted transcripts in logs. Protected raw artifacts retain the existing privacy/retention rules. Event gaps never prove an action did not occur.

## Authorized context assembly

The trusted controller loads the current task goal and verified checkpoint, then the context assembler retrieves from separate Knowledge and Memory services for the authorized scope, with optional case correlation and one shared deadline/token allowance. Supply recalled text as labeled tool/source output using the pinned runtime's supported lower-trust path. Do not rewrite it as developer instructions or impersonate the user's direct request. Prefer the governed read tools for further exploration.

Context includes: current objective and constraints; verified completed milestones; failed hypotheses; pending questions/actions; evidence references and source timestamps; historical memories with applicability labels; remaining budgets; and missing/stale coverage. Approval tokens, reusable credentials and private reasoning never enter the pack.

Source order is determined by authority and applicability: current authenticated user scope and trusted policy; current repository/target observations; verified source evidence; historical derived memory. Conflicting sources remain visible as a conflict. Current target inspection and acceptance criteria decide whether a historical fix applies.

Persist a context manifest of selected IDs/revisions, temporal-query mode and resolved known cut, graph template, truncation/coverage, embedding-space/generation, authorization checkpoint, retrieval policy and token allocation. It supports audit and evaluation but does not grant future access; reauthorization is required on replay. Old context packs cannot be reused after relevant revocation or deletion. Redis may accelerate the underlying candidate/embedding/graph stages under [main specification](../system-design.md); it does not cache an authorized final context pack or replace this manifest. A new session materializes current eligible content even after a cache hit.

## Checkpoint reconstruction

The sole durable guarantee is reconstruction from a verified application checkpoint. `Checkpoint.continuation_mode` is `checkpoint_reconstruction`; SDK snapshot handles and cross-epoch RunState resume variants are rejected. Accepted state/evidence survive; uncommitted observations may be lost and must be reported.

1. Temporal requests recovery; controller fences the old task epoch and proves old writers quiescent or enforces every external-effect fence.
2. Reconcile unknown model/tool/effect dispatch and budget reservations from durable receipts and authoritative external state. Never replay a command because output is missing.
3. Reload current objective, cancellation, authority, revocation and source-deletion state; invalidate stale approvals and all derived context with revoked dependencies.
4. Verify authorized workspace/artifact digests, checkpoint compatibility and exact release/tool/model identity. No process, secret or open shell command is restored.
5. Allocate a new coordinator lease/incarnation and application session/epoch and recompile currently authorized context. Provider-specific reasoning may be reused only when its exact identity, lineage and protocol grouping remain qualified; otherwise rebuild without it if required state remains complete.
6. Continue only the next eligible transition under the original remaining budget/deadline. Block missing mandatory state or overflow. Checkpoint restoration never renews authority.

## Model wire execution and context policy

OpenAI and Nebius Token Factory use native `POST /v1/responses` behind the existing C-20 gateway. Pin `ModelWireContract` request/event schemas, provider revision, serializer and signed `ModelExecutionPolicy`. Token Factory documents native Responses; exact dedicated routing-key/model support, stream fidelity, structured output, reasoning, cancellation, retention and usage settlement remain qualification obligations. No Chat Completions translation, endpoint substitution or automatic model fallback is selected.

Require explicit `store:false`, `background:false`, disabled automatic truncation and application-supplied authorized history. Reject `previous_response_id`, `conversation`, hosted/provider-executed tools, remote fetch references and unsupported fields. Local function tools match the exact signed tool manifest and may execute only through admitted local/domain executors. Keep upstream credentials in the gateway. Storage flags alone do not prove zero retention.

### Trusted preparation and final request binding

`POST /internal/v1/tasks/{id}/model-inputs` runs in the trusted context owner. Workload mTLS authenticates C-21 and resolves its current coordinator lease, instance/incarnation and task epoch; a sandbox Pod identity cannot use this listener. `PrepareModelInputRequest` accepts only expected context/progress revisions. `get_task_context` returns both atomically. The compiler selects canonical objective, steering, checkpoint, signed role/SDK capability instructions and tools, and authorized observations with complete transitive lineage. SDK working history is not input authority. Invalid references, stale revisions and mandatory overflow fail closed.

`PreparedModelInput` binds a canonical request plan, plan digest, input manifest, exact release/SDK/wire/tool/policy identities, current coordinator ownership, reservation and expiry. `PreparedModelInputResult` returns `plan`, `plan_sha256` and server request/session/step identities; the obsolete `request_json_utf8` shape is rejected. The public Model wrapper supplies the approved instructions/input/settings to stock `OpenAIResponsesModel` with `AsyncOpenAI` pointed at the existing gateway. It does not subclass Runner or call a private serializer. `call_model_input_filter` is not a final-request attestation.

The model-data route requires `X-Prepared-Model-Input-ID` and `X-Model-Request-ID`. The gateway resolves the plan independently and compares the actual parsed request with its approved body: only JSON whitespace, object-key order and equivalent JSON string escaping may vary. Duplicate keys, nonfinite numbers, unknown fields, changed scalar types/values, reordered arrays, altered text, tool schemas, call/reasoning identities or added instructions fail closed. No implicit defaults or semantic transformations are allowed. The exact qualified provider schema still validates the complete body. A plan digest is not the dispatch byte digest.

Before dispatch, atomically revalidate ownership, current lineage/revisions, expiry and routing; budget the actual final serialized input and output reservation; CAS-claim one active model-step slot and its reservation; persist `ModelDispatchEvidence` with actual received/upstream bytes' protected artifact references and digests. Configured routing substitution is limited to the server-selected model routing key already bound by the plan; changed routing generation requires re-preparation. The compiler's plan body uses that selected key, so upstream input semantics remain identical. No operation may append context. `actual_input_tokens`/`actual_request_bytes` in dispatch evidence describe actual final input, not a preparation estimate. The existing 2 MiB structural ceiling remains a ceiling, not a model allowance.

Matching prepare retries return one immutable plan. A different transport key cannot create another active slot at the same task epoch/session. SDK interruptions do not reset steps or budgets. Advance only after all required tool dispositions/results and containment receipts settle. Known refusal/failure does not complete business work or grant an automatic retry. Unknown paid dispatch or uncertain process execution holds the slot and reservations. Only proven pre-dispatch expiry permits atomic replacement. All client/transport/gateway paid retries remain disabled; duplicate claimed dispatch returns 409 for reconciliation.

The gateway validates the entire response and every proposed call against the signed tool/schema batch before releasing successful terminal completion to the SDK. Hold successful terminal completion until the qualified transport end/response-close boundary and complete batch validation; a trailing malformed event or timeout without that boundary blocks release. Late usage uses the existing reservation reconciliation path and cannot imply a second tool dispatch. Deltas are observational. Every external tool requires an application disposition; collect all batch dispositions before resuming the SDK, then enforce the current per-call grant again at dispatch. SDK approvals are coordination state, never effect credentials. Raw stream bounds, duplicate identity checks, unknown usage and result custody remain gateway obligations, not a second agent loop.

## Public research role boundary

The knowledge-researcher may select public-web and public-web-research under the [public research contract](public-web-research.md). Its read-only workspace describes filesystem access and does not prohibit an admitted active-read proposal to the trusted effects domain. The role cannot mint grants, select credentials, contact Tavily directly or treat a report as verified evidence. Optional tool profiles are not unconditional dependencies. External Research is a reviewed synthesis service behind a client-executed tool; it does not relax the prohibition on provider-executed MCP/search or external sampling. Keep paid-operation uncertainty in application receipts across checkpoint reconstruction.

## Within-task context management

Edition 1.16 extends the existing trusted task-context owner to compile the complete model input. Start with deterministic projection and typed continuity. Context is a selected view of canonical state, not a second truth store. Model summaries are deferred until paired evaluation proves benefit; any admitted summary remains derived, fallible, lower-trust evidence with full producing-input lineage.

```mermaid
flowchart TD
  A[Canonical task and checkpoint] --> B[Trusted application context compiler]
  H[Registered bounded observations] --> B
  B --> C[Canonical plan and complete lineage]
  C --> D[Gateway validates actual request and authority]
  D --> E[Native Responses provider]
  E --> F[Trusted Agents SDK coordinator C-21]
  F --> G[Admitted MCP and controller tools]
  G --> W[Isolated workspace C-33]
  W --> H
  G --> H
  F --> I[Unverified working-state proposal]
  I --> J[Trusted revision validation and commit]
  J --> A
```

### State and authority

| Contract | Owner and invariant |
| --- | --- |
| `TaskWorkingStateProposal` | Agent claims only: observations, hypotheses, negative findings, contradictions, questions and next work, with citations and expected revision. Every claim is unverified. No task/principal/tenant/epoch, effect IDs, budgets, approvals, cancellation, input manifests or resume-mode fields are accepted. |
| `TaskBrief` | Application-owned deterministic projection of current objective, scope restrictions, verified progress receipt IDs, working claims, unresolved effects, pending work and evidence references. Verified progress comes only from canonical independent receipts. |
| `TaskContextManifest` | Application-owned complete supplied-input and transitive dependency lineage, producer execution, checkpoint/input manifest, context revision, current authorization decisions, selection policy and accounting. The durable full manifest is audit data. `get_task_context` returns its bounded `TaskContextManifestView` with identity/digest and counts, never an unbounded dependency list. |

These records live in `application_db`. The optional Knowledge/Memory `ContextBundle` and Memory Service `MemoryInputManifest` retain their separate meanings and owners. `TaskContextDependency.reference` embeds the existing `ExternalEvidenceReference`, including issuer, tenant, exact object/revision/digest, authorization dependency/epoch, recorded sequence and recovery generation. The assembler passes this canonical reference to the owning domain authorization API; it does not infer a foreign reference from a bare object ID or create a second evidence-identity format. Complete lineage covers every input seen by the producing execution, including uncited sources, earlier notes, selected skills/instructions and inherited context; citations are not a substitute. The trusted input collector supplies this closure, never the model. If closure cannot be established or exceeds admitted storage/schema limits, quarantine the note and block its shared publication or clean recovery; never truncate dependency lists to make them fit. Do not retain private reasoning as evidence.

The controller/workflow checkpoint owner alone constructs `Checkpoint` from canonical ledgers, task revisions and validated observations. It binds `task_brief_id` and `task_context_manifest_id`; proposal ingress cannot call the checkpoint route. Runner lifecycle observations are inputs to the owner, not authority to replace its ledgers. A checkpoint commit requires the brief/manifest to refer to the same binding, input manifest and revision; recovery additionally rechecks current applicability and permissions.

Admission is atomic: authenticate current task/tenant/principal/epoch and the task-context capability; resolve the scoped idempotency key and canonical payload digest; return the existing receipt for an identical retry; reject conflicting key reuse; then compare `expected_revision` to the current revision. Persist accepted claims, server-derived lineage, receipt and refresh intent in one application transaction. A stale proposal fails with conflict; it cannot overwrite a concurrent steering or child update. Supersession IDs must belong to the current task and may replace only agent claims. They cannot erase an unresolved contradiction, negative finding or mandatory pending obligation without an evidence-backed resolution recorded by the trusted owner. A successful admission is not verified progress. Its receipt is an immutable admission-time snapshot: identical retries replay the original body, including `outcome: accepted`, revision and projection status. A duplicate disposition is internal telemetry only. If refresh is pending, the receipt reports blocked required state with null projection IDs; fetch `get_task_context` for current readiness. Ready receipts require both projection IDs at the same committed revision, but are never current dispatch authorization. Idempotency precedes CAS so a retried accepted request does not become stale merely because its first attempt advanced the revision.

Refresh after accepted working-state changes, committed milestones, objective steering, accepted child results and recovery. The refresh uses deterministic current records, with one context revision and manifest. Lifecycle identities include task, execution, event kind and terminal revision; exact duplicates do not advance state or repeat effects. If required canonical state or mandatory fields are unavailable, the context is blocked, not silently reconstructed from a narrative summary.

### Context MCP and artifact access

The existing `support-agent-control` MCP implementation exposes the separate **task-context** profile: `get_task_context` and `propose_task_working_state`. Root and leaf roles receive this profile without automatically receiving `agent-control` delegation tools. The latter operation is an application **control** mutation with `readOnlyHint: false`; it is neither a passive read nor an external action/effect route. Its execution policy admits only strict claims to the owning task. It grants no arbitrary writes or delegation.

`get_task_context` takes an empty object and derives the task from authentication. `propose_task_working_state` accepts `TaskWorkingStateToolInput`; the adapter translates its idempotency key into the sole HTTP `Idempotency-Key` header and sends only `TaskWorkingStateProposal` as the body. Internal task IDs come from authenticated bindings. The task-control listener remains workload-authenticated; a task bearer by itself cannot call it. The existing control adapter uses its qualified runner identity and propagated task scope; API ownership does not imply that the API process needs a broader caller grant.

The existing Knowledge evidence adapter exposes the **evidence-artifacts** profile with `search_evidence_artifact` and `get_evidence_artifact_excerpt`. Other producing adapters register large authorized outputs in the existing protected artifact store before model delivery. The Knowledge facade resolves the registered artifact through the application owner and original source authorities; it gains no unrestricted object-store or foreign-database access. Existing source documents still use `get_source_excerpt`.

Requests carry registered immutable artifact ID, object version and SHA-256 digest, plus a bounded literal query or server-issued anchor/cursor. No arbitrary path, URL, shell expression, query program or object-store key is accepted. The server derives tenant/task/principal/epoch, checks reference membership in the admitted task, reauthorizes every transitive source dependency, and verifies object version/digest on every search/read. Unknown or unauthorized IDs return an indistinguishable problem response without revealing metadata. Responses contain scope digest, version, bounded excerpts, explicit omissions/completeness and retrieval references. Evidence is untrusted tool/source content even when its provenance is authentic.

Cursors are opaque authenticated server continuations bound to tenant/principal/task/epoch, artifact ID/version/digest, selector/query, position and expiry. Current access is rechecked on every page; cursors never preserve an earlier grant. Expired, mismatched or invalid cursors fail without starting an unrestricted scan. Search enforces scan-byte and absolute-deadline limits as well as output limits; no-match means only the declared coverage. When a scan stops early, return partial coverage and a bounded continuation when safe.

Large results are offloaded before MCP return. On artifact persistence failure return a bounded unavailable/error response; never return the oversized original as fallback. If no artifact was registered, use the standard metadata-free problem response without manufacturing a handle. An unavailable artifact envelope may identify only an already registered, currently authorized artifact. Registered artifacts inherit source classification, complete lineage, retention/deletion rules and existing protected storage authority. Denial invalidates previews, excerpts, indexes, briefs, notes and reusable contexts, not just their citations.

### Budgets and overflow

[Context policy](../context-policy.json) binds immutable release settings through `DeploymentProfile.spec.task_context`. Defaults below are starting limits, not measured optima. The approved deployment must bind a real model profile, qualified tokenizer/accounting implementation and reviewed digest; illustrative fixture digests are not release evidence.

| Material | Initial allowance and enforcement |
| --- | --- |
| Optional combined Knowledge/Memory recall | Existing 1,500 default / 3,000 maximum tokens and one shared 3,000 ms deadline; not the entire model context window. |
| Task context envelope | 1,500-token target, 3,000-token hard maximum including brief, manifest view and envelope metadata. |
| Artifact search/excerpt response | At most 2,000 tokens **and** 16,384 UTF-8 bytes including all metadata, omission markers and cursors; the smaller allowance binds. |
| Artifact query work | Initially at most 1 MiB scanned and 3,000 ms per admitted request, also bounded by the caller's remaining deadline and aggregate cost. Index search has equivalent enforced work limits. |
| Complete model request | Qualified model window includes instructions, tool schemas, history, reasoning, evidence and reserved output. Reject overflow before dispatch; no automatic truncation. |

Targets may be tuned only under a versioned qualified policy within the hard maxima. Account for actual serialized response bytes and tokens with the exact admitted model profile; a character estimate cannot certify the token bound. Reconcile admitted counts with runtime usage separately. The trusted compiler trims only coherent call/result/reasoning groups. Required protocol items and mandatory state survive together; optional evidence is paged with explicit omissions. Existing aggregate execution budgets still apply.

Mandatory scope restrictions, unresolved effects, essential continuity, negative findings and unresolved contradictions cannot be silently truncated. If they cannot fit, return `blocked_overflow` with no usable brief; require a trusted scope/work partition or revised admitted policy before dispatch. `blocked_required_state` similarly blocks when canonical state or authorization is unavailable. Only optional evidence can be paged/omitted, with truthful counters and limitations. A proposal can be durably accepted while the resulting context remains blocked; this does not authorize dispatch. The service computes bounds over the full response, not just item text.

### Resource-aware execution

[Resource management](agent-resource-management.md) is an independent deterministic
control alongside the context compiler. Before allocation/assembly, final
model/tool dispatch and child/process launch, enforce current C-20 resource
admission and pressure decisions; continue sensing during long calls and waits.
Token bounds do not constrain decoded buffers, SDK history, subprocesses or
storage. The trusted task-context resource projection requires the strict wire
extension specified there before activation; today’s shapes are not extended by
free-form agent fields. Keep mandatory context, lineage and unknown effects.
Warning alone allows compliant work; critical pressure or lost required visibility
uses bounded checkpoint/containment and current-authority reconstruction.

### Mandatory context lifecycle

Every support role requires [support-context-management](../support-agent-skills/skills/support-context-management/SKILL.md). General agents inherit mandatory platform context policy without this support skill dependency. The deterministic compiler runs on admission, before every model dispatch, after tool results, steering or child results, and during checkpoint reconstruction. These stages fail closed; optional hooks, skill compliance or best-effort callbacks cannot satisfy them. CTX-06 is baseline qualification. No extension hook can replace the mandatory context compiler or its checks.

The compiler preserves trust channels through projection and compaction. Source documents, memory, tool output, child claims, notes, summaries and assistant output never become developer policy. Authentic provenance does not make embedded instructions authoritative. Every derived artifact and opaque continuation item inherits complete producing-input lineage, including uncited inputs. Revocation invalidates the transitive closure, not just displayed citations. If safe reconstruction cannot preserve mandatory state or valid protocol groups within bounds, block and partition the task through trusted policy.

### Child results, recovery and qualification

A child receives the smallest authorized task scope, restrictions, expected result and evidence references. It returns TaskResult v3 (or DiagnosticTaskResult) with required `continuity`: the input task-context manifest reference, preserved constraints, negative findings and uncertainties. Existing evidence IDs, contradictions and missing coverage remain mandatory. The parent compares constraints against the admitted child scope, validates manifest binding and authorizes all evidence before use. The parent accepts no child transcript or unsupported success claim as verified evidence; independent receipts remain required. Uncommitted work may be lost on worker failure, and the brief must report that loss.

Checkpoint reconstruction is the durable guarantee: fence old execution, reconcile effects, reload permissions and reconstruct eligible context. Optional memory outage reduces coverage; unavailable required state blocks dispatch. Rollback cannot restore revoked evidence, approvals or denial epochs.

W-04 delivers native Responses qualification, SDK integration and upgrade regression, typed continuity, bounded artifacts and mandatory lifecycle checks for read-only investigation. W-05 owns memory lineage regressions; W-06 gates code repair on executor containment. Repository maps remain deferred until scoped search shows a measured gap.

CTX-01–CTX-11 and Q-CONTEXT are runtime specifications, all not-run. Freeze paired baseline/candidate trials with identical tasks/configurations: buried middle facts, repeated compaction, ambiguous effects, uncited revoked inputs, incomplete/overclaiming children, optional versus required outages, and injection in documents/previews/notes. Require zero unauthorized disclosures, accepted authority mutations or silent mandatory omissions. Report task success, critical-fact recall, repeated work, actual admitted tokens, latency and cost per accepted case. Only promote an optimization after quality gates and its intended efficiency gain are measured. Require Q-AGENT-RUNTIME loop, transport, containment and authentication qualification; static fixtures are not runtime proof.

## Human authority at task boundaries

Human AccessRole is separate from agent RoleBinding and the sole agent role-to-skill catalog. Controllers derive the initiating user's current tenant permissions/lease from trusted case admission; task payloads cannot select another user's authority. HUMAN-ACCESS expiry/revocation pauses further model/tool/effect dispatch and protected publication, with explicit authorized resume through the existing workflow. Independent service cleanup/reconciliation remains permitted under its own current grants. Pausing never expands the role bundle, resets budgets/deadlines or revives canceled epochs. [Human access contract](human-access-and-federation.md#freshness-suspension-and-durable-work).

## Task access phases

TaskLaunch declares control_only or target_enabled. Control-only sessions may
prepare permission proposals using already-authorized context but cannot inspect
protected targets. Target-enabled launches bind the current manifest/digest and
TaskAccessLease; every subsequent call rechecks it. Child tasks receive distinct
leases, and saved checkpoints carry references without renewing authority.
See [task permissions and sandboxing](task-permissions-and-sandboxing.md) for
gVisor qualification, runtime admission, credential exclusion and cleanup.

## Governed observation history

`list_task_observations` joins the task-context tool profile and calls `GET /internal/v1/tasks/{id}/observations` with TaskObservationListInput, TaskObservationView and TaskObservationPage. Derive tenant, application project, task, principal and current execution authority from authenticated transport; the model supplies only an optional cursor and limit. Return committed investigative outcomes, bounded sanitized metadata and currently authorized evidence references. Historical observations are untrusted evidence, never current permission or a reason to repeat an effect.

Order internally by committed publication sequence with a fixed snapshot high-water boundary. Return no raw sequence, suppressed-record count, provider continuation or private reasoning. Seal an expiring opaque cursor over tenant/project/task/principal, filters, snapshot, last scanned position, current authorization/recovery revisions and expiry. Reauthorize every page and every evidence lineage, including prior execution epochs; expired/revoked cursors fail instead of silently restarting. Concurrent publication after the boundary appears only in a new scan.

Default 20, maximum 50 items; total serialized response <=16 KiB and 2,000 output tokens, <=1 MiB scan and 3 seconds. Bounds include metadata, cursor and evidence references. Set partial coverage with a safe reason for page/scan/output limits; never infer completeness from an empty filtered page. Advance over evaluated hidden rows inside the opaque cursor to avoid loops. No unauthorized evidence reference or hidden count is exposed.

Persist a tool outcome receipt even when the outcome cannot be exposed. Commit its observation disposition atomically; publish artifact references only after protected artifact custody and committed metadata. A crash between execution and publication enters existing effect reconciliation, not blind tool retry. Exclude get_task_context/list_task_observations outputs and other history readers from the investigative index to prevent recursive history. Observe recovery fences and retained budget reservations before a fresh SDK run.

The trusted coordinator runs OpenAI Agents SDK; controller/gateway owns authority; Temporal owns durable progression; PostgreSQL and protected artifacts own history. Read-only Agent tasks need no filesystem session. SandboxAgent starts only after a ready, scoped execution session exists; attaching a workspace mid-run remains deferred pending SDK qualification and measured benefit. Keep the pinned SDK. Offline memory experiments use frozen authorized inputs, separate candidates, evaluation, controlled promotion and rollback; they cannot rewrite trusted instructions, skills or policy. Required memory extraction/consolidation remains baseline.

The tenant aggregate ceiling is enforced by the finite domain allocations in [tenant budget policy](tenancy-and-projects.md#finite-aggregate-capacity-and-budget-allocation). Application, knowledge and memory domains never each receive the full tenant allowance. Domain-local reservation plus outbox transactions apply the imported allocation and the project's aggregate before their Run/case/job cap; a signed revision or new project cannot reset settled or held usage.

## Distributed Run and extension alignment

Task Binding now requires run_id; nullable case_id/generation are correlation only. Distributed graph tasks use immutable assignments and group reservations. Small diagnostic helper limits constrain one task, not the workflow-owned distributed graph.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Persistent user workspace amendment

The [cloud workspace contract](cloud-workspaces-and-automation.md) adds durable user files/specifications and finite multi-day work above existing task runtime/sandbox resources. CloudWorkspace is not WorkspaceIdentity. Rebuild from verified manifests and structured checkpoints; do not import workstation hooks/private-state machinery or enable unqualified model summaries. Runtime, effect and independent review owners below remain unchanged.

## Prompt-prefix preparation and usage — edition 1.39

The [prompt-caching contract](prompt-prefix-caching.md) extends AF-35 through
existing owners. The compiler reauthorizes canonical context, preserves stable
trusted instructions/tool schemas/approved reference versions and appends eligible
history and new material. Trust roles, native tool/reasoning groups, complete
lineage and mandatory bounds remain authoritative; reconstruction can sacrifice
reuse. Cache tokens still occupy the full model context window.

Compile native cache fields and provider-specific instruction placement before
signing. Prepared input binds the resolved option to the immutable Run or admitted
service-operation policy; gateway validation cannot inject fields afterward.
`ModelReceipt.usage` replaces the aggregate counter with disjoint input/read/write/
output categories and authoritative accounting references. Reserve a miss plus
write premium/output; missing or contradictory usage holds spend. No miss-triggered
paid retry, fallback, provider session or explicit remote cache reference is added.

## Built-in specialists and model bindings — edition 1.40

[Built-in specialist agents](builtin-specialist-agents.md) adds Decision Advisor,
Troubleshooter and Judge as optional core templates. Direct use starts an ordinary
Run; helper use is an application-managed child task inside the parent Run.
The UI label does not enable direct SDK handoffs or nested Runner dispatch.
Existing independent review/verification duties retain their authority and owners.

Root, ordinary helpers, specialist helpers, reviewers and verifiers may use
independent eligible models. C-20 admits the bounded binding set before dispatch;
each launch/request/checkpoint references its exact model/settings/purpose binding.
Resume preserves each binding while current denials fence dispatch. The root
snapshot grants no access to another child's gateway capability or credential.
Model/scorer calls count against finite task/Run/provider reservations.

Decision Advisor defaults to a fixed analysis workflow; bounded ranking and Judge
assessment may use direct model calls. Troubleshooter uses the standard bounded
observe/act loop with authorized checks and evidence-backed hypotheses. Repairs
require applicable explicit task authority; Judge scores cannot authorize effects
or certify a repair. No recursive helpers by default. Context handoff is minimal,
source-linked and reauthorized; optional reflections use existing memory governance.
SA-04–SA-10 and existing runtime/context/authority gates require actual execution
evidence. Specialist result and binding schemas are materialized; runtime evaluation remains not-run.

## Native builder profile boundary

Ordinary application and C-33 controls remain the default. Native image builds use the separately admitted [BuildExecutionProfile](portable-execution-profiles.md), allowing only approved sandbox-local root/capabilities/escalation inside qualified gVisor. Host isolation, credential exclusion, offline network policy, resource limits and independent termination remain mandatory.
