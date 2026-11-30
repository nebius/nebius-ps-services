---
name: sdlc-implement-plan
description: "Use only as part of the Agentic SDLC workflow; after sdlc-tdd, coordinate one delivery slice's dependency waves with isolated agents, branches, and worktrees, ordered integration, combined validation, and non-force cleanup."
user-invocable: false
---

# Implement Plan

## Help

For `$sdlc-implement-plan --help` or `$sdlc-implement-plan -h` (including native Claude forms), return concise help and stop before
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

Use `$sdlc-implement-plan` in Codex, `/sdlc-implement-plan` in Claude Code, or
`/skills:sdlc-implement-plan` in the Claude plugin. Dollar-prefixed skill examples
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

Read `../worktree/references/optional-uat.md` for the shared acceptance policy.
No UAT by default; requested UAT runs at a meaningful ready objective/release
scope (or explicitly selected coherent milestone). Missing optional prerequisites
remain pending without blocking implementation or otherwise eligible PR/merge.
Keep required development checks and correctness dependencies mandatory. Use
container/Nebius testing skills only when explicitly requested; an existing
environment uses its own project harness directly.

Coordinate isolated task agents to implement one locked delivery slice safely.

## When To Use

- A feature has a locked plan and tests are red, ready, or already green.
- The SDLC loop reaches implementation for the current feature.
- A proven implementation defect is still inside an active task's existing
  attempt contract.
- A post-wave implementation defect has an immutable corrective plan vN+1 with
  diagnosis-bound tasks and appended waves.

## When Not To Use

- Do not use to edit requirements, design, or locked plans.
- Do not use to broaden scope.
- Do not use to remove tests to pass.

## Inputs

- Locked plan.
- Red or ready tests.
- Feature design.
- Context pack.
- Existing codebase.
- Prepared execution coordinator, logical waves, immutable assignments, and
  integration worktree.
- For corrective work, the exact `diagnosis-v3`, stable blocker key, original
  regression oracle, affected-boundary check, and invalidation set.

## Required Reads

- `../worktree/references/workflow-invariants.md` for shared ownership,
  evidence, failure and conditional-read rules.
- `../worktree/references/workflow-contract.md` for execution lifecycle operations.
- Read `../worktree/references/document-delivery.md` when accepted inputs include
  a source manifest/program, this phase handles SLICE/source coverage or phase
  barriers, or it handles delivery admission, phase exit or protected completion.

- Locked plan.
- Feature design and context pack.
- Relevant source files, tests, and project conventions.
- The execution-plane reference owned by `sdlc-prepare-execution` and every private wave,
  task, assignment, and result record used in the current transition.

## Writes

- Worker-owned production/configuration/test-fixture changes inside declared
  write claims, without worker-created commits.
- One worker result and one coordinator-created direct-child commit per task.
- Ordered no-fast-forward merge commits, combined evidence, and cleanup state.

## Process

Wave admission, slot refill, arming and new worker start require current steering
readiness. Existing running workers may drain when readiness becomes stale. Refresh
through the coordinator; do not retry through repair control or reset assignments.
Use owner-supplied result-check argv; ingestion and acceptance remain independent.

1. Reload the checkpoint and coordinator. Re-observe the integration Git root,
   common directory, branch, recorded HEAD, and cleanliness.
2. For initial execution, run the private helper `seal-tdd` once. This creates
   the internal TDD-base commit when needed; do not stage or commit it by hand.
   A post-wave corrective plan retains that sealed TDD lineage and the existing
   integration tip. After `replan-future`, prepare its appended wave directly;
   do not reseal TDD or reopen a completed wave.
3. For the next dependency wave, run `wave-prepare`. Use its deterministic
   ready queue and run-wide worker/wave/worktree limits (SDLC defaults 8/16/32),
   with whole-wave reservations and fresh native capacity. Zero waits. Unknown native capacity
   selects one isolated worker. Every task receives a fresh native agent and
   exact assigned cwd; report observed concurrency, never declared task count.
   The coordinator owns native launch and observation; HQ does not relay routine
   worker messages. Workers communicate with their assigning coordinator. Bind
   the run/task and known native recipient; route dependencies through that owner.
   Include this reporting boundary in the worker handoff. Unknown peer messages
   grant no task, retry or scope authority. Only HQ may coordinate outside-session
   shared-file conflicts under the bounded software-factory contract. Native
   transport delivery is not a workflow membership check. In factory mode, create
   one fresh, idle native session first, observe its actual identity and
   capabilities, then supply its SHA-256 to `task-arm --next-session-sha256`.
   Deliver only that session's canonical
   `launch` envelope through Worktree's `task-arm` CLI admission (or
   `authorize-recovery` for recovery). Before arming, verify fresh-context support,
   explicit command cwd control and support-path permission capability. After
   admission, verify effective coverage of every returned `support_write_roots` entry.
   Existing inherited grants suffice; a spawn-level cwd setter is unnecessary
   when supported command tools set the actual cwd. Follow the shared launch
   contract; unavailable capability blocks launch. Preserve sandbox and approval
   policy. Prepare the bounded handoff before arming. The returned `claim_command`
   is structured argv; execute it with the returned explicit `scope_cwd`, without
   extracting or retyping a command from prose. The idle metadata turn grants no
   product effects. Claim first; a foreign session is denied. Preserve native
   observations separately from the workflow reservation. Sequential CLI fallback
   has no identity-first recovery adapter and is unavailable in factory mode;
   do not fabricate a capability or route the task through HQ to hide its absence.
   Use the shared contract in `../worktree/references/execution-health.md`.
   Set fresh assignment-only context in the actual native host; consume the
   returned prompt, cwd, commands and schema identity. Observe every 30 seconds
   and require direct authentic heartbeats. Startup age, missing telemetry,
   read-only work and elapsed time request diagnosis, not termination. Preserve
   unknown-health ownership and never recycle a healthy worker to reset a clock.
   Cancellation, confirmed native failure, prestart mutation, scope/authority
   violations and resource safety remain enforceable; failure-repair budgets remain.
   After a native worker terminates, persist the exact coordinator-owned termination
   observation and ingest the complete result through `task-result --result
   <private-json> --termination <observation>`. Only a successful `implemented` or independently validated `verified_no_change` receipt may
   enter `task-finish --receipt <receipt_path>` and then `task-admit`. Only then may
   `wave-refill` allocate the freed slot while independent peers continue.
   Before waiting, use Worktree's private `dispatch-status --run-dir <run-dir>`
   to inspect all executions and distinguish reserved, workflow-running,
   awaiting-admission and queued tasks. Reconcile actual native termination,
   intake and admission before refill; a final message or stale heartbeat never
   frees a slot. The observation is advisory and may be busy or unknown; normal
   owners still enforce current readiness, claims, dependencies and capacity.
   Use the existing deterministic order and shared fairness owner, continuing
   eligible peers without waiting for the entire worker batch. At work/wait
   boundaries target observations within 30 seconds while the coordinator is
   active; yield long tools where supported and retain actual contention or
   observation gaps. No background-monitor guarantee is implied.
   Every worker in this wave uses its frozen base; integration waits for the
   full wave. Path overlap, lockfiles, generated outputs, ports, databases and
   runtime identities are scheduling constraints. Shared live-runtime access
   also requires an exclusive assignment-bound `runtime-acquire` lease, verified
   by the runtime consumer and released before result admission.
   Timeout/recovery stops the full native process group and descendants. Never
   reuse a session hash from a completed or recovered task.
4. Give each worker only its task record, assignment digest, digest-bound
   incoming handoff from completed dependency waves, inherited
   root-intent digest, canonical project-spec receipt, requirements,
   design/context reminders, test target, write claims, and stop conditions.
   The worker calls `task-start` before editing, emits direct bounded
   `task-heartbeat` calls targeting 30 seconds without a background loop,
   implements the smallest coherent change, including its part of the vertical
   end-to-end slice without widening feature scope,
   validates it, runs a task-scoped `code-review`, and
   returns an explicit summary, decisions, open risks, typed `spec_gaps`,
   validation, and review evidence; a commit subject is never substituted for
   handoff evidence. Workers never reclassify user intent or edit canonical
   specs. A non-empty gap list returns `replan_required` for root-coordinator
   reconciliation and does not enter `task-finish`; every gap text field is
   sensitive-screened before dispatcher output. For incomplete work or validation
   caused by a non-specification failure, return `blocked` with empty gaps and
   honest evidence. The dispatcher validates all fields, stops later assignments,
   and returns exit 2 with `WORKER_BLOCKED` and validated `worker_result` for
   coordinator diagnosis after observed termination. Do not invent a gap or
   treat diagnostic-only `prestart_result` on `WORKER_FAILED` as a worker receipt,
   completion, recovery or replanning authority. Do not
   claim unperformed checks passed. Before repairing or rerunning any unexpected
   failed check or blocking review finding, preserve private failure evidence,
   stop changes, safely tear down and release owned runtime, and return blocked.
   Only negative outcomes declared before execution in immutable assignment
   validation are expected feedback; never relabel an observed failure. Normal
   implementation and prescribed formatting before checks remain allowed.
   The coordinator classifies the failure through `sdlc-classify-failure` before
   authorizing the existing retry or replan path. Record heartbeat cadence gaps
   honestly; use direct calls at work/wait boundaries and short yielding waits
   where supported. ACTIVE does not certify every 30-second interval was met.
   Blocked results never enter `task-finish`,
   admission or integration and authorize no automatic retry. Worker path validation keeps
   rename folding disabled so both sides of a move remain enforceable. The
   coordinator supplies the termination observation and canonical result receipt
   to `task-finish`, with its commit message, to recheck
   liveness, scan staged paths/content, create exactly one direct-child commit
   with normal Git hooks, and persist the result. The helper journals an exact
   tree/message/evidence finish intent before the commit so an interrupted retry
   can adopt only that commit and exact result.
   The shared core stops new dispatch/refill for current blocked or replan
   receipts while already running peers may drain. Recovery passes the recorded
   current attempt with explicit stopped-worker confirmation so only one fresh
   session can win an ownership transfer. Use the shared recovery launch envelope
   and current coordinator's immutable authorization; preserve old receipts.
   For every blocked SDLC result, bind the failure event's
   `evidence_digests.worker_result` to `sha256:` plus the canonical
   `receipt_sha256` returned by `task-result`. Direct recovery requires active
   counted localized authority for the current integration commit and fingerprints.
   A peer covered by qualified helper success instead requires the explicit typed
   coverage described in `../worktree/references/stopped-helper-cohorts.md`, with
   its own classified receipt and exact source execution/dispatch provenance.
   A shared cause or cohort membership alone grants no recovery. The shared
   authorization and ownership transfer both enforce the selected binding.
   Implementation/environment repairs require `existing_task_attempt`;
   validation repairs must route to `sdlc-validate-codes`. Typed worker-owned test
   source repairs use `sdlc-tdd`/`candidate_test_repair` with exact current
   eligibility rechecked before authorization and claim; edit only the admitted
   test paths and retain the original acceptance-first order. Baseline test,
   plan and design defects require their separate revision routes. A new blocked attempt cannot
   reuse the prior failure's authority. Record remediation completion only after
   the authorized worker has performed and verified its repair.
   When that repair interrupted a corrective wave, record the intervening
   dispatch's successful completion after task verification and termination,
   before completing the original corrective wave. The repair owner returns
   `resumed_dispatch_id` and restores the preserved parent without charging
   again. Refresh checkpoint repair pointers from that returned control, then
   perform fresh combined validation and ordinary wave completion under the
   restored active authority. Missing or wider obligations stop continuation.
   For classified `ENVIRONMENT_DEFECT` in this active phase, require the
   classifier's `existing_task_attempt` route and a counted localized dispatch.
   Establish an authorized bounded environment remedy; then preserve the full
   blocked result, independently confirm termination and runtime release, and
   use the existing shared fresh-worker transfer. Rerun the original failed
   operation and complete the original assignment validation and normal
   task completion before recording the remediation outcome. Resume an
   interrupted parent before its wave completion as described above. Success
   still requires the classifier's downstream revalidation cursor. No retry
   grants permissions, changes the assignment or reopens completed work.
   If a guarded source-input revision supersedes that original assignment,
   retain its environment dispatch as unresolved. Only the typed Worktree
   inherited-verification owner in `../worktree/references/source-revision.md`
   may bind the original operation and criteria to an actually allocated
   replacement. Complete that same dispatch only with fresh replacement
   acceptance and normal task completion/admission verified by the common
   classifier completion guard. The carry grants no worker authority or new
   allowance and never marks the superseded task completed. Other inherited
   repair contracts remain pending until their own evidence is satisfied.
   A corrective assignment also carries its exact diagnosis ID and original
   regression oracle. The worker must implement only the diagnosis-bounded
   repair, run that oracle first, then run the counterfactual or
   affected-boundary check. `task-finish` must receive structured oracle,
   `passed` outcome, and evidence-reference fields; it binds their digest to
   the coordinator-created task commit and rejects missing or mismatched proof.
   The worker must
   not reinterpret any completed task.
5. The coordinator never edits a worker's checkout or its implementation. It may
   author initial tests in a different prepared, unallocated candidate only after
   the read-only admission in
   `../worktree/references/coordinator-authoring.md` passes. This narrow lane
   excludes production edits, shared inputs and runtime effects. Finish the
   authoring batch before admitting a worker to that candidate. It verifies
   every result and its immutable admission, then runs `wave-integrate`; merges occur in stable task order
   with retained coordinator-created task commits and explicit merge commits.
   Verified no-change tasks record disposition without a commit or merge.
6. Run combined validation/tests at the exact integration tip. For corrective
   work, run the original failed oracle, the counterfactual or affected-boundary
   check, and then validation plus unit/integration tests. Freeze these checks in
   the plan validation sidecar. Run the independent `validate-target` producer and
   pass its exact receipt to `wave-complete --receipt`, which removes only clean, reachable, registered worker
   resources using non-force Git operations.
   If combined checks fail after integration, preserve the failed tip and use
   `sdlc-classify-failure` with lifecycle `integrated_wave`. After its proven
   localized diagnosis and counted repair dispatch, use private `wave-fail`
   with those exact classification/dispatch identities and failure evidence.
   This retires clean worker resources while retaining permanent failed-wave
   status. Create an adjacent locked corrective plan and use `replan-future`;
   every corrective task must bind that diagnosis and original oracle. Ordinary
   future work cannot cross an unresolved failure. After combined revalidation
   passes at the corrected tip, `wave-complete` records a separate resolution.
   Complete the repair dispatch only after this execution transition, then
   rerun its invalidated gates. Failed history never becomes a passing wave.
   For a proven integrated plan-command defect, retain the exact failed
   producer receipt and use the plan owner's reviewed command revision. The
   scheduler places its appended corrective work before untouched future tasks;
   a `verified_no_change` result still requires independent task acceptance.
7. Repeat for dependent waves. Route to downstream validation only after every
   wave is integrated, validated, and cleaned.
8. Rerun every failed or invalidated evaluation criterion at the new
   integration commit. Continue to documentation, alignment, and commit only
   when required evidence is bound to that commit and the current
   requirements, design, and plan fingerprints.

## Idempotency

- Reruns converge instead of duplicating resources, commits, or merges.
- If implementation already exists, verify it against the plan instead of rewriting.
- If source drift invalidates the plan, or if the vertical end-to-end slice
  cannot be implemented inside the locked boundaries, stop and route to
  `sdlc-create-plan` or `sdlc-create-design` instead of broadening scope.
- Resume from recorded task/wave/coordinator state. Do not infer a successful
  Git mutation from an error; re-observe refs, worktree registration, ancestry,
  and result digests first.
- Transfer an interrupted running task only through `task-recover` after the
  previous worker is explicitly confirmed stopped. Preserve its assignment,
  branch, worktree, and claimed changes; never use a time-based or forced
  takeover.
- A failure while its task is active retries only through that task's recorded
  attempt contract. A failure after completed waves requires an adjacent,
  append-only corrective plan and `replan-future`; it never reopens or
  reinterprets completed work.

## Failure Handling

- Return every new failure through `sdlc-classify-failure`. Do not infer a code,
  test, design, or environment owner from the symptom alone.
- If a first direct implementation repair fails with the same blocker, return
  to the classifier; `troubleshoot` diagnosis is mandatory before another
  repair dispatch.
- A probable, incomplete, unresolved, or missing-evidence diagnosis cannot
  authorize implementation.
- Undeclared worker paths, incomplete ownership, or invalidated assignments map
  to `REPLAN_REQUIRED`; merge conflicts map to `INTEGRATION_CONFLICT`; unsafe
  cleanup maps to `CLEANUP_BLOCKED` with resources retained.

## Must Not

- Change unrelated features.
- Modify locked plans.
- Hide failures.
- Remove tests to pass.
- Expand scope without design update.
- Reclassify direct user intent or let a worker edit canonical specs.
- Reopen sealed, promoted, or completed execution. A post-promotion defect
  starts a fresh execution revision through the automatic aggregation owner before
  lease release, or a fresh corrective objective after terminal release.
- Weaken acceptance criteria or change the regression oracle to make a repair
  pass.
- Let two active tasks share a worker agent, branch, worktree, write claim, or
  conflict domain.
- Let workers mutate coordinator/wave shared state except through the private
  transition helper, or use force, reset, rebase, squash, cherry-pick, or prune.

## Worker wave contract

Follow the shared worker wave and acceptance contract in the required sibling
`../worktree/references/worker-waves.md`.
Before preparation, freeze execution policy and the executable `<plan>.validation.json`
sidecar covering every task and combined checks. No-change results require independent
acceptance; all waves require a producer receipt before cleanup and dependency release.
Also follow the sibling `worktree/references/task-acceptance.md` contract: freeze
`<plan>.acceptance.json`, execute applicable checks before worker success, retain
explicit deferred obligations, and preserve requested meaningful-scope UAT.

## Completion Criteria

- Planned code changes are implemented.
- Planned vertical slice is implemented or a plan/design defect is recorded.
- Focused tests are runnable or blocker is recorded.
- Changed files match implementation boundaries.
- Each task has validation and review evidence plus one verified
  coordinator-created task commit and an empty accepted `spec_gaps` list.
- Every logical wave has ordered merge evidence and no unsafe retained worker
  resource.
- Corrective workers are bound to a complete localized implementation handoff,
  and the original oracle plus every invalidated downstream gate passes at the
  new integration commit.
- State moves to `implemented`.

## SDLC Invariants

- Treat `docs/requirements.md` and `docs/design.md` as committed product truth.
- `maintain-project-specs` is the sole semantic, schema, and validation owner
  of both canonical specs. Inside Agentic SDLC, only its routed
  `sdlc-create-requirements` and `sdlc-create-design` authoring adapters may
  write their respective managed records; all other phase skills route changes
  through those adapters and return validation to the shared owner.
- Keep run state, plans, evidence, steering, screenshots, and transcripts under `<agent-home>/sdlc-runs/<project-id>/<run-id>/`.
- When an active run exists, reload the selected execution phase state and latest
  checkpoint through the shared phase accessor before changing phase or writing evidence.
- Use execution-keyed state for independent factory candidates under the shared
  run policy; retain one aggregate writer and each slice's frozen wave barriers.
- Classify every failure before retrying or routing backward.
- Use MCP servers for browser, GitHub, internal docs, Slack, Confluence, Jira, and other external systems when they are available and appropriate.
- Treat hooks as invariant guardrails only; do not make hooks orchestrate the workflow.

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

- Read the execution-plane reference owned by `sdlc-prepare-execution` before
  worker dispatch, integration, cleanup, or recovery.
