# Withdraw Release

## Using this skill

From the release project, run `$withdraw-release --release 1.2.0 --dry-run` with the
actual tag or unambiguous version. Review the identified release, assets and proposed
withdrawal before authorizing the live operation.

Check the repository, exact tag and public reason. To withdraw that release,
repeat the invocation with those selections and omit `--dry-run`. Review the
reported release state afterward. See the [options and recovery procedure](SKILL.md).
