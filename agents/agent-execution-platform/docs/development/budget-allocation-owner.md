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

## Selected immutable project-partition declarations

The existing private configuration issuer supplies project_partitions inside TenantBudgetPolicy.
Authenticate the complete canonical policy digest through the signed private configuration
payload, independently reviewed desired revision and original-owned configuration import. Preserve
the original trust-policy, signer, repository, deployment and environment joins. No new issuer,
credential, purpose file, public artifact carrier or loader input is introduced.

Each row contains exactly domain, application_project_id and limits. Domain is application_db,
knowledge_db or memory_db. The project identifier uses the existing Domain identifier grammar.
Limits contains exactly tokens, tool_calls, model_calls and cost_microunits, each an exact integer
from zero through2^53−1. These limits do not allocate physical execution resources.

Permit zero through256 rows, unique by domain/project identity and ordered by that UTF-8 tuple.
Preserve canonical JSON, duplicate-key rejection, depth32,100,000 nodes and the complete
policy’s1MiB bound. For every domain and financial dimension, summed project limits must not
exceed that tenant policy’s signed domain allocation. Empty maps, zero limits and absent projects
provide no spending capacity.

TenantBudgetPolicy declares the property optionally so retained historical policies remain
readable. ProjectPartitionPolicy requires it for every new partition producer. Absence never
supplies a fallback capacity. Knowledge/Memory rows remain declarations until their separately
supported owners materialize them; the selected allocation publisher remains application-only.

The map fixes the complete partition allocation for this policy. The initial profile permits no
replacement, growth, transfer, reduction or policy/window rollover. Later materialization must
prove the actual project identity in the genuine current transaction and select its exact retained
map entry. A declaration does not create a project.

The later Domain contribution retains an8KiB-bounded canonical original with format
aep.domain-project-partition-original.v1; deployment, tenant, actual domain and project
identities; policy identity, revision and digest; global-policy digest; window and recovery
identity; Domain allocation-original digest; source-import environment, generation and record
digest; and Vec4 limits. Its digest hashes those canonical bytes and is not included in its own
record. Independently join the retained import, Domain original and current publication.

Exact existing original/limit replay returns the retained result without another debit.
Conflicting origins or limits refuse. Changing environment, operation or envelope identity cannot
create another allowance. The complete map conserves capacity before lazy materialization; each
materialized project debits the existing tenant partition counter once. Roots debit the project,
children partition their parent, and submissions consume the child. Committed and uncertain holds
remain charged.

The reviewed six-path source component implements strict partition declarations
and detached selection, preserving authenticated schema, signature and digest
checks. Its retained source and synthetic-signature cohorts pass 449 cases.
Independent component and composition reviews found no remaining scoped findings.
The composed destination's unit checks include this component and pass across
two cohorts: 834 initially passing cases plus exactly 26 signature cases rerun
with the pinned executable omitted from the first runner. The union is 860
distinct cases across partition, amount and candidate components; it is not an
additional partition-only count or a contiguous 860-case run.

Genuine retained import, inert replay and changed-map conflict remain unqualified.
Native evidence reached real M71 initialization and an original connection, then
failed at the first import write's enrollment-head/source-participant requirement.
Preserve all earlier setup failures. Historical missing maps remain readable
without capacity; strict new producers require the map. Declaration validation
supplies no project identity, SQL materialization, current publication or runtime
authority. Keep current-policy admission closed.

## Selected immutable project-partition materialization

Select an application-only, original-backed materialization participant. The actual
project identity comes from Domain.create_project and its retained project/provisioning
state, rejoined through the registered current ModelQualificationPhase and existing
Domain permission checks. Detached selections and CurrentProjectAuthority values do
not confer materialization authority.

The private interface is
materialize_project_partition(phase, allocation_original) -> ProjectPartitionOriginal.
Both inputs must be genuine, live handles for the same application connection and
transaction. Derive the project from the actual phase operation; accept no supplied
project, limits, connection, callback or approval flag. Rejoin the actual project,
signed tenant/global policy, retained import, current publication ancestry, joint gate
and allocation original. The selected recovery_generation must equal the allocation
row's recovery_id and supplies no additional allowance.

Retain the closed aep.domain-project-partition-original.v1 record defined above,
bounded to 8,192 canonical bytes, with its SHA-256 stored separately. Add nullable,
no-default partition_original bytea and partition_original_sha256 text columns to
budget_projects. Historical NULL pairs remain unavailable to current admission;
there is no backfill, adoption or replacement. New originals must match the actual
row, signed Vec4 limits and protected allocation/import provenance. Keep immutable
fields protected and grant no materialization privilege to runtime or PUBLIC.

Under the allocation-row lock, inspect the project before inserting. Exact replay
returns retained data without INSERT, another counter debit or another source-tail
append. Conflicting and legacy rows refuse. The existing Vec4 budget_partition
trigger remains the sole tenant-counter debit path. Do not use INSERT ... ON CONFLICT
for this replay path.

The participant asserts the earlier custody acquired by the selected funding
prologue; it never acquires a missing earlier lock. Domain rows remain ordered as
allocation, project, root-to-leaf envelopes, then reservation/request/operation/intent
and association effects. Recheck actual owner/thread/transaction lifetime, held
guards, current project authority, database time, cancellation and immutable joins
after waits and before effects and successful return. Returned authority is registered,
nonserializable and valid only in its originating phase; canonical bytes and digests
are evidence, not transferable authority. Invalidate on exit and rollback.

Knowledge and Memory entries remain declarations. Empty maps, absent entries and
zero limits provide no capacity. Preserve committed and uncertain holds and the
existing prohibition on growth, replacement, transfer, reduction and rollover.

## Selected shared current source accounting

One serial source owner composes the forward current projection and the closed
application_allocation, project_partition and c10_funding families. Preserve
historical scanner bodies, descriptors, fingerprints, enrollment evidence and
migration sources.

The current projection includes allocation and project model_calls_limit and
model_calls_partitioned, envelope model_calls_limit, model_calls_held and
model_calls_children, and both allocation-original and partition-original storage
pairs. Capture actual original bytes, typed NULL markers, ordered physical keys
and complete typed preimages/postimages. Each original's 8,192-byte bound applies
to retained bytes. Preserve existing aggregate source, metadata, terminal-reserve
and accounting-observation bounds; charge insertions and positive per-row growth
without offsetting unrelated shrinkage.

Authenticate each closed family before generic identity assumptions. Allocation
has one allocation INSERT. Partition has an allocation-counter UPDATE and project
INSERT. Funding parent has a project-counter UPDATE and root-envelope INSERT;
child has a parent-counter UPDATE and child-envelope INSERT; reserve has a child
UPDATE and request, operation and intent INSERTs. Keep the existing five-witness
maximum. A generic table allowlist is insufficient.

Each effect and its corresponding head/tail transition share one savepoint.
Sequential participants share the genuine outer transaction; nested participants,
a borrowed connection and a second financial balance are forbidden. Exact replay
adds no transition. Unknown, incomplete or unauthenticated source state refuses.

The ConfigurationDatabase publisher cannot use the existing Domain-only source
guard, delta or tail-storage owner. Initial allocation additionally requires the
selected fixed publisher participant on its original connection,
authenticated by actual enrollment originals and complete source/tail accounting.
Do not broaden _DomainEnrollmentOwner checks, fabricate an enrollment original or
borrow a Domain connection. Records and family validation may be prepared while
this dependency remains unresolved; publisher execution may not.

A genuine known-empty pre-allocation state must be established through supported
owners. Historical NULL values, incomplete accounting and an open gate are not
capacity. Keep current-policy admission closed until the genuine producer,
materialization phase, accounting, ordinary catalog and dependent claims qualify.
Component fixtures provide no genuine-authority or installed/runtime credit.

## Selected bounded allocation publication records

Select one immutable C10/application publisher registration per deployment,
bound to one global window and recovery identity. This preparation defines closed
records and five protected metadata stores. Genuine publication remains blocked
until authentic complete three-domain assembly and supported Domain allocation
originals are available; `_require_current_policy()` remains closed.

### Closed wire contract

All new records use exact canonical RFC8785 bytes, duplicate-key rejection, strict UTF-8, depth≤32, nodes≤100,000, exact field sets and no coercion or normalization. Every listed field is required. Null is permitted only where stated.

Reuse the guide’s `Text512NoNul` (`T`), `ReviewText512`, `NewOperationId` (`O`), lowercase digest (`H`), UTC6, Nat, Pos and original-installation UUID grammars. Original Domain IDs retain their existing stronger 128-character grammar. Original deadlines retain their existing parser and exact bytes.

Define **Vec4** as exactly:

```text
{tokens: Nat, tool_calls: Nat, model_calls: Nat, cost_microunits: Nat}
```

Do not change the existing three-dimensional `FinancialVector`.

**Publishing purpose.** New protected leaf:

```text
budget-allocation-publisher-authority.json
```

Use the existing exact 16-field AllocationPurpose shape and joins, with only these selected literals changed:

```text
format  = aep.installation-budget-allocation-publisher.v1
purpose = c10-allocation-publication-v1
profile = c10-application-allocation-v1
```

The external original custodian supplies it. The product never creates, repairs or substitutes it. Existing `budget-allocation-authority.json` remains unchanged.

**Funding purpose.** Creating the first application Domain allocation requires an additional externally provisioned protected leaf, `application-domain-funding-authority.json`. It uses the existing exact sixteen-field AllocationPurpose grammar, bounds and original joins, with these literals:

```text
format  = aep.installation-application-domain-funding.v1
purpose = application-domain-funding-v1
profile = c10-application-allocation-v1
```

Require both the authentic publisher original and this funding original. They must bind the same original installation, deployment, global policy, window and recovery. The external installation/recovery custodian approves, independently retains and provisions the funding original. Product code never creates, repairs, substitutes or infers approval for it. The existing observation and publishing purposes retain their distinct authority and exact literals. Signed limits, publisher-only evidence and an open joint gate cannot authorize allocation creation.

The new purpose authorizes only the bounded first-allocation effect performed by the actual ConfigurationDatabase publishing owner in its existing transaction. It introduces no public entrypoint, service, credential issuance or runtime grant.

**Command**, maximum8,192 bytes:

```text
format: aep.budget-allocation-command.v1
action: register | publish | bind_verification | revoke
operation_id: O
authority_sha256: H
expected_revision: Nat
expected_fence: Nat
subject: action-specific value below
```

| Action | Exact subject and constraints |
|---|---|
| register | `null`; expected revision/fence `0/0`; operation equals the new purpose’s operation |
| publish | `{tenant_id:T, policy_id:T, policy_revision:1, policy_sha256:H, source_environment_id:T, import_generation:Pos, import_sha256:H}` |
| bind_verification | `{verification_id:DomainId}`; internal participant only |
| revoke | `null`; exact current revision/fence |

All subject fields are locators checked against originals, never caller authority.

The internal bind operation ID is:

```text
"allocation-bind:" +
sha256(canonical_json([deployment_id, verification_id]))
```

**Accounting reference.** Define a closed `DomainAckRef`:

```text
enrollment_id:T
authority_sha256:H
command_sha256:H
receipt_sha256:H
head_sha256:H
fence:Pos
tail_sequence:Nat
tail_sha256:H
source_sha256:H
inventory_sha256:H
database_origin_sha256:H
schema_origin_sha256:H
binding_sha256:H
```

Define `AccountingClosure`:

```text
assembly_intent_sha256:H
assembly_receipt_sha256:H
domains:{
  application_db:DomainAckRef,
  knowledge_db:DomainAckRef,
  memory_db:DomainAckRef
}
```

`source_accounting_sha256` is exactly SHA256 of canonical `AccountingClosure`. These references identify retained originals and current independently authenticated readbacks. They neither define a replacement assembly protocol nor turn its historical receipt into current permission.

**Registration**, maximum32,768 bytes:

```text
format:aep.budget-allocation-registration.v1
deployment_id:T
authority_sha256:H
registration_operation_id:O
request_sha256:H
accounting:AccountingClosure
source_accounting_sha256:H
registered_at:UTC6
```

**Head**, maximum8,192 bytes:

```text
format:aep.budget-allocation-head.v1
deployment_id:T
authority_sha256:H
revision:Nat
fence:Pos
state:open|revoked
publication_revision:Nat
publication_sha256:H|null
terminal_operation_id:O|null
```

State invariants:

- Registration creates revision0, fence1, publication revision0/hashnull and terminalnull.
- Each publication advances publication revision and head revision together; fence stays1.
- Internal grant binding does not advance the head.
- Revoke advances head revision once, changes fence to2, preserves the last publication pointer and records its operation.
- No reopening or replacement registration.

**Publication**, maximum32,768 bytes:

```text
format:aep.budget-allocation-publication.v1
deployment_id:T
publication_id:O
revision:Pos
operation_id:O
request_sha256:H
previous_publication_sha256:H|null
authority_sha256:H
origin:{
  installation_operation_id:OriginalInstallationOperation,
  original_authority_sha256:H,
  database_origin_sha256:H,
  schema_origin_sha256:H,
  binding_sha256:H
}
tenant_id:T
domain:application_db
policy_id:T
policy_revision:1
policy_sha256:H
global_policy_sha256:H
window_id:T
window_start:UTC6
window_end:UTC6
recovery_generation:T
allocation_fence:1
allocated_vector:Vec4
allocation_original_sha256:H
review_import:{
  environment_id:T,
  generation:Pos,
  record_sha256:H,
  review_source:{
    source_environment_id:T,
    repository_binding_id:ReviewText512,
    review_policy_digest:H
  }
}
accounting:AccountingClosure
source_accounting_sha256:H
published_at:UTC6
```

`publication_id` is:

```text
"allocation-publication:" +
sha256(canonical_json([deployment_id, revision, request_sha256]))
```

Permit revisions1–256 and one publication per tenant. Predecessor is null only at revision1; otherwise it is the immediately preceding immutable publication digest. The allocated vector comes from the actual signed policy and Domain original. Preserve full signed-policy checks, including dimensions outside this C10 Vec4.

**Verification association**, maximum32,768 bytes:

```text
format:aep.budget-allocation-verification.v1
deployment_id:T
environment_id:T
tenant_id:T
application_project_id:T
allocation_operation_id:O
request_sha256:H
operation_id:DomainId
verification_id:DomainId
c10_reservation_id:DomainId
import_sha256:H
template_sha256:H
plan_sha256:H
outer_grant_sha256:H
inner_grant_sha256:H
publication_revision:Pos
publication_sha256:H
tenant_publication_sha256:H
policy_id:T
policy_revision:1
policy_sha256:H
window_id:T
allocation_fence:1
recovery_generation:T
parent:{
  envelope_id:DomainId,
  revision:Pos,
  owner_kind:c10_operation,
  owner_id:DomainId
}
child:{
  envelope_id:DomainId,
  revision:Pos,
  owner_kind:c10_verification,
  owner_id:DomainId
}
ancestry_sha256:H
deadline:OriginalDeadline
ceiling:Vec4
```

The selected semantic owner literals describe the real C10 operation and verification. They do not imply current Domain SQL already supports those owners.

The ancestry digest binds exactly canonical:

```text
{deployment_id, tenant_id, application_project_id, parent, child}
```

The owner must independently join actual parent/child rows and original operation/grant identities. An earlier association remains current only when its tenant publication remains unchanged in the verified ancestry, with unchanged fence/window/recovery and all other current authority checks satisfied.

**Receipt**, maximum8,192 bytes:

```text
format:aep.budget-allocation-receipt.v1
deployment_id:T
operation_id:O
action:register|publish|bind_verification|revoke
request_sha256:H
authority_sha256:H
revision:Nat
fence:Pos
state:open|revoked
subject_sha256:H
head_sha256:H
recorded_at:UTC6
```

Subject is the registration, publication, verification association or terminal head digest respectively. Store the receipt’s digest externally; no record includes its own digest.

The acyclic order is:

```text
authenticated originals → command → subject record → head → receipt
```

For later dispatch, preserve the separate order: intent first, then Domain reservation and actual C10 claim receipts. No dispatch table or claim writer enters this packet.

### Protected stores and finite capacity

Use exactly these protected tables. All rows except the head are immutable.

| Table | Required typed projections and identity |
|---|---|
| `budget_allocation_authorities` | deployment PK; canonical purpose bytes/hash; registration bytes/hash |
| `budget_allocation_heads` | deployment PK/FK; revision, fence, state, publication revision/hash; canonical head bytes/hash |
| `budget_allocation_publications` | PK deployment/revision; tenant, operation, canonical bytes/hash; unique deployment/tenant and deployment/operation |
| `budget_allocation_operations` | PK deployment/operation; action, command bytes/request hash, receipt bytes/hash |
| `budget_allocation_verifications` | verification PK; deployment, allocation-operation, C10 operation, publication revision, canonical bytes/hash; unique deployment/allocation-operation |

Use exact composite foreign keys to the retained authority, publication and operation identities. Entity/receipt insertion is one transaction; use deferred correspondence where insertion order requires it. There is no pending receipt row or later receipt repair.

The fixed catalog must cover columns/types/nullability, keys, foreign keys, checks, indexes, immutable protections, FORCE RLS, policies, owners, ACLs and fixed function bodies/configuration. Verify against separately declared expected catalog, never expectations generated from the target.

Strict readers verify original canonical bytes, hashes and typed projections. JSONB equality alone does not prove canonical bytes. No generic SQL JSON canonicalizer is required.

Select the following **new metadata limits**, separate from financial capacity and unchanged historical source fingerprints:

| Item | Limit/charge |
|---|---:|
| Publisher purpose | 1MiB payload |
| Ordinary operations | 1,023 total, including registration/publications/binds |
| Reserved revoke | one operation |
| Tenant publications | 256 |
| Authority slot | 1,114,112 bytes |
| Head slot | 16,384 bytes |
| Publication or verification slot | 36,864 bytes |
| Operation slot | 20,480 bytes |
| Separate logical metadata budget | 64MiB |
| Reserved terminal allowance while open | 65,536 bytes and one operation/row |

Slot charges bound all retained payload and scalar projections. Reject any record that exceeds its payload or slot bound; derive counts from actual protected tables under the allocation guard.

With one registration operation:

```text
publications + verification associations ≤ 1,022
maximum rows after revoke = 2 + 1,024 + 1,022 = 2,048
maximum slot charge = 59,777,024 bytes
```

While open, require post-effect usage plus the terminal allowance within64MiB, operations≤1,023 and rows≤2,047. Terminal operation plus the full bounded head replacement costs at most36,864 bytes, below the65,536 reserve. Revoke therefore does not depend on spare ordinary capacity.

These are logical serialization bounds, not claims about PostgreSQL physical disk or RAM. There is no eviction, refund, reset or rollover.

Authorized exact replay compares original command bytes and returns stored receipt bytes without append, current-head, new-headroom or current-window admission. Changed bytes under the same operation conflict. Replay grants no fresh execution permission.

### Bounded implementation packet

| Path | Bounded responsibility |
|---|---|
| `src/ai_support/deployment_control/budget_allocation_records.py` | Closed schemas, canonical parsing, derived IDs/digests, limits |
| `src/ai_support/deployment_control/budget_allocation_publication.py` | Fixed register/publish/revoke participants, original joins, replay/CAS/capacity, atomic receipts |
| `src/ai_support/deployment_control/budget_allocation_current.py` | Same-transaction reader, immutable ancestry and phase-bound validation |
| `src/ai_support/deployment_control/budget_allocation_schema.py` | Fixed five-table DDL and independent catalog verification |
| `src/ai_support/deployment_control/budget_allocation_migration.py` | Unnumbered contribution only |
| `tests/unit/test_budget_allocation_records.py` | Schema/canonical/digest/limit controls |
| `tests/unit/test_budget_allocation_publication.py` | State, replay, capacity and refusal controls |
| `tests/integration/backend/test_budget_allocation_publication.py` | Controlled PostgreSQL catalog, concurrency and rollback mechanics |
| `src/ai_support/deployment_control/configuration_database.py` | Three fixed original-owner facade methods and required transaction prologue |

Facade signatures:

```python
async def register_budget_allocation(self, raw_command: bytes) -> bytes
async def publish_budget_allocation(self, raw_command: bytes) -> bytes
async def revoke_budget_allocation(self, raw_command: bytes) -> bytes
```

They derive authority through genuine `_ConfigurationDatabase` custody. They accept no connection, callback, policy object, approval flag or supplied inventory.

Retain the selected consumer interfaces:

```text
prepare_model_allocation(phase, *, operation_id, plan_sha256)
bind_model_grant(lease, *, verification_id)
```

The reader obtains no new connection, transaction or late lock. A copied phase, DTO or ContextVar does not establish ownership. Consumer activation and C10 claim integration remain the separately scoped caller packet.

Before effects, rejoin authentic originals and current authority, lock in the selected order, derive the complete virtual post-effect state and reserve capacity. Before commit, recheck ownership, fence/recovery, cancellation and database time. Network work remains outside SQL.

Missing authentic assembly, unsupported C10 envelope ownership or unavailable Domain originals must refuse before metadata mutation. Do not implement a fixture-shaped production adapter to make the facade positive.

### Verification and proof limits

Cover:

- Every extra/missing field, duplicate key, noncanonical encoding, boolean integer, invalid original identifier/deadline and payload boundary.
- Exact replay versus changed command, including replay after revoke/expiry/capacity exhaustion.
- Publication chain tampering, stale CAS, duplicate tenant, forbidden successor and copied custodian originals.
- New-tenant addition preserving an earlier valid grant through ancestry; changed tenant publication/fence refusing it.
- Ordinary operation1023 accepted when valid, next ordinary operation refused, reserved revoke accepted, no second terminal append.
- Missing/changed three-domain acknowledgment, source/tail drift and unlinked historical liabilities.
- Both lock arrival orders, post-wait revoke, atomic rollback, lost commit acknowledgment and no-send ambiguity.
- Runtime/foreign-role denial, catalog drift and SQL-inserted noncanonical originals refused by the current reader.
- Parent/child accounting charged once; failure, cancellation, expiry and unknown submission do not release committed holds.

Controlled SQL fixtures prove mechanics only. Genuine producer qualification needs the real custodian-supplied purpose, retained signed imports, authentic complete assembly/current readbacks and supported original Domain allocation/envelope producers. Numeric migration registration and canonical publication remain separate; this contribution selects no migration number.

### Retained metadata candidate and catalog-correction evidence

The original nine-path candidate passed 653 component checks: 572 record units, 42 state/facade
units and 39 PostgreSQL mechanics cases. Another 249 existing owner/control regressions brought
that cohort to 902 distinct checks. Two synthetic private admission-sequencing controls remain
separate.

Independent review identified undeclared rewrite rules that escaped fixed-catalog verification.
The separate correction requires zero rewrite rules on each protected store. Ten INSERT/UPDATE
suppression controls across the five stores failed against the original verifier, then passed
within the corrected 49-case SQL cohort. Its 39 retained cases overlap the original cohort; these
runs are not additive combined-source qualification. The composed destination passes 1,803
distinct unit and regression checks across allocation and publication, plus a separate 52-case
PostgreSQL cohort: 49 allocation controls and three publication prerequisite/refusal controls. All
phases pass; execution is joined and exact resource cleanup is independently verified. These
overlapping combined cohorts are not added to earlier component counts. Independent composition
review found no remaining scoped findings.

Preserve the original native01 escaped-NUL failure, red-null01 required-hash-null failure and
final02 exception mismatch. Final03’s 901 observations remain invalid for compliant launch
admission because execution preceded completed CPU admission. Final05 passed the same identities
after accepted admission. Final06 added the over-capacity reader case and passed 902 checks.
Final04 was frozen but never launched. Preserve correction548’s ten original-verifier failures.

Original cleanup records contain 42 successful absence checks across 14 fixture instances.
Correction cleanup separately records 12 successful checks across four fixture instances. Each
instance accounts for one container, volume and directory check; repeated trial-wide summary
values must not be summed.

Controlled persistence, lifecycle and catalog fixtures do not establish publisher custody,
authentic current assembly, signed funding, supported Domain envelopes, production
lock/deadline/cancellation closure, unknown-submission conservation, ordinary registration or
installed authority. The selected genuine producer and consumer acceptance criteria remain
unchanged. Current-policy admission stays closed.

## Selected joint allocation current custody

Current allocation custody requires separately approved joint originals from the
installation/recovery custodian. Candidate preparation, file protection,
historical assembly observations and detached receipts do not establish approval
or current permission. Preserve the existing publisher purpose and historical
assembly grammar. Keep current-policy admission closed until the separate genuine
producer, consumer and ordinary installation closures qualify.

### Authority and immutable identity

Use the protected leaf allocation-current-custody-authority.json, format
aep.installation-allocation-current-custody.v1 and purpose
allocation-current-custody-v1. Canonical bytes are bounded to 32 KiB. The external
custodian approves, independently retains and provisions the exact original;
the product cannot approve, repair, replace or infer approval from a candidate.

The closed top-level fields are format, purpose, authority_id,
reservation_operation_id, identity, publisher_authority_sha256,
global_policy_sha256, window_id, window_start, window_end, assembly and domains.
Identity contains exactly deployment_id, environment_id and recovery_generation.
Assembly contains exactly authority_sha256, intent_sha256,
journal_binding_sha256, installation_locator_sha256, journal_pin_sha256 and
genesis_object_reference. Require the complete original pin object and actual
genesis ObjectVersion, preserving the existing strict identifier, digest, UTC
and object-reference grammars.

Domains contains exactly application_db, knowledge_db and memory_db. Each value
has exactly nine fields: enrollment_id, enrollment_authority_sha256,
enrollment_command_sha256, installation_operation_id, original_authority_sha256,
database_origin_sha256, schema_origin_sha256, binding_sha256 and
journal_pin_sha256. Authenticate each through its genuine owner. The application
entry must match the actual ConfigurationDatabase lineage. All publisher,
policy, window, recovery and assembly joins must agree; an observation purpose
cannot substitute for the publisher purpose.

### Selected publisher-purpose custody correction

The publisher purpose and observation purpose are separate originals. Their
`authority_id`, `operation_id` and `review_sources` need not equal. Authenticate
each against its own protected bytes and original joins; never equate, rewrite
or substitute their carriers. Join both to the same actual application
installation and payload, identity, global policy, window and recovery. Derive
the joint authority's `authority_id` and `publisher_authority_sha256` from the
publisher original. Preserve the observation assembly's bytes, intent digest,
purpose digest and object references unchanged. The reservation operation cannot
reuse either purpose operation or any already-excluded installation/enrollment
operation. Distinct review lists remain independently constrained; their union
grants no authority.

Select one fixed protected publisher loader under the actual ConfigurationDatabase
owner's original root. Bind its private registered handle to owner, lineage,
connection, original/payload bytes, protected file identities and exact publisher
bytes. Full recheck remains on the admitted owner loop. The joint original retains
that handle; its worker-side custody check does not call a loop-only loader or
replace the existing authenticated-worker admission.

Validate the publisher's sixteen fields and actual canonical bytes directly.
Its 1 MiB bound applies to that carrier, without translating literals into an
observation carrier whose size differs. Preserve the historical observation and
funding parsers. Cover the exact limit and one byte over, independent purpose
identities, every shared-field mismatch, protected-file replacement, forged
handles, cancellation, expiry and loop/worker custody.

This six-path source correction changes no gate, transaction order, assembly
original, SQL, catalog, F1 publisher or unavailable-current-policy facade.
Synthetic source tests cannot establish external approval, enrollment, ordinary
installation or runtime authority.

The six-path source correction is integrated. Independent review reports no
remaining findings. Worker and actual destination cohorts each pass the same
2,377 distinct pure/simulated cases and 7,131 phases; these are not additive.
Red controls, the earlier cancellation-oracle failure, source/dependency origins
and exact owned-process cleanup remain retained. Synthetic admission seams are
explicit. Genuine approval, the funding writer, SQL effects, ordinary installation
and runtime qualification remain separate.


### Bootstrap capacity and completion

Reserve bootstrap metadata before participating enrollment. Application receives
1 MiB in sixteen logical row slots of 64 KiB. Each Domain receives 128 KiB in two
64-KiB local slots for binding and denial. These serialization allowances do not
claim physical database storage bounds. Bound actual records and projections
within their slots; keep financial balances, ordinary-operation capacity and
existing terminal-close reserves separate and unchanged.

The application requires at most fourteen records: authority, intent, head,
completed reservation, three binding acknowledgments, activation, three denials
and three completion observations. Persist intent and its full allowance first.
Establish application, Knowledge and Memory bindings in that order, retaining
independently confirmed acknowledgments. Complete the immutable application
reservation only after all three bindings match.

Then each genuine local participant confirms that completed reservation and
performs one protected reserved-to-completed seal inside its existing binding
slot. The seal preserves immutable identity and has no replacement, reopening
or second completion. It adds no slot and no gate state. Local SQL refuses
enrollment until this seal exists. Partial bootstrap consumes its reservation,
permits no enrollment and resumes only the same intent; binding existence alone
does not authorize enrollment.

### Fixed gate and transaction owners

Gate states are reserved → open → closed or reserved → closed. Unreserved
tombstones, replacement, reopening and automatic adoption of existing enrollment
history are unsupported. Activation requires the completed reservation,
authentic complete assembly and current original readbacks; it creates no
financial capacity. A close before activation uses already reserved metadata
even when ordinary capacity is exhausted.

ConfigurationDatabase owns the fixed reserve, open, deny and reconcile
entrypoints. Its private participant binds the actual original owner,
process/thread/loop, connection, transaction, deadline and cancellation lifecycle.
It accepts no supplied connection, callback, success flag or detached receipt.
External verification finishes before SQL. Use schema, allocation guard, gate,
then dependent source/platform locks in the selected order; a late reader only
checks an already-held gate and cannot repair an omitted earlier lock.

Reserve uses the exact custodian-selected operation. Open requires the completed
reservation and genuine assembly originals. Deny binds one exact reservation,
Domain and canonical existing close EnrollmentCommand; its input is bounded to
32 KiB. Authenticate the close authority, enrollment identity, command digest,
expected revision/fence and all joint originals before mutation. Reconcile uses
the retained denial and original command. Financial-window expiry must not
prevent already-authorized terminal denial or reconciliation; owner lifetime and
exact retained scope remain mandatory.

### Denial before local closure

Every current Domain close first commits application denial for its immutable
close command. Forward local SQL requires the matching protected binding and
denial at the close write boundary, including exact authority, recovery,
predecessor revision/fence and atomic head/operation/tail correspondence.
Runtime roles receive no write privileges. A setting, Boolean or detached receipt
cannot replace the authenticated participant.

Publication and new current use lock and verify the same application gate in
their genuine application transaction. The publisher does not borrow a Domain
connection; remote observations do not transfer transaction authority. A denial
receipt proves application denial only. Confirmed local closure appends a
separate immutable completion observation binding its denial, command and
original receipt/head/tail digests.

An uncertain denial commit prevents local close until exact retained readback.
Only authoritative absence allows retry of the same command. An uncertain local
close keeps denial effective and reconciles that original operation. An uncertain
completion observation is read back independently and never rewrites denial.
Changed recovery, originals or stale commands remain closed and unresolved. Do
not create new identifiers, renew deadlines, replace authority, rebind or rewrite
evidence. Cancellation joins owned work and cleanup without inferring success.

### Gate source component evidence

The nine-path application component supplies bounded joint authority and record
validation, protected current-owner admission, gate storage, a forward source
migration and independent schema verification. The fixed original mutation entry
continues to refuse until the local Domain and genuine owner successors exist.
Parsed records and supplied SQL connections confer no publication authority.

Independent review found no confirmed findings. The final source checks pass
968 unit cases, including all affected allocation/enrollment/assembly regressions,
and 34 disposable SQL cases. The two cohorts contain 1,002 distinct cases; they
overlap earlier component evidence and must not be added to historical counts.
All 2,513 source files and 8,089 pinned dependency files are preserved. Every
setup/call/teardown phase passes without skips; all 166 unit and 141 SQL module
origins match. The SQL container, volume, fixture directory and eleven recorded
processes are independently absent; the unit process is absent too.

Earlier failed trials remain retained. An interrupted dependency environment
caused a prior regression run to fail before collection; validation used a new
isolated environment with matching package payloads. This is environment
mitigation, not a proven deletion-cause repair. No external custodian approval,
positive original-owned mutation, local Domain seal, ordinary migration
registration, installed contribution, current-policy opening or runtime authority
is established. Full delivery remains unassessed.

### Installation and implementation boundary

Install the application bootstrap contribution and all three forward local
close-enforcement successors before bootstrap custody or participating
enrollment. Verify the complete successor catalogs and provenance independently;
mixed installation never activates. Ordinary migration takes the existing
foundation and relevant enrollment/head locks so an old closer finishes first
or encounters the successor refusal boundary. Historical genuine owners refuse
the new exact catalog; their former direct SQL close sequence must also fail
without matching denial even when its old advisory guard is held.

Implement three serial contributions: nine new application gate, authority,
store, schema/migration and test paths; six new local binding/denial,
independent current-verifier and test paths; then the ten-path genuine owner
integration. Bind exact accepted predecessor bytes before each contribution.
Serialize shared enrollment and configuration owners with their other changes.
Gate mechanics alone do not remove unsupported publisher, Domain-original or
current-consumer refusals.

Ordinary registration remains separate: current Domain profiles, dispatch and
inventories, fresh/current verifiers, checksum/provenance checks and signed
wheel/schema artifact closure. Bind actual accepted catalogs at that stage;
this selection assigns no migration number or successor hash. Historical
migrations remain byte-identical.

Required counterexamples include both publish/deny arrival orders for each
Domain; partial installation/bootstrap; unreserved enrollment; preactivation
close with exhausted ordinary capacity; unchanged terminal reserves; wrong
publisher, Domain or recovery; forged denial; historical-owner and direct-SQL
close refusal; migration versus an in-flight closer; every uncertain commit
boundary; exact replay, stale commands, cancellation and independent cleanup.
This reviewed contract does not establish custodian provisioning, implementation,
ordinary-installed authority or runtime qualification. Preserve the historical
190-case assembly evidence within its original proof boundary.

## Later positive composition and unfinished scope

The selected publication records and protected-store preparation above do not
establish positive allocation. Concrete enrollment source producers now exist
under the [domain enrollment contract](domain-enrollment.md). Authentic complete
three-domain assembly and current readbacks, supported Domain allocation originals
and matching ordinary catalog authority remain prerequisites. Signed connection
bindings, caller snapshots, an authority file or empty tables cannot close these
gaps. No remote stub or distributed-transaction claim is allowed.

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

## Selected application Domain funding original

Through `ConfigurationDatabase.publish_budget_allocation`, derive the first application Domain allocation from the exact authenticated tenant/global policies and retained import. Persist the allocation row, immutable original, allocation publication and original receipt atomically. Authenticate complete current accounting and joint custody before mutation. An existing publication requires its original; this producer does not adopt or repair historical allocations.

The closed original has exactly the following fields:

```text
format: aep.application-domain-allocation-original.v1
deployment_id, domain=application_db, tenant_id
publication_operation_id, publication_request_sha256
publisher_authority_sha256
funding_authority_sha256
joint_custody_authority_sha256
origin{
  installation_operation_id, original_authority_sha256,
  database_origin_sha256, schema_origin_sha256, binding_sha256
}
policy_id, policy_revision=1, policy_sha256, global_policy_sha256
window_id, window_start, window_end, recovery_generation
allocation_fence=1
source_import{environment_id, generation, record_sha256}
limits{tokens, tool_calls, model_calls, cost_microunits}
```

Reuse the existing strict identifiers, digests, UTC6, exact integer and canonical RFC8785 grammars. Bound the complete canonical original to 8,192 bytes; retain its SHA-256 separately, never as a self-digest. Derive every field from authentic originals and the existing publish command. `publication_request_sha256` hashes that command; the command does not contain the original’s digest. Compare `recovery_generation` to the actual allocation row’s `recovery_id`; it creates no additional allowance identity.

Add immutable nullable/no-default `allocation_original bytea` and `allocation_original_sha256 text` columns to `budget_allocations`. New supported rows require the exact canonical pair and matching identity/limits. Historical NULL rows remain unavailable; no backfill, adoption, replacement or extra balance is permitted. Preserve all other policy dimensions, global conservation, existing counters and committed or uncertain holds.

Under the allocation guard and required row locks, read retained state before attempting insertion. Exact authorized replay rejoins the real originals and returns its retained receipt without another allocation, debit or source tail. Historical replay supplies no new use and does not require a renewed window. Conflicting policy, import, origin, window or recovery refuses.

Complete current accounting must distinguish genuine known-empty pre-allocation state from historical NULL capacity, unsupported source state and incomplete observations. The genuine bootstrap/import owner must establish this precondition. If it cannot, allocation creation remains blocked; no fixture row, completeness flag or inferred absence may supply it.

### Fixed publisher source participant

Application allocation publication uses a fixed ConfigurationDatabase source/tail participant on the publishing owner’s actual connection and outer transaction. Authenticate the fixed application-enrollment original independently against that owner’s protected installation, full journal pin record, locator and database/schema lineage, then join the actual enrolled head, enrollment command, receipt and complete tail history to the joint original. The participant requires the separately approved funding and publisher originals; enrollment metadata alone grants no funding authority.

Preserve Domain-only owner checks unchanged. Do not pass publisher handles through Domain source/tail entrypoints, borrow a Domain connection or accept caller-selected callbacks, plans or success flags. The fixed publisher participant acquires schema, allocation and joint-gate custody before lifecycle/enrollment/source/platform locks, captures the complete current source projection and atomically persists the selected allocation source transition with its allocation, publication and receipt. Exact replay appends nothing; uncertain commit permits reconciliation only.

Use a private `_original_allocation_preparation` context on the admitted,
idle ConfigurationDatabase owner. Bind the original process, thread and event
loop. Open the three Domain owners with distinct exclusive witnesses. Verify
completed assembly, protected originals, the joint original and current
readbacks without running enrollment or assembly. Public register, publish
and revoke interfaces stay unchanged. Reject overlapping preparation,
supplied connections, detached handles and caller assertions of readiness.
Finish external verification before publisher SQL. Recheck ownership after
waits and before effects or return. On exit invalidate preparation first,
join its invocations and then release its children. Preserve pending cleanup.

Only the registered publisher transaction lease may start an attempt or
reconcile an exact command. Before the first effect, bind the canonical
command, operation and digest to the preparation, original connection,
database, backend, recovery, allocation guard, top-level transaction and
actual tracked worker. Keep the existing deadline and lock order. Never
automatically resend after an uncertain commit.

On a subsequent exact invocation, reconcile under the same guard in a fresh
transaction on the same authenticated connection. Return an authenticated
matching receipt unchanged. Without a receipt, require proof of an aborted
transaction, a joined worker and complete guarded absence before any further
attempt. Repeat current authorization and accounting checks. A committed
transaction with no receipt is an integrity failure. Inconclusive or expired
evidence, changed identity and partial state prevent retry. Preserve owner
invalidation after escaped errors. Restart without authenticated attempt and
worker completion evidence leaves a missing receipt unresolved.

Closed records and component mechanics may be prepared independently. Genuine publication remains blocked until complete current accounting, authentic enrolled/imported pre-allocation state, approved originals and ordinary successor catalogs qualify. This participant neither initializes enrollment nor bypasses the stopped bootstrap.

The fixed private interfaces are:

```python
_prepare(owner, raw_command, *, funding_original, joint_original)
_transaction(prepared)
_application_allocation_change(lease)
_persist_application_allocation(change)
_assert_current(lease)
```

The tracked ConfigurationDatabase publishing invocation owns preparation and one
joined SQL worker. Authenticate that worker and the owner's original opened
connection. The new transaction is the sole outer transaction; do not nest the
existing publication or gate transaction, which already acquires later locks.
After schema verification, acquire allocation and joint-gate custody, lifecycle,
enrollment and the complete fixed current-source SHARE locks before platform,
original/unsealed checks, enrolled history and financial rows. Keep early custody
outside effect savepoints and reject a missing or lost guard instead of acquiring
it late.

The fixed application-domain-enrollment-authority.json leaf retains its existing
16,384-byte grammar. Join the publisher's protected installation, database/schema
origin, binding, complete journal pin record and locator to its authentic
enrollment command, receipt and joint application entry. Recheck protected bytes
and file/root identities after boundaries. Register live handles against the
actual owner, task, worker, connection, backend, transaction, lineage, deadline
and cancellation state; invalidate them on exit or rollback.

Require an existing authenticated enrolled head and complete bounded history;
this participant cannot enroll, close, rotate, repair or adopt it. Use the shared
forward descriptors and closed application_allocation family. Permit exactly one
new allocation INSERT with its original and one atomic head/tail transition;
exact replay appends nothing. Preserve five witnesses, 4,096 rows, 64 MiB, terminal
reserves and stricter original bounds. Independently reread history and source
state before savepoint exit and outer commit. Any later publication or receipt
failure rolls back the entire effect. Unknown commit permits reconciliation only.

### Guarded absence and allocation accounting

Only the first allocation on an unchanged enrolled baseline can yield a
private absence observation. Require the same verified assembly and
Application acknowledgment across invocations, an aborted prior transaction
and a joined worker. Match the locked operation, receipt, head and sole tail
to the acknowledgment, and the gate activation to the confirmed assembly.
Verify every row count, byte total and source digest across all 30 relations.
Any preexisting budget, grant or completion row blocks this path, including
an allocation with a null original. An exact historical receipt still takes
precedence. A missing or inconclusive [transaction status](https://www.postgresql.org/docs/18/functions-info.html)
leaves the outcome unresolved. Consume the observation once in the same
transaction. It grants no permission to send or retry.

The detached accounting planner joins both purposes, joint custody, enrolled
scope and the exact command to the allocation original. Reconstruct every
column of the initial row, including the tenant policy digest, recovery,
window, four limits, zero counters and initial fence. Compare complete scans
and accept only one matching insert before calculating the v3 source tail.
The planner cannot persist a change. Publication still requires authentic
signed capacity and original pre-allocation evidence, validated catalogs
and one guarded transaction for the allocation, accounting and receipt.
Loss of the original worker evidence keeps a missing receipt unresolved.

## Funding policy and installation checks

Derive the first Application allocation from the canonical publish command,
both original purposes, joint custody, tenant and global policies and the
pre-allocation accounting snapshot. Check all seven budget dimensions,
including outstanding liabilities, before taking the four Application
limits. Reject adoption of a prior tenant policy. This calculation supplies
no signature, spending authority or proof of snapshot completeness.

Bind the assembly receipt digest to the exact confirmed revision-eight
assembly head bytes. Bind each activation readback digest to the canonical
acknowledgment reference returned by that domain. Require all three
references, their original enrollment links and the locked Application
head, operation and receipt before treating the first allocation as absent.
A confirmed historical receipt takes precedence. An uncertain write
permits observation only.

The private installation check validates the packaged Application inventory
and joins the installation, enrollment command and authority, journal pin,
locator and joint record. Check the eight separately pinned source files
for amount, publication, gate, custody and predecessor comparison. Fresh
M72 with postconditions v22 and ordinary M73 are distinct. A packaged
match cannot register a successor, establish the installed catalog or
authorize an allocation.

## Selected C10 funding and genuine composition

Preserve the fixed private interfaces:

```python
prepare_model_allocation(phase, *, operation_id, plan_sha256)
bind_model_grant(lease, *, verification_id)
```

Require a registered live `ModelQualificationPhase` and the actual application connection, backend and transaction. Derive scope from its real operation/context. Rejoin the current tenant publication and immutable ancestry, allocation original, signed policies/import, joint gate and genuine project partition. A copied phase, detached record, caller-selected vector or supplied connection confers no authority.

The application-only forward owner kinds are `c10_operation` for the authentic operation’s root and `c10_verification` for its authentic verification child. Their limits derive from the authenticated plan ceiling within actual funded project capacity. A ceiling is not funding authority. Existing Vec4 partition triggers remain the sole counter-debit path; Python does not duplicate them.

Reserve the child’s exclusive four-dimensional liability through the existing Vec4 participant. Set the Domain `request_id` to the exact `c10_reservation_id`. Derive the fixed request digest from authenticated scope, plan, child, fence, vector and deadline; re-read the actual Domain receipt and verify all corresponding fields. The existing verification-association grammar remains unchanged.

Derive a fresh `AccountingClosure` from authentic assembly originals, current readbacks and complete application source/tail ancestry. Retained publication closures remain historical originals. C10 ledger maxima and their associated exclusive Domain holds describe the same liability, not two independent balances. Preserve uncertain holds; neither retries nor new identifiers create capacity.

After `_enter_foundation` authenticates the actual owner/schema, acquire the deployment allocation guard and original joint gate **before `_scope`, `_reference` and every dependent source or Human-project read**. Derive the gate identity from authenticated owner custody, not an earlier source query. Then preserve the existing reference, complete Human/session/provider/principal/project checks, current-source guards, platform/original/model checks and Domain row order. Full Human authorization precedes every financial or metadata effect.

This selected funding prologue precedes the generic Human-first composed-admission order. It replaces earlier Human-before-allocation-serialization wording for this future path only; historical owner behavior and evidence remain unchanged. The first `_reference` SELECT already acquires a source-relation lock and therefore cannot precede the gate.

Acquire custody in the real outer transaction, outside effect savepoints. Late participants assert already-held custody and cannot acquire a missing earlier lock. The financial order is `budget_allocations` → `budget_projects` → root-to-leaf `budget_envelopes` → reservation/request/operation/intent and grant-association effects. Preserve the two-second lock, five-second statement, ten-second transaction and stricter owner bounds. Recheck originals, owner/thread/transaction lifetime, database time, cancellation and held guards after waits and before effects or return.

In the second issue transaction, preflight the complete virtual post-effect financial and metadata state, then compose current original/gate/accounting checks, genuine project partition, parent and child, exclusive Domain reservation, existing C10 ledger debit and grant, C10 bind tail and exclusive allocation association, final rechecks and one outer commit. Participants neither open another connection nor commit independently. Sequential source-change savepoints share that transaction and never nest.

The serial shared-accounting owner authenticates closed allocation, partition and funding families before generic identity assumptions. The initial allocation family witnesses one allocation INSERT. Funding `parent`, `child` and `reserve` stages respectively witness project UPDATE plus root INSERT; parent UPDATE plus child INSERT; and child UPDATE plus request/operation/intent INSERTs. Preserve the five-witness bound, actual canonical originals, typed preimages/postimages and complete positive row growth without shrink offsets.

Use these fixed source-operation keys:

```text
application-allocation:
  "application-allocation:" +
  SHA256(canonical_json(
    [deployment_id, tenant_id, policy_id, window_id, recovery_generation]))

c10-funding:
  "c10-funding:" +
  SHA256(canonical_json(
    [deployment_id, original_operation_id, verification_id, stage]))
```

Family validators rederive the keys, scope, funding/publisher/joint-original digests, import, limits and physical witnesses. Exact replay appends no tail. Shared current capture includes all seven accepted model-call columns and both allocation/project original pairs; historical scanners, fingerprints and enrollment evidence remain unchanged.

Any intermediate failure rolls back every new effect in that outer transaction. Unknown commit permits exact reconciliation only, without another reservation or premature release. Test claim-versus-release in both orders and retain all uncertain liabilities.

Each unnumbered SQL contribution requires an independently declared complete composed predecessor and successor catalog. Contribution-local verification does not establish the complete predecessor. Preserve older verifiers and migration bytes; root separately selects ordinary numbering, provenance and installation closure.

Select a fixed application funding predecessor validator over ordinary M71,
the exact Archive72 and amount73 deltas, the five publication metadata stores,
the application gate and the complete accepted local custody contribution.
The pure `project_to_m71(catalog: dict) -> dict` returns a detached comparison
copy. `verify_funding_predecessor_catalog(connection, binding) -> None`
authenticates the application connection, role binding, exact ordinary ledger
through73 and complete observed catalog. Neither API supplies authority,
changes persistent state, acquires row locks, manages transactions or installs
DDL. Accept no caller-supplied expectations, optional overlays or permissive
modes; an installation-checksum profile is not an ordinary predecessor.

Declare every overlay independently from the later funding migration. Reverse
only exact authenticated local custody additions, then the application gate,
then the five publication stores, then the unchanged amount73 and Archive72
projections. Require the complete remaining catalog to match the immutable
ordinary M71 anchor. Match complete object tuples and multiplicities before
removal, including constraints, indexes, policies, ACLs, function properties
and bodies, triggers, incoming references and generated types. Preserve unknown
objects, external triggers, unrelated types, sequences and extensions so that
undeclared content refuses. Never filter by a naming prefix or derive expected
objects or a composed digest from the candidate target.

The accepted local custody delta adds two tables, ten functions, ten triggers
and four generated types. It also adds three constraint-trigger catalog rows
to existing enrollment table descriptors; it replaces no existing object.
Freeze the independently declared accepted before/after reference catalog rows
and the complete application-gate and publication declarations before coding.
These local reference catalogs are M71-plus-gate observations, not a full
M73/publication/custody digest or genuine installation evidence.

The composed disposable fixture prepares ordinary M71, Archive72 and amount73,
then publication/application-gate metadata and the accepted
`custody_close_schema.create_schema` DDL. Classify the last step as explicit
fixture composition. The existing custody migrator/verifier remains M71-bound;
do not invoke it as an M73 migrator or relax its predecessor checks. Retain its
M73-refusal control. This fixture qualifies catalog mechanics only, not ordinary
custody migration, genuine current authority or installed behavior.

Projection tests must prove input nonmutation and refusal of missing, altered,
duplicated and undeclared objects. Successful SQL observation must preserve
catalog, rows, ledger, backend and transaction identity. It performs no SET,
DDL, DML, custody-store calls or transaction control. Funding originals,
enrollment and genuine producer qualification remain separate prerequisites.

Keep `_require_current_policy()` closed until genuine producer/phase/accounting, ordinary successor catalogs, authentic enrollment and dependent claim checks qualify. Component fixtures establish mechanics only. The blocked bootstrap and dependent genuine integration remain stopped.

PostgreSQL’s [explicit-locking guidance](https://www.postgresql.org/docs/18/explicit-locking.html) supplies the consistent-order and savepoint-lock semantics. Its [INSERT reference](https://www.postgresql.org/docs/18/sql-insert.html) explains why BEFORE INSERT effects require locked-read-before-insert replay handling. These SQL references establish neither project authority nor runtime qualification.

### Terminal caller and regression ownership

The genuine F3 integration includes these two existing callers in addition to
its previously selected paths. Assign their paired regressions to the same
serial integration owner:

| Source | Paired regression ownership |
| --- | --- |
| `src/ai_support/deployment_control/configuration_model_control.py` | `tests/unit/test_configuration_model_control.py`; `tests/integration/backend/test_configuration_model_control.py` |
| `src/ai_support/model_configurations/qualification_store.py` | `tests/unit/test_model_qualification_store.py`; `tests/integration/backend/test_model_qualification.py` |

Bind `_store_plan` to the existing probe source-plan transition and
`ModelQualificationControl._refusal` / `_fail_probe_preclaim` to the existing
source-refusal transition. Require their authentic retained operation/context
and source predecessors; an inserted plan or caller record cannot manufacture
that history. Exact replay appends nothing. All participants use the actual
registered phase and connection, with the selected early custody acquired
before `_scope`, `_reference` and dependent reads. No phase or funding lease
survives its transaction or crosses an external await.

Compose `complete_model_verification` and `record_model_qualification` through
fixed same-phase persistence participants. Keep independent verifier, target
and child observations outside SQL. After authentic evidence is available,
persist the completion record, completed grant, immutable Q, terminal model
operation and matching complete source head/tail in one outer commit. Their
actual original joins and capacity checks remain mandatory. A failure between
any writes rolls back the whole new terminal effect; a completed grant must not
become visible without its corresponding Q and terminal operation. Do not
weaken the current tail verifier to accommodate the former split transactions.

A durable claim remains no-resend evidence even when local attempt bytes were
not assigned or no response arrived. Preclaim refusal requires the locked
durable grant to be absent, issued or held, no operation send claim, and exact
original context/source correspondence. An exception, in-memory absence or
zero observed requests is insufficient. Preserve all claimed and uncertain
liabilities.

Neither source refusal, C10 zero-cost completion nor
`release_completed_attempt` settles or refunds Domain capacity. The latter
releases positively quiescent attempt custody only. Original-backed Domain
settlement/no-send release and a genuine registered revocation invocation
remain separate prerequisites; supplied connection/binding values do not
establish terminal authority.

Paired regressions must cover exact plan/refusal replay, durable-claim versus
preclaim races, stale/cross-transaction handles, cancellation after waits,
rollback between every completion/Q/operation/tail write, and uncertain commit
without resend or refund. Keep original-owner checks, complete current
accounting, protected funding/joint originals, authentic enrollment/import,
ordinary successor catalogs and dependent claim qualification as gates.
Component fixtures confer no genuine authority. Current-policy admission
remains closed; this scope selection does not resume blocked bootstrap or
grant implementation, installed or runtime credit.

## Selected funding source identities

Select closed digest-linked identities for the allocation, project-partition and
C10-funding families. These records describe retained source effects; parsing
does not establish funding, original custody, a registered phase or permission.
Keep existing historical families and original-record schemas unchanged.

Every identity contains exactly these common fields and its variant fields:

```text
common:
deployment_id, environment_id, tenant_id, operation_kind, operation_id

application_allocation:
policy_id, window_id, recovery_generation,
publication_operation_id, publication_request_sha256,
allocation_original_sha256

project_partition:
application_project_id, original_operation_id, context_sha256,
tenant_publication_sha256,
allocation_original_sha256, partition_original_sha256

c10_funding:
application_project_id, original_operation_id,
verification_id, c10_reservation_id,
plan_sha256, tenant_publication_sha256,
allocation_original_sha256, partition_original_sha256,
parent_envelope_id, child_envelope_id,
ceiling, deadline, stage
```

All fields are required and non-null. The exact operation_kind chooses the
variant. Use existing bounded identifier/text, lowercase SHA-256, Vec4 and
Domain-deadline grammars without changing their wire types. Preserve canonical
record and tail bounds. The environment is the actual installation/phase
environment; authenticated configuration-import source environment stays inside
the original. Resolve policy, purpose, import and origin joins through retained
original bytes instead of duplicating them as caller metadata.

Derive operation_id using canonical JSON and SHA-256:

```text
application_allocation:
"application-allocation:" + SHA256(canonical_json(
  [deployment_id, tenant_id, policy_id, window_id, recovery_generation]))

project_partition:
"project-partition:" + partition_original_sha256

c10_funding:
"c10-funding:" + SHA256(canonical_json(
  [deployment_id, original_operation_id, verification_id, stage]))
```

Stage is exactly parent, child or reserve. source_key remains canonical encoding
of the validated operation ID. Historical or cross-family collisions refuse;
there is no alternate-key fallback.

Allocation authenticates the fixed publisher participant's actual custody,
connection and transaction. Rejoin allocation original, both protected purposes,
joint original and actual publish command, including scope, key inputs, command
operation/request digest and allocation-original digest. Resolve signed policy
and import lineage through those originals. Domain-only guards remain unchanged.

Partition uses the actual registered ModelQualificationPhase and its owner,
lease, connection, project and signed-map entry. Bind original_operation_id and
context_sha256 to that phase's actual operation/context. Rejoin tenant
publication and allocation/partition originals, including policy, window,
recovery, import and limits. C10 funding additionally joins the real issue
attempt, retained plan, verification/reservation, parent/child identities,
ceiling, deadline and exact reserve request/receipt. Match typed physical keys
and actual counter effects; table names or detached digests alone do not suffice.

Select these producer rules without changing the general Domain API:

- The C10 Domain operation_id and request_id both equal the issuer-derived
  c10_reservation_id. Exact replay compares the retained receipt and makes no
  operation-alias INSERT. The source-stage operation_id remains distinct.
- Root reuse applies only to the same retained model operation and grant.
  Identical issuance returns the same verification/root and retains its first
  parent tail, with no new parent event. Changed-plan or second-grant attempts
  refuse without new child, reservation or debit. Preserve global operation-ID
  uniqueness; a second verification requires a separate future selection.
- Refuse first materialization of an all-zero partition before effects. Its
  zero counter addition cannot provide the selected changed allocation witness.
  Zero-valued declarations and records remain valid nonauthorizing data. Never
  fabricate an UPDATE witness or admit a zero-change source tail.

Each new family uses the existing terminal admission envelope:

```text
transition = admit
before = null
after = {revision: 1, phase: terminal, plan_sha256: null}
operation_state = succeeded
blocking_codes = []
plan = null
```

The funding identity's plan digest does not create a planned source admission.
Keep these exact effects and inserted-row counts:

| Family or stage | Physical effects | INSERT count |
| --- | --- | --- |
| Allocation | allocation INSERT | 1 |
| Partition | allocation counter UPDATE; project INSERT | 1 |
| Funding parent | project counter UPDATE; parent envelope INSERT | 1 |
| Funding child | parent envelope UPDATE; child envelope INSERT | 1 |
| Funding reserve | child envelope UPDATE; request, operation and intent INSERTs | 3 |

Keep sorted unique witnesses, typed-key digests, actual before/after fingerprints,
positive growth without shrink offsets and the five-witness ceiling. Admit no
deletion. New terminal events reserve no future source transitions; existing
close, grant, qualification and refusal reserves stay charged. Preserve ordinary
metadata charging and source-operation counting.

The eight-path source/unit contribution owns new project_partition_source_records
and application_funding_source_records modules and their unit tests, plus existing
source_tail_records, source_tail_transitions and their unit tests. Each new module
exposes check_identity(value: dict) -> None and
check_terminal_admission(request: dict) -> None. The funding module handles only
allocation and C10-funding variants; the partition module handles only partition.

Dispatch new identities before generic configuration/idempotency assumptions.
Retain the closed common request envelope and enforce complete family-specific
witness patterns; recognition in growth accounting grants no admission. Preserve
source_key, initial_reserve and check_tail_body signatures and accounting.
fold_source binds new scope to actual enrollment authority while preserving
historical reconstruction. Exact retained-byte replay returns the current head
and original receipt with no append or charge, including replay after closure.
Changed requests, fabricated tails, duplicate keys, new admission after closure
and use of funding events as probe/activate claims refuse.

Keep physical projection, producers, original-custody joins, schemas and
enrollment outside this pure contribution. Later c10_source_delta integration
dispatches new families before idempotency_scope, verifies complete actual
original joins and witnesses, and retains the one-savepoint/one-persistence
contract. It still requires accepted records/projection, genuine owner interfaces
and a complete independently frozen successor fixture/catalog. No current head
may be rehashed and no enrollment synthesized.

## Selected pure funding and partition records

One independent four-file component prepares the allocation and project-partition
records together. It owns application_funding_records.py and
test_application_funding.py under deployment_control and unit tests, plus
project_partition_records.py and test_domain_project_partitions.py under
domain_budgets and unit tests. Later full producer/storage contributions consume
these accepted files serially; no duplicate parser or concurrent replacement is
selected.

Freeze these private interfaces:

```python
FUNDING_PURPOSE_FILE = "application-domain-funding-authority.json"
funding_purpose(raw: bytes) -> dict
allocation_original(raw: bytes) -> dict
allocation_original_sha256(raw: bytes) -> str
validate_allocation_record_links(
    raw: bytes, *, raw_publisher_purpose: bytes,
    raw_funding_purpose: bytes, raw_publish_command: bytes,
) -> None
partition_original(raw: bytes) -> dict
partition_original_sha256(raw: bytes) -> str
validate_partition_allocation_link(raw: bytes, *, raw_allocation_original: bytes) -> None
```

These pure functions perform strict canonical parsing, actual-byte hashing and
content comparisons only. Return fresh detached dictionaries or None; no owner,
connection, supplied vector, callback, capability or approval flag is accepted.
Do not perform file, network, database, subprocess, clock or authority lookups.
Coherently constructed synthetic records can satisfy content checks without
granting spending, original custody or runtime permission.

Reuse the existing strict JSON/RFC8785, depth32/node100,000, Text512NoNul, digest,
operation-ID, installation-UUID, UTC6 and exact integer grammars. Require exact
bytes and check bounds before decoding. Funding purpose retains the 1 MiB bound
and one through 256 strictly ordered unique review-source tuples; retain the
existing special repository-binding text grammar. Both originals are bounded
to 8,192 bytes and contain no self-digest or optional fields. Revision and fence
are exact integer 1; import generation is 1 through 2**53-1 and each Vec4 amount is 0
through 2**53-1. Require valid ordered window timestamps without consulting the
current clock. Booleans, floats, numeric strings and noncanonical input refuse.

Allocation joins compare both purposes' complete installation identity, origin
and binding digests, global policy and window. Match their actual byte hashes to
the allocation's publisher/funding digests and five-field origin. Require the
existing command parser's publish action, authentic publisher digest, operation
and complete command hash, then join its tenant, policy and import locators.
The two purpose authority IDs, operation IDs and review lists may differ. Do not
equate import-source environment with installation environment or authenticate
review-source approval through these comparisons.

Partition joins require the actual allocation-byte digest, equality of the
shared deployment/tenant/domain/policy/global/window/recovery/import fields and
each partition amount no greater than its allocation amount. This proves neither
signed partition-map selection nor aggregate project conservation.

Use content-free ValueError diagnostics with suppressed underlying chaining:
application_funding_record_input, application_funding_record_join,
project_partition_record_input and project_partition_record_join. Parser/digest
errors use input; content-join errors use join. Unit controls cover independent
golden bytes/digests, every closed object/scalar boundary, purpose separation,
each comparison, legitimate differing identifiers, detached output, zero/equal
vectors, no ambient effects and safe diagnostics. SQL storage/catalogs, protected
file loading, genuine signatures/originals, source families, current accounting,
ordinary installation and current-policy qualification remain separate.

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

## Funding predecessor source evidence

The four-file fixed predecessor component is integrated and independently
reviewed. Destination verification passes 122 unit cases and 99 complete pure
projection controls; the retained disposable SQL cohort passes 44 cases. These
are separate evidence lanes. Initial destination collection failed before test
execution because a private control file was outside the project test tree;
separate correctly scoped cohorts passed without product changes.

The new funding owner authenticates exact scalar types and values before
historical amount/Archive projections remove rows. Both Boolean/integer
substitution regressions were reproduced before repair. Historical projectors,
M71 custody refusal and prior failed trials remain preserved. All unrelated
source and retained dependencies remain unchanged. Funding authority, genuine
enrollment, ordinary custody migration, installed/runtime qualification and
full delivery-unit acceptance remain unclaimed.
