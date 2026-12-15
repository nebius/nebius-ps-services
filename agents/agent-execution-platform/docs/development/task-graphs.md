# Private task graph accounting

Migration 51 creates empty `task_graph_contexts` and `task_graph_revisions` tables
in the application database. `ai_support.task_graphs.store.append_revision` is a
private participant in an owned transaction. It adds no Run API, context or
policy issuer, queue, dispatch outbox, worker lease or execution route.

The future Run owner must authenticate current authority and hold its Run,
configuration, recovery and resource checks in the same outer transaction. It
must issue protected contexts from genuine original policy, not from caller
assertions. That integration is unfinished. A context is not a Run record and
an assignment digest here is not proof of an admitted TaskAssignment.

## Immutable lifetime history

The caller supplies an operation identity, Run identity, expected revision,
original/current policy digests and a finite list of task identities, groups,
assignment digests and dependencies. Python rejects malformed or excessive
inputs and canonicalizes task/dependency ordering without changing the caller's
objects. The encoder writes canonical JSON to a bounded buffer. It rejects
the first write that would exceed 16 MiB, including multibyte characters
and JSON escapes. Accepted commands retain their exact canonical replay bytes.
PostgreSQL owns authoritative topology and accounting, including direct
SQL INSERT attempts. No caller supplies computed counters or a receipt.

The fixed transition locks the exact tenant/project/principal context. Identical
command bytes return the original receipt; a changed command under the same
operation identity is refused. New revisions require an open context, the exact
expected predecessor and both policy digests. Context changes and concurrent
appends share this lock. Original policy and scope cannot be rewritten.

Every new revision contains the cumulative immutable graph. Earlier tasks stay
charged even when a proposal omits them; no status, deletion, supersession or
reopen operation can recycle the allowance. Existing task identities must retain
their assignment digest, group and dependencies. Each successful new operation
uses another revision even if it proposes only already retained tasks.

The minimum of the original and current policy applies at each append. The
release ceilings are 10,000 lifetime tasks, 100 groups, 40,000 edges, depth 32,
100 revisions and 100 tasks per group. Policy shape also validates the canonical
pending-Run limits, but this participant implements no queue or pending counters.
Identifiers are bounded to 512 characters, each task to 1,000 dependencies,
commands/cumulative graph bytes to 16 MiB and policy bytes to 4 KiB. These are
safety bounds, not measured supported throughput.

Unknown dependencies are refused. Iterative Kahn layers check all dependencies,
including cross-group edges, with at most 32 rounds over a bounded graph; there
is no recursive path expansion. Cycles, excessive depth, stale predecessors and
any lifetime overflow leave no new graph revision. No resource reservation,
consumed quantity or uncertain amount is changed by this transition.

Receipts contain the immutable revision, request digest, counts and depth, with
`qualified_for_runtime=false`. They remain historical after policy tightening or
context closure. They become durable only when the outer transaction commits;
replay never renews authorization. The future caller must perform current access
checks before calling this participant, including before historical replay.

## Storage boundary

Both tables force tenant/project/principal row security. Runtime credentials can
read scoped rows and insert only the five command columns in the revision table.
They cannot issue contexts, change policy, write computed columns, update or
delete history, or truncate either table. The fixed transition has a trusted
search path and no runtime or public EXECUTE grant. Migration installs functions
and grants in one transaction; an interrupted installation rolls back all M51
objects and its ledger entry.

The implementation follows PostgreSQL 18's guidance for
[definer functions](https://www.postgresql.org/docs/18/sql-createfunction.html),
[forced row security](https://www.postgresql.org/docs/18/ddl-rowsecurity.html)
and [row locks](https://www.postgresql.org/docs/18/explicit-locking.html).

## Verification boundary

Native tests use explicitly synthetic protected Run/configuration predecessors
and real PostgreSQL transactions. They observe immutable history independently,
exercise concurrent command replay and CAS, prove a policy contender waits on
the context lock, and check rollback, denied direct writes and lifetime bounds.
One case carries an unknown reservation from M66 through the ordinary M71
upgrade. The current database must reject a direct unenrolled pool write.
Separate reads compare pool, tenant and project charges, consumed and uncertain
amounts, and journal and outbox counts after both revisions and replay.

M51 migration tests begin with a populated M50 database. They exercise
empty graph storage, late-fault rollback, retry, ledger replay and the
ordinary upgrade to M71. Historical data comes from the draft and saved
context SQL writers. The separate [tool setup checks](agent-tool-setup.md)
cover authenticated recovery.

The finite 10,000-task graph case checks the safety ceiling; it does not qualify
10,000 active agents. These tests do not establish current Run admission,
assignment authority, repository claims, fair queues, dispatch/result fencing,
Temporal, containment, recovery, full DW-01 or full SLICE-027 acceptance.

```bash
uv run pytest tests/unit/test_task_graph_inputs.py \
  tests/integration/backend/test_task_graphs.py \
  tests/integration/backend/test_task_graph_migration.py
```

The native fixture uses the existing pinned local PostgreSQL image, protected
runtime credentials and exact container/volume cleanup. It needs local Docker;
it does not use a cloud cluster or external provider.
