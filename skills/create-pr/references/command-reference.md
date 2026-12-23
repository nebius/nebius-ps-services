<!-- Staging and commits in this cookbook are effects owned by the canonical
shared commit helper; never run them as raw agent Git commands. Read
commit-continuation.md before preparing local commits. -->

# Create PR Command Reference

Read this file when `create-pr` needs exact Git or GitHub CLI commands for
branch detection, validation, base merges, ordered merge simulation, PR lookup,
checks, or PR creation.

## Branch And Base

- Default branch detection:
  - `gh repo view --json defaultBranchRef --jq '.defaultBranchRef.name'`
  - fallback: `git symbolic-ref --short refs/remotes/origin/HEAD | sed 's#^origin/##'`
- Refresh refs:
  - `git fetch origin`

## Local Validation

- Pre-test hygiene and local validation before committing:
  - `git status --short`
  - `rg -n '^(<{7}|={7}|>{7})'`
  - `git diff --check`
  - run existing formatter/lint commands for touched files when available
  - run focused local tests and wait for completion
- Complete local-work staging:
  - `git status --short`
  - private `prepare`, complete candidate review, then `execute`
  - the helper owns `git add -A`, staged checks and normal-hook commit

## Conflict And Base Merge

- Conflict checks:
  - `git merge-tree --write-tree origin/<base> <branch-or-origin/branch>`
  - `git diff --name-only --diff-filter=U`
  - `rg -n '^(<{7}|={7}|>{7})'`
- Base branch merge before PR creation:
  - `git fetch origin`
  - `git merge-tree --write-tree origin/<base> HEAD`
  - private `sync`, review/check its actual tree, then `sync --reviewed-tree <tree>`
  - rerun focused validation after the merge
  - complete the [description check](pr-description.md), including stale
    closer removal, before the owner's [private publish-target](pr-publication.md)

## Current Feature Branch Path

- Current feature-branch PR path:
  - `git branch --show-current`
  - [identify existing PRs](#identify-and-read) and bind them at intake
  - `git status --short`
  - `git diff --check`
  - run existing formatter/lint commands for touched files when available
  - run focused local tests and wait for completion
  - private `prepare`, complete candidate review, then `execute`
  - the helper owns `git add -A`, staged checks and normal-hook commit
  - `git fetch origin`
  - `git merge-tree --write-tree origin/<base> HEAD`
  - private `sync`, review/check its actual tree, then `sync --reviewed-tree <tree>`
  - rerun focused validation after merge
  - check the [description](pr-description.md), verify any stale closer
    removal and reconfirm PR identity before [publish-target](pr-publication.md)
  - follow [Pull Request](#pull-request) for metadata writes and readback

## Ordered Merge Simulation

Use the canonical installed transaction helper's private `validate-order` with
its existing task key and ordered `--branch` arguments. Intake must already
have frozen `--validation-branch`. It records source SHAs, performs normal-hook
merges on that ref, switches back and removes only its exact recorded scratch state. Do not
run ad hoc switches, merge aborts or scratch-ref deletion around the helper.

## Pull Request

Use the [bound identity](pr-publication.md) and a trusted installed copy of
`scripts/pr_description.py`. Always pass argument values as data, never build
shell code from content. The variables below denote validated arguments and
fresh paths in an owner-only directory outside Git (directory 0700, files
0600, umask 077). Keep the helper, draft and output paths independent of
contributor input. Never print the JSON or private drafts in logs.

### Identify and read

Use the bound PR number for existing work. Search all matches before intake,
before push and before creation. Use the remote head ref, never a local fork
alias. Start with a positive list limit and increase it on full pages until
results are complete. Stop if completeness cannot be established.
Filter by both repositories and refs, then verify numeric identities under
the publication contract. Resolve ambiguity before writing.

```bash
gh pr list --repo "$repo" --state open --base "$base" --head "$branch" --limit "$limit" \
  --json number,url,baseRefName,headRefName,headRepository,headRepositoryOwner
gh pr view "$number" --repo "$repo" \
  --json id,number,url,state,title,body,baseRefName,baseRefOid,headRefName,headRefOid,headRepository,headRepositoryOwner \
  > "$snapshot"
```

Use a new snapshot for each read. Check the PR is open on the intended base
repository and number, with the bound head repository, refs and expected
SHAs for this step. Before a repair push the remote head is still the old
one. After publication require the reviewed head. Recheck permissions for
metadata changes separately from branch write access.

### Prepare the body

For a **new generated body** use only the first command. For a **refresh**
use only the second. For author-supplied content use the exact supplied file
without rendering. Follow [ownership rules](pr-description.md#decide-what-can-change).

```bash
python3 -B "$helper" render --draft "$draft" --output "$body"
python3 -B "$helper" render --draft "$draft" --output "$body" \
  --previous "$verified" --current "$snapshot"
```

The draft contains generated prose only. The helper adds invisible
`skills:create-pr:start` and `skills:create-pr:end` boundaries. Supply as
`$verified` only a successful readback of this task's own generated write
to this PR, carried privately across authorized handoffs. Use distinct files
for independent reads. Never substitute a new live read for missing proof.
The helper checks PR node IDs and exact region equality, leaving human
and issue sections untouched.

Require a fresh, unused output path. An unchanged result skips the body edit.
On any error leave existing files intact and discard only partial output
created by this attempt. Preserve ambiguous or edited text and report it
privately. Correct input or file errors before retrying. Never retry a refresh as new generation.

### Publish and verify

Run only the selected operation after the branch publication guard and the
[description check](pr-description.md). For creation add `--draft` when
required. For a body edit omit title options. Use `--title "$title"` on
edit only for an explicitly directed title change. For title-only edits omit
the body option. Reuse unchanged PRs without writing.

```bash
gh pr create --repo "$repo" --base "$base" --head "$branch" \
  --title "$title" --body-file "$body"
gh pr edit "$number" --repo "$repo" --body-file "$body"
```

Immediately before editing, repeat the identity and text read. If either
changed, discard the stale candidate and reassess from the fresh snapshot.
This check cannot lock out simultaneous writers. On uncertain results, read
back first, including a full lookup for uncertain creation. Never retry
blindly, create duplicates or overwrite a competing change.

After creation, reuse, every edit and final issue rendering, repeat the view
above into a fresh file. Independently check identity and revision, then
compare the expected title and complete body, including protected text.
Use exact UTF-8 bytes without adding a newline. For preserved fields take
expected values from the pre-write snapshot. For a confirmed no-op compare
with the last accepted snapshot.

```bash
python3 -B "$helper" verify --current "$readback" \
  --title-file "$expected_title" --body-file "$expected_body"
gh pr view "$number" --repo "$repo" --json mergeable,mergeStateStatus
gh pr checks "$number" --repo "$repo"
```

Only a successful comparison against the intended write qualifies as a
verified update. On mismatch, resolve identity, content and ownership again
before continuing. Report unresolved differences as pending. The helper
cannot prove authorization, semantic accuracy, identity binding or readiness.
Use the caller's fixed deadline for polling checks or bounding
`gh pr checks "$number" --repo "$repo" --watch`. Remove private files
at task completion. Never persist an authorship database.

See the GitHub CLI manuals for [list](https://cli.github.com/manual/gh_pr_list),
[create](https://cli.github.com/manual/gh_pr_create),
[edit](https://cli.github.com/manual/gh_pr_edit) and [view](https://cli.github.com/manual/gh_pr_view).

## Checkout and outer completion

Use the canonical private operations in [checkout completion](checkout-completion.md)
for selected target checkout, merge recording, safe pause and terminal completion.
No public skill flags are added. Never advance or delete a local branch through
an ad hoc command to work around an incomplete owner checkpoint.
