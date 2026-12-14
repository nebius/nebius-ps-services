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

Codex marketplace refresh can update other configured plugins. A requested
single-plugin update refuses when that scope cannot be maintained. Claude
removal uses `--keep-data`; removal preserves the marketplace and shared runtime
state. Checks inspect configuration and installed files, not model quality.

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
