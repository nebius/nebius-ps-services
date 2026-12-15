# Agent Execution Platform

> Active design revision 2026-11-25. Runtime qualification remains not-run.
> ASA/AEP ownership amendment: 2026-12-04.

Edition 1.37. This is the normative product and hosted-agent contract, not evidence
of deployed behavior. [Schemas](../schemas/domain.schema.json),
[APIs](../openapi.json), [protocols](../protocols.json),
[agent templates](../agent-templates.json) and [acceptance](../acceptance.json)
define the machine-readable design surface. The [cloud workspace amendment](cloud-workspaces-and-automation.md), [workspace lifecycle and schedules](workspace-lifecycle-and-schedules.md), and [SMTP contract](smtp-email.md) define the materialized workspace, sharing, automation and email interfaces in the active revision. Local identity, authorization, admission and shared WebUI foundations are partially implemented. Complete agent execution and support workflows remain pending; runtime qualification remains not-run.

## Product and subsystem ownership

Agent Execution Platform (AEP) hosts configured agents for authenticated users in
explicit tenants and application projects. AEP and **AI Support Agent (ASA)** are
two integrated sections of one system under one login. ASA handles support
tickets/cases, customer investigations, resolutions, escalation,
code fixes and permitted infrastructure remediation. ASA owns its backend API;
the Support WebUI consumes that API, and the ASA backend requests execution through
AEP's API on demand. Both domains share deployment and platform infrastructure,
not business ownership. The [ASA/AEP boundary](asa-aep-api-boundary.md) defines
the caller, admission and ticket-lifecycle rules; it introduces no second control
plane, deployment, permission system or model gateway.

| Boundary | Responsibility |
| --- | --- |
| AEP core | Identity, projects, agent definitions, Runs, task graphs, model connections, tools, extensions, knowledge, memory, artifacts, budgets, approvals, audit and execution. |
| ASA | Case intake and lifecycle, ticket/channel connectors, customer-environment context, investigation decisions, resolution communication and case closure. |
| Provider | Remote inference, provider-side resource identity, quota and billing. AEP neither hosts model weights nor provisions provider accounts from its model form. |
| Existing Kubernetes foundation | Cluster, nodes, CNI, storage and qualified runtime isolation. AEP controls only admitted application resources. |

A project Run has no case unless admitted for an ASA investigation. Ticket intake
creates no Run, agent definition, runtime allocation or execution reservation.
General agents
need neither Jira nor Slack, customer targets, support skills or a diagnostic
result schema. The support workflow retains its independent review/verification
and exact action-authority rules. Other agents cannot bypass those rules by
calling a support tool from the general workspace.

The existing SDK, Temporal, PostgreSQL domain stores, gateway and Kubernetes
owners remain selected. Configuration, model resolution, scheduling, grants,
budgets and effects are deterministic. Bounded classification/extraction may be
direct model calls. Case progression and ingestion are deterministic workflows
with explicit model steps. Dynamic investigation and repair use bounded agents.

## Experience and project onboarding

Persistent navigation exposes **AEP · Agent Execution** (Workspaces, Agents, Runs,
Automations) and **ASA · AI Support** (Cases, Investigations, Customer Environments,
Resolutions) together. There is no product switcher or second login. Navigation
between the areas preserves the shared session, selected project and pending work. Shared Models, Tools & Connections, Knowledge, Activity and Settings
retain their platform owners. Keep tenant/project context visible. Permissions,
not navigation visibility, authorize access.

AEP onboarding starts with a workspace and a prompt or admitted uploads. Resolve
project model/agent defaults, environment, tools and connections progressively.
Planning produces reviewable specifications; implementation pins the accepted
baseline. A quick task needs only a minimal objective/output/acceptance contract.
Run views show effective model, agent/extensions, workspace/input/specification
revisions, budgets, grant expiry, progress and evidence. Full flows and the new
interface materialization boundary are in the [workspace contract](cloud-workspaces-and-automation.md).

The **AI Support Agent** area exposes Cases, Investigations, Customer Environments
and Resolutions. A Case begins with no Run; its nullable current Run binding and
retained investigation history do not define the ticket's identity. ASA decides
when investigation is needed and selects approved support definitions at that
point. Missing selection blocks investigation, not ticket intake or contribution.
Only the authorized ASA workload may submit `support_agent` with a stored
investigation command in `support_case`; browser Run creation accepts only
`project_run` with null support correlation. AEP verifies current human and
service authority, same-project Case generation, source rights, `task.start`,
exact selected definitions and finite budgets. Neither JSON nor a service
certificate grants execution. ASA users do not select or create agents, teams
or model bindings. Model and tool configuration live in
the shared Models/Tools pages under separately assigned permissions. Existing
Identity, Connections and Tenant Foundation administration remains under Settings
or Tools, with separate tenant and project permission checks.

## Agent definitions and templates

Authorized AEP users start from the nine versioned profiles in the release-owned profile catalog
or Custom (blank General). Profiles resolve to the existing five core templates;
they grant no tools or authority. One agent runs one task; multiple independent
agents use separate Runs. A coordinated team uses the existing root agent and
explicit bounded helper bindings (at most six), immutable execution snapshots and
conserved aggregate budgets. Independent review and verification remain mandatory
where required. No separate team runtime or team entity is introduced.

`AgentDefinition` is a project-owned immutable configuration revision with an
active head. It contains a name, bounded instructions, a release-owned template,
managed runtime profile, optional model selection, selected extension installation
IDs, result contract and resource/budget profiles. It accepts no container image,
arbitrary entrypoint, Python callback, executable inline hook or raw credential.

The materialized platform template catalog owns `managed-agent` and references the existing
support role/skill bundle for `support-agent`. General definitions have no support
bundle dependency. The `managed-agent` role compiles its immutable agent revision,
platform template and effective tenant/project extension closure into the existing
role bundle. Authority, context management and action-review/verification policy
are mandatory platform controls; they do not import a support skill file. Support role IDs remain stable. Template mandatory skills,
result schemas, review and verification duties cannot be removed by authoring.
Human roles, agent definitions and execution roles remain distinct concepts.
Edition 1.40 selects three additional optional core templates, `decision-advisor`,
`troubleshooter` and `judge`, for direct work and explicit helper bindings.
[Built-in specialists](builtin-specialist-agents.md) owns their behavior and
qualification. Edition 1.41 adds the template catalog, common result and binding schemas; runtime behavior remains unqualified.
The existing registry/compiler emits one admitted role catalog from platform
templates and enabled subsystem records. `role_catalog_digest` binds that compiled
set; `role_bundle_digest` binds only the effective task closure. The support source
catalog is not a universal startup or dispatch prerequisite.

`project.agents.manage` admits draft creation/revision/activation/disable;
`project.agents.read` reads permitted configuration metadata. `project.runs.create`
plus `project.models.use` and `project.agents.read` admits execution. Creating an agent
does not grant target access, new tools, a provider connection or more budget.
Definitions are project-visible to authorized agent readers; Run content retains
the existing own/shared-object rules. UI defaults never substitute for API checks.

Create commits a draft revision. Revision writes use expected_revision; validation
checks template, extensions, policy and configuration references. Activation
atomically rechecks current author authority, project state and exact revision.
Disable fences new Runs and new dispatch using the definition; admitted effects
are reconciled. Revision edits do not mutate admitted Run snapshots. Required
permissions and current revocations are still checked at every dispatch.

Resolve configuration references against the same signed deployment revision.
`runtime_profile_id` must equal the release catalog's `managed-sdk` profile;
`output_contract_id` must equal the selected template's result contract.
`resource_profile_id` resolves exactly one `runtime` workload profile in
`DeploymentProfile.spec.resource_management.workload_profiles`.
`budget_profile_id` resolves exactly one record in the required
`DeploymentProfile.spec.agent_budget_profiles`. Unknown or duplicate profile IDs,
wrong workload classes and contradictory limits reject compilation or activation;
the UI cannot supply an implicit profile. Recheck resolution at Run admission.

`RunCreate.budget_profile_id` is a checked expectation, not an override: it must
equal the profile on the exact admitted agent revision. Mismatch returns conflict
before reservations or runtime creation. Resolve and pin that one record; never
silently prefer the request or agent value. A different profile requires an
authorized agent revision and new Run admission. Current tighter restrictions
and enclosing remaining allowances still apply below.

`AgentBudgetProfile` defines finite per-task ceilings for tokens, calls, cost,
model steps, duration and child counts. It grants no spending or execution
authority. Resolve each TaskLaunch budget to the minimum of the pinned profile,
current policy and remaining Run/parent, case (when linked), project, tenant and
provider allowances. Its deadline is no later than task admission time plus the
profile duration or any enclosing deadline. Child reservations remain disjoint;
parallel children cannot exceed total children. The existing six-total/three-
parallel child ceilings bound local task delegation, separately from the Run DAG.

`RunExecutionSnapshot` pins `resource_policy_digest`, `budget_profile_digest` and
`distributed_policy_digest` with its profile IDs. These identify the exact canonical
nonsecret resource policy, selected budget record and distributed policy in the
admitted signed configuration. Hash each complete record with the bounded JSON
encoding specified for [compatibility evidence](packaging-configuration-and-deployment.md#compatibility-evidence-binding),
excluding no fields and including no self-digest. Retain those immutable records for the Run and its
required audit/recovery lifetime. A name alone never resolves historical policy.
TaskLaunch budgets and reservations derive from these records and current stricter
controls; resource decisions additionally identify the currently enforced policy.
Policy updates may block or tighten new dispatch, but cannot enlarge admitted
allowances, rewrite the snapshot or reset spent/held/uncertain counters. An
incompatible resource profile blocks dispatch and uses the existing checkpoint,
fence and reauthorization path; a successor epoch does not reset Run allowances.
Relaxed limits require a newly admitted Run and remain subject to existing
case/project/tenant/provider aggregates.

### Durable agent configuration check

The declared `validate_project_agent` operation checks the exact saved revision
without activation, workspace creation, model/provider calls or tool execution.
It keeps `AgentDefinitionCommand` (expected_revision and candidate_digest) and
returns the existing AgentDefinition. New checks require a draft or validated
head whose current revision differs from its active revision. Preserve settings,
revision, candidate digest, creation identity and active_revision; atomically
replace diagnostic state/blockers and commit the existing retry receipt. Any
blocker yields draft. A validated outcome requires every authoritative check;
the initial implementation cannot emit it while model eligibility is unavailable.

The optional protected `Settings.agent_validation_candidate` supplies original
configuration/release bytes and independent trust inputs to the existing
`verify_and_assemble_configuration` owner, plus its explicit repository selector
and verifier executable. It accepts no Verified object, qualification flag or
browser-selected profile. Reuse existing per-input bounds and a 16 MiB aggregate
bound. When present, require Settings.deployment_profile and environment_id;
authenticate both original signature chains before accepting requests or opening
pools, outside SQL transactions. Assembled profile bytes must equal the canonical
startup deployment_profile; its public origin must equal Settings.public_origin.
The signed manifest's release identity must equal Settings.deployment_id, distinct
from the physical deployment name in deployment_profile.metadata.name. Explicit
repository, environment and deployment bindings must all agree. Retain immutable
bytes and digests. Invalid or partial input fails startup; absent input becomes
an explicit configuration_unavailable blocker. There is no hot reload, second
configuration store or inferred candidate selection. Candidate authentication is
not activation, import authorization or current runtime qualification.

Use current content/project authority and project.agents.manage, Origin/CSRF,
contract identity, exact integer revision and digest admission before retry lookup.
The canonical Domain.mutation owner requires exactly one Idempotency-Key matching
`[A-Za-z0-9_-]{16,128}`; do not introduce an agent-specific retry parser. Resolve
an exact committed retry before checking a new candidate or head CAS. For a new
check, lock the existing scoped head and compare exact revision and candidate
digest. Recheck authority after waits and before the bounded committing operation.

The initial diagnostic vocabulary is sorted, unique and closed:

- configuration_unavailable: no authenticated protected candidate was supplied.
- configuration_reference_invalid: the existing compiler rejects template,
  runtime, output or unique resource/budget references in that candidate.
- safeguard_limits_invalid: exact-integer or ordering constraints fail.
- requested_budget_exceeds_profile: requested model-call, cost, duration or child limits
  exceed corresponding signed ceilings, with explicit unit conversion.
- model_authority_unavailable: no implemented current eligible model/default/grant
  resolver exists, including a null saved model selection.
- installation_authority_unavailable: selected extensions or tools require an
  unavailable current installation owner.
- capability_authority_unavailable: selected references, helpers/scorer, private
  connections, governed web, files, code/egress, effects, memory or background
  capability requires an unavailable current authority.

Never substitute defaults, clamp requests or use caller-supplied capability facts.
Do not equate max_model_calls with max_model_steps or max_tool_calls. Budget and
signed AgentBudgetProfile both require max_model_calls from 1 through 10000.
Diagnostics compare that distinct ceiling without clamping or supplying a default.
Signature, reference or numeric success cannot remove independent model/capability
authority blockers or grant a reservation. Persisted accounting and verification
grant production must supply genuine model-call capacity before integration.

Only this new operation stores a closed private `{record, check}` envelope in the
existing idempotency_requests.response column. Return record alone publicly.
Check retains rule-profile version, exact agent scope/revision/digest, outcome and
blockers, plus bounded identities for checked configuration revision/payload/full
profile, release manifest, schema, consumed release catalogs, public trust/key/bundle
and verifier. Missing candidate is explicit null. Keep operation/target/body as the
request digest; including the current startup candidate would break original replay
after restart. Replay returns the saved projection without reevaluation or head
mutation. No additional table, receipt ledger or public DTO is introduced.

Verify real signatures, startup mismatch refusal, missing-authority blockers,
replay across candidate changes, changed-body conflict, concurrent revision CAS,
atomic rollback, RLS, current authorization/expiry after waits, preserved active
predecessor and absence of execution/custody/provider effects. Successful current
model/installation/capability validation, activation and complete C141 remain
separate obligations.

## Model connections, grants and selection

Reuse the credential lifecycle, protected Secret custody, model configurations
and gateway. `ModelConnection` is a metadata facade over `CredentialConnection`
and `IntegrationIdentity`, not a second credential store. Its owner is either a
project or a tenant; it binds one environment, approved provider profile,
provider-side project, destination, region, billing owner and credential generation.
AEP project identity and provider project identity are separate fields.

Project connections require `project.models.manage` for settings and
`project.credentials.manage` for credential ingress or credential-bearing changes.
Tenant connections require `tenant.models.manage` and separately
`tenant.credentials.manage`; these grant no project content access. Tenant Model
Administrator and Tenant Credential Administrator are separate assignable roles,
not implicit extensions of Tenant Administrator.

`ModelConnectionGrant` authorizes one active same-tenant project to use one tenant
connection in one environment, under allowed model profiles and finite budget
allocation. The project model administrator accepts the binding through the
existing project model-configuration workflow. Grant activation rechecks both
scopes; tenant administration alone cannot modify project defaults. No Secret
value or Secret reference is returned to project consumers or copied into their
Pods. Cross-tenant grants and DEV/PROD reuse are rejected. Project-owned connections
cannot be granted to other projects. These model-only grants do not enable shared
MCP credentials or cross-project knowledge, memory, artifacts or case content.

Tenant credential ingress, probe, activation, rotation and disconnect are scoped
facades over the same credential-generation/proof/CAS owner used by project models.
Secrets never appear in metadata responses, logs, prompts, history or previews.
A project model credential endpoint can write only its project-owned connection;
a tenant-provided binding rejects project credential writes even if the caller has
`project.credentials.manage`. Tenant key administration uses the tenant lifecycle
facade and never transfers its Secret into project custody.
Proofs bind the candidate digest, approved destination, credential generation,
provider identity, environment and current authority. Activation must observe the
gateway's authenticated acknowledgement that it installed the exact signed
publication over the existing private verified-mTLS transport. Failed replacement retains the
eligible predecessor. No provider account creation or upstream revocation is
implied by local activation/disconnect.

Model discovery returns connection-specific catalog candidates and their observed
availability, deprecation, qualification, capability and access states. Refresh is
bounded and server-side against the approved destination. A catalog entry cannot
activate a model or claim the caller has provider access. Unknown/stale availability
requires current verification before admission. Retain inaccessible names only
when their metadata is independently authorized; never leak another project's
catalog or credentials.

Resolve each declared execution binding at admission:

1. Explicit non-null authorized Run override for that exact binding.
2. Saved non-null selection on its configured agent revision.
3. Active project default for the binding's required purpose.
4. For non-root bindings only, eligible parent inheritance if prior selections
   are absent. Inherit the complete model/settings pair, not selected fields.

The binding purpose is checked against the trusted stored assignment before
looking up any default. Mandatory reviewer/verifier purposes are `review` and
`verification`. For root/helpers, templates map Support → `investigation`,
Decision Advisor → `decision`, Troubleshooter → `troubleshooting`, Judge →
`judging`; General maps Coding profile → `code`, Research profile →
`investigation`, and other profiles/Custom → `general`. Client-supplied purpose
is an assertion, not an override. Resolve the saved model from that exact stored
agent revision, never an extra client field. A mismatch rejects admission.

A saved helper-slot model is copied to the exact helper binding’s Run override
before review. After explicit review (including clearing it), the submitted
selection is tier 1 above; no hidden fifth precedence tier is introduced. See
[authoring bindings](workspace-tools-and-sandboxes.md#start-test-bindings-and-recovery).

Resolve to an active qualified `ProjectModelConfiguration`. An explicit invalid,
denied or unavailable choice fails admission; it never falls through to a default.
Apply current role/purpose/capability, context/output, data-classification, residency,
retention, budget and connection/grant checks. Record the source and exact
configuration/provider/model/adapter/credential/grant revisions in
`RunExecutionSnapshot`, including connection revision, model/profile/binding digests
and the qualification record for each binding. Root, ordinary children, specialists,
reviewers and verifiers may use different eligible models. Mandatory-duty policy
retains reviewer/verifier configuration ownership. Freeze all declared bindings
before dispatch; each launch references its admitted binding, and an ineligible
choice blocks rather than silently substituting another model. No model may select
its own provider, credential, region or fallback through tool text. The
[independent-binding contract](builtin-specialist-agents.md#independent-model-bindings)
supersedes universal equality. Edition 1.41 replaces the single-selection Run
fields with the bounded model-binding collection; there is no dual dispatch path.

Changing defaults or agent settings affects new Runs. Every admitted model/settings
binding remains pinned, including resume; changing or adding one starts a new Run.
Revocation immediately fences further calls. Credential rotation may continue only
through the existing qualified generation transition with unchanged provider,
destination, model and authority; otherwise block and reconcile. Embeddings and
memory processing have separate purpose profiles and migration gates.

Serverless profiles use the exact provider model ID. Dedicated profiles retain the
model identity and separate routing key. Neither mode is required globally.
Qualified self-hosted and managed protocol adapters are selected by capability; OpenAI and Token Factory Responses are optional profiles subject to conformance;
the existing native Anthropic adapter remains conditional and inactive until
qualified. No universal compatibility shim or automatic protocol fallback is added.
GLM-5 is illustrative: its serverless removal is recorded in the
[edition research](../research/aep-platform-2026-11-07.md). Never substitute a model
merely because a saved example is no longer available.

Reserve project, tenant, connection/provider and Run allowances atomically before
dispatch. Shared tenant connections do not multiply upstream quota or billing
allowance. Derive aggregate provider limit identity from reviewed provider account,
project, region and endpoint quota ownership, never from a newly created connection
or credential generation. Creating another key cannot reset shared capacity. Reconcile settled/held/uncertain usage at every applicable level; unknown
usage never releases a reservation. Show billing owner and project attribution.

## Hosted runtime and execution isolation

C-20 creates C-21 trusted runtime Pods from pinned release templates. There is one
root runtime binding per admitted Run execution epoch; unrelated Runs never share
that Pod. Concurrent children and independent reviewer/verifier duties each receive
a separately admitted runtime Pod and task lease. This replaces the pooled C-21
Deployment and its two-replica/six-session example. The controller remains a
shared service; Kubernetes schedules Pods and Temporal owns durable progression.

`RunRuntimeBinding` binds tenant, project, Run, task, execution epoch, Pod UID,
coordinator lease, role and snapshot. Only C-20 writes it. Pod names are not identity.
Launch in the ready project execution namespace on the trusted `core-services`
pool; separate service identity/network policy distinguishes C-21 from C-33 on
`task-runners`. No tenant code executes in C-21. Use restartPolicy Never and the
existing controller-owned recovery path, not independent Kubernetes retries that
could repeat business effects. All runtime and workspace Pods consume separate
finite reservations before creation.

C-21 receives only short-lived task-control/model/tool capabilities. Provider keys
remain in the model gateway. It calls remote inference; a large model selection
does not allocate a GPU to the runtime. C-33 executes filesystem, shell, scripts,
skills and hooks in separately qualified isolation, with no coordinator, provider,
database or Kubernetes-control credentials. Independent duties never share writable
workspaces. MCP stdio servers run in admitted integration workloads; remote MCP
uses its existing governed adapter. The SDK harness and executable tool boundary
remain separate even within a single user's Run.

Wait/recovery sequence: stop new dispatch, reconcile in-flight operations, prove
subprocess quiescence, commit a canonical checkpoint, fence the old epoch, then
release the Pod reservation after containment/cleanup confirmation. Waiting for
input or approval need not retain a runtime Pod. Resume reauthorizes the user,
agent, model, grants and extensions and admits one successor epoch. Pod loss or
ambiguous containment retains reservations and effect uncertainty until reconciled.
Neither a missing Pod nor a successful SDK return establishes business success.

Human authorization expiry uses the explicit project Run
`POST /v1/tenants/{tenant_id}/projects/{application_project_id}/runs/{id}/resume-authorization`
contract. `Run.authorization` exposes the safe block revision and initiating-user
binding; `Run.steering` exposes any pending objective fence. Both reuse the shared
`WorkAuthorizationState` and `WorkSteeringState` definitions. Case-linked views
project the same records. Follow [explicit reauthorization](human-access-and-federation.md#explicit-work-reauthorization)
for fresh identity, single pending intent, current grants, reconciliation and one
successor epoch. Signing in alone never resumes execution.

Count active/starting/draining/unknown runtime Pods, executable workspaces, admitted
waiting Runs and in-flight model calls separately. The 10,000-active-agent target
requires a new measured profile; no prior pooled-worker sizing proves this topology.

## Extension attachment and effect boundaries

Tools installs MCP, skills, hooks and bundles through the existing self-service
transaction. Agent definitions select eligible installation IDs. For cloud
workspace Runs, [workspace selections and attachments](workspace-tools-and-sandboxes.md#selection-dependencies-and-current-authority)
restrict optional roots to their explicit intersection and reviewed dependency
closure. Mandatory tenant components remain enforced in the immutable bundle; a
general agent does not inherit support diagnostic skills merely because support
is installed. Mandatory platform/tenant policy cannot be shadowed or omitted.

Maintain existing isolated build/test, upload bounds, provenance, current permission,
activation, revocation and checkpoint-adoption rules. Matching hooks cannot grant
authority, override a denial, write canonical state or prevent cleanup. Runtime
reconstruction adopts changed extensions only at a safe checkpoint with renewed
authorization; model settings remain pinned. Missing mandatory dependencies block
dispatch with an actionable reason.

Support and general agents use the same typed effects owner. Existing bounded
policy grants may authorize automated actions; actions beyond that authority need
the existing exact approval flow. Installation, agent authoring, model selection
and successful tests never authorize customer production mutations. Independent
verification determines outcomes; support alone owns whether a case can close.

## Delivery and evidence

W-01 owns schemas, templates, IAM and ownership; W-02 owns agent/Run admission;
W-04 owns per-run runtime and model routing; W-06 owns model/agent/support UI and
credential/grant lifecycle; W-08 owns deployed isolation, provider, recovery and
scale qualification. Knowledge, memory, caching and effects retain their owners.
The [whole-design phase handoff](qualification-and-delivery.md#platform-first-owner-and-inherited-evidence)
maps AEP-01–AEP-12 first owners and the scoped `W-xx-C-AEP` exits. W-08 inherits
every unfinished clause and closes the complete platform release proof.
The AEP-01–AEP-12 scenarios and Q-AEP-PLATFORM gate remain not-run until executed
against the actual application. Static predicates and synthetic previews establish
contract consistency only. No service, live resource or model is delivered here.

## Alternatives and release transition

A rename alone preserves ticket coupling; separate support infrastructure duplicates
authority and operational state. A single Pod containing trusted runtime and uploaded
code violates the credential boundary. Per-agent Pods for every sequential handoff
add churn without an independent boundary; allocate them for admitted concurrent or
independent work. Arbitrary uploaded agent containers and another runtime framework
are deferred. Revisit only for a demonstrated unsupported workload.

Edition 1.33 replaces unimplemented shapes in place. Stable component and acceptance
IDs retain their meaning; changed schemas/fixtures use one canonical path. No legacy
aliases or old/new execution mode switch is introduced. Any future deployment with
older in-flight state must drain or use a separately qualified explicit migration;
this design update neither migrates nor certifies such a deployment.

## Web workspace integration — edition 1.35

The [Web UI contract](web-ui.md) owns common navigation, visual/accessible behavior
and complete Run journeys. Standalone Runs use their own conversation/input receipt,
SSE/reset and action/resource projections; no support Case is fabricated. Additional
input does not change the objective or authority. Current snapshots expose cleanup
and waiting reason separately. The project attention projection preserves independent
approver access without granting surrounding Run/case content. Exact wire shapes
and routes remain in the domain schema and OpenAPI; UI-01–UI-12 remain not-run.

## Agent authoring and workspace binding — edition 1.38

[Agent creation and first-run interface](workspace-tools-and-sandboxes.md#agent-creation-and-first-run-interface)
defines Purpose → Capabilities → Review, eligible models and supported reasoning
effort, exact permission summaries and automatic isolated-environment requirements.
Creating/enabling an agent saves configuration only. Start work creates a fresh
private workspace or explicitly reuses one, then admits a finite Run. Configuration
checks, paid test Runs, schedules and external publication remain distinct actions.
Edition 1.41 materializes common profile/authoring/attachment schema/API fields;
existing immutable agent/model/budget pins and project visibility remain unchanged.

## Pinned caching choices — edition 1.39

Resolve each complete model/choice pair under the per-binding precedence above.
`ModelSelection.caching=null` uses the selected configuration's
default; a null model selection inherits the next complete pair. An explicit
cache choice binds the concrete configuration plus current capability/policy
digests. Customizing an inherited model pins that concrete selection after review.
Do not transfer a choice to a different provider/model silently.

`ResolvedModelSelection.caching` records the exact option and its digests/source
in the immutable Run snapshot. Children use their own admitted binding and resume
preserves all pins; current denial overlays still fence dispatch. The same pair
is inherited only when parent inheritance was selected and qualified. Each
`PreparedModelInput.caching` must match its binding, not necessarily the root.
Trusted service operations resolve and pin the same qualified policy under their
own existing owner/reservation. [Prompt caching](prompt-prefix-caching.md) owns
UI behavior, native mapping, accounting and PC acceptance.

## Authoring and tool connection — edition 1.41

The [authoring owner](workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
defines profiles, Model, Tools & knowledge and Safeguards. Tool installation and
selection can occur during creation or a later revision. Saved draft receipts
compose the existing installation owner; saving configuration never starts work.
The root, helper and policy-owned mandatory bindings resolve independently and
remain immutable for the Run. Current denials fence access without changing pins.

## Current contract completion

The [2026-11-25 completed contract](provider-neutral-platform.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.

The [initial positive model-publication continuation](model-provider-administration.md#initial-anonymous-model-qualification-and-publication)
defines separate base qualification and whole-publication verification, finite new
qualification consumption, exact active carryover, registrar-owned gateway boots
and actual loads. Whole-configuration and affected model heads cut over atomically;
pending load acknowledgement alone grants no serving authority. Existing
lifecycle-job authority remains distinct, and no acknowledgement signing key or
new queue/service is introduced. Positive implementation remains pending.
