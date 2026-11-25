# Identity, client contracts and shared context bounds

Active design revision 2026-11-25, based on Edition 1.41. Design-only; all runtime qualification is not-run.

## Identity compare-and-set

OAuthAttempt captures expected connection, authorization and nullable credential
generation at enrollment start. Completion updates only if all remain current;
an older callback cannot overwrite newly enrolled/refreshed credentials.
Generation conflicts retain the newer active connection and record sanitized
failure. Tokens and authorization codes remain in protected custody, not logs,
application database examples or artifacts.

## Browser release identity

SessionView returns ContractIdentity: release, API schema, runtime event schema
and UI contract digests. Every authenticated browser mutation carries
X-AEP-Contract-Identity, the digest of that canonical record. Mismatch fails
before effects and asks the user to reload. Unknown event/schema versions fail
closed; UI permission projections never replace server authority. This is one
canonical contract path with no compatibility shim or bypass header.

## Shared retrieval admission

The trusted coordinator creates one ContextAssemblyAdmission with current
tenant/project/scope, owner, tokenizer, absolute deadline(max3000ms), cumulative
token ceiling(max3000) and finite work allowance. Knowledge/Memory branches and
retries use suballocations of the same allowance; neither a new request nor a
retry resets the deadline or remaining work. Service-side owner lookup verifies
every allocation. Public search/graph requests supply null, never caller-minted
allocations.

All five knowledge tools have owned types and authority: search_knowledge uses
SearchRequest; get_related_evidence and find_resolution_paths use GraphQuery;
get_source_excerpt uses SourceExcerptRequest/Result; get_case_history uses
CaseHistoryRequest/Result. Exact task/coordinator epoch and current source/case
rights govern the internal service routes. No arbitrary blob URL, cross-case
existence leakage or recovered stale grant is accepted.

Return only timely authorized evidence after exact tokenizer accounting.
ContextBundle.elapsed_ms is an observation and may exceed3000 when cancellation
or cleanup runs late; outcome deadline_exceeded and limitations report this.
Exclude late evidence and keep the independently enforced admission deadline.
Do not reject truthful timing or reset the clock to make a test pass.

## Contract and qualification mapping

The [domain schema](../schemas/domain.schema.json), [OpenAPI](../openapi.json), [protocols](../protocols.json), [data ownership](../data-model.json) and [permissions](../human-access.json) define the machine-readable boundary.

### Cross-contract correctness

First implementation owner: `W-01`; authoritative component: `api`.

- **CLOSURE-01 — OAuth generation compare-and-set:** Two OAuth enrollments/refresh completions race: commit only matching expected connection, authorization and nullable credential generation; old callback never overwrites newer credentials. Failure stores no authorization code or token in docs/logs/application database.
- **CLOSURE-02 — Mixed UI/API release:** Session returns release/API/event/UI identity; every authenticated mutation supplies exact identity digest. Mismatched tab/client fails before effect and offers reload, never bypass. Unknown event fields/versions fail closed; no stale UI permission authority.
- **CLOSURE-03 — Shared retrieval deadline:** One owner-issued assembly allocation bounds cumulative Knowledge/Memory branches/retries at 3000 tokens and absolute 3000ms deadline. Public callers cannot mint allocation. Late result excluded; observed elapsed may exceed 3000 with deadline_exceeded rather than invalid response schema.
- **CLOSURE-04 — Five knowledge tools:** search_knowledge, get_related_evidence, find_resolution_paths, get_source_excerpt and get_case_history have exact typed inputs/outputs, service caller bindings and current source/case authorization. Hidden existence and revoked excerpt never leak; shared allocation applies to all five.

All cases are specified in [acceptance](../acceptance.json), assigned exactly once in [implementation](../implementation.json), and remain **not-run**. Current primary-source evidence and alternatives are in the [research register](../research/design-closure-2026-11-25.md).

## Durable retrieval owner

The API owns admission, aggregate reservation and settlement transactions in application_db. Runner obtains one admission per task/epoch/context revision via create_context_assembly, reserves immutable slots via reserve_retrieval_allocation, and never writes that database. Knowledge/Memory verify through get_retrieval_allocation and settle exact observed usage via settle_retrieval_allocation. Parent locking and slot uniqueness prevent concurrent overspend; revoked/canceled/late work cannot release evidence or renew allowances. Unknown usage stays conservatively reserved.
