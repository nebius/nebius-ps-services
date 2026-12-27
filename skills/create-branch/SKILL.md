---
name: create-branch
description: "Use only when the user explicitly asks to create a fresh branch with create-branch to start a new local branch from origin's freshly fetched default. Create a linked task worktree by default; --no-worktree switches the clean primary checkout; not for updating the current feature branch or publishing."
disable-model-invocation: true
---

# Create Branch

## Help

For `$create-branch --help` or `$create-branch -h` (including native Claude forms), return concise help and stop before
any workflow step. State the purpose and invocation policy. Show exact usage
for every public action. Describe each public action, positional
argument, and flag in one concise line, including `-h, --help`; say "No
additional public flags" when there are no others. Use only the documented
public interface. For internal or coordinator-only skills, state that boundary
and that no standalone public workflow action exists. After the selected
`SKILL.md` is loaded, help is report-only: do not call any additional tools,
inspect project state, or modify files, private state, Git, or external systems.
Never expose private helper actions or flags or treat help as workflow
authorization.

## Usage

- `$create-branch` creates a generated branch in an independent linked worktree.
- `--branch <name>` chooses the literal new branch name in either mode.
- `--no-worktree` creates the branch in the clean primary checkout and switches to it.
- `-h, --help` shows usage without effects.

Use `$skills:create-branch` in the Codex plugin or `/skills:create-branch` in the Claude plugin. Explicit
invocation authorizes local branch creation. Choose the goal of the branch
before starting it. A single task can span projects and shared files.

## Workflow

1. Start in the selected repository, from its primary checkout or an
   independently owned linked task checkout, on a named committed branch. Read
   applicable instructions and respect explicit Git locks and active owners.
2. Run `scripts/create_branch.py` relative to this skill from the intended
   directory. Pass the requested name as one literal argument and forward
   `--no-worktree` only when explicitly selected. The helper checks current
   checkout ownership through the installed workflow owners.
3. Pin origin's advertised default commit and fetch only its default branch.
   Stop on observed commit drift. The isolated mode preserves the caller’s `FETCH_HEAD`.
   Validate a supplied name literally. Otherwise use the original invocation
   directory to find the enclosing project folder (canonical spec pair, then
   project manifest). At the root or outside a recognized project, use the origin
   repository slug. Append eight random lowercase letters/digits. Check local and advertised
   remote names, including namespace and case collisions. The new branch has
   no upstream. A network failure stops before checkout creation.
4. In the default mode, create the branch at the fetched SHA in a new
   directory below `<primary-checkout-name>-tasks` beside the primary
   checkout. The invoking checkout may have staged, unstaged or untracked work.
   Its local default may lag origin. Verify the new checkout's registration,
   branch, commit, upstream and clean status. Report the absolute directory
   and tell the user to start the task's terminal or agent there. Report
   the primary path and branch and the registered default-branch checkout(s)
   in both modes. If the list is empty, say the default has no local checkout.
5. With `--no-worktree`, require the ordinary clean primary checkout.
   Check untracked files, submodules, index flags that hide work, pending
   operations and affected linked registrations. Fast-forward the local default
   or create it with origin tracking. Stop on ahead/divergent history. Switch
   to the named or generated feature at the exact fetched commit.

## Failure handling and output

Report the branch, frozen base, checkout path, local-default disposition and
clean status on success. Report the failed phase, observed checkout and any
retained path or branch on failure. Do not fall back to switching in place,
reuse an existing path, delete a partial checkout, stash, stage or retry
blindly. Reconcile observed effects before trying again. Normal hooks and
signing remain active. Each successful bare invocation creates a separate task.

Use `$update-branch` to integrate the current remote default into existing work.
Commits, PRs, managed worktrees and publication retain their own workflows.

## Learning Loop

When using this skill, capture durable, reusable, public-safe learnings
in the narrowest appropriate surface only when the task contract allows source edits.
For read-only/report-only work, or when a learning is not public-safe,
evidence-backed, in scope, or free of unverified/vendor-specific claims, do not
edit skill sources; report that it was skipped. Do not capture secrets, private
URLs, customer data, raw logs, or one-off local state.
