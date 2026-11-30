# Prompt-prefix caching: provider evidence

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

21 November 2026. Current official documentation checked for the edition 1.39
[selected contract](../behavior/prompt-prefix-caching.md). This is documentation
evidence, not a provider benchmark or proof of deployed support.

## Source coverage

Local evidence includes the main design, model administration, context compiler,
closed domain schemas, API projections, usage receipts and delivery gates. The
public application root was empty at inspection. The existing design package has
no Git root or managed spec pair; its established in-place documents remain the
destination. No unresolved organizational question required internal messaging.

OpenAI documentation was retrieved through its official documentation tool. The
Nebius documentation corpus lacked Token Factory caching details, so its separate
official documentation was retrieved through Tavily. Claude and Google official
pages were read through Tavily. No community evidence, credentials or live model
calls were used. Exact API versions, models and prices must be pinned again at
release qualification; support cannot be inferred from an SDK-compatible URL.

## Decisive findings

| Source | Vendor-documented behavior | Design consequence |
| --- | --- | --- |
| [Token Factory cached tokens](https://docs.tokenfactory.nebius.com/cached-tokens) | Implicit caching on Serverless and Dedicated Endpoints; no keys, TTL or explicit caching controls. Hits/retention are best-effort. Serverless cache is shared within a model across customers; dedicated cache is customer-isolated. Dedicated billing stays per GPU-hour. Responses reports cached input within total input. | Show provider-managed automatic only; separate data-isolation policy from application scope keys. Measure latency/throughput separately from hourly cost. |
| [OpenAI prompt caching](https://developers.openai.com/api/docs/guides/prompt-caching) | Current GPT-5.6+ supports implicit/explicit modes and 30-minute/12-hour lifetime settings, with write premiums. Explicit mode without breakpoints bypasses caching. GPT-6.2+ top-level instructions are uncached; initial developer input messages can be cached. Earlier models differ. | Use exact model profiles, immutable instruction placement and a qualified Off option. Default to short automatic reuse; longer lifetimes require measured value. |
| [OpenAI Responses reference](https://developers.openai.com/api/reference/resources/responses/methods/create) | Native cache options are request fields; minimum cache lifetime and maximum retention are distinct concepts. | Bind permitted fields in the signed request and do not treat TTL as a deletion deadline. |
| [Claude prompt caching](https://platform.claude.com/docs/en/build-with-claude/prompt-caching) | Messages requires opt-in `cache_control`; top-level automatic placement advances with conversation. Five-minute and one-hour options; model-specific minimums. Writes/read counters differ from uncached `input_tokens`. Native cache scope is organization/workspace dependent. | Use native Messages adapter and additive input normalization. Display only qualified options; preserve content-block boundaries. |
| [Gemini generateContent caching](https://aistudio.google.com/docs/caching?generate-content=true) | Implicit caching is automatic for Gemini 2.5+ with model-specific minimums. Explicit cache objects are limited to supported Gemini 2.5/3 models and have storage-duration charges; Gemini 4 uses implicit caching. Explicit cache requests do not also get implicit caching for extra input. | Start implicit. Defer explicit object lifecycle and do not claim universal explicit support. Pin native API usage mapping. |
| [Gemini Interactions caching](https://aistudio.google.com/docs/caching) | Interactions supports implicit caching only and has its own usage fields. | No API-family substitution or shared field assumptions. Native generateContent is the conditional initial AEP target. |

OpenAI documents current write multipliers of 1.25× for 30 minutes and 2.5× for
12 hours. Claude documents 1.25× for five minutes and 2× for one hour. Read rates
vary by model. These are total input write rates, not additive surcharges; the
runtime price catalog, not this dated paragraph, owns actual settlement.
[OpenAI accounting](https://developers.openai.com/api/docs/guides/prompt-caching#monitor-cache-performance),
[Claude pricing](https://platform.claude.com/docs/en/build-with-claude/prompt-caching#pricing).

## Mechanics and limitations

Prefix caching reuses intermediate computation for an exact rendered prefix. It
does not return a stored answer, make a prompt authoritative, remove its context
tokens or establish durable application history. Text, tool order, message/block
boundaries, serializer/model settings and revisions can affect eligibility.
Preserve approved history and append turns, but rebuild when current authorization,
freshness, coherent protocol groups or mandatory context require it.

Small repeated prefixes can fall below minimums. Concurrent initial calls can
miss; long responses and tool gaps can consume the reuse window. Routing, load,
eviction and service changes can prevent hits. A short or infrequent workload can
pay write premiums without enough reads. Provider reports, representative task
quality and cost per accepted task are the evidence, not textual similarity.

## Alternatives and decision

| Option | Benefit | Cost/risk | Disposition |
| --- | --- | --- | --- |
| Provider defaults with no application design | Smallest implementation | Unstable prefixes, hidden configuration, missing accounting/isolation explanation | Insufficient for the requested user control and governed platform. |
| Stable compiler plus qualified automatic/bypass presets | Reuses existing owners; visible bounded choices; measurable economics | Per-provider qualification and normalized receipts | Selected. |
| Explicit breakpoints/resource caches/prewarming | Can target unusually large reused material | More state/retention/billing/lifecycle and native compatibility work | Deferred until a measured workload justifies a separate contract. |
| Redis response/transcript cache | Could avoid some calls entirely | Different correctness, privacy, freshness and output semantics | Not a replacement; existing application cache owner remains separate. |

The application/AI stack and agent topology are fixed. Agent-specific and system
design reviews classified this change as deterministic control, preserving signed
requests, current authorization, canonical history and existing budgets. Remaining
uncertainty concerns the exact deployed provider/model profile, measured performance
and native Claude/Gemini extensions. It does not justify automatic activation.
