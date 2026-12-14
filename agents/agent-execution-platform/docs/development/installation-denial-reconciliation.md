# Pure denial reconciliation

The private Python planner compares exact supplied frozen journal history with a
closed nonsecret destination snapshot. It proposes restrictions without writing a
database. Use it to establish replay semantics before implementing an authenticated,
quarantined destination owner. It is not a recovery command or SQL execution plan.

```python
from ai_support.local_operators.reconciliation import plan_denials

plan = plan_denials(
    scope,
    binding,
    pin=pin_bytes,
    head=frozen_head_bytes,
    head_version=exact_head_version,
    entries_descending=exact_entry_pairs,
    destination=canonical_snapshot_bytes,
    max_entries=4096,
    max_bytes=16 * 1024 * 1024,
    max_subjects=16384,
    max_destination_bytes=16 * 1024 * 1024,
    max_output_bytes=64 * 1024 * 1024,
)
proposed = plan.values()
```

The caller supplies provenance; a successful parse does not authenticate either
input. The planner reuses full chain validation and does not accept an observed
report or a constructed projection as a bearer credential. The
[journal contract](../contracts/behavior/local-operator-journal.md#pure-destination-denial-reconciliation)
defines exact snapshot fields, bounds and rules. No credentials, password/recovery
verifiers, usernames or session records belong in this snapshot.

`changes.operators` and `changes.enrollments` contain complete accepted snapshot-row
`before` and `after` values only when they differ. `changes.completed_enrollment`
always contains before/after booleans. Plans never add identities, enable accounts,
change active enrollment or manufacture confirmation. A stale account is disabled
when its revision must rise; a disabled account can safely retain its old active
identity during repeated planning. Enabled equal-revision contradictions reject.

`missing_operators` and `missing_enrollments` retain sorted identifiers.
`requires_representation` contains enrollment_tombstone, disclosure_state and
bootstrap_association records. Even an existing abandoned row retains an explicit
observed tombstone requirement; a future destination must preserve its permanence.
Prepared/unknown rows cannot represent disclosure through their current SQL shape.
The planner does not change their lifecycle state to evade that constraint.

The complete `source_denials` projection remains in the result, including every
missing or unrepresentable restriction. Higher counters, consumed-slot order,
disabled accounts and other stronger destination restrictions survive unchanged.
New consumed slots are appended sorted. `destination_sha256` binds the exact input
bytes; proposed rows are not independently transferable mutation authority.

All results retain `applied=false`, `destination_authenticated=false`,
`source_history_complete=false` and `recovery_authorized=false`. The future owner
must authenticate and fence the destination, apply all denials atomically with
durable progress, reconcile lost outcomes, exclude old writers and establish the
protected successor handoff before serving. An empty change list does not waive
those requirements or prove a complete source tail.
