# Explicit native hook activation

`--trust-and-enable-hooks` is operation-scoped consent for the hooks belonging
to the selected installed plugins. It applies to default/local/remote installation
and update, including unchanged packages. Never infer it from `--force`, a help
request, a plugin manifest, or a previous operation. Check/remove reject it.

## Host behavior

| Host | Behavior with explicit consent |
| --- | --- |
| Codex | Read native hook identities and hashes, trust and individually enable selected hooks, then verify native state and installed contents. |
| Claude | Enable the selected user plugin when needed; report per-hook trust as not applicable and effective hook policy as unverified. A hook-bearing request remains incomplete and exits nonzero. |
| No declared hooks | Report `not_required`; no hook trust mutation. |

Codex first inspects `codex app-server daemon version` and connects to the
running daemon's advertised local Unix WebSocket. A current task must belong
to that daemon; failure never silently falls back to another server. An external
invocation without an available daemon uses a temporary stdio app-server and
reports that a new session is required. Neither route starts a thread or turn,
restarts Codex, opens a network listener, or changes daemon lifecycle settings.
With explicit consent, the adapter requests `skills/list` with
`forceReload = true` on the running daemon before selecting any hashes.
This refreshes the daemon's cached plugin manifests and skill inventory.
A separate CLI can replace files without invalidating that cache.
Inspection alone never requests this refresh.
The adapter reads `hooks/list`, `config/read` and `configRequirements/read`.
It matches plugin identity and contained source paths against verified package
contents, rejects incomplete or ambiguous inventory, and uses native keys as
object members rather than constructing dotted paths from them.

Trust uses the same native `config/batchWrite` route as Codex's hook browser:
upsert selected `hooks.state` entries with the native current hash and
`enabled = true`. The write carries the observed user-config version. Native
code owns declaration/content trust semantics. Each explicit opt-in writes the
selected approval with `reloadUserConfig = true`, even when saved approvals
already match. A separate server cannot refresh another server's loaded threads.
Never calculate replacement
trust hashes or use `--dangerously-bypass-hook-trust`.

Use the working-directory inventory for content approval. The native hash
includes the declaration and bundle. Confirm both parts and enablement in
the selected user layer after writing. A thread listing exposes declaration
trust only. Check that the calling thread has the matching enabled declarations
after reload, and keep the execution check separate.

At execution, Codex checks the installed bundle before starting the handler.
Even a skill-only edit changes the bundle. An event during replacement or
on a separate server may retain an older approval. Finish the selected hook
step before delivering another plugin. Package replacement and approval are
separate native operations, so this cannot protect an event already in flight.

Global hook disabling, managed constraints and unrelated hook entries are
preserved. If effective policy prevents the requested result, report it rather
than changing the broader setting. MCP authentication, workspace trust and
marketplace-command reviews remain separate native controls.

## Results and recovery

- `hook_completion`: `complete`, `not_required`, or `incomplete` for an explicit
  request; observational checks use `observed` or `unavailable`.
- `hook_trust` and `hook_enablement` describe observed native state separately.
- `hook_runtime_reload` is `requested` when the active daemon accepts the reload,
  `new_session_required` for a separate server, or `not_requested` for observation.
  A reload request is not proof that a hook executed; native refresh diagnostics
  or a failed subsequent event still require investigation.
- `activation` remains `not_observed` until a fresh runtime event is verified.
- Requested incomplete hook work returns nonzero while retaining successful
  installation and migration. It never enters installation rollback.
- An ambiguous native write is reported for reconciliation without blind retry.
  Use `--check` to observe state before a fresh explicit operation.
- For `plugin contents changed; hook approval required`, first let any active
  install finish. Compare the selected plugin's `--check` result with the
  original install result. A check can succeed while hook inspection is
  unavailable or review is required. When authorized, run the same install
  with `--trust-and-enable-hooks` even if the bytes already match.
- For `HOOK_RELOAD_UNCONFIRMED`, the saved approval was verified but the
  calling session could not confirm the expected declarations. Inspect
  `/hooks` there. After checking application compatibility, open a fresh
  session if necessary and verify a real event. A reload cannot replay a
  previously rejected event.
- A generated terminal continuation binds the selected source contents, plugin
  selection and host homes. Changed contents or scope refuse the continuation;
  start a fresh opt-in operation after reviewing the new source.

Native trust records persist for the approved contents. The flag does not
authorize automatically trusting later changed packages. Source/package parity,
trust state, reload and actual hook execution are different evidence lanes.
Package verification does not certify every external executable or dependency
that arbitrary hook code may invoke.

## Qualification and sources

The implementation targets the inspected Codex 0.177.4 native protocol and
Claude Code 2.1.332 plugin CLI. Responses and capabilities are checked at runtime;
an unavailable protocol or policy observation produces incomplete status.

- [Codex review and trust](https://learn.chatgpt.com/docs/hooks#review-and-trust-hooks)
- [Codex native trust client](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/tui/src/hooks_rpc.rs)
- [Codex discovery refresh and hook inventory](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/app-server/src/request_processors/catalog_processor.rs)
- [Codex runtime reload](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/app-server/src/request_processors/config_processor.rs)
- [Codex execution checks](https://github.com/openai/codex/blob/rust-v0.177.4/codex-rs/hooks/src/engine/plugin_trust.rs)
- [Claude hook controls](https://code.claude.com/docs/en/hooks#disable-or-remove-hooks)
- [Claude plugin commands](https://code.claude.com/docs/en/plugins/cli-reference)
