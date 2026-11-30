# Supplemental Process Cases

These cases preserve detailed workflow and output-quality expectations.
`trigger-prompts.csv` is the sole canonical trigger authority; this document
does not define skill routing.

## Canonical Routing Coverage

Fresh routing checks use CSV rows `worktree-positive-01` through
`worktree-positive-09` and `worktree-negative-01` through
`worktree-negative-09`. This supplemental file intentionally defines no
additional routing cases.

## Expected Boundary

- Locked-plan preparation with omitted capacity uses the selected run policy,
  including a nondefault policy. Invalid explicit capacity and policy conflicts
  deny before candidate allocation; omission never creates a second default.
- The skill requires an explicit `$worktree` invocation.
- A Implement or Agentic SDLC handoff reports the exact command and
  stops; its coordinator, next-skill state, and Stop hook do not count as the
  user's explicit invocation.
- No action means `add`; no compatibility aliases are accepted.
- With no task description, `add` derives the task slug from the resolved
  project-directory basename, so invocation from `skills/` creates a
  `project-skills-<6-hex>` worktree and `feature/skills-<6-hex>` branch.
- `add` requires the complete primary checkout to be clean and captures the
  exact current named non-default local source branch and `HEAD` without fetch.
- `--project` selects the initial directory and label only; it is not a
  checkout, staging, or changed-path boundary.
- After `add` or exact `--reuse`, the agent sets subsequent development tool
  calls to the returned `scope_cwd` and re-observes the child branch there.
  It does not claim that a subprocess changed the parent shell, Codex workspace,
  or editor window, and it does not launch an editor implicitly.
- A nested Implement or Agentic SDLC lease blocks outer integration and
  removal until final alignment and internal cleanup release it. Any recorded
  lease participation also makes later child dirt ineligible for auto-commit.
- `integrate` runs only from the primary checkout. Its read-only preflight may
  order one eligible ordinary child commit followed by one source commit before
  it freezes exact clean heads; active attempts and restart never auto-commit.
- The first delegated commit creates a durable source-scoped preparation claim.
  Competing reservations, preparations, nested lease acquisition, removal, and
  source publication block until exact candidate reservation or explicit claim
  abort. Orphan candidate resources always block.
- Each commit binds the reviewed staged tree to the resulting commit tree. A
  hook-modified tree requires complete actual-commit review and exact head/tree
  acknowledgement before candidate creation.
- A successful automatic commit remains local history if a later step fails;
  retry observes it instead of resetting or duplicating it.
- Direct managed-child push or PR creation is rejected; publication happens
  only from the accumulated source branch.
- `integrate` uses one durable private candidate, preserves conflict recovery,
  requires non-mutating combined validation, and advances the source only by
  ff-only promotion of the exact two-parent candidate.
- `remove` does not discard unproved, dirty, advanced, or rewritten work.

## Shared issue continuation

Verify ten attempts per distinct issue within a feature, recurrence without reset,
queueing on the tenth failed repair, and ordinary verification after a successful
tenth repair. Adopt existing controls without changing historical receipts.
Defer a quiescent failed candidate and proceed with a proven independent slice;
retain true dependency/phase barriers, capacity claims and incomplete outcomes.
Review queued issues at the end without renewing repair allowances.

## Counted support-helper recovery

The classifier may request a read-only stopped-context proof for a typed
suspended recurrence. Verify the exact current assignment, blocked receipt,
termination, quiescence, candidate and unchanged non-helper inputs; require the
complete passing review for any helper delta. Revalidate the frozen proof and
reject candidate, review, helper, selected-basis or ownership drift. Prove that
this read does not publish state or let ordinary worker actions use a stale basis.
The classifier retains causal identity, lifetime spend and parent restoration;
this proof never completes an old repair or authorizes a worker.

An exclusive blocked single-task wave may use the private helper revision owner
after actual native termination and lease release. Preserve the original basis,
assignment, candidate and blocked receipt; reject foreign or partial helper
closures, changed criteria, reused identities and competing active tasks. Replay
interrupted publication exactly, then require a fresh native recovery claim and
ordinary acceptance before success. Local fixture tests do not prove native
activation. Source screening trusts only the admitted base and rejects hidden
index flags and newly introduced sensitive material without changing the index.

## Mechanical baseline revision

A counted active-task validation defect selects exact admitted Python files
outside the blocked worker's claims. Require real blocked-result binding,
termination and released leases. Freeze formatter identity/configuration/output;
reject semantic or pragma changes, hidden index flags, protected harnesses,
unrelated staged changes and drift in retained candidate bytes. Seal only reviewed
baseline files, preserve old assignments/results/basis, then append a fresh task.
An exact reviewed helper closure may enter revision without a replacement native
claim. Exercise interrupted commit replay, fresh basis creation, counted nested
between-waves repair and historical termination replay under a synthetic successor.
These deterministic cases do not prove installed or native product acceptance.

## Candidate-test eligibility and recovery

Start with genuine pre-preparation write claims and frozen policy, seal baseline
tests normally, then change or add candidate tests and intake a blocked worker.
Pure eligibility must bind the exact candidate and before/after file evidence
without publishing state. Refuse foreign coordinators, missing native termination,
runtime/evaluator activity, helper drift, protected harness/input files, unchanged
or deleted paths, symlinks/hardlinks, mode changes, binary or oversized source.
Recheck before recovery authorization and claim; candidate/index drift must deny
without a new claim. After a successful fresh claim, authorized test edits must
not invalidate heartbeat or historical charged-repair observation. Exercise the
actual classifier capture, diagnosis, count and recovery separately from Worktree
unit seams. No local case claims native activation or product acceptance.

## Scoped resources and independent initial test authoring

Retain the global migration/database exclusions. Admit two disjoint future tasks
only when a plan-bound review proves isolated source ownership and retains their
runtime lease domains, exact write claims and original acceptance. Reject missing
or altered evidence, changed source-copy bytes, sidecar drift, unexplained global
claim removal, equal runtime scopes, shared paths and started-task changes.
Exercise ordinary prepare and future replan, including same-plan replay.

With one fixture-native worker active, observe a separate prepared, unsealed,
unallocated TDD candidate under the real project lock. Author only its frozen
test paths; verify all owner records stay unchanged. Deny foreign coordinators,
production edits, symlinks, stale plans, shared runtime claims and sealed or
allocated candidates. The observation grants neither runtime effects nor a
persistent worker reservation. Native product overlap requires separate actual
sessions and normal task and aggregate acceptance; configuration is not proof.

## Future dependencies across a quiescent cohort

Retain completed history, a canonically deferred failed execution and a clean
prepared candidate with planned waves but no allocations. Revise only positively
reviewed dependencies on untouched future rows. Preserve registered rows, full
source coverage, phase exits, acceptance and all deferred evidence and budgets.
Include a completed execution that predates phase/factory registration; never
create retrospective state to make its history look current.
Reject a promoted `done` coordinator that has no verified local completion.

Verify that the old prepared binding denies admission, explicit candidate rebind
still leaves a planning fence, and only a distinct locked-plan replan restores
normal admission. Same-plan settlement is insufficient. Deferred work remains
excluded from eligibility. Reject dirty, sealed, allocated or active-resource
cohorts, changed protected rows and tampered proof; replay interrupted publication
without a second objective or epoch transition. This does not prove native
parallelism or provide an undefer operation.

## Prelaunch helper adoption

The internal factory owner can revise a sole clean allocated attempt-zero
assignment only before any dispatch or claim. Typed source-review intake and
counted repair precede the append-only basis/assignment selection. Original
records remain immutable. Public Worktree invocation rules are unchanged.
Ordinary native capacity, first arm and claim still apply; completion stores
and rechecks the immutable first-claim proof. Started, dirty, nonfactory,
competing, unreviewed or runtime-active contexts deny without resetting tasks.
