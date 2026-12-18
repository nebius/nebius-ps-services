# Slice closure and safe worktree cleanup

Cleanup is part of accepted Implement work, not an age-based disk sweep.
The lead owns decisions and native Git operations. Use the existing private
checkpoint for cleanup identities, receipts and pending operations. The protected
[queue](ready-queue.md) owns dispatch attempts, not cleanup or commit authority;
add no scheduler service, daemon or duplicate acceptance ledger.

## Two baselines and serial acceptance

The human checkout receives authorized outside-project edits immediately and the
selected project's isolated delta at authorized milestone or final delivery. It may contain
unrelated staged and unstaged work and remains available to its owner. The task owns one
separate persistent baseline branch/worktree. That baseline is clean, committed
and points to the last accepted slice; never edit it in place.

For each selected-project slice:

1. Record its predecessor baseline commit and exact current acceptance criteria.
   Create an ephemeral integration candidate from that commit. Authorized
   selected-project workers use separate ephemeral worktrees with frozen assignment inputs.
2. Run independent preparation in isolated lanes, including another accepted
   slice when inputs and shared interfaces are frozen. Reconcile this slice's
   worker deltas serially against their assignment preimages and the current
   accepted base. A promotion makes affected older bases stale; reconcile and
   revalidate before acceptance. Do not replay seeded dirt or choose by recency.
3. Resolve overlaps, review and align the combined candidate. Bind the required
   checks to its exact tree. Changes after validation require affected checks
   again; individual worker passes do not validate the combined result.
   Verify required behaviors, regressions and [coverage decisions](implementation-loop.md#coverage-decisions)
   on the combined candidate before committing. Preserve outstanding qualification
   work at its declared boundary.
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
   below. Persist receipts and verify none of this slice's ephemeral lanes/refs
   remain before marking it closed. Preserve unrelated isolated preparation and
   its exact ownership; the next integration still uses the current baseline.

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
committed/promoted slice with unfinished cleanup remains cleanup-pending.
Missing proof holds its closure and affected resource claims instead of
manufacturing an empty-worktree count. Unrelated accepted preparation may
continue only when its ownership, inputs and resource admission remain valid.

## Stale registered contribution followed by current-base integration

Use this narrow route when an immutable ordinary registration has no merge parent
and its predecessor is stale, but it contains an accepted contribution worth
preserving. Establish an authorized finite current-base follow-up and its required
final qualification before proceeding. Ordinary uncommitted worker deltas still
use direct integration; this is not a general reason to commit partial work.
Keep the logical slice open and preserve explicit no-commit and frozen-baseline
restrictions throughout.

1. Quiesce affected writers. Review the original registration, predecessor,
   exact paths, source/index intent and the entire original unselected
   source/index remainder. Retain original failed evidence and all remaining
   product acceptance requirements. Do not amend the predecessor or add a merge
   parent, import current prerequisites into the old registration, widen its
   grant or hand-edit owner records. Unknown remainder drift or missing authority
   holds the route.
2. Through the installed commit owner's normal prepare/review/execute path,
   preserve only the exact registered contribution with ordinary hooks. Verify
   the one-parent preparatory history commit, exact tree/index, unchanged
   remainder and terminal reservation release. Record **history preserved;
   product acceptance remains pending**. Do not accept, promote, deliver or retire
   this logical slice. A hook failure remains a hold; never bypass it or relabel
   checks on a later candidate as proof of this intermediate tree.
3. After terminal release, use genuine current intent and a distinct finite
   allocation under the still-active parent for the accepted integration plan.
   Create a clean candidate from the current accepted base and register the
   exact preparatory commit as its merge parent, with the integration's exact
   project paths. The old terminal records stay immutable; their replay must
   neither duplicate a commit nor release a newer reservation. Missing owner
   capability or follow-up authority remains a blocker.
4. Use the existing scoped `implement-merge` owner to reconcile history in the
   new candidate. Preserve both actual parents, current prerequisites and
   destination-HEAD content outside the accepted project. Resolve supported
   conflicts there; unsupported conflicts and changed inputs hold acceptance.
   Validate the combined current result against every original product
   requirement. Inspect normal-hook effects and HEAD-sensitive generated outputs;
   rebuild and rerun affected checks when their actual inputs changed. History
   preservation does not waive generated-output, live or release qualification.
5. Only the fully qualified combined candidate receives the normal acceptance
   commit, promotion, authorized delivery and affected-resource retirement.
   Verify quiescence and completed child operations before closure; keep the
   parent active while accepted work remains. Resume by reconciling observed
   owner records and effects, without changing a consumed allowance.

This procedure adds no owner command, schema or guard exception. It differs from
the frozen-merge route below: the old contribution starts without a merge parent,
and the subsequent integration starts in a distinct current-base candidate.

## Frozen history merge followed by a necessary repair

A logical product slice can contain a recorded history merge whose exact file
manifest froze before a necessary acceptance repair was discovered. A finite
commit-owner unit is not itself a completed product slice. Keep this logical
slice open and its baseline unchanged while completing the following existing
owner sequence; do not use it for routine partial-feature commits.

1. Quiesce affected writers and retain the complete final candidate, each
   task-owned repair's exact bytes/mode and proven original preimage, and the
   existing validation bindings. Preserve failed evidence and budgets. Restore
   only those exact task-owned preimages outside the frozen manifest. Require
   equality of the **entire** recorded unselected source/index remainder;
   matching only the newly repaired paths is insufficient. Unknown drift holds
   this operation. Never reset, edit owner records or enlarge the frozen grant.
2. Review the recorded history result, exact scope and preservation proof, then
   use its normal prepare/review/execute path with ordinary hooks. Verify exact
   parents, tree, index, unchanged remainder and terminal reservation release.
   Record this as a **preparatory history commit**, with its limited evidence;
   product checks on the retained final candidate do not validate this
   intermediate tree. Do not mark acceptance, promote, deliver or retire lanes.
   This preparatory commit grants no new launch authority; unrelated preparation
   remains subject to the queue's accepted-input policy. Failed owner checks or
   hooks remain holds.
3. From the still-active parent, allocate a distinct finite repair with genuine
   current intent and a new plan inside the existing accepted scope. After the
   old reservation is released, register the same candidate at its new HEAD with
   exactly the remaining repair paths and no inherited merge parent. Use the
   new child; retain the old terminal records unchanged. An unavailable owner
   operation or missing authority is a blocker, not permission to forge a grant.
4. Reapply the retained repairs and compare the complete final candidate with
   its qualified snapshot. Inspect normal-hook effects, generated files and
   HEAD-sensitive version/build metadata. Reuse earlier checks only when their
   actual inputs and proof boundary still match; rebuild and rerun affected
   checks after relevant drift. Review the combined result and make its one
   final normal-hook acceptance commit through the new owner unit.
5. Complete normal promotion, authorized delivery and retirement for this
   logical slice before closing its completed children. Preserve independent
   preparation under the queue policy. Keep the parent active for remaining
   accepted work; close it last only when its
   whole task is complete. Explicit frozen-baseline or delivery restrictions
   still apply.

Resume from observed owner records, refs, files and the existing checkpoint.
Reconcile an interrupted effect before repeating it. This procedure adds no
runtime state, exception to owner guards or new public command. The commit
owner's terminal `COMMITTED` state proves its local operation; the lead still
owes product acceptance and delivery evidence.

## Eligibility before removing a tree

For [unfinished drafts](milestone-delivery.md#review-unfinished-contributions)
verify preservation and independent restoration before retiring any source.
The archive grants no ownership or deletion authority.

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

For [explicit milestone delivery](milestone-delivery.md), retire the persistent
baseline last after verifying the local destination. Keep the parent task open.
Recheck every recorded directory and ref after removal, even on a retry.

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
