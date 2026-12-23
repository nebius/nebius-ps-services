# Case worker staged verification

Select case-worker-staged-verification-v1 in the existing I-09 issuance,
reservation, one-use claim and completion stores. The existing
model-publication-component-v1 profile remains model-specific. Case verification
success alone cannot activate model publication or a configuration.

## Closed record contribution

The first contribution owns deployment_control/case_verification_records.py
and its focused unit tests. It supplies bounded immutable data, canonical encoders
and decoders, and pure structural/correspondence validation. Parsing supplied
records never authenticates their issuer or supplies a qualification verdict.
Reuse existing canonical JSON, Artifact and Budget conventions: exact members,
safe integers, bounded identifiers, UTC timestamps and lowercase SHA-256.
Reject duplicate or unknown members and noncanonical retained bytes.

The records have these exact members:

    CaseVerificationSelector:
      schema_version=1, operation_id,
      deployment_id, environment_id, tenant_id, application_project_id,
      expected_import_sha256, registration_digest,
      fixture_manifest_id, fixture_manifest_sha256

    CaseVerificationIssuer:
      registration_id, revision, instance_id, certificate_sha256,
      deployment_id, environment_id, expires_at

    CaseVerificationFixture:
      schema_version=1, profile, fixture_manifest_id,
      deployment_id, environment_id, tenant_id, application_project_id,
      registration_digest, worker_registration_id, worker_registration_revision,
      worker_enrollment_sha256, worker_registration_evidence_sha256,
      temporal_policy_artifact, observer_workload_id,
      installed_release_artifact, deadline_seconds

    CaseVerificationPlan:
      schema_version=1, profile, selector, issuer, fixture,
      desired_generation, recovery_generation, import_sha256, expires_at, budget

    CaseWorkerVerificationArtifact:
      schema_version=1, profile,
      operation_id, verification_id, reservation_id, attempt_id,
      grant_sha256, plan_sha256, fixture_manifest_sha256, registration_digest,
      deployment_id, environment_id, tenant_id, application_project_id,
      issuer_registration_id, worker_registration_id, observer_workload_id,
      started_at, observed_at, observations, executor_transcript_sha256,
      status, blocking_codes, cleanup_status, accounting

The fixture's two artifact fields use the existing closed Artifact representation.
The output has exactly nine Artifact-or-null observation slots: worker_tls,
kubernetes_binding, installed_entrypoint, temporal_policy, workflow_pollers,
activity_pollers, worker_deployment, worker_deployment_version, and quiescence.
Missing observations stay explicit. A structurally successful record requires all
slots and no blocking codes. Actual success additionally requires original bytes,
exact hashes, matching scope and observation interval, and the fixed verifier.
No descriptor or caller assertion substitutes for those future owner checks.

Accounting has exactly model_calls, input_tokens, output_tokens,
verification_calls, and billed_cost_microunits. This observation-only profile
permits no model execution. Its actual fixed transcript must establish
zero model calls/input/output/provider cost and one claimed verification execution;
missing records never establish zero usage. Structural record tests cannot prove
the transcript or observation happened.

Test canonical tampering, unknown/duplicate members, booleans as integers,
artifact hash/count/version changes, foreign scope, stale issuer, conflicting
fixture/grant/attempt identities, incomplete observations, invalid observation
windows, contradictory accounting and success with blocking codes. Records
can refuse internally contradictory supplied evidence; authenticated-original
and live qualification controls belong to the following owner contribution.

## Original-owner contribution

The later private CaseVerificationAttemptOwner derives from the actual lifecycle
TLS peer, current lifecycle-jobs registration and protected application writer.
Issuer, enrolled worker and independent observer remain distinct. Its factory is
prepare_case_verification_attempt(connection, binding, *, issuer_owner,
selector_bytes, cancel_event); caller dictionaries cannot construct authority.

Retain the actual plan, approved fixture bytes and issuer-context digest in
configuration_verification_plans. Reuse I-09 issue/reserve/claim, including the
held/revision-2 to claimed/revision-3 CAS. Exact replay grants no new execution.
complete_case_verification(owner, *, verification_id, reservation_id) invokes
the fixed observer/verifier itself and accepts no report, success flag or callback.
Rejoin actual issuer/import/review/release/fixture/worker originals, recovery,
cancellation and deadline after waits and before commit.

Accounting needs finite profile dispatch: Case joins its retained plan and issuer,
while existing model grants keep all model-operation provenance checks. Use the
same root/window ledger and every required Budget field, including max_model_calls.
Existing minimum positive reservation ceilings are capacity, not actual use.
Preserve one verification reservation, no children, no uncertain refund, and
retained unknown custody after ambiguous execution or incomplete cleanup.
Cleanup closes only owned observer clients, never reused serving workers.

## Positive proof still required

The current Case worker is credential-pending and does not poll. Genuine installed
workflow/activity workers and their independent observer remain prerequisites.
The selected Temporal observer allowlist already includes DescribeTaskQueue,
DescribeWorkerDeployment and DescribeWorkerDeploymentVersion; do not expand it.
Bind actual responses to namespace/build/deployment, approved observer identity,
worker TLS, Kubernetes workload and installed-release/entrypoint originals.
Reported poller names or build strings alone prove no authenticated correspondence.
Server decoding and genuine runtime qualification remain unverified.

## Status, missing evidence and bounds

Use succeeded/failed/blocked status and quiescent/reconciliation_required cleanup,
with the existing sorted unique qualification blocking-code vocabulary. Retain the
existing 60-second execution and 256-KiB record limits, 128-character lifecycle
identities and 512-character Artifact strings.

For failed or blocked output, executor_transcript_sha256 and each accounting
member independently permit null for unavailable evidence. Preserve known measured
nonzero violations. Success requires the transcript digest, all nine observations,
quiescent cleanup, no blockers, and exact accounting 0/0/0/1/0 in the documented
member order. Failed/blocked records require meaningful blockers: unknown usage
requires qualification_usage_unknown; missing observation/transcript requires
qualification_evidence_mismatch or qualification_unavailable; incomplete cleanup
requires qualification_cleanup_unresolved. Known forbidden model/token/cost use or
multiple verification calls cannot be success and retain qualification_effects_observed
or qualification_budget_exceeded as applicable. Supplied measurements exceeding
the supplied plan budget require qualification_budget_exceeded. These structural
rules never authenticate measurements or supply missing originals.

## Record-layer evidence

Closed Case staged-verification records are integrated without changing the
existing profile dispatcher. Canonical selectors, issuer/fixture/plan records and
the nine-observation artifact preserve independent unknown measurements as null.
Known nonzero violations remain visible; success requires complete evidence,
quiescent cleanup, no blockers and exact zero-model-effect accounting. Supplied
usage exceeding a supplied plan budget requires the corresponding blocker.

Independent review found zero scoped findings. Retained evidence covers 193
focused and 150 affected cases, with four original failing controls preserved.
These are inert records: validation does not authenticate measurements, issue
authority, integrate SQL or prove Case worker polling.

## Poll identity prerequisite

Before trusting Temporal poller identity strings, bind both workflow and Activity
poll requests in the existing native authorization interceptor to the matched
verified peer policy entry. Require exact workload identity, deployment name,
build and VERSIONED canonical deployment options. Reject missing/contradictory
options and checked nested unknown fields; keep the policy schema, RPC allowlist
and dependency pins unchanged. The pinned Go SDK sends deprecated capability and
checksum fields alongside canonical options; validate their consistency without
rejecting their mere presence. Preserve normal and sticky polling.

Local native-interceptor/TLS controls must show that another approved peer cannot
claim a different worker's identity or build. This guard does not establish the
installer's original Pod/release custody. Genuine CaseWorkflow/Activity packaging,
worker startup and the fixed Describe observer remain separate implementations.

The poll guard is now integrated in the existing authorization interceptor.
Independent review found zero findings. The combined source run passes 396
Temporal cases, including native interceptor and loopback TLS controls for both
poll methods. Approved peer credentials cannot select another worker's identity,
deployment or build. Consistent deprecated SDK fields remain accepted alongside
the required canonical deployment options. These checks establish the guard's
component behavior; they do not establish an installed Case worker's custody,
genuine polling, observer results or successful C10 publication.

## Initial-create Activity component

The initial-create Activity and concrete private mTLS client are integrated with protected
credential custody. Empty or whitespace-only certificate chains refuse before network connection
and release the custody descriptors and lock. The exact combined Go input closure retains 534
passing leaf tests and 138 passing race tests. Earlier Python/SQL mTLS fixture evidence remains
separately retained. These checks do not supply the missing production endpoint/trust mount
originals or establish an installed polling worker.

## Message client component

The distinct message client is integrated with the initial client's fixed
custody and transport profiles. Both reject expiry during final credential-file
reads and parent cancellation before returning a receipt. The destination
normal and race-detector runs each pass 262 test/subtest events; two optional
composed-fixture cases are explicitly skipped in those cohorts. Independent
component evidence separately covers the actual local Python credential
preparation/install ceremony and mandatory mTLS.

The deterministic expiry/cancellation regression uses private test-only Go
overlays with identical synchronization and unchanged acceptance predicates.
Four original escapes plus two live controls become six passing controls. The
delivered source contains no overlay or public test seam. Earlier failed trials
and tooling deviations remain retained.

This proves local client mechanics, including separate purposes, exact request
digests and saved historical receipt validation. It does not prove the following
SDK Activity, actual installed startup, loader authority or Temporal polling.

## Selected protected Case producer source contribution

The private CaseVerificationAttemptOwner and fixed Go observer are available
for isolated source testing. The observer uses the pinned Go 1.26.11 toolchain.
Positive issuance and publication still require the Case accounting participant,
authenticated funding and enrollment, an installed observer and original
worker startup evidence. Current-policy admission remains closed. The two
component relations remain outside ordinary migration registration.

The existing ConfigurationDatabase derives the actual lifecycle TLS peer and
issuer admission on its protected connection. Its registered private phase binds
that owner, connection, transaction, thread/task/process, cancellation and expiry.
Copied registration records or supplied connection handles confer no authority.
Preserve prepare_case_verification_attempt(connection, binding, *, issuer_owner,
selector_bytes, cancel_event) and complete_case_verification(owner, *,
verification_id, reservation_id). Fixed Case issue/reserve/claim methods consume
the registered owner and identifiers, never supplied plans, reports, callbacks
or success flags. Add finite Case branches to existing plan, grant, accounting
and completion readers; preserve every model branch and model-operation join.
Do not manufacture a model operation for Case verification.

Add two unnumbered component relations. Immutable
configuration_case_verification_originals is keyed by deployment, environment
and operation and retains canonical issuer, fixture, registration and signed
artifact originals, bounded to512 KiB. The existing verification plan retains
the actual plan, approved template, import/generation and issuer-context digest.
Immutable configuration_case_verification_observations is keyed by deployment,
environment, verification and attempt and retains exact plan/grant/claim joins,
raw evidence and transcript in an envelope bounded to8 MiB. The report remains
bounded to256 KiB. Completion retains an artifact manifest joining the exact
observation. An unknown result retains measurements and claim liabilities;
reconciliation uses the same originals without another observer execution.

Signed producer-profile and fixture-template artifacts remain distinct from
ordinary PolicyProfile bytes and exclude digests dependent on their containing
release. Protected preparation authenticates the release/import, derives the
complete registration and fixture, then hashes the plan. A selector's expected
fixture digest is a comparison, never authority.

Use the fixed installed, release-bound Go observer with owned pipes and protected
credential descriptors. No PATH lookup, caller-selected executable, endpoint
override or submitted output is accepted. Use the existing pinned Go module and
permitted task-queue, worker-deployment and deployment-version Describe RPCs;
retain exact requests, bounded responses, authenticated identity and timing.
Join genuine enrollment, workload/Pod and installed-entrypoint originals for all
nine observation slots. Poller strings, names and signed build promises alone
are insufficient. Missing startup originals block qualification. Join only the
owned observer's clients and processes, never stop serving workers.

Preserve the 60-second bound, held/revision2 to claimed/revision3 CAS, one
execution, zero children and no uncertain refund. Every Budget field and positive
reservation ceiling remains present; measured successful usage0/0/0/1/0 is
separate from capacity. Recheck issuer, import, recovery, original joins,
cancellation and expiry after waits and before commit. Cancellation or lost
acknowledgment never causes another execution. Fabricated valid records cannot
satisfy completion, and model and Case grants cannot cross profile boundaries.

The source packet owns the four existing ConfigurationDatabase, verification,
accounting and accounting-provenance modules; six new Case verification, original,
observer, accounting, schema and migration modules; the fixed Go observer and
command with their tests; four owner/original/observer/accounting unit suites and
one backend owner suite. Preserve historical migrations and Domain-only owner
checks. Meaningful source controls cover original forgery/substitution, stale
issuer/import/recovery, profile separation, one-use claim, observer provenance,
expiry after waits, cancellation/join and authentic report completion. Native
SQL, installed artifacts and genuine runtime qualification remain separate.

The private Case v4 planner validates the v3 enrollment and its complete history
before counting new rows. Keep the v3 head intact, including the separate two
rows and 96 KiB reserved for close. Count the new 32 KiB head, 16 KiB per tail,
and every positive change to a physical row within 4,096 rows and 64 MiB.
Receipts derive from tails. A bound ledger requires a prior budget row and at
least one charged call for each distinct retained verification.

At preparation reserve space for the 512 KiB original and bounded plan.
At issue reserve grant growth, five tails, the separate 8 MiB observation
and 256 KiB report, and completion with a 1 MiB receipt, another report and
an 8 MiB manifest. Include keys, digests and other fields. Hold, claim,
unknown, completion, reconciliation and revocation consume only their
matching reserves. Neither an uncertain outcome nor a smaller replacement
row frees capacity. Renewal combines revocation with a separately funded
preparation and issue. Exact replay adds no tail or charge.

Require ordered observations of all 30 prior tables and both producer tables.
The initial comparison requires both new tables to be empty. Later comparisons
use a separate v4 digest over 32 tables. Derive the changes from the full
observations and compare each typed key, row hash and length with the plan.
This check operates on detached evidence. Issuance still requires the actual
guarded SQL participant, funding and the installed startup owner. Temporal
[poller metadata](https://pkg.go.dev/go.temporal.io/api@v1.63.5/taskqueue/v1#PollerInfo)
and Kubernetes [owner references](https://kubernetes.io/docs/concepts/overview/working-with-objects/owners-dependents/)
cannot prove which executable ran or which certificate it used.

Verify the composed predecessor and installation order for both producer
relations and the publisher's three admission relations before registration.
Keep historical migrations and callers unchanged. No backfill or reserve
reinterpretation is permitted.

The private reader requires the registered phase and original connection
throughout the scan. Check both advisory guards and already granted
[relation locks](https://www.postgresql.org/docs/18/view-pg-locks.html)
in the current database before and after reading. Require a ShareLock on
each of the 32 relations. Check all aggregates against one 4,096-row and
64 MiB allowance before reading row values. Refuse populated producer
tables at the initial comparison. Verify typed keys, cell bounds, row
digests and lengths during the ordered scan. Never acquire missing locks,
install relations, issue a grant or use this observation as startup proof.
