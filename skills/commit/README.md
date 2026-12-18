# Commit

## Using this skill

1. Open the worktree for the change you want to commit. Review its staged,
   unstaged and new files, including any shared code, tests, or CI changes.
2. Enter `$skills:commit`. It reviews the complete checkout and records the
   local commit on the current branch. The project prefix is a naming aid.
3. Read the reported commit and status. When the task is ready for a PR,
   continue from the same worktree with `$skills:update-branch`.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

`commit` creates a fast local Git commit on the current branch without pushing.
It inspects, stages, validates, commits, and reports status. Publishing belongs
to `commit-push` or `create-pr`.
It may also execute one exact commit delegated by a fresh explicit
`$worktree integrate` after that workflow proves the checkout is eligible.

## Usage

```text
$commit [commit-message]
run $commit [commit-message]
apply $commit [commit-message]
execute $commit [commit-message]
```

The message is optional. Natural-language action requests and native skill
mentions anywhere in a request are supported: "please commit all changes",
"could you commit this?", or "use commit for these changes". No additional
public flags exist. Help, discussion, examples, negation, and requests to edit
the skill are non-actions. A default-branch commit needs separate clear consent
for that branch; commit-push always rejects default-branch publication.

The hook records nonauthorizing root-turn metadata for the current checkout.
The root agent interprets user intent and passes the receipt digest and typed
action to private `begin` before any branch or HEAD movement. The helper binds
an immutable task grant under the repository lock. Each `prepare` then binds
an independently reviewed exact-tree attempt. Receipt validity proves origin and freshness, not meaning;
semantic judgment belongs to the root agent. Neither implicit skill selection
nor a receipt grants Git authority. Never ask users to repeat a magic phrase.
Unrelated turns update a separate receipt without overwriting active claims.
Keep the original receipt digest throughout the task. A failed attempt that
created no commit may be corrected and re-prepared without another user prompt.
The task allows one actual standalone commit; replay cannot create a second.
`finish` closes completed, cancelled and zero-commit tasks.

An explicitly requested new publication branch may start from the freshly
fetched remote default even when the caller is on another feature branch.
The private PR intake requires a clean checkout and a new name, freezes the
default commit before branch creation, and preserves the previous feature ref.
Ordinary release/PR requests still reuse their current selected branch.

When the user explicitly requests a separate new branch while retaining caller
work, private `begin-isolated` freezes the remote default and absent target before
allocating an independent repository. It preserves caller files, index and refs.
The child uses the original authority and ordinary prepare/review/publish gates;
its first push requires the remote branch to remain absent. After PR creation,
`open-review` binds the exact published PR without rewriting either grant.
Closing the parent revokes the child; unpublished work remains available for recovery.

Capture failures report a fixed nonblocking reason: `PROMPT_UNAVAILABLE`,
`NATIVE_IDENTITY_UNAVAILABLE`, `REPOSITORY_UNAVAILABLE`,
`RECEIPT_WRITE_FAILED`, or `CAPTURE_FAILED`. They expose no raw prompt,
exception details or usable receipt digest. Validation failures preserve the
previous receipt; a publication error may occur after atomic replacement.
Neither outcome changes authorization or claim state. Do not reuse an earlier
receipt when the current prompt has no successful capture context.

Diagnose native event delivery, required identity fields, Git discovery and
private-state publication at their owning boundary. Codex uses native
`turn_id`; Claude uses its native `prompt_id` through the host adapter.
Do not invent identifiers or derive them from transcripts. Installation and
fixture tests do not prove active-session dispatch: verify native hook trust
and observe a real prompt produce fresh receipt context before publication.

## Calls From Other Skills

The parent task's authorization can cover a call to this shared skill; users
need not repeat a standalone commit phrase. Worktree integration delegation
stays exact; Implement workers return uncommitted deltas and its primary lead
uses [native scoped local commits](references/implement-local.md). The same
installed transaction owner binds a genuine root receipt, finite accepted slice
IDs, exact native worktree/HEAD and file manifests. Scoped acceptance preserves
unrelated files and index entries, supports exact-parent candidate merges and
reconciles interrupted attempts. It adds no public command or execution engine.
For mixed incoming history, the owner computes the three-way result privately
and applies only reviewed project paths, preserving the destination's outside
files and both exact parents. A durable application fence prevents an interrupted
merge initialization from being accepted as the completed result. Unsupported
structural conflicts and concurrent changes remain explicit refusals.
The primary lead can allocate a distinct finite follow-up beneath an active
accepted task, using the same genuine current receipt and contained project
scope. Immutable child allocations preserve earlier grants and consumed slices;
they do not reopen closed tasks or authorize unrelated work.
For [takeover after a restart](references/implement-local.md#resume-and-closure),
the owner verifies persistent macOS directory identity and the released human
branch and commit. Forward commits leave isolated predecessors unchanged.
For a frozen history merge followed by a necessary repair, the existing owner
can complete the preparatory merge and then register a distinct repair on the
same worktree's new HEAD after releasing the old reservation. Implement keeps
the logical product slice open until final validation, acceptance and cleanup;
the intermediate local commit grants no product acceptance or delivery.

Before a slice is prepared, the primary owner can explicitly add a necessary
in-scope file to its exact manifest using a compare-and-set registration digest.
The original registration is retained, interrupted publication fences preparation,
and only exact replay recovers it. Prepared or attempted registrations remain
immutable; the task scope, commit allowance, worktree and HEAD never expand.
Retained historical SDLC records keep their admission, branch preparation and
commit ownership constraints. Archived skills are unavailable in this catalog;
their absence never authorizes ordinary commits over retained claims. The
prompt hook still records nonauthorizing turn metadata.
An authorized unmanaged `create-pr` task
uses its own private continuation grant for successive independently reviewed
commits and safe failed-hook retries. The PR skill owns pushes and checks;
ordinary direct commit and commit-push tasks allow one actual commit plus safe
no-commit retries. See
[PR continuation](../create-pr/references/commit-continuation.md).

A stale ordinary registration may preserve its exact contribution with a
normal-hook preparatory commit, followed by a distinct current-base integration
allocation. Keep the old registration immutable and qualify the combined result
before product acceptance. See the [stale-contribution procedure](../implement/references/worktree-cleanup.md#stale-registered-contribution-followed-by-current-base-integration).

## What It Does

PR coordinators also use the private read-only `inspect-pr-access --repository
OWNER/REPO --pr NUMBER` helper before repair allocation. It shares the final
publication permission rule, reports eligible/denied/unknown evidence, and
performs no Git or state mutation. This is not a public commit action and grants
no transaction authority. See [branch access](../review-pr/references/branch-access.md).

- Resolves the Git repository root and runs Git commands from there.
- Inspects the complete tracked and untracked diff before staging and stops on
  obvious unsafe or incoherent content.
- Stages the complete repository diff with repo-root `git add -A`.
- Runs lightweight staged validation with `git diff --cached --check`.
- Uses a provided commit message or generates a concise imperative one.
- Creates a local commit with normal hooks enabled.
- Reports the final branch status and whether anything remains dirty.
- Uses a hidden task grant and one-shot attempt claims so corrected candidates
  can be retried while the one-commit limit and exact review remain enforced.
- Shares that local transaction owner with a semantic commit-and-push request;
  the publication skill still owns and bounds the later remote effect.

## Architecture

Commit intent and transaction preparation share the trusted Git-profile
validator for disposable SDLC fixtures. Only its exact validated configuration
keys are exempt from the ordinary environment-override rejection. The profile
must match the actual checkout and sealed origin; it grants no commit authority
and cannot be reused for an unrelated repository.

```text
Semantic root-user request and receipt binding
  |
  v
Current branch and fast safety checks
  |
  v
Temporary-index candidate and complete diff inspection
  |
  v
Selected-installation repository lock and drift revalidation
  |
  v
Exact full-repository staging, validation, and local commit
  |
  v
Final status report
```

## Core Concepts

- The skill is current-branch only.
- `git add -A` is mandatory and always runs from the Git repository root
  because monorepo changes often span projects.
- The public workflow stays `$commit [commit-message]`; authorization, the
  temporary index, token, lock, and claim states are internal implementation
  details.
- The current working directory never narrows the commit scope.
- Repository-shaping Git environment is rejected before discovery or
  mutation; only the transaction-owned temporary preview may override
  `GIT_INDEX_FILE`.
- The preview preserves the original index timestamp so Git still detects
  same-size edits with unchanged file timestamps. It leaves the real index
  unchanged and retains private temporary-file creation and cleanup.
- Project lifecycle status is advisory and never gates direct execution.
  The original task authorization plus the transaction's Git, branch,
  Worktree, secret, and workflow-conflict checks remain authoritative.
- The skill never pushes, opens PRs, repairs branches, or writes Agentic SDLC
  run state.
- Commit hooks should run normally.
- Delegated worktree commits remain local, require the exact preflight branch
  and head, bind the reviewed staged tree to the resulting commit tree, and
  return a clean direct-descendant commit to the integration workflow. A
  durable source-scoped preparation claim blocks competing Git/Worktree owners
  while the commit runs. Delegation is never permitted for nested/coordinated
  children or active integration attempts.
- Direct transactions move through `PREPARED`, `STAGED`, and `COMMITTED`;
  drift becomes `STALE`, while a hook-altered or otherwise uncertain commit
  becomes `REVIEW_REQUIRED`. The private review transition can complete only
  the currently checked-out, clean, exact direct child after its actual commit
  and tree have been reviewed. Failed hooks that create no commit become stale
  and may retry under the same task after unchanged history and a newly reviewed
  candidate are proved. Recovery never resets, amends, or unstages user work.
- Immutable per-attempt authorizations prevent another PR branch from replacing
  an earlier branch's evidence. The repository lock is inherited by Git
  children, so a helper crash cannot leave a surviving writer unfenced.
- Cancellation retires proven unused claims. Actual or uncertain effects remain
  recorded; exact result review is metadata-only and does not reopen the task.
- Root schemas change together without converting legacy authority. Worktree
  integration retains its separate exact transaction contract.
- Worktree ownership and direct commits share one common-repository lock within
  the selected agent installation. A
  direct claim refuses a manual Worktree preparation or reservation for the
  same source ref. Authenticated automatic candidates do not reserve human refs;
  final promotion and ordinary commit share the brief repository lock. Malformed
  ownership or coordination records fail closed
  before staging. Retained historical SDLC claims keep their original commit
  ownership even though their skills are archived.
- Implement workers leave changes uncommitted. The primary lead binds and
  accepts the combined slice through the native Implement route of this owner.
  Historical SDLC records remain inactive evidence. Root commit transactions reject obsolete
  worker authorization and claim formats without modifying their history.

## Files

- `SKILL.md`: Runtime workflow, guardrails, commands, and output contract.
- `agents/openai.yaml`: UI metadata and default prompt.
- `assets/hooks/commit_intent.py`: Nonauthorizing root-turn metadata for
  semantic commit and commit-push action binding.
- `scripts/commit_transaction.py`: Temporary-index preview, one-shot claim,
  locked staging, normal-hook commit, exact recovery verification, and private
  acknowledgement of a reviewed hook-modified direct child.
- `scripts/implement_local.py`: Finite native Implement slice registrations,
  exact scoped commits/merges, preservation checks and resumable ownership.
- `scripts/implement_milestone.py` implements the protected local
  [delivery and release procedure](../implement/references/milestone-delivery.md).
  It rechecks worktrees on retry and verifies each removal target after
  recording intent. It tracks accepted paths separately from the changes
  needed to advance the checkout.
  Before the first milestone, an unbound task can prove a previously
  reconciled destination through its own closed scoped merge. The owner
  pins that merge at baseline binding and verifies it again at delivery.
  Older numeric worktree registrations require the original grant checks.
  Cleanup verifies the precise identity observed at delivery.
  For unfinished drafts the owner binds the reviewed archive before branch
  movement and checks its contents before cleanup, release and restart.
  When a queue has a frozen review, release also verifies that its digest
  matches the archive bound at delivery.
  Current and prior milestone journals allow up to 2 MiB for cumulative
  path evidence. Ordinary transaction records retain their separate limit.
  Only a verified release supports resuming on a proven replacement feature branch.
- `scripts/implement_merge.py`: Private scoped merge implementation, loaded
  relative to its owning file so read-only consumers can load the transaction
  by absolute path without relying on ambient module search paths.

See [private task lifecycle](references/task-lifecycle.md) for the shared protocol.

### Local checkout completion

The canonical commit transaction owns safe target checkout and outer completion.
See [the completion contract](../create-pr/references/checkout-completion.md) for
private review execution, parent create-only behavior, verified-result fast-forwards, resumed
work and publication-preserving policy. Merge, CI/Pages, local refs and deletion
are reported independently. No public skill flags are added.

## PR publication ownership

Publication checks the reviewed base against the live bound base ref, since a
PR payload can retain an older base snapshot after synchronization. New pushes
require an open PR and fresh write permission. Exact publication readback can
settle a successful push after the PR closes or merges, without another write.

The private create-pr continuation also uses `scripts/pr_publication.py` for
bound PR intake, safe destination resolution and advertised-head guarding.
`publish-target` journals one non-force update, verifies remote/PR readback and
fences uncertain or advanced heads. It is not a public commit action and does
not change standalone commit-push or SDLC ownership. See the
[publication contract](../create-pr/references/pr-publication.md) for task v3
cutover, fork aliases and recovery. Install the complete trusted skill folder;
do not copy the entrypoint without its sibling module.

When a single-branch clone lacks the publication branch's remote-tracking ref,
the owner may establish that baseline only from a live remote head equal to
the immutable local intake head, before any publication attempt. A different
remote head remains a reconciliation blocker; non-force and advertised-head
checks still apply.

## Historical transaction administration

The internal [audit and retirement helper](references/transaction-retirement.md)
inspects historical tasks without executing them. Unproven owners and remote
effects remain retained. Eligible retirement archives evidence and leaves a
non-executable tombstone; it never manufactures successful completion or changes
shared receipts, claims or Git refs. This adds no public `$commit` flags.
