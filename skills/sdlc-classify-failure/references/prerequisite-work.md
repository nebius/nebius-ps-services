# Prerequisite Work Before Repair Revalidation

This classifier-owned continuation permits already-planned work to establish the
stable integration commit required by repair revalidation. It is not a new repair
dispatch, a second cursor, or permission to alter the locked plan.

## Admission

Begin only after a successful repair, with no suspended parent, an untouched
revalidation cursor at position zero, no gate receipts or commit binding, and
quiescent execution. Derive the complete remaining task closure from the current
frozen plan. Future tasks must be unallocated and resource-free.

Bind immutable admission to the current run and execution, classification and
completed repair dispatch, complete invalidation inventory, cursor digest, plan
and sidecars, settled basis and factory epoch, initial integration HEAD, task and
wave definitions, claims, dependencies and completed predecessor admissions.
Ordinary same-plan helper settlement may precede admission; it grants no gate
credit. Refresh coordinator steering after admission because its inputs change.

Keep admission, assignment permits and completion outside the existing repair
control and cursor. Preserve their bytes, lifetime budgets and immutable history.
Use the normal owner transition rather than writing private state directly.

Coordinator-only actions in `scripts/repair_control.py` are:

```text
begin-prerequisite-work --run-dir <run> --execution <execution> --cursor <cursor-sha256>
complete-prerequisite-work --run-dir <run> --execution <execution> --receipt-sha256 <admission-sha256>
```

These are private transitions, not public skill commands. The selected receipt,
immutable admissions, assignment permits, completions and invalidations live
under `repairs/<execution>/prerequisite-work/`. A pointer alone is not authority;
the owner verifies its complete immutable chain and current live bindings.

## Dispatch And Execution

One canonical predicate governs phase publication, selected-execution Stop,
dispatch hints, allocation/refill, native arming and first claim. While admitted,
routing may select the typed readiness preflight or normal implementation for
only the frozen remaining closure. Each allocated assignment needs its immutable
digest-bound permit; historical assignment schemas remain unchanged.

Observation is read-only and bounded. Effect owners independently recheck current
authority. Keep native capacity, shared reservations, CPU and memory admission,
write claims, runtime leases, original acceptance and serial-wave barriers.
Independent tasks within a wave and independent slices may use available capacity
under these same rules. A continuation does not reserve extra worker slots.

For fairness selection, the classifier may separately prove that an exact wave
under an ordinary authenticated pending revalidation cursor cannot allocate.
This bounded, read-only proof supplies no execution authority. Worktree may
exclude only the exact completed-empty running wave produced by normal
allocation, with all tasks ready and its complete physical reservation retained.
Authenticate frozen-plan membership, coordinator selection, the unchanged
integration commit and reservation identities. Require no worker reservation,
assignment, attempt, launch, recovery, runtime lease or interrupted effect;
verify absence of derived worker paths, Git branches and worktree registrations.
Acquire the project transition lock before the shared capacity lock, including
direct reservation callers. Perform bounded local and Git proof before the
capacity lock and recheck shared membership under it. Preserve physical charges,
queue position and fairness counters so restored authority restores its place.
Missing, stale, corrupt, partial or unsupported proof permits no exclusion.
Other-run waiters and diagnostic fairness retain their existing rules.

Reject gate recording, sealing and promotion while prerequisite work is active.
Do not record an early plan gate against a commit that the remaining tasks must
change. Missing or partial publication, stale plan/basis/epoch/cursor, changed
claims or acceptance, unrelated tasks and missing assignment permits fail closed.

## Completion And New Failures

Completion requires ordinary task acceptance, native termination, finish and
independent admission, integration, combined validation, completed waves and
resource quiescence. Bind their exact immutable evidence and final integration
HEAD. Return to the original first gate with the same untouched cursor and all
original obligations. Each gate then needs fresh owner evidence at the stable
final commit; prerequisite completion itself satisfies none of them.

A new failure invalidates further admissions through the old receipt. Normal
result intake and safe teardown of existing workers remain available. Preserve
the failed continuation as history; it cannot reactivate automatically under a
later classification, dispatch or cursor. Exact interrupted admission/completion
replay reuses verified receipts without duplicate work, gate credit or reset.

## Qualification

Use real Git to reproduce the gate-before-final-commit deadlock and exercise the
ordinary task lifecycle through fresh final-HEAD gates. Cover two independent
tasks followed by a dependent wave, stale and partial bindings, unrelated tasks,
missing permits, early completion, active gate denial, and failures between
admission, arm and claim. Verify interrupted publication replay and exact cursor,
budget and history preservation. Distinguish source tests, installation parity
and native continuation; synthetic termination does not prove native execution.
For the fairness filter, use normal wave preparation to reserve physical
resources and complete with no worker grant, then complete the head's repair and
reproduce its prohibition blocking an eligible same-run follower. Verify
unchanged physical charges and history, and restored original priority. Direct
reservation API tests alone do not qualify this path. Exercise orphan Git refs,
frozen-plan mismatch, interrupted reservations, active or allocated workers,
unknown and other-run cases, resource denial and project-before-capacity races.
