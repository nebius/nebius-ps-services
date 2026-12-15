# Built-in specialist agents and independent model bindings

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Edition 1.40 · selected semantic design · application delivery **not-started** ·
runtime/model qualification **not-run**. [Research](../research/builtin-specialist-agents-2026-11-21.md)
records evidence and limits; the [delivery review](../reviews/builtin-specialist-agents-2026-11-21.md)
owns the formal-materialization handoff. This amendment intentionally removes
cross-agent model equality. Edition 1.41 materializes the common template/profile/result and per-role
binding contracts; runtime and model quality qualification remain outstanding.

## Explicit mandatory-duty policy

The closed [mandatory duty definition](../mandatory-duty-policy.json) requires
reviewer/review and verifier/verification duties, three distinct same-project
definitions, and separation from the root author. Run overrides, parent
cancellation, shared writable workspaces and Judge substitution are forbidden.
Eventual tasks, coordinators and process authority must be distinct; model
diversity does not prove independence. These are authored obligations, not
observed execution facts. Both canonical and packaged files are bounded to 16 KiB;
raw-file and canonical-object SHA256 identify different correspondence surfaces.

The project endpoint is
`/v1/tenants/{tenant_id}/projects/{application_project_id}/agent-administration/mandatory-duty-policy`.
GET requires current `project.agents.read`, rejects query fields and returns 404
without creating policy or browser-activity rows when no policy exists. POST
requires both `tenant.agent.manage` and `project.agents.read`, the existing
authenticated session, Origin/CSRF, contract-identity header and ordinary
idempotency key. No role or permission is implied by the packaged definition.

The closed POST body contains `action`, `expected_head_revision` and
`expected_policy_sha256`. Use `publish` with revision zero and the canonical digest
from the current session's `contract_identity.mandatory_duty_policy_sha256`.
Publication creates revision one only when no head exists. Use `withdraw` with
revision one and the same digest to append a withdrawal original and advance the
head to terminal revision two. No caller policy bytes, reactivation or automatic
publication are accepted. Raw bodies are bounded to 16 KiB; duplicate members,
booleans, fractions, integral floats and invalid revision bounds are refused.

The 200 response is a historical `PolicyPublicationReceipt`. GET returns the
original publication receipt alongside `head_revision`, `current_state` and
`observed_at`; it never rewrites the original receipt to resemble a current grant.
Same-key replay retains the original result and fixed 24-hour expiry even after
withdrawal, after rechecking current authorization. Changed bodies conflict and
expired receipts refuse without renewal. Missing or mismatched package semantics
deny current consumption. The configured release ID and server/catalog hashes
establish correspondence, not signed release provenance or administrative approval.

`duty_policy_schema.py` owns the empty originals/head DDL with FORCE RLS, scoped
foreign keys, immutable originals and a monotonic terminal head. No approval is
seeded. `duty_policy_records.py` retains canonical policy/original bytes, their
digests, publisher/session/scope/recovery identities, server and catalog pins, and
database observation time. Runtime credentials cannot replace or delete originals
or reopen a withdrawn head.

The SQL original constraint uses the exact closed record fields and canonical
scalar spelling; JSONB equivalence alone cannot admit different original bytes.
Retained provider, principal, tenant and project authority revisions accept zero
according to their owning authority contracts. Stored schema, policy and head
revisions remain positive. All seven integer fields reject strings, booleans,
floating-point spelling, negative values and values above the safe integer limit.
Commands require one inserted original and one head transition. Deferred SQL
constraints require the final head to match the latest original at commit,
including direct SQL writes and multiple valid transitions in one transaction.
Skipped transitions or altered noncanonical bytes roll back the entire command.

The enclosing authenticated transaction creates `DutyPolicyAuthority` at authority
rank one, before later resource locks. Its caller acquires all relevant agent
heads before `read_current_duty_policy`; policy identity/head locks then precede
assignment and defaults locks. The SQL-only participant reloads originals, verifies
current correspondence and holds its compatible lock until enclosing commit. It
opens and commits nothing and rejects supplied currentness DTOs. Recheck the
transaction-bound facts before an enclosing mutation commits. Withdrawal takes the
exclusive policy lock and does not acquire agent heads afterward.

Ordinary application migration 64 follows defaults migration 63 and creates only
the empty policy schema. It verifies the exact table/column/check/key/ACL/RLS,
function and trigger catalogs before recording M64 and on replay. Invalid or
incomplete history and missing, weakened or crosswired catalogs refuse; a failure
rolls back the enclosing transaction. Historical migrations and originals stay
unchanged. Current fresh installation postconditions 16 include this complete
catalog and the exact 66 checksum units; that initializer still refuses an existing schema.

Local HTTPS/PostgreSQL trials classify issuer/grant and predecessor setup separately
from real defaults and policy publication. A populated genuine M63 upgrade preserves
its defaults originals and ledger, creates empty policy tables and then permits
authenticated publication and withdrawal. Ordinary archive and installed proofs
retain their distinct boundaries. The assignment migration and controlled installed
checks below do not complete specialist execution or W-04 obligations.

## Authored duty assignments

The authored producer is POST
`/v1/tenants/{tenant_id}/projects/{application_project_id}/agents/{agent_definition_id}/mandatory-duty-assignments`.
Its closed 16 KiB command and historical response are defined in
[FEAT-005](../../design.md#mandatory-duty-policy-and-assignment-originals).
Require current `tenant.agent.manage` and `project.agents.read`, ordinary
Origin/CSRF and contract identity. Reauthorize before exact historical replay;
replay precedes a new assignment CAS and never renews an original.

For each new assignment, the root, reviewer and verifier revision/digest pairs
must match the current heads after all three heads are locked in UTF-8 scope
order. The three definitions must be distinct and in the same project. Load
authors from retained `created_by`: the publisher and both duty authors differ
from the root author. Reviewer and verifier authors need not differ from each
other. Acquire policy then assignment locks after the agent heads; rediscover
membership after waits and restart if it changed, without late earlier-rank locks.

Retain immutable authored references and authors, policy provenance and the
assignment head. Later heads cannot rewrite history. A root revision change
requires a new assignment for current consumption; pinned duty references still
undergo current disablement, recovery, custody and policy checks. The SQL-only
reader loads originals under genuine enclosing transaction authority and neither
opens nor commits a transaction. Historical replay grants no currentness.

Assignment changes no activation state and resolves no model. Reuse the M63
defaults owner only when later model consumption reaches that precedence tier.
The source producer and reader use `duty_assignment_records.py`; their closed
wire validation belongs to `duty_assignments.py`. The response contains only
`assignment_id`, tenant/project, `assignment_revision`, the authored root/reviewer/
verifier references, policy publication/head/digest, publisher, recording time and
`state: assigned_intent`. No caller-supplied author, role or purpose is accepted.

`duty_assignment_schema.py` retains the accepted empty DDL body.
`duty_assignment_forward.py` registers it as ordinary M66 after exact M1–M65.
The wrapper accepts only the complete predecessor or M66 replay, verifies the
fixed PostgreSQL 18 catalog and seeds no assignment. Current installation
postconditions 16 include both assignment tables and preserve all historical
M1–M65 executable bytes and checksums.
Canonical original bytes, their digest, scoped references, monotonic heads and
deferred final correspondence are enforced in SQL. The producer checks exact
affected-row counts and retains authentic session/recovery and database-binding
correspondence; the binding digest is not signed release or runtime qualification.

The SQL-only `read_current_duty_assignment(authority, root_id)` accepts the existing
genuine rank-one authority, discovers the retained membership, locks every agent
head, then policy and assignment heads, and rereads the original. A membership
change raises `AssignmentRestartRequired`: the enclosing owner must abort and
restart from fresh authority, never add an earlier lock late. Returned immutable
facts can be rechecked while that enclosing transaction remains active. The
participant opens no connection or transaction and commits nothing.

Local trials use authentic logins and HTTPS definition/policy/assignment commands.
Historical M65 setup, synthetic author identities and explicit denial fault
injections remain distinct from product publication. A populated upgrade preserves
old originals and ledger timestamps, creates empty assignment tables and rolls
back its complete suffix on a late failure. Replay after publication verifies the
current catalog without historical DDL. The catalog expectation is frozen from a
separate reference setup, cross-checked against accepted source, before trials.
Ordinary sdist-to-wheel and isolated installed parent/HTTP-child checks establish
only controlled local behavior; actual duty execution and activation remain open.

## Requirements and acceptance

| ID | Required outcome | Acceptance |
| --- | --- | --- |
| REQ-SA-01 | Provide optional Decision Advisor, Troubleshooter and Judge built-ins, usable directly or as explicitly assigned helpers. | SA-01, SA-05, SA-11 |
| REQ-SA-02 | Discover models from the selected provider, recommend suitable choices, and let authorized users select models and supported settings. | SA-02, SA-04, SA-11 |
| REQ-SA-03 | Installation supplies overridable defaults; absence of a dedicated decision model permits a suitable qualified reasoning model. | SA-02, SA-11 |
| REQ-SA-04 | Root, ordinary helpers, specialists, reviewers and verifiers may use different eligible models; preserve each admitted binding on resume. | SA-03, SA-04, SA-06 |
| REQ-SA-05 | Combine explicit decision criteria, revisable strategy assessment, falsifiable hypotheses and bounded investigation. | SA-07, SA-08 |
| REQ-SA-06 | Troubleshooting diagnoses and proposes by default; repair requires applicable explicit task authority and independent outcome verification. | SA-05, SA-08 |
| REQ-SA-07 | Judge against a versioned rubric, permit abstention, and preserve deterministic authority and mandatory independent duties. | SA-09, SA-12 |
| REQ-SA-08 | Bound context, child lifetime, cost and retries; prevent helper invocation from expanding authority or leaking data. | SA-05, SA-06, SA-10 |
| REQ-SA-09 | Distinguish saved, qualified, active and verified behavior; evaluate exact releases before activation and preserve safe disable/rollback. | SA-01, SA-04, SA-12 |

These are active design requirements, not satisfied delivery claims. SA-01–SA-12
are registered in [acceptance](../acceptance.json), with one first implementation
owner per scenario in [delivery](../implementation.json).

## Catalog, configuration and user journeys

The existing C-23 platform catalog owns three additional release-owned core
templates: `decision-advisor`, `troubleshooter`, and `judge`. They have no support
bundle dependency. Each template versions its purpose, instructions, mandatory
policies, allowed behavior modes, model-purpose requirements, finite budget
profile, output contract, examples and evaluation references. The edition 1.41 catalog includes these five core templates and nine authoring
profiles. Catalog presence is not executable implementation or qualification.

Create a project-owned `AgentDefinition` revision from a template using the
existing draft, validation, activation, revision and disable lifecycle. Templates
contain no credentials, tenant-specific model connection or running process.
Project instances own selected model configurations and capability ceilings.
`WorkspaceAgentAttachment` selects an exact definition revision and narrows its
capabilities. A helper binding references that attachment/definition; it is not
another copy of the agent, installation record, identity or resident service.

Expose **Agents** alongside **Skills**, **MCP** and **Hooks** in capability
discovery under **Tools & Connections**. The category is a view of the existing
agent catalog and definitions, not a new registry. Models remain in **Models**;
never represent an inference provider as an MCP installation. The agent editor's
capability picker offers the same **Add agent** flow and assignment preview.

Support two journeys:

1. **Use directly:** choose/configure a built-in → Start work → select task inputs
   → preview effective model, access and budget → admit an ordinary Run. Preserve
   automatic private workspace creation and explicit reuse from the existing
   agent-first flow.
2. **Use as helper:** add/configure an eligible specialist → attach to workspace
   → explicitly assign to the calling agent → preview narrowed bindings. At
   runtime C-20 admits a child task inside the caller's Run. This does not start
   a separate child Run or bypass admission with a nested SDK runner.

For a new private workspace, seed explicitly selected helper attachments as part
of the reviewed dependency closure and existing idempotent start receipt. For an
existing workspace, missing attachments require an explicit selection change;
start cannot silently add helpers. Saving, attaching and enabling configuration
start no model inference, diagnostic action, training job, schedule or Pod.
Configuration checks are deterministic; a test Run has explicit finite allowance
and approved inputs under the existing test workflow.

Show purpose, origin/template revision, configured agent revision, actual selected
model/provider, supported settings, qualification/readiness, effective access,
usage limits and last test. Ordinary users see useful labels; identifiers and
digests belong in advanced details. Keep keyboard/mobile access, saved drafts,
actionable errors and shared-configuration change previews.

## Provider-first setup and recommendations

During installation or later setup, an authorized administrator chooses the
provider for built-in defaults, for example Nebius Token Factory. Reuse existing
connection, credential staging, tenant grant, project acceptance and model-profile
owners. A deployment preference is a nonsecret recommendation; it cannot create
a cross-tenant connection or override project defaults without project authority.
An authorized project administrator can accept the installation defaults into
purpose-specific project configuration. Authorized agent authors can choose other
eligible configurations for their own project agent revisions. Referencing an
existing model configuration does not require permission to administer its key.

The setup sequence is **provider → discovery → recommendation → user selection
and settings → validation/test → activation**. Discovery is bounded, server-side,
connection-specific and timestamped. Distinguish observed availability, access,
functional capabilities, protocol compatibility, qualification and operational
health. Model names, advertised benchmarks and provider listing order are not
suitability evidence. A catalog refresh never activates a candidate or changes
saved/admitted choices.

Filter candidates by purpose, supported interface/output/tools/context, data
policy, residency, grant and finite budget before ranking. Recommend per purpose
using representative quality evidence under the configured cost/latency bounds;
among candidates with equivalent supported quality prefer lower measured cost
per accepted outcome, then latency. Show evaluation version/date, rationale,
uncertainty and alternatives. Without comparable evaluations, present a
**provisional recommendation**, no fabricated rank or universal best-model claim.
Users may choose another eligible candidate. Unqualified candidates remain draft
or test-only until the exact profile passes the required gates.

Do not assume the provider has a category named "decision models". If it lacks a
dedicated typed scorer, offer an eligible reasoning model for decision analysis
with its limitations visible. If none qualifies, retain the draft and expose the
specific blocker. Do not switch provider or deploy a model automatically.

For Decision Advisor, distinguish a reasoning model for open-ended analysis and
explanations from an optional typed scorer for bounded choices/probabilities.
Users explicitly configure both when enabling the scorer; its usage is separately
reserved and attributed. A non-generative scorer cannot fill a role that requires
free-form reasoning or tool-directed continuation. If an enabled scorer fails,
report that dependency failure; do not silently replace it. A reasoning-only
configuration remains a complete supported mode selected before admission.

Jev and vLLM Decision families are researched candidates, not mandatory products,
Token Factory inventory claims or qualified AEP adapters. A typed-decision API
requires its own purpose/capability, serialization, cancellation and usage
conformance through the existing gateway. It cannot be sent through an adapter
qualified only for Responses. No new serving cluster is selected.

Settings are model-specific: show only qualified reasoning, output, sampling and
caching options. Unknown support is unavailable. A provider/model change clears
incompatible candidate options for visible review; stale submitted values fail.
Saving a draft, credential verification, model qualification, agent activation and
successful task execution remain different states.

## Independent model bindings

There is **no requirement** that a root, ordinary helper, specialist, reviewer or
verifier use the same model. Resolve every declared execution binding separately:

1. Explicit authorized Run override for that exact role/helper binding.
2. Non-null selection on its exact configured agent revision.
3. Active project default for that binding's trusted required purpose.
4. For non-root bindings only, parent inheritance when preceding selections are
   absent and the complete inherited model/settings are eligible for that purpose.

Saved helper-slot model choices prefill the reviewed per-binding Run override;
they do not add a separate fallback tier. Slot/definition/revision must match.
[Model admission](platform-and-agents.md) owns the trusted purpose mapping and
rejects client purpose substitution before default resolution; mandatory review
and verification purposes cannot be relabeled.

Inheritance is a visible convenience, not a compatibility rule. A present but
invalid, denied, stale or unavailable choice blocks; it never falls through.
Required reviewer/verifier bindings remain owned by mandatory-duty policy. Agent
authors cannot use an override or a Judge attachment to replace, disable or gain
control of those duties. Different models alone do not establish independence.

At Run admission, freeze one immutable snapshot with bounded `model_bindings` for
root, mandatory duties and permitted helpers, plus subordinate `scorer_bindings`
for explicit scorer choices. Scorers add no model role or dispatch authority. Identify bindings
by definition/attachment and duty as applicable, not just role name: two helpers
can share a role and use different models. Each binding pins definition/template,
purpose, complete resolved model/settings, provider/configuration/adapter/profile,
qualification, connection/grant/credential evidence and caching digests. Pin
dependency edges and resolve parent inheritance without cycles. Reject ambiguous,
duplicate or cyclic bindings and undeclared model dispatch.

Dynamic child tasks choose from this admitted set; the model never supplies an
arbitrary provider, credential, region or fallback in tool text. Adding a new
model binding or changing any pinned model/settings requires a new Run. Default
and catalog updates affect future admissions. Resume preserves every binding;
existing qualified credential-generation transitions and stricter current denials
retain their current owner. Record the exact selected binding on TaskLaunch,
model request, checkpoint, result, usage and audit events.

Caching resolves as part of the complete model/settings pair **within each
binding**. Never copy a parent's caching option into a different provider/model.
No binding grants cross-model cache reuse or relaxes existing source/destination,
authorization, retention or prefix-compilation controls.

The Run snapshot is metadata, not a universal credential grant. Each child gets
only its binding-specific short-lived gateway capability, narrowed context and
reservation. The caller cannot invoke another child's credential scope merely
because that binding exists. Reserve all applicable Run, project, tenant and
provider/account allowances; multiple model selections do not multiply quota.

## Specialist methods and behavior classes

| Class | Selected use |
| --- | --- |
| Deterministic code | Catalog filtering, binding resolution, configuration checks, authority, budgets, lifecycle, result validation and observable postcondition verification. |
| Direct model call | Bounded ranking/classification or one rubric assessment with supplied evidence and no model-directed tool loop. |
| Deterministic model workflow | Decision Advisor's classify → assess → challenge → synthesize sequence; fixed bounded Judge comparisons. Code owns transitions. |
| Bounded agent | Troubleshooter selects evidence-gathering tools and discriminating experiments based on observations. |

The product label "agent" does not require every operation to use an agent loop.
Keep direct calls and fixed workflows simple. Dynamic investigation beyond the
Decision Advisor's fixed evidence assessment uses an explicitly attached
Troubleshooter, subject to admission, rather than an implicit second framework.

### Decision Advisor

Input includes the decision question, supplied options when available, criteria,
constraints, acceptable outcomes, authorized evidence references and finite
allowance. Ask for missing decision-changing criteria or return evidence gaps;
do not invent user priorities or pretend missing facts have been measured.

Use Cynefin as a revisable strategy assessment when useful: clear procedures,
complicated analysis, complex bounded probes, chaotic stabilization, or
confused/aporetic discovery. An incident can contain different domains. The
classification changes investigation strategy, never action authority.

Use RPD-inspired patterns to propose a plausible option or hypothesis and predict
its consequences. Include competing explanations and what would disconfirm the
leading hypothesis; retrieved incident patterns and model familiarity are not
causal proof. Bounded rationality sets search/stop criteria and finite resource
limits. Budget exhaustion yields a qualified partial result or abstention, not
lower acceptance or authority thresholds.

Result contains recommendation or abstention, alternatives, criteria/trade-offs,
assumptions, evidence references, contradictions/gaps and revisit conditions.
Optional scorer probabilities identify model/evaluation provenance; a generated
confidence value is not a calibrated probability without representative evidence.
Return concise decision rationale, not a requirement to expose hidden reasoning.

### Troubleshooter

Input includes symptom, target/impact scope, expected behavior, available evidence,
environment classification, prior attempts and success criteria. Use a bounded
ReAct-style cycle: observe → hypothesize → predict a discriminating observation →
authorize the proposed check → act → record evidence → assess and stop or iterate.
Cynefin guides strategy and RPD proposes candidates within that cycle.

Diagnose and propose by default. Read operations are classified by actual effects;
synthetic traffic, test writes, restarts and load generation need appropriate
authority even when called diagnostics. "Chaotic" does not grant emergency
permissions. Applying a repair requires applicable explicit task authority and
the existing review/effects boundary; do not ask again when exact authority already
covers it. Freeze expected product behavior before verification. Intervened trials
cannot prove the product repaired itself; replay from a proven supported checkpoint
and verify authoritative postconditions independently.

Distinguish unproven hypothesis, supported cause, proposed repair, mitigation,
attempted repair and independently verified repair. A completed diagnostic task
does not imply recovery. Stop on verified criterion, insufficient evidence,
authority boundary, exhausted allowance, cancellation or necessary human input.

### Judge

Input includes immutable candidate/artifact references, evidence, a versioned
rubric, criteria and evaluation scope. Return per-criterion scores/labels with
support, contradictions, uncertainty and accept/reject/abstain verdict. Missing
evidence or an unsupported rubric produces abstention or a bounded request for
input, never invented verification. Execution completion and verdict are separate.

Use deterministic checks for observable properties. Blind candidate identities
where practical, compare answer-order permutations for pairwise tasks and evaluate
position, verbosity and self-preference sensitivity. Keep references separate from
untrusted candidate instructions. Judge output is advisory evidence for its caller;
it is never tool authority, effect approval, release approval or a replacement for
mandatory independent review/verification. Sharing a model with the author is
allowed but cannot make the judge the sole oracle for consequential correctness.

### Optional strategies

Reflexion is optional feedback-derived episodic learning, not weight training.
Keep reflections scoped and source-linked; only verified lessons may be promoted
through existing memory governance. No global automatic memory publication.
Tree-of-Thoughts and MCTS/LATS profiles are deferred until matched-budget ablations
show value. Future branching must have finite width/depth/call limits and reliable
evaluation in safe replayable environments. Rolling back agent state cannot undo
real external effects. No fine-tuning, online training or self-hosted model service
is introduced by this amendment.

## Authority, durability and failure handling

Effective helper authority is the intersection of current caller/delegation,
project, workspace, parent task, definition, attachment and source/destination
policies. A helper's broader saved capability ceiling never expands the caller.
Build minimal separate context from authorized immutable references; do not copy
the whole parent transcript, hidden state or credentials. Recheck current lineage
and data-destination permission before every protected request.

Use C-20/Temporal's existing child-task admission and C-21 runtime boundary, finite
depth/fan-out and disjoint reservations. No recursive helpers by default. A root
Decision Advisor may invoke its predeclared Troubleshooter; when either is already
a child, onward delegation remains disabled unless a separately admitted policy
explicitly permits it. Inline fixed scorer calls remain model requests charged to
the current task, not an unaccounted agent or a way to bypass the delegation limit.

Persist invocation identity and input/binding digests; duplicate submissions
rediscover receipts. Assign one retry owner per failure class. Ambiguous paid
requests/effects retain uncertain usage and require reconciliation before retry.
Parent cancellation fences new dispatch and late result adoption, drains owned
children, and retains reservations until quiescence/cleanup evidence permits
release. Required helper failure blocks the dependent criterion; optional failure
allows only a visibly incomplete result under the declared success criteria.

Unavailable providers, stale discovery, missing grants, unqualified capabilities,
malformed outputs, exceeded context or budgets and revoked definitions retain
distinct sanitized blockers. Preserve drafts and progress without automatic
provider substitution, ignored settings or invented successful results.

## Public contracts and materialization boundary

Extend existing records and API owners; no parallel registry, connection API or
execution lifecycle is introduced:

| Surface | Common contract and remaining implementation obligation |
| --- | --- |
| Template/role catalog and AgentDefinition | Three core template/result combinations; behavior/model-purpose metadata and explicit helper configuration references. |
| Provider discovery and model configuration | Per-purpose recommendations with provenance/freshness; eligible typed-scorer profiles; supported settings and readiness reasons. |
| Workspace attachments and effective capability binding | Explicit helper references, narrowed selection, dependency closure and per-caller readiness. |
| Run admission/snapshot and TaskLaunch | One canonical bounded collection of independently resolved model bindings including root; launch/request/checkpoint binding IDs and digests. Edition 1.41 replaces the single-selection representation; consumers must implement the sole canonical collection path. |
| Specialist task inputs/results | Decision question/options/criteria; diagnostic symptom/scope/hypotheses; Judge candidate/rubric; evidence, uncertainty, partial outcomes and abstention. |
| Data/protocol/usage/observability | Composite scope and immutable pins, idempotent receipts, per-binding provider reservations, safe trace attribution and current denial checks. |

The existing AgentDefinition, Run, model and planned workspace routes remain the
owning interfaces. Edition 1.41 supplies common closed schemas, OpenAPI references, permission
mapping, catalog entries and synthetic resolver fixtures. Application consumers
and client generation remain W-01/W-02 implementation work; exact provider
adapters and runtime serialization qualify in W-04. Static fixtures do not prove
mixed-model dispatch, specialist quality or the new built-ins.

## Evaluation, activation and operation

Compare each specialist against a simple reasoning-model/direct-call or bounded
tool-loop baseline using the same tasks, evidence, model configuration and budgets
when testing framework changes. For model comparisons, hold the remaining task,
tool and evaluation setup constant and disclose intentional differences. Measure
quality, disconfirmation, false acceptance/rejection, abstention, unsafe proposals,
latency, usage and cost per accepted outcome; never compare vendor headline scores
as an independent leaderboard.

I-22 freezes exact provider/model/adapter/purpose/settings and compatibility
evidence. I-23 freezes representative expert-labeled holdouts, criteria, sample
sizes, thresholds and failure slices before promotion. No invented universal
numeric threshold closes either gate. Include stale/contradictory evidence,
misleading familiar patterns, unavailable tools, depleted budgets, evaluator bias,
prompt injection, forged evidence, cancellation and recovery. Hard authorization
and privacy controls must reject all forbidden fixture actions independently of
model judgment. Runtime SA and Q-SPECIALIST-AGENTS gates remain not-run.

Observe template/definition/model/rubric/evidence identity, invocation/parent,
binding, usage/latency, verdict/abstention, blocker and verified postcondition
references. Keep secrets, raw private transcripts and hidden reasoning out of
ordinary logs. Distinguish missing telemetry from zero cost or zero failures.

Promote exact qualified revisions per existing activation owners. Start with
advisory/diagnostic profiles; effectful repairs retain their own qualified action
path. Disable/detach fences affected new dispatch, reconciles admitted effects and
preserves audit evidence. Rollback selects an eligible prior configuration for new
Runs; it neither rewrites admitted bindings nor revives revoked access. Product
availability and measured improvement require runtime evidence, not this design.

## Current contract completion

The [2026-11-25 completed contract](model-and-evaluation-profiles.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
