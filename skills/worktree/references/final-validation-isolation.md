# Final validation isolation

A final validator normally requires all run writers and runtime leases to be
quiescent. An optional coordinator-admitted review can allow one checkout-local
final validator to overlap independent workers and independently reviewed peer
operations. Ordinary candidate selection remains globally quiescent. This policy
is a reviewed effect contract, not an OS sandbox or an assertion that every test
suite is isolated.

## Admission and original authority

The owner API is
`workflow_validation_isolation.admit_review(run, execution, value, session=...)`.
It authenticates the current coordinator under the existing execution/project
locks and applies the author-operation/material-adoption pending guards. The
subject must equal the canonical owner observation. Review admission does not
start validation, allocate a worker, change a frozen plan, or make a failed trial
retryable.

The review schema is `workflow/validation-isolation-review-v1`, with exactly:

- `subject`: the exact canonical final, task/wave validation, task acceptance or
  runtime subject. Final/stage subjects bind target, plan/check digests, invocation
  paths and allowed-environment digests. Acceptance also binds assignment and
  original attempt/tree/policy. Runtime binds assignment/basis/source tree and the
  declared resource/domain.
- `files`: bounded relative source paths mapped to SHA-256. They must describe the
  complete reviewed executable/configuration closure, including indirect effects.
- `tools`: bounded physical absolute executable paths mapped to SHA-256. Every
  resolved evaluator executable must appear; include subprocess tools identified
  by the review as well. Preserve the original invocation path separately.
- `effects`: exactly `reads`, `writes`, `network`, `resources`, `external`, and
  `shared_cache`. Reads bind the physical checkout; writes may name only bounded
  operation-private validation paths. Evaluators require no network, external
  effects, runtime resources, or shared mutable cache. Runtime scopes may name only
  their exact declared resource and resource-scoped effects.
- `review`: passed `code_review` and `security_review`, plus bounded `findings`
  explaining the full source/tool/effect assessment.

Source and tools are revalidated from physical, bounded, owned regular files.
Unknown/container/shared runtime effects remain globally exclusive. A review must
not describe a command as local simply because its working directory is isolated.
Existing checks using real shared services require their original global policy.

## Durable exclusion and direct effects

The original final-operation identity remains the digest of its exact target.
The producer first records the original non-executing `preparing` operation,
then its claim, then CAS-publishes the `running` operation before any check.
Every publication cut therefore retains an authentic recoverable operation.
A partial claim blocks mutations even if its operation has been removed. A running
scoped operation missing or changing its claim is invalid. Old unresolved final
operations retain global exclusion; no historical record is upgraded.

New worker selection filters incompatible fresh tasks; existing or interrupted
reservations remain held and raise on conflict. Arm/start writer checks use the
same claim inventory. Existing capacity, readiness, ancestry, native identity,
physical checkout and logical write/domain conflict checks remain mandatory.

Direct acceptance reservation, task/wave validation reservation, runtime acquire,
and runtime consume check compatibility under their existing project lock before
publishing new workload ownership or yielding resource access. These APIs cannot
bypass isolation by avoiding worker selection. Already-running peer evaluators
must carry their original exact effect review, and final admission verifies that
binding in the reverse ordering too.

A runtime lease remains the sole resource exclusion. The isolation owner records
supplemental prospective scope provenance with a nonce and exact before/after
lease state before first access. Idempotent acquire retains that scope. An old
unbound active lease cannot be retrospectively qualified: release it through its
owner, then make a fresh reviewed acquisition. Missing/partial/changed provenance
blocks overlap. The nonce is not a new lease generation field or another broker.
Lock ordering remains resource-use lock, project lock, resource-state lock; the
resource use lock spans the actual effect, while the project lock does not.

## Checks, release and recovery

Before each final check and finalization, the owner revalidates the original
operation/claim, authority, exact target and current peer compatibility. File,
plan, environment or source drift cannot silently select another review. New
independent peers may join only if they satisfy the same compatibility rules.
The original command, receipt and acceptance criteria are unchanged.

Successful or interrupted terminal proof releases the exact original claim only
when canonical child cleanup is proven. An uncertain stopped/escaped descendant,
missing terminal observation or unfinished resource keeps custody blocking. Exact
verified replay may finish a missing release; it does not rerun checks. A cut after claim publication leaves the original `preparing` operation
fail-closed. Counted authenticated recovery can release its exact custody without
inventing a previously launched evaluator or changing the original operation key.

Ordinary resource release and interrupted evidence publication remain available.
Supplemental scope corruption cannot prevent the resource owner from revoking
access, though it still prevents a new qualified acquisition. The existing counted
validation-recovery owner may reconcile a scoped orphan with its original
termination evidence and unchanged candidate/helper-review requirements. It
retains the failed operation, repair identity and budget and grants no acceptance.

## Verification boundary

Focused controls cover both orderings of direct evaluator/resource admission,
claim/publication crash cuts, original failure identity, changed scope, release
and replay. Separate real-Git lifecycle controls retain target/basis/history proof.
Synthetic native identities and mocked preflights are identified in their test
modules. Source tests, installed parity, native overlap and live product acceptance
are separate proofs. No source-level test implies installation or runtime success.
