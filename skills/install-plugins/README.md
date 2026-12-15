# Install Plugins

Install, inspect, update or remove native Codex and Claude plugins from local
or remote marketplaces. The native host owns registrations and installed files.

## Use the installed skill with another repository

In Codex chat:

```text
$skills:install-plugins
```

With no action flag, install from the caller's current Git repository on the
executing host. Explicit actions override this default. Outside a Git repository,
the installer reports an error; it never falls back to the helper's checkout.
`--force` still requires explicit `--local --agent codex` in an external terminal.

To select another repository:

```text
$skills:install-plugins --local /path/to/repository --agent codex
```

In Claude chat:

```text
/skills:install-plugins --local /path/to/repository --agent claude
```

Omit the repository path to select the caller's current Git root. The helper
comes from the installed skill; the target repository does not need its own
`install_plugins.py`. These are chat invocations, not shell commands.

The target must declare a marketplace and plugin metadata. For an unpackaged
repository, prepare its existing skills first:

```text
$skills:align-skill /path/to/repository
$skills:install-plugins --local /path/to/repository --agent codex
```

Repository-wide alignment prepares metadata automatically for standard layouts.
It proposes moves before restructuring a nonstandard skill tree. Installation
does not silently edit the target repository or create its packaging.

## Upgrade a busy application while keeping Codex running

When an approved application's preflight reports `APPLICATION_BUSY` because its
bundled MCP server is running, request a targeted pause in Codex chat.

```text
$skills:install-plugins --local /path/to/repository --agent codex --pause-mcp
$skills:install-plugins --update sample@local --agent codex --pause-mcp
```

The setting applies across sessions. Finish calls to the selected server first.
Codex queues an MCP configuration refresh for loaded conversations. Other
connections may refresh too. The installer keeps Codex and its sessions running
and never sends process signals. It still requires the application's own
preflight to confirm that the server released its resources.

An active turn may retain its connection. If the result is
`waiting_for_idle`, the selected server stays disabled across turns.
Let active turns finish, then repeat the same command in the next turn.
The installer repeats the safety checks and restores the setting if the
application is still busy. There is no automatic background retry.

A normal installation keeps its existing behavior. This option applies only
to local Codex applications with [approved state handling](#local-application-state).
It cannot be combined with `--force`. A worker, separate consumer or competing
edit can still block progress. Check the independent `mcp_pause` outcome and
follow [recovery guidance](references/native-lifecycle.md#pausing-a-busy-application-server)
before retrying an incomplete upgrade.

## Trust and enable the installed hooks

For an operation that includes explicit hook consent:

```text
$skills:install-plugins --local --trust-and-enable-hooks
$skills:install-plugins --update skills@nebius-ps-services --trust-and-enable-hooks
```

The flag is also valid with default local and remote installation. It authorizes
only the selected plugins' verified installed hooks, without another confirmation,
and applies when the package is unchanged. It is invalid with check/remove.
Omitting it preserves native review behavior; `--force` alone never grants trust.

Codex checks the bundle before running a hook. Changing one skill can affect
every hook in that plugin, even at the same version. For an authorized change,
include the flag on the install itself. The installer refreshes native plugin
discovery before approval, verifies saved approval and requests a daemon reload
even when the package is unchanged. It also checks the calling thread's loaded
declarations when available. Other servers and events already in progress can
still use older approvals.

If Codex reports `plugin contents changed; hook approval required`, check
`$skills:install-plugins --check skills@nebius-ps-services` for this catalog.
Inspect `hook_trust` and `hook_enablement` even when package inspection succeeds.
Review changed content in `/hooks` or use the authorized command above.
Confirm the next hook event in the affected session. See the
[recovery steps](references/hook-activation.md#results-and-recovery).

If no daemon is available to an external invocation, approval is saved through
a separate server and the report requires a new session. Global disabling and
managed policy remain unchanged. Claude can enable the selected plugin but lacks
equivalent verified effective hook policy through this adapter, so a hook-bearing
Claude request reports incomplete and returns nonzero. See
[host behavior and recovery](references/hook-activation.md).

Successful installation is retained if the hook step fails. Reports distinguish
installation, trust, enablement, reload, and actual execution. A fresh session may
still be needed; trusted configuration alone does not prove a hook has run.

## Bootstrap this catalog

Before this skill is installed, use the native commands documented in the
[catalog installation guide](../README.md#plugin-installation). For migration from this
catalog's copied skills/hooks, use the helper in the **Nebius catalog checkout**:

```bash
installer_repo=/path/to/nebius-ps-services
target_repo=/path/to/repository
python3 -B "$installer_repo/skills/install-plugins/scripts/install_plugins.py" \
  --local "$target_repo" --agent codex
```

The installer checkout and target checkout are separate inputs. Do not construct
the helper path beneath an arbitrary target repository.

An explicitly requested force migration runs in an external terminal:

```bash
installer_repo=/path/to/nebius-ps-services
python3 -B "$installer_repo/skills/install-plugins/scripts/install_plugins.py" \
  --local "$installer_repo" --agent codex --force
```

`--force` stops identified Codex sessions and jobs. It does not bypass packaging,
ownership, recovery or unsafe-path checks. Never add it automatically to retry
a failed package inspection.

## Package verification

Local installation accepts contained discovery aliases under `.agents/skills/`
and `.claude/skills/` only when they target real packaged skills. Required
resources and other symlinks remain subject to strict path checks. Repeat runs
compare source integrity and native payload contents independently.

Skills CI runs the installer, payload, hook consent/RPC, and hook socket
regression suites. These use disposable fixtures and do not establish activation
in a running agent session.

With a local Codex CLI, run the optional native test from the skills directory.
It uses a disposable home and a fixture hook that stops before model sampling.
It checks both loaded and fresh threads, a changed declaration at the same
version, and recovery after an install without consent.

```bash
TEST_CODEX_PLUGIN_HOOKS=1 python3 -B install-plugins/scripts/test_native_hooks.py
```

See [public usage](SKILL.md#public-usage), [native lifecycle](references/native-lifecycle.md)
and [migration](references/migration.md). Reports distinguish installed files,
hook trust, MCP dependencies/authentication, reload and observed activation.

The helper writes structured JSON to stdout and a concise operator summary to
stderr, for example: "Package installed. Runtime activation remains unverified."
Host-managed builtins are identified without claiming package changes or activation.
Confirm application compatibility before reloading the host. Then verify the
affected skills, MCP servers and hooks. A successful check only inspects installed files;
it does not prove runtime readiness. Incomplete requested hook setup retains the
installed package and returns nonzero.

For an active Codex heartbeat, follow the
[PID-only consumer check](references/native-lifecycle.md#active-consumer-assessment).
Confirm what the process actually uses before deciding whether to proceed.

## Local application state

For participating Codex plugins, use the same `$skills:install-plugins --local`
command. The default action, unchanged reinstall and `--update` from a registered
local checkout use the same checks. This is separate from hook trust and
migration of copied skills. No MCP server, worker or sign-in is required.

First approve the plugin and MCP identity once per Codex home. Only do this
for application code you trust to run with your user privileges. Create an
owner-only file (mode 0600) outside any checkout at
`<codex-home>/plugins/install-plugins/applications/<plugin>@<marketplace>.json`.
Substitute the approved names in this example.

```json
{"schema":1,"plugin":"sample@local-market","server":"sample"}
```

Each selected checkout must also have an exact
`projects."<absolute-git-root>".trust_level = "trusted"` entry in the user
`config.toml`. Parent trust, checkout files, remote packages and hook consent
cannot grant this permission. The plugin must declare the matching server in
`plugin-state.json` and supply the [fixed state protocol](references/native-lifecycle.md#application-state-protocol).
Remove the approval file to revoke future runs. Review trusted checkout changes
before installing. Approving a family covers future versions of its code.

The installer reports skipped authorization, blocked preflight, current or
absent state, a verified upgrade, or incomplete work. On failure follow the
reported application guidance before retrying. A post-install failure retains
the delivered package and exits nonzero. Never downgrade data to undo an
installation. If state work was skipped, use the application's health check
before restarting. A reload affects all plugins, including any with unresolved
state. Verify activation separately after starting a fresh host.
