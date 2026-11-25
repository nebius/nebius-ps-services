# Tavily remote MCP evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

Research date: 2026-10-22. This records public vendor documentation and the five
tool schemas exposed in the authoring session, not qualification of hosted ASA.
Local design, integration/effect contracts and the laptop research-routing policy
were inspected first. Internal connectors were unnecessary: the selected product
policy was established locally and by the user. No Research job was launched.

| Source | Supported finding | Evidence limit |
| --- | --- | --- |
| [Tavily remote MCP](https://docs.tavily.com/documentation/mcp) and [official repository](https://github.com/tavily-ai/tavily-mcp) | Hosted endpoint, service key via Authorization header, optional OAuth, per-session attribution. | Documentation examples and local-server code do not pin or certify hosted behavior; some overview lists omit Research. |
| [Five-tool integration overview](https://docs.tavily.com/documentation/integrations/arcade-dev) | Search, Extract, Map, Crawl and Research are offered through the remote integration. | Names shown by another gateway are not ASA's exact callable tool names. |
| [Extract API](https://docs.tavily.com/documentation/api-reference/endpoint/extract) | Inspect results and failed_results; HTTP 200 can contain no successful extraction. | API parameters such as timeout/include_usage are not assumed exposed by MCP. |
| [SDK reference](https://docs.tavily.com/sdk/python/reference) | Map/Crawl expose depth, breadth, page and source-selection concepts. | Three endpoint-page extractions failed during research; the accessible SDK documentation and observed MCP schemas supplied bounded parameter evidence. Traversal versus returned-link scope needs live qualification. |
| [Research guidance](https://docs.tavily.com/documentation/best-practices/best-practices-research) | Explicit mini for focused synthesis, pro for broader topics; give a clear brief and known public context. | ASA deliberately excludes auto and does not send private context. |
| [Research status API](https://docs.tavily.com/documentation/api-reference/endpoint/research-get) | Separate REST request-ID status/results interface exists. | No equivalent status/cancel tool was exposed in this session; ASA does not infer a sixth MCP tool or REST fallback. |
| [Credits and pricing](https://docs.tavily.com/documentation/api-credits) | Research currently has documented maximum request charges of 110 credits for mini and 250 for pro; direct-tool billing depends on depth/pages/instructions. | Prices and bounds are mutable vendor claims requiring deployment qualification and expiry; not caller-configurable hard limits. |

## Observed MCP surface

The authoring session exposed five normalized callable tools. Search included
query, domain/date filters, result count and basic/advanced/fast/ultra-fast depths.
Extract included URL arrays, extraction depth, format and optional reranking
query. Map/Crawl included root URL, depth, breadth, limit, domain/path selection,
instructions and allow_external; Crawl also exposed extraction controls. Research
accepted input and mini/pro/auto only. There was no Research polling, cancellation,
usage toggle, output schema or internal-work cap in that exposed schema.

These observations justify the capability design, not fixed wire names or future
schema compatibility. Actual deployment must discover bounded tools/list,
capture exact approved metadata/schemas and test the chosen client/server pair.
Vendor header defaults and prompt instructions do not replace gateway policy.

## Selected option and qualification gaps

The existing documentation-only baseline cannot cover public-web gaps. The
selected five-tool remote MCP path reuses ASA's governed adapter, credential,
evidence and effects boundaries. A four-tool direct-retrieval-only deployment is
the conservative alternative when Research cannot qualify; it preserves all
ordinary documentation/local-knowledge routes. A separate REST Research adapter,
provider-hosted web tools, local Tavily server and new research agent platform
are not selected. Revisit only for a named requirement that the remote MCP cannot
meet, through a reviewed design change.

Required future evidence includes deployed schemas and service-key permissions,
data handling/retention, tenant/task session isolation, input disclosure controls,
URL/redirect/traversal bounds, rate limits, real charging/rounding, applicable
Research ceilings, lost-response behavior and cancellation limitations. No claim
of vendor-side idempotency, job termination, zero retention or runtime readiness
is made. See the [normative contract](../behavior/public-web-research.md).
