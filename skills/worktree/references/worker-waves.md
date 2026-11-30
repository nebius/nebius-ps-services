# Worker waves and acceptance

One coordinator owns one objective on one execution host. Workers use fresh
native contexts and exact-base worktrees. Independent coordinators may share a
repository through admitted sibling project scopes and the common capacity and
write-claim owner in `automatic-projects.md`. Equal/prefix scopes conflict.
Cross-host workers remain outside this contract. Worktrees share Git objects and refs and are not security sandboxes.
Native permissions, runtime leases and owner-specific cleanup remain required.

The optional [final-validation isolation owner](final-validation-isolation.md)
admits only reviewed checkout-local validation subjects. It preserves the global
default and checks worker/evaluator/runtime compatibility in both admission orders.

## Frozen policy

Before `prepare-specs` or `prepare`, the coordinator may invoke the private
`configure-policy` transition with `--worker-limit W`, `--wave-task-limit B`
and `--worker-worktree-limit P`. SDLC defaults are W=8, B=2W and P=4W;
Implement defaults to W=4. Require positive integers and W <= B <= P; SDLC
worker limits have an operator guardrail of 64. The owner freezes `execution-policy.json`; its digest
joins the execution basis. Repeated configuration must match exactly. Missing or
changed policy after ownership starts requires recovery, never reconstruction.

W bounds active native workers. B bounds tasks in one immutable dependency wave.
P bounds physical worker worktrees plus reserved/uncertain allocations across
all executions in the run, including integration and composition candidates.
Factory candidates have independent isolated integrations; ordinary Implement
retains its single integration owner. Prior owners must prove exact cleanup
before physical capacity is released. Reserve the entire wave
before allocating its first worker. Queued reservations, active workers, completed
workers awaiting validation, superseded and interrupted resources consume budget.
Exact path, registration and ref absence is required to release physical capacity.
Reconcile retained resources through their owners; never delete to manufacture room.

The private `observe-capacity --native-slots N --evidence <bounded-reference>`
transition binds host, run, current coordinator and observation time. N means the
**total concurrent workflow workers currently supported**, including active
workflow workers, not additional free slots. Derive it from the actual native
host/session observation. It expires after 60 seconds. Zero waits; missing,
stale, foreign-session or unknown observations permit at most one total worker.
Refresh before arm/refill; reduced capacity drains existing workers. CPU count
is not a native concurrency limit. Keep the independent host-memory floor active.
Never infer observed parallel execution merely from configured capacity.

The read-only dispatch projection uses the current run's fresh native-capacity
observation instead of its own previously recorded reservation ceiling. Other
active runs' recorded ceilings and all held worker counts still constrain the
projection. Missing or stale observations retain the canonical fallback, and CPU
and memory gates still apply. Allocation remains subject to the reservation
owner's current checks; projected room never grants a reservation or launch.

An empty selected wave with only fresh, unallocated ready tasks may return the
ordinary empty assignment list immediately when the existing CPU, memory or
native-capacity policy denies allocation. The coordinator is still authenticated;
direct wave identity, frozen policy and reservation observations are checked.
Preparing waves, active selected assignments, uncertain allocations and
interrupted reservations follow the full owner path, including replay at zero
fresh capacity. Independent active peer waves are not changed.

This early result is resource deferral, not successful basis or readiness
validation: those errors may become visible only after resources permit the full
path. Every positive probe repeats the existing authoritative admission checks
and fresh resource gate. The explicitly marked, mutation-free early return skips
full advisory statistics reprojection while retaining bounded timing counters.
Other empty returns may change wave state and still record statistics.

Capacity observation authenticates the current coordinator and publishes an
atomic host/run/session-bound snapshot under a dedicated observation lock. The
CLI does not hold the lifecycle lock for this observation, allowing refreshes
during long admissions. A changed coordinator or run during observation rejects
publication; a later handoff makes the old-session observation conservative
through the existing consumer checks. Observation never grants launch authority
or replaces objective, claims, CPU, memory, or reservation validation.

Worker start, recovery claim, heartbeat and task-acceptance admission acquire the ordinary
lifecycle lock at their owning entry point. Transient acquisition contention waits without replaying effects;
body failures, cancellation and unrelated errors propagate. The worker validates
current authority and scope after acquisition. Waiting does not publish a fake
heartbeat, extend a deadline, establish health, or prove useful progress. Other
transitions retain their existing acquisition rules and all mutations remain
serialized. Acceptance receipt publication and interruption cleanup use the same
acquisition-only waiting rule, preserving the original trial. Expensive admission
verification still runs under its owner lock.
Task acceptance retains its two-trial limit. A third distinct request waits
outside the lifecycle lock at a one-second cadence, rechecking current worker
authority before reservation. An already-active trial for the same assignment
requires recovery; waiting cannot authorize duplicate checks or fake liveness.

Read [software factory](software-factory.md) for concurrent candidate activation,
shared epochs and native identity-first reservations.
Read [stopped helper cohorts](stopped-helper-cohorts.md) for exact helper adoption
across stopped allocations without granting worker recovery authority.

Verify fresh-context, explicit command-cwd and effective support-path permissions
before arming. Native tools can satisfy cwd through their execution tool and
paths through inherited grants; missing spawn setters alone do not require a
CLI fallback. Follow the shared [launch contract](workflow-contract.md).

## Frozen executable acceptance

SDLC also requires the separate [task acceptance policy](task-acceptance.md),
with checks before worker success and explicit deferred obligations. Implement
keeps the validation contract below. Requested integrated UAT follows the shared
[optional UAT policy](optional-uat.md); it is not a default worker obligation.

Alongside every locked Markdown plan, create `<plan>.validation.json` before
preparation. Its `workflow/validation-plan-v3` object has `task_checks`,
`wave_checks` and `final_checks`, with exactly every task ID represented. Each nonempty check list
contains unique `id`, explicit `argv`, `execution_policy` (observation interval
and null deadline), and
`environment_keys` (only PATH, LANG, LC_ALL and TZ). `{python}` selects the current
Python executable. Commands execute at the target Git checkout root, including
for nested selected projects. Select the project directory explicitly inside
the command when required; relative executable paths also resolve at Git root.
No shell interpolation or secret values belong in this plan. For example:

```json
{
  "schema": "workflow/validation-plan-v3",
  "wave_checks": [{
    "id": "combined-tests",
    "argv": ["{python}", "-m", "unittest", "tests.test_feature"],
    "execution_policy": {"observation_interval_seconds": 30, "deadline": null},
    "environment_keys": ["PATH"]
  }],
  "final_checks": [{
    "id": "complete-behavior",
    "argv": ["{python}", "-m", "unittest", "tests.test_feature_end_to_end"],
    "execution_policy": {"observation_interval_seconds": 30, "deadline": null},
    "environment_keys": ["PATH"]
  }],
  "task_checks": {
    "TASK-001": [{
      "id": "task-acceptance",
      "argv": ["{python}", "-m", "unittest", "tests.test_feature"],
      "execution_policy": {"observation_interval_seconds": 30, "deadline": null},
      "environment_keys": ["PATH"]
    }]
  }
}
```

The shared launch owner reads the worker's immutable execution basis and checks
the original validation-plan digest before embedding only that task's check
definitions and Git-root working directory in the prompt. Keep explicit argv,
timeouts and environment keys; `{python}` names the launch interpreter. Missing,
changed, foreign or symlinked evidence blocks launch. Do not borrow the current
coordinator's plan for an older assignment or ask workers to guess sidecar paths.
These definitions grant no early-check or retry authority and do not replace
independent acceptance after native termination.

Task checks prove the selected unit. Common wave checks prove integration at each
completed wave; choose checks that can truthfully pass before later dependent
behavior exists. Final checks prove the complete slice and its source criteria.
Final validation, aggregate composition and delivery run that frozen final list.
Source coverage must name final-check IDs before preparation. A component wave
can pass while final acceptance remains incomplete; its receipt cannot substitute
for final proof. Never use conditional success, skipped required assertions or a
narrow component check to claim the complete criterion.

New plans use only v3. Frozen v2 plans and receipts retain their original
interpretation for historical verification; their wave checks were also their
final checks. Do not rewrite those records or admit a new v2 plan. A changed
current plan requires its ordinary owner and a fresh immutable basis.

Choose checks that actually prove task, combined and final acceptance. A zero-exit
placeholder, the worker's narrative or a file-existence check is insufficient
product evidence. The plan digest is frozen in the basis; changing it requires
the existing replan owner. Runner output is bounded and only digests enter receipts.

For a proven integrated `PLAN_DEFECT`, the existing failed-wave owner retains
the exact failed producer receipt and archived validation plan. After counted
repair admission, create an adjacent locked plan and a private
`<plan>.validation-review.json` with exactly these keys:

- `schema`: `workflow/validation-plan-review-v1`.
- `classification_id`, `dispatch_id`: the canonical active repair authority.
- `failed_receipt_sha256`, `prior_validation_plan_sha256`,
  `replacement_validation_plan_sha256`: compact canonical JSON digests using
  `workflow_validation.digest`.
- `replacement_plan_sha256`: the replacement Markdown bytes digest.
- `objective_sha256`: the current accepted objective revision digest.
- `requirements_sha256`, `design_sha256`: unchanged canonical spec digests.
- `criteria_unchanged`, `source_read_only`: both literal `true`, established by
  the coordinator's actual review of original and corrected commands.
- `summary`: a bounded explanation of the command defect, unchanged acceptance
  and equivalence review; no test-success assertion or sensitive material.

This path changes only combined-check `argv`. Preserve every wave check ID,
order, timeout and environment key, and all previously frozen task checks.
The execution owner archives the review and rechecks it at dispatch and
resolution. Other plan changes require their own supported route; a review
cannot waive a check. Append diagnosis-bound corrective tasks; the scheduler
places them before untouched future work without rewriting existing task
definitions. A command-only correction may return `verified_no_change`, with
independent task and combined acceptance, without a cosmetic commit. Failed
wave and original receipts remain immutable; successful correction adds a
separate resolution, then all invalidated gates run again.
Further counted command corrections retain each failed plan and review;
resolution checks their complete chain to the successful producer plan.

## Changed and unchanged results

Workers return `implemented`, `verified_no_change`, `replan_required` or `blocked`.
Both success proposals require empty spec gaps and complete evidence. A no-change
proposal says the exact frozen base already meets acceptance; it never authorizes
an empty or cosmetic commit. Normal worker start/heartbeat/deadline limits apply.
After independently observing termination and released runtime leases, ingest the
native result. For no-change, invoke `validate-target` with the exact run, execution,
wave and task before `task-finish`. Independent checks run after the worker stops.
They cannot renew or retroactively excuse a late worker attempt.

The read-only `dispatch-status` view observes current-attempt canonical result
receipts and their bound termination records without querying native liveness.
Blocked or replan results retain workflow running counts and reservations, but
suppress new launch hints for the affected execution and suggest its failure
classification owner. A current repair bound to that exact receipt instead
suggests `continue-repair`, as does validated typed helper-peer coverage for that
exact receipt. Peer hints retain their source execution and dispatch identities;
shared cause or cohort membership alone does not establish coverage.
Result intake and runnable independent executions
retain precedence. These hints neither release slots nor grant repair authority;
the selected owner rechecks current evidence, claims and existing repair budgets.
If a prepared execution's pending repair review otherwise leaves it without an
action, the view suggests `review-next-phase-and-conflicts`, bound to its selected
wave and observed repair-record digest. The repair blocker remains: this is an
owner review hint, not verified readiness or permission to allocate. Existing
specific repair/intake actions and runnable independent work retain precedence.
Published helper and baseline revisions preserve the exact prior-attempt receipt
provenance. Claims follow each selected predecessor, including a baseline's
immediate prior helper assignment; result evidence remains bound to its issuer.
Pending revisions remain reserved and report their actual workflow state.
Incomplete or invalid cohort or baseline publication makes the view unavailable,
with no dispatch hints, until the owning workflow reconciles publication.

For blocked SDLC results, fresh-worker recovery requires the exact counted
classification and current target binding in
[`workflow/recovery-authorization-v2`](workflow-contract.md). Authorization and
transfer both recheck this authority. The classifier's private
`capture-worker-failure` operation derives the complete current binding from the
canonical blocked receipt. New failure records and repair dispatches recheck
that binding before writes or budget charges; historical replay stays idempotent.
Preserve original failure receipts; a
second blocked attempt requires its own classification. Interrupted workers
without a result and ordinary Implement use their existing recovery contracts.

An intervening repair can suspend the counted repair that owns a corrective
wave. After fresh worker verification and termination, complete the intervening
dispatch first. The classifier owner restores the exact parent and returns
`resumed_dispatch_id` only when all obligations are covered. Refresh checkpoint
pointers, produce fresh combined validation and complete the wave normally.
Active authority checks, failure history, budgets and later revalidation remain.

The internal result records status, verified head/tree, native receipt and optional
commit. An implemented task has one direct-child commit; no-change has no commit,
no changed paths and an independently admitted acceptance receipt. Both become
`finished`, release native slots only through admission, and participate in stable
`integrated_task_ids` order. No-change integration records disposition without a
merge. Dependencies become ready only after the full wave is validated and cleaned.

After `wave-integrate`, run `validate-target` without a task and pass its receipt
to `wave-complete --receipt`. This applies to mixed and entirely no-change waves.
Receipts bind run/execution/wave/basis, exact head/tree, complete task-result set,
frozen check definitions, evaluator and environment identities, and outcomes.
Producer admission is immutable; replay reconciles exact sealed artifacts without
rerunning checks or replacing historical proof. Long checks hold a dedicated
operation lock, leaving peer heartbeat and completion transitions available.
Evaluator lookup resolves relative and empty `PATH` entries against the target
checkout, so the executable identity records the program actually launched.

Every validation operation records intent before effects. The first failed check
stops the check sequence; failed or interrupted evidence remains. Use existing
failure classification and corrective replan ownership before another trial;
never erase an operation to rerun it. Final product qualification remains a
separate gate with its own target, environment and intervention semantics.
Running validators and unproven evaluator termination retain ownership: they
block coordinator transfer, replanning, retirement and target cleanup. Seal a
receipt only under the coordinator identity admitted at start. A stopped producer
alone does not prove evaluator termination; retain unknown ownership for recovery.

## Recovery and rollout

Native subprocess cleanup pins the process-group identity until final signaling,
checks descendant quiescence on success and failure, and retains resources when
termination is unproven. Escaped sessions, containers and remote jobs require their
own owner stop receipts. A direct child exit alone is insufficient.

Install both coordinators, shared Worktree helpers and verifier consumers together
after active writers are quiescent. Old coordinator/result/reservation schemas
fail with upgrade-required or invalid-state errors and retain their artifacts;
there is no migration shim. Deterministic Git and subprocess tests prove local
contracts. Disposable installation checks prove packaging only. Native overlap,
laptop resource behavior and larger-host operation require separate runtime trials.
