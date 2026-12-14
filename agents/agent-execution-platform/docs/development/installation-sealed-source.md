# Verify a sealed source against its frozen journal

Use `journal-verify-sealed-source` to check that the observed sealed database's
complete audit/outbox source agrees with every entry in its frozen published
journal. This is a read-only diagnostic. It never seals, drains, freezes, repairs
or authorizes recovery.

To derive unapplied restrictions from those same observed entries, use the
separate [observed denial command](installation-observed-denials.md). It performs
verification and derivation in one context; this diagnostic report cannot be
passed back as an application credential.

The source must already have an irreversible [mutation seal](installation-mutation-seal.md),
every source row must have a verified publication acknowledgment, and the journal
must be frozen at that seal's exact sequence and event hash. Perform those steps
through their separate product owners. A frozen head below the cut or a pending
outbox row withholds agreement; the verifier cannot finish those operations.

Create a protected command file with only work limits:

```json
{"max_entries": 256, "max_bytes": 1048576}
```

Then invoke:

```sh
python -m ai_support.local_operators journal-verify-sealed-source \
  --installation-inputs-file /protected/journal-observation-inputs.json \
  --command-file /protected/sealed-source.json
```

Use the existing `aep.original-local-journal-observation-inputs.v1`
[protected runtime manifest](installation-runtime-journal.md#exact-reads-and-reconciliation)
and a fresh private operation directory. The runtime credential is separate from
migration custody. The command accepts no source cut, seal record, complete flag,
scope override or object reference from the caller.

Library callers enter
`ai_support.deployment_control.runtime_journal.original_journal_observation`
and call `await observer.verify_sealed_source(max_entries=256, max_bytes=1048576)`.
Each context admits one action. The existing 60-second action, 420-second whole
context and remaining target lifetime apply. Limits and exact-version traversal
follow [published-prefix verification](installation-journal-prefix.md): integer
`max_entries` from 0 to 4096 and `max_bytes` from 1 to 16777216, excluding booleans.
The byte limit counts verified entry payload, not all network traffic.

The fixed runtime SQL child sets READ ONLY before checking original identity,
schema, platform and pin. It reads only granted anchor columns, binds the seal
to the authenticated original, and compares the current epoch, sequence and head
hash. Runtime cannot read the anchor's enrollment flag directly. That boolean in
the seal is bound to the immutable anchor by the exact admitted seal trigger;
this check adds no column grant.

The child reads ordered sequence sets from audit and outbox, at most 4097 rows
each, and requires exactly `1..seal.sequence` with all acknowledgments verified.
It rejects a cut above 4096, missing middle rows and extra rows beyond the cut.
The traversal then checks every canonical entry against its exact local source
join, stored publication request and verified receipt. The receipt must name the
same complete object reference, including version ID; equal bytes in a different
version are insufficient. Membership counts or a matching last hash alone do not
establish agreement.

Before output, the observer checks the original genesis, repeats the seal and
inventory observation, re-reads the exact current frozen head including its ETag,
and refreshes original custody. Cancellation joins actual workers and SQL children
before returning. Unconfirmed cleanup retains its existing owner. Advisory locks
can affect scheduling even though the transaction cannot mutate product tables.

The `aep.local-journal-sealed-source.v1` result contains:

- `mutation_seal`: the persisted original-bound seal.
- `observed_head` and `genesis_head`: exact frozen and original references.
- `verified_entries`, `verified_entry_bytes` and `limits`: the completed extent.
- `sealed_source_matches_prefix: true`.
- `source_history_complete: false` and `recovery_authorized: false`.

The last two fields remain false because equality with this sealed database does
not prove unique physical-source lineage across privileged restore or cloning.
Wider old-writer exclusion, complete deny-only replay, successor handoff and
independent recovery qualification remain necessary. No partial result, recovery
grant, source thaw or initialization backfill is produced.
