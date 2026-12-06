# Private Case audience publisher

`ai_support.access.audiences.publish_case_audience` derives one complete
source-free audience from current access tables. It is a private callable, not
an HTTP endpoint or a production worker. Its caller must supply an idle
application migration connection and the existing validated database binding.
The connection remains caller-owned. The runtime database role cannot assume
this authority; this increment adds no role or grant.

The input scope is an exact tenant, application project and existing project
group. `expected_revision=None` means absence; a positive exact integer means
replace that revision with its immediate successor. A successful return follows
commit. An interrupted return has an unknown outcome: the protected caller must
read the stored record before choosing its next expected revision.

The publisher captures under the shared tenant guard, commits that transaction,
then acquires the exclusive tenant guard. It compares the original tenant epoch,
project record, group revision, full membership and eligibility pins before CAS.
It refuses drift instead of adopting the newer snapshot. SQL statement, lock and
transaction bounds reuse the existing migration owner.

An audience has 1–100 members, sorted by principal ID. Every member must have a
matching retained membership revision, an active principal and provider with a
matching issuer, and current project `case.read`. The existing built-in role
resolver supplies permission semantics; the assignment's group must belong to
the same project or be a tenant group with an explicit project assignment.
Administrative permission does not imply content access. One ineligible member,
a missing tombstone or a 101st member refuses the whole publication.

The existing protected recovery loader validates the supplied file before
capture and again between transactions. Both reads must agree on generation and
exact file identity. File reads stay outside SQL guards. These checks qualify
the supplied input only: they do not establish live recovery synchronization
while waiting for database locks, C-10 qualification, or production invocation.

The one current projection stores its canonical record bytes and digest
atomically. Refresh changes only that projection's revision and observation time;
it does not change access epochs, permissions, memberships, source grants or
registration heads. No history ledger is added. The Case consumer separately
requires current epochs and recovery. Publishing an audience cannot open intake
without the other independently qualified C-10/source prerequisites.

Migration 29 follows migration 27; it does not create a reserved migration-28
ledger entry. It replaces only the projection's live-group foreign key with a
group-existence check in the existing authority guard, after its tenant lock.
The project foreign key, RLS, runtime SELECT-only grants, DELETE refusal and
replacement CAS remain intact. Unknown predecessor constraint or guard shapes
are refused. Existing projection bytes are not rewritten.

Deleting a group through its ordinary access owner can therefore preserve the
historical projection while advancing the existing authorization fences.
Current audience reads still refuse a missing group. A retained projection is
not a live audience, and cannot be replaced after its group is gone. No cascade,
cleanup endpoint, permission change or new lifecycle writer is introduced.

New project creation now inserts matching revision-one membership metadata in
the same transaction as its creator membership. Existing exact retries retain
their original receipt and do not recreate rows or grants. Existing memberships
without metadata are not backfilled; their ordinary membership owner must
establish it before publication is possible.

## Focused verification

The unit suite is `tests/unit/test_case_audiences.py`. It covers complete
inventory, exact integers, eligibility refusal, immutable recovery input, phase
drift, CAS, rollback, connection authority and the bootstrap metadata extension.
Existing session, access and Case authority suites check the shared permission
extraction. Unit SQL doubles do not prove PostgreSQL locks, RLS or privileges.

`tests/integration/backend/test_case_audiences.py` is the local PostgreSQL/HTTPS
qualification boundary. Fixture identity/access prerequisites are declared
separately from publisher and HTTP transitions. Independent read-only SQL
observes projections and unrelated rows. Native execution requires the existing
bounded fixture owner, host admission, active memory monitoring and exact cleanup;
collection alone is not qualification.

All 28 local PostgreSQL/HTTPS audience criteria pass, including the expected
pre-migration rollback, migration-29 rollback/commit/repeat, ordinary group
deletion with retained projection, and exact correlated audit/outbox/denial
records. All 97 independent cleanup observations pass. Earlier failed trials
remain retained. The corrected deletion oracle observes the access owner's
existing removal denial; it is not a product or CPU-helper repair. Protected
production invocation, C-10 and live recovery synchronization remain unqualified.
