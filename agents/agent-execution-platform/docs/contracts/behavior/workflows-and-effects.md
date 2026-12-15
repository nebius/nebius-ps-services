# Workflows and effects

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [One case lifecycle](#one-case-lifecycle)
- [Workload contracts](#workload-contracts)
- [Ordered commands, admission and Temporal handoff](#ordered-commands-admission-and-temporal-handoff)
  - [Identities and immutable envelope](#identities-and-immutable-envelope)
  - [HTTP admission versus domain command identity](#http-admission-versus-domain-command-identity)
  - [Closing without losing accepted commands](#closing-without-losing-accepted-commands)
  - [Explicit reopening across generations](#explicit-reopening-across-generations)
- [Retry, timeout and failure ownership](#retry-timeout-and-failure-ownership)
- [Effect identities and the authorization commit point](#effect-identities-and-the-authorization-commit-point)
- [History, rollover and projection protocol](#history-rollover-and-projection-protocol)
- [Temporal–agent lifecycle protocol](#temporalagent-lifecycle-protocol)
- [Approvals, steering and cancellation](#approvals-steering-and-cancellation)
- [Workflow catalog and lifetime boundaries](#workflow-catalog-and-lifetime-boundaries)
- [Recurring work and ingestion backpressure](#recurring-work-and-ingestion-backpressure)
- [Task Queues, fairness and overload](#task-queues-fairness-and-overload)
- [Alternatives and scope of the decision](#alternatives-and-scope-of-the-decision)
- [Service-owned effect authority](#service-owned-effect-authority)
- [First Case Jira effect profile](#first-case-jira-effect-profile)
  - [Separate preparation and effect admission](#separate-preparation-and-effect-admission)
  - [Current authority and SQL ownership](#current-authority-and-sql-ownership)
  - [Distinct workload purposes](#distinct-workload-purposes)
  - [Bounded dispatch, uncertainty and accounting](#bounded-dispatch-uncertainty-and-accounting)
  - [Implementation and verification boundary](#implementation-and-verification-boundary)
- [Public Research effects and tool accounting](#public-research-effects-and-tool-accounting)
- [Human identity freshness and resume](#human-identity-freshness-and-resume)
- [Task access workflow](#task-access-workflow)
- [Application project boundary](#application-project-boundary)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [User automation amendment](#user-automation-amendment)

## One case lifecycle

See the [system diagram](../system-design.md#diagram-2).

The [ASA/AEP boundary](asa-aep-api-boundary.md) separates the deterministic
CaseWorkflow from agent execution. Intake commits a ticket, command/receipt and
workflow-start intent with no AEP Run, runtime allocation or execution
reservation. The closed intake accepts message, project and optional source,
never agent, team or model selection. AEP execution unavailability cannot block
valid ticket persistence. `Case.run_id` remains null until a later investigation
is admitted; `execution_health` reports CaseWorkflow health, not agent health.
Execution authorization and steering are null before admitted work, and
`delivery_status=not_requested` precedes any notification intent.

Temporal owns these transitions; PostgreSQL exposes their idempotent read projection. Investigation has finer phases such as scoping, discovery, baseline, hypothesis testing and validated cause. Code work uses bounded child phases ([Workflow catalog and lifetime boundaries](workflows-and-effects.md#workflow-catalog-and-lifetime-boundaries)): prepare/patch/test/review, then—after any parent-owned approval wait—integrate/deploy/verify. A child never owns an indefinite approval wait.

Track Jira synchronization, notification delivery and agent-task state separately from case outcome. A verified case can be resolved while its Slack message is pending or Jira transition needs retry. Display those distinctions. Do not repeat a completed remediation because a notification failed.

ASA owns resolution from independently verified, currently authorized evidence;
Run completion alone cannot resolve a ticket. An ordinary message adds information
without starting execution, changing an objective or enlarging authority. With
no admitted Run, ticket controls do not invent task effects or execution grants;
reauthorization without admitted work rejects.

Cancellation is available from every active state, including execution and verification. The diagram abbreviates these edges: every active state can enter `CANCELING`, which becomes `CANCELED` only after cleanup and effect reconciliation, or `BLOCKED` with `reconciliation_required` when that cannot be established within the cleanup budget. Cancellation fences new effect admission immediately at its database commit ([Approvals, steering and cancellation](workflows-and-effects.md#approvals-steering-and-cancellation)). Already admitted effects may finish. It does not undo a merge or external change; compensation is a separate authorized action. Business state, technical execution health and delivery state are separate fields.

## Workload contracts

| Workload | Behavior and owner | Budget / acceptance contract |
| --- | --- | --- |
| Interactive support | Temporal case workflow plus bounded agent investigation; application owner | Per-task deadline, tool/model/parallelism/spend caps; independently verified resolution or explicit unresolved outcome. |
| Online knowledge/memory retrieval | Deterministic query pipeline; retrieval owner | Authorized candidate limits, token allocation, freshness, latency and relevance measured under ACL filters. |
| Source capture and embedding | Temporal workflow with bounded Activities; connector/data owners | Corpus/rate/concurrency limits, resumable cursors, no stale publication, provider data policy and capture/index lag. |
| Memory extraction/consolidation | Deterministic workflow with bounded model operations; memory owner | Schema validity, grounded facts, lineage, no false verification, finite retries and cost per eligible memory. |
| Diagnostics and remediation | Bounded agent proposals plus deterministic collectors/executors/verifiers; site owner | Target/risk/impact limits, explicit authorization, effect receipts, acceptance checks and safe cancellation. |
| Evaluation and release | Deterministic fixtures plus expert-reviewed semantic grading; evaluation owner | Frozen dataset/release, security invariants, quality/variance/cost thresholds and reproducible evidence. |

No training or fine-tuning pipeline is required. No extra multi-agent framework, vector database or message broker is selected. Separate graph engines and memory libraries are deferred. Baseline qualification targets the selected SQL graph; any future engine change requires an explicit architecture amendment. Workload sizes, business latency targets and cost ceilings are deployment inputs; omitted ceilings fail validation rather than becoming unlimited.

## Ordered commands, admission and Temporal handoff

**Selected protocol:** application PostgreSQL holds authenticated immutable commands; Temporal decides and records their workflow interpretation. A small `commands_available` Signal wakes the workflow. It carries only a binding ID and high watermark, never approval authority, a full prompt or a trusted completion result. The workflow drains the command stream through Activities. Signals are coalescible wakeups; a durable timer supplies a repair path. This is one workflow scheduler with a transactional transport bridge.

Temporal acknowledges a Signal before the workflow necessarily processes it. Updates can return a workflow result, but do not make the application transaction atomic with Temporal. Queries read workflow state and must not mutate it. The baseline therefore uses Signals for wakeups and application command receipts for outcomes; Updates and Update-with-Start are not additional business command paths. [Python message passing](https://docs.temporal.io/develop/python/workflows/message-passing)

### Identities and immutable envelope

| Field / record | Required meaning |
| --- | --- |
| `case_id`, `case_generation` | Stable case identity; each explicitly authorized reopen increments generation. A terminal generation is never implicitly restarted. |
| `workflow_binding_id` | Durable registry entry for exactly one case generation, child phase or independent job; includes namespace, workflow type, workflow ID and intended release. |
| `workflow_id` | Opaque, bounded value such as `case/<tenant-token>/<case-token>/g<generation>`; no user text or sensitive names. Run ID identifies a Temporal execution attempt, not a business action. |
| `command_id`, `payload_digest` | Tenant/source-scoped idempotency identity plus digest of canonical immutable input. Reuse with another digest is a conflict. |
| `sequence` | Allocated under the binding's row lock in the admission transaction; committed sequence is gap-free within that stream. Do not use a PostgreSQL sequence as a commit-order proof. |
| `kind`, `schema_version`, `payload_ref` | Typed command with protected immutable payload reference. Unsupported versions are rejected, not silently translated. |
| Authority context | Verified actor, tenant, objective revision, policy reference, admission time, deadline and expected state/version when relevant. These do not waive current authorization at execution. |
| Command receipt | `received`, `applied`, `rejected`, `expired` or `reconciliation_required`, with reason and transition identity. `applied` means accepted into the business transition, not that remediation succeeded. |
| Handoff record | Separate `pending`, `notified`, `blocked` transport state; stores attempt/ack evidence. It never substitutes for a command receipt. |

1. Authenticate and authorize intake. Resolve committed API duplicates before new-state preconditions. For ordinary new commands, in one short transaction lock the case fence then the registered binding row, check admission openness and limits, deduplicate the source command, allocate its sequence, store input and insert an outbox wakeup. Creating a case also creates exactly one workflow-start intent. Explicit reopening uses the sealed-predecessor transaction below instead of appending to a closed stream. Return HTTP `202` and `command_id` only after commit; Slack receives its platform acknowledgment within its deadline.
2. Relays claim bounded batches with expiring claims and compare-and-set completion by claim token. Network calls occur outside database transactions. A lost reply can repeat a handoff; claim expiry does not change the command identity.
3. Start only from the registered start intent, using explicit Workflow ID conflict `FAIL` and reuse `REJECT_DUPLICATE`. On AlreadyStarted, verify the binding and initial input identity before recording success. A follow-up uses Signal against the existing Workflow ID without pinning an obsolete Run ID; a transient rollover race retries the same wakeup. Never use Signal-with-Start for follow-ups.
4. Signal handlers are synchronous and nonblocking: validate shape/binding and raise an in-memory high watermark. No I/O, business transition or effect is performed in a handler. The main event loop serializes commands and timer/task outcomes and fetches bounded ordered batches with `load_commands_after(last_applied_sequence)` Activities.
5. For each command, the workflow validates the expected objective/state, computes a deterministic decision and invokes an idempotent `commit_transition` Activity. That transaction writes its final receipt and contiguous processed-command cursor together, plus the versioned projection/event and required effect/notification/outbox intents when there is a Case business transition. A final rejected or expired decision with no business transition records no projection or Event. The workflow advances its cursor only after the Activity result. A repeat returns the identical saved receipt; a different digest for that identity fails closed.
6. While waiting for a human, child, agent task or dependency, the main loop must still service commands and deadlines. It selects among wakeups, task/child completion and durable timers; it does not block command processing on an entire investigation. Initial repair polling is every 60 seconds with deterministic per-binding staggering. Fetch at most 100 commands per batch and bound admitted command backlog. Both are qualification values.
7. `notified` means only Temporal accepted the wakeup. A reconciler checks durable commands without final receipts and registered workflow lifecycle. It resends wakeups for running chains; it never starts a new generation on NotFound. A missing start is retried only within the valid original start-intent window. Failed, timed-out, terminated or unexpectedly absent executions enter operational recovery ([Technical failure, Reset and multi-store recovery](operations-ha-and-recovery.md#technical-failure-reset-and-multi-store-recovery)).

The retained name last_applied_sequence denotes the highest contiguous durably
resolved command sequence: applied, rejected or expired. It does not mean only
receipts whose status is applied. A received or ambiguous command cannot advance
this cursor or be skipped to process a later command. This cursor is separate
from the Case Event cursor, which advances only with committed Events. Preserve
one Case projection-version increment per appended Case Event in this protocol;
a receipt-only negative decision advances neither. Replay returns the exact saved
receipt and never invents another event or alters its projection_version.

The start-intent registry outlives Temporal retention. Temporal Workflow ID uniqueness alone cannot protect against reuse after histories expire. On first execution, a registration Activity checks that the generation is open and the immutable start identity is still authorized before any task/effect is allocated. Retired, sealed or indeterminate old starts are quarantined. An unresolved start acknowledgment approaching retention is an operator incident, not permission to recreate a case.

`Command` and `CommandReceipt` both retain `workflow_binding_id`. The registered tenant/binding identifies one stream; uniqueness is `(tenant_id, workflow_binding_id, sequence)`, with an independent immutable command ID/digest. A child retains its case generation fence but owns its stream cursor. Acquire the case fence before the binding row, using stable binding order when more than one is needed; no child operation reverses that lock order. A case seal also verifies every registered child is settled/sealed, while a child seal cannot seal the case. Load/commit/repair operations always receive the binding explicitly. Resolve it from admitted ownership, never a model-provided destination. `delegation` is the parent-stream admission command; `task_result_available` is the exact result-wakeup kind in the owning stream. The obsolete `task_result` kind is rejected. X-26 covers parent/child sequence independence and wrong-binding delivery.

A null `run_id` is valid only for a real Case-bound command/receipt with its
generation and workflow binding; ownerless combinations reject. The typed
`investigate` command uses this same journal to persist the immutable execution
intent, receipt, exclusive Case slot and outbox before an ASA-to-AEP API call.
`SupportCaseReference.admission_command_id` identifies that stored authority.
The relay calls outside database transactions with the original semantic identity.
AEP authenticates the scoped ASA workload and current invocation authority,
deduplicates the command and atomically admits one Run/snapshot/reservation/start
intent. ASA records the returned binding against the expected generation and
intent. A lost reply or cancel-before-bind retains the slot until the possible
Run is reconciled; unknown, canceling and draining work cannot be replaced by a
fresh-key request. No second Provision ledger, direct AEP-table write, scheduler
bypass or workflow engine is introduced.

### HTTP admission versus domain command identity

The [API retry contract](channels-and-public-api.md#retry-identity-and-asynchronous-outcomes) and `API-IDEMPOTENCY` protocol own transport deduplication. The sole header key includes authenticated actor/operation/target scope; body `client_request_id` is not accepted. Resolve committed duplicates before new-command version/seal checks, after fresh access checks. Retain the command's semantic identity through all relay/Activity retries; transport deduplication does not replace immutable domain identities. Same-key response replay returns the original admission result; poll the linked route for current state.

Memory governance is an independent `MEMORY-REQUEST` job, not a case command. Commit request/receipt/top-level workflow-start outbox and, for deletion, the denial barrier together. Use `memory-request/<opaque-id>` with tenant/memory/request binding and the same start conflict/reuse/recovery rules as independent notification jobs. Case closure/cancellation does not abandon this job. Temporal owns its finite retry/deadline policy. Recovery-safe denial acknowledgment requires independent journal durability; retention holds affect purge, not read denial.

### Closing without losing accepted commands

Before returning, the workflow drains commands, has no unaccounted active child/task, and calls `seal_generation(expected_last_sequence, terminal_transition_id)`. Under the same row lock used by admission, this Activity either finds newer commands and returns `retry_drain`, or atomically records the terminal projection, final notification intent/outbox and closed admission marker. A lost Activity reply returns the existing seal receipt. New user messages after sealing are retained as explicit closed-generation outcomes or routed through a separately authorized new-case/reopen request; they cannot disappear or silently reopen work. Late task results remain audit evidence and cannot advance a sealed generation.

A technical crash between seal and Temporal close may leave a sealed generation with a still-open execution; replay finishes the recorded close. A technical close without a seal is an operational failure, never an inferred successful case outcome. UI responses distinguish `received`, workflow processing, business outcome and execution health.

### Explicit reopening across generations

`POST /v1/cases/{id}/reopen` is a new admission owned by the existing case domain,
not a command appended to the sealed stream. `CaseControl.generation` and
`expected_objective_revision` identify the current sealed predecessor. `reason`
is an immutable explanation, not a replacement objective or permission grant.
Preserve the case/Jira identity and latest objective/revision; a changed objective
still requires explicit steering after admission. A rejected intake requires a
new corrected case, not a reopen that bypasses its original validation.
Require the original Case-create command to have an applied receipt. A
rejected or expired initialization cannot become reopenable merely because
its later sealed business phase is unresolved. A later login cannot replace
the original initialization authority.

After current authentication, case/source access and the permission required by `reopen_case`,
resolve `API-IDEMPOTENCY` first. An exact committed retry returns its original
admission receipt even if the successor has progressed or sealed; changed bytes
conflict and expired keys retain the existing tombstone behavior. Fresh access
checks still apply to receipt replay. A new key cannot reuse a stale predecessor
to create another successor.

For a new admission, acquire the existing deployment/recovery and stable case
fences, predecessor binding and affected authority/budget records in canonical
order. Under those locks, compare the expected generation/objective revision and
require a durable seal with phase `resolved`, `unresolved`, `canceled` or
`blocked`. Require `cleanup_pending=false`, no `recovery_required` execution
health, settled/fenced old tasks and descendants, and no uncontrolled writer or
unresolved target-changing effect. A blocked predecessor is eligible only after
the recovery owner establishes these conditions; reopening never performs or
waives recovery. A sealed Temporal execution may finish its already-recorded
close, but cannot regain investigative authority. Failed preconditions return
the existing `409` conflict without creating a generation or command; current
permission, resource-limit and dependency failures retain their existing typed
HTTP outcomes.

In **one application database transaction**, compare-and-set the case head from
`g` to exactly `g+1`; create a distinct generation and registered workflow/start
identity; and insert the first command (`kind=reopen`, `sequence=1`), its
`received` receipt, the new `received` case projection, `case_reopened` event and
start outbox. Command and receipt name **g+1** and its new binding; the immutable
payload retains the original request naming **g**. Store the predecessor and
successor linkage with that command. The old binding, seal, commands and outcomes
remain immutable. Unique predecessor-to-successor and case/generation constraints
prevent different-key races from creating two successors. A duplicate or lost
reply returns the same receipt/start identity; no partial commit is visible.

The newly registered `CaseWorkflow` consumes that command through the normal
transition path, rechecks current authority and begins fresh triage. Outbox repair
uses the same start intent and normal conflict/reuse policy; startup failure
cannot allocate another generation or replay the old workflow. `202` means
durable admission, not successful startup or investigation.

The currently authorized reopener becomes this generation's initiating human.
Check that person's current identity lease and ticket/source permissions;
reopening creates no Run or execution authority. Copy no predecessor approval,
task capability, task epoch or executable context.
Retain historical denials and monotonic security/recovery fences. The current
projection clears predecessor `steering` and `cancellation` and leaves execution
`authorization` null; predecessor history remains available under current rights.
Historical evidence is usable only after current entitlement and complete lineage
checks. Late old commands/results remain bound to their original generation and
cannot advance the successor.

Preserve the **case aggregate budget ledger**, settled spend and held reservations.
Later root/task allocations draw from its remaining admitted balance and current
tenant quotas; reopening grants no refill, refund or quota bypass. Pending billing
may remain conservatively reserved after execution is proven quiescent. Exhausted
or indeterminate execution allowance blocks investigation admission, not ticket
reopening alone. Ticket limits and predecessor cleanup still apply. A fresh finite
generation deadline comes from current policy, clipped by any case/tenant hard
deadline; predecessor deadlines never change. Reopening is distinct from replay,
Continue-As-New, steering and authorization resume, which cannot renew budgets or
deadlines.

Generation-sensitive Jira dispatch serializes with the same stable case fence.
Before admitting the successor, reconcile already submitted/unknown old status
updates; atomically suppress unsubmitted obsolete updates with durable denied
receipts. Do not rewrite their payloads for the new generation. Independent
historical notifications can finish, clearly labeled with their generation;
their completion may update their own delivery records but never the successor's
business or delivery projection. Case-wide conversation, event sequences and
`projection_version` remain monotonic across reopening. SSE `case_reopened`
causes an authorized Case reload and invalidation of generation-bound UI state.

X-39 requires real concurrent admissions, lost-response/startup-failure recovery,
stale authority/results/Jira delivery, accounting and reload trials. Synthetic
contract fixtures do not establish those runtime outcomes.

## Retry, timeout and failure ownership

Workflow code is deterministic: use SDK time/timers and deterministic identifiers; do not read wall-clock time, environment settings, databases, mutable files, network services or models directly. Fetch immutable configuration snapshots through Activities and record their identity; current revocation and action authority remain gateway checks. Keep the Python workflow sandbox enabled, but treat it as a replay aid, not a code-execution security boundary. [Python sandbox](https://docs.temporal.io/develop/python/best-practices/python-sdk-sandbox)

| Boundary | Retry owner | Rule |
| --- | --- | --- |
| Source delivery before admission | Source platform | Durable uniqueness; finite upstream delivery can leave recoverable gaps. |
| Outbox → Temporal | Relay | Retry the same start/wakeup; capped backoff and alerting, no silent deletion of accepted intent. |
| Workflow → Activity | Temporal | Explicit timeout/retry class below; errors classified by adapter. |
| Agent session failure | Temporal task orchestration | Explicit recovery decision after fencing; Activity retry never invents a new agent task or epoch. |
| Remote effect | Temporal schedules; gateway reconciles | Unknown outcome invokes reconciliation, never an unconditional second mutation. |
| Agent tool/model reasoning | OpenAI Agents SDK loop with governed Model wrapper inside task budget | No independent business retries or approval authority. |
| Pod desired state | Controller | Realize the existing allocation; no autonomous second writer. |

**Initial Activity profiles, to qualify:** `Schedule-To-Close` includes queueing, execution, retries and backoff. `Start-To-Close` caps one attempt. The earliest absolute business deadline always wins; all durations are clipped to remaining budget. An API request timeout is not a workflow cancellation. [Activity timeouts](https://docs.temporal.io/develop/python/activities/timeouts)

| Activity class | Start-To-Close / Schedule-To-Close | Retry policy and disposition |
| --- | --- | --- |
| Inbox read, projection commit, task allocation/inspection | 10 s / 60 s | Up to 5 attempts; exponential backoff from 1 s, coefficient 2, cap 10 s. Storage outage parks the workflow with an explicit delayed status; renewed retry windows consume a finite outage budget. |
| Bounded safe source/target read | 30 s / 2 min | Up to 3 attempts; backoff 2 s, coefficient 2, cap 15 s. Permanent authorization/schema errors are not retried. |
| Effect submit / notification send | 30 s / 90 s | Up to 3 adapter entries only when the same intent is enforced. Every entry first reads its ledger; `submitted` or `unknown` reconciles instead of resubmitting. Remote call deadline < Activity deadline. |
| Chunked ingestion, extraction or independent verification | 5 min / 15 min | Up to 3 safe attempts; heartbeat timeout 30 s for work that can report progress; checkpoint page/artifact IDs. Bound provider calls and charge duplicate/unknown usage conservatively. |
| Cancellation/fencing/reconciliation read | 15 s / 2 min | Up to 3 idempotent attempts. Exhaustion is a visible recovery requirement, not a successful cancellation. |

Do not apply a small Schedule-To-Start timeout as a generic retry mechanism; measure queue delay and bound it through Schedule-To-Close/admission. Heartbeats are throttled and help detect worker loss or deliver cooperative cancellation; they do not kill a timed-out process or prove that an effect did not happen. Local Activities are excluded for external effects, task allocation and durable projections. [Activity failure detection](https://docs.temporal.io/encyclopedia/detecting-activity-failures)

Expected failures use stable typed outcomes: `invalid`, `forbidden`, `stale`, `rate_limited`, `transient`, `permanent`, `budget_exhausted`, `unknown_effect`. Permanent/policy failures are non-retryable; rate limits return a cooldown for a durable timer rather than occupying a worker slot while sleeping. A model quality retry is a new budgeted task decision. Default Activity retries are not an acceptable unlimited application policy. [Retry policies](https://docs.temporal.io/encyclopedia/retry-policies)

Configure no automatic whole-Workflow retry for case/effect workflows. A programming exception or nondeterminism may repeatedly fail Workflow Tasks while the execution remains open; alert and repair its owning release. Expected business blockers are caught and projected deliberately. A technical failure, administrative termination or safety timeout is handled by lifecycle reconciliation and cannot be labeled `RESOLVED`.

Business deadlines are persisted absolute instants and durable timers: initial proposed limits are 2 hours per agent task/child phase, 24 hours per approval wait, 7 days per case generation and 5 minutes for cooperative cancellation cleanup. Deployment profiles may narrow or explicitly replace these finite values. No human wait holds an Activity slot. Continue-As-New never resets those deadlines or budgets. A technical chain execution timeout, if enabled, exceeds the business deadline plus cleanup margin; it is a last-resort limit whose abrupt closure still needs recovery. Security denial and hard spend enforcement continue outside Temporal during service outages.

## Effect identities and the authorization commit point

Persist one immutable `action_id` for a semantic operation, independent of Run ID, Activity attempt, worker build or retry. Bind it to case generation, task/objective revision, canonical argument digest, target, expected resource revision, policy, exact approval/grant, expiry and current effect-admission generation. Use `proposed`, `approved`, `submitted`, `succeeded`, `failed`, `unknown`, `denied`, `canceled` and `reconciliation_required` states. `submitted` means the gateway acquired dispatch authority; it does not prove the remote system received the call.

The trusted normalizer persists the complete immutable approval preview and binds `ActionProposal.preview_digest` into the canonical proposal digest. Preview template/target/precondition/criterion/review bindings must match the exact execution inputs; the human-readable target state and governed review artifacts must be available before approval. Public execution and verification outcomes remain separate from these immutable approved bytes.

Diagnostic experiments reuse this boundary. The trusted normalization described in [troubleshooting experiments](troubleshooting-method.md#experiments-remediation-and-independent-proof) binds the immutable experiment digest/context into `ActionProposal.diagnostic_experiment` and the canonical proposal digest. Its full controls are included in the exact public preview; validate equality against the stored experiment, not a rewritten model summary. Action admission atomically retains experiment/action/receipt linkage and enforces all admitted limits; unchecked experiment prose cannot reach an executor.

**Linearization point:** immediately before dispatch, the gateway locks the case/task authority and action/approval rows in a consistent order. After acquiring all authority locks, it samples fresh database wall-clock time with `clock_timestamp()` and validates cancellation/revocation generation, current owner epoch, action digest, resource preconditions, approval expiry/use allowance and budget. In that same transaction it stores the checked timestamp, consumes the one-use grant and moves the action to `submitted`. Transaction-start timestamps such as PostgreSQL `now()` are not valid expiry checks after a lock wait. A conflicting duplicate returns the existing state. Network I/O follows commit, outside the transaction. No database lease expiry recreates dispatch authority.

If cancellation commits first, effect admission fails. If the `submitted` transaction commits first, that attempt is in flight even if the socket write occurs later; cancellation reports that limitation and requests a stop. The system cannot promise an atomic transaction between PostgreSQL and an arbitrary external API. Enforce target-side idempotency/fencing where supported; otherwise require the previous writer to be quiescent and reconcile before any new attempt.

A crash after authorization commit but before the remote request is indistinguishable from an uncertain remote outcome unless the executor supplies durable evidence. A retry reads authoritative remote state or a durable executor receipt. If inconclusive, retain `unknown` and require reconciliation. An approval consumed by an unknown attempt is not automatically refunded. Freshly retryable pre-dispatch failures must be proven, not inferred from a timeout.

Coordinator owner leases contain task ID, instance/incarnation, lease ID/revision, expiry and monotonic epoch. Optional workspace records separately bind workspace ID, sandbox Pod UID and containment generation. Every task/execution capability request carries the epoch and current case effect-admission generation. Independent lifecycle-notification delivery uses its own service/intent authority as defined in [Durable Slack and Jira notifications](channels-and-public-api.md#durable-slack-and-jira-notifications); it cannot execute investigative or remediation tools. Gateways deny stale/expired owners; target execution must enforce its own fence or supported idempotency. Temporal timeout, Kubernetes termination, and lease expiry alone are not proof that a prior writer stopped. Compensation uses a new action ID, links the original receipt, obtains its own authority and is verified independently.

## History, rollover and projection protocol

Temporal history stores bounded decisions, identifiers and immutable references. Prompts, token streams, source bodies, large results and logs stay in protected storage. Application projections are not an alternate workflow checkpoint. A projection transaction may commit before the Activity result reaches Temporal; repeated `commit_transition` calls return the saved receipt for the same semantic transition.

Use `(workflow_binding_id, transition_sequence)` plus a decision digest and durable recovery epoch; preserve the sequence across Continue-As-New. Action/task/notification IDs remain semantic identities across retries. Different bytes for an already committed identity cause a recovery conflict, never an overwrite. Retain ordered transition receipts long enough to recover a known projection gap, but do not execute the business state machine by scanning those receipts outside Temporal.

Continue-As-New keeps Workflow ID and starts a new Run ID/history. Invoke it only from the main workflow after handlers finish. [Python Continue-As-New](https://docs.temporal.io/develop/python/workflows/continue-as-new)

**Selected rollover contract:**

- Request rollover at the earliest of the SDK suggestion, 4,000 history events or 4 MiB history size. Admission budgets reserve room for the largest active phase and shutdown sequence. Reject oversized payloads before scheduling; initial application payload cap is 64 KiB after conversion, with transport/codec overhead tested.
- Stop launching child phases, drain active Activities and child phases, finish message handlers and commit outstanding transition receipts. Do not carry live Activity handles or rely on child survival across parent rollover. Check headroom before starting a child; roll first if its worst-case event budget does not fit.
- A detached agent task may remain active because its lifetime is in the task registry ([Temporal–agent lifecycle protocol](workflows-and-effects.md#temporalagent-lifecycle-protocol)), not a pending Temporal Activity. Carry only its stable task/binding/epoch references; the new run inspects and reattaches without relaunching. Do not switch the agent runtime or its task release during this handoff.
- Carry versioned, bounded state: case/generation, workflow binding, business phase, objective and recovery epochs, last applied command and transition sequence, current task/proposal IDs, immutable configuration refs, outstanding action/approval refs, absolute deadlines, spent/reserved budgets and wakeup watermark. Approval rights are rechecked through Activities/gateways before use.
- Commands can commit while rolling. The new run always drains durable commands after the saved cursor even if the final old-run Signal was coalesced or its wakeup lost to the boundary. Cursor plus retained immutable command outcomes replaces an unbounded in-memory dedup set.
- During sustained input, admission bounds and command batches guarantee a rollover opportunity; handlers never wait on external work. A non-draining phase stops new work and invokes bounded cancellation/recovery before the history hard limit. Do not wait for Temporal to terminate the run.

Current self-hosted defaults warn at 10,240 events / 10 MiB and terminate at 51,200 events / 50 MiB; payload and pending-command limits also apply and can be configured. These are checked against the pinned server configuration, not treated as application targets. The smaller limits above are design choices. [Self-hosted defaults](https://docs.temporal.io/self-hosted-guide/defaults)

## Temporal–agent lifecycle protocol

**Selected pattern:** short lifecycle Activities plus authenticated durable completion ingress. An entire investigation is not one Activity, and asynchronous Activity-completion tokens are not issued to agent Pods. These are AEP Run-owner operations after API admission, never a direct allocation path for ASA ticket intake. ASA requests execution through its stored investigation command and the AEP API; sharing Temporal does not merge the domain owners.

1. `ensure_agent_task(task_id, input_digest, objective_revision, release, deadlines, budgets)` inserts or returns the same immutable allocation. Temporal chooses the task ID before dispatch. Repeating an Activity cannot allocate another task, reset spend or advance the execution epoch.
2. The trusted controller grants one coordinator lease and, only when required, a separate workspace allocation. Capabilities require current ownership. Reconcile lost allocation responses against the existing lease/workspace records; do not create another owner or workspace. Controller resource supervision cannot select investigation steps or recovery epochs.
3. A trusted task supervisor reports liveness every proposed 10 seconds and renews a 45-second lease through PostgreSQL. Renewal extends expiry without changing the ownership/fencing `lease_revision`; dispatch still checks current expiry and revocation. Track verified progress separately from liveness. Initial idle-progress deadline is 10 minutes, extendable only by a declared operation with its own finite deadline; absolute task deadline remains in force. Stream progress to the application event store/SSE, not Temporal history.
4. The result endpoint authenticates the workload and validates tenant, task ID, workflow binding, case generation, objective revision, execution epoch, release identity, result schema and artifact digest/ownership. In one transaction it stores the result and inserts one `task_result_available` command/outbox intent into the owning stream. A duplicate identical result is a no-op; mismatched/stale completion is quarantined. No raw agent text can assert success or forge a Temporal callback.
5. The workflow drains that command, loads the protected result through an Activity, validates expected ownership/state and schedules independent verification. If completion is missing, a watchdog timer invokes `inspect_agent_task`; it recovers a stored completion or classifies stopped, stale, overdue or ambiguous execution. Result ingress is retryable; an accepted result is never dependent on an unretained network callback.
6. Recovery is an explicit Temporal decision. It requests revocation/stop, proves fencing or quiescence, reconciles external effects and settles or retains spend reservations. Only then may an idempotent recovery request advance the epoch. Reconstruct a new session from the verified application checkpoint and current authorization. No snapshot-resume branch or command replay is admitted. If safety cannot be established, block.
7. Late results after cancellation, epoch replacement, objective change or generation sealing are retained as evidence. They cannot satisfy the current task or authorize effects. All protected gateway calls independently enforce lease, deadline, cancellation and budget even if Temporal is unavailable.

Application-managed specialist requests and parent continuations follow [Application-managed child execution protocol](agent-execution-and-skills.md#application-managed-child-execution-protocol) using this same allocation, command and result ingress protocol. A model-requested child is a proposal until Temporal admits it; no independent scheduler or direct Temporal credential is added to a coordinator or workspace.

The controller's reconciliation loop is resource supervision, not a second business scheduler. It may stop an expired or revoked pod for containment. It cannot automatically rerun its reasoning or consume a new budget. An Activity heartbeat and a task-supervisor lease are distinct mechanisms with distinct owners.

## Approvals, steering and cancellation

Approval decisions are authenticated immutable records for an exact proposal. Approval ingestion acquires all required authority/proposal locks, samples fresh database wall-clock time using `clock_timestamp()`, and conditionally records one eligible approve/deny decision. The stored eligibility check uses `checked_at < expires_at`; duplicates of the same decision return the existing receipt, and conflicting decisions return conflict. A later authorized revocation is a separate record. The eligibility point is the post-lock check inside the successful transaction, not its start time or an asserted physical commit-before-expiry guarantee. PostgreSQL `now()`/`transaction_timestamp()` and caller clocks are prohibited for this check. [PostgreSQL time functions](https://www.postgresql.org/docs/current/functions-datetime.html) The durable command wakes Temporal but is not itself an execution grant.

The approval timer only wakes the workflow. On expiry, a reconciliation Activity reads the canonical decision. A decision eligible at its recorded post-lock check but delivered late remains auditable; it authorizes dispatch only if the grant is still unexpired at the separate fresh post-lock check in the [Effect identities and the authorization commit point](workflows-and-effects.md#effect-identities-and-the-authorization-commit-point) transaction. Expiry cannot be undone by replay or a late Signal. A timed-out waiting step does not extend approval validity.

A cancel request commits the command and increments the case's effect-admission generation/sets `cancel_requested` in the same transaction. That denies all new task/child capability acquisition and investigative/remediation effect admission for the generation, even while Temporal is down. Required lifecycle notifications use independent delivery authority ([Durable Slack and Jira notifications](channels-and-public-api.md#durable-slack-and-jira-notifications)); cancellation cannot restore task authority through that path. PostgreSQL owns this revocation fact; Temporal still owns the `CANCELING` and terminal business transitions. Parent and child tasks share the case cancellation fence. Duplicate cancel uses the same receipt without repeatedly increasing the generation.

The workflow requests cooperative cancellation of Activities/children and directs the controller to stop task/model/tool work. Cleanup uses bounded Activities and records partial evidence, in-flight action IDs, retained reservations and workspace disposition. `CANCELED` requires no uncontrolled writer or unknown action; otherwise expose `BLOCKED` / `reconciliation_required`. An emergency Temporal Terminate cannot run workflow cleanup and uses [Technical failure, Reset and multi-store recovery](operations-ha-and-recovery.md#technical-failure-reset-and-multi-store-recovery) recovery. A client disconnection only ends that client's wait.

Steering uses `CaseSteer` at `POST /v1/cases/{id}/steer`, with explicit replacement objective, expected objective revision and case generation. Admission authorizes the caller, resolves same-key retries first, then locks the case fence and ordered command stream. In one transaction it records the immutable replacement request, command/receipt/outbox and a pending-steer fence against the old revision. Stale revisions, closed generations or another pending steer conflict; identical retries do not advance the fence twice. Authority comes from the authenticated user, never model interpretation of message text.

The pending fence immediately denies new old-revision model/tool/task/effect admission, result publication and approval use, including during a Temporal outage. Previously submitted effects retain their identity and are reconciled. Temporal drains the command, requests interruption and cleanup, invalidates old proposals/approvals and advances the objective revision exactly once only after the old work is controlled. A failed or expired steering transition remains fenced and visibly blocked until an authorized recovery or cancellation; it never silently revives the old objective. Cancellation dominates a pending steer. A replacement task receives fresh narrowed grants and current input lineage, while retaining case/root aggregate spend and deadlines. No scope expansion is inferred from the new prose. Ordinary messages cannot change the objective or capabilities; Slack users reach steering through an authenticated Web control. Unchanged security revocations survive rollback and recovery. X-31/X-32 cover the control paths and commit races.

## Workflow catalog and lifetime boundaries

Case-linked Run controls use the same transactions above, with Case-before-Run
lock ordering and server-resolved current generation/Run binding. The Run route
cannot independently advance a Case objective or clear its cancellation or
authorization fence. Both views share the pending steering state and applied
objective revision; stale/replaced Runs reject. Standalone Runs use the same
pending-fence/drain/apply ordering without a Case. See the
[Run control contract](distributed-agent-runs.md#fleet-and-recovery) and
[shared reauthorization command](human-access-and-federation.md#explicit-work-reauthorization).

| Workflow | Identity, responsibility and lifetime |
| --- | --- |
| `CaseWorkflow` | One per case generation. Owns case transitions, human waits, business deadlines, budgets and bounded task/child decisions. Can roll over during idle/task waits under [History, rollover and projection protocol](workflows-and-effects.md#history-rollover-and-projection-protocol). |
| `CodePhaseWorkflow` | Child for one bounded prepare/review or integrate/verify phase, maximum proposed 2 hours. Parent owns human approval and long external deployment waits. Child returns proposal/result IDs; no unlimited work loop. |
| `NotificationWorkflow` | Independent top-level workflow per `notification_id`; persists beyond case close. Every start comes from its outbox intent ([Durable Slack and Jira notifications](channels-and-public-api.md#durable-slack-and-jira-notifications)). |
| `SourceSyncWorkflow` | One finite run per source installation/scope partition and run identity. Owns bounded capture/index batches; source fencing protects overlapping or stale attempts. |
| `MemoryWorkflow` | One finite derivation per milestone/input/profile identity; publication uses [main specification](../system-design.md) epoch checks. |
| `MemoryGovernanceWorkflow` | Independent top-level `memory-request/<opaque-id>` workflow for correction/deletion; outlives the originating case. The Memory Service owns denial-journal and purge completion. Use finite retries/deadlines, idempotent receipts and reconciliation; unresolved deletion remains denied/purge-held across recovery. |
| `RecoveryWorkflow` | Operator-authorized bounded recovery of one failed execution/task/effect set; never a blanket restart/Reset wrapper. |
| `LifecycleReconciliationWorkflow` | Scheduled, bounded registry scan checking execution health and missing receipts. It records technical observations, revokes unsafe capability and raises recovery work; it cannot choose new case transitions. |

Explicitly set `ParentClosePolicy.REQUEST_CANCEL` for code children; await the child-start acknowledgment and, on ordinary parent closure, its completion/cancellation outcome. Do not rely on the default parent-close behavior. Administrative parent termination may leave cleanup outstanding and is handled by the independent registry reconciler. Child cancellation does not undo external writes. [Python child workflows](https://docs.temporal.io/develop/python/workflows/child-workflows)

Each child gets its own command/result binding while retaining the parent case fence. The parent is responsive while the child runs. Finite phase budgets and reserved history headroom prevent a long child from blocking required rollover. Long CI/deployment waits return a durable external job reference to the case, which waits and rechecks via short Activities; they do not keep a child open indefinitely.

## Recurring work and ingestion backpressure

Use Temporal Schedules for periodic source reconciliation, memory maintenance and lifecycle scans. Do not add Temporal Cron Jobs, Kubernetes CronJobs or database retry schedulers for the same responsibility. Schedules expose overlap, catch-up and pause controls. [Python Schedules](https://docs.temporal.io/develop/python/workflows/schedules)

Application policy: one Schedule per enabled source/scope partition, `BUFFER_ONE` overlap, a proposed 15-minute catch-up window and explicit UTC time basis. Skipped historical ticks do not skip source changes: each sync resumes its durable cursor and performs source-appropriate reconciliation. Manual trigger/backfill uses the same scope admission fence and cannot bypass quotas. Backfill is a separate bounded request, not `ALLOW_ALL` on an unbounded date range. Record Schedule spec/version and audit pause/unpause actions. Pausing future ticks does not cancel a running workflow.

Batch Activities advance a cursor only after the corresponding capture/publication transaction commits. Bound pages, bytes, model calls and child fan-out; use task batches instead of one workflow per token/chunk. Rate-limit cooldowns and source epochs are shared durable facts. Transient failure uses finite retry windows; a permanent credential/ACL/coverage error pauses affected scheduled work, records lag and requires an authorized repair. Lifecycle scans use `SKIP` overlap, proposed 1-minute cadence and bounded keyset pages.

## Task Queues, fairness and overload

Use one application Worker Deployment name with separately scaled worker processes/identities for these logical Task Queues. Every enabled queue must register the exact same build in each active Deployment Version so Activities do not silently become independently versioned ([Worker release, replay and server upgrade policy](operations-ha-and-recovery.md#worker-release-replay-and-server-upgrade-policy)).

| Queue | Work / isolation |
| --- | --- |
| `support-control` | Case/child/recovery workflows and short authoritative command/projection Activities; reserved capacity. |
| `support-agent-lifecycle` | Allocate, inspect, fence and cancel agent tasks; no model execution loop. |
| `support-effects` | Registered effect and verification Activities; restricted gateway identity. |
| `support-notifications` | Delivery workflows/Activities and pacing timers; separate provider/pool budget. |
| `support-ingestion` | Register `SourceSyncWorkflow`, `MemoryWorkflow` and independent `MemoryGovernanceWorkflow` with their Activities in every active build; capped batch/model/database demand and reserved governance/reconciliation capacity. |

Queue names are constants validated between clients and workers. No per-case or per-pod queues. Task Queues are dispatch boundaries, not tenant authorization boundaries. Per-tenant active-case/task limits, pending-command byte/count limits and cost reservations are transactional admission controls; fair bounded selection prevents one tenant's outbox batch from monopolizing starts. Reserve capacity for cancellation and reconciliation. Adding worker pods does not expand provider, database or tenant quotas.

Scale using backlog age, schedule-to-start latency and worker slot saturation, subject to database/provider limits and N−1 spare capacity. Do not scale only on CPU. Python blocking I/O goes in an appropriate bounded executor or asynchronous client; it cannot block the workflow/event loop. Reject new optional work before admission when limits are exhausted, and visibly queue already accepted commands. During outages retain accepted durable work and alert; do not replace the queue with Redis.

## Alternatives and scope of the decision

| Option | Benefit | Cost / reason not selected |
| --- | --- | --- |
| specification's generic Signal/Update and retry guidance | Few up-front contracts | Leaves command loss, ordering, cancellation and rollout decisions to incompatible implementations. |
| **Selected: durable command stream + Signal wakeup, short task Activities, pinned workers** | Fits existing transactional admission and remote pods; explicit recovery and authority; survives duplicate wakeups and case closure | Requires command receipts, controller protocol, bounded polling and multiple retained worker builds. Measure DB load and operational capacity. |
| Update-based business command handlers | Direct workflow result and validator semantics | Still needs admission/outcome reconciliation, handler concurrency and dedup across rollover; unnecessary second API in this baseline. Revisit if synchronous workflow acceptance becomes a measured requirement. |
| One long-running/async-completed Activity per agent task | Fewer workflow events and a native completion handle | Token lifecycle, heartbeat ownership and late-completion/retry races must be solved across detached pods; would couple session lifetime to Activity attempts. |
| Finite workflows with deployment drain only | Simpler release operations | Multi-day human waits make drains impractical; retain only as an explicit future change after proving all lifetimes fit a maintenance window. |
| Managed Temporal | Reduces service/persistence operational burden | Conflicts with the retained in-cluster deployment constraint; reconsider only if that constraint changes. |
| PostgreSQL job runner without Temporal | Fewer infrastructure services for simple background work | Would require rebuilding durable timers, phase orchestration and recovery; not justified for this multi-step, approval-bearing product. |

No Nexus, second agent framework, generic event bus, Redis task queue or automatic whole-workflow reset is needed for the selected scope.

## Service-owned effect authority

`ActionProposal` remains the task proposal contract. `ServiceEffectIntent` is the typed internal domain contract for deterministic case Jira creation/updates, independent notification delivery, configuration-review publication and task-access cleanup. The existing trusted effects module constructs it from an admitted case, notification, configuration or protected cleanup operation; no new public route, fake task, execution epoch or separate ledger is introduced. `/internal/v1/actions` task-proposal ingress never accepts this type. Worker Activities call workload-only `POST /internal/v1/service-effects/ensure` with ServiceEffectRequest (owner kind, owner ID and operation). The gateway resolves all payload and authority from current protected records, constructs the immutable intent and returns its EffectReceipt; caller-supplied payload/grants are invalid. owner_id identifies an immutable admitted service-operation record, never the mutable case ID. For Jira, the record is unique by workflow_binding_id/transition_sequence/operation and binds its exact payload, parent case/generation and authority. Notifications use immutable notification-intent records; configuration publication uses its immutable operation. Two Jira updates therefore have distinct owner/action identities, while a retry of either resolves only its original bytes. Same immutable owner/operation resolves one action ID and digest. The existing `/internal/v1/actions/{id}/dispatch` then accepts the canonical request_digest for either intent class; for a task proposal it equals proposal_digest. Receipt reads enforce owner scope; runners cannot read service receipts or call service admission.

The intent binds exact operation, tenant, admitted owner, destination, immutable payload manifest/digest, authorization decision, policy, audience, reservation, recovery generation and expiry. `case_jira` permits only `jira_create`/`jira_update`; `notification` only `notification_send`; `configuration_publication` only `configuration_publish`; `task_access_cleanup` only the exact owned-work/grant removals in TaskAccessCleanupIntent. Cleanup has independently admitted protected lifecycle authority that survives task expiry and cannot provision access. It grants no repository mutation, diagnostic experiment or remediation. Configuration publishers retain their reviewed path/repository restrictions. Case Jira records resolve generation/objective and current cancellation policy; skip new issue creation after cancellation, but separately authorized final Jira synchronization may complete. Notifications apply the independent delivery policy. All service effects obey tenant/installation/security revocation and global outbound/recovery freezes.

Ensure uses the same effect ledger and immutable `action_id`, following the canonical composed-admission lock ranks, with current authority before deployment guards, destination heads before Case/action/effect rows, and budget accounting afterward. It holds finite connector/rate/cost capacity with approved intent and sends nothing. Dispatch freshly consumes that same held authority and persists its unique `submitted` witness before network dispatch. Retries with unknown outcomes reconcile the same identity, never allocate another action. The service receipt is read through its owning case/notification/configuration/cleanup operation; it is not exposed as a fabricated human approval proposal. UI case delivery/synchronization status distinguishes business outcome from service-effect completion.

A late authoritative receipt or separately authorized operator resolution may settle `reconciliation_required` to `succeeded` or `failed`. Record evidence and resolver identity, retain prior uncertainty history, independently reconcile reservation/spend, and never redispatch, refresh approval or infer a refund from settlement. Conflicting/incomplete evidence keeps the effect blocked. Settling execution does not itself verify the customer outcome. X-30 and X-33 qualify this shared boundary.

## First Case Jira effect profile

The first selected service effect is `case_jira` / `jira_create`, after the
genuine initial Case create has an applied receipt at generation one and
transition one. Resolve its actual command, binding, projection, Event and
current publication from their protected owners. A received, rejected, expired
or unavailable initialization cannot produce an operation. Cancellation denies
new creation. Jira unavailability does not roll back Case admission or application.

Use a reviewed static summary containing only the opaque Case identifier and
the configured static project, issue type and required fields. Do not invent a
stored title, summarize the seed message, or disclose Case content. Preserve the
current qualified writer, source and output-audience checks. A service operation
is immutable and unique both by binding/transition/operation and by Case/operation;
a reopened generation cannot create a second issue. Bind the exact original
payload, destination, template, qualified tool schemas, authority, recovery and
effect-admission generation. Changing any retained input conflicts rather than
retargeting the operation. Derive its lowercase SHA256 identity from a versioned
canonical scope/binding/transition/operation tuple, never a transport retry ID.

### Separate preparation and effect admission

The private Case-application listener owns
`POST /internal/v1/cases/{id}/jira-operations/ensure`, operationId
`prepare_case_jira_create`. Require mandatory mTLS, the exact current producer
enrollment and existing `Idempotency-Key`. The closed request contains only
`schema_version: 1`, `command_id`, `workflow_binding_id`,
`transition_sequence: 1` and `decision_digest` (64 lowercase hexadecimal digits).
Existing identifier bounds apply; the raw request is at most 4 KiB. The server
resolves all scope, payload, destination and authority from actual protected
originals. The existing `commit_initial_create` credential cannot call this route.

The committed or replayed 200 response contains only `schema_version: 1`,
`operation: jira_create`, `operation_id`, `operation_digest`, `case_id`,
`workflow_binding_id` and `transition_sequence: 1`. Both operation identifiers
and digests are 64 lowercase hexadecimal digits. This immutable reference is
neither an EffectReceipt nor permission to dispatch. Return `Cache-Control:
no-store`, server correlation and the existing retry-key expiry header; add no
status URL. Current authorization precedes historical retry lookup; replay keeps
the original reference and cannot refresh its authority or change its target.

Use the existing Problem envelope: malformed JSON is 400/invalid_input;
authentication absence or expiry 401/unauthenticated; wrong purpose, revocation
or current denial 403/forbidden; absent or invisible ownership 404/not_found;
identity/digest conflict 409/conflict, stale transition 409/stale_version and
closed generation 409/closed_generation; expired retained identity 410/expired;
excess body 413/payload_too_large; schema violations 422/invalid_input; admission
limit 429/rate_limited; missing current publication or qualified dependency
503/dependency_unavailable; overload 503/overloaded; unexpected failure sanitized
500. Preserve ordinary 405/406/415 behavior and never expose foreign ownership,
retained payloads, credentials or internal SQL/provider exceptions.

The existing `POST /internal/v1/service-effects/ensure` takes exactly
`{owner_kind: case_jira, owner_id: operation_id, operation: jira_create}`.
It resolves that existing producer record and uses the shared C-15 actions
ledger. Unsupported task or service subtypes remain unavailable. Ensure
atomically records the immutable service authorization, one actual Case budget
reservation, complete ServiceEffectIntent and approved EffectReceipt. It sends
no provider request and cannot create a missing Case producer or budget original.
Current authorization precedes exact replay; retries retain the one reservation.

Dispatch uses the existing `/internal/v1/actions/{id}/dispatch` and closed
`ActionDispatch` request_digest. It independently rechecks current authority,
then atomically consumes that same held reservation/authorization and records
the unique submitted witness. Only the handler receiving acknowledgment of a
newly committed transition gets one-use in-memory dispatch custody. Replay,
lost acknowledgment, a later read or a lease timeout grants no send. No second
reservation, charge or create is permitted. The witness is durable before
network bytes and binds exact operation/action/effect, payload/tool/destination,
reservation, gateway identity, current fences and absolute network deadline.
`submitted` establishes dispatch custody, not provider receipt or success.

### Current authority and SQL ownership

Use READ COMMITTED and the canonical composed-admission lock order. Acquire
tenant authority, current principal/project and registered ASA/Case authority
guards at rank 1; enclosing command/idempotency at rank 2; installation,
publication and qualification/custody guards at rank 4; deployment/recovery,
configuration/head and lease guards at rank 6; workload registration and
generation bookkeeping at rank 7; then destination/connection/profile heads
and their qualification at rank 8. Current authorization and audience guards
belong to rank 1, not a late post-effect lock. At rank 9, acquire the Case fence,
workflow binding, immutable operation and action/effect in that order. A Case
fence is distinct from the rank-1 registered authority guard. Follow ranks 10
and 11 for physical/vector capacity and tenant/project/root-to-leaf envelope
accounting, then rank 12 for final originals/outbox/receipts. Unused ranks need
no locks; no Case path fabricates a Run or Task. Within each rank use the
canonical complete deduplicated identity order, including implicit locks.
If later discovery needs an earlier lock, abort and restart from fresh authority.
Serialize insertion on the original operation and retain unique constraints.
Require a two-session concurrency oracle composing Case/effect admission with
the existing shared admission path in both arrival orders: no tenant/deployment
lock inversion, current denial after waits, and rollback of the losing attempt.
Recheck actual database
wall-clock time after waits and immediately before commit, including all current
denials, recovery, cancellation and effect-admission generations. Bound lock,
statement, transaction and idle-in-transaction timeouts to 2, 5, 10 and 5 seconds.
No network, DNS, discovery, credential refresh or model call occurs under SQL locks.

The original applied Case proves prior human admission; it does not renew that
human session. Later service activity needs its own current published service
policy and principal/tenant/source/audience denial checks. A caller-supplied
authority object, parsed declaration or historical verification receipt is
insufficient. Actual Case-envelope and allocation publishers remain prerequisites.
Use the existing budget participant and complete current policy dimensions,
including zero model calls and zero model tokens; do not fabricate a Task or Run.

Keep DomainDatabaseBinding and its retained original bytes unchanged. Add the
required `DeploymentProfile.spec.application_service_database_binding`, a closed
ApplicationServiceDatabaseBinding with `schema_version: 1`, `deployment_id`,
`environment_id`, `database_name: application_db`, `domain_binding_sha256`, and,
for each fixed prefix `case_jira_producer` and `effect_control`, `_role`,
`_secret_ref`, `_database_access: [application_db]` and `_pool_limit`. Pool limits
are positive safe integers. Match deployment/environment and the exact current
application binding digest. Each service secret reference is a string of 1–512
characters using the existing DomainDatabaseBinding representation; compare it
against all six original reference strings. The mutating owner receives explicit
expected deployment/environment from the enclosing protected installation or
configuration context, never from the supplied binding itself. Pure compilation
may check metadata.name/deployment, structure and application-binding digest;
it remains unqualified for runtime and cannot authenticate an environment or
authorize provisioning. The mutating path requires current protected authority
and equality with both expected target identities.
No absent-field default or implicit activation exists.
The signed configuration and actual protected publication supply authority;
the structure alone does not. Retained historical configurations remain evidence.

Extend the existing dedicated-cluster provisioning owner to create both logins
with NOSUPERUSER, NOCREATEDB, NOCREATEROLE, NOINHERIT, NOREPLICATION and NOBYPASSRLS,
no memberships or role settings, application-only CONNECT and no CREATE/TEMP.
Both roles, SecretRefs and actual credentials are distinct from each other and
all existing domain roles/credentials. Preserve existing-credential authentication
and refusal to replace credentials. Include both pools in maintenance-headroom
checks; do not reuse the general runtime pooler mapping. Workers receive neither
SQL credential. Runtime and PUBLIC receive no new execution rights.

Give each service login schema USAGE and EXECUTE only on its new fixed owner
functions: C-13 preparation versus C-15 ensure, dispatch and observation.
The existing NOLOGIN, non-superuser, non-BYPASSRLS application schema owner owns
their SECURITY DEFINER closure. Fully qualify objects, fix search_path to
`pg_catalog,pg_temp`, prohibit caller-supplied SQL/callbacks and derive scope from
protected originals. Preserve FORCE RLS and exact function/owner/ACL validation.
The closure may invoke the existing budget participant through that owner's
existing authority; add no direct grant on archived tables/functions. New
CONNECT and schema USAGE grants are explicit current catalog additions.
The owner remains subject to FORCE RLS. Establish scoped transaction values from
checked original authority inside the fixed closure; caller-set session values
are not evidence. Qualify actual service-login execution and forged session
settings independently. PostgreSQL's
[definer-function rules](https://www.postgresql.org/docs/18/sql-createfunction.html),
[row-security rules](https://www.postgresql.org/docs/18/ddl-rowsecurity.html) and
[lock lifetimes](https://www.postgresql.org/docs/18/explicit-locking.html) constrain
this closure; schema ownership alone is not a bypass.
Advance migrations only after the actual accepted inventory head, through the
single migration owner; preserve historical executable closures and checksums.

### Distinct workload purposes

Keep the original `asa-case-worker` / `asa-case-application` /
`commit_initial_create` enrollment unchanged. Add two finite profiles:
`asa-case-worker` / `asa-case-application` / `prepare_case_jira_create`, and
`asa-case-worker` / `effect-control` / `case_jira_create`. The latter permits only
ensure, dispatch and owner-scoped receipt reads for its immutable Jira operation;
it grants no observation upload or assertion of reconciliation results.
C-15 reconciles internally through its separately registered effects-service
identity and protected executor custody.

Two further preparation profiles use `asa-case-worker` / `asa-case-application`
with operations `load_case_commands` and `seal_case_generation`. Their fixed
directories are `private-load-case-commands` and `private-seal-case-generation`.
All four added profiles use the existing exact `credential_purpose`
discriminator. The original registrar and current reader still admit only
`commit_initial_create`; local preparation enables no new operation or enrollment.
Each purpose retains its 256 KiB limit. The shared custody lock also protects a
768 KiB aggregate serialized-byte check, including retained siblings and proposed
staging, before stage creation. Preserve the 1 MiB mount and refusal on write or
space failure; this byte bound is not a physical filesystem reservation.

Each profile has a distinct leaf, registration and fixed separate Pod-local
custody directory. Adding a purpose never replaces an existing key or metadata.
Reuse approved issuer trust, CSR proof, global fingerprint uniqueness, current
revocation and complete deployment/environment/tenant/project/build/Pod/release/
configuration/recovery pins. Audience and operation are retained enrollment
bindings, not invented certificate extensions or caller headers. Extend the
credential serializer through a finite discriminated profile; preserve the
original profile's bytes. The producer stays on the private Case-application
listener, and effects stay on effect-control. Check the real TLS peer, current
profile and original owner scope; no public forwarding or browser authentication.

### Bounded dispatch, uncertainty and accounting

The qualified MCP create must atomically retain the stable Case/operation
correlation in a field that the same reviewed profile can authoritatively read.
A later property write or REST fallback is unavailable. Freeze exact live tool
schemas, target, access and capability evidence before enablement; a catalog
listing or successful login does not qualify atomic correlation. Provider
permissions remain binding and no production issue is authorized by this design.

Permit one create invocation with no SDK or network write retry, at most
20 seconds total clipped to the original business deadline. Retain six total
read calls across at most three reconciliation entries, including any immediate
success readback. Each entry lasts at most 15 seconds within a two-minute
window clipped by current read authority. Persist call consumption before each
invocation; no restart replenishes it. Reserve seven tool calls, zero model
calls/tokens and the qualified worst-case cost. Unknown cost is unavailable;
zero cost requires explicit qualified policy. Exhaustion retains
reconciliation_required; additional calls require new finite authority.

Retain create response and independent exact readback separately. Match site,
project, type, issue identity, original correlation and reviewed payload fields
before success and Case/issue binding. A qualified definitive rejection may
establish failed; generic errors, malformed replies or lost responses stay
unknown. Zero matches never proves absence or authorizes another create.
Multiple matches, incomplete coverage or conflicting evidence remain unresolved.
The committing handler retains and joins its bounded transport; client disconnect
cannot transfer custody. Cancel-before-submit denies creation; submit-before-
cancel retains admitted uncertainty. Restore/clone dispatch remains disabled
until the recovery owner establishes current generation, old-writer exclusion
and external-effect reconciliation. A local restored ledger cannot establish it.

Keep append-only observations and settlement in the existing domain-budget
owner. Retain the complete held vector as a charged upper bound and record
measured use separately. Never decrement archived held counters, refund unknown
outcomes, double-count the hold or claim unused allowance reusable. Window
rollover and reclamation require their own qualified owner.

Bounds are 4 KiB requests, 32 KiB operation metadata, 64 KiB canonical payload
and tool arguments, the existing 2 MiB stored Case-input limit checked before
parsing, 16 KiB service intent/receipt, 256 KiB per provider observation and
4 MiB working set per admission. Use JSON depth 32 and 100,000 nodes, exact
built-in scalars and existing identifier bounds; budget-facing IDs stay within
128 characters. Allow four local active transports, at most three creates with
one slot reserved for reconciliation. Enforce 64 unresolved actions per
tenant/project/destination and 30 submitted creates per destination per
60-second database-time window under destination locks and indexed bounded
counts. Published policy may narrow these limits. Local transport capacity is
not a distributed semaphore or permission to exceed an existing budget.

### Implementation and verification boundary

The selected contract is ready for finite source preparation; no effect is
implemented or qualified by publication. Required owners are original Case
application/current C10 and enrollment, service-role provisioning, actual Case
budget publication, C-13 operation preparation and the shared C-15 ledger and
executor. Freeze their interfaces before parallel coding; integrate numeric
migrations serially. Pure types, synthetic applied tuples and storage-only
fixtures do not satisfy original-producer acceptance.

Qualify populated upgrade/replay/rollback and exact SQL denials, genuine Case
admission/application/operation production, current-peer and post-wait authority,
one atomic hold, competing dispatch/cancellation/revocation orders, committed
witness-before-network, every unknown-commit/response boundary, bounded matching
readback and preserved accounting. Repeat meaningful cases on ordinary installed
artifacts with actual parent and child origins, immutable inputs and independent
cleanup. Controlled MCP fixtures prove local protocol behavior only; exact live
provider, installation, I-09/C10 and complete workflow acceptance remain separate.

## Public Research effects and tool accounting

[Public-web research](public-web-research.md#billing-research-grants-and-recovery) reuses the action/effect protocol. The preauthorized Research grant is issued by the authenticated policy owner for the exact public brief/model/request and reservation; it is not a human Approval and does not use ServiceEffectIntent. Retain the requesting principal/task alongside policy-issuer provenance. The approved remote target is the Tavily/public-research binding, not an invented production target.

All five tools consume root/task reservations; billable passive reads are not fake model operations. Price evidence must cover maximum admitted arguments and billing rounding. Research has one initial job per normalized scope across retries/epochs. Unknown/pending submission retains receipt identity and reservation, prevents clean cancellation and never triggers equivalent resubmission or refund. AEP deadline/cancellation fences dispatch and current output, not the opaque upstream job. Late authoritative settlement follows existing reconciliation authority. No additional workflow engine or ledger is introduced.

## Human identity freshness and resume

HUMAN-ACCESS adds a trusted initiating-user lease to user-authorized case/task authority, resolved by the owner from admission records, never chosen by a runner. Expiry/suspension/permission removal fences new investigative calls, effects and protected publication at normal authorization boundaries, even during a two-hour task or a 24-hour approval wait. Expose authorization-required state atomically with projection/event/outbox; previously admitted effects are not undone.

ServiceEffectIntent, cleanup, reconciliation and required notifications retain their independently admitted service authority and current denial policy. They do not renew or impersonate the human lease. `resume_authorization` uses the existing ordered case command stream: original user, fresh authentication, current permissions and expected generation/objective/block revision; existing duplicate receipt lookup is reauthorized. Reconcile unknown effects, preserve deadlines/budgets/approvals/cancellation, create a new epoch and pass normal task allocation. Terminal/canceled/exhausted work cannot resume, and re-login alone is not a command. See [human access](human-access-and-federation.md#freshness-suspension-and-durable-work).

## Task access workflow

TASK-ACCESS provides control-only proposal → assessment → independent approvals
→ verified provisioning → active lease. EFFECT's existing dispatch transaction
also locks current manifest/lease/decision authority before one-use admission.
Scope changes invalidate affected approvals; matching unaffected authority is
reused. At termination, deny new ordinary dispatch and run independently
authorized cleanup; remote quiescence and provider removal require distinct
evidence. See [task permissions](task-permissions-and-sandboxing.md).

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Distributed Run and extension alignment

Run is the durable execution root for admitted investigations and standalone project work, not a prerequisite for a Case. Case generations retain nullable current Run bindings, immutable investigation history and cumulative Case aggregates. Run command/control and effects use the same idempotency, fencing and reconciliation owners; null Case correlation never creates a synthetic Case. CaseWorkflow remains ASA's deterministic ticket owner and invokes AEP only through the admitted API handoff above.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## User automation amendment

[User automations](cloud-workspaces-and-automation.md#automations-and-email) reuse Temporal with a separate explicit calendar/DST/overlap/catch-up contract and durable occurrence admission. Do not apply ingestion/maintenance defaults to user email. Pause future triggers and cancel active Runs are separate controls. [Unattended authority](cloud-workspaces-and-automation.md#unattended-authority) requires a newly materialized finite grant and I-17 qualification; existing initiating-user lease rules cannot be bypassed. The active schemas/API now materialize these semantics; application implementation and qualification follow the package catalog.
