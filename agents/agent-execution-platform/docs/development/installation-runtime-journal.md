# Original-bound runtime journal publication

The private runtime publisher authenticates the retained original installation
before publishing one audit/outbox entry. It does not initialize installation,
open public authentication, recover a journal, or create/rotate credentials.

Use the file-only command:

```sh
python -m ai_support.local_operators journal-publish \
  --installation-inputs-file /protected/runtime-journal-inputs.json
```

The closed manifest has format
`aep.original-local-journal-publication-inputs.v1`. Its fields are `format`,
`environment_root`, `private_directory`, `runtime`, `original_inputs`, `selection`,
`review_inputs`, `verifier`, `witness` and `expires_at`. It uses the same protected
structural references as the
[original operator manifest](installation-local-operators.md), with its distinct
format. Supply a fresh empty private operation directory. The UTC expiry bounds
the complete original admission to at most 420 seconds. A publication window of
at most 60 seconds starts after admission and remains bounded by original and
target expiry. There is no action command file or caller-selected SQL.

The custodian provides the fixed `runtime-database-custody.json` and
`runtime-database-password` beside retained originals. Their database authority,
profile and runtime reference must agree with the authenticated originals. The
publisher never reads `database-password`; local binding-key authority, local
key material and bootstrap custody are unnecessary. The original signed release,
captured schema, profile, target identities, locator, pin, genesis and terminal
installation witnesses remain mandatory. Structural parsing or an earlier
diagnostic observation grants no publication authority.

Library callers enter
`ai_support.deployment_control.runtime_journal.original_runtime_journal` with
the corresponding protected input carriers and call `await publisher.publish_next()`.
Each context admits one action. `LocalJournalPublisher` accepts only its concrete
live original owner. The migration `LocalJournal` cannot publish and has no
runtime-pool constructor. Former runtime database, profile, binding, locator and
command-file flags are rejected; there are no compatibility aliases.

The publication protocol is finite:

1. Verify original runtime identity, schema, anchor and pin in each fixed SQL
   child transaction under foundation/schema/platform lock ordering.
2. Read the exact current head and relevant entry versions. Reserve
   `publish-<sequence>` for the authoritative audit/outbox record and exact
   predecessor. Require the acknowledged committed reservation before writing.
3. Refresh original and pinned storage credential custody, then create the entry
   with `If-None-Match: *` and verify its exact version. An existing identical
   entry may be observed; no overwrite is allowed.
4. Refresh custody independently before head `If-Match` CAS. Read back the exact
   resulting head and version, then refresh again before SQL settlement.
5. Join the complete stored request, receipt and authoritative source in one
   transaction that records the receipt and acknowledges the outbox row.

No SQL lock spans HTTP or storage. The original storage owner is borrowed once;
credential UID/material drift is rejected without replacing it. Each dispatched
storage call repeats a local gate in its actual worker. Observations detect
remote custody drift but cannot atomically fence namespace or Secret changes.

An uncertain reservation permits no PUT. An uncertain entry/head write permits
no dependent write or settlement. An uncertain settlement is not retried, even
when independent observation later finds that it committed. Reservations remain
durable and reconciliation remains observational; neither lost replies nor local
cleanup authorize resend, refund or recovery opening.

Cancellation joins the actual storage thread and fixed SQL child before borrowed
owners close. Unconfirmed cleanup retains its concrete owner and is distinct from
remote outcome uncertainty. CLI signal handling preserves the first SIGINT or
SIGTERM through cleanup, restores prior handlers and exits 130/143. Cleanup may
outlive the publication deadline; elapsed time alone is not exit evidence.

Migration attachment, freeze, exact reads and reconciliation retain their separate
private interface and remaining original-admission gap. Component fixtures test
the shared algorithms without conferring original authority. Genuine producer,
wire-fault, cancellation and ordinary installed-package trials establish only
their recorded local proof boundaries. They do not qualify a cloud provider,
published release, production deployment, independent recovery or complete
installation.
