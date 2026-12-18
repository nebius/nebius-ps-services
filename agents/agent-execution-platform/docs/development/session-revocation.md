# Session revocation and command transactions

Application transactions retain the authority of their current browser session
until they commit or roll back. A command waiting on an idempotency key or mutable
draft head must not commit after another transaction has acknowledged revocation
of that session. The same ordering applies when returning an existing receipt.

The [browser idle owner](browser-session-idle.md) records activity in a short
transaction before this application transaction. It releases the activity-row
lock before any command/resource wait. Authority observations and transaction
exit check idle expiry without recording further activity.

`Domain.current_session` first locks the session row with `FOR SHARE`, then
validates current authority in a separate query. `Domain.session` retains that
lock for the transaction. Other ordinary requests
using the same session can proceed concurrently; requests using unrelated
sessions do not contend on this row.

Logout requests `session_write=True`, acquiring the session's update lock before
reading authority or changing the row. Sensitive reauthentication already takes
the predecessor session's update lock before persisting its login transaction
or finalizing rotation. Neither path upgrades a shared session lock to an update
lock, avoiding the concurrent-logout upgrade deadlock.

There are two valid serial orders:

- The command owns its shared session lock first: revocation waits until the
  command commits or rolls back, then acknowledges revocation. Subsequent use of
  the old cookie fails.
- The revoker owns the update lock first: the command waits, then validates the
  updated session row and rejects a revoked predecessor without effects or
  receipt disclosure.

Acquire the tenant authorization guard before session locks, and acquire command
admission and resource locks afterward. Authorization-changing commands retain
their existing exclusive tenant guard. Ordinary reads and draft commands keep
the shared tenant guard, preserving authenticated session-bootstrap
responsiveness during a draft-head wait. A `FOR KEY SHARE` session lock is not
sufficient: it permits a non-key update such as setting `revoked`.

The preliminary OIDC authentication checks acquire only a shared session lock in
their short read-only transactions. They acquire no later tenant or command
locks and release the session lock before provider I/O. Sensitive authentication transactions acquire the tenant guard, predecessor
session, provider and principal in that order. Session, provider and principal
row locks use separate statements: lock clauses on a joined query do not establish
this order. This also lets a federation draft that already owns its session lock
finish editing the current login provider before sensitive authentication locks
that provider. Otherwise those two paths could each hold a row the other needs.

Ordinary login has no predecessor session to lock. It retains provider-before-
principal ordering and creates a new session only after identity resolution. It
can finish while an existing session's draft is waiting on admission.

Wall-clock expiry is checked after acquiring the session row and again when
`Domain.session` exits, before commit. The latter check rolls back database-only
work if an admission or resource wait outlasted the session, and rejects stale
receipt replay. PostgreSQL transaction time is not a substitute for this check.
External I/O remains outside these application transactions; the existing
credential-dispatch owner retains its separate admission and reconciliation
rules.

## Verification

```sh
uv run --locked pytest tests/integration/backend/test_session_revocation.py \
  tests/integration/backend/test_session_lock_order.py
uv run --locked pytest tests/integration/backend/test_agent_drafts.py \
  tests/integration/backend/test_model_connection_drafts.py \
  tests/integration/backend/test_auth_concurrency.py \
  tests/unit/backend/test_session_authority.py
```

The focused trials use actual HTTPS requests, a controlled signed issuer,
disposable PostgreSQL and independent read-only SQL observations. Declared
fixture locks and a revocation trigger only delay product-owned transitions.
They cover agent and tenant/project model drafts, creation, revision-head waits,
receipt replay, both logout/rotation orderings, simultaneous logout, expiry
rollback and concurrent bootstrap. Current-provider draft trials cover sensitive
login persistence and callback finalization, observe the absence of the previously
reproduced two-way PostgreSQL blocking cycle, and check ordinary login remains
responsive during the same admission wait. They establish local transaction behavior,
not external identity-provider or deployment qualification.

PostgreSQL documents the [row-lock conflict rules](https://www.postgresql.org/docs/18/explicit-locking.html)
and [updated-row validation after a lock wait](https://www.postgresql.org/docs/18/transaction-iso.html).
