# Agent authoring and safeguards research — 23 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Scope: creation UX, profiles, optional helpers, model settings and connecting
Skills/MCP/Hooks within the existing AEP architecture. Local owners were read
first: platform/agents, workspace tools, hosted extensions, capability registration,
cloud workspaces, specialist agents, strict schemas/API and synthetic previews.
The application source root is empty; there is no implemented product behavior
to infer from this package. This is a design synthesis, not a vendor comparison
benchmark or runtime security qualification.

## Evidence and decisions

| Primary source, retrieved 23 November 2026 | Relevant finding | AEP decision |
| --- | --- | --- |
| [OpenAI agent definitions](https://developers.openai.com/api/docs/guides/agents/define-agents) | An agent combines instructions, model and tools; orchestration may delegate or hand off. | Profiles seed the same definition; they are not new execution systems or authority. |
| [OpenAI agent models](https://developers.openai.com/api/docs/guides/agents/models) | Model support and settings depend on the selected interface/model. | Expose only exact qualified choices; independent role bindings pin their own settings. |
| [OpenAI guardrails and approvals](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals) | Agent input/output checks and approval mechanisms have distinct execution boundaries. | Enforce access at each tool, network, execution and effect boundary; do not infer comprehensive protection from a guardrail toggle. |
| [Microsoft Copilot Studio templates](https://learn.microsoft.com/microsoft-copilot-studio/template-fundamentals) | Templates provide starting content that can be customized for a purpose. | Offer nine curated profiles plus custom instructions; dependencies and eligibility remain visible. |
| [Anthropic subagents](https://code.claude.com/docs/en/agent-sdk/subagents) | Delegated agents can have scoped tools, instructions and model configuration. | Use a bounded lead/helper model with explicit assignments and isolated context; preserve AEP admission and budget ownership. |
| [Anthropic execution isolation](https://code.claude.com/docs/en/sandboxing) | Execution isolation applies at specific process/network boundaries rather than all integrations automatically. | Separate public web, private connections and code egress; isolate executable skills, packaged MCP and hooks through their existing owners. |
| [OWASP agent security guidance](https://cheatsheetseries.owasp.org/cheatsheets/AI_Agent_Security_Cheat_Sheet.html) | Least privilege, tool validation, controlled effects and bounded autonomy are necessary defenses. | Profiles and prompts never grant permissions; show actual effective access and enforce current authority at use. |

These sources support patterns, not AEP integration compatibility, usability or
security proof. The chosen three-step journey, nine-profile catalog, control
names and preset values are AEP design decisions inferred from the local product
requirements. No source establishes that this UI is simpler or that a specialist
outperforms a General agent. Exact provider features must still be qualified for
the release's model/adapter combination before exposure.

## Tool-lifecycle finding

The existing AEP design already supports project self-service installation,
protected connection setup and explicit agent/workspace assignment. Its durable
workspace tool-setup receipt cannot serve agent creation because creation starts
no workspace. The selected correction composes existing project installation
receipts with the exact saved agent draft and returns to a selection review.
It adds no installer, approval queue, registry or credential store. Post-creation
editing uses the same flow and produces a revision for new Runs.

The four tool forms need distinct explanations: instruction/script skill package,
remote governed MCP connection, isolated packaged MCP server, and bounded AEP
Hook package. Upload, activation, selection, connection consent and task/effect
authority are separate transitions. An installed-but-unavailable capability
blocks readiness. Missing install authority preserves the draft and identifies
the responsible role; normal authorized installation needs no extra review queue.

## Boundaries and follow-through

Materialize common profile/Safeguards/authoring/model bindings and minimum
private-workspace dependencies together; remove the prior single-model Run wire.
Retain the existing stack and all native qualification gates. Organization profile
publication, advanced teams, scheduling/email, workspace sharing/export and typed
scorers remain separate work. The [owner contract](../behavior/workspace-tools-and-sandboxes.md#agent-profiles-safeguards-and-tool-setup--edition-141)
and [delivery/alignment record](../reviews/agent-authoring-alignment-2026-11-23.md)
carry the selected design and proof limits.
