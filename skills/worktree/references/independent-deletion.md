# Delete a finished task worktree

Run `$skills:worktree --delete` in the independent worktree created by
`$skills:create-branch`. Any project subdirectory works. A merge alone
does not start cleanup. Managed children use `$worktree remove <exact-name>`
from the primary checkout after local integration.

The helper reads the github.com origin using authenticated `gh api`. It
requires one PR for the task branch, a merge into the current default,
the local commit in the final PR head's history, and the merge result in
the live default's history. This supports squash merges and PR repairs
that advanced the remote head. An ambiguous or reused branch, an unavailable
provider, a locked checkout or active workflow ownership blocks deletion.

Cleanup inspects the entire linked checkout. It reports tracked changes,
unsafe index flags, submodules, untracked files and unrecognized ignored
files. Recognized ignored files include Python bytecode, tool caches with
their cache tags, virtual environment bootstrap files and verified wheel
members, setuptools metadata and matching build copies. An ignored file
such as a VPN profile or a local environment file blocks the whole action.
A build copy whose contents cannot be matched also appears in the list.
Save or move each listed working file before retrying. The helper also
reports private Git refs, checkout-specific configuration and unfamiliar
files in the Git registration directory. Preserve that state through its
owning Git workflow. File and ref names are sufficient for the report.

Finish edits and builds in the task checkout before cleanup. The workflow
lock coordinates participating skills. External programs can still write
to the checkout during removal.

Git removes the registered checkout without force. The helper then deletes
the local branch at its inspected commit. A private receipt in the common
Git directory binds a retry to the original path, registration and branch.
It also binds the branch's local configuration so a retry can finish removing
the original upstream settings and preserve any replacement configuration.
The agent can finish an interrupted operation from the primary checkout
using the original operation token. If the branch moved or was checked
out elsewhere, cleanup stops and reports the remaining local resources.
Remote branches and the primary checkout stay available. Both first-time
success and replay print a Codex `/cd` command for the primary root. The
result lists the current default-branch checkout and checks whether its HEAD
contains the PR merge. A missing local commit leaves that check unverified.

[Git worktree removal](https://git-scm.com/docs/git-worktree) ·
[Git reference updates](https://git-scm.com/docs/git-update-ref) ·
[GitHub pull request fields](https://docs.github.com/en/graphql/reference/objects#pullrequest) ·
[GitHub commit comparisons](https://docs.github.com/en/rest/commits/commits#compare-two-commits)
