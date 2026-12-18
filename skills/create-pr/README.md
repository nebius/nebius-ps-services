# Create PR

## Using this skill

1. Open the worktree for the independently mergeable task. Verify its branch,
   latest tests and full difference from the intended base.
2. Enter `$skills:create-pr`. Earlier commits and related cross-project edits on
   the branch are part of its PR. An unrelated task in a different worktree
   gets its own PR from that branch.
3. Read back the PR number, base and head. Continue with `$skills:review-pr`
   and that PR number if review is still pending.

After a confirmed ordinary merge, read the local default refresh outcome.
If it was skipped, resolve the reported reason in the default checkout and run
`$skills:update-branch` there.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

Ordinary publication uses the transaction owner's
[bound PR intake and publication](references/pr-publication.md). Existing PRs
bind separate base/head repository identities and refs. Fork repairs use unique
local aliases and preserve the original PR/history. Every push is journaled,
non-force, protected against advertised-head races and independently read back.
Private task/checkpoint/closure authority remains v4. Historical records require
individual reconciliation, not a blanket block on new operations.

`create-pr` turns local work or named branches into reviewable GitHub pull
requests. It is designed for branch-safe PR creation without hand-driving Git
and GitHub steps.

## What It Does

- Rejects publication from every state-classified managed child, integration
  candidate, nested worker, or inconsistent ownership claim and routes it to
  its local owner; only an unmanaged final source branch may become a PR head.
- Creates or reuses feature branches.
- Reuses the current non-default branch as the normal path, staging existing
  work only after formatting, whitespace, lint, and test gates complete,
  validating the staged diff, committing it, pushing it, and opening or reusing
  a PR without creating another branch.
- Runs safe pre-test hygiene before local tests, waits for local tests to
  finish, and commits only after selected checks pass or a real blocker is
  reported.
- Merges the latest `origin/<base>` into the PR branch before PR creation so
  the branch is current without rewriting history.
- Keeps PR branches conflict-free against the base branch when possible.
- Repairs safe branch-owned validation, build, lint, test, or GitHub check
  failures before presenting PR creation as handled.
- Waits for available GitHub PR checks to reach a terminal state before
  reporting a PR as ready.
- Opens or reuses GitHub pull requests.
- Explains the purpose, problem, project changes, expected outcome and
  observed checks or gaps. Verifies the resulting title and body on GitHub.
- Preserves explicit user-supplied PR titles and bodies.
- Retained historical SDLC bindings block mutation and publication. Inspect
  ownership and report the blocker without invoking archived skills or changing
  historical state.
- Reports PR URLs, readiness, and merge order for multi-branch work.

Ordinary completion gives PR readiness, merge settlement and post-merge
verification independent, fixed 86,400-second (24-hour) budgets. Gate changes,
repairs and reruns retain their deadlines. An explicit user continuation can start
a new ordinary observation attempt while preserving the original transaction.
Caller-supplied checkpoint deadlines remain authoritative; release callers retain
their own phase budgets and explicit resume rules. Timeout preserves progress and leaves
GitHub work running, with the exact resume command in the completion report.

## Commit Continuation

One explicit PR task covers successive validated stage/commit/push repairs.
The shared `commit` helper begins a private task before any branch movement,
including clean starts, and binds its grant to the selected repository,
feature branch, native session, origin and base. Each attempt still requires
whole-repository candidate review and normal hooks. The grant permits corrected
no-commit retries and closes when the PR task finishes. It does not change
the one-actual-commit limit for standalone tasks or retained historical ownership restrictions.
See [commit continuation](references/commit-continuation.md) for the private
protocol and recovery boundaries.

## Architecture

```text
Local git state
  |
  v
Branch selection or current-branch reuse
  |
  v
Commit current feature-branch work or reuse requested commits
  |
  v
Base refresh, merge update, or conflict handling
  |
  v
Run focused validation, nested code-review and the description check
  |
  v
Push branch
  |
  v
Open or reuse GitHub PR and verify the published text
  |
  v
Local review-pr -> safe repairs/review -> reviewed PR (default)
  |
  v
Explicit merge intent only -> merge-pr -> actual merge and result CI
```

## Workflow

1. Inspect status, remotes and branches. Stop on managed or retained historical
   ownership before mutation. Identify open PRs by both repositories and refs
   before binding each target at intake.
2. If already on a non-default branch and no branch was named, reuse that
   branch. For dirty work, run safe formatting, whitespace, lint, build, and
   test checks first, wait for local tests to finish, then stage with repo-root
   `git add -A`, validate the staged diff, and commit.
3. Select or create the target branch only when needed.
4. Refresh against the base branch, then merge `origin/<base>` into the target
   branch before PR creation. For a `main` base branch, merge `origin/main`.
5. Rerun focused validation after formatting fixes, merge, or conflict
   repair, and repair safe branch-owned failures.
6. Freeze the final base/head and run nested read-only code-review of the complete
   diff and affected callers. Safe repairs require fresh validation and review.
7. Check the description, verify removal of any stale owned closing references
   and reconfirm PR identity before the transaction owner pushes.
8. Open or reuse the PR and read back its exact title, body and revision.
9. Keep repairing available branch-caused check failures when safe, or mark a
   real blocker. If GitHub checks are still pending, report the PR as pending
   instead of ready.
10. For ordinary work, run local review-pr and safe canonical repairs until the
    final head/base passes, then stop at the reviewed PR by default. Only explicit
    merge intent delegates to merge-pr and observes actual merge and result CI.
    Historical bindings remain blocked.
11. Return PR/review identity, selected completion outcome and any blocker.

## Writing and updating descriptions

Give the skill the task and any relevant issue links. It reuses evidence from
the project, branch, tests and review before asking about any material ambiguity.
A short fix can take a few sentences. A connected change explains what each
project contributes and how the integration was checked. See the
[writing rules](references/pr-description.md), [template](assets/pr-template.md)
and [examples](references/pr-examples.md).

Generated prose is bounded by invisible comments. During this task and its
trusted continuations, the offline helper compares the last verified generated
region with the live text before refreshing it. Human additions outside the
region survive. Edits inside it, missing proof or ambiguous ownership leave the
text intact. The skill reports gaps privately. An issue link alone authorizes
no comments or closing edits. The separate issue workflow also preserves
edits inside its markers and stops a repair push if stale closing lines remain.
The bundled template does not change GitHub's manual PR form.

## Core Concepts

- Do not leave new work on the default branch.
- For new PR creation, reuse the current non-default branch. Existing PR repairs
  select their bound target, including the namespaced alias for a fork.
- Resolve the actual `origin` default branch and bind both authorization and PR
  creation to that exact base; do not guess a default branch name.
- Do not guess when GitHub authentication, remotes, or branch ownership are
  unclear.
- Always stage local work from the repository root with `git add -A`; do not
  narrow PR commits to selected paths.
- Run format and whitespace checks before tests when those checks may change
  files, wait for tests to finish, then stage and commit.
- Refresh base refs, then use the shared helper's private `sync` before PR
  creation. Review/check the actual result and acknowledge its exact tree.
  The helper owns the normal merge without rewriting history.
- Use the owner's private `publish-target` for ordinary publication.
- Do not rebase or force-push inside this skill.
- Use draft PRs for incomplete work when that better matches readiness.
- Preserve one PR per branch.
- Treat a known fixable branch-owned failure as unfinished PR creation, not as
  a successful handoff with a link.
- Do not call a PR ready while local tests or GitHub checks are still pending.
- Retained historical bindings block ordinary publication and repair; report
  the ownership constraint without invoking archived skills.

## Files

- `SKILL.md`: PR creation workflow, guardrails, and command guidance.
- `agents/openai.yaml`: UI metadata and default prompt.
- `references/command-reference.md`: exact Git and GitHub CLI command cookbook
  loaded when executing or validating PR operations.

Private task intake freezes all selected local, remote-only or planned feature
refs and dependencies. Recorded sync handles no-op, fast-forward and normal
merges; multi-branch order checks use one declared scratch ref with exact cleanup.
Safe no-commit retries preserve the original task authorization and require a
fresh candidate review. Explicit finish covers completed, cancelled and
zero-commit tasks at the selected public completion boundary. Private handoffs
retain the grant. Local review and protected Actions approval are separate from CI.

## Ordinary completion

Default invocation performs complete nested code-review before publication,
then local review-pr, safe repair/revalidation and GitHub readiness checks. It
stops at the reviewed PR. Explicit "create a PR and merge it" delegates merge-pr.
An action request such as "Can you create a PR and merge it?" has the same
meaning; asking whether the skill merges by default does not authorize a merge.
There is no preparation flag; publication skills retain their own prep modes. Reuse the current feature branch; from default create a feature before the
canonical whole-repository commit. All agents stay local. Unsafe findings and
human objections stop. Historical bindings remain blocked.
See [the completion contract](references/ordinary-completion.md).

### Local checkout completion

The canonical commit transaction owns safe target checkout and outer completion.
See [the completion contract](../create-pr/references/checkout-completion.md) for
private review execution, parent create-only behavior, verified-result fast-forwards, resumed
work and publication-preserving policy. Merge, CI/Pages, local refs and deletion
are reported independently. No public skill flags are added.

## Issue resolution across delivery

The [shared handoff contract](../worktree/references/issue-resolution.md) assigns
review and saved plans to github-issues, local implementation and individual
acceptance evidence to Implement, concise comments and verified closing references
to create-pr, and merge/issue-state verification to merge-pr. GitHub performs
native issue closure on default-branch merge when enabled. A partial fix or mere
issue mention never qualifies. Each delivery owner retains its explicit authority;
review does not start implementation, PR creation or merge.

## Enrolled repository automation

Shared Actions authority: enrolled repositories route laptop and hosted requests through one merge/release controller; PR lifetime waivers are durable policy, not labels. See the skill contract and sibling merge-pr automation-authority reference.

UAT follows the [shared optional policy](../worktree/references/optional-uat.md).
Requested campaigns wait for a meaningful ready scope. An existing test environment
uses its project harness directly; container/Nebius campaigns require explicit
skill selection. Missing optional prerequisites leave a handoff without blocking
implementation or eligible publication. Actual failures and cleanup remain owned.

## Delivery waiting and optional UAT

Ordinary merge returns after confirmed merge and destination containment.
Use `merge-pr --wait-for-result` to wait for full result CI and Pages. Release
publication instead verifies its exact-commit service/shared publisher profile.
Additional live/cloud/UAT campaigns are opt-in; required CI, review, recorded
failures and cleanup remain binding. Archived workflow bindings do not authorize ordinary publication.
