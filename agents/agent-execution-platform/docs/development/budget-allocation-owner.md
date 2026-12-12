# Original-owned budget allocation preparation

This guide specifies a private application-only prerequisite for the existing
allocation owner. Its loader, inventory and original facade are implemented
with 501 passing focused unit tests and independent source review. The implemented
M61/postconditions-11 catalog passes 809 affected offline checks. Separate native
trials pass three migration, 124 schema and seven original-custody cases; the
verification section records their environment and cleanup limits. The later
publisher, cross-domain authority and full delivery remain unqualified/unassessed;
existing desired-import, accounting and reservation evidence retains its scope.

The initial profile is `configuration-verification-only-v1`. Its observation has
`coverage="application_only"`, `complete_allocation_accounting=false` and
`qualified_for_runtime=false` unconditionally. Empty tables, valid credentials,
matching hashes and successful reads do not establish allocation authority.
The existing `configuration_verification._require_current_policy()` continues
to reject unconditionally with `configuration_current_policy_unavailable`.
No public route, current head, register/publish stub, spending allowance,
saved-agent activation or executing-runtime owner is added by this prerequisite.

See [FEAT-034 and FEAT-017](../design.md),
[original database custody](configuration-database.md),
[retained accounting](configuration-budget-accounting.md),
[tenancy and projects](../contracts/behavior/tenancy-and-projects.md) and
[physical reservations](resource-reservations.md). Authenticated tenant/global
configuration content and the pure allocation projection remain evidence of
their existing boundaries, never a substitute for current allocation.

## Immediate ownership and interfaces

The implemented preparation has these three production and three test owners:

- `src/ai_support/deployment_control/budget_allocation_authority.py`: fixed
  protected loader and recheck, `_load(owner) -> _AllocationAuthority`.
- `src/ai_support/deployment_control/budget_allocation_inventory.py`: fixed
  catalog, capture and detached immutable result,
  `_capture(connection, *, original, authority, check)`.
- `src/ai_support/deployment_control/configuration_database.py`: add the fixed
  `async observe_budget_allocation_inventory(self)` operation.
- `tests/unit/test_budget_allocation_authority.py`,
  `tests/unit/test_budget_allocation_inventory.py` and
  `tests/integration/test_budget_allocation_inventory.py`.

The loader accepts only the exact active original configuration owner. The
capture helper is internal to that owner; its connection, captured original,
authority and check method cannot come from an external caller. The facade
accepts no SQL, relation selector, alternate target, callback, supplied snapshot
or authority flag. Reuse the original `_invoke`/`_refresh`, one cancellation
Event, existing finite deadline and joined child cleanup. An observation cannot
be reused as admission in a later transaction.

Read `budget-allocation-authority.json` only beneath the original installation
custody root, through its protected-file owner: an owner-only regular, single-link
file with no arbitrary path parameter. The original installation
custodian provisions it after explicit approval for this allocation business
purpose. Migration credentials, table ownership and an empty database confer
no such permission. Recheck exact bytes, identity, provenance and protected
custody after waits and before exit; do not manufacture or repair missing
authority. Existing secret handling and cleanup exceptions remain unchanged.

## Closed immediate records

Both records are exact native dictionaries with exactly the fields below;
arrays are exact native lists. All fields are required and nonnullable.
Serialized records are nonempty exact bytes, at most 1 MiB, strict UTF-8 with
duplicate keys rejected, depth at most 32 and at most 100,000 nodes. They must
equal the original RFC 8785 `canonical_json` bytes. Reject coercion, booleans as
integers, extra fields and Unicode normalization.

The intrinsic grammars do not supersede stronger validation at each original
source:

| Grammar | Exact boundary |
| --- | --- |
| Text512NoNul | Native string, 1–512 Unicode scalar values, strict UTF-8, no U+0000. |
| ReviewText512 | Native string, 1–512 Unicode scalar values, strict UTF-8; retained repository binding IDs may include JSON-escaped U+0000. |
| NewOperationId | ASCII `[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}`; new allocation operations only. |
| OriginalInstallationOperation | Lowercase canonical UUID, with `str(uuid.UUID(value)) == value`; no extra version, variant or nonzero restriction. |
| Digest | Exactly 64 lowercase hexadecimal characters. |
| Utc6 | Real Gregorian UTC time `YYYY-MM-DDTHH:MM:SS.ffffffZ`, years 1–9999, no leap second. |
| Nat | Exact integer 0 through 2^53−1. |
| Pos | Exact integer 1 through 2^53−1. |
| FinancialVector | Exactly `tokens`, `tool_calls`, `cost_microunits`, each Nat. |

New UTC6 fields do not narrow or rewrite retained original timestamp grammars.
The installation operation is the original installation intent's operation,
not the database or schema operation. Scope, recovery, global authority/window
and retained accounting identifiers keep their actual original no-NUL grammar.
The review binding exception follows the existing review owner and binding
schema; it permits neither SQL text insertion nor sanitizing a retained value.

### AllocationPurpose: exactly 16 fields

| Field | Value |
| --- | --- |
| format | `aep.installation-budget-allocation-authority.v1` |
| purpose | `configuration-verification-allocation-v1` |
| profile | `configuration-verification-only-v1` |
| operation_id | NewOperationId |
| original_authority_sha256 | Digest |
| database_origin_sha256 | Digest |
| schema_origin_sha256 | Digest |
| installation_operation_id | OriginalInstallationOperation |
| identity | Exactly deployment_id, environment_id, recovery_generation, each Text512NoNul |
| binding_sha256 | Digest |
| global_policy_sha256 | Digest |
| authority_id | Text512NoNul |
| window_id | Text512NoNul |
| window_start | Utc6 |
| window_end | Utc6 |
| review_sources | 1–256 closed review-source objects |

Each review source contains exactly `source_environment_id: Text512NoNul`,
`repository_binding_id: ReviewText512` and `review_policy_digest: Digest`.
Require strictly ascending unsigned byte order of
`canonical_json([source_environment_id, repository_binding_id, review_policy_digest])`.
Reject duplicates or unsorted input rather than sorting an invalid carrier.

Join the authority digest to exact `original-authority.json` bytes; database,
schema and binding digests are respectively the hashes of canonical
`payload.origin`, `payload.schema.origin` and `payload.binding`.
Join installation operation and every scope field to the authentic original.
The new purpose operation differs from the installation, database and schema
operations. Join global-policy digest, authority and window to genuine retained
private original content, and each review-source triple to its genuine reviewed
import. A digest match alone is not provenance.

The loader checks installation/database/schema lineage. The fixed SQL capture
joins global and review claims to genuine retained imported originals; absence
is `budget_allocation_original_unavailable`, never empty-inventory success.
Require `window_start < window_end`. Later positive current use must use the
actual database clock inside that interval. Neither purpose capture nor
application observation grants an effect.

### BudgetAllocationInventory: exactly 20 fields

| Field | Value |
| --- | --- |
| schema_version | Exact integer 1 |
| coverage | `application_only` |
| deployment_id | Text512NoNul |
| environment_id | Text512NoNul |
| recovery_generation | Text512NoNul |
| database_origin_sha256 | Digest |
| binding_sha256 | Digest |
| schema_origin_sha256 | Digest |
| catalog_sha256 | Digest |
| observed_at | Utc6 |
| source_sha256 | Digest |
| row_counts | Exactly the 23 qualified table names in the catalog below |
| source_bytes | Exact integer 0–67,108,864 |
| inventory_bytes | Exact integer 0–67,108,864 |
| closure_reserved_bytes | Nat; maximum of the two closure byte reserves below |
| closure_reserved_rows | Exact integer 0–1,024 |
| verification_maxima | 0–1,024 closed original-root summaries |
| unsupported_owners | Sorted unique subset of the five labels below |
| complete_allocation_accounting | Exact boolean false |
| qualified_for_runtime | Exact boolean false |

All 23 row-count keys are present, including zero counts; each is an exact
integer 0–4,096 and their sum is at most 4,096. Neither remote databases nor
future allocation tables are fabricated as zero entries.

Each maxima item has exactly `root_ledger_id`, `tenant_id`, `policy_id`,
`window_id` (Text512NoNul), `policy_revision` (Pos), `policy_sha256` (Digest),
`caps` and `charged_maxima` (FinancialVector), `grant_count` (1–1,024) and
`unfinished_grant_count` (0 through grant_count). Order strictly by canonical
`[root_ledger_id]` bytes and reject duplicate roots. Original full joins and
provenance checks remain mandatory. Charged maxima equal the sum of unique
original grant maxima and fit each root's independent caps. Total grant count
is at most 1,024; total unfinished count equals closure_reserved_rows.

| Unsupported-owner label | Exact interpretation |
| --- | --- |
| tenant_policy_claim | Any retained tenant policy row; content is not allocation authority. |
| domain_budget_claim | Any retained ownership in the six domain tables, even with zero spending. |
| physical_allocation_claim | Any tenant/project allocation, reservation, vector, journal, outbox or release evidence; also a pool with nonzero partitioned/charged amounts. |
| unlinked_verification_history | Valid original verification history without a genuine future allocation-to-grant association; never backfill one. |
| foreign_configuration_scope | A protected configuration row belongs to another deployment. |

The label list is strictly ASCII-sorted and unique. Empty unpartitioned,
uncharged physical pools alone do not create the physical label. Corrupt,
missing, ambiguous or overflowing original history fails; it is not silently
omitted from the list. False result flags remain false even when the list is
empty.

Capture all rows in all 23 application relations. The existing original
accounting reader derives source_bytes and maxima for the authentic deployment
across all its environments. Foreign deployment rows remain fingerprinted and
counted, force the foreign-scope label, and cannot become spare capacity.

## Fixed owner catalog and visibility

The catalog below is closed. Its source owners are the foundation migration
(`tenant_budget_policies`), `domain_budgets` (six financial relations),
`resource_reservations` (eight physical relations), and original configuration
publication/verification (eight protected relations). No new spending ledger,
role, runtime grant or arbitrary query facility is introduced.

On the 15 existing FORCE-RLS relations, select the fixed
`allocation_inventory_original` policy: FOR SELECT TO the exact installed
nonlogin owner, USING `session_user =` the exact installed migration login,
permissive true, no WITH CHECK. Retain FORCE RLS, all existing ACLs and policies;
do not use BYPASSRLS, mutable caller GUCs, wildcard relations or RLS disabling.
The eight protected configuration relations use their existing protected owner
boundary. Supporting tenant/project scope relations retain their existing
ownership; they do not gain this policy or a place in the inventory count.

This is not a SQL sandbox against a malicious DDL-capable table owner. The
protected original operation exposes only its fixed catalog and queries. Its
business-purpose check and genuine custody are separate from SQL privileges.
Scoped FORCE-RLS reads cannot otherwise establish global table completeness.

After original owner/schema admission, take the deployment allocation guard
and SHARE relation locks in ascending qualified-name order, before the original
platform guard/SHARE row and sorted environment guards. Complete external
refresh before SQL locks. All fixed captures occur within this transaction;
do not use row-lock tricks to bypass RLS. Preserve the original two-second
lock, five-second statement and ten-second transaction bounds and at-most
60-second owner lifetime, with stricter original deadlines taking precedence.
Locks affect contention and timing and are not non-intervening trial evidence.

The existing schema verifier does not yet accept this new policy. Its exact
catalog, fresh-installation postconditions, actual serial migration and package
inventory must be composed by their owners before any positive inventory trial.
Preserve historical migration bodies. Source preparation cannot claim that
an absent policy or migration has been installed.

Select forward application migration 61 and fresh-installation postconditions
11 for the exact 15 existing FORCE-RLS inventory relations. Preserve every
historical migration body and existing policy/ACL; add only the fixed permissive
SELECT policy for the checked owner role, with SESSION_USER equal to its checked
migration login and no WITH CHECK. The migration obtains those two identities
from the already admitted original connection, validates their exact role grammar,
and changes no tenant/project scope relation or protected configuration relation.
It must require the complete predecessor through 60 and retain normal atomic
rollback and replay behavior.

The current application schema verifier must compare the complete old-plus-new
policy sets, including names, commands, roles, permissiveness, USING and WITH
CHECK, and retain all ownership, ACL and FORCE-RLS checks. Domain-budget
verification takes a required explicit allocation_migration_role argument:
the checked migration role for current application verification, and None for
the unchanged knowledge/memory domains or explicitly frozen predecessor test
cohorts. No default argument or legacy production path is added. Current original
application admission always supplies the authenticated migration role and
requires target 61/postconditions 11. Historical fixture verification is not
current installation acceptance.

Update the packaged migration inventory, strict inventory parser, migration
artifact producer, schema provenance projection and checksum bounds together.
Fresh installation accepts only the new exact target; no automatic authority
replacement, schema upgrade or existing-original repair follows. Native SQL
checks must prove all 15 policy definitions, unchanged runtime visibility,
cross-tenant original visibility, rollback/replay, drift refusal and the seven
original-custody cases. The implemented catalog and retained native trials satisfy
this bounded prerequisite; they do not enable positive allocation or upgrade an
existing original installation.

PostgreSQL 18 defines permissive policy combination and owner FORCE-RLS behavior
in [CREATE POLICY](https://www.postgresql.org/docs/18/sql-createpolicy.html) and
[row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html).
The [session identity contract](https://www.postgresql.org/docs/18/functions-info.html)
distinguishes SESSION_USER from CURRENT_USER after SET ROLE. These documented
semantics support the selected policy; the declared SQL checks now supply
bounded catalog/deparser evidence on the frozen candidate.

The appendix specifies each table's exact key, ordered columns, SQL types and
nullability. Compare actual catalog against those source-owned descriptors;
do not bless an observed catalog merely by hashing it. PostgreSQL internal
type names are text, int8, bool, timestamptz, bytea, jsonb and _text for the
respective descriptor types text, bigint, boolean, timestamptz, bytea, jsonb
and text[]. No inferred aliases or discovery fallback is accepted.

## Lossless fingerprint and cost protocol

Use `application-original-cell-bytes-v1`. A typed cell is exactly
`{sql_type, is_null, value}`, with the descriptor's type and an exact boolean.
SQL nullness comes from an explicit `column IS NULL` result, never Python None.
SQL NULL requires a nullable descriptor, `is_null=true`, `value=null`, and
zero content bytes. Non-null empty content remains distinct.

| SQL type | Non-null value and charged content |
| --- | --- |
| text | Exact SQL native string, strict UTF-8 without NUL; charge all UTF-8 bytes; at most 1 MiB. |
| bigint | Exact signed-64 ASCII decimal string, no plus, leading zeros or negative zero; charge its digits. |
| boolean | Exact boolean; charge four bytes for true or five for false. |
| timestamptz | Genuine finite SQL instant rendered Utc6; charge 27 bytes; no naive/infinite value. |
| bytea | Closed `{octets, sha256}` over the whole genuine raw value; charge every raw byte. |
| jsonb | Closed `{utf8_octets, sha256}` over entire exact UTF-8 `column::text`; charge every byte, at most 1 MiB. |
| text[] | Closed `{utf8_octets, sha256}` over entire exact UTF-8 `array_to_json(column)::text`; charge every byte, at most 1 MiB. |

For JSONB and arrays, do not decode through float, reconstruct, normalize or
reserialize before hashing. Business validation remains at the original owner;
the fingerprint establishes neither validity nor permission. Raw signed bigint
representation does not make a negative quantity a valid allocation amount.

The exact SQL NULL JSONB cell preimage is:

```json
{"is_null":true,"sql_type":"jsonb","value":null}
```

A non-SQL-null JSONB null has the four UTF-8 bytes `null`; its content digest is
`74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b`.
Its exact typed-cell preimage is:

```json
{"is_null":false,"sql_type":"jsonb","value":{"sha256":"74234e98afe7498fb5daf1f36ac2d78acc339464f950703b8c019892f982b90b","utf8_octets":4}}
```

Require separate expected-preimage controls for those two cells. There is no
non-SQL-null JSONB exception using bare `value:null`.

Bound lengths before materialization where possible. Server-side hashes still
read and charge full raw content. The two aggregate budgets are independent:
`source_bytes` preserves the original joined `_SOURCE_BYTES` sum, including
every repeated import per grant; `inventory_bytes` counts each actual column
occurrence in the complete fixed-table scan before hashing, including bytea,
text and JSONB. Neither is hash-projection size, physical RAM, CPU time or all
network framing. Digests cannot erase content cost or future mutation growth.

Per-bytea-column limits are fixed in the appendix. Original stricter semantic
limits still apply, including canonical-record limits even where transport
permits a larger value. Capture rejects any per-cell excess, either aggregate
above 64 MiB, more than 4,096 inventory rows, more than 1,024 original joined
grants, or detached observation above 1 MiB. There is no partial result.

Hash each canonical typed cell. Hash each row's canonical closed object
`{format, table, key, cells}`, where format is
`aep.budget-allocation-inventory-row.v1`, table is its qualified name, key is
the ordered typed primary-key cells, and cells is the ordered cell-hash list.
Primary-key cells are never null. Order tables by ASCII qualified name and rows
by unsigned canonical key bytes, independent of database collation; duplicate
keys refuse rather than coalesce. Columns retain declared order.

Catalog preimage fields are exactly format
(`aep.budget-allocation-inventory-catalog.v1`), database_name
(`application_db`), inventory_version (`application-original-23-v1`),
binding_sha256, schema_origin_sha256, column_read_encoding, tables,
allocation_select_policy and limits. The policy object has exactly name,
command, target_role, session_user_equals, permissive, with_check and force_rls
with the values defined above. Resolve actual role names using the original
binding's `[a-z][a-z0-9_]{0,62}` grammar; no runtime placeholders.
The limits object contains exactly inventory_bytes=67108864,
source_bytes=67108864, inventory_rows=4096, joined_grants=1024 and
observation_bytes=1048576.

The source preimage contains exactly format
(`aep.budget-allocation-inventory-source.v1`), coverage, identity,
database_origin_sha256, binding_sha256, schema_origin_sha256, catalog_sha256,
tables, row_counts, source_bytes, inventory_bytes, closure_reserved_bytes,
closure_reserved_rows, verification_maxima, unsupported_owners,
complete_allocation_accounting and qualified_for_runtime.
Identity is the closed original identity object. Each table is exactly
`{name, rows}`; each row is exactly `{key, row_sha256}`. Include empty arrays.
All other values are the exact result values described above.

Catalog and source digests are SHA-256 of the resolved RFC 8785 canonical
preimages. Exclude only observed_at and source_sha256 itself from source
identity; identical captured source and bound context fingerprint identically
regardless of observation time. Sample observed_at once from the actual database
clock after locks and just before capture. It is neither a lease nor admission.

## Post-effect raw-byte and row closure

These are later positive-admission rules. The immediate observer computes the
same diagnostic reserves on its observed authentic history and grants no work.

Define S_post as the complete virtual state after the proposed transaction,
under the genuine original locks, before effects. Include a proposed issued
grant, its original ledger insertion or counter update, and every changed row.
G_post is every valid original grant for the deployment across environments.
U_post is all grants not completed, including proposed, held, claimed, unknown
and revoked unfinished grants. C_post is completed but unrevoked grants.
R_post is the exact 23-table row total; J_post is the original joined row count.

B_source_post is precisely the original accounting `_SOURCE_BYTES` expression:
the `_TEXT` and `_BLOBS` byte lengths per actual joined occurrence, with NULL zero.
Repeated imported originals count again for each grant. Numeric fields,
revoked_at and raw artifacts are not added to this existing counter.
B_inventory_post counts complete actual typed-column content across the 23
tables, including raw artifacts and other content represented by digest cells.

R_source sums these future additions for every unfinished grant:

| Original field | Reserved source bytes |
| --- | --- |
| claim_receipt | 1 MiB if absent |
| completion record | 1 MiB |
| completion report | 2 MiB conservative transport bound; original stricter report validation remains |
| reservation_request_sha256 | 64 if absent |
| reservation_operation_id | Exact UTF-8 length of original operation_id if absent |
| attempt_id | 128 if absent; the actual future claim uses ASCII128 |
| state | max(0, 9 minus current UTF-8 length) |
| completion reservation_id | Exact UTF-8 length of original reservation ID |
| completion/report/artifacts digests | 64 each |

Existing nonnull immutable values pass their original validators and cannot
be replaced. Completed-grant revocation adds no bytes to that original source
expression.

R_inventory sums these additions for each unfinished grant: absent claim,
request digest, operation, attempt and state growth as above; revision digit
growth to 16 digits; absent settled cost up to 16 digits (or remaining width);
absent revoked_at 27 bytes; and the entire new completion row. That row reserves
the exact UTF-8 deployment, environment, verification and reservation IDs,
1 MiB record plus 64-byte hash, 2 MiB report plus 64-byte hash, and 8 MiB artifacts
plus 64-byte hash. These conservative transport reserves do not relax the
original completion producer's stricter validation, including its 65,536-byte
report limit. Add 27 bytes plus remaining revision width for every completed
unrevoked grant. Already revoked completed grants need no further raw growth.

Set closure_reserved_bytes=max(R_source, R_inventory) and
closure_reserved_rows=|U_post|. Before a later new effect require all of:

- B_source_post + closure_reserved_bytes <= 67,108,864.
- B_inventory_post + closure_reserved_bytes <= 67,108,864.
- R_post + |U_post| <= 4,096.
- J_post <= 1,024; completion is a one-to-one join, not another joined grant.
- Future allocation-to-grant associations <= 1,024, with the five future
  allocation tables separately bounded.
- Every original per-field, final-output and deadline limit, plus the canonical
  observation closure below.

The maximum reserve dominates both independent byte-growth calculations.
Each unfinished grant can add one completion row; include a newly proposed
grant even when all previous grants were completed. Completion consumes that
slot and removes the grant from U in the same transaction, retaining its later
revocation tail. A state change, expiry or unknown outcome never refunds a
financial maximum or grants a fresh budget.

A new grant adds one original grant row, possibly one budget row, and a separate
allocation association. New imports/heads, plans, pending publications and
activations also consume actual rows and bytes and must preserve these reserves.
An unchanged digest width cannot hide growing text or raw content.
Exact historical replay appends nothing. Original terminal revoke and completion
use previously reserved capacity and retain their existing permission/deadline
rules; they do not require new-effect spare headroom.

## Separate canonical accounting-observation closure

The original ConfigurationBudgetObservation inherits CanonicalRecord's 1 MiB
serialized-byte bound. Raw source bytes, inventory bytes and table rows do not
bound this result. The later new-effect admission owner must independently
bound the full original accounting observation after every supported future
state/cleanup transition. It derives this bound from authentic capture under
the same locks; the immediate Inventory retains its exact 20 fields.

Construct a private length-only envelope from the original _capture result
shape for S_post, including a proposed grant. Preserve its exact six outer
fields, every ledger key/value and grouping, and every immutable grant field,
including original text, timestamp spellings, numeric maxima and digest values.
Use the original sorted ledger/grant order and canonical encoder, with full
object/list keys, separators, quotes, Unicode encoding and escaping.

For each grant, preserve immutable fields. For unfinished and
completed-but-unrevoked grants, bound reservation_revision by the 16-digit
maximum safe integer 9007199254740991. Already completed-and-revoked grants
retain their exact terminal revision. Preserve an existing
revocation timestamp; replace a null revoked_at with a representative valid
27-character UTC6 string for length only. This replacement applies to every
completed-but-unrevoked grant as well as unfinished grants. For an unfinished
grant use the nine-character state "completed" and replace null completion with
the exact _completed output shape:

- receipt_sha256 and report_sha256: 64 lowercase hexadecimal characters each.
- completed_at: a 27-character UTC6 string.
- terminal_revision: maximum safe integer, 16 decimal digits.
- measured_usage: exactly total_input_tokens and output_tokens at maximum
  safe-integer width, and billed_cost_microunits at that same maximum
  safe-integer width. This conservative size bound does not loosen the original
  verifier's actual zero-billing or any other semantic requirement.

An already completed grant keeps its immutable actual completion object,
including original timestamp spelling and usage. Already revoked timestamps
remain exact. Retain the actual ledger caps and post-effect charged maxima:
terminal transitions do not change those charges. Every later proposed new
grant or metadata effect must re-evaluate its complete post-effect envelope.

The envelope is a conservative serialization-length bound, not a semantically
valid completion, receipt, observation or permission. Its independent maxima
need not describe a possible joint usage value. Never pass it to a product
producer, persist it as evidence, or return it as the real observation. A
representative UTC6 string represents encoded width only, never observed time.

Require the byte length of the entire original canonical envelope <=1,048,576
before new effects. No fixed hash-size estimate, raw-byte sum, per-row shortcut,
omitted outer framing or UTF-8-only estimate can substitute for canonical
serialization. Bound its construction by the same original 1,024 joined grants,
validated identifier lengths and current raw-input limits; reject without partial
success if original capture fails. No new public or stored allowance counter is
introduced.

Each mutable scalar's encoded size is at most its selected width. Completed
state is longest; non-null timestamps replace the shorter null; completion's
fixed keys and maximal scalar widths dominate its earlier null and any valid
future original completion. Exact immutable content and full framing are
retained. Consequently every supported future observation is no longer than
this envelope, while later new effects must pass a newly derived bound.
Original actual validators and financial conservation remain mandatory.

Meaningful controls include the independently identified arithmetic witness:
a completed revision-5 grant with revoked_at=null can produce an observation
of 1 MiB−24 bytes, yet revoking it at revision 6 grows the serialized timestamp
from four-byte null to 29-byte quoted UTC6, yielding 1 MiB+1. Raw and row guards
can still pass. The new admission bound must refuse that precursor. This is
a proposed test witness, not evidence of an executed valid-custody trial.

Also cover an exact-bound and one-byte-over bound; null completion expanding
to the complete metadata/usage object; retained completed-unrevoked grants
mixed with a newly proposed grant; revision digit growth; Unicode and JSON
escaping at maximum original identifier lengths; multiple ledgers and empty
outer framing; and a complete supported transition chain whose independently
measured canonical result never exceeds its retained admission bound. Historical
replay at exhaustion remains inert and terminal cleanup consumes prior reserve.

## Bounded current-key transport prerequisite

The implemented private transport provides
`JournalStorage.current_key(object_key, expires, *, cancel_event)` using the
existing retained `ObjectStoreBinding`, credentials, exact anonymous CA descriptor
and owned SDK child. It requires an exact `threading.Event`; no caller-provided
transport, authority boolean or `StorageObservation` supplies a positive result.
Existing exact-version `get`, conditional `put` and their result types keep their
current behavior. This operation observes a configured authenticated TLS peer;
it grants no allocation, namespace-birth, uniqueness, retention or create authority.

Return an exact frozen, slotted, private-repr `CurrentKeyObservation` with six
fields: `state`, `reason`, `local_quiescent`, `raw`, `version_id`, `etag`.
`state` is exactly `object_response`, `no_such_key_response` or `unknown`.
`reason` is the closed static set `object`, `no_such_key`, `unknown`, `cancelled`,
`deadline`, `cleanup`. Positive states require their matching first two reasons
and `local_quiescent=true`. `unknown` uses one of the last four reasons.
`local_quiescent` is an exact bool; only `object_response` contains non-null
exact bytes, version and ETag. Every other state has all three fields null.
Never return provider messages, credential values or exception text.

One operation performs at most two actual SDK sends under the same original
60-second deadline: `get_bucket_versioning` must return HTTP 200 and
`Status == "Enabled"`, then `get_object` reads the current key without a
`VersionId`. Use the existing bounded key grammar. No retry, redirect, list,
delete, unversioned write or second current-key read is allowed.

`object_response` requires HTTP 200, an exact integer content length from one
through 16,384, identity or absent content encoding, exactly that bounded body,
a non-null bounded version and bounded opaque ETag. Close the response body on
all paths. `no_such_key_response` requires an actual SDK `ClientError` with
HTTP 404, exact `NoSuchKey`, successful same-operation versioning observation,
matching optional `Error.Key`, and no delete-marker or version indication.
Reject conflicting or malformed headers. Generic 404, 403, missing bucket,
suspended versioning, redirect, TLS failure, malformed response and uncertain
transport become `unknown`. The second state is a peer response, never an
authoritative assertion of absence or never-used history.

Preserve the shared 64-KiB child-control, 32-KiB child-output and 64-KiB metadata
bounds. Original object body bytes are retained as `raw`; SDK response mappings
are parsed protocol observations, not retained raw HTTP or leaf-certificate
originals. This unit does not add either evidence producer.

The shared `SDKChildOwner.run` gains a narrow optional internal cancellation
Event, supplied by this operation. Check cancellation before launch, poll
communication at bounded intervals, reap only the owned child on cancellation
or deadline, and recheck cancellation before any positive return. Preserve the
existing separate five-second cleanup bound. Unconfirmed cleanup returns
`unknown` with `reason=cleanup`, retains `local_quiescent=false` and keeps the
existing unreaped-child admission block. Cancellation and deadline with confirmed
cleanup use their corresponding reasons. Do not alter unrelated child protocols.

Source ownership is `local_operators/journal_storage.py`, the narrow shared
`s3_io.py` cancellation path, focused unit/integration current-key tests and
existing SDK-child controls in `tests/unit/test_local_journal.py`. A narrowly
declared `tests/fixtures/installation_witness.py` fault control may support the
actual protocol tests. Root owns canonical publication and integration. No
migration number, catalog, public command, policy enablement or new scheduler
is part of this preparation.

Use real MinIO through the existing `WitnessPeer` and an independent store
observer: establish a versioned empty key, observe `no_such_key_response`, perform
the existing product conditional put, observe exact current bytes and compare
an independent exact-version read. Verify observation calls create no versions.
Challenge wrong credentials, wrong CA/hostname, missing bucket, suspended
versioning, current delete marker, lost reply, deadline and cancellation; verify
exact owned-child cleanup. Protocol doubles cover malformed-parser boundaries
only. Record original failures and source versus actual service evidence separately.
Provider qualification, namespace birth, continuous deletion exclusion, positive
allocation and runtime completeness remain their separate unfinished owners.

### Local installed transport evidence

The bounded current-key transport is implemented and qualified locally through
ordinary app/deployment wheels in a new locked environment. The genuine installed
positive gate and all 11 distinct MinIO/WitnessPeer cases pass, together with
336 offline controls. The positive case observes an empty versioned key, performs
the product conditional put and checks current bytes/version/ETag against an
independent exact-version read and unchanged observation history. Fault cases
cover authentication, CA/hostname, missing bucket, suspended versioning, a current
delete marker, lost reply, deadline and cancellation. Independent cleanup confirms
the two fixture owners, 16 SDK children and 12 proxy lifecycles are absent.

Verified CA bytes populate the pinned SDK's empty SSL context before any pool or
send. Descriptor reads do not advance the shared offset; certificate and hostname
verification remain required. Alternative CA paths, default roots and hostname
overrides refuse. Earlier failed installed and intervened diagnostic trials remain
preserved separately. This qualifies the local installed transport only; provider
qualification, authoritative absence, allocation permission, complete recovery
and runtime feature enablement remain unproven.

## Later positive composition and unfinished scope

A later protected allocation store may provide original-owner register, publish
and terminal revoke operations, plus a transaction-local current-allocation
reader. It must first obtain genuine original custody/catalog and a durable
exclusive allocation fence with retained-tail acknowledgments for knowledge_db
and memory_db. Only application_db currently has the required original custody.
Signed connection bindings, caller snapshots, an authority file or empty tables
cannot close this gap. No remote stub or distributed-transaction claim is allowed.

The later five tables are separate from the 23 existing inventory relations:

| Table | Immutable identity and role |
| --- | --- |
| aep.budget_allocation_authorities | deployment_id; fixed original registration/purpose/window |
| aep.budget_allocation_heads | deployment_id; monotonic revision/fence and terminal closed state |
| aep.budget_allocation_publications | deployment_id, revision; original immutable ancestry |
| aep.budget_allocation_operations | deployment_id, operation_id; exact request/action/CAS receipt |
| aep.budget_allocation_verifications | verification_id; genuine original grant association |

These are future protected records, not another spending ledger. Original
debit, grant and association must commit atomically in the existing issuance
transaction. Receipt capacity is finite (1,024 operations), with terminal
revocation capacity reserved; there is no eviction, history reset or reopening.

First enrollment requires complete authentic three-owner inventory with no
competing allocation, unlinked verification history or unsupported physical
ownership. That initial restriction does not classify all legitimate existing
nonzero states as invalid: genuine linked held, claimed, unknown, completed and
revoked grants remain conservatively charged and may accompany a supported
new tenant/grant. Unlinked history is never adopted or backfilled.
A new tenant's first policy may use remaining conserved capacity; a new operation
for an existing exact policy is outside the initial profile, preventing receipt
churn. Exact prior operation replay returns its historical receipt without
new headroom, current-window or current-head requirements and grants no new use.

Tenant/global successors, domain reduction/transfer acknowledgments, nonzero
preexisting allocation adoption, cross-window held physical continuity, restore
of original allocation/revocation tails and actual saved-agent/executing-runtime
activation remain unfinished. Preserve the full existing product goal and its
signed schemas. The initial profile is a bounded preparation direction, not a
claim that those legitimate workflows are unnecessary.

Future admission takes the deployment allocation guard at the actual outer
transaction prologue, before project, platform, lifecycle or domain locks.
Every transitive current-use reader and writer participates; a late helper
cannot acquire the guard to repair an earlier order. The detailed caller map
below is an integration prerequisite, not implemented interception of every
manual or privileged writer. Unsupported competing writers invalidate the
initial profile's completeness.

## Diagnostics and verification plan

Preserve original cancellation and CleanupPending exceptions first. The closed
internal reasons are budget_allocation_input, budget_allocation_owner_unavailable,
budget_allocation_original_unavailable, budget_allocation_operation_conflict,
budget_allocation_revision_conflict, budget_allocation_scope,
budget_allocation_window, budget_allocation_recovery, budget_allocation_incomplete,
budget_allocation_profile_unsupported, budget_allocation_capacity and
budget_allocation_limits. Missing provenance differs from a proven legitimate
but unsupported state. Existing current-use callers retain the external
configuration_current_policy_unavailable reason.

Prove exact carrier/schema/grammar rejection, genuine original joins, fixed
protected path/recheck, cancellation/deadline/cleanup precedence and immutable
false-flag outputs. Demonstrate SQL NULL versus JSONB null exact preimages,
empty-value distinctions, large/exact JSONB decimal preservation, array-null
distinctions, deterministic key order independent of collation, table/column
catalog drift and source-time exclusion. Malformed originals stay visible;
a row cannot disappear through a filter or a partial success.

Use genuine bounded PostgreSQL fixtures for catalog/role/FORCE-RLS behavior,
fixed relation locks, streaming/length probes and concurrent writer ordering.
Direct runtime or foreign-role reads must not gain global inventory permission.
Verify all 23 relations, mixed environments, foreign deployments, repeated
32 MiB joined originals and full artifact content cost, not digest size.
Original installation fixtures must create their own authentic custody and
independently verify unchanged persistent state and exact worker/connection
cleanup. Seeded history tests establish mechanics only.

For later closure, test all-old-grants-completed plus one proposed grant whose
immediate bytes fit but future completion does not. With an existing ledger,
4,095 rows plus grant plus completion rejects; 4,094 may fit other constraints.
With a new ledger, 4,094 plus ledger/grant/completion rejects; 4,093 may fit.
Test mutable text/revision/revocation growth, each original metadata writer,
raw artifacts, exact replay at exhaustion and all canonical-output cases above.
Use an independent arithmetic oracle and retain real failures before repairs.

The preparation source and selected catalog composition are implemented and
independently reviewed. The preparation selection passes 501 unit tests (405 new
controls and 96 existing owner/accounting controls); the affected schema selection
separately passes 809 offline tests. Reproduced defects in unassigned pool capacity,
purpose-file inode replacement and the retained import's environment join were
repaired. Both final source reviews found no remaining material issue.

On the same frozen candidate, three direct migration tests, 124 affected native
schema tests and seven original-custody inventory tests pass in separate trials
(134 distinct cases). The latter trials use the ordinary installed wheel and real
original-owned PostgreSQL, signing, HTTPS, Git and object-storage fixtures.
The initial matrix stopped at its import preflight: one failed case and 123 unrun
cases remain retained. An isolated child ignores its parent's PYTHONPATH; installing
the ordinary wheel in a private equivalent environment repaired that environment
boundary without a product-source change. The three migration fixtures have
independent resource-absence checks. The seven original trials completed normal
fixture cleanup and joined their jobs, but no independent full resource audit was
enabled. These results do not qualify cross-domain custody, current allocation
or executing-runtime behavior; the inventory flags remain false.

The retained environment regression uses an explicit SQL-row seam while running
the real purpose and policy joins: a matching row succeeds; a foreign environment
with matching bytes/hash/generation must refuse before it can satisfy selected
scope or skip recovery checks. It failed on the original source and passes after
the embedded deployment/environment/desired environment/generation are bound to
the retained SQL key. This does not claim a real SQL producer trial.

Source, native PostgreSQL and original-custody observations remain separate proof
boundaries. The native tests execute the ordinary installed wheel, whose package
members match the frozen source; this is not a second matched source-versus-wheel
trial. Cross-domain producers, current-policy integration and full product/runtime
qualification remain open.

## Future caller and writer closure

The following exact owners must compose the guard before positive current use.
Their existing authority and historical/terminal branches remain unchanged.

### configuration_verification.issue_verification

Both transactions: immediately after existing `_transaction` owner check, before `_admit_current_operation`; replay precedes new-effect inventory/capacity checks.

Debit+grant+association in second transaction; late reader may not acquire allocation guard.

### configuration_verification.reserve_verification

Transaction start before environment guard; old reservation receipt retains original branch before new current-use admission.

Only a new issued→held transition uses current allocation; before/after checks retained.

### configuration_verification.claim_verification_send

After coordinator await, transaction start before _admit_current_operation and environment guard.

No new claim from replay; original same attempt, plan, deadline and event.

### configuration_verification._dispatch_deadline

Transaction start before current operation/project authority and environment guard.

Fresh current check immediately before original execution; original clock budget unchanged.

### configuration_publication.prepare_pending_publication

Every transaction that reaches _current(dispatch=True), before lock_project_authorities; immutable discovery can remain read-only.

Same genuine completed grant and all affected scopes; no arbitrary selected tenant.

### configuration_publication.activate_publication

Both historical-lookup and final cutover transactions acquire guard before project locks; first immutable lookup remains observation.

Replace no-argument gate with original grant/pending/import-derived exact current read; historical activation replay does not rewind heads.

### configuration_publication.assert_pending_publication_current

Never acquire the allocation guard here. Caller must already hold it. Resolve tenant/root/import from the one genuine grant and verify every pending mapping has the original permitted scope.

Used by gateway loads and direct publication; no caller-supplied policy snapshot.

### model_gateway.loads.handle_load

In both SQL transactions for prepare/acknowledge/inputs, after `_owner` and before `_guard` or `lock_pending_publication_authority`. Status remains historical; exact prior receipt retains original behavior.

assert_pending_publication_current remains before and after new effects; no guard acquired after gateway/model locks.

### configuration_verification.mark_verification_unknown

Transaction start before tenant/project row locks and environment guard.

Serializes state projection only. No fresh allocation admission requirement or new refund.

### configuration_verification.complete_model_verification

Both SQL transactions acquire guard before _admit_current_operation; release before independent verifier/target observations.

Original _current(dispatch=False), recovery, completion finite-window and actor checks preserved; no new allocation-capacity dependency.

### configuration_verification.revoke_verification

Transaction start before environment guard.

Original protected revoke remains available after ordinary expiry; no new allocation admission or capacity check.

### configuration_database original register/publish/revoke and application inventory

New fixed original transaction context: owner/schema verification → allocation guard → fixed relation locks (for inventory) → original platform advisory lock and SHARE unsealed/recovery check → sorted environment guards → head/ledger rows.

No late guard in _require_current_allocation. Fixed helper, not caller-selectable locking or SQL.

### configuration_publication._lookup_import/_commit_import

In future positive composition, acquire allocation guard in `_ConfigurationDatabase`'s genuine outer original transaction prologue after schema verification and before platform locks. `_commit_import` may not acquire it late. Exact replay remains inert.

New import/head rows or field growth preserve post-effect closure budget before writes; no capacity check added to exact historical replay. Immediate application-only unit does not enable this producer.

### original mutation-seal/recovery owner

Existing platform row UPDATE serializes against current-use SHARE. No new allocation guard acquired from inside recovery or seal transaction.

No alias between local mutation seal and allocation closed/fence. Original source seal fences new current use; no reset/rebind.

### configuration_model_control._store_plan and ConfigurationModelControl.execute outer SQL transaction

Future positive composition acquires allocation guard immediately after genuine SQL-owner prologue, before relay/project/candidate locks; preserve capacity before new plan INSERT.

Original exact plan replay returns retained bytes without adding rows. No model/provider execution is implied.

## Fixed catalog appendix

All names below are qualified application relations. Column order is literal;
a question mark marks SQL-nullable and its absence means NOT NULL. Keys are
listed in exact primary-key order. The policy label is part of the descriptor.

### aep.budget_allocations

Primary key: `tenant_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
domain: text
policy_digest: text
window_id: text
recovery_id: text
window_start: timestamptz
window_end: timestamptz
fence: bigint
closed: boolean
fence_receipt: jsonb ?
tokens_limit: bigint
tokens_partitioned: bigint
tool_calls_limit: bigint
tool_calls_partitioned: bigint
cost_microunits_limit: bigint
cost_microunits_partitioned: bigint
```

### aep.budget_envelopes

Primary key: `tenant_id`, `application_project_id`, `envelope_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
envelope_id: text
parent_id: text ?
root_id: text
owner_kind: text
owner_id: text
revision: bigint
deadline: timestamptz
path: text[]
tokens_limit: bigint
tokens_held: bigint
tokens_children: bigint
tool_calls_limit: bigint
tool_calls_held: bigint
tool_calls_children: bigint
cost_microunits_limit: bigint
cost_microunits_held: bigint
cost_microunits_children: bigint
```

### aep.budget_intents

Primary key: `tenant_id`, `application_project_id`, `request_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
request_id: text
record: jsonb
```

### aep.budget_operations

Primary key: `tenant_id`, `application_project_id`, `operation_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
operation_id: text
request_id: text
```

### aep.budget_projects

Primary key: `tenant_id`, `application_project_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
tokens_limit: bigint
tokens_partitioned: bigint
tool_calls_limit: bigint
tool_calls_partitioned: bigint
cost_microunits_limit: bigint
cost_microunits_partitioned: bigint
```

### aep.budget_requests

Primary key: `tenant_id`, `application_project_id`, `request_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
request_id: text
envelope_id: text
semantic: jsonb
receipt: jsonb
```

### aep.configuration_pending_publications

Primary key: `deployment_id`, `environment_id`, `publication_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
publication_id: text
operation_id: text
request_sha256: text
generation: bigint
verification_id: text
publisher_reference: bytea
```

### aep.configuration_publication_activations

Primary key: `deployment_id`, `environment_id`, `generation`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
operation_id: text
request_sha256: text
generation: bigint
publication_id: text
```

### aep.configuration_publication_heads

Primary key: `deployment_id`, `environment_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
revision: bigint
desired_generation: bigint
active_generation: bigint ?
fence: bigint
lease_uid: text
holder_identity: text
recovery_generation: text
policy_sha256: text
```

### aep.configuration_publication_imports

Primary key: `deployment_id`, `environment_id`, `generation`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
generation: bigint
operation_id: text
request_sha256: text
configuration_digest: text
original_inputs: bytea
original_inputs_sha256: text
```

### aep.configuration_verification_budgets

Primary key: `deployment_id`, `root_ledger_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
root_ledger_id: text
policy_sha256: text
max_tokens: bigint
max_calls: bigint
max_cost: bigint
tokens: bigint
calls: bigint
cost: bigint
```

### aep.configuration_verification_completions

Primary key: `deployment_id`, `environment_id`, `verification_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
verification_id: text
reservation_id: text
report: bytea
report_sha256: text
artifacts: bytea
artifacts_sha256: text
```

### aep.configuration_verification_grants

Primary key: `deployment_id`, `environment_id`, `verification_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
verification_id: text
operation_id: text
request_sha256: text
generation: bigint
root_ledger_id: text
reservation_id: text
reservation_revision: bigint
reservation_request_sha256: text ?
reservation_operation_id: text ?
state: text
attempt_id: text ?
claim_receipt: bytea ?
settled_cost_microunits: bigint ?
revoked_at: timestamptz ?
```

### aep.configuration_verification_plans

Primary key: `deployment_id`, `environment_id`, `operation_id`.

Visibility: `existing-protected-owner`.

```text
deployment_id: text
environment_id: text
record: bytea
record_sha256: text
operation_id: text
template_sha256: text
template_bytes: bytea
context_sha256: text
import_sha256: text
generation: bigint
```

### aep.resource_journal

Primary key: `tenant_id`, `application_project_id`, `operation_id`, `event`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
operation_id: text
event: text
record: jsonb
```

### aep.resource_outbox

Primary key: `tenant_id`, `application_project_id`, `operation_id`, `event`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
operation_id: text
event: text
record: jsonb
```

### aep.resource_pools

Primary key: `pool_id`.

Visibility: `allocation_inventory_original`.

```text
pool_id: text
capacity_kind: text
platform_uid: text
resource_uid: text
resource_class: text
source_identity: jsonb
total_limit: bigint
normal_limit: bigint
control_reserve: bigint
partitioned: bigint
charged: bigint
```

### aep.resource_project_allocations

Primary key: `pool_id`, `tenant_id`, `application_project_id`.

Visibility: `allocation_inventory_original`.

```text
pool_id: text
tenant_id: text
application_project_id: text
allocation_id: text
policy_digest: text
ceiling: bigint
charged: bigint
```

### aep.resource_release_evidence

Primary key: `evidence_id`.

Visibility: `allocation_inventory_original`.

```text
evidence_id: text
tenant_id: text
application_project_id: text
operation_id: text
request_digest: text
snapshot: jsonb
reason: text
```

### aep.resource_reservations

Primary key: `reservation_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
operation_id: text
pool_id: text
reservation_id: text
allocation_parent_id: text ?
parent_id: text ?
record: jsonb
reserved: bigint
consumed: bigint
uncertain: bigint
allocated_children: bigint
state: text
release_reason: text ?
release_receipt_id: text ?
```

### aep.resource_tenant_allocations

Primary key: `pool_id`, `tenant_id`.

Visibility: `allocation_inventory_original`.

```text
pool_id: text
tenant_id: text
ceiling: bigint
partitioned: bigint
charged: bigint
```

### aep.resource_vectors

Primary key: `tenant_id`, `application_project_id`, `operation_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
application_project_id: text
operation_id: text
request_bytes: bytea
request: jsonb
request_digest: text
release_evidence_id: text ?
```

### aep.tenant_budget_policies

Primary key: `tenant_id`, `policy_id`.

Visibility: `allocation_inventory_original`.

```text
tenant_id: text
policy_id: text
revision: bigint
record: jsonb
```

### Bytea content limits

| Exact column | Maximum raw bytes |
| --- | ---: |
| `aep.resource_vectors.request_bytes` | 262144 |
| `aep.configuration_publication_imports.record` | 1048576 |
| `aep.configuration_publication_imports.original_inputs` | 33554432 |
| `aep.configuration_verification_plans.record` | 1048576 |
| `aep.configuration_verification_plans.template_bytes` | 1048576 |
| `aep.configuration_verification_grants.record` | 1048576 |
| `aep.configuration_verification_grants.claim_receipt` | 1048576 |
| `aep.configuration_verification_completions.record` | 1048576 |
| `aep.configuration_verification_completions.report` | 2097152 |
| `aep.configuration_verification_completions.artifacts` | 8388608 |
| `aep.configuration_pending_publications.record` | 1048576 |
| `aep.configuration_pending_publications.publisher_reference` | 4096 |
| `aep.configuration_publication_activations.record` | 1048576 |

Every other field retains its exact type/limit above and stronger original owner checks.

## Original source boundaries

- [original configuration owner](../../src/ai_support/deployment_control/configuration_database.py).
- [retained accounting shape and bounds](../../src/ai_support/deployment_control/configuration_accounting.py).
- [grant, completion and revocation producers](../../src/ai_support/deployment_control/configuration_verification.py).
- [canonical record cap and original timestamp codec](../../src/ai_support/deployment_control/configuration_inputs.py).
- [retained review identifier grammar](../../src/ai_support/configuration_review.py).
- [original installation intent identity](../../src/ai_support/deployment_control/installation_intent_state.py).
- [current import/pending/activation owner](../../src/ai_support/deployment_control/configuration_publication.py).
- [plan writer](../../src/ai_support/deployment_control/configuration_model_control.py).
- [Domain SQL/catalog owner](../../src/ai_support/domain_budgets/schema.py).
- [Physical reservation owner](../../src/ai_support/resource_reservations/migration.py).
- [ModelUsage schema](../contracts/schemas/domain.schema.json).
