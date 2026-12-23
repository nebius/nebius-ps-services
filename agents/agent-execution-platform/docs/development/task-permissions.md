# Task permission reviews and command admission

The local W-01-C7 implementation validates immutable permission records and
admits authenticated approval decisions into application PostgreSQL. Its scope
comes from [W-01-C7](../contracts/implementation.json) and the TP-02/TP-03
[acceptance criteria](../contracts/acceptance.json). The
[permission behavior contract](../contracts/behavior/task-permissions-and-sandboxing.md)
remains the source for wider target access, execution and cleanup obligations.

A successful POST returns a received command. It does not apply a workflow
decision, activate a task lease, provision access or execute an upstream action.
The current local checks exercise real HTTPS authentication and PostgreSQL
admission using synthetic identity and authority fixtures.

## Pure record validation

The exported [Python interface](../../src/ai_support/task_permissions/__init__.py)
is:

```python
from ai_support.task_permissions import validate_review

validate_review(
    review,
    binding=binding,
    agent_instance_id=agent_instance_id,
    target_scopes=target_scopes,
    operation_profiles=operation_profiles,
)
```

`review` accepts positional or keyword use; the other arguments are keyword-only.
The function
returns `None` for valid data or raises `ValueError`. It does not mutate inputs,
contact a provider, create a process or authorize current access. An expired or
unknown review can remain valid inspectable data for an authorized reader.

The [record validator](../../src/ai_support/task_permissions/records.py) uses the
packaged `TaskPermissionFullReview` and `Binding` schemas and checks:

- The complete manifest and assessment binding equals the trusted binding:
  tenant, application project and authorization revision, task, case/generation,
  run, objective revision, principal, audience, execution epoch and recovery
  generation. The manifest also matches the exact agent instance. A child task
  cannot substitute its parent's identity; a standalone run can retain null
  case/generation fields.
- `target_scopes` and `operation_profiles` are dictionaries keyed by registered
  IDs containing exact resolved records. Targets stay in the bound tenant;
  operations refer to those targets. Duplicate IDs, unknown profiles, arbitrary
  IAM roles, credential selectors, command prefixes and unknown schema fields
  are rejected. A narrower profile requires its own registered identity.
- Scalar types are strict: booleans cannot stand in for integer counters,
  floating-point record values are rejected, and schema versions are integers.
  Canonical JSON comparison preserves distinctions such as `true`, `1` and
  `1.0`. Timestamps require a valid calendar instant, seconds and an explicit
  `Z` or numeric offset; lowercase `t`/`z` and fractional seconds are accepted.
  Numeric offsets require hours 00–23 and minutes 00–59 before parsing, so an
  overflowing offset cannot silently normalize to another instant.
- The manifest SHA-256 is over canonical JSON excluding `manifest_digest`.
  The assessment references that digest. Each challenge digest binds its
  purpose, manifest digest, assessment digest, exact review text and sorted
  distinct action IDs. Duplicate challenge purposes or approval IDs fail.
- Manifest expiry does not exceed its task deadline; assessment observation
  does not follow its validity limit. An optional lease matches the binding,
  agent, manifest, assessment and executor and cannot outlive the manifest.
  Its purpose bindings are distinct, match the manifest/assessment digests and
  approve only action IDs present in the manifest.

These checks establish record integrity against supplied trusted context.
Registry resolution, normalization, evidence authenticity and live upstream
permission discovery remain separate owners.

## Server-selected disclosure and authority

[GET task permissions](../../src/ai_support/task_permissions/service.py) resolves
stored project ownership only among the authenticated principal's current
project grants. The API loads current session/group/role permissions and checks
the project's active state, authorization revision and task-specific authority
observation. Revoked sessions and grants do not retain access.

A full view requires `case.read` plus current `case_task_read`, source and
audience entitlement and upstream allowance. It returns the immutable review
with only the challenges currently eligible for that caller. A full reader can
see zero challenges, including an expired or unknown review whose binding and
current disclosure authority still pass validation.

An approver without full disclosure receives exactly `view: approval_only`,
`review_id`, review `version` and one or more eligible challenges. Manifest,
assessment, lease, task state and unrelated objective fields are absent. With
no eligible challenge, that caller receives 404. The server chooses the view;
query parameters, including `view=full`, are rejected rather than widening it.

Each challenge has its own `approval_id`, purpose, `proposal_digest`,
`expected_version`, expiry, eligibility and deterministic `review_text`.
Use the challenge's version when deciding it; the review version cannot replace it.
Stored approval records must exactly match the challenge, review and
manifest/assessment digests.

| Stored purpose | Required current purpose-specific observation |
| --- | --- |
| `task_authorization` | `task_authorization_current`: delegation to authorize this task. |
| `access_provisioning` | `iam_admin_current`: independent upstream grant authority. |
| `evidence_entitlement` | `source_owner_current`: independent source-owner delegation. |

Every decision also requires `approval.decide`, the purpose in the current
allowed-purpose set, source/audience entitlement, upstream allowance and
satisfied separation of duties. The authority record has an exact field set,
a positive integer revision, strict boolean flags, unique known purposes,
finite future expiry and authentication/authority evidence references. Missing,
malformed, expired or denied observations fail closed. A portal approval role
supplies none of the other purposes and cannot override a source deny.

## HTTP interface

The [API routes](../../src/ai_support/api.py) reuse the
[authenticated foundation](foundation.md) and the canonical
[OpenAPI contract](../contracts/openapi.json).

| Method and route | Result and authorization |
| --- | --- |
| `GET /v1/agent-tasks/{id}/permissions` | 200 `TaskPermissionReview`, with server-selected full or approval-only disclosure. |
| `POST /v1/approvals/{id}/approve` | 202 `CommandReceipt` after current approval authority and atomic admission. |
| `POST /v1/approvals/{id}/deny` | The same received-command contract, with a deny decision. |
| `GET /v1/commands/{id}` | 200 `CommandReceipt` only for its original actor with current originating-operation authority. |

All four routes require a current authenticated session, infer project scope
from stored ownership and reject query parameters. Successful and error
responses use `Cache-Control: no-store`.

Each POST accepts only three JSON fields: `proposal_digest`, `expected_version`
and `decision`. The decision is `approve` on the approve route and `deny` on the
deny route. The digest and version come from the exact eligible challenge.
The client cannot supply a purpose, principal, scope or authority override.
Use `Content-Type: application/json` and these mutation headers:

- `Origin`: the configured public origin.
- `X-CSRF-Token`: the current session's CSRF token.
- `X-AEP-Contract-Identity`: exactly one lowercase 64-character SHA-256 of the
  canonical JSON session contract identity.
- `Idempotency-Key`: exactly one value of 16–128 ASCII letters, digits,
  underscores or hyphens. Retain it for an exact transport retry.

Malformed request fields, missing/invalid idempotency or contract-identity
headers produce 422. A mismatched contract identity produces 409
`contract_mismatch`; CSRF/Origin rejection produces 403. Invalid current access
is concealed with 404 where appropriate; a revoked session produces 401.
Stale challenge versions/digests and closed admission produce 409. These
rejections do not create decision outputs.

A successful POST returns `Location: /v1/commands/{command_id}`, `Retry-After: 2`
and `Idempotency-Key-Expires-At`. Its receipt has `status: received` and
`projection_version: 0`. Poll the Location using the same authenticated actor;
no ambient case-read permission is needed, but the current project and
purpose-specific authority for the original approve/deny operation is required.
A full reader or another approver cannot poll someone else's receipt. The
stored command, immutable input digest, actor, operation and receipt binding
are checked; a prior receipt grants no future authority.

## Ordered durable admission

The [service](../../src/ai_support/task_permissions/service.py) and
[domain transaction owner](../../src/ai_support/domain.py) perform admission in
one database transaction:

1. Authenticate the session, resolve the current project grant, validate the
   request and reauthorize the stored purpose, Origin, CSRF and contract identity.
2. Lock transport identity with the tuple tenant, principal, operation, target
   and idempotency key. After the lock is acquired, recheck project access and
   the stored purpose's current authority before reading a saved result. If
   that authority expired during the wait, return 404 without a Location or
   expiry header. With current authority, exact content replays the original
   response before new-state checks. Different content conflicts and a retained
   entry past its 24-hour deadline returns 410.
3. For new work, discover the registered stream and lock case fence when
   present, then workflow binding, then task head. Revalidate the head after
   waiting, match case/generation/run/objective revision, require open admission
   and recheck purpose authority using fresh database time.
4. Require a current uncancelled task, `needs_approval` review, complete non-unknown
   assessment, unexpired manifest/task/budget/assessment/challenge and an
   undecided eligible challenge with exact digest/version. Stream sequence
   orders commands; challenge version independently controls permission-record
   compare-and-set. Distinct purposes can consume successive stream positions;
   the same approval/version cannot acquire two committed inputs.
5. Atomically insert the command, immutable decision input, received receipt,
   pending handoff and idempotency response, and advance the stream sequence.
   A handoff insertion failure rolls back all these outputs and the sequence.

The input preserves the exact request, binding, authenticated actor, purpose,
authentication and authority evidence, authority revision, separation of duties,
manifest/assessment/review-text digests, action IDs, original operation,
decision time, expiry and one-use allowance. The command's `payload_ref` is its
command ID and its `payload_digest` binds that input. Its deadline is capped by
challenge, manifest, task, budget, assessment, authority and session expiry.
The pending handoff retains command ID, workflow binding and sequence.

Admission leaves the immutable review and its business state unchanged. Relay
delivery, Temporal interpretation, applied/terminal receipt updates, capability
issuance and effect execution require their own implementation and evidence.
See [workflow ownership](../contracts/behavior/workflows-and-effects.md) and
[public API behavior](../contracts/behavior/channels-and-public-api.md).

## Application storage boundary

[Application migration 2](../../src/ai_support/task_permissions/migration.py)
appends to the existing migration ledger without rewriting version 1. It adds
permission records/heads, approvals, task-specific authorities, case fences,
workflow bindings, commands, command inputs, receipts and handoffs.
Tenant/project keys, ownership foreign keys and forced row-level security bind
reads and writes to both current transaction scopes.

The application runtime can select/insert immutable permission records,
approvals, commands and command inputs, but cannot update or delete them.
Task-specific authority observations are read-only to that runtime. Mutable
heads, fences, stream metadata, receipt projections and handoff state have
separate update privileges; those privileges do not prove a downstream writer
is implemented. The unique approval/version constraint protects competing
inputs, while unique stream sequence protects ordering. This uses the existing
[domain storage](domain-storage.md) and [tenancy](tenancy-isolation.md) boundaries.

## Requirement and feature participation

The 24 source-linked pairs below participate in W-01-C7 through TP-02/TP-03.
Each contribution refers only to this permission-record/API admission boundary.
A shared prerequisite does not complete the wider feature or its inherited
acceptance criteria. Existing foundation and domain-storage results keep their
own evidence; later runtime, UI, provider and release gates remain open.

| Canonical pair and source | W-01-C7 participation | Remaining integration and proof |
| --- | --- | --- |
| [REQ-001](../requirements.md#req-001-administrator-capabilities-and-connections) / [FEAT-001](../design.md#feat-001-administrator-capabilities-and-connections); [source](../contracts/behavior/administration-and-connections.md) | Exact registered target/profile identities and separate access-provisioning approval authority. | Connection administration, protected credentials and lifecycle activation. |
| [REQ-002](../requirements.md#req-002-agent-execution-and-skills) / [FEAT-002](../design.md#feat-002-agent-execution-and-skills); [source](../contracts/behavior/agent-execution-and-skills.md) | Exact task/agent/epoch binding and authenticated admission of bounded task decisions. | Agent execution, delegation, runtime dispatch and independent review/verification. |
| [REQ-004](../requirements.md#req-004-agent-resource-management-and-self-monitoring) / [FEAT-004](../design.md#feat-004-agent-resource-management-and-self-monitoring); [source](../contracts/behavior/agent-resource-management.md) | Manifest budgets/deadlines and decision expiry cap admission. | Host accounting, hard resource enforcement, reservations and cleanup. |
| [REQ-005](../requirements.md#req-005-built-in-specialist-agents-and-independent-model-bindings) / [FEAT-005](../design.md#feat-005-built-in-specialist-agents-and-independent-model-bindings); [source](../contracts/behavior/builtin-specialist-agents.md) | The common task permission seam binds agent identity and independent purposes. | Specialist runtime/model bindings and typed specialist evaluations. |
| [REQ-007](../requirements.md#req-007-capability-registration-and-configuration) / [FEAT-007](../design.md#feat-007-capability-registration-and-configuration); [source](../contracts/behavior/capability-registration-and-configuration.md) | Exact resolved registry records reject arbitrary selectors and substituted profiles. | Registry/compiler authenticity, capability activation and runtime revocation fences. |
| [REQ-014](../requirements.md#req-014-human-access-and-federation) / [FEAT-014](../design.md#feat-014-human-access-and-federation); [source](../contracts/behavior/human-access-and-federation.md) | Real signed OIDC session path, current project grants and decision authority are rechecked. | Complete federation/onboarding, recent-auth and installed-release qualification. |
| [REQ-016](../requirements.md#req-016-information-boundaries-and-handling) / [FEAT-016](../design.md#feat-016-information-boundaries-and-handling); [source](../contracts/behavior/information-boundaries.md) | Minimal approval-only projections and protected immutable decision evidence. | All custody boundaries, disclosure classification and public-artifact qualification. |
| [REQ-019](../requirements.md#req-019-knowledge-retrieval-and-memory) / [FEAT-019](../design.md#feat-019-knowledge-retrieval-and-memory); [source](../contracts/behavior/knowledge-retrieval-and-memory.md) | Evidence entitlement remains independent of task or upstream approval. | Knowledge retrieval, memory writes, transitive provenance and graph authorization. |
| [REQ-020](../requirements.md#req-020-model-provider-administration) / [FEAT-020](../design.md#feat-020-model-provider-administration); [source](../contracts/behavior/model-provider-administration.md) | Portal permission cannot supply upstream model/provider authority. | Provider connection activation, model grants, gateway dispatch and provider qualification. |
| [REQ-023](../requirements.md#req-023-observability-runbooks) / [FEAT-023](../design.md#feat-023-observability-runbooks); [source](../contracts/behavior/observability-runbooks.md) | Received receipts and explicit rejection boundaries support bounded admission diagnosis. | Operational alerts, runbooks and independently verified live recovery. |
| [REQ-024](../requirements.md#req-024-observability) / [FEAT-024](../design.md#feat-024-observability); [source](../contracts/behavior/observability.md) | Durable command/actor/sequence identity supports future correlation. | Telemetry emission, sanitization, collection, queues and destination qualification. |
| [REQ-025](../requirements.md#req-025-operations-ha-and-recovery) / [FEAT-025](../design.md#feat-025-operations-ha-and-recovery); [source](../contracts/behavior/operations-ha-and-recovery.md) | Atomic pending handoffs, ordered ingress and exact authorized retries preserve admission state. | Temporal reconciliation, HA, restore barriers and remote effect recovery. |
| [REQ-030](../requirements.md#req-030-qualification-and-delivery) / [FEAT-030](../design.md#feat-030-qualification-and-delivery); [source](../contracts/behavior/qualification-and-delivery.md) | Independent pure and authenticated API/PostgreSQL checks exercise the scoped criterion. | Full inherited acceptance, W-01 exit, release and production gates. |
| [REQ-031](../requirements.md#req-031-openai-agents-sdk-integration) / [FEAT-031](../design.md#feat-031-openai-agents-sdk-integration); [source](../contracts/behavior/sdk-runtime-integration.md) | The application owns task binding and command authority outside an agent SDK. | SDK adapters, runtime tools, execution deadlines and effect receipt reconciliation. |
| [REQ-033](../requirements.md#req-033-task-permissions-and-sandboxing) / [FEAT-033](../design.md#feat-033-task-permissions-and-sandboxing); [source](../contracts/behavior/task-permissions-and-sandboxing.md) | Complete review integrity, minimal views and all three independent approval purposes. | Permission normalization/discovery, target execution, lease issuance and independent cleanup. |
| [REQ-036](../requirements.md#req-036-web-ui-and-agent-workspace) / [FEAT-036](../design.md#feat-036-web-ui-and-agent-workspace); [source](../contracts/behavior/web-ui.md) | Authenticated review/decision/status APIs preserve current rights and receipt semantics. | Task permission UI, complete browser journeys, reconnect behavior and accessibility. |
| [REQ-038](../requirements.md#req-038-workspace-tools-agent-assignments-and-execution-environments) / [FEAT-038](../design.md#feat-038-workspace-tools-agent-assignments-and-execution-environments); [source](../contracts/behavior/workspace-tools-and-sandboxes.md) | Registered target/operation scope and exact task identities constrain the shared admission seam. | Workspace setup, tool assignments, environment activation and execution effects. |
| [REQ-040](../requirements.md#req-040-wider-workspace-and-environment-interfaces) / [FEAT-040](../design.md#feat-040-wider-workspace-and-environment-interfaces); [source](../contracts/behavior/cloud-workspaces-and-automation.md) | Stored run/task/project bindings can support later workspace consumers. | Environment, checkpoint, sharing, export and lifecycle interfaces. |
| [REQ-041](../requirements.md#req-041-user-automation-and-email-interfaces) / [FEAT-041](../design.md#feat-041-user-automation-and-email-interfaces); [source](../contracts/behavior/cloud-workspaces-and-automation.md) | Current purpose authority and finite decision lifetime are prerequisites for future automation. | Schedules, standing work authority, occurrences, email and delivery reconciliation. |
| [REQ-042](../requirements.md#req-042-restricted-native-build-qualification) / [FEAT-042](../design.md#feat-042-restricted-native-build-qualification); [source](../contracts/behavior/git-repositories-and-artifact-registries.md) | Exact registered operation constraints and task budgets remain bound in review data. | Native build profiles, offline isolation, hard bounds and independent output verification. |
| [REQ-043](../requirements.md#req-043-conflict-safe-artifact-distribution) / [FEAT-043](../design.md#feat-043-conflict-safe-artifact-distribution); [source](../contracts/behavior/git-repositories-and-artifact-registries.md) | Immutable proposal/input digests preserve the reviewed action identity. | Conflict-safe artifact publication and anonymous digest-bound retrieval. |
| [REQ-044](../requirements.md#req-044-provider-observability-activation) / [FEAT-044](../design.md#feat-044-provider-observability-activation); [source](../contracts/behavior/observability-nebius.md) | Current task/source/upstream authority is a prerequisite for protected observations. | Provider observability activation, least privilege, retention/cost and credential custody. |
| [REQ-045](../requirements.md#req-045-conditional-native-model-and-scorer-adapters) / [FEAT-045](../design.md#feat-045-conditional-native-model-and-scorer-adapters); [source](../contracts/behavior/builtin-specialist-agents.md) | The common permission seam preserves task/agent identity and independent authorization. | Native model/scorer adapters, wire contracts and quality qualification. |
| [REQ-046](../requirements.md#req-046-hostile-execution-and-storage-containment) / [FEAT-046](../design.md#feat-046-hostile-execution-and-storage-containment); [source](../contracts/behavior/task-permissions-and-sandboxing.md) | Scope, epoch, registered operations and deadlines cannot be widened by approval input. | Hostile execution/storage containment, quotas, metadata isolation and writer quiescence. |

## Local checks and proof limits

From the **Git checkout root**, the complete
[task-permissions validation driver](../../tools/task-permissions-validation/check.py)
is:

```bash
python3 -B agents/agent-execution-platform/tools/task-permissions-validation/check.py all
```

Use the [foundation prerequisites](foundation.md#development-and-proof) and
[domain storage fixture boundaries](domain-storage.md#limits-and-proof). The
full driver freezes the candidate into a private disposable snapshot, installs
the unchanged locks, inventories selected runtimes and runs backend, frontend
and deployment lint, format, type, independent-oracle and build checks. It
retains the foundation/domain checks and adds the permission driver's own lint
and format checks. The backend run includes existing admission, public-web,
foundation, domain-storage and tenancy regressions.

The [independent unit oracle](../../tests/unit/test_task_permissions_oracle.py)
checks complete bindings, exact registries, digests, strict types, duplicate
challenges, input nonmutation and valid expired/unknown data without external
effects. The [supplemental boundaries](../../tests/unit/task_permissions/test_boundaries.py)
and [timestamp offset cases](../../tests/unit/task_permissions/test_timestamp_offsets.py)
exercise malformed current authority and both valid and invalid timestamp
boundaries, including authority and immutable challenge expiry fields.

The [independent integration oracle](../../tests/integration/test_task_permissions_oracle.py)
uses actual HTTPS requests and signed synthetic OIDC login, with independent
SQL observations. It covers full/approval-only disclosure, each purpose,
revocation, schema/header/version rejection without mutation, exact retry after
stream closure, concurrent ordered purposes, atomic rollback on handoff failure,
substituted bindings, expiry, cross-tenant denial and runtime RLS/immutability.
The invocation selects the complete backend test directory and requires successful
collected outcomes; skips and expected-failure outcomes are rejected. Its W-01-C7
guard also requires all 15 named permission integration groups and at least 10
pure permission groups. Fixture setup establishes only prior task/registry/authority
facts; it does not pre-create the tested command, input, receipt or handoff.

The [upgrade tests](../../tests/integration/backend/test_permission_upgrade.py)
create receipts through the authenticated API on migration 66 and replay
them after migration 71. They hold the retry lock across an authority deadline
and check command outputs, the workflow sequence and receipt count independently.
On this upgrade path the service cannot insert a fresh retry record. A new
decision must return 503 and roll back all effects. Positive admission on the
current schema still requires separate proof.

Owned fixtures verify their container, volume, network and protected temporary
file teardown. The driver verifies candidate snapshot cleanup. This fixture
cleanup is distinct from product task-access cleanup: it does not qualify
remote writer quiescence or removal of provider grants.

A passing local run supports only the exercised API/PostgreSQL admission and
selected regressions for that candidate. It does not prove live IAM discovery
or grants, runner/sandbox enforcement, Temporal application or relay delivery,
production identity activation, Kubernetes containment, HA/restore, provider
execution, remote cleanup or production readiness. Full feature acceptance and
independent integration acceptance remain separate gates.
