# Owned support-agent runtime — decision evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

**Runtime decision superseded:** This dated register preserves the evidence and reasoning reviewed at the time. Its Codex/App Server or handwritten-loop selection, host discovery and native-support conclusions are historical. The [current SDK runtime contract](../behavior/sdk-runtime-integration.md) and [pinned SDK source register](openai-agents-sdk-2026-10-28.md) own implementation guidance. Other domain findings remain inputs subject to their stated dates and qualification limits.

Decision date: 2026-10-27. Edition 1.16 supersedes the runtime selection and optional hook direction in the [2026-10-25 context review](agent-context-management-2026-10-25.md); that dated review remains historical evidence. Research used the local edition 1.15 contracts, current official documentation and selected upstream source files. No inference, benchmark, deployment or production migration was performed. This workspace contains specifications and static validators; application delivery remains not-started.

## Selected boundary

Own C-21's bounded reasoning loop, Responses assembler and supervised local tools. Extend the existing trusted task-context owner outside the Pod to compile full requests; the model gateway validates the actual final upstream body and complete lineage. Use official OpenAI Python client, Pydantic and official MCP client. Retain Temporal, controller, model/tool gateways, PostgreSQL, Knowledge and Memory. The [runtime behavior](../behavior/agent-execution-and-skills.md) is normative.

This fits an architecture that already owns authority, durable state, budgets, effects, recovery and memory. It transfers loop/executor defects and maintenance to the application team; it does not remove model limitations, provider outages or dependency maintenance. Codex CLI, SDK and App Server are themselves open source, so retaining or forking Codex is also a viable independence strategy. [OpenAI component inventory](https://learn.chatgpt.com/docs/open-source).

## Candidate comparison

Fit judgments below are architectural, not measured rankings. License labels describe reviewed projects, not every optional dependency or hosted service. Release qualification must inspect exact dependency versions, notices and intended commercial use; free libraries do not make inference or operation free.

| Candidate | Relevant strengths | Tradeoff and decision |
| --- | --- | --- |
| Owned loop + [OpenAI Python SDK](https://github.com/openai/openai-python), Apache-2.0 | Native Responses items, typed requests, async streaming and explicit endpoint/transport configuration. | Preferred foundation. Application owns termination, assembly, continuation and local execution. SDK defaults to retries; explicitly set `max_retries=0`. Exact prepared-body transport remains a hard qualification obligation. |
| [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/running_agents/), MIT | Ready-made loop, tools, handoffs, sessions, streaming, turn limits and tracing. | Strongest paired prototype challenger. Manual history is possible; sessions are not required. Qualify runner retries, exact request binding and gateway tool authority. [Sessions](https://openai.github.io/openai-agents-python/sessions/), [tracing](https://openai.github.io/openai-agents-python/tracing/). |
| [PydanticAI](https://ai.pydantic.dev/direct/), MIT | Typed outputs, provider profiles, direct API, explicit stepping and history processing. | Conditional if non-Responses provider requirements emerge; added translation currently provides less value. [Agent control](https://ai.pydantic.dev/agents/). |
| [LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence), MIT | State graphs, checkpoints, interrupts and separate cross-thread storage. | Borrow checkpoint principles. Another workflow/checkpoint model requires justification alongside Temporal. |
| [Deep Agents](https://docs.langchain.com/oss/python/deepagents/context-engineering), MIT | Large-output offloading, progressive skills, isolated subcontexts and summaries. | Borrow patterns; omit full filesystem/memory/delegation harness that overlaps existing owners. |
| [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk), MIT | Coding tools, event histories, context condensers, workspaces and remote Agent Server. | Coding benchmark/reference; substantial extra execution/conversation subsystem for general support. [SDK](https://docs.openhands.dev/sdk). |
| [Pi agent core](https://github.com/earendil-works/pi/blob/a92283056d915c758799fcd904948ff0cb42628c/packages/agent/README.md), MIT | Small event-driven core, steering and explicit context transforms. | Borrow understandable loop and projection patterns; avoid adding a TypeScript session runtime. [Compaction](https://github.com/earendil-works/pi/blob/a92283056d915c758799fcd904948ff0cb42628c/packages/coding-agent/docs/compaction.md). |
| [Strands](https://github.com/strands-agents/sdk-python/blob/15ca21f15c72b173b4a81adb70dae3f7fd1ee4bf/strands-py/src/strands/agent/conversation_manager/sliding_window_conversation_manager.py), Apache-2.0 | Pluggable conversation managers, compression and tool-pair-aware trimming. | Borrow grouping; generic sliding windows do not prove mandatory evidence/constraint retention. |
| [Google ADK](https://github.com/google/adk-python), Apache-2.0 | Session events, memory interfaces and token/event compaction. | Pattern source; application already owns those responsibilities. [Compaction](https://google.github.io/adk-docs/context/compaction). |
| [Microsoft Agent Framework](https://learn.microsoft.com/en-us/agent-framework/concepts/agents/conversations/compaction), MIT | Composable reduction, context providers, sessions and workflow abstractions. | Pattern source; Python compaction is documented as experimental at review time. |
| [Retain/fork Codex](https://learn.chatgpt.com/docs/app-server) | Existing coding harness and integration surface. | Conservative comparison baseline; retains coupling and fork merge work. Not selected product dependency. |

OpenAI Agents SDK tracing is enabled by default and may capture sensitive data. The challenger disables unapproved exports and provider-managed conversation state and uses identical compiler, models, tools, budgets and outcome oracles. Guardrails/sessions never replace Memory Service, authorization or effect receipts. A failed hard boundary rejects that candidate; no automatic production fallback is introduced.

## Specialized patterns

| Project | Adoptable idea | Preserved boundary |
| --- | --- | --- |
| [Letta Code memory](https://github.com/letta-ai/letta-code/blob/e2c5b427ebbb2672626fb59a30822ac000317b1d/src/tools/impl/memory.ts), Apache-2.0 | Small always-present context plus progressive deferred memory discovery. | Retrieved memory stays lower-trust and service-governed; do not copy prompt promotion into policy. |
| [Mem0](https://github.com/mem0ai/mem0), Apache-2.0 | Scoped fact extraction and multiple retrieval signals. | Extracted assertions remain candidates; an agent's own output is not independent proof. |
| [Graphiti](https://github.com/getzep/graphiti/blob/efc40d21b0afe28d6fc31d8c2c3e05752b02a9f1/LICENSE), Apache-2.0 | Temporal relationship context. | Keep existing PostgreSQL temporal/lineage design until measured traversal needs justify another engine. |
| [Aider repository maps](https://aider.chat/docs/repomap.html), Apache-2.0 | Token-budgeted symbol/dependency maps. | Add only after scoped search demonstrates a recall gap. |
| [SWE-agent history processors](https://github.com/SWE-agent/SWE-agent/blob/3ea751c087f32b16e039a2233dd6eefecef325d5/sweagent/agent/history_processors.py), MIT | Selective observation retention and cache-aware history management. | Fewer prompt tokens do not necessarily reduce billed cost or preserve outcome quality. |
| [Context-mode](https://github.com/mksglu/context-mode), ELv2 | Index large outputs before delivery. | Source-available reference, not a permissive MIT/Apache baseline dependency. |

## Native Responses evidence and limits

Token Factory documents native `POST /v1/responses`, including function tools, streams, reasoning options, structured output and usage. Reviewed OpenAPI revision: `20261022-1d60f32ca`. This satisfies the documented protocol prerequisite; it does not prove parity on the exact selected deployment. [Responses reference](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response).

Dedicated deployments use a routing key as request `model` and a regional data-plane endpoint. Preserve DEV/PROD separation, existing selected model candidates and gateway credential custody. [Dedicated deployment](https://docs.tokenfactory.nebius.com/ai-models-inference/dedicated-endpoints/deploy-api), [regional routing](https://docs.tokenfactory.nebius.com/ai-models-inference/dedicated-endpoints/control-data-plane).

OpenAI documents preserving function outputs and protocol-required reasoning items during continuation. Trim coherent interaction groups and validate the complete response before tool dispatch. [Reasoning context](https://developers.openai.com/api/docs/guides/reasoning#keeping-reasoning-items-in-context), [function calling](https://developers.openai.com/api/docs/guides/function-calling#function-tool-example). Current docs do not establish that an arbitrary SDK default serialization preserves compiler-produced bytes: qualify the exact transport or stop adoption.

Nebius AI Cloud documentation tools did not cover the separate Token Factory API corpus; official Token Factory pages were retrieved through Tavily. Remaining unknowns are event fidelity, exact dedicated model support, structured-output enforcement, opaque reasoning reuse, cancellation, final usage and retention. They do not justify silently switching protocol, endpoint or model.

## Qualification decision

Implement protocol fixtures first, then the exact admitted deployment, then paired owned-loop/Agents-SDK trials, read-only investigation, and local-executor/code-repair containment. Keep thresholds frozen before trials. Measure accepted outcomes, critical-fact recall, false completion, repeated work, latency, actual token/cache behavior and cost per accepted case. Require zero observed unauthorized disclosures, escalation, duplicate effects and silent mandatory-state loss. No candidate is declared faster, cheaper, more reliable or runtime-qualified by this document.
