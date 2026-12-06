# Federation disablement

`POST /v1/tenants/{tenant_id}/access/identity-providers/{id}/disable`
accepts `AccessRevisionCommand` and returns the disabled `FederationConnection`.
Use the current exposed candidate revision, including when it is newer than the
active publication. Ordinary Origin, CSRF, contract identity and idempotency
guards apply with current `tenant.federation.manage` permission.

The requester must have an actual current session through a different active
provider, an active principal and a tenant-administrator assignment. The server
rechecks this alternate path under the tenant write lock after waits and before
commit. A provider configuration or role without that authenticated session is
insufficient. Disablement adds no sensitive reauthentication requirement.
Sign in through the alternate provider before disabling the current provider.

The transaction creates a new immutable candidate revision, publishes a disabled
login head, advances the tenant authorization fence, revokes target sessions and
clears their sensitive proofs. It removes pending login/test transactions and
current test/credential eligibility. The matching audit, outbox, denial and retry
receipt commit atomically. Immutable activation/test history and lifetime
issuer/client identity locks remain intact.

A complete never-activated connection can be disabled. Incomplete reservations,
stale revisions and a fresh request for an already disabled runtime return a
conflict. Exact retries return the historical response after current authority
checks. They cannot disable a later reactivation or revoke its new sessions.
Reactivation requires staging credentials and passing a fresh test for the new
candidate. Existing activation revision checks still apply.

Migration 38 adds the tenant-scoped, append-only disablement denial journal.
Disabled publication reads require its exact runtime digest and a valid prior
publication. The migration preserves existing history and uses the normal atomic
migration ledger. Its populated upgrade and rollback checks use real PostgreSQL.

The native tests use a controlled HTTPS issuer, the real API and PostgreSQL.
They do not establish future provider availability, production recovery,
independently protected denial-tail replication, distributed execution
termination or full OIDC-03 qualification. Protected platform recovery remains
separate work.

```sh
uv run pytest tests/integration/backend/test_federation_disablement.py \
  tests/integration/backend/test_federation_disablement_migration.py
```

## Identity provider Settings

Open **Settings · Identity providers**, select the saved target and choose
**Review disablement**. Review the provider, issuer, saved client ID, expected
revision and session impact, then explicitly confirm. Unsaved draft form values
are not submitted. The current sign-in provider cannot be disabled from that
session. A different-provider session and `tenant.federation.manage` expose the
review; the server independently verifies the required tenant-administrator
assignment. No local recovery checkbox or sensitive-authentication proof replaces
that check.

The control validates HTTP 200, the exact next candidate revision and detail
Location, disabled state, absent credential/test references, and unchanged
provider identity and activation history. A confirmed response refreshes tenant
authority through the shared shell. A failed refresh leaves stale authority
unavailable across navigation.

Activation and disablement share one principal/tenant session outcome barrier.
An unknown command blocks new draft, credential, test, activation and disablement
writes. It also invalidates an already-issued test continuation. A fresh definite
refusal requires another review; a denied retry cannot settle the earlier command.
Only the mounted control retains the original frozen candidate, body and key.
Explicit retry uses that exact command and the original server-provided lifetime;
later responses cannot extend it. Page lifecycle changes invalidate retry access,
including late responses. Navigation discards retry material while retaining
uncertainty. Reading a disabled provider never proves an unknown command succeeded.
No Web Storage or automatic retry is used.
