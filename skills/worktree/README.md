# Worktree

## Using this skill

1. For an independent task that will have its own PR, start in its project
   folder with `$skills:create-branch` and open the printed worktree.
2. For a managed child whose work you intend to integrate locally, start
   `$skills:worktree add` in the receiving checkout. Work in its returned path.
3. When that child is ready, use `$skills:worktree integrate` with its name.
   Continue publication from the receiving task branch.
4. After an independent task PR merges, run `$skills:worktree --delete`
   inside its worktree. This removes the local checkout and branch. Continue
   in Codex with the printed `/cd <absolute-primary-root>` command. The result
   also identifies where the default branch is checked out.

[Full workflow from branch to merge](https://github.com/nebius/nebius-ps-services/blob/main/skills/README.md#develop-a-change)

Worktree manages explicitly requested full-repository linked Git worktrees.
Creation, integration and removal retain their exact branch, ownership,
permission, sensitive-content and cleanup checks.

```text
$worktree [add] [<task>] [--project <directory>] [--reuse <exact-name>]
$worktree integrate <exact-name> [--restart]
$worktree remove <exact-name>
$worktree --delete
$worktree --help
```

See [post-merge checks and recovery](references/independent-deletion.md).

Read [SKILL.md](SKILL.md) for the manual preflight and lifecycle. Creation
requires a clean primary checkout and captures the current local feature-branch
SHA. Reusing a child does not refresh it implicitly. Manual integration uses an
isolated candidate and serial destination publication; cleanup is separate and
proof-gated. Never force-clean, reset, stash or switch unrelated user work.
Child branches are not publication destinations; use the owning Git/PR workflow
with its authorization for remote actions.

## Delivery skills

[Implement](../implement/SKILL.md) follows the
[lead workflow](../implement/references/lead-workflow.md). The lead delivers
bounded increments directly or through optional authorized native workers,
checks and reviews actual changes, aligns and integrates, then continues.
Implement requires no new runtime, SQLite database, registered engine or
background scheduler. Its invocation does not implicitly authorize the manual
Worktree API above. Direct implementation preserves unrelated dirty work and
staging; it does not require a clean checkout merely to perform a scoped edit.

## Retained workflow evidence

The [old local workflow](references/local-workflow.md),
[workflow contract](references/workflow-contract.md),
[automatic-project records](references/automatic-projects.md) and
[session recovery records](references/session-renewal.md) describe historical
producers and retained evidence. They are migration references, not fallback
execution instructions for new delivery.

Preserve candidates, delivered ancestry, original checks, failures, outstanding
obligations and remaining budgets. An authorized transition first reconciles
uncertain effects and verifies prior writers are quiescent. Do not rewrite old
databases, restart schedulers or count migration as acceptance. Existing
resources retain their recorded lifecycle owner; new delivery does not authorize
removal of an unrelated worktree.

After an authenticated completed migration, explicitly retire its old
specification-publication lease once:

```bash
python3 -B scripts/retire_spec_publication.py \
  --project /path/to/project \
  --expected-binding-sha256 <original-binding-digest> \
  --expected-migration-receipt-sha256 <complete-receipt-digest>
```

The owner verifies migration and any registered replacement's quiescence,
preserves the original binding/history, and writes an immutable adjacent
retirement receipt. Exact replay is idempotent. Subsequent ordinary paired
publication reads the local disposition without importing this engine or
SQLite, while preserving document/Git comparisons and historical worker
exclusions. Old registration/publication paths cannot reactivate that retired
binding. See the
[migration reference](references/local-workflow-migration.md) for this boundary;
a fresh CLI identity alone is not proof of a native root role.

Session reporting is report-only on actual host events. It does not reconnect
work, schedule timers, promise idle wakeups or show operating-system popups.
Source checks, installed parity and native execution remain separate evidence.

## Shared hooks after SDLC retirement

`assets/hooks` owns the retained local-workflow policy, session reporting,
Stop delegate and libraries previously carried by the deprecated SDLC entry.
They also support retained Implement contexts, so SDLC skill removal preserves
their installed files and registrations. Historical hook filenames remain
stable; they do not make the archived SDLC skills available. No old workflow
records are deleted or resumed by uninstalling skills.

The Worktree PreToolUse guard checks commit records even in ordinary sessions.
For a closed, quoted `cat` heredoc with a literal overwrite or append target,
it checks the destination and following commands separately from the note.
This includes simple variable assignments, `set -o pipefail`, `umask` and a
literal `if ! grep -q` condition before the write. An estimate like
`~107 minutes` in the body is text. Unresolved home paths used as destinations
still block the command. This distinction grants no additional worker access.

Checkpoint prose mentioning an Implement helper is data, not a transaction
invocation. The hook recognizes a bounded, closed quoted `/bin/cat` heredoc or an
isolated Python heredoc (`/absolute/hook-python -I -B - <<'NOTE'`, with `-B` optional)
containing only a `pathlib` import, literal string assignments
and one explicit `Path(...).write_text(...)`. The destination must be the
existing private `current.md` derived by the task-state owner for the native
payload's workspace and session; classification never creates or updates state.
Original text still receives safety checks, and retained write-scope restrictions
still apply. Other Python forms, indirect execution and executable shell tails
retain their existing restrictions. The Python path must exactly match the
resolved executable running the verified hook; `/bin/cat` must be the root-owned
OS executable. This relies on the integrity of that existing runtime installation,
not an executable basename or ambient PATH/alias lookup. Bare names, wrappers and
unisolated Python are not exempted. Direct Implement calls still require their
canonical owner and native-primary/session checks. Scoped file tools remain the
normal alternative for checkpoint edits. Read-modify-write updates, including
marker extraction and string concatenation, are outside this literal writer
classifier; use scoped patch tools for those updates.
Unsupported complex transaction or heartbeat commands from a primary lead report
the direct-command syntax restriction. Worker identity denials retain their
separate native-primary reason; neither diagnostic changes the accepted
checkpoint grammar.

For heartbeat or commit helper calls issued from a nested project, resolve the
original worktree root with a separate `git rev-parse --show-toplevel` call.
Use that absolute path as `--origin-root` and as the tool's working directory.
Keep the nested path as the selected project scope. Run exact worktree-list
queries directly or alongside other reads. Use explicit file operands and
single-quoted patterns for bounded Implement source searches.

The Codex primary can check for heartbeat consumers with the installer's
[fixed PID lookup](../install-plugins/references/native-lifecycle.md#active-consumer-assessment).
An inline process search stays blocked and points to that direct query.

Local shell screening accepts AST/token-validated empty byte literals as inert
data inside its supported closed, quoted Python heredocs, including comparisons
such as `read_bytes() == b''`. The original command still receives secret,
native-owner and mutation checks. Nonempty byte literals, adjacent combined
literals and dynamic strings remain unsupported.

Validated Python string tokens retain their literal origin during shell-effect
classification. A Markdown test such as `line.startswith('>')` does not create a
shell write target, and literal separators do not split shell commands. Real
redirections after the heredoc retain destination checks; executable arguments,
inline writers, secrets and native authority checks remain guarded.

The shared guard accepts a literal `git branch --show-current` between reads
and recognizes [bounded source searches](assets/hooks/README.md#read-only-inspection)
that mention Implement commands. Keep transactions separate and use an
explicit destination when writing a checkpoint.

Inline Git screening is conservative: a quoted Python data-field literal such
as `record['git']` or a membership filter can remain ambiguous and be refused.
The diagnostic describes an ambiguous reference, not proof that Git was invoked.
Comparison syntax alone cannot establish inert data: Python can dispatch
`__getitem__`, `__eq__` or `__contains__` methods. Use direct literal `jq`
inspection or the reviewed helper's literal CLI for these projections. Do not
hide a reference, wrap the rejected operation or infer execution authority from
a string's apparent data role.

For executable discovery, run `/usr/bin/which git` directly, then a separate
literal `git --exec-path` query and capture each tool result. The latter prints
the configured helper directory and exits, as documented by
[Git](https://git-scm.com/docs/git). Path assignments, appended subcommands and
composed mutation commands do not qualify as this read-only query. An inline
Python `shutil.which('git')` lookup remains ambiguous to the conservative guard;
its diagnostic names that limitation rather than asserting a Git mutation.

Hook classifier tests use disposable interpreter identity fixtures so CI toolcache
ownership and permissions cannot determine positive cases. Dedicated negative
cases retain rejection of writable or non-executable interpreters and shadowed
commands; production hook policy is unchanged.

### Credential parser source literals

Native Python Add-file patches can contain delimiter-only PEM literals and
chained cleanup targets ending in literal None. Exact AST spans prevent a harmless
parser token or assignment target from being treated as credential material.
Key-bearing or ambiguous strings, partial patches and other tool origins retain
secret screening; adjacent matches are checked independently.
