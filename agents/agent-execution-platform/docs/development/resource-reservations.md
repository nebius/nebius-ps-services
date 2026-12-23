# Physical reservation kernel

Migration 47 installs an empty application-domain allocation and reservation
ledger. The private `ai_support.resource_reservations` package implements a
transaction participant for the future C-20 Run admission owner. It adds no API,
CLI, allocation importer, evidence issuer or dispatch consumer.

The caller must own an outer transaction with explicit tenant, project and
principal context. It must eventually join current Run, authorization, profile,
configuration and resource-decision checks in that same transaction. Successful
kernel returns remain provisional until the caller commits. Neither a supplied
Binding nor a reservation receipt grants execution authority. Genuine protected
allocation production and current Run admission are not implemented here.

## Conserved capacity

The physical identity hashes the canonical capacity kind, platform UID, resource
UID and resource class. Deployment aliases, policy revisions, windows and tenant
or project labels cannot create another pool for the same tuple. The protected
owner binds the original source identity; future issuance must verify its origin
and prevent duplicate stores from representing the same physical capacity.

Normal capacity plus an explicit control reserve fits the total ceiling. Tenant
partitions fit normal capacity; project partitions fit their tenant. Runtime
credentials can read scoped rows and take narrow key locks, but cannot create
allocations, edit ceilings or counters, issue evidence, delete or truncate history.
No positive control-service admission exists. Cost spending is excluded because
physical quiescence cannot refund money already spent.

`reserve` validates the canonical RunResourceReservation/Binding contracts and
sorts a bounded vector of at most 64 distinct physical pools. The canonical
encoder refuses the first write that would exceed 256 KiB. It locks pools,
tenant allocations and project allocations in that order before inserting the
vector and dimensions. Fixed database triggers maintain accounting and append
reservation journal/outbox events atomically. A deferred constraint rejects a
partial vector even through direct SQL. Events are not TaskLaunch grants.

A root must name the exact `pa:` identity derived from its pool, tenant and
project. The input validator rejects a child referencing itself and requires
an `rr:` ID with 64 lowercase hexadecimal digits. PostgreSQL then requires
an existing parent reservation of the same pool, project, Run, epoch, generation,
policy and profile lineage. Separate FKs and immutable identities prevent
reparenting, cycles and ambiguous parent IDs. Each root is charged once globally,
to its tenant and to its project. Children partition unused parent capacity:

```text
consumed + uncertain + allocated_children <= reserved
```

Consumed and uncertain quantities represent disjoint physical ownership, not
sampled utilization. They cannot decrease through ordinary runtime updates.
Unknown state does not reopen active admission. Child release returns its portion
only to its parent; the root's global charge stays until root release.

Exact admission retries return the original records even after ownership or
release changes, without adding charges or events. These historical receipts are
not current-state or renewed-authority responses. Changed operation inputs fail.

## Evidence and release

The protected release-evidence row binds the exact vector request digest and all
reservation identities, immutable records, quantities, child occupancy and current
states. Records include runtime identity, Binding, lease/execution epochs and
resource/recovery generations. The reason is `not_created` or `quiescent`.
Runtime credentials cannot insert or change this evidence.

Release compares that evidence with current locked state, rejects live children,
records its unique consumption and returns all dimensions atomically. Concurrent
exact release retries refund once and retain the original receipt. A stale
observation, another vector's evidence, a policy edit, a lease timeout or deletion
acceptance does not release capacity. There is no reset/TTL/refund shortcut.

## Validation and remaining boundaries

Native PostgreSQL 18.6 tests exercise real migrations, non-owner runtime roles,
FORCE RLS, concurrent final-capacity transactions, reverse dimension ordering,
all-or-nothing rollback, parent conservation, unknown retention, protected
counters, immutable source associations, control-reserve exclusion, exact retries
and evidence matching/reuse. Separate SELECT-only observations inspect effects.
The migration trial starts at M46 and injects a failure before recording M47.
It verifies rollback, retry, replay and unchanged prior migration timestamps.
The accounting tests use M66, before source enrollment. A separate upgrade to
M71 verifies retained charges and refused unenrolled owner and runtime writes.

Fixture setup explicitly supplies synthetic allocations, Run bindings and release
observations. These tests do not prove their production issuance, real resource
quiescence, throughput, deployment behavior or complete W-02-C9/RM-03/RM-08.
The measured 100 MiB response-reserve obligation remains open.

PostgreSQL's [row-security rules](https://www.postgresql.org/docs/18/ddl-rowsecurity.html),
[row-lock semantics](https://www.postgresql.org/docs/18/explicit-locking.html) and
[definer-function guidance](https://www.postgresql.org/docs/18/sql-createfunction.html)
inform the forced policies, narrow lock grants and fixed trusted search paths.

```sh
uv run pytest -q tests/unit/test_resource_reservation_inputs.py \
  tests/integration/backend/test_resource_reservations.py \
  tests/integration/backend/test_resource_reservation_migration.py
```
