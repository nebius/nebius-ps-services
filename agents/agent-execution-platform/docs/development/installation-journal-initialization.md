# Original journal initialization

The private deployment lifecycle entry point
`installation_journal.initialize_installation_journal` provisions the original
local operator journal after invoking the actual
[installation issuer](installation-issuer.md). It accepts the issuer's protected
inputs and returns an `InstallationLocator`. It has no public command or HTTP
route and does not create a platform database anchor, enroll operators or open
admission. Source and ordinary installed-package trials verify this local
composition; live deployment qualification remains separate.

## Original custody

The existing entrusted installation/recovery custodian provisions and independently
retains these fixed files in the original environment custody directory:

- `original-authority.json` and `transport.json`, as required by the issuer.
- `journal-authority.json`, the canonical closed journal permission described below.
- `journal-binding.json`, the existing closed `aep.local-journal-binding.v1` record.

The journal authority uses format `aep.installation-journal-authority.v1` and
contains exactly `format`, `original_authority_sha256`, `identity`,
`initialization_id`, `operation_id`, `profile_sha256` and `binding_sha256`.
`identity` is the existing deployment/environment/recovery-generation tuple.
The authority pins the original installation authority, approved profile and
journal binding bytes. Its initialization and operation IDs remain unchanged
across retries; its operation ID differs from the reservation operation ID.
The product cannot create or rotate these authority files. Protected modes
preserve custody and do not prove the custodian's authority.

The original installation supplies the API, CA, Namespace UIDs and independent
witness destination. The signed profile and exact journal binding select one
regular versioned bucket, one immutable credential Secret with its pinned UID,
and explicit CA bytes. No ambient credential, alternate namespace or storage
fallback is accepted. Credentials remain inside the existing custody/SDK owners.

## Once-only effects

The original JournalIdentity determines the pin name, head key and independent
operation key. Profile or binding changes do not create another initialization
opportunity. The product derives canonical pin and genesis bytes using existing
journal validators. Genesis is revision 1, sequence 0, publishing, with the zero
event digest and null entry/freeze ID.

The independent operation record progresses only forward:

| Transition | Permitted effect |
| --- | --- |
| `prepared` → `pin_dispatched` | One immutable Secret POST |
| `pin_dispatched` → `pin_observed` | Retain verified original pin UID |
| `pin_observed` → `genesis_dispatched` | One create-only genesis PUT |
| `genesis_dispatched` → `complete` | Retain exact genesis version and locator |

Only a fresh successful conditional dispatch write permits its associated create.
A historical read, restored local state, missing file or 404 grants no send.
The product has no delete, reset, replacement, phase rollback or manual override.
Storage must have qualified atomic conditions, enabled versioning, independent
retention and no competing deletion or unconditional writer. Versioning alone
does not establish these deployment properties.

The pin POST reply must contain the planned bytes. An independent GET must return
the same immutable UID and body. Target observations bracket creation and precede
locator publication. These checks detect Namespace replacement; a name-addressed
Secret POST is not atomically fenced by the Namespace UID observation. A mismatch
withholds the locator and preserves the possible effect as unresolved.

The genesis PUT reply supplies its original non-null version ID. A version-specific
GET must return the exact planned bytes. A current object with matching content
cannot substitute for an unknown original version. The independent operation
record retains acknowledged identities before claiming durable establishment.

## Interrupted operations and publication

A lost response or cancellation before the actual UID/version is established can
leave a dispatched operation unresolved. Repeating the invocation does not recreate
the resource or generate another identity. A separate recovery procedure would
need independently retained original evidence; this entry point supplies none of
that recovery authority.

The complete independent record retains the nonsecret locator outside reliance
on the application database or local files. Fresh original target, pin UID/body
and exact genesis-version readbacks precede publication of the fixed protected
`journal-installation.json`. Publication is exclusive and durable. Identical
existing bytes permit replay; partial or conflicting files are not overwritten.
A missing local file can be reconstructed from the complete record and verified
original resources without another create.

The existing [journal attachment consumer](../contracts/behavior/local-operator-journal.md)
reads that file and checks the originals before attaching its secondary database
record. It remains unable to initialize or replace the pin/genesis itself.
The private [original database initializer](installation-database-initialization.md)
composes this producer with atomic anchor and attachment creation under its own
independent dispatch permission. It invokes this journal entry under a shared
lifecycle deadline; the standalone journal entry remains available. The database
composition's 46-case source and ordinary installed-package trials pass, including
24 full producer compositions and 22 SQL cases, with frozen inputs and independent
cleanup.

## Verification boundary

Forty-four focused unit tests and the same 33 integration cases from both source
and ordinary installed wheels pass. The trials exercise the real issuer,
authenticated HTTPS custody, versioned MinIO, competing requests, stale reads,
lost responses, interruptions, identity drift, cancellation and cleanup. They
attach the product-created locator through the unchanged journal consumer.
Fixture setup supplies custodian inputs and a separate SQL prerequisite; it does
not precreate or repair the journal originals under test. Nine existing attachment
regressions pass separately and do not count as initializer provisioning proof.

Frozen inputs and installed parent/child origins are checked. Independent cleanup
audits verify recorded children, listeners, containers, volumes and credential
directories are absent. Authored package bytes and the runtime lock match the
source archives, wheels and ordinary installation; the installed-wheel smoke passes.
This evidence remains separate from live Kubernetes, Nebius, custodian/retention
qualification, abrupt-crash recovery and complete installation acceptance.
