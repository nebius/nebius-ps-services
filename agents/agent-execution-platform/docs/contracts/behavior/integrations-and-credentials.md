# Integrations and credentials

> Active design revision 2026-11-25. Runtime qualification remains not-run.

Normative behavioral contract. Field definitions are owned by [domain schemas](../schemas/domain.schema.json); API operations by [OpenAPI](../openapi.json). Architectural context is in the [main design](../system-design.md). Conflicting definitions are validation defects, not an invitation to choose one.

## Contents

- [Other source integrations](#other-source-integrations)
- [Vendor-first integration and one domain authority](#vendor-first-integration-and-one-domain-authority)
- [Canonical knowledge tool catalog](#canonical-knowledge-tool-catalog)
- [Transport and conformance](#transport-and-conformance)
  - [Model-call correlation on the internal hop](#model-call-correlation-on-the-internal-hop)
- [Identity and credential mediation](#identity-and-credential-mediation)
- [Vendor MCP inventory and selection](#vendor-mcp-inventory-and-selection)
- [Writes, live checks and failures](#writes-live-checks-and-failures)
- [Identity and authentication decision](#identity-and-authentication-decision)
- [Permission and tool profiles](#permission-and-tool-profiles)
  - [Investigation read profile](#investigation-read-profile)
  - [Jira writer profile](#jira-writer-profile)
  - [Source acquisition versus caller authority](#source-acquisition-versus-caller-authority)
- [Credential lifecycle, failure behavior and operations](#credential-lifecycle-failure-behavior-and-operations)
- [Alternatives and revisit conditions](#alternatives-and-revisit-conditions)
- [Binding tools to agent roles](#binding-tools-to-agent-roles)
- [Telemetry query policy](#telemetry-query-policy)
- [Capability administration extension](#capability-administration-extension)
- [Memory MCP profiles](#memory-mcp-profiles)
- [Task-only target access](#task-only-target-access)
- [SDK coordinator and workspace credential boundary](#sdk-coordinator-and-workspace-credential-boundary)
- [Application project boundary](#application-project-boundary)
- [Nebius IAM workload authentication](#nebius-iam-workload-authentication)
- [Distributed Run and extension alignment](#distributed-run-and-extension-alignment)
- [Native protocol mediation](#native-protocol-mediation)
- [Workspace onboarding and uploaded stdio — edition 1.38](#workspace-onboarding-and-uploaded-stdio--edition-138)
- [Current contract completion](#current-contract-completion)

## Other source integrations

| Integration | Read/ingestion role | Write role |
| --- | --- | --- |
| Confluence | Approved spaces/pages, revisioned content, attachments and ACLs | Governed MCP create/update/comment in approved spaces/parents; expected page versions and audience checks. |
| GitHub | Repositories, issues, PRs, commits, checks and review state | Scoped branch/PR requests and separate merge gateway. |
| Jira | Webhooks and incremental reconciliation | Dedicated issue/comment/transition writer. |
| Slack | Approved mentions/DMs; broader knowledge indexing only if separately configured | Dedicated notifier, with audience reauthorization. |

Each connector owns incremental cursors, revision handling, deletion/ACL propagation, bounded backfill, rate-limit classification and external-state reconciliation. Temporal Schedules and finite sync workflows own recurring dispatch, overlap/catch-up and retry orchestration under [Recurring work and ingestion backpressure](workflows-and-effects.md#recurring-work-and-ingestion-backpressure). Do not add duplicate cron schedules or Redis worker queues.

A public source connector cannot imply permission to ingest an operator's entire organization. Private allowlists and source entitlement checks define the actual scope. Vendor MCP is the preferred live-read interface under [main specification](../system-design.md); webhooks and scoped API adapters remain necessary for complete background ingestion and ACL/deletion capture. Agent-facing Jira/Confluence reads and permitted writes use qualified MCP behind the existing domain authorities. MCP search results are not a complete source inventory. Product observability exports to configured remote backends by default; an optional self-hosted HA bundle is explicitly selected. Product telemetry and authorized target diagnostic sources use distinct bindings. For each enabled authorized Grafana source, the official Grafana MCP is its default declared query route ([Vendor MCP inventory and selection](integrations-and-credentials.md#vendor-mcp-inventory-and-selection)).

## Vendor-first integration and one domain authority

Use the vendor's maintained MCP server for qualified live search and inspection. Build custom MCP only for application-owned knowledge/memory and governed site diagnostics that vendor tools do not satisfy. The integration adapter is a thin enforcement and normalization boundary, not a fork of the vendor's tool implementation. It may share a trusted integration process initially; no new universal MCP platform or workflow engine is required.

| Capability | Selected interface | Status and boundary |
| --- | --- | --- |
| Knowledge | `support-knowledge` through Knowledge Service | Authorized knowledge search and evidence fetch. |
| Memory retrieval | `support-memory-read` through Memory Service | Ordinary agent roles and authorized consumers; read-only search/fetch/typed relationships. |
| Memory submission | `support-memory-submit` through the same Memory Service | Explicit contributors only; candidate admission/status; never direct publication or verification. |
| Jira / Confluence live evidence | Official Atlassian Rovo MCP | Preferred source route; enable only after service identity, site, tools and ACL gates pass. |
| GitHub live evidence | Official `github/github-mcp-server`, isolated local stdio with a read GitHub App | Preferred unattended route; hosted variant remains a qualified alternative. |
| VictoriaMetrics live evidence | Official `VictoriaMetrics/mcp-victoriametrics`, privately hosted | Registered native-source route through its authenticated tenant gateway; no fallback from a denied Grafana route. |
| Slack live search | Official Slack hosted MCP | Conditional on registered-app eligibility and a linked consenting user's OAuth; no unattended service identity assumed. |
| Grafana dashboards / data sources | Official `grafana/mcp-grafana`, privately hosted | Default MCP route for an enabled authorized Grafana source; only registered existing data sources. |
| Site diagnostics | `support-diagnostics-mcp` with existing typed site adapters | Required for enabled Kubernetes/Slurm/host/GPU/network/storage domains lacking a qualified vendor path. |
| Source synchronization and ACLs | Webhooks and scoped REST/API connectors | Required; separate from interactive MCP reads. |
| Jira, Slack, code and remediation effects | Existing deterministic domain gateways | Required; the agent proposes an intent and cannot call vendor write tools directly. |
| Temporal, application PostgreSQL, Redis and secrets | Backend APIs under service identities | No general-purpose admin/database/secret MCP exposed to the agent. |

For each logical operation, freeze one active route in deployment configuration. If a vendor MCP cannot meet authentication, resource isolation, coverage or conformance requirements, keep that capability disabled. Agent-facing Jira/Confluence has no REST fallback. Other providers may explicitly select a qualified API implementation through review. This is a reviewed route decision, not a silent runtime fallback, a credential substitution, or a legacy compatibility shim. A vendor outage never grants broader API access.

Live reads, background synchronization and writes are different workloads. Atlassian APIs remain an indexing/ACL exception using the same service principal; MCP writes remain under the existing effects authority. Every path invokes the same source-policy and evidence contracts. No vendor MCP response may directly populate the model context, graph or memory without those checks.

## Canonical knowledge tool catalog

These are application tool names, not vendor claims. Knowledge and Memory have distinct owners and tool profiles; no compatibility aliases are introduced.

| Tool | Bounded input | Result / enforcement |
| --- | --- | --- |
| `search_knowledge` | Query, case, intent hint, narrowing source/type/time filters, top-k within server maximum | Server-selected route; schema-v4 evidence pack, exact revision anchors, outcome, coverage, truncation and retrieval manifest. |
| `get_related_evidence` | `GraphQuery`: seed IDs, registered template, explicit temporal selector and stricter limits | `GraphResult` with resolved temporal basis, authorized paths, truncation and limitations; template/predicate budgets and every intermediate ACL enforced. |
| `find_resolution_paths` | `GraphQuery` constrained to `incident_resolution_evidence`, incident seed and bounded path count | `GraphResult`; verified historical paths, conservative wall-clock mapping when requested, time/verification provenance and current applicability labels. |
| `get_source_excerpt` | Source object/revision and anchor | Reauthorized exact excerpt and freshness; no arbitrary URL input. |
| `get_case_history` | Case ID, cursor and page size | Authorized durable checkpoint/events/failed attempts; no raw reasoning. |

Tenant/principal/credential selection is server-derived and never accepted from a model argument as authority. Results have schema/tool version, IDs, source observation time, completeness, error classification and artifact references. Tool annotations and runtime tool allowlists aid usability but are not the enforcement boundary.

## Transport and conformance

Use local `stdio` for trusted in-pod process integration and authenticated TLS Streamable HTTP for shared services. Keep stdio stdout protocol-only. MCP transport is separate from Responses transport and application browser SSE.

The reviewed MCP core revision is **2026-07-28**. Its Streamable HTTP specification removes protocol sessions and the GET stream endpoint, with request-scoped responses/SSE and per-request metadata. Do not design the new service around older `Mcp-Session-Id`, initialization or resumable MCP-stream assumptions. [MCP Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)

Pin one explicitly supported profile per integration: owned host/runtime, MCP client implementation, server SDK/framework, protocol revision, transport, auth profile, tool schemas and any extensions. Test each vendor server independently; publication of a new specification does not prove a given host implements it. If no acceptable common profile exists, disable that adapter; agent-facing Atlassian operations cannot fall back to REST. Other providers require an explicit reviewed route selection. Do not silently downgrade or introduce an unreviewed compatibility shim.

For the custom service, target the reviewed revision only after the pinned application MCP client and official SDK conformance tests pass. Qualify the internal worker-to-adapter and adapter-to-vendor edges independently; an SDK or vendor endpoint version does not prove the MCP core revision. The `v2` in Rovo’s URL is Atlassian’s endpoint version, not an MCP protocol version. Validate routing metadata, discovery/pagination, schema changes, present `Origin` values, TLS, timeouts, cancellation, payload bounds, load balancing and authorization. App-level handles are authenticated durable IDs, not hidden MCP sessions. No MCP Tasks extension or extra task engine is required; Temporal already owns asynchronous work.

### Model-call correlation on the internal hop

For each agent-origin `tools/call`, the internal client sends `MCPCallBinding` as bounded JSON in `X-AEP-Call-Binding` (maximum 2 KiB, duplicate headers rejected). This is an application-owned internal transport contract, separate from tool arguments and the MCP RPC ID. The trusted adapter strips it before the vendor hop; an SDK/transport that cannot preserve and isolate it fails qualification. It carries no credential or authority claim.

In `model_tool` mode, the adapter resolves request/call IDs against the gateway's persisted completed response, current task/epoch and signed tool manifest. It compares tool name and arguments under the pinned JSON canonicalization (duplicate keys rejected), derives the interaction group and complete producing-input lineage, and atomically deduplicates task/epoch/request/call before dispatch. Same-name calls remain distinct by call ID; altered arguments or identity conflict. Domain authorization and effect/cost admission still apply. Persist a correlated bounded success, error or denial record before delivery. Unknown dispatch holds the call for existing owner reconciliation; transport retries cannot repeat an effect or paid read. Invalid/unauthenticated correlation is rejected without fabricating a record or lineage.

The existing application API owns correlation and continuation custody. Domain MCP adapters call workload-only `admit_model_tool_call` before dispatch and `record_model_tool_observation` before exposing the result. Knowledge and Memory keep their own databases; neither adapters nor domain services gain application database credentials or raw model history. The API checks the authenticated adapter-to-tool/domain mapping and current task binding, resolves complete input lineage, and unions independently authorized result dependencies. API-hosted context tools call this same owner function internally. A first admission atomically claims one dispatch; a repeated claim returns 409 without another grant, including after a lost reply. Reconcile ambiguous dispatch through durable domain/effect receipts; if absence cannot be proved, hold/block rather than retry. Observation ingestion parses the signed tool result schema, enforces bounded preview/body limits and persists before delivery; missing provenance or storage blocks exposure.

`runtime_control` mode requires null model IDs and allows only `get_task_context` for startup, refresh and steering under current scoped read authority. It cannot invoke other tools, mutate state or create a model continuation record. A model-requested `get_task_context` uses `model_tool` mode normally. Background service jobs retain their separate workload contracts. The compiler chooses registered records; the runner cannot submit reconstructed history or supply its own lineage.

## Identity and credential mediation

For the selected [Nebius telemetry integration](observability-nebius.md), environment registration, ingestion setup and diagnostic read authority are independent. The trusted gateway rechecks requester/case/task/audience intersections for every query and evidence reuse. Already-collected telemetry does not require Kubernetes administrator access. Register provider/custom metrics as distinct sources, restrict Nebius LogQL/TraceQL to qualified profiles, and keep unresolved read-role/trace-retention/Grafana-custody gates disabled. Data-source UID lists and Grafana dashboard visibility are not isolation proof; no failed read permits editor escalation or ingestion-credential reuse.

See the [system diagram](../system-design.md#diagram-8).

Authenticate two distinct hops: worker to internal protected resource, then integration service to the vendor. Validate issuer, audience/resource, expiry, scopes, tenant, task and owner epoch at the first hop. Use a separate vendor-accepted credential at the second. Never pass an internal MCP bearer token to a different audience. Source permissions and application policy both apply. [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization)

Keep SaaS tokens, GitHub App private keys and refresh credentials in trusted integration workloads using approved Kubernetes Secret bindings ([Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle)). Code-capable workers may hold only tightly scoped internal task capabilities with no token-export API. Scope escalation requested by a server must remain inside deployment policy and require the appropriate authority; never automatically grant a requested wider scope.

The credential broker is a logical capability that can share a trusted integration process initially. It is not a universal token vending service. It owns configured identity mapping, renewal, revocation, audience and destination constraints. Credential refresh changes runtime bindings, not prompts or ordinary artifacts.

Effective read authority is the intersection of **upstream identity rights, credential scopes, configured source/resource allowlists, requester or case-service entitlement, current task authority and output-audience rights**. A service account that can read ten projects does not authorize every requester to read those projects. For service-driven cases, explicitly bind the approved service purpose and audience; never substitute an administrator's or the last connected user's credential.

Enforce the allowed site/project/repository/channel/telemetry tenant before dispatch. Reauthorize every returned object, child, title, snippet and count before model exposure using [Source collection, normalization and coverage](knowledge-retrieval-and-memory.md#source-collection-normalization-and-coverage). A broad upstream search may only enter the trusted adapter; it cannot enter an agent tool transcript or reranker first. If source search cannot be constrained safely, or current per-object eligibility cannot be established, disable that search shape and use a bounded authorized-object query. No post-hoc redaction repairs prior model exposure. Apply these rules to MCP resources and prompts as well as tools; do not automatically import vendor-provided instructions.

## Vendor MCP inventory and selection

Inventory verified against public vendor documentation on October 16, 2026. “Documented” does not mean enabled, licensed or tested in the operator's tenant. Exact server releases/digests remain deployment inputs; rolling `main` documentation is not a production pin.

| Target / official implementation | Hosting and public entry point | Selected use and qualification limit |
| --- | --- | --- |
| Jira and Confluence — [Atlassian Rovo MCP](https://developer.atlassian.com/cloud/rovo-mcp/) | Atlassian hosted: `https://mcp.atlassian.com/v2/mcp` | Read/search and governed writes in approved projects and spaces. Use the documented flat catalog at `?tools=all` inside the trusted adapter and export only the approved subset. The current catalog also has dynamic discovery/execution; wrapper names alone are not authorization. |
| Slack — [Slack MCP](https://docs.slack.dev/ai/slack-mcp-server/) | Slack hosted: `https://mcp.slack.com/mcp` | Delegated search/read. Registered internal or Marketplace app; confidential user OAuth, no DCR. The bot Events/Web API path remains independent. |
| GitHub — [official MCP server](https://github.com/github/github-mcp-server) | Official local server, or hosted `https://api.githubcopilot.com/mcp/` | Select isolated local stdio with GitHub App authentication for unattended reads. Hosted user OAuth/PAT is a different profile; do not infer installation-token acceptance from local support. |
| VictoriaMetrics — [official MCP server](https://github.com/VictoriaMetrics/mcp-victoriametrics) | Vendor-maintained server deployed privately beside the integration service | Query the customer-bound authorized VictoriaMetrics read/tenant gateway, separately from product telemetry. No new VictoriaMetrics Cloud dependency. The [Cloud MCP offering](https://docs.victoriametrics.com/victoriametrics-cloud/integrations/ai-assistants/) is a separate API-key profile, only if that service is actually used. |
| Grafana — [official MCP server](https://github.com/grafana/mcp-grafana) | Vendor-maintained server deployed privately | Default bounded metrics/logs/traces route for a configured Grafana source. Pin required read tools, read-only mode and restricted backend identities; disable generic API, raw SQL and writes. |
| Kubernetes, Slurm, VM/GPU, fabric and storage | Existing site adapters behind `support-diagnostics-mcp` | No single vendor MCP covering these required diagnostics was qualified in this review. Do not label community servers “official” or enable generic shell/exec tools. Evaluate a specific vendor implementation when an actual target requires it. |
| Nebius cloud diagnostics | Existing scoped API/site-adapter boundary | No Nebius control-plane MCP was verified for this baseline. This is an evidence gap, not a claim that none exists. Vendor documentation search tools do not grant live resource access. |
| Nebius documentation — [public docs MCP](https://docs.nebius.com/docs-ai) | `https://docs.nebius.com/mcp` | Explicit none profile; approved retrieval tools, no account or Secret resolution. |
| Tavily — [official remote MCP](https://docs.tavily.com/documentation/mcp) | Vendor hosted: `https://mcp.tavily.com/mcp/` | Five reviewed tools via C-24; administrator-configured API key with verified account/team ownership and billing context. No separately provisioned service account; credentials use a Bearer header, never the URL. Direct retrieval and active-read Research have separate policy/qualification gates. [Research contract](public-web-research.md). |

The catalog excludes unrequested systems such as Microsoft 365, Google Drive, Notion and CRM tools. An IdP, model provider and object store remain external runtime dependencies; [model provider administration](model-provider-administration.md) owns the separate model portal flow; Kubernetes Secrets provide the default credential backend. These are not new investigator-facing MCP integrations, and no external secret-manager service is required by the baseline. Grafana does not imply that Loki, Tempo or any other backend has been deployed; enable only the data sources that actually exist and are authorized.

## Writes, live checks and failures

Direct vendor write tools are not exposed to the agent. Ticket comments, Slack posts, branch pushes, PR creation, review publication and merges all cross the dedicated domain gateway. Reviewers submit structured findings; a trusted publisher posts them under the proper identity. A vendor MCP may be used behind such a gateway only if intent/receipt/reconciliation and argument/state binding are preserved.

Live reads for merge, remediation, ACL freshness or deployment verification bypass cached decisions. Indexed historical evidence can support investigation during a vendor outage, but it cannot substitute for a required live precondition. An unavailable mandatory live check yields an explicit wait/block.

Reject unrecognized tool/schema changes, unexpected auth audiences, unapproved redirects and arbitrary upstream URLs. Re-resolve trusted discovery under policy rather than silently adding new tools. Bound retries of safe reads; unknown writes reconcile through the effect ledger. Log metadata and refusal reasons without tokens or unredacted payloads. Test prompt injection, SSRF, cross-tenant handles, token expiry and attempts to call a write tool through a read adapter.

## Identity and authentication decision

Use [the identity inventory](administration-and-connections.md#identity-inventory-and-authority): one Entra-backed account per federated service, native app/bot/workload exceptions, accountable owners and separate production/non-production principals. Jira and Confluence share service-principal-placeholder. Do not create one universal account with the union of every permission. Prefer non-human identities for autonomous work; use user delegation for user-specific access. A service account is a principal, OAuth is an authorization protocol, and a Bearer header does not identify the credential's grant type.

| Binding | Recommended identity and credential flow | What is explicitly not assumed |
| --- | --- | --- |
| Internal tool access | Short-lived audience-bound workload/task capability from the approved identity service; task/tenant/epoch and allowed operations enforced by the gateway | A Kubernetes service account is not a Slack/Jira/GitHub identity. A workload token is never forwarded upstream. |
| Rovo reads and governed writes | Shared service-principal-placeholder; qualified browser OAuth or provider-specific API token/key profile | Entra user, native Atlassian service account and application principal are distinct; header/grant selection is not inferred from the name. |
| Atlassian effects gateway | Same principal as Rovo reads, qualified MCP effect adapter and purpose-scoped credential where supported | Shared upstream rights do not grant direct investigator write authority; no REST writer alternative. |
| Jira/Confluence background API ingestion | Same Atlassian principal; separately scoped acquisition credential where supported | Background content/ACL scopes are qualified independently; no agent-facing API fallback. |
| Slack intake and replies | Dedicated Slack App bot installation, obtained through Slack's installation OAuth flow; separate signing secret for ingress | Bot tokens are not the documented Slack MCP user-token profile. |
| Slack live MCP | Linked user grants confidential OAuth consent to the registered application; keep credentials per installation and user | No password login, fabricated service user or universal unattended `client_credentials` flow. |
| GitHub reads | Dedicated read GitHub App installed only on selected repositories; official local MCP exchanges an App-signed JWT for expiring installation access tokens and renews them | This is GitHub App installation authentication, not a generic OAuth client-credentials grant. |
| VictoriaMetrics reads | Dedicated read identity at the existing authenticated tenant gateway; inject its accepted Bearer credential into the private vendor server | MCP caller authentication and VictoriaMetrics backend authentication are separate; no universal native OAuth implementation is presumed. |
| Grafana reads, if enabled | Dedicated organization-scoped Grafana service account token for the Grafana HTTP API | A Grafana login via OAuth does not prove OAuth client-credentials support for this server or its data sources. |
| Site/cloud reads | Site-specific service identity with scoped native credentials held by the connector | Do not reuse cluster-admin, human kubeconfig/SSH profiles or cloud administrator credentials. |

Atlassian documents non-interactive Rovo API-key access separately from its interactive OAuth 2.1 flow. API-key access requires admin enablement, explicit cloud selection and IP controls; tokens are not bound to a cloud ID. Pin the allowed `cloudId` in trusted configuration and inject it rather than accepting it from the agent. Select only the qualified API-token or delegated OAuth mode; unavailable modes leave the capability disabled. Do not attempt arbitrary token exchanges or substitute REST for agent-facing operations. [Rovo API-key authentication](https://developer.atlassian.com/cloud/rovo-mcp/guides/configuring-authentication-via-api-token/), [Rovo OAuth](https://developer.atlassian.com/cloud/rovo-mcp/guides/configuring-oauth-2-1/)

For background Jira/Confluence API acquisition, qualify the provider-supported grant for the actual shared principal type and exact endpoints. Do not infer native service-account client_credentials support from Entra user provisioning. These content/ACL API credentials never become an agent-facing REST writer.

Use OAuth 2.1 security practices for interactive MCP authorization: approved resource/issuer discovery, PKCE S256, request-bound state/redirect handling, verified token audience and bounded scopes. The MCP client-credentials extension can support machine access where **both** ends implement it; its existence does not add support to Slack or Rovo. Choose asymmetric client authentication or workload federation where the selected issuer actually supports it. Internal client credentials identify the integration service; separate task claims still narrow each request. [MCP authorization](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization), [client-credentials extension](https://modelcontextprotocol.io/extensions/auth/oauth-client-credentials)

GitHub's automatic App authentication is documented for local **stdio**, not its HTTP command. Run the process inside a dedicated trusted integration workload, not the code worker's pod/security boundary. A read App's private key can mint all permissions of its installations, so keep publication/merge in separate Apps or independently isolated identities. Installation tokens expire after one hour and can be narrowed to selected repositories/permissions. [GitHub MCP App authentication](https://github.com/github/github-mcp-server/blob/main/docs/github-app-auth.md), [installation tokens](https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-an-installation-access-token-for-a-github-app)

## Permission and tool profiles

“Read-only” means no source mutation and no ability to bypass its resource boundary; it does not mean harmless. Logs, repository content and private tickets are sensitive, and expensive queries consume capacity. Permissions have four independent controls: vendor principal grants, credential scopes, gateway tool/argument rules, and source/audience authorization. Tool annotations, a prompt instruction and a UI-hidden write button are insufficient.

### Investigation read profile

| Integration | Minimum starting permissions | Allowed operations and resource restrictions |
| --- | --- | --- |
| Jira via Rovo | `read:jira:agent-interface`, `search:jira:agent-interface`; Browse Projects on approved projects, respecting issue security/comment visibility | `getJiraIssue`, `searchJiraIssuesUsingJql`; approved metadata tools only when needed. Restrict projects and issue IDs in trusted policy. No write tools on this read route; shared principal write scopes belong to the effects route. No delete/manage grant. |
| Confluence via Rovo | `read:confluence:agent-interface`, `search:confluence:agent-interface`; View content on approved spaces and permitted restricted content | `searchConfluence`, `getConfluenceContent`, `listConfluenceContent`, `listConfluenceComments`; bounded children/attachments only when their access is proven. No page/comment authoring on this read route; governed authoring uses the same principal through the effects owner. |
| Slack MCP | Start with user-token `search:read.public` and `channels:history` for approved public-channel search/thread reads | Add `channels:read` only for required membership/channel metadata. Private channels need separately approved `search:read.private`, `groups:history` and any necessary `groups:read`. Do not grant personal-DM/multi-party-DM search by default. |
| GitHub read App | Repository Metadata: read; Contents: read; Issues: read; Pull requests: read; Checks: read; Commit statuses: read. Actions: read only if CI run/log inspection is required | Explicit repository installation allowlist; file/commit/issue/PR/review/check reads. Enable `--read-only` and exact approved tools; no all/default-toolset assumption. No organization administration, workflow dispatch or repository writes. |
| VictoriaMetrics | Read/query access to the configured tenant through its gateway, with only required API paths | Bounded metric queries, approved labels/series metadata and health evidence. Exclude ingestion, deletion, configuration changes, cross-tenant selection and unrestricted exports. |
| Grafana, conditional | `dashboards:read`, necessary `folders:read`, `datasources:read`, `datasources:query`, scoped to approved UIDs where the edition supports this | Approved dashboard reads and bounded PromQL/LogQL/trace queries for actual data sources. Disable writes, admin, generic API, raw SQL, assistant delegation and render/export paths unless separately qualified. |
| Kubernetes through site adapter | Namespace-scoped `get`, `list`, `watch` only for approved workload/events resources; `get` on `pods/log` when authorized | No Secrets, `pods/exec`, attach, port-forward, proxy, service-account token minting, impersonation, RBAC or workload mutation. Node/metrics access requires a separate explicit resource grant. |
| Slurm / hosts / GPU / network / storage | Native read role or constrained collector identity for named targets | Inventory, job status, metrics and bounded logs. Active profiling, benchmarks, job submission/cancel, configuration changes and raw shell remain separate action capabilities. |

Rovo tool names above come from the current [supported-tool catalog](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/). The trusted adapter's upstream `tools=all` discovery does not expose all tools to the agent or grant their scopes. Freeze exact names, schemas and allowed operations; if dynamic `executeRead` is selected later, validate the inner tool name and arguments as well as the wrapper. Do not enable cross-product Rovo Search, Teamwork Graph, delete or manage permission groups just to satisfy a broad search request.

Confluence's default Viewer role can include commenting. For a purpose-scoped read credential, request only read/search where supported. The shared principal also holds the approved authoring permissions; verify effective space/page restrictions and enforce the read route independently. [Confluence roles](https://support.atlassian.com/confluence-cloud/docs/what-are-confluences-roles/)

Slack scope granularity does not enforce the application's approved-channel list: public search can cover public channels beyond the user's joined channels. Constrain queries and validate every returned channel. File search/read (`search:read.files`, `files:read`) and user lookup are disabled unless needed. Do not grant `chat:write` to the MCP user token. The **bot** retains [Slack entry point](channels-and-public-api.md#slack-entry-point)'s `app_mentions:read`, `im:history` and `chat:write` for its own intake/replies; bot DMs are not permission to search users' private DMs. [Slack public search scope](https://docs.slack.dev/reference/scopes/search.read.public/), [history scope](https://docs.slack.dev/reference/scopes/channels.history/), [MCP scopes](https://docs.slack.dev/ai/slack-mcp-server/)

GitHub permissions must match the API methods exercised by the pinned tools, including GraphQL paths; the table is the starting functional grant set, not proof that every tool works. CI logs may contain secrets and remain governed evidence. The separate publisher may require Contents: write and Pull requests: write on approved repositories; that credential is absent from the read MCP. No workflow-file modification, merge-policy bypass, repository administration or new security-data access is implied. [GitHub App permission mapping](https://docs.github.com/en/rest/authentication/permissions-required-for-github-apps)

VictoriaMetrics' official server exposes a broad read API surface. Pin its tool subset and backend gateway route; a default tenant argument is not tenant isolation. Keep header passthrough disabled and never let a tool choose upstream authorization headers. Use the existing [vmauth](https://docs.victoriametrics.com/vmauth/) or equivalent qualified gateway to bind the principal to approved read paths/tenant, with query time, series, byte and concurrency bounds. For Cloud deployments, select a read-only deployment token or a separately qualified hosted-MCP API-key profile; these credentials have different scopes. [VictoriaMetrics MCP](https://github.com/VictoriaMetrics/mcp-victoriametrics), [Cloud access tokens](https://docs.victoriametrics.com/victoriametrics-cloud/deployments/access-tokens/)

Grafana's `--disable-write` is defense in depth, not the source authorization boundary. A service account token inherits that account's permissions; custom RBAC availability depends on the edition. If Viewer access is broader than the approved corpus, use an isolated organization/data source or keep the adapter disabled until an enforceable route exists. Dashboard visibility does not establish data-source query isolation. Grafana Cloud direct telemetry uses Cloud Access Policies rather than assuming a Grafana API token is sufficient. [Grafana service accounts](https://grafana.com/docs/grafana/latest/administration/service-accounts/), [data-source permissions](https://grafana.com/docs/grafana/latest/administration/data-source-management/)

For a Nebius deployment, use the credential and read role accepted by the specific cloud or observability API; do not replace a documented service-specific static read key with a generic IAM token by trial and error. No tenant-wide admin/IAM-write or audit-log permission is added. Project/region/target grants and their current role names remain private deployment qualification inputs. [Service-account authentication](https://docs.nebius.com/iam/service-accounts/authentication), [metrics access](https://docs.nebius.com/observability/metrics/prometheus), [Kubernetes RBAC](https://kubernetes.io/docs/reference/access-authn-authz/rbac/)

### Jira writer profile

The investigator produces a typed proposal; Temporal and the Jira writer own execution. Writes are normal product behavior within the preauthorized case policy, not a reason to request a human confirmation for every comment. Consequential, out-of-scope or materially changed actions still follow [Effect identities and the authorization commit point](workflows-and-effects.md#effect-identities-and-the-authorization-commit-point)/[Approval and merge contract](security-and-governance.md#approval-and-merge-contract).

| Operation | Source permission in approved project | Application boundary |
| --- | --- | --- |
| Read issue and reconcile outcome | Browse Projects plus issue-security/comment visibility | Only bound cases and explicitly authorized context; current issue state and remote receipts. |
| Create the case ticket | Create Issues | Fixed project/type, approved required fields, stable case correlation; default reporter is service identity. |
| Add findings or status comment | Add Comments | Existing case issue, audience-clean payload and deterministic visibility; append-only by default. |
| Update the case ticket | Edit Issues | Only configured fields on agent-owned/bound cases; no arbitrary field map. |
| Move to configured state | Transition Issues, plus any workflow/resolve/close conditions actually required | Allowlisted transition from verified current state; resolution follows independent verification. |
| Assign issue, change reporter, attach data, edit/delete comments, delete issue, administer project | Not granted by default | Add only for an implemented explicit requirement and its separate acceptance profile. |

Generation-sensitive ticket updates use the stable case fence shared with [explicit reopening](workflows-and-effects.md#explicit-reopening-across-generations). Reconcile submitted or unknown predecessor updates before admitting a successor; suppress obsolete unsubmitted updates with durable receipts in the admission transaction. Historical comments/notifications retain their original generation and cannot change the successor projection. X-39 qualifies this dispatch/admission race through the selected writer.

**Selected MCP scope profile:** `read:jira:agent-interface`, `search:jira:agent-interface` and `write:jira:agent-interface`, plus the corresponding Confluence groups for approved authoring. Coarse provider scope groups are a ceiling; the gateway admits exact tools and typed intents only. Jira maps create/edit/comment/transition to reviewed Rovo tools. Confluence maps create/update/comment to approved spaces/parents/pages with upstream version protection. See [Atlassian agent-facing writes](administration-and-connections.md#atlassian-agent-facing-writes) for target, correlation, version and authoritative-reconciliation requirements. [Supported tools](https://developer.atlassian.com/cloud/rovo-mcp/guides/supported-tools/)

Deny delete, permission/administration, reporter/assignment/worklog changes and unrelated tools in the initial grant. The shared principal has the combined approved read/write rights; use narrower purpose credentials where supported and keep writer operations inaccessible from investigator read profiles. Missing conditional update, correlation or authoritative readback disables the operation. There is no agent-facing REST fallback.

**Jira Service Management is a distinct qualification profile.** Bind request type, product/license eligibility and comment visibility. Never convert an internal note to public on permission failure. Generic Jira MCP support does not establish JSM request-specific semantics; keep unsupported operations disabled until the exact MCP adapter is qualified.

### Source acquisition versus caller authority

The read MCP scopes above cover live tools, not a complete indexer. Each REST connector must list exact content, attachment, child/comment, permission, identity-mapping and deletion/reconciliation endpoints and their read scopes. Refuse source enrollment when those APIs cannot establish [Source collection, normalization and coverage](knowledge-retrieval-and-memory.md#source-collection-normalization-and-coverage)'s current effective ACLs; do not grant organization admin just to obtain a complete corpus. Atlassian acquisition uses the same service principal, with separately scoped credentials where supported; serving remains narrowed to current requester/case/audience rights. Keep the endpoint/scope manifest and revocation freshness proof with `sourceCapabilityProfilesRef`.

## Credential lifecycle, failure behavior and operations

Store client secrets, App private keys, API keys and refresh tokens only in approved Kubernetes Secrets by default ([Kubernetes Secrets and credential lifecycle](packaging-configuration-and-deployment.md#kubernetes-secrets-and-credential-lifecycle)). Keep only binding IDs, secret-version references, principal/tenant/site IDs, scope fingerprints, expiry and status in PostgreSQL. Access tokens may live in bounded memory of the trusted integration workload. No token appears in model-visible configuration, prompts, tool arguments, logs, Redis, Temporal history, Git or task artifacts.

1. **Enroll:** integration owner registers the approved endpoint, identity, resources, grant type, scopes, tool/schema fingerprints, secret reference, expiry policy and data-handling terms. Verify both an allowed read and a denied resource/operation before promotion. Administrative creation/grant privileges never become runtime privileges.
2. **Authorize a call:** validate current task capability, source identity mapping, entitlement and destination. The adapter injects credentials and trusted tenant/cloud/repository bindings. Workers cannot select a credential, overwrite authorization headers or use the broker to export a token.
3. **Renew:** use the documented grant per binding. Client-credentials and GitHub installation tokens are minted again; delegated OAuth may rotate refresh tokens. Serialize renewal per credential binding across replicas using protected coordination and version conflict detection on the owning Secret. Before takeover prove the previous writer and external refresh request quiescent; lease expiry alone is insufficient. Redis is not the renewal lock or credential store. Record new rotating credentials durably before retiring the previous usable version; a lost refresh response can require reconnection rather than blind replay. [Slack token rotation](https://docs.slack.dev/authentication/using-token-rotation/)
4. **Rotate:** for non-refreshable service/API keys, create an authorized replacement, stage a new immutable Secret generation, validate its same-or-narrower scope, CAS-promote against current connection/authorization/credential generations and retire the old credential under the operator's rotation policy. Expiry alerts identify the binding and owner, never the secret. Administrative replacement authority stays outside the model.
5. **Revoke:** disable the binding immediately, fence new calls, invalidate relevant authorization generations, stop or rebuild contaminated agent context and suppress now-ineligible output. Track upstream revocation separately from local disablement. Do not claim an already submitted remote request was undone.
6. **Recover:** `401` permits at most one coordinated supported renewal and one safe read retry within the original deadline; `403` is denial, not a request to add scopes. `429` honors provider cooldowns. Persist no interactive login loop in a background workflow. Revoked/invalid grants become `reconnect_required`; required live checks block, and permitted historical evidence is labeled with its age. Ambiguous writes enter reconciliation and never retry merely because a new token exists.

CredentialConnection has the explicit states in the [domain schema](../schemas/domain.schema.json), including pending, active, renewing, reconnect_required, disconnected and revoked. The [administrator connection contract](administration-and-connections.md#credential-generations-renewal-and-disconnect) owns staging, promotion, ambiguous refresh, disconnect races and write-only ingestion. Renewal does not authorize a new task or extend an expired task grant. Avoid multiple identity types for one binding; changing mode is a reviewed replacement, not a fallback ladder.

Private stdio servers run as pinned non-root integration workloads with only their own secret mounts and permitted upstream egress. Internal protected MCP endpoints require caller authentication, TLS and isolation; a private network is not authentication. Approved public upstreams such as Nebius documentation use explicit none authentication: no credential lookup, cookies or authorization header. Internal gateway authentication remains mandatory. Validate resource/issuer discovery and redirects against approved destinations, including DNS/IP resolution to prevent SSRF. External server requests for sampling, elicitation, filesystem roots or broader scopes are denied unless explicitly qualified; vendor MCP must not create an unqualified model/reasoning or credential-consent path. The explicitly selected Tavily Research tool is a separately qualified generated-synthesis capability under [public-web research](public-web-research.md); it never samples AEP models or controls AEP actions.

Monitor tool success/denial, query cost, latency, throttling, coverage, schema drift, credential expiry and refresh failures by bounded integration/profile labels. Audit the request/case, acting principal, upstream binding, allowed scope, tool revision, target and outcome without content or tokens. Hosted MCP code cannot generally be pinned by the customer: record endpoint/catalog schema hashes and observed server metadata, run canary contract checks, and disable affected tools on unapproved semantic changes. Treat availability and a successful `tools/list` as insufficient proof of authorization or safe behavior.

## Alternatives and revisit conditions

| Option | Advantages | Costs / limits | Decision |
| --- | --- | --- | --- |
| specification REST-first live reads | Predictable explicit APIs; fewer MCP compatibility dependencies | Rebuild vendor tool/search behavior and maintain more custom mappings | Keep for background ingestion/ACLs and reviewed non-Atlassian capabilities; agent-facing Atlassian remains MCP-only. |
| Vendor-first live MCP + governed adapters + domain-owned effects | Reuse vendor tools while preserving policy, source ACLs and effect guarantees | Multiple credential types, hosted drift and conformance work | Selected; each source earns enablement through [MCP authentication, permissions and effects qualification](qualification-and-delivery.md#mcp-authentication-permissions-and-effects-qualification). |
| API-only minimal initial deployment | Smallest unattended surface; Slack bot/Jira case flow can ship before optional live search | Less native live-search coverage | Only non-Atlassian API paths may use this profile; the Jira case flow requires qualified MCP effects. |
| One service account and OAuth flow for every vendor | Superficially simple configuration | Unsupported grant assumptions, broad compromise impact and confused-deputy risk | Rejected. Shared display name is not shared authority. |
| Direct vendor write tools in the agent runtime | Fewer adapter steps | Bypasses ledger, argument/state binding, audience and independent verification | Rejected. Use the selected qualified MCP transport only inside the existing effect gateway. |
| General community MCP collection or new shared MCP platform | Potential wider coverage | More privileged code, supply-chain and operational ownership | Deferred until a named source/capability cannot be met by the selected vendor or site path. |

## Binding tools to agent roles

Resolve each catalog tool profile to one active qualified integration route and an **exact** discovered tool/schema allowlist. Logical profile names below are application contracts, not vendor tool names. Bind resource scope, principal entitlement, audience, query/time/output budgets and credential mediation at the gateway; hiding tools in prompts is insufficient. Preserve all [Identity and authentication decision](integrations-and-credentials.md#identity-and-authentication-decision) vendor identity and permission rules.

| Role profile | MCP / owned boundary | Allowed capability and exclusion |
| --- | --- | --- |
| `knowledge` | Existing `support-knowledge-mcp` | [Canonical knowledge tool catalog](integrations-and-credentials.md#canonical-knowledge-tool-catalog) authorized retrieval; no memory/source publication. |
| `diagnostics` | Existing `support-diagnostics-mcp` → site gateway/connectors | Registered passive Kubernetes/Slurm/host/GPU/network/storage observations. Active tests are proposals to the action domain. |
| `telemetry` | Official Grafana MCP for configured Grafana sources; registered direct VictoriaMetrics/vendor MCP for native sources | Exact query tools and tenant/resource/time limits; no dashboard/admin writes. |
| `source-read` / `repository-read` | Governed Rovo/GitHub/qualified Slack routes; local immutable repository reader where appropriate | Explicit source/project/repository/document entitlement. Slack stays conditional on its distinct delegated grants. |
| `documentation` | Allowlisted official-documentation MCP or application documentation adapter | Version-scoped public vendor references; no unrestricted URL fetch. Public-doc absence does not enable internal-source disclosure. |
| `public-web` / `public-web-research` | C-24 trusted adapter to Tavily remote MCP | Public-only bounded retrieval; Research uses the existing effects owner, exact policy grant and reservation. No unrestricted fetch or provider-hosted fallback. |
| `sandbox-files` / `sandbox-tests` | Admitted local supervised execution profile | Isolated task files and bounded test processes; no target production access, publication credentials or free network egress. |
| `agent-control` | Thin `support-agent-control-mcp` facade over existing command/task APIs | Propose and observe bounded children; no Kubernetes/Temporal/admin access. |

The control facade is a small additional protocol adapter because the agent needs a callable controlled delegation capability. It shares the existing trusted API/domain implementation; it is not a new database, Deployment requirement, planner or task queue. It follows the same independently qualified MCP profile as other internal services. Its application-defined tools are:

| Tool | Contract |
| --- | --- |
| `request_specialists` | Submit one bounded batch with stable request key and questions/evidence/allowed-role proposals. Persist the request/outbox; return receipt/status. Only Temporal admission creates child allocations. |
| `get_specialist_results` | Read current authorized child status/results for the authenticated parent/root; cursor and output bounds. Normal continuations carry result refs, so tight polling is unnecessary. |
| `cancel_specialist` | Request cancellation of an owned ordinary child with reason; immediate delegated-authority revocation and durable command. Cannot cancel required independent review to bypass a workflow gate. |

The server derives tenant, parent/root, epoch and authority from the task binding. Role paths, model/provider, arbitrary prompts/config files, endpoints, credential selectors and Kubernetes specs are not model-controlled inputs. Model text supplies the bounded question, not executable instructions to the controller. Client-selected evidence IDs are reauthorized before child context assembly and before parent result materialization.

The adapter is required for application-managed model-requested delegation, but not for a leaf specialist or single-agent knowledge answer. Tool-usage and MCP catalog drift tests cover missing required tools, added write tools, unknown schemas, tool renames, revoked scopes and confused-deputy attempts. Fail startup or deny that operation; never synthesize a guessed vendor tool name.

## Telemetry query policy

[Observability](observability.md#diagnostic-mcp-queries) defines the canonical agent → trusted gateway → qualified MCP → authorized source path. Attach `TelemetryQueryPolicy` to the existing `IntegrationProfile`: exact sources/data-source UIDs, signal set, selector/query profile, time/step/series/scan/cost/result/concurrency/deadline bounds and `fallback=none`. Resolve these against the existing source grants. Policy limits may tighten but never exceed task/integration limits. If the backend cannot enforce a bound, use a qualified conservative template/admission bound or disable that capability; do not merely promise to truncate after an unbounded scan.

For telemetry-derived `DiagnosticObservation`, require `telemetry_context` with the query binding and digest, signal, sample/expected sample counts where meaningful, sampling ratio or unknown, truncation and known gaps. Existing source revision, tool version, interval, units, population, quality, effect classification and protected evidence remain authoritative. Typed `quality` records `empty`, `denied` or `missing_collection` with a null value rather than a fabricated zero; empty telemetry has zero observed samples without truncation. Truncated results cannot claim complete coverage or emptiness. This is an extension of the existing observation, not a parallel evidence model. Empty, stale, partial, sampled and unavailable results cannot prove absence without sufficient coverage. A denied receipt contains only policy-permitted metadata, never fetched source payloads.

Provisioning credentials and product export credentials are never mounted into investigator-facing MCP. Grafana provisioning belongs only to the declared lifecycle workflow. A source capability selects one registered route; source denial, schema drift or failure never triggers alternate credentials, data sources or native-route fallback.

## Capability administration extension

See the [capability contract](capability-registration-and-configuration.md) for typed admitted definitions, administrator-only configuration APIs, credential-bound fixed probes, Git review publishers, ordered lifecycle activation and current revocation fences. These reuse this component’s existing authority and credential/recovery rules. Agent-facing tools never include administration operations.

## Memory MCP profiles

| Surface | Tool | Input and result |
| --- | --- | --- |
| `support-memory-read` | `search_memory` | `SearchRequest` → `EvidencePack` v4; scope plus optional case correlation. |
| `support-memory-read` | `get_memory` | `MemoryFetchRequest`: ID and optional exact revision → eligible `Memory` with current lineage/denial checks. |
| `support-memory-read` | `query_memory_relationships` | `GraphQuery` → `GraphResult`; one hop default, two maximum. |
| `support-memory-submit` | `submit_memory_candidate` | `MemorySubmissionToolInput`: transport idempotency key plus candidate → durable `MemoryIngestionReceipt`. |
| `support-memory-submit` | `get_ingestion_status` | `MemoryResourceRequest` → sanitized receipt under contributor/receipt-owner rights. |

Adapters are packaged together but run with separate identities, credential bindings, resource audiences, quotas and deployment profiles. The registered audience is the exact configured MCP resource URI, independently validated at execution; discovery filtering and `readOnlyHint` confer no authorization. `capabilities.json.memory_interfaces` owns exact tool/schema/operation mappings. Ordinary role grants include memory-read only; submission requires an explicit contributor enrollment. The example audience URIs are deployment placeholders, not reachable services.

Both adapters and direct APIs invoke the same Memory policy. Tenant and principal are server-derived; scope selectors only narrow current grants. `submit_memory_candidate` maps its idempotency key to the internal HTTP header and returns the committed admission receipt. Acceptance is not publication or verification. Receipt polling remains independently authorized after content denial. Extraction, independent verification, canonical publication, correction and deletion stay behind trusted internal/governance workflows, never the contributor tool catalog.

`EvidenceAuthorizationRequest`/`EvidenceAuthorizationDecision` define private owner-check APIs for Application, Knowledge and Memory. mTLS identifies the caller; a server-issued scope binding supplies delegated principal, tenant and allowed audience. Each owner validates exact references and complete dependency closure, serializes the current decision with its denial boundary, and returns a nonreusable decision bound to request digest, purpose, audience, authorization epoch and recovery generation. Final materialization obtains fresh owner decisions. Missing, denied or unavailable decisions omit dependent content; they never widen access.

## Task-only target access

The [task permission owner](task-permissions-and-sandboxing.md) intersects upstream
identity ceilings with current task/action and source/audience rights. Separate
IAM provisioning and cleanup executors use exact approved deltas and task-owned
IDs. Agents cannot select credentials, grant their own permissions or obtain raw
cloud/kube tokens. Additional grants are task-exclusive; reused existing grants
are never removed by task cleanup. Unknown visibility or provisioning outcomes
require reconciliation, never implicit elevated access.

## SDK coordinator and workspace credential boundary

C-21 receives task-scoped model-data, task-control mTLS and admitted MCP credentials. Every use resolves the current task epoch and coordinator instance/incarnation/lease revision; path/body claims cannot select another tenant or task. Credential renewal/rotation preserves the current coordinator ownership generation; expired or superseded credential generations reject at their audience. Coordinator replacement, cancellation or ownership revocation fences the old lease and all derived audiences. C-33 receives none of these credentials or control sockets. Its platform identity is a controller-observed workspace/Pod/containment binding, never a bearer grant. Workspace helpers run only through C-20 under exact parent-operation phase derivation or a separate launch purpose. Checkpoint provenance records both identities but grants neither after recovery. Upstream provider/vendor secrets remain in their existing gateway workloads.

## Application project boundary

Apply [tenant/project ownership](tenancy-and-projects.md) at this subsystem's entry, durable writes, async retries and publication. `application_project_id` is distinct from provider target project IDs. Bind project-owned data, credentials, evidence, memory, cache and execution through explicit ownership or immutable Binding; no project fallback or cross-project sharing. Tenant governance records remain tenant-scoped. Current tenant/project denials and authorization revisions fence reads and dispatch; recovery preserves unresolved effects and reservations. Shared software definitions and infrastructure convey no content permission. Runtime qualification remains not-run.

## Nebius IAM workload authentication

For Nebius IAM-authenticated APIs, use the selected
[workload identity contract](nebius-workload-identity.md). Trusted executors use
explicit Python SDK federated credentials for eligible external OIDC identities;
native Nebius VMs use attached identity. Preserve exact project/purpose mapping,
separate upstream permits and current application authority. Internal workload or
task tokens are not Nebius access tokens. External site connectors need this trust
only when they actually call Nebius IAM APIs.

The `site` / `nebius-iam-v1` read adapter resolves an exact private
`workload_identity_binding_id` with empty `secret_refs`; it cannot choose an
effect/provisioning identity. Other consumers use their separately authorized
purpose binding. Human SSO, S3, Token Factory, SaaS OAuth and telemetry profiles
keep their own authentication contracts. No Nebius CLI or authorized-key fallback
is selected, and a successful exchange alone never authorizes an operation.

## Distributed Run and extension alignment

Hosted extensions inherit definitions, never credentials across projects. MCP package execution uses isolated integration workloads. Every endpoint probe and redirect rechecks destination policy and current project bindings; installation permission cannot create credential authority.

See [distributed Runs](distributed-agent-runs.md) and [hosted extensions](hosted-extensions.md) for the complete guarded transitions and acceptance obligations.

## Native protocol mediation

[Git/registry delivery](git-repositories-and-artifact-registries.md) uses explicit
native protocol profiles under C-24, with the same project credential/generation and
endpoint controls. Git fetch/push and OCI/Helm operations do not fabricate MCP
servers. Hosting API features remain provider-specific capabilities. Agents and
builds never receive upstream authentication material; the trusted fetch owner
stages admitted inputs and the effects owner publishes approved immutable outputs.

## Workspace onboarding and uploaded stdio — edition 1.38

[Workspace tools](workspace-tools-and-sandboxes.md#mcp-connection-and-capability-boundary)
composes connection consent with narrower per-agent assignments; connection ownership
and protected custody stay here. Personal connections do not transfer with workspace
membership. Reviewed vendor stdio adapters remain trusted integration workloads;
tenant-uploaded stdio code uses separately qualified untrusted containment and mediated
operations without raw upstream secrets. A missing safe broker makes that package
unsupported. The MCP2026-07-28 profile, disabled unqualified roots/sampling/elicitation,
SSRF controls and remote-effect reconciliation remain unchanged.

## Current contract completion

The [2026-11-25 completed contract](smtp-email.md) defines the selected interfaces, authority, failure behavior and exact qualification cases for this owner. The active machine contracts and this linked behavior apply to implementation; historical research records retain their original evidence dates. Runtime qualification remains not-run.
