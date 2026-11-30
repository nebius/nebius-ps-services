# AEP platform evidence — 7 November 2026

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Official documentation was retrieved during design; no credentials, account access,
model calls, Kubernetes workloads or customer environments were tested. The Nebius
documentation MCP did not include the separate Token Factory API corpus; its official
pages were retrieved with Tavily. Organizational connectors were unnecessary for the
accepted product decisions. Earlier model choices remain deployment examples only.

| Evidence | Finding and design consequence |
| --- | --- |
| [Token Factory model listing](https://docs.tokenfactory.nebius.com/api-reference/models/list-models) | GET /v1/models lists currently available models. Catalog discovery is distinct from exact model/adapter qualification and authorized access. |
| [Token Factory June deprecation](https://docs.tokenfactory.nebius.com/june-2026-deprecation-notice) | zai-org/GLM-5 was removed from serverless on June 22, 2026; dedicated endpoints were unaffected. Do not hard-code it as universally available or reroute silently. |
| [Token Factory routing](https://docs.tokenfactory.nebius.com/ai-models-inference/dedicated-endpoints/control-data-plane) | Dedicated inference uses a deployment routing key and regional data plane. Retain model identity separately from routing. |
| [Token Factory API](https://docs.tokenfactory.nebius.com/api-reference/introduction) and [Responses](https://docs.tokenfactory.nebius.com/api-reference/inference/create-a-response) | Bearer keys and Responses are documented; this does not prove semantic parity on every deployment. Keys stay at the gateway. |
| [Provider organization/projects](https://docs.tokenfactory.nebius.com/team-access/org-projects) | Provider projects own API keys and dedicated endpoints. They are distinct from AEP application projects. |
| [OpenAI sandbox architecture](https://developers.openai.com/api/docs/guides/agents/sandboxes) | The SDK separates the harness from sandbox compute. Preserve C-21/C-33 credential and execution boundaries. |
| [Kubernetes multi-tenancy](https://kubernetes.io/docs/concepts/security/multi-tenancy/) | Namespaces and ordinary containers need additional isolation controls for untrusted execution; a dedicated Pod is not sufficient proof. |
| [MCP transports](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports) | The selected revision defines stdio and Streamable HTTP. Keep the existing pinned profile and qualify actual SDK/server tuples. |
| [Agent Skills specification](https://agentskills.io/specification) | SKILL.md can include scripts, references and assets. Packaging metadata does not grant AEP execution authority. |

The retained application stack and provider-qualified SDK composition avoid a second
framework or workflow engine. Tenant-owned model grants, dedicated run runtime Pods,
selection precedence and subsystem boundaries are AEP design decisions, not claims
that a vendor supplies these controls. Provider identity ownership, live model access,
quality, retention, streaming, cancellation, usage reconciliation, hostile-code
isolation and fleet capacity remain explicit runtime qualification obligations.
