# Original-bound configuration database custody

`deployment_control.configuration_database.original_configuration_database` is a
private context owner for one actual connection to an original installation's
application database. It exposes a fixed `observe()` operation and cleanup. Its
diagnostic result grants no import, enrollment, publication or runtime authority.
The C10 configuration importer remains unavailable until its final transaction
is composed with this original-custody boundary.

## Original inputs and connection ownership

The context uses the existing original-installation custody owner to authenticate
signed configuration and release inputs, approved review, current target, exact
retained locator, pin and genesis, and completed journal/database/schema witnesses.
It never initializes, adopts or repairs missing state. The connection target,
migration credential and CA come only from these captured protected originals.
There is no caller-connection, alternative-target or successful-report parameter.

The owner opens one psycopg connection using the existing binary libpq18 transport
policy: hostname-verifying TLS, the exact CA, SCRAM, required channel binding,
disabled client certificate/GSS negotiation and bounded connection establishment.
It keeps that connection private and closes the exact object it created, even if
an internal reference has been replaced. Each observation rejects replacement,
concurrent use, expired custody, cancellation and use after closure.

## Fixed SQL operation

External target, original and completion checks finish before SQL locks begin.
The same connection then verifies migration identity, full schema provenance and
postconditions, and the original platform/pin pair with its exact recovery
generation. It requires an unset mutation seal under a platform-row lock.

Lock ordering is schema guard, schema verification, platform guard, original pair
and platform row. A future C10 consumer must take its deployment lifecycle guard
after these locks in this same transaction. Calling a separate observer from
inside the existing C10 guard cannot establish that composition.

The operation uses a normal transaction because `SELECT FOR UPDATE` cannot run
inside a read-only transaction. Its fixed statements change no persistent rows,
but its locks can affect other operations. It is not a non-intervening observer
for contention or timing criteria. Local protected inputs and deadlines are
rechecked after waits and before transaction exit; external refresh never runs
under these SQL locks. The owner lifetime is at most 60 seconds after original
authentication, bounded further by original custody and current target expiry.

## Cleanup and evidence

Cancellation stops admission and joins actual worker futures. Connection closure
precedes removal of the exact owned temporary CA file and release of original
credential/witness custody. Failed partial CA writes retain the created inode for
exact cleanup. Changed completed files are retained rather than removed blindly.
Uncertain cleanup raises the existing cleanup-pending exception carrying the
concrete owner; a later `close()` retries cleanup, never the original operation.
The borrowed custody context exits once. Cleanup cancellation survives pending
retries while an existing consumer exception retains precedence after quiescence.

Unit tests cover lifetime, transport selection, serialization refusal, connection
replacement, SQL-thread cancellation, partial writes and cleanup retries. Actual
original-installation tests use signed inputs, controlled TLS Git/API, versioned
object storage and PostgreSQL; they independently compare persistent state and
check exact backend PID/start-time disappearance. Genuine product sealing and
declared negative faults remain separate trials. These tests do not qualify a
remote repository, a cloud installation or the still-unwired desired import.
