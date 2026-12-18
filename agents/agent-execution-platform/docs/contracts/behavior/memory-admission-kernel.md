# Memory admission kernel

The private [Memory admission binder](../../../src/ai_support/memory/admission.py)
implements the [bounded extraction-input binding](../../design.md#feat-039-governed-durable-memory)
for an existing accepted ingestion receipt. It checks correspondence among
supplied original submission, manifest, receipt, producer evidence, dependency
closure and extraction-job limits. It creates no inbox receipt and performs no
model call, publication, database lookup or serving operation.

`MemoryAdmissionResult` and `ExtractionBinding` retain
`qualified_for_runtime=False`. Accepted receipt bytes, matching digests and
supplied `allowed` states do not authenticate a producer or establish current
authority. The producing owners must supply those guarantees separately.

## Private API and records

The admission module owns the first two operations. The separate
[recheck module](../../../src/ai_support/memory/recheck.py) compares the
saved binding with a new set of observations.

```python
_bind_memory_extraction(submission, manifest, receipt, producer, job,
                        summaries, nodes, external_checks, context, *,
                        schema_bytes, now) -> MemoryAdmissionResult
_validate_extraction_binding(binding, *, expected_digest, schema_bytes) -> bool
_recheck_memory_extraction(binding, *, expected_digest, producer, job, nodes,
                          original_checks, external_checks, context,
                          schema_bytes, now) -> ExtractionRecheck
```

The seven Memory records are frozen, slotted dataclasses. The operations validate
their exact types and fields before ordinary refusal; constructing a record
alone is not admission. Identifiers are nonempty UTF-8 strings of at most 512
characters, digests are 64 lowercase hexadecimal characters, and integer fields
reject booleans and floats. Private timestamps require exact `datetime` values,
the `datetime.UTC` timezone object and `fold=0`.

| Record | Purpose |
| --- | --- |
| `MemoryRecord` | Named public definition, complete original bytes and their supplied SHA-256. |
| `ProducerInputBinding` | Ingestion, manifest, receipt and origin pins; principal, scope, audience, epoch, generation, evaluation and expiry observations. |
| `SummaryInput` | One previous-summary revision and its complete evidence reference. |
| `ExtractionJob` | Original payload, compiler/model/schema/measurement pins, no-tools policy, counters, deadline and dispatch state. |
| `ExtractionBinding` | Detached original records, sorted summaries, context, closure digest/references, evaluation time and input fingerprint. |
| `MemoryAdmissionResult` | Decision code, optional Lineage refusal code, optional binding and decision fingerprint. |
| `ExtractionRecheck` | Current comparison code, optional Lineage refusal code and decision fingerprint. |

On success, the binder detaches caller dataclass aliases rather than retaining
mutable access through those aliases. Scope IDs, summaries and graph sets have
deterministic ordering in fingerprints. Private integers and timestamp
coordinates use lossless decimal strings; byte values retain their digest and
length in the fingerprint projection. Fingerprints bind content, not provenance.

## Shared prerequisites and original bytes

Memory directly reuses the single [Lineage owner](../../../src/ai_support/knowledge/lineage_closure.py)
for schema admission, canonical wire validation and dependency closure. It adds
no alternate schema gate or closure implementation. That owner admits one exact
schema byte sequence and rejects remote schema retrieval. Original public records
must be canonical JSON and match the selected public definition; reserializing
malformed input into an acceptable value is not a repair path.

The shared [Temporal owner](../../../src/ai_support/knowledge/temporal_evidence.py)
is a separate prerequisite for curation and is included in the composed checks.
The admission binder does not invoke temporal selection or thereby qualify a
curation workflow.

Lineage roots include every manifest dependency, including uncited inputs and
previous summaries. Every submission reference must appear in those roots.
Previous-summary revisions must map exactly and unambiguously to supplied Memory
references in the roots. Closure evaluation retains the shared owner's local
epoch/recovery rules and request-bound foreign-owner evidence; foreign counters
are not interpreted as local counters. Malformed supplied data, including
unreachable nodes or checks, cannot hide behind an ordinary denial.

## Correspondence and original job bounds

The manifest, receipt, producer and optional access binding must match the
context's tenant and application project. Submission, manifest and receipt hashes
must match both original bytes and producer pins. Ingestion, manifest, input
digest, producer principal and current supplied context fields must correspond.
The context domain is `memory`, its purpose is `memory_extract`, and the producer
evaluation time must equal supplied `now`.

A committed-event origin cannot also supply an access binding. An external
submission requires one with matching principal, audience and epoch, server
`support-memory-submit` and exactly the `memory:submit` capability. The requested
scope must appear in both applicable scope sets. Producer state must be
`allowed`, inputs complete and receipt processing status `queued` or `extracting`.
Neither receipt status authorizes another extraction. Expiry comparisons retain
the complete fractional precision of public RFC3339 access-binding timestamps.

| Bound | Private admission rule |
| --- | --- |
| Original public record / external request or decision | Nonempty, at most 1 MiB each. |
| Extraction payload | At most 1 MiB, matching its supplied digest. |
| Aggregate wire bytes | At most 16 MiB across original records, optional access binding, payload and external checks. |
| Summaries / permitted scope IDs | At most 100 each; permitted scopes are nonempty and unique. |
| Supplied Lineage nodes / external checks | At most 4,096 each. |
| Parents per node / shared closure edges | At most 100 / 16,384. |
| Original extraction window | At most 300,000 ms; binding requires `start <= now < deadline`. |
| Measured input tokens | Nonnegative and at most 1,000,000; cannot exceed the declared input-token limit. |
| Declared input/output token limits | Positive and at most 1,000,000 each. |
| Model-call / attempt limits | Positive and at most 1,000 each, with an unconsumed slot required. |

The job remains in the `memory` authority domain with `no_tools`. Its ingestion
and input digest must match the producer. Dispatch must be `ready`; `unresolved`
and `closed` refuse admission. Consumed cost plus held cost plus the positive
proposed call cost must fit the original positive integer microunit allocation.
These counters are checked, not reserved, incremented or durably settled here.
No result resets a deadline, attempt, model-call or cost budget.

Ordinary failures produce a fixed decision code and no binding. Identity and
producer refusals precede a non-complete Lineage decision; job checks follow
complete correspondence. A closure refusal uses `lineage_denied` and retains its
Lineage code. Malformed input raises `ValueError("memory_admission_input")`.
Only the shared owner's documented input error is translated; unrelated
programming errors are not relabeled as bad input.

## Historical validation is not renewal

`_validate_extraction_binding` requires an expected digest held by the trusted
owner independently of the candidate binding. Supplying the candidate's own new
digest does not establish that protected identity. The validator checks the
complete binding fingerprint, retained root references, scope and original
correspondence at `binding.evaluated_at`.

This is historical validation. It does not fetch current grants, re-evaluate a
current database head, reconstruct a fresh dependency graph or replace the saved
evaluation time. An old binding can still validate historically while a new
attempt fails its original deadline. Expiry, counters and uncertain dispatch are
not renewed. A false return indicates failed correspondence; malformed private
values still raise the fixed input error.

For a current comparison, supply the independently protected original digest,
the original cross-domain checks, and a new request with the same authority
context. The recheck reconstructs the saved graph fingerprint using current
nodes and the original checks. This detects a removed or redirected edge
even if the final set of references is unchanged. It separately evaluates
the new request with the current producer, job and owner checks. Both passes
use the existing admission limits. A previous positive decision participates
only in reconstructing the original fingerprint and detecting reuse.

The new observation must preserve the original job including counters, the
producer binding including expiry, and the dependency manifests. Only the
request identity and producer evaluation time advance. The clock cannot move
backwards. For each reachable foreign request, keep the same batch and
dependency digest. Require a distinct issuer decision within the interval
from the original evaluation through the current observation. An earlier
decision dated after its own evaluation also fails. These comparisons keep
the full fractional seconds supplied by the issuer.

The result contains a decision code, an optional Lineage reason, a digest
and `qualified_for_runtime=False`. A `current` result describes agreement
between supplied observations. It carries no payload or replacement binding.
The trusted owner still has to authenticate the observations, prevent
cross-request replay, recheck live denials and serialize dispatch.

## Evidence and unfinished owners

The focused composed run passed 302 cases: 105
[Memory cases](../../../tests/unit/test_memory_admission.py), 110
[Lineage cases](../../../tests/unit/test_evidence_lineage_closure.py) and 87
[Temporal cases](../../../tests/unit/test_temporal_evidence.py). Independent scoped
source review reported no confirmed findings.

Two Memory cases first prove that an exact integer epoch `1` binds, then replace
the original manifest-dependency or external-access token with raw `1.0`.
Record hashes and applicable producer pins are recomputed. Both malformed inputs
still refuse, and their original bytes remain unchanged even though canonical
reserialization would normalize the float to integer bytes. Existing cases cover
complete uncited/prior-summary closure, foreign-owner correspondence, original
limits, uncertain dispatch, immutable output and protected historical identity.

The bounded package trial built an ordinary sdist and its wheel, then used a
fresh offline isolated installation. Eight selected Memory and prerequisite
files match source, sdist, wheel and installed bytes. The installed runtime
lock, three catalogs and 26 support instructions also pass their existing
checks. These checks cover the selected component and resources; they do not
establish full application acceptance.

Three installed positive paths pass: Memory admission with uncited and
previous-summary Lineage closure, detached historical binding validation
without deadline renewal, and Temporal resolution of an explicit current cut
in the Memory domain. Six denial controls pass: denied uncited dependency,
unresolved dispatch, the original job deadline, a raw floating-point epoch
with recomputed pins, a wrong expected digest, and a missing current cut.
The isolated Python probe disables bytecode writes, verifies every imported
`ai_support` module comes from the private installation, and installs an
external-I/O guard before product imports; no external-I/O attempt occurs.
All supplied producer inputs are synthetic, and every result remains
unqualified for runtime.

Durable inbox/idempotency, authentic producer and expected-digest custody, current
authorization, payload compilation and admitted token measurement, atomic
accounting, dispatch, memory publication and retention remain separate owners.
These source and installed component checks establish no database current-head,
authenticated originals, full application or runtime qualification. Full
governed Memory delivery remains unassessed.
