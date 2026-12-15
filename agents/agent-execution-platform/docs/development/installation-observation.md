# Original installation observation

`observe_original_installation` is a private prerequisite for consumers that need
to check an existing original installation. It reauthenticates the protected
original, journal, database and schema authorities, actual signatures/review and
the ordinary wheel/migration sidecar. Its bounded result is diagnostic metadata,
not a reusable capability or permission to enroll, activate or recover.

This observer is fixed to the application database. Its original-custody call
selects `application_db` explicitly; callers cannot select Knowledge or Memory
through this interface. Shared initialization fixtures must retain that same
application-only boundary when adapting their domain-aware inputs.

## Existing state only

The invocation requires the protected reservation to be `observed` and the local
`journal-installation.json` locator to exist. The reservation path fetches the
actual Git branch, constructs the deterministic candidate in a private local
workspace and verifies the exact retained observed witness and branch lineage.
It has no preparation, dispatch transition or push path. A missing local record
or locator is unresolved even when corresponding remote state exists.

The locator is a hint joined to independently retained completed journal, schema
and database witnesses. Fresh target observations must match the original cluster
and control Namespace identities. The immutable pin must retain its original UID
and body, and the exact original genesis version must remain readable. A later
journal head is permitted; this check does not establish current-prefix validity,
denial completeness or old-writer fencing.

A fixed SQL observation child uses captured TLS/SCRAM inputs and an explicit
read-only transaction. It takes the foundation lock, checks authenticated schema
provenance/catalog predicates, takes the platform lock, then compares the original
anchor and journal attachment. Progressed enrollment state, counters and audit
head are preserved. No schema creation, anchor creation, witness transition,
locator publication or repair occurs on this path.

## Custody and failure

The 420-second aggregate deadline includes original verification, capture,
target/reservation reads and database observation. Existing tighter transport
and SQL bounds still apply. Cancellation joins owned work; uncertain Git, HTTP,
storage or SQL cleanup retains the concrete owner and withholds a result. Final
checks after cleanup revalidate cancellation, expiry, protected originals and
the unchanged local locator.

Private workspace creation, local Git fetch/candidate writes and transaction
locks are effects. PostgreSQL read-only restricts SQL changes, not all physical
disk writes. The observer must not be described as non-intervening during a
concurrent lock or contention trial. Local preservation trials run with product
writers quiescent and compare independently observed SQL rows, protected files,
remote Git refs and object versions before and after each invocation.

## Evidence boundaries

Genuine composition tests start with the original product producer, using real
signatures, local TLS peers, Git, versioned object storage and PostgreSQL. Negative
controls alter declared fixture state before observation; they prove rejection,
not repair or storage retention. A synthetic progressed-state case proves only
preservation. Cleanup-confirmation fault injection proves withholding and owner
retention, not a naturally occurring transport failure.

Preservation snapshots cover the migration ledger, schema checksums and origin,
the six lifecycle tables selected by the native fixture, protected root bytes
and modes, remote Git head/push count, pin POSTs and retained object versions.
Protected bytes are compared only in memory with assertion rewriting disabled.
This is scoped state evidence, not a snapshot of every application table.
A separate return-boundary test checks recorded process/group and attempt-directory
absence plus concrete owner locks and cleanup tasks immediately after the product
returns, before fixture cleanup or event-loop shutdown. Its later safety cleanup
cannot establish that earlier criterion.

Source and ordinary installed-package qualification remain separate. Neither
establishes live Kubernetes/Nebius, custodian issuance, independent retention,
recovery, enrollment or complete installation. Enrollment must independently
guard every transaction and external effect; it cannot consume this result as
authorization.

The SQL and local-effect distinctions follow the official
[PostgreSQL 18 transaction documentation](https://www.postgresql.org/docs/18/sql-set-transaction.html),
[Psycopg transaction documentation](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
and [Git fetch documentation](https://git-scm.com/docs/git-fetch).
