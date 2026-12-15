# Signed project-model publication mapping

`configuration_project_models.py` owns the bounded declaration used to place an
immutable project-model candidate in a whole signed configuration. The optional
`DeploymentProfile.spec.project_model_publications` collection is nonempty when
present, contains at most 256 mappings, and has one canonical entry per scoped
configuration. Each entry is at most 64 KiB; the whole canonical payload remains
bounded to 1 MiB. Absence publishes no project model and leaves static model
profiles unchanged.

Entries use the existing `canonical_json` implementation. The deterministic
`publication_id` hashes the complete entry excluding that ID. The project
`candidate_digest` continues to hash its original settings and source pins. It
is distinct from the signed whole-payload digest and the review-intent digest.
Canonical ordering is tenant, project, environment, then configuration ID.
Strict integer and identity checks reject coercion, NUL and surrogate text.
The initial profile is a project-owned self-hosted Responses target using
`auth_profile=none`, without credential generation or connection grants.

## Readers and compiler

`parse_project_model_publications(raw_payload=...)` returns immutable bounded
entry bytes and selectors. `mapping_for_publication(raw_authenticated_payload,
publication_id=...)` performs exact lookup. Neither function authenticates its
input, checks current database authority, or establishes model qualification.
The existing configuration-source and assembly policy paths share declaration
checks. The authenticated reference facade additionally joins the exact model,
service and authentication profile, wire revision and environment.

The private `_compile_project_model_publication` consumes original project and
connection revisions, original base profile and draft approvals, target payload,
registry and qualification bytes. It reuses the qualification owner's closed
decoder and the existing draft candidate/source-pin formulas. Q's configuration
and release digests must also equal original B's digests; an internally consistent
rehashed grant/completion chain cannot replace that join. It does not replace
C's original base-profile pin with the later publication digest, insert Q into the
static profile, or permit changed execution inputs through equivalent-looking
hashes. The returned qualification cutoff is the original finite cutoff; it is
not renewable by compilation or retry.

The protected publication owner must itself invoke the real immutable-row and
qualification readers before compilation. Supplied Q bytes, a successful status,
matching hashes, or a constructed result object provide no authority. New or
changed mappings require the original qualification window and current scope,
permission, recovery and revocation checks again after waits at final commit.
The actual current-head owner may carry an exact unchanged active mapping forward
under the selected contract; the compiler accepts no carryover flag. Whole-P
verification, real P-bound gateway loading, complete affected-set checks and
atomic activation remain separate owner responsibilities.

## Internal draft admission component evidence

The separate internal draft-admission component is integrated with 217 destination
source controls and ten retained backend controls. Its corrected browser-activity
prephase uses canonical owner/timeout setup on the same connection and finishes before
foundation admission. Original custody and refresh remain synthetic test seams in
those backend trials. This evidence does not qualify genuine model-save/replay,
publication admission, original revision visibility or public ingress. See the
[component boundary](../design.md#model-draft-admission-component-delivery).

## Selected publication originals

The publication attempt is distinct from the model-probe attempt. Admission uses
the existing project model activate operation with exactly `expected_revision`
and `candidate_digest`. Preserve authenticated session, Origin/CSRF, contract
identity, idempotency and `project.models.manage` checks. Bind the operation to
the exact signed desired P, expected active predecessor and complete affected
mapping set in its first protected transaction; retries cannot choose another P.

Reuse `project_model_operations` and `configuration_verification_plans`.
The existing original domain-enrollment owner produces the plan on its retained
application-database connection. Preserve its exact type and custody checks. Enter
foundation custody, restore PublisherAdmission from the admitted operation and
reauthorize sorted affected projects, then continue the current-source phase before
platform/model locks. The configuration database observer is a separate owner; do
not widen either type gate or manufacture continuation phase attributes. Supplied connections, callbacks, plans and authority flags cannot
substitute for those owners. The generic reader dispatches to separate closed
model and publication parsers without weakening model-probe validation.

The canonical publication plan is at most 64 KiB. It binds operation, candidate
and context identity; authenticated template artifact identity and digest;
original import, configuration, release, desired-generation and review identities;
expected active digest, generation and publication ID; ordered mapping and affected-scope digests backed by
retained original bytes; policy and recovery; designated gateway, registration
and boot identities; original absolute expiry, execution cutoff and signed
budget ceilings.

### Selected activate source accounting

The separate fourteen-path successor uses the actual original domain-enrollment owner, retained
connection and joined task/thread custody. Within one outer transaction, sequential current-source
sections first insert the accepted activate operation and exact five-part idempotency receipt,
then persist its bound whole-publication plan. Source revisions are admitted/1 without a plan
pointer and planned/2 with the exact bound digest. Failure rolls back all three records and both
accounting tails; no intermediate commit or durable unbound operation is permitted.

The closed publication_binding contains plan_sha256, import_sha256, desired_generation,
expected_active_digest, expected_active_generation, expected_active_publication_id, mapping_sha256
and affected_scopes_sha256. The three predecessor fields are all null or all present, with strict
positive generations. The plan’s whole_publication record also carries predecessor generation and
publication ID. Preserve canonical digests, 64-KiB plan/template limits and the 256-mapping bound.

Verify exact fixed SQL originals, authenticated template membership, operation/context and receipt
identity, retained imports and qualifications, reconstructed mappings and physical witnesses.
Historical replay reads its retained plan and accounting tails rather than selecting another
publication from current heads. Current authority and freshness checks remain mandatory for
admission.

Preserve the canonical lock order and final authority/deadline checks, actual positive physical
accounting across all 30 census relations, reserved plan/refusal capacity and global operation-ID
uniqueness. Preclaim refusal retains the plan and rejects matching claimed, unknown or completed
grants. Cancellation does not authorize another attempt after uncertain dispatch.

The fourteen-path source component includes the publication-record test fixture and strict
predecessor/null/generation controls without compatibility defaults. Its current composition and
proof limits are recorded below. Public activate, publication grant/completion accounting and
effects remain closed pending their separate genuine producers and qualification.

Use the distinct `model-publication-relay` registrar purpose and fixed
`/internal/v1/model-publication/execute` endpoint with only tenant, project and
operation selectors. `model-publication-component-v1` means original verification
plus actual whole-P gateway loading; it performs no provider conformance call.
Public successful admission remains closed until the selected control owner
is wired.

The subsequent publication owner must reuse genuine coordinator and allocation
authority, commit a unique claim before effects, and reconcile unknown outcomes
without a fresh attempt or renewed deadline. Signature/artifact verification and
gateway loading occur outside SQL locks. Independent verification must bind
actual P/load/mapping/boot/runtime observations and accounting receipts.
Completion follows joined attempt workers; it does not stop the serving gateway.
The genuine completion feeds atomic whole-publication activation and settlement
of the originating operation against its exact activation receipt. Budget
ceilings are not observed consumption.

## Publication preparation component evidence

The earlier reviewed nine-path preparation component retains 255 unit checks and five
synthetic-table PostgreSQL cases. At that freeze, both private persistence entries refused with
publication_source_admission_unavailable before SQL. Preserve those results, failures and cleanup
limits as historical preparation evidence. The later source-accounting component below supersedes
that implementation description without upgrading the earlier proof. See the [historical component
boundary](../design.md#publication-original-preparation-component-delivery).

## Source-accounting component evidence

The reviewed fourteen-path source-accounting contribution is integrated with the current source.
Admit and plan execute as sequential current-source sections inside one original-owned outer
transaction: operation and exact idempotency receipt at admitted revision 1, then the bound
immutable plan at planned revision 2. Failure rolls back all three records and both accounting
tails. Fixed original readers and historical replay retain the original publication, predecessor,
mappings, qualifications and accounting identities.

Independent review found no remaining scoped findings. Retained evidence contains 940 passing unit
controls and three native checks of the current M71 catalog and original/runtime unenrolled
refusals. Positive transaction and custody seams in the unit tests are synthetic. They do not
establish genuine positive admission or native atomicity and concurrency.

The combined destination cohort passes 1,803 distinct unit cases across the composed components.
This overlaps the retained component cohort and must not be summed with it. The combined
destination native cohort passes 52 distinct selected cases, with joined execution and
independently verified cleanup. This combined cohort includes component checks and does not
establish genuine positive publication admission, ordinary successor registration or installed
qualification. Its count remains separate from the three retained publication refusal checks.
Preserve all failed and successful trials with their own declarations and source identities.

Existing runtime-request, probe and model-completion behavior remains intact. Public activate
stays 503. Publication grant/completion accounting, relay effects, genuine current admission,
ordinary successor registration, installed qualification, allocation, executing-gateway evidence
and atomic whole-publication activation remain separate.

## Selected joint custody prerequisite

The [joint allocation custody contract](budget-allocation-owner.md#selected-joint-allocation-current-custody)
requires separately approved originals and complete bootstrap/local installation
before participating enrollment or current use. Publication locks and verifies
the application gate in its own genuine transaction. Gate mechanics do not
supply missing original producers or replace the existing publication-plan
owner. Preserve the public refusal until all selected prerequisites qualify.

## Successor catalog prerequisite

The unnumbered publication contribution adds `activate` to the current operation kind constraint
while preserving validate, probe and disable. A separate registration contribution follows
accepted source and a fresh inventory binding. Root assigns the migration and postconditions
versions, preserving reserved Archive history and all historical bytes, checksums and
fixed-version fixtures. Current ordinary M71 still excludes activate; an unnumbered constraint
contribution or fixture does not establish ordinary successor registration.

The successor verifier independently declares the complete ordinary and installed
catalogs. It retains relation, column, constraint, index, function, privilege,
RLS, incoming-FK and trigger-link checks, including only the already authenticated
runtime-trigger normalization. Installed verification requires the exact
successor origin, ledger range and actual checksums. It does not accept either
catalog indiscriminately, mutate historical observers or repair catalog drift.

The migration uses the original owner and caller transaction, applies only the
accepted constraint delta, verifies the complete catalog before appending its
ledger entry, and performs read-only replay. It opens no inner connection and
commits no inner transaction. Current fresh-schema and inventory readers advance
together; historical readers and fixtures remain fixed.

Required evidence includes an independently constructed successor expectation,
wrong-catalog and provenance refusals, rollback of both constraint and ledger,
both lock-arrival orders, cancellation and joined cleanup, unchanged populated
rows, and replay without DDL. Fixture SQL does not establish signed installation,
publication authority, allocation or executing-gateway qualification.

## Verification boundary

Focused tests exercise strict shapes, canonical IDs and order, source and target
joins, byte limits, and the existing compilation/reference entry points using
explicitly synthetic declarations. Such fixtures establish comparison behavior,
not qualification, grants, reservations, current C10 authority or activation.
The qualification decoder and authenticated reader are separate implementation
inputs. No public route, database migration, runtime grant, provider call or
credential effect is introduced by this mapping module.
