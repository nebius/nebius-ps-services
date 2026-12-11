# Tenant user-session revocation

`POST /v1/tenants/{tenant}/access/users/{user}/revoke-sessions` requires current
`tenant.access.manage` and the usual authenticated session, Origin/CSRF,
contract-identity and idempotency headers. The existing `AccessRevisionCommand`
contains one exact integer `expected_revision`, bound to the stored target
principal's `authorization_revision`. It must leave room for one increment
inside the safe JSON integer range. Missing or foreign-tenant users are hidden.

Under the tenant authorization write lock, the transaction locks target sessions
before the principal, checks the revision, marks stored sessions revoked and
clears their sensitive-authentication proofs. It advances principal and tenant
revisions and commits matching tenant audit, outbox, denial and idempotency
records before returning HTTP `200`. Its `AccessMutationReceipt` uses the user
ID as `resource_id`, the new principal revision as `revision`, and the new tenant
fence as `authorization_revision`. User status, grants, memberships, other users
and project authorization revisions are preserved.

Current authority precedes replay. Exact same-key replay returns the original
receipt before revision checks or revocation writes, even after the target signs
in again. Changed bodies conflict; a fresh stale revision conflicts without
effects. The original self-revoke can return its committed receipt, but its
cookie cannot authenticate later requests. After a fresh login, the same
principal can replay without revoking the new session. No replacement cookie,
cookie-clearing behavior, user suspension or upstream logout is added.

## Existing journal ownership

Application migration 37 extends the existing tenant audit/outbox/denial tables.
It preserves the installed validated predecessor predicates for non-null-group
events and admits one closed null-group user-session branch. That branch binds
the tenant, target user, operation and exact principal/tenant revision deltas.
Direct event-key foreign keys and null-safe exact payload matching preserve
parent integrity. SQL nulls cannot bypass the closed event checks.

The migration checks table ownership and forced RLS, locks tables in the existing
order and checks delivery consistency across all tenants. It rewrites no
historical records and grants no runtime update/delete privileges. Schema,
constraints and ledger commit in the existing migration transaction. A failed
upgrade rolls back, and an already-applied migration is a no-op.

## Verification and remaining scope

The local HTTPS/PostgreSQL tests use actual signed-issuer sessions and an
independent database observer. Alternate administrator grants and failure
triggers are declared prerequisites, not proofs of those producers. A deliberate
unqualified proof-field fixture tests clearing; it does not establish successful
MFA. Two API processes share the database and protected session identity while
each declares its own local origin. No harness writer revokes a tested session.

Populated-upgrade tests preserve historical group/membership/assignment rows,
reject inconsistent hidden history, check rollback and repeatability, and test
closed event shapes, parent matching, forced RLS and append-only privileges.

Tenant user-directory/listing UI, upstream IdP logout, Slack linking, distributed
task interruption and restore enforcement remain separate work. The declared
users collection is the future reconciliation surface; this command does not
implement that listing. A local pass does not complete IAM-11/IAM-19, S033 or
production qualification.
