# Human identity lease originals and SQL revocation facts

This is the selected source-preparation contract for the tenant-human owner
`identity.human_leases_and_revocations`. The pure record module is implemented
with focused local source evidence. Original SQL/auth implementation, the numbered
migration, installation/catalog acceptance and installed qualification remain
pending. It adds no public lease endpoint, bearer credential, Run/Case dispatch
or resume authority. Pure records precede migration numbering; original SQL/auth
integration retains its later serial gates. C10 remains Temporal bootstrap.

## Contents

- [Authority and source seams](#authority-and-source-seams)
- [Native types and six records](#native-types-and-six-records)
  - [HumanIdentityLease](#humanidentitylease)
  - [LeaseCustody](#leasecustody)
  - [LeaseRevocationFloor](#leaserevocationfloor)
  - [LeaseBudget](#leasebudget)
  - [LeasePublicationEvent](#leasepublicationevent)
  - [HumanLeaseSqlSnapshot](#humanleasesqlsnapshot)
- [Pure record module](#pure-record-module)
  - [Selected pure interfaces](#selected-pure-interfaces)
  - [Intrinsic validation boundary](#intrinsic-validation-boundary)
  - [Pure verification and later integration](#pure-verification-and-later-integration)
- [Private APIs and diagnostics](#private-apis-and-diagnostics)
  - [Publish created OIDC session](#publish-created-oidc-session)
  - [Read browser original](#read-browser-original)
  - [Read identity snapshot](#read-identity-snapshot)
  - [Advance user lease floor](#advance-user-lease-floor)
  - [Snapshot diagnostic ordering](#snapshot-diagnostic-ordering)
- [Storage and SQL constraints](#storage-and-sql-constraints)
  - [Human identity leases table](#human-identity-leases-table)
  - [Human lease revocation floors table](#human-lease-revocation-floors-table)
  - [Human lease budgets table](#human-lease-budgets-table)
  - [Human lease audit table](#human-lease-audit-table)
  - [Human lease outbox table](#human-lease-outbox-table)
  - [Derived values and original denial joins](#derived-values-and-original-denial-joins)
  - [Fixed database function and trigger closure](#fixed-database-function-and-trigger-closure)
- [Transactions, locks and limits](#transactions-locks-and-limits)
- [Migration, verification and remaining gates](#migration-verification-and-remaining-gates)

## Authority and source seams

The existing [OIDC callback](../../src/ai_support/auth.py) verifies the original
authorization-code transaction and signed claims, rechecks the active provider
under the tenant guard, resolves the exact tenant/provider/issuer/subject
principal and creates the session. Only that successful ordinary or sensitive
code flow may publish a new lease. Federation testing does not publish a lease.
The API process and its existing checked application runtime connection are the
trusted boundary; a database row or tenant GUC alone does not prove OIDC.

The callback calls the private publisher after the existing new-session and
issue_activity inserts, immediately before commit and cookie issuance. Original custody,
one publication audit, one publication outbox, accounting, session and activity
commit atomically. The earlier consumed login transaction remains consumed on
failure; retry requires a new code flow. Do not persist provider tokens, codes,
cookies, nonces, PKCE verifiers, credentials or broad claims.

The [identity resolver](../../src/ai_support/login_identity.py) retains its exact
tuple and never links by email or reinstates suspension. Session creation
metadata stays unchanged. The existing [Domain](../../src/ai_support/domain.py)
session/current-project resolver, Case original-session reads and browser idle
semantics remain unchanged. This unit makes no domain.py edit or Run/Case wiring.

Ordinary logout or browser idle ends browser authority; it does not replace,
renew or by itself revoke the original finite work identity lease. The original
absolute expiry and current provider, principal, recovery and permission fences
still apply. Explicit revoke-all-sessions additionally fences older originals.
New login creates a distinct original and never clears a work authorization block
or substitutes its lease into previously admitted work.

The [revoke-all owner](../../src/ai_support/access/user_sessions.py) already
updates sessions and the principal revision, then calls
[tenant_session_change](../../src/ai_support/access/journal.py) in one authorized
transaction. That journal API returns the tenant revision, not an event ID.
Keep its signature and receipt semantics. The new floor helper derives the exact
event from the current locked tenant/principal revisions and requires one matching
closed denial and its audit/outbox parents. It accepts no event or revision from
a caller. Exact command replay remains before mutation and never fences a later
login again.

Platform-local operators have separate deployment/environment/operator sessions.
They do not supply tenant-user/provider identity. Service-owned work keeps null
human authority. A sensitive-authentication proof remains the existing separate
recent-auth proof, never a lease or permission grant.

## Native types and six records

The public HumanIdentityLease schema is unchanged, including all nine required
fields and its closed-object rule. The following stricter producer/SQL formats
describe this private owner; they do not narrow the published input schema for
unrelated owners. Native validation uses exact types: bool is never an int.

Use the existing ContractRegistry, strict_json and RFC8785 canonical_json.
Original bytes are strict UTF-8, duplicate-free, at most 32768 bytes and at most 64
JSON nodes; exactly the public nine keys are accepted. Native strings reject NUL
and invalid Unicode. SQL text also rejects NUL. All timestamp values are finite,
UTC-normalized Python datetime values at exact microsecond precision, years1–9999.
Accept only an exact `datetime` whose tzinfo is either an exact
`datetime.timezone` with zero offset, or an exact `zoneinfo.ZoneInfo` with key
exactly `UTC` or `Etc/UTC` and verified zero offset. Reject datetime/timezone
subclasses, arbitrary tzinfo, naive values, nonzero offsets and all other zone
keys before invoking untrusted hooks. Validate native types before field/offset
access, then normalize the detached returned value to `datetime.timezone.utc`
without float conversion. These are the selected native UTC forms, not permission
to normalize arbitrary offsets or accept additional wire timestamp aliases.

Psycopg's [date/time adaptation documentation](https://www.psycopg.org/psycopg3/docs/basic/adapt.html#date-time-types-adaptation)
describes connection-TimeZone-dependent ZoneInfo values. The locked Psycopg 3.3.9
adapter uses the UTC singleton for `UTC` and ZoneInfo for other zone names; the
selected narrow forms accommodate genuine UTC rows. Pure factory checks do not
qualify a database observation or authenticate its producer.

The original owner emits exactly `YYYY-MM-DDTHH:MM:SS.ffffffZ`, including six
fraction digits when zero. Signed integer exp is converted with UTC epoch and
timedelta; never use float timestamp round-tripping.

Safe integer bounds are private storage/canonicalization bounds, not a public
schema change. An out-of-bound existing row is unavailable, not coerced.

| Scalar | Native format | Exact SQL column predicate (`V` is the column) |
| --- | --- | --- |
| text | exact str; strict UTF-8; no NUL; 1..512 Unicode code points | `text NOT NULL CHECK (char_length(V) BETWEEN 1 AND 512)` |
| hex32 | exact str matching [0-9a-f]{32} | `text NOT NULL CHECK (V ~ '^[0-9a-f]{32}$')` |
| sha256 | exact str matching [0-9a-f]{64} | `text NOT NULL CHECK (V ~ '^[0-9a-f]{64}$')` |
| revision | exact int (bool rejected), 0..9007199254740991 | `bigint NOT NULL CHECK (V BETWEEN 0 AND 9007199254740991)` |
| instant | exact datetime, UTC-normalized, microsecond precision, years1..9999; no float conversion | `timestamptz NOT NULL CHECK (isfinite(V) AND V >= '0001-01-01 00:00:00+00'::timestamptz AND V < '10000-01-01 00:00:00+00'::timestamptz)` |
| wire | exact bytes, strict UTF-8, 1..32768 bytes, strict duplicate-free public schema object; original RFC8785 canonical bytes | `bytea NOT NULL CHECK (octet_length(V) BETWEEN 1 AND 32768)` |

### HumanIdentityLease

unchanged public wire record. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `tenant_id` | text | no |
| `user_id` | text | no |
| `lease_id` | text; producer: hex32 | no |
| `identity_provider_id` | text | no |
| `provider_revision` | public nonnegative integer; producer: revision | no |
| `authorization_revision` | public nonnegative integer; producer: revision | no |
| `recovery_generation` | text | no |
| `validated_at` | public RFC3339 date-time; producer: instant serialized YYYY-MM-DDTHH:MM:SS.ffffffZ | no |
| `expires_at` | public RFC3339 date-time; producer: instant serialized YYYY-MM-DDTHH:MM:SS.ffffffZ | no |

### LeaseCustody

immutable original row/native record. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `tenant_id` | text | no |
| `lease_id` | hex32 | no |
| `user_id` | text | no |
| `source_session_hash` | sha256 | no |
| `source_transaction_hash` | sha256 | no |
| `source_purpose` | enum: login, sensitive_reauthentication | no |
| `principal_binding_sha256` | sha256 | no |
| `identity_provider_id` | text | no |
| `provider_revision` | revision | no |
| `authorization_revision` | revision | no |
| `recovery_generation` | text | no |
| `validated_at` | instant | no |
| `expires_at` | instant | no |
| `original_id_token_expires_at` | instant | no |
| `wire_bytes` | wire | no |
| `wire_sha256` | sha256 | no |

### LeaseRevocationFloor

monotonic row, immutable read value. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `tenant_id` | text | no |
| `user_id` | text | no |
| `minimum_authorization_revision` | revision | no |
| `source_event_id` | str \| None; event is existing journal token_hex(16) but accepts native text1..512 to preserve exact predecessor contract | yes |
| `tenant_authorization_revision` | revision | no |

### LeaseBudget

monotonic accounting row, immutable read value. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `tenant_id` | text | no |
| `original_count` | exact int0..4096 | no |
| `charged_bytes` | exact int0..67108864 | no |

### LeasePublicationEvent

closed immutable JSONB event in two tables. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `schema_version` | constant: 1 | no |
| `tenant_id` | text | no |
| `event_id` | hex32 | no |
| `operation` | constant: human_identity_lease_issued | no |
| `lease_id` | hex32 | no |
| `user_id` | text | no |
| `lease_sha256` | sha256 | no |
| `occurred_at` | UTC wire timestamp | no |
| `source_transaction_hash` | sha256 | no |
| `recovery_generation` | text | no |

Storage columns: `tenant_id`, `lease_id`, `record`.

### HumanLeaseSqlSnapshot

private immutable data-only native result; never persisted as a grant. Every field is required; null is allowed only as listed.

| Field | Type or value | Nullable |
| --- | --- | --- |
| `schema_version` | constant: 1 | no |
| `original_bytes` | wire | yes |
| `original_sha256` | sha256 | yes |
| `observed_at` | instant | no |
| `current_principal_authorization_revision` | revision | yes |
| `principal_access_state` | enum: active, awaiting_assignment, suspended | yes |
| `provider_state` | enum: draft, tested, active, disabled, retired | yes |
| `current_provider_revision` | revision | yes |
| `current_recovery_generation` | text | yes |
| `minimum_authorization_revision` | revision | yes |
| `revocation_event_id` | text | yes |
| `sql_status` | enum: current, expired, revoked, unavailable | no |
| `reason_code` | enum: missing_original, invalid_original, missing_current, expired, provider_changed, identity_suspended, recovery_required, explicit_revocation, revision_regression, inconsistent_denial | yes |
| `runtime_qualified` | constant property: false | no |

All six records are closed. Optional means exactly the null cases listed, not
omitted fields. Row records returned to Python are detached frozen slot records
with immutable scalar/bytes values and a private owned-row construction path.
No public constructor accepts a supplied authority object or qualification flag.
SQL snapshots expose runtime_qualified as a constant-false read-only property;
it is not a constructor field or replaceable dataclass field. Repr, errors and
logs omit source selectors, original bytes and identity claims. These defenses
do not turn a record into an authenticated grant.

HumanIdentityLease is the exact original canonical byte string, not a mutable
dictionary shared with request code. Publication events are closed database
JSONB objects derived from that row; they are not new public schema records.
The budget is logical payload accounting, not a physical storage or RAM quota.

## Pure record module

The final `src/ai_support/human_lease_records.py` module is the sole owner of
the six selected record formats, their pure codecs and `HumanLeaseError`.
HumanIdentityLease remains exact public canonical bytes; the other five formats
remain the detached immutable native records above. The later
`human_leases.py` SQL owner imports this module directly. Do not duplicate the
codecs, add compatibility aliases or create placeholder SQL owners.

The module and `tests/unit/test_human_identity_lease_records.py` are implemented
before numbered migration allocation on frozen source/schema inputs with admitted
pure tests. This is one production record boundary with six private factories,
five immutable native record classes and unchanged public canonical lease bytes.
It grants no migration, current identity, original OIDC publication, SQL
observation or work authority. Source acceptance and later integration retain
their own review and publication gates.

### Selected pure interfaces

All six interfaces are private. A row or field tuple uses exactly the order of
its corresponding record table above; fields cannot be omitted. The snapshot
tuple excludes `runtime_qualified`, which remains a read-only constant-false
property and is not a constructor or replacement argument.

| Interface | Result and intrinsic check |
| --- | --- |
| `_validate_original(raw: bytes, *, registry: ContractRegistry) -> bytes` | Validate the exact selected original format and return its unchanged canonical bytes. |
| `_custody_from_row(row: tuple, *, registry: ContractRegistry) -> LeaseCustody` | Copy exact fields; compare the original wire/digest with its supplied custody columns and finite original time bounds. |
| `_floor_from_row(row: tuple) -> LeaseRevocationFloor` | Copy exact fields and check the zero triple or positive-revision/non-null-event form. |
| `_budget_from_row(row: tuple) -> LeaseBudget` | Copy exact bounded fields and require both counters zero or both positive. |
| `_publication_event_from_record(raw: bytes) -> LeasePublicationEvent` | Validate the closed canonical event, fixed operation/version and event/lease identity. |
| `_snapshot_from_fields(values: tuple, *, registry: ContractRegistry) -> HumanLeaseSqlSnapshot` | Copy exact fields and validate original bytes/hash, status/reason/nullability shape and immutable false qualification. |

Use the existing `ContractRegistry`, `strict_json` and `canonical_json`.
The registry is the exact actual `ContractRegistry`, not a duck-typed validator,
subclass or authority object. Invoke its class-owned `validate` method. Integrity
of that existing owner's internal schema and validator cache remains its caller's
prerequisite; the codec adds no alternate loader or generalized defense against
monkeypatching trusted dependencies. Preserve all existing private scalar
refinements and public schema fields. Validate exact built-in carriers before
invoking their length, hash, equality or iteration; reject subclasses and arbitrary
Mapping/Sequence
or callback-bearing objects without coercion. No float epoch conversion,
unbounded source hashing, new timestamp alias or public schema narrowing is
introduced.

Every supplied carrier, registry, tuple arity, canonical/schema/digest or
intrinsic record failure in these new pure factories raises only
`HumanLeaseError("invalid_argument")`, without source values. These helpers
have not observed retained SQL, so they do not emit `unavailable`, `expired`,
`capacity_exhausted` or `source_conflict`. The shared error class retains
that existing fixed SQL vocabulary for its later real owner. After an actual
row read, that owner maps an invalid retained original to its existing
`unavailable`/`invalid_original` semantics. Driver/cancellation failures keep
their existing transaction behavior; they are not converted into pure facts.

### Intrinsic validation boundary

Factories validate only the supplied record's intrinsic consistency. Custody
requires unchanged canonical original bytes, matching fields/hash,
`validated_at < expires_at`, expiry no later than the supplied original
integral-second token expiry and an interval no longer than 3600 seconds.
Compare differences without endpoint overflow. These checks do not authenticate
a token, source session, principal, provider, denial, recovery generation or
current permission.

The event factory validates supplied event bytes; it neither generates an event
nor recomputes the PostgreSQL JSONB charge or principal-binding preimage in
Python. Floor/budget factories do not check history, move a counter or reserve
storage. The snapshot factory validates the supplied status/reason/nullability
matrix, original bytes/hash and exact scalar shapes, then detaches values. It does not
choose or recompute the ordered SQL diagnosis, sample a clock, query identity
state or decide that an identity is current. Even semantically contradictory
but correctly shaped supplied facts with `sql_status=current` remain data with
false qualification. Actual diagnosis and current authority stay with the later
SQL owner; the pure factory must not infer either.

All five native records use the selected private construction, immutable
scalar/byte fields, safe repr and fixed sanitized errors. No factory opens a
connection, imports Domain/database owners, generates identifiers, reads the
filesystem or clock, performs network I/O, publishes evidence, changes a lease
or returns an authorization capability. Original schema loading remains with the
existing caller-owned registry; the module adds no alternate registry loader.

### Pure verification and later integration

On 2026-12-12 the focused local run passed all 300 tests: 285 new
[record tests](../../tests/unit/test_human_identity_lease_records.py) and 15
unchanged [strict-JSON controls](../../tests/unit/test_strict_json.py), in 0.87
seconds. The run used Python 3.12.16, ordinary package imports and unchanged
native conftest/addopts, with network disabled, no pytest
cache and no bytecode writes. The duration describes that run, not a performance
or latency guarantee. Source and test bytes remained frozen during execution;
all 22 original coding inputs were unchanged and the owned process joined.

The controls cover original/event round trips, required and unknown fields,
exact types and Unicode, canonicality and digest/custody mismatches, safe integer
and timestamp endpoints, zero/positive floor and budget forms, every selected
snapshot status/reason shape, immutable construction and false-property
replacement refusal. Hostile carriers, metaclasses, scalar subclasses and
timezone hooks are rejected without their callbacks executing. The tests use
the unchanged public schema and existing canonical helpers; no fixture replaces
missing producer or current authority with success.

The 32768-byte and 64-node equality/one-over controls are explicitly internal
JSON-helper evidence. A valid nine-scalar HumanIdentityLease has ten JSON nodes;
its smaller field caps prevent a maximum-sized valid original at those ceilings.
The closed public shape remains enforced, and the tests do not manufacture a
schema-valid original at an unreachable maximum. Both defensive limits remain.

Ruff, format checks, AST, exact factory signatures/record field orders, whitespace
and scoped Align/code/security review passed. A separate complete static review
of the module and new tests found no material issue and retained its 28 input
pins unchanged. That reviewer did not rerun tests; static review is distinct
from the author's executed 300-test evidence. Initial lint findings and their
preimages remain retained; there were no pytest failures or owned validation
residue. These checks qualify only the selected pure source behavior.

Later SQL/auth/revoke-all integration consumes this exact module and retains all
selected original joins, locks, quotas, database-derived evidence and ordered
diagnostics below. The numbered migration, registry/catalog/installation closure
and real database/OIDC trials remain serial owner work. Canonical-source
acceptance, installed-package checks and full original/runtime qualification are
separate gates; no installed, SQL, OIDC, current-identity or runtime execution
is credited to these pure tests.

## Private APIs and diagnostics

Each API uses an existing checked application runtime connection and an existing
tenant transaction. Validate INTRANS, exact current tenant/principal scope and
the existing application runtime binding before work. Use
`check_identity(db, domain.pool.binding, "runtime")` where Domain is available;
the floor's fixed SQL function validates its configured runtime role and scope.
No helper opens a connection, switches roles, starts/commits a transaction,
performs network I/O, accepts a caller's current time or fabricates recovery.

Private HumanLeaseError codes are fixed: invalid_argument, unavailable, expired,
capacity_exhausted and source_conflict. Do not include source values in messages.
The actual callback preserves existing invalid/expired-token HTTP400 behavior;
new owner unavailability/capacity/conflict maps to generic HTTP503 and no cookie.
No public problem schema is added. Driver/cancellation failures abort the caller's
transaction; do not swallow a failed SQL transaction or manufacture a snapshot.
Browser authority rejection retains the existing Domain error/status behavior.

### Publish created OIDC session

Return: bytes: exact retained public canonical original.

| Argument | Type | Original source |
| --- | --- | --- |
| `db` | psycopg.Connection | existing API runtime connection; INTRANS |
| `domain` | Domain | existing API Domain; same connection scope/recovery registry |
| `session_hash` (keyword only) | sha256 | digest(newly created bearer); never bearer itself |
| `source_transaction_hash` (keyword only) | sha256 | digest(consumed original state) |
| `source_purpose` (keyword only) | Literal['login','sensitive_reauthentication'] | verified sealed original transaction |
| `original_id_token_expires_at` (keyword only) | instant with integral second | verified integer exp via exact epoch arithmetic |

All arguments are non-null. Fixed private errors: `invalid_argument`, `unavailable`, `expired`, `capacity_exhausted`, `source_conflict`.

1. Validate exact argument types, source purpose and explicit current tenant scope before SQL side effects.
2. Read/lock actual new session, active provider and principal under existing guard; validate source metadata and original expiry, current recovery and exact person tuple.
3. Resolve source-session/source-transaction uniqueness before allocating a fresh domain.identifier(). An exact same-call replay validates all custody joins and original bytes and returns its retained bytes without charges/evidence; conflicting selectors or content raise source_conflict.
4. Compute public canonical bytes using existing ContractRegistry and canonical_json; reparse strict_json at32768 bytes and max64 nodes, exact nine keys, no alternate producer.
5. Insert one original; fixed DB triggers derive event, floor and charges; require final DB time strictly before original expiry.
6. Return retained bytes after the final post-write clock check; session and activity were already inserted by the existing callback and commit with this original. Only after commit does the callback issue its cookie. Consumed login transaction is not recreated on failure.

### Read browser original

Return: bytes: canonical original for this exact session.

| Argument | Type | Original source |
| --- | --- | --- |
| `db` | psycopg.Connection | existing current browser transaction; INTRANS |
| `domain` | Domain | existing API owner |
| `original_session_hash` (keyword only) | sha256 | actual verified browser cookie session, not body-selected user/lease |
| `application_project_id` (keyword only) | text | actual operation/path project |

All arguments are non-null. Fixed private errors: `invalid_argument`, `unavailable`, `expired`.

1. Use unchanged domain.current_project_authority(db, tenant, original_session_hash, application_project_id, content=True). Caller still performs current operation/Origin/CSRF/contract admission; this helper is not an authorizer.
2. Require principal active; load exact session original, validate custody and snapshot time; no latest-user lookup and no old-session fallback.
3. After original lookup repeat unchanged current_project_authority and fresh DB expiry to catch wait-induced expiry and current denial; preserve native CurrentAuthorityError/HTTP rejection behavior.
4. Return bytes only. No domain.py change, session activity update, Case/Run wiring or endpoint is added.

### Read identity snapshot

Return: HumanLeaseSqlSnapshot; data-only immutable native record with property runtime_qualified=False.

| Argument | Type | Original source |
| --- | --- | --- |
| `db` | psycopg.Connection | already scoped trusted API identity transaction; INTRANS |
| `domain` | Domain | existing API owner/recovery pin |
| `lease_id` (keyword only) | hex32 | private original selector in this tenant; selector is not authority |

All arguments are non-null. Fixed private errors: `invalid_argument`, `unavailable`.

1. Validate arguments and nonempty current tenant/principal GUC; acquire tenant FOR SHARE, sample clock_timestamp after the wait.
2. Read original for discovery, strictly validate full custody/wire; missing/cross-tenant gives missing_original; malformed gives invalid_original.
3. Lock referenced provider FOR SHARE then principal FOR SHARE. Read the floor with ordinary SELECT under the already-held tenant shared guard; re-read the same immutable original, sample DB clock after waits, validate all rows.
4. Apply fixed complete diagnostic order defined below; no session/idle lock, expiry refresh, latest-login substitution, grants query or task mutation.
5. Return only fresh stored facts. SQL driver/cancellation errors propagate as fixed unavailable and the caller must roll back; never catch a failed SQL transaction and manufacture a sampled result.

### Advance user lease floor

Return: None.

| Argument | Type | Original source |
| --- | --- | --- |
| `db` | psycopg.Connection | real existing revoke_sessions transaction after tenant_session_change |
| `tenant_id` (keyword only) | text | current authorized route session |
| `user_id` (keyword only) | text | same tenant target already locked and CAS-checked by revoke_sessions |

All arguments are non-null. Fixed private errors: `invalid_argument`, `unavailable`, `source_conflict`.

1. No caller revision/event argument. Under existing exclusive tenant guard and locked target principal, read their current revisions.
2. Require exactly one matching current revoke_access_user_sessions denial with this user, principal revision and tenant revision, joined to exact audit/outbox parent bytes and metadata. Read at most two to detect ambiguity.
3. If no floor/original exists, no floor row is created; retained denial remains the original for later first-issuance initialization. Missing floor while originals exist is unavailable.
4. For existing floor, advance to exact event revision monotonically, or accept exact same-event duplicate; reject regression/equal-revision different event.
5. Do not consume issuance quota, issue a session/lease, modify any old original or create another journal event. Existing receipt/replay owner remains unchanged.

### Snapshot diagnostic ordering

Validate every loaded record before semantic classification. Return the first
matching row below. Constant runtime_qualified=false applies to every result.
observed_at is the real post-lock DB sample; SQL failure raises unavailable and
requires caller rollback, so it does not return a result with an invented time.

| Order | SQL status | Reason | Condition and retained facts |
| --- | --- | --- | --- |
| 0 | exception | `invalid_argument` | Wrong native types/shape, missing transaction/scope or non-runtime bound connection; no record returned.  |
| 1 | unavailable | `missing_original` | No original in current tenant; cross-tenant selector behaves identically. observed_at from post-guard DB sample; all original/current optional fields null |
| 2 | unavailable | `invalid_original` | Any original/custody wire, digest, exact key, type, bound, canonicality or temporal/source invariant is invalid. observed_at present; all original/current optional fields null; no invalid bytes returned |
| 3 | unavailable | `missing_current` | Any provider/principal/floor/current recovery input missing or malformed, including unknown provider/principal state. valid original bytes/hash retained; all current optional fields null |
| 4 | unavailable | `inconsistent_denial` | Floor zero tuple/event source/parent/bounds/current revision relation inconsistent or ambiguous. valid original retained; all current optional fields null |
| 5 | unavailable | `revision_regression` | Current principal authorization revision < original issuance revision. valid original and complete validated current facts retained |
| 6 | expired | `expired` | original.expires_at <= observed_at (the post-lock DB sample). valid original and complete validated current facts retained |
| 7 | revoked | `provider_changed` | Provider inactive, revision differs, principal provider differs or exact SQL principal-binding digest differs. complete validated facts |
| 8 | revoked | `identity_suspended` | Principal access_state='suspended'. complete validated facts |
| 9 | revoked | `recovery_required` | Current protected recovery generation differs from original. complete validated facts |
| 10 | revoked | `explicit_revocation` | Original authorization revision < minimum_authorization_revision. complete validated facts |
| 11 | current | null | All SQL checks passed, including awaiting_assignment identities; this is not business/work authorization. complete validated facts |

## Storage and SQL constraints

Five application_db tables implement the six records. The migration is
forward-only and starts them empty. No pre-existing session receives a lease.
A fresh verified code round trip is the only way to populate the new original
path. Existing portal/Case semantics are preserved; absence of a new lease cannot
fall back to a historical session in the new reader.

For every table, enable and force RLS with identical USING and WITH CHECK:

```sql
tenant_id = nullif(current_setting('aep.tenant_id', true), '')
```

Revoke all PUBLIC privileges. Use exact tenant-qualified primary/foreign keys;
no cascade deletion. Runtime can SELECT the five tables and INSERT originals
only. Fixed triggers create audit/outbox and mutate budgets/floors; runtime has
no direct UPDATE, DELETE, TRUNCATE or audit/outbox/budget/floor INSERT grant.
No service/controller/worker role receives access. Existing source-table
privileges are unchanged.

Each field uses the scalar constraint above, instantiated with its exact column
name; all are NOT NULL except floor.source_event_id. Publication table row columns
are exactly tenant_id, lease_id and record. Their primary key is the tenant/lease
pair. Each record must equal the complete derived event, without extra/missing
keys; the immutable rows cannot be edited by runtime. Null-sensitive cross-row
checks use IS DISTINCT FROM, and boolean CHECK expressions below use IS TRUE.

The SQL representation enforces digest and exact JSON semantic correspondence.
Only the Python owner/reader claims RFC8785 and duplicate-key validation. PostgreSQL
JSONB parsing alone does not establish canonical original bytes or a signed login.
A valid-looking session planted by fixture SQL never counts as original OIDC proof.

### Human identity leases table

Primary key: (tenant_id, lease_id).
Unique keys: (tenant_id, source_session_hash); (tenant_id, source_transaction_hash).

Foreign keys:

- (tenant_id) → aep.tenants (tenant_id).
- (tenant_id, user_id) → aep.principals (tenant_id, principal_id).
- (tenant_id, identity_provider_id) → aep.identity_providers (tenant_id, identity_provider_id).
- (tenant_id, source_session_hash) → aep.sessions (tenant_id, session_hash).
- (tenant_id, user_id) → aep.human_lease_revocation_floors (tenant_id, user_id).
- (tenant_id) → aep.human_lease_budgets (tenant_id).

Additional exact predicates or cross-row guards:

```sql
validated_at < expires_at
```

```sql
expires_at <= original_id_token_expires_at
```

```sql
expires_at - validated_at <= interval '3600 seconds'
```

```sql
date_trunc('second', original_id_token_expires_at) = original_id_token_expires_at
```

```sql
wire_sha256 = encode(sha256(wire_bytes), 'hex')
```

```sql
(convert_from(wire_bytes,'UTF8')::jsonb = jsonb_build_object('tenant_id',tenant_id,'user_id',user_id,'lease_id',lease_id,'identity_provider_id',identity_provider_id,'provider_revision',provider_revision,'authorization_revision',authorization_revision,'recovery_generation',recovery_generation,'validated_at',to_char(validated_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'expires_at',to_char(expires_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))) IS TRUE
```

Runtime grants: SELECT, INSERT.

Index (tenant_id, user_id, lease_id) supports bounded principal count and exact user originals.

### Human lease revocation floors table

Primary key: (tenant_id, user_id).

Foreign keys:

- (tenant_id, user_id) → aep.principals (tenant_id, principal_id).
- (tenant_id, source_event_id) → aep.tenant_access_denials (tenant_id, event_id).

Additional exact predicates or cross-row guards:

```sql
((minimum_authorization_revision=0 AND source_event_id IS NULL AND tenant_authorization_revision=0) OR (minimum_authorization_revision>0 AND source_event_id IS NOT NULL AND tenant_authorization_revision>0)) IS TRUE
```

Runtime grants: SELECT.

Fixed definer issuance/floor functions only; INSERT starts from validated latest denial or exact zero triple; UPDATE only monotonic matching original event; no DELETE.

### Human lease budgets table

Primary key: (tenant_id).

Foreign keys:

- (tenant_id) → aep.tenants (tenant_id).

Additional exact predicates or cross-row guards:

```sql
(original_count=0 AND charged_bytes=0) OR (original_count>0 AND charged_bytes>0)
```

Runtime grants: SELECT.

Fixed definer original-insert trigger only: initialize0/0 then original_count+1 and charged_bytes+exact derived charge; no reduction/deletion.

### Human lease audit table

Primary key: (tenant_id, lease_id).

Foreign keys:

- (tenant_id, lease_id) → aep.human_identity_leases (tenant_id, lease_id).

Additional exact predicates or cross-row guards:

```sql
(jsonb_typeof(record)='object') IS TRUE
```

Runtime grants: SELECT.

Fixed original AFTER INSERT trigger; no direct runtime INSERT/UPDATE/DELETE.

### Human lease outbox table

Primary key: (tenant_id, lease_id).

Foreign keys:

- (tenant_id, lease_id) → aep.human_lease_audit (tenant_id, lease_id).

Additional exact predicates or cross-row guards:

```sql
(jsonb_typeof(record)='object') IS TRUE
```

Runtime grants: SELECT.

Fixed original AFTER INSERT trigger; no direct runtime INSERT/UPDATE/DELETE.

### Derived values and original denial joins

Event(L), computed from the new original only:

```sql
jsonb_build_object('schema_version',1,'tenant_id',L.tenant_id,'event_id',L.lease_id,'operation','human_identity_lease_issued','lease_id',L.lease_id,'user_id',L.user_id,'lease_sha256',L.wire_sha256,'occurred_at',to_char(L.validated_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),'source_transaction_hash',L.source_transaction_hash,'recovery_generation',L.recovery_generation)
```

Exact issuance charge:

```sql
octet_length(L.wire_bytes) + 2 * octet_length(convert_to(Event(L)::text,'UTF8'))
```

This is the exact logical payload charge on stored wire bytes and database JSONB text, not physical heap/index/WAL/disk accounting. Event is fully derived and <=32768 UTF-8 bytes. Denials/floors do not consume issuance quota.

Principal binding digest:

```sql
encode(sha256(convert_to(jsonb_build_array(P.tenant_id,P.identity_provider_id,P.issuer,P.subject)::text,'UTF8')),'hex')
```

P.issuer and P.subject each nonempty, strict UTF-8/no NUL, <=32768 bytes (source verified ID-token limit); derived database JSONB array text <=262144 bytes before hashing. Read stored source values only; do not reimplement this preimage with Python JCS.

Partial denial-source index:

```sql
CREATE INDEX human_lease_revoke_source ON aep.tenant_access_denials (tenant_id,user_id,((record->>'principal_authorization_revision')::bigint) DESC,event_id) WHERE group_id IS NULL AND user_id IS NOT NULL AND record->>'operation'='revoke_access_user_sessions'
```

Required original denial join:

D.tenant_id=T.tenant_id AND D.user_id=P.principal_id AND D.group_id IS NULL; D.record.operation='revoke_access_user_sessions'; authority_scope='tenant_user_sessions'; resource_id=affected_user_id=P.principal_id; outcome='succeeded'; changed_permissions=[]; scope={'kind':'tenant'}; D.record exactly equals same-event outbox.record and audit.record||audit.metadata; principal/tenant before+1=after and event.revision=principal after; exact existing closed key sets from M37 and existing parent constraints.

First-floor initialization:

SELECT at most 2 rows in index order for exact tenant/user; validate complete closed parent joins and bounds. First row is maximum principal revision; if second row has that revision, reject ambiguity. No row -> floor0/eventNULL/tenantrev0. Require max revision <= current principal revision.

Current revoke-all advance:

For advance use current locked tenant.authorization_revision and principal.authorization_revision, and exactly one source denial at that pair; LIMIT2. No event/revision input. Exact same floor/event repeat is inert; lower or equal revision/different event rejects.

### Fixed database function and trigger closure

All functions use fixed schema-qualified tables and SET search_path=pg_catalog. Revoke PUBLIC EXECUTE. Definer functions are owned by the exact application table owner and compare session_user with the configured application runtime-role literal frozen by migration. Python APIs also retain existing check_identity(current_user/database/role flags). Grant EXECUTE only on the fixed advance function to that runtime; trigger functions have no direct runtime EXECUTE grant. Tenant GUC narrows rows but never authenticates a caller. No role switching or BYPASSRLS.

| Function | Execution boundary | Required behavior |
| --- | --- | --- |
| `aep.human_lease_insert_guard()` | BEFORE INSERT trigger; SECURITY DEFINER | Same-tenant runtime and source session/provider/principal joins; expired refusal; original shape correspondence; budget/floor initialization and monotonic charge; selected caps. |
| `aep.human_lease_publish_event()` | AFTER INSERT trigger; SECURITY DEFINER | Derive Event(NEW) from exact original; insert one audit then one outbox; any failure rolls back original/accounting/session establishment. |
| `aep.human_lease_event_guard()` | BEFORE INSERT trigger; security invoker | For audit, require exact original-derived event; for outbox, exact audit parent. Reject null comparisons/missing parent via IS DISTINCT FROM. |
| `aep.human_lease_immutable()` | BEFORE UPDATE OR DELETE trigger; security invoker | Unconditionally reject changes to original/audit/outbox with static 23514. |
| `aep.advance_human_lease_floor(text,text)` | fixed SECURITY DEFINER function callable only by existing API runtime | Exact current tenant/principal/event join; no quota use; monotonic floor or exact same-event repeat; no floor creation for no-original user. |
| `aep.human_lease_floor_guard()` | BEFORE INSERT OR UPDATE OR DELETE trigger; security invoker | DELETE forbidden; zero triple only on first insert with no qualifying denial; otherwise source event exact parent/user/scope/revision; update cannot decrease or swap same-revision origin. |
| `aep.human_lease_budget_guard()` | BEFORE INSERT OR UPDATE OR DELETE trigger; security invoker | DELETE forbidden; insert0/0 only; UPDATE increments original_count exactly1 and charged_bytes strictly positive, within caps. Only fixed definer trigger has table privilege. |

Exact trigger attachment:

| Trigger | Table | Event | Function |
| --- | --- | --- | --- |
| `human_lease_original_insert_guard` | `aep.human_identity_leases` | BEFORE INSERT | `aep.human_lease_insert_guard()` |
| `human_lease_original_publish_event` | `aep.human_identity_leases` | AFTER INSERT | `aep.human_lease_publish_event()` |
| `human_lease_original_immutable` | `aep.human_identity_leases` | BEFORE UPDATE OR DELETE | `aep.human_lease_immutable()` |
| `human_lease_audit_insert_guard` | `aep.human_lease_audit` | BEFORE INSERT | `aep.human_lease_event_guard()` |
| `human_lease_outbox_insert_guard` | `aep.human_lease_outbox` | BEFORE INSERT | `aep.human_lease_event_guard()` |
| `human_lease_audit_immutable` | `aep.human_lease_audit` | BEFORE UPDATE OR DELETE | `aep.human_lease_immutable()` |
| `human_lease_outbox_immutable` | `aep.human_lease_outbox` | BEFORE UPDATE OR DELETE | `aep.human_lease_immutable()` |
| `human_lease_floor_guard` | `aep.human_lease_revocation_floors` | BEFORE INSERT OR UPDATE OR DELETE | `aep.human_lease_floor_guard()` |
| `human_lease_budget_guard` | `aep.human_lease_budgets` | BEFORE INSERT OR UPDATE OR DELETE | `aep.human_lease_budget_guard()` |

For the audit insert guard, select Event(L) for exactly NEW.tenant_id and
NEW.lease_id. For the outbox insert guard, select that exact audit.record.
In either case, IF NOT FOUND OR NEW.record IS DISTINCT FROM expected rejects
with SQLSTATE23514 and constraint human_lease_event_consistency. Original and
event UPDATE/DELETE always reject with human_lease_immutable_guard.

Unique source constraints are human_lease_source_session_key and
human_lease_source_transaction_key. Guard constraint diagnostics are
human_lease_original_fresh, human_lease_capacity, human_lease_source_guard,
human_lease_floor_consistency and human_lease_budget_consistency. Fixed23514
freshness maps to expired; capacity maps to capacity_exhausted. The two23505
source-selector conflicts map to source_conflict. Other relational/cancellation/
database failures map to unavailable with caller rollback. Never parse dynamic
SQL message text or include a row in the public response.

A missing budget with prior tenant originals/events, or a missing floor with
prior principal originals, is inconsistent and never recreated. Initial zero
rows are allowed only before the first original. Installation relational checks
must verify counts, exact derived charges, and one-to-one original/audit/outbox
correspondence; runtime cannot directly edit any counter.

## Transactions, locks and limits

Keep the existing tenant guard and session/provider/principal order. Authentication
has completed network/code verification before establishment. It retains the
tenant shared guard and existing sensitive predecessor lock when applicable, then
provider and principal guards; its newly inserted successor session is already
owned. The original-insert guard checks that same session/provider/principal,
then takes budget and floor locks. It reuses already-held locks rather than
taking a new earlier external lock after budget/floor acquisition. No external
work occurs under these locks.

For a snapshot, acquire tenant FOR SHARE, pre-read the immutable original only
to discover identity, lock provider FOR SHARE then principal FOR SHARE, and read
the floor with ordinary SELECT. Re-read the same original and sample
clock_timestamp() after all waits. The tenant shared guard excludes the sole
runtime floor-advancement function, which obtains that tenant FOR UPDATE before
changing the floor. First issuance creates its floor and original atomically;
later issuance does not alter an existing floor. Runtime keeps SELECT-only floor
privileges, and no new definer function or grant is added. PostgreSQL requires
UPDATE privilege for a row-locking SELECT, so the snapshot must not take a direct
floor row lock. See the [PostgreSQL SELECT contract](https://www.postgresql.org/docs/18/sql-select.html).
Native acceptance must prove snapshots with the genuine narrow runtime role,
unchanged floor ACLs, and both snapshot-versus-revoke lock-winner orders.
The reader does not lock or inspect the browser's idle/activity state or use
source_session.revoked as a work-lease revocation. Browser capture separately
uses unchanged current_project_authority both before and after its original read.
All new current predicates are rechecked after waits. No lookup chooses the most
recent login for a user.

Revoke-all retains its existing exclusive tenant guard, ordered session locks and
principal lock. After the real journal append, the fixed floor function reuses
those guards, validates the current event and advances the floor. It never takes
the issuance budget lock. Shared tenant guards exclude this change while a new
original is being established; both lock-winner orders must be tested. Membership
or role changes retain their own owner and do not advance this floor.

For issuance, DB guards require exact source session tenant/user/provider/revision,
validated_at and absolute expiry, revoked=false, principal active or awaiting
assignment, active current provider/revision, principal's matching provider/issuer,
and exact creation authorization/recovery metadata. The metadata's exact existing
three keys remain authorization_revision, recovery_generation and
sensitive_authentication_proof. The last field stays the existing owner's null or
proof object; it supplies no new lease/grant authority. The new lease's revision
equals that locked principal and creation metadata at issuance. Later snapshots
permit a newer principal revision and separately expose current state.

The principal binding digest uses the exact database encoding specified above.
Bound each nonempty stored issuer/subject to 32768 UTF-8 bytes and its constructed
preimage to 262144 bytes before hashing; these are bounded read refinements of the
existing32768-byte verified ID-token owner. Never hash an unbounded source value
or use display/email as an identity join. Missing/bound-violating sources fail.

Original expiry is the existing new session's exact value and remains no later
than signed token expiry or original validation plus 3600 seconds. Compare
differences to avoid addition overflow at the datetime upper boundary. Sample
the database clock after final locking and reject expiry at equality. A sensitive
code round trip may create another original but cannot rewrite the older one.
There is no tenant TTL request parameter; an authenticated shorter-tenant-policy
owner remains outside this contribution.

Limits are 4096 retained originals per tenant, 512 per principal, 64 MiB charged
original+audit+outbox payload bytes, and 32768 bytes per original. Each original
has exactly one audit and one outbox; floor rows exist only for principals with
an original. Expired/revoked rows still count. First issuance initializes the
budget 0/0 and a floor from the validated latest revoke-all denial (or exact
zero/null/zero when absent). The guard increments count and exact charge once,
checking both tenant and principal limits under the budget lock. A failed
after-trigger rolls back the original, both events, accounting and session
establishment. An exact private duplicate returns the previous original without
another charge; callback replay is still rejected by its consumed transaction.

There is no deletion, eviction, quota reset or automatic increase. Reaching any
limit blocks new ordinary/sensitive establishment before commit/cookie issuance;
existing browser sessions keep their current finite behavior. This is an explicit
login-availability limit of the selected source-preparation profile, not qualified
production sizing. Revocation can still update existing floor rows without
issuance capacity; revoking a user with no original retains the existing denial
and creates no quota row.

New row reads are exact keys, bounded LIMIT2 original/denial uniqueness checks,
or indexed counts over at most 4096 retained tenant originals. They never load a
tenant directory or denial tail into Python. SQL row/input work is bounded;
this contract introduces no new global timeout policy and does not claim
wall-clock completion while waiting for an existing owner's locks. Existing
transaction cancellation remains the owner. A later Run/Case consumer needs a
separate selected joint lock order; none is installed here.

## Migration, verification and remaining gates

The integrated current application target is **62**, entrypoint
`ai_support.db.human_leases_migration:migrate_human_leases`, with the sole migration
source `ai_support/db/human_leases_migration.py` and installation postconditions
**12**. The ordinary registry, source inventory, complete catalog verifier and
fixtures advance together from the accepted 61/11 predecessor. No other
contribution may consume 62. All earlier migration sources and M61's exact policy
checks remain preserved.

One isolated implementation lane owns the four private SQL operations, the
numbered migration module, narrow actual callback/revocation wiring and their
tests. Root owns the shared inventory, installation-schema verifier, migration
artifact/source closure, origin validation and affected shared fixtures. Source
preparation can proceed against this exact accepted predecessor and published
contract while that shared integration is prepared. Native acceptance uses the
complete combined ordinary migration path after serial integration; direct
invocation of an unregistered migration is not evidence for that path. No
sentinel, alternate dispatcher, permissive stub or readiness flag is introduced.

The private Python operation names are `publish_created_oidc_session`,
`read_browser_original`, `read_identity_snapshot` and `advance_user_lease_floor`,
with the exact argument and result contracts above. The migration has signature
`migrate_human_leases(connection, ledger: str, runtime: str) -> None` and uses the
existing checked migration transaction without opening or committing one.

Preserve the current dispatcher/inventory and installation provenance path;
register the exact new table/function/trigger/index/ACL closure together. Expected predicates come
from source, never a live database query. Verify predecessor tables/owners/forced
RLS, closed M37 denial/audit/outbox history and event uniqueness before adding the
partial index or installing new writes. Ambiguous/malformed history fails upgrade;
do not rewrite it. No public schema, protocol evidence, data-model ownership or
generated delivery map is changed by this selected preparation document.

For complete M37 history preflight, reuse its existing checked migration-only
pattern: take ACCESS EXCLUSIVE locks on tenant_access_audit,
tenant_access_outbox and tenant_access_denials in the existing fixed order;
verify exact owner, ENABLE RLS and FORCE RLS before temporarily applying NO FORCE
inside this same transaction. Read the complete history, without modifying any
historical row, policy or ACL. Restore FORCE on all three tables and reverify it
before returning or publishing M62. Propagate failure for caller rollback;
never catch an error and commit a partially relaxed state. Test malformed hidden
tenant history and rollback after the temporary transition, including unchanged
final FORCE/ACL and original bytes. This grants no runtime bypass or new role.
PostgreSQL's [owner RLS rules](https://www.postgresql.org/docs/18/ddl-rowsecurity.html)
and [exclusive lock rules](https://www.postgresql.org/docs/18/explicit-locking.html)
explain this transactional observation boundary; native rollback/isolation proof
remains required.

The selected pure record unit owns human_lease_records.py and
tests/unit/test_human_identity_lease_records.py under the boundary above.
Canonical publication, exact original source/schema freeze and normal
resource/test admission precede that unit; migration numbering does not.

The later coherent SQL/auth unit owns human_leases.py,
db/human_leases_migration.py, the narrow callback and revoke_sessions calls,
and original database/OIDC tests. It imports the canonical record module rather
than copying it. The journal API and domain.py are unchanged. Root retains exact
current source and the numbered registry/catalog/installation closure. Root
publishes the contract before source preparation and completes serial integration
before original-path acceptance. This amendment creates no
alternate registry, sentinel migration or relaxed original-owner prerequisite.

Required verification, when admitted:

1. Exact public schema/bytes, immutable native records, constant-false qualification
   property and failed replacement attempts; strict types/nullability, UTC/overflow,
   maximum sizes and every ordered diagnostic combination.
2. Real PostgreSQL fresh/upgrade/rollback/catalog checks: no old-session lease
   backfill, exact RLS/ACL/functions/source predicates, original/event immutability,
   floor parent matching, derived exact charges, unique source selectors,
   ambiguous denial rejection and quota failure atomicity.
3. Real signed-issuer HTTPS login and sensitive code flow: product-created
   session/activity/original plus exactly one audit/outbox and preserved token/
   validation ceiling. Reject invalid tokens, callback replay, source conflict,
   expiry after real lock waits and concurrent callbacks with independent
   SELECT-only observations.
4. Actual revoke-all HTTP command in both orders against new issuance; current
   revision conflict, receipt replay after a new login, self-revoke, wrong tenant,
   lost response and rollback. Verify exact source event/floor/accounting changes
   and unchanged older original bytes.
5. Actual logout and real idle expiry deny browser capture while a SQL lease
   observation stays subject to its original ceiling and current identity fences.
   Verify no activity renewal by the snapshot and preserve existing Case behavior.
6. Real provider activation/disablement and current access-owner regressions;
   current identity is not a business grant. Fixture changes to suspension or
   recovery rows test predicates only and never count as original lifecycle proof.
7. Quotas hit through declared fixture setup, exact logical payload charges,
   no unintended cookie/new session on exhaustion and revoke-all still admitted
   without issuance quota. Native SQL source fixtures never count as signed login.
8. Freeze separate new source/installed collection inventories, retained inputs,
   expected product transitions, independent observations and exact owned cleanup.
   Preserve the existing 51-case OIDC-01 inventory and its historical evidence;
   no inherited case success is credited to this contribution.

Run `tests/integration/backend/test_human_lease_migration.py` against an
empty database and a declared M61 predecessor. Only setup uses the earlier
registered units. The ordinary migration must leave versions 1 through 71
exactly once, preserve existing timestamps and journal protections, and
reject damaged history without publishing partial state.

`tests/integration/backend/test_revocation_upgrade.py` starts with the
existing disposable administrator fixture at M66. After the real API
acknowledges revocation, verify the user revision and the floor's denial
event and tenant revision. Present the old session cookie to both HTTPS
processes before and after upgrade. Both must return 401. Retrying the
original command returns the original receipt without another change.
In a separate upgraded database, a new command refused at the receipt
insert returns 503. Verify unchanged sessions, grants, floors, journals
and receipts. Both processes must still accept that user's session.
This fixture does not establish positive M71 enrollment, external identity
propagation, queued work denial or Slack linking.

The earlier human identity lease SQL/auth and revoke-all trial used ordinary
application migration 62 and installation postconditions 12. Local ordinary-wheel
qualification passed 153 distinct cases across 154 executions: pristine/catalog
checks, combined migrations, signed-fixture HTTPS identity flows and retained
capacity enforcement. Independent cleanup verified all 136 fixture owners absent.
Snapshot floor reads preserve SELECT-only runtime privileges under the existing
tenant guard. This evidence qualifies the frozen local implementation and catalog
path; it does not establish production/cloud readiness, external issuer authority,
complete denial/recovery custody, Run resume, Resource C5 or allocation authority.
Existing false qualification properties and earlier evidence remain unchanged.
Existing FEAT-014 local session/revocation/idle evidence remains unchanged.
Independent tenant denial sequencing/custody and complete-tail recovery quarantine,
tenant/user suspension lifecycle and actual authenticated work consumer/explicit
resume remain unimplemented prerequisites. Existing platform-local journals stay
with their owner. SQL facts cannot certify restored authority, complete denial
history, external-provider propagation, dispatch, resume or production readiness.

A future work consumer must load its own protected initiating original, authenticate
its service/command context, obtain qualified denial/recovery evidence and
intersect current grants with the immutable admitted operation/scope ceiling.
Grant additions cannot broaden old work. New login never clears a work block.
The accepted explicit Run/Case reauthorization protocol remains the sole route
to a successor after all current fences, old-writer quiescence and existing
budget/deadline obligations are satisfied.
