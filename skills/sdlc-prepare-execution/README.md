# Prepare SDLC Execution

`sdlc-prepare-execution` is an explicit-only Agentic SDLC phase installed with
the other repo-owned skills. It runs after a feature plan is locked and before
TDD.

It validates the plan's stable task graph, creates deterministic dependency
waves, and prepares one persistent integration branch/worktree under the
private SDLC run directory. Later implementation workers receive separate
branches and worktrees from that integration line; the project branch does not
advance again until the final evidence-gated fast-forward promotion.

Preparation writes `workflow/execution-coordinator-v3`. In unmanaged mode it resolves the actual
`origin` default and creates the deterministic run promotion branch when the
clean checkout is still on that default. In a managed `worktree` child it uses
the exact local child branch and `HEAD` without fetching or resolving a remote
default.
Obsolete persistent-lane state fails before mutation and remains preserved.

The exact folder initialized by `sdlc-start` is an enforced monorepo boundary:
Git worktrees contain the full repository, but claims, worker cwd, and changes
must remain under that folder. The coordinator supports explicit interrupted
worker transfer, resource-free future-wave replanning, sensitive-content gates,
and a shared Agentic SDLC lease when running inside a managed outer worktree.
Corrective replanning holds the transition lock, preserves full definitions and
digests for every active or completed task, and appends only resource-free
future waves. An integrated coordinator can prepare an appended planned wave
after all preceding waves are done; it preserves the existing TDD and integration
lineage. Sealed, promoted, or completed execution cannot be reopened.

The execution-owned canonical-spec resolver selects the registered integration
scope during execution and the exact delivered destination after promotion. Delivery
evidence published by the canonical owner is settled through refinement
verification and unchanged-plan replanning before sealing. Material changes still
require a new plan. Refinement checks the recorded integration HEAD; execution
transitions retain their existing journal recovery checks. Primary spec drift,
unsafe records, foreign worktrees and incomplete final cleanup fail closed.

Failed combined checks use `wave-fail` with canonical classifier and counted
dispatch identities. It retains a permanent failed-wave receipt and retires
only clean reachable worker resources. An unresolved failure admits only its
diagnosis-bound corrective wave. Passing corrected combined checks creates a
separate digest-bound resolution; stale or missing proof blocks promotion.

The shared lease is schema v5 with `active` and terminal `released` states.
Promotion persists Git, lease, local interop, then coordinator state in that
order; resume reconciles exact durable identity across every boundary. Release
requires a clean exact outer head and absent internal resources and leaves a
receipt until the outer worktree is removed.

The phase never implements product behavior, pushes internal branches, or
force-cleans resources. Interrupted or unsafe resources remain recorded for
exact recovery.

The private helper exposes `prepare`, `seal-tdd`, `replan-future`,
`wave-prepare`, `wave-refill`, `task-admit`, `authorize-recovery`, `task-arm`, `task-start`, `task-heartbeat`,
`task-watch`, `task-requeue`, `task-recover`, `task-result`, `task-finish`, `wave-integrate`,
`wave-complete`, `wave-fail`, `seal-feature`, `promote`, `release-outer-lease`,
`complete-outer-integration`, and `status`.
It is an internal state-transition surface, not a public SDLC CLI.

An armed task may return to the queue only after the coordinator has stopped
the worker process group and supplies the exact recorded dispatch timestamp.
The task must still be attempt zero with no session claim, at the clean assigned
base and with no changed paths. Pre-start moved `HEAD`, out-of-claim paths,
gitlinks, or tracked symlinks are scope violations; only allowed in-claim dirt
is a pre-start mutation.

The shared `task-arm` launch envelope and `task-result` ingestion receipt apply
to both Implement and SDLC. Only a current implemented receipt may reach
`task-finish --receipt`; native termination remains independently observed.
Before it commits, `task-finish` persists an exact assignment/tree/message/
evidence intent including the worker-result receipt digest. A retry adopts only the matching clean direct-child commit and
reuses only an exact matching result, which closes both commit-to-result and
result-to-task-state crash windows without accepting worker-created history.

For a corrective assignment, `task-finish --oracle-evidence-json` must name
the assignment's exact regression oracle, a `passed` outcome, and an evidence
reference. The helper binds that proof to the diagnosis and the
coordinator-created task commit in
`workflow/worker-result-v4`; missing or mismatched proof fails closed. Each immutable assignment
also binds the accepted root-intent digest and canonical project-spec receipt;
worker results carry typed `spec_gaps` for root-coordinator reconciliation.
Worker path inventories disable Git rename folding so protected source paths
cannot disappear behind an allowed destination, and all gap text uses the same
sensitive-evidence scanner as validation and commit metadata.

The generic credential-assignment screen distinguishes bounded, parseable
unquoted lookup/call expressions from literal values, so CSRF cookie access and
runtime secret generation can pass. Quoted literals, malformed expressions and
provider-specific credential patterns remain blocked.
