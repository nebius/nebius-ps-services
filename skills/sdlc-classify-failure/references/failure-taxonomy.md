# Agentic SDLC Failure Taxonomy

## Current-contract execution after an unresolved incident

An explicit root decision may authorize a fresh, immutable execution generation
for the same slice and issue through Worktree's current-contract recovery owner.
The typed `CURRENT_CONTRACT_REVALIDATION` authority is separate from historical
causal classification: it preserves the diagnosis, failed evidence, suspended
parents, invalidations and lifetime attempt count. It does not make an unknown
cause proven or enable ordinary unknown-cause repair.

Admission verifies current specifications, source membership, dependencies,
reviewed helpers and stopped writers before charging the existing issue. A new
locked corrective plan must preserve the original task and combined acceptance
checks. Ordinary worker and wave producers provide fresh proof; completion
independently verifies their receipts and records `current_contract_verified`.
Normal delivery gates and suspended repair obligations remain pending until
their owners complete them. See the internal recovery contract in
`worktree/references/unresolved-recovery.md`.

Blocked-worker capture requires canonical `basis` bound to the selected
assignment and result before publication. For an older immutable TEST capture
missing only that key, follow the counted
[worker binding correction](worker-binding-correction.md) owner. The ordinary
caller classification inherits pending surfaces and adds its own rows; neither
correction nor restoration drops the original rows or resets repair allowances.
The original test-preparation refusal and later product verification stay distinct.

## Reviewed helper continuation

An in-place skill installation changes execution inputs, not product acceptance.
Retain failed and interrupted operations and route their proven causes normally.
At quiescence, a reviewed helper-only correction may use normal basis settlement
and an explicit immutable continuation to retain independently proven unaffected
gate evidence. No whole-project restart or versioned runtime is required.

The initial `phase-state-validation` rule is intentionally bounded: exact original
phase source to repaired source differs only by the canonical token expression;
every other changed helper belongs to the reviewed continuation implementation or
support contract. The original failed fields and archived next owner bind the
affected surface. Actual fresh checkpoint publication, with the active repair
pointer retained, must succeed before the producer records a proof. A pure
validator test cannot replace a publication oracle.

The coordinator-only `prepare-helper-continuation` action takes run, execution,
dispatch and a private JSON reference to the bounded review. Its result is a
`{reference, sha256}` proof reference. `complete --helper-continuation` consumes
that reference under normal project, execution and repair locks. Review and
reference digests identify exact raw file bytes; immutable execution basis and
phase publication identities retain their owning canonical digest formats.

Completion stores the proof before advancing control. A cursor retains original
gate references separately from newly completed gate IDs; its logical position
is their combined length. Reads, replay, later failure archival and route refresh
verify the admitted proof. Changed route policy conservatively resets progress
while retaining historical receipts. Unknown helper changes cannot use this rule.
Counters, original task receipts, complete invalidation inventory and ordered
fresh assessments remain mandatory.

## Completion outcomes

Repair completion distinguishes `failed_same_blocker` (verification demonstrates
that the original blocker remains) from SDLC helper-only `failed_verification`
(a proven introduced regression prevented the original oracle from running).
The latter requires Worktree's exact immutable qualification proof, including a
new blocked receipt, stopped writer, unchanged candidate and no acceptance
reservation. Both retain the issue's spent attempt and require new diagnosis
before retry; neither resumes a suspended parent. The new result grants no
additional issue allowance and does not extend standalone Troubleshoot semantics.

Classify the root cause before retrying. Route to the earliest SDLC phase that
can fix the cause.

| Class | Meaning | Route |
| --- | --- | --- |
| SPEC_GAP | Requirements are missing, ambiguous, contradictory, or not testable. | sdlc-create-requirements |
| CONTEXT_GAP | Vendor, internal, codebase, or test context is missing or unverifiable. | sdlc-gather-context |
| DESIGN_DEFECT | Positive causal evidence proves the accepted requirement cannot be satisfied without changing a system contract. | design admission gate, then sdlc-create-design |
| PLAN_DEFECT | Locked plan is stale, incomplete, unsafe, or inconsistent with design. | sdlc-create-plan |
| EXECUTION_PREPARATION_DEFECT | Plan parsing, dependency scheduling, or private integration preparation failed before workers started. | sdlc-prepare-execution or sdlc-create-plan |
| WORKTREE_CONFLICT | A registered project, integration, or worker checkout is dirty, moved, divergent, foreign, or has the wrong Git identity. | owning execution phase; preserve resources |
| REPLAN_REQUIRED | Write ownership, plan digest, source shape, or product truth changed after preparation. | sdlc-create-plan after preserving active execution evidence |
| TEST_DEFECT | Test expectation, fixture, harness, or assertion is wrong. | sdlc-tdd; typed worker-owned test source uses candidate_test_repair; baseline tests use guarded test_revision |
| IMPLEMENTATION_DEFECT | Production code violates an accepted invariant inside an existing implementation boundary. | active task: sdlc-implement-plan; integrated failed or completed waves: corrective sdlc-create-plan |
| INTEGRATION_CONFLICT | Ordered worker integration cannot merge or its recorded ancestry/result identity is invalid. | sdlc-implement-plan; do not rewrite worker history |
| CLEANUP_BLOCKED | A worker or integration resource cannot be proven clean, reachable, and registered for non-force removal. | owning execution phase or human input |
| PROMOTION_BLOCKED | Project or integration identity/evidence drift prevents exact ff-only promotion. | sdlc-commit or responsible earlier phase |
| PROMOTION_FAILED | Fast-forward promotion ran but exact target equality could not be proven. | sdlc-commit and human input |
| WORKFLOW_UPGRADE_REQUIRED | Private execution uses a retired `agentic-sdlc/execution-coordinator-v1` through `v7` schema or shared coordinator v1/v2, including a completed record; or an unfinished run lacks its required accepted objective binding. | stop without mutation and start a new `workflow/execution-coordinator-v3` or objective-bound run |
| VALIDATION_DEFECT | A mechanical artifact, syntax, lint, type, import, config, dependency, or build check fails. | unprepared: exact supported authoring phase; prepared: sdlc-validate-codes |
| EVALUATION_DEFECT | The evaluator or evaluation harness is proven wrong, or the observed acceptance failure still lacks a proven owner. | proven evaluator defect: sdlc-evaluate; ambiguous cause: troubleshoot exactly once |
| UAT_DEFECT | Cross-feature or product-level acceptance fails. | classify to responsible phase |
| DOCUMENTATION_DRIFT | Project-facing documentation, examples, changelog, or requirement/design traceability no longer matches the accepted implementation and evidence. | sdlc-update-documents, then align before sealing; sealed/promoted/completed execution starts a corrective run through sdlc-create-plan |
| PR_HEAD_DRIFT | The local, remote, promoted, reviewed, or authorized PR head identities disagree after promotion. | stop without push/overwrite/merge and require human ownership input before sdlc-start |
| ENVIRONMENT_DEFECT | Tooling, dependency, auth, service, or local environment blocks proof. | active implementation: counted existing-task recovery; deferred acceptance: counted same-tree retry; completed waves: unchanged gate recovery; otherwise stop for setup or human input |
| POLICY_BLOCK | Safety policy, branch policy, hook, or explicit guardrail blocks action. | human input or safer workflow |
| HUMAN_INPUT_REQUIRED | A product, priority, credential, access, or approval decision is human-owned. | stop and ask |
| UNKNOWN_DEFECT | Evidence is insufficient, missing, contradictory, or unresolved. | stop with exact missing evidence; never infer design |

Do not collapse all failures into implementation. Preserve the evidence path and
retry count for the responsible phase.

For an exact stopped worker, `capture-candidate-test-failure` derives eligibility
from one to 32 changed/new test source files within its immutable write claims.
It rejects frozen acceptance harnesses, declared inputs, specifications,
configuration, instructions, shared fixtures, deletions, mode changes and stale
helpers. The diagnosis must name exactly those files and prove the test cause.
The resulting `TEST_DEFECT` routes to `sdlc-tdd` with `candidate_test_repair`;
ordinary counted fresh-worker recovery performs only that correction. Recheck
the frozen proof at event, classification, dispatch, recovery authorization and
claim. Ongoing heartbeat/repair observation remains historical after legitimate
edits. Invalidate validation, tests, evaluation, documentation, alignment and
commit, preserving all inherited obligations without adding baseline-revision
plan/preparation invalidations. No arbitrary file-name or caller-boolean
exemption exists; absent typed proof, the original baseline route remains.

`capture-reviewed-worker-failure` admits only a proven `VALIDATION_DEFECT`
through the existing exact helper review and stopped-context owner. Both typed
captures append `agentic-sdlc/stopped-failure-v1` evidence and bind the selected
old assignment, receipt, candidate and basis. Their event `stopped_failure`
reference grants diagnostic intake only. Generic capture rejects those aliases;
historical replay cannot launch a worker or approve a helper change. Inputs are
screened and bounded to 64 KiB; proof and new frame/control writes use the exact
4 MiB serialized bound. The shared 16-frame suspension capacity is independent
of ten attempts per issue. Missing-owner bootstrap follows the shared
continuation policy with truthful source/install/dispatch chronology.

For lifecycle `unprepared`, a proven `VALIDATION_DEFECT` routes only to the
event's exact canonical phase: `sdlc-create-requirements`, `sdlc-gather-context`,
`sdlc-create-design`, `sdlc-auto-steering`, `sdlc-create-plan` or
`sdlc-prepare-execution`. The corrective mode is `phase_artifact_repair`;
unsupported or post-execution phase names stop. A counted localized dispatch
repairs the artifact and reruns its original check without manufacturing a
locked plan, integration checkout or basis. A candidate formatting failure is
not positive evidence of an architectural `DESIGN_DEFECT`; its stricter gate
and canonical publication ownership remain unchanged. Other lifecycles retain
their existing validation route, and uncertain causes still require diagnosis.

Lifecycle `prepared` also covers the first `wave-prepare` refusal in
`sdlc-implement-plan` after TDD is sealed but before any wave or task allocation.
Its proven `VALIDATION_DEFECT` retains the ordinary validation route and counted
localized repair. The dispatch evidence reference must name a private
`context/` record with schema `agentic-sdlc/initial-wave-helper-review-v1`;
the event binds its digest as `initial_wave_review` and the original failed
operation digest as `failed_operation`. The review binds the exact execution,
first wave, integration HEAD, coordinator, selected immutable basis and plan,
the complete helper-only delta, and passing counterfactual, regression, code,
security and alignment evidence. The operation record uses
`agentic-sdlc/initial-wave-operation-failure-v1` and retains the exact owner argv,
exit 1 and digest-bound original `REPLAN_REQUIRED` result; do not invent a
process receipt or re-execute merely to create historical evidence.

This exception requires current native/factory authority, global writer and
runtime quiescence, exact clean Git identity, unchanged phase fingerprints,
entirely planned waves, and no assignments, reservations, wave journals,
worker worktrees, results or native launch history. Unreviewed helper drift or
any objective/specification/program/plan/authority change rejects before charge.
Admission grants diagnostic repair only. After the counted repair, ordinary
exact-plan `prepare` replay appends the new immutable helper basis while
preserving the TDD seal and execution records; rerun the original `wave-prepare`
and all existing gates. Old bases and receipts remain immutable. The existing
unsealed initial-TDD guard and the ten-attempt lifetime budget are unchanged.

Lifecycle `prelaunch` covers a proven helper source defect while the sole
allocated task in an active software factory is assigned at attempt zero and
has never been dispatched.
Only typed `capture-prelaunch-failure` may bind that lifecycle. It consumes an
exact clean owner context, reviewed helper-only delta, and a source-review
finding explicitly distinguished from an executed failure. Route it as a
localized `VALIDATION_DEFECT`, retain all existing counts and invalidations,
and use `authorize-prelaunch-upgrade` for append-only assignment adoption.
Generic capture, fake blocked receipts, capacity inflation and task resets are
not substitutes. Successful completion requires the ordinary first arm and
native claim on the reviewed assignment, retained in immutable completion proof
and reverified on replay; product acceptance remains separate.

Lifecycle `between_waves` describes a coordinator preparation failure after
sealed worker history and before the next wave allocates resources. Its exact
routes are `wave-prepare` with `VALIDATION_DEFECT` from `sdlc-implement-plan` or
`sdlc-prepare-execution`, and `prepare-project-selection` with
`WORKTREE_CONFLICT` only from `sdlc-prepare-execution`. The latter corrects a
caller that supplied the integration checkout instead of the recorded selected
project; it returns to `sdlc-prepare-execution`. Other combinations remain
invalid. New caller dispatch also requires that exact selected classification
and preparation route, no corrective mode, and localized remedy scale; a later
diagnosis cannot use this exception to dispatch another owner. Both routes use
ordinary counted localized repair; validation retains
its `sdlc-validate-codes` owner. At event creation and new dispatch, the owner verifies the bound native
coordinator, live integration commit, current complete fingerprints and basis,
quiescent historical waves with retained termination evidence, an unallocated
planned next wave, and released runtime/evaluator ownership. Historical
assignments remain immutable; they are neither active workers nor initial TDD
drafts. A distinct issue suspends the existing pending repair through the same
ledger, preserving every count and invalidation. Replay of an existing event or
dispatch remains historical and grants no new effect authority.

Lifecycle `revision_replanning` covers the bounded duplicate-criterion refusal
from canonical `replan-future` after a sealed test, design or validation revision,
before its replacement wave is admitted. Only typed `capture-replan-failure`
may claim it. Exact failed command, four immutable plan/sidecar hashes, a
reproduced acceptance-policy rejection, stopped retained writers, current
integration/plan/basis and a pending revision repair are mandatory. Live work,
unsealed or advanced revisions, changed evidence and unreviewed helpers reject
before publication or charge. An exact reviewed helper delta grants diagnostic
intake, never execution or basis adoption. `plan` is PLAN_DEFECT; `owner-gap` is
VALIDATION_DEFECT. Both route to planning with existing inherited invalidations
and independent lifetime counts. Preserve the failed plan; use the normal
replanning owner for the corrected version and every subsequent gate.
The separately discriminated resource-review observation binds an actual failed
`workflow_resource_scopes.verify` preflight as `resource-scopes-verify`, not a
fictional `replan-future` invocation. Its failed wrapper is inert evidence.
Require both immutable plans, locks, acceptance/validation/resource sidecars and
every referenced isolation proof and source copy under bounded private paths.
Reproduce the exact `RESOURCE_SCOPE_INVALID` result only with the canonical pure
verifier. Missing, extra, altered or unsafe evidence denies intake. Never execute
retained caller code. The predecessor must match the sealed revision's plan.
Exact planned future waves may coexist with superseded history only with zero
attempts and no assignment, result, worktree or resource effects. Freeze their
complete definitions; current intake/dispatch rechecks the snapshot, while
historical replay verifies its admitted immutable content after normal replanning.
All retained-writer, global quiescence, helper-review and parent-budget guards
remain mandatory. This variant grants no resource or corrected-plan admission.
If an earlier `prepared` plan event was recorded but never dispatched, an
owner-gap completion may restore only the sealed revision's exact pending parent.
The immutable resumption binds both events, the reproduced refusal, fingerprints
and revision authority. A counted or unrelated interruption rejects. The original
plan event remains unchanged and unresolved; correcting it still consumes its
separate attempt and requires normal replanning verification.

`capture-replan-failure --kind draft-format` also admits one narrowly typed
MD012 refusal in an unlocked replacement plan after a completed-test revision
has sealed an integrated candidate. This is `VALIDATION_DEFECT`, operation
`markdownlint-plan-draft`, routed to `sdlc-create-plan` / `revision_plan_repair`.
It requires the exact current planning checkpoint, clean sealed HEAD, immutable
selected basis, retained completed-test history and pending TEST parent,
with no live writer, evaluator, composition or resource lease. The ordinary
retired-wave routes are unchanged. If installation makes only helper identities
stale, the existing `agentic-sdlc/replan-helper-review-v1` contract may authorize
diagnostic intake: bind the selected basis SHA, exact sealed SHA, execution and
complete before/after helper delta, with passing code/security reviews and
bounded passing checks. The canonical helper-delta reader requires every
non-identity field to remain equal. Missing, changed or unreviewed deltas reject.
This preserves the selected basis and grants no helper adoption, execution or
gate credit. With no delta, ordinary full current-basis verification still applies
and an unnecessary review rejects. Fresh distinct-plan replanning settles the
installed helper closure after the counted draft correction, never a low-level
basis setter or fictitious same-plan adoption.

Historical resumption of this immutable event authenticates the exact recorded
completed-test prefix against the current selected history. Later seals do not
invalidate the earlier event or acquire qualification through its replay.
Current continuation still verifies every selected seal against the complete
published inventory; missing, altered or reordered historical records reject.

The private `agentic-sdlc/replan-draft-format-observation-v1` contains
`draft_path`, `preimage`, `config`, `command_evidence`, `line`, and
`output_provenance: retained-combined-diagnostic`. Each artifact reference is
exactly `{reference, sha256}` under `context/`, using its raw file SHA-256.
The command evidence retains `argv`, `cwd`, integer exit code 1 and the single
MD012 diagnostic in its `stdout`/`stderr` fields. Those historical fields may
describe combined observed output; they do not establish separately captured
original streams or launch timing. The exact command is absolute `markdownlint
--config CONFIG DRAFT`, from the run's canonical logical project, using the retained current
configuration with the default multiple-blank rule enabled. No caller command
is executed by intake.

Only one extra empty line in new prose before the unique `## Task Graph` boundary
is eligible. The entire original task graph tail and both original acceptance
and validation sidecars remain byte-identical. The admitted predecessor and its
lock remain unchanged; the new draft has no lock. Capture, classification and
dispatch recheck this preimage. A distinct issue is charged only at dispatch,
using the existing lifetime, time, suspension and LIFO accounting.
Plans with resource-scope or candidate-preservation sidecars are outside this
route. Both predecessor and draft must lack them, including at completion;
adding one while the repair is pending denies completion.

Success requires a private `agentic-sdlc/replan-draft-format-verification-v1`
record containing `observation_sha256`, `corrected` and `command_evidence`.
Its filename is the canonical `workflow_state.digest(record)` plus `.json`;
the two artifact references use the same raw-hash format as intake. The retained
corrected copy and current unlocked draft must equal the exact one-line deletion
computed from the original preimage. The fresh command evidence must retain the
same full argv/cwd, integer exit 0 and empty stdout/stderr, while current checker,
configuration, checkpoint, seal, sidecars and parent remain unchanged. The
same exact helper review and selected old basis must remain valid when that
diagnostic-only route was used. The coordinator must actually rerun the original
lint and retain its output; this
reader validates the recorded command and content binding, not an independent
native-process transcript. Historical completion replay rechecks the immutable
verification bytes without reopening the current draft. Success only restores
the TEST parent. Normal locking, replanning and all original validation and
acceptance obligations still apply; no acceptance or gate credit is transferred.

Lifecycle `source_revision_pending` admits a private draft only by typed
`capture-pending-source-failure`, with an immediate active SPEC repair and a
clean, unpublished source revision. The immutable observation binds the private
design candidate, canonical failed Markdown invocation and MD013-only result.
`draft-format` routes to `sdlc-create-design` in `revision_draft_repair` mode;
`owner-gap` routes to `sdlc-validate-codes` in `pending_source_owner_repair` mode.
Both are counted localized validation repairs with no new invalidations; all
parent obligations remain. Generic capture cannot claim this lifecycle.
Recheck the pending Worktree proof and exact parent suspension at capture,
classification and dispatch. Historical reads grant no current authority.
The checker digest records capture-time bytes and is rechecked for live admission;
it does not attest to the bytes used by the earlier invocation. Historical reads
retain that recorded identity without requiring today's checker to match.
Preserve the failed draft, correct a separate private candidate and complete
the child before original SPEC publication or sealing. Changed source, broader
formatting/semantic corrections and other revision kinds are not admitted.
Reviewed helper drift grants diagnostic intake only; Worktree's counted
`adopt-pending-source-helpers` appends a verified receipt without rewriting the
original prepare, basis, assignment or repair history. Bootstrap chronology is
source-first and explicit, with the first repaired intake charged before adoption
or draft retry. Existing ten-attempt issue, context and byte limits remain.

After source authoring and paired publication, typed
`capture-authored-source-failure` admits only the missing maintained-provenance
amendment owner. It derives original prepare, exact authored inputs/publication,
reviewed helper delta and immediate SPEC lineage from Worktree. Bind the original
failed invocation/report and complete reported tool-input identities; compare
those inputs and authored bytes at capture, classification and dispatch. The
proven validation cause routes to `sdlc-validate-codes`, localized
`source_amendment_repair`, with no new invalidations or worker authority.

`prepared_authored_source_authority` admits the exact counted immutable child.
Worktree appends one amendment without changing preparation, basis or publication.
Restore SPEC before applying only the derived digest changes and manifest move.
`verify_authored_source_validation` requires a fresh successful invocation/report,
the same command except result path, unchanged checker inputs and every current
reported byte. Its inventory may remove only the obsolete new-manifest location.
The result is bounded evidence for the ordinary seal, never an execution grant.
Retain failed reports, all parents and lifetime counts. Historical proof/replay
does not compare historical inputs to later source or grant mutation authority.

Lifecycle `post_source_revision` is limited to a sealed source revision with
only superseded waves, no active worker or future allocation, and the immediate
original SPEC repair still pending. Typed `capture-post-source-failure` binds
the actual canonical `steering-inputs` inventory refusal, immutable seal/carry,
current objective/pair/program/integration, retained native termination evidence,
and the historical locked plan/basis. Generic capture cannot claim this stage.
Both `owner-gap` and `inventory-capacity` are proven `VALIDATION_DEFECT` causes
routed to `sdlc-auto-steering`, localized `post_source_validation_repair`, with
no new invalidations. They remain separate lifetime issues; preserve the exact
parent suspension, every obligation, counts and remaining allowance.

The observation's readiness digest records capture-time identity or its sealed
preimage; it does not attest to the earlier invocation's helper bytes. The live
context rechecks the exact reviewed current closure at capture, classification
and dispatch. Historical reads verify immutable provenance without demanding
today's helpers or granting current execution authority. Reviewed helper drift
does not adopt a basis, publish readiness or admit a worker. The ordinary
readiness owner must inventory every input within its 4096-file and independent
4096-entry traversal limits; private records retain their 4 MiB bound. Never
prune retained failure history to fit. Source-first bootstrap chronology stays
explicit, with the missing owner charged by the first repaired intake, and the
capacity cause charged before the original readiness retry. Shared repair time
is attributed once. Restore SPEC through normal completion; fresh planning and
worker admission still require their own current evidence.

An `active_task` mechanical baseline formatting defect remains
`VALIDATION_DEFECT`, routed to `sdlc-validate-codes` with no corrective mode.
The private `prepared_validation_authority` reader requires a proven or
high-confidence classification, exact immutable localized dispatch and blocked
worker receipt. Active admission also verifies the pending repair's lineage,
stop trigger, deadline and remaining issue budget; historical replay grants no
mutation authority. Worktree owns the distinct guarded validation revision for
one to 32 tracked baseline Python files outside worker claims, exact formatter
and configuration review, unchanged semantics/comments/modes/criteria, and
preserved failed candidates. Protected harnesses, specifications and instructions
stay excluded. Helper-only adoption cannot rewrite the original basis or task.
The sealed revision permits fresh planning/basis and acceptance; it does not
convert formatting into a test defect or grant broader implementation claims.
An explicitly reviewed local-import-order correction retains this classification,
with unchanged import contents, all other AST/comment structure and exact TDD
import-effects evidence. When allocated task and criterion identities must remain,
the separate same-task baseline owner requires stopped, uncommitted, unadmitted
candidates with clean indexes and disjoint baseline paths. Its exact commit and
assignment lineage preserve current and suspended repair histories; publication
does not complete a repair or authorize recovery. See the
[validation revision contract](../../worktree/references/validation-revision.md).

The canonical `diagnosis-v3` result `plan_defect` maps to `PLAN_DEFECT`.
Require the full causal chain, bounded plan target, counterfactual, affected
files, evidence and original oracle with proven or high-confidence support.
For an integrated command failure, counted localized admission authorizes the
existing failed-wave transition and reviewed plan revision. It does not
authorize rewriting tests, acceptance criteria or failed producer receipts.

The canonical `diagnosis-v3` result `validation_defect` maps to
`VALIDATION_DEFECT`, including the required diagnosis after a failed direct
repair. Require proven or high-confidence causality, structured divergence and
causal proof, a bounded repair target, affected files and the original regression
check. The existing phase selection, counted dispatch and ceilings apply; a
diagnosis does not erase the first failure or grant architectural authority.
Retired active diagnosis records are rejected without conversion, including
diagnoses reached through older classifications. Validate reference identifiers
before lookup and bind diagnosis evidence to its event, execution and active
blocker before control operations. Rejected dispatch or completion requests do
not change counters or append transition intents.

Lifecycle `integrated_wave` preserves the interval between successful task
integration and failed combined validation. A proven localized diagnosis and
counted dispatch authorize execution-owned `wave-fail`; the corrective plan
preserves failed history, and successful correction records a separate
resolution. Never label this interval `active_task` or `waves_completed`.

A proven `ENVIRONMENT_DEFECT` during `active_task` at exactly
`sdlc-implement-plan` now routes through `existing_task_attempt`. Establish an
in-scope remedy and new evidence/hypothesis, then consume a counted localized
repair dispatch before authorizing the shared fresh-worker recovery. Preserve
the blocked receipt and observe termination and runtime release. Rerun the
original failed operation through an authorized mechanism, complete the
assignment's validation and normal task completion, then record the actual
remediation result before completing an interrupted parent's corrective wave. Success requires the existing downstream revalidation
cursor; it does not erase failure history or grant permission. Other active
phases and policy/human blockers gain no authority through that route.

A proven active-task `SPEC_GAP` may enter Worktree's guarded source-input
revision with `requirements_revision` and its counted localized dispatch.
`prepared_source_authority` requires the exact immutable event, proven
`spec_gap` diagnosis, classification, dispatch and blocked worker result.
Historical observation grants no preparation authority. The source owner
preserves the old accepted inputs and candidates, restricts the declared
contract scope, and journals the new manifest/objective lineage; see
[source revision](../../worktree/references/source-revision.md).

When that revision supersedes an unfinished environment assignment,
`pending_verification_obligations` freezes its original immutable repair
context and verification requirements without completing it. The initial
capability covers only `ENVIRONMENT_DEFECT` / `existing_task_attempt`.
Other pending contexts and their invalidations remain unresolved. The source
owner binds the actual replacement assignment and reviewed criteria mapping
after allocation. A carried environment repair cannot complete from prose
or a prior acceptance result: common completion requires the owner's typed
replacement proof for the original operation, preserved criteria, current
acceptance and normal task completion/admission. Store that proof in the
immutable completion and recheck it on replay, including parent resumption.
Missing, changed or partially published carries deny completion. This creates
no new issue allowance, worker authority or completed status for an old task.
If the specification correction adds obligations beyond an older parent's
classification, only an exact sealed source-continuation proof may retain that
broader union across restoration. Freeze the original frames and complete
invalidation references; preserve the old classifications. Embed and recheck
the proof in every affected resumption and final revalidation cursor, including
route refresh and historical replay. The entire union remains pending until
fresh gates pass. A generic broader child still cannot resume its parent.

One distinct initial-plan continuation carries the full obligation union for an
original unprepared `sdlc-prepare-execution` validation parent with
`phase_artifact_repair` and no original invalidations. Its direct child must be
an unprepared `PLAN_DEFECT` with `plan_v_next`, a distinct blocker and exact
counted interruption lineage. Both dispatches are localized. Existing ordinary
completion derives the proof from immutable events, classifications, dispatches,
suspension, successful child completion and the complete invalidation references.
Counted descendant helper repairs are retained without assuming adjacent counts.
Prospective completion is checked before writes and its exact stored form during
resumption. Historical validation never rebuilds authority from today's plan or
candidate. Source, test, replanning and unrelated-child authority are not inferred.
The explicit typed proof grants only obligation continuity; each repair still
requires its own verification. Rejected plans remain failed history, and all
downstream gates remain required. No public publisher or compatibility fallback
is introduced.

A deferred acceptance environment failure at `sdlc-implement-plan` or
`sdlc-uat-tests`, outside `active_task`, may use `acceptance_retry_same_tree`.
Bind `evidence_digests.task_acceptance` to the exact failed receipt or interrupted
operation digest. A counted localized dispatch authorizes one new trial through
`acceptance-resolve --repair-dispatch`; the acceptance owner consumes it, records
actual active time and completes remediation. Preserve the failed trial and
unchanged tree, criteria and checks. This route grants no environment permissions
and cannot waive assertions or final UAT. Interrupted result publication can
replay verified evidence without rerunning checks or charging another dispatch.

After completed waves, an environment block may resolve through private
`record-environment-recovery` only after its exact gate passes on the original
clean integrated commit with unchanged fingerprints. Preserve the immutable
failure and the failed trial outcome. This records observed recovery; it does
not prove a vendor root-cause fix or authorize recovery actions.
Keep the original phase in failure evidence and use its existing canonical
gate surface for invalidation and recovery. An unsupported phase remains
blocked without an executable recovery mode; earlier obligations remain pending.

`troubleshoot` is a conditional diagnostic route, not a happy-path phase. Test,
implementation, specification, evaluator, environment, policy, human, and
design causes that are already proven bypass it. Every troubleshooting result
returns through `sdlc-classify-failure`.

`DESIGN_DEFECT` is narrower than a difficult implementation. It requires a
proven change to architecture topology, component or service responsibility or
boundary, public interface, data ownership or lifecycle, migration behavior,
security boundary, or cross-component workflow. Probable or incomplete
causality cannot authorize redesign.

The alignment gate is owned by `align`. After a source repair changes gate
owner routes, the private `refresh-revalidation-routes` action requires the
exact pending cursor and an evidence reference. It verifies the original repair
authority and unchanged invalidated surfaces, archives the old cursor and
progress, and resets all gates to pending under the current policy. Immutable
evidence and repair budgets remain unchanged. A retry preserves any new gate
progress; this is not a general reset or an alias for retired skill names.

After completed promotion, every required gate selects the same clean promoted
HEAD through the existing strict promotion and cleanup verifier. A coordinator
whose status is `done` must retain exact project, branch, commit and protected
history identities, with the integration checkout and branch removed. Earlier
execution continues to use its integration checkout; incomplete promotion never
selects the promoted target for a non-commit gate. Each gate still needs fresh
owner evidence and current fingerprints, in the required order. A full delivery
check can support the relevant validation gates but does not attest to every
other surface, transfer historical evidence or clear inherited obligations.

## Successive Failure Obligations

A proven suspended validation recurrence uses only the
[typed recurrence owner](suspended-recurrence.md): truthful current operation,
owner-derived ancestor key, fresh diagnosis and the next lifetime attempt. The
immediate parent is suspended normally; older contexts stay immutable. Generic
capture still rejects suspended keys. Completion resumes the immediate parent,
never falsely closes an ancestor or renews diagnostic/repair allowances.

A new failure or diagnosis archives the previous revalidation cursor and its
authorizing context before replacing the active projection. Routed
classifications carry immutable references to prior invalidations and the
canonical ordered union of earlier and newly required gates. A successful
counted repair restarts that entire sequence under its own dispatch, with no
reused gate receipts or commit binding. Earlier receipts remain historical;
exact replay preserves current progress and counters. The new blocker keeps
its own failure type, route and budget. Environment-only recovery still rejects
unrelated pending invalidations. The last allowed dispatch may finish its
revalidation; another dispatch and over-limit state remain blocked.

Owner-issued [pre-effect input correction](input-correction.md) precedes this
taxonomy only for the bounded admissible structural lane. Exhaustion, missing
criteria, semantic changes and executed failures use the table unchanged.
