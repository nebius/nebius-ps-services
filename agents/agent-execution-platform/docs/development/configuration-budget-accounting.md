# Retained configuration budget accounting

The private original database owner exposes `observe_budget_accounting()` to
inspect retained C10 verification charges across every environment of its
authenticated deployment. It accepts no connection, SQL or deployment selector.
It returns a detached private observation; `qualified_for_runtime` and
`complete_allocation_accounting` are always false.

## Historical consistency

The provenance reader uses a fixed schema-v1 template and plan interpretation.
Current admission parser changes cannot reinterpret retained accounting input.
Closed fields, canonical bytes, original hashes, bounds and reconstruction remain
exact; the original owner still checks every retained provenance relationship.
Missing historical model-call evidence is unavailable, never a default balance.
This historical decoder is not an admission path for current requests.

One statement joins protected budget ledgers to grants, their retained original
configuration imports and completion records. The verified schema's foreign keys
and uniqueness constraints make these joins cover all represented grants and
completions. Missing grant-derived policy provenance refuses even a zero ledger;
no ledgers produce an explicitly incomplete empty observation.

The reader validates canonical bytes and hashes, the retained tenant policy's
schema and allocation rules, and deployment, environment, generation, policy,
window, root, grant, claim and completion relationships. Stored token, call and
cost ceilings must match the application allocations. Each grant contributes its
original token and cost maxima and one call; their sums must equal the durable
counters exactly. Completed, revoked, expired and unknown grants keep their full
charges. Reported measured usage is separate and never refunds or adds a second
charge.

This is consistency of protected historical records. The reader does not repeat
original signature verification, observe provider billing, establish a current
policy, or prove complete application, knowledge, memory or physical occupancy
accounting. It cannot supply the complete snapshot required by the
[allocation projection](budget-conservation.md). Current allocation publication,
configuration issuance, dispatch and activation remain unavailable.

## Bounded database access

The existing original owner serializes access, refreshes external custody before
SQL, and checks actual connection identity, schema, original platform/pin and an
unset seal in the transaction. It preserves the existing two-second lock,
five-second statement, ten-second transaction and sixty-second owner limits.
Cancellation joins the worker; final checks and transaction exit finish before
the observation is returned. The operation changes no persistent rows, but its
locks can affect contention and timing.

A named non-holding server cursor fetches one row at a time from one SELECT.
PostgreSQL's [statement snapshot](https://www.postgresql.org/docs/18/transaction-iso.html)
and [insensitive cursor](https://www.postgresql.org/docs/18/sql-declare.html)
semantics prevent later fetches from mixing in a concurrent committed change.
The implementation uses psycopg's
[server cursor](https://www.psycopg.org/psycopg3/docs/advanced/cursors.html#server-side-cursors)
with an explicit fetch size of one.

At most 1,024 joined rows are accepted, with one rejecting lookahead. SQL checks
variable fields before returning them: identifiers are at most 512 Unicode
characters, records and claims one MiB, retained originals 32 MiB, reports two MiB
and artifacts eight MiB. Only the artifact hash crosses the connection. An
oversized field returns a failure marker, never a filtered-away row. Selected
source bytes are limited to 64 MiB, including every repeated original loader;
the detached canonical result is limited to one MiB. Rejection returns no partial
accounting. Raw loaders, claims, reports, artifacts and credentials are absent
from the result, whose representation is redacted.

## Verification boundary

The fixed historical decoder and its existing callers pass 258 destination unit
checks, including current-parser evolution and substitution refusals. This new
component evidence is separate from the earlier installed/database checks below;
it adds no signature, current-custody or spending qualification.

Source and ordinary installed wheels pass the same 137 unit and 13 PostgreSQL
cases. They cover all retained states, cross-environment totals, malformed
joins, canonical hashes, conservative charges, input/output bounds, cursor
closure, cancellation and original-owner gates. PostgreSQL tests use declared
synthetic historical records to exercise real one-row fetches, a writer between
fetches, oversized SQL fields, cumulative byte limits and unchanged state.

One separate original-installation trial passes in each mode using the real
authenticated custody owner
over history inserted before the reader trial. Independent state and resource
checks distinguish fixture setup, observation and cleanup. Such fixtures do not
prove that the product issued grants, authenticated that historical import,
completed verification or enabled spending. Source and ordinary installed-package
qualification are recorded separately in the [development handoff](current-status.md).
