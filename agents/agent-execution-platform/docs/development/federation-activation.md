# Federation activation

The existing tenant identity-provider activation command consumes a current
passed federation test and publishes that exact candidate as the login head.
It performs database work only: it does not contact an identity provider or
read, write, rotate, or delete custody material.

## Command and evidence

`POST /v1/tenants/{tenant_id}/access/identity-providers/{id}/activate`
requires the current tenant session, `tenant.federation.manage`, current
sensitive authentication, contract identity, CSRF, and an idempotency key.
Its exact body is `expected_revision`, nullable `expected_active_revision`,
and `test_receipt_id`. Revisions are exact safe integers. A successful response
is HTTP 200 with the published `FederationConnection` and its canonical encoded
resource Location.

The receipt is resolved by its public ID within the current tenant/provider.
The consumer never substitutes an internal test ID. A new command must use a
passed, latest, unconsumed test from the actual requesting session and principal.
The test's original sensitive proof, candidate, provider profile, credential
operation and custody binding must still match. The complete preactivation
binding includes the predecessor runtime digest. Both nullable active-head CAS
and candidate-revision CAS are checked independently.

The producer owns a closed activation target derived from those same pins. It
excludes only the predecessor runtime digest, so a new credential generation at
the same candidate revision remains a different target. A fresh command cannot
publish an already published target merely by acquiring another test receipt.

## Transaction and replay

The transaction holds the exclusive tenant authorization guard, locks all
sessions of the target provider in sorted order, then locks the provider and
test/credential evidence. Original and current session/proof deadlines, test
and receipt deadlines, and credential expiry are checked after waits, immediately
before publication, and again before transaction exit. Current authority is
rechecked after the idempotency lock before any original receipt is returned.

Migration 21 stores an immutable, tenant-scoped consumption fact with the test,
public receipt, target digest, predecessor/current revisions, actor/session,
audit event and exact published-head digest. Publication, consumption, audit,
outbox, original command receipt, and revocation of **all** target-provider
sessions and their sensitive proofs commit together. This includes the actor
when the actor uses the target provider. The final check uses captured deadlines;
it does not undo intentional self-revocation by requiring that revoked session
to remain live. A later retry needs current authentication and authority.

Exact original-key replay describes the original transition without consuming
the test again or restoring an old head. It does not require the historical
session or test to remain eligible. A changed body under the same key conflicts.
New commands also enforce lifetime issuer/client/directory identity and the
maximum of ten active providers under the tenant guard.

## Candidate and active-head presentation

Managed active heads require an exact migration-21 fact and current head digest.
Presentation compares the current candidate target without reusing expired test
eligibility. A newly staged credential generation remains visible as a candidate
even if its revision equals the active revision. The actual active revision is
retained separately.

An initial active head may be presented as the candidate only when there is no
activation consumption history for that provider, the runtime is active, all
three revisions agree, no candidate credential generation is selected, and the
complete immutable initial record/profile equal the current runtime record and
profile. The current typed credential location is validated. Migration 8 did
not retain an original location pin, so this branch does not claim historical
secret provenance or manufacture a test receipt or consumption fact. A damaged
managed head cannot fall back to the initial-head branch.

## Verification boundaries

Focused unit tests cover the closed pin projection, scoped receipt identity,
strict commands, deadline checks, initial/managed projection and migration
failure ordering. The native matrix is declared in
`tests/integration/backend/test_federation_activation.py`. It drives actual TLS
login, sensitive authentication, credential staging, test callback and activation
against PostgreSQL with the existing controlled issuer/custody fixtures.
Independent database and I/O observations distinguish publication from login.
Explicit capacity, lock-wait and rollback fixtures are negative-test setup.

The native matrix passed in a one-case pilot and a separate remaining-case batch
on identical production bytes. It covers activation by an administrator signed
in through a different provider, same-revision credential rotation, intentional
self-revocation, old-login rejection and new login, current-authority replay,
concurrent publication, the active-provider cap, immutable scoped consumption,
and complete rollback. Both expiry controls independently observe entry into the
intended lock or write boundary before the captured deadline; premature setup
expiry cannot count as successful product proof. Resource cleanup and unchanged
source/dependency bindings are verified after each run.

Those API-level controlled TLS/SQL results do not establish browser,
real-provider or deployment qualification. Recovery, provider discovery and new
credential/proof authority remain outside that increment.

## Controlled browser scenarios — 2026-12-04

Two subsequent frozen browser workflows pass independent review. Both use the
real WebUI and API for staging, testing and activation, with controlled issuer
and custody fixtures. Cross-provider activation preserves the original A session
and explicit ordinary B sign-in succeeds. Self-activation revokes prior A
sessions and sensitive proofs; explicit ordinary A sign-in restores the existing
principal with a new session.

Independent SQL verifies the exact tested credential tuple and one consumption,
audit, outbox and receipt, with unrelated history and grants unchanged apart from
the declared activation/session transitions. Activation has
no issuer or custody I/O; later ordinary sign-in requires and observes that I/O.
Exact source/runtime integrity, resource monitoring and independent cleanup pass.
Earlier failed trials remain failed. The private observer and query corrections
changed no product action or acceptance criterion.

These are two distinct controlled frozen scenarios. The browser explicitly
accepts the fixture certificate. They do not qualify certificate trust, external
providers, upstream secret-value rotation, newer source or the full OIDC gate.
