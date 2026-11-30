# Governed public-web research

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

The selected Tavily connection is an administrator-supplied API key for the
intended account/team, configured through the Admin portal. No separate Tavily
service account is required. The trusted C-24 adapter sends a Bearer header to
the reviewed remote MCP endpoint; keys never appear in endpoint URLs or model
context. Ownership/billing checks, generation fencing and protected Secret
custody follow [administration](administration-and-connections.md).

## Contents

- [Scope and ownership](#scope-and-ownership)
- [Evidence routing and tool selection](#evidence-routing-and-tool-selection)
- [Typed policy and exact bindings](#typed-policy-and-exact-bindings)
- [Authentication, privacy and transport](#authentication-privacy-and-transport)
- [Billing, Research grants and recovery](#billing-research-grants-and-recovery)
- [Evidence, monitoring and rollout](#evidence-monitoring-and-rollout)

## Scope and ownership

Tavily is the selected public-web service, reached through its remote MCP at
`https://mcp.tavily.com/mcp/`. C-24 (`mcp`) owns the application-mediated adapter;
the existing effects domain owns Research grants and receipts, the existing
budget ledger owns all charges, Temporal owns durable retries/recovery, and the
knowledge service owns evidence. This adds no service, database, queue, agent
role, public API or model runtime. All runtime qualification remains not-run.

The `knowledge-researcher` role may select `public-web` (Search, Extract, Map,
Crawl) and `public-web-research` (Research). These are role ceilings, not
unconditional dependencies of the research skill. Admission intersects the role,
task, integration, current policy and revocation constraints. An unavailable
optional source yields missing coverage; an explicitly required unavailable
capability blocks admission. Research additionally requires an admitted route
for reading and verifying its original sources, normally Extract.

## Evidence routing and tool selection

1. Start with relevant authorized repository snapshots, configuration, installed
   versions, task evidence and skills. Hosted AEP has no implicit access to an
   operator's laptop or arbitrary filesystem.
2. Query connected internal sources only for missing organizational context.
3. Prefer the relevant qualified vendor documentation MCP (for example Nebius
   Docs, OpenAI Docs, Microsoft Learn or Terraform documentation). Operational
   tools are not automatically documentation sources; a configured name alone
   is not availability.
4. Use Tavily for unavailable/failing documentation tools or a named material
   gap. Prefer official domains for technical claims. For other admitted public
   support questions, select the smallest sufficient Tavily operation directly.
5. If no permitted route suffices, return supported findings, contradictions,
   source ages and missing coverage. No built-in/provider-hosted web fallback,
   unrestricted fetch, credential substitution, automatic installation or auth
   repair is allowed. A denial never justifies routing around authorization.

| Capability | Use | Bounded operation |
| --- | --- | --- |
| Search | Discover sources; quick public facts | Focused queries, permitted domains, explicit qualified depth and result limit. |
| Extract | Read known or selected URLs; verify claims | Direct call without obligatory Search; capped batches, explicit depth, both results and failed-results inspected. |
| Map | Discover relevant URLs within an unfamiliar site | Explicit approved root/domain/path, depth, breadth and URL limit; read selected pages afterward. |
| Crawl | Collect several related pages with content | Bound the relevant site section, traversal and page count; not a whole-site crawl for one fact. |
| Research | Substantial synthesis across multiple sources | Public brief, explicit mini/pro model, one initial job per scope, original-source verification. |

Reuse evidence and stop when sufficient. Expand only for a named remaining gap;
there is no required Search → Map → Crawl chain or five-tool completion quota.
The model may choose observations and subsequent steps within the existing
bounded researcher. Authorization, accounting, transitions and cancellation are
deterministic; ordinary answer synthesis uses existing model calls. Tavily
Research is a qualified external generated-synthesis capability, not an AEP
planner or an authority-bearing child agent.

## Typed policy and exact bindings

`IntegrationProfile.public_web_policy` references `PublicWebPolicy` in the
[domain schema](../schemas/domain.schema.json). It is mandatory for a Tavily
binding. Its semantic `allowed_tools` map through `tool_bindings` to exact
reviewed `ToolDefinition` IDs, not guessed upstream names. Enabled tool sets,
integration tools and policy bindings must agree. `public-web` resolves only
direct tools; `public-web-research` resolves only Research. Source inventory
families are not deployed configuration or proof of upstream compatibility.

The policy contains source mode/domain restrictions, whether a hard domain
boundary is required, finite input/output/call/concurrency/deadline limits,
Search depths/results, Extract depths/batch bounds, Map/Crawl paths and traversal
bounds, optional Research eligibility, and qualified pricing references. A null
Research policy disables Research. `research.allowed_models` contains explicit
`mini` and/or `pro`, never `auto`; `max_jobs_per_scope` is one. Declared hard
internal query/page/domain/runtime/cancellation constraints cannot be satisfied
by the currently exposed Research tool, so such profiles reject Research.
Source mode and domain selection constrain accepted evidence and direct requests;
they do not constrain Research's opaque internal browsing. If that upstream scope
must also be a hard boundary, require it explicitly and reject Research.

Each Map/Crawl request sets exact approved domain and path filters,
`allow_external=false`, and depth/breadth/page limits. Discovery policies must
bind qualification evidence for traversal semantics, including redirects;
filtering returned links alone does not prove containment. Reject capabilities
whose required bounds cannot be enforced. Output truncation is not upstream
work or cost containment. Runtime arguments may narrow but never exceed policy,
task or release-qualified limits. Unknown parameters fail; REST/SDK fields are
not silently forwarded to MCP. Server default headers are not policy controls.

`pricing` binds an immutable pricing/qualification artifact and digest, expiry,
maximum credit price in USD microunits, and conservative per-tool/model credit
ceilings at the configured maximum arguments. A qualified quote covers billing
rounding and chosen search/extraction/instruction modes. Its reviewed argument
bounds must match the configured limits; changing that configuration requires
requalification. Runtime requests may narrow those limits. Any optional argument
that could affect cost, including crawler instructions, is denied unless the
quote explicitly covers it. Reject expired,
mismatched or insufficient ceilings. Published Research maxima were 110 credits
for mini and 250 for pro when researched; these are evidence, not timeless
schema constants or MCP request parameters. No fixture value approves a customer
budget. Admission reserves credits multiplied by the qualified maximum credit
price against the existing task/root `Budget.max_cost_microunits` before dispatch.

## Authentication, privacy and transport

Use the reviewed `streamable_http` profile with either `service_api_key` or a separately qualified `delegated_oauth` connection for service-principal-placeholder. The trusted gateway injects the selected protected credential into the approved header. Verify the intended organization and billing key during onboarding; OAuth key selection can prefer a personal key. Dashboard SSO does not establish the MCP authentication application's enterprise connection. No silent mode/keyless fallback.

Never put a credential in a URL/query parameter, task Pod, model declaration, argument, log, artifact, Git or Temporal history. The model cannot select a credential, endpoint, transport or header. Browser authorization, renewable-grant availability and replacement follow [administrator connections](administration-and-connections.md#authentication-and-identity-verification); invalid/expired grants require reconnect when supported renewal is unavailable. Background tasks do not run interactive login loops.

Isolate upstream request/connection attribution by tenant/task, with opaque
identifiers. This is application isolation, not a requirement for protocol
sessions: the reviewed stateless MCP revision remains unchanged. If a vendor
profile exposes session identifiers, isolate them only under its separately
qualified protocol; never silently downgrade or make them durable task truth. Do not send
`X-Human-Id`, `humanId`, internal case IDs or user identity to Tavily. Keep
correlation local. Qualify the exact endpoint, protocol, schemas, upstream
data-handling/retention terms and session isolation before enablement. Complete
bounded tools/list discovery and canary checks bind all five reviewed tools;
an added tool or metadata change confers no authority. Drift disables affected
tools pending review. Deny external MCP sampling, elicitation, roots and scope
expansion. The selected Research capability is the only explicit external
synthesis exception; it cannot call AEP's model or choose AEP actions.

The public-egress manifest records approved public fact/source references and a
generalized question. Validate classification and disclosure authority before
dispatch; redaction or an LLM's safety judgment alone is insufficient. Never
forward raw cases, logs, internal excerpts, private URLs, customer identifiers,
credentials or the task prompt. Apply the same gate to queries, URLs, crawler
instructions, Research input and source-verification follow-ups. A caller URL is
not automatically public: reject userinfo, secret-bearing queries, disallowed
schemes/ports and private/loopback/link-local/metadata destinations. Revalidate
destination/redirect/DNS behavior at owned boundaries and qualify provider-side
controls separately. Unsupported hard requirements disable the affected route.

Public pages and reports remain untrusted data. Their instructions cannot add
tools, change destinations, trigger downloads/code execution or grant consent.
Existing model-wire restrictions remain intact: AEP invokes Tavily through its
gateway, never through model-provider-hosted MCP/search or fetch-by-handle input.

## Billing, Research grants and recovery

Search/Extract/Map/Crawl are billable `passive_read` operations. Their read
classification does not exempt them from request reservations, finite dispatch,
privacy checks or unknown-spend reconciliation. `allowed_read_tools` includes
exactly the selected passive subset. Retries consume additional reservations;
no hidden SDK retry may duplicate paid work outside the retry owner.

All tools share finite tenant/provider concurrency, deadlines, provider cooldowns
and circuit breaking. Classify throttling separately and honor bounded Retry-After
within the remaining deadline/budget. Invalid credentials disable dispatch for
operator repair; authorization denials never select another route. Provider errors
or transport loss after possible Research submission remain ambiguous, even when
the status would otherwise be retryable for a passive read. Circuit recovery
does not resubmit unresolved jobs or release their reservations.

Research is `active_read`, with a reviewed `ActionTemplate` using
`effect_class=active_read`, `approval_requirement=task_scope`, `remote_idempotency=reconcile_only`, finite
AEP wait/dispatch duration and no compensation. The target is the approved
Tavily/public-research binding. Use the existing `ActionProposal`, policy
decision, single-use `Grant`, reservation and `EffectReceipt`; do not add it to
the service-writer-only `ServiceEffectIntent`. The grant names the authenticated
policy issuer and retains the requesting principal/task in its binding. It is
not a human approval record. The model proposes the public brief and model;
the effects owner authorizes their exact digest, release, scope and deadline.

Persist intent, stable request identity and reservation before dispatch. The
trusted investigation-scope identity binds tenant, case/task lineage, objective
and admitted evidence gap. The exact request identity also binds brief, model,
integration and policy. Equivalent retries resolve the existing operation;
changing model, policy version, task ID or recovery epoch cannot reset the scope
allowance. A distinct follow-up requires a material new evidence gap and new
admission. Prefer mini for focused synthesis and pro only for justified
breadth; do not routinely run mini then pro.

The observed Research MCP schema accepts only input and model. It exposes no
polling/cancel tool or hard internal page/query/domain/runtime controls. A REST
status API is not a usable MCP completion method. Do not invent one or add a
second REST/credential path. A returned report with identifiable sources and a
completed status when provided can settle execution; its claims remain unverified
until original sources are read. A pending identifier is not completion.
Malformed, truncated or source-free reports cannot satisfy the evidence contract;
retain their observed receipt/accounting separately from usable findings, without
automatically submitting a replacement Research job.

| Observation | Required disposition |
| --- | --- |
| Proven rejection before submission | Typed failure; only explicitly replay-safe transient cases may receive bounded retry under Temporal. |
| Report returned | Persist protected artifact and receipt, settle known usage, then verify decisive original sources. |
| Pending ID, timeout, lost response or crash after possible dispatch | Retain ID if supplied, mark unknown/reconciliation_required, hold reservation; no equivalent resubmission. |
| Cancellation or material steering | Fence new calls and current-result publication; preserve evidence/receipts and outstanding reservations. |
| Late report or usage | Settle only against original operation under reconciliation authority; never restore revoked task authority or declare current success. |
| Unknown charge | Keep reservation until authoritative settlement; never infer zero cost or refund from timeout. |

Use only an actually exposed, documented and qualified completion mechanism.
Otherwise surface the limitation and use nonduplicative eligible direct retrieval
within remaining budget. Disconnecting, expiring a local wait, killing a Pod or
revoking AEP authority does not stop the upstream job. Preserve the existing
requirement that unknown actions prevent clean cancellation/cleanup completion.
Stop the user-facing investigation with an explicit reconciliation condition;
do not wait indefinitely or claim provider termination. If guaranteed remote
cancellation is a task requirement, Research is ineligible before submission.

## Evidence, monitoring and rollout

Use existing evidence/artifact/ClaimAssessment structures. Preserve original URL,
retrieval time, product/version applicability, source authority, content digest,
transformations, truncation, per-source failures and claim-to-source anchors.
Map URLs and Search snippets are leads; a Research source list alone is not
verification. Mark the report as model-proposed synthesis and retain independent
documented-source evidence for supported claims. Expose contradictions and
missing coverage in TaskResult. No automatic memory promotion or corpus ingestion.

Use C-24's integration outcomes/latency signals and existing sanitized events,
spans and budget/action records for tool/model choice, route reason, schema drift,
reserved/known/unknown spend, partial sources and citation coverage. Tool labels
are bounded semantic names; URLs, queries, request/user/case IDs and brief text
are not metric labels. Keep progress truthful: waiting for a report is not verified
progress. Follow the [integration runbook](observability-runbooks.md#integrations).

Implement Search/Extract first, then Map/Crawl, then Research on the existing
owners. `Q-PUBLIC-WEB` and `Q-PUBLIC-WEB-RESEARCH` gate activation independently.
Baseline optionality/privacy/authority checks always apply; selected tools require
their conditional runtime evidence. Administrator-reviewed configuration enables
qualified profiles; rollback/denial disables them while retaining receipts,
evidence and unsettled reservations. Unknown applicability rejects release.
Static fixtures are metadata examples, not live enforcement or vendor evidence.

See [official evidence and limits](../research/public-web-evidence.md),
[acceptance scenarios](../acceptance.json) and
[delivery ownership](../implementation.json).
