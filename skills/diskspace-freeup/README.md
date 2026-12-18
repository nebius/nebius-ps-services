# Disk Space Cleanup

## Using this skill

On the host you want to inspect, run `$diskspace-freeup --report-only`. Use the ranked
paths, sizes and ownership evidence to choose any cleanup separately.

A linked worktree can contain uncommitted work even after its PR merges.
Use the report's path and ownership information to identify the checkout
before requesting cleanup. See the [supported operations](SKILL.md#public-usage).
