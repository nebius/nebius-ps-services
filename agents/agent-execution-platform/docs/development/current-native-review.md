# Native review from current desired configuration

`_ConfigurationDatabase.compile_current_native_review()` is a private operation
inside [original database custody](configuration-database.md). It accepts an actual
Domain and authenticated Request, tenant/project IDs, the expected desired
generation and bounded authoring CapabilitySelection bytes. Original custody
supplies deployment, environment and the actual database binding. There is no
caller payload, connection, environment or supplied admission receipt.

The operation composes the existing current project admission, retained
[desired import](configuration-import.md), exact immutable native revision reader
and pure compiler. It handles native integration profiles, repository bindings
and artifact destinations through their existing closed kind discriminator.
The separate caller-payload compiler remains a historical integrity operation.
For full request pins and unchanged non-native selection context, use the private
[complete intent operation](current-configuration-intent.md). This native-review
operation alone deliberately consumes only the native revision selection.

## Current authority and retained base

Before waiting, the operation captures immutable selection bytes and a detached
schema. Both current `project.integrations.manage` and
`project.credentials.manage` are required, including for an empty selection.
The Domain pool binding must equal the actual original installation binding.
Private runtime admission uses the real pool's fixed transaction-local limits:
2-second lock, 5-second statement/idle and 10-second transaction timeouts, installed
before even checkout identity SQL. Normal session checkout keeps its existing
behavior; no caller can supply different limits. These settings expire with the
admission transaction and do not change a later pooled checkout.

Original refresh completes before the SQL transaction. The existing schema and
platform guards, schema provenance, original pair and unset mutation seal precede
project admission and the desired-head `FOR UPDATE` lock on the same connection.
Authority is checked again after that wait. The head must exist at the exact
expected generation, with recovery matching the original and current platform.

The immutable import must match deployment, environment, generation and recovery.
Its desired revision must agree with retained original revision bytes and the
original payload digest. Payload deployment identity and the unique selected
configuration repository/environment must also agree. The reconstructed profile
digest is checked separately; injected profile digests never replace original
payload bytes as compiler input.

The retained transport is canonical, closed and bounded to 32 MiB before parsing.
Consumed payload/revision encodings must be canonical base64 and decode to at
most 1 MiB each, with encoded bounds checked before decoding. Existing selection,
revision, aggregate JSON and final 100-declaration/1-MiB payload limits still apply.

Each selected revision must match scope, kind, ID, revision and canonical digest.
Current heads, disabled projections and disconnected connections do not replace
immutable historical bytes. Only declarations in the selected tenant/project/
environment are replaced; other declarations and shared deployment settings stay
unchanged. Empty selection removes that scope and omits an empty carrier.

## Return and confidentiality

Current authority and original-owner validity are checked after protected reads,
compilation and inner transaction exit; owner checks continue through outer exit
and return. Cancellation joins the actual SQL worker before releasing its
connection and protected original custody. The operation writes no persistent
rows and does not refresh session activity. Its locks can affect concurrent work,
so it is not a non-intervening observer of timing or contention criteria.

The detached frozen result has a redacted representation, refuses ordinary JSON
and pickle serialization, and fixes runtime qualification false. It contains the
observed head revision, desired generation, import receipt digest, base payload
digest and source commit beside the unsigned native candidate. Another import
can advance the head after lock release; these values convey no continuing grant.
The [private configuration draft owner](configuration-change-drafts.md) shares the
transaction-local compiler while retaining current authority through persistence;
it does not accept this detached result as write authority.

The complete payload can contain other projects and deployment settings. It stays
inside the trusted private operator workflow and has no HTTP response, generic
serializer, log or download path. Python privacy is an internal application
boundary, not protection from adversarial code in the same process.

## Verification and remaining work

Unit checks exercise retained identity joins, hash-consistent foreign payloads,
canonical transport, bounds before parsing/decoding, detached output and refusal
of serialization. Integration trials use one actual original installation database
for product login, project and three-kind draft history, signed desired import
and current-base compilation. Identity/role setup and controlled infrastructure
peers are explicit fixtures. Refusal trials cover absent/stale heads, wrong scope,
missing history, current grants, actual head waits, expiry and cancellation.
Additional trials hold a tenant lock through runtime-admission timeout or joined
cancellation, then inspect the identical pooled backend's restored settings.
Concurrent initial-import calls allow a safe refusal or the exact committed base,
followed by a fresh-owner exact read; this does not establish a deterministic SQL
ordering or successor-import qualification.

Independent reads compare persistent state and observe exact owned cleanup.
Runtime-role observations first prove visibility of the owned backend; a restricted
statistics column returning null is not evidence of absence. This follows
[PostgreSQL 18 statistics visibility](https://www.postgresql.org/docs/18/monitoring-stats.html#MONITORING-STATS-VIEWS).
See [current status](current-status.md) for completed source and installed evidence.
The operation performs no signing, review approval, import, generation advance,
credential enrollment, provider operation, activation or publication. Future
publication must obtain its own current review and expected-head CAS. This
component does not complete repository qualification or a full delivery slice.
