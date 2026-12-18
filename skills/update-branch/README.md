# Update Branch

## Using this skill

1. Open the task worktree on its feature branch. Review and commit pending
   changes with `$skills:commit` before updating.
2. Enter `$skills:update-branch`. It checks checkout ownership, discovers the
   remote default branch, and merges the verified commit into the task branch.
3. Read the update result. Resolve any reported conflict, rerun the affected
   checks, then use `$skills:create-pr` from this worktree.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

`update-branch` merges the latest `origin` default branch into your current local
feature branch, preserving its commits and keeping you on the same branch.
It fast-forwards when possible and otherwise creates a merge commit.

```text
$update-branch
$update-branch --help
```

Use `/update-branch` in Claude Code or `/skills:update-branch` in the Claude
plugin. Invocation is explicit-only; help performs no repository operations.
There are no positional arguments or additional public flags.

Run from the clean feature checkout you want to update. The primary checkout
and independent task worktrees are supported. The skill verifies the selected
branch and its unique Git registration and checks native workflow ownership.
It reports the conflicting branch or checkout when that ownership is ambiguous.

If local changes block the update, review, stage, and commit your work, then rerun
`$update-branch` once the working directory is clean. Resolve dirty submodule work
inside the submodule first. The skill does not stage or commit that work for you.

Clear conflicts are resolved and checked before completing the merge. Ambiguous
choices are returned to you with the merge left pending. Hooks, signing and
ignored local files stay protected. Final branch, ancestry and cleanliness checks
separate a completed update from a pending or failed operation.

The runtime is instruction-only: [SKILL.md](SKILL.md) owns the workflow,
[agents/openai.yaml](agents/openai.yaml) owns Codex metadata, and `evals/` holds
development checks. The installed Worktree owner checks checkout eligibility.
Git fetches the advertised default while preserving the caller’s `FETCH_HEAD`.
If the fetched commit differs from the advertised one, rerun the skill.
Conflict-resolution edits receive focused project tests.
The workflow assumes one Git writer and stops if it observes competing changes.

## Validation

From the skills catalog, run the structure validator for repository Codex and
Claude profiles with `--require-evals update-branch`, plus portable core and
plugin-catalog checks. Disposable Git fixtures exercise the command semantics;
trigger and quality definitions are separate from actual native behavior evidence.
Compare worktree eligibility output with captured pre-change working bytes
in a disposable baseline when an authenticated clean runner is available.
Never copy account credentials into evaluation homes or test on a real branch.

## Official references

- [Git fetch](https://git-scm.com/docs/git-fetch): explicit refspec and refmap behavior.
- [Git merge](https://git-scm.com/docs/git-merge): fast-forward, conflicts and safeguards.
- [Git ls-remote](https://git-scm.com/docs/git-ls-remote): live symbolic default discovery.
- [Git status](https://git-scm.com/docs/git-status): explicit untracked/submodule checks.
- [Git worktree](https://git-scm.com/docs/git-worktree): primary-first NUL records and branch associations.
