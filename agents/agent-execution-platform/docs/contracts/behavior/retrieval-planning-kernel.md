# Retrieval planning kernel

The private [retrieval fusion module](../../../src/ai_support/knowledge/retrieval_fusion.py)
implements the [bounded retrieval selection](../../design.md#feat-019-knowledge-retrieval-and-memory)
for already eligible, owner-materialized evidence. It ranks supplied candidates
and selects among supplied complete rendered-prefix measurements. It performs no
retrieval, rendering, token measurement, storage or execution.

Both result types retain `qualified_for_runtime=False`. A candidate's eligibility,
materialization-context digest or tokenizer digest is an input assertion, not
proof of an authenticated producer or current authorization.

## Private API and records

The two pure operations are:

```python
_rank_candidates(profile, candidates, coverage, budget, *,
                 explicit_ids, now, materialization_context_digest) -> RankedBundle
_select_rendered_prefix(bundle, prefixes, *,
                        current_budget, current_materialization_context_digest,
                        expected_tokenizer_digest, now) -> RenderedSelection
```

Records are frozen, slotted Python values with exact primitive types and tuples.
Identifiers are nonempty UTF-8 strings of at most 512 characters; digests are
64 lowercase hexadecimal characters. Integer fields reject booleans and floats.

| Record | Supplied values |
| --- | --- |
| `Scope` | Tenant and application-project identifiers. |
| `RankProfile` | Profile identity/digest, policy, rational weights, allowed sources and limits. |
| `EligibleCandidate` | Unit, revision, source, parent, tenant and project, admission and scope digests, authorization revision, eligibility expiry, lineage, content and materialization digests, and optional branch ranks. |
| `BranchCoverage` | One observation for each of `exact`, `lexical`, `dense` and `graph`, including required status, completeness and a fixed reason. |
| `Budget` | Original assembly and allocation identities and digests, scope and scope digest, tokenizer digest, authorization revision, UTC start and deadline, counters, token limit, attempt ordinal and refill-used flag. |
| `RenderedPrefix` | Ordered IDs, complete rendered-byte digest, tokenizer digest, token count and ranked context digest. |

At least one coverage branch must be required. Before ranking, match all
candidates to the original admission, tenant, project, scope digest, authorization
revision, permitted sources and materialization context. Even explicit IDs
require current eligibility. The producer owns live authorization before
retrieval and complete coverage. The private version 2 fingerprints include
the admission, allocation and eligibility inputs.

## Ranking and bounds

The selected policy is `hybrid-domain-aware-v4`. Lexical and dense weights must be
equal positive normalized integer pairs, such as `(1, 1)` for each branch.
Unreduced pairs such as `(2, 2)` are rejected. Reciprocal-rank fusion uses exact
`Fraction` arithmetic with an RRF constant of 60 by default; an explicit constant
must be a positive integer. Missing branch ranks contribute nothing. Ties compare
unit IDs as UTF-8 bytes without Unicode normalization or locale sorting.

Explicit IDs retain request order and must exist within the selected evidence
and parent limits; otherwise the result refuses the request. Next, the best
candidate from each unrepresented source is selected in global rank order, then
remaining candidates fill the bounded result in global order. Parent limits use
the supplied `(source_id, parent_id)` identity, never content-hash permission
merging. Identical duplicates produce one selected unit but still consume
observation work; conflicting duplicates and invalid or repeated branch ranks
refuse the input set.

| Limit | Default or hard ceiling |
| --- | --- |
| Lexical / dense ranked candidates | 50 per branch |
| Supplied candidate occurrences / allowed sources | 100 each |
| Selected evidence / units per source-parent | 12 / 3 |
| Complete rendered prefixes | 13, including the empty-ID prefix |
| Profile deadline | At most 3,000 ms |
| Profile and allocation token limits | Default 1,500; at most 3,000 |
| Allocation work units | Default and maximum 100,000 |

Positive profile limits may tighten the ceilings. Graph-related profile fields
also remain bounded: 20 seeds, depth 2 with default depth 1, 25 neighbors per node,
200 visited entities and 500 examined assertions. These fields are validated and
fingerprinted; this component does not perform graph traversal. Query rewriting
and reranking must remain disabled.

`RankedBundle.code` is `ranked`, `no_match`, `partial` or `unavailable`.
Only complete required coverage with no eligible results can yield `no_match`.
Coverage loss and selection limits remain explicit limitations; they are not
silently converted to a complete empty result. Malformed private values raise
`RetrievalFusionError("retrieval_fusion_input")`.

## Original allocation and proposed work

`Budget.original_started_at`, `Budget.original_deadline` and supplied `now` are
exact `datetime` values with `tzinfo=datetime.UTC` and `fold=0`; timezone adapters
and subclasses are refused. The start precedes the deadline. Ranking requires
`start <= now < deadline` and an original window no longer than the profile's
deadline. Prefix selection retains that absolute deadline and refuses windows
longer than three seconds. Reject a clock earlier than ranking or at or after
the first eligibility expiry across all candidates. Even an omitted candidate
can influence the selected order. Neither operation starts a new time window.

`consumed_work_units` is an exact nonnegative integer within `max_work_units`.
`attempt_ordinal` is an exact nonnegative integer; `refill_used` is an exact
boolean. Ranking charges one work unit per supplied candidate occurrence,
coverage record and explicit-ID request. Prefix selection charges one unit per
supplied prefix from the ranked proposed total. Admission failure before a stage
starts charges zero new units and retains prior consumption.

Ranking retains the original `Budget`; both result fingerprints include its
unchanged values. Both operations report `work_units` and
`proposed_consumed_work_units`. The effective token ceiling is the smaller of
the allocation and profile limits. Work counters describe these local operations,
not retrieval, SQL, graph/model work or CPU time. Durable settlement and replay
control belong to the allocation owner; replaying a value creates no budget.

Private rational pairs, absolute UTC timestamps and work counters are not a
decoder for public `RetrievalProfile` or `ContextAssemblyBudget` documents.
Fingerprint encoding uses lossless decimal strings for private integers and
microsecond instants. The private [receipt adapter](../../../src/ai_support/knowledge/retrieval_budget.py)
compares an existing `ContextAssemblyAdmission` and the allocation inside a
`RetrievalAllocationReceipt` with their independently retained canonical
SHA-256 digests. It also checks the expected tenant, project, scope digest
and tokenizer. Only a reserved allocation within the original time, token and
work bounds can produce a private budget. For each cumulative counter, take
the higher of the local and receipt observations for that allocation. Pass
the remaining tokens, consumed work, original start, allocation deadline,
attempt and prior refill flag to fusion. The adapter cannot reserve, settle
or release anything. A refused receipt never returns capacity to its owner.

## Complete-prefix selection and refill

Recheck the current receipt and materialization context before selecting a
prefix. Changed budget inputs or a different context invalidate the ranking.
The expected tokenizer must match the original admission even if every prefix
agrees on a replacement. Supply every prefix from zero through the ranked
result length, in order.
Each must contain exactly that leading sequence of IDs and the same ranked
context digest. Every prefix, including one that would not fit, must match the
expected tokenizer digest. Measurements cover the complete rendered text,
including citations and metadata. The empty-ID prefix can itself consume tokens.

Selection chooses the longest fitting complete prefix. It neither sums chunk
counts nor assumes token counts increase monotonically with prefix length.
`RenderedSelection` returns the chosen IDs, supplied rendered digest and token
count, limitations and proposed cumulative work. Its outcome is `ok`, `partial`,
`no_match` or `unavailable`.

`refill_allowed` is advisory. It requires an eligibility-related partial result,
a fitting prefix, unused supplied refill state, remaining token/work headroom
and an unexpired original deadline. The owner must atomically settle work and
consume the single refill using current state. This pure result neither changes
`refill_used` nor grants permission to launch another retrieval.

## Source and installed evidence

The earlier private interface passed 75 focused source cases, including 70 in
[Retrieval tests](../../../tests/unit/test_retrieval_fusion.py) and five
[canonical-JSON cases](../../../tests/unit/test_foundation_contract.py).
Coverage includes deterministic ties, explicit priority, diversity, duplicate
conflicts, caps, original deadlines/work accounting, complete-prefix/tokenizer
refusal, non-additive token counts and advisory refill. Independent source review
reported no confirmed findings within this scope.

The ordinary build produced an sdist and then a wheel from that sdist. A fresh
isolated environment used the locked offline dependencies and installed the
exact wheel. Four selected module files, the runtime lock, three catalogs and
26 support-instruction files agreed across source, sdist, wheel and installed
boundaries. The probe ran outside the checkout with isolated Python and verified
six product/dependency import origins within the installed environment.

Six installed pure probe groups passed:

| Probe | Observed bounded result |
| --- | --- |
| Exact fusion | RRF ranking, UTF-8 ties and candidate permutation retain the same order and context fingerprint. |
| Complete-prefix selection | Non-monotonic supplied counts select the longest fitting complete prefix and preserve proposed cumulative work. |
| Token ceiling | A shorter fitting prefix returns an explicit partial result. |
| Tokenizer correspondence | A non-fitting prefix with a different tokenizer digest still refuses. |
| Original deadline | Admission at the original deadline refuses with zero new work. |
| Advisory refill | Eligibility-related partial output can indicate refill while preserving the original budget and granting no execution authority. |

These installed component probes cover the previous private interface.
The current interface passed 153 local fusion and allocation checks, including
substituted admissions, changed permissions, expired candidates, clock regression,
changed reservations and mismatched tokenizers. The earlier installation
results remain separate from those source checks.
They do not execute the full application smoke or authenticate the supplied
candidate, coverage, budget or tokenizer observations. Independent bounded
package review reported no findings.

## Unfinished owners

Public request handling, authenticated allocation lookup, current eligibility, admitted
tokenizer measurements, durable assembly accounting/CAS and single-refill custody
remain producer prerequisites. Full installed application and runtime
qualification are unproven; full-feature delivery remains unassessed. Neither
the source checks nor the installed pure probes establish a retrieval service,
current authority, reservation, rendering or execution.
