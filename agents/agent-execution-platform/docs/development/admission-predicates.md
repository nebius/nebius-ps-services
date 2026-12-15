# Pure admission predicates

The W-01-C3 boundary implements deterministic decisions for objective steering,
model requests and desired configuration. It is the pure portion of X-32, X-34
and X-36 in the [implementation contract](../contracts/implementation.json) and
[acceptance registry](../contracts/acceptance.json). These functions consume
trusted owner observations; they do not establish their authenticity or perform
the resulting transaction. Passing their checks does not complete W-01 or any
whole feature listed below.

## Callable contracts

Import from the owning `ai_support` module. All calls preserve their inputs on
admission and denial. Returned mutable records are detached from the inputs.
The modules load the packaged contract registry at import; predicate calls do
not access the filesystem, network, database or clock.

| Module | Callable | Admitted result |
| --- | --- | --- |
| [objective_admission](../../src/ai_support/objective_admission.py) | `admit_steer(command, observation)` | `decision: admit`, replacement `objective`, pending `steering` and copied `retained` observations; or `decision: replay` with the original `receipt`. |
| [objective_admission](../../src/ai_support/objective_admission.py) | `advance_steer(steering, observation)` | An applied steering record with `applied_objective_revision = from_objective_revision + 1`. |
| [objective_admission](../../src/ai_support/objective_admission.py) | `allows_work(kind, observation)` | A boolean for the current lineage and steering fences. |
| [model_policy](../../src/ai_support/model_policy.py) | `admit_response(policy, wire_contract, request_bytes, observation)` | A newly decoded request dictionary matching the approved request. |
| [configuration_admission](../../src/ai_support/configuration_admission.py) | `admit_import(desired, review, observation)` | A copy of the admitted desired revision. |
| [configuration_admission](../../src/ai_support/configuration_admission.py) | `admit_activation(activation, review, grant, evidence, observation)` | `decision: activate`, `configuration_digest` and `desired_generation`; or `decision: replay` with the original `receipt`. |

Invalid inputs and admission conflicts raise `ValueError`. `allows_work` raises
for malformed input or an unknown kind, and returns `False` for a valid but
unauthorized, stale or fenced observation. Model rejection exposes the fixed
message `Model request admission rejected` without submitted request content.
Callers must treat a rejection as denial; a returned proposal is not permission
to skip the integrating owner's checks.

The [contract registry](../../src/ai_support/contracts.py) and
[domain schema](../contracts/schemas/domain.schema.json) define named record
shapes. Required flags use actual booleans; integer revision, generation and
policy limits do not accept boolean, string or integral-float substitutes.
Objective observations have exact key sets. Model and configuration observations
require the fields described below; their additional observation keys are not
an independently validated authority contract. Never accept observations from
an untrusted caller merely because a predicate accepts their shape.

## Objective steering

The source is
[approvals, steering and cancellation](../contracts/behavior/workflows-and-effects.md#approvals-steering-and-cancellation).
The executable examples are the
[objective oracle](../../tests/unit/test_objective_admission_oracle.py) and
[additional boundary cases](../../tests/unit/admission_objective/test_boundaries.py).

`command` is a `CaseSteer` containing `objective`,
`expected_objective_revision` and `generation`. Admission observations contain
`command_id`, `authorized`, `objective_revision`, `generation`, `generation_open`,
`cancel_requested`, `pending_steer`, `existing_command`, `budget`, `deadline`,
`scope` and `unknown_effects`. A recorded command contains `command_id`, the full
`command` and its `receipt`; absence is explicit `None`.

After validating shapes, `admit_steer` requires current authorization, then
resolves an exact recorded command before checking revision or generation
freshness. A different command ID or body conflicts. An exact replay can return
its old receipt after the generation closes or cancellation occurs; this is
receipt retrieval and grants no new work. A fresh command requires an open,
uncanceled matching generation and objective revision, with no pending steer.
It proposes a pending fence and copies budget, deadline, scope and unresolved
effects unchanged. Objective text cannot expand scope; retained budgets and
deadlines are not interpreted or enforced here.

`advance_steer` takes a `WorkSteeringState` and the admission observation fields
plus `old_work_controlled`. It requires current authorization, an open uncanceled
generation, controlled old work, no unknown effects and matching command/current
revision. A non-null observed pending state must match. Only pending or already
applied states qualify; an applied replay still undergoes these current checks
and never increments twice. Generation binding and persistence belong to the
caller; the steering record is not a standalone generation grant.

`allows_work` accepts `model`, `tool`, `task`, `effect`, `result` or `approval`.
Its observations are `authorized`, `objective_revision`,
`current_objective_revision`, `generation`, `current_generation`,
`generation_open`, `cancel_requested` and `steering`. It denies stale lineage,
cancellation and closed generations. A non-null steering state permits work
only when applied to the current revision; pending, blocked and canceled states
stay fenced. Each consumer still needs its budget, deadline, grant and effect
checks. Ordinary messages are not steering commands.

## Model request admission

The source is the
[model wire policy](../contracts/behavior/agent-execution-and-skills.md#model-wire-execution-and-context-policy).
The [model oracle](../../tests/unit/test_model_policy_oracle.py) and
[additional boundary cases](../../tests/unit/admission_model/test_boundaries.py)
use synthetic policy/schema artifacts to exercise the boundary.

`policy` is a `ModelExecutionPolicy`, including its `SDKRuntimePolicy`;
`wire_contract` is a `ModelWireContract` with protocol `responses`.
`request_bytes` must be actual UTF-8 JSON bytes. Observations require
`authorized`, `policy_verified`, `wire_qualified`, `runtime_digest`,
`provider_revision`, `wire_contract_id`, `execution_policy_artifact_id`,
`request_schema_artifact_id`, `request_schema`, `tool_manifest_artifact_id`,
`tool_manifest` and `expected_request`.

The three authorization/verification/qualification flags must be exactly `True`.
Runtime and artifact identities must agree. Canonical digests bind the complete
policy, pinned request schema and approved tool manifest. The predicate checks
the fixed SDK policy settings through the domain schema; it does not run an SDK
or verify a signature.

Request byte and JSON-depth limits precede admission. Duplicate keys, nonfinite
values, malformed UTF-8, unsupported fields and schema violations deny the body.
The actual parsed request must equal `expected_request` while preserving scalar
types and array order. JSON whitespace, object-key order and equivalent string
escaping may differ. Each number must use the canonical spelling from the
approved plan. Reject negative integer zero and alternative representations
even if decoding would round them to the approved value. The
[numeric boundary tests](../../tests/unit/admission_model/test_plan_numbers.py)
cover these cases. The pinned request schema must be a supported draft 2020-12
schema. References resolve only from in-memory resources, without fetching
network or filesystem content.

`store` and `background` must be explicitly `False`, and `truncation` must be
`disabled`. `previous_response_id` and `conversation` are forbidden. Tools must
exactly match the approved manifest of distinct named client function tools;
hosted/provider-executed and unknown tools do not qualify. Structured input
rejects file IDs, remote file/image/audio/video URL fields and item references.
This is a check of structured input, not a scanner for URL-like prose or a
custody classification of text.

There is no translation, fallback or implicit admission of embeddings, native
Messages or typed scoring. Their separate qualification remains explicit in
[model provider administration](../contracts/behavior/model-provider-administration.md).
Request admission creates no dispatch slot, retry ledger or provider call.
Storage flags do not demonstrate provider retention behavior.

## Responses function-call streams

Use [`check_dispatched_stream`](../../src/ai_support/response_dispatch.py)
with verified `PreparedModelInput` and `ModelDispatchEvidence` originals,
their independent digests and the original policy, wire and schema evidence.
Supply the received and upstream bodies with their protected artifact IDs.
Check each body against its own exact digest and the same authorized plan.
The actual request byte count covers the upstream body, including any JSON
whitespace. The claim must precede expiry. Check the request ID and
upstream digest supplied by the transport owner before reading a chunk.

The [stream checker](../../src/ai_support/response_stream.py) supports the
bounded function-call profile in the [runtime fixtures](../contracts/fixtures/runtime.json).
Pass nonempty decoded byte chunks. This profile accepts LF-delimited SSE
frames with one data line and an optional matching event name. Count the
full framing toward the response and event byte bounds. Validate each
event with the pinned schema. Track each call by its item and call IDs,
even when multiple calls have the same name. Preserve exact argument
fragments and validate each final object against its approved tool schema.
Compare the complete ordered output and wait for the transport owner's
end confirmation after the last byte. A valid terminal event followed
by a timeout or extra data still fails.

The [streaming event reference](https://developers.openai.com/api/reference/resources/responses/streaming-events)
and [function calling guide](https://developers.openai.com/api/docs/guides/function-calling#streaming)
describe the native events. The exact deployed profile still needs separate
qualification. This checker returns only untrusted function proposals and
protected usage observations. Text, reasoning and mixed output streams
require their own validated handling. Missing usage stays unknown. No
failure releases funds, retries a request or grants tool execution.
The gateway owns the transport deadline and durable receipt. The
application must check every call again before execution.

Run `python -m pytest tests/unit/test_response_stream.py tests/unit/test_response_dispatch.py`
to exercise the synthetic stream and retained-request comparisons.

## Desired configuration and activation

The source is
[initial configuration and candidate verification](../contracts/behavior/installation-and-upgrades.md#initial-configuration-and-candidate-verification).
The [configuration oracle](../../tests/unit/test_configuration_admission_oracle.py)
and [additional boundary cases](../../tests/unit/admission_configuration/test_boundaries.py)
cover imports, activation decisions and replay.

`admit_import` validates `DesiredConfigurationRevision` and
`ConfigurationReviewEvidence`. Observations require `authorized`,
`release_verified`, `configuration_verified`, `dependency_closure_verified`,
`lock_held`, `ancestry_verified`, `repository_binding_id`, `environment_id`,
`deployment_id`, `protected_head`, `configuration_digest`, `candidate_digest`,
`review_policy_digest`, `current_desired`, `expected_prior_generation` and
`review_scope`.

The review must approve the exact repository, environment, commit,
configuration, candidate, review policy and scope. A deployment-scoped review
must match the deployment/environment observation. Release, configuration and
dependency verification and lock ownership must be affirmative. Direct-Git
review needs no fabricated application publication receipt. Review timestamps
must have supported syntax, valid dates and explicit offsets.

First import requires `current_desired is None`,
`expected_prior_generation is None` and generation 1. An update requires the
same repository/environment, exact current generation, the next generation and
a true ancestry observation. Re-importing an existing desired revision is not
an import replay. The returned record is a proposal for the owner's actual CAS.

`admit_activation` also validates `ConfigurationActivation`,
`ConfigurationVerificationGrant` and `ConfigurationVerificationEvidence`.
It uses the import observation fields plus `current_active_digest`,
`deployment_lock_id`, `recovery_generation`, `now` and `existing_activation`.
The successful-record lookup must provide the original `activation` and nonempty
`receipt`, or authoritative absence.

After record validation and current authorization, an exact successful replay
requires the same repository/environment and the exact already-active
configuration digest. It returns a copy of the original receipt before fresh
candidate lock, expiry and verification checks. A conflicting activation at
that generation denies. Replay is not a new activation and an expired grant
never grants new work.

A fresh activation requires the exact desired revision, current lock and
recovery generation, approved candidate and active-state CAS.
`expected_active_digest: null` means actual absence, never a wildcard. The
verification grant/evidence must agree on candidate release/configuration,
verification/deployment/environment IDs, desired generation, fixture manifest,
lock and recovery identity. Evidence must report success, quiescent cleanup and
tenant/target subsets within the grant. Ordinary intake remains disabled by the
grant. Explicit-offset timestamps must show completion no later than the
observation or budget deadline, before grant expiry, with the grant still
unexpired and the review not in the future.

## Trusted integration prerequisites

Integrating owners must obtain authentic observations and bind them to the
same request and current authority inside their required transactions. They
must acquire and recheck locks, enforce generation/lineage fences, verify
signatures and exact qualified artifacts, persist state/receipts/outboxes and
control old writers and effects. The functions neither take those locks nor
prove observations such as `policy_verified`, `lock_held`, `ancestry_verified`
or `cleanup_status: quiescent`.

Full X-32 still needs commit races, interruption, durable steering discovery,
old-effect reconciliation and replacement execution. Full X-34 still needs the
real gateway/serializer/provider path, returned-tool and stream validation,
retention and usage qualification. Full X-36 still needs durable import/CAS,
staged verification and activation under actual deployment/recovery ownership.
No HTTP, database, Temporal, provider, Kubernetes or live activation integration
is established by these pure tests.

## Criterion-scoped traceability

Each row links the selected requirement, feature and owning contract. All 25
pairs participate in W-01-C3; none is marked wholly delivered by this slice.
The predicate links identify the precise decision surface described above.

**Registry** means the delivered
[contract loader and canonical JSON implementation](../../src/ai_support/contracts.py),
[vendored schema](../../src/ai_support/data/schemas/domain.schema.json) and
[registry regressions](../../tests/unit/test_foundation_contract.py) reused by
this slice. **Foundation** means the separately documented local HTTP/database
[foundation](foundation.md), including scoped login, pending receipts, UI and
inactive model drafts. Its broader checks are not rerun by the pure driver.
[Domain storage](domain-storage.md) and [tenancy isolation](tenancy-isolation.md)
also retain their separate evidence boundaries. A foundation reference does
not imply that these predicates are wired into its routes or transactions.

| Requirement / feature and source | Existing foundation evidence | W-01-C3 predicate participation | Still deferred for this pair |
| --- | --- | --- | --- |
| [REQ-001](../requirements.md#req-001-administrator-capabilities-and-connections) / [FEAT-001](../design.md#feat-001-administrator-capabilities-and-connections); [contract](../contracts/behavior/administration-and-connections.md) | Registry; Foundation inactive model drafts. | [Configuration](#desired-configuration-and-activation) binds exact approved candidate/review identities; [model](#model-request-admission) binds policy artifacts. | Administrator mutations, lifecycle activation, secrets and current replacement/disable races. |
| [REQ-002](../requirements.md#req-002-agent-execution-and-skills) / [FEAT-002](../design.md#feat-002-agent-execution-and-skills); [contract](../contracts/behavior/agent-execution-and-skills.md) | Registry. | [Model](#model-request-admission) fixes tool/SDK policy; [objective](#objective-steering) supplies current work fences for future agent consumers. | Agent loops, dedicated runtimes, delegation and independent execution review/verification. |
| [REQ-004](../requirements.md#req-004-agent-resource-management-and-self-monitoring) / [FEAT-004](../design.md#feat-004-agent-resource-management-and-self-monitoring); [contract](../contracts/behavior/agent-resource-management.md) | Registry. | [Objective](#objective-steering) retains budget/deadline/scope and unknown effects; advancement requires controlled old work. | Resource accounting, pressure observations, hard limits, reservations and actual cleanup enforcement. |
| [REQ-005](../requirements.md#req-005-built-in-specialist-agents-and-independent-model-bindings) / [FEAT-005](../design.md#feat-005-built-in-specialist-agents-and-independent-model-bindings); [contract](../contracts/behavior/builtin-specialist-agents.md) | Registry. | [Model](#model-request-admission) pins policy and tools for later specialist consumers without granting nested execution. | Specialist bindings, execution, typed assessments and independent reviewer/verifier duties. |
| [REQ-007](../requirements.md#req-007-capability-registration-and-configuration) / [FEAT-007](../design.md#feat-007-capability-registration-and-configuration); [contract](../contracts/behavior/capability-registration-and-configuration.md) | Registry. | [Model](#model-request-admission) binds the approved tool manifest; [configuration](#desired-configuration-and-activation) requires verified dependency-closure observations. | Capability registration/compiler, signature authenticity, activation and immediate revocation integration. |
| [REQ-014](../requirements.md#req-014-human-access-and-federation) / [FEAT-014](../design.md#feat-014-human-access-and-federation); [contract](../contracts/behavior/human-access-and-federation.md) | Registry; Foundation signed login/current authorization. | [Objective](#objective-steering) and [configuration](#desired-configuration-and-activation) require current authorization before receipt replay; [model](#model-request-admission) requires authorization. | Predicate-to-identity integration, live federation, current grant/lease transactions and work reauthorization. |
| [REQ-016](../requirements.md#req-016-information-boundaries-and-handling) / [FEAT-016](../design.md#feat-016-information-boundaries-and-handling); [contract](../contracts/behavior/information-boundaries.md) | Registry; Foundation private-configuration guidance. | [Model](#model-request-admission) rejects structured remote references and unapproved tools and returns a sanitized rejection. | Custody classification/scanning, secret storage, public-artifact checks and all five boundary enforcement. |
| [REQ-017](../requirements.md#req-017-whole-system-installation-and-upgrade-contract) / [FEAT-017](../design.md#feat-017-whole-system-installation-and-upgrade-contract); [contract](../contracts/behavior/installation-and-upgrades.md) | Registry. | [Configuration](#desired-configuration-and-activation) checks initial absence, next-generation ancestry, review binding, verification observations and activation replay/CAS. | Real deployment locks, Git/signature verification, persistence, staged trials and live activation. |
| [REQ-019](../requirements.md#req-019-knowledge-retrieval-and-memory) / [FEAT-019](../design.md#feat-019-knowledge-retrieval-and-memory); [contract](../contracts/behavior/knowledge-retrieval-and-memory.md) | Registry. | [Objective](#objective-steering) and [model](#model-request-admission) supply frozen policy/lineage decisions for future retrieval consumers. | Authorized retrieval, transitive provenance, SQL graph and memory persistence; no retrieval implementation here. |
| [REQ-020](../requirements.md#req-020-model-provider-administration) / [FEAT-020](../design.md#feat-020-model-provider-administration); [contract](../contracts/behavior/model-provider-administration.md) | Registry; Foundation inactive model drafts. | [Model](#model-request-admission) checks exact policy/runtime/provider/wire/schema/tool identities and the actual Responses body. | Signature authenticity, binding/grant resolution, gateway/provider dispatch and retention qualification. |
| [REQ-023](../requirements.md#req-023-observability-runbooks) / [FEAT-023](../design.md#feat-023-observability-runbooks); [contract](../contracts/behavior/observability-runbooks.md) | Registry. | [Objective](#objective-steering) and [configuration](#desired-configuration-and-activation) preserve explicit decision inputs/results for later diagnostic owners. | Alert ownership, runbook execution, evidence transport and independently observed recovery. |
| [REQ-024](../requirements.md#req-024-observability) / [FEAT-024](../design.md#feat-024-observability); [contract](../contracts/behavior/observability.md) | Registry. | [Model](#model-request-admission) binds immutable artifact/request identity; all owners leave decision inputs unchanged for later audit use. | Instrumentation, audit persistence, telemetry delivery, queues and sanitization of emitted signals. |
| [REQ-025](../requirements.md#req-025-operations-ha-and-recovery) / [FEAT-025](../design.md#feat-025-operations-ha-and-recovery); [contract](../contracts/behavior/operations-ha-and-recovery.md) | Registry. | [Configuration](#desired-configuration-and-activation) checks active digest/recovery generation; [objective](#objective-steering) retains unknown effects and current fences. | HA, restore barriers, durable denial journals, writer control and effect recovery orchestration. |
| [REQ-030](../requirements.md#req-030-qualification-and-delivery) / [FEAT-030](../design.md#feat-030-qualification-and-delivery); [contract](../contracts/behavior/qualification-and-delivery.md) | Registry; separate local Foundation evidence. | The [combined check](#local-checks-and-proof-limits) isolates pure proof and [model](#model-request-admission) requires explicit wire qualification observations. | Full inherited acceptance, W-01 exit, release qualification and candidate/production gates. |
| [REQ-031](../requirements.md#req-031-openai-agents-sdk-integration) / [FEAT-031](../design.md#feat-031-openai-agents-sdk-integration); [contract](../contracts/behavior/sdk-runtime-integration.md) | Registry. | [Model](#model-request-admission) validates the fixed SDK policy and exact prepared/actual request semantics. | SDK adapter execution, serializer/stream conformance, controller deadlines and receipt reconciliation. |
| [REQ-036](../requirements.md#req-036-web-ui-and-agent-workspace) / [FEAT-036](../design.md#feat-036-web-ui-and-agent-workspace); [contract](../contracts/behavior/web-ui.md) | Registry; Foundation scoped web and pending receipts. | [Objective](#objective-steering) provides explicit command/replay decisions for future authenticated UI steering. | Steering UI/API wiring, reconnect/projection races, workspace journeys and accessibility qualification. |
| [REQ-037](../requirements.md#req-037-workflows-and-effects) / [FEAT-037](../design.md#feat-037-workflows-and-effects); [contract](../contracts/behavior/workflows-and-effects.md) | Registry. | [Objective](#objective-steering) implements authorization/replay order, pending fences and controlled exactly-one revision advancement. | Transaction/outbox commit order, Temporal interruption, durable effect reconciliation and replacement launch. |
| [REQ-038](../requirements.md#req-038-workspace-tools-agent-assignments-and-execution-environments) / [FEAT-038](../design.md#feat-038-workspace-tools-agent-assignments-and-execution-environments); [contract](../contracts/behavior/workspace-tools-and-sandboxes.md) | Registry. | [Model](#model-request-admission) requires exact selected tools; [objective](#objective-steering) fences work for future workspace callers. | Authoring/setup profiles, tool and agent tests, Start work effects and execution environments. |
| [REQ-040](../requirements.md#req-040-wider-workspace-and-environment-interfaces) / [FEAT-040](../design.md#feat-040-wider-workspace-and-environment-interfaces); [contract](../contracts/behavior/cloud-workspaces-and-automation.md) | Registry. | [Objective](#objective-steering) retains scope and revision/generation fences; [model](#model-request-admission) binds request identity for future workspace consumers. | Environment/checkpoint/sharing/export lifecycle, source authority and host/workspace effects. |
| [REQ-041](../requirements.md#req-041-user-automation-and-email-interfaces) / [FEAT-041](../design.md#feat-041-user-automation-and-email-interfaces); [contract](../contracts/behavior/cloud-workspaces-and-automation.md) | Registry. | [Objective](#objective-steering) retains unknown effects and gates effect work; [model](#model-request-admission) binds future automation requests. | Calendars, occurrence deduplication, standing authority, email delivery and unknown-send reconciliation. |
| [REQ-042](../requirements.md#req-042-restricted-native-build-qualification) / [FEAT-042](../design.md#feat-042-restricted-native-build-qualification); [contract](../contracts/behavior/git-repositories-and-artifact-registries.md) | Registry. | [Model](#model-request-admission) illustrates exact runtime/profile identity and refusal of unqualified alternatives; it does not implement a build profile. | Native BuildExecutionProfile, offline build isolation, sandbox capabilities and independently verified outputs. |
| [REQ-043](../requirements.md#req-043-conflict-safe-artifact-distribution) / [FEAT-043](../design.md#feat-043-conflict-safe-artifact-distribution); [contract](../contracts/behavior/git-repositories-and-artifact-registries.md) | Registry. | [Configuration](#desired-configuration-and-activation) binds immutable desired/candidate identity and rejects conflicting generations. | Artifact transport, merge/publication, server no-overwrite and anonymous digest-bound retrieval. |
| [REQ-044](../requirements.md#req-044-provider-observability-activation) / [FEAT-044](../design.md#feat-044-provider-observability-activation); [contract](../contracts/behavior/observability-nebius.md) | Registry. | [Configuration](#desired-configuration-and-activation) exposes exact candidate/verification inputs usable by later activation/audit owners. | Provider observability activation, least privilege, retention/cost support and Grafana credential custody. |
| [REQ-045](../requirements.md#req-045-conditional-native-model-and-scorer-adapters) / [FEAT-045](../design.md#feat-045-conditional-native-model-and-scorer-adapters); [contract](../contracts/behavior/builtin-specialist-agents.md) | Registry. | [Model](#model-request-admission) admits only explicitly qualified Responses policy; no native/scorer translation or implicit fallback. | Native Messages/embeddings/scoring adapters, expert thresholds and exact-profile/model-quality qualification. |
| [REQ-046](../requirements.md#req-046-hostile-execution-and-storage-containment) / [FEAT-046](../design.md#feat-046-hostile-execution-and-storage-containment); [contract](../contracts/behavior/task-permissions-and-sandboxing.md) | Registry. | [Objective](#objective-steering) retains scope/budget/deadline and control observations; [model](#model-request-admission) rejects unapproved tools/remote input. | Hostile runtime/storage containment, hard quotas, metadata isolation and independent writer quiescence. |

## Local checks and proof limits

From the **Git checkout root**, the unchanged
[admission driver](../../tools/admission-validation/check.py) supports:

```bash
python3 -B agents/agent-execution-platform/tools/admission-validation/check.py objective
python3 -B agents/agent-execution-platform/tools/admission-validation/check.py model
python3 -B agents/agent-execution-platform/tools/admission-validation/check.py configuration
python3 -B agents/agent-execution-platform/tools/admission-validation/check.py all
```

The driver freezes the current candidate into a private disposable directory,
uses the frozen uv dependency lock with Python 3.12 and the dev group, and runs
selected independent oracles, their supplemental tests and existing foundation
contract regressions. It requires every collected case to pass, with no skipped,
xfail, deselected or missing selected oracle cases; targeted Ruff lint/format
checks and verified snapshot cleanup are also required. `all` selects all three
owners. A single-owner pass does not cover its siblings.

These checks use synthetic observations. They demonstrate deterministic local
admission/replay/denial and immutable-input behavior at the selected candidate.
They cannot turn a caller-provided verification flag into authenticated proof,
exercise transaction races or qualify real providers/deployments. Record the
actual completed result and cleanup evidence for the candidate being reviewed;
this guide and historical test counts are not acceptance receipts. Combined
acceptance and independent integration review remain separate workflow gates.
