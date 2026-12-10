# Original-bound configuration database custody

`deployment_control.configuration_database.original_configuration_database` is a
private context owner for one actual connection to an original installation's
application database. It exposes fixed `observe()`, `observe_budget_accounting()`,
`compile_current_native_review()`, `compile_current_configuration_change()`,
`create_configuration_change_draft()`, `revise_configuration_change_draft()`,
`read_configuration_change_draft()` and `import_configuration()` operations and cleanup.
Observation grants no permission; the separate
[desired import](configuration-import.md) authenticates its own inputs and stores
inert desired state without spending, enrollment, activation or runtime authority.
The [accounting reader](configuration-budget-accounting.md) inspects retained
cross-environment verification charges without establishing current allocation.
The [current native review compiler](current-native-review.md) locks an expected
desired head and reads exact native draft history after current project admission.
Its complete payload remains within private operator custody.
The [complete intent operation](current-configuration-intent.md) additionally
checks exact request pins and immutable non-native context before deriving digests.
The [private draft operations](configuration-change-drafts.md) compile and persist
under that same current authority, with protected immutable revisions and safe
exact retries. Historical reads retain current authorization and custody without
requiring the historical desired base to remain current.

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
an internal reference has been replaced. Each operation rejects replacement,
concurrent use, expired custody, cancellation and use after closure.

## Fixed SQL operation

External target, original and completion checks finish before SQL locks begin.
The same connection then verifies migration identity, full schema provenance and
postconditions, and the original platform/pin pair with its exact recovery
generation. It requires an unset mutation seal under a platform-row lock.

Lock ordering is schema guard, schema verification, platform guard, original pair
and a shared platform row lock. Both initial import lookup and final import CAS
take the deployment lifecycle guard after those checks in the same transaction.
The [shared row lock](https://www.postgresql.org/docs/18/explicit-locking.html#LOCKING-ROWS)
blocks platform changes while allowing historical C10 readers
to finish before releasing their lifecycle guard. A separate observation cannot
replace these transaction-local checks.

Operations use normal transactions because row-locking SELECTs cannot run inside
a read-only transaction. Observation changes no persistent rows; import writes
its receipt and desired head atomically. Draft commands atomically write protected
history/head, a safe receipt and audit/outbox events. After the custody prologue,
their lock order is receipt, desired head, draft head. Their locks can affect other operations,
so observation is not non-intervening for contention or timing criteria. Local protected inputs and deadlines are
rechecked after waits and before transaction exit; external refresh never runs
under these SQL locks. The owner lifetime is at most 60 seconds after original
authentication, bounded further by original custody and current target expiry.
Precommit failures roll back writes. A failure after COMMIT can leave a complete
draft result durable; exact retained retry resolves a lost response.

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
remote repository or cloud installation. Desired import has its own separate
qualification described in the import guide.
