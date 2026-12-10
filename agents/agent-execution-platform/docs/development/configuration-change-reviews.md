# Historical draft and review content correspondence

The private original database owner exposes
`observe_configuration_change_review` for an explicit `change_id`, positive
`revision` and `evidence_artifact_id`. The caller supplies the actual project
Domain, Request, tenant and application-project identity. Original installation
custody determines deployment and environment. Both existing project management
permissions remain required, including after database waits and before return.

## Exact historical inputs

The owner reads immutable draft metadata and full history, then the exact scoped
project evidence, on the same original connection. It reuses the protected
evidence reader's canonical and hash checks. There is no current-draft-head or
current-desired-generation requirement. Missing or inaccessible scoped records
cannot disclose a foreign project's history.

Comparison requires exact complete rendered configuration bytes, scope,
configuration repository binding, release-manifest digest and ordered native
declarations. Signed revision, normalized review intent, retained approval and
verification metadata must agree on the corresponding identities and digests.
The draft base must equal the retained prior desired commit and both recorded
review bases. Other valid reviews remain readable through the existing evidence
owner but are outside this deliberately strict correspondence subset.

## A match does not approve a draft

The draft candidate digest hashes its complete ConfigurationChangeCreate intent.
The review candidate digest hashes normalized direct-Git intent. They identify
different documents and are retained separately, alongside the distinct draft
base, reviewed head and merge commit.

Direct-Git evidence contains no draft ID or revision. A match says that the
selected stored revision's content corresponds to that historical review; it
does not say reviewers approved that draft identity. Two drafts or revisions
with identical content may each match without inheriting approval eligibility.
The result records `draft_identity_reviewed: false` and remains unqualified for
runtime use. It is frozen, bounded, redacted in representations and rejects
serialization. Its metadata omits raw payloads, intents, endpoints and credentials.

## Ownership and effects

The comparison adds no new review-provider call, signing operation or persistent
write. The inherited original-custody refresh remains required before comparison.
The evidence retention owner performs original signature and
provider-review verification before retaining protected history. The observer
checks that history under current original custody and project permissions; it
does not requalify the provider or establish present applicability. After the
original transaction has committed, one final bounded, activity-free
`_Admission.capture` must return an admission equal to the initial one (Domain,
tenant, project, principal and session). Original-custody checks immediately
precede that capture and follow the equality check before return.

Draft status and review reference, desired state, receipts, audit and outbox
remain unchanged. Existing original lifetime, cancellation and worker-join rules
apply. No new schema migration, public route, frontend control, review transition,
enrollment, publication or activation is introduced.

## Verification boundary

Matched local source and ordinary-installed proof covers 601 cases per mode:
532 unit, 46 backend and 23 original, including 17 new correspondence cases.
The modes match ordered cases and passing phases, one frozen product/test input
snapshot, checked product package bytes and dependency versions; dependency file
bytes are not captured. Checks cover exact bytes and pins, malformed inputs,
historical and identical-content revisions, current authorization, real waits and
joined cancellation with unchanged persistent state. Independent audits confirm
exact owned cleanup and temporary secret-file absence. The original source-history
cleanup audit failed on denied visibility of a reused PID; a later supplemental
audit re-observed the full resource set and confirmed cleanup. Both proofs remain
retained explicitly. Explicit grant removal, shortened expiry and controlled
provider/signing setup remain declared fixtures, separate from product operations.
Short real waits and controlled clock substitution do not prove a naturally elapsed
24-hour lifetime. This proof grants no hosted-provider, core-role or runtime
qualification, draft-identity approval or full feature/slice acceptance.
