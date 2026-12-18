# Installed-domain enrollment

The bounded source kernel implements closed records, historical original custody,
inventory checks, storage transitions and reserved closure mechanics. Genuine
forward schema authority and the retained C10 writer remain unavailable, so
positive enrollment refuses. Knowledge/Memory empty-source inventory now has
original-policy authentication before SQL locks and complete seven-table capture;
genuine signed-owner success remains unqualified. Ordinary
fresh successors register enrollment at application M67, followed by invocation
M68 and C10 catalog M69/postconditions 19, and Knowledge/
Memory M3/postconditions 2. Source and disposable SQL checks are separate from
genuine signed fresh-original and installed qualification.
The intended completed owner supplies exclusive allocation ownership over one
physical installed domain. This preparation does not grant spending, publish an
allocation, activate a workload or satisfy cross-domain/current-authority
qualification.
Preserve the existing allocation inventory and retained accounting contracts.

The complete migration catalog is verified before publishing its version and on
replay. All domains reject any runtime-role membership, including noninheriting
membership that still permits `SET ROLE`. Four retained failing regression cases
exercise direct catalog verification and dispatcher replay for Knowledge and
Memory. A second retained regression covers the application enrollment-custody
path that bypasses the ordinary dispatcher, with installation custody as its
control. Both paths now share the membership predicate; the final composed run
passes all 66 SQL cases. Historical application M1–M66 and nonapplication M1/M2
remain unchanged; all 748 related unit cases pass. Independent final review found
no remaining scoped findings. Fresh ordinary installed qualification remains due.

The nonapplication inventory checks pass 273 unit and 98 PostgreSQL mechanics
cases, with independent review and recorded cleanup of all 34 fixture sets.
All 273 unit checks also pass after composition. The fixed reader covers
domain_records and all six budget sources, including rows hidden from runtime
tenant filters. Nonempty sources refuse; no supplied observation creates
authority. Registered M67/M3 closures and application capture remain unchanged.

## Original authority and fixed owner

`journal_pin_sha256` hashes canonical JSON for the complete original `pin_record`
object, exactly `{pin, installation}`, from the fixed database-original owner.
Require canonical retained bytes and exact original locator correspondence; the
pin alone is insufficient. A forward verifier authenticates the unchanged
predecessor plus exact source-defined deltas, never an expected target snapshot.
Historical signed M66/M2 schema origins do not attest an unnumbered forward fixture.
Such a fixture proves mechanics only; positive original-owned enrollment over new
deltas requires ordinary forward integration and genuine matching schema authority.

Select exactly application_db, knowledge_db or memory_db from the actual captured
domain installation owner. A caller selector or connection string is not authority.
Require the genuine protected database/schema originals, exact journal pin,
approved binding, installation operation and recovery identity. Knowledge and
Memory now have independently accepted original-custody preparation; they still
need this separate enrollment and retained-tail producer. No synthetic provenance,
empty-table adoption or copied application authority is permitted.

The custodian-protected enrollment authority is a closed canonical object with
exactly format, purpose, domain, enrollment_id, authority_id, identity,
installation_operation_id, original_authority_sha256, database_origin_sha256,
schema_origin_sha256, journal_pin_sha256, binding_sha256, global_policy_sha256,
window_id, window_start and window_end. The format is
`aep.installation-domain-enrollment-authority.v1`; purpose is
`configuration-verification-allocation-v1`. Domain is one fixed name above.
Identity contains exactly deployment_id, environment_id and recovery_generation.
Use the allocation-owner guide's strict Text512NoNul, Digest and Utc6 grammars;
require window_start before window_end. Bind every field to genuine retained
originals and the actual protected producer, not merely matching digest strings.

Use three fixed custodian filenames: application-domain-enrollment-authority.json,
knowledge-domain-enrollment-authority.json and memory-domain-enrollment-authority.json.
The loader uses the existing protected projection/capture and cancellation model,
not arbitrary caller paths, role names, SQL callbacks or supplied inventories.
Secret material remains outside canonical records and logs. Initial construction
and closure run under the concrete validated migration/original-owner identity.
Runtime roles cannot create or mutate ownership. Preserve fixed search paths,
qualified objects, restrictive grants and FORCE RLS; scope GUCs are filters only.

## Selected application enrollment candidate preparation

The external installation/recovery custodian remains the sole approval and provisioning owner. The
selected product operation prepares a detached candidate for that custodian; it cannot approve or
provision the enrollment original itself.

```python
async def prepare_application_enrollment_authority(
    owner, *, enrollment_id, window_start, window_end
) -> EnrollmentAuthorityRecord:
    ...
```

Require the exact active `_DomainEnrollmentOwner` for application_db, genuine original lineage and
the existing idle, nonoverlapping lifecycle. Accept no caller-selected connection, authority path,
observation, inventory or approval flag. enrollment_id, window_start and window_end are proposals;
validate them with the existing Text512NoNul and Utc6 grammars, including window_start before
window_end. Identical originals and proposal values produce identical candidate bytes without
generating fresh IDs or windows.

Preserve the existing sixteen fields, fixed format and purpose, canonical encoding and maximum
16-KiB size. Derive domain, deployment/environment/ recovery identity and installation operation
from the genuine original owner. Derive original_authority_sha256 from retained original authority
bytes and derive database_origin_sha256, schema_origin_sha256 and binding_sha256 from their
canonical original objects. journal_pin_sha256 covers the complete canonical {pin, installation}
object, including the exact original locator. Preserve its pin UID and genesis version; a current
head with matching content is insufficient.

Derive global_policy_sha256, authority_id and window_id from authenticated original policy content
joined to the exact signed profile and installation input inventory. Those signatures do not
approve the proposed timestamps. Use one shared original-verification path in
domain_enrollment_policy.py; preserve the existing `_prepare` entry's genuine protected-authority
checks, idle-state guards, authority-byte correspondence and rechecks before and after
verification. Candidate preparation neither manufactures an `_EnrollmentAuthority` nor installs
`_inventory_policy`. It does not require application-domain-enrollment-authority.json to exist.

Recheck owner lifetime, original bytes, input pins and verifier identity immediately before
returning the immutable detached EnrollmentAuthorityRecord. Preserve the owner's cancellation,
deadline and joined-cleanup behavior. The returned record and its digest are not current authority
and confer no permission to publish a file or mutate enrollment state.

The custodian independently approves and retains the exact candidate bytes outside the cluster
before provisioning the existing fixed protected application-domain-enrollment-authority.json
file. File protection preserves custody; it does not establish approval. Identical retained
originals support replay and recovery without new identities. Partial, changed or conflicting
originals require explicit custodian disposition; local absence grants no new enrollment or
recovery generation. No product replacement, rotation, journal reset or additional authority
ledger is introduced.

Preparation creates no authority file, SQL enrollment, operation, receipt, head, tail or journal
event. It performs no credential creation or mutation. Existing secret owners retain passwords,
tokens and private keys in protected runtime custody; neither secret values nor secret-derived
hashes enter candidate records, logs or evidence. Existing SQL enrollment and historical replay
continue through their unchanged owners.

Acceptance requires deterministic complete derivation, strict bounds, foreign/expired owner
refusals, original and verifier substitution controls, complete pin/locator correspondence and
cancellation before, during and immediately after verification. Prove preparation succeeds without
the final enrollment authority file and cannot confer authority or cause persistent effects.
Preserve existing enrollment and nonapplication policy-verification controls after shared
verification extraction.

Declared fixtures may supply synthetic custodian inputs and exercise actual product verification,
with retained failures and independent cleanup. Such evidence qualifies those mechanics only.
Genuine custodian approval, independent retention and recovery, matching ordinary schema
authority, installed composition and positive runtime qualification remain separate.

## Selected genuine empty-application bootstrap

An application needs enrollment before its first configuration import. The
[bootstrap](../../src/ai_support/deployment_control/domain_enrollment_bootstrap.py)
accepts an empty installation under the active database owner, protected
enrollment approval and original policy. It checks all thirty fixed source
relations and the head, operation and tail tables. A populated installation
still requires its original inventory. Other domains keep their existing path.

The owner holds the source locks while checking the catalog and row visibility.
A query returning no rows is insufficient when a policy can hide data. The
migration session must see every row, including rows under forced row security.
For an empty database the scanner checks all sources in one statement. It reads
forward accounting columns only on populated budget tables. The owner rechecks
the policy, window and transaction before committing the enrollment records.

The [installed trial](../../tests/integration/test_installed_domain_enrollment.py)
starts with a fresh signed installation. A local test custodian checks the
detached candidate and provisions only the protected approval. An independent
observer checks all sources, the three records and exact receipt replay.
The fixture supplies no head, source history, import or runtime authorization.
The signed M72 trial passed with all thirty sources empty. Separate rollback
checks use controlled policy and expiry failures.

## Records, transitions and replay

One singleton head per physical installed domain binds its immutable enrollment,
deployment/environment/recovery, original authorities, policy and window. It has
monotonic revision/fence, state and tail identity. Immutable operations retain
the closed request and digest, exact expected revision/fence, original inventory
digest, canonical receipt and resulting head identity. An append-only hash chain
retains authenticated operation/receipt/liability changes. Each entry binds its
predecessor digest and complete scope; no history deletion or reset is available.

The closed command contains exactly schema_version 1, action (`enroll` or `close`),
operation_id, enrollment_id, expected_revision, expected_fence and authority_sha256.
Operation IDs use the existing new-operation grammar; revisions/fences are exact
nonnegative safe integers, never booleans. Enroll requires exact absence and 0/0,
then creates enrolled revision/fence 1. Close requires the exact current positive
CAS and increments both into terminal closed state. No rebind, reopen, successor
or implicit recovery adoption is supported. Changed scope or intent conflicts.

The owner captures authentic inventory; callers cannot supply it. The retained
inventory digest covers the source originals observed before this operation.
Capacity separately includes the complete proposed metadata and reserved growth;
never hash an entry into itself or use a digest's small size as original data cost.
Receipts bind the exact original identities, request digest, before/after CAS,
source inventory digest and resulting tail. They are historical evidence only.
An exact original operation retry returns its immutable receipt, even after
closure, without appending or granting new use. A changed digest conflicts.
Actual protected-owner authentication and original scope still apply to replay.

## Finite closure capacity

Retain exactly two enrollment-operation slots: one enroll and at most one close,
unique by action and enrollment. Readback, assembly acknowledgment and retries
are observations, not new commands or aliases. Reserve the close operation and
tail slots atomically with enrollment. Ordinary mutations cannot consume them.
Closure advances the head and appends its receipt/tail without scanning or
settling all liabilities and without requiring ordinary spare capacity.

Bound each complete canonical operation or tail record to 16 KiB and the head
to 32 KiB. These small records contain an inventory digest, not the entire source
inventory. Reserve two additional rows and 96 KiB for close, including conservative
head growth. At every admission, materialized plus reserved future rows must be
at most 4,096 and bytes at most 64 MiB. Include original source rows, new metadata
and all retained liabilities; these are not independent per-table allowances.
Preserve the existing separate canonical accounting-observation size bound.

C10 obligations reserve the existing inventory `_reserves` completion-growth
allowance plus one 16-KiB tail row per remaining possible transition:
issued to held to claimed to unknown to completed, and independent one-time
revocation. An issued unrevoked grant needs at most five future tail slots;
completed unrevoked needs one; exact replay needs none. Charge the initial tail
and all future slots atomically with new admission. Completion, unknown marking
and revocation consume pre-reserved slots after closure without new spending
authority. Preserve original authentication, deadlines and conservative charges.

Physical retain can repeat without a finite small count. Such nonterminal
observations consume ordinary bounded capacity; exhaustion denies additional
admission and retains existing charges. Terminal release requires its own finite
pre-reserved evidence/journal/outbox/tail contract. The initial configuration
verification profile denies unsupported physical ownership until that producer
exists; it never promises unlimited retained-tail growth or refunds uncertainty.

## Selected retained C10 provenance participant

Strengthen the existing configuration-accounting capture through a fixed private
provenance reader. Keep ConfigurationBudgetObservation and the existing inventory
observation unchanged. This reader validates historical originals; it neither
issues current authority nor removes the positive-enrollment refusal. The later
tail writer remains a separate prerequisite.

The reader takes only the existing owned connection, deployment and cancellation/
deadline check from its caller. Fixed SQL covers every retained grant in that
deployment and joins its root ledger, reservation, immutable publication import
and PublicationLoaderInputs, verification plan, template bytes, admitted model
operation and any claim/completion. Preserve exact canonical bytes and digests,
unique grant/reservation identities and the tenant/policy/window root shared
across environments. Missing, foreign, ambiguous or inconsistent originals refuse.

For each plan, require its original import/generation, canonical record digest,
template digest and admitted-operation context digest. Parse the original model
operation and context through their existing contracts; compare its immutable
identity and configured settings without borrowing publisher admission or
reauthorizing historical liabilities as new work. Validate the template's exact
membership and bytes in the retained authenticated import, and compare every
derived plan field, fixture identity, budget and deadline. Do not derive a fresh
plan using today's clock. Expired historical grants still carry their retained
charges and terminal-reconciliation obligations.

Reuse the existing claim, completion, policy, maxima and source-growth validators.
Retained M31 evidence is joined when actually present; a genuine inline import
does not require fabricated M31 rows. Count original source content once across
the shared bounds, retain the existing accounting envelope and fail before an
oversized row is materialized. No signature subprocess, listener, network call,
caller-selected relation, callback effect or supplied success flag is introduced.
Terminal-tail admission must later consume genuine results under the same owner
and enrollment guard; a detached diagnostic can never authorize its writes.

## Guard ordering and complete writer coverage

Acquire the existing outer admission guard, then the domain enrollment guard,
fixed source-relation locks and enrollment head before allocation, project and
sorted root-to-leaf envelope locks. Each protected outer owner enters this order
after identity/schema verification and before its first old authority or row
lock. Never acquire an earlier guard late. Nested functions and triggers verify
an already-held guard and reject missing admission; they cannot repair omitted
ordering after a statement, relation or tuple lock. No network runs under SQL locks.

| Current entrypoint | Required interception |
| --- | --- |
| domain_budgets budget_partition, budget_reserve and store.reserve | Guard before allocation/partition/budget_lock; conserve source and closure capacity. |
| Historical budget request alias | New alias is a capacity mutation; exact original replay appends nothing. |
| budget_fence | Guard before allocation lock; terminal append uses its reservation. |
| resource_reservations store reserve, retain and release | Guard before `_locks`/`_vector`; preserve sorted pool, tenant, project, vector and parent order. |
| resource_partition, resource_vector_guard, resource_reservation_guard, resource_account, resource_vector_effects | Cover direct SQL and nested effects; reject an unguarded mutation. |
| configuration_verification issue_verification and `_debit_budget` | Immediately after owner transaction setup, before `_admit_current_operation` in both transactions. |
| reserve_verification, claim_verification_send and `_dispatch_deadline` | Before environment/project/grant locks; current admission for new use. |
| mark_verification_unknown, complete_model_verification and revoke_verification | At every outer transaction, preserving terminal authority, deadlines, charges and reserved growth. |
| configuration_model_control `_store_plan` and execute | After owner setup, before relay/project/candidate locks; unchanged replay is inert. |
| configuration_database `_original_transaction` and publication `_lookup_import`/`_commit_import` | After original/schema verification, before platform locks; budget new import/head growth. |
| prepare_pending_publication, activate_publication and model_gateway handle_load | At each positive-use transaction before publication/project/environment locks; current helper verifies an already-held guard. |

Historical status reads remain non-authorizing. Future tenant-policy, initial
resource-partition and protected release-evidence publishers must join this same
prologue; their existing storage or fixture SQL is not a genuine publisher.
Forward definitions replace current SQL without editing frozen historical source
or leaving an alternate unfenced callable path. The explicit fixture and ordinary
M67/M3 registration share one catalog definition. Later writer contributions need
their own serial forward registration after the accepted head.

## Assembly and qualification boundaries

Later assembly proceeds application, knowledge, then memory. Persist one original
intent in the existing protected journal before mutation. Require exactly three
distinct original acknowledgments and canonical receipts, with independent current
head/fence/inventory/tail readback. Partial, interrupted or canceled work retains
all fences and resumes the same intent; there is no compensating reopen. Retain
tail history when refreshing observations. A complete assembly is historical,
not a simultaneous cross-database snapshot or current spending capability.

The bounded assembly source component is integrated. Its retained qualification
contains 190 distinct cases: 188 source unit cases repeated installed and two
installed storage cases using the actual SDK/TLS witness/MinIO with explicit
enrollment/custody doubles and synthetic genesis. This establishes the declared
storage and replay mechanics; genuine original custody, SQL enrollment and
complete operational assembly remain unqualified. Earlier failed trials and
their cleanup records remain retained.

The first kernel qualification must prove actual original custody, populated
predecessor preservation, exact replay versus alias, both lock-arrival orders,
direct-SQL bypass refusal, maximum ordinary capacity followed by successful close,
C10 terminal reconciliation at exhausted ordinary capacity, rollback/lost replies
and unchanged accounting. Keep fixtures, source, ordinary installed artifacts and
runtime qualification separate. Positive allocation publication, physical release,
genuine operational three-domain assembly and full TEN-08 remain unfinished product work.

[Installation custody](domain-installation-custody.md) records the separately
accepted original preparation. The bounded kernel has source-level acceptance;
installed positive enrollment and runtime acceptance remain unavailable.

## Selected ordinary fresh-installation successor

The bounded contribution registers the existing kernel in application M67
with postconditions version 17, and Knowledge/Memory M3 with postconditions
version 2. Its exact predecessors are application 66/16 and nonapplication 2/1.
Preserve every historical migration unit, referenced source byte and checksum.
Newly registered source closures become immutable historical definitions too;
later C10 storage changes require their own forward definitions, not edits to M67.

Historical migration closure includes its fixed data dependencies. M39 retains packaged
human-access.json, while current consumers use current-human-access.json. Validate the
historical resource before ordinary Application dispatch and wheel acceptance without
changing historical Python checksums. A data split restores deterministic historical
replay; a separately registered forward contribution owns later permission SQL. Preserve
Archive M72's selected allocation and reverify the actual accepted prefix before
allocating that contribution.

Use `migrate_application_enrollment`, `migrate_knowledge_enrollment` and
`migrate_memory_enrollment` with `(connection, ledger, runtime)`. Each requires
the exact predecessor ledger, validated fixed owner/migration/runtime identities
and the existing transaction. Apply one canonical DDL definition, verify the
complete resulting catalog, then append the version atomically. The explicit
fixture installer shares those definitions but supplies no original authority.
Replay verifies the complete catalog rather than trusting a version row alone.
Keep current source-owner refusals until each actual writer is implemented.

Register ordinary dispatch, inventory source closure, target counts, checksum
bounds and catalog verification together. The M3 fixed source set includes
`domain_records` and all six budget tables. Add only fixed-owner SELECT visibility
using the existing M61 pattern: permissive SELECT to the fixed owner, constrained
by `SESSION_USER` equal to the fixed migration login. Keep FORCE RLS, existing
scoped runtime policies and grants. Do not add runtime privileges, BYPASSRLS or
caller/GUC-derived authority. The enrollment guard locks all seven source tables.

Fresh signed manifests retain an absent predecessor. The actual migration
capture, schema child and database-original initializer produce new originals
for exactly the new catalog. Never project an M66 original from an M67 origin.
Historical M66/M2 evidence remains historical. Ordinary package capture and
fresh signed schema/database creation need separate genuine qualification;
unit dispatch and SQL fixtures do not establish it.

This contribution does not upgrade an existing physical M66/M2 database. That
accepted follow-on needs separately authenticated original and target releases,
complete historical-prefix equality, a protected forward-purpose record and
immutable successor provenance. Its prepared/dispatched/complete witness must
reconcile lost replies without blind redispatch; historical originals stay intact.

The nonapplication inventory reader follows the catalog contribution. It consumes
only the active original owner and its guarded connection, binds actual protected
policy/deployment/window inputs before SQL locks, and inventories exactly those
seven sources. First support is genuinely observed empty sources; nonempty generic
records or unsupported liabilities refuse. C10 retained joins/tails, positive
allocation, assembly and runtime remain separate work. An inventory observation
grants neither allocation nor spending authority.

## Current invocation successor

Application M68/postconditions 18 follows the immutable M67 enrollment unit.
Knowledge/Memory remain M3/postconditions 2; their source correspondence selects
the exact M67 unit rather than the latest application migration. Current catalog
checks include invocation custody, while historical M66-to-M67 tests retain their
actual predecessor. No old origin is projected from a new installation. The new
source passes 429 unit, 46 migration, 56 ordinary-migration HTTPS and 66 enrollment
cases. Signed fresh-original and installed qualification remain separate.

## Retained provenance source evidence

The retained C10 provenance reader is integrated with accounting and inventory.
Fixed historical joins cover every root/grant, original publication/import/plan,
template and admitted operation, plus actual optional M31 evidence. Missing or
inconsistent originals refuse; historical expiry does not erase liabilities.
The reader preserves the 1,024-grant joined envelope and shared 4,096-row/64-MiB
source bounds, avoids duplicate charges for the existing 23 sources and requires
additional source locks to be held already. It adds no current spending authority.

Independent review found zero scoped findings. Retained evidence covers 428 unit
and 34 PostgreSQL cases, with 13 fixture resource sets absent. These SQL cases use
the immutable M66 prefix and an explicitly declared future SELECT policy fixture;
the original M67 source-guard refusals remain retained. Ordinary forward migration,
genuine positive enrollment, complete tail custody and installed qualification are
still required. A separate combined integration run passed all 442 focused tests.

## Selected current C10 catalog and footprint

The selected next application suffix is M69/postconditions 19, following exact
immutable M68. Its C10 catalog contribution adds only the permissive SELECT policy
`c10_accounting_original` for the exact owner on `aep.project_model_operations`,
with `SESSION_USER` equal to the exact migration login and no `WITH CHECK`.
Preserve FORCE RLS, existing policies, runtime grants and immutable triggers.
Forward definitions also add the existing statement-level enrollment guard to
that relation and actual M31 `aep.configuration_evidence`; retain M31 owner-only,
non-RLS semantics. Verify the entire resulting catalog on append and replay,
with exact predecessor, ledger lock and savepoint rollback. Historical migration
and source-closure bytes remain immutable. This suffix is now integrated with the bounded evidence below.

The later current-owner prologue covers the old 23 fixed sources followed by
these two additions, before enrollment-head/allocation/platform/project/grant
locks. Reject pre-held source/head locks; acquire outer lifecycle/domain guards
first and then SHARE locks. Existing frozen enrollment-guard definitions stay
unchanged. Current operation writers and M31 retention need this early prologue
and source-growth admission; unsupported writes remain refused until integrated.

Physical accounting counts each relation/primary-key row once, including all
operation fields and M31 metadata/blob fields. Bound operation context to 256 KiB,
retain M31 per-blob limits and its 16-MiB envelope, and enforce the shared
4,096-row/64-MiB limit before materialization. Repeated references do not duplicate
charges; distinct equal-content rows remain distinct. Reserve mutable operation
growth once alongside existing completion and terminal liabilities. Exact replay
adds no growth. Preserve the existing four-value accounting interface and the
23-key public diagnostic observations; a private transaction-bound 25-source
footprint must feed future admission directly. A diagnostic copy grants no authority.

## Current C10 catalog evidence

The current application catalog is M69/postconditions 19. It appends the exact
owner-only SELECT policy and two statement guards after immutable M68; runtime
privileges do not expand. Independent expected catalogs include outgoing and
incoming foreign-key definitions and internal trigger linkage, including three
incoming constraints and twelve triggers. Append, replay and savepoint rollback
verify the complete catalog. Knowledge/Memory remain M3/postconditions 2 with
their exact historical M67 source correspondence.

Independent review found zero scoped findings. Retained evidence covers 444 unit
and 218 native cases; 56 fixture resource sets are absent. Thirty-eight signed
installation/configuration cases are collected but unrun pending an exact current
ordinary wheel. Original negative controls remain retained. This establishes the
forward catalog mechanics, not genuine enrollment, early 25-source prologue,
source growth, retained tails, installed behavior or an enabled writer.

## Retained-tail and current-source preparation

The integrated retained-tail preparation uses four new pure record/transition/test
files. Keep aggregate counters in a head bounded to 32 KiB and each grant's latest
snapshot/reserve in its tail bounded to 16 KiB. Exactly one enroll and at most one
close operation coexist with an independent C10 tail chain. Separate outer grant
record hashes from inner grant hashes, and transfer actual source growth separately
from metadata charges. This preparation retains unused slack attributed to its
original grant; it introduces no reclamation action or borrowed reserve. Existing
v1 consumers stay unchanged until separate forward/storage adoption, with no shim.

The private 25-source capture counts every physical operation and M31 row,
including rows unreachable from a grant. Qualification and disablement audit/outbox
rows lie outside that fixed set; their explicit guard/accounting prerequisite must
close before enabling those writers. The first capture pack keeps unsupported
writers refusing and claims no whole-writer closure.

The private capture now retains an actual original-owner connection, transaction
identity, lineage and savepoint-aware lock custody. It rejects pre-held source or
later head locks before entering the prologue, requires the exact owner and
migration identities, and rechecks custody after SQL waits. Every physical row
is counted, including unreferenced operations and evidence. The 4,096-row and
64-MiB aggregate limits apply before materialization; the public 23-source
diagnostic projection and four-value accounting interface remain unchanged.

Independent reviews found zero findings in the pure tail and private capture
contributions. The combined current-source unit check passes 1,304 cases across
these components and capability records. Retained capture evidence separately
includes 46 PostgreSQL cases with fixture authentication and temporary-table
scanner controls explicitly identified. Neither result establishes genuine
enrollment, ordinary runtime-writer authority, attributed growth admission,
stored v2 tails or installed qualification. The later storage and writer owners
must supply those transitions; diagnostic totals alone cannot authorize them.

## Unnumbered C10 storage preparation

The unnumbered C10 v2 storage owner, forward definitions and independent catalog verifier are
integrated. They retain the actual owner connection and lease, verify complete history and
latest grant membership, enforce CAS and original replay, and roll back source/head/tail work
under the owning savepoint. Positive source growth remains refused. Root integration passes 646
unit cases; 34 retained PostgreSQL cases separately exercise storage mechanics with explicit
original-authentication and source-observation fixture seams. These checks do not establish
genuine enrollment, ordinary writer authority, numbered registration or installed runtime
qualification. Existing historical migrations and v1 consumers are unchanged.

## Reviewed current source and storage composition

The pure source-tail/reserve component and fourteen-file physical/storage owner
are now integrated together. The private capture covers 30 fixed sources and
derives actual positive row growth without shrink refunds. One opaque original
owner, lease, backend and transaction participant owns the source and metadata
savepoint; missing persistence or changed custody refuses and rolls back.
The complete mixed history retains original operation, send timestamp, Q,
completion, report and blob joins, exact replay and exclusive attribution.

The unnumbered v3 preparation requires the complete M69 predecessor and empty
enrollment metadata. It preserves historical v2 migrations and runtime grants;
nonempty old heads refuse without conversion. Ordinary and installed-source
catalog expectations are derived independently from the declared predecessor
and exact source delta. Privileged SQL role custody remains an explicit boundary.

Independent review found zero scoped findings. Retained component validation
passes 1,137 cases, with all 31 container, volume and directory sets absent.
The combined integration check passes 1,381 unit cases across this composition
and chart closure; these counts overlap. PostgreSQL cases substitute original
authentication and installed-source provenance explicitly; detached Q and
synthetic capacity controls establish mechanics only.

Genuine runtime-owner continuation, atomic Q consumers, numbered registration,
ordinary writer authority and signed installed-product qualification remain
separate. No completed original operation or current authority is inferred from
fixture positives, and earlier failures remain retained.
