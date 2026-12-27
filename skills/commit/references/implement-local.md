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

The scoped merge implementation is loaded from its sibling file. Existing
read-only consumers can load the transaction by absolute file path without
changing module search paths or selecting an ambient module of the same name.

## Bind a finite task and an exact slice

Before HEAD movement, call private `implement-begin` with `--origin-root`,
`--session-id`, the current `--intent-sha256`, accepted `--plan-sha256`, repeated
`--project-scope` prefixes and finite repeated `--allow-slice` identifiers.
Pass `--objective-contract-sha256` from the design catalog's `--scope-only`
output to freeze the objective and its selection at grant time. A task without
an explicit binding uses its original intent receipt and whole-design scope.
Use the same binding for queue enrollment. Final local delivery validates this
grant against the portable criterion receipt in the project checkpoint bucket.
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
A recorded merge plan also freezes the manifest, including an interruption
before native merge initialization. Finish that exact owner operation first.

The owner retains both registrations in a durable path-revision journal before
publishing the new reservation and registration. A pending journal fences prepare,
even while the old pair is intact. After interruption, replay only the same digest
and exact manifest. Recovery recognizes old/old, old/new and new/new pairs;
missing, foreign, reversed or changed states refuse. No source, index or HEAD
changes occur. Complete normal review and validation before preparing the result.

Existing committed input history may bind one exact `--merge-parent` in an
isolated candidate. Private `implement-merge` computes Git's recursive three-way
result without changing the candidate. It preserves destination-HEAD entries
outside the accepted project and refuses project changes outside the exact file
manifest before applying any candidate changes. The human checkout is untouched.

The owner journals the projected tree, original conflict stages and preserved
remainder. It establishes the exact uncommitted two-parent state with Git's ours
strategy, then installs the computed project result. The initialization tree is
never acceptance: preparation and execution require completed application.
No-autostash and no-overwrite-ignore remain enabled; application does not force
over untracked files. Replay reconciles exact completed effects without overwriting
changed files. Missing plans, ambiguous partial effects and changed remainders
fail closed. Resolve ordinary regular-file content conflicts only in the candidate;
unsupported structural or cross-project conflicts require separate reconciliation.

Preparation still requires the complete merge index to equal the scoped candidate,
and the original unselected remainder must remain unchanged through execution.
Both actual parents are retained. Ordinary slices cannot inherit arbitrary merge
state. See [Git merge-tree](https://git-scm.com/docs/git-merge-tree) and
[Git read-tree](https://git-scm.com/docs/git-read-tree).

A necessary repair discovered outside an already frozen merge manifest does not
expand that registration. Implement may preserve the final candidate, restore
only proven task-owned preimages and establish equality of the entire original
unselected remainder before completing the exact recorded merge with normal
hooks. That preparatory history commit does not establish product acceptance.
After terminal reservation release, the still-active parent may allocate a
distinct finite repair; register the same native worktree at its new HEAD with
the exact repair paths and no inherited merge parent. Old terminal records stay
unchanged and cannot release the new reservation. Reapply retained repairs and
complete final-candidate validation, including affected HEAD-sensitive outputs,
before the final acceptance commit. Follow Implement's
[same-slice continuation](../../implement/references/worktree-cleanup.md#frozen-history-merge-followed-by-a-necessary-repair)
and its serial acceptance, promotion and affected-resource retirement. Independent
preparation in other owned lanes retains Implement's queue admission and frozen
input checks; it does not expand this commit allowance. No new command or
owner-state exception is introduced; explicit no-commit and frozen-baseline
restrictions remain binding.

An immutable stale ordinary registration with no merge parent uses a different
[registered-contribution procedure](../../implement/references/worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration).
Do not amend its predecessor or merge parent, import current prerequisites into
its exact scope or bypass ordinary hooks. When the reviewed contribution and
entire original remainder permit it, the original owner may make only its
one-parent preparatory history commit; product acceptance remains pending.
After terminal release, a distinct finite allocation registers a clean candidate
at the current accepted base with that exact contribution commit as merge parent.
The existing scoped merge retains both parents and destination outside-project
content; the combined result still needs all required final checks, including
affected HEAD-sensitive generated outputs. Old terminal records remain immutable
and cannot duplicate history or release the newer reservation. This procedure
changes no command, schema, guard, authority or explicit no-commit restriction.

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

`implement-status` reads task/owner/slice state, including the validated current
`owner_session_sha256`. For a parent it also returns the recorded destination
worktree, ref and base commit. Before the first milestone it uses the original
branch or its verified initial reconciliation. After a release is acquired it
uses the receiver; the milestone branch and commit still describe the earlier
delivery. Compare the projection with read-only Git observations separately.
Private `implement-discover`
requires origin/session and one literal `--project-scope`; it returns active
parent tasks owned by the current session by default. Only explicit takeover
uses `--include-foreign`. Match native session IDs by their SHA-256 digest,
never by title or creation directory: transferred tasks stay at their original
paths. Discovery is bounded, validates private records, omits closed tasks and
never treats child allocations as independent tasks. It makes no task, owner or
Git changes; an existing store uses the normal repository synchronization lock.
An absent store is returned without creating it. `ambiguous` means multiple
tasks or a scope-prefix/root match requiring exact frozen-project checkpoint
linkage; allowed scopes alone do not supply that linkage. A different origin
checkout is not silently substituted. The helper only observes candidates;
it never contacts a session, selects a winner or certifies quiescence. For a new
session, independently verify release of the prior owner and jobs, then call
`implement-resume` with the same task, current genuine intent receipt,
`--expected-owner-sha256`, `--expected-origin-ref`, `--expected-origin-head`
and `--quiescence-verified`. Use the full human branch ref and full commit
recorded at the released checkpoint for both the parent and active children.
The flag records the lead's
verified decision; the helper cannot discover every external job. Transfer never
expands the immutable plan or allowed slice set.

Cross-session transfer requires the recorded ref and a current HEAD descended
from or equal to both the checkpoint and receiver receipt commits. Same-session
receipt renewal still checks the exact receipt HEAD. The owner rechecks the
checkout before replacing ownership. A forward move never updates an isolated
slice's predecessor, index claim or reservation. See Git's
[ancestry check](https://git-scm.com/docs/git-merge-base).

New macOS grants and registrations pin the volume UUID, directory file number
and creation time. Read the UUID from the open descriptor and verify path
identity again. For outstanding numeric bindings, a changed device number
requires an unchanged inode, a protected preboot grant, pre-existing checkout
and Git metadata, and the same local Data volume for checkout, Git database and
private record. Reject unavailable or inconsistent evidence. Never rewrite the
original bindings. Other systems retain exact device and inode checks. See
[Apple's volume attributes](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/man/man2/getattrlist.2).

Milestone inventory checks every original grant for a surviving branch
when its numeric registration requires macOS volume verification. The
directory must remain stable throughout observation. Bind the exact current
identity in the delivery journal and require it again for retirement.
The baseline keeps its own exact binding.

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
The lead keeps a parent active while further accepted work remains; completing a
finite child does not mean the whole parent task is complete.
The lead owns baseline creation, promotion, verification and acceptance.
For reviewed drafts, include the private archive digest and project scope
in delivery. The owner checks restoration against the task and reviewed
commit before movement, retirement, release and one-use acquisition.
Pending plans allow a paused release and prevent final completion.
The private [milestone procedure](../../implement/references/milestone-delivery.md)
binds the baseline with `implement-baseline` and uses `implement-deliver`,
`implement-retire`, `implement-release` and `implement-restart` under the
repository lock. An outstanding milestone fences ordinary task and child
mutations. Only a verified milestone release permits a fresh receiver without
live coordination or changing branches between milestones with verified content.
For the first milestone of an unbound task, a closed child may already have
reconciled the original history onto the recorded human branch. Follow the
[first binding checks](../../implement/references/milestone-delivery.md#publish-locally-and-retire).
Never infer that reconciliation from a matching branch name or commit alone.
Use `implement-status` to reconcile interruptions. No install, push, PR or
remote merge is included. Standalone commit allowances remain separate.

A verified paused milestone may bind its original owner's task to a sibling
checkout at the exact delivered commit. Use the private `implement-relocate`
action through the installed owner. Verify the returned destination, hand off
the existing branch and resume from a fresh receipt at that checkout. See
[relocation and one-use continuation](../../implement/references/milestone-delivery.md#relocate-a-paused-milestone).

For a manually checkpointed owner with a resumed milestone, the installed
`implement-restore-branch` action can restore the recorded receiver branch
in the original checkout. It verifies a preservation sibling and fences
other task mutations during an interrupted restore. Use the
[recorded-branch recovery procedure](../../implement/references/milestone-delivery.md#restore-the-recorded-branch).

A verified manual checkpoint also permits `implement-relocate` before delivery.
The parent binding follows the current owner and the recorded feature tip.
Registered execution lanes retain their index and reservations, including
unfinished merges. See the [checkout move](../../implement/references/milestone-delivery.md#relocate-a-paused-milestone).

The same native parent owner can recover the stopped queue generation after
a completed manual move with `implement-recover-paused-queue`. The commit
owner verifies the bound directory, feature tip, owner and fenced queue before
restoring evidence for inactive cleanup. See the [handoff procedure](../../implement/references/milestone-delivery.md#recover-a-relocated-queue-for-takeover).
