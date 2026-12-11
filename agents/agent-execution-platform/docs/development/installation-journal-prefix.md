# Verify a frozen published journal prefix

Use the original runtime observer to check that every published entry in the
current frozen prefix is present and linked to the original genesis. This is a
read-only diagnostic. A frozen prefix can omit later database facts; successful
verification does not establish complete source history or authorize recovery.
For an already sealed and fully drained source, use the separate
[sealed-source verification](installation-sealed-source.md) to check its exact
agreement with the frozen journal, including local rows and publication receipts.

Create a protected command file containing only the work limits:

```json
{"max_entries": 256, "max_bytes": 1048576}
```

Then invoke:

```sh
python -m ai_support.local_operators journal-verify-prefix \
  --installation-inputs-file /protected/journal-observation-inputs.json \
  --command-file /protected/journal-prefix.json
```

Use the existing `aep.original-local-journal-observation-inputs.v1`
[protected manifest](installation-runtime-journal.md#exact-reads-and-reconciliation).
It supplies retained signed originals, exact installation lineage and runtime
credential custody. Each invocation needs a fresh private operation directory.
No migration password, bootstrap or local binding key is required. Scope, original
genesis, storage and deadline come from authenticated originals; the command
cannot replace them with a caller reference or completeness assertion.

Library callers enter
`ai_support.deployment_control.runtime_journal.original_journal_observation`
and call `await observer.verify_frozen_prefix(max_entries=256, max_bytes=1048576)`.
Each context admits one action. The existing maximum action lifetime is 60 seconds
after admission, within the whole 420-second context and remaining target lifetime.

Both limits must be integers, excluding booleans. `max_entries` accepts 0–4096;
`max_bytes` accepts 1–16777216. Zero entries permits verification of an empty
frozen prefix and its original genesis. A prefix exceeding the entry limit is
rejected before reading traversal entries. Before each entry GET, the cumulative
declared payload must fit the byte limit; actual response size and digest must
then match. The byte limit counts verified entry payload, not total traffic.
A malformed response may consume one existing record-bounded read before
rejection. Head, genesis and original admission have their own bounded reads.
These are finite operation limits, not a promise of provider throughput.

The verifier reads the actual current frozen head and its exact version. It walks
exact predecessor references backward once each, checking key/version/size/hash,
canonical records, scope, sequence, fact grammar and event-hash linkage. Sequence
one must end at the null predecessor and zero event hash. A separate exact-version
read must match the retained original genesis bytes and its publishing
sequence-zero/revision-one shape. The verifier then re-reads the entire current
head record, including version and ETag, refreshes originals and credential
custody, and requires actual local workers to be quiet.

The bounded `aep.local-journal-frozen-prefix.v1` result contains:

- `observed_head`: the exact frozen head record, version and opaque ETag.
- `genesis_head`: the authenticated original genesis reference.
- `verified_entries` and `verified_entry_bytes`: the completed published extent.
- `limits`: the requested work limits.
- `source_history_complete: false` and `recovery_authorized: false`.

It returns no audit-record list, partial completion or resumable cursor. Missing
versions, malformed history, exhausted limits, head/custody drift, expiry or
cancellation withhold success. There is no fallback to a latest entry version,
SQL settlement, object write or automatic retry. Cancellation joins actual
storage workers and fixed SQL children through the existing cleanup owner.
Unconfirmed cleanup retains its owner; elapsed time is not proof of cleanup.

The checks detect observed changes; they do not atomically fence remote writers.
Independent recovery still needs the original source cut, complete denial tail,
old-writer exclusion, replay, successor handoff and qualification without the
original cluster or identity provider. Regular versioned storage, retention and
selected-provider conditional/version-read qualification remain separate needs.
