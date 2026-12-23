# Tenant allocation conservation projection

`project_tenant_budget_revision()` evaluates declared accounting before a future
protected publisher can apply a policy. It returns immutable proposal bytes and
input digests. It performs no database write, reservation, refund or dispatch;
`qualified_for_runtime` is always false.

## Declared snapshot

The private `aep.budget-allocation-snapshot.v1` object contains `deployment_id`,
`window_id`, positive `revision`, six `global_limits`, `policies` and `obligations`.
Every policy uses the existing `TenantBudgetPolicy` schema and semantics. Tenant
IDs are unique in the window; all policies match the snapshot deployment/window.
The sum of tenant ceilings fits each global limit, and each tenant's three domain
allocations fit its ceiling. Execution resources belong only to `application_db`.

Each obligation has a globally unique `obligation_id`, one `tenant_id`, matching
`window_id`, owning `domain`, `state` and complete six-dimension `amounts`. States
are `settled`, `held` or `unknown`, and all count against the same domain capacity.
Entries represent disjoint liabilities: a full hold and its settled portion must
not both appear. Duplicate IDs, orphaned references, incomplete vectors and any
domain overcommit refuse. The function cannot detect two distinct IDs that a
caller uses to misrepresent one real obligation.

Both inputs must be concrete canonical JSON bytes, at most 1 MiB each. Parsing
allows depth 32 and 100,000 nodes; a snapshot allows at most 256 policies and
4,096 obligations. Identifiers have 1–512 Unicode code points and no NUL. Amounts
are exact integers from zero through 2^53−1; revisions start at one. Output must
fit the same bounds so that a successful proposal remains a valid next input.

## One policy transition

A new tenant policy starts at revision one. An existing tenant preserves its
policy identity and advances by exactly one; exact current-policy replay returns
the unchanged snapshot. A new projection advances the snapshot revision once,
preserves all other policies and carries every obligation unchanged. Global
limits, deployment and window cannot change through this operation.

Any domain-allocation reduction refuses, even with no declared usage, because
donor fencing and durable reduction acknowledgments have no producer here.
Increases must fit the conserved tenant and global ceilings. Unallocated tenant
headroom may be reduced without releasing a domain's allocated capacity. This
operation cannot rename a policy, reset a window, drop charges or implement a
cross-domain transfer.

## Authority and evidence boundary

Canonical shape and arithmetic do not authenticate supplied state or prove its
completeness. A caller can supply a different empty snapshot; this yields no
enrollment or capacity permission. A future protected owner must authenticate
the global ceiling and signed tenant policy, read complete durable accounting
under locks, compare current revisions, and own transfers and reconciliation.

Existing C10 counters retain conservative charges, and resource reservations
retain physical occupancy. This projection does not convert either into disjoint
liabilities or replace their accounting identity. Current configuration issuance,
dispatch and activation continue to refuse missing allocation authority.

Focused tests exercise supplied-state conservation, retained liabilities, replay,
identity/revision conflicts, malformed inputs and reusable output bounds. These
are pure component checks; no concurrent publisher, domain admission, remote
installation, TEN-08 or complete delivery slice is qualified by them.
