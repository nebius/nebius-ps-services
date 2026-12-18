# Private native configuration drafts

An exact stored revision can also be compared with retained signed project
review through the separate [historical correspondence reader](configuration-change-reviews.md).
That observation does not mark the draft approved or change its lifecycle.

The original configuration database owner exposes three fixed private operations:

- `create_configuration_change_draft()` compiles a complete canonical
  `ConfigurationChangeCreate` and stores revision 1.
- `revise_configuration_change_draft()` compiles a complete canonical
  `ConfigurationChangeUpdate` and appends one exact-CAS revision.
- `read_configuration_change_draft()` returns one exact historical revision, or
  the head revision observed by the read when `revision` is omitted.

These operations require the actual Domain/Request, current project management
grants and original installation custody. Deployment and environment come from
that custody. Mutations also require the expected desired generation and an
explicit 16–128 character ASCII retry key containing letters, digits, `_` or `-`.
Create allocates the change ID on the server. A revise call always requires a
change ID and cannot select create behavior.

## Current compilation and protected storage

New writes reuse the [complete intent checks](current-configuration-intent.md)
inside the committing original transaction. Native resource revisions are the
only editable selection family; complete non-native arrays remain immutable
global context. Exact project, environment, repository, source commit and release
pins must match the locked current desired import. A detached compiled observation
cannot authorize storage.

After the existing schema/platform custody prologue, commands lock the private
retry receipt, desired head and draft head in that order. They recheck current
authority and custody after lock waits and before commit. External custody refresh
finishes before SQL locks. Revision, head, safe receipt and successful audit/outbox
event commit together. A failed precommit transaction leaves none of those writes.

M60 and fresh application-schema postconditions v10 protect two tables:
`project_configuration_change_heads` and
`project_configuration_change_revisions`. History is immutable; heads advance by
one revision under CAS. Scope and creation time are immutable. Exact history/import
constraints and deferred committed-head checks reject partial history. Ordinary
runtime roles have no table or column access; FORCE tenant/project RLS and exact
catalog, function, policy and ACL checks remain required.

Each stored intent and rendered payload has a separate 1 MiB bound and SHA256
digest. Closed canonical metadata is bounded to 16 KiB and binds the actual actor,
operation, request/retry-key digests, desired generation, observed head revision,
retained import/base digests and response identity. The complete private
`ConfigurationChange` response has an explicit 2 MiB bound. Every revision remains
`draft` with `review_request_ref=null`; timestamps are server UTC values.

## Exact replay and historical reads

Private operation names and canonical scoped targets are distinct from future
HTTP operations. The shared receipt stores only version, change ID, revision and
the two content digests, plus an opaque private resource URI. It never stores full
intent, payload, provider settings or credential data. The existing 24-hour receipt
rules apply: changed requests conflict; expired receipts return 410 without new
work. Their Location identifies a private resource, not an HTTP endpoint.

An exact retry verifies current authorization, actor, scope, operation, request
and retry-key digests, expected generation/prior revision and exact receipt
metadata against protected history before returning bytes. Identical creates
under different keys cannot substitute for one another. Replay returns its
original revision even after later draft revisions or desired imports. A
historical read may be performed by another currently authorized manager and
does not require its historical base to remain current.

The returned frozen private object contains `record_bytes`, `intent_bytes`,
`payload_bytes` and protected `metadata`. Its representation is redacted, pickling
refuses, and `qualified_for_runtime` is fixed false. Full bytes remain inside the
trusted operator boundary. No public route or ordinary runtime SQL exposes them.

Cancellation, custody expiry or response loss after COMMIT may leave the complete
result durable. Reopen valid original custody and retry the exact command/key to
resolve that outcome. An unsuccessful return alone does not prove rollback.

## Verification boundary

The same 826 selected cases pass from source and ordinary installed packages:
611 unit cases, 184 authenticated database/API cases and 31 genuine original
installation/import cases, including eight draft lifecycle cases. Ordered cases,
all phases, product bytes and dependency versions match under one frozen
product/test snapshot. Each source/installed cohort binds matching private inputs;
two private configurations differ only in the installation cohort's parent-module
declaration and evidence location. Third-party dependency file bytes are not
captured. Trials cover protected storage/schema
faults, runtime SQL denial, concurrent retry/CAS, current authorization after waits,
precommit cancellation, separate postcommit response-delivery loss and replay after
a genuine signed successor import. Independent audits verify exact owned cleanup
and temporary secret-file absence. Controlled clock substitution verifies expiry
logic without claiming a naturally elapsed 24-hour receipt lifetime.

See [current status](current-status.md) for accepted evidence. Public draft APIs,
generic editing, validation/review lifecycle, provider and core-role qualification,
signing, publication, activation and full delivery-slice acceptance remain open.
