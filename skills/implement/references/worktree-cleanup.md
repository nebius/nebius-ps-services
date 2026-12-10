# Slice closure and safe worktree cleanup

Cleanup is part of accepted Implement work, not an age-based disk sweep.
The lead owns decisions and native Git operations. Use the existing private
checkpoint for identities, receipts and pending operations; add no scheduler,
database, daemon or second task ledger.

## Two baselines and the slice barrier

The human checkout receives authorized outside-project edits immediately and the
selected project's isolated delta at authorized final delivery. It may contain
unrelated staged and unstaged work and remains available to its owner. The task owns one
separate persistent baseline branch/worktree. That baseline is clean, committed
and points to the last accepted slice; never edit it in place.

For each selected-project slice:

1. Record its predecessor baseline commit and exact current acceptance criteria.
   Create an ephemeral integration candidate from that commit. Authorized
   selected-project workers use separate ephemeral worktrees with frozen assignment inputs.
2. Run independent tasks in parallel within this slice. Reconcile worker deltas
   serially into the candidate against their assignment preimages. Do not replay
   seeded dirt or treat the newest file as the automatically correct version.
3. Resolve overlaps, review and align the combined candidate. Bind the required
   checks to its exact tree. Changes after validation require affected checks
   again; individual worker passes do not validate the combined result.
4. Use the installed commit owner's native Implement transaction for one
   normal-hook local acceptance commit, with the exact selected-project scope and
   predecessor. Exclude outside-project changes; their direct human-checkout
   edits do not wait for this barrier or its finite commit allowance.
   See [the commit owner](../../commit/references/implement-local.md). Existing
   committed branch history uses an explicitly recorded parent and a normal
   merge in the candidate; do not default to cherry-picking or squash copying.
5. With no baseline writer, verify its branch, HEAD, registration and clean
   index/worktree, then fast-forward to the exact accepted commit using native
   Git with autostash disabled and ignored-file overwrite forbidden. Reject
   divergence; reconcile in a new candidate. Verify baseline commit/tree and
   cleanliness after promotion. A commit on another branch is not promotion.
6. Quiesce and retire the slice's candidate and worker lanes using the checks
   below. Persist the receipts and verify no ephemeral lane/ref remains.
   Only now mark the slice closed and start the next slice from this baseline.

Keep the commit-owner task active through promotion and retirement. Verify that
the terminal commit released its reservation before removing the candidate; an
interrupted release must be reconciled while that candidate still exists. If
cleanup exposes an in-scope defect, the active owner can allocate a distinct
finite repair without reusing the consumed slice. Complete and close any repair
children, then close the parent task last. A closed task cannot allocate repairs,
and an application-only task cannot grant unrelated skill commit scope. An
authorized outside-project source repair proceeds directly in the human checkout
under its existing authority, without widening the application commit allowance.

The state summary distinguishes candidate, validated, committed, promoted,
cleanup-pending and closed. These are facts in the existing checkpoint, not
an execution engine. Resume reconciles the first incomplete transition. A
committed/promoted slice with unfinished cleanup must finish cleanup before
next-slice dispatch. Missing proof holds closure instead of manufacturing a
successful empty-worktree count. Independent lightweight diagnosis may continue.

## Eligibility before removing a tree

Create a concrete deletion plan with exact absolute paths, Git common directory,
worktree registration, branch, HEAD, captured source/index identity, contribution
disposition and destination evidence. Inspect every entry, including:

- All tracked, staged, unstaged, untracked and ignored content, links, file modes,
  nested repositories and submodules. A clean status without ignored/untracked
  inspection is insufficient. Do not classify a whole directory as disposable
  merely because its name is `.venv`, `node_modules`, `tmp`, `build` or `dist`.
- Unique source and evidence. Record whether it was accepted and delivered,
  already integrated, explicitly superseded by an identified descendant, or
  deliberately retained outside the retiring tree. Unresolved contributions
  block removal. Backups alone prove recoverability, not delivery or acceptance.
- Active agents and owned subprocesses, containers, browsers, mounts, editors
  and task references. Require current quiescence evidence from the relevant
  owners and observations. Idle handles, old checkpoints, missing processes or
  a single open-file scan alone do not establish that all consumers released it.
- Source preservation before reconciliation. Retain actual nonsecret dirty
  bytes, index intent, modes, link targets, necessary evidence and Git history
  outside retiring paths. Verify hashes and representative restoration. Keep
  secrets only in their intended protected location; never sweep them into a
  general source archive. Unknown or unsafe content remains in place.

Generated artifacts may be removed only after proving their disposition and
that no live consumer or required evidence depends on them. Prefer the tool's
scoped cleanup path. Recheck exact descendant identities immediately before
removal; never follow an untrusted link outside the owned root. Preserve failures
and budgets independently of disposable logs or environments.

## Native removal and ref retirement

Recheck the complete entry immediately before each effect. Refuse changes in
registration, branch, HEAD, content, ownership, locks, mounts or consumers. Never
remove the human checkout, persistent task baseline, another project, unrelated
branches, unknown paths or remote refs under a worker cleanup allowance.

First leave the retiring working tree/index clean using only reviewed task-owned
operations after its changes have their verified destination. For historical
uncommitted workers, retain their accepted/superseded delta and exact restoration
preimage before reverting that scoped delta to their registered HEAD. Do not
use blanket reset, stash, clean, recursive forced deletion or forced worktree
removal. Unknown ignored content remains a blocker. A refusal from ordinary
`git worktree remove <exact-path>` is a reason to inspect, not add `--force`.

After native removal, verify both directory absence and registration absence.
Then recheck the exact branch object and all remaining registrations/references.
Use ordinary `git branch -d <exact-branch>` for a merged, related branch. Never
delete a ref based only on its name or age. A branch whose history is still
unmerged needs history-preserving reconciliation or an explicit exact-ref
retirement decision; do not silently replace `-d` with `-D`. No remote deletion
or broad prune is implied. Stale administrative records require separate exact
diagnosis; `git worktree prune` is not source cleanup.

Journal each completed effect in the existing checkpoint. If interrupted after
removal, compare the recorded identity with current absence before retrying;
absence is a no-op only for that recorded target. Preserve mismatches and report
them. Finally re-enumerate registrations, owned directories and related refs.

## Final delivery and accumulated-work recovery

At task completion, reconcile only the selected-project delta of the accepted owned baseline with the human
destination's current state in an isolated candidate. Reuse existing delivery
authority, preserve unrelated files and staged/unstaged distinctions, validate
the combination, then perform the controlled exact delivery. Verify the
destination before retiring the persistent baseline and task branch. Never
declare the whole repository clean if unrelated human changes remain.

Recover authorized outside-project deltas from older owned worktrees promptly,
without waiting for task completion. Preserve source first; reconcile each delta
against its actual recorded task/assignment inputs and current human bytes,
including captured or uncommitted inputs rather than assuming HEAD is the base.
Validate overlaps, recheck affected preimages and record delivered paths in the
existing checkpoint. Already-present results are no-ops; exclude these paths
from selected-project commits and final delivery. Do not move human HEAD, replay
seeded dirt or install stale outside-project source from an old worktree. Read
outside-project repair and installation source from the current human checkout.

For an explicitly authorized recovery of older parallel and serial worktrees:
inventory first, preserve source and Git history, reconstruct dependency and
assignment order, account for every contribution, prepare conflict resolutions
against the appropriate current destination without overwriting it,
validate, deliver, then retire each eligible tree/ref. Do not restart from scratch
or replay every full-tree diff. Preserve other-project work and unknown owners.
The honest target is zero **extra task-owned** trees/branches; the human checkout,
its branch and unrelated local/remote refs survive. Report any concrete hold
with its exact preservation or ownership reason, never force the count to zero.
Retained registered workflows keep their explicit owners and controls; this
ordinary Implement routing rule does not change their allowances or records.

Sources: [Git worktree](https://git-scm.com/docs/git-worktree),
[Git merge](https://git-scm.com/docs/git-merge),
[Git branch](https://git-scm.com/docs/git-branch).
