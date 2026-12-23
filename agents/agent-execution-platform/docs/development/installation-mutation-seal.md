# Original local mutation seal

`original_mutation_seal` authenticates retained original migration custody and
exposes one `seal_source()` operation. The SQL child locks the original platform
anchor and derives the seal from its existing original-installation record,
completed-enrollment flag, epoch, sequence and head hash. There is no supplied
seal, cut, timestamp, reset, replacement or thaw operation.

Fresh installations require signed migration artifact/schema postconditions version 3.
Historical migrations 1–53 remain immutable. Older artifacts and existing schemas
are refused; this contribution adds no upgrade or adoption path. Runtime has only
named SELECT access to the new seal column. Exact catalog checks cover its type,
nullability/default, invoker-function bodies, trigger events/enabled state and
permissions, including the existing receipt guards needed for journal drain.

Every persisted operator/authentication source mutation serializes against the
same anchor. Once sealed, enrollment, factor settlement, capacity/denial records,
challenge/session operations and idle refresh are refused. A pending attempt can
remain pending; no post-seal cleanup may rewrite it. Protected TRUNCATE is refused.
Read-only observation and exact receipt-bound journal publication/acknowledgment
remain available. Direct SQL lock-order conflicts abort; they are not retried.

The seal owner performs a separate readback after the acknowledged write. A lost
COMMIT reply is unresolved even when SQL committed; use a fresh
`original_mutation_seal_observation` context and `observe_seal()` to inspect it.
Observation returns `state=open` with a null seal or `state=sealed` with the exact
persisted record. It never creates, attaches, repairs, drains or freezes anything.
Both contexts preserve finite original-custody lifetimes and actual child cleanup.

## Protected commands

Use the existing protected
[migration input manifest](installation-migration-journal.md). The command file
contains exactly `{}`. Both files must meet the existing protected-file checks.

```sh
python -m ai_support.local_operators source-seal \
  --installation-inputs-file /protected/migration-inputs.json \
  --command-file /protected/empty-command.json

python -m ai_support.local_operators source-seal-observe \
  --installation-inputs-file /protected/migration-inputs.json \
  --command-file /protected/empty-command.json
```

The result contains private installation metadata. Keep it with the protected
operational records; do not publish it. No credentials or factor material appear
in the result. A repeated seal command is refused, including after a successful
seal. Readback is the supported way to resolve its current persisted state.

## Proof boundary

This fences future persisted local source writes only. It cannot retract a
previously dispatched Secret POST, file disclosure or remote object request.
Privileged DDL, restore and cloning remain outside this guarantee. Original-source
uniqueness, wider writer quiescence, full drain/freeze/replay, successor fencing
and recovery opening require their independent owners and qualification.

Component tests use declared synthetic SQL originals. Genuine producer tests use
real signed installation, schema and original-anchor transitions before sealing,
with separately declared fixture custody, transport faults and independent
postconditions. Source and ordinary-package qualification are distinct from cloud
provider behavior and complete installation acceptance.
