# Original-bound migration journal attachment and freeze

The private migration journal interface authenticates retained installation
originals before attaching the secondary SQL pin or freezing an exact published
prefix. It does not initialize or adopt a platform, repair an original anchor,
prove complete history or open recovery. Runtime publication and observation
retain their [separate runtime credential boundary](installation-runtime-journal.md).

## Inputs and commands

Use an owner-only protected manifest with format
`aep.original-local-journal-migration-inputs.v1`. It contains the same closed
structural fields as the [original operator manifest](installation-local-operators.md):
`environment_root`, `private_directory`, `runtime`, `original_inputs`, `selection`,
`review_inputs`, `verifier`, `witness` and `expires_at`. Supply a fresh empty
private operation directory. The UTC expiry bounds the whole context to at most
420 seconds. Its action window is at most 60 seconds inside that expiry and
remaining target lifetime; attachment's window includes SQL attachment admission.

The custodian retains the fixed protected `database-password` beside the original
database authority and CA. There is no runtime-credential fallback, raw connection
URL, role selector or caller SQL. Local binding-key authority and bootstrap
custody are unnecessary. Signed original inputs/schema, exact locator and pin,
original genesis, target/repository identity and terminal installation witnesses
remain mandatory. A diagnostic receipt or parsed manifest grants no authority.

```sh
python -m ai_support.local_operators journal-attach \
  --installation-inputs-file /protected/attach-inputs.json \
  --command-file /protected/attach-command.json

python -m ai_support.local_operators journal-freeze \
  --installation-inputs-file /protected/freeze-inputs.json \
  --command-file /protected/freeze-command.json
```

Attachment's command file contains `{}`. Freeze's command contains only
`expected_head` (the complete exact observed-head record) and `freeze_id`.
Scope, journal binding, locator and deadlines come from authenticated originals
and the protected manifest. Former database/profile/binding/runtime/locator CLI
flags and the raw `LocalJournal` constructor are removed without aliases.

Library callers use
`ai_support.deployment_control.migration_journal.original_journal_attachment`
and call `await attachment.attach_journal()`, or enter
`original_journal_freeze` and call
`await freezer.freeze_published(expected_head, freeze_id)`. Each context admits
one action. Facades require the exact live concrete migration owner and purpose;
runtime owners and caller-created objects cannot substitute.

## Attachment boundary

Authenticate original custody and verify terminal schema/database/journal
witnesses plus exact external pin/genesis. In a bounded fixed migration-role
transaction, verify the signed schema and exact original anchor/generation under
schema/platform locks, then inspect all journal pins for the deployment/environment.
Only this attachment path permits no secondary pin. A foreign-generation pin,
different record, missing anchor or foreign origin is rejected.

Verify the current external head, then insert or reuse only the original immutable
pin. Verify the exact pair before commit and independently read it back afterward.
Attachment sends no remote PUT and creates no anchor, schema or witness. An
uncertain acknowledgment is unresolved. A later independently admitted attachment
can verify and reuse the exact pin; it does not manufacture installation authority.
Normal original/runtime observation remains strict about pin presence.

## Freeze boundary

Freeze requires the exact SQL pin already exists; it never attaches implicitly.
Compare the complete expected observed head to the current publishing head.
Preserve sequence, entry and event hash; increment revision and set the freeze ID
and frozen phase. Reserve that exact predecessor/target with a fixed freeze-only
SQL action. Only an acknowledged new reservation permits one conditional head PUT.
The concrete owner derives its key, body and ETag from that retained reservation.

Refresh original and storage credential custody before the actual PUT and SQL
settlement. Verify the exact target/version, then settle only the same reservation
with its exact receipt. Conflict never permits an unconditional overwrite.
Uncertain SQL or storage replies leave an unresolved result and never authorize
blind resend. The [runtime observational reconciler](installation-runtime-journal.md)
can verify an exact frozen target without settlement or recovery opening.

`FrozenPublishedPrefix` identifies only that published prefix. It says nothing
about omitted or unpublished history, remote writer quiescence or recovery safety.
No SQL transaction spans object-storage I/O. Fresh remote observations detect
drift; they do not atomically fence remote state.

## Cleanup and proof limits

Concrete migration and runtime owners share finite lifecycle and cleanup mechanics
while fixing their own credentials, children and allowed actions. Attachment has
no write method; freeze has only its reservation-derived head write. The owner
retains actual SQL children and storage workers through cancellation, joins them
and withholds output when cleanup is uncertain. The CLI remains in cleanup-only
work until the exact retained owners close; cancellation is propagated afterward.

The journal still requires a configured regular versioned bucket, opaque ETags
and exact version/hash checks. Provider conditional-write, identity, IAM and
retention qualification remain separate. Component adapters exercise algorithms
with weaker admission. Genuine producer trials, declared restore/wire faults,
source and ordinary installed-package comparisons establish only their recorded
local proof boundary; they do not establish complete installation or recovery.
