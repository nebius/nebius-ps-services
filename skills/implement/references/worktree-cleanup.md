# Safe worktree cleanup

Use this procedure after a task's verified integration, when resuming unfinished
cleanup, and before overall completion if task-related linked worktrees remain.
It is a checkpoint inside Implement, not a new public command or background job.
An ineligible cleanup candidate does not stop independent implementation.

## Scope and authority

Cleanup of temporary worktrees created for the current authorized task is part
of finishing that task, subject to the checks below and any retention instruction.
Pre-existing, adopted or other-session worktrees need scoped cleanup authority;
an implementation request or a directory's name is not blanket deletion authority.
Reuse already established authorization without asking for it again. A request
to inspect, brainstorm or add this procedure does not itself authorize deleting
an existing backlog of worktrees.

Retain local branches, remote refs, recovery material and validation evidence by
default. If another lifecycle owner controls a candidate, use its supported
cleanup path within existing authority. Do not delete its files, manifests,
leases or receipts directly, resume an archived engine, or bypass an unavailable
owner with raw Git. If its removal inseparably deletes refs or evidence outside
the authorized scope, retain the candidate and report that boundary. Ordinary
Git worktrees with no lifecycle owner can use the exact Git removal path below;
no Worktree skill or historical runtime becomes a required Implement dependency.

## Inspect and classify

1. Resolve the enclosing repository, Git common directory and intended surviving
   integration checkout. Read `git worktree list --porcelain -z`; match exact
   registered paths before inspecting a selected parent. A parent may also hold
   lifecycle metadata, ordinary folders or symlinks. Those are not cleanup
   candidates. Never select targets by wildcard, age, task-like name or disk size.
2. For each in-scope candidate, record its canonical path and directory identity,
   registration, branch/HEAD, captured creation base if known, intended destination
   ref/HEAD and actual owner. Reject symlinked/redirected paths, the main worktree,
   the current checkout or its ancestors, foreign repositories and ambiguous
   ownership. Keep only bounded nonsecret selectors in the existing private task
   checkpoint; do not introduce a parallel lifecycle ledger.
3. Establish that every owning agent, editor, test/build process, watcher and
   external job using the checkout has stopped or released it through its owner.
   Inspect owner leases/reservations and active Git operations/locks. A completed
   worker message, old heartbeat, empty process search or absent lock alone does
   not establish quiescence. If exclusive quiescence cannot be maintained through
   removal, retain the worktree. Never stop unrelated work to make it eligible.
4. Inspect staged and unstaged changes, untracked **and ignored** content, nested
   repositories/submodules and validation/recovery material. For example,
   `git --no-optional-locks status --porcelain=v1 -z --untracked-files=all --ignored=matching`
   identifies content categories; reported directories require scoped inventory.
   A clean tracked diff is insufficient. Never print file contents or secrets.
5. Prove completion against the actual integration destination. The unchanged
   child HEAD must be reachable from the recorded, checked destination HEAD, or
   an owning workflow must provide exact verified integration proof for a squash
   or other recorded transformation. Shared base commits and matching names do
   not prove integration. A clean, unused task-created child can instead be
   released at its captured creation base with no unique content. Working-tree
   copies, uncommitted destination edits and a backup alone do not prove durable
   integration; preserve them for reconciliation. Do not commit or copy commits
   just to manufacture cleanup eligibility.

Classify each candidate using observed evidence:

| Classification | Action |
| --- | --- |
| Eligible | Exact authority, ownership, quiescence, completion and content checks pass; queue exact removal. |
| Active | Retain while a writer, consumer, operation, lease or reservation remains. |
| Needs preservation/reconciliation | Retain unique changes, untracked/ignored data, missing integration proof or required evidence. |
| Unknown | Retain on inspection failure, path drift, unavailable owner or ambiguous facts. |

Ignored files are not automatically disposable. Classify each scoped subtree as
task-created and reproducible, required evidence, secrets/runtime state or unknown.
Remove only exactly owned reproducible artifacts through their normal cleanup
path when already authorized. Preserve unique work and required evidence outside
the candidate with verified contents and recoverability before reconsidering it.
Secrets stay in their intended protected store, never in a generic backup, log
or checkpoint. Do not use blanket `git clean`, reset, stash or forced removal to
obtain a clean result. Unresolved content keeps the candidate retained.

## Remove and verify

- Report the concrete eligible set and retained reasons before deletion. Ask only
  when the exact action exceeds existing authority; an earlier cleanup approval
  remains valid while its scope and all eligibility facts remain unchanged.
- Work from a separate surviving checkout. Immediately recheck path/directory and
  registration identity, Git common directory, child/destination heads, completion
  proof, ownership/quiescence, full content inventory and Git operations. Drift
  invalidates that candidate; do not silently replace its approved facts.
- For an ordinary Git-owned candidate, run only `git worktree remove` with its
  verified literal absolute path, without force. For a managed candidate, use the
  supported owner with its corresponding exact checks. Process one at a time.
  Never delete the parent directory, use recursive shell deletion, unlock another
  owner, or follow a refusal with `--force`.
- Verify that the exact directory and its Git registration are absent and that
  the integration destination, retained refs, recovery/evidence and other
  worktrees are unchanged. Do not delete local branches or remote refs as part of
  disk cleanup. Preserve owner records unless their separately authorized
  lifecycle explicitly retires them.
- If removal is interrupted or only partly completed, reobserve the path,
  registration, refs and owner state before retry. Absence is an idempotent result
  only for the same recorded candidate; a newly present path is not the old one.
  Do not use broad `git worktree prune` to hide an uncertain partial result.
- Record removed/retained counts and exact reasons, then continue the remaining
  accepted objective. Directory sizes are estimates of potential savings; report
  reclaimed space only when measured, without attributing unrelated disk changes.

Git's non-forced removal protects ordinary dirty worktrees; it does not establish
integration, inactive consumers, ownership or the value of ignored content.
`git worktree prune` removes stale administrative entries for missing worktrees,
not existing checkout data. Neither is a substitute for this preflight.
See the [official Git worktree documentation](https://git-scm.com/docs/git-worktree).
