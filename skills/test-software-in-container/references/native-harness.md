# Native agent scenarios

Use this reference only with explicit `--harness codex|claude`. This mode runs
real native agent CLIs, skills and managed hook fixtures in disposable containers.
The model is always external. No model server, model weights, GPU inference or
protocol translator is installed. Ordinary source/lifecycle suites keep their
existing execution path.

## Compatibility and configuration

Codex requires Responses; Claude requires Anthropic Messages with incremental
streaming and client tools. A model name and URL alone do not prove compatibility.
Use a direct compatible endpoint or an independently operated compatible gateway.
Unsupported routes, models, server-side tools, stateful response references and
provider settings fail visibly; no model fallback or protocol conversion occurs.

The optional `native` object accepts these exact fields:

| Field | Contract |
| --- | --- |
| `harness` | `codex` or `claude`; must match the explicit invocation. |
| `image` | Resolved local image ID `sha256:<64 hex>`; no implicit pull/build. |
| `platform` | Observed image OS/architecture, such as `linux/arm64`. |
| `cli_version` | Exact native CLI `--version` output. |
| `model` | Exact provider model ID. |
| `api_base_url` | HTTPS base URL without credentials/query/fragment/trailing slash. Codex appends `/responses`; Claude appends `/v1/messages`. |
| `api_token_env` | Uppercase environment-variable name; never a literal credential or shell expansion. Omit with auth `none`. |
| `api_auth` | `bearer`, `x-api-key`, `api-key` or `none`; Codex defaults bearer, Claude x-api-key. |
| `model_context_tokens` | Optional positive client context-capacity hint, not an input/spend limit. |
| `model_max_output_tokens` | Required positive per-request output ceiling, including reasoning where the provider counts it. |
| `provider_options` | Codex: `reasoning_effort`. Claude: `thinking` with type adaptive/disabled, and `output_config.effort`. Endpoint support must be qualified. |
| `permissions` | Codex: sandbox workspace-write (default) or explicitly declared container-only danger-full-access. Claude: nonempty `allowed_tools`; mode is always dontAsk. |
| `limits` | All limits in the following paragraph are mandatory positive integers. |

Limits are `scenario_seconds`, `request_seconds`, `idle_seconds`, `requests`,
`request_bytes`, `response_bytes`, `total_request_bytes`, `trace_bytes`,
`memory_mb`, `pids`, and `cpus`. Idle ≤ request ≤ scenario deadline. The scenario deadline covers preparation
and agent execution; independent snapshots, verification and cleanup remain
bounded after that execution deadline. Requests and
aggregate request bytes apply across the campaign; failures/restarts do not refund
reservations. The output cap is the lower of the client request and configured
ceiling. A missing client output limit is filled from the profile. Context hints
and provider usage are not exact input admission or billing guarantees.

Invocation values override profile model/API/token settings. A profile alone
never opts into inference. `--harness` is valid only for source test campaigns
containing declared native suites. No `codes`, `--api-gateway`, `--api-token` or
ambiguous `--model-input-tokens` aliases exist.

## Declared scenarios

A source suite adds `native_scenarios`, a nonempty array. Every scenario has:

- Unique `id`, a `prompt` file, explicit `workspace` and `oracle` file lists.
  Paths resolve from the selected project. No recursive inclusion, symlinks or
  hard links; files are bounded to 16 MiB, the fixture bundle to 64 MiB.
- `writable_paths`: nonoverlapping workspace **directories**, including `.` only
  when the whole workspace is intentionally writable. Write `out/result.json`
  by declaring `out`; do not declare an output filename as a volume mount.
- Optional `setup`: reviewed argv arrays run without networking before baseline
  capture. Use the actual owning installer for the skill/hook being tested.
  Native Codex bundled skills initialize offline before the baseline.
- `assertions`: exact unique IDs; `verifier`: argv starting with an explicitly
  listed `/oracle/...` executable, or `python3 -I /oracle/...`. No writable
  verifier, inline shell/Python or module lookup from the workspace is admitted.
- Optional `hooks`: frozen managed hook registration file; `hook_files`: explicit
  payload files mounted under `/hooks` with their project-relative paths.

Managed registration mounts at `/etc/codex/hooks.json` or Claude's
`/etc/claude-code/managed-settings.json`. Registration must use each pinned host's
native schema. Codex managed requirements enable hooks. Scored managed hooks are
mounted only for the actual agent run, never native initialization. This proves
managed fixture behavior, not personal trust/registration or hook self-repair.

The verifier runs after the native process is stopped, in a separate networkless
container. `/work` and `/home/agent` expose read-only post-state; `/oracle` contains
only frozen verifier inputs, and `/evidence/stdout.txt` and `stderr.txt` contain
controller-captured native output. Its working directory is `/oracle`. Review its
imports/subcommands too: do not delegate acceptance to agent-editable programs.
Candidate code may be exercised only inside this bounded verifier container.

The verifier emits exactly one JSON object:

```json
{"assertions":[{"id":"output","status":"PASS"}]}
```

Every declared assertion must appear exactly once with `PASS`, `FAIL` or
`INCOMPLETE`. Output correctness alone does not establish skill loading or hook
execution. Correlate native tool events with successful instruction reads. A hook
denial test also needs a separate allowed control for the identical command,
an actual attempted native call, a matching hook decision and independently
absent prohibited side effect. Declare those assertions in the owning fixture;
do not infer denial merely from an absent output file.

## Execution and evidence

The narrow runtime helper, unlike the offline planner/checker, starts containers:

```bash
python3 -B scripts/native_harness.py /path/to/project \
  --profile container-tests.json --harness codex --suite agent \
  --output /private/new-report-directory
```

The agent resolves public skill inputs and image selection before invoking this
helper. Run it under the global-context-management host-memory supervisor when
available; that owner controls the execution-host memory floor. The helper owns
exact container/network/volume cleanup, including cancellation. Native scenarios
run sequentially with one declared image per invocation in v1, within the public
maximum-parallel limit. Conflicting or multiple environment identities fail.

Use `--plan-only` for static selection without credential lookup or engine calls.
`--preflight-only` checks the pinned local image/platform and native CLI version,
without collecting scenarios, reading credentials or making model calls. Protocol
qualification is explicitly NOT_RUN there; a full scenario provides runtime
protocol evidence. Neither mode performs scenario setup or assertions.

The controller freezes input bytes/modes, scenario definitions, effective
nonsecret configuration and adapter code, then emits existing v2 plans and
neutral inventories. Ordinary offline helpers remain offline. The planner accepts
`--harness` only as explicit admission, never as execution. Native receipts retain
`runner: {name, version}`; additional model/relay evidence is a separate artifact.

Agent containers have only an internal network and cannot reach the provider
except through the relay. Only the relay mounts the credential file; caller auth
headers are replaced, redirects rejected, and TLS verified. No host home,
login state, engine socket or published port is exposed. The relay forwards text
and client-tool protocol traffic, preserving incremental SSE and enforcing limits.
Protocol content checks reject image, document, file, audio, stored-item and
hosted-prompt references before reserving budget or forwarding. Text messages,
native reasoning continuations and client-tool calls/results remain supported;
tool argument JSON is application data, not recursively interpreted as media.
No credential value belongs in profile, prompt, trace, example or report.

Reports contain frozen identities, independently observed subprocess completion,
assertions, numeric provider usage when supplied, before/after snapshots,
verifier diagnostics and cleanup observations. Missing/truncated evidence stays
incomplete; executed assertion failures stay failed. A completed request or valid
receipt is not agent-capability qualification. Preserve earlier trials unchanged.

## First example and qualification

`assets/native-example/` is a synthetic skill-loading scenario with its own small
fixture installer and independent verifier. It is not a substitute installer or
oracle for a real project. Replace its structural image/model/endpoint placeholders
and choose a qualified native permission profile before execution. The official
base recipe is `assets/native.Dockerfile`; resolve its resulting local image ID
before using it. The example uses Codex; Claude requires its version, Messages
base URL, auth and allowed-tools configuration. The verifier recognizes both
native read-event shapes, but qualification remains per harness/endpoint/model.

Keep API compatibility, task assertions, skill loading, hook behavior, installation
parity and comparative capability claims separate. Provider compatibility must be
qualified for the exact pinned CLI and model/settings combination. Ordinary CI
uses fake upstreams; live provider trials are optional and never implied by an
implementation request or by the presence of a token environment variable.

## Official protocol references

- [Codex configuration](https://developers.openai.com/codex/config-reference/)
- [Responses input items](https://developers.openai.com/api/reference/resources/responses/methods/create)
- [Codex managed hooks](https://developers.openai.com/codex/hooks)
- [Claude gateway protocol](https://code.claude.com/docs/en/llm-gateway-protocol)
- [Claude gateway authentication](https://code.claude.com/docs/en/llm-gateway-connect)
- [Claude environment controls](https://code.claude.com/docs/en/env-vars)
- [Claude hooks](https://code.claude.com/docs/en/hooks)
- [Claude thinking continuation](https://platform.claude.com/docs/en/build-with-claude/thinking)

Reviewed 2026-11-25. Pin and qualify versions; these references are not runtime proof.
