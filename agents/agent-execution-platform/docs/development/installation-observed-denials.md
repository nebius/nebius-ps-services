# Derive restrictions from an observed original journal

Use `journal-derive-denials` to verify the original sealed source against its
complete frozen published journal and derive restrictions from those exact
observed entries. This read-only command does not apply restrictions or authorize
recovery. The source must already be sealed, completely drained and frozen at
the same cut through the [existing product owners](installation-sealed-source.md).

Use the existing protected
`aep.original-local-journal-observation-inputs.v1` manifest and a fresh private
operation directory. Create a protected command file containing only the bounds:

```json
{"max_entries": 256, "max_bytes": 1048576}
```

```sh
python -m ai_support.local_operators journal-derive-denials \
  --installation-inputs-file /protected/journal-observation-inputs.json \
  --command-file /protected/observed-denials.json
```

`max_entries` is an integer from 0 to 4096; `max_bytes` is an integer from 1 to
16777216. Booleans are rejected. Limits are checked before credential loading.
The byte bound counts verified entry payloads, not the size of the derived
report. Repeated identifiers may expand a valid report beyond 16 MiB. No source
cut, projection, verification report or object reference is accepted from callers.

Library callers enter
`ai_support.deployment_control.runtime_journal.original_journal_observation`
and call `await observer.derive_sealed_denials(max_entries=256, max_bytes=1048576)`.
The return value is prepared canonical JSON bytes. Each context permits one
action within its existing finite lifetime. Existing runtime grants and SQL
actions are unchanged; mutation and migration custody remain separate.

The closed `aep.local-journal-observed-denials.v1` envelope contains:

- `sealed_source`: the complete existing sealed-source agreement report,
  including exact frozen head, original genesis, persisted seal and verified extent.
- `denial_projection`: the [pure restriction projection](../contracts/behavior/local-operator-journal.md#bounded-denial-derivation),
  binding the same scope, original pin, exact head/version, sequence and event hash.
- `applied: false`, `source_history_complete: false`, `recovery_authorized: false`.

The observer retains the exact entry bytes it verified and joined to original
publication receipts. It does not fetch a second chain. Reduction and complete
canonical serialization run in the existing joined worker; cancellation waits
for actual completion and withholds the result. Final seal, head and original
custody checks follow computation. Only a quiescent, current observation returns
success. The CLI emits prepared bytes without another JSON decode/encode cycle.
Freshness is established at result issuance, not during blocked stdout delivery.

The result is evidence from that observation, not a transferable credential for
applying restrictions elsewhere. It does not create accounts, enroll factors,
open sessions, enable users or change database state. Physical-source uniqueness
across privileged restore/cloning, original-tail completeness, wider old-writer
exclusion, persistent replay, destination admission and successor handoff still
need independent implementation and qualification.
