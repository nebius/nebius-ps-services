# Shared Workflow Hook Bundle

> Shared ownership: these hooks are retained by Worktree after SDLC skill
> retirement because local Implement contexts also consume them. Preserve
> registrations and historical state; SDLC filenames are not removal criteria.

This directory is the source bundle for retained shared workflow hooks. Keep hook fixes here first, then deliberately sync the bundle into a
selected Codex or Claude home.

## Files

- `pre_tool_use_sdlc_policy.py`: PreToolUse guardrail for current local contexts and retained ownership.
- `session_start_local_workflow.py`: bounded report-only session/tool reminders;
  no owner calls, process launch, database access or desktop notifications.
- `stop_sdlc_continue.py`: Stop hook local-context validation; never resumes archived runs.
- `lib/__init__.py`: package marker for static import resolution.
- `lib/sdlc_policy.py`: shared policy helpers.
- `lib/sdlc_state.py`: shared state and Git helpers.
- `lib/local_workflow_context.py`: bounded, read-only current local-run lookup.
- `tests/test_retired_workflow_hooks.py`: regression tests for retired workflow isolation.
- `tests/test_local_workflow_hooks.py`: current local-run scope and routing tests.

## Lead delivery and session reporting

Current delivery uses the [lead contract](../../../implement/references/lead-workflow.md).
SessionStart, UserPromptSubmit and PreToolUse call the same report-only handler.
It reads the nearest safe registered projection, validates bounded fields and
renders fixed categories/actions. Arbitrary identifiers become opaque references;
raw worker prose, paths and commands never reach the message. Projection age and
partial coverage are explicit. A stale paused-run report is not current lead
activity; the active lead reports its own work directly.

After validating the nearest project binding, the hook ignores archived SDLC
profiles before reading their watcher or writing reminder history. It does not
fall through to an ancestor registration or modify historical records. Current
Implement projections retain their freshness checks and advisory warnings.

Hook-private state deduplicates reports for sixty seconds per native session.
Unsafe support, registry or history state suppresses output; safe known-project
projection failures are deduplicated through the same path. Hooks remain
nonblocking, never dispatch, call owners, reconnect, reset budgets or write a DB.
There is no desktop fallback, periodic model prompt, terminal injection or
guarantee of delivery while the session produces no hook event.

The policy hook preserves secret, dangerous-command, publication and retained
history protections. Current engineering phase skills are instruction procedures,
not grants to execute old owners. Fresh lead work uses ordinary native authority;
retained active workers remain constrained by their original task grants.
Stopped primary contexts require proven quiescence before lead Git/phase routing.
SQLite is loaded only for an actual retained database read, never as a new-entry
import prerequisite. An unreadable matched retained context still fails closed.

For source searches mentioning private Implement command names, the invocation
guard recognizes one fixed system grep form:
`/usr/bin/grep -n -m 200 -E 'literal-pattern' -- '/absolute/source-file'`.
The match limit may be 1 through 200. The source must be a canonical regular file
at most 1 MiB; the system executable must be root-owned and not writable by other
users. Single-quoted pattern and path are data. Extra options, shell composition,
wrappers and alternate executables retain the transaction guard. This recognition
grants no task scope and skips no secret, dangerous-shell or retained-owner checks.

Credential screening recognizes generated tuple assignments only in complete
native Add-file source, with matched simple targets and runtime expressions.
It rejects text and byte literals anywhere inside those expressions, including
call and lookup wrappers. Partial edits and pasted patch text receive no such
exemption. Dotted references are checked iteratively without executing source.

The local shell guard parses a bounded, fully quoted Python stdin heredoc before
shell tokenization. Literal strings, including single-line and multiline triple
quotes, retain their exact decoded value as one token; prose apostrophes are not
shell quotes. Original source still reaches dangerous-command, worker inline-write
and secret checks. Literal executable arguments and commands after the delimiter
remain subject to the existing publication and destination guards. Inline Git or
publication cannot acquire the authority of a direct command. Unquoted or expanded
headers, dynamic f/template strings, combined or byte literals, malformed Python,
ambiguous shell tails and inputs over 1 MiB fail closed. This is bounded lexical
screening, not a sandbox or general Python effect analysis. The separate retained
path projection preserves its existing behavior.

For literal file authoring, the local effect classifier also recognizes leading
`cat > literal-path <<'DELIMITER'` blocks, including consecutive blocks and fully
double-quoted delimiters. Their input is data, so Git and Python writer examples
inside it do not become executed actions. Each actual destination and the shell
tail retain their existing guards; the original complete text still reaches
dangerous-command and secret screening. The complete command is bounded to
1 MiB. Only the closed header with a simple unquoted literal path and exact LF
delimiter lines is supported. Expanding, piped, compound, redirected, unclosed or
otherwise ambiguous headers fail closed. This does not change the separate
restrictions on executed Python or authorize running an authored file.

The distinction follows [quoted heredoc semantics](https://www.gnu.org/software/bash/manual/html_node/Redirections.html)
and Python's [limited shell lexer](https://docs.python.org/3/library/shlex.html).

Install through the existing scoped installer; verify payload/registration parity
separately from actual native activation. Child reporting events are suppressed.
Optional `nosleep4mac` stays explicitly invoked and outside delivery ownership.
See [Codex hooks](https://learn.chatgpt.com/docs/hooks) and
[Claude hooks](https://code.claude.com/docs/en/hooks).

## Retained finite local batch protection

Policy and Stop hooks recognize an existing selected-home local workflow
before historical ownership discovery; the report hook never opens its database. The lookup uses read-only SQLite current run,
task, pending operation and amendment rows, with bounded queries; it never scans
historical events or calls a legacy phase owner. Environment flags cannot grant local-run
authority.

Candidate stages require current SQLite schema 2 and no unfinished amendment
for their run. Unknown schema versions deny all local identity. A registered
schema-1 project root retains identity only for the explicitly authorized stopped
upgrade/reconciliation entry; it grants no worker, reviewer, resolver or procedure
authority. Root identity also remains available while an amendment needs
reconciliation, so its canonical owner can finish recovery. The hook never
upgrades or reconciles state itself.

Each native candidate requires exactly one pending `native_stage` operation
for its exact launch directory and current owner generation. The runner records
the role, paths, procedures, reservation, artifact directory and parent operation
before launching; only actual quiescence closes that stage. Task cwd must be
inside its exact run-owned `workspace/tasks/<task-id>-<attempt>` directory.
The current reservation nonce, attempt, task status and owner generation must
agree with the current run; a checkout path alone grants no authority.
State directories and database files must be private, owned and free of
symlinks; task directories must be owned and not writable by other users.
Optional SQLite WAL/SHM files receive one recheck if their inode is being
unlinked; any replacement still requires private, owned regular-file identity.
The database file itself always requires one live link.
Active workers may drain a paused run. Cancelled, stale or malformed worker
contexts deny permission instead of falling through to legacy discovery.

An integration resolver or reviewer additionally requires the exact pending
integration operation, its current task reservation, and an unchanged private
`integration-intent.json` identity. The runner checks that intent's task result
against the operation before recording its identity; hooks do not re-read its
full manifest. Delivery stages require the current pending delivery resolution
or checks operation, all tasks admitted, and its exact
`workspace/deliveries/<id>/candidate` path. Delivery resolver writes are limited
to the declared task paths that are also exact conflict paths. Review stages
grant no writes or procedures. They permit Read/Glob/Grep and a small literal
shell inspection grammar: `pwd`, `cat`, `head`/`tail` with at most 200 lines,
`sed -n 'N[,N]p' file` over at most 200 lines, `rg --files directory`, and
`rg -n -m 100 pattern file` searches. Shell reads use at most 16 explicit paths.
`cat`, unbounded native Read and large-file `rg`/Grep retain the 1 MiB input
limit. Explicit native Read needs both a positive `offset` and a `limit` of at
most 200 lines. It and the existing `sed`/`head`/`tail` forms may inspect larger
candidate files only when their measured projection fits within 1 MiB, including
reserved line/header overhead. Projection observation uses held no-follow
descriptors and checks file identity before and after reading. It charges each
whole input file against a 16 MiB aggregate scan bound, even for a small prefix:
`sed` and native Read may scan beyond the displayed lines. Oversized lines,
changed inputs and exhausted scan
bounds deny the read. This permits bounded schema excerpts without enabling
whole-file output, interpreters, checks or new path authority. File and directory discovery is
confined to the candidate. Unknown options, Git, wrappers, Skills,
MCP tools, substitutions, redirection and shell composition are denied.
Reviewers may also inspect the selected host's global `AGENTS.md` or
`CLAUDE.md`, and installed `SKILL.md` or immediate `references/*.md` files
for global-context-management, code-review, align, apply-security and linter.
Catalog resolution uses the shared native-host helper: Codex's
the authenticated native plugin installation for the selected host. These exact files
must be owned, regular, single-link, not writable by other users, and free of
symlink aliases. Other private files, catalog scripts, broad external
directories and external globs remain excluded. This adds instruction reads,
not skill invocation, command execution or outside-write authority.
Reviewers never inherit the preceding worker or resolver's write authority.

Local worker writes remain limited to their declared exact paths or subtrees.
Private run state, other checkouts and Git metadata are excluded. Internal SDLC
procedure skills require an exact entry in the task's `procedures` array; that
entry does not grant workflow launch, publication or runner-state authority.
Secret screening, dangerous-command screening and publication guards remain.
Literal shell targets and supported inline writers are screened; compound
directory changes cannot reinterpret relative write targets. These hooks
are not a sandbox and cannot prove the behavior of arbitrary executed programs.
Native permissions and the runner's independent scope verification remain
necessary.
Direct local Git inspection accepts the existing global options in either
order, including `git --no-optional-locks -C <candidate> show <object>`.
Programmatic or inline Git argument lists remain unclassified and denied;
their diagnostic requests a direct literal command without claiming that a
mutation occurred. Root-owned private evidence outside runner state remains
permitted; this does not grant workers private-state writes.

Root context requires the exact registered project folder and current local
run. A stopped registration preserves root identity. Lead routing requires
paused/completed state with no unfinished operations, or the exact completed
migration proof; it never creates worker grants. Before a new local registration exists, an exact root
with a completed migration also routes locally: a bounded lookup reads only
immediate project indexes, their active pointer, the current migrated run and
its private completion receipt. The receipt must bind the same old run,
prepared digest and exact run postimage, with no acceptance, budget reset or
claim release. This is root routing only, not old HQ or task authority. Old
state and migration evidence remain protected from explicit writes. Incomplete
or changed matched fences fail closed; no historical proof engine is called.
A new local registration takes precedence. Each native host uses its selected
home, without discovering another host's state.

Stop returns normally for authenticated local contexts. New delivery continuation
belongs to the active lead, not a hook or background supervisor. Unrelated
retained contexts still use existing guards; the shared Stop arbiter is unchanged.

## Retired SDLC boundary

All `sdlc-*` skill invocations are rejected before context discovery. Current
skills retain their existing role and permission boundaries; worker publication
and workflow startup remain blocked.
Historical write, Git, secret and ownership guards remain enforced. Their names
are not authorization to restart archived phases or mutate old evidence.

Stop validates local context, then permits session termination. It does not read
historical active-run pointers, write continuation records or prompt archived
coordinators. The shared arbiter still enforces its other delegates and budgets.

## Validate

From the `skills/` directory:

```bash
python3 -B -m unittest discover -s worktree/assets/hooks/tests -p 'test_*.py'
```

## Install

Use the canonical installer from the `skills/` directory:

```bash
python3 -B install-plugins/scripts/install_plugins.py --local --agent codex
python3 -B install-plugins/scripts/install_plugins.py --local --agent claude
```

Existing unrelated registrations and operator settings remain preserved. Source
validation and installed parity do not prove fresh native-session activation.
