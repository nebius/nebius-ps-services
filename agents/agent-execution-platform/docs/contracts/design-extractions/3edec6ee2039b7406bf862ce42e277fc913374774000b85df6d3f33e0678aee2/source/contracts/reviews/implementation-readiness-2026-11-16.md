# Implementation-readiness review — edition 1.36

> Edition 1.41 portable reference. Apply the [current precedence corrections](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/reconciliation.md).
> Historical status paragraphs and synthetic evidence are provenance, not runtime proof.
> Original executable validators, previews and archives are [excluded](../../../../../../reports/design-extractions/3edec6ee2039b7406bf862ce42e277fc913374774000b85df6d3f33e0678aee2/omissions.md); their historical commands are not available in this tree.

## Decision and scope

**Ready to begin incremental implementation from W-01, after freezing its inputs;
not ready to claim that every capability is feasible or production-qualified.**
The architecture is selected and sufficiently explicit for the early slices.
The review repaired implementation-facing gaps rather than introducing a new
architecture, scheduler, compatibility path or delivery program.

This is a design-source package, separate from the public application and private
deployment repositories. The intended public source root is currently empty.
The review does not claim application implementation, deployment or live testing.
Existing source/fixture checks validate contract consistency only.

## High-confidence corrections

| Finding | Corrected contract and consequence |
| --- | --- |
| Standalone Runs can lose human authorization but only Cases had a resume endpoint. | Add project-scoped Run reauthorization, safe authorization-block projection and strict concurrency fields. Reuse Command/CommandReceipt and existing authority/workflow owners. |
| A Run and its linked Case could be interpreted as separate steering/cancellation owners. | Both entry points resolve one current binding and canonical transition. Commit the pending fence first; advance the shared objective revision only after controlling old work. Cancellation dominates. |
| Concurrent Case/Run resume requests could each be accepted before applying the block revision. | Claim one semantic intent at admission per canonical Run/block revision, preserving original receipt authorization. Recheck authority on application; failed/expired attempts retain denial and advance the block revision. |
| Request and agent both name a budget profile without a resolution rule. | Treat the request profile as an expected value equal to the admitted immutable agent revision. Reject mismatch before reservations; existing stricter caps continue to apply. |
| AEP-RUN omitted verifying, integrating and partial states present in Run/RUN. | Align the state sets and mechanically check equality. |
| Platform qualification and API metadata referenced stale editions. | Bind qualification to current candidate/contract/profile digests and update current metadata without rewriting dated evidence. |

The shared authorization/steering schema names are now `WorkAuthorizationState`
and `WorkSteeringState`, used by Case, task and Run views as applicable. There are
no old-name aliases; no implemented client needs migration. No approval, identity
lease, budget or deadline is extended by these corrections.

## Research and design assessment

[Current primary-source research](../research/implementation-readiness-2026-11-16.md)
supports retaining the selected architecture and identifies concrete feasibility
risks. The system-design review covered intent, boundaries, APIs, data ownership,
failure/retry behavior, security, operations, scale and delivery. Findings that
changed this package are the control/authorization/profile gaps above and the
earlier feasibility sequencing below. Historical evidence is retained with dates.

The application and AI stacks remain fixed. No app-stack or AI-stack reselection
was needed; no agent topology, model autonomy or capability class was reopened.
The existing deterministic/direct-call/workflow/agent capability map remains in
the [system design](../../Agent-Execution-Platform-Design.md#execution-classes).
Nebius consultation was documentation-only and did not establish tenant eligibility,
quota, actual capacity, registry guarantees or live identity behavior. Design and
research guidance, the system-design checklist and the document-owner reconciliation
were applied; this standalone source package has no managed canonical spec pair or
Git publication transaction to advance. No new pair, workflow state or publication
was created. No reusable skill sources were changed for this project-specific review.

## Remaining inputs, in priority order

| Input | Timing and evidence | Effect if unresolved |
| --- | --- | --- |
| I-01: exact dependencies and policies | W-01: lock supported versions, transitive dependencies, resource/budget/graph policy and API/client identities. | Executable candidate is not frozen; implement and validate this foundation first. |
| I-13: restricted BuildKit/runtime feasibility | Investigate early in W-01 planning; retain controller/W-04 gate before image-build activation. Prove offline staged inputs, confinement and descendant cleanup on the exact tuple. | Image builds remain disabled; failed feasibility returns a bounded architecture conflict. |
| I-07/I-14: distribution and no-overwrite publication | Investigate early before dependent delivery investment; retain W-06 publication and W-08 distribution gates. Prove actual anonymous pull/push denial, exact bytes and external-writer races. | Publishing/distribution cannot be enabled or represented as solved. |
| I-02/I-03/I-04/I-05: platform, containment, identity, model/tool profiles | Required before the corresponding runtime/profile activation; use the existing named owners and negative tests. | Affected capability remains unavailable, queued or quarantined as specified. |
| I-06/I-08/I-09/I-10/I-11/I-15 and other scoped inputs | Follow existing retrieval, quality, recovery, browser, scale and production boundaries. | No production-readiness, SLO, capacity or quality claim until the relevant evidence passes. |

Early investigation is sequencing guidance, not a second plan or a waiver of the
existing full-release obligations. Missing documentation is not proof of provider
impossibility. A failed feasibility trial must retain its evidence and return to
the decision owner; no silent provider replacement or security relaxation.

## /plan handoff

Continue the existing [W-01–W-08 catalog](../implementation.json) and
[phase handoff](../behavior/qualification-and-delivery.md#whole-design-phase-alignment--edition-135).
Use this amendment as the current input; do not restart architecture design.

1. **Freeze W-01 and create its source baseline.** Resolve I-01 and the external
   Dev prerequisite. Carry the normative schemas, protocols, acceptance identities
   and ownership into the public application root using the existing source-delivery
   process. Map initial `api`, `web`, persistence/migration, configuration and
   foundation modules to `components.json`; keep private deployment values separate.
2. **Prove the W-01 intake slice.** Actual authentication and project selection →
   durable admitted/pending request in real PostgreSQL, with isolation, idempotency
   and profile mismatch checks. Do not fabricate runtime execution before W-04.
   In parallel as separately authorized implementation work, close early feasibility
   questions with minimal disposable experiments; this review ran none.
3. **Implement W-02 progression and controls.** Real Temporal/outbox/receipt flow,
   pending steering, cancellation, one semantic resume claim and current-authority
   application predicates. Race both entry points, restart owners, expire leases
   after queueing and reject stale Run links. Preserve unknown effects and reserved
   capacity. This proves control/admission boundaries; W-04 owns actual runtime
   reauthorization and successor execution under IAM-14/AEP-07.
4. **Complete W-03/W-04 through the existing vertical path.** Eligible knowledge →
   dedicated runtime → one authorized model/tool step → checkpoint → independently
   verified result. Qualify containment and SDK mediation before arbitrary code;
   prove loss/cancel/recovery before adding fan-out.
5. **Finish W-05–W-07 assigned capabilities and W-08 closure.** Add the actual Web
   reauthentication/explicit-resume journey, full support/native delivery, operational
   recovery and all applicable acceptance checks. W-08 revalidates inherited duties
   against the same candidate and records the measured supported envelope.

Implementation must inspect its newly created code, callers and lockfiles before
making version-specific choices. This review has no application code to certify.
Expected documentation changes include the application README, canonical specs,
contract snapshot, runbooks and its Unreleased changelog when those exist. This
design folder has no CHANGELOG; current README and validation evidence carry the
amendment. No production rollout or rollback was performed. Future activation uses
the existing signed release/profile and recovery owners, retaining current denials
and all evidence on rollback.

## Validation and limits

Baseline static validation passed before edits: 28,022 checks, 435 definitions,
346 API operations and 485 runtime acceptance specifications. The final results
are recorded in the [validation evidence](../../Agent-Execution-Platform-Design-Validation.md#implementation-readiness-review--edition-136).
New fixtures cover Run request shape, authorization projection, profile mismatch,
cross-route duplicate admission, stale binding, cancellation, lease expiry and
old-writer quiescence. These are specification examples, not concurrent API tests.

High confidence: the corrected contracts remove concrete implementation ambiguity.
Conditional confidence: early slices can proceed once their input closure is
frozen. Unverified: deployed security, runtime integration, builder/provider
fitness, browser accessibility, restore behavior, model quality and load capacity.

Final checks passed: **28,152** package checks, Python/Markdown lint and **198**
offline preview assertions with no external requests or page errors. The final
review also made blocked human authorization an explicit admission prerequisite;
already-authorized and service-owned work cannot use resume as restart.
