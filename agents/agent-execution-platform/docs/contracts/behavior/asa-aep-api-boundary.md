# ASA and AEP product and API boundary

> Active design amendment 2026-12-04. These contracts require implementation
> and runtime qualification; documentation and synthetic checks do not prove it.

This contract refines [platform ownership](platform-and-agents.md),
[API transport](channels-and-public-api.md), [Runs](distributed-agent-runs.md),
[Case workflows](workflows-and-effects.md) and [WebUI](web-ui.md).
REQ-008, REQ-010, REQ-015, REQ-027, REQ-036 and REQ-037 retain their owners.
Active schemas, OpenAPI, permissions and protocols must express this same boundary.
Historical extraction snapshots and previously recorded results remain unchanged.

## Two products in one system

AEP and ASA are distinct product domains in one integrated system. They share
login, tenant/project identity, navigation, configuration infrastructure and
qualified platform services. Each domain owns its backend API and business state.
Shared deployment is compatible with this boundary; separate deployments,
databases, gateways, queues and permission systems are not prerequisites.

```mermaid
flowchart LR
    Support[WebUI: Support] --> ASA[ASA backend API]
    Execution[WebUI: Agent Execution] --> AEP[AEP backend API]
    ASA -->|Authorized investigation request| AEP
    AEP --> Runtime[Agent runtime and task execution]
    AEP -->|Status and authorized evidence| ASA
```

| Owner | Responsibilities | API consumers |
| --- | --- | --- |
| ASA | Support tickets/Cases, messages, source context, investigation decisions, support evidence, resolution, escalation and ticket connectors | Support WebUI and separately admitted channel adapters |
| AEP | Agent definitions and revision lifecycle, Run admission, agent runtime provisioning, bounded teams, task execution, execution status and evidence | Agent Execution WebUI and the authorized ASA backend |
| Shared platform | Authentication, project membership, current grants, configuration, command infrastructure, audit, artifact custody, model/tool policy and aggregate accounting | Both domains through their existing owners |

ASA users manage tickets. They do not create agents or teams, select model
bindings, or invoke runtime provisioning through the ASA interface. Someone
separately authorized to use AEP can author and operate agents in its area.
The AEP API enforces that distinction; hiding controls in the WebUI is insufficient.

## Resource identities and lifecycle

An **AgentDefinition** is a reusable, revisioned AEP configuration. Creating or
editing it is inert. A **Run** is an admitted execution with pinned definitions,
inputs, authority and budgets. Runtime agents are provisioned for admitted work
through the existing controller; saving a definition does not start them.
A **Case** is ASA's support ticket and exists independently of either resource.

Ticket creation accepts the existing closed `CaseCreate` message, project and
optional source binding. It creates the ticket and its deterministic Case workflow
through the existing command/start-intent transaction. It creates no Run, agent
definition, runtime Pod or execution reservation. An unavailable AEP execution
capability must not prevent valid ticket intake, reading or contribution.

`Case.run_id` is a required nullable projection of the current admitted
investigation, not the identity of the ticket. `Run.case_id` and `case_generation`
retain immutable correlation; standalone AEP Runs have neither. Preserve history
when the current binding changes. Initially permit at most one nonquiescent
investigation per ticket, including a pending request whose Run is not yet known.
This concurrency limit is a selected implementation policy, not a requirement
that every ticket have an agent.

Before an investigation request, execution authorization and steering are null.
`execution_health` describes the deterministic Case workflow, not an active agent.
Notification delivery is `not_requested` until an actual delivery intent exists.
The nullable `investigation_command_id` points to the existing command receipt
once a request exists. That receipt distinguishes pending admission, rejection
and a known Run; a null pointer means no current request. Do not fabricate a Run
or running-agent status to fill a projection or receipt field.

## API ownership and responses

Keep the existing versioned resource paths and stable operation identities.
The OpenAPI document groups operations by domain; a shared router remains a
transport facade over distinct domain owners, not a combined business service.

| API family | Owner and caller | Meaning |
| --- | --- | --- |
| `/v1/cases` and `/v1/cases/{id}/...` | ASA; Support WebUI | Ticket intake, permitted queries, messages and explicit ticket controls |
| Project `/agents` and revision/validation/activation operations | AEP; authorized AEP users | Reusable configuration authoring, with no runtime allocation |
| Project `/runs` and Run query/control/event operations | AEP; authorized AEP users or the scoped ASA workload | Admit execution, provision runtime on demand, inspect and control admitted work |
| `/v1/commands/{id}` | Shared receipt owner; authorized originating actor | Sanitized outcome of the stored originating operation, never a permission grant |

Project routes use the existing
`/v1/tenants/{tenant_id}/projects/{application_project_id}` prefix. The Support
WebUI calls ASA's API. ASA calls AEP's API to obtain execution; it never inserts
AEP Run/task rows, starts AEP workflows, calls its scheduler or creates runtime
resources directly. Both AEP callers reach the same admission implementation.

Preserve current response semantics: ticket commands return `202 CommandReceipt`
after durable admission. Agent and Run creation return `201` with canonical
`Location` after the corresponding resource exists. A new Run may be `queued`;
its creation response does not certify agent readiness or completed work. Use
existing status queries, ordered events/reset, receipts and explicit cancellation
to observe subsequent transitions. Do not add a parallel Provision object.
These meanings follow [HTTP creation and acceptance semantics](https://www.rfc-editor.org/rfc/rfc9110.html#name-201-created).

Keep bounded strict JSON, existing Problem responses, current access before replay,
expected revisions, canonical idempotency keys, safe `Retry-After` and finite
timeouts. An ambiguous response never authorizes retry with a new semantic identity.
Generate clients from the same canonical schemas; keep browser and service
authentication adapters separate. Service credentials never enter browser code.

## Ordinary ticket-message admission

The ASA operation `messages_case`, `POST /v1/cases/{id}/messages`, accepts the
existing closed `CaseMessage` (`message`, `generation`,
`expected_objective_revision`) and returns `202 CommandReceipt`. The Support
WebUI uses this API; contribution neither selects nor creates agents or Runs.
The existing command receipt route recovers the originating operation under
current authority. No new contribution resource or receipt store is introduced.

Admission requires current `chat.use`, `case.contribute`, content rights and the
same own/shared Case access plus narrowed source/audience rights as ticket reads.
Keep session, Origin/CSRF, contract identity, strict request and single retry-key
checks. Resolve an exact authorized retry before new generation, objective,
sealing, candidate or capacity checks; changed payload under the same key
conflicts. A prior receipt is not an authorization grant.

For a new command, lock the Case fence before its registered workflow binding.
Use the stored generation and objective revision, initially one; do not require
an applied projection head just to enqueue a message behind initialization.
Recheck authority after waits and immediately before commit: current ordinary
C10, exact bound registration and observation digest, policy, release/build,
recovery generation, source/audience narrowing, sealing, deadlines and capacity.
Do not retarget an existing stream to a newer default registration. Negative
initialization alone does not seal admission; later ordered application remains
responsible for terminal outcomes without starting work.

Persist one immutable `case_message` command input, one kind-`message` command,
one received receipt, one pending SIGNAL handoff and the next stream sequence
atomically. Reuse the existing thirteen-field private input envelope with the
new message request and source operation. Capture the contributor's new six-field
initiating-session reference; never copy the initial actor's session or deadline.
`historical_source` narrows current contributor grants while retaining the
original Case's source/audience targets. Later message application requires its
own operation-specific authority resolution; the create-only resolver is not a
message authorization path.

The message deadline is the minimum of the stored generation deadline, the new
initiating session expiry and current source expiry when present. Never renew the
generation, recalculate create deadlines or clip a new message to the original
start deadline. Pending count and canonical input bytes are bounded per registered
stream by configured maxima minus reserved control capacity. Include initialization,
all still-pending inputs and the proposed complete input; finalized applied/rejected/expired outcomes
release capacity, while received/reconciliation-required, missing or ambiguous
outcomes remain pending. Count every unresolved command on the exact binding,
including any control entries; do not infer a command-kind allowlist. Missing or
invalid canonical input refuses admission rather than counting as zero bytes.

Admission writes no message business row, projection, Event, Run, agent,
reservation or new START intent. SIGNAL delivery, authenticated application,
reopen/seal and execution remain separate qualification boundaries. For this received-only increment, a new stale or sealed-generation request returns
409 before admission mutation, after exact authorized retry lookup. This does not
fulfill or replace the full-product requirement to retain post-seal messages as
explicit closed-generation outcomes or route a separately authorized new/reopen
request. That terminal-outcome publisher remains unimplemented; the initial
subset cannot qualify complete post-seal behavior. Reopen is
not an alias: it needs an applied initialization, sealed/drained predecessor,
cleanup/effect resolution and a new generation compare-and-set.

Use a new forward application migration 32 to extend immutable command-input
constraints for messages, preserving historical migration bytes, approval and
create guards, and scoped runtime privileges. Wire the existing message API and
receipt dispatcher to the Case owner. Test concurrent exact retries, rollback,
head/registration drift, expired current contributor after lock waits, capacity,
source/audience denial, and pending-initialization ordering. Component, native
API/storage, SIGNAL delivery and whole-slice proof remain separately reported.

### Support ticket message form

Extend the existing Support ticket detail page and shared session client; reuse
its create, receipt and authorized metadata routes. Show message contribution
only with a loaded matching Case, active scoped session, `chat.use` and
`case.contribute`. Submit only the entered message and loaded generation/objective
revision through `messages_case`; neither select agents nor call AEP APIs.

Validate the exact 202 response, canonical command Location and matching Case,
generation and positive sequence before showing received admission. The receipt's
nullable Run correlation is not proof of execution or a required agent binding.
Refresh the originating command receipt explicitly under current authority.
Do not display the submitted text as a persisted conversation entry or infer
application, investigation, resolution or workflow delivery from admission.

Keep the exact original path, body, key and finite retry window only in mounted
memory after uncertainty. Reuse the session client's existing project-scoped
marker with a distinct `case-message` kind and no body/key persistence. A metadata
GET, later denial or changed generation cannot confirm that send. Exact retry
uses its original body/key; current access loss, logout, scope changes and late
responses follow the existing teardown and epoch rules. Keep ticket intake and
message markers independent, with no automatic retries or silent reopen.

Add `CaseMessage` to the existing runtime contract generator's selected roots,
preserving all prior definitions and unchanged OpenAPI/declaration identities.
The schema is already public and reference-free; this changes runtime validation
coverage, not the API. Update only affected generator/oracle pins through their
existing owner. Pure component/schema checks may proceed alongside backend work;
a complete browser/API journey waits for both integrated candidates. Conversation
history/application, SIGNAL delivery and complete post-seal behavior remain
separate later qualification.

## Authentication and authority at the AEP boundary

Browser requests retain session, Origin and CSRF validation. ASA uses a distinct
registered `asa-service` workload identity over the private mutual-TLS listener.
The browser listener remains separate: the existing private transport requires
client certificates for its whole listener. Expose only the ASA operation
allowlist on that private listener, backed by the same AEP handlers. Do not use
optional client certificates, synthetic browser sessions or identity headers as
fallbacks.

The existing deployment-control registrar owns protected operator enrollment and
revocation. It registers an externally supplied approved-CA certificate; it does
not issue certificates. Retain installation-owned CA/server credentials and
certificate validity limits. Extend registration with a closed ASA variant and
explicit tenant, project, audience, permitted operation, approved configuration
and finite lifetime bindings. Lifecycle-job registration remains distinct and
does not automatically authorize ASA. Runtime access to registrations remains
read-only; revocation is checked on every request, including a reused connection.
Outbound provider federation is not inbound AEP authentication.

The normal ASA investigation grant permits only necessary admitted support Run
operations and approved agent metadata reads. It does not permit definition
authoring, unrelated Runs or arbitrary project access. Registration and selected
configuration references are independently verified against stored authority,
not copied from request JSON. ASA's execution-selection configuration identifies
approved support definitions/revisions, mandatory duty bindings and finite policy
ceilings. Model-purpose defaults alone cannot select an agent or grant execution.

`AsaServiceRegistration` binds the verified certificate fingerprint, deployment,
environment, service role, instance, tenant, audience, revision and validity to
unique project bindings. Each project binding contains the exact operation
allowlist and `AsaExecutionSelection` digest. The initial bound is 1–100 projects
per registration, a contract limit requiring qualification rather than capacity
evidence. The existing registrar's maximum certificate lifetime and revocation
semantics remain in force.

`AsaExecutionSelection` is a closed signed configuration record for one tenant,
project, deployment and environment. It pins its revision, agent definition and
revision, complete model/duty bindings, budget-profile expectation and expiry.
Authenticate its canonical digest through the current signed configuration owner.
Resolve resource, budget and distributed policies through existing configuration
and exact agent references; pin their established `RunExecutionSnapshot` digests.
Do not introduce a second policy copy or let selection enlarge current grants.

The selected signed carrier is the optional
DeploymentProfile.spec.asa_execution_selections array, bounded to one hundred existing
AsaExecutionSelection records. Omission and [] mean no selection; null is invalid.
Reject duplicate tenant/project keys and malformed or scope-inconsistent entries before
selecting one. Only the original-bound current active C10 reader can provide the
matching selection digest and publication evidence. A parser result, historical
signature, desired-only import or supplied current flag is not current authority. The
schema/generator and current-owner implementation is the bounded selection packet;
service registration and Run admission remain separate.

The integrated selection component enforces process, thread, loop and registered
SQL-worker provenance at its owner boundaries. Its retained source controls use
doubled external originals and current C10 access; they do not qualify genuine
current authority, signed installation, service registration or Run admission.
See the ASA execution-selection source component delivery record in the design.

Preserve both the calling workload identity and the initiating human when work is
human-triggered. Validate that person's current identity lease, Case/source rights,
execution permission and denied-state fences along with the service grant.
The service must not replace an expired human lease with its own identity.
Autonomous ASA execution requires the separately qualified finite
`WorkAuthorization` path; ingestion or notification authority is insufficient.
Recheck current authority before receipt replay and new dispatch. The same checks
apply regardless of browser or backend transport, following
[OWASP authorization guidance](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html#validate-the-permissions-on-every-request).

Apply the authority needed by the specific operation. New execution, input and
steering require valid initiating work authority. Status and evidence reads use
current reader/service/object/source rights; receipt lookup retains the original
actor and current originating-operation policy. An expired execution lease does
not suppress an independently authorized status read or exact cancellation and
reconciliation. Those operations grant no new work or automatic resume. An expired
or revoked current service registration still denies the service request.

For new Run admission and approved-definition metadata reads, compare the
selection digest with the current authenticated configuration head as well as
its signature and service grant. A historical valid signature is insufficient.
Existing Runs retain their admitted snapshots; a changed default alone does not
prohibit authorized status/reconciliation or rewrite their pinned inputs.

The default project `User` role contains support capabilities. AEP's existing
Run Operator and Project Agent Administrator roles remain separately assignable.
Ticket create, message and reopen permissions do not require `task.start` merely
to persist ticket state; actual investigation admission still requires execution
authority. Administrator roles retain their existing lack of implicit content
access. Shared navigation does not confer cross-domain permissions.

## On-demand investigation and reliable handoff

ASA's deterministic application owner decides when an investigation is needed.
A model may propose an investigation but cannot authorize it. At that point ASA
selects from approved AEP support definitions and constructs the complete pinned
execution request. No per-ticket agent preset or user agent selection is required.
Missing eligible configuration or unavailable capacity leaves a usable ticket
with a truthful blocked investigation; there is no guessed default agent.

The browser `RunCreate` variant is `project_run` with null support reference.
Only the admitted ASA workload can use `support_agent`. Its support reference
binds `admission_command_id`, the stored investigation command, Case and generation.
AEP independently
checks that command's current authority and fence; a caller-supplied identifier
or `entry_point` value alone grants nothing.

An investigation command records `asa_service_registration_id` alongside the
original human principal. ASA-issued input, steer and cancel commands record the
actual calling registration through the same command/audit owner. These fields
come from verified transport and stored authority, never user request claims.
An unrelated service registration in the same project cannot replay or control
another service's investigation. Credential succession requires an explicitly
qualified binding that preserves workload identity, current grants and denials;
the initial contract does not imply automatic continuation after replacement.

1. ASA atomically records a typed investigation command, immutable payload and
   semantic identity, receipt, exclusive Case investigation slot and outbox item.
   The slot exists while `run_id` is still null. Reuse the existing command owner;
   do not create another ticket or provisioning ledger.
2. The existing relay delivers the request through AEP's API outside the database
   transaction. Its finite retry policy retains the same immutable command/key.
3. Under current authorization and the established Case-before-Run lock order,
   AEP deduplicates that command and atomically creates one Run, execution
   snapshot, reservations and workflow-start intent. Check exact approved agent,
   model, source, resource and budget inputs before any allocation.
4. ASA records the returned Run binding by expected Case generation and intent.
   A lost reply is reconciled through the same identity. Concurrent different-key
   attempts cannot bypass the existing occupied investigation slot.
5. Cancellation before the reply fences further admission and reconciles any
   already committed Run. Unknown, canceling or draining work retains its slot
   and conservative accounting until independently settled. Acknowledgment alone
   does not prove cleanup or free the slot.

No distributed transaction across HTTP is assumed. Common PostgreSQL transaction,
authorization and command infrastructure can be reused without exposing another
domain's private mutable tables as an API.

## Ticket controls, history and resolution

An ordinary message appends information; it neither changes the accepted objective
nor starts an agent. Explicit objective/control requests retain their optimistic
guards. With an admitted investigation, target the exact Run and revision through
the canonical control path; never whichever Run happens to be current on delivery.
Without one, ticket-only transitions need no invented task or execution effect.
Reauthorization without existing admitted work is rejected.

Reopen creates a new ticket generation through the existing CaseWorkflow protocol,
not a new AEP Run. Preserve predecessor CAS, seals, stale-result rejection,
security denials and exact cleanup of any earlier work. A ticket with no prior
execution needs no execution-budget balance to reopen. Later investigation
admission remains subject to cumulative Case spend, held/unknown reservations and
current project/tenant/provider allowances; reopening never refills them.

AEP returns execution outcomes and authorized evidence references. ASA owns the
support decision and communication. A completed Run, model claim, obsolete
generation result or evidence derived from revoked input cannot automatically
resolve a ticket or disclose content. Keep independent outcome verification,
source lineage, current audience rights and effect approvals.

## Internal ticket-intake interfaces

The following private records implement the existing configuration/release,
application identity, Case and workflow owners. They add no public route,
independent registry service or execution authority. They require implementation.

### Protected configuration and current registration

An optional protected `Settings.case_intake` input has the closed shape
`{schema_version: 1, registrations: [...]}`, with 1–100 registrations. Absence
disables new ticket intake; partial or malformed configuration fails startup.
Existing ticket reads retain their independent current-authority checks.
Reject duplicate tenant/project scope keys and inconsistent application Temporal
namespaces within one environment/trust domain.
Bind every registration to the validated DeploymentProfile's `metadata.name`
and the explicitly selected protected environment, which must occur in its
`configuration_repositories`. Do not infer that environment, accept it from an
HTTP caller, or substitute the API Settings' release identity for deployment scope.

Each closed `CaseWorkflowRegistration` contains:

| Fields | Required representation |
| --- | --- |
| `registration_id`, `tenant_id`, `application_project_id`, `environment_id`, `deployment_id` | Existing bounded identity strings |
| `revision` | Integer from 1 through the existing safe-integer ceiling |
| `configuration_digest`, `release_manifest_digest` | Lowercase SHA-256 digests |
| `policy_id`, `policy_digest` | Exact selected `RegistryBundle.policies[]` identity |
| `intake_audience_id` | Application-owned audience for intake without a source binding |
| `temporal_namespace` | Logical application namespace for the environment/trust domain |
| `worker_deployment_name`, `worker_build_id` | Exact approved Worker Deployment Version, bound to the release |
| `start_intent_ttl_seconds` | Positive finite integer; no implicit default |
| `max_pending_commands`, `max_pending_command_bytes` | Positive finite command admission ceilings |
| `reserved_control_commands`, `reserved_control_bytes` | Positive control capacity strictly below the corresponding ceiling |

Reject unknown fields, booleans/floats where integers are required, NULs and
unpaired surrogates. Use existing identity bounds and digest representation;
reject arithmetic that cannot produce a supported finite deadline.
`workflow_type="CaseWorkflow"` and `task_queue="support-control"` are constants,
not caller-selected destinations. Reuse the selected DeploymentProfile's
capacity, API, retention and business-deadline limits. Its Kubernetes Temporal
namespace is distinct from this logical application namespace.

Configuration/release registration (C-10) validates approved configuration,
selected policy, exact release/build relationship, current recovery/denial state
and required worker qualification before publishing a current registration.
Parsed settings and an immutable `VerifiedConfigurationAssembly` are declarations;
neither grants activation or intake authority. Its existing
`qualified_for_runtime=False` result must never be promoted by the Case caller.
The Case admission owner reads the current authoritative registration and
rechecks it under the transaction's established lock order.

### Journal, deadlines and initial transition

Use the existing `workflow_bindings`, `commands`, `command_inputs`,
`command_receipts` and `command_handoffs` owners. Generalize the approval-specific
input constraint with an explicit Case branch, preserving all approval checks.
The internal interfaces are:

```python
load_case_intake_settings(raw, deployment_profile, environment_id) -> CaseIntakeSettings
current_case_registration(db, session, now) -> CaseWorkflowRegistration
resolve_case_intake_source(db, session, registration, source_binding_id, now) -> TicketSourceContext
admit_case_start(db, session, registration, source_context, request) -> CommandReceipt
```

Admission performs no network I/O. One transaction persists the ticket, initial
message, generation-one fence and binding, immutable command/input, received
receipt and unique start handoff. The binding snapshots registration revision
and digest, namespace/workflow/build/release identity, policy and deadlines.
Unique keys enforce one binding/start identity per Case generation. No Run,
agent, execution reservation or notification intent is created merely for intake.

Keep these times distinct:

- `generation_deadline` uses the smaller of the deployment and selected policy
  `max_case_seconds`, clipped by an applicable existing Case/tenant hard deadline.
- `start_expires_at` is the earlier of admission time plus the explicit start TTL
  and the generation deadline.
- Human, command and source authority expiry remain independent, persisted and
  rechecked. Neither deadline extends a human lease.

Retry, claim renewal, lost acknowledgment and Continue-As-New extend none of
these deadlines. An unknown start after its original window requires recovery;
it never gets a new start identity. C-14 relays the durable intent; C-16 first
validates the registered open generation and current denial boundary, then applies
the deterministic initial transition. Preserve the existing Case-before-binding
lock order, receipt authorization and current checks after lock waits.

### Ticket initialization authority and Case events

The next bounded foundation carries the original human authority into the
existing immutable Case command input. It does not start an agent or grant
execution. Use the existing private session lookup and current grant resolver;
introduce no second identity-lease store or browser-session reconstruction.

Admission writes a closed, server-produced `initiating_authority` reference:
`session_hash`, `principal_id`, `identity_provider_id`, `provider_revision`,
`recovery_generation` and `original_session_expires_at`. Tenant/project come from
the enclosing immutable command. Include this reference in the canonical input
digest. The hash is a protected lookup reference, never a bearer credential or
caller-supplied grant. Keep it out of public responses, logs and Temporal history;
store no cookie, CSRF token, token value or sensitive-authentication proof.

Factor current project authorization into one internal typed resolver shared by
HTTP intake and trusted Activities. Retain the private `CurrentSession` separately
from the public `SessionView`; do not add hidden dictionary fields or fabricate a
public view for a worker. Distinguish principal, tenant and project authorization
revisions explicitly. Current membership and permission checks remain authoritative;
a matching old epoch alone never grants access.

A trusted Activity authenticates its worker and exact command/binding/build
context independently, then resolves the original session and current project
rights. Preserve tenant-before-session and Case-before-binding lock ordering,
current `chat.use`, active project access, current registration and original
source/audience narrowing. Ticket initialization adds no `task.start` or
`case.read` requirement. Recheck database time after waits and before commit
against original session, command, start and generation deadlines. Logout,
rotation, provider revocation and recovery changes fence pending application;
a later login cannot replace that reference or silently resume it. Expired
original authority yields an `expired` receipt; a current explicit denial yields
`rejected`. Unavailable evidence remains unresolved and grants no transition.
The existing generic HTTP 401 is not this internal classification: compare pinned
expiry with fresh database time and distinguish known revocation from unavailable
or ambiguous evidence through typed internal results.
Historical HTTP replay/read continues to use the current requesting session and
current originating rights; it neither requires a still-live original session
nor renews pending execution eligibility.

`Event` is the Case-committed event stream, distinct from `RunEvent`. Require a
real `case_id`, positive `generation` and `workflow_binding_id`; keep `run_id`
required but nullable as an optional association. Preserve the remaining envelope
and schema version 1. Standalone Run events retain their existing `RunEvent`
contract and real Run identity. This pre-runtime correction is not a promise of
compatibility with deployed event history.

The first eventual `create` application commits its applied receipt, projection
version 1, immutable `case_created` event and applied command cursor together.
The Case remains `received`, with null Run/investigation/authorization/steering and
`delivery_status=not_requested`. Transport acknowledgment does not apply a command.
Relay claims, exact Temporal startup reconciliation, authenticated worker wiring,
projection persistence and runtime qualification remain separate implementation
work; these declarations do not certify any of those paths.

For the first create command, final negative processing and terminal Case
closure are separate transactions. Independently authenticated worker/binding
authority is required for either; a denial classification is not a worker grant.

| Original create decision | Atomic command result | Case state and Event watermark |
| --- | --- | --- |
| Authorized | Applied receipt, processed-command cursor 1, projection 1 and case_created Event together | Received, no Run or investigation; Event 1 |
| Known current denial | Rejected receipt with bounded reason_code and projection_version 0; processed-command cursor 1 | Initial projection 0 unchanged; no Event |
| Original authority or deadline expired | Expired receipt with bounded reason_code and projection_version 0; processed-command cursor 1 | Initial projection 0 unchanged; no Event |
| Missing or ambiguous authority | No final outcome; received receipt and processed-command cursor 0 remain | Initial projection 0 unchanged; no Event |

A negative command decision neither closes admission nor emits case_unresolved.
The durable rejected/expired initial receipt prevents later commands from
initiating investigation in that generation; process their authorized terminal
outcomes without creating work. After draining every accepted command and
accounting for children/tasks, use the existing seal_generation protocol. Under
the admission lock, newer commands cause retry_drain. Only a successful seal
atomically writes the unresolved terminal projection, case_unresolved Event,
required final notification intent/outbox, closed marker and separate seal receipt.
For an otherwise untouched initial Case, this creates projection 1 and Event 1;
otherwise advance from the actual committed predecessors. The original negative
command receipt permanently retains projection_version 0. Seal replay returns
the original seal result, not a rewritten command receipt.

Unavailable evidence creates no fabricated business outcome or Event. Independently
established technical execution-health or recovery_required conditions retain
their own owner and are never cleared by this transition. Reopening requires an
applied original create receipt as well as the existing seal, authority and
recovery checks; rejected/expired initialization requires a new corrected Case.

### Committed Case detail reads

The existing `get_case` operation reads the latest committed generation-one
projection from the M30/M33 application head. Join that head and its exact
tenant/project/Case/generation/binding/version projection in one SQL snapshot.
Absence of application progress or a zero-version head retains the admitted
projection; a missing positive projection, ambiguous head or inconsistent
canonical association refuses. Pending and negative message outcomes do not
advance the business projection. Receipt, transition and Event consistency
remains enforced by the existing deferred storage constraints.

Preserve current `case.read`, content eligibility, original source narrowing and
creator/shared-output-audience access before reading. Recheck source expiry
before publication and session expiry at the transaction boundary. Issue the
existing opaque event cursor for the actual reader, current authorization and
selected projection; stored cursor bytes are historical data. An authorized
snapshot does not authorize a later event read or any mutation.

This reader writes no application state, does not publish conversation entries
or stream Events, and neither authenticates a worker nor grants runtime or
reopen authority. Native reader trials may supply explicitly declared committed
application tuples through fixture-owner SQL. Those prerequisites cannot count
as proof of product-owned application or complete S029/W-02 acceptance.

### Private Case worker authority

The trusted Activity uses one fixed private handler in the existing backend for
commit_initial_create. Reuse the mandatory-mTLS listener's actual TLS peer
provenance; no browser session, identity header, request-created context or
application database login authenticates a worker. Workers receive no application
database credential. Keep asa-case-worker, lifecycle-jobs and asa-service as
distinct closed roles with no inherited operations. This introduces no broker,
generic SQL endpoint or second workflow runtime.

The protected registrar's Case-worker enrollment input has exactly schema_version
1, command_id, registration_id, expected_revision 0, deployment_id, environment_id,
tenant_id, application_project_id, service_role asa-case-worker, audience
asa-case-application, operation commit_initial_create, cluster_binding,
temporal_namespace, worker_deployment_name, worker_build_id,
release_manifest_digest, configuration_digest, recovery_generation and expires_at;
namespace, deployment and replica_set each contain name and uid; pod contains
name, uid, container_name, service_account_name and image. Use the existing bounded
identity/digest/UTC representations. Derive instance_id from the actual Pod UID
and certificate fingerprint/validity from the supplied approved-CA leaf. Keep
one immutable fingerprint binding across all roles, including revoked rows.
Expiry is explicit, no later than leaf expiry or 24 hours after registration.
Rotation enrolls a distinct leaf; enrollment alone grants no command application.

For the catalog-selected continuing Deployment, authenticated current GETs must
join the exact Namespace UID, Deployment UID, ReplicaSet controller owner UID and
Pod controller owner UID. Reject deletion, controller-generation lag,
nonrunning/terminated selected containers, mismatched image declarations,
service-account names or protected scope pins. Verify those template fields on Deployment,
ReplicaSet and Pod. [Owner references](https://kubernetes.io/docs/concepts/overview/working-with-objects/owners-dependents/)
bind names and UIDs within the namespace. Annotations are cross-checks, not authority. Preserve the
existing Kubernetes reader's explicit origin/CA/protected token, no ambient
proxy/redirect/discovery, five-second GET and finite request/byte/time bounds.
Final reads must still match; the SQL operation starts immediately afterward
and cannot outlive ten seconds from that final observation or its earlier
registration/protected deadline. Runtime imageID is separately reported and
does not authenticate a multi-platform release digest.

I-03/operator enrollment uses a key generated inside the selected trusted Pod,
in a bounded private Pod-local mount outside workspace, context and artifacts.
Only the selected container mounts it. A fixed non-shell command returns a CSR;
the externally approved issuer signs it, and the protected operator delivers
only the public certificate/chain. Check CSR proof/key match and current Pod UID
before and after retrieval/delivery; Kubernetes exec is name-addressed, so any
replacement ambiguity aborts enrollment. Do not register until the final joins
succeed. Replacement Pods cannot reuse the key or registration. There is no shared
Deployment certificate Secret, issuer key in the Pod or implicit renewal.
The trusted platform restricts Pod creation, exec, attach, debugging and node
access; this is a workload-custody profile, not proof against a compromised
cluster/node or approved worker. [Kubernetes Pod exec API](https://kubernetes.io/docs/reference/kubernetes-api/core/pod-v1),
[Pod-local volumes](https://kubernetes.io/docs/concepts/storage/volumes/),
[Secret access boundaries](https://kubernetes.io/docs/concepts/security/secrets-good-practices/).

### Fixed worker enrollment profile

The selected worker image declares UID/GID 65532 and the absolute Python executable
`/opt/aep/venv/bin/python`. These are required packaging constants for the future
worker image, not evidence that the currently shipped foundation chart provides
one. Mount only the selected container's `aep-worker-identity` volume at
`/run/aep/worker-identity`: `emptyDir`, `medium: Memory`, `sizeLimit: 1Mi`.
Its private subdirectory is owned by that UID with mode 0700; key and metadata
files are 0600. The independently approved public issuer bundle is mounted read-only
at `/run/aep/worker-trust/issuer.pem`; its canonical digest is bound in local
ceremony metadata. Neither stdin nor a caller-provided path can replace trust.
The downward-API Pod UID is a local cross-check, not a replacement for authenticated
operator observation. Check exact mount ownership across containers, init containers and
any ephemeral containers, not only the selected container's mount declaration.
Reject symlinks, unexpected files and unbounded input/output. Memory-backed
[emptyDir storage](https://kubernetes.io/docs/reference/storage/volume-types/#emptydir)
counts against the writing container's memory limit and disappears with the Pod.

One fixed module, `ai_support.deployment_control.worker_credentials`, supports
only `prepare` and `install`, invoked with the declared executable and `-I -B -m`.
There is no shell, arbitrary command/path, key export, reset or implicit renewal.
Prepare creates a P-256 private key exclusively inside that mount and returns its
signed CSR. Bind durable local intent to the exact Pod UID, registration ID,
canonical enrollment-input digest and expiry. Exact retries reuse original key
material; changed intent fails. Install accepts only the approved public leaf and
chain, verifies the retained CSR/key match and exact intent, then atomically
publishes certificate material. A fixed five-second local deadline bounds command
execution even if the transport is lost. No key or issuer credential crosses exec.

The closed prepare request contains schema_version=1, operation=prepare,
registration_id, pod_uid, enrollment_digest, issuer_trust_digest and expires_at.
Install retains those binding fields, uses operation=install, and adds csr_sha256
and certificate_chain_pem. Paths, algorithms, CA bytes and success flags are not
inputs. Verify the approved chain, existing leaf requirements, CSR signature and
retained key association before installation.

Success echoes schema/operation/registration/Pod/enrollment/expiry and request_digest.
Prepare additionally returns csr_pem, csr_sha256 and spki_sha256; install instead
returns csr_sha256, spki_sha256, certificate_sha256 and certificate_chain_digest.
The enrollment digest hashes canonical JSON of the complete validated WorkerInputs
document. CSR/certificate/SPKI hashes use DER bytes; trust and chain digests hash
canonical ordered arrays of DER certificate fingerprints. Request digests cover
canonical semantic command intent, replacing PEM text with the validated chain
digest for install. Exact replay returns the original CSR and receipt metadata;
expiry fails without renewal, and incomplete custody never creates a replacement
key silently. Publish certificate and receipt as one atomic local result.

Cap requests at 96 KiB, public chains at 64 KiB, CSR at 16 KiB, responses at 32 KiB
and total custody including temporary files at 256 KiB. A small shared contract
module owns fixed constants, closed parsing and canonical digests; the local
command and transport consume that one contract. The local owner has no network,
backend Settings or database dependency.

The ordinary selected worker starts in `credential_pending`: Running with local
liveness healthy, readiness false and no queue polling or Case calls. I-03 prepares
approved issuer/operator trust inputs; I-07 creates this worker Pod, observes its
Running identity, enrolls it and then applies existing queue/build admission.
Waiting for Helm Ready before enrollment would deadlock this sequence. Certificate
files alone grant neither polling nor current C10/application authority. This
uses the existing worker process, not an init-container or sidecar.
[Kubernetes probes](https://kubernetes.io/docs/tasks/configure-pod-container/configure-liveness-readiness-startup-probes/)
keep readiness separate from liveness.

Use a narrow Kubernetes WebSocket exec adapter in the existing backend package,
with the already locked `websockets==16.1.1` declared as a direct dependency.
Connect only to the protected Kubernetes `wss` origin and exact Pod/container;
reuse explicit CA/token inputs and offer only `v5.channel.k8s.io`. Disable ambient
proxies, compression, TTY and reconnect. Reject every redirect before a second
request through the pinned client's redirect hook; setting `proxy=None` alone
does not disable redirects. Suppress credential/frame logging. Bound handshake to
five seconds and total exec to ten seconds, with finite frame and aggregate bytes.
Send v5 stdin stream closure `[255, 0]` after the bounded request; require explicit
successful status on channel 3 and the exact closed response. Socket closure is
not success. The [Kubernetes executor](https://github.com/kubernetes/client-go/blob/master/tools/remotecommand/websocket.go)
and [pinned client](https://raw.githubusercontent.com/python-websockets/websockets/16.1.1/src/websockets/asyncio/client.py)
are the protocol and transport references. No SDK, external kubectl or SPDY
compatibility branch is introduced.

Current authenticated ownership and selected-mount observations bracket both CSR
retrieval and certificate delivery. The existing SQL registrar composes these
operations later; supplied success objects do not authenticate enrollment.
Transport loss, timeout or cancellation leaves an unknown outcome: never register
or claim remote quiescence from a closed socket. Reconcile exact local material and
current Pod identity through the same bounded operations before any retry.

Verify key preservation, changed-intent and mismatched-certificate refusal,
restricted mount profile, exact UID/container, expiry, missing v5/status,
redirect/proxy denial, bounded streams, nonzero command exit and interrupted
or replacement-Pod delivery. Unit and controlled WSS evidence remain distinct
from actual Kubernetes Pod custody, approved issuer, registrar, queue and Case
qualification. The first implementation owns the two narrow command/transport
modules and tests; worker chart mounting and registrar composition follow through
their existing owners.

The protected migration/operator identity owns first enrollment and the initial
deployment SQL-owner CAS. Protected inputs pin the independently trusted issuer,
API origin/CA, cluster and Namespace identities, deployment/environment and
current recovery generation; the actual installer Lease/lifecycle Job observation
must match the intended operation. Expected revision zero means exact absence,
never a wildcard or authorization inferred from a missing row. A restored
database must first satisfy independent denial recovery and prior-writer
fencing/quiescence. Registered lifecycle callers cannot self-create this owner.
The installer Lease bounds lifecycle publication; ordinary Case work later uses
the current published C10 head and worker identity, not continuing installer life.

The closed commit request contains only schema_version 1, command_id,
workflow_binding_id, transition_sequence 1 and decision_digest. The canonical
decision is schema_version 1, operation commit_initial_create, the stored tenant,
project, Case, generation, binding, command ID/input digest and transition sequence.
The server recomputes its digest. The desired action is initial creation; current
authority determines applied/rejected/expired. Do not accept caller outcomes,
reason codes, projection/Event bytes, session hashes, grants or SQL.

Authenticate the actual peer and resolve current enrollment before external
observation. In the committing transaction, follow the canonical composed-admission
[lock order](workflows-and-effects.md#current-authority-and-sql-ownership):
tenant/current principal/project and registered authority before command,
publication, deployment and workload registration; Case fence before binding
and final application originals. Include implicit trigger locks, abort and
restart if discovery needs an earlier guard, and recheck registration, scope, immutable input,
worker/build, current C10 head and recovery. The server owns the existing
original-human/source resolver and final deadline checks. Recheck database time
after waits and immediately before commit, including session, command, start,
generation and enrollment bounds. Missing or expired worker/current C10
authority permits no write, including rejected/expired business receipts.
Only a currently authorized worker may finalize the original human's explicit
denial or expiry. Ambiguous evidence preserves received and zero watermarks.

The fixed server transaction commits the published first-create tuple and returns
the sanitized saved receipt. Exact retry first requires current workload/binding
authority but does not re-decide an already-final original-human outcome. A
different semantic digest conflicts. SQL invalidation/revocation is the serialized
cutoff; Kubernetes observation and SQL are not atomic. Stop new dispatch on
observed loss, and retain explicit reconciliation and old-writer quiescence.
The handler cannot publish configuration, reopen or seal a generation, admit a
Run, execute a task or operate on another command kind.

### Initial Case original reader

The existing initial-create application journal is the sole original. Genuine
first application atomically finalizes the create receipt and transition 1,
advances processed-command and transition cursors to 1, and appends projection 1
and `case_created` Event 1. The immutable admitted Case remains projection 0.
Applied state remains received, with null Run, investigation, authorization and
steering and delivery_status `not_requested`. Rejected/expired initialization
records transition and processed-command cursor 1 with zero projection/Event
watermarks. Unavailable current worker/C10 authority permits no write, including
negative receipts. Final authenticated exact replay never re-decides the original
human outcome or renews that session.

Implement private `read_initial_create_original` over one SQL snapshot. Resolve
the exact tenant/project/Case intake, original sequence-1 create command,
canonical input, final applied receipt, transition 1, projection 1 and
`case_created` Event 1. Join the original workflow binding and application head
by full scope and immutable association. Verify canonical bytes/digests and the
server-recomputed decision digest. Require generation 1, null Run, applied
receipt and original projection/Event versions 1. Later head watermarks may
exceed 1: never substitute the latest projection or reject a retained original
solely because subsequent messages advanced it.

Return a private immutable value with complete scope, binding/command identity,
input and transition-decision digests, and retained canonical receipt, transition,
projection and Event bytes/digests. Missing, inconsistent, foreign or ambiguous
members refuse. This value proves history, never current permission, and is not
a public API response. It creates no operation, reservation, effect or writer.
Original browser-session expiry does not alter this historical reader's result.
Current service authorization remains separate and precedes C13 replay; never
call the pending original-session resolver or construct synthetic session state.

Source preparation owns only `cases/initial_original.py` and focused unit/native
tests. Verify associations, canonical digests, applied-only selection, later
watermarks and concurrent snapshot behavior. Native fixture tuples prove reader
behavior only. Genuine writer identity/route/configuration, actual current C10,
worker execution and exact service-policy mapping remain separate prerequisites.
Concrete SQL owners must authenticate their actual identity; an arbitrary
caller-selected role is not an adapter. Future composed writer qualification
requires both-arrival-order publication/revocation/cancellation races and current
denial/time checks after waits, with 2/5/10/5-second timeouts and no network under
SQL locks.

### Original Case-worker registration

This selected design composes the existing protected worker credential ceremony
with the shared deployment-control identity registry. It does not implement a
Case handler, Temporal poller, C10 publisher, issuer or new authentication role
inheritance. Implementation and native qualification remain separate work.

#### Fixed identity and storage

Keep the exact role `asa-case-worker`, audience `asa-case-application` and operation
`commit_initial_create`. Use the complete existing closed WorkerInputs document;
derive instance identity from its authenticated Pod UID. Approved leaf validity
and fingerprint come from the actual certificate. Keep the shared registry's
global fingerprint uniqueness, including revoked rows, immutable identity,
revision-one registration, revision-two revocation and 24-hour maximum lifetime.
Neither `RegisteredLifecycle.run` nor the generic lifecycle input parser accepts
new worker operations.

The later root-allocated forward migration requires the exact current application
predecessor, preserves all archived migration bytes and extends only the current
registry role constraint. No migration number is assigned by this preparation.
Create one owner-controlled `aep.case_worker_bindings` table:

- `registration_id` is its primary key and references the shared registration.
- `tenant_id` and `application_project_id` reference the exact scoped project.
- `enrollment_record`, `enrollment_bytes` and `enrollment_sha256` retain the complete
  WorkerInputs object and canonical bytes, bounded to 1–8,192 bytes.
- `evidence_record`, `evidence_bytes` and `evidence_sha256` retain the closed
  registration evidence object and canonical bytes, bounded to 1–32,768 bytes.

SQL checks digest equality, JSON/byte equivalence, closed keys and types, fixed
constants and scope. The writer and reader also require strict canonical parsing.
Deferred constraints on both tables require exactly one binding for each worker
registration and none for other roles, with matching deployment, environment,
registration, Pod instance and expiry. Binding update, delete and truncate refuse;
revocation changes only the shared registration. PUBLIC receives no privileges;
the checked application runtime role has SELECT only. This is private service
identity, not tenant-content RLS. Verify exact columns, constraints, indexes,
functions, trigger behavior, ownership and privileges; preserve existing registry
and receipt invariants. Do not add a second fingerprint namespace or mutable head.

Use the existing global command lock and `lifecycle_operator_receipts` table.
At serial integration, current installation inventory, artifact projection,
checksum bounds and schema admission advance together through their owners. Historical fixtures
remain explicitly historical and cannot satisfy current admission. There is no
automatic upgrade or replacement of existing original authority.

#### Retained evidence

The evidence object has exactly these top-level fields:
`schema_version`, `enrollment_sha256`, `issuer_trust_digest`, `csr_sha256`,
`spki_sha256`, `certificate_sha256`, `certificate_chain_digest`, `install_response`,
`worker_before`, `worker_after`, `installer_observation`, `installer_inputs_sha256`
and `recovery_generation`.

The registrar derives and validates these values. `install_response` uses the
existing closed response. Worker observations retain every field of the existing
KubernetesWorkerObservation except `elapsed_seconds`; installer evidence retains
every KubernetesOwnershipObservation field except `elapsed_seconds` and
`lease_remaining_seconds`. Preserve names, UIDs, opaque resource versions, exact
scope/build/configuration/recovery/image fields, generations and UTC timestamps.
Timestamps describe past observations; retained evidence never renews authority.
Store no key, token, PEM, connection string, raw API object or raw log in SQL or
receipts. Approved certificate and trust inputs remain protected runtime files.

#### Protected operator

The new fixed worker registry module has two protected local actions. `prepare`
uses the existing `prepare_worker_csr` with protected WorkerInputs, Kubernetes
runtime and issuer trust; it writes one exclusive protected public CSR output
and bounded nonsecret metadata, without SQL. `register` consumes those inputs,
an approved public certificate chain and protected installer/recovery inputs.
Existing shared revocation remains unchanged. Never accept a supplied observation,
grant, success object, outcome or caller-selected SQL.

The request digest hashes canonical JSON containing schema version 1, action
`register-case-worker`, the complete enrollment document, issuer trust digest,
certificate fingerprint, chain digest, installer-input digest and recovery
generation. Fresh observation times and resource versions are not part of retry
identity. The exact prior command/digest returns its historical receipt even
after revocation or expiry, without implying current validity. A changed intent
with the same command ID refuses.

Validate the checked application binding and migration identity, protected
recovery/installer/worker scope, trust and release pins. Preserve the existing
`sha256:` annotation representation at its owner. A first bounded transaction
takes the global command lock then the deployment guard and checks prior receipt;
close it before external observation or exec. With no receipt, recover the
original CSR through the existing bounded ceremony, validate proof and key/leaf
association, install the approved chain, and obtain actual final worker and
installer observations. Unknown delivery never registers or authorizes a new
identity; reconcile original material through the existing owner.

The final SQL deadline is the earliest protected expiry, registration expiry,
installer Lease deadline and ten seconds from **each** final observation. An
earlier worker observation cannot be renewed by a later installer observation.
Under checked owner, global command lock and deployment guard, resolve a racing
receipt, verify certificate, scope, recovery, current database time and all
deadlines, then atomically insert registration, binding and receipt. Recheck time
after waits and immediately before commit. No network or caller callback runs
inside SQL. A lost SQL reply requires exact command/digest reconciliation.
Protected recovery input is a pin; it cannot replace denial recovery or old-writer
fencing.

The receipt contains exactly `command_id`, `request_sha256`, `registration_id`,
`action`, `deployment_id`, `environment_id`, `expected_revision`, `revision`,
`migration_role`, `recorded_at`, `enrollment_sha256`, `certificate_sha256` and
`evidence_sha256`. Fix action to `register-case-worker`, expected revision to zero
and resulting revision to one; retain the existing 4,096-byte ceiling. It contains
no current, active or qualified flag.

#### Current enrollment reader

`read_current_worker(connection, scope, *, binding, deployment_id, environment_id)`
is a transaction-local server reader. It uses the mandatory-mTLS adapter's actual
peer provenance, checked runtime database identity and shared deployment guard.
It performs no network, write, callback or transaction management. Resolve the
shared registration by actual certificate fingerprint and validity, then require
the exact worker role, revision one, no revocation, unexpired database time and
exact scope. Strictly validate immutable canonical binding bytes, hashes and all
shared associations.

Return a detached immutable CurrentWorker containing registration ID/revision,
fingerprint/certificate validity, registration expiry, exact WorkerInputs
bytes/digest and fixed role/audience/operation. This proves current enrollment
inside the caller's transaction only. It does not prove the current Pod, C10,
original human/source authority or a Case operation. The later Case writer must
reread after external observations inside its committing transaction and recheck
all deadlines before commit.

#### Verification and delivery boundary

Prove the populated exact-predecessor forward migration and replay, preserved fingerprints/ACLs/archived
bytes, cross-role and revoked-fingerprint refusal, atomic registration/binding/
receipt rollback, exact replay and changed-intent/cross-scope command races.
Exercise deferred consistency, immutable bindings and exact schema drift refusal
with real PostgreSQL. Test revocation/current-read serialization, expiry, wrong
peer/role/scope/binding, replacement Pod or mount, changed key/CSR/chain, unknown
exec delivery, stale observations and lock-wait expiry without registration.

Pure controls and controlled TLS/WSS/SQL composition do not qualify approved
issuer operation, real Kubernetes custody, polling, C10 or Case application.
Keep those native trials separate, with declared setup, product-owned transitions,
independent postconditions and exact cleanup. Do not replace the credential,
ownership, shared registry, transport or Case-storage owner to simplify a test.

PostgreSQL's [constraint triggers](https://www.postgresql.org/docs/18/sql-createtrigger.html)
provide deferred row checks; its [constraint rules](https://www.postgresql.org/docs/18/ddl-constraints.html)
define the shared unique and foreign-key associations. Actual catalog and
transaction proof remains required for this selected design.

#### First records and schema preparation

Prepare inert `deployment_control/worker_registration_records.py` and
`worker_registration_schema.py`, their focused unit tests, and the narrow
enrollment serialization extraction in `worker_credential_contract.py`.
Expose `encode_enrollment(expected: WorkerInputs) -> bytes` from the existing
complete normalization; `enrollment_digest` hashes those exact bytes. Preserve
all existing digest values, UTC normalization, complete Pod fields and strict
`parse_worker_inputs` validation. Do not introduce a second normalization.

The records module owns strict canonical enrollment, registration evidence and
receipt parsing/encoding. Return immutable detached records with private repr;
validated records are inert data, never current authority. Retain every declared
observation field, canonical UTC times and opaque resource versions; reject
unknown/missing keys, booleans as integers, aliases, duplicate JSON keys,
noncanonical bytes, oversized values and inconsistent enrollment/digest/scope
associations. Registration evidence is bounded by the stated 32-KiB ceiling;
enrollment is at most 8 KiB and operator receipts at most 4 KiB. Preserve the
existing field bounds and typed observation contracts. Keep exception messages
static and content-free. Do not store keys, PEM or raw API responses.

Structural enrollment/evidence/receipt parsers operate from their retained
canonical records and validate every locally available shape, hash and scope
association. They do not require or reconstruct original installer-input bytes.
A separate explicit registrar-only association validator receives the actual
protected original inputs, verifies their exact digest and every retained-field
correspondence, and preserves full original-input validation. The later current
reader consumes immutable owner-written records and their joins; structural
parsing supplies neither original-input authentication nor current authority.
Tests distinguish structural parsing, malformed retained records and mismatched
actual original inputs. The SQL record's digest is not a recoverable input copy.

The schema module exports the exact table/constraint/function/trigger/index/ACL
definitions needed for the binding and both deferred consistency sides. It
contains no connection-opening or DDL executor and allocates no migration number.
SQL invariants preserve canonical-byte/digest associations, exact scope and role
links, immutable bindings and the shared global fingerprint namespace. Schema
definitions cannot create an active registry without the later registered forward
migration. PostgreSQL semantics require native migration/catalog/transaction proof
after that integration; offline SQL controls cannot provide it.

The registrar remains the sole producer of original evidence and current worker
reads. The first records contribution added no successful prepare/register command,
private handler, polling, Case application, qualification, issuer or deployment.
Root owns numbered migration, shared installation catalog, current inventory and
ordinary-installed/native acceptance serially.

#### Protected registrar source delivery

`deployment_control.worker_registration` now exposes `prepare`, `register` and
the exact `read_current_worker(connection, scope, *, binding, deployment_id,
environment_id)` reader. Protected local command inputs use existing parsers.
The operator accepts file references, never caller-produced observation or
success objects. Worker and installer runtime references must select the same
HTTPS API origin and CA bytes; their namespaces and tokens may differ.

The source module's fixed actions are:

```sh
python -m ai_support.deployment_control.worker_registration prepare \
  --worker-inputs /run/aep/worker-inputs.json \
  --worker-runtime /run/aep/worker-kubernetes.json \
  --issuer-trust /run/aep/approved-issuer.pem \
  --csr-output /run/aep/private/public.csr

python -m ai_support.deployment_control.worker_registration register \
  --worker-inputs /run/aep/worker-inputs.json \
  --worker-runtime /run/aep/worker-kubernetes.json \
  --issuer-trust /run/aep/approved-issuer.pem \
  --binding /run/aep/application-binding.json \
  --database /run/aep/application-migration-connection \
  --installer-inputs /run/aep/installer-inputs.json \
  --installer-runtime /run/aep/installer-kubernetes.json \
  --certificate-chain /run/aep/approved-worker-chain.pem \
  --recovery-generation /run/aep/recovery-generation.json
```

Each Kubernetes runtime file has exactly `api_origin`, `namespace`, `ca_file`
and `token_file`, using the existing runtime validator. Input files are protected
regular files owned by the operator; CSR output is exclusive, mode 0600, in an
owned private directory. Preparation emits bounded public metadata without the
CSR body and performs no SQL. Registration emits the historical receipt only.
An unknown exec or SQL outcome requires reconciliation of the same original
intent. It never authorizes replacement material.

The reader requires an already active READ COMMITTED transaction and checked
runtime identity. It retains the shared deployment guard until the caller ends
that transaction; it does not open or commit one. This prevents an older snapshot
from surviving a completed revocation. The returned immutable `CurrentWorker`
contains detached original bytes and fixed identity metadata, with no renewed
observation deadline or Case authorization.

`worker_registration_migration.migrate_case_worker_registration` is an unnumbered
body, with a read-only exact catalog verifier. Its caller must supply the checked
owner, transaction, `pg_catalog` search path and runtime role. PostgreSQL 18 catalog
fingerprints cover the existing registry/receipt invariants and reviewed binding
DDL, including CHECK and NOT NULL enforcement, keys, indexes, trigger/function
bodies and ACLs. The body changes only the registry role constraint and new
binding objects; replay verifies rather than repairs drift. It writes no ledger,
inventory or installation-catalog entry. The ordinary M65 wrapper owns exact
predecessor admission: only complete M1–M64 or M1–M65 ledgers are accepted, and
an unnumbered preparation is never adopted. Forward execution creates empty
bindings, verifies the fixed catalog and appends exactly version 65 in the caller's
transaction. Installation postconditions 15 include these fixed Case predicates.

The current application dispatcher reads the actual contiguous inventory prefix,
executes only missing units, and rereads the exact next prefix after every unit.
Completion and replay verify the fixed current migration-owned catalog, including
Case, defaults and duty policies, under the actual bound owner/session/schema.
Full installation verification separately retains checksum, origin, ledger and
seal custody checks. Historical M1–M64 source closures and metadata are unchanged.

Controlled tests execute unchanged historical M1–M64 as explicit fixture setup,
populate existing active/revoked identities, then use the ordinary migration
workflow to advance to M65. Late failure rolls back the DDL and ledger; successful
upgrade preserves originals and replay needs no historical DDL. Their owned HTTPS/WSS responder runs
the actual credential filesystem command, mapping the fixed Pod mount and UID/GID
to an isolated local directory and test identity. A fixture issuer signs its real
public CSR. Registrar output, independent SQL postconditions and actual mTLS reads
are checked separately; faults retain their original evidence. This proves source
composition under those declared fixtures. Approved issuer operation, real
Kubernetes custody, polling, C10 and Case application remain unqualified.

### Case Jira preparation authority

The selected [first Case Jira effect profile](workflows-and-effects.md#first-case-jira-effect-profile)
owns the exact private producer request/response, errors, immutable operation,
service SQL binding and finite workload purposes. The original commit-only
registration remains unchanged. A distinct prepare_case_jira_create enrollment
may call only the mandatory-mTLS Case-application producer; a separate
case_jira_create enrollment may call the effect-control ensure/dispatch and
owner-scoped receipt operations. Neither grants SQL credentials, arbitrary
observation upload, a replacement original application or provider authority.

Each purpose retains a separate leaf and fixed Pod-local custody directory with
complete original scope/build/release/configuration/recovery correspondence.
Actual current peer and protected-owner checks precede historical retries.
The API and credential/schema extensions are selected future work; source
registrar acceptance above qualifies only the original commit_initial_create
profile. Keep their later source/installed/runtime evidence separate.

### Initial pending Case-worker deployment target

Implement the continuing worker prerequisite as one normal process in
`image:aep-backend` and one Deployment per active build in the central `aep`
release. The combined product chart owns placement; C-21 one-shot agent
coordination and retained installation custody remain separate.
This increment stays pending: successful enrollment alone never starts polling,
changes readiness or calls the Case application API.

The fixed process is `/opt/aep/venv/bin/python -I -B -m ai_support.case_worker run`.
Use the existing locked Uvicorn server for a tiny loopback-only ASGI application
on `127.0.0.1:8791`, with no application Settings, pools, provider, Temporal or
Case clients. `GET /livez` returns 200; `GET /readyz` returns 503 with the fixed
`credential_pending` reason. Fixed `live` and `ready` module actions probe only
those exact loopback paths with one-second timeouts and bounded response bodies.
They accept no URL, port or command override. Use a five-second server shutdown
grace and ten-second Pod termination grace. Certificate presence cannot change
the readiness result. Polling, I-09 admission and current C10 application are
subsequent explicit implementation obligations, not simulated success paths.

The chart emits each Deployment using an explicitly supplied dedicated ServiceAccount, with no RBAC,
service-account token, Service, ingress, init-container or sidecar. Use one
`case-worker` container, UID/GID 65532, read-only root filesystem, no privilege
escalation, all capabilities dropped and RuntimeDefault seccomp. Omit fsGroup:
Kubernetes fsGroup directory ownership can add setgid, which a new private child
inherits and the existing exact 0700 custody check rejects. The memory-backed
emptyDir root is writable; the process creates its own 0700 private child and
0600 files. Keep the fixed 1 MiB identity volume mounted only by this container,
plus the downward Pod UID. An admission-mutated or otherwise incompatible Pod
must fail enrollment; never relax custody checks or repair ownership in an
init-container. The existing approved public-issuer ConfigMap supplies only
`issuer.pem`, mode 0444, read-only at the fixed trust path with literal
`subPath: issuer.pem`; replacement, not in-place trust refresh, updates this
profile. Exact Linux/Kubernetes ownership, link count and mode remain runtime
qualification obligations.

Use the closed `pending_worker_runtime` handoff with the shared
`compile_product_values` producer. Supply explicit environment and resource-profile
IDs, dedicated service-account name, public-issuer ConfigMap and image-pull
references. The release/step/build contract binds deployment, owner, cluster,
control namespace, immutable image and original manifest/configuration. Environment
identity remains unqualified rendering intent until authenticated enrollment
verifies scope. No separate worker chart adapter or release exists.

Select exactly one existing ResourceWorkloadProfile with `workload_class=control`.
Reuse the C-21 adapter's selected-profile check pattern: consumed quantities are
strict positive safe integers, requests do not exceed limits, memory request equals
limit and the fixed identity tmpfs fits that memory allocation. Complete resource
policy arithmetic, measured admission and reserve qualification retain their
existing owner; do not copy that validator or add an application-package dependency
to the deployment compiler. Require matching configuration/manifest digests and
the plan artifact's actual ID to match the unique first-party OCI artifact whose
catalog_id is `image:aep-backend`, digest_kind is `oci_manifest`, and platform is
exactly Linux/amd64. Render only its immutable digest-addressed image reference.
Derive each Deployment name from its release and build placement identity. Emit canonical values and bound
input digests with `qualified_for_runtime=false`. No sizing defaults, namespace
creation, live discovery, public-trust issuance or runtime authority are supplied.
Keep the combined chart inventory explicit in the deployment wheel; preserve
predecessor evidence without reviving its retired adapters.

The selected initial Linux/amd64 Python base is
`docker.io/library/python:3.12.16-slim-trixie@sha256:4a68d3169325c47e1bafbb86425220f03fbdff6f079a419e8d39407183288217`.
Build and install the ordinary application wheel through the existing package
owner; keep `_aep_build.py` and its sole root-lock embedding unchanged. Materialize
application dependencies from that exact lock, with no default development groups
or optional agent-runtime SDK, and install the wheel without dependency resolution.
Use a closed image build context and isolated build caches. Registry metadata
identity is verified; image execution, dependency-wheel availability and image
security qualification remain unverified. Never substitute source/editable imports
or a second resolver when a locked build input is unavailable.

Verify direct ASGI/CLI behavior, finite process shutdown, liveness and persistent
not-ready behavior even with certificate files and actual Helm rendering. Use the
existing enrollment observer specifically to check rendered mount and identity
properties; independently assert rendered resource quantities, read-only root,
capability dropping, seccomp, probes and shutdown settings. Add
negative controls for mutable images, default service accounts, injected mounts,
wrong identity, malformed inputs and resource mismatch. Local rendering and a
pending process do not qualify Kubernetes enrollment, issuer/registrar composition,
queue/build routing, I-09 or Case application.

The source-backed references are the
[pinned Kubernetes volume ownership](https://github.com/kubernetes/kubernetes/blob/v1.35.0/pkg/volume/volume_linux.go),
[emptyDir implementation](https://github.com/kubernetes/kubernetes/blob/v1.35.0/pkg/volume/emptydir/empty_dir.go),
[Linux mkdir semantics](https://man7.org/linux/man-pages/man2/mkdir.2.html),
[pinned Python image recipe](https://raw.githubusercontent.com/docker-library/python/3d7e95597e56a415d9e4abc0f15877e005d2cb2e/3.12/slim-trixie/Dockerfile)
and [locked Uvicorn server](https://raw.githubusercontent.com/Kludex/uvicorn/0.54.0/uvicorn/server.py).

### Worker qualification before Case application

The C10 publication prerequisite is exact worker qualification: CaseWorkflow,
support-control, logical Temporal namespace, Worker Deployment name/build and
candidate registration digest. It does not require a successful ordinary Case
initialization before publication. Use the existing I-09 staged-verification
context to establish those prerequisites, then qualify successful Case application
separately after real activation/C10 publication. Do not create qualification-only
Case commands, hidden rows/filters, alternate heads, new grant stores or a second
Case admission path to solve an inferred bootstrap cycle.

The existing lifecycle verification owner actually issues and retains the closed
ConfigurationVerificationGrant under its current authenticated lifecycle identity,
authoritative deployment SQL owner and approved staged desired revision. Resolve
the exact signed release/configuration/review closure and approved fixture manifest
through their existing owners; enrollment, caller success flags, Settings and
historical C10 retention cannot issue a grant. Initial SQL ownership requires the
protected operator's authenticated absence CAS and trusted recovery input. Read
provider/signature/Kubernetes evidence outside SQL; recheck current desired,
owner, registration, recovery and deadlines in the bounded issuing transaction.
The existing input is the grant's exact verification_id, deployment/environment,
release/configuration digests, desired generation, deployment_lock_id,
recovery_generation, fixture_manifest_id, tenant/target allowlists, budget and
expires_at, with authority_scope=staged_verification and ordinary_intake=false.
These stored records must be resolved and authenticated by the owner, never
accepted as a caller-created grant object. No new companion schema is needed.

For this bounded worker trial, the approved fixture manifest narrows those inputs
to the exact candidate CaseWorkflowRegistration digest, namespace, support-control
queue, Worker Deployment/build, worker enrollment revisions, expected continuing
Pod/template identities, observer identity, allowed observations and owned fixture
resources. Independently verify those manifest bytes; a filename or fixture row
is not approval. Separate issuer, worker and independent observer registrations.
Only the admitted verification workload consumes this context. It confers no
ordinary Case command/application, configuration publication or unrelated
model/tool/effect authority. Missing live grant, current owner or qualification
inputs keeps the trial unavailable.

The trial deadline is the earliest of its explicit grant expiry, configured
finite trial budget, applicable current operation-owner deadline and registration
expiries; the worker registration retains the 24-hour maximum. Every protected
operation rechecks current authority, and no retry renews these bounds. Expiry,
cancel, lock loss, recovery, supersession or activation stops new trial operations.
No caller identifier, header or boolean can select this context for ordinary
Case intake or commit. Do not weaken the existing admission requirement for a
current C10 head, even for a real enrolled worker.

Independent evidence must bind the actual TLS-authenticated worker identity to
its observed Deployment/ReplicaSet/Pod and authenticated installed build. Include
actual support-control workflow and Activity pollers, installed-artifact/entrypoint
evidence that this exact build registers CaseWorkflow, and authenticated Temporal
observer reads of the exact namespace and Worker Deployment Version/routing
configuration. A configured build field or process success message is insufficient.
Use the existing observer RPC allowlist; do not invent a general probe API,
standalone Activity permission or direct unregistered CaseWorkflow start.
Configured routing and observed polling are not executed PINNED Case delivery or
successful application. Any required observation unavailable in the selected
Temporal release remains a qualification gap, never a fabricated positive fact.

Where the fixed private Case handler is implemented, bounded negative requests
can prove that the actual peer's enrollment or I-09 grant cannot replace a missing
ordinary C10 head or authorize a foreign role/scope/build/command. They must leave
receipts, projections, Events and cursors unchanged; they do not prove a positive
transition. Fixture setup must not fabricate an ordinary head or final receipt
for this publication criterion.

Cleanup remains with the existing I-09 lifecycle/Temporal recovery owners. It may
stop/reconcile only declared trial-owned clients, worker instances and admitted
fixture operations, preserving reused serving resources and historical evidence.
After expiry, retain only the existing exact-resource cleanup authority; it cannot
start work or publish a head. Positive observed quiescence is required for owned
processes, pollers, workflow attempts or effects actually created by the declared
trial. Unknown ownership/completion remains reconciliation_required; a timeout,
expired lease, empty poll or cleanup request acknowledgment is insufficient.
Keep custody and monitoring until quiescence is established. No Case seal or
business-receipt rewrite is a cleanup step.

The independent artifact and ConfigurationVerificationEvidence retain exact
candidate/registration/fixture/grant identity, target tenant/project coverage,
actual observations, trial timestamps and succeeded/quiescent result. Observation
of an unrelated test tenant or build cannot qualify the registration's target
scope. Clearly separate fixture predecessor setup from product operations and
independent observations. I-10 authenticates this evidence and rechecks current
desired/review/lock/recovery before recording actual activation; C10 separately
publishes its observation/current head atomically. Issuer, worker and observer
cannot self-publish either outcome. Historical success grants no current authority.

On first install the ordinary head stays absent until that publication; on upgrade
the old ordinary head stays current until the replacement's existing fencing
protocol completes. Subsequent Case application acceptance uses a real current
head, actual authenticated intake and original-human/source authority through the
ordinary product path. It proves applied/rejected/expired/unavailable outcomes,
exact retry/conflict and actual PINNED Case delivery separately. Do not label
pre-publication worker evidence as full Case runtime or production qualification.

### Source and audience bindings

The application core owns a closed `CaseSourceBinding` record with
`schema_version=1`, `source_binding_id`, `tenant_id`, `application_project_id`,
`revision`, `source_profile_id`, `source_profile_digest`, `source_reference`
(`ExternalEvidenceReference`), `output_audience_id`, `authorization_epoch`,
`recovery_generation` and nullable UTC `revoked_at`. Use existing field bounds;
the exact source reference grants neither future revisions nor descendants.

The identity/source resolver owner supplies current entitlement and audience
projections. Resolve the exact approved SourceProfile and its existing connection,
resolver, capability digest, allowed corpora and ACL-age limit. Verify the selected
policy allows that profile, the requester currently has source rights, and the
output audience independently has the necessary rights. Match tenant/project,
revocation and recovery generations; bound freshness by both the SourceProfile's
`max_acl_age_seconds` and the PolicyProfile's `max_entitlement_age_seconds`.

Return immutable scope/source/audience pins, projection revisions, authority and
recovery generations and an effective freshness deadline, or a typed denial or
unavailable result. Accept no caller-provided principal, audience override,
`authorized=True` flag or reusable authorization token. An acquisition credential
or successful connector read is not a user entitlement.

Without a source binding, resolve the registration's explicit application audience.
With a source binding, perform the complete source and audience checks. Both
paths belong to the first vertical; do not substitute a source-free-only product.
External refresh occurs outside the admission transaction, followed by fresh
locked local checks. Existing EvidenceAuthorization decisions remain non-reusable
where the cross-domain path requires them.

## Implementation and acceptance

Implement through the existing API, Case domain, agent registry, internal identity
registration, command/outbox, Run admission and runtime-controller owners. Preserve
the selected stack. Extend closed command dispatch and registrar variants rather
than duplicating admission logic or relaxing lifecycle-job checks.

| Order | Vertical slice and required proof |
| --- | --- |
| 1 | ASA ticket API and WebUI: actual persistence/reload/replay, scope/source isolation, no agent fields or execution effects, and successful intake while AEP execution is unavailable |
| 2 | AEP API caller boundary: browser and real mTLS service admission, explicit origin checks, narrow service registration, current same-socket revocation and denied definition authoring |
| 3 | ASA-to-AEP handoff: concurrent requests, lost replies, cancel-before-bind, stale generations, lease/source revocation and exact one-Run/one-reservation outcomes |
| 4 | Qualified execution and ASA resolution: on-demand runtime, bounded teams and budgets, independent evidence, cleanup, authorized results and complete WebUI journeys |

Preserve linked-Run controls and all existing safety negatives. Add no-Run Cases,
Case-owned null-Run commands/receipts, ownerless-shape rejection, forbidden ASA
agent/team fields, forged service origin and cross-project denial fixtures.
Pure/static checks cannot establish database concurrency, actual TLS authorization,
runtime provisioning or ticket resolution. Keep those delivery gates open until
their exact implementation and independent evidence pass.

## Current ticket authority

Use an existing **project-owned access group** as the initial application audience:
`output_audience_id`/`intake_audience_id` is its exact `group_id`; require the same
tenant and project. Tenant groups, cross-project groups, names, external group
claims and an implicit project-wide audience do not satisfy this profile. This
is the selected initial meaning for the currently opaque audience identifier.

Materialize complete current membership outside the Case HTTP transaction. The
existing member-page limit is 100, but the existing membership owner has **no
total group-size cap**. Use an explicit initial projection bound of 1–100
recipients: refuse empty/oversized audiences, never truncate, and do not impose
that limit on ordinary group administration. Requester source entitlement and all recipients'
entitlements
remain separate; group membership never grants source access.

### Record representation and owner

All following records are private application-db records. Use the Case contract's
bounded identity strings, exact safe integers, lowercase SHA-256 and UTC timestamps.
Reject unknown fields and noncanonical or duplicate members. Digests are SHA-256
of `canonical_json(record)` without an embedded digest field. Store canonical
bytes plus their digest; detached Python projections are not authority tokens.
Reuse existing `Artifact` metadata for retained evidence identity; an artifact
descriptor alone is not evidence of successful verification.
Every verification/source Artifact must have the exact record tenant/project
and the artifact ID named by its retained evidence owner; compare object version,
SHA-256 and byte count to that owner's immutable stored artifact. C10 also checks
the retained review-evidence ID and exact repository/environment/configuration
joins from the activation's desired revision. No foreign artifact or same-ID
different-content descriptor is accepted as provenance.

The Case HTTP role can SELECT these authority records, not publish, replace or
revoke them. Existing owner/migration access is not exposed through a public API.
Publisher implementations remain separate named prerequisites. An immutable
record's existence is meaningful only through that writer boundary and its
current head; an HTTP body, parsed Settings or arbitrary dataclass cannot install
one. Preserve tenant/project-qualified keys and forced RLS on tenant records.

### C10 registration observation and current head

`CaseRegistrationObservation` is an immutable closed record:

| Field | Exact content |
| --- | --- |
| `schema_version` | `1` |
| `observation_id` | C10-owned identity |
| `registration` | Exact 19-field `CaseWorkflowRegistration` |
| `registration_digest` | Canonical digest of that registration |
| `activation` | Existing `ConfigurationActivation` record |
| `registry_bundle`, `registry_sha256`, `registry_artifact_id` | Exact canonical RegistryBundle snapshot (existing 1 MiB bound), full-byte hash and actual release artifact ID from C10's authenticated assembly/reference owner |
| `verification` | Existing `ConfigurationVerificationEvidence` record |
| `verification_artifact` | Existing immutable `Artifact` descriptor for `verification.independent_evidence_artifact_id` |
| `registered_at` | C10 commit observation time, no later than admission time |

Key the observation by `(tenant_id, application_project_id, observation_id)`
derived from `registration`; make `(scope, registration_id, revision)` unique.
The activation's desired revision retains the approved review-evidence identity,
repository/environment/generation and exact configuration digest. C10 retains
that review and the original verification/grant evidence under their existing
owners; neither the Case reader nor this record creates a replacement approval.

C10 publishes only after real current configuration/release/recovery checks and
independent worker qualification. Verification must be succeeded and quiescent,
cover this tenant/project, and match activation/registration deployment,
environment, desired generation, lock, recovery, configuration and release pins.
The retained qualification artifact must explicitly bind registration digest,
`CaseWorkflow`, `support-control`, logical Temporal namespace, worker deployment
name and build ID. Generic configuration success without this exact worker
coverage is insufficient. C10 verifies artifact bytes, provenance and coverage
before publication; this subsection does not implement that verifier.

`CaseRegistrationHead` is one current closed row per
`(deployment_id, environment_id, tenant_id, application_project_id)`:
`schema_version=1`, those four identities, `revision`, `recovery_generation`,
nullable `observation_id`, nullable `observation_digest`, and `updated_at`.
The two observation fields are either both set or both null. Null means intake
denied/unavailable; it is not permission to select another registration. Revoke,
recovery, or disqualification advances revision and clears both fields; it never
deletes the durable head or restores a prior revision. A successful replacement
atomically inserts its immutable observation and advances the existing head by
CAS. No partial head/observation publication can become current.

C10 uses the existing tenant authorization guard exclusively before any current
head change. A recovery transition clears affected heads before ordinary intake
can resume. The locked head is the live recovery fence. Its recovery_generation must equal
the immutable observation activation/verification recovery generation and the
Domain/current-session protected recovery pin. Missing, null or mismatched heads
fail closed, including an old process retaining an old protected pin. There is no
new global recovery table or separate current-recovery lookup. The real C10/recovery
predecessor must exclusively clear or advance every affected head before intake
resumes; component tests explicitly assume and exercise that predecessor protocol. The lifecycle
mTLS registrar may authenticate the
publisher, but does not itself prove configuration, worker, Job or lease authority.

`current_case_registration` reads one exact head plus immutable observation under
the tenant shared guard and checks the stored digest, all scope/pin joins, current
recovery and the exact protected Settings declaration. It returns the registration
and internal head/observation pins, never a newly asserted `qualified=True`.
It also resolves the selected policy/source-profile bytes from the same C10
authenticated `registry_bundle` snapshot: exact `policies[]` ID/digest and
`sources[]` ID/scope, without caller substitutions. Parsed startup declarations cannot fill
missing approved configuration or qualification evidence.

### Audience snapshot and source grants

Persist the already-defined closed `CaseSourceBinding` under the application
identity/source owner, keyed by `(tenant_id, application_project_id,
source_binding_id)`, with monotonic revision, canonical bytes/digest and its
existing revocation/recovery fields. The Case HTTP role reads it only; the pure
decoder is not the current binding owner. Publishing a binding change uses the
exclusive tenant guard and invalidates prior source grants in the same transaction.

`CaseAudienceProjection` is a closed identity-owner current projection:
`schema_version=1`, `tenant_id`, `application_project_id`, `output_audience_id`,
`revision`, `group_revision`, `tenant_authorization_revision`,
`recovery_generation`, `members`, `observed_at`.
`members` is the complete sorted unique array of
`{principal_id, membership_revision, principal_authorization_revision}`; each
member belongs to the exact existing group and is currently content-eligible.
Content eligibility requires current active principal/provider, exact project
access and `case.read` under the existing role/assignment policy. Membership
alone is insufficient and an administrative role has no implicit content grant.
The group-owner join is mandatory. Any ineligible member, incomplete inventory,
missing membership tombstone/revision, or size overflow refuses publication.
The key is `(tenant_id, application_project_id, output_audience_id)`.
The canonical full record digest is the recipient snapshot identity.

The identity owner obtains a consistent membership snapshot under the existing
tenant shared guard, releases it before external checks, and publishes by CAS
only after rechecking the same tenant epoch, group and member revisions. Known
membership/access/provider/recovery changes invalidate the projection immediately
through existing authorization revisions and current recovery; addition cannot
silently extend a previously checked audience. Reprojection does not restore
revoked membership and does not change group permissions.

The first deterministic publisher is a private access-owned callable using the
existing validated application migration/owner SQL binding. It derives members
and permissions from current identity/access tables, never a caller-provided
member list or success decision. The Case HTTP role remains read-only on these
projections. Add no public endpoint, database role, grants, scheduler or service.

Capture the complete snapshot under the tenant shared guard, release it, then
acquire the exclusive tenant guard before publication. Recheck the exact original
epoch, project/group/member and eligibility pins; refuse drift without silently
rebasing. Compare the expected current audience revision, publish revision one
for absence or the exact successor for replacement, and store canonical bytes
and digest atomically. Equivalent reprojection does not increment access epochs
or modify permissions, membership, registration heads or source grants.

Use the existing protected recovery-input validation. Callable and local SQL
proof qualify only that supplied input and the publication transaction; production
invocation, recovery coordination and C-10 qualification remain separate owners.
An audience projection alone never opens ticket intake.

New project bootstrap records its creator membership and matching initial
membership-revision metadata in the same existing transaction. Exact retry does
not recreate either row or removed grants. This supplies the new audience
prerequisite without changing authorization. Do not backfill old memberships or
invent missing revision evidence; the publisher refuses them until the existing
membership owner establishes the required records through its normal workflow.

Historical audience projections survive deletion of their access group. Ordinary
group deletion keeps its existing authorization, last-administrator, epoch,
reconciliation and idempotency checks; a prior projection must not make the group
permanently undeletable. Keep the projection's original identity, canonical bytes
and digest. Its existence grants no current rights: publication and replacement
require the exact live project-owned group, and Case consumption refuses a missing
group or changed authorization pins.

Forward application migration 29 retains the project foreign key and replaces only
the projection's live-group foreign key with an INSERT/UPDATE existence check in
the existing authority guard, after acquiring the tenant exclusive guard. Check
all three tenant/project/group keys; preserve revision CAS, immutable identity,
DELETE refusal, forced RLS and runtime SELECT-only grants. The same tenant guard
serializes group deletion with publication. Preserve migration 27 and independent
journal migration 28. Existing projections remain byte-identical during migration;
repeat is inert and a failed migration rolls back atomically.

Do not cascade projection deletion, add runtime write privileges or introduce a
second group lifecycle. A permanent conflict response would preserve the current
foreign key but unnecessarily remove ordinary group deletion, so it is rejected.
Prove populated upgrade, repeat and rollback, missing/cross-project group denial,
publication-versus-deletion serialization, successful authorized deletion and epoch
advance, retained projection bytes and current-consumer refusal afterward. These
are pending native criteria, not evidence from the source design.

PostgreSQL's default foreign-key action checks the surviving reference on deletion,
and cascaded deletes still execute row triggers; neither resolves this lifecycle
with the existing projection DELETE refusal. See the PostgreSQL 18
[constraint rules](https://www.postgresql.org/docs/18/ddl-constraints.html) and
[trigger rules](https://www.postgresql.org/docs/18/sql-createtrigger.html).

`CaseSourceGrantProjection` is one closed current source-owner projection:

| Field | Exact content |
| --- | --- |
| `schema_version`, `tenant_id`, `application_project_id`, `revision` | `1` and exact scope/revision |
| `source_binding_id`, `source_binding_revision`, `source_binding_digest` | Exact immutable current Case source binding |
| `subject` | Closed union: `{kind: principal, principal_id, principal_authorization_revision}` or `{kind: audience, output_audience_id, audience_projection_digest}` |
| `source_profile_digest`, `source_reference_digest` | Exact approved profile and full canonical ExternalEvidenceReference |
| `connection_id`, `connection_generation`, `connection_authorization_generation` | Verified source connection identity and current authority generations |
| `entitlement_resolver_id`, `capability_manifest_digest` | Exact approved source resolver/profile pins |
| `corpus_id` | Exact corpus containing the referenced object; must be in approved allowed_corpora |
| `tenant_authorization_revision`, `recovery_generation` | Current application denial/recovery boundary |
| `checked_at`, `expires_at` | Resolver observation time and finite upper validity bound |
| `evidence_artifact` | Immutable Artifact descriptor retaining original source ACL/identity evidence |
| `member_grants` | Empty for principal; exact complete sorted `{principal_id, projection_revision, projection_digest}` set for audience |
| `revoked_at` | Nullable UTC; nonnull is always denied |

Key by `(tenant_id, application_project_id, source_binding_id, subject.kind,
subject identity)`; source-binding changes never reuse a previous revision.
Only the qualified identity/source resolver publishes these facts after checking
the exact current source/connection/capability authority. The current C24 reserved
connection row does not satisfy this prerequisite. Its source evidence must
retain actual issuer/resolver provenance and exact object/revision/subject scope,
not a caller-supplied success boolean. Preserve original immutable evidence in
the evidence owner even when a current projection is replaced.

An audience projection requires an independently checked principal projection
for **every** recipient in the exact audience snapshot. It retains the complete
member-grant identity set, uses the earliest member `checked_at` and the minimum
member expiry, and retains the contributing canonical grants with its evidence.
Materialization time must not reset the age of an older ACL observation. The sender needs
its own principal projection even when outside that audience; do not silently
add the sender to recipients or infer its rights from membership. This materialized
closure avoids a per-recipient external check or exhaustive scan under HTTP locks.
Any known source grant/connection/profile/capability/revocation change advances
the application tenant authorization boundary before becoming visible, thereby
invalidating both cached principal and whole-audience results. Publisher refresh
rechecks that boundary after external I/O and before commit.
Here a change means an authority-changing or revoking transition. Routine refresh
of the same authority may advance its projection revision and freshness without
bumping the tenant epoch; it must not recursively invalidate every projection.
Every publication still rechecks current scope, epoch, recovery and source pins.

Keep external issuer authorization epoch/recovery from `source_reference`
separate from application binding/projection epochs. Both must be verified by the qualified source
publisher against their respective current
authorities before projection publication; C13 compares the exact retained pins,
current local epoch/recovery and expiry. Never compare unrelated generation strings.
Unknown upstream change is bounded by the declared freshness limit; known local
revocation denies immediately. A prior cross-domain EvidenceAuthorizationDecision
is not a renewable grant: its `reusable=false` semantics remain unchanged.
C13 stores only the exact ExternalEvidenceReference, user-authored message and
immutable authority pins. It does not fetch, quote or release source bytes and
does not issue an EvidenceAuthorizationDecision. Later fetch, materialization
and delivery require their existing owner's fresh request/purpose/audience-bound,
non-reusable decision followed by local fences; these projections cannot replace
or bypass that boundary.

### C13 transaction seam

Use existing `Domain.session(..., content=True)` and the tenant shared guard;
do not weaken present content, role, session or recovery checks. For new admission,
resolve exact current registration, then audience/source pins from application-db primary.
Without a source binding, require the selected current audience projection;
do not manufacture an external source grant. With a binding, require unrevoked
binding and exact source/profile/reference/connection/resolver/corpus/policy
pins, one current sender grant and one current whole-audience grant. C13 has no
independent active-connection or external issuer-head query: the currently implemented
C24 owner is reserved-only. The qualified source publisher verifies those active
authorities and serializes known invalidation through the existing tenant epoch;
C13 checks only its owned projection rows, exact pins, current epoch/recovery
and freshness. A source declaration alone cannot substitute for such a row.

For source-present admission, effective source freshness is the minimum of both
grant expiries, both checked_at plus `SourceProfile.max_acl_age_seconds`, and
both checked_at plus `PolicyProfile.max_entitlement_age_seconds`; reject future
observations or a deadline at/before the current database wall clock.
Source/audience projections must match current tenant epoch/recovery; registration
must match its current head and recovery identities. Human expiry is an additional
independent bound. Source-free
membership freshness is current epoch/revision equality, not a fabricated ACL TTL.

Return immutable `TicketSourceContext` pins: tenant/project/principal, registration
head revision and observation digest, output audience/projection revision/digest,
tenant/principal authorization revisions and application recovery; nullable exact
source binding/profile/reference and sender/audience grant revisions/digests,
external authority pins and effective source freshness deadline. Store these
alongside the immutable Case command input; they are not reusable access tokens.

Acquire the strongest tenant mode first; source/head publishers use exclusive
tenant guards, admission uses shared. Within admission retain Case-before-binding
lock order, exact original-principal/idempotency semantics and existing row locks.
Re-read current predicates after the retry advisory lock and other waits; check
wall-clock session/source expiry again immediately before commit. No network I/O,
policy approval, connector activation, Temporal start, Run or agent is performed
by this authority lookup or transaction.

### Existing Case history, receipts and exact replay

Current originating-operation policy means the existing permission dispatcher
(`chat.use` for Case creation), current principal/content rights and current
source/audience authority. In addition apply the immutable original operation and
PolicyProfile narrowing retained with the command. It does not mean requalifying
a new-intake worker head. Receipt lookup and exact original-key replay therefore
do not require a current C10 registration/head solely to disclose the already
created receipt. Current rights and source/audience/recovery/freshness checks
still run after waits and before returning it. Use original command/source pins;
never replace historical scope with the new requester's or latest intake scope.

An exact authorized replay returns the immutable original receipt before new
Case/binding CAS or side effects. An absent original receipt follows the complete
new-admission path, including current C10 qualification. A changed-body retry
remains a conflict. Foreign-principal history and missing current-rights evidence
fail closed; no authority can be inferred from knowledge of a retry key or receipt.

Authorization-changing policy updates must invalidate current permissions/grants
through the existing tenant fence. A source publisher cannot refresh a grant
whose current policy denies it. This needs no new policy service/table. A
source-free history operation requires current originating permission, current
audience and current content policy, with no invented external source grant.
Case GET is independent: use `case.read` and current stored-object/content rights,
not the new-intake qualification head or the Case-create receipt permission. Resolve the
object predicate from immutable Case admission pins: the reader must be the
original creator or a current member of that exact stored project-owned output
audience group. The latest intake registration cannot redirect the group.
Creator status bypasses only membership, never `case.read`, source/content rights
or suspension. An unrelated project reader and a removed member are denied.
A receipt-only creator may read the sanitized receipt while Case GET stays denied.

### Implementation ownership and proof boundary

1. **C13 authority consumer and storage contract:** new
   `src/ai_support/cases/authority.py` and the Case owner's single migration;
   focused unit/native Case authority tests. Reuse `cases/contracts.py` unchanged.
   The migration persists the existing CaseSourceBinding plus the two registration
   shapes and two projection shapes, closed constraints and narrow grants.
   It is not a C10 publisher/ACL connector.
   Migration 27 owns this storage and admission increment.
2. **C13 admission:** same Case owner `cases/service.py` consumes only database
   records through the above seams; existing journal/input migration branch,
   Case/read/receipt integration and narrow root-owned API/Domain/migration wiring.
   A provenance-aware error distinguishes unavailable authority from denial without
   leaking foreign source existence. Existing current permission predicates apply.
3. **C10 publisher follow-on:** existing `deployment_control` / configuration
   activation owner implements real verification retention, worker qualification,
   current-head publication/revocation/recovery. `RegisteredLifecycle.run` is
   caller authentication only; no change may turn it into the missing verifier.
4. **Identity/source publisher follow-on:** existing `access` / source resolver
   owner materializes group snapshots and principal/audience grants, retains ACL
   provenance and serializes revocations through existing tenant guards/journals.
   New-member changes already advance the tenant revision; no new audience service,
   group registry or public permission flag is needed. Exact source/connection
   qualification remains this owner's prerequisite, not a Case fixture assertion.

Consumer component tests may install prior authoritative C10/projection records
through the privileged fixture owner **before** product actions. Declare these as
assumed predecessor outputs, retain their provenance fixtures, and never seed the
Case, command, binding, receipt or handoff. Exercise actual API+PostgreSQL Case
admission, unchanged journal postconditions and independent no-Run/no-provider
effects. This proves consuming/fencing prior records, not publishing qualified
deployments, activating connections or querying real source ACLs. New production
intake remains unavailable until real predecessor publishers supply those records.

Required focused negatives: wrong tenant/project/group; no head or denied head;
same declaration but foreign proof/worker tuple; obsolete recovery; sender grant
without audience grant and converse; one missing recipient grant; joined/removed
member after projection; group rename/revision change; revoked principal/source;
wrong corpus/profile/connection/resolver; exact external revision/epoch mismatch;
future/stale checks; grant/session expiry across advisory wait; same-key replay
after revocation; authorized exact replay/receipt with new intake disabled;
Case GET with independent case.read; source-free history without fabricated
source grants; grant/head publication race; rollback leaves no Case/journal;
runtime cannot INSERT/UPDATE authority records. Source-present and source-absent
positives are both required; no source-free-only closure claim.

## Received-message continuation components

Implement a fixed private `CaseSignalHandoffs` storage owner beside the existing
START handoff owner. Reuse command_handoffs, immutable commands/receipts, Case
fences, bindings and registered release/build pins; add no migration or journal.
It accepts the existing caller-owned transaction/RLS boundary and exposes bounded
claim, acknowledge and unresolved operations. Bind every private claim/token to
tenant/project/Case/generation/binding/command/sequence/input digest and exact
registered namespace/Workflow ID/release/build. Validate message/SIGNAL
associations, lock Case then binding then handoff, reread the receipt, and use
fresh database time for finite claim leases and token-CAS completion.

Do not load message text or original session references into transport claims.
The later wire wakeup is exactly commands_available with binding ID and high
watermark against the existing Workflow ID; never pin a Run ID or use
Signal-with-Start. Unknown transport outcomes preserve original identity.
Message authority expiry still requires ordered business resolution; the
original START deadline must not discard that wakeup. notified is transport
state only and changes no receipt, projection, message or Event. The caller still
owns actual authenticated relay authority and real transport evidence; this
private storage component cannot manufacture either.

Independently implement a pending-message authority resolver. Validate the
stored thirteen-field input, canonical digest, exact command/generation/objective
and contributor's original six-field session reference. Reuse current project
authority and historical source observation, requiring current chat.use,
case.contribute and the existing source/content/own-or-shared Case checks.
Later login cannot replace the original session. Preserve target, provider,
recovery and authority fences and recheck original deadlines after waits. Return
current observations to the later application owner, never a worker grant or
final command outcome. Keep the create-only resolver's accepted behavior intact.

Source owners are outbox/case_signals.py and cases/message_authority.py, with only
necessary shared authority extraction and focused unit/PostgreSQL tests. Cover
concurrent claims, rollback, wrong scope/binding/generation, replaced or expired
tokens after waits, exact acknowledgment replay and unknown outcome; separately
cover original-session non-substitution, revocation, shared-audience removal,
source narrowing, post-wait expiry and unavailable authority. Preserve unchanged
business records and existing START/create regressions.

Authenticated message application remains a later selected transition. It needs
its fixed worker operation, original input/decision digest, actual peer/current
worker/C10 authorization, forward storage extension beyond initial-create-only
history, and the existing full seal/reopen protocol. Received admission publishes
no conversation_changed Event. That Event belongs to committed business-message
application with its immutable conversation record and projection change.
These components do not start agents, create Runs or change ASA/AEP ownership.

### Received-message application storage

Reserve the existing admitted initial message as Case-wide conversation sequence
one. Its immutable revision identity is its existing canonical record SHA-256.
It becomes eligible for future authorized conversation reads only after the
original create receipt is applied. Admission and rejected/expired initialization
do not publish it. The existing case_created Event remains the sole initial-create
Event; the migration never invents an applied outcome or emits an Event.

ConversationMessage.run_id remains required and becomes nullable only for a real
non-null Case with positive generation. Branch the existing scope conditional on
case_id alone: a case-free message requires a bounded non-null Run and null
generation; a Case-bound message requires positive generation and permits a
bounded Run or null. Do not fabricate a Run or add a substitute public DTO.

Implement migration 33 as the forward storage extension for received ordinary
Case messages. Preserve
the original Case/input/receipt/intake/fence/binding owners, earlier migration bytes,
and initial-create outcome matrix. Keep one application journal and one immutable
message owner. No new runtime write privilege or SECURITY DEFINER operation is added.

Extend case_messages with a positive Case-wide conversation_sequence (existing and
new admission seeds default to 1), a revision_id derived exactly from record_digest,
and nullable command_id/workflow_binding_id/transition_sequence associations. The
three association fields are all null only for the original sequence-one seed;
follow-ups require all three. Retain the original five-field canonical record and
message_id primary identity. Replace only the per-Case singleton constraint with
unique (tenant, project, Case, conversation_sequence); add unique scoped follow-up
command identity and exact scoped, deferred transition references. Generation is
the real Case generation, initially constrained to the implemented generation-one
profile. Conversation uniqueness does not include generation and must not reset
when a future reopen owner is implemented. No admission code needs a second write
or a caller-provided message/revision ID.

Each original seed is joined to the real initial intake/command/input and remains
immutable. Each follow-up record must exactly match its admitted contributor,
message text and received_at timestamp; no normalization or generated content is
allowed. The command must be kind message, input_kind case_message, same scope,
Case/generation/binding, and the same canonical input digest. An applied follow-up
has exactly one immutable first-revision row and a final applied receipt. Extra
message insertion without the complete application tuple must roll back, including
through the existing runtime INSERT privilege. Updates/deletes remain forbidden.

Generalize the existing M30 head/transition/projection/Event bounds and consistency
checks only for this command kind. Keep the head's original intake command_id as
its immutable association. Follow-up transitions reference that head by exact
tenant/project/Case/generation/binding, and their own command via the existing
command identity. Do not require a follow-up command_id to equal the initial one.
Retain unique binding/transition and command identities, exact receipt evidence,
canonical-byte/digest checks and immutable history. Current authority invalidation
must remain possible without rewriting or invalidating historical rows.

Resolve exactly the next contiguous command and transition under the existing
Case-before-binding lock order and expected head CAS. Applied ordinary messages
append one message, one Case projection and one conversation_changed Event while
finalizing the existing receipt and advancing the existing processed-command and
transition cursors. Allocate the next conversation sequence from the indexed
Case-wide message owner under the same Case fence, not a PostgreSQL sequence and
not the command/Event sequence. Each applied message increments projection and
Event versions once; rejected/expired messages increment neither and add no
message. Their saved receipt retains the projection version at that decision,
which later commits never rewrite. Received/reconciliation-required/ambiguous
commands cannot be skipped and produce no application tuple.

The initial create must be resolved first. Applied initialization permits ordinary
message application; rejected/expired initialization permits only ordered negative
message outcomes, never conversation publication or new work. Preserve the
initial negative receipt's projection zero. The current Case status, objective,
authorization, steering, active Run and investigation association do not change
from adding information. This profile neither creates nor resumes an investigation.

The new projection preserves the previous projection except version/update time.
The Event uses the existing closed Event envelope, conversation_changed, actual
Case/generation/binding, null run_id, command causation and matching projection
version; committed_at equals the projection update time. No message text or session
reference is needed in its bounded summary/resource references. The existing
application receipt remains the sole final command outcome. The transition stores
that exact receipt as replay evidence, not a second result authority.

Deferred checks cover all involved owners, including receipt-only, binding-only,
message-only and head-only mutations. Validate each immutable transition against
its predecessor, not every old receipt against the newest projection. Reject gaps,
cross-scope substitutions, missing/extra tuple members, counter mismatches, changed
original bytes and duplicate command application. Preserve approval-only streams
and legitimate admission next-sequence updates. Exact committed replay returns
the existing result; it adds no row, changes no cursor and reuses all saved IDs.

No future worker operation is enabled by this migration. Reserve the semantic
decision operation name commit_case_message for later authentication design; if a
canonical decision is needed for component fixtures, its closed preimage is
schema_version 1, operation, tenant_id, application_project_id, case_id, generation,
workflow_binding_id, command_id, input_digest, expected_objective_revision and
transition_sequence. The stored input digest binds the original registration,
policy, release/build and human/source context. Exclude caller-selected outcomes,
reason codes, message/Event/projection bytes, timestamps and freshly generated IDs.
The storage decision_digest is an immutable identity association, never authority.

The later commit owner must authenticate actual mTLS peer/current enrollment and
current C10/build/recovery, then resolve the original message contributor through
the existing message-specific owner. Acquire the foundation/schema guard before
protected relation access where that guard is used; then tenant and original
session/provider/principal/project authority before the lifecycle registration
guard. Acquire enrollment/source locks when required, then platform and existing
registration rows, followed by Case-before-binding locks and application writes.
Preserve bounded SQL/deadlines and fresh checks after waits/before commit. Authenticate current workload/binding authority
before replay; replay does not re-decide the finalized original-human outcome.
The current commit_initial_create enrollment scope does not authorize the reserved
message operation. Its expansion, 24-hour enrollment, ten-second SQL profile,
Temporal transport and actual worker application are later independent work.

No public conversation route/SSE/projection reader is mounted here. Existing HTTP
create/message/replay/receipt behavior remains; received means received. Full drain,
seal, closed-generation outcomes and reopening retain their complete contracts.
ASA continues to own tickets; AEP Run admission remains a separate public boundary.

The migration-33 source increment is implemented and independently reviewed.
Its 135 unit/regression cases, focused quality checks and all six scoped
PostgreSQL criteria pass. The native trial covers populated upgrade, ordered
outcomes, atomic tuples, immutable receipts, role refusal and competing heads;
independent cleanup and unchanged source/runtime checks pass. Earlier failed
private-guard trials remain retained. These fixture-owned application writes
qualify storage consistency, not a worker handler, current runtime authority,
Temporal delivery or complete backend/release behavior.

## Installation boundary

The selected [combined product chart](product-installation.md) packages ASA/AEP's
shared UI/backend without combining their API or authorization responsibilities.
ASA ticket users cannot create agents or teams; ASA requests bounded provisioning
from AEP through its service identity. Installation/recovery operations are
protected product lifecycle operations, never tenant or agent runtime APIs.
Neither ordinary Helm/Flux delivery nor running the application requires cxcli.
