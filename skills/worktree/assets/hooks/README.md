# Shared Workflow Hook Bundle

> Shared ownership: these hooks are retained by Worktree after SDLC skill
> retirement because local Implement contexts also consume them. Preserve
> registrations and historical state; SDLC filenames are not removal criteria.

This directory is the source bundle for retained shared workflow hooks. Keep hook fixes here first, then deliberately sync the bundle into a
selected Codex or Claude home.

## Files

- `pre_tool_use_sdlc_policy.py`: PreToolUse guardrail for current local contexts and retained ownership.
  The installed primary commit owner handles Implement baseline binding,
  local delivery, scoped retirement, release and restart through the same
  direct-command and native-session checks as other private actions.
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

The inline Python commit-record check screens every resolvable path literal,
including string-search arguments, regardless of inferred receiver identity.
Only unresolved home-like search data may be exempted from home expansion.
For `count`, the receiver must be a string literal or a single top-level
string-literal binding without known reassignment or shadowing. Known namespace
and reflection references disable that named-receiver recognition.
For `startswith` and `endswith`, one positional literal string or a nonempty
tuple containing only literal strings identifies the search position, including
inside a function or loop. Receiver identity grants no path exemption: absolute,
relative and resolvable home paths remain screened, including every tuple member.
Other argument shapes, actual unresolved path targets and shell home operands
retain their existing checks. This permits Markdown fence parsing without
converting search data such as `~~~` into a home-directory lookup.
This narrow lexical recognition neither executes Python nor supplies a general
code sandbox; all other scope, mutation and secret guards remain active.

### Read-only inspection

The local shell classifier treats `git --version` as read-only inspection in
retained root and worker contexts, matching Git's documented
[version-reporting option](https://git-scm.com/docs/git). Other commands in the
same shell input retain their mutation, publication and destination checks;
a version query grants no additional authority. The exact
[`git branch --show-current`](https://git-scm.com/docs/git-branch)
query can also appear between reads. A wrapper, extra operand or quoted
separator does not qualify. Adjacent commands retain their own checks.

For source searches mentioning private Implement command names, the invocation
guard recognizes one fixed system grep form:
`/usr/bin/grep -n -m 200 -E 'literal-pattern' -- '/absolute/source-file'`.
The match limit may be 1 through 200. The source must be a canonical regular file
at most 1 MiB; the system executable must be root-owned and not writable by other
users. Single-quoted pattern and path are data. Extra options, shell composition,
wrappers and alternate grep executables retain the transaction guard.

For ripgrep, use `rg -n 'pattern' path` or repeat `-e 'pattern'` up to eight
times. An optional `--` can precede the file operands. Name up to eight
regular source files of at most 1 MiB each, either separately or with unquoted
filename lists such as `scripts/{first,second}.py`. A positional pattern
cannot start with a dash. The guard checks
the resolved system, Homebrew or bundled Codex reader. It rejects a configured
ripgrep settings file and extra flags, including
[`--pre`](https://github.com/BurntSushi/ripgrep/blob/16.0.0/GUIDE.md).

One line may contain up to 16 semicolon-separated parts and 8,192 characters.
Start with optional single-letter uppercase path assignments such as `S=/src`
and `I=$S/implement`. Quote bound prefixes when reading files. A search may
accompany print-only `sed -n` ranges, `ls -l`, `wc -l` and `head -N`.
The entire batch must match. Pipes, redirections, command substitutions
and transaction calls do not qualify. The original input still receives
applicable secret, dangerous-shell, task scope and retained-owner checks.

### Other shared protections

The native Implement heartbeat's closed helper interface also admits private
queue status and revision-checked queue requests. Requests must be bounded,
owner-private regular files directly inside the current native session directory.
The installed owner validates their typed contents and active generation. The
policy hook preserves primary/session/origin binding and rejects wrappers,
extra options and delegated callers. This guards the helper entry point; it
does not intercept native agent launches or establish a global worker count.
See the [queue contract](../../../implement/references/ready-queue.md).

Credential screening recognizes generated tuple assignments only in complete
native Add-file source, with matched simple targets and runtime expressions.
It rejects text and byte literals anywhere inside those expressions, including
call and lookup wrappers. Partial edits and pasted patch text receive no such
exemption. Dotted references are checked iteratively without executing source.
The same complete native Add context permits simple-name keyword references
and literal-free call values for `password`, `secret` and `token`, including
multiline enclosing calls and multiline argument lists. Only the exact ASCII
name or dotted callable span is exempted, with UTF-8 byte offsets mapped to
source columns. Text, byte and formatted-string literals anywhere inside a call
value prevent that exemption; adjacent matches and provider-specific patterns
are still screened. This does not resolve callable identity or authorize
execution. Update hunks, comments,
strings, pasted patches and non-patch tools cannot supply this source context.
The bounded line-level expression exemption likewise requires a literal-free
call or subscript, including any surrounding attribute access. Numeric runtime
generation and lookups through bound references remain supported. Matched
expressions containing quoted environment keys or selectors fail closed: the
detector cannot distinguish those identifiers from embedded credentials without
resolving caller intent. Bind the key or selector separately and reference its
name, for example `os.environ.get(credential_key)`. No callable name grants an
exemption. Formatted strings, including interpolation without constant text,
and template strings on Python versions that parse them prevent both exemptions.
The generic lexical matcher also screens short quoted values prefixed with
`b`, `r`, `br` or `rb` in either case, including bare and partial input. A prefix
must immediately precede the quote; unquoted identifiers retain their complete
spelling. The existing twelve-character contiguous-value threshold and provider
rules remain unchanged. This is not comprehensive literal evaluation or secret
detection: it does not decode escapes or reconstruct multiline values.

The local shell guard parses a bounded, fully quoted Python stdin heredoc before
shell tokenization. Literal strings, including single-line and multiline triple
quotes, retain their exact decoded value as one token; prose apostrophes are not
shell quotes. Greater-than comparisons, right shifts and return annotations in
the parsed Python body do not become shell redirection targets. Actual shell
redirections after the delimiter retain destination checks. Original source still
reaches dangerous-command, worker inline-write
and secret checks. Literal executable arguments and commands after the delimiter
remain subject to the existing publication and destination guards. Inline Git or
publication cannot acquire the authority of a direct command. Unquoted or expanded
headers, dynamic f/template strings, combined or nonempty byte literals, malformed Python,
ambiguous shell tails and inputs over 1 MiB fail closed. This is bounded lexical
screening, not a sandbox or general Python effect analysis. The separate retained
path projection preserves its existing behavior. Empty byte literals remain inert
data after validation. The lexer also returns the positions of decoded Python
literals. Shell target and command-separator classification consults that
provenance, so strings such as `'>'`, `'|'` and a newline remain data. All literal
values remain visible to executable/publication screening; actual shell syntax
after the delimiter retains its original effect guards.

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
Literal `git worktree list`, `git worktree list -v`, and porcelain output with
optional `-z` can appear among other reads. The guard still inspects adjacent
commands and output destinations.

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

### Native worktree creation

The exact Codex native `mcp__codex_tui__create_worktree` operation is local
isolation preparation, even though its arguments contain no destination path.
The retained local-context classifier admits it only for the current native
primary with a quiescent local context, exactly `allowAsync: true` and a full
existing local commit ID. The caller checkout must remain within the verified
project repository. Unknown fields, symbolic refs, non-commit objects, delegated
callers, foreign sessions and lookalike MCP names remain denied. This grants no
old workflow authority, ownership transfer or project-write scope; native host
creation/status and the ordinary Implement ownership procedure still apply.

### Literal inspection boundary

The private heartbeat invocation guard recognizes bounded absolute `/bin/cat`,
`/usr/bin/sed -n` line projections, `/usr/bin/grep` with closed read flags, and
`/usr/bin/shasum -a 256 --` for literal source hashes.
Quoted regex operators are data; shell composition, substitution, redirection,
wrappers and bare executable spellings remain outside this exception. File-size
and operand bounds apply. Inspection still traverses scope, secret, mutation,
Git and ownership guards. Ripgrep configuration can enable preprocessors, so a
name or executable magic alone never establishes an inert inspection.
Inline code carrying the helper name still needs the closed supported grammar;
the diagnostic points to separate data preparation and literal source hashing.
For process discovery, only the Codex primary can use the exact
[PID-only lookup](../../../install-plugins/references/native-lifecycle.md#active-consumer-assessment).
It binds the effective UID, fixed pattern and system executable. Process
arguments, extra options and composed commands are outside this exception.
The original command still passes through the remaining workflow checks.
Actual helper execution still requires its direct canonical command and tool
result capture. Never wrap execution or hide its name to evade this boundary.
