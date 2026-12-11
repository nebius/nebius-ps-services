# Committed Case detail reads

`GET /v1/cases/{id}` now returns the latest committed generation-one application
projection. Previously it always returned the immutable admitted projection zero.
The route, Case schema, permissions and current authorization owners are unchanged.

`ai_support.cases.projections.read_projection` joins the existing application
head and its exact scoped projection in one nonlocking SELECT. PostgreSQL's
[Read Committed snapshot](https://www.postgresql.org/docs/18/transaction-iso.html)
keeps the head and projection at the same statement-time view. A later commit
can appear on the next request; an uncommitted or rolled-back tuple cannot appear.
The query retains the runtime's existing tenant/project RLS and SELECT-only grants.

No head or a zero-version head retains the admitted Case. A positive head requires
matching generation, original intake command/binding, projection/Event watermark,
canonical bytes and digest, plus the closed Case contract and object scope.
Missing, malformed or ambiguous positive state refuses without substituting the
original projection. Existing deferred constraints remain the receipt/transition/
Event consistency owner. Pending and negative message commands do not create a
new business projection.

The Case service authorizes current permission, content eligibility and original
source/output-audience access before the read. It rechecks source freshness
afterward; the surrounding session transaction owns its final expiry check.
The selected projection receives a new opaque cursor bound to the actual reader,
current authorization and projection version. Stored cursors are never reused.
Encryption uses a fresh nonce, so ciphertext equality is not cursor-scope equality.

The reader creates no application tuple, command, receipt, Event or authority.
Conversation reads, event streaming, authenticated application, Temporal and
seal/reopen remain separate owners. Migration bytes and database grants are
unchanged. This is a status-read contribution to S029/W02-C1, not full slice closure.

## Verification

The baseline HTTP regression observed projection zero after an explicitly supplied
committed projection one. All 262 focused Python cases pass, including malformed
head/digest/scope checks and source expiry after the read. Seven new actual HTTPS/
PostgreSQL criteria pass alongside ten existing storage/upgrade criteria. They
cover current versions/cursor scopes, pending and negative outcomes, uncommitted
reads, rollback, source revocation and removed shared-audience access. Independent
SQL compares the returned projections and confirms unchanged business state.

The native fixtures use the existing synthetic issuer and configuration/identity
predecessors. Product HTTP performs intake and reads; fixture-owner SQL supplies
application tuples as declared reader prerequisites. The older upgrade fixtures
omit forward migrations only during predecessor setup and restore real migration
dispatch before the trial. Their predecessor and repeated-upgrade assertions remain.
These results do not qualify a product application writer or deployment.

Earlier failed trials remain separate: one compared randomized cursor ciphertext,
and another exposed missing forward-migration omissions in old test setup. The
final 17-case trial passes with frozen inputs and independently verified absence
of its owned API processes, containers, volumes and protected fixture directories.
