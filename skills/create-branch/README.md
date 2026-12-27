# Create Branch

Start an independently mergeable task in its own Git worktree. The result
lists the task path and branch, the primary path and branch, and any checkout
holding the local default branch.

## Start a task

1. Start in the project folder, such as `services/vpngw`.
2. Enter `$skills:create-branch` in the agent prompt. It creates a branch with a
   name like `vpngw-k7m2x9pq` in an independent worktree.
3. Open the printed worktree path and start your agent in the selected project
   inside it. Keep the original terminal open for your other work.

Automatic names use the enclosing project folder and eight random lowercase letters
or digits. The helper looks for the project's requirements and design, then for
a project manifest such as `pyproject.toml`, `package.json`, or `Chart.yaml`.
At the repository root or in a grouping directory, it uses the origin repository
name. Use `$skills:create-branch --branch fix/nebius-vpngw-343234` for an exact name.

For VPN work, the new project path is `<printed-worktree>/services/vpngw`.
The branch starts at origin’s freshly fetched default. The new directory has
its own files and staging area. Existing work can stay in the checkout you
started from. A task can include several projects and their shared tests or CI. Keep each
independent worktree open in its own terminal or editor. Open one PR per task
branch. A project prefix does not filter that PR’s files.
All worktrees share the repository's branches and remote-tracking refs. Creating
the task refreshes the remote default ref and keeps the local default branch at
its prior commit, if it exists. The caller keeps its previous `FETCH_HEAD`. If
the fetched default differs from the advertised commit, run the skill again.

| Invocation | Result |
| --- | --- |
| `$skills:create-branch` | Create a generated branch in a new linked worktree. |
| `$skills:create-branch --branch <name>` | Create a named branch in a new linked worktree. |
| `$skills:create-branch --no-worktree` | Switch the current clean primary checkout to a generated branch. |
| `$skills:create-branch --no-worktree --branch <name>` | Switch the current clean primary checkout to the named branch. |
| `$skills:create-branch --help` | Show usage. |

Both modes check branch names against local and advertised remote refs.
An active Implement session can keep working in its recorded delivery checkout
while you create a separate task. In-place switching protects that destination.
The default mode places the new checkout under a sibling directory named
`<primary-checkout-name>-tasks`. In-place mode fast-forwards the local
default before creating the feature. Read the reported branch, path and commit
after a failure, since a Git hook can fail after creating a branch or checkout.

Use the native Claude form `/skills:create-branch` in the plugin. Once work is
ready, follow the [branch-to-merge workflow](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change).

To find an existing task again, run `git worktree list` in any checkout of the
repository and open the path beside its branch. Git documents what each
checkout shares and what it keeps separately. [Git worktrees](https://git-scm.com/docs/git-worktree)
