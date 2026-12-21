# Local milestone delivery

Start a new session from the project inside its task worktree. That exact Git
checkout receives accepted delivery and explicitly authorized shared edits.
An existing session keeps its recorded delivery directory and branch. Use
`$implement --continue` from its recorded context.

For a fully accepted plan with final local delivery already requested, the lead
uses the same destination checks, scoped publication, retirement and completed
release during [final delivery](implementation-loop.md#final-local-delivery).
The explicit milestone command below is for a requested cut during development.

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

For final delivery on either host, freeze the whole authorized catalog after
updating canonical evidence. Independently test its definitions on the integrated
Git candidate. Record JSON checks with `criterion_pins` (criterion ID to
definition digest), exact `candidate`, `result: passed`, `method`, `observed`,
`reviewer` and achieved `boundary`. Group checks only where the same observation
actually establishes each claim. Save the catalog and checks as private files.

```text
python3 -B IMPLEMENT/scripts/objective_acceptance.py --project-root PROJECT --agent-home AGENT_HOME --candidate COMMIT --plan-sha256 PLAN_DIGEST --catalog CATALOG --checks CHECKS
```

The helper rebuilds the scoped canonical obligations from committed bytes and
publishes the verified receipt in the existing checkpoint bucket. For a
verification-only Stop, run it from the integration checkout or pass
`--integration-ref refs/heads/BRANCH` if the candidate is on another branch.
Stop rechecks that ref before accepting the completed objective. If the
execution plan advanced, pass its current digest and supply the original local
task's plan digest with `--grant-plan-sha256`. On active
Codex queues, copy its exact bytes as mode 0600 to the current private task
directory under the returned basename. Use its digest as `acceptance_sha256`
on the all-verified `close-cycle` and as `--verification-sha256` at local
delivery. Final release checks the frozen grant, original receipt, candidate,
scope and current project tree again. A resumable milestone can carry partial
verification and outstanding work. Distribution and live qualification require
their own authority and evidence.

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
no remaining obligations and normal task closure. For an accepted objective,
close all children and add private `--completed` to `implement-release` after
verified retirement and final acceptance. The queue must contain only
accepted or retired tasks, with no outstanding planner submissions or decisions.
If work remains, release it as paused and preserve it for continuation.
Verify the terminal parent owner
before reporting completion. A closed task cannot claim a release.

## Restore the recorded branch

Use `$implement --restore-delivery-branch <preservation-checkout>` in the
current owning session when a manually checkpointed task has a `RESUMED`
milestone and its human checkout is on a different feature. The argument is
the verified sibling copy of pending files and staging. The owner derives
the destination branch from the milestone receiver. After a supported
takeover, the current owner supplies its own direct intent and checkpoint.
The historical receiver continues to identify the destination.

1. Verify the direct user's branch-restoration authorization, current native
   root receipt, task and owner digest. Read the parent's status and the
   verified manual checkpoint for the same project and session. Reconcile
   all writers, queue attempts, live jobs, protected drafts and other
   sessions using either checkout. Keep the task paused.
2. Verify the original directory, its current feature ref and tip, the
   recorded ref and its forward tip, and the sibling registration at the
   starting commit. Refresh the preserved copy only after checking it has no
   independent edits. Confirm the staged entries, pending file bytes, modes,
   links and deletions. Check for ignored or untracked obstructions.
   A transition that changes ignore or attribute rules with pending edits
   requires separate reconciliation of the destination's file visibility.
3. From the original checkout invoke the installed commit owner's
   `implement-restore-branch` with the normal task, native session, current
   intent, expected owner and verified quiescence arguments. Supply the
   resumed `--milestone-sha256`, manual `--checkpoint-id`,
   `--checkpoint-sha256`, `--project-scope`, absolute sibling `--worktree`,
   `--expected-origin-ref` and `--expected-origin-head` observed on the
   starting checkout, and `--expected-recorded-head` observed on the receiver
   ref. Keep both branch tips pinned throughout recovery.
4. The owner records the preservation evidence before restoring conflicting
   tracked paths to their starting versions and switching branches. Those
   pending edits and their staging remain in the sibling. Independent
   nonconflicting edits also remain in the original checkout. After
   interruption, inspect `implement-status` and retry the same plan with
   current native intent. Hold on changed evidence.
5. Verify the original checkout's branch and HEAD, the sibling contents and
   both sets of retained work. Report the exact paths and keep the manual
   pause in effect. Milestone delivery is a separate action in the restored
   checkout with its own applicable user intent.

## Relocate a paused milestone

For a verified **manual checkpoint**, keep all workers and jobs stopped. Read
the current parent's effective destination and tip. Check direct owner intent
for the exact move, the manual checkpoint under that session, and the inactive
queue. A pending delivery, sealed queue or unresolved worker requires its
existing owner to finish that transition. Open isolated registrations and
merge conflicts may remain in their lanes. Reconcile any open human-checkout
registration or incomplete allocation publication first.
An isolated grant pinned to the same session's immediately preceding parent
authorization travels unchanged. It still needs normal child resumption before use.

Create a fresh sibling on its own temporary feature at the current recorded
feature tip. Preserve the working files, staging and required ignored inputs.
Verify both directory identities, the original branch and its forward history.
From the recorded checkout call the installed commit owner's `implement-relocate`
with its normal owner, session, intent and quiescence arguments. Supply
`--worktree`, `--checkpoint-id`, `--checkpoint-sha256`, `--project-scope`,
`--expected-origin-ref` and `--expected-origin-head`. Include the current
`--milestone-sha256` if the journal is RESUMED. An initial task has no milestone
digest. The owner fences family writes, verifies reservations and merge state,
moves the paused queue, and transfers the feature branch. The historical
queue stays fenced. Retain its archive storage.

If interrupted, retry the exact checkpoint, target and pinned tips through
the owner. Obtain current root intent in the sibling if the source is
detached. Confirm the final binding, both branch tips, registered lanes,
queue revision and worktree images. Change the session directory to the
sibling project for future requests. Stay paused until an explicit continuation.

### After a delivered milestone

Use `$implement --relocate-delivery <new-checkout>` in the original owning
session after a verified `DELIVERED_PAUSED` release. Read the effective
checkout from the owner's `destination.worktree`. Use `milestone.branch`,
`milestone.commit` and `milestone.milestone_sha256` to identify the released
branch, commit and release. Pause all writers using either checkout. If the target does not
exist, create a linked sibling with a new temporary feature branch at the
exact released commit. Use an existing target only if the user designated it
and its owners released it. Preserve both working trees, including index state,
untracked files and required ignored inputs. Verify copied edits before
removing any source copy. Hold on overlapping independent edits.

From the recorded checkout, call the installed commit owner's
`implement-relocate` with the usual task, native session, current intent,
expected owner, verified quiescence, milestone digest and absolute
`--worktree`. It records the source, destination, branches, contents and staging under
the shared repository lock. It detaches the source at the released commit,
attaches the released branch in the sibling and puts the temporary branch in
the source, checking the postconditions before publishing the new binding.
The operation owns those branch switches. After interruption inspect status
and rerun the same relocation with the same target. If the source was already
detached, obtain a fresh native intent in the designated sibling and retry
there. The prepared record fences a competing resume in either checkout.

Print a Codex `/cd` to the target project for the owning session. Resume with
`$implement --continue` there. The same-session claim needs a fresh native
root receipt for that destination. A manual pause preserves an unsealed queue.
A delivered milestone reads the sealed source queue once. Both preserve
remaining attempts and archived evidence. Keep a temporary branch
until its exact tip and lack of independent work have been verified.

### Recover a relocated queue for takeover

The original Codex owner finalizes its inactive queue in the recorded sibling.
Read the installed heartbeat status there. When it reports
`recovery_generation`, use that value for inactive queue operations. If both
the ordinary and recovery generations are absent for an existing unsealed
queue, invoke the installed commit owner's private `implement-recover-paused-queue`
with `--origin-root`, `--session-id`, `--task` and `--expected-owner-sha256`
from the current owner status. This verifies the completed transfer, the exact
queue projection and the predecessor's recorded revocation. Missing or
inconsistent evidence keeps the handoff paused.

Reread heartbeat status. Reconcile the full observed worker roster, then
observe it again after that first reconciliation establishes the recovery
boundary. Use the ordinary seal and requester-bound release from
[checkpoint handoff](checkpoint-handoff.md). Only the winning receiver can
continue. Leave the timer stopped throughout source finalization.

## Continue after delivery

Use `$implement --continue` in the same session or `$implement --continue
--takeover` in another. For a verified milestone release only, the source may
already have exited. An ordinary checkpoint still requires the usual transfer.
Verify the exact task, original checkout and scope, private handoff, absence of
old resources, current quiescence, fresh intent and paused queue before work.
Do not contact other sessions during same-session continuation.

Use `implement-restart --milestone-sha256 <digest>` with the release's original
owner digest and the common arguments. Add private `--takeover` only for an
explicit cross-session continuation. Recheck a non-default branch in the bound
checkout. An explicitly relocated release requires the original owner and exact delivered ref and commit. On the original branch require delivered ancestry. A different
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
