# Native Implement local commits

This is a private route of the existing commit transaction owner, not another
public skill, daemon or scheduler. Only the primary lead invokes the canonical
installed `commit/scripts/commit_transaction.py` in the recorded origin checkout
using its current native session. Source copies, wrapper commands and workers
are not live entry points. The installed bundle must include `implement_local.py`.
The hook receipt records genuine root intent; the accepted task supplies authority.
The policy hook checks its native stdin session identity and any supplied
environment identity; the live helper separately requires its own native CLI
environment identity. Hook processes need not inherit that CLI variable. See
[Codex hook input fields](https://learn.chatgpt.com/docs/hooks#common-input-fields).

## Bind a finite task and an exact slice

Before HEAD movement, call private `implement-begin` with `--origin-root`,
`--session-id`, the current `--intent-sha256`, accepted `--plan-sha256`, repeated
`--project-scope` prefixes and finite repeated `--allow-slice` identifiers.
Use `--allow-human-capture` only when existing user authority explicitly covers
scoped capture in that checkout. Ordinary slices always execute in owned native
worktrees. Store the returned task path in the existing Implement checkpoint.
Do not hand-write or copy any authority, owner, registration or claim record.

For a finite follow-up within an already authorized active task, the primary
lead uses private `implement-allocate`. Supply the original `--task`, its
`--expected-task-sha256`, current `--expected-owner-sha256`, genuine current
`--intent-sha256`, distinct accepted `--plan-sha256`, finite `--allow-slice`
identifiers and contained `--project-scope` prefixes. This creates an immutable
child allocation; it does not reopen a closed task, enlarge an existing grant,
reuse a consumed slice, authorize human capture or move HEAD. Use the returned
child task path for its normal registration and execution steps.

The child identity derives from the parent and plan digest. Exact replay is
idempotent; changed replay, overlapping unit IDs, stale ownership, wider scope
or a closed parent refuse. Publication retains task and initial owner together;
an incomplete publication is reconciled by exact owner replay or the parent
resume operation described below, never by hand-writing a missing record.
Child allocations cannot allocate descendants.
The lead still establishes that each concrete follow-up belongs to accepted
work. A receipt records intent; it does not authorize arbitrary additional work.

For each slice, `implement-register` takes the same origin/session, returned
`--task`, one allowed `--slice-id`, exact `--worktree`, `--expected-head` and
`--paths`: a private JSON object containing only a sorted, unique `paths` array
of exact repository-relative files. List both rename endpoints and deletions;
do not pass directory/glob/pathspec scope. Symbolic-link ancestors, submodules,
sparse and split indexes are unsupported and fail closed. An explicitly
authorized human capture additionally uses `--human-capture`.

When a necessary file is discovered before preparation, the same primary owner
may repeat registration with `--expected-registration-sha256` and an expanded
exact `--paths` manifest. The digest binds the prior registration excluding its
state and claim fields. Only strict additions within the original task scope are
allowed. The worktree, HEAD, task, slice allowance and all other registration
fields stay fixed; the record must still be `REGISTERED` with no claim. This is
not authority to enlarge the task or revise a prepared/attempted slice.

The owner retains both registrations in a durable path-revision journal before
publishing the new reservation and registration. A pending journal fences prepare,
even while the old pair is intact. After interruption, replay only the same digest
and exact manifest. Recovery recognizes old/old, old/new and new/new pairs;
missing, foreign, reversed or changed states refuse. No source, index or HEAD
changes occur. Complete normal review and validation before preparing the result.

Existing committed input history may bind one exact `--merge-parent` in an
isolated candidate. Private `implement-merge` starts a normal no-autostash,
no-overwrite-ignore, uncommitted merge from a clean candidate and journals its
state. Resolve conflicts only there. Preparation requires the complete merge
index to equal the scoped candidate, preventing unselected project changes from
entering the merge commit. Ordinary slices cannot inherit arbitrary merge state.

## Review and execute

`implement-prepare` takes origin/session/task/slice and returns the frozen
candidate tree and one-use token. Its temporary candidate index starts from
HEAD, not the human index. It also binds the expected real index after exact
staging and hashes the unselected source/index remainder without storing its
contents. Inspect the full candidate diff and complete required combined checks.

`implement-execute` takes those same selectors plus `--token`,
`--reviewed-tree` and `--message`. It journals the attempt before staging exactly
the selected paths, runs ordinary Git commit hooks, and verifies exact parents,
tree, index and unselected remainder. It never resets/restores unrelated index
entries. Normal failed hooks without a commit may be repaired and re-prepared
under the same slice. Unexpected after-effects require review, not blind retry.

A crash after committing is reconciled against the journal and exact result;
the same allowance cannot create another commit. A matching foreign commit
before any owned attempt is not adopted. Ref reservations exclude competing
Implement tasks and root prepare/execute/synchronization. A reservation is an
ownership guard, not permission to commit or a replacement for quiescence.

## Resume and closure

`implement-status` reads task/owner/slice state. It starts no Git work. For a new
session, independently verify release of the prior owner and jobs, then call
`implement-resume` with the same task, current genuine intent receipt,
`--expected-owner-sha256` and `--quiescence-verified`. The flag records the lead's
verified decision; the helper cannot discover every external job. Transfer never
expands the immutable plan or allowed slice set.

Resume the parent before an active child allocation. The child must bind the
current parent owner and genuine receipt before it can execute; an ownership
transfer never restores a consumed allowance. Preserve the child's immutable
creation evidence and use the existing owner transition for current ownership.

Parent resume can reconcile an interrupted allocation after a replacement
receipt or native session. Before any effect, require genuine current intent,
the expected prior parent owner, independently verified writer quiescence and
valid finite, disjoint allocations across the complete family. Staged creation
evidence remains bound to the old owner. Only a valid unpublished task can
receive its deterministic initial owner; an already published missing owner
always refuses. Unknown or contradictory staging remains untouched. Known
atomic-write scratch alone creates no allowance. Durably publish valid staged
records before transferring the parent; the child still needs its normal resume.

After all registered slices are terminal, `implement-close` releases any matching
terminal reservation left by an interruption and closes the task. A parent also
requires closed child allocations and no unresolved allocation publication.
Status and repeated close remain available; a closed task cannot allocate new work.
The Implement procedure owns baseline promotion, delivery and safe worktree/ref
retirement. This helper never creates/removes worktrees, installs skills, pushes,
opens PRs or performs remote merges. Standalone commit behavior and its
one-commit allowance remain separate.
