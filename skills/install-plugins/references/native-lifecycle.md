# Native plugin lifecycle

Prerequisites: Python 3.11+, Git, and the selected Codex or Claude CLI with
JSON plugin-management commands. The helper supports user-level installations.
It never installs or upgrades the host application automatically.

For an already installed catalog skill, use `$skills:install-plugins --local
/path/to/repository` in Codex chat or `/skills:install-plugins --local
/path/to/repository` in Claude chat. The helper is resolved from the installed
skill, independently of the target Git checkout. Missing marketplace metadata
routes to repository-wide `align-skill`; installation itself never writes it.
See [invocation versus bootstrap](../README.md).

For a clean first installation from this checkout, run the commands for one
host from the Git root or any descendant. The plugin includes `install-plugins`,
so no preinstalled skill or additional bootstrap script is needed.

```bash
repo_root="$(git rev-parse --show-toplevel)"
codex plugin marketplace add "$repo_root"
codex plugin add skills@nebius-ps-services
```

```bash
repo_root="$(git rev-parse --show-toplevel)"
claude plugin marketplace add "$repo_root"
claude plugin install skills@nebius-ps-services --scope user
```

For a published remote revision containing the marketplace, replace
`"$repo_root"` with `https://github.com/nebius/nebius-ps-services`. Local mode uses
working-tree files; remote mode cannot install unpublished changes. The Git-root
marketplace selects `./skills`. Do not register competing local and remote
sources under one name; inspect the host's `plugin marketplace list` first
when an existing registration is uncertain.
Existing copied installations use the source helper and migration preflight
before native activation; see [migration](migration.md).

The installed skill and source helper default to `--local` when no action is
selected. This selects the caller's Git root, including from a nested directory.
Explicit remote, update, check and remove actions override the default; remote
selection modifiers still require `--remote`. Outside Git, report an error.
It does not select the installed helper's repository
or project-level installation scope. In a terminal, specify `--agent` explicitly.
For explicit shutdown plus local installation, the source helper accepts
`--local <repository-root> --agent codex --force` from an external terminal.
This interrupts identified Codex sessions and jobs across repositories; it never
bypasses ownership or quiescence. See the [force migration instructions](migration.md).

`npx skills add ./skills --skill '*' --agent codex` installs standalone skills
into the current project; `--global` selects the user skill directory. This
skills-only path does not register the native plugin or its bundled hooks/MCPs,
and installing only `install-plugins` does not resolve copied-runtime migration.
Use the native commands for this complete bundle. Some workflow helpers require
its authenticated native runtime. See the [Skills CLI reference](https://github.com/vercel-labs/skills/blob/main/docs/commands.md).

Codex caches local plugins; local edits are not a live symlink. Claude can read
relative-source local marketplace packages from their checkout. Re-run local
installation after edits, then reload or start a fresh session as the host needs.
Existing versioned Claude cached packages can remain at the same version; the
helper refreshes that exact package through native uninstall with `--keep-data`
and reinstall, then verifies source parity. A failed refresh is reported and
may require reinstalling the selected plugin. Do not modify cache contents directly. The helper captures its own
modules before mutation so updating/removing itself cannot change running code.

Native hook manifests provide one registration route. The repository generator
classifies every source hook template and preserves each host's supported
events. The Codex Implement heartbeat uses a native launcher, retaining async
execution and native timeout/cancellation rather than a bounded subprocess.
Claude receives the remaining supported hooks; this is not heartbeat parity.

Without explicit hook consent, Codex leaves new or changed hooks for `/hooks`
or the desktop hook controls. With `--trust-and-enable-hooks`, the helper uses
native inventory and configuration writes for selected verified hooks. The active
daemon receives the reload, including unchanged-package opt-ins; a temporary
server can only prepare approval for a future session. See
[hook activation](hook-activation.md). MCP configurations can require native
sign-in or missing local dependencies. Report these separately; never synthesize
trust hashes, bypass trust, populate credentials in a manifest or accept
marketplace-supplied code on the user's behalf. The current bundle does not invent future MCP servers.

Local updates compare the prior receipt, source and installed contents to
distinguish unchanged packages. They still perform the requested native update,
approved application checks and any explicit hook step. Local marketplace
policy exclusions apply to updates too. Pending MCP recovery blocks removal
of the affected plugin. Force shutdown also requires a nonempty selection and
no outstanding pause in that Codex home.

Codex marketplace refresh can update other configured plugins. A requested
single-plugin update refuses when that scope cannot be maintained. Claude
removal uses `--keep-data`; removal preserves the marketplace and shared runtime
state. Checks inspect configuration and installed files, not model quality.

Completion writes machine-readable JSON to stdout and operator summaries to
stderr. Report observed MCP activation separately from package delivery.
Unchanged packages and inspection are described separately. Failures,
removal and incomplete hook setup never imply runtime success. Restart/reload and
affected-component verification remain separate next steps. Application code
owns all database and migration semantics. The installer coordinates the
approved [application state protocol](#application-state-protocol).

Selected lifecycle operations use marketplace-scoped native inventory. Codex
0.174.0 otherwise fetches the global catalog even for `plugin list --json`;
local installation must not depend on that unrelated service. An unqualified
`--check` still requests all native inventory and can require catalog access.
Local package and migration preflight runs before inventory, so active copied
runtime consumers produce an actionable refusal before native calls.

Component inspection follows the selected host's manifest precedence. Codex
accepts Claude-format manifests when its own manifest is absent. Portable
identity and the fixed `skills/` and `mcp.json` paths remain authoritative;
OpenAI settings come from the inline extension or, when absent, the Codex
overlay. An MCP-only portable package does not require a skills directory.

Codex discovers default hooks when the declaration is absent or null; an
explicit empty object or array suppresses that discovery. Claude adds its
default skills directory and merges default hooks and MCP configuration with
declared components. MCP object/file arrays are inspected in declaration order
on Claude, with later server names replacing earlier configurations. Component
reports describe declarations, not authentication or execution evidence.

Remote idempotency still checks for conflicting copied installations before
reporting an unchanged package. Invalid local-source declarations receive a
per-plugin failure without discarding independent remote batch results.

## Active-consumer assessment

Active work alone is not a reason to defer an authorized installation. Before
claiming a conflict, inspect the selected operation's effects: package/cache
replacement, copied-runtime migration, configuration writes and requested native
reload. Identify relevant consumers from actual launch commands, import paths,
checkpoints and frozen input manifests. Resolve source checkouts, installed caches,
immutable bundles and private environments separately; do not infer dependencies
from a shared repository name or from the word "installed" in a test label.

Compare those effects with what each consumer reads now or may reopen/import in
later steps. Check pinned originals and account for hook/configuration reloads
that could change criterion-relevant behavior. Already imported Python code, byte
parity or absence of one cache-path match alone is insufficient evidence that all
effects are independent. Inspect only the relevant consumer and mutation scope;
do not create a new global process inventory or require all work to stop.

If the selected Codex package includes the Implement heartbeat and you need
to check for running consumers, use two separate tool calls from the primary
session. First run `/usr/bin/id -u`. Substitute its numeric result for
`<uid>` before submitting this exact command, including the single quotes.

```text
/usr/bin/pgrep -u <uid> -f 'implement_dispatch_heartbeat[.]py'
```

Capture only the returned PIDs. Never use inline Python to search process
arguments for the helper name, append a pipeline or use shell substitution.
The hook cannot prove that inline code only searches for the name.
Exit 0 gives possible matches, including incidental mentions. Exit 1 means
no match at that instant. Missing or untrusted tools, denials and other
failures leave the observation unknown. Check the relevant owner and frozen
inputs independently. No PID result grants authority to stop a process or
skip the migration check. See the
[Apple](https://raw.githubusercontent.com/apple-oss-distributions/adv_cmds/main/pkill/pkill.1)
and [procps](https://gitlab.com/procps-ng/procps/-/raw/master/man/pgrep.1)
manuals for lookup semantics.

When actual effects are disjoint, run the supported installer while independent
work continues, then recheck the affected pins. For example, a qualification using
unchanged source helpers and a separate private environment need not wait for a
plugin-cache refresh when neither its later reads nor its declared behavior is
affected. This does not authorize changing its source, environment or criteria.
When an overlap exists, coordinate that consumer through its owner's safe boundary.
If coverage is unknown, inspect the missing dependency before deciding; report
unknown evidence explicitly rather than asserting a proven conflict or safety.

Any deferral identifies the exact consumer, affected path or behavior (or missing
evidence), installation versus activation stage, owner and next safe action.
Preserve the native operation lock, ownership checks and conservative copied-runtime
migration gate. A real `QUIESCENCE_REQUIRED` refusal follows the existing external
continuation procedure; this assessment never bypasses it or adds `--force`.
Keep installation/parity, trust/reload and observed activation separate.

Official references, checked 2026-12-07:

- [OpenAI packaging](https://developers.openai.com/plugins/build/plugins)
- [Codex native commands](https://learn.chatgpt.com/docs/developer-commands)
- [Codex 0.174.0 inventory implementation](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/cli/src/plugin_cmd.rs)
- [Codex 0.174.0 managed daemon lifecycle](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/app-server-daemon/src/lib.rs)
- [Codex manifest loading](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core-plugins/src/loader.rs)
- [Codex portable manifest adapter](https://github.com/openai/codex/blob/rust-v0.174.0/codex-rs/core-plugins/src/agent_plugin_manifest.rs)
- [Codex hooks and trust](https://learn.chatgpt.com/docs/hooks)
- [Claude marketplace management](https://code.claude.com/docs/en/plugin-marketplaces)
- [Claude plugin reference](https://code.claude.com/docs/en/plugins-reference)

Local package inspection accepts only direct contained discovery aliases at
`.agents/skills/<name>` and `.claude/skills/<name>` to a real declared skill of
the same name. The source snapshot includes alias targets and identities;
native payload parity excludes only those verified discovery links. Required
component paths, all other links, special files and strict migration snapshots
retain their unsafe-path checks. Codex installed copies must contain no links;
Claude can retain only the exact reviewed alias mapping, either in its local
source or in a copied cache. A disposable Claude 2.1.332 trial confirmed the
copied-cache behavior; newer documentation also describes in-place loading.
Source retargeting fails with `SOURCE_CHANGED`. Remote-source rules do not change.

Dependency inspection checks declared resource paths and literal references in
selected hook/MCP configurations, including shell-word quote concatenation. It
never executes commands or claims to infer dependencies computed by arbitrary
plugin code. Runtime verification remains a separate host-session check.

## Application handover

An application-owned Python caller can supply `run(args, native, handover=...)`
for one approved local Codex install. With `--pause-mcp`, both implicit
and explicit local selection and an eligible single registered local update
use that path automatically. A single hook-free root package opts in with
`plugin-handover.json` containing `{"schema":1,"server":"sample"}`. Require
the same server in the state declaration and private application approval,
exact project trust and a matching local marketplace. Remote, forced,
hook-approval and batch operations cannot join.

The installer verifies source and permissions again in an isolated child
before loading the fixed `scripts/plugin_state.py` entry. Its
`handover(inst, ops, expected)` function stages the application, joins the
captured native owner once with its bound handover and returns the result.
The owner retains the native report and accepts only enumerated application
outcomes. No declaration specifies a command. The child runs before the
outer installer takes the operation lock so the native transaction can own
that lock. Bind the source path, plugin ID, digest and approved server.
The caller owns idempotent `drain()`, `activate(installed, verify_delivery)`,
`commit()` and compensation after failure. The native owner verifies trust
and source around drain, rechecks application state, and verifies delivery
before and after activation. Only commit after these checks. Preserve the
pause recovery record if delivery or activation cannot be verified.
If the coordinator fails after the native operation returns, keep the
verified package, application state and pause results. Report
`handover=recovery_required`, defer reload guidance and exit nonzero.
An unresolved worker or failed companion installation also requires recovery.

A busy caller returns false without stopping work. The ordinary pause
rules still apply, including a new turn for `waiting_for_idle`. Keep the
caller independent of replaceable installed files throughout the operation.

## Application state protocol

A package can declare `{"schema":1,"server":"sample"}` in `plugin-state.json`.
No executable or flags are accepted. Approval, declaration and reply JSON
must have unique field names. The selected Codex home must have the
[matching private approval](../README.md#local-application-state) and exact
project trust for this local checkout. Only default/local installs and updates
from registered local sources qualify. Skip remote packages, other hosts,
checks and removal. Never create an approval or change project trust from
package data. Source collisions retain the usual native refusal.

Run the approved package's fixed `scripts/plugin_state.py` with isolated
Python and phase `preflight` before replacement. Verify source and installed
payloads and recheck authorization. Run `apply` from the installed package,
including on unchanged installs, with the validated preflight JSON as its
second argument. It must recheck both versions before writes. Each process
has 120 seconds and one JSON reply of at most 1024 bytes. Child errors and
raw output are private. A timeout requires application-side reconciliation.

- Success exits zero with only `status`, `previous` and `expected`. The two
  versions are positive integers below 2³¹. Absent state uses null for
  `previous`. Absent and equal versions return `absent` and `current`
  respectively without initialization. Older versions report `required`
  then `upgraded` only after supported backup, migration and verification.
- Failure exits nonzero. Recognized status values are `busy`, `pending`,
  `unsafe`, `newer` and `unverified`. Unknown replies fail closed.
  Preflight failure prevents replacement. Failure after delivery retains
  the package and returns nonzero. Resume only after checking application
  state and any recovery backup. A later unchanged install reruns the check.
  Defer host reload guidance until every participating application has a
  compatible state, including when another package succeeded.

## Local MCP verification

For local installs, select only contained package paths from the caller's or
explicit checkout's current working tree. Skip remote entries before consent,
shutdown and package delivery. Do not register a remote-only marketplace.
Invalid local paths still fail. Explicit remote selection is separate.

For an approved local Codex application, opt in with a package-root
`plugin-runtime.json` alongside the existing `plugin-state.json`. Example
for a declared server and a bundled skill with a public `--status` request:

```json
{"schema":1,"server":"sample","status_skill":"sample"}
```

Omit `status_skill` for the default `/mcp verbose` check. No commands are
accepted. The server must match the exact local application approval.
After installation, application reconciliation, requested hook work and
pause cleanup, run the verified installed `scripts/plugin_state.py runtime`
with the state protocol's isolation and bounds. It reads no application
state and returns only `build_identity` and `catalog_identity`, lowercase
SHA-256 hex digests of the loaded code and complete tool definitions.

Use the caller's existing daemon and exact thread, plugin and server.
Require a connected local server advertising `runtime_status` as read-only,
non-destructive and closed-world. Call only that tool with empty arguments.
Require both digests and `catalog_observed: true`. A version or count alone
cannot establish parity. Never start another server or a diagnostic thread.
See the [Codex MCP protocol](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/app-server-protocol/src/protocol/v2/mcp.rs).

For confirmed drift, recheck trust, payload and outstanding pauses.
Use [config/mcpServer/reload](https://learn.chatgpt.com/docs/app-server#api-overview)
once per batch unless pause restoration already requested it. Refresh can
reach all loaded threads. Allow five seconds for the batch recheck, including
waits, inventory and tool calls. After a missing or unexpected reply,
discard the connection and verify the caller again within that budget.
Recheck every participant without repeating the write. Keep the refresh
`unconfirmed` even if a fresh observation establishes `current`.
Withhold refresh and restart advice for unresolved application state,
conflicting database evidence or recovery. Compare any reported current
and expected workflow versions with the verified application state.

The `mcp_activation` object is keyed by server. Report status, refresh,
action, optional verification command and available installed, before and
observed digests. Keep worker records, credentials and raw responses private.
Follow the [operator guidance](../README.md#verify-the-running-mcp-after-a-local-install).
Keep lifecycle exit codes and whole-plugin, hook and auth evidence separate.
An approved registered local update routed through application handover
uses the same local delivery and verification path. Other explicit updates,
checks, removal, remote installs, forced shutdown and Claude skip it.

## Pausing a busy application server

Use `--pause-mcp` only for local Codex installs and registered local updates.
An ordinary install never pauses servers. The flag covers targeted idle
server shutdown and the approved application's migration and restoration.
It grants no hook trust, new application approval or host shutdown.
It cannot resolve copied-runtime migration refusals.

1. Require an existing enabled installation, the original trusted source,
   matching private approval and the same declared MCP server in both packages.
   Only an application-owned busy preflight triggers a new pause. Refuse
   ambiguous dotted configuration paths and pre-existing disabled servers.
2. Use the selected running daemon. Save only the binding, prior override and
   recovery phase in a private file below
   `$CODEX_HOME/plugins/install-plugins/pauses/`. Apply a version-checked
   native change to the [bundled server setting](https://developers.openai.com/codex/config-reference/).
   Reload user configuration and request
   [MCP refresh](https://learn.chatgpt.com/docs/app-server#api-overview).
   Refresh can reach other loaded conversations. A queued refresh cannot
   establish that a process exited or that an active call finished.
3. Retry the original preflight at most four times while busy. Before the
   final check, an approved coordinator may use `stop_retained_server`
   with the control socket peer PID and a pause verification callback.
   Verify source, daemon parentage, server identity, locks and idleness
   before a single graceful stop. Never chase respawns or escalate.
   Confirm actual release through the application. Another worker,
   open connection or automatic restart can still block the upgrade. Check
   pause ownership before replacement. Preserve all normal trust, application
   locks, backup, delivery and state verification checks.
4. Restore the prior override with a fresh version check on final preflight
   refusal or after verified compatibility. Request refresh again. Report
   `restored`, `not_paused` or `recovery_required` independently of activation.
   A restored server may reconnect on demand.

When a verified in-session caller still sees `APPLICATION_BUSY` after all
retries, the first attempt can report `waiting_for_idle` and exit nonzero
before package replacement. Only the selected override remains disabled.
End the turn and repeat the same command after active turns finish. No
background process waits for a quiet period. The next attempt consumes that
deferral, rechecks trust and preflight, and restores on a second busy refusal.
An invocation outside Codex restores immediately on a busy refusal.

If delivery or compatibility is uncertain, keep the setting disabled and
retain the private record. Inspect the application owner's health and backup
evidence, then repeat the same approved local operation with `--pause-mcp`.
A matching interrupted pause can resume even when package bytes are unchanged.
A conflicting edit, ambiguous initial write or changed binding requires owner
reconciliation. Verify the exact setting and application compatibility before
manually resolving an ambiguous record. Never automatically enable a server
on uncertain evidence. Never use host shutdown as a fallback.

Run the offline regressions from the skills directory. The optional second
command uses a disposable home and a real local Codex app-server with two
synthetic conversations and no model turns.

```bash
python3 -B install-plugins/scripts/test_plugin_pause.py
TEST_CODEX_MCP_PAUSE=1 python3 -B install-plugins/scripts/test_native_pause.py
```
