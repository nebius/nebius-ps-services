---
name: sdlc-classify-failure
description: "Use only as part of the Agentic SDLC workflow; classify a failed phase or evaluation with deterministic evidence, diagnosis, repair budget, invalidation, and the earliest responsible retry or stop route."
user-invocable: false
---

# Classify Failure

## Help

For `$sdlc-classify-failure --help` or `$sdlc-classify-failure -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization.

## Agent Compatibility

Before workflow reads, load `../global-context-management/references/agent-hosts.md`
for the selected agent home, native identity and required runtime setup.

Use `$sdlc-classify-failure` in Codex, `/sdlc-classify-failure` in Claude Code, or
`/skills:sdlc-classify-failure` in the Claude plugin. Dollar-prefixed skill examples
refer to the same named skill on either host; use the native invocation syntax.
Preserve the declared invocation policy, approvals and workflow ownership.
Use available native tools; an unavailable required capability is a blocker,
never permission to bypass a guard or claim unobserved behavior.

## Coordinator Invocation Boundary

This skill requires verified workflow context from the active Agentic SDLC
coordinator. Before acting, verify the selected project, active run, phase and
coordinator ownership through the workflow's existing state helpers. Without
that evidence, return without mutation; a skill mention or automatic selection
is not workflow authorization. In Claude Code this skill is hidden from the
public command menu but remains available to the verified coordinator.

## Purpose

Classify failures and select the correct retry or stop route before any SDLC loop retry.

## When To Use

- Any SDLC phase fails.
- A retry budget might be consumed.
- The loop needs to choose between repair, reroute, blocker, or human input.

## When Not To Use

- Do not use to hide or ignore failures.
- Do not use to change specs or code directly.
- Do not use as a generic issue triage skill outside SDLC state.

## Inputs

- Current feature, phase, exact integration commit, and execution lifecycle.
- A normalized `failure-event-v2` and optional `diagnosis-v3`.
- Phase retry counts and `repair-control-v3`.
- Latest validation, test, evaluation, documentation, UAT, PR, or policy
  output.
- Execution coordinator, wave/task/result records, Git identity, ancestry, and
  cleanup inventory when the failure is after plan lock.

## Required Reads

- Read the shared continuation policy owned by `sdlc-start`.

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- `../worktree/references/workflow-contract.md` for execution lifecycle operations.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- `references/failure-taxonomy.md`.
- `references/worker-binding-correction.md` only for an older captured TEST
  event missing its canonical worker basis fingerprint.
- `scripts/repair_control.py` and the active structured repair records.
- Current state and retry counts.
- Relevant evidence file.
- Requirement, design, and plan context.

## Writes

- Immutable `failure-event-v2`, `diagnosis-v3`, and classification records.
- Atomic `repair-control-v3`, append-only repair journal, and derived
  `failure-log.md`.
- Updated failure class, diagnosis pointer, invalidation set, and next
  recommended skill in state.
- Blocker summary when needed.

## Process

Worker capture requires the canonical `basis` fingerprint before publication.
For an older immutable TEST event missing only that identity, use the counted
[worker binding correction](references/worker-binding-correction.md) sequence.
Derive it from the selected assignment/result, preserve the original event and
all inherited rows, and restore the TEST parent before its original preparation.
Never recapture the same receipt with changed bindings or treat an alternate key
as authority. Correction publication is not test or product success.

After a test, design or validation revision seals, a rejected replacement plan
may precede any new planned wave. Use typed `capture-replan-failure` for the
bounded duplicate-criterion or resource-review refusal; never label this initial
TDD or a running worker. Bind the actual failed operation and plan sidecars to the exact
sealed revision, retained writers, current checkpoint and old basis. The
`revision_replanning` lifecycle requires a pending revision repair. Count a
missing intake owner separately from the plan defect; reviewed helper drift
grants diagnostic intake only. Preserve historical task policies, correct the
proven artifact defect in a new immutable plan version, and use the normal
replan owner before completing that repair. All inherited gates remain required.
For a resource preflight refusal, retain its inert failed wrapper and complete
plan/proof/source inventory; reproduce only the canonical pure verifier. Never
execute retained caller code or invent a failed replanning invocation. Planned
future declarations must have no allocations, reservations or effects; keep
their frozen history separate from current dispatch checks.
An earlier plan event whose dispatch was denied remains unresolved history.
Only the original duplicate-criterion proof may bridge that uncounted interruption
to its sealed revision parent; counted or unrelated interruptions remain denied.
For the separately typed unlocked-plan MD012 case after an integrated
completed-test seal, use `capture-replan-failure --kind draft-format` and the
[exact draft observation and completion contract](references/failure-taxonomy.md).
Preserve the admitted task tail and sidecars; remove only the reviewed extra
prose blank after dispatch and rerun the identical lint before restoring the
pending TEST parent. Combined historical output is observation evidence, not
independent stream or timestamp proof. This route grants no plan lock, acceptance
carry or completed validation gate. An exact existing helper review may admit
only diagnostic intake against the selected old basis when installation changes
helper identities; every non-helper field stays equal. Normal distinct-plan
replanning must settle the new helper closure afterward.

For a positively proven recurrence of a suspended validation issue, read
[suspended recurrence](references/suspended-recurrence.md). Only its typed capture
may interpose a new child charged to the exact original issue. Preserve all
pending parents, depth limits, immutable evidence and remaining lifetime budget;
require a fresh diagnosis before dispatch. Generic capture retains its denial.

Before creating a failure event, honor only canonical pre-effect input feedback
under [input correction](references/input-correction.md). Exhausted or ineligible
corrections enter this classifier with all existing repair ceilings unchanged.

For a private design MD013 failure during a clean `source_revision_pending`
transaction, use only typed `capture-pending-source-failure`. Its Worktree proof
binds the unchanged prepare, original SPEC parent, retained writers, helpers,
draft and actual check. Count the formatting issue separately and restore SPEC
before publication. A missing-owner bootstrap uses the same typed owner-gap
intake and counted immutable helper adoption; no prepare or basis is rewritten.
The failure taxonomy specifies the bounded initial scope and replay semantics.

After authored source and paired publication expose a missing maintained-metadata
dependency, use only typed `capture-authored-source-failure`. Bind the actual
failed validator invocation, report input hashes, immutable authored Worktree
context and immediate SPEC parent. A counted `source_amendment_repair` authorizes
only the narrow append-only Worktree amendment, including reviewed helper adoption.
Restore SPEC before changing product metadata or rerunning validation. Neither
historical evidence nor the generic pending lifecycle grants these effects.

After a source revision seals, a quiescent coordinator with only superseded
waves uses typed `capture-post-source-failure` for the bounded steering inventory
refusal. Bind the exact failed invocation, sealed source, retained workers,
historical plan/basis and immediate SPEC parent. Count the missing intake owner
and inventory capacity as distinct proven causes, preserving all parents and
allowances. Reviewed helper drift permits diagnostic intake only. Ordinary
steering, fresh planning and worker admission retain their own gates.

- Read `references/failure-taxonomy.md` and invoke
  `scripts/repair_control.py`; the helper is authoritative for event identity,
  diagnosis validation, taxonomy routing, deduplication, repair budgets,
  invalidation, and transition state.
- Record one immutable `failure-event-v2`. Its `event_id` binds the exact
  criterion, commit, fingerprints, and evidence; its `blocker_key` uses only
  stable component, operation, error class, and source boundary.
  Record `created_at` as whole-second UTC `YYYY-MM-DDTHH:MM:SSZ`; fractional
  seconds and numeric offsets are not accepted.
- Invoke `troubleshoot` for bounded triage of each distinct issue. If its triage
  confirms that the event already proves a mechanical owner, use the existing
  direct classifier route. Do not invent a diagnosis record or repeat a proven
  investigation. Ambiguous causes require the existing `diagnosis-v3` handoff.
- For proven `VALIDATION_DEFECT` before execution preparation, the helper routes
  to the event's exact requirements, context, design, steering, planning or
  preparation phase. Unsupported phase identities stop. Use the ordinary counted
  localized dispatch to repair the phase artifact and rerun its original check;
  preserve the failed candidate and event. This does not authorize architectural
  redesign or bypass the canonical specification publisher. Do not fabricate a
  plan or integration checkout to enter code validation. Prepared validation
  retains its existing route.
- After a failed counted validation repair, accept only a complete
  `diagnosis-v3` with result `validation_defect` and proven or high-confidence
  causality. Require the bounded repair target, affected files and original
  regression check as well as structured causal proof. It returns to the same
  existing validation route through normal classification and dispatch; the
  previous failure and all counters remain. Older active diagnoses are rejected
  without conversion; historical reports do not become current authority.
- If an evaluation failure is ambiguous, route exactly once to `troubleshoot`.
  Require its `diagnosis-v3` to return here before selecting any repair,
  specification, test, evaluator, environment, or design owner.
- Treat `probable`, incomplete, stale, malformed, tampered, or secret-bearing
  diagnoses as non-authorizing. `UNKNOWN_DEFECT`, missing decisive evidence,
  or competing hypotheses stop; lack of an implementation bug never implies a
  design defect.
- Admit `DESIGN_DEFECT` only when positive evidence passes the design gate:
  stable requirements, valid evaluator and environment, reproducible failure,
  a named violated system contract, evidence that localized repair is
  insufficient, affected `FEAT-*` closure, invalidation scope, work estimate,
  rollback, and `proven` or `high_confidence` causality.
- For an active-task design revision, bind the failure's `fingerprints` to the
  exact `requirements`, `design`, `plan` and immutable execution `basis` digests
  (each `sha256:` prefixed), plus its integration commit. The existing counted
  design dispatch authorizes the Worktree revision sequence only for that
  snapshot; unknown causes and broader changes without approval remain blocked.
- For proven active-task `TEST_DEFECT`, bind the same exact canonical, plan,
  basis and integration identities. A counted localized dispatch routes to
  `sdlc-tdd` in `test_revision` mode. TDD and Worktree own guarded retirement,
  reviewed test-only sealing, then appended planning and a fresh basis. Preserve
  the original TDD seal, failed candidates, budget and inherited invalidations;
  require fresh plan, preparation, implementation, validation and downstream gates.
- For proven active-task `VALIDATION_DEFECT` in tracked baseline Python files
  outside the blocked assignment's claims, retain the `sdlc-validate-codes`
  route and ordinary counted localized dispatch. Worktree's guarded
  `prepare-validation-revision` and `seal-validation-revision` own the narrow
  formatter-only correction. Bind the exact blocked receipt, original commit
  and complete fingerprints; require reviewed formatter/configuration identity,
  unchanged semantics/comments/modes/criteria, quiescence and retained candidate
  history. Protected independent harnesses, specifications and instructions stay
  excluded. Changed support helpers require explicit reviewed helper adoption;
  never rewrite the old assignment or basis. Append a fresh plan and basis after
  sealing. A historical authority read grants no current mutation or acceptance.
- For a localized implementation defect, route an active task through its
  existing attempt contract. After completed waves, require immutable
  corrective plan vN+1. After promotion, require a new corrective run from the
  promoted commit; never reopen sealed execution.
- Before any blocked-worker recovery, use the repair owner's private
  `capture-worker-failure` operation with the exact execution, wave, task and
  canonical `receipt_sha256` returned by `task-result`. Supply diagnostic facts;
  the owner derives the current commit, lifecycle and complete `fingerprint_ids`
  mapping, including `context` and future keys. Conflicting caller bindings are
  rejected. Capture records the immutable event atomically; classify it and
  dispatch its counted repair. New record/dispatch operations reject stale
  worker context before evidence or budget effects; historical replay remains
  immutable and idempotent. The shared recovery owner also rechecks
  this active authority at authorization and ownership transfer. Same-assignment
  routes permit implementation/environment `existing_task_attempt` and validation
  repair through `sdlc-validate-codes`; test, plan and design defects retain their
  separate revision routes. Do not complete the dispatch before the authorized
  worker performs and verifies the repair. A later blocked attempt needs a new
  event and classification bound to its own receipt; preserve earlier evidence
  and all repair counters.
- When an admitted helper repair introduces a proven regression before the
  original oracle runs, use `complete --result failed_verification` with the
  exact private qualification record defined by Worktree's helper-recovery
  contract. Worktree verifies the selected immutable revision/review, new blocked
  receipt, fresh claim and termination, unchanged candidate and released resources.
  Missing, stale, changed or foreign proof and an existing acceptance reservation
  reject completion. This unsuccessful result preserves every spent attempt,
  suspended parent and invalidation; it never resumes a parent or starts
  revalidation. Obtain a new diagnosis and hypothesis bound to the new receipt
  and current basis before the same issue's next counted attempt. Use
  `failed_same_blocker` only when verification establishes the original blocker
  remains. Standalone Troubleshoot result semantics are unchanged.
- If installed helpers changed after that qualification, supply its exact
  completion digest as `evidence_digests.helper_qualification` to worker-failure
  capture. The shared owner admits only the same issue's stopped evidence with
  unchanged non-helper inputs and derives an observed `helper_delta` digest.
  Keep the selected old basis in the checkpoint/event; recheck at classification
  and dispatch. This observation grants no worker authority or approval of helper
  bytes. Normal reviewed helper adoption remains mandatory before recovery.
- A proven or high-confidence `ENVIRONMENT_DEFECT` at lifecycle `active_task`
  and exact phase `sdlc-implement-plan` uses `existing_task_attempt`. Establish
  an in-scope environment remedy with new evidence and hypothesis, then use a
  counted localized dispatch. Preserve the blocked receipt, independently
  observe termination, confirm runtime release, and authorize the existing
  shared fresh-worker recovery with unchanged assignment and validation.
  Require the original failed operation and assigned checks to pass through
  authorized mechanisms, followed by normal task completion. Record the
  actual remediation result before completing an interrupted corrective wave; success enters downstream revalidation for
  validation, tests, evaluation, documentation, alignment and commit. Neither
  classification nor dispatch grants host permissions or revives a failed
  verifier trial. Other active phases and policy/human blocks gain no recovery
  authority through this route.
- A deferred acceptance environment failure outside `active_task`, at
  `sdlc-implement-plan` or `sdlc-uat-tests`, uses `acceptance_retry_same_tree`
  only with `evidence_digests.task_acceptance` bound to the exact failed trial.
  Require a counted localized dispatch, new evidence and a falsifiable remedy;
  pass that dispatch to the acceptance owner's `acceptance-resolve` operation.
  That owner records the measured result and active time. Preserve failed
  receipts and unchanged source, criteria and checks. This grants no new host
  authority and does not complete final UAT.
- Apply the same terminal-execution boundary to `DOCUMENTATION_DRIFT`:
  sealed, promoted or completed execution requires a new corrective run.
  Before sealing, route to documentation, alignment and commit revalidation.
- Use lifecycle `integrated_wave` when task integration succeeded but combined
  checks failed before wave completion. Record its exact failed commit and a
  complete localized diagnosis. A counted localized dispatch authorizes the
  execution owner's `wave-fail` retirement and adjacent corrective plan.
  Immutable dispatch receipts preserve historical authority after repair
  control advances. Do not call the failed wave completed or reopen its tasks.
- Increment remediation counts only through a helper-authorized dispatch.
- A prepared `sdlc-tdd` environment failure uses `initial_tdd_setup_retry`.
  Reclassify the same recorded failure after an owner repair; append the newly
  supported route while preserving its blocked classification and counters.
  Supply the original failed command observation as dispatch evidence. The owner
  binds its bytes to the failure, freezes retained draft hashes/modes and checks
  the original head, fingerprints and absence of workers. Prepared checkpoints
  use their selected basis, locked plan and retained canonical pair; preserve
  additional context fingerprints without requiring later-phase fields. Hash all
  retained inputs in bounded streaming buffers, including large reports; the
  complete inventory remains bounded. Run the private
  `retry-initial-tdd-setup` helper with that dispatch. Its producer executes the
  exact original command once and records complete output and process closure.
  Complete using that dispatch's `initial-setup/<dispatch>.result.json` receipt.
  An authenticated failed receipt completes as `failed_verification`, retaining
  the charged attempt and requiring diagnosis without asserting the same cause.
  Re-reading a terminal receipt never executes the command again.
  A missing terminal result requires diagnosis, never replay. Successful setup
  clears only this issue; ordinary initial TDD qualification and sealing remain.
- For a coordinator `wave-prepare` failure, or the exact
  `sdlc-prepare-execution` / `prepare-project-selection` / `WORKTREE_CONFLICT`
  caller failure, after historical waves and before replacement allocation,
  use the verified `between_waves` lifecycle. Preserve
  initial `prepared` meaning and never invent an active worker. The owner checks
  current integration/basis and quiescent history before event creation and new
  dispatch; see the taxonomy for its exact paired routes. Correct the caller's
  selected-project argument through the preparation owner; never weaken its
  project proximity guard or relabel historical workers as initial preparation.
  The new caller dispatch must retain its selected classification, preparation
  route, absent corrective mode and localized scale, even after diagnosis.
  Enforce ten repairs per distinct issue within a feature across all repair
  owners, including nested Troubleshoot. Recover spend from immutable receipts;
  queue the tenth failed repair and continue independent work under
  the shared continuation policy owned by `sdlc-start`.
- If an independent failure interrupts a pending counted repair, the owner
  preserves its full context in immutable suspended evidence. Complete the
  intervening dispatch only after its actual repair and fresh verification.
  Successful `complete` restores the exact pending parent when all obligations
  are covered, returning `resumed_dispatch_id`; refresh checkpoint repair
  pointers from the returned control before continuing that parent's phase.
  Keep the child completion and deferred cursor, all invalidations and both
  budgets. Do not re-record the original failure or dispatch it again. Failed,
  exhausted, changed or broader obligations block restoration. The original
  corrective wave still needs active authority and fresh combined validation.
- Typed stopped-worker intake distinguishes reviewed helper validation from
  candidate-owned test source. Use `capture-reviewed-worker-failure` only with
  the exact existing helper review; use `capture-candidate-test-failure` only
  with owner-verified changed/new in-claim test paths and a matching diagnosis.
  Read the taxonomy for proof, protection, recovery and invalidation boundaries.
  Generic event capture cannot carry these authority references. Retain at most
  16 suspended contexts and bounded private records; neither capacity nor
  missing-owner bootstrap renews any issue allowance.
- Before every retry, require new evidence and a genuinely new falsifiable
  hypothesis. One failed direct repair requires the deeper troubleshooting
  diagnosis before attempt two. A failed design repair, evidence-free semantic phase cycling, or
  a reached ceiling stops immediately.
- Record invalidations from the responsible owner. Do not weaken acceptance
  criteria: requirements changes route to `sdlc-create-requirements`.
- Without a suspended parent, a successful remediation enters `revalidation_required`, not terminal
  `resolved`, whenever evidence was invalidated. Advance the deterministic
  cursor only with digest-verified, commit-bound evidence for its exact next
  gate. Bind pre-commit gates to the live integration HEAD and the final commit
  gate to completed promotion, the clean promoted project HEAD on the recorded
  base branch, and verified integration cleanup; mark the repair resolved only
  after that final gate.
- If frozen remaining tasks must establish the stable final commit first, use
  the [prerequisite-work owner](references/prerequisite-work.md) before the first
  gate. Preserve the untouched cursor, all obligations and budgets; require fresh
  steering and ordinary task/wave acceptance. Completion returns to the original
  first gate and supplies no revalidation credit. A new failure invalidates the
  old continuation without blocking normal result intake or safe teardown.
- Stop when human input, policy block, environment block, or retry budget requires it.
- After completed waves and before promotion, if an environment block is
  externally recovered, rerun its
  exact gate on the unchanged clean integrated commit. Use private
  `record-environment-recovery --run-dir <run> --input <receipt>` only with
  schema `agentic-sdlc/environment-recovery-v2`, the active feature/event/
  classification IDs, original surface/commit/fingerprints, and a digest-bound
  passing `gate-evidence-v2` source. The helper verifies current Git and
  fingerprints, then resolves only that environment block. It preserves the
  original failure, history and budgets. It archives the sole resolved gate's
  invalidation in immutable recovery evidence and clears that pending
  projection; other pending invalidations reject recovery. It does not certify an
  earlier failed trial or accept implementation, policy or human blockers.
- Preserve every dirty, divergent, unreachable, malformed, or foreign Git
  resource. Classification never authorizes reset, history rewrite, or force
  cleanup.

## Idempotency

- Reclassifying unchanged evidence, replaying a completed transition, or
  recording the same event must be an exact no-op.
- If new evidence changes the root cause, append a new classification with reason.
- Do not reset retry counts without explicit state repair.

## Failure Handling

- If evidence is insufficient, classify as `UNKNOWN_DEFECT`, record
  `BLOCKED_MISSING_EVIDENCE` or `UNRESOLVED`, and stop with the minimum missing
  evidence.
- If the failure is human-owned, set status to blocked and summarize the question.

## Must Not

- Retry without classification.
- Let an agent-proposed class override deterministic helper validation.
- Route an ambiguous failure directly to implementation or design.
- Treat "no implementation bug found" as design evidence.
- Overwrite old failure history.
- Persist raw secrets, logs, or private data.
- Route to merge or PR creation.

## Completion Criteria

- An integrated plan-command defect uses the complete `plan_defect` diagnosis
  and counted localized dispatch. Its plan owner retains the failed producer
  receipt and reviews command equivalence before corrective execution.

- Failure class is recorded.
- Next skill or blocker is explicit.
- Retry budget state is updated.
- Failure, diagnosis, repair-control, journal, failure-log, and checkpoint
  pointers agree.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, select the exact execution through the phase owner and reload its latest
  checkpoint before changing phase or writing evidence; never swap global selection.
- Use execution-keyed state for independent factory candidates under the shared
  run policy; retain one aggregate writer and each slice's frozen wave barriers.
- Classify every failure before retrying or routing backward.
- Use MCP servers for browser, GitHub, internal docs, Slack, Confluence, Jira, and other external systems when they are available and appropriate.
- Treat hooks as invariant guardrails only; do not make hooks orchestrate the workflow.

## Successive Failure Obligations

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

## Explicit current-contract revalidation

Worktree's recovery owner (`../worktree/references/unresolved-recovery.md`)
may consume an explicit root decision to classify a fresh execution as
`CURRENT_CONTRACT_REVALIDATION`. This typed authority preserves the historical
diagnosis, charges the same lifetime issue ledger, and requires current inputs,
a new corrective plan and the unchanged original acceptance. It does not make
`UNKNOWN_DEFECT` a causal repair authorization. Retain every suspended parent and
verification obligation; a current acceptance result and historical causality
are separate conclusions.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.

## Output Contract

Return a concise result with:

- Scope handled and current `REQ-*` or `FEAT-*` IDs.
- Files or local state written.
- Evidence created or checked.
- Failure classification and next recommended skill when blocked.
- Confirmation that private SDLC state was kept out of committed project files.

## References

- Read `references/failure-taxonomy.md` when this skill needs that local policy or schema.
- Use `scripts/repair_control.py` for every failure, diagnosis, broader-design
  approval, classification, diagnostic-experiment, remediation-dispatch, and
  completion and invalidated-gate revalidation transition.
- After a proven gate-owner route repair, use the private
  `refresh-revalidation-routes` action with the exact pending cursor and evidence
  reference. Archive old progress and rerun all gates; never edit the cursor,
  transfer old passes, or reset repair budgets. Alignment is owned by `align`.
