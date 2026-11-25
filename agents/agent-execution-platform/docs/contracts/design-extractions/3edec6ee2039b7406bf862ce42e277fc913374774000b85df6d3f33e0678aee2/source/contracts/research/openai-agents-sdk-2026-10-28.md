# OpenAI Agents SDK integration evidence — 2026-10-28

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Edition 1.17 selects the framework to reduce application-owned agent-loop and workspace-tool maintenance. This register supersedes the selection in [edition 1.16 research](owned-agent-runtime-2026-10-27.md) without rewriting its historical findings. Application governance, complete context lineage, budgets and recovery remain separate obligations. This is documentation/source evidence, not inference, benchmark or deployed proof.

Edition 1.20's [broad feature research](agent-features-sdk-2026-10-28.md) and [implementation roadmap](../behavior/agent-feature-roadmap.md) extend this focused integration register. They distinguish SDK sessions, sandbox Memory, explicit/session compaction and inference-time compaction, and map context, bursting, authority and operations to existing delivery owners. The reviewed release is unchanged; availability does not enable a disabled capability.

## Reviewed baseline

OpenAI Agents SDK v0.24.0, commit `17d994bd3045dae71acda676a4ef4762ed8ecd94`; MIT; Python 3.10+. Its declared dependencies include OpenAI Python `>=3.0.0,<4`, Pydantic `>=2.12.2,<3` and MCP `>=1.19.0,<3`. Production must pin the complete resolved closure and image digests. The 0.x SDK permits breaking minor releases; upgrade tests are required. [Packaging](https://github.com/openai/openai-agents-python/blob/v0.24.0/pyproject.toml), [release policy](https://github.com/openai/openai-agents-python/blob/v0.24.0/docs/release.md).

## Decisive extension evidence

| Surface | Verified source behavior | Application disposition |
| --- | --- | --- |
| Model wrapper | Public get_response/stream_response and OpenAIResponsesModel accept a custom client. | Use trusted preparation then stock native Responses transport; no private request builder. |
| Input filtering | call_model_input_filter changes instructions/input; later conversion still occurs. | Final-request validation remains at the gateway after serialization. |
| Streaming | Runner consumes the stream before tool resolution and rejects failed/incomplete/missing completion. | Gateway additionally validates complete batch/schema/identity and durable receipts before completion release. |
| Interruptions | RunState stores execution/approval state; deserialization does not authenticate its source. | Same-epoch trusted in-memory continuation only; application checkpoint reconstruction after loss. |
| Sandbox lifecycle | Supplying SandboxRunConfig.session leaves lifecycle with the caller. | C-20 owns workspace lifecycle and containment; C-21 injects the live session. |
| Backend | Exported BaseSandboxSession requires the abstract _exec_internal method. | Explicit pinned adapter seam, no incidental private API patching. |
| Patch tool | Bundled apply_patch is a CustomTool with Lark grammar; Filesystem.configure_tools permits replacement. | Function-tool JSON facade delegates the original parser/editor callback. |
| Shell | Output-token limit can default to none; PTY yielding does not enforce process deadline. | One-shot profile, fixed shell, controller deadline/capture/termination; no PTY/write_stdin. |
| Image tool | Returns image data and checks size after read acquisition. | Disabled until vision/results are qualified; acquisition limits remain in the controller. |
| Defaults | Sandbox defaults include Compaction; tracing and snapshots have SDK defaults. | Explicit capabilities, tracing disabled, application-owned lifecycle/checkpoints. |
| Tool errors/timeouts | Public `function_tool` accepts `failure_error_function=None`, finite `timeout` and `timeout_behavior="raise_exception"`; raw FunctionTool has no public failure formatter constructor argument. Some bundled shell timeouts return text internally. | Construct function facades through the public factory; independently inspect controller receipts after callback return. Persist failed/unknown custody and seal before output; stop and reconcile when custody fails. No private field patching or text-inferred success. |

Sources: [Model](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/models/interface.py), [Responses conversion](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/models/openai_responses.py), [Runner](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/run_internal/run_loop.py), [approvals](https://github.com/openai/openai-agents-python/blob/v0.24.0/docs/human_in_the_loop.md), [sandbox guide](https://github.com/openai/openai-agents-python/blob/v0.24.0/docs/sandbox/guide.md), [backend](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/session/base_sandbox_session.py), [filesystem customization](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/capabilities/filesystem.py), [patch](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/capabilities/tools/apply_patch_tool.py), [shell](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/capabilities/tools/shell_tool.py), [image](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/sandbox/capabilities/tools/view_image.py).

## Provider and qualification boundary

The whole-design alignment review additionally verified [function configuration](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/tool.py#L515-L523), [cancellation conversion](https://github.com/openai/openai-agents-python/blob/v0.24.0/src/agents/run_internal/tool_execution.py#L2089-L2134) and the shell timeout handler above at the same pinned release. This closes an integration contract gap; no SDK execution was performed.

Token Factory documents native Responses with function tools. Do not infer support for the SDK custom patch grammar, provider compaction endpoint, image tool results or hosted execution. Use the existing dedicated deployment routing key and regional endpoint through the gateway. Exact GLM-5.3 deployment behavior, reasoning items, SSE fidelity, structured output, usage/cancellation and retention remain not-run. [Responses API](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response).

Local canonical contracts supplied organizational requirements. Official documentation and release-pinned source supplied vendor behavior; internal messaging sources were unnecessary. The separate Token Factory API was verified through official-page retrieval after the Nebius documentation corpus did not cover it. No live deployment, SDK execution or benchmark was performed. Comparative longevity and lower maintenance cost are architectural judgments, not measured guarantees.

## Review cross-check — 29 October 2026

The current [official SDK migration guide](https://developers.openai.com/cookbook/examples/agents_sdk/migrate-from-claude-agent-sdk/readme#what-you-migrate)
separates trusted versus sandbox execution, conversation context, interrupted-run
resume and sandbox-session resume. It also distinguishes observational hooks from
blocking guardrails/approvals/filters. This supports retaining the application's
separate authority and recovery contracts. It does not qualify this project's
pinned SDK extension or justify enabling SDK handoffs, sessions or compaction.
The selected pin and all runtime qualification statuses are unchanged.
