# Browser session idle expiry

Ordinary tenant browser sessions require a current server-owned idle deadline.
Successful OIDC login and sensitive rotation create that deadline in the same
transaction as the new session: the earlier of validation time plus 30 minutes
and the original identity-lease expiry. Browser activity never changes the
one-hour/token-expiry lease, validation time, creation metadata or MFA proof.

An authenticated request to an implemented browser operation records activity
at most once. A short transaction takes the tenant guard, shared session lock
and exclusive activity-row lock, checks wall time after any wait, and advances
only an unexpired deadline within the original lease. It commits before the
application transaction starts, using the same pooled connection. Application
authorization is resolved again; recording activity grants no operation or
resource access. An operation can still be denied after recording authenticated
browser activity.

The activity lock never spans command admission or resource waits. Ordinary
requests retain their shared session locks, so an unrelated request using the
same session can still authenticate while a command waits. Logout and sensitive
rotation retain their existing ordering against those application transactions.

Current-authority observations and application-transaction exit both check idle
expiry without renewing it. Repeated checks within one HTTP request, including
download delivery checks, do not record additional activity. Streaming Accept
requests, HEAD/OPTIONS, and the unimplemented-route handler do not renew activity.
Future stream handlers must also select `activity=False`; this change does not
implement or qualify an SSE transport. Background authority observations cannot
keep an inactive browser session alive.

Missing, malformed or expired activity evidence rejects the session. An expired
deadline cannot be renewed even when a request started before a lock wait.
An idle deadline later than the absolute session expiry is malformed. Tests that
shorten a lease to exercise expiry during a command wait must keep both fixture
deadlines consistent before admission; otherwise they exercise early rejection.
Forward migration 49 creates an empty tenant-qualified table with forced RLS,
a session foreign key, finite deadlines, and runtime SELECT/INSERT plus updates
to the deadline column only. It creates no historical activity and changes no
existing session bytes. Sessions from before this migration require fresh login.
Run the migration before starting the updated API; there is no legacy reader.

## Verification boundary

The HTTPS/PostgreSQL tests use a controlled signed issuer and independent SQL
observations. Deliberately aged deadlines and held locks are declared fixture
inputs; product login, authentication and renewal own the tested transitions.
Tests cover original issuance, absolute-lease bounds, missing/expired state,
renewal, expiry during a real row-lock wait, two API processes, passive requests,
atomic login failure, migration rollback/retry, tenant isolation and privileges.
Existing logout, rotation and command-wait tests retain their separate checks.

The migration-49 predecessor trial uses the complete schema through version 48.
Earlier target-table upgrade tests keep current session infrastructure for HTTPS
setup and explicitly qualify only their target-table predecessors, not complete
historical application releases. Their historical rows, rollback and exact
ledger additions remain independently checked.

These are local source/runtime checks. They do not measure a selected external
identity provider's disablement propagation, qualify production clocks or
deployment, or complete OIDC-04/S090.

PostgreSQL documents the [row-lock conflicts](https://www.postgresql.org/docs/18/explicit-locking.html).
Psycopg documents [explicit transaction blocks on autocommit connections](https://www.psycopg.org/psycopg3/docs/basic/transactions.html#transaction-contexts).
