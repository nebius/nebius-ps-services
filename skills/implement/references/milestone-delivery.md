# Local milestone delivery

Use `$implement --deliver [project-folder]` to bring the selected project's
verified work into its recorded local human checkout and pause for a fresh
start. `$implement --deliver --takeover [project-folder]` first requires the
[cooperative transfer](checkpoint-handoff.md#explicit-takeover-into-this-session)
of the active task. Skip normal continuation's refill and dispatch. If an active
task has a prior Codex queue, complete the normal ownership transfer, arm the
receiver only as required for protected adoption and verify the exact sealed
predecessor before settling it for delivery. Never replace prior history with
an empty queue. The remaining arguments and public combinations are exactly those in
[the entry](../SKILL.md#public-interface). Never infer a task from all Git
worktrees. Resolve ambiguous project or ownership evidence before writing.

This action authorizes the scoped local integration and exact cleanup below.
Respect no-commit, read-only and frozen-destination instructions. Never switch
the user's branch, push, create a PR, merge to the default branch or delete
unrelated work. A README WIP notice documents risk. Keep incomplete paths
disabled or isolated and satisfy the actual acceptance and safety checks.

## Prepare one verified result

1. Resolve the native primary and one active parent through the existing
   [commit procedure](worktree-cleanup.md#two-baselines-and-serial-acceptance). Read task,
   owner, checkpoint, queue and `implement-status` before deciding the next
   effect. Stay in the owning session unless takeover was explicitly requested.
   An already delivered milestone needs only outstanding reconciliation or a
   status report. Never consume a paused release just to deliver again.
2. Enter `DELIVERING` with **no new dispatch**. Suppress planning, refill and
   new assignments, including heartbeat refills. Keep status and safety checks.
   Finish started work with its existing workers or the lead. Resolve pending
   results and conflicts, verify all writers and jobs stopped and settle
   attempts. Record untouched backlog, dependencies, budgets, failures and
   evidence. Do not start pending features to empty the queue.
3. Reconcile every owned lane against [the cleanup inventory](worktree-cleanup.md).
   Account for dirty, ignored, stale, historical, superseded and outside-project
   deltas. Preserve unrecognized work. Integrate unique accepted changes only
   once using the normal registered slice and review procedure. Finish ordinary
   slice closure, including ephemeral lane retirement where already authorized.
   If any unique work, test, allocation publication, ownership or destination
   remains unresolved, report `DELIVERY_BLOCKED`. Preserve isolation and the
   human checkout. Never omit a troublesome tree to obtain success.
4. Pin the recorded non-default branch, checkout identity, current HEAD,
   relevant preimages and unrelated staging. Preserve human commits. If
   histories diverge, reconcile the human tip and owned baseline in a fresh
   isolated candidate through the existing scoped merge procedure. Resolve
   overlaps there. Verify the complete resulting tree, focused tests, combined
   regressions, review and alignment against the accepted scope. Record the
   tree and evidence digest. Promote the exact accepted tip to the clean
   baseline. Return to preparation on drift. Never auto-stash,
   copy whole trees, force a move or replay a human change.

## Publish locally and retire

Use only the installed primary commit transaction entry in the human checkout.
All private operations below take `--origin-root`, parent `--task`, native
`--session-id`, current genuine `--intent-sha256`, observed
`--expected-owner-sha256` and `--quiescence-verified`. The lead verifies
quiescence independently before attesting it. Save the exact request and
results privately so the next attempt can distinguish effects.

- **Bind** the independent clean baseline with `implement-baseline`,
  `--worktree`, `--expected-ref` and `--expected-head` at initial setup, before
  workers start, and once per resumed generation. For previously unbound work,
  require the original ownership, directory and branch records and verify the
  promotion chain. A shared commit, branch prefix or age proves no ownership.
- **Deliver** through `implement-deliver` with `--expected-origin-ref`,
  `--expected-origin-head`, `--accepted-commit`, `--reviewed-tree`,
  `--verification-sha256` and repeated exact absolute `--worktree` paths in
  stable order for every surviving registered lane and the baseline. Close
  finished children. Keep the parent and any active child with unused
  allowances. Verify each active child belongs to the same current owner.
  The owner validates the family and allowed paths, journals the request and
  performs a [fast-forward only](https://git-scm.com/docs/git-merge) to the
  accepted descendant. Verify ref, HEAD, tree, path changes, preserved unrelated
  work and staging. The owner tracks the paths changed by accepted slices
  even when the human branch already contains some or all of those changes.
  Save the returned milestone digest before retirement.
- **Recover** by reading status and rechecking Git. Replay the identical request
  if interrupted. Before retrying an unapplied update, recheck each lane for
  ownership, active Git operations and local changes. An unfinished merge
  can have clean status. If the update landed, verify it without another commit.
  If preparation must change, use the same private request with
  `--reconcile-unapplied` only after proving the destination did not receive
  the update. The owner requires unchanged affected paths and retains the
  blocked request. Hold uncertain or inconsistent results for reconciliation.
  Never reset a branch, discard a journal or report a rollback by inference.
- **Retire** under `DELIVERED_CLEANUP_PENDING`. Save recoverable evidence and
  check each inventory entry for locks, mounts, hidden files and consumers.
  Use `implement-retire --milestone-sha256 <digest> --worktree <exact-path>`
  once per verified lane, persistent baseline last. The owner journals native
  non-forced [removal](https://git-scm.com/docs/git-worktree) and merged
  [local branch deletion](https://git-scm.com/docs/git-branch) separately.
  After recording removal intent, recheck worktree identity and ignored files.
  After recording deletion intent, verify the worktree is gone, the branch is
  unused and its tip still matches. Keep writers stopped through both operations.
  After an interruption, replay only that entry. Verify directory, registration
  and branch absence against a fresh inventory. Any refusal leaves delivery
  intact and cleanup outstanding. Keep the original owner until release.
- **Release** after cleanup. For an existing Codex queue, obtain a fresh roster,
  settle attempts, ensure space for a receiver through the existing archive
  procedure and seal with `handoff_ref` equal to `milestone/<digest>`.
  Disarm and verify the observed generation. Use the existing inactive recovery
  procedure if interrupted. Never fabricate a queue on a host without one.
  Save and reread the [verified checkpoint](checkpoint-handoff.md#storage-and-discovery)
  with `--milestone-sha256 <digest>`, native source session and original task ID.
  Include destination and evidence, retirement results, remaining plan, queue
  lineage, verification limits and preserved budgets. Invoke `implement-release`
  with `--project-scope`, `--checkpoint-id` and `--checkpoint-sha256`.
  Only a verified `DELIVERED_PAUSED` release permits exit and later acquisition
  without another live handoff. Preserve the bound checkpoint until claimed.

Report the actual branch and before/after commits, checks and limits, removed
and retained owned paths and refs with reasons, unrelated edits, remaining
work, release and exit readiness separately. Say all owned trees are gone
only after re-enumeration. `COMPLETED` requires independent final acceptance,
no remaining obligations and normal task closure. For a fully finished plan,
close all children and add private `--completed` to `implement-release` after
verified retirement and final acceptance. The queue must contain only
accepted or retired tasks, with no outstanding planner submissions or decisions.
If work remains, release it as paused and preserve it for continuation.
Verify the terminal parent owner
before reporting completion. A closed task cannot claim a release.

## Continue after delivery

Use `$implement --continue` in the same session or `$implement --continue
--takeover` in another. For a verified milestone release only, the source may
already have exited. An ordinary checkpoint still requires the usual transfer.
Verify the exact task, original checkout and scope, private handoff, absence of
old resources, current quiescence, fresh intent and paused queue before work.
Do not contact other sessions during same-session continuation.

Use `implement-restart --milestone-sha256 <digest>` with the release's original
owner digest and the common arguments. Add private `--takeover` only for an
explicit cross-session continuation. Recheck a non-default branch in the same
checkout. On the original branch require delivered ancestry. A different
feature branch after a merge or squash must retain the recorded history base
and exact committed delivered path contents, modes and deletions, or proven
delivered ancestry with the same path checks. Do not accept a commit message,
a dirty working copy or a merge claim. Reapply the delivery index checks
before claiming the release. In particular, [assume-unchanged entries](https://git-scm.com/docs/git-update-index)
can hide local edits. Preserve the user's files and index settings. An
unsupported index, missing evidence or changed delivered paths require
reconciliation before acquisition.

Only one receiver can claim the release. On `RESUMING` retry in the same
winning session with the original delivery owner digest and verified branch.
Never renew a competing claim. On `RESUMED` use ordinary receipt renewal if
needed. Restore the queue once, retaining history and resetting stale roster
observations. Verify the winner and the returned base, then create and bind a
fresh isolated baseline there. Resume only remaining work under the existing
task, constraints and counters. Renew any active child through ordinary
`implement-resume` against its prior owner digest and the verified new ref
and base before using it. Follow normal explicit continuation for
heartbeat, pause holds and new admission. Never resurrect retired worktrees.

## When to suggest delivery

At an existing progress opportunity, suggest delivery at a meaningful verified
milestone, before a major architectural change, or after three active development days
with substantial new verified progress. Count distinct days with task activity
since the last delivery from durable evidence. Skip idle days and repeated
nudges for unchanged work. Explain what is ready and what would remain paused.
Never schedule a timer, pause work or deliver automatically.
