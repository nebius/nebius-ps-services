# Migration from owned copied installations

Use this path when the selected host has this catalog's copied skills or direct
hook registrations. The checkout's source helper is available before any plugin
skill is installed. Run from the Git root or any descendant, in an external
terminal after closing matching native sessions:

```bash
repo_root="$(git rev-parse --show-toplevel)"
python3 -B "$repo_root/skills/install-plugins/scripts/install_plugins.py" \
  --local "$repo_root" --agent codex
```

For Claude, use the same command with `--agent claude`. Keep any custom `HOME`
and `CODEX_HOME` or `CLAUDE_CONFIG_DIR` values from the original invocation.
Codex's copied skill directory follows `HOME` independently of `CODEX_HOME`.

To explicitly interrupt Codex work and perform shutdown plus installation in one
command, run this source helper from an external terminal:

```bash
repo_root="$(git rev-parse --show-toplevel)"
python3 -B "$repo_root/skills/install-plugins/scripts/install_plugins.py" \
  --local "$repo_root" --agent codex --force
```

`--force` is supported only with local packages and explicit `--agent codex` on
macOS/Linux. It can interrupt active sessions and jobs in other repositories.
It refuses to run inside a Codex process tree so it cannot kill its own host.
Source, ownership, installation conflicts and pending recovery are checked before
shutdown. An unfinished migration must be reconciled without force first.

The helper captures current-user Codex hosts and their proven same-user child
jobs, then runs `codex app-server daemon stop` with the selected home. It sends
TERM to remaining captured processes, waits up to five seconds, then sends KILL
to survivors and waits up to five more seconds. Each signal requires the same
PID, user, kernel start identity and executable. Child jobs remain selected if
daemon shutdown reparents them. Unrelated applications, other users' processes
and copied-path matches without proven Codex ancestry are never terminated.

A failed or unconfirmed native daemon stop prevents further signals. Changed
identities or remaining blockers stop installation. A client that restarts Codex
is reported by the final ordinary quiescence check; the helper never chases new
processes. Close that client and retry from the external terminal. Force never
bypasses migration ownership, hook trust, recovery or the quiescence check.
The JSON `shutdown` result records selected processes and sent signals separately
from installation; a later error can leave sessions stopped. No sessions or
daemon are restarted automatically. After successful installation, restart or
reconnect as needed and review new hooks.

Native daemon command/output behavior was checked against
[Codex 0.174.0 daemon source](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/app-server-daemon/src/lib.rs).
Shutdown behavior is covered by mocked process/native-command tests; no live
Codex session termination is claimed by those checks.

`QUIESCENCE_REQUIRED` is this helper's migration check, not a prerequisite for
clean native installation. The conservative check matches the selected host's
process names across homes and commands referencing copied paths. It does not
prove that every match currently consumes that runtime. `details.blockers`
contains at most 20 numeric PIDs with fixed `native_host` or `copied_runtime`
reasons; `blocker_count` and `blockers_truncated` describe omitted matches.
Process arguments are never included in these diagnostics.

Executable names come from the complete `ps comm` field, including spaces in
their paths. Argument text is inspected separately for copied-runtime references;
a parent directory named `Codex Framework` does not make an auxiliary process
a Codex host. The two observations retain their union across normal process
churn. Unusable process observations fail with `QUIESCENCE_UNKNOWN`. Linux's
truncated host-name candidates are resolved through `/proc/<pid>/exe`; see
[Linux process-name limits](https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html).

For a safely readable local checkout, `details.continuation.command` supplies
the shell-quoted command with absolute source and selected home paths. Run it
in an external terminal after exiting the matching sessions. Closing a chat tab
may leave the host process running. The command points to the checkout, never
the temporary helper snapshot or the copied helper being retired. If the source
helper is incomplete or unsafe, or the request is non-local, continuation is
marked unavailable with a reason; preserve the original action and source.

For remaining Codex matches, finish or cancel background jobs through their
owning sessions, exit terminal sessions with `/quit`, and quit the desktop/IDE
clients. A managed app-server daemon can remain after the windows close. After
all its work has finished, stop it from the external terminal:

```bash
codex app-server daemon stop
```

This stops daemon-backed work and can disconnect the session giving these
instructions. It does not exit independent terminal Codex processes. Rerun the
source helper and inspect any remaining reported PIDs; do not use blanket
process-name killing. After successful migration, users of the managed daemon
can run `codex app-server daemon start`, then reconnect and review new hooks.
These daemon commands were checked with Codex 0.174.0.

Waiting inside a blocking session cannot complete this handoff. Neither direct
`codex plugin add` nor `npx skills add` reconciles the existing copied hooks.
Without explicit `--force`, the installer never terminates sessions. It does not
detach a later migration, bypass the guard or move active workflow authority.
An initial local preflight refusal
happens before native registration/install; a later batch or recovery refusal
must be interpreted with its reported effects and retained backups.

Migration requires source ownership markers for copied skills and matching
hook provenance for direct registrations. A matching basename is insufficient.
Private backups retain the complete owned copies, including local modifications;
unknown or unmanaged ownership stops before removal. Customized hook payloads
or mixed registrations require reconciliation rather than silent adoption.

Codex `[hooks.state]` stores enablement and trust overrides separately from
inline event handlers. Migration preserves this state verbatim; it never
approves new hook hashes. Actual inline event registrations still require
reconciliation. See the [Codex 0.174.0 configuration schema](https://raw.githubusercontent.com/openai/codex/rust-v0.174.0/codex-rs/core/config.schema.json).

The operation freezes preimages, backs up only selected owned content, removes
exact old registrations, archives old payloads, and invokes native installation.
Unrelated settings, credentials, native plugin data and retained workflow state
remain in place. Rollback restores only unchanged operation-owned preimages after
checking that native activation cannot duplicate the old hooks.

Restoring moved files and directories uses an atomic no-replace rename. A
destination recreated by another writer remains untouched, and the backup stays
available for reconciliation. This uses macOS `renamex_np(RENAME_EXCL)` or Linux
`renameat2(RENAME_NOREPLACE)`; an unavailable operation or unsupported filesystem
leaves recovery required instead of falling back to an overwriting rename.

Backups and journals live under the selected agent home's
`plugins/install-plugins/backups/`. They are operational recovery files, not
repository artifacts. Keep them until migration and fresh-session behavior are
verified. A recovery-required result never authorizes broad cleanup or deletion
of locks, sessions, histories or workflow state.
