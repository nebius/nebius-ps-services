# Local milestone delivery

Start a new session from the project inside its task worktree. That exact Git
checkout receives accepted delivery and explicitly authorized shared edits.
An existing session keeps its recorded delivery directory and branch. Use
`$implement --continue` from its recorded context.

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
2. Enter `PREPARING_DELIVERY`. Stop ordinary dispatch and heartbeat refill.
   Allow only [bounded draft review](#review-unfinished-contributions).
   Keep status and safety checks.
   Finish started work with its existing workers or the lead. Resolve pending
   results and conflicts, verify all writers and jobs stopped and settle
   attempts. Record untouched backlog, dependencies, budgets, failures and
   evidence. Do not start pending features to empty the queue.
3. Reconcile every owned lane against [the cleanup inventory](worktree-cleanup.md).
   Account for dirty, ignored, stale, historical, superseded and outside-project
   deltas. Preserve unrecognized work. Integrate unique accepted changes only
   once using the normal registered slice and review procedure. Finish ordinary
   slice closure only after protecting each unique contribution. Review
   unfinished work against the combined candidate before retiring its source.
   If any accepted work, required test, allocation publication, ownership,
   draft disposition or destination remains unresolved, report
   `DELIVERY_BLOCKED`. Preserve isolation and the
   human checkout. Never omit a troublesome tree to obtain success.
4. Pin the recorded non-default branch, checkout identity, current HEAD,
   relevant preimages and unrelated staging. Preserve human commits. If
   histories diverge, reconcile the human tip and owned baseline in a fresh
   isolated candidate through the existing scoped merge procedure. Resolve
   overlaps there. Verify the complete resulting tree, focused tests, combined
   regressions, review and alignment against the accepted scope. Record the
   tree and evidence digest. Verify review coverage and restoration, then
   enter `DELIVERING` with **no new dispatch** including planners.
   Promote the exact accepted tip to the clean
   baseline. Return to preparation on drift. Never auto-stash,
   copy whole trees, force a move or replay a human change.

## Review unfinished contributions

Skip archive creation when no unfinished contribution exists. Include retained
drafts from prior releases until integrated or explicitly superseded. Review
only attributable work already underway. Missing evidence for a proposed
feature may be held. Missing accepted work cannot be reclassified as a draft.

1. Freeze the inventory of origins, task ownership, candidate and file hashes.
   Compare each variant to the current specification, accepted tree and prior
   assignment. Keep both index and working contents. Preserve unrelated work.
2. Use the [queue preparation rules](ready-queue.md#delivery-preparation) when
   active. Assign disjoint reviews to available planners. The lead covers
   remaining areas, inactive queues and hosts without a queue. Never reactivate
   an inactive queue for review. Reuse verified proposals. No coding, additional
   delegation, feature tests or self-approval by delivery planners.
3. The lead checks each proposal against its source and decides whether it is
   ready, blocked, integrated or superseded. Identify replacements by path
   and evidence. A blocked plan names the responsible role, exact missing
   decision or evidence, next action and observable unblock test. Carry
   failures, budgets, restrictions and dependencies forward. Use the existing
   [unblocking loop](implementation-loop.md#resolve-blocked-work) to specify
   tests, including installed or container trials where appropriate.
4. Stage an owner-only JSON request outside repositories with the exact parent
   task file digest in `task`, reviewed commit in `candidate`, `plans`, `sources`
   and `reviewed_nonsecret: true` after checking every byte, including staged
   data. Exclude credentials, raw logs, private operational data and unrelated
   files. Unsafe or unsupported source types remain in place and block cleanup.
   On subsequent delivery include `previous` with the prior archive digest.
   Review each pending plan under its original ID. Its retained files are
   read from that archive even if the original checkout is gone.
   Each plan ID maps to these nonempty fields:
   - `objective`, `design`, `steps`, `dependencies`, `tests`, `acceptance`,
     `evidence`, `budget`, `owner`, `decision` and `disposition`
     (`ready`, `blocked`, `integrated` or `superseded`).
   - `inputs` lists project-relative affected paths, including contracts and
     dependencies. List expected new paths too so additions invalidate plans.
   - Each source gives its absolute checkout `root`, project-relative `path`,
     `plan` ID, `head`, working `sha256` and `index` (stage-zero mode, object
     ID and stage separated by spaces, empty for untracked files).
5. Run the installed private helper with the original project and native home.
   Use the first command to save, then the second in a fresh process. Supply
   an unused child of a private directory for independent extraction.

   ```text
   python3 -B <implement>/scripts/delivery_drafts.py --agent-home <home> --project-root <project> --prepare <request>
   python3 -B <implement>/scripts/delivery_drafts.py --agent-home <home> --project-root <project> --verify <digest> --restore <new-directory>
   ```

   Compare all ordinals in `review.json` to the frozen inventory, including
   modes and origins. The archive is private, content-addressed and bounded
   to 64 MiB encoded and 64 MiB of restored file contents across all origins.
   Retry interrupted saves with the same inputs. Existing archives are
   verified in place. Preserve the archive through continuation. A failed
   check keeps the source intact. Reconcile drift before publication. Record elapsed
   review time and the receiver's time to the first eligible next action.
6. Freeze managed review before delivery. If preparation was interrupted
   before freeze, the lead completes the review and proves fresh quiescence
   under the [inactive procedure](ready-queue.md#delivery-preparation).
   Keep current proposals pending until continuation. No draft or proposal
   establishes feature acceptance.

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
  If the user replaced the human baseline before first binding, require the
  recorded destination and exactly one closed, same-scope child merge from
  that branch's receipt commit. The second parent must include the original
  history. Verify the merge's actual parents, tree and ancestry in the clean
  baseline. The owner pins this evidence and rechecks it against the delivery
  tip and the current branch. An existing binding cannot change destination.
  A later branch change still requires the verified release procedure.
- **Deliver** through `implement-deliver` with `--expected-origin-ref`,
  `--expected-origin-head`, `--accepted-commit`, `--reviewed-tree`,
  `--verification-sha256` and repeated exact absolute `--worktree` paths in
  stable order for every surviving registered lane and the baseline.
  For reviewed drafts also pass `--drafts-sha256` and `--drafts-scope`
  matching the archive and project. The owner binds both before movement.
  Close
  finished children. Keep the parent and any active child with unused
  allowances. Verify each active child belongs to the same current owner.
  The owner validates the family and allowed paths, journals the request and
  performs a [fast-forward only](https://git-scm.com/docs/git-merge) to the
  accepted descendant. For older macOS worktree records it checks each
  original grant using the commit owner's volume and directory checks.
  Cleanup requires the exact identity captured during delivery.
  Verify ref, HEAD, tree, path changes, preserved unrelated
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
  If the queue is inactive and still in `PREPARING_DELIVERY`, include the
  delivery's exact `drafts_sha256` in that seal. Release checks the frozen
  digest again. Disarm and verify any active generation. Never fabricate a
  queue on a host without one.
  Save and reread the [verified checkpoint](checkpoint-handoff.md#storage-and-discovery)
  with `--milestone-sha256 <digest>`, native source session and original task ID.
  Pass the same `--drafts-sha256` when present. Unfinished drafts preclude
  `--completed`, including on a host without a queue.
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

For a bound archive, verify and extract before claiming. The commit owner
also checks it before transferring ownership. After acquisition compare
the returned plan states with current specs, prerequisites and authority.
Revisit only changed inputs or resolved blockers. Reuse current plans with
fresh isolation and the ordinary proposal decision and admission checks.
Do not automatically accept, overwrite sources or duplicate queued contracts.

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
